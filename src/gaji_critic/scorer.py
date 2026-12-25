"""Scoring for gaji-critic.

Separates three things that must never be mixed:

1. the deterministic score — sum of earned points over *auto* rules only,
2. the four mandatory Pass/Fail gates (a gate failure cannot be offset by points),
3. manual/VLM categories — reported as ``unmeasured`` and never filled with guesses.

The deterministic score is always shown together with its measurable maximum
(59 of the 100 rubric points in rubric v1) so a reader can see how much of the
rubric was actually measured.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from importlib import resources

from .audit_html import Findings

TOOL_NAME = "gaji-critic"
TOOL_VERSION = "0.3.0"
REPORT_SCHEMA_VERSION = "1.0"
RUBRIC_FILE = "v1.json"


def load_rubric() -> dict:
    """Load the bundled rubric JSON (``gaji_critic/rubric/v1.json``)."""

    pkg = resources.files("gaji_critic")
    data = (pkg / "rubric" / RUBRIC_FILE).read_text(encoding="utf-8")
    return json.loads(data)


def _grade(percent: float) -> str:
    if percent >= 95:
        return "A+"
    if percent >= 90:
        return "A"
    if percent >= 80:
        return "B"
    if percent >= 70:
        return "C"
    if percent >= 60:
        return "D"
    return "F"


def _check(check_id: str, gate_id: str, status: str, message: str, items: list | None = None) -> dict:
    return {"id": check_id, "gate": gate_id, "status": status, "message": message, "items": (items or [])[:20]}


def _gate_status(checks: list[dict]) -> str:
    if any(c["status"] == "fail" for c in checks):
        return "fail"
    if checks and all(c["status"] == "unverified" for c in checks):
        return "unverified"
    if any(c["status"] == "pass" for c in checks):
        return "pass"
    return "unverified"


def evaluate_gates(findings: Findings, rubric: dict) -> list[dict]:
    gd = findings.gate_data
    gates_out: list[dict] = []

    # ----- G1 accessibility -------------------------------------------------
    g1: list[dict] = []
    contrast = gd.get("contrast_failures")
    if contrast is None:
        g1.append(_check("contrast_aa", "G1", "unverified", "Contrast was not measured"))
    elif contrast:
        g1.append(
            _check(
                "contrast_aa",
                "G1",
                "fail",
                f"{len(contrast)} text element(s) below WCAG AA contrast",
                contrast,
            )
        )
    else:
        g1.append(_check("contrast_aa", "G1", "pass", "All measured text meets WCAG AA contrast (4.5:1 / 3:1 large)"))

    focus = gd.get("has_focus_styles")
    if focus is None:
        g1.append(_check("focus_visible", "G1", "unverified", "Focus styles were not checked"))
    elif focus:
        g1.append(_check("focus_visible", "G1", "pass", "Stylesheet defines :focus/:focus-visible styles"))
    else:
        g1.append(_check("focus_visible", "G1", "fail", "No :focus or :focus-visible style found in CSS"))

    missing_alt = gd.get("missing_alt")
    if missing_alt is None:
        g1.append(_check("img_alt", "G1", "unverified", "Image alt text was not checked"))
    elif missing_alt:
        g1.append(_check("img_alt", "G1", "fail", f"{len(missing_alt)} image(s) missing alt text", missing_alt))
    else:
        g1.append(_check("img_alt", "G1", "pass", "All images have alt text (or there are no images)"))

    unlabeled = gd.get("unlabeled_controls")
    if unlabeled is None:
        g1.append(_check("form_labels", "G1", "unverified", "Form labels were not checked"))
    elif unlabeled:
        g1.append(
            _check("form_labels", "G1", "fail", f"{len(unlabeled)} form control(s) without a label", unlabeled)
        )
    else:
        g1.append(_check("form_labels", "G1", "pass", "All form controls are labelled"))

    gates_out.append({"id": "G1", "status": _gate_status(g1), "checks": g1})

    # ----- G2 core function -------------------------------------------------
    g2: list[dict] = []
    broken = gd.get("broken_images")
    if broken is None:
        g2.append(_check("broken_images", "G2", "unverified", "Images were not checked"))
    elif broken:
        g2.append(_check("broken_images", "G2", "fail", f"{len(broken)} broken/empty image(s)", broken))
    else:
        g2.append(_check("broken_images", "G2", "pass", "No broken or empty image sources"))

    bad_links = gd.get("bad_links")
    if bad_links is None:
        g2.append(_check("internal_links", "G2", "unverified", "Links were not checked"))
    elif bad_links:
        g2.append(_check("internal_links", "G2", "fail", f"{len(bad_links)} empty or broken link(s)", bad_links))
    else:
        g2.append(_check("internal_links", "G2", "pass", "No empty href=\"#\" or dangling fragment links"))

    errors = gd.get("console_errors")
    if errors is None:
        g2.append(
            _check("console_errors", "G2", "unverified", "Requires a real browser render (DOM mode; not --static)")
        )
    elif errors:
        g2.append(_check("console_errors", "G2", "fail", f"{len(errors)} console/page error(s)", errors))
    else:
        g2.append(_check("console_errors", "G2", "pass", "Zero console or page errors"))

    overlap = gd.get("overlap")
    if overlap is None:
        g2.append(
            _check("overlap", "G2", "unverified", "Requires a real browser render (DOM mode; not --static)")
        )
    elif overlap:
        g2.append(
            _check(
                "overlap",
                "G2",
                "fail",
                f"{len(overlap)} clickable control(s) blocked by overlapping elements",
                overlap,
            )
        )
    else:
        g2.append(_check("overlap", "G2", "pass", "No interactive control is blocked by overlap"))

    gates_out.append({"id": "G2", "status": _gate_status(g2), "checks": g2})

    # ----- G3 locked elements ----------------------------------------------
    g3 = [
        _check(
            "locked_manifest",
            "G3",
            "unverified",
            "Requires a before/after pair with locked selectors — measured by `gaji-critic compare` / `compare_ui`",
        )
    ]
    gates_out.append({"id": "G3", "status": _gate_status(g3), "checks": g3})

    # ----- G4 real rendering -----------------------------------------------
    rendered = gd.get("viewports_rendered")
    if rendered is None:
        g4 = [
            _check(
                "viewports_rendered",
                "G4",
                "unverified",
                "Static mode used — no browser rendering (run without --static for G4)",
            )
        ]
    else:
        has_mobile = any(v <= 390 for v in rendered)
        has_desktop = any(v >= 1280 for v in rendered)
        ok = len(rendered) >= 2 and has_mobile and has_desktop
        if ok:
            g4 = [
                _check(
                    "viewports_rendered",
                    "G4",
                    "pass",
                    f"Rendered in Chromium at {', '.join(str(v) + 'px' for v in rendered)}",
                    [{"viewport": v} for v in rendered],
                )
            ]
        else:
            g4 = [
                _check(
                    "viewports_rendered",
                    "G4",
                    "fail",
                    f"Rendered viewports {rendered} do not cover both 390px and 1280px (need >= 2 viewports)",
                    [{"viewport": v} for v in rendered],
                )
            ]
    gates_out.append({"id": "G4", "status": _gate_status(g4), "checks": g4})

    # attach rubric names
    by_id = {g["id"]: g for g in rubric["gates"]}
    for g in gates_out:
        meta = by_id.get(g["id"], {})
        g["key"] = meta.get("key", g["id"])
        g["name_en"] = meta.get("name_en", g["id"])
        g["name_ko"] = meta.get("name_ko", g["id"])
        g["description_en"] = meta.get("description_en", "")
        g["description_ko"] = meta.get("description_ko", "")
        g["all_checks_passed"] = all(c["status"] == "pass" for c in g["checks"])
    return gates_out


def score_findings(
    findings: Findings,
    *,
    rubric: dict | None = None,
    target: str = "",
    mode: str | None = None,
    viewports: list[int] | None = None,
    preset: str | None = None,
) -> dict:
    """Turn raw findings into the structured, honest audit report dict.

    When ``preset`` is given (e.g. ``"gaji-studio"``), the preset overlay result is
    attached as ``report["preset"]``. Preset checks are advisory and never change the
    deterministic score or the gate verdict; ``--preset-strict`` is applied by the CLI.
    """

    rubric = rubric or load_rubric()
    mode = mode or findings.mode

    ev_by_rule: dict[str, list] = {}
    for ev in findings.evidence:
        ev_by_rule.setdefault(ev.rule_id, []).append(ev)

    categories_out: list[dict] = []
    rules_out: list[dict] = []
    slop_map: dict[str, list] = {s["id"]: [] for s in rubric["slop_signals"]}

    det_earned = 0.0
    det_max = 0.0
    manual_unmeasured: list[dict] = []

    for cat in rubric["categories"]:
        cat_earned = 0.0
        cat_auto_max = 0.0
        cat_manual = 0.0
        for rule in cat["rules"]:
            evs = ev_by_rule.get(rule["id"], [])
            # evidence recorded under rule_id "G1" is a gate note, never rubric points
            if rule["mode"] == "auto":
                max_pts = float(rule["points"])
                deducted = min(max_pts, sum(e.penalty for e in evs))
                earned = round(max(0.0, max_pts - deducted), 2)
                cat_earned += earned
                cat_auto_max += max_pts
                det_earned += earned
                det_max += max_pts
                status = "pass" if deducted <= 0 else ("partial" if earned > 0 else "fail")
                rule_out = {
                    "id": rule["id"],
                    "category": cat["id"],
                    "mode": "auto",
                    "status": status,
                    "title_en": rule["title_en"],
                    "title_ko": rule["title_ko"],
                    "points_max": max_pts,
                    "points_earned": earned,
                    "points_deducted": round(deducted, 2),
                    "findings": len(evs),
                    "slop": rule.get("slop", []),
                    "fix_en": rule.get("fix_en", ""),
                    "fix_ko": rule.get("fix_ko", ""),
                    "evidence": [e.to_dict() for e in evs],
                }
            else:
                max_pts = float(rule["points"])
                cat_manual += max_pts
                manual_unmeasured.append(
                    {
                        "category": cat["id"],
                        "rule_id": rule["id"],
                        "title_en": rule["title_en"],
                        "title_ko": rule["title_ko"],
                        "points": max_pts,
                        "status": "unmeasured",
                    }
                )
                rule_out = {
                    "id": rule["id"],
                    "category": cat["id"],
                    "mode": "manual",
                    "status": "unmeasured",
                    "title_en": rule["title_en"],
                    "title_ko": rule["title_ko"],
                    "points_max": max_pts,
                    "points_earned": None,
                    "points_deducted": None,
                    "findings": 0,
                    "slop": [],
                    "fix_en": rule.get("fix_en", ""),
                    "fix_ko": rule.get("fix_ko", ""),
                    "evidence": [],
                }
            rules_out.append(rule_out)
            for e in evs:
                if e.slop and e.slop in slop_map:
                    slop_map[e.slop].append(e)

        categories_out.append(
            {
                "id": cat["id"],
                "name_en": cat["name_en"],
                "name_ko": cat["name_ko"],
                "points_max": cat["points"],
                "auto_points_max": cat["auto_points"],
                "auto_points_earned": round(cat_earned, 2),
                "manual_points": cat["manual_points"],
                "auto_max_check": round(cat_auto_max, 2),
                "manual_status": "unmeasured" if cat["manual_points"] > 0 else "none",
            }
        )

    percent = round((det_earned / det_max) * 100, 1) if det_max else 0.0
    unmeasured_points = round(float(rubric["total_points"]) - det_max, 2)

    gates = evaluate_gates(findings, rubric)
    failed_gates = [g["id"] for g in gates if g["status"] == "fail"]
    unverified_gates = [g["id"] for g in gates if g["status"] == "unverified"]
    gates_passed = not failed_gates
    exit_code = 0 if gates_passed else 1

    # ----- slop signals -----------------------------------------------------
    slop_out = []
    detected_ids = []
    for sig in rubric["slop_signals"]:
        hits = slop_map.get(sig["id"], [])
        detected = bool(hits)
        if detected:
            detected_ids.append(sig["id"])
        slop_out.append(
            {
                "id": sig["id"],
                "key": sig["key"],
                "name_en": sig["name_en"],
                "name_ko": sig["name_ko"],
                "severity": sig["severity"],
                "detected": detected,
                "count": len(hits),
                "rules": sig.get("rules", []),
                "fix_en": sig["fix_en"],
                "fix_ko": sig["fix_ko"],
                "hits": [
                    {
                        "message": h.message,
                        "selector": h.selector,
                        "viewport": h.viewport,
                        "penalty": h.penalty,
                    }
                    for h in hits[:8]
                ],
            }
        )

    # ----- fix plan ---------------------------------------------------------
    fix_plan = []
    for r in rules_out:
        if r["mode"] == "auto" and r["points_deducted"] and r["points_deducted"] > 0:
            fix_plan.append(
                {
                    "rule_id": r["id"],
                    "title_en": r["title_en"],
                    "title_ko": r["title_ko"],
                    "points_lost": r["points_deducted"],
                    "fix_en": r["fix_en"],
                    "fix_ko": r["fix_ko"],
                    "first_selector": r["evidence"][0].get("selector") if r["evidence"] else None,
                }
            )
    fix_plan.sort(key=lambda x: -x["points_lost"])

    report = {
        "schema_version": REPORT_SCHEMA_VERSION,
        "tool": {"name": TOOL_NAME, "version": TOOL_VERSION},
        "target": target,
        "mode": mode,
        "viewports": viewports if viewports is not None else findings.stats.get("viewports", []),
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "rubric": {"id": rubric["id"], "version": rubric["version"], "total_points": rubric["total_points"]},
        "score": {
            "deterministic_earned": round(det_earned, 2),
            "deterministic_max": round(det_max, 2),
            "deterministic_percent": percent,
            "deterministic_grade": _grade(percent),
            "rubric_total": rubric["total_points"],
            "unmeasured_points": unmeasured_points,
            "unmeasured_status": "unmeasured — requires a designer or VLM critic; never filled in with guesses",
            "honesty_note": (
                f"The deterministic score covers {round(det_max, 1)} of {rubric['total_points']} rubric points "
                f"measured automatically from HTML/CSS/DOM. The remaining {round(unmeasured_points, 1)} points are "
                "manual/VLM criteria reported as unmeasured."
            ),
        },
        "passed": gates_passed,
        "exit_code": exit_code,
        "failed_gates": failed_gates,
        "unverified_gates": unverified_gates,
        "gates": gates,
        "categories": categories_out,
        "rules": rules_out,
        "slop": {
            "detected_count": len(detected_ids),
            "detected_ids": detected_ids,
            "total_signals": len(rubric["slop_signals"]),
            "signals": slop_out,
        },
        "fix_plan": fix_plan,
        "unmeasured": manual_unmeasured,
        "measurements": findings.stats,
        "evidence": [e.to_dict() for e in findings.evidence if e.rule_id != "G1"],
        "notes": findings.notes,
        "screenshots": [
            {k: v for k, v in shot.items() if k not in ("png_b64",)} for shot in findings.screenshots
        ],
    }
    if preset:
        from .preset import evaluate_preset

        report["preset"] = evaluate_preset(preset, findings)
    return report
