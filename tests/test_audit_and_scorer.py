"""Deterministic behaviour of the analyzer and scorer on the shipped examples."""

from __future__ import annotations

from pathlib import Path

import pytest

from gaji_critic import audit_html_file, audit_html_source, score_findings
from gaji_critic.audit_html import contrast_ratio, parse_color

ROOT = Path(__file__).resolve().parents[1]
GOOD = ROOT / "examples" / "good-editorial" / "index.html"
SLOPPY = ROOT / "examples" / "sloppy-dashboard" / "index.html"


@pytest.fixture(scope="module")
def good_report():
    findings = audit_html_file(GOOD)
    return score_findings(findings, target=str(GOOD), mode="static", viewports=[])


@pytest.fixture(scope="module")
def sloppy_report():
    findings = audit_html_file(SLOPPY)
    return score_findings(findings, target=str(SLOPPY), mode="static", viewports=[])


def test_examples_exist():
    assert GOOD.exists() and SLOPPY.exists()


def test_good_editorial_beats_sloppy_dashboard_cleanly(good_report, sloppy_report):
    good_score = good_report["score"]["deterministic_earned"]
    sloppy_score = sloppy_report["score"]["deterministic_earned"]
    assert good_score >= 55.0, f"good-editorial should be near full deterministic points, got {good_score}"
    assert sloppy_score <= 30.0, f"sloppy-dashboard should score low, got {sloppy_score}"
    assert good_score - sloppy_score >= 30.0
    assert good_report["score"]["deterministic_percent"] > sloppy_report["score"]["deterministic_percent"]


def test_scores_are_deterministic(good_report):
    again = score_findings(audit_html_file(GOOD), target=str(GOOD), mode="static", viewports=[])
    assert again["score"]["deterministic_earned"] == good_report["score"]["deterministic_earned"]
    assert again["slop"]["detected_ids"] == good_report["slop"]["detected_ids"]


def test_honest_unmeasured_points_are_reported_not_faked(good_report, sloppy_report):
    for report in (good_report, sloppy_report):
        sc = report["score"]
        assert sc["deterministic_max"] == 59
        assert sc["rubric_total"] == 100
        assert sc["unmeasured_points"] == 41
        assert sc["deterministic_earned"] <= sc["deterministic_max"]
        manual_rules = [r for r in report["rules"] if r["mode"] == "manual"]
        assert manual_rules
        for r in manual_rules:
            assert r["status"] == "unmeasured"
            assert r["points_earned"] is None
            assert r["evidence"] == []
        assert len(report["unmeasured"]) >= 7
        assert sum(u["points"] for u in report["unmeasured"]) == 41


def test_gates_pass_for_good_and_fail_for_sloppy(good_report, sloppy_report):
    good_gates = {g["id"]: g for g in good_report["gates"]}
    sloppy_gates = {g["id"]: g for g in sloppy_report["gates"]}

    assert good_report["passed"] is True
    assert good_report["exit_code"] == 0
    assert good_gates["G1"]["status"] == "pass"
    assert good_gates["G2"]["status"] == "pass"
    # G3 (locked elements) and G4 (real rendering) cannot be verified in static mode
    assert good_gates["G3"]["status"] == "unverified"
    assert good_gates["G4"]["status"] == "unverified"

    assert sloppy_report["passed"] is False
    assert sloppy_report["exit_code"] == 1
    assert sloppy_gates["G1"]["status"] == "fail"
    assert sloppy_gates["G2"]["status"] == "fail"
    assert "G1" in sloppy_report["failed_gates"]
    assert "G2" in sloppy_report["failed_gates"]
    # failing gates cannot be offset by rubric points
    assert sloppy_report["score"]["deterministic_earned"] < sloppy_report["score"]["deterministic_percent"]


def test_gate_checks_have_evidence(good_report, sloppy_report):
    sloppy_gates = {g["id"]: g for g in sloppy_report["gates"]}
    g1_checks = {c["id"]: c for c in sloppy_gates["G1"]["checks"]}
    assert g1_checks["contrast_aa"]["status"] == "fail"
    assert g1_checks["contrast_aa"]["items"]
    assert g1_checks["focus_visible"]["status"] == "fail"
    assert g1_checks["img_alt"]["status"] == "fail"
    assert g1_checks["form_labels"]["status"] == "fail"
    g2_checks = {c["id"]: c for c in sloppy_gates["G2"]["checks"]}
    assert g2_checks["internal_links"]["status"] == "fail"
    assert g2_checks["console_errors"]["status"] == "unverified"  # static mode


def test_slop_signals(good_report, sloppy_report):
    assert good_report["slop"]["detected_count"] == 0
    assert good_report["slop"]["detected_ids"] == []
    detected = sloppy_report["slop"]["detected_ids"]
    assert sloppy_report["slop"]["detected_count"] == 10
    for sid in ("S01", "S02", "S03", "S04", "S05", "S06", "S07", "S08", "S09", "S10"):
        assert sid in detected, f"{sid} should be detected in sloppy-dashboard"
    for signal in sloppy_report["slop"]["signals"]:
        if signal["detected"]:
            assert signal["count"] >= 1
            assert signal["hits"]
            assert signal["hits"][0]["message"]


def test_evidence_carries_selectors(sloppy_report):
    for rule in sloppy_report["rules"]:
        if rule["mode"] == "auto" and rule["points_deducted"] > 0:
            assert rule["evidence"], rule["id"]
            for ev in rule["evidence"]:
                assert ev["penalty"] >= 0
                assert ev["message"]
    selectors = {ev.get("selector") for ev in sloppy_report["evidence"]}
    assert any(s and "chip" in s for s in selectors)
    assert any(s and "shell" in s for s in selectors)
    assert any(s and "card" in s for s in selectors)


def test_keep_all_rule_depends_on_css():
    without = audit_html_source("<html lang='ko'><body><p>한글 문장은 어절 단위로 줄이 바뀌어야 읽기 편합니다.</p></body></html>")
    assert any(e.rule_id == "TY-01" and e.slop == "S01" for e in without.evidence)

    with_keep = audit_html_source(
        "<html lang='ko'><head><style>body{word-break:keep-all}</style></head>"
        "<body><p>한글 문장은 어절 단위로 줄이 바뀌어야 읽기 편합니다.</p></body></html>"
    )
    assert not any(e.rule_id == "TY-01" for e in with_keep.evidence)


def test_contrast_helper_math():
    white = parse_color("#ffffff")
    black = parse_color("#000000")
    assert white and black
    assert contrast_ratio(black, white) == pytest.approx(21.0, abs=0.01)
    mid = parse_color("#777777")
    assert mid and 4.0 < contrast_ratio(mid, white) < 4.9


def test_brief_keywords_add_intent_penalties():
    html = (
        "<html lang='ko'><head><meta name='viewport' content='width=device-width'>"
        "<style>body{word-break:keep-all;font-size:17px;line-height:1.6}</style></head>"
        "<body><header><nav><a href='#main'>메뉴</a></nav></header><main id='main'><h1>제목</h1>"
        "<section><h2>소개</h2><p style='color:#111'>본문입니다.</p></section>"
        "<section><h2>행동</h2><button style='min-height:48px'>문의</button></section></main>"
        "<footer>© 2026</footer></body></html>"
    )
    no_brief = score_findings(audit_html_source(html), target="t", mode="static", viewports=[])
    with_brief = score_findings(
        audit_html_source(html, brief={"required_keywords": ["요금제", "후기"]}),
        target="t",
        mode="static",
        viewports=[],
    )
    rule_no = next(r for r in no_brief["rules"] if r["id"] == "IN-01")
    rule_brief = next(r for r in with_brief["rules"] if r["id"] == "IN-01")
    assert rule_brief["points_deducted"] > rule_no["points_deducted"]
