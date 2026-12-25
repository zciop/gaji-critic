"""Gaji Studio preset layer (P-01..P-06) for gaji-critic.

The preset is an opt-in overlay: it never touches the 100-point rubric v1 or
its 59 measured / 41 unmeasured split. Every check is a deterministic
measurement (DOM mode: rendered geometry + computed style) or a labelled CSS
heuristic (static mode). Checks are advisory unless ``--preset-strict`` is
passed, in which case any failing check makes the run exit with code 1.

Checks:

* ``P-01 accent_stripe`` — colored accent stripe on the left/top edge
* ``P-02 redundant_radio`` — radio circle inside a card that is already the choice
* ``P-03 native_file_input`` — a visible native ``<input type="file">``
* ``P-04 card_padding_symmetry`` — asymmetric card padding / uncentered header (DOM only)
* ``P-05 single_char_wrap_390`` — one-character vertical wraps at 390px (DOM only)
* ``P-06 chip_text_clipping`` — clipped chip labels at any viewport (DOM only)
"""

from __future__ import annotations

import json
import re
from importlib import resources

from .audit_html import (
    StyledNode,
    _split_top_level,
    extract_colors,
    format_color,
    is_chip,
    parse_color,
    parse_px,
)

_SIDES = ("top", "right", "bottom", "left")
_HANGUL_RE = re.compile(r"[\uac00-\ud7a3\u3131-\u318e\u4e00-\u9fff]")
_CHECK_GLYPHS = {"✓", "✔", "●", "◉", "○", "◯"}
_CLICKABLE_ROLES = {"button", "option", "radio", "menuitemradio", "switch", "tab"}
_CARD_CLASS_RE = re.compile(r"(card|option|tile|choice|plan|select|radio)", re.I)
_SR_CLASS_RE = re.compile(r"(sr-only|visually-hidden|screen-reader|a11y-hidden|sr_only)", re.I)
_MAX_HITS_PER_CHECK = 30


class UnknownPresetError(ValueError):
    """Raised when a preset id is not bundled with gaji-critic."""


# ---------------------------------------------------------------------------
# Preset loading
# ---------------------------------------------------------------------------


def list_presets() -> list[dict]:
    """Return every bundled preset definition (loaded from ``gaji_critic/presets/*.json``)."""

    pkg = resources.files("gaji_critic").joinpath("presets")
    out: list[dict] = []
    for entry in pkg.iterdir():
        if entry.name.endswith(".json"):
            out.append(json.loads(entry.read_text(encoding="utf-8")))
    out.sort(key=lambda p: p.get("id", ""))
    return out


def load_preset(preset_id: str) -> dict:
    """Load one bundled preset by id (e.g. ``"gaji-studio"``)."""

    if not preset_id or any(tok in preset_id for tok in ("/", "\\", "..")):
        raise UnknownPresetError(f"Unknown preset: {preset_id!r}")
    target = resources.files("gaji_critic").joinpath("presets", f"{preset_id}.json")
    try:
        data = target.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        known = ", ".join(p.get("id", "?") for p in list_presets())
        raise UnknownPresetError(f"Unknown preset: {preset_id!r} (available: {known})") from exc
    return json.loads(data)


# ---------------------------------------------------------------------------
# Small geometry / style helpers
# ---------------------------------------------------------------------------


def _visible(nodes: list[StyledNode]) -> list[StyledNode]:
    return [n for n in nodes if not n.hidden]


def _index(nodes: list[StyledNode]) -> dict[int, StyledNode]:
    return {n.index: n for n in nodes}


def _children_map(nodes: list[StyledNode]) -> dict[int | None, list[StyledNode]]:
    out: dict[int | None, list[StyledNode]] = {}
    for n in nodes:
        out.setdefault(n.parent, []).append(n)
    return out


def _ancestors(node: StyledNode, by_index: dict[int, StyledNode]):
    cur = by_index.get(node.parent) if node.parent is not None else None
    steps = 0
    while cur is not None and steps < 200:
        yield cur
        cur = by_index.get(cur.parent) if cur.parent is not None else None
        steps += 1


def _descendants(node: StyledNode, children_map: dict[int | None, list[StyledNode]]) -> list[StyledNode]:
    out: list[StyledNode] = []
    queue = list(children_map.get(node.index, []))
    while queue:
        cur = queue.pop(0)
        out.append(cur)
        queue.extend(children_map.get(cur.index, []))
    return out


def _px(style: dict, prop: str, default: float = 0.0, font_size: float = 16.0) -> float:
    val = parse_px(style.get(prop), font_size)
    return default if val is None else val


def _border_width(node: StyledNode, side: str) -> float:
    style = (node.style.get(f"border-{side}-style") or "none").lower()
    if style in ("none", "hidden"):
        return 0.0
    return _px(node.style, f"border-{side}-width", 0.0, node.font_size())


def _chroma(rgba: tuple[int, int, int, float]) -> int:
    return max(rgba[0], rgba[1], rgba[2]) - min(rgba[0], rgba[1], rgba[2])


def _radius_px(node: StyledNode) -> float | None:
    raw = (node.style.get("border-radius") or "").strip()
    if not raw:
        return None
    first = raw.split()[0].split("/")[0]
    if first.endswith("%"):
        rect = node.rect or {}
        if not rect.get("w") or not rect.get("h"):
            return None
        try:
            pct = float(first[:-1])
        except ValueError:
            return None
        return pct / 100.0 * min(float(rect["w"]), float(rect["h"]))
    return parse_px(first, node.font_size())


def _rect_ev(rect: dict | None) -> dict:
    r = rect or {}
    return {k: round(float(r.get(k, 0) or 0), 1) for k in ("x", "y", "w", "h")}


def _content_width(node: StyledNode) -> float | None:
    fs = node.font_size()
    pl = _px(node.style, "padding-left", 0.0, fs)
    pr = _px(node.style, "padding-right", 0.0, fs)
    cw = node.extra.get("clientWidth")
    if cw:
        return float(cw) - pl - pr
    rect = node.rect or {}
    if rect.get("w"):
        return (
            float(rect["w"])
            - _border_width(node, "left")
            - _border_width(node, "right")
            - pl
            - pr
        )
    return None


def _parse_inset_shadow_stripe(value: str | None) -> dict | None:
    """Find an inset box-shadow that paints a vertical or horizontal bar (blur <= 2px)."""

    if not value or "inset" not in value.lower():
        return None
    for part in _split_top_level(value, ","):
        if "inset" not in part.lower():
            continue
        colors = extract_colors(part)
        color = colors[0] if colors else None
        if color is not None and color[3] <= 0.05:
            continue
        cleaned = re.sub(r"(rgba?|hsla?)\([^)]*\)", " ", part.lower())
        cleaned = re.sub(r"#[0-9a-f]{3,8}\b", " ", cleaned)
        cleaned = cleaned.replace("inset", " ")
        nums = [float(t[:-2]) for t in re.findall(r"-?\d+(?:\.\d+)?px", cleaned)]
        if len(nums) < 2:
            continue
        x = nums[0]
        y = nums[1]
        blur = nums[2] if len(nums) > 2 else 0.0
        spread = nums[3] if len(nums) > 3 else 0.0
        if blur > 2:
            continue
        if (abs(x) >= 2 and abs(y) < 0.5) or (abs(y) >= 2 and abs(x) < 0.5):
            return {
                "x": x,
                "y": y,
                "blur": blur,
                "spread": spread,
                "color": format_color(color) if color else None,
            }
    return None


def _is_clickable(node: StyledNode) -> bool:
    if node.tag in ("label", "button"):
        return True
    if node.tag == "a" and node.attrs.get("href") is not None:
        return True
    role = (node.attrs.get("role") or "").lower()
    if role in _CLICKABLE_ROLES:
        return True
    if "onclick" in node.attrs:
        return True
    return any(k in node.attrs for k in ("aria-pressed", "aria-selected", "aria-checked"))


def _has_border(node: StyledNode) -> bool:
    return any(_border_width(node, side) >= 1 for side in _SIDES)


def _has_card_surface(node: StyledNode) -> bool:
    return node.bg_rgba()[3] > 0.05 or _has_border(node)


def _clickable_card_ancestor(
    node: StyledNode, by_index: dict[int, StyledNode], *, min_width: float = 200.0
) -> StyledNode | None:
    for anc in _ancestors(node, by_index):
        rect = anc.rect or {}
        if rect.get("w", 0) < min_width:
            continue
        if not _has_card_surface(anc):
            continue
        if _is_clickable(anc):
            return anc
    return None


# ---------------------------------------------------------------------------
# DOM detectors (one call per viewport)
# ---------------------------------------------------------------------------


def detect_accent_stripe_dom(nodes: list[StyledNode], viewport: int) -> list[dict]:
    hits: list[dict] = []
    for n in _visible(nodes):
        rect = n.rect or {}
        widths = {s: _border_width(n, s) for s in _SIDES}
        styles = {s: (n.style.get(f"border-{s}-style") or "none").lower() for s in _SIDES}
        uniform = (
            all(widths[s] > 0 for s in _SIDES)
            and max(widths.values()) - min(widths.values()) <= 0.5
            and len(set(styles.values())) == 1
        )
        circular = False
        radius = _radius_px(n)
        if radius is not None and rect.get("w", 0) > 0 and rect.get("h", 0) > 0:
            if abs(rect["w"] - rect["h"]) <= 2 and radius >= min(rect["w"], rect["h"]) / 2 - 1:
                circular = True
        if not uniform and not circular:
            for side in ("left", "top"):
                width = widths[side]
                if width < 2:
                    continue
                col = parse_color(n.style.get(f"border-{side}-color"))
                if not col or col[3] <= 0.05 or _chroma(col) <= 12:
                    continue
                chroma = _chroma(col)
                hits.append(
                    {
                        "selector": n.selector,
                        "viewport": viewport,
                        "message": (
                            f"{side} border accent stripe: {width:g}px {format_color(col)} (chroma {chroma})"
                        ),
                        "evidence": {
                            "side": side,
                            "width": width,
                            "color": format_color(col),
                            "chroma": chroma,
                            "viewport": viewport,
                            "rect": _rect_ev(rect),
                        },
                    }
                )
                break
        shadow = _parse_inset_shadow_stripe(n.style.get("box-shadow"))
        if shadow:
            hits.append(
                {
                    "selector": n.selector,
                    "viewport": viewport,
                    "message": (
                        f"inset box-shadow paints an accent bar: x {shadow['x']:g}px, y {shadow['y']:g}px, "
                        f"blur {shadow['blur']:g}px {shadow['color'] or ''}".strip()
                    ),
                    "evidence": {"side": "box-shadow-inset", **shadow, "viewport": viewport, "rect": _rect_ev(rect)},
                }
            )
        pseudo = n.extra.get("pseudo") or {}
        for pname in ("before", "after"):
            ps = pseudo.get(pname)
            if not ps:
                continue
            content = str(ps.get("content") or "").strip().lower()
            if content in ("", "none", "normal"):
                continue
            w = parse_px(ps.get("width"))
            h = parse_px(ps.get("height"))
            col = parse_color(ps.get("backgroundColor"))
            if w is None or h is None or not col or col[3] <= 0.05 or _chroma(col) <= 12:
                continue
            vertical = w <= 4 and h >= 12
            horizontal = h <= 4 and w >= 12
            if vertical or horizontal:
                hits.append(
                    {
                        "selector": f"{n.selector}::{pname}",
                        "viewport": viewport,
                        "message": (
                            f"::{pname} pseudo-element paints a {w:g}×{h:g}px accent bar "
                            f"{format_color(col)} (chroma {_chroma(col)})"
                        ),
                        "evidence": {
                            "side": pname,
                            "width": w,
                            "height": h,
                            "color": format_color(col),
                            "chroma": _chroma(col),
                            "viewport": viewport,
                            "rect": _rect_ev(rect),
                        },
                    }
                )
    return hits


def detect_redundant_radio_dom(nodes: list[StyledNode], viewport: int) -> list[dict]:
    by_index = _index(nodes)
    hits: list[dict] = []
    for n in _visible(nodes):
        role = (n.attrs.get("role") or "").lower()
        is_radio = (n.tag == "input" and (n.attrs.get("type") or "").lower() == "radio") or role == "radio"
        if is_radio:
            card = _clickable_card_ancestor(n, by_index)
            if card is not None:
                hits.append(
                    {
                        "selector": n.selector,
                        "viewport": viewport,
                        "message": (
                            f"radio control inside a clickable card ({card.selector}) — "
                            "the card itself is already the choice"
                        ),
                        "evidence": {
                            "control": n.tag,
                            "role": role or "native",
                            "card_selector": card.selector,
                            "viewport": viewport,
                        },
                    }
                )
            continue
        rect = n.rect or {}
        w, h = float(rect.get("w", 0) or 0), float(rect.get("h", 0) or 0)
        if not (12 <= w <= 24 and abs(w - h) <= 2):
            continue
        if n.tag in ("img", "svg", "path", "circle", "input", "button", "select", "textarea"):
            continue
        radius = _radius_px(n)
        if radius is None or radius < min(w, h) / 2 - 1:
            continue
        own = (n.own_text or "").strip()
        if own and own not in _CHECK_GLYPHS:
            continue
        if (n.text or "").strip() != own:
            continue
        bg = n.bg_rgba()
        ring = (
            n.border_count() >= 4
            and all(_border_width(n, s) >= 1.5 for s in _SIDES)
            and bg[3] < 0.2
        )
        filled = bg[3] > 0.05 and own in _CHECK_GLYPHS
        if not (ring or filled):
            continue
        card = _clickable_card_ancestor(n, by_index)
        if card is None or not (card.text or "").strip():
            continue
        card_rect = card.rect or {}
        center_x = float(rect.get("x", 0)) + w / 2
        if center_x - float(card_rect.get("x", 0)) > max(80.0, float(card_rect.get("w", 0)) * 0.35):
            continue
        hits.append(
            {
                "selector": n.selector,
                "viewport": viewport,
                "message": (
                    f"circular radio-like marker ({w:g}×{h:g}px) inside clickable card ({card.selector})"
                ),
                "evidence": {
                    "control": "circle-marker",
                    "card_selector": card.selector,
                    "size": [round(w, 1), round(h, 1)],
                    "viewport": viewport,
                },
            }
        )
    return hits


def _effective_opacity(node: StyledNode, by_index: dict[int, StyledNode]) -> float:
    opacity = 1.0
    cur: StyledNode | None = node
    steps = 0
    while cur is not None and steps < 100:
        try:
            opacity *= float(str(cur.style.get("opacity", "1")).strip() or 1)
        except ValueError:
            pass
        cur = by_index.get(cur.parent) if cur.parent is not None else None
        steps += 1
    return opacity


def detect_native_file_input_dom(nodes: list[StyledNode], viewport: int) -> list[dict]:
    by_index = _index(nodes)
    hits: list[dict] = []
    for n in nodes:
        if n.tag != "input" or (n.attrs.get("type") or "").lower() != "file":
            continue
        rect = n.rect or {}
        w, h = float(rect.get("w", 0) or 0), float(rect.get("h", 0) or 0)
        x, y = float(rect.get("x", 0) or 0), float(rect.get("y", 0) or 0)
        opacity = _effective_opacity(n, by_index)
        display = (n.style.get("display") or "").lower()
        visibility = (n.style.get("visibility") or "").lower()
        drawn = (
            not n.hidden
            and display != "none"
            and visibility not in ("hidden", "collapse")
            and opacity > 0.05
            and w > 4
            and h > 4
            and x + w > 0
            and y + h > 0
        )
        if not drawn:
            continue
        hits.append(
            {
                "selector": n.selector,
                "viewport": viewport,
                "message": 'native <input type="file"> is visible on screen',
                "evidence": {
                    "viewport": viewport,
                    "rect": _rect_ev(rect),
                    "opacity": round(opacity, 3),
                    "display": display,
                },
            }
        )
    return hits


def _is_card_dom(node: StyledNode) -> bool:
    rect = node.rect or {}
    if float(rect.get("w", 0) or 0) < 200 or float(rect.get("h", 0) or 0) < 24:
        return False
    radius = _radius_px(node)
    if radius is None or radius < 8:
        return False
    if is_chip(node) and radius >= 100:
        return False
    if node.tag in ("input", "select", "textarea", "img", "svg", "button", "fieldset"):
        return False
    if not _has_card_surface(node):
        return False
    return len((node.text or "").strip()) >= 2


def _is_collapsed_card(
    card: StyledNode, children_map: dict[int | None, list[StyledNode]]
) -> bool:
    if card.tag == "details" and "open" not in card.attrs:
        return True
    if (card.attrs.get("aria-expanded") or "").lower() == "false":
        return True
    cls = card.cls_str().lower()
    if any(tok in cls for tok in ("collapsed", "is-closed", "closed", "collaps", "accordion")):
        return True
    for d in _descendants(card, children_map):
        dcls = d.cls_str().lower()
        if "collaps" in dcls or "accordion" in dcls:
            return True
        if any(tok in dcls for tok in ("collapsed", "is-closed")):
            return True
        if (d.attrs.get("aria-expanded") or "").lower() == "false":
            return True
    return False


def _card_checks(
    card: StyledNode,
    children_map: dict[int | None, list[StyledNode]],
    viewport: int,
) -> list[dict]:
    hits: list[dict] = []
    rect = card.rect or {}
    fs = card.font_size()
    bt = _border_width(card, "top")
    bb = _border_width(card, "bottom")
    pt = _px(card.style, "padding-top", 0.0, fs)
    pb = _px(card.style, "padding-bottom", 0.0, fs)
    selector = card.selector
    if abs(pt - pb) > 2:
        hits.append(
            {
                "selector": selector,
                "viewport": viewport,
                "message": f"card padding is asymmetric: top {pt:g}px vs bottom {pb:g}px (Δ {abs(pt - pb):g}px)",
                "evidence": {
                    "kind": "padding_asymmetry",
                    "padding_top": pt,
                    "padding_bottom": pb,
                    "delta": round(abs(pt - pb), 1),
                    "viewport": viewport,
                },
            }
        )
    content_top = float(rect.get("y", 0) or 0) + bt + pt
    content_bottom = float(rect.get("y", 0) or 0) + float(rect.get("h", 0) or 0) - bb - pb
    kids = [
        c
        for c in children_map.get(card.index, [])
        if not c.hidden
        and float((c.rect or {}).get("w", 0) or 0) > 4
        and float((c.rect or {}).get("h", 0) or 0) > 4
        and (c.style.get("position") or "static").lower() not in ("absolute", "fixed")
    ]
    if kids:
        tops = [float((k.rect or {}).get("y", 0) or 0) for k in kids]
        bottoms = [float((k.rect or {}).get("y", 0) or 0) + float((k.rect or {}).get("h", 0) or 0) for k in kids]
        gap_top = min(tops) - content_top
        gap_bottom = content_bottom - max(bottoms)
        last = max(kids, key=lambda k: float((k.rect or {}).get("y", 0) or 0) + float((k.rect or {}).get("h", 0) or 0))
        if abs(gap_top - gap_bottom) > 2:
            hits.append(
                {
                    "selector": selector,
                    "viewport": viewport,
                    "message": (
                        f"space above the first child ({gap_top:.1f}px) differs from the space below the "
                        f"last child ({gap_bottom:.1f}px)"
                    ),
                    "evidence": {
                        "kind": "vertical_gap_asymmetry",
                        "gap_top": round(gap_top, 1),
                        "gap_bottom": round(gap_bottom, 1),
                        "delta": round(abs(gap_top - gap_bottom), 1),
                        "viewport": viewport,
                    },
                }
            )
        mb = _px(last.style, "margin-bottom", 0.0, last.font_size())
        if mb > 0.5:
            hits.append(
                {
                    "selector": selector,
                    "viewport": viewport,
                    "message": f"last child keeps margin-bottom {mb:g}px inside the card",
                    "evidence": {
                        "kind": "last_child_margin_bottom",
                        "margin_bottom": mb,
                        "child_selector": last.selector,
                        "viewport": viewport,
                    },
                }
            )
    for child in kids:
        ccls = child.cls_str().lower()
        is_header = child is kids[0] or any(t in ccls for t in ("head", "header", "title", "topbar"))
        if not is_header:
            continue
        ckids = [
            d
            for d in children_map.get(child.index, [])
            if not d.hidden and float((d.rect or {}).get("w", 0) or 0) > 0
        ]
        if len(ckids) < 2:
            continue
        interactive = [d for d in ckids if _is_clickable(d)]
        text_els = [d for d in ckids if d not in interactive and (d.text or "").strip()]
        if not interactive or not text_els:
            continue
        t_rect = text_els[0].rect or {}
        b_rect = interactive[-1].rect or {}
        t_center = float(t_rect.get("y", 0) or 0) + float(t_rect.get("h", 0) or 0) / 2
        b_center = float(b_rect.get("y", 0) or 0) + float(b_rect.get("h", 0) or 0) / 2
        if abs(t_center - b_center) > 2:
            hits.append(
                {
                    "selector": selector,
                    "viewport": viewport,
                    "message": (
                        f"header title center differs from the trailing control center by "
                        f"{abs(t_center - b_center):.1f}px"
                    ),
                    "evidence": {
                        "kind": "header_center_offset",
                        "title_center_y": round(t_center, 1),
                        "control_center_y": round(b_center, 1),
                        "delta": round(abs(t_center - b_center), 1),
                        "title_selector": text_els[0].selector,
                        "control_selector": interactive[-1].selector,
                        "viewport": viewport,
                    },
                }
            )
    return hits


def detect_card_padding_symmetry_dom(nodes: list[StyledNode], viewport: int) -> list[dict]:
    children_map = _children_map(nodes)
    cards = [n for n in _visible(nodes) if _is_card_dom(n)]
    collapsed = [c for c in cards if _is_collapsed_card(c, children_map)]
    targets = collapsed if collapsed else cards
    hits: list[dict] = []
    for card in targets:
        hits.extend(_card_checks(card, children_map, viewport))
    return hits


def detect_single_char_wrap_dom(nodes: list[StyledNode], viewport: int) -> list[dict]:
    hits: list[dict] = []
    if viewport > 430:
        return hits
    for n in _visible(nodes):
        text = (n.own_text or "").strip()
        if len(text) < 2:
            continue
        fs = n.font_size()
        lines = n.extra.get("textLines") or []
        line_count = len(lines)
        korean = bool(_HANGUL_RE.search(text))
        word_break = (n.style.get("word-break") or "").lower()
        kind = None
        message = ""
        narrow_lines = sum(1 for w in lines if w <= fs * 1.5)
        if korean and line_count >= 3 and narrow_lines >= 3:
            kind = "single_char_column"
            message = (
                f"one-character column: {line_count} lines, narrowest {min(lines):g}px "
                f"at {fs:g}px font ('{text[:12]}')"
            )
        elif (
            korean
            and word_break == "break-all"
            and line_count >= 2
            and sum(1 for w in lines if w <= fs * 1.25) >= 2
        ):
            kind = "break_all_syllables"
            message = f"word-break: break-all splits Korean into single syllables ({line_count} lines)"
        elif n.tag in ("td", "th"):
            cw = _content_width(n)
            if cw is not None and cw < 2 * fs and (line_count >= 2 or cw < fs):
                kind = "narrow_table_cell"
                message = (
                    f"table cell content width {cw:g}px < 2em ({2 * fs:g}px) for '{text[:12]}'"
                )
        if kind is None:
            continue
        hits.append(
            {
                "selector": n.selector,
                "viewport": viewport,
                "message": message,
                "evidence": {
                    "selector": n.selector,
                    "text": text[:24],
                    "kind": kind,
                    "lineCount": line_count,
                    "minLineWidth": min(lines) if lines else None,
                    "fontSize": fs,
                    "wordBreak": word_break,
                    "contentWidth": _content_width(n) if n.tag in ("td", "th") else None,
                    "viewport": viewport,
                },
            }
        )
    return hits


def _chip_like(node: StyledNode) -> bool:
    if is_chip(node):
        return True
    radius = _radius_px(node)
    if radius is not None and radius >= 12:
        text = (node.own_text or "").strip()
        lines = node.extra.get("textLines") or []
        if 0 < len(text) <= 40 and len(lines) <= 1:
            return True
    return False


def detect_chip_text_clipping_dom(nodes: list[StyledNode], viewport: int) -> list[dict]:
    hits: list[dict] = []
    for n in _visible(nodes):
        text = (n.own_text or "").strip()
        if not text or len(text) > 40:
            continue
        if not _chip_like(n):
            continue
        fs = n.font_size()
        sw = n.extra.get("scrollWidth")
        cw = n.extra.get("clientWidth")
        tr = n.extra.get("textMaxRight")
        bl = _border_width(n, "left")
        br = _border_width(n, "right")
        pr = _px(n.style, "padding-right", 0.0, fs)
        display = (n.style.get("display") or "").lower()
        inline = display == "inline" or not cw
        clipped = False
        reasons: list[str] = []
        content_right = None
        if not inline:
            content_right = round(bl + float(cw) - pr, 1)
            if sw is not None and sw > cw + 1:
                clipped = True
                reasons.append("overflow")
            if tr is not None and tr > float(content_right) + 1:
                clipped = True
                reasons.append("range_overflow")
            if (n.style.get("text-overflow") or "").lower() == "ellipsis" and sw is not None and sw > cw:
                reasons.append("ellipsis")
        else:
            rect = n.rect or {}
            if tr is not None and rect.get("w") and tr > float(rect["w"]) - br + 1:
                clipped = True
                reasons.append("range_overflow")
        if not clipped:
            continue
        hits.append(
            {
                "selector": n.selector,
                "viewport": viewport,
                "message": (
                    f"chip label clipped ({', '.join(sorted(set(reasons)))}): '{text[:24]}' at {viewport}px"
                ),
                "evidence": {
                    "selector": n.selector,
                    "text": text[:24],
                    "scrollWidth": sw,
                    "clientWidth": cw,
                    "textMaxRight": tr,
                    "contentRight": content_right,
                    "display": display,
                    "textOverflow": n.style.get("text-overflow"),
                    "viewport": viewport,
                },
            }
        )
    return hits


# ---------------------------------------------------------------------------
# Static-mode heuristics (P-01..P-03 only; P-04..P-06 stay unverified)
# ---------------------------------------------------------------------------


def _static_border_color(node: StyledNode, side: str):
    raw = (node.style.get(f"border-{side}-color") or "").strip().lower()
    if not raw or raw == "currentcolor":
        raw = (node.style.get("color") or "").strip()
    return parse_color(raw)


def detect_accent_stripe_static(nodes: list[StyledNode], meta: dict | None = None) -> list[dict]:
    hits: list[dict] = []
    for n in _visible(nodes):
        widths = {s: _border_width(n, s) for s in _SIDES}
        styles = {s: (n.style.get(f"border-{s}-style") or "none").lower() for s in _SIDES}
        uniform = (
            all(widths[s] > 0 for s in _SIDES)
            and max(widths.values()) - min(widths.values()) <= 0.5
            and len(set(styles.values())) == 1
        )
        if not uniform:
            for side in ("left", "top"):
                width = widths[side]
                if width < 2:
                    continue
                col = _static_border_color(n, side)
                if not col or col[3] <= 0.05 or _chroma(col) <= 12:
                    continue
                hits.append(
                    {
                        "selector": n.selector,
                        "viewport": None,
                        "message": (
                            f"{side} border accent stripe (static CSS heuristic): "
                            f"{width:g}px {format_color(col)}"
                        ),
                        "evidence": {
                            "side": side,
                            "width": width,
                            "color": format_color(col),
                            "chroma": _chroma(col),
                            "mode": "static-heuristic",
                        },
                    }
                )
                break
        shadow = _parse_inset_shadow_stripe(n.style.get("box-shadow"))
        if shadow:
            hits.append(
                {
                    "selector": n.selector,
                    "viewport": None,
                    "message": (
                        f"inset box-shadow accent bar (static CSS heuristic): x {shadow['x']:g}px, "
                        f"y {shadow['y']:g}px"
                    ),
                    "evidence": {"side": "box-shadow-inset", **shadow, "mode": "static-heuristic"},
                }
            )
    return hits


def _looks_like_static_card(node: StyledNode) -> bool:
    radius = _radius_px(node)
    if radius is None or radius < 8:
        return False
    return _has_card_surface(node)


def detect_redundant_radio_static(nodes: list[StyledNode], meta: dict | None = None) -> list[dict]:
    by_index = _index(nodes)
    hits: list[dict] = []
    for n in nodes:
        role = (n.attrs.get("role") or "").lower()
        is_radio = (n.tag == "input" and (n.attrs.get("type") or "").lower() == "radio") or role == "radio"
        if not is_radio:
            continue
        for anc in _ancestors(n, by_index):
            if anc.hidden:
                continue
            if not _is_clickable(anc):
                continue
            if _CARD_CLASS_RE.search(anc.cls_str()) or _looks_like_static_card(anc):
                hits.append(
                    {
                        "selector": n.selector,
                        "viewport": None,
                        "message": (
                            f"radio control inside a clickable card ({anc.selector}) "
                            "(static CSS heuristic)"
                        ),
                        "evidence": {
                            "control": n.tag,
                            "role": role or "native",
                            "card_selector": anc.selector,
                            "mode": "static-heuristic",
                        },
                    }
                )
                break
    return hits


def detect_native_file_input_static(nodes: list[StyledNode], meta: dict | None = None) -> list[dict]:
    by_index = _index(nodes)
    hits: list[dict] = []
    for n in nodes:
        if n.tag != "input" or (n.attrs.get("type") or "").lower() != "file":
            continue
        if n.hidden or "hidden" in n.attrs:
            continue
        if (n.style.get("display") or "").lower() == "none":
            continue
        class_blob = " ".join([n.cls_str()] + [a.cls_str() for a in _ancestors(n, by_index)])
        if _SR_CLASS_RE.search(class_blob):
            continue
        hits.append(
            {
                "selector": n.selector,
                "viewport": None,
                "message": 'native <input type="file"> without hidden/sr-only styling (static CSS heuristic)',
                "evidence": {
                    "control": "input[type=file]",
                    "mode": "static-heuristic",
                },
            }
        )
    return hits


DOM_DETECTORS = {
    "accent_stripe": detect_accent_stripe_dom,
    "redundant_radio": detect_redundant_radio_dom,
    "native_file_input": detect_native_file_input_dom,
    "card_padding_symmetry": detect_card_padding_symmetry_dom,
    "single_char_wrap_390": detect_single_char_wrap_dom,
    "chip_text_clipping": detect_chip_text_clipping_dom,
}

STATIC_DETECTORS = {
    "accent_stripe": detect_accent_stripe_static,
    "redundant_radio": detect_redundant_radio_static,
    "native_file_input": detect_native_file_input_static,
}


# ---------------------------------------------------------------------------
# Result assembly
# ---------------------------------------------------------------------------


def _build_check(
    chk: dict,
    hits: list[dict],
    *,
    mode: str,
    status: str | None = None,
    message: str | None = None,
) -> dict:
    if status is None:
        status = "fail" if hits else "pass"
    out_hits = []
    for h in hits[:_MAX_HITS_PER_CHECK]:
        out_hits.append(
            {
                "selector": h.get("selector"),
                "viewport": h.get("viewport"),
                "message": h.get("message", ""),
                "evidence": dict(h.get("evidence") or {}),
                "fix_hint": chk.get("fix_en", ""),
                "fix_hint_ko": chk.get("fix_ko", ""),
            }
        )
    out = {
        "id": chk["id"],
        "key": chk["key"],
        "severity": chk.get("severity", ""),
        "title_en": chk.get("title_en", chk["key"]),
        "title_ko": chk.get("title_ko", ""),
        "status": status,
        "mode": mode,
        "hit_count": len(hits),
        "hits": out_hits,
        "fix_hint": chk.get("fix_en", ""),
        "fix_hint_ko": chk.get("fix_ko", ""),
    }
    if message:
        out["message"] = message
    return out


def evaluate_preset(preset_id: str, findings) -> dict:
    """Evaluate a bundled preset against audit ``findings``.

    DOM findings are evaluated on the rendered per-viewport nodes kept on
    ``findings.collected_nodes``; static findings use ``findings.static_nodes``
    and label heuristic checks as ``static-heuristic``. DOM-only checks stay
    ``unverified`` in static mode (never reported as ``pass``).
    """

    preset = load_preset(preset_id)
    mode = "dom" if findings.mode == "dom" else "static"
    checks_out: list[dict] = []
    if mode == "dom":
        if not findings.collected_nodes:
            raise ValueError(
                "DOM preset evaluation needs the per-viewport nodes in findings.collected_nodes; "
                "run audit_dom() again (nodes are kept automatically)."
            )
        viewports = sorted(findings.collected_nodes)
        for chk in preset["checks"]:
            detector = DOM_DETECTORS.get(chk["key"])
            if detector is None:
                checks_out.append(
                    _build_check(chk, [], mode="unverified", status="unverified", message="No detector for this check")
                )
                continue
            hits: list[dict] = []
            for vp in viewports:
                hits.extend(detector(findings.collected_nodes[vp], vp))
            checks_out.append(_build_check(chk, hits, mode="dom"))
    else:
        for chk in preset["checks"]:
            detector = STATIC_DETECTORS.get(chk["key"])
            if detector is None or "static-heuristic" not in chk.get("modes", []):
                checks_out.append(
                    _build_check(
                        chk,
                        [],
                        mode="unverified",
                        status="unverified",
                        message=(
                            "DOM-only check — static mode cannot measure rendered geometry. "
                            "Run without --static (and with Playwright) for a real verdict."
                        ),
                    )
                )
                continue
            hits = detector(findings.static_nodes, findings.static_meta)
            checks_out.append(_build_check(chk, hits, mode="static-heuristic"))

    failed = [c for c in checks_out if c["status"] == "fail"]
    unverified = [c for c in checks_out if c["status"] == "unverified"]
    if failed:
        status = "fail"
    elif unverified and len(unverified) == len(checks_out):
        status = "unverified"
    elif unverified:
        status = "partial"
    else:
        status = "pass"
    summary = f"{len(failed)}/{len(checks_out)} fail"
    if unverified:
        summary += f", {len(unverified)} unverified"
    return {
        "id": preset["id"],
        "name": preset.get("name", preset["id"]),
        "version": preset.get("version", "1.0"),
        "rubric_ref": preset.get("rubric_ref", ""),
        "mode": mode,
        "status": status,
        "advisory": True,
        "strict": False,
        "affected_exit_code": False,
        "check_count": len(checks_out),
        "fail_count": len(failed),
        "unverified_count": len(unverified),
        "failed_checks": [c["id"] for c in failed],
        "summary": summary,
        "note": preset.get("note", ""),
        "checks": checks_out,
    }


def apply_strict_preset(preset_result: dict, *, strict: bool) -> bool:
    """Mark ``strict`` on a preset result. Returns True when a strict run should fail (exit 1)."""

    preset_result["strict"] = bool(strict)
    preset_result["advisory"] = not strict
    strict_failed = bool(strict and preset_result.get("fail_count", 0) > 0)
    preset_result["strict_failed"] = strict_failed
    preset_result["affected_exit_code"] = strict_failed
    return strict_failed


def compact_preset(preset_result: dict | None, *, hit_limit: int = 5) -> dict | None:
    """Smaller preset payload for lean MCP responses."""

    if not preset_result:
        return None
    checks = []
    for c in preset_result.get("checks", []):
        checks.append(
            {
                "id": c["id"],
                "key": c["key"],
                "severity": c.get("severity", ""),
                "status": c["status"],
                "mode": c.get("mode", ""),
                "hit_count": c.get("hit_count", 0),
                "fix_hint": c.get("fix_hint", ""),
                "hits": c.get("hits", [])[:hit_limit],
                **({"message": c["message"]} if c.get("message") else {}),
            }
        )
    return {
        "id": preset_result["id"],
        "version": preset_result["version"],
        "mode": preset_result["mode"],
        "status": preset_result["status"],
        "advisory": preset_result.get("advisory", True),
        "strict": preset_result.get("strict", False),
        "check_count": preset_result.get("check_count", len(checks)),
        "fail_count": preset_result.get("fail_count", 0),
        "unverified_count": preset_result.get("unverified_count", 0),
        "failed_checks": preset_result.get("failed_checks", []),
        "summary": preset_result.get("summary", ""),
        "checks": checks,
    }


def diff_preset_results(
    before: dict | None,
    after: dict | None,
    *,
    strict: bool = False,
) -> dict | None:
    """Before/after diff of preset check failures (same shape idea as the slop diff)."""

    if not before or not after:
        return None
    before_by_id = {c["id"]: c for c in before.get("checks", [])}
    after_by_id = {c["id"]: c for c in after.get("checks", [])}
    before_failed = list(before.get("failed_checks", []))
    after_failed = list(after.get("failed_checks", []))
    resolved_ids = [cid for cid in before_failed if cid not in after_failed]
    new_ids = [cid for cid in after_failed if cid not in before_failed]
    unchanged_ids = [cid for cid in before_failed if cid in after_failed]

    def _detail(cid: str) -> dict:
        b = before_by_id.get(cid, {})
        a = after_by_id.get(cid, {})
        src = a or b
        return {
            "id": cid,
            "key": src.get("key", ""),
            "severity": src.get("severity", ""),
            "title_en": src.get("title_en", ""),
            "fix_hint": src.get("fix_hint", ""),
            "hit_count_before": b.get("hit_count", 0),
            "hit_count_after": a.get("hit_count", 0),
        }

    strict_failed = bool(strict and after.get("fail_count", 0) > 0)
    return {
        "id": after["id"],
        "version": after["version"],
        "mode": after["mode"],
        "advisory": not strict,
        "strict": bool(strict),
        "strict_failed": strict_failed,
        "before_status": before["status"],
        "after_status": after["status"],
        "before_fail_count": before.get("fail_count", 0),
        "after_fail_count": after.get("fail_count", 0),
        "before_failed_checks": before_failed,
        "after_failed_checks": after_failed,
        "resolved_ids": resolved_ids,
        "new_ids": new_ids,
        "unchanged_ids": unchanged_ids,
        "resolved": [_detail(cid) for cid in resolved_ids],
        "new": [_detail(cid) for cid in new_ids],
        "unchanged": [_detail(cid) for cid in unchanged_ids],
        "before_checks": [
            {"id": c["id"], "key": c["key"], "status": c["status"], "hit_count": c.get("hit_count", 0)}
            for c in before.get("checks", [])
        ],
        "after_checks": [
            {"id": c["id"], "key": c["key"], "status": c["status"], "hit_count": c.get("hit_count", 0)}
            for c in after.get("checks", [])
        ],
        "note": (
            "Preset results are advisory unless --preset-strict is passed; they never change the "
            "100-point rubric score. before/after 'resolved' = failed before and no longer failing."
        ),
    }


__all__ = [
    "DOM_DETECTORS",
    "STATIC_DETECTORS",
    "UnknownPresetError",
    "apply_strict_preset",
    "compact_preset",
    "diff_preset_results",
    "evaluate_preset",
    "list_presets",
    "load_preset",
]
