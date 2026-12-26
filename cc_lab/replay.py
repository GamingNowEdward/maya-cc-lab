"""Offline raw-cell replay of planned production scoring links."""
from __future__ import annotations
import argparse, csv, hashlib, json, math, re, sys
from pathlib import Path
from cc_lab import registry
from cc_lab.score import P95_QUANTILE, SCHEMA as SCORE_SCHEMA, ScoreError, compute_metrics, load_json_file, strict_loads

SCHEMA, THRESHOLD = "cc_lab_replay_v1", 0.05
MANIFESTS = ("campaign", "arncampaign", "closing")
ACCEPTED_STATUSES = frozenset(("accepted", "clean"))
RENDERERS = frozenset(registry.get_registry().replay_ids())
DATASETS = ("colorchecker", "validation_regular")
SAMPLE_COUNTS = {"colorchecker": 24, "validation_regular": 400}
REFERENCE_REL = Path("rescore") / "out" / "link_dataset_metrics.csv"
FLOAT_FIELDS = ("max_abs_error", "mae", "rmse", "p95_abs_channel_error", "over_threshold_ratio", "channel_fraction_gt_threshold")
INT_FIELDS = ("patch_count", "channel_count", "over_threshold_count", "channel_over_threshold_count")
REQUIRED_CSV = frozenset(
    "source_group direction link_id link_variant source_plan_status issue_reasons source_renderer source_id "
    "target_renderer target_id dataset dataset_sample_count eval_status pass threshold worst_sample_id "
    "worst_abs_diff_rgb source_files_json target_files_json".split()
) | frozenset(FLOAT_FIELDS) | frozenset(INT_FIELDS)
CSV_FIELDS = tuple(
    "link_id direction dataset source_renderer source_id target_renderer target_id sample_count channel_count "
    "max_abs_error mae rmse p95_abs_channel_error over_threshold_count over_threshold_ratio "
    "channel_over_threshold_count channel_fraction_gt_threshold pass worst_sample_id worst_channel".split()
    + ["delta_" + field for field in FLOAT_FIELDS]
)


class ReplayError(ValueError):
    """Fail-closed replay validation error."""


def _need(ok, msg):
    if not ok:
        raise ReplayError(msg)


def _bad_constant(token):
    raise ReplayError(f"non-standard JSON constant {token!r}")


def _parse_int(text, where):
    _need(isinstance(text, str) and re.fullmatch(r"[0-9]+", text) is not None, f"{where}: expected a non-negative integer")
    return int(text)


def _parse_float(text, where):
    _need(isinstance(text, str) and text and text == text.strip(), f"{where}: expected a finite number")
    try:
        value = float(text)
    except ValueError:
        raise ReplayError(f"{where}: expected a finite number") from None
    _need(math.isfinite(value), f"{where}: non-finite number")
    return value


def _parse_pass(text, where):
    _need(text in ("true", "false"), f"{where}: invalid pass flag")
    return text == "true"


def _resolve_under_archive(archive, raw_path):
    _need(isinstance(raw_path, str) and raw_path and "\x00" not in raw_path, "invalid manifest path")
    _need(not raw_path.startswith(("/", "\\")) and not (len(raw_path) >= 2 and raw_path[1] == ":"), f"absolute manifest path refused: {raw_path!r}")
    parts = raw_path.replace("\\", "/").split("/")
    _need(not any(part in ("", ".", "..") for part in parts), f"unsafe manifest path refused: {raw_path!r}")
    for index in range(len(parts)):
        suffix = parts[index:]
        try:
            resolved = archive.joinpath(*suffix).resolve()
            resolved.relative_to(archive)
        except (OSError, ValueError):
            continue
        if resolved.is_file():
            return resolved, "/".join(suffix)
    raise ReplayError(f"manifest path absent under archive: {raw_path!r}")


def _strict_json_text(raw, where):
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ReplayError(f"{where}: not UTF-8 ({exc})") from None
    try:
        return json.loads(text, parse_constant=_bad_constant)
    except ReplayError:
        raise
    except (json.JSONDecodeError, ValueError) as exc:
        raise ReplayError(f"{where}: malformed JSON ({exc})") from None


def _load_manifests(archive):
    by_path, selected = {}, []
    renderers = frozenset(registry.get_registry().replay_ids())
    for name in MANIFESTS:
        path = archive / name / "manifest.json"
        _need(path.is_file(), f"absent manifest: {name}/manifest.json")
        try:
            data = load_json_file(path)
        except ScoreError as exc:
            raise ReplayError(f"{name}/manifest.json: {exc}") from None
        _need(isinstance(data, list), f"{name}/manifest.json: root must be an array")
        for index, item in enumerate(data):
            where = f"{name}/manifest.json[{index}]"
            _need(isinstance(item, dict), f"{where}: entry must be an object")
            for key in ("path", "tag", "renderer", "dataset", "group", "status"):
                _need(isinstance(item.get(key), str), f"{where}: missing or non-string {key}")
            _need(item["path"] and item["tag"], f"{where}: empty path or tag")
            _need(item["path"] not in by_path, f"duplicate manifest path: {item['tag']}")
            by_path[item["path"]] = entry = dict(item, _manifest=name, _index=index)
            if item["group"] == "production" and item["status"] in ACCEPTED_STATUSES and item["dataset"] in SAMPLE_COUNTS:
                _need(item["renderer"] in renderers, f"{where}: unknown renderer {item['renderer']!r}")
                selected.append(entry)
    return by_path, selected


def _parse_file_list(text, where):
    try:
        items = strict_loads(text)
    except ScoreError as exc:
        raise ReplayError(f"{where}: {exc}") from None
    _need(isinstance(items, list) and len(items) == 1 and isinstance(items[0], dict), f"{where}: expected exactly one file object")
    item = items[0]
    path, sha = item.get("path"), item.get("sha256")
    _need(isinstance(path, str) and path, f"{where}: missing file path")
    _need(isinstance(sha, str) and re.fullmatch(r"[0-9a-fA-F]{64}", sha) is not None, f"{where}: missing or invalid sha256")
    return path, sha.lower()


def _load_reference(archive):
    renderers = frozenset(registry.get_registry().replay_ids())
    path = archive / REFERENCE_REL
    _need(path.is_file(), "absent reference CSV: rescore/out/link_dataset_metrics.csv")
    links, file_refs = {}, {}
    try:
        handle = open(path, "r", encoding="utf-8-sig", newline="")
    except OSError as exc:
        raise ReplayError(f"cannot read reference CSV: {exc}") from None
    with handle:
        reader = csv.DictReader(handle)
        _need(reader.fieldnames is not None and REQUIRED_CSV.issubset(reader.fieldnames), "reference CSV is missing required columns")
        for line_no, row in enumerate(reader, start=2):
            _need(None not in row and all(row.get(key) is not None for key in REQUIRED_CSV), f"reference CSV line {line_no}: malformed row width")
            if row["source_group"] != "production" or row["link_variant"] != "production" or row["source_plan_status"] != "planned_ok":
                continue
            dataset = row["dataset"]
            if dataset not in SAMPLE_COUNTS:
                continue
            link_id, where = row["link_id"], f"{row['link_id']} [{dataset}]"
            _need(link_id and row["issue_reasons"] == "" and row["eval_status"] == "ok", f"reference CSV line {line_no}: invalid link scope")
            sr, tr, sid, tid = row["source_renderer"], row["target_renderer"], row["source_id"], row["target_id"]
            _need(sr in renderers and tr in renderers and sid and tid, f"{where}: invalid renderer or case id")
            direction = row["direction"]
            _need(direction == f"{sr}->{tr}", f"{where}: direction does not match renderers")
            _need(_parse_int(row["dataset_sample_count"], where) == SAMPLE_COUNTS[dataset], f"{where}: unexpected reference sample count")
            _need(_parse_float(row["threshold"], where) == THRESHOLD, f"{where}: unexpected threshold")
            metrics = {field: _parse_float(row[field], f"{where}.{field}") for field in FLOAT_FIELDS}
            metrics.update({field: _parse_int(row[field], f"{where}.{field}") for field in INT_FIELDS})
            _need(
                metrics["patch_count"] == SAMPLE_COUNTS[dataset] and metrics["channel_count"] == 3 * metrics["patch_count"]
                and 0 <= metrics["over_threshold_count"] <= metrics["patch_count"]
                and 0 <= metrics["channel_over_threshold_count"] <= metrics["channel_count"],
                f"{where}: inconsistent reference counts",
            )
            worst_sample, diff_parts = row["worst_sample_id"], row["worst_abs_diff_rgb"].split(";")
            _need(worst_sample and len(diff_parts) == 3, f"{where}: malformed worst fields")
            diffs = [_parse_float(part, f"{where}.worst_abs_diff_rgb") for part in diff_parts]
            _need(all(value >= 0.0 for value in diffs), f"{where}: negative worst_abs_diff_rgb")
            row_ref = {
                "link_id": link_id, "direction": direction, "dataset": dataset,
                "source_renderer": sr, "source_id": sid, "target_renderer": tr, "target_id": tid,
                "metrics": metrics, "pass": _parse_pass(row["pass"], f"{where}.pass"),
                "worst_sample_id": worst_sample, "worst_channel": max(range(3), key=lambda ch: diffs[ch]),
            }
            meta = {"direction": direction, "source_renderer": sr, "source_id": sid, "target_renderer": tr, "target_id": tid}
            link = links.setdefault(link_id, {"meta": meta, "rows": {}})
            _need(link["meta"] == meta, f"{where}: inconsistent link metadata")
            _need(dataset not in link["rows"], f"{where}: duplicate link dataset row")
            link["rows"][dataset] = row_ref
            for side, renderer in (("source", sr), ("target", tr)):
                fpath, sha = _parse_file_list(row[f"{side}_files_json"], f"{where}.{side}_files_json")
                ref = {"sha": sha, "renderer": renderer, "dataset": dataset}
                _need(fpath not in file_refs or file_refs[fpath] == ref, f"{where}: conflicting file reference for {fpath!r}")
                file_refs[fpath] = ref
    _need(links, "reference CSV selected no links")
    for link_id, link in links.items():
        _need(set(link["rows"]) == set(DATASETS), f"{link_id}: missing selected dataset rows")
    return links, file_refs


def _load_raw_samples(archive, manifests_by_path, selected, file_refs, needed_cases):
    for fpath, ref in file_refs.items():
        entry = manifests_by_path.get(fpath)
        _need(entry is not None, f"referenced file absent from manifests: {fpath!r}")
        _need(
            entry["group"] == "production" and entry["status"] in ACCEPTED_STATUSES
            and entry["renderer"] == ref["renderer"] and entry["dataset"] == ref["dataset"],
            f"tainted manifest reference for {entry['tag']}",
        )
    needed, samples_by_case, case_owner, used_paths = set(needed_cases), {}, {}, set()
    for entry in selected:
        rel = entry["path"]
        resolved, normalized = _resolve_under_archive(archive, rel)
        _need(normalized not in used_paths, f"duplicate normalized manifest file: {rel!r}")
        used_paths.add(normalized)
        context = f"{entry['renderer']}/{entry['dataset']}/{entry['tag']}"
        expected_sha = file_refs.get(rel, {}).get("sha")
        try:
            raw = resolved.read_bytes()
        except OSError as exc:
            raise ReplayError(f"{context}: cannot read raw file ({exc})") from None
        if expected_sha is not None:
            _need(hashlib.sha256(raw).hexdigest() == expected_sha, f"{context}: raw file sha256 mismatch")
        data = _strict_json_text(raw, context)
        del raw
        _need(isinstance(data, dict), f"{context}: raw root must be an object")
        renderer, dataset, tag = data.get("renderer"), data.get("dataset_name"), data.get("tag")
        _need((renderer, dataset, tag) == (entry["renderer"], entry["dataset"], entry["tag"]), f"{context}: raw identity mismatch")
        _need("all_finite" not in data or data["all_finite"] is True, f"{context}: raw all_finite is not true")
        cells = data.get("cells")
        _need(isinstance(cells, list) and cells, f"{context}: missing or empty raw cells")
        cell_seen = set()
        for cell in cells:
            _need(isinstance(cell, dict), f"{context}: malformed cell record")
            cid, sid, rgb = cell.get("case_id"), cell.get("sample_id"), cell.get("mean_rgb")
            _need(isinstance(cid, str) and cid and isinstance(sid, str) and sid, f"{context}: malformed cell identifiers")
            _need(isinstance(rgb, list) and len(rgb) == 3, f"{context}: malformed mean_rgb")
            values = []
            for value in rgb:
                _need(not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(float(value)), f"{context}: non-finite mean_rgb")
                values.append(float(value))
            _need(
                not ("finite" in cell and cell["finite"] is not True)
                and cell.get("nan_count", 0) == 0 and cell.get("inf_count", 0) == 0,
                f"{context}: cell reports non-finite pixels",
            )
            pair = (cid, sid)
            _need(pair not in cell_seen, f"{context}: duplicate cell {cid}/{sid}")
            cell_seen.add(pair)
            key = (renderer, dataset, cid)
            if cid == "bypass" or cid.startswith("bypass_"):
                continue
            owner = case_owner.get(key)
            _need(owner is None or owner == normalized, f"{context}: duplicate accepted case {cid}")
            case_owner[key] = normalized
            if key in needed:
                bucket = samples_by_case.setdefault(key, {})
                _need(sid not in bucket, f"{context}: duplicate needed sample {cid}/{sid}")
                bucket[sid] = tuple(values)
        del data
    for key in needed:
        samples = samples_by_case.get(key)
        _need(samples is not None, f"absent raw case {key[0]}/{key[1]}/{key[2]}")
        _need(len(samples) == SAMPLE_COUNTS[key[1]], f"raw sample count mismatch for {key[0]}/{key[1]}/{key[2]}")
    return samples_by_case


def _close_enough(a, b):
    return abs(a - b) <= 1e-12 * max(1.0, abs(a), abs(b)) + 1e-15


def _write_csv(path_text, archive, rows):
    target = Path(path_text)
    _need(not target.resolve().is_relative_to(archive), "refusing to write CSV inside archive")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS, lineterminator="\n")
            writer.writeheader()
            for row in rows:
                writer.writerow({key: row[key] for key in CSV_FIELDS})
    except OSError as exc:
        raise ReplayError(f"cannot write CSV: {exc}") from None


def replay(archive=".local/archive", csv_path=None, expected_links=None, expected_both_pass=None, expected_fail=None):
    archive_path = Path(archive).resolve()
    _need(archive_path.is_dir(), f"archive directory not found: {archive}")
    links, file_refs = _load_reference(archive_path)
    _need(expected_links is None or len(links) == expected_links, f"expected {expected_links} unique links, found {len(links)}")
    manifests_by_path, selected = _load_manifests(archive_path)
    needed_cases = set()
    for link in links.values():
        meta = link["meta"]
        for ds in DATASETS:
            needed_cases.update(((meta["source_renderer"], ds, meta["source_id"]), (meta["target_renderer"], ds, meta["target_id"])))
    samples_by_case = _load_raw_samples(archive_path, manifests_by_path, selected, file_refs, needed_cases)
    max_delta, rows_out, computed_pass = {field: 0.0 for field in FLOAT_FIELDS}, [], {}
    for link_id in sorted(links):
        link = links[link_id]
        meta = link["meta"]
        for dataset in DATASETS:
            ref_row, context = link["rows"][dataset], f"{link_id} [{dataset}]"
            src = samples_by_case.get((meta["source_renderer"], dataset, meta["source_id"]))
            tgt = samples_by_case.get((meta["target_renderer"], dataset, meta["target_id"]))
            _need(src is not None and tgt is not None, f"{context}: absent needed raw case")
            try:
                metrics = compute_metrics(src, tgt, THRESHOLD)
            except ScoreError as exc:
                raise ReplayError(f"{context}: {exc}") from None
            _need(metrics["sample_count"] == SAMPLE_COUNTS[dataset], f"{context}: sample count mismatch")
            ref_metrics, deltas = ref_row["metrics"], {}
            for field in FLOAT_FIELDS:
                got, want = metrics[field], ref_metrics[field]
                deltas[field] = got - want
                max_delta[field] = max(max_delta[field], abs(got - want))
                _need(_close_enough(got, want), f"{context}: {field} mismatch ({got!r} vs {want!r})")
            for field in INT_FIELDS:
                got = metrics["sample_count" if field == "patch_count" else field]
                _need(got == ref_metrics[field], f"{context}: {field} mismatch")
            _need(metrics["pass"] == ref_row["pass"], f"{context}: pass mismatch")
            ref_sample, ref_channel = ref_row["worst_sample_id"], ref_row["worst_channel"]
            _need(ref_sample in src and ref_sample in tgt, f"{context}: reference worst sample absent from raw")
            ref_channel_error = abs(tgt[ref_sample][ref_channel] - src[ref_sample][ref_channel])
            _need(_close_enough(ref_channel_error, metrics["max_abs_error"]), f"{context}: worst sample/channel mismatch")
            computed_pass[(link_id, dataset)] = metrics["pass"]
            rows_out.append({
                "link_id": link_id, **meta, "dataset": dataset, "sample_count": metrics["sample_count"],
                "channel_count": metrics["channel_count"], "pass": "true" if metrics["pass"] else "false",
                "worst_sample_id": metrics["worst_sample_id"], "worst_channel": metrics["worst_channel"],
                **{field: metrics[field] for field in ("max_abs_error", "mae", "rmse", "p95_abs_channel_error",
                    "over_threshold_count", "over_threshold_ratio", "channel_over_threshold_count", "channel_fraction_gt_threshold")},
                **{"delta_" + field: deltas[field] for field in FLOAT_FIELDS},
            })

    def group_summary(ids):
        n = len(ids)
        pass_counts = {ds: sum(computed_pass[(lid, ds)] for lid in ids) for ds in DATASETS}
        ref_counts = {ds: sum(bool(links[lid]["rows"][ds]["pass"]) for lid in ids) for ds in DATASETS}
        both = sum(all(computed_pass[(lid, ds)] for ds in DATASETS) for lid in ids)
        failed_both = sum(all(not computed_pass[(lid, ds)] for ds in DATASETS) for lid in ids)
        ref_both = sum(all(links[lid]["rows"][ds]["pass"] for ds in DATASETS) for lid in ids)
        ref_failed_both = sum(all(not links[lid]["rows"][ds]["pass"] for ds in DATASETS) for lid in ids)
        ref_failed_any = n - ref_both
        return {
            "links": n, "pass": pass_counts, "fail": {ds: n - pass_counts[ds] for ds in DATASETS},
            "both_pass": both, "failed_both": failed_both, "failed_any": n - both,
            "reference": {"links": n, "pass": ref_counts, "fail": {ds: n - ref_counts[ds] for ds in DATASETS},
                          "both_pass": ref_both, "failed_both": ref_failed_both, "failed_any": ref_failed_any},
            "delta": {"links": 0, "pass": {ds: pass_counts[ds] - ref_counts[ds] for ds in DATASETS},
                      "fail": {ds: ref_counts[ds] - pass_counts[ds] for ds in DATASETS},
                      "both_pass": both - ref_both, "failed_both": failed_both - ref_failed_both,
                      "failed_any": (n - both) - ref_failed_any},
        }

    all_ids = list(links)
    totals = group_summary(all_ids)
    _need(expected_both_pass is None or totals["both_pass"] == expected_both_pass, f"expected {expected_both_pass} both-pass links, found {totals['both_pass']}")
    _need(expected_fail is None or totals["failed_any"] == expected_fail, f"expected {expected_fail} links failing at least one dataset, found {totals['failed_any']}")
    dataset_summary = {}
    for dataset in DATASETS:
        passed = sum(computed_pass[(lid, dataset)] for lid in links)
        ref_passed = sum(bool(links[lid]["rows"][dataset]["pass"]) for lid in links)
        dataset_summary[dataset] = {
            "rows": len(links), "pass": passed, "fail": len(links) - passed,
            "reference": {"pass": ref_passed, "fail": len(links) - ref_passed},
            "delta": {"pass": passed - ref_passed, "fail": ref_passed - passed},
        }
    direction_summary = {
        direction: group_summary([lid for lid, link in links.items() if link["meta"]["direction"] == direction])
        for direction in sorted({link["meta"]["direction"] for link in links.values()})
    }
    if csv_path is not None:
        _write_csv(csv_path, archive_path, rows_out)
    return {
        "schema": SCHEMA, "score_schema": SCORE_SCHEMA,
        "scope": {"datasets": {ds: SAMPLE_COUNTS[ds] for ds in DATASETS}, "threshold": THRESHOLD,
                  "p95_quantile": P95_QUANTILE,
                  "pass_rule": "per-channel max_abs_error <= threshold inclusive on raw unrounded cell mean_rgb",
                  "no_clamping": True, "no_bypass_subtraction": True},
        "links": totals["links"], "both_pass": totals["both_pass"],
        "failed_both": totals["failed_both"], "failed_any": totals["failed_any"],
        "reference": {key: totals["reference"][key] for key in ("links", "both_pass", "failed_both", "failed_any")},
        "delta": {key: totals["delta"][key] for key in ("links", "both_pass", "failed_both", "failed_any")},
        "datasets": dataset_summary, "directions": direction_summary,
        "max_metric_abs_delta": max_delta, "reference_match": True, "csv_written": csv_path is not None,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="python -B -m cc_lab.replay",
        description="Recompute raw-cell metrics for planned production links and compare to reference.",
    )
    parser.add_argument("--archive", default=".local/archive", help="Read-only archive root (default: .local/archive)")
    parser.add_argument("--csv", default=None, help="Optional CSV output path (for example outputs/replay.csv)")
    parser.add_argument("--renderman", action="store_true",
                        help="Append an independent RenderMan real Maya 2027 validation/cross-render replay section; historical 152-link fields stay unchanged")
    args = parser.parse_args(argv)
    try:
        summary = replay(args.archive, args.csv, expected_links=152, expected_both_pass=104, expected_fail=48)
        if args.renderman:
            from cc_lab.renderman_validation import (
                RendermanValidationError, validate_renderman_data)
            try:
                summary["renderman_validation"] = validate_renderman_data()
            except RendermanValidationError as exc:
                raise ReplayError("renderman validation: %s" % exc) from None
    except (ReplayError, ScoreError) as exc:
        print(f"cc_lab.replay: error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(summary, ensure_ascii=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
