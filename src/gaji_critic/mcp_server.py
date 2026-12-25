"""Optional MCP server for gaji-critic (stdio, read-only).

Requires the optional ``mcp`` extra (``pip install "gaji-critic[mcp]"``,
``mcp>=1.30,<3``). The core package and the ``[playwright]`` extra stay
zero-MCP-dependency: this module only imports the MCP SDK inside
``build_server()`` / ``main()``.

Supported SDKs (picked at runtime):

* ``mcp`` v2 — ``MCPServer`` (``mcp.server.mcpserver`` / ``mcp.server``)
* ``mcp`` v1 — ``FastMCP`` (``mcp.server.fastmcp``)

Design constraints:

* transport defaults to **stdio** (no socket, no HTTP server is started),
* **read-only**: the tools only read the target HTML file/URL and return a report,
* **zero paid API calls** and **zero outbound telemetry** — the same deterministic
  engine as the CLI; manual/VLM criteria stay ``unmeasured``,
* two tools are exposed: ``audit_ui`` and ``compare_ui``.

Run::

    python -m gaji_critic.mcp_server
    gaji-critic-mcp
    uv run --with mcp --with-editable . python -m gaji_critic.mcp_server
"""

from __future__ import annotations

import sys
from typing import Any

from . import __version__
from .compare import DEFAULT_VIEWPORTS
from .compare import audit_target as _audit_target
from .compare import compare_ui as _compare_ui_impl
from .preset import compact_preset, load_preset

SERVER_NAME = "gaji-critic"
INSTRUCTIONS = (
    "Read-only design critic tools for Korean/English UI audits. "
    "audit_ui scores one page against the open deterministic rubric (59 measurable points of 100; "
    "manual/VLM criteria are reported as unmeasured) and lists AI-slop signals with CSS selectors and fixes. "
    "compare_ui compares a before/after pair, reports the score delta, resolved/new/unchanged slop signals, "
    "and enforces G3 locked-element preservation with exact diff evidence. "
    "Both tools also evaluate the opt-in gaji-studio preset overlay (P-01..P-06: accent stripes, redundant "
    "radios, native file inputs, asymmetric card padding, 390px single-character wraps, clipped chips) "
    "and return it under 'preset'. Preset checks are advisory and never change the 100-point rubric score. "
    "No paid API calls, no outbound telemetry, no file writes."
)


def _normalize_viewports(viewports: list[int] | tuple[int, ...] | None) -> list[int]:
    out: list[int] = []
    for v in viewports or DEFAULT_VIEWPORTS:
        try:
            iv = int(v)
        except (TypeError, ValueError):
            continue
        if 200 <= iv <= 4000 and iv not in out:
            out.append(iv)
    out.sort()
    return out or list(DEFAULT_VIEWPORTS)


def _lean_audit(report: dict, notes: list[str] | None = None) -> dict:
    sc = report["score"]
    gates = []
    for g in report["gates"]:
        gates.append(
            {
                "id": g["id"],
                "key": g.get("key", ""),
                "status": g["status"],
                "checks": [
                    {
                        "id": c["id"],
                        "status": c["status"],
                        "message": c["message"],
                        "items": c.get("items", [])[:5],
                    }
                    for c in g.get("checks", [])
                ],
            }
        )

    signals = []
    selector_hits = []
    for s in report["slop"]["signals"]:
        if not s["detected"]:
            continue
        signals.append(
            {
                "id": s["id"],
                "name_en": s["name_en"],
                "severity": s["severity"],
                "count": s["count"],
                "fix_en": s["fix_en"],
                "hits": s.get("hits", [])[:5],
            }
        )
        for hit in s.get("hits", [])[:3]:
            selector_hits.append(
                {
                    "slop": s["id"],
                    "selector": hit.get("selector"),
                    "viewport": hit.get("viewport"),
                    "message": hit.get("message"),
                    "penalty": hit.get("penalty"),
                }
            )

    selector_evidence = []
    seen = set()
    for ev in report.get("evidence", []):
        key = (ev.get("rule_id"), ev.get("selector"), ev.get("viewport"))
        if key in seen:
            continue
        seen.add(key)
        selector_evidence.append(
            {
                "rule_id": ev.get("rule_id"),
                "slop": ev.get("slop"),
                "selector": ev.get("selector"),
                "viewport": ev.get("viewport"),
                "message": ev.get("message"),
            }
        )
        if len(selector_evidence) >= 30:
            break

    fix_plan = [
        {
            "rule_id": f["rule_id"],
            "title_en": f["title_en"],
            "points_lost": f["points_lost"],
            "fix_en": f["fix_en"],
            "first_selector": f.get("first_selector"),
        }
        for f in report.get("fix_plan", [])[:10]
    ]

    return {
        "target": report["target"],
        "mode": report["mode"],
        "viewports": report.get("viewports", []),
        "score": {
            "deterministic_earned": sc["deterministic_earned"],
            "deterministic_max": sc["deterministic_max"],
            "deterministic_percent": sc["deterministic_percent"],
            "deterministic_grade": sc["deterministic_grade"],
            "rubric_total": sc["rubric_total"],
            "unmeasured_points": sc["unmeasured_points"],
            "unmeasured_status": sc["unmeasured_status"],
        },
        "passed": report["passed"],
        "exit_code": report["exit_code"],
        "failed_gates": report.get("failed_gates", []),
        "unverified_gates": report.get("unverified_gates", []),
        "gates": gates,
        "slop": {
            "detected_ids": report["slop"]["detected_ids"],
            "detected_count": report["slop"]["detected_count"],
            "total_signals": report["slop"]["total_signals"],
            "signals": signals,
            "selector_hits": selector_hits[:12],
        },
        "selector_evidence": selector_evidence,
        "fix_plan": fix_plan,
        "preset": compact_preset(report.get("preset")),
        "notes": (notes if notes is not None else report.get("notes", []))[:6],
    }


def _lean_compare(result: dict) -> dict:
    return {
        "before": result["targets"]["before"],
        "after": result["targets"]["after"],
        "mode": result["mode"],
        "viewports": result["viewports"],
        "before_score": result["before_score"],
        "after_score": result["after_score"],
        "delta": result["delta"],
        "score": result["score"],
        "before_passed": result["score"]["before_passed"],
        "after_passed": result["score"]["after_passed"],
        "slop": {
            "before_ids": result["slop"]["before_ids"],
            "after_ids": result["slop"]["after_ids"],
            "resolved_ids": result["slop"]["resolved_ids"],
            "new_ids": result["slop"]["new_ids"],
            "unchanged_ids": result["slop"]["unchanged_ids"],
            "resolved": result["slop"]["resolved"],
            "new": result["slop"]["new"],
            "unchanged": result["slop"]["unchanged"],
        },
        "gates": result["gates"],
        "g3": result["g3"],
        "edit_accuracy": result["edit_accuracy"],
        "passed": result["passed"],
        "exit_code": result["exit_code"],
        "honesty_note": result["honesty_note"],
        "preset": result.get("preset"),
        "notes": result.get("notes", [])[:6],
    }


def audit_ui(
    target: str,
    viewports: list[int] | None = None,
    static: bool = False,
    preset: str | None = "gaji-studio",
) -> dict:
    """Audit one UI target (local HTML file or http(s) URL) and return lean structured JSON.

    Args:
        target: Local HTML file path or http(s) URL.
        viewports: Viewport widths for DOM rendering. Defaults to [390, 1280].
        static: Force zero-browser static HTML/CSS analysis (default False: DOM when Playwright is installed).
        preset: Bundled preset overlay id evaluated on the page (default "gaji-studio" = P-01..P-06).
            Pass None or "" to skip preset evaluation. Preset results are advisory and never change
            the 100-point rubric score or the exit code.
    """

    preset_id = preset or None
    if preset_id:
        load_preset(preset_id)
    res = _audit_target(
        str(target), viewports=_normalize_viewports(viewports), static=bool(static), preset=preset_id
    )
    return _lean_audit(res["report"], notes=res.get("notes", []))


def compare_ui(
    before: str,
    after: str,
    locked_selectors: list[str] | None = None,
    viewports: list[int] | None = None,
    static: bool = False,
    preset: str | None = "gaji-studio",
) -> dict:
    """Compare a before/after UI pair: score delta, slop diff and G3 locked-selector violation report.

    Args:
        before: Original HTML file path or http(s) URL.
        after: Edited HTML file path or http(s) URL.
        locked_selectors: CSS selectors of brand-locked elements that must not change.
            Empty or omitted keeps G3 ``unverified`` (never auto-passed).
        viewports: Viewport widths for DOM rendering. Defaults to [390, 1280].
        static: Force zero-browser static HTML/CSS analysis for both targets.
        preset: Bundled preset overlay id evaluated on both targets (default "gaji-studio").
            Pass None or "" to skip. Preset results are advisory (resolved/new/unchanged lists).
    """

    preset_id = preset or None
    if preset_id:
        load_preset(preset_id)
    result = _compare_ui_impl(
        str(before),
        str(after),
        locked_selectors=list(locked_selectors or []),
        viewports=tuple(_normalize_viewports(viewports)),
        static=bool(static),
        preset=preset_id,
    )
    return _lean_compare(result)


def _load_server_class() -> tuple[Any, str]:
    """Return ``(ServerClass, sdk_generation)`` for mcp SDK v2 (MCPServer) or v1 (FastMCP)."""

    try:
        from mcp.server.mcpserver import MCPServer

        return MCPServer, "v2"
    except Exception:
        pass
    try:
        from mcp.server import MCPServer  # type: ignore[attr-defined]

        return MCPServer, "v2"
    except Exception:
        pass
    try:
        from mcp.server.fastmcp import FastMCP

        return FastMCP, "v1"
    except Exception:
        pass
    raise RuntimeError(
        "The optional 'mcp' package is not installed. Install with: pip install \"gaji-critic[mcp]\" "
        "(mcp>=1.30,<3), or run: uv run --with mcp --with-editable . python -m gaji_critic.mcp_server"
    )


def mcp_available() -> bool:
    """True when a supported MCP SDK (v1 FastMCP or v2 MCPServer) can be imported."""

    try:
        _load_server_class()
    except RuntimeError:
        return False
    return True


def _tool_annotations() -> Any:
    try:
        from mcp.types import ToolAnnotations
    except Exception:
        return None
    # mcp v2 uses snake_case field names; mcp v1 uses camelCase.
    for kwargs in (
        {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
        {"read_only_hint": True, "destructive_hint": False, "idempotent_hint": True, "open_world_hint": False},
    ):
        try:
            return ToolAnnotations(**kwargs)
        except Exception:
            continue
    return None


def build_server() -> Any:
    """Build the MCP server with the two read-only tools registered."""

    server_cls, api = _load_server_class()
    try:
        server = server_cls(name=SERVER_NAME, instructions=INSTRUCTIONS, log_level="WARNING")
    except TypeError:  # pragma: no cover - SDK without log_level
        server = server_cls(name=SERVER_NAME, instructions=INSTRUCTIONS)
    annotations = _tool_annotations()
    for fn in (audit_ui, compare_ui):
        if annotations is not None:
            try:
                server.tool(annotations=annotations)(fn)
                continue
            except Exception:
                pass
        server.tool()(fn)
    try:
        server._gaji_critic_mcp_api = api  # type: ignore[attr-defined]
    except Exception:
        pass
    return server


def main() -> int:
    """Entry point: run the stdio MCP server (never starts a network listener)."""

    try:
        server = build_server()
    except RuntimeError as exc:
        print(f"gaji-critic-mcp: {exc}", file=sys.stderr)
        return 1
    try:
        server.run(transport="stdio")
    except TypeError:  # pragma: no cover - older SDK without transport kwarg
        server.run()
    except KeyboardInterrupt:
        return 0
    return 0


__all__ = [
    "INSTRUCTIONS",
    "SERVER_NAME",
    "__version__",
    "audit_ui",
    "build_server",
    "compare_ui",
    "main",
    "mcp_available",
]


if __name__ == "__main__":
    raise SystemExit(main())
