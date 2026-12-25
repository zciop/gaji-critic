"""gaji-studio preset layer (P-01..P-06): loader, detectors, CLI/MCP/report contracts.

The DOM detectors are unit-tested with synthetic ``StyledNode`` snapshots so they run
without a browser; the shipped HTML fixtures are audited in real Chromium when
Playwright is installed (skipped otherwise).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from gaji_critic import mcp_server
from gaji_critic import preset as preset_mod
from gaji_critic.audit_dom import playwright_available
from gaji_critic.audit_html import StyledNode, audit_html_file, audit_html_source
from gaji_critic.preset import (
    UnknownPresetError,
    apply_strict_preset,
    compact_preset,
    diff_preset_results,
    list_presets,
    load_preset,
)
from gaji_critic.scorer import score_findings

ROOT = Path(__file__).resolve().parents[1]
GOOD = ROOT / "examples" / "good-editorial" / "index.html"
SLOPPY = ROOT / "examples" / "sloppy-dashboard" / "index.html"
SAMPLES = ROOT / "examples" / "preset-samples"

DOM_OK = playwright_available()


def run_cli(*args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.run(
        [sys.executable, "-m", "gaji_critic.cli", *args],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )


def node(
    idx: int,
    tag: str,
    *,
    parent: int | None = None,
    classes: tuple[str, ...] = (),
    attrs: dict | None = None,
    style: dict | None = None,
    own_text: str = "",
    text: str | None = None,
    rect: dict | None = None,
    extra: dict | None = None,
    hidden: bool = False,
) -> StyledNode:
    sel = tag + "".join("." + c for c in classes)
    return StyledNode(
        index=idx,
        parent=parent,
        tag=tag,
        attrs=dict(attrs or {}),
        classes=list(classes),
        selector=sel,
        style=dict(style or {}),
        own_text=own_text,
        text=own_text if text is None else text,
        depth=0,
        hidden=hidden,
        rect=rect,
        extra=dict(extra or {}),
    )


def _rect(x: float = 0, y: float = 0, w: float = 300, h: float = 100) -> dict:
    return {"x": x, "y": y, "w": w, "h": h}


# ---------------------------------------------------------------------------
# Preset definition
# ---------------------------------------------------------------------------


def test_bundled_preset_lists_six_checks():
    presets = list_presets()
    assert [p["id"] for p in presets] == ["gaji-studio"]
    preset = load_preset("gaji-studio")
    assert preset["rubric_ref"] == "gaji-critic-rubric-v1"
    assert [c["id"] for c in preset["checks"]] == ["P-01", "P-02", "P-03", "P-04", "P-05", "P-06"]
    keys = {c["id"]: c["key"] for c in preset["checks"]}
    assert keys == {
        "P-01": "accent_stripe",
        "P-02": "redundant_radio",
        "P-03": "native_file_input",
        "P-04": "card_padding_symmetry",
        "P-05": "single_char_wrap_390",
        "P-06": "chip_text_clipping",
    }
    for c in preset["checks"]:
        assert c["title_en"] and c["fix_en"] and c["severity"] in ("medium", "high")
    # DOM-only checks must not advertise a static heuristic
    for c in preset["checks"]:
        if c["id"] in ("P-04", "P-05", "P-06"):
            assert c["modes"] == ["dom"]
        else:
            assert "static-heuristic" in c["modes"]


def test_unknown_preset_is_rejected():
    with pytest.raises(UnknownPresetError):
        load_preset("no-such-preset")
    with pytest.raises(UnknownPresetError):
        load_preset("../v1")


def test_preset_never_changes_rubric_score_or_slop():
    findings = audit_html_file(GOOD)
    plain = score_findings(findings, target=str(GOOD), mode="static", viewports=[])
    with_preset = score_findings(findings, target=str(GOOD), mode="static", viewports=[], preset="gaji-studio")
    assert "preset" not in plain
    assert with_preset["score"] == plain["score"]
    assert with_preset["slop"]["detected_ids"] == plain["slop"]["detected_ids"]
    assert with_preset["exit_code"] == plain["exit_code"]
    assert with_preset["preset"]["advisory"] is True
    assert with_preset["preset"]["strict"] is False


# ---------------------------------------------------------------------------
# Static-mode heuristics (no browser)
# ---------------------------------------------------------------------------


def _static_report(rel: str) -> dict:
    p = SAMPLES / rel / "index.html"
    findings = audit_html_source(p.read_text(encoding="utf-8"), target=str(p))
    return score_findings(findings, target=str(p), mode="static", viewports=[], preset="gaji-studio")


def _check(report: dict, check_id: str) -> dict:
    return next(c for c in report["preset"]["checks"] if c["id"] == check_id)


def test_static_heuristics_p01_p02_p03():
    p01_fail = _static_report("p01-stripe-fail")
    assert _check(p01_fail, "P-01")["status"] == "fail"
    assert _check(p01_fail, "P-01")["mode"] == "static-heuristic"
    assert any(h["selector"] == "section.verdict" for h in _check(p01_fail, "P-01")["hits"])
    assert p01_fail["preset"]["status"] == "fail"

    p01_pass = _static_report("p01-stripe-pass")
    assert _check(p01_pass, "P-01")["status"] == "pass"
    assert p01_pass["preset"]["status"] == "partial"

    p02_fail = _static_report("p02-radio-card-fail")
    assert _check(p02_fail, "P-02")["status"] == "fail"
    assert _check(_static_report("p02-radio-form-pass"), "P-02")["status"] == "pass"

    p03_fail = _static_report("p03-file-raw-fail")
    assert _check(p03_fail, "P-03")["status"] == "fail"
    assert _check(_static_report("p03-file-custom-pass"), "P-03")["status"] == "pass"


def test_static_mode_keeps_dom_only_checks_unverified():
    report = _static_report("p06-chip-clip-fail")
    for cid in ("P-04", "P-05", "P-06"):
        c = _check(report, cid)
        assert c["status"] == "unverified", cid
        assert c["mode"] == "unverified"
        assert "DOM-only" in c.get("message", "")
    # never reported as pass in static mode
    assert report["preset"]["fail_count"] == 0
    assert report["preset"]["unverified_count"] == 3
    assert report["preset"]["status"] == "partial"


# ---------------------------------------------------------------------------
# DOM detectors with synthetic StyledNode snapshots
# ---------------------------------------------------------------------------


def test_p01_dom_border_inset_and_pseudo_rules():
    base = {"border-top-style": "none", "border-right-style": "none", "border-bottom-style": "none", "border-left-style": "none"}
    stripe = node(
        0, "section", classes=("verdict",), style={**base, "border-left-style": "solid", "border-left-width": "4px", "border-left-color": "rgb(109, 40, 217)"}, rect=_rect()
    )
    uniform = node(
        1, "section", classes=("framed",), style={**base, "border-top-style": "solid", "border-right-style": "solid", "border-bottom-style": "solid", "border-left-style": "solid", "border-top-width": "2px", "border-right-width": "2px", "border-bottom-width": "2px", "border-left-width": "2px", "border-top-color": "rgb(109, 40, 217)", "border-left-color": "rgb(109, 40, 217)", "border-right-color": "rgb(109, 40, 217)", "border-bottom-color": "rgb(109, 40, 217)"}, rect=_rect()
    )
    neutral = node(
        2, "section", classes=("gray",), style={**base, "border-left-style": "solid", "border-left-width": "4px", "border-left-color": "rgb(60, 60, 60)"}, rect=_rect()
    )
    circle = node(
        3, "span", classes=("thumb",), style={**base, "border-top-style": "solid", "border-right-style": "solid", "border-bottom-style": "solid", "border-left-style": "solid", "border-top-width": "2px", "border-right-width": "2px", "border-bottom-width": "2px", "border-left-width": "2px", "border-top-color": "rgb(109, 40, 217)", "border-right-color": "rgb(109, 40, 217)", "border-bottom-color": "rgb(109, 40, 217)", "border-left-color": "rgb(109, 40, 217)", "border-radius": "50%"}, rect=_rect(0, 0, 20, 20)
    )
    shadow = node(
        4, "div", classes=("banner",), style={"box-shadow": "rgb(184, 67, 42) 3px 0px 0px 0px inset"}, rect=_rect()
    )
    pseudo = node(
        5, "div", classes=("bar",), rect=_rect(), extra={"pseudo": {"before": {"content": '""', "width": "4px", "height": "32px", "backgroundColor": "rgb(37, 99, 235)"}}}
    )
    hits = preset_mod.detect_accent_stripe_dom([stripe, uniform, neutral, circle, shadow, pseudo], 390)
    selectors = {h["selector"] for h in hits}
    assert selectors == {"section.verdict", "div.banner", "div.bar::before"}
    ev = next(h for h in hits if h["selector"] == "section.verdict")["evidence"]
    assert ev["side"] == "left" and ev["width"] == 4.0 and ev["chroma"] > 12


def test_p02_dom_radio_in_clickable_card_and_marker():
    card_style = {"background-color": "rgb(255, 255, 255)", "border-radius": "12px"}
    card = node(0, "label", classes=("option-card",), style=card_style, text="새 RAG 만들기", rect=_rect(0, 0, 400, 80))
    radio = node(1, "input", parent=0, attrs={"type": "radio", "name": "mode"}, style={"opacity": "0"}, rect=_rect(20, 28, 13, 13))
    dot = node(2, "span", parent=0, classes=("dot",), style={"border-radius": "50%", "background-color": "rgba(0, 0, 0, 0)", "border-top-style": "solid", "border-right-style": "solid", "border-bottom-style": "solid", "border-left-style": "solid", "border-top-width": "2px", "border-right-width": "2px", "border-bottom-width": "2px", "border-left-width": "2px"}, rect=_rect(36, 30, 22, 22))
    plain_group = node(5, "fieldset", classes=(), style={"border-radius": "0px"}, text="요금제 베이직 프로", rect=_rect(0, 200, 500, 120))
    plain_label = node(6, "label", parent=5, classes=("form-row",), text="베이직", rect=_rect(10, 230, 480, 30))
    plain_radio = node(7, "input", parent=6, attrs={"type": "radio", "name": "plan"}, rect=_rect(14, 236, 13, 13))
    hits = preset_mod.detect_redundant_radio_dom([card, radio, dot, plain_group, plain_label, plain_radio], 390)
    by_sel = {}
    for h in hits:
        by_sel.setdefault(h["selector"], []).append(h)
    assert "input" in by_sel and "label.option-card" in by_sel["input"][0]["message"]
    assert "span.dot" in by_sel
    # the plain fieldset form must not be flagged
    assert not any(h["selector"] == "input" and "option-card" not in h["message"] for h in hits)
    assert len(by_sel["input"]) == 1


def test_p03_dom_visible_vs_hidden_file_input():
    visible = node(0, "input", attrs={"type": "file", "id": "upload"}, style={"display": "inline-block", "visibility": "visible", "opacity": "1", "position": "static"}, rect=_rect(10, 40, 240, 24))
    sr_only = node(1, "input", classes=("sr-only",), attrs={"type": "file"}, style={"position": "absolute", "opacity": "1"}, rect=_rect(0, 0, 1, 1))
    transparent = node(2, "input", attrs={"type": "file"}, style={"opacity": "0", "display": "inline-block"}, rect=_rect(10, 40, 240, 24))
    hidden = node(3, "input", attrs={"type": "file"}, style={"display": "none"}, rect=_rect(0, 0, 0, 0), hidden=True)
    offscreen = node(4, "input", attrs={"type": "file"}, style={"opacity": "1", "display": "inline-block"}, rect=_rect(-9999, 0, 240, 24))
    hits = preset_mod.detect_native_file_input_dom([visible, sr_only, transparent, hidden, offscreen], 390)
    assert len(hits) == 1
    assert hits[0]["selector"] == "input"
    assert hits[0]["evidence"]["rect"]["w"] == 240
    assert hits[0]["evidence"]["opacity"] == 1.0


def _card_nodes(asym: bool) -> list[StyledNode]:
    pad_bottom = "28px" if asym else "20px"
    card = node(
        0, "section", classes=("card",), attrs={"aria-expanded": "false"},
        style={"background-color": "rgb(250, 247, 241)", "border-radius": "12px", "padding-top": "20px", "padding-bottom": pad_bottom, "border-top-style": "solid", "border-bottom-style": "solid", "border-top-width": "1px", "border-bottom-width": "1px"},
        text="사용자 채점 기준 대조 펼치기 본문", rect=_rect(0, 0, 400, 126 if asym else 102),
    )
    head_h = 32 if asym else 24
    head = node(1, "div", parent=0, classes=("card-head",), style={"position": "static"}, text="사용자 채점 기준 대조 펼치기", rect=_rect(1, 21, 398, head_h))
    title = node(2, "span", parent=1, classes=("card-title",), own_text="사용자 채점 기준 대조", rect=_rect(21, 21, 200, head_h))
    btn = node(3, "button", parent=1, classes=("icon-btn",), text="펼치기", rect=_rect(340, 21, 48, 24))
    body = node(4, "p", parent=0, classes=("card-body",), own_text="접힌 카드의 하단 여백", style={"margin-bottom": "8px" if asym else "0px"}, rect=_rect(21, 21 + head_h + 12, 358, 24))
    return [card, head, title, btn, body]


def test_p04_dom_card_padding_symmetry():
    bad_hits = preset_mod.detect_card_padding_symmetry_dom(_card_nodes(asym=True), 390)
    kinds = {h["evidence"]["kind"] for h in bad_hits}
    assert {"padding_asymmetry", "vertical_gap_asymmetry", "last_child_margin_bottom", "header_center_offset"} <= kinds
    good_hits = preset_mod.detect_card_padding_symmetry_dom(_card_nodes(asym=False), 390)
    assert good_hits == []


def test_p05_dom_single_char_wrap_only_under_430():
    style = {"font-size": "14px", "word-break": "normal"}
    one_char = node(0, "th", classes=("narrow",), own_text="질문유형", style=style, extra={"textLines": [13, 13, 13, 13]}, rect=_rect(0, 0, 22, 80))
    fine = node(1, "p", own_text="한국어 본문은 어절 단위로 줄바꿈됩니다", style={"font-size": "15px", "word-break": "keep-all"}, extra={"textLines": [210, 180]}, rect=_rect(0, 100, 300, 50))
    narrow_cell = node(2, "td", classes=("narrow",), own_text="사실", style=style, extra={"textLines": [13, 13], "clientWidth": 21}, rect=_rect(0, 200, 22, 40))
    nowrap_cell = node(3, "th", own_text="비고", style={**style, "white-space": "nowrap"}, extra={"textLines": [26], "clientWidth": 46}, rect=_rect(30, 0, 48, 30))
    hits_390 = preset_mod.detect_single_char_wrap_dom([one_char, fine, narrow_cell, nowrap_cell], 390)
    selectors = {h["selector"] for h in hits_390}
    assert selectors == {"th.narrow", "td.narrow"}
    kinds = {h["evidence"]["kind"] for h in hits_390}
    assert kinds == {"single_char_column", "narrow_table_cell"}
    # geometry rules only apply at mobile width (<= 430px)
    assert preset_mod.detect_single_char_wrap_dom([one_char, fine, narrow_cell, nowrap_cell], 768) == []


def test_p06_dom_chip_clipping():
    clipped = node(
        0, "span", classes=("chip",), own_text="Answered without evidence",
        style={"display": "flex", "border-radius": "999px", "padding-right": "10px", "border-left-width": "1px", "border-left-style": "solid", "text-overflow": "ellipsis"},
        extra={"scrollWidth": 149, "clientWidth": 93, "textMaxRight": 140}, rect=_rect(0, 0, 95, 27),
    )
    ok_chip = node(
        1, "span", classes=("chip",), own_text="No evidence",
        style={"display": "flex", "border-radius": "999px", "padding-right": "10px", "border-left-width": "1px", "border-left-style": "solid", "text-overflow": "clip"},
        extra={"scrollWidth": 86, "clientWidth": 86, "textMaxRight": 76}, rect=_rect(0, 40, 88, 27),
    )
    long_text = node(
        2, "p", own_text="한국어 본문은 어절 단위로 줄바꿈되어 모바일에서도 찢어지지 않습니다",
        style={"display": "block", "border-radius": "0px"}, extra={"scrollWidth": 300, "clientWidth": 200, "textMaxRight": 300}, rect=_rect(0, 80, 300, 40),
    )
    hits = preset_mod.detect_chip_text_clipping_dom([clipped, ok_chip, long_text], 1440)
    assert [h["selector"] for h in hits] == ["span.chip"]
    assert hits[0]["evidence"]["scrollWidth"] == 149 and hits[0]["evidence"]["clientWidth"] == 93
    assert "overflow" in hits[0]["message"] and "ellipsis" in hits[0]["message"]


# ---------------------------------------------------------------------------
# Real-Chromium fixture tests (skipped when Playwright is not installed)
# ---------------------------------------------------------------------------

FIXTURES = [
    ("p01-stripe-fail", "P-01", True, (390, 1280)),
    ("p01-stripe-pass", "P-01", False, (390, 1280)),
    ("p02-radio-card-fail", "P-02", True, (390, 1280)),
    ("p02-radio-form-pass", "P-02", False, (390, 1280)),
    ("p03-file-raw-fail", "P-03", True, (390, 1280)),
    ("p03-file-custom-pass", "P-03", False, (390, 1280)),
    ("p04-card-asym-fail", "P-04", True, (390, 1280)),
    ("p04-card-sym-pass", "P-04", False, (390, 1280)),
    ("p05-1char-fail", "P-05", True, (390, 768)),
    ("p05-1char-pass", "P-05", False, (390, 768)),
    ("p06-chip-clip-fail", "P-06", True, (390, 1024, 1440)),
    ("p06-chip-pass", "P-06", False, (390, 1024, 1440)),
]


@pytest.mark.skipif(not DOM_OK, reason="Playwright is not installed")
@pytest.mark.parametrize(("name", "check_id", "should_fail", "viewports"), FIXTURES)
def test_dom_fixture_expected_preset_verdict(name, check_id, should_fail, viewports):
    from gaji_critic.audit_dom import audit_dom

    target = SAMPLES / name / "index.html"
    findings = audit_dom(str(target), viewports=viewports, screenshots=False)
    report = score_findings(
        findings, target=str(target), mode="dom", viewports=list(viewports), preset="gaji-studio"
    )
    check = _check(report, check_id)
    fail_ids = report["preset"]["failed_checks"]
    if should_fail:
        assert check["status"] == "fail", check
        assert check["hit_count"] >= 1 and check["hits"]
        assert check["hits"][0]["selector"] and check["hits"][0]["message"]
        assert check["hits"][0]["fix_hint"]
        assert fail_ids == [check_id], fail_ids
    else:
        assert check["status"] == "pass", check
        assert fail_ids == [], fail_ids
    assert report["preset"]["mode"] == "dom"


@pytest.mark.skipif(not DOM_OK, reason="Playwright is not installed")
def test_dom_preset_on_shipped_examples_regression():
    """v0.1/v0.2 scores stay identical and good-editorial is clean on the preset."""

    from gaji_critic.audit_dom import audit_dom

    good_findings = audit_dom(str(GOOD), viewports=(390, 768, 1280), screenshots=False)
    good = score_findings(good_findings, target=str(GOOD), mode="dom", viewports=[390, 768, 1280], preset="gaji-studio")
    assert good["score"]["deterministic_earned"] == 59.0
    assert good["slop"]["detected_count"] == 0
    assert good["preset"]["fail_count"] == 0

    sloppy_findings = audit_dom(str(SLOPPY), viewports=(390, 768, 1280), screenshots=False)
    sloppy = score_findings(
        sloppy_findings, target=str(SLOPPY), mode="dom", viewports=[390, 768, 1280], preset="gaji-studio"
    )
    assert sloppy["score"]["deterministic_earned"] == pytest.approx(11.73, abs=0.01)
    assert sloppy["slop"]["detected_count"] == 10
    assert sloppy["preset"]["check_count"] == 6


# ---------------------------------------------------------------------------
# Strict flag, compact payload and compare diff helpers
# ---------------------------------------------------------------------------


def test_apply_strict_preset_flags():
    report = _static_report("p01-stripe-fail")
    pr = report["preset"]
    assert apply_strict_preset(pr, strict=True) is True
    assert pr["strict"] is True and pr["advisory"] is False and pr["affected_exit_code"] is True

    report_pass = _static_report("p01-stripe-pass")
    assert apply_strict_preset(report_pass["preset"], strict=True) is False
    assert report_pass["preset"]["affected_exit_code"] is False


def test_compact_and_diff_helpers():
    before = _static_report("p01-stripe-fail")["preset"]
    after = _static_report("p01-stripe-pass")["preset"]
    diff = diff_preset_results(before, after, strict=False)
    assert diff["resolved_ids"] == ["P-01"]
    assert diff["new_ids"] == [] and diff["unchanged_ids"] == []
    assert diff["resolved"][0]["hit_count_before"] >= 1 and diff["resolved"][0]["hit_count_after"] == 0
    assert diff["strict_failed"] is False
    strict_diff = diff_preset_results(before, before, strict=True)
    assert strict_diff["strict_failed"] is True and strict_diff["unchanged_ids"] == ["P-01"]
    compact = compact_preset(before)
    assert compact["fail_count"] == 1 and compact["checks"][0]["id"] == "P-01"
    assert compact_preset(None) is None


# ---------------------------------------------------------------------------
# CLI contract
# ---------------------------------------------------------------------------


def test_cli_presets_command():
    proc = run_cli("presets")
    assert proc.returncode == 0
    assert "gaji-studio" in proc.stdout
    for cid in ("P-01", "P-02", "P-03", "P-04", "P-05", "P-06"):
        assert cid in proc.stdout
    data = json.loads(run_cli("presets", "--json").stdout)
    assert data[0]["id"] == "gaji-studio" and len(data[0]["checks"]) == 6


def test_cli_audit_preset_static_advisory_vs_strict(tmp_path):
    fail = SAMPLES / "p01-stripe-fail" / "index.html"
    out = tmp_path / "p01.json"
    proc = run_cli("audit", str(fail), "--static", "--preset", "gaji-studio", "--json-out", str(out))
    # advisory run: the preset does not change the exit code (gates pass in static mode)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "Preset: gaji-studio v1.0 — 1/6 fail, 3 unverified (advisory)" in proc.stdout
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["preset"]["id"] == "gaji-studio"
    assert data["preset"]["failed_checks"] == ["P-01"]
    assert data["preset"]["advisory"] is True
    assert data["exit_code"] == 0

    proc_strict = run_cli("audit", str(fail), "--static", "--preset", "gaji-studio", "--preset-strict")
    assert proc_strict.returncode == 1, proc_strict.stdout + proc_strict.stderr
    assert "Result: FAIL (exit code 1)" in proc_strict.stdout

    ok = SAMPLES / "p01-stripe-pass" / "index.html"
    proc_ok = run_cli("audit", str(ok), "--static", "--preset", "gaji-studio", "--preset-strict")
    assert proc_ok.returncode == 0, proc_ok.stdout + proc_ok.stderr


def test_cli_audit_without_preset_has_no_preset_key(tmp_path):
    out = tmp_path / "plain.json"
    proc = run_cli("audit", str(GOOD), "--static", "--json-out", str(out))
    assert proc.returncode == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert "preset" not in data
    assert "Preset:" not in proc.stdout


def test_cli_preset_argument_errors():
    fail = SAMPLES / "p01-stripe-fail" / "index.html"
    proc = run_cli("audit", str(fail), "--static", "--preset", "nope")
    assert proc.returncode == 2
    assert "Unknown preset" in proc.stderr
    proc2 = run_cli("audit", str(fail), "--static", "--preset-strict")
    assert proc2.returncode == 2
    assert "--preset-strict requires --preset" in proc2.stderr


def test_cli_compare_with_preset_static(tmp_path):
    before = SAMPLES / "p01-stripe-fail" / "index.html"
    after = SAMPLES / "p01-stripe-pass" / "index.html"
    out = tmp_path / "cmp.json"
    proc = run_cli("compare", str(before), str(after), "--static", "--preset", "gaji-studio", "--json-out", str(out))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "Preset: gaji-studio v1.0 — before 1 fail → after 0 fail · resolved 1 (P-01)" in proc.stdout
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["preset"]["resolved_ids"] == ["P-01"]
    assert data["preset"]["after_fail_count"] == 0

    # strict compare still exits 1 when the after target keeps failing a preset check
    proc_strict = run_cli(
        "compare", str(before), str(before), "--static", "--preset", "gaji-studio", "--preset-strict"
    )
    assert proc_strict.returncode == 1, proc_strict.stdout + proc_strict.stderr
    assert "unchanged 1 (P-01)" in proc_strict.stdout


def test_cli_reports_include_preset_section(tmp_path):
    fail = SAMPLES / "p01-stripe-fail" / "index.html"
    md = tmp_path / "r.md"
    html = tmp_path / "r.html"
    proc = run_cli("audit", str(fail), "--static", "--preset", "gaji-studio", "--md-out", str(md), "--out", str(html))
    assert proc.returncode == 0, proc.stderr
    md_text = md.read_text(encoding="utf-8")
    assert "## Preset — gaji-studio v1.0 — 1/6 fail, 3 unverified (advisory)" in md_text
    assert "| P-01 · `accent_stripe` | **FAIL** |" in md_text
    assert md_text.index("## Preset") < md_text.index("## Categories") < md_text.index("## AI Slop signals")
    html_text = html.read_text(encoding="utf-8")
    assert "id='preset'" in html_text and "Preset — gaji-studio" in html_text
    assert html_text.index('id="gates"') < html_text.index("id='preset'") < html_text.index('id="slop"')


# ---------------------------------------------------------------------------
# MCP contract (preset summary in lean JSON)
# ---------------------------------------------------------------------------


def test_mcp_audit_ui_includes_preset_summary():
    res = mcp_server.audit_ui(str(SAMPLES / "p06-chip-clip-fail" / "index.html"), static=True)
    assert res["preset"]["id"] == "gaji-studio"
    assert res["preset"]["mode"] == "static"
    assert res["preset"]["status"] == "partial"
    assert res["preset"]["fail_count"] == 0 and res["preset"]["unverified_count"] == 3
    assert [c["id"] for c in res["preset"]["checks"]] == ["P-01", "P-02", "P-03", "P-04", "P-05", "P-06"]
    json.dumps(res, ensure_ascii=False)

    off = mcp_server.audit_ui(str(GOOD), static=True, preset=None)
    assert off["preset"] is None
    with pytest.raises(UnknownPresetError):
        mcp_server.audit_ui(str(GOOD), static=True, preset="nope")


def test_mcp_compare_ui_includes_preset_diff():
    res = mcp_server.compare_ui(
        str(SAMPLES / "p01-stripe-fail" / "index.html"),
        str(SAMPLES / "p01-stripe-pass" / "index.html"),
        [],
        [390, 1280],
        True,
    )
    assert res["preset"]["resolved_ids"] == ["P-01"]
    assert res["preset"]["before_fail_count"] == 1 and res["preset"]["after_fail_count"] == 0
    assert res["preset"]["strict"] is False
    json.dumps(res, ensure_ascii=False)
