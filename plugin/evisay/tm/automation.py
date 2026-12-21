"""Which tests of a test-management tool are automated: the project's rule (`test_management.sync.automated`), or
the tool's own default when the rule names no field. Readers call `is_automated`; the importer skips what it finds."""
from __future__ import annotations

_MISSING = object()


def _lookup(raw: dict, path: str):
    """`raw[path]`, the path dotted for a nested value (`testType.kind`); a key holding a dot is tried whole first."""
    if path in raw:
        return raw[path]
    value = raw
    for part in path.split("."):
        if not isinstance(value, dict) or part not in value:
            return _MISSING
        value = value[part]
    return value


def _by_rule(raw: dict, rule: dict) -> bool | None:
    value = _lookup(raw, rule["field"])
    if value is _MISSING or value is None:
        return None
    wanted = {str(v).lower() for v in rule.get("values") or []}
    candidates = value if isinstance(value, list) else [value]  # a multi-select matches on any of its values
    return any(str(v).lower() in wanted for v in candidates)


def _xray_default(raw: dict) -> bool:
    test_type = raw.get("testType")
    if isinstance(test_type, dict):
        kind = test_type.get("kind")
        if kind == "Steps":
            return False
        if kind in ("Gherkin", "Unstructured"):
            return True
        test_type = test_type.get("name")
    name = test_type if isinstance(test_type, str) and test_type else "Manual"
    return name.lower() != "manual"


def is_automated(tool: str, raw: dict, rule: dict | None) -> bool | None:
    """True or False when the rule (or the tool's default) decides; None when nothing does, so the reader keeps its
    own logic. A rule with a `field` compares `str(value).lower()` with the rule's values (a bool is "true"/"false",
    a number its digits, so a dropdown's `2` matches the stored "2")."""
    raw = raw if isinstance(raw, dict) else {}
    if rule and rule.get("field"):
        return _by_rule(raw, rule)
    if tool == "allure-testops":
        flag = raw.get("automated")
        return flag if isinstance(flag, bool) else None
    if tool == "xray-cloud":
        return _xray_default(raw)
    if tool == "testrail":
        return True if raw.get("custom_case_is_automated") is True or raw.get("custom_testrail_bdd_scenario") else None
    return None
