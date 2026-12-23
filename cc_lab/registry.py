"""Configuration registry for Maya color-correction renderers.

The registry is loaded from ``config/renderers.json`` (overridable with the
``CC_LAB_RENDERERS_CONFIG`` environment variable for local deployments and
tests).  Each renderer is described by a separate JSON spec.  This module is
pure stdlib and never imports Maya; adapter and model modules are resolved
lazily through importable module references declared in the JSON specs.
"""

from __future__ import annotations

import copy
import importlib
import json
import math
import os
import re
from pathlib import Path

SCHEMA_REGISTRY = "maya_cc_renderer_registry_v1"
SCHEMA_RENDERER = "maya_cc_renderer_spec_v1"
CONFIG_ENV = "CC_LAB_RENDERERS_CONFIG"
CAPABILITIES = ("render", "predict", "replay", "evidence")
RESERVED_RENDERER_IDS = frozenset(("all",))

_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")
_ID_RULE = "[a-z0-9][a-z0-9_.-]{0,63}"
_CASE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_MODULE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$")
_RENDER_STR_FIELDS = (
    "plugin", "cc_node", "material_node", "cc_input", "cc_output",
    "material_input", "material_output", "matched_semantics",
)
_RENDER_ALLOWED = {
    "schema", "id", "display_name", "description", "capabilities", "alpha",
    "plugin", "cc_node", "material_node", "cc_input", "cc_output",
    "material_input", "material_output", "mode_priority", "neutral", "probe",
    "matched_semantics", "experiment", "cases_file", "model", "adapter",
    "native_export",
}


class RegistryError(ValueError):
    """Invalid registry configuration or unresolved registration."""


def repo_root():
    return Path(__file__).resolve().parents[1]


def default_config_path():
    override = os.environ.get(CONFIG_ENV)
    if override:
        return Path(override).expanduser().resolve()
    return (repo_root() / "config" / "renderers.json").resolve()


def _reject_constant(token):
    raise RegistryError("non-finite JSON constant not allowed: %s" % token)


def _unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise RegistryError("duplicate JSON key: %r" % (key,))
        obj[key] = value
    return obj


def _load_json_strict(path, where):
    try:
        raw = Path(path).read_bytes()
    except OSError as exc:
        raise RegistryError("cannot read %s: %s" % (where, exc)) from None
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise RegistryError("%s is not UTF-8: %s" % (where, exc)) from None
    try:
        return json.loads(
            text, object_pairs_hook=_unique_object,
            parse_constant=_reject_constant)
    except RegistryError:
        raise
    except (json.JSONDecodeError, ValueError) as exc:
        raise RegistryError("malformed JSON in %s: %s" % (where, exc)) from None


def _require_str(value, where, allow_empty=False):
    if not isinstance(value, str) or (not allow_empty and not value):
        raise RegistryError("%s must be a non-empty string" % where)
    if "\x00" in value:
        raise RegistryError("%s contains NUL" % where)
    return value


def _require_bool(value, where):
    if not isinstance(value, bool):
        raise RegistryError("%s must be a boolean" % where)
    return value


def _require_number(value, where):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise RegistryError("%s must be a number" % where)
    number = float(value)
    if not math.isfinite(number):
        raise RegistryError("%s must be finite" % where)
    return value


def _require_positive_int(value, where):
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise RegistryError("%s must be a positive integer" % where)
    return value


def _validate_native_value(value, where):
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        if "\x00" in value:
            raise RegistryError("%s contains NUL" % where)
        return value
    if isinstance(value, (int, float)):
        return _require_number(value, where)
    if isinstance(value, list):
        if len(value) not in (2, 3, 4):
            raise RegistryError("%s tuple must have 2-4 numeric entries" % where)
        out = []
        for index, item in enumerate(value):
            if isinstance(item, bool) or not isinstance(item, (int, float)):
                raise RegistryError("%s[%d] must be numeric" % (where, index))
            out.append(_require_number(item, "%s[%d]" % (where, index)))
        return out
    raise RegistryError("%s unsupported value type: %s" % (
        where, type(value).__name__))


def _validate_attrs(value, where):
    if not isinstance(value, dict) or not value:
        raise RegistryError("%s must be a non-empty object" % where)
    out = {}
    for name, item in value.items():
        if not isinstance(name, str) or not name or "\x00" in name:
            raise RegistryError("%s attribute name must be non-empty" % where)
        out[name] = _validate_native_value(item, "%s.%s" % (where, name))
    return out


def _validate_module_ref(value, where, require_function=False):
    if not isinstance(value, dict):
        raise RegistryError("%s must be an object" % where)
    allowed = {"module", "function"} if require_function else {"module"}
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise RegistryError("%s has unknown field(s): %r" % (where, unknown))
    if "module" not in value:
        raise RegistryError("%s.module is required" % where)
    module = _require_str(value["module"], "%s.module" % where)
    if _MODULE_RE.fullmatch(module) is None:
        raise RegistryError("%s.module is not a dotted module name: %r" % (
            where, module))
    out = {"module": module}
    if require_function:
        function = value.get("function", "predict")
        function = _require_str(function, "%s.function" % where)
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", function):
            raise RegistryError("%s.function is not a function name: %r" % (
                where, function))
        out["function"] = function
    return out


def _resolve_relative(base, raw, where):
    if not isinstance(raw, str) or not raw or "\x00" in raw:
        raise RegistryError("%s must be a non-empty relative path" % where)
    if raw.startswith(("/", "\\")) or "\\" in raw or (
            len(raw) >= 2 and raw[1] == ":"):
        raise RegistryError("%s must be a portable relative POSIX path: %r" % (
            where, raw))
    parts = raw.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise RegistryError("%s contains an unsafe or empty path segment: %r" % (
            where, raw))
    base_path = Path(base).resolve()
    target = base_path.joinpath(*parts).resolve()
    try:
        target.relative_to(base_path)
    except ValueError:
        raise RegistryError("%s escapes its allowed root: %r" % (
            where, raw)) from None
    return target


def _validate_capabilities(value, where):
    if not isinstance(value, dict):
        raise RegistryError("%s must be an object" % where)
    unknown = sorted(set(value) - set(CAPABILITIES))
    if unknown:
        raise RegistryError("%s has unknown capability(ies): %r" % (
            where, unknown))
    caps = {name: False for name in CAPABILITIES}
    for name, flag in value.items():
        caps[name] = _require_bool(flag, "%s.%s" % (where, name))
    if not any(caps.values()):
        raise RegistryError("%s must enable at least one capability" % where)
    return caps


def _validate_alpha(value, where):
    if not isinstance(value, dict):
        raise RegistryError("%s must be an object" % where)
    unknown = sorted(set(value) - {"supported", "default"})
    if unknown:
        raise RegistryError("%s has unknown field(s): %r" % (where, unknown))
    if "supported" not in value:
        raise RegistryError("%s.supported is required" % where)
    supported = _require_bool(value["supported"], "%s.supported" % where)
    out = {"supported": supported}
    if "default" in value:
        out["default"] = _require_str(value["default"], "%s.default" % where)
    return out


def _validate_experiment(value, where):
    if not isinstance(value, dict) or set(value) != {"cases"}:
        raise RegistryError("%s must contain exactly a cases list" % where)
    cases = value["cases"]
    if not isinstance(cases, list) or len(cases) != 3:
        raise RegistryError(
            "%s.cases must list exactly bypass, neutral and probe cases" % where)
    kinds, ids = [], set()
    out = []
    expected_roles = {"bypass": "control", "neutral": "control", "probe": "probe"}
    for index, item in enumerate(cases):
        item_where = "%s.cases[%d]" % (where, index)
        if not isinstance(item, dict) or set(item) != {
                "id", "kind", "role", "note"}:
            raise RegistryError(
                "%s must have exactly id, kind, role and note" % item_where)
        case_id = _require_str(item["id"], "%s.id" % item_where)
        if _CASE_ID_RE.fullmatch(case_id) is None:
            raise RegistryError("%s.id does not match %s" % (
                item_where, _CASE_ID_RE.pattern))
        if case_id in ids:
            raise RegistryError("%s duplicate case id: %s" % (where, case_id))
        ids.add(case_id)
        kind = _require_str(item["kind"], "%s.kind" % item_where)
        if kind not in expected_roles:
            raise RegistryError(
                "%s.kind must be one of bypass, neutral, probe" % item_where)
        kinds.append(kind)
        role = _require_str(item["role"], "%s.role" % item_where)
        if role != expected_roles[kind]:
            raise RegistryError("%s.role must be %r for kind %r" % (
                item_where, expected_roles[kind], kind))
        note = _require_str(item["note"], "%s.note" % item_where)
        out.append({"id": case_id, "kind": kind, "role": role, "note": note})
    if sorted(kinds) != ["bypass", "neutral", "probe"]:
        raise RegistryError(
            "%s.cases must contain each of bypass, neutral and probe once" % where)
    return {"cases": out}


def _validate_renderer(raw, expected_id, config_root, config_dir, path):
    where = "renderer %r" % expected_id
    if not isinstance(raw, dict):
        raise RegistryError("%s config must be an object" % where)
    unknown = sorted(set(raw) - _RENDER_ALLOWED)
    if unknown:
        raise RegistryError("%s has unknown field(s): %r" % (where, unknown))
    if raw.get("schema") != SCHEMA_RENDERER:
        raise RegistryError("%s.schema must be %s" % (where, SCHEMA_RENDERER))
    rid = _require_str(raw.get("id"), "%s.id" % where)
    if _ID_RE.fullmatch(rid) is None:
        raise RegistryError(
            "%s.id must be lowercase and match %s: %r" % (
                where, _ID_RULE, rid))
    if rid in RESERVED_RENDERER_IDS:
        raise RegistryError(
            "%s.id %r is reserved for the CLI --renderer all target" % (
                where, rid))
    if rid != expected_id:
        raise RegistryError(
            "%s.id must match registry key %r" % (where, expected_id))
    display_name = raw.get("display_name", rid)
    display_name = _require_str(display_name, "%s.display_name" % where)
    capabilities = _validate_capabilities(
        raw.get("capabilities"), "%s.capabilities" % where)
    alpha = _validate_alpha(raw.get("alpha"), "%s.alpha" % where)

    record = {
        "spec": {
            "id": rid,
            "display_name": display_name,
            "capabilities": capabilities,
            "alpha": alpha,
        },
        "adapter_module": None,
        "model_module": None,
        "model_function": None,
        "cases_path": None,
        "native_attribute_count": None,
    }
    if "description" in raw:
        record["spec"]["description"] = _require_str(
            raw["description"], "%s.description" % where, allow_empty=True)

    if capabilities["render"]:
        for field in _RENDER_STR_FIELDS:
            record["spec"][field] = _require_str(
                raw.get(field), "%s.%s" % (where, field))
        mode_priority = raw.get("mode_priority")
        if not isinstance(mode_priority, list):
            raise RegistryError("%s.mode_priority must be a list" % where)
        clean_priority = []
        for index, name in enumerate(mode_priority):
            clean_priority.append(_require_str(
                name, "%s.mode_priority[%d]" % (where, index)))
        if len(set(clean_priority)) != len(clean_priority):
            raise RegistryError("%s.mode_priority has duplicates" % where)
        record["spec"]["mode_priority"] = tuple(clean_priority)
        record["spec"]["neutral"] = _validate_attrs(
            raw.get("neutral"), "%s.neutral" % where)
        record["spec"]["probe"] = _validate_attrs(
            raw.get("probe"), "%s.probe" % where)
        record["spec"]["experiment"] = _validate_experiment(
            raw.get("experiment"), "%s.experiment" % where)
        cases_file = raw.get("cases_file")
        record["cases_path"] = _resolve_relative(
            config_root, cases_file, "%s.cases_file" % where)
        record["spec"]["cases_file"] = cases_file
        record["adapter_module"] = _validate_module_ref(
            raw.get("adapter"), "%s.adapter" % where)["module"]
        record["spec"]["adapter"] = {"module": record["adapter_module"]}
    for field in ("cc_node", "material_node", "cc_input", "cc_output",
                  "material_input", "material_output", "plugin"):
        if field in raw:
            record["spec"][field] = _require_str(
                raw[field], "%s.%s" % (where, field))

    if capabilities["predict"]:
        model = _validate_module_ref(
            raw.get("model"), "%s.model" % where, require_function=True)
        record["model_module"] = model["module"]
        record["model_function"] = model["function"]
        record["spec"]["model"] = {"module": model["module"], "function":
                                   model["function"]}
    elif "model" in raw:
        model = _validate_module_ref(
            raw["model"], "%s.model" % where, require_function=True)
        record["spec"]["model"] = model

    if capabilities["evidence"]:
        if not record["spec"].get("cc_node"):
            raise RegistryError(
                "%s must declare cc_node when evidence capability is enabled"
                % where)
        native_export = raw.get("native_export")
        if not isinstance(native_export, dict) or set(native_export) != {
                "attribute_count"}:
            raise RegistryError(
                "%s.native_export must contain exactly attribute_count" % where)
        count = _require_positive_int(
            native_export["attribute_count"],
            "%s.native_export.attribute_count" % where)
        record["native_attribute_count"] = count
        record["spec"]["native_export"] = {"attribute_count": count}
    elif "native_export" in raw:
        if not isinstance(raw["native_export"], dict):
            raise RegistryError(
                "%s.native_export must be an object" % where)
    return record


class Registry:
    """Loaded renderer configuration with capability and extension queries."""

    def __init__(self, config_path, config_root, render_data_dir, order, records):
        self.config_path = Path(config_path).resolve()
        self.root_dir = Path(config_root).resolve()
        self.render_data_dir_path = Path(render_data_dir).resolve()
        self._order = tuple(order)
        self._records = records

    def ids(self):
        return self._order

    def __contains__(self, renderer):
        return renderer in self._records

    def _record(self, renderer, capability=None):
        if not isinstance(renderer, str) or renderer not in self._records:
            raise RegistryError("unknown renderer: %r" % (renderer,))
        if capability is not None and not self.has_capability(
                renderer, capability):
            raise RegistryError(
                "renderer %r does not declare capability %r" % (
                    renderer, capability))
        return self._records[renderer]

    def spec(self, renderer):
        """Return a defensive copy of the normalized renderer spec."""
        return copy.deepcopy(self._record(renderer)["spec"])

    def capabilities(self, renderer):
        return dict(self._record(renderer)["spec"]["capabilities"])

    def has_capability(self, renderer, capability):
        if capability not in CAPABILITIES:
            raise RegistryError("unknown capability: %r" % (capability,))
        if not isinstance(renderer, str) or renderer not in self._records:
            return False
        return bool(
            self._records[renderer]["spec"]["capabilities"][capability])

    def capability_ids(self, capability):
        if capability not in CAPABILITIES:
            raise RegistryError("unknown capability: %r" % (capability,))
        return tuple(
            rid for rid in self._order
            if self._records[rid]["spec"]["capabilities"][capability])

    def render_ids(self):
        return self.capability_ids("render")

    def predict_ids(self):
        return self.capability_ids("predict")

    def replay_ids(self):
        return self.capability_ids("replay")

    def evidence_ids(self):
        return self.capability_ids("evidence")

    def render_specs(self):
        return {rid: self.spec(rid) for rid in self.render_ids()}

    def render_spec(self, renderer):
        self._record(renderer, "render")
        return self.spec(renderer)

    def render_data_dir(self):
        return self.render_data_dir_path

    def cases_path(self, renderer):
        record = self._record(renderer, "render")
        return record["cases_path"]

    def supports_alpha(self, renderer):
        if not isinstance(renderer, str) or renderer not in self._records:
            return False
        return bool(
            self._records[renderer]["spec"]["alpha"]["supported"])

    def alpha_spec(self, renderer):
        return copy.deepcopy(self._record(renderer)["spec"]["alpha"])

    def model_ref(self, renderer):
        record = self._record(renderer, "predict")
        return {
            "module": record["model_module"],
            "function": record["model_function"],
        }

    def model_function(self, renderer):
        record = self._record(renderer, "predict")
        module_name = record["model_module"]
        function_name = record["model_function"]
        try:
            module = importlib.import_module(module_name)
        except Exception as exc:
            raise RegistryError(
                "cannot import model module %r for renderer %r: %s" % (
                    module_name, renderer, exc)) from None
        function = getattr(module, function_name, None)
        if not callable(function):
            raise RegistryError(
                "model callable %s.%s for renderer %r is missing" % (
                    module_name, function_name, renderer))
        return function

    def adapter_ref(self, renderer):
        record = self._record(renderer, "render")
        return {"module": record["adapter_module"]}

    def adapter(self, renderer):
        record = self._record(renderer, "render")
        module_name = record["adapter_module"]
        try:
            module = importlib.import_module(module_name)
        except Exception as exc:
            raise RegistryError(
                "cannot import Maya adapter module %r for renderer %r: %s" % (
                    module_name, renderer, exc)) from None
        for name in ("create_material", "configure_renderer"):
            if not callable(getattr(module, name, None)):
                raise RegistryError(
                    "Maya adapter %s for renderer %r must define %s()" % (
                        module_name, renderer, name))
        return module

    def native_export(self, renderer):
        record = self._record(renderer, "evidence")
        return {
            "node_type": record["spec"]["cc_node"],
            "attribute_count": record["native_attribute_count"],
        }


def load_registry(config_path=None):
    path = Path(config_path).resolve() if config_path is not None else (
        default_config_path())
    if not path.is_file():
        raise RegistryError("renderer registry config not found: %s" % path)
    config_dir = path.parent
    config_root = config_dir.parent
    doc = _load_json_strict(path, "renderer registry config")
    if not isinstance(doc, dict):
        raise RegistryError("renderer registry root must be an object")
    unknown_top = sorted(set(doc) - {
        "schema", "render_data_dir", "renderers", "description"})
    if unknown_top:
        raise RegistryError(
            "renderer registry has unknown field(s): %r" % (unknown_top,))
    if doc.get("schema") != SCHEMA_REGISTRY:
        raise RegistryError(
            "renderer registry schema must be %s" % SCHEMA_REGISTRY)
    render_data_dir = _resolve_relative(
        config_root, doc.get("render_data_dir", "data/render"),
        "renderer registry render_data_dir")
    renderers = doc.get("renderers")
    if not isinstance(renderers, dict) or not renderers:
        raise RegistryError(
            "renderer registry renderers must be a non-empty object")
    order, records = [], {}
    for key, raw_path in renderers.items():
        if not isinstance(key, str) or _ID_RE.fullmatch(key) is None:
            raise RegistryError(
                "invalid renderer id in registry: %r; lowercase pattern %s required"
                % (key, _ID_RULE))
        if key in RESERVED_RENDERER_IDS:
            raise RegistryError(
                "renderer id %r is reserved for the CLI --renderer all target"
                % key)
        config_file = _resolve_relative(
            config_dir, raw_path, "renderer %r config path" % key)
        raw = _load_json_strict(config_file, "renderer config for %r" % key)
        records[key] = _validate_renderer(
            raw, key, config_root, config_dir, config_file)
        order.append(key)
    return Registry(path, config_root, render_data_dir, order, records)


_REGISTRY_CACHE = {}


def get_registry():
    path = default_config_path()
    key = str(path)
    cached = _REGISTRY_CACHE.get(key)
    if cached is not None:
        return cached
    registry = load_registry(path)
    _REGISTRY_CACHE[key] = registry
    return registry


def clear_cache():
    """Drop cached registries; intended for local tests and configuration reloads."""
    _REGISTRY_CACHE.clear()
