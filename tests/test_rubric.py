"""Schema and arithmetic checks for the bundled rubric (rubric/v1.json)."""

from __future__ import annotations

import json
from pathlib import Path

from gaji_critic.scorer import load_rubric

RUBRIC_PATH = Path(__file__).resolve().parents[1] / "src" / "gaji_critic" / "rubric" / "v1.json"


def test_rubric_file_is_valid_json():
    data = json.loads(RUBRIC_PATH.read_text(encoding="utf-8"))
    assert data["id"] == "gaji-critic-rubric-v1"
    assert data["version"] == "1.0"
    assert data["total_points"] == 100


def test_categories_sum_to_100():
    rubric = load_rubric()
    cats = rubric["categories"]
    assert len(cats) == 10
    assert sum(c["points"] for c in cats) == 100
    for c in cats:
        assert c["auto_points"] + c["manual_points"] == c["points"], c["id"]
        auto_rules = [r for r in c["rules"] if r["mode"] == "auto"]
        manual_rules = [r for r in c["rules"] if r["mode"] == "manual"]
        assert sum(r["points"] for r in auto_rules) == c["auto_points"], c["id"]
        assert sum(r["points"] for r in manual_rules) == c["manual_points"], c["id"]
        assert sum(r["points"] for r in c["rules"]) == c["points"], c["id"]


def test_auto_and_manual_totals_are_separated():
    rubric = load_rubric()
    auto_total = sum(c["auto_points"] for c in rubric["categories"])
    manual_total = sum(c["manual_points"] for c in rubric["categories"])
    assert auto_total == 59
    assert manual_total == 41
    assert auto_total + manual_total == rubric["total_points"]


def test_rule_ids_are_unique_and_well_formed():
    rubric = load_rubric()
    ids = [r["id"] for c in rubric["categories"] for r in c["rules"]]
    assert len(ids) == len(set(ids)), "rule ids must be unique"
    for c in rubric["categories"]:
        prefix = c["rules"][0]["id"].split("-")[0]
        for r in c["rules"]:
            assert r["id"].startswith(prefix + "-"), r["id"]
            assert r["points"] > 0
            assert r["title_en"] and r["title_ko"]
            assert r["description_en"] and r["description_ko"]
            assert r["fix_en"] and r["fix_ko"]
            assert r["mode"] in ("auto", "manual")
            assert r["basis"] in ("static", "static+dom", "manual")
            if r["mode"] == "manual":
                assert r["points"] == c["manual_points"] or c["manual_points"] >= r["points"]


def test_slop_signals_and_gates():
    rubric = load_rubric()
    slops = rubric["slop_signals"]
    assert len(slops) == 10
    slop_ids = [s["id"] for s in slops]
    assert slop_ids == [f"S{i:02d}" for i in range(1, 11)]
    rule_ids = {r["id"] for c in rubric["categories"] for r in c["rules"]}
    for s in slops:
        assert s["key"] and s["name_en"] and s["name_ko"]
        assert s["severity"] in ("high", "medium", "low")
        assert s["fix_en"] and s["fix_ko"]
        assert s["rules"], s["id"]
        for rid in s["rules"]:
            assert rid in rule_ids, f"{s['id']} references unknown rule {rid}"

    gates = rubric["gates"]
    assert len(gates) == 4
    assert [g["id"] for g in gates] == ["G1", "G2", "G3", "G4"]
    keys = {g["key"] for g in gates}
    assert keys == {"accessibility_wcag_aa", "core_function", "locked_elements_preserved", "real_rendering"}
    for g in gates:
        assert g["checks"], g["id"]
        assert g["name_en"] and g["name_ko"]


def test_manual_rules_are_never_scored():
    rubric = load_rubric()
    manual = [r for c in rubric["categories"] for r in c["rules"] if r["mode"] == "manual"]
    assert len(manual) >= 7
    # edit_accuracy is fully manual: it cannot be measured in a single-page audit
    edit = next(c for c in rubric["categories"] if c["id"] == "edit_accuracy")
    assert edit["auto_points"] == 0
    assert edit["manual_points"] == 8
