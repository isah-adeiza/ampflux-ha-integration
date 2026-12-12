"""Manifest, translations, HACS schema, and architectural boundary tests."""

from __future__ import annotations

import ast
import json
from pathlib import Path

HA_ROOT = Path(__file__).resolve().parents[1]
COMP_DIR = HA_ROOT / "custom_components" / "ampflux"


def test_hacs_and_manifest_schemas() -> None:
    hacs = json.loads((HA_ROOT / "hacs.json").read_text(encoding="utf-8"))
    assert hacs["name"] == "AmpFlux"
    assert hacs["homeassistant"] == "2026.11.0"
    assert hacs["render_readme"] is True

    manifest = json.loads((COMP_DIR / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["domain"] == "ampflux"
    assert manifest["name"] == "AmpFlux"
    assert manifest["iot_class"] == "local_push"
    assert manifest["config_flow"] is True
    assert manifest["requirements"] == []
    assert manifest["zeroconf"] == [{"type": "_ampflux._tcp.local."}]
    assert manifest["codeowners"] == ["@isah-adeiza"]
    assert manifest["documentation"] == "https://github.com/isah-adeiza/ampflux-ha-integration"
    assert (
        manifest["issue_tracker"]
        == "https://github.com/isah-adeiza/ampflux-ha-integration/issues"
    )


def test_strings_and_english_translations_match_and_have_data_descriptions() -> None:
    strings = json.loads((COMP_DIR / "strings.json").read_text(encoding="utf-8"))
    en = json.loads((COMP_DIR / "translations" / "en.json").read_text(encoding="utf-8"))
    assert strings == en

    for step_id, step in strings["config"]["step"].items():
        data_keys = set(step["data"].keys())
        desc_keys = set(step["data_description"].keys())
        assert data_keys == desc_keys, f"Mismatch in config.step.{step_id} data_description"

    init_step = strings["options"]["step"]["init"]
    assert set(init_step["data"].keys()) == set(init_step["data_description"].keys())


def test_strict_ip_separation_and_no_hass_data_usage() -> None:
    forbidden_imports = {"ampflux_edge", "ampflux_cloud", "pydantic"}
    for py_file in sorted(COMP_DIR.glob("*.py")):
        source = py_file.read_text(encoding="utf-8")
        assert "hass.data" not in source, f"Forbidden hass.data usage in {py_file.name}"

        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".", 1)[0]
                    assert top not in forbidden_imports, f"Forbidden import {top} in {py_file.name}"
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                top = node.module.split(".", 1)[0]
                assert top not in forbidden_imports, f"Forbidden import {top} in {py_file.name}"
