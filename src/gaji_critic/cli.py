"""Command-line interface for gaji-critic.

    gaji-critic audit <url_or_file> [--viewports 390,768,1280]
        [--out report.html] [--json-out report.json] [--md-out report.md]
        [--static] [--brief brief.json] [--shots-dir DIR]
        [--preset gaji-studio] [--preset-strict]
    gaji-critic compare <before> <after> [--lock ".brand-logo,.primary-cta"]
        [--viewports 390,1280] [--static] [--json-out compare.json]
        [--preset gaji-studio] [--preset-strict]
    gaji-critic presets [--json]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .audit_html import Findings, audit_html_file, audit_url_static
from .compare import compare_ui
from .preset import UnknownPresetError, apply_strict_preset, list_presets, load_preset
from .reporter import render_html, render_json, render_markdown
from .scorer import load_rubric, score_findings


def _parse_viewports(value: str) -> list[int]:
    out: list[int] = []
    for tok in value.replace(" ", ",").split(","):
        tok = tok.strip()
        if not tok:
            continue
        try:
            v = int(tok)
        except ValueError as exc:
            raise argparse.ArgumentTypeError(f"Invalid viewport width: {tok!r}") from exc
        if v < 200 or v > 4000:
            raise argparse.ArgumentTypeError(f"Viewport width out of range (200-4000): {v}")
        if v not in out:
            out.append(v)
    if not out:
        raise argparse.ArgumentTypeError("At least one viewport is required")
    return out


def _load_brief(path: str | None) -> dict | None:
    if not path:
        return None
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Brief file not found: {path}")
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Brief JSON must be an object")
    return data


def _validate_preset_args(args: argparse.Namespace) -> int | None:
    """Return an error exit code (2) when preset arguments are invalid, else None."""

    if getattr(args, "preset_strict", False) and not getattr(args, "preset", None):
        print("gaji-critic: --preset-strict requires --preset <id> (e.g. --preset gaji-studio)", file=sys.stderr)
        return 2
    if getattr(args, "preset", None):
        try:
            load_preset(args.preset)
        except UnknownPresetError as exc:
            print(f"gaji-critic: {exc}", file=sys.stderr)
            return 2
    return None


def _print_preset_summary(preset: dict) -> None:
    mode_txt = "strict" if preset.get("strict") else "advisory"
    print(f"Preset: {preset['id']} v{preset['version']} — {preset['summary']} ({mode_txt})")
    for c in preset["checks"]:
        if c["status"] == "fail":
            hit = c["hits"][0] if c["hits"] else None
            where = ""
            if hit:
                where = f" — {hit.get('selector')}"
                if hit.get("viewport"):
                    where += f" @{hit['viewport']}px"
            print(f"  - {c['id']} {c['key']}: FAIL ×{c['hit_count']}{where}")
        elif c["status"] == "unverified":
            print(f"  - {c['id']} {c['key']}: UNVERIFIED (DOM-only check)")
        else:
            suffix = " (static heuristic)" if c.get("mode") == "static-heuristic" else ""
            print(f"  - {c['id']} {c['key']}: pass{suffix}")


def _run_audit(args: argparse.Namespace) -> int:
    invalid = _validate_preset_args(args)
    if invalid is not None:
        return invalid
    target: str = args.target
    brief = _load_brief(args.brief)
    viewports = args.viewports if args.viewports else [390, 768, 1280]
    findings: Findings
    mode = "static"
    used_viewports: list[int] = []

    is_url = target.startswith(("http://", "https://"))

    if not args.static:
        from .audit_dom import DomAuditUnavailable, audit_dom, playwright_available

        if playwright_available():
            try:
                findings = audit_dom(
                    target,
                    viewports=viewports,
                    brief=brief,
                    screenshots=not args.no_screenshots,
                )
                mode = "dom"
                used_viewports = list(viewports)
            except DomAuditUnavailable as exc:
                print(f"gaji-critic: DOM mode unavailable ({exc}); falling back to --static.", file=sys.stderr)
                findings = None  # type: ignore[assignment]
            except FileNotFoundError as exc:
                print(f"gaji-critic: {exc}", file=sys.stderr)
                return 2
            except Exception as exc:  # noqa: BLE001 - browser errors fall back to static
                print(f"gaji-critic: DOM audit failed ({exc}); falling back to --static.", file=sys.stderr)
                findings = None  # type: ignore[assignment]
        else:
            print("gaji-critic: Playwright is not installed; running static HTML/CSS analysis.", file=sys.stderr)
            findings = None  # type: ignore[assignment]
    else:
        findings = None  # type: ignore[assignment]

    if findings is None:
        mode = "static"
        try:
            if is_url:
                findings = audit_url_static(target, brief=brief)
            else:
                p = Path(target)
                if not p.exists():
                    print(f"gaji-critic: target not found: {target}", file=sys.stderr)
                    return 2
                findings = audit_html_file(p, brief=brief)
        except Exception as exc:  # noqa: BLE001 - network / parse errors
            print(f"gaji-critic: could not load target ({exc})", file=sys.stderr)
            return 2

    report = score_findings(
        findings,
        rubric=load_rubric(),
        target=target,
        mode=mode,
        viewports=used_viewports,
        preset=args.preset,
    )
    if report.get("preset") and args.preset_strict:
        if apply_strict_preset(report["preset"], strict=True):
            report["exit_code"] = 1
            report["passed"] = False
            report["failed_preset_checks"] = list(report["preset"].get("failed_checks", []))

    if args.json_out:
        out = Path(args.json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(render_json(report), encoding="utf-8")
        print(f"Wrote JSON report: {out}")
    if args.md_out:
        out = Path(args.md_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(render_markdown(report), encoding="utf-8")
        print(f"Wrote Markdown report: {out}")
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(render_html(report), encoding="utf-8")
        print(f"Wrote HTML report: {out}")
    if args.shots_dir and mode == "dom":
        from .audit_dom import save_screenshots

        saved = save_screenshots(findings, args.shots_dir)
        for path in saved:
            print(f"Saved screenshot: {path}")

    sc = report["score"]
    gates_line = "  ".join(f"{g['id']} {g['status'].upper()}" for g in report["gates"])
    slop_ids = ", ".join(report["slop"]["detected_ids"]) or "none"
    print("")
    print(f"gaji-critic {__version__} · {mode} mode · {target}")
    print(
        f"Deterministic score: {sc['deterministic_earned']:g} / {sc['deterministic_max']:g} "
        f"({sc['deterministic_percent']}% · grade {sc['deterministic_grade']})"
    )
    print(
        f"Unmeasured (manual/VLM): {sc['unmeasured_points']:g} of {sc['rubric_total']} rubric points — "
        "not scored by the tool"
    )
    print(f"Gates:  {gates_line}")
    print(f"AI Slop: {report['slop']['detected_count']}/{report['slop']['total_signals']} detected ({slop_ids})")
    if report.get("preset"):
        _print_preset_summary(report["preset"])
    verdict = "PASS" if report["passed"] else "FAIL"
    print(f"Result: {verdict} (exit code {report['exit_code']})")
    return int(report["exit_code"])


def _parse_locks(values: list[str] | None) -> list[str]:
    out: list[str] = []
    for raw in values or []:
        for sel in str(raw).split(","):
            sel = sel.strip()
            if sel and sel not in out:
                out.append(sel)
    return out


def _run_compare(args: argparse.Namespace) -> int:
    invalid = _validate_preset_args(args)
    if invalid is not None:
        return invalid
    locks = _parse_locks(args.lock)
    viewports = args.viewports if args.viewports else [390, 1280]
    try:
        result = compare_ui(
            args.before,
            args.after,
            locked_selectors=locks,
            viewports=viewports,
            static=args.static,
            preset=args.preset,
            preset_strict=args.preset_strict,
        )
    except FileNotFoundError as exc:
        print(f"gaji-critic: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - network / parse errors
        print(f"gaji-critic: compare failed ({exc})", file=sys.stderr)
        return 2

    if args.json_out:
        out = Path(args.json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Wrote JSON comparison: {out}")

    sc = result["score"]
    slop = result["slop"]
    g3 = result["g3"]
    gates = result["gates"]
    ea = result["edit_accuracy"]
    before_verdict = "PASS" if sc["before_passed"] else "FAIL"
    after_verdict = "PASS" if sc["after_passed"] else "FAIL"
    delta = sc["delta"]
    delta_txt = f"+{delta:g}" if delta > 0 else f"{delta:g}"
    gates_line = " · ".join(
        f"{gid} {gates['before'].get(gid, 'unverified').upper()}→{gates['after'].get(gid, 'unverified').upper()}"
        for gid in ("G1", "G2", "G3", "G4")
    )
    fraction = ea["deterministic_fraction"]
    fraction_txt = "—" if fraction is None else f"{fraction:g}"

    print("")
    print(f"gaji-critic {__version__} · compare · {result['mode']} mode")
    print(
        f"Before: {sc['before']:g} / {sc['deterministic_max']:g} ({sc['before_percent']}% · grade {sc['before_grade']}) — {before_verdict}"
    )
    print(
        f"After:  {sc['after']:g} / {sc['deterministic_max']:g} ({sc['after_percent']}% · grade {sc['after_grade']}) — {after_verdict}"
    )
    print(f"Delta:  {delta_txt}")
    print(
        f"Unmeasured (manual/VLM): {sc['unmeasured_points']:g} of {sc['rubric_total']} rubric points — "
        "not scored by the tool"
    )
    print(
        f"Slop:   resolved {len(slop['resolved_ids'])} ({', '.join(slop['resolved_ids']) or 'none'}) · "
        f"new {len(slop['new_ids'])} ({', '.join(slop['new_ids']) or 'none'}) · "
        f"unchanged {len(slop['unchanged_ids'])} ({', '.join(slop['unchanged_ids']) or 'none'})"
    )
    print(f"Gates:  {gates_line}")
    print(f"G3 Locked elements: {g3['status'].upper()} — {g3['message']}")
    for v in g3["violations"][:5]:
        print(f"  - {v['selector']}: {v['message']}")
    print(
        f"Edit accuracy (deterministic): {fraction_txt} · locks {g3['preserved_selectors']}/{len(g3['locked_selectors'])} preserved"
        f" · slop resolved {len(slop['resolved_ids'])}/{slop['before_count']} · new {len(slop['new_ids'])}"
    )
    if result.get("preset"):
        pr = result["preset"]
        mode_txt = "strict" if pr.get("strict") else "advisory"
        print(
            f"Preset: {pr['id']} v{pr['version']} — before {pr['before_fail_count']} fail → after "
            f"{pr['after_fail_count']} fail · resolved {len(pr['resolved_ids'])} "
            f"({', '.join(pr['resolved_ids']) or 'none'}) · new {len(pr['new_ids'])} "
            f"({', '.join(pr['new_ids']) or 'none'}) · unchanged {len(pr['unchanged_ids'])} "
            f"({', '.join(pr['unchanged_ids']) or 'none'}) ({mode_txt})"
        )
    verdict = "PASS" if result["passed"] else "FAIL"
    print(f"Result: {verdict} (exit code {result['exit_code']})")
    return int(result["exit_code"])


def _run_presets(args: argparse.Namespace) -> int:
    presets = list_presets()
    if args.json:
        print(json.dumps(presets, ensure_ascii=False, indent=2))
        return 0
    for preset in presets:
        print(f"{preset['id']} v{preset.get('version', '1.0')} — {preset.get('name', preset['id'])}")
        print(f"  checks: {len(preset['checks'])} · {preset.get('note', '')}")
        for c in preset["checks"]:
            modes = ", ".join(c.get("modes", []))
            print(f"  - {c['id']} [{c.get('severity', '')}] {c['key']:<22} {c.get('title_en', '')}  ({modes})")
    print("")
    print("Usage: gaji-critic audit <target> --preset gaji-studio [--preset-strict]")
    return 0


def _run_rubric(args: argparse.Namespace) -> int:
    rubric = load_rubric()
    if args.json:
        print(json.dumps(rubric, ensure_ascii=False, indent=2))
        return 0
    total_auto = sum(c["auto_points"] for c in rubric["categories"])
    total_manual = sum(c["manual_points"] for c in rubric["categories"])
    print(f"{rubric['id']} (version {rubric['version']}) — {rubric['total_points']} points")
    print(f"  deterministic (auto): {total_auto} pts · manual/VLM (unmeasured): {total_manual} pts")
    for c in rubric["categories"]:
        print(f"  - {c['id']:<24} {c['points']:>3} pts  (auto {c['auto_points']}, manual {c['manual_points']})  {c['name_en']}")
    print("Gates:")
    for g in rubric["gates"]:
        print(f"  - {g['id']} {g['key']}: {g['name_en']}")
    print(f"Slop signals: {len(rubric['slop_signals'])}")
    for s in rubric["slop_signals"]:
        print(f"  - {s['id']} [{s['severity']}] {s['name_en']}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gaji-critic",
        description="Open-source design critic & Korean/English UI slop audit CLI.",
    )
    parser.add_argument("--version", action="version", version=f"gaji-critic {__version__}")
    sub = parser.add_subparsers(dest="command")

    audit = sub.add_parser(
        "audit",
        help="Audit a URL or local HTML file against rubric v1",
        description=(
            "Audit a URL or local HTML file. Uses real Chromium rendering via Playwright when installed "
            "(DOM mode); --static forces the zero-browser HTML/CSS analyzer. Exit code 1 when any "
            "mandatory gate fails."
        ),
    )
    audit.add_argument("target", help="URL (https://...) or local .html file path")
    audit.add_argument(
        "--viewports",
        type=_parse_viewports,
        default=None,
        help="Comma-separated viewport widths for DOM mode (default: 390,768,1280)",
    )
    audit.add_argument("--out", help="Write the standalone visual HTML report to this path")
    audit.add_argument("--json-out", help="Write the machine-readable JSON report to this path")
    audit.add_argument("--md-out", help="Write a Markdown report to this path")
    audit.add_argument("--static", action="store_true", help="Force the zero-browser static analyzer")
    audit.add_argument("--brief", help="Optional brief JSON (e.g. {\"required_keywords\": [\"요금\"]})")
    audit.add_argument("--shots-dir", help="Save clean PNG screenshots per viewport (DOM mode only)")
    audit.add_argument("--no-screenshots", action="store_true", help="Skip screenshots in DOM mode")
    audit.add_argument(
        "--preset",
        help="Evaluate a bundled preset overlay (e.g. gaji-studio: P-01..P-06). Advisory unless --preset-strict",
    )
    audit.add_argument(
        "--preset-strict",
        action="store_true",
        help="Exit 1 when any preset check fails (requires --preset). Never changes the rubric score",
    )
    audit.set_defaults(func=_run_audit)

    compare = sub.add_parser(
        "compare",
        help="Compare before/after UI and enforce G3 locked-element preservation",
        description=(
            "Audit a before/after pair and compare deterministic scores, AI-slop signals and gates. "
            "G3 checks every selector in --lock on both targets (text, attributes/class and, in DOM mode, "
            "computed styles and box diff) and fails on any unexpected mutation. With no --lock, G3 stays "
            "unverified (never auto-passed). Exit 0 when G3 passes or is unverified with no gate regressions; "
            "exit 1 when a locked selector is violated or a gate newly fails."
        ),
    )
    compare.add_argument("before", help="Original HTML file path or URL")
    compare.add_argument("after", help="Edited HTML file path or URL")
    compare.add_argument(
        "--lock",
        action="append",
        default=None,
        help='Comma-separated locked CSS selectors (e.g. ".brand-logo,.primary-cta"); repeatable',
    )
    compare.add_argument(
        "--viewports",
        type=_parse_viewports,
        default=None,
        help="Comma-separated viewport widths for DOM mode (default: 390,1280)",
    )
    compare.add_argument("--static", action="store_true", help="Force the zero-browser static analyzer")
    compare.add_argument("--json-out", help="Write the JSON comparison to this path")
    compare.add_argument(
        "--preset",
        help="Evaluate a bundled preset overlay on both targets (e.g. gaji-studio). Advisory unless --preset-strict",
    )
    compare.add_argument(
        "--preset-strict",
        action="store_true",
        help="Exit 1 when a preset check fails on the after target (requires --preset)",
    )
    compare.set_defaults(func=_run_compare)

    presets = sub.add_parser("presets", help="List bundled preset overlays (e.g. gaji-studio P-01..P-06)")
    presets.add_argument("--json", action="store_true", help="Print the full preset JSON")
    presets.set_defaults(func=_run_presets)

    rubric = sub.add_parser("rubric", help="Print the bundled rubric summary (or full JSON)")
    rubric.add_argument("--json", action="store_true", help="Print the full rubric JSON")
    rubric.set_defaults(func=_run_rubric)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
