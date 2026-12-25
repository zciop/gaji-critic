"""Before/After UI comparison and Brand Lock preservation (G3) for gaji-critic.

``compare_ui(before, after, ...)`` audits two targets (local HTML files or
http(s) URLs) with the same deterministic rubric used by ``gaji-critic audit``
and adds what a single-page audit cannot know:

* the **score delta** between before and after (deterministic score out of 59;
  the 41 manual/VLM points stay honestly unmeasured),
* which AI-slop signals were **resolved**, which are **new**, and which are
  **unchanged**,
* **G3 — locked selector preservation**: every selector in ``locked_selectors``
  is looked up in both documents and compared (text content, attributes, CSS
  class list and, in DOM mode, key computed styles and geometry/box diff).
  Any unexpected mutation fails G3 with exact diff evidence. When no locked
  selector is supplied, G3 stays ``unverified`` — it is never auto-passed.
* an honest **edit-accuracy** summary: a deterministic fraction of preserved
  locked selectors and resolved slop signals, while the subjective
  "does this match the feedback?" part stays ``unmeasured``.

Exit-code convention used by the CLI (returned in the result as ``exit_code``):
``0`` when G3 passes, or when G3 is unverified (no locked selectors) and no
gate regressed; ``1`` when any locked selector is violated or a gate newly
fails compared with ``before``.
"""

from __future__ import annotations

import re
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

from . import __version__
from .audit_html import (
    HtmlNode,
    StyledNode,
    audit_html_source,
    parse_html,
    selector_matches,
)
from .scorer import REPORT_SCHEMA_VERSION, load_rubric, score_findings

DEFAULT_VIEWPORTS = (390, 1280)
USER_AGENT = f"gaji-critic/{__version__} (+https://github.com/zciop/gaji-critic)"

# Geometry tolerances used in DOM mode. A locked element may move slightly when
# surrounding content is fixed; only a real box change counts as a mutation.
GEOMETRY_SIZE_TOL_PX = 4.0
GEOMETRY_SIZE_TOL_RATIO = 0.05
GEOMETRY_POS_TOL_PX = 24.0

# Attributes compared for a locked element (static + DOM).
LOCKED_ATTR_KEYS = (
    "id",
    "class",
    "href",
    "src",
    "alt",
    "title",
    "role",
    "aria-label",
    "aria-labelledby",
    "aria-hidden",
    "type",
    "for",
    "width",
    "height",
    "style",
    "onclick",
    "target",
)

# Computed-style properties compared for a locked element in DOM mode.
LOCKED_STYLE_KEYS = (
    "color",
    "background-color",
    "background-image",
    "font-family",
    "font-size",
    "font-weight",
    "font-style",
    "line-height",
    "letter-spacing",
    "text-transform",
    "text-align",
    "word-break",
    "white-space",
    "border-top-width",
    "border-right-width",
    "border-bottom-width",
    "border-left-width",
    "border-top-style",
    "border-right-style",
    "border-bottom-style",
    "border-left-style",
    "border-radius",
    "box-shadow",
    "display",
    "visibility",
    "opacity",
    "position",
    "padding-top",
    "padding-right",
    "padding-bottom",
    "padding-left",
)

SKIP_LOCK_CHILDREN = {"script", "style", "template", "noscript"}


# ---------------------------------------------------------------------------
# Normalization helpers
# ---------------------------------------------------------------------------


def _norm_text(value: str | None) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def _norm_attr(name: str, value: str | None) -> str:
    v = _norm_text(value)
    if name == "class":
        return " ".join(sorted(t for t in v.split(" ") if t))
    if name == "style":
        return "; ".join(part.strip() for part in v.split(";") if part.strip())
    return v


def _norm_locks(locked_selectors: list[str] | tuple[str, ...] | None) -> list[str]:
    out: list[str] = []
    for raw in locked_selectors or []:
        for sel in str(raw).split(","):
            sel = sel.strip()
            if sel and sel not in out:
                out.append(sel)
    return out


def _norm_viewports(viewports: list[int] | tuple[int, ...] | None) -> list[int]:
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


def _truncate(value: str, limit: int = 240) -> str:
    return value if len(value) <= limit else value[: limit - 1] + "…"


# ---------------------------------------------------------------------------
# Target loading / auditing
# ---------------------------------------------------------------------------


def _is_url(target: str) -> bool:
    return target.startswith(("http://", "https://"))


def _assert_local_target(target: str) -> None:
    if _is_url(target):
        return
    p = Path(target).expanduser()
    if not p.exists():
        raise FileNotFoundError(f"Target not found: {target}")


def _fetch_html(target: str, timeout: float = 20.0) -> str:
    if _is_url(target):
        req = urllib.request.Request(target, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - user-supplied target
            raw = resp.read()
            charset = resp.headers.get_content_charset() or "utf-8"
        return raw.decode(charset, errors="replace")
    p = Path(target).expanduser()
    return p.read_text(encoding="utf-8", errors="replace")


def _audit_static(target: str, preset: str | None = None) -> dict:
    html = _fetch_html(target)
    findings = audit_html_source(html, target=target)
    report = score_findings(
        findings,
        rubric=load_rubric(),
        target=target,
        mode="static",
        viewports=[],
        preset=preset,
    )
    return {
        "target": target,
        "mode": "static",
        "report": report,
        "html": html,
        "nodes_by_viewport": {},
        "notes": list(findings.notes),
    }


def _audit_dom(target: str, *, viewports: list[int], collect_nodes: bool = False, preset: str | None = None) -> dict:
    from .audit_dom import audit_dom

    findings = audit_dom(
        target,
        viewports=list(viewports),
        screenshots=False,
        highlight=False,
        collect_nodes=collect_nodes,
    )
    report = score_findings(
        findings,
        rubric=load_rubric(),
        target=target,
        mode="dom",
        viewports=list(viewports),
        preset=preset,
    )
    return {
        "target": target,
        "mode": "dom",
        "report": report,
        "html": None,
        "nodes_by_viewport": dict(findings.collected_nodes) if collect_nodes else {},
        "notes": list(findings.notes),
    }


def audit_target(
    target: str,
    *,
    viewports: list[int] | tuple[int, ...] | None = None,
    static: bool = False,
    preset: str | None = None,
) -> dict:
    """Audit one target (local file or URL) with DOM mode when available, else static.

    Returns ``{"target", "mode", "report", "notes"}``. Used by the MCP ``audit_ui``
    tool; ``compare_ui`` uses the internal helpers that also keep nodes/HTML.
    """

    target = str(target)
    vps = _norm_viewports(viewports)
    _assert_local_target(target)
    notes: list[str] = []
    if not static:
        from .audit_dom import playwright_available

        if playwright_available():
            try:
                res = _audit_dom(target, viewports=vps, collect_nodes=False, preset=preset)
                res["notes"] = notes + res["notes"]
                return res
            except FileNotFoundError:
                raise
            except Exception as exc:  # noqa: BLE001 - browser failures fall back to static
                notes.append(f"DOM mode unavailable or failed ({exc}); falling back to static analysis.")
        else:
            notes.append("Playwright is not installed; running static HTML/CSS analysis.")
    res = _audit_static(target, preset=preset)
    res["notes"] = notes + res["notes"]
    return res


# ---------------------------------------------------------------------------
# Locked selector signatures — static mode (HTML tree)
# ---------------------------------------------------------------------------


def _match_static(root: HtmlNode, selector: str) -> list[HtmlNode]:
    matches: list[HtmlNode] = []

    def walk(node: HtmlNode) -> None:
        for ch in node.children:
            if not isinstance(ch, HtmlNode):
                continue
            if selector_matches(selector, ch):
                matches.append(ch)
            walk(ch)

    walk(root)
    return matches


def _html_sig(node: HtmlNode) -> dict:
    attrs = {}
    for k, v in sorted(node.attrs.items()):
        if k in LOCKED_ATTR_KEYS or k.startswith("data-"):
            attrs[k] = _norm_attr(k, v)
    children = [_html_sig(ch) for ch in node.children if isinstance(ch, HtmlNode) and ch.tag not in SKIP_LOCK_CHILDREN]
    return {
        "tag": node.tag,
        "attrs": attrs,
        "text": _norm_text(node.text_content()),
        "children": children,
    }


def _sig_label(sig: dict, path: str) -> str:
    attrs = sig.get("attrs", {})
    tag = sig.get("tag", "?")
    label = tag
    if attrs.get("id"):
        label += "#" + attrs["id"]
    classes = attrs.get("class", "").split()
    if classes:
        label += "." + ".".join(classes[:3])
    return f"{path} > {label}" if path else label


def _diff_html_sigs(
    before: dict,
    after: dict,
    *,
    path: str = "",
    diffs: list[dict] | None = None,
    limit: int = 20,
) -> list[dict]:
    diffs = diffs if diffs is not None else []
    if len(diffs) >= limit:
        return diffs
    here = _sig_label(before, path)
    if before.get("tag") != after.get("tag"):
        diffs.append(
            {
                "kind": "tag",
                "path": path or before.get("tag", ""),
                "before": before.get("tag"),
                "after": after.get("tag"),
            }
        )
        return diffs
    b_attrs = before.get("attrs", {})
    a_attrs = after.get("attrs", {})
    for key in sorted(set(b_attrs) | set(a_attrs)):
        if b_attrs.get(key) != a_attrs.get(key):
            diffs.append(
                {
                    "kind": "attribute",
                    "name": key,
                    "path": here,
                    "before": b_attrs.get(key),
                    "after": a_attrs.get(key),
                }
            )
            if len(diffs) >= limit:
                return diffs
    if before.get("text") != after.get("text"):
        diffs.append(
            {
                "kind": "text",
                "path": here,
                "before": _truncate(before.get("text", "")),
                "after": _truncate(after.get("text", "")),
            }
        )
        if len(diffs) >= limit:
            return diffs
    b_children = before.get("children", [])
    a_children = after.get("children", [])
    if len(b_children) != len(a_children):
        diffs.append(
            {
                "kind": "children_count",
                "path": here,
                "before": len(b_children),
                "after": len(a_children),
            }
        )
        if len(diffs) >= limit:
            return diffs
    for i in range(min(len(b_children), len(a_children))):
        _diff_html_sigs(b_children[i], a_children[i], path=here, diffs=diffs, limit=limit)
        if len(diffs) >= limit:
            break
    return diffs


def _check_static_selector(selector: str, before_root: HtmlNode, after_root: HtmlNode) -> dict:
    before_nodes = _match_static(before_root, selector)
    after_nodes = _match_static(after_root, selector)
    check = {
        "selector": selector,
        "check": "locked_selector",
        "basis": "static",
        "status": "unverified",
        "matched_before": len(before_nodes),
        "matched_after": len(after_nodes),
        "diffs": [],
        "message": "",
    }
    if not before_nodes:
        check["message"] = (
            f"Locked selector {selector!r} matched no element in before — cannot verify (stays unverified)."
        )
        check["matched_before"] = 0
        check["matched_after"] = len(after_nodes)
        return check
    if not after_nodes:
        check["status"] = "fail"
        check["diffs"] = [{"kind": "missing_after", "path": selector, "before": len(before_nodes), "after": 0}]
        check["message"] = (
            f"Locked selector {selector!r} matched {len(before_nodes)} element(s) in before but none in after."
        )
        return check
    if len(before_nodes) != len(after_nodes):
        check["status"] = "fail"
        check["diffs"] = [
            {
                "kind": "match_count",
                "path": selector,
                "before": len(before_nodes),
                "after": len(after_nodes),
            }
        ]
        check["message"] = (
            f"Locked selector {selector!r} matched {len(before_nodes)} element(s) in before and "
            f"{len(after_nodes)} in after."
        )
        return check
    diffs: list[dict] = []
    for b_node, a_node in zip(before_nodes, after_nodes, strict=True):
        _diff_html_sigs(_html_sig(b_node), _html_sig(a_node), diffs=diffs)
    check["diffs"] = diffs
    if diffs:
        check["status"] = "fail"
        first = diffs[0]
        detail = first.get("name") or first.get("kind")
        check["message"] = (
            f"Locked selector {selector!r} changed ({len(diffs)} diff(s); first: {detail} at {first.get('path')})."
        )
    else:
        check["status"] = "pass"
        check["message"] = (
            f"Locked selector {selector!r} preserved ({len(before_nodes)} element(s); tag, attributes, class, "
            "text and subtree identical)."
        )
    return check


# ---------------------------------------------------------------------------
# Locked selector signatures — DOM mode (computed styles + geometry)
# ---------------------------------------------------------------------------


class _DomAdapter:
    """HTMLNode-compatible view over a DOM StyledNode so ``selector_matches`` can be reused."""

    __slots__ = ("node", "tag", "attrs", "_classes", "parent", "children")

    def __init__(self, node: StyledNode) -> None:
        self.node = node
        self.tag = node.tag
        cls = list(node.classes)
        attrs = dict(node.attrs)
        attrs["class"] = " ".join(cls)
        if node.id:
            attrs["id"] = node.id
        self.attrs = attrs
        self._classes = cls
        self.parent: _DomAdapter | None = None
        self.children: list[_DomAdapter] = []

    def classes(self) -> list[str]:
        return self._classes


def _dom_matches(nodes: list[StyledNode], selector: str) -> list[StyledNode]:
    adapters = [_DomAdapter(n) for n in nodes]
    for i, n in enumerate(nodes):
        parent_idx = n.parent
        if parent_idx is not None and 0 <= parent_idx < len(adapters):
            adapters[i].parent = adapters[parent_idx]
            adapters[parent_idx].children.append(adapters[i])
    return [a.node for a in adapters if selector_matches(selector, a)]


def _dom_sig(node: StyledNode) -> dict:
    attrs = {}
    for k, v in sorted(node.attrs.items()):
        if k in LOCKED_ATTR_KEYS or k.startswith("data-"):
            attrs[k] = _norm_attr(k, v)
    attrs["class"] = " ".join(sorted(node.classes))
    if node.id:
        attrs["id"] = node.id
    style = {}
    for key in LOCKED_STYLE_KEYS:
        val = node.style.get(key)
        if val is not None:
            style[key] = _norm_text(str(val))
    rect = None
    if isinstance(node.rect, dict):
        try:
            rect = {k: round(float(node.rect.get(k, 0.0)), 1) for k in ("x", "y", "w", "h")}
        except (TypeError, ValueError):
            rect = None
    return {
        "tag": node.tag,
        "attrs": attrs,
        "text": _norm_text(node.text),
        "style": style,
        "rect": rect,
    }


def _geometry_diff(before_rect: dict | None, after_rect: dict | None, viewport: int) -> dict | None:
    if not before_rect or not after_rect:
        return None
    dx = round(after_rect["x"] - before_rect["x"], 1)
    dy = round(after_rect["y"] - before_rect["y"], 1)
    dw = round(after_rect["w"] - before_rect["w"], 1)
    dh = round(after_rect["h"] - before_rect["h"], 1)
    tol_w = max(GEOMETRY_SIZE_TOL_PX, abs(before_rect["w"]) * GEOMETRY_SIZE_TOL_RATIO)
    tol_h = max(GEOMETRY_SIZE_TOL_PX, abs(before_rect["h"]) * GEOMETRY_SIZE_TOL_RATIO)
    exceeded = abs(dx) > GEOMETRY_POS_TOL_PX or abs(dy) > GEOMETRY_POS_TOL_PX or abs(dw) > tol_w or abs(dh) > tol_h
    return {
        "kind": "geometry",
        "viewport": viewport,
        "before": before_rect,
        "after": after_rect,
        "dx": dx,
        "dy": dy,
        "dw": dw,
        "dh": dh,
        "exceeded": exceeded,
    }


def _diff_dom_sigs(
    before: dict,
    after: dict,
    *,
    viewport: int,
    path: str = "",
    diffs: list[dict] | None = None,
    geometry: list[dict] | None = None,
    limit: int = 20,
) -> list[dict]:
    diffs = diffs if diffs is not None else []
    here = _sig_label(before, path)
    if before.get("tag") != after.get("tag"):
        diffs.append(
            {
                "kind": "tag",
                "viewport": viewport,
                "path": path or before.get("tag", ""),
                "before": before.get("tag"),
                "after": after.get("tag"),
            }
        )
        return diffs
    b_attrs = before.get("attrs", {})
    a_attrs = after.get("attrs", {})
    for key in sorted(set(b_attrs) | set(a_attrs)):
        if b_attrs.get(key) != a_attrs.get(key):
            diffs.append(
                {
                    "kind": "class" if key == "class" else "attribute",
                    "name": key,
                    "viewport": viewport,
                    "path": here,
                    "before": b_attrs.get(key),
                    "after": a_attrs.get(key),
                }
            )
            if len(diffs) >= limit:
                return diffs
    if before.get("text") != after.get("text"):
        diffs.append(
            {
                "kind": "text",
                "viewport": viewport,
                "path": here,
                "before": _truncate(before.get("text", "")),
                "after": _truncate(after.get("text", "")),
            }
        )
        if len(diffs) >= limit:
            return diffs
    b_style = before.get("style", {})
    a_style = after.get("style", {})
    for key in sorted(set(b_style) | set(a_style)):
        if b_style.get(key) != a_style.get(key):
            diffs.append(
                {
                    "kind": "style",
                    "property": key,
                    "viewport": viewport,
                    "path": here,
                    "before": _truncate(str(b_style.get(key, ""))),
                    "after": _truncate(str(a_style.get(key, ""))),
                }
            )
            if len(diffs) >= limit:
                return diffs
    geo = _geometry_diff(before.get("rect"), after.get("rect"), viewport)
    if geo is not None:
        if geometry is not None:
            geometry.append(geo)
        if geo["exceeded"]:
            diffs.append(geo)
    return diffs


def _check_dom_selector(
    selector: str,
    before_nodes_by_vp: dict,
    after_nodes_by_vp: dict,
    viewports: list[int],
) -> dict:
    per_viewport: dict[str, dict] = {}
    matched_before_any = False
    failed_vps: list[int] = []
    passed_vps: list[int] = []

    for vp in viewports:
        before_nodes = before_nodes_by_vp.get(vp, [])
        after_nodes = after_nodes_by_vp.get(vp, [])
        b_matches = _dom_matches(before_nodes, selector)
        a_matches = _dom_matches(after_nodes, selector)
        vp_check = {
            "viewport": vp,
            "status": "unverified",
            "matched_before": len(b_matches),
            "matched_after": len(a_matches),
            "diffs": [],
            "geometry": [],
            "message": "",
        }
        if not b_matches:
            vp_check["message"] = f"Locked selector {selector!r} matched no element in before at {vp}px."
            per_viewport[str(vp)] = vp_check
            continue
        matched_before_any = True
        if not a_matches:
            vp_check["status"] = "fail"
            vp_check["diffs"] = [
                {"kind": "missing_after", "viewport": vp, "path": selector, "before": len(b_matches), "after": 0}
            ]
            vp_check["message"] = (
                f"Locked selector {selector!r} matched {len(b_matches)} element(s) in before but none in after at {vp}px."
            )
            failed_vps.append(vp)
            per_viewport[str(vp)] = vp_check
            continue
        if len(b_matches) != len(a_matches):
            vp_check["status"] = "fail"
            vp_check["diffs"] = [
                {
                    "kind": "match_count",
                    "viewport": vp,
                    "path": selector,
                    "before": len(b_matches),
                    "after": len(a_matches),
                }
            ]
            vp_check["message"] = (
                f"Locked selector {selector!r} matched {len(b_matches)} element(s) in before and "
                f"{len(a_matches)} in after at {vp}px."
            )
            failed_vps.append(vp)
            per_viewport[str(vp)] = vp_check
            continue
        diffs: list[dict] = []
        geometry: list[dict] = []
        for b_node, a_node in zip(b_matches, a_matches, strict=True):
            _diff_dom_sigs(
                _dom_sig(b_node),
                _dom_sig(a_node),
                viewport=vp,
                diffs=diffs,
                geometry=geometry,
            )
        vp_check["diffs"] = diffs
        vp_check["geometry"] = geometry
        if diffs:
            vp_check["status"] = "fail"
            first = diffs[0]
            detail = first.get("property") or first.get("name") or first.get("kind")
            vp_check["message"] = (
                f"Locked selector {selector!r} changed at {vp}px ({len(diffs)} diff(s); first: {detail})."
            )
            failed_vps.append(vp)
        else:
            vp_check["status"] = "pass"
            vp_check["message"] = (
                f"Locked selector {selector!r} preserved at {vp}px ({len(b_matches)} element(s); text, attributes, "
                "computed styles and box within tolerance)."
            )
            passed_vps.append(vp)
        per_viewport[str(vp)] = vp_check

    all_diffs = [d for vp in viewports for d in per_viewport[str(vp)].get("diffs", [])]
    check = {
        "selector": selector,
        "check": "locked_selector",
        "basis": "dom",
        "status": "unverified",
        "matched_before": max((v["matched_before"] for v in per_viewport.values()), default=0),
        "matched_after": max((v["matched_after"] for v in per_viewport.values()), default=0),
        "viewports": per_viewport,
        "diffs": all_diffs[:40],
        "message": "",
    }
    if failed_vps:
        check["status"] = "fail"
        check["message"] = (
            f"Locked selector {selector!r} violated at {', '.join(str(v) + 'px' for v in failed_vps)} "
            f"({len(all_diffs)} diff(s))."
        )
    elif not matched_before_any:
        check["message"] = (
            f"Locked selector {selector!r} matched no element in before — cannot verify (stays unverified)."
        )
    elif len(passed_vps) == len(viewports):
        check["status"] = "pass"
        check["message"] = (
            f"Locked selector {selector!r} preserved at {', '.join(str(v) + 'px' for v in viewports)} "
            "(text, attributes, computed styles and box within tolerance)."
        )
    else:
        check["message"] = (
            f"Locked selector {selector!r} could not be verified at every viewport "
            f"({len(passed_vps)}/{len(viewports)} pass)."
        )
    return check


# ---------------------------------------------------------------------------
# Comparison assembly
# ---------------------------------------------------------------------------


def _gate_status_map(report: dict) -> dict[str, str]:
    return {g["id"]: g["status"] for g in report.get("gates", [])}


def _slop_diff(before_report: dict, after_report: dict, rubric: dict) -> dict:
    before_ids = list(before_report["slop"]["detected_ids"])
    after_ids = list(after_report["slop"]["detected_ids"])
    resolved_ids = [s for s in before_ids if s not in after_ids]
    new_ids = [s for s in after_ids if s not in before_ids]
    unchanged_ids = [s for s in before_ids if s in after_ids]
    meta = {s["id"]: s for s in rubric["slop_signals"]}

    def _detail(ids: list[str]) -> list[dict]:
        out = []
        for sid in ids:
            m = meta.get(sid, {})
            out.append(
                {
                    "id": sid,
                    "key": m.get("key", ""),
                    "name_en": m.get("name_en", sid),
                    "name_ko": m.get("name_ko", sid),
                    "severity": m.get("severity", ""),
                    "fix_en": m.get("fix_en", ""),
                    "fix_ko": m.get("fix_ko", ""),
                }
            )
        return out

    return {
        "before_ids": before_ids,
        "after_ids": after_ids,
        "before_count": len(before_ids),
        "after_count": len(after_ids),
        "resolved_ids": resolved_ids,
        "new_ids": new_ids,
        "unchanged_ids": unchanged_ids,
        "resolved": _detail(resolved_ids),
        "new": _detail(new_ids),
        "unchanged": _detail(unchanged_ids),
    }


def _report_summary(report: dict) -> dict:
    sc = report["score"]
    return {
        "target": report["target"],
        "mode": report["mode"],
        "viewports": report.get("viewports", []),
        "deterministic_earned": sc["deterministic_earned"],
        "deterministic_max": sc["deterministic_max"],
        "deterministic_percent": sc["deterministic_percent"],
        "deterministic_grade": sc["deterministic_grade"],
        "rubric_total": sc["rubric_total"],
        "unmeasured_points": sc["unmeasured_points"],
        "passed": report["passed"],
        "exit_code": report["exit_code"],
        "failed_gates": report.get("failed_gates", []),
        "unverified_gates": report.get("unverified_gates", []),
        "gates": [{"id": g["id"], "status": g["status"]} for g in report.get("gates", [])],
        "slop_detected_ids": report["slop"]["detected_ids"],
        "fix_plan": [
            {
                "rule_id": f["rule_id"],
                "title_en": f["title_en"],
                "points_lost": f["points_lost"],
                "fix_en": f["fix_en"],
                "first_selector": f.get("first_selector"),
            }
            for f in report.get("fix_plan", [])[:8]
        ],
    }


def _build_g3(
    *,
    mode: str,
    locks: list[str],
    before_res: dict,
    after_res: dict,
    viewports: list[int],
) -> dict:
    rubric = load_rubric()
    meta = next((g for g in rubric["gates"] if g["id"] == "G3"), {})
    g3 = {
        "gate": "G3",
        "key": meta.get("key", "locked_elements_preserved"),
        "name_en": meta.get("name_en", "Locked elements preserved"),
        "name_ko": meta.get("name_ko", "승인 요소 보존"),
        "status": "unverified",
        "basis": mode,
        "locked_selectors": list(locks),
        "matched_selectors": 0,
        "preserved_selectors": 0,
        "violated_selectors": 0,
        "unverified_selectors": 0,
        "checks": [],
        "violations": [],
        "message": "",
    }
    if not locks:
        g3["message"] = "No locked_selectors were provided — G3 stays unverified (never auto-passed)."
        return g3

    checks: list[dict] = []
    if mode == "dom":
        for sel in locks:
            checks.append(
                _check_dom_selector(
                    sel,
                    before_res["nodes_by_viewport"],
                    after_res["nodes_by_viewport"],
                    viewports,
                )
            )
    else:
        before_root, _ = parse_html(before_res["html"] or "")
        after_root, _ = parse_html(after_res["html"] or "")
        for sel in locks:
            checks.append(_check_static_selector(sel, before_root, after_root))

    violated = [c for c in checks if c["status"] == "fail"]
    passed = [c for c in checks if c["status"] == "pass"]
    unverified = [c for c in checks if c["status"] == "unverified"]
    g3["checks"] = checks
    g3["matched_selectors"] = len(passed) + len(violated)
    g3["preserved_selectors"] = len(passed)
    g3["violated_selectors"] = len(violated)
    g3["unverified_selectors"] = len(unverified)
    g3["violations"] = [{"selector": c["selector"], "diffs": c["diffs"], "message": c["message"]} for c in violated]
    if violated:
        g3["status"] = "fail"
        g3["message"] = f"{len(violated)} of {len(checks)} locked selector(s) mutated: " + ", ".join(
            c["selector"] for c in violated
        )
    elif len(passed) == len(checks):
        g3["status"] = "pass"
        g3["message"] = f"All {len(checks)} locked selector(s) preserved between before and after."
    else:
        g3["status"] = "unverified"
        g3["message"] = (
            f"{len(unverified)} of {len(checks)} locked selector(s) could not be located in before — "
            "G3 stays unverified (never auto-passed)."
        )
    return g3


def _build_edit_accuracy(
    *,
    g3: dict,
    slop: dict,
    gate_regressions: list[str],
    locks: list[str],
) -> dict:
    total = len(locks)
    preserved = g3["preserved_selectors"]
    violated = g3["violated_selectors"]
    unverified = g3["unverified_selectors"]
    before_n = slop["before_count"]
    resolved_n = len(slop["resolved_ids"])
    new_n = len(slop["new_ids"])
    remaining_n = len(slop["unchanged_ids"])

    locked_fraction = round(preserved / total, 4) if total else None
    resolved_fraction = round(resolved_n / before_n, 4) if before_n else None
    numerator = preserved + resolved_n
    denominator = total + before_n + new_n
    det_fraction = round(numerator / denominator, 4) if denominator else None

    if det_fraction is None:
        note = "Nothing measurable to compare (no locked selectors and no slop signals before); fraction stays null."
    else:
        note = (
            "Deterministic edit-accuracy fraction = (preserved locked selectors + resolved slop signals) / "
            "(locked selectors + before slop signals + new slop signals). Whether the edit matches the human "
            "brief/feedback is subjective and stays unmeasured; the rubric's 8 manual points are never auto-awarded."
        )
    return {
        "rule_id": "EA-M1",
        "category": "edit_accuracy",
        "title_en": "Before/after accuracy & locked-element preservation",
        "rubric_points_max": 8,
        "rubric_status": "unmeasured",
        "points_earned": None,
        "deterministic_fraction": det_fraction,
        "components": {
            "locked_selectors": {
                "total": total,
                "preserved": preserved,
                "violated": violated,
                "unverified": unverified,
                "fraction": locked_fraction,
            },
            "issues": {
                "before": before_n,
                "resolved": resolved_n,
                "remaining": remaining_n,
                "new": new_n,
                "resolved_fraction": resolved_fraction,
            },
        },
        "gate_regressions": gate_regressions,
        "formula": "(preserved locked selectors + resolved slop signals) / (locked selectors + before slop signals + new slop signals)",
        "subjective_feedback_match": {
            "status": "unmeasured",
            "note": "Whether the edit matches the human brief/feedback requires a designer or VLM critic; never guessed.",
        },
        "note": note,
    }


def compare_ui(
    before: str | Path,
    after: str | Path,
    *,
    locked_selectors: list[str] | tuple[str, ...] | None = None,
    viewports: tuple[int, ...] | list[int] = DEFAULT_VIEWPORTS,
    static: bool = False,
    preset: str | None = None,
    preset_strict: bool = False,
) -> dict:
    """Compare before/after UI targets and enforce G3 locked-element preservation.

    Args:
        before: Path or http(s) URL of the original UI.
        after: Path or http(s) URL of the edited UI.
        locked_selectors: CSS selectors of brand-locked elements (logo, CTA, copy)
            that must not change. Empty/omitted -> G3 stays ``unverified``.
        viewports: Viewport widths for DOM mode (default ``(390, 1280)``).
        static: Force the zero-browser static analyzer for both targets.
        preset: Optional preset id (e.g. ``"gaji-studio"``) evaluated on both targets.
            Preset diffs are advisory unless ``preset_strict`` is true.
        preset_strict: When true, a failing preset check on the after target exits 1.
    """

    before_target = str(before)
    after_target = str(after)
    vps = _norm_viewports(viewports)
    locks = _norm_locks(locked_selectors)
    notes: list[str] = []

    _assert_local_target(before_target)
    _assert_local_target(after_target)

    mode = "static"
    before_res: dict | None = None
    after_res: dict | None = None

    if not static:
        from .audit_dom import playwright_available

        if playwright_available():
            try:
                before_res = _audit_dom(before_target, viewports=vps, collect_nodes=bool(locks), preset=preset)
                after_res = _audit_dom(after_target, viewports=vps, collect_nodes=bool(locks), preset=preset)
                mode = "dom"
            except FileNotFoundError:
                raise
            except Exception as exc:  # noqa: BLE001 - browser failures fall back to static
                notes.append(
                    f"DOM mode unavailable or failed ({exc}); falling back to static analysis for both targets."
                )
                before_res = None
                after_res = None
        else:
            notes.append("Playwright is not installed; comparing in static HTML/CSS mode.")
    else:
        notes.append(
            "Static mode requested (--static): HTML/CSS parsed without a browser; lock checks compare markup, not rendered geometry."
        )

    if before_res is None or after_res is None:
        mode = "static"
        before_res = _audit_static(before_target, preset=preset)
        after_res = _audit_static(after_target, preset=preset)

    rubric = load_rubric()
    before_report = before_res["report"]
    after_report = after_res["report"]
    preset_diff = None
    if preset:
        from .preset import diff_preset_results

        preset_diff = diff_preset_results(
            before_report.get("preset"), after_report.get("preset"), strict=preset_strict
        )
        notes.append(
            "Preset "
            f"'{preset}' was evaluated on both targets: {preset_diff['before_fail_count']} fail before, "
            f"{preset_diff['after_fail_count']} fail after"
            + (" (strict: failures exit 1)." if preset_strict else " (advisory: does not affect the exit code).")
        )

    before_score = before_report["score"]["deterministic_earned"]
    after_score = after_report["score"]["deterministic_earned"]
    delta = round(after_score - before_score, 2)
    sc_before = before_report["score"]
    sc_after = after_report["score"]
    unmeasured_points = sc_before["unmeasured_points"]
    honesty_note = (
        f"Scores are deterministic points out of {sc_before['deterministic_max']:g} measurable rubric points "
        f"(of {sc_before['rubric_total']}). The remaining {unmeasured_points:g} manual/VLM points stay unmeasured "
        "for both targets and are never filled with guesses."
    )

    slop = _slop_diff(before_report, after_report, rubric)
    g3 = _build_g3(
        mode=mode,
        locks=locks,
        before_res=before_res,
        after_res=after_res,
        viewports=vps,
    )

    before_gates = _gate_status_map(before_report)
    after_gates = _gate_status_map(after_report)
    compared_gate_ids = [gid for gid in ("G1", "G2", "G4") if gid in before_gates and gid in after_gates]
    regressed = [gid for gid in compared_gate_ids if before_gates[gid] != "fail" and after_gates[gid] == "fail"]
    improved = [gid for gid in compared_gate_ids if before_gates[gid] == "fail" and after_gates[gid] == "pass"]
    if g3["status"] == "fail":
        g3_violated = True
    else:
        g3_violated = False

    gates = {
        "before": {**before_gates, "G3": before_gates.get("G3", "unverified")},
        "after": {**after_gates, "G3": g3["status"]},
        "g3_status": g3["status"],
        "regressed": regressed,
        "improved": improved,
        "after_failed": [g["id"] for g in after_report["gates"] if g["status"] == "fail"],
        "after_unverified": [g["id"] for g in after_report["gates"] if g["status"] == "unverified"],
    }

    exit_code = 1 if (g3_violated or regressed) else 0
    if preset_diff and preset_diff.get("strict_failed"):
        exit_code = 1
    passed = exit_code == 0

    edit_accuracy = _build_edit_accuracy(
        g3=g3,
        slop=slop,
        gate_regressions=regressed,
        locks=locks,
    )

    result = {
        "schema_version": REPORT_SCHEMA_VERSION,
        "tool": {"name": "gaji-critic", "version": __version__},
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "mode": mode,
        "viewports": vps if mode == "dom" else [],
        "targets": {"before": before_target, "after": after_target},
        "before_score": before_score,
        "after_score": after_score,
        "delta": delta,
        "score": {
            "before": before_score,
            "after": after_score,
            "delta": delta,
            "deterministic_max": sc_before["deterministic_max"],
            "rubric_total": sc_before["rubric_total"],
            "unmeasured_points": unmeasured_points,
            "unmeasured_status": sc_before["unmeasured_status"],
            "before_percent": sc_before["deterministic_percent"],
            "after_percent": sc_after["deterministic_percent"],
            "before_grade": sc_before["deterministic_grade"],
            "after_grade": sc_after["deterministic_grade"],
            "before_passed": before_report["passed"],
            "after_passed": after_report["passed"],
            "honesty_note": honesty_note,
        },
        "slop": slop,
        "gates": gates,
        "g3": g3,
        "edit_accuracy": edit_accuracy,
        "passed": passed,
        "exit_code": exit_code,
        "honesty_note": honesty_note + (" G3 is 'unverified' (not 'pass') when no locked selectors are given."),
        "before_summary": _report_summary(before_report),
        "after_summary": _report_summary(after_report),
        "notes": notes + list(before_res.get("notes", [])),
    }
    if preset_diff is not None:
        result["preset"] = preset_diff
    return result


__all__ = ["DEFAULT_VIEWPORTS", "audit_target", "compare_ui"]
