"""Command-line interface for gaji-critic.

    gaji-critic audit <url_or_file> [--viewports 390,768,1280]
        [--out report.html] [--json-out report.json] [--md-out report.md]
        [--static] [--brief brief.json] [--shots-dir DIR]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .audit_html import Findings, audit_html_file, audit_url_static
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


def _run_audit(args: argparse.Namespace) -> int:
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
    )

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
    verdict = "PASS" if report["passed"] else "FAIL"
    print(f"Result: {verdict} (exit code {report['exit_code']})")
    return int(report["exit_code"])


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
    audit.set_defaults(func=_run_audit)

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
