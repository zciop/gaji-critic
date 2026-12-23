"""CLI contract: JSON / HTML / Markdown outputs and exit codes."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GOOD = ROOT / "examples" / "good-editorial" / "index.html"
SLOPPY = ROOT / "examples" / "sloppy-dashboard" / "index.html"


def run_cli(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.run(
        [sys.executable, "-m", "gaji_critic.cli", *args],
        cwd=str(cwd or ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )


def test_version():
    proc = run_cli("--version")
    assert proc.returncode == 0
    assert "gaji-critic 0.1.0" in proc.stdout


def test_rubric_summary():
    proc = run_cli("rubric")
    assert proc.returncode == 0
    out = proc.stdout
    assert "deterministic (auto): 59 pts" in out
    assert "manual/VLM (unmeasured): 41 pts" in out
    assert "Slop signals: 10" in out
    assert "G1" in out and "G4" in out

    proc_json = run_cli("rubric", "--json")
    assert proc_json.returncode == 0
    data = json.loads(proc_json.stdout)
    assert data["total_points"] == 100


def test_audit_good_exit_zero_and_writes_all_reports(tmp_path):
    json_out = tmp_path / "good.json"
    html_out = tmp_path / "good.html"
    md_out = tmp_path / "good.md"
    proc = run_cli(
        "audit",
        str(GOOD),
        "--static",
        "--json-out",
        str(json_out),
        "--out",
        str(html_out),
        "--md-out",
        str(md_out),
    )
    assert proc.returncode == 0, proc.stderr
    assert "PASS" in proc.stdout
    assert "Unmeasured (manual/VLM): 41 of 100 rubric points" in proc.stdout
    for p in (json_out, html_out, md_out):
        assert p.exists() and p.stat().st_size > 0

    report = json.loads(json_out.read_text(encoding="utf-8"))
    assert report["mode"] == "static"
    assert report["passed"] is True
    assert report["exit_code"] == 0
    assert report["score"]["deterministic_max"] == 59
    assert report["score"]["deterministic_earned"] >= 55
    assert report["slop"]["detected_count"] == 0
    assert [g["id"] for g in report["gates"]] == ["G1", "G2", "G3", "G4"]

    html_text = html_out.read_text(encoding="utf-8")
    assert "<!doctype html>" in html_text.lower()
    assert "Mandatory gates" in html_text
    assert "AI Slop signals" in html_text
    assert "gaji-critic" in html_text
    assert "viewport" in html_text

    md_text = md_out.read_text(encoding="utf-8")
    assert "# gaji-critic audit" in md_text
    assert "Deterministic score:" in md_text
    assert "Unmeasured: 41 of 100 rubric points" in md_text


def test_audit_sloppy_exit_one(tmp_path):
    json_out = tmp_path / "sloppy.json"
    proc = run_cli("audit", str(SLOPPY), "--static", "--json-out", str(json_out))
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "FAIL" in proc.stdout
    report = json.loads(json_out.read_text(encoding="utf-8"))
    assert report["passed"] is False
    assert report["exit_code"] == 1
    assert report["score"]["deterministic_earned"] <= 30
    assert report["slop"]["detected_count"] == 10
    assert set(report["failed_gates"]) >= {"G1", "G2"}


def test_audit_relative_path_from_another_cwd(tmp_path):
    proc = run_cli("audit", "examples/good-editorial/index.html", "--static", cwd=ROOT)
    assert proc.returncode == 0
    assert "PASS" in proc.stdout


def test_missing_target_returns_two():
    proc = run_cli("audit", "examples/does-not-exist.html", "--static")
    assert proc.returncode == 2
    assert "not found" in proc.stderr


def test_invalid_viewport_is_rejected():
    proc = run_cli("audit", str(GOOD), "--viewports", "abc", "--static")
    assert proc.returncode == 2
    assert "viewport" in proc.stderr.lower()
