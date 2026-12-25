"""Before/after comparison and G3 brand-lock preservation (compare_ui / gaji-critic compare)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from gaji_critic import compare as compare_mod
from gaji_critic import compare_ui
from gaji_critic.audit_html import StyledNode

ROOT = Path(__file__).resolve().parents[1]
GOOD = ROOT / "examples" / "good-editorial" / "index.html"
SLOPPY = ROOT / "examples" / "sloppy-dashboard" / "index.html"

BRAND_FIXTURE = """<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Gaji</title>
<style>
body{margin:0;font-family:"Pretendard",sans-serif;font-size:16px;line-height:1.6;color:#111;background:#fff;word-break:keep-all}
:focus-visible{outline:2px solid #111}
.brand-logo{display:inline-block;font-weight:700}
.primary-cta{display:inline-flex;align-items:center;min-height:48px;padding:0 20px;background:#111;color:#fff}
</style></head>
<body>
<header><a class="brand-logo" href="#main">GAJI</a></header>
<main id="main"><h1>제목</h1><section><p style="color:#111">본문입니다.</p>
<a class="primary-cta" href="#main">시작하기</a></section></main>
<footer><p>© 2026</p></footer>
</body></html>
"""


def _write(tmp_path: Path, name: str, html: str) -> Path:
    p = tmp_path / name
    p.write_text(html, encoding="utf-8")
    return p


def run_cli(*args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.run(
        [sys.executable, "-m", "gaji_critic.cli", *args],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=240,
    )


@pytest.fixture(scope="module")
def good_html() -> str:
    return GOOD.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Score delta and slop diff
# ---------------------------------------------------------------------------


def test_sloppy_to_good_positive_delta_and_resolved_slop_ids():
    result = compare_ui(SLOPPY, GOOD, static=True)
    assert result["mode"] == "static"
    assert result["before_score"] <= 30.0
    assert result["after_score"] >= 55.0
    assert result["delta"] == pytest.approx(result["after_score"] - result["before_score"], abs=0.01)
    assert result["delta"] >= 30.0
    assert result["score"]["deterministic_max"] == 59
    assert result["score"]["rubric_total"] == 100
    assert result["score"]["unmeasured_points"] == 41
    assert "41 manual/VLM points stay unmeasured" in result["score"]["honesty_note"]

    slop = result["slop"]
    assert set(slop["resolved_ids"]) == {f"S{i:02d}" for i in range(1, 11)}
    assert slop["new_ids"] == []
    assert slop["unchanged_ids"] == []
    assert len(slop["resolved"]) == 10
    assert slop["resolved"][0]["key"] and slop["resolved"][0]["name_en"]

    # no locked selectors -> G3 stays unverified, never auto-passed
    assert result["g3"]["status"] == "unverified"
    assert result["g3"]["checks"] == []
    assert result["exit_code"] == 0 and result["passed"] is True
    assert result["gates"]["regressed"] == []
    assert result["gates"]["improved"] == ["G1", "G2"]


def test_good_to_sloppy_negative_delta_and_new_slop_ids():
    result = compare_ui(GOOD, SLOPPY, static=True)
    assert result["delta"] < 0
    assert result["slop"]["resolved_ids"] == []
    assert set(result["slop"]["new_ids"]) == {f"S{i:02d}" for i in range(1, 11)}
    assert result["slop"]["unchanged_ids"] == []
    assert result["g3"]["status"] == "unverified"
    # G1 and G2 newly fail compared with before -> gate regression -> exit 1 even without locks
    assert set(result["gates"]["regressed"]) >= {"G1", "G2"}
    assert result["exit_code"] == 1


def test_sloppy_to_sloppy_unchanged_slop_ids():
    result = compare_ui(SLOPPY, SLOPPY, static=True)
    assert result["delta"] == 0
    assert result["slop"]["resolved_ids"] == []
    assert result["slop"]["new_ids"] == []
    assert set(result["slop"]["unchanged_ids"]) == {f"S{i:02d}" for i in range(1, 11)}
    assert result["edit_accuracy"]["deterministic_fraction"] == 0.0


# ---------------------------------------------------------------------------
# G3 locked selector preservation — static mode
# ---------------------------------------------------------------------------


def test_locked_logo_unchanged_passes_g3(tmp_path):
    before = _write(tmp_path, "before.html", BRAND_FIXTURE)
    after = _write(tmp_path, "after.html", BRAND_FIXTURE)
    result = compare_ui(before, after, locked_selectors=[".brand-logo", ".primary-cta"], static=True)
    g3 = result["g3"]
    assert g3["status"] == "pass"
    assert g3["basis"] == "static"
    assert g3["preserved_selectors"] == 2
    assert g3["violated_selectors"] == 0
    assert g3["violations"] == []
    for check in g3["checks"]:
        assert check["status"] == "pass"
        assert check["diffs"] == []
        assert check["matched_before"] == 1 and check["matched_after"] == 1
    assert result["exit_code"] == 0 and result["passed"] is True


def test_locked_logo_mutated_fails_g3_with_exact_diff(tmp_path):
    mutated = BRAND_FIXTURE.replace(">GAJI</a>", ">GAJI STUDIO</a>")
    before = _write(tmp_path, "before.html", BRAND_FIXTURE)
    after = _write(tmp_path, "after.html", mutated)
    result = compare_ui(before, after, locked_selectors=[".brand-logo", ".primary-cta"], static=True)
    g3 = result["g3"]
    assert g3["status"] == "fail"
    assert g3["violated_selectors"] == 1
    assert g3["preserved_selectors"] == 1
    assert len(g3["violations"]) == 1
    violation = g3["violations"][0]
    assert violation["selector"] == ".brand-logo"
    text_diffs = [d for d in violation["diffs"] if d["kind"] == "text"]
    assert text_diffs, violation["diffs"]
    assert text_diffs[0]["before"] == "GAJI"
    assert text_diffs[0]["after"] == "GAJI STUDIO"
    assert result["exit_code"] == 1 and result["passed"] is False
    assert result["edit_accuracy"]["deterministic_fraction"] == 0.5


def test_locked_class_or_attribute_mutation_fails_g3(good_html, tmp_path):
    # same visible text, but the locked selector's class list / href changes
    mutated = good_html.replace('<a class="wordmark" href="#top">', '<a class="wordmark alt" href="#work">')
    before = _write(tmp_path, "before.html", good_html)
    after = _write(tmp_path, "after.html", mutated)
    result = compare_ui(before, after, locked_selectors=[".wordmark"], static=True)
    assert result["g3"]["status"] == "fail"
    diffs = result["g3"]["violations"][0]["diffs"]
    kinds = {(d["kind"], d.get("name")) for d in diffs}
    assert ("attribute", "class") in kinds
    assert ("attribute", "href") in kinds


def test_locked_selector_removed_in_after_fails_g3(good_html, tmp_path):
    mutated = good_html.replace('class="btn btn-primary"', 'class="btn"')
    before = _write(tmp_path, "before.html", good_html)
    after = _write(tmp_path, "after.html", mutated)
    result = compare_ui(before, after, locked_selectors=[".btn-primary"], static=True)
    check = result["g3"]["checks"][0]
    assert check["status"] == "fail"
    assert check["matched_before"] == 1
    assert check["matched_after"] == 0
    assert check["diffs"][0]["kind"] == "missing_after"
    assert result["exit_code"] == 1


def test_empty_or_missing_lock_list_keeps_g3_unverified(tmp_path):
    before = _write(tmp_path, "before.html", BRAND_FIXTURE)
    after = _write(tmp_path, "after.html", BRAND_FIXTURE.replace(">GAJI</a>", ">GAJI!</a>"))
    for locks in (None, [], [""], ["  "]):
        result = compare_ui(before, after, locked_selectors=locks, static=True)
        assert result["g3"]["status"] == "unverified"
        assert result["g3"]["checks"] == []
        assert result["g3"]["preserved_selectors"] == 0
        assert result["g3"]["violated_selectors"] == 0
        assert "never auto-passed" in result["g3"]["message"]
        assert result["exit_code"] == 0


def test_unknown_selector_is_unverified_not_pass(tmp_path):
    before = _write(tmp_path, "before.html", BRAND_FIXTURE)
    after = _write(tmp_path, "after.html", BRAND_FIXTURE)
    result = compare_ui(before, after, locked_selectors=[".no-such-element"], static=True)
    check = result["g3"]["checks"][0]
    assert check["status"] == "unverified"
    assert check["matched_before"] == 0
    assert result["g3"]["status"] == "unverified"
    assert result["g3"]["preserved_selectors"] == 0
    assert result["exit_code"] == 0


def test_mixed_pass_and_unverified_locks_stay_unverified(tmp_path):
    before = _write(tmp_path, "before.html", BRAND_FIXTURE)
    after = _write(tmp_path, "after.html", BRAND_FIXTURE)
    result = compare_ui(before, after, locked_selectors=[".brand-logo", ".no-such-element"], static=True)
    statuses = {c["selector"]: c["status"] for c in result["g3"]["checks"]}
    assert statuses == {".brand-logo": "pass", ".no-such-element": "unverified"}
    assert result["g3"]["status"] == "unverified"
    assert result["g3"]["preserved_selectors"] == 1
    assert result["g3"]["unverified_selectors"] == 1
    assert result["exit_code"] == 0


def test_lock_accepts_comma_string_and_deduplicates(tmp_path):
    before = _write(tmp_path, "before.html", BRAND_FIXTURE)
    after = _write(tmp_path, "after.html", BRAND_FIXTURE)
    result = compare_ui(before, after, locked_selectors=[".brand-logo, .primary-cta", ".brand-logo"], static=True)
    assert result["g3"]["locked_selectors"] == [".brand-logo", ".primary-cta"]
    assert result["g3"]["status"] == "pass"


# ---------------------------------------------------------------------------
# Gate regression and edit accuracy
# ---------------------------------------------------------------------------


def test_gate_regression_fails_even_without_locks(good_html, tmp_path):
    # Turn the ink colour into the paper colour: contrast collapses -> G1 newly fails.
    regressed = good_html.replace("--ink:#1a1814;", "--ink:#f3efe6;")
    assert regressed != good_html
    before = _write(tmp_path, "before.html", good_html)
    after = _write(tmp_path, "after.html", regressed)
    result = compare_ui(before, after, static=True)
    assert result["g3"]["status"] == "unverified"
    assert "G1" in result["gates"]["regressed"]
    assert result["exit_code"] == 1
    assert result["passed"] is False


def test_edit_accuracy_is_honest_and_leaves_subjective_part_unmeasured(good_html, tmp_path):
    before = _write(tmp_path, "before.html", good_html)
    after = _write(tmp_path, "after.html", good_html)
    result = compare_ui(before, after, locked_selectors=[".wordmark", ".btn-primary"], static=True)
    ea = result["edit_accuracy"]
    assert ea["rubric_status"] == "unmeasured"
    assert ea["points_earned"] is None
    assert ea["rubric_points_max"] == 8
    assert ea["subjective_feedback_match"]["status"] == "unmeasured"
    assert ea["deterministic_fraction"] == 1.0
    assert ea["components"]["locked_selectors"] == {
        "total": 2,
        "preserved": 2,
        "violated": 0,
        "unverified": 0,
        "fraction": 1.0,
    }
    assert ea["components"]["issues"]["before"] == 0
    assert ea["components"]["issues"]["resolved_fraction"] is None

    # mutation: one of two locks preserved -> 0.5
    mutated = _write(
        tmp_path,
        "mutated.html",
        good_html.replace(">지음 JIEUM <span>EDITORIAL STUDIO</span></a>", ">지음 JIEUM <span>STUDIO</span></a>"),
    )
    fail = compare_ui(before, mutated, locked_selectors=[".wordmark", ".btn-primary"], static=True)
    assert fail["edit_accuracy"]["deterministic_fraction"] == 0.5
    assert fail["edit_accuracy"]["components"]["locked_selectors"]["violated"] == 1


def test_nothing_measurable_gives_null_fraction(tmp_path):
    before = _write(tmp_path, "before.html", BRAND_FIXTURE)
    after = _write(tmp_path, "after.html", BRAND_FIXTURE)
    result = compare_ui(before, after, static=True)
    # no locks and a clean fixture with zero slop signals -> null, not a fake 1.0
    if result["slop"]["before_count"] == 0:
        assert result["edit_accuracy"]["deterministic_fraction"] is None
    else:
        assert result["edit_accuracy"]["deterministic_fraction"] is not None


# ---------------------------------------------------------------------------
# DOM-mode lock signature logic (no browser needed)
# ---------------------------------------------------------------------------


def _styled(
    idx: int,
    *,
    tag: str = "a",
    classes=("brand-logo",),
    parent=None,
    text: str = "GAJI",
    style: dict | None = None,
    rect: dict | None = None,
) -> StyledNode:
    return StyledNode(
        index=idx,
        parent=parent,
        tag=tag,
        attrs={"class": " ".join(classes), "href": "#top"},
        classes=list(classes),
        selector=tag + "." + ".".join(classes),
        style=style or {"color": "rgb(26, 24, 20)", "font-size": "19px", "display": "inline-flex"},
        own_text=text,
        text=text,
        depth=0,
        hidden=False,
        rect=rect or {"x": 20.0, "y": 14.0, "w": 98.5, "h": 44.0},
    )


def test_dom_lock_signature_pass_and_style_diff():
    before = [
        _styled(0),
        _styled(
            1, tag="a", classes=("primary-cta",), text="시작하기", rect={"x": 20.0, "y": 200.0, "w": 120.0, "h": 48.0}
        ),
    ]
    after_same = [
        _styled(0),
        _styled(
            1, tag="a", classes=("primary-cta",), text="시작하기", rect={"x": 20.0, "y": 210.0, "w": 120.0, "h": 48.0}
        ),
    ]
    # 10px vertical shift is within the 24px position tolerance
    check = compare_mod._check_dom_selector(".brand-logo", {390: before}, {390: after_same}, [390])
    assert check["status"] == "pass", check

    after_styled = [
        _styled(0, style={"color": "rgb(200, 30, 30)", "font-size": "19px", "display": "inline-flex"}),
        after_same[1],
    ]
    check = compare_mod._check_dom_selector(".brand-logo", {390: before}, {390: after_styled}, [390])
    assert check["status"] == "fail"
    diffs = check["diffs"]
    assert any(d["kind"] == "style" and d["property"] == "color" for d in diffs), diffs
    assert diffs[0]["before"] == "rgb(26, 24, 20)" and diffs[0]["after"] == "rgb(200, 30, 30)"


def test_dom_lock_geometry_detects_box_change_and_reports_box_diff():
    before = [_styled(0, rect={"x": 20.0, "y": 14.0, "w": 98.5, "h": 44.0})]
    after = [_styled(0, rect={"x": 20.0, "y": 14.0, "w": 160.0, "h": 44.0})]
    check = compare_mod._check_dom_selector(".brand-logo", {390: before}, {390: after}, [390])
    assert check["status"] == "fail"
    geo = check["viewports"]["390"]["geometry"][0]
    assert geo["kind"] == "geometry" and geo["exceeded"] is True
    assert geo["dw"] == pytest.approx(61.5, abs=0.2)
    assert geo["before"]["w"] == 98.5 and geo["after"]["w"] == 160.0
    assert any(d["kind"] == "geometry" for d in check["diffs"])


def test_dom_lock_selector_missing_or_removed():
    before = [_styled(0)]
    removed = [_styled(0, classes=("other",))]
    check = compare_mod._check_dom_selector(".brand-logo", {390: before}, {390: removed}, [390])
    assert check["status"] == "fail"
    assert check["diffs"][0]["kind"] == "missing_after"

    check_missing = compare_mod._check_dom_selector(".nope", {390: before}, {390: before}, [390])
    assert check_missing["status"] == "unverified"
    assert check_missing["matched_before"] == 0


# ---------------------------------------------------------------------------
# Real DOM mode (skipped when Playwright / Chromium is unavailable)
# ---------------------------------------------------------------------------


def test_dom_compare_locked_pass_and_fail(good_html, tmp_path):
    try:
        from gaji_critic.audit_dom import playwright_available
    except Exception:  # pragma: no cover
        pytest.skip("Playwright is not installed")
    if not playwright_available():
        pytest.skip("Playwright is not installed")

    before = _write(tmp_path, "before.html", good_html)
    same = _write(tmp_path, "same.html", good_html)
    mutated = _write(
        tmp_path,
        "mutated.html",
        good_html.replace("지음 JIEUM <span>EDITORIAL STUDIO</span>", "지음 JIEUM <span>STUDIO</span>"),
    )
    try:
        ok = compare_ui(before, same, locked_selectors=[".wordmark", ".btn-primary"], viewports=(390, 1280))
    except Exception as exc:  # pragma: no cover - environment without Chromium libs
        pytest.skip(f"DOM mode could not run here: {exc}")
    if ok["mode"] != "dom":
        pytest.skip("DOM mode unavailable in this environment (fell back to static)")

    assert ok["g3"]["status"] == "pass"
    assert ok["g3"]["basis"] == "dom"
    assert ok["exit_code"] == 0
    assert ok["viewports"] == [390, 1280]
    geo = ok["g3"]["checks"][0]["viewports"]["390"]["geometry"]
    assert geo and geo[0]["dx"] == 0 and geo[0]["dy"] == 0

    bad = compare_ui(before, mutated, locked_selectors=[".wordmark", ".btn-primary"], viewports=(390, 1280))
    assert bad["mode"] == "dom"
    assert bad["g3"]["status"] == "fail"
    assert bad["exit_code"] == 1
    wordmark = bad["g3"]["checks"][0]
    assert wordmark["selector"] == ".wordmark"
    assert any(d["kind"] == "text" for d in wordmark["diffs"])
    assert bad["g3"]["checks"][1]["status"] == "pass"


# ---------------------------------------------------------------------------
# CLI contract: gaji-critic compare
# ---------------------------------------------------------------------------


def test_cli_compare_sloppy_to_good_json(tmp_path):
    out = tmp_path / "compare.json"
    proc = run_cli("compare", str(SLOPPY), str(GOOD), "--static", "--json-out", str(out))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "gaji-critic 0.3.0 · compare · static mode" in proc.stdout
    assert "G3 Locked elements: UNVERIFIED" in proc.stdout
    assert "Result: PASS (exit code 0)" in proc.stdout
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["before_score"] == pytest.approx(12.73, abs=0.01)
    assert data["after_score"] == 59.0
    assert data["delta"] == pytest.approx(46.27, abs=0.01)
    assert len(data["slop"]["resolved_ids"]) == 10
    assert data["g3"]["status"] == "unverified"


def test_cli_compare_locked_pass_and_fail_exit_codes(good_html, tmp_path):
    before = _write(tmp_path, "before.html", good_html)
    same = _write(tmp_path, "same.html", good_html)
    mutated = _write(
        tmp_path,
        "mutated.html",
        good_html.replace(">지음 JIEUM <span>EDITORIAL STUDIO</span></a>", ">지음 JIEUM <span>STUDIO</span></a>"),
    )
    pass_out = tmp_path / "pass.json"
    proc = run_cli(
        "compare", str(before), str(same), "--lock", ".wordmark,.btn-primary", "--static", "--json-out", str(pass_out)
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "G3 Locked elements: PASS" in proc.stdout
    assert json.loads(pass_out.read_text(encoding="utf-8"))["g3"]["status"] == "pass"

    fail_out = tmp_path / "fail.json"
    proc = run_cli(
        "compare",
        str(before),
        str(mutated),
        "--lock",
        ".wordmark,.btn-primary",
        "--static",
        "--json-out",
        str(fail_out),
    )
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "G3 Locked elements: FAIL" in proc.stdout
    assert ".wordmark" in proc.stdout
    data = json.loads(fail_out.read_text(encoding="utf-8"))
    assert data["g3"]["status"] == "fail"
    assert data["exit_code"] == 1


def test_cli_compare_missing_target_returns_two(tmp_path):
    proc = run_cli("compare", str(GOOD), str(tmp_path / "missing.html"), "--static")
    assert proc.returncode == 2
    assert "not found" in proc.stderr.lower()


def test_cli_compare_invalid_viewport_rejected():
    proc = run_cli("compare", str(GOOD), str(GOOD), "--viewports", "abc", "--static")
    assert proc.returncode == 2
    assert "viewport" in proc.stderr.lower()
