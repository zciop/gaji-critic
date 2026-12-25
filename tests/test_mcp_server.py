"""MCP server contract: tool schemas, lean JSON output, optional SDK build and stdio handshake."""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import select
import subprocess
import sys
import time
from pathlib import Path

import pytest

from gaji_critic import __version__, mcp_server

ROOT = Path(__file__).resolve().parents[1]
GOOD = ROOT / "examples" / "good-editorial" / "index.html"
SLOPPY = ROOT / "examples" / "sloppy-dashboard" / "index.html"


# ---------------------------------------------------------------------------
# Direct tool function schemas (no mcp SDK needed)
# ---------------------------------------------------------------------------


def test_tool_function_signatures_match_contract():
    audit_sig = inspect.signature(mcp_server.audit_ui)
    assert list(audit_sig.parameters) == ["target", "viewports", "static", "preset"]
    assert audit_sig.parameters["viewports"].default is None  # None -> [390, 1280]
    assert audit_sig.parameters["static"].default is False
    assert audit_sig.parameters["preset"].default == "gaji-studio"

    compare_sig = inspect.signature(mcp_server.compare_ui)
    assert list(compare_sig.parameters) == ["before", "after", "locked_selectors", "viewports", "static", "preset"]
    assert compare_sig.parameters["locked_selectors"].default is None  # None -> [] -> G3 unverified
    assert compare_sig.parameters["viewports"].default is None
    assert compare_sig.parameters["static"].default is False
    assert compare_sig.parameters["preset"].default == "gaji-studio"
    assert "compare" in (mcp_server.compare_ui.__doc__ or "").lower()


def test_audit_ui_good_leads_with_lean_structured_json():
    res = mcp_server.audit_ui(str(GOOD), viewports=[390, 1280], static=True)
    assert res["mode"] == "static"
    assert res["score"]["deterministic_earned"] == 59.0
    assert res["score"]["deterministic_max"] == 59
    assert res["score"]["unmeasured_points"] == 41
    assert res["score"]["unmeasured_status"].startswith("unmeasured")
    assert res["passed"] is True and res["exit_code"] == 0
    assert [g["id"] for g in res["gates"]] == ["G1", "G2", "G3", "G4"]
    assert all(c["id"] and c["status"] in ("pass", "fail", "unverified") for g in res["gates"] for c in g["checks"])
    assert res["slop"]["detected_ids"] == []
    assert res["slop"]["total_signals"] == 10
    assert res["slop"]["signals"] == []
    # lean: no full per-rule dump or screenshot payloads
    assert "rules" not in res and "screenshots" not in res and "categories" not in res
    json.dumps(res, ensure_ascii=False)


def test_audit_ui_sloppy_reports_slop_ids_selectors_and_fix_hints():
    res = mcp_server.audit_ui(str(SLOPPY), static=True)
    assert res["passed"] is False and res["exit_code"] == 1
    assert set(res["slop"]["detected_ids"]) == {f"S{i:02d}" for i in range(1, 11)}
    assert len(res["slop"]["signals"]) == 10
    first = res["slop"]["signals"][0]
    assert first["id"] and first["severity"] and first["fix_en"] and first["hits"]
    assert any(h.get("selector") for h in first["hits"])
    assert res["slop"]["selector_hits"] and res["slop"]["selector_hits"][0]["selector"]
    assert res["fix_plan"] and res["fix_plan"][0]["fix_en"] and res["fix_plan"][0]["rule_id"]
    assert res["selector_evidence"] and any(e.get("selector") for e in res["selector_evidence"])
    assert set(res["failed_gates"]) >= {"G1", "G2"}
    json.dumps(res, ensure_ascii=False)


def test_compare_ui_tool_returns_delta_slop_diff_and_g3(tmp_path):
    res = mcp_server.compare_ui(str(SLOPPY), str(GOOD), [], [390, 1280], True)
    assert res["before_score"] == pytest.approx(12.73, abs=0.01)
    assert res["after_score"] == 59.0
    assert res["delta"] == pytest.approx(46.27, abs=0.01)
    assert set(res["slop"]["resolved_ids"]) == {f"S{i:02d}" for i in range(1, 11)}
    assert res["slop"]["new_ids"] == []
    assert res["g3"]["status"] == "unverified"
    assert res["g3"]["violations"] == []
    assert res["edit_accuracy"]["rubric_status"] == "unmeasured"
    assert res["edit_accuracy"]["subjective_feedback_match"]["status"] == "unmeasured"
    assert res["exit_code"] == 0
    json.dumps(res, ensure_ascii=False)

    html = GOOD.read_text(encoding="utf-8")
    before = tmp_path / "before.html"
    after = tmp_path / "after.html"
    before.write_text(html, encoding="utf-8")
    after.write_text(
        html.replace("지음 JIEUM <span>EDITORIAL STUDIO</span>", "지음 JIEUM <span>STUDIO</span>"), encoding="utf-8"
    )
    locked = mcp_server.compare_ui(str(before), str(after), [".wordmark", ".btn-primary"], [390, 1280], True)
    assert locked["g3"]["status"] == "fail"
    assert locked["g3"]["violations"][0]["selector"] == ".wordmark"
    assert any(d["kind"] == "text" for d in locked["g3"]["violations"][0]["diffs"])
    assert locked["exit_code"] == 1


def test_missing_mcp_dependency_message(monkeypatch):
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "mcp" or name.startswith("mcp."):
            raise ImportError("simulated missing mcp package")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    assert mcp_server.mcp_available() is False
    with pytest.raises(RuntimeError) as exc:
        mcp_server.build_server()
    assert "gaji-critic[mcp]" in str(exc.value)
    assert "mcp>=1.30,<3" in str(exc.value)


def test_module_entrypoint_reports_missing_sdk_cleanly():
    if mcp_server.mcp_available():
        pytest.skip("mcp SDK is installed in this interpreter; missing-dependency path not applicable")
    proc = subprocess.run(
        [sys.executable, "-m", "gaji_critic.mcp_server"],
        cwd=str(ROOT),
        env={**os.environ, "PYTHONPATH": str(ROOT / "src") + os.pathsep + os.environ.get("PYTHONPATH", "")},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 1
    assert "gaji-critic[mcp]" in proc.stderr
    assert "Traceback" not in proc.stderr


# ---------------------------------------------------------------------------
# Optional: real SDK build + stdio handshake (runs only when mcp is installed)
# ---------------------------------------------------------------------------


def test_build_server_registers_both_tools():
    if not mcp_server.mcp_available():
        pytest.skip("mcp SDK is not installed")
    server = mcp_server.build_server()
    tools = asyncio.run(server.list_tools())
    by_name = {t.name: t for t in tools}
    assert {"audit_ui", "compare_ui"} <= set(by_name)
    for name in ("audit_ui", "compare_ui"):
        tool = by_name[name]
        schema = getattr(tool, "input_schema", None) or getattr(tool, "inputSchema", None)
        assert "target" in schema["properties"] or "before" in schema["properties"]


def _read_message(proc: subprocess.Popen, timeout: float = 60.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        ready, _, _ = select.select([proc.stdout], [], [], 0.5)
        if not ready:
            continue
        line = proc.stdout.readline()
        if not line:
            return {}
        text = line.decode("utf-8", errors="replace").strip()
        if not text:
            continue
        try:
            return json.loads(text)
        except ValueError:
            continue
    return {}


def test_stdio_handshake_lists_and_calls_tools():
    if not mcp_server.mcp_available():
        pytest.skip("mcp SDK is not installed")

    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    proc = subprocess.Popen(
        [sys.executable, "-m", "gaji_critic.mcp_server"],
        cwd=str(ROOT),
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    def send(obj: dict) -> None:
        assert proc.stdin is not None
        proc.stdin.write((json.dumps(obj) + "\n").encode("utf-8"))
        proc.stdin.flush()

    try:
        send(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "gaji-critic-test", "version": __version__},
                },
            }
        )
        init = _read_message(proc)
        assert init.get("id") == 1 and "result" in init, init
        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        send({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        listed = _read_message(proc)
        names = {t["name"] for t in listed["result"]["tools"]}
        assert names == {"audit_ui", "compare_ui"}

        send(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "audit_ui",
                    "arguments": {
                        "target": "examples/good-editorial/index.html",
                        "viewports": [390, 1280],
                        "static": True,
                    },
                },
            }
        )
        called = _read_message(proc)
        assert "result" in called, called
        payload = json.loads(called["result"]["content"][0]["text"])
        assert payload["score"]["deterministic_earned"] == 59.0
        assert payload["slop"]["detected_ids"] == []
    finally:
        if proc.stdin:
            proc.stdin.close()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        if proc.stderr:
            proc.stderr.close()
