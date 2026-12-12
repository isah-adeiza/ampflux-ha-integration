"""Home Assistant Marketplace packaging, CI workflow, and zero-IP-leakage tests."""

from __future__ import annotations

import json
from pathlib import Path

HA_ROOT = Path(__file__).resolve().parents[1]


def test_marketplace_artifacts_and_workflows_exist() -> None:
    for rel in (
        "hacs.json",
        "LICENSE",
        "README.md",
        "CHANGELOG.md",
        ".github/workflows/ci.yml",
        ".github/workflows/release.yml",
        ".github/ISSUE_TEMPLATE/bug_report.yml",
        ".github/ISSUE_TEMPLATE/feature_request.yml",
        "custom_components/ampflux/manifest.json",
        "custom_components/ampflux/strings.json",
        "custom_components/ampflux/translations/en.json",
    ):
        assert (HA_ROOT / rel).is_file(), f"Missing Marketplace file: {rel}"

    ci_yaml = (HA_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "pytest" in ci_yaml
    assert "ruff" in ci_yaml
    assert "mypy" in ci_yaml
    assert "home-assistant/actions/hassfest" in ci_yaml
    assert "hacs/action" in ci_yaml

    readme = (HA_ROOT / "README.md").read_text(encoding="utf-8")
    assert "allowlist" in readme.lower()
    assert "failsafe" in readme.lower()
    assert "6-digit" in readme.lower()

    manifest = json.loads(
        (HA_ROOT / "custom_components" / "ampflux" / "manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["version"] == "0.1.0"
    assert manifest["requirements"] == []


def test_zero_ip_leakage_across_entire_ha_package_tree() -> None:
    forbidden_dirs = {
        "hal",
        "optimizer",
        "licensing",
        "tunnel",
        "ota",
        "ampflux_edge",
        "ampflux_cloud",
    }
    for path in HA_ROOT.rglob("*"):
        if path.is_dir():
            assert path.name not in forbidden_dirs, f"Forbidden directory leaked: {path}"
    for py_file in (HA_ROOT / "custom_components" / "ampflux").glob("*.py"):
        text = py_file.read_text(encoding="utf-8")
        for token in ("ampflux_edge", "ampflux_cloud", "pymodbus", "hass.data"):
            assert token not in text, f"Forbidden reference {token!r} found in {py_file.name}"
