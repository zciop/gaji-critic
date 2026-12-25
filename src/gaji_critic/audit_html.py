"""Zero-browser HTML + CSS analyzer for gaji-critic.

This module parses an HTML document and its embedded/inline CSS with the Python
standard library only, approximates the cascade, and runs the deterministic
rubric detectors. It is the fallback that works when Playwright is not
installed and the source of the page-level detectors that ``audit_dom`` reuses
on real rendered snapshots.

Everything reported here is computed from the document: no scores are
hardcoded and manual/VLM criteria are never invented.
"""

from __future__ import annotations

import base64
import colorsys
import itertools
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path

KOREAN_RE = re.compile(r"[가-힣]")
VOID_TAGS = {
    "area",
    "base",
    "br",
    "col",
    "embed",
    "hr",
    "img",
    "input",
    "link",
    "meta",
    "param",
    "source",
    "track",
    "wbr",
}
SKIP_TAGS = {"head", "script", "style", "template", "noscript", "link", "meta", "title", "base"}
BLOCK_TEXT_TAGS = {"p", "li", "blockquote", "dd", "dt", "figcaption", "td", "th"}
CHIP_CLASS_RE = re.compile(r"(chip|tag|badge|pill|label)", re.I)
HIDE_PSEUDOS = {
    "hover",
    "focus",
    "focus-visible",
    "focus-within",
    "active",
    "visited",
    "disabled",
    "checked",
    "placeholder-shown",
    "target",
    "before",
    "after",
    "selection",
    "first-line",
    "first-letter",
    "invalid",
    "valid",
    "required",
    "optional",
    "autofill",
    "empty",
    "link",
    "any-link",
}

NAMED_COLORS = {
    "white": (255, 255, 255, 1.0),
    "black": (0, 0, 0, 1.0),
    "transparent": (0, 0, 0, 0.0),
    "red": (255, 0, 0, 1.0),
    "green": (0, 128, 0, 1.0),
    "blue": (0, 0, 255, 1.0),
    "gray": (128, 128, 128, 1.0),
    "grey": (128, 128, 128, 1.0),
    "silver": (192, 192, 192, 1.0),
    "yellow": (255, 255, 0, 1.0),
    "orange": (255, 165, 0, 1.0),
    "purple": (128, 0, 128, 1.0),
    "navy": (0, 0, 128, 1.0),
    "teal": (0, 128, 128, 1.0),
}

INHERITED_PROPS = (
    "color",
    "font-family",
    "font-weight",
    "font-style",
    "letter-spacing",
    "word-break",
    "white-space",
    "text-align",
    "visibility",
    "overflow-wrap",
    "text-transform",
)

DEFAULT_STYLE = {
    "color": "#000000",
    "font-family": "",
    "font-weight": "400",
    "letter-spacing": "normal",
    "word-break": "normal",
    "white-space": "normal",
    "text-align": "left",
    "visibility": "visible",
    "overflow-wrap": "normal",
    "text-transform": "none",
    "background-color": "rgba(0,0,0,0)",
    "background-image": "none",
    "display": "",
    "opacity": "1",
    "border-top-width": "0px",
    "border-right-width": "0px",
    "border-bottom-width": "0px",
    "border-left-width": "0px",
    "border-top-style": "none",
    "border-right-style": "none",
    "border-bottom-style": "none",
    "border-left-style": "none",
    "border-radius": "0px",
    "box-shadow": "none",
    "padding-top": "0px",
    "padding-right": "0px",
    "padding-bottom": "0px",
    "padding-left": "0px",
    "margin-top": "0px",
    "max-width": "none",
    "min-width": "auto",
    "width": "auto",
    "height": "auto",
    "min-height": "auto",
    "overflow": "visible",
    "overflow-x": "visible",
    "text-overflow": "clip",
    "object-fit": "fill",
    "position": "static",
}

BLOCK_DISPLAY_TAGS = {
    "html",
    "body",
    "div",
    "section",
    "article",
    "aside",
    "header",
    "footer",
    "main",
    "nav",
    "p",
    "ul",
    "ol",
    "li",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "figure",
    "figcaption",
    "blockquote",
    "form",
    "fieldset",
    "hr",
    "table",
    "tr",
    "td",
    "th",
    "dl",
    "dt",
    "dd",
}


# ---------------------------------------------------------------------------
# Result models
# ---------------------------------------------------------------------------


@dataclass
class Evidence:
    """One deterministic finding tied to a rubric rule."""

    rule_id: str
    message: str
    penalty: float = 0.0
    selector: str | None = None
    viewport: int | None = None
    slop: str | None = None
    data: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        out = {
            "rule_id": self.rule_id,
            "message": self.message,
            "penalty": round(self.penalty, 3),
        }
        if self.selector:
            out["selector"] = self.selector
        if self.viewport is not None:
            out["viewport"] = self.viewport
        if self.slop:
            out["slop"] = self.slop
        if self.data:
            out["data"] = self.data
        return out


@dataclass
class Check:
    """Result of a single mandatory gate check."""

    id: str
    gate: str
    status: str  # "pass" | "fail" | "unverified"
    message: str
    items: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "gate": self.gate,
            "status": self.status,
            "message": self.message,
            "items": self.items[:20],
        }


@dataclass
class Findings:
    """Raw deterministic measurements collected from one document."""

    mode: str
    evidence: list[Evidence] = field(default_factory=list)
    checks: list[Check] = field(default_factory=list)
    stats: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    screenshots: list[dict] = field(default_factory=list)
    gate_data: dict = field(default_factory=dict)
    # internal only (never serialized): viewport -> StyledNode list, filled by DOM audits
    collected_nodes: dict = field(default_factory=dict)
    # internal only (never serialized): static-mode StyledNode list + meta for the preset layer
    static_nodes: list = field(default_factory=list)
    static_meta: dict = field(default_factory=dict)

    def add(
        self,
        rule_id: str,
        message: str,
        penalty: float = 0.0,
        *,
        selector: str | None = None,
        viewport: int | None = None,
        slop: str | None = None,
        **data,
    ) -> None:
        self.evidence.append(
            Evidence(
                rule_id=rule_id,
                message=message,
                penalty=float(penalty),
                selector=selector,
                viewport=viewport,
                slop=slop,
                data=data,
            )
        )

    def to_dict(self) -> dict:
        return {
            "mode": self.mode,
            "evidence": [e.to_dict() for e in self.evidence],
            "checks": [c.to_dict() for c in self.checks],
            "stats": self.stats,
            "notes": self.notes,
        }


# ---------------------------------------------------------------------------
# Colour helpers
# ---------------------------------------------------------------------------

_HEX_RE = re.compile(r"#([0-9a-fA-F]{3,8})\b")
_FUNC_COLOR_RE = re.compile(r"(rgba?|hsla?)\(([^)]*)\)", re.I)


def _clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, v))


def parse_color(value: str | None) -> tuple[int, int, int, float] | None:
    """Parse a CSS colour token into ``(r, g, b, alpha)`` with 0-255 channels."""

    if not value:
        return None
    text = value.strip()
    lower = text.lower()
    if lower in NAMED_COLORS:
        return NAMED_COLORS[lower]
    m = _HEX_RE.search(lower)
    if m:
        hexv = m.group(1)
        if len(hexv) in (3, 4):
            hexv = "".join(ch * 2 for ch in hexv)
        if len(hexv) == 6:
            hexv += "ff"
        if len(hexv) == 8:
            try:
                r = int(hexv[0:2], 16)
                g = int(hexv[2:4], 16)
                b = int(hexv[4:6], 16)
                a = int(hexv[6:8], 16) / 255.0
                return (r, g, b, a)
            except ValueError:
                return None
    m = _FUNC_COLOR_RE.search(lower)
    if m:
        fn = m.group(1)
        parts = [p.strip() for p in m.group(2).replace("/", ",").split(",") if p.strip()]
        try:
            if fn.startswith("rgb"):
                nums = []
                for p in parts[:3]:
                    if p.endswith("%"):
                        nums.append(int(round(float(p[:-1]) * 2.55)))
                    else:
                        nums.append(int(round(float(p))))
                alpha = float(parts[3]) if len(parts) > 3 else 1.0
                return (nums[0], nums[1], nums[2], _clamp(alpha))
            if fn.startswith("hsl"):
                h = float(parts[0].rstrip("deg")) % 360 / 360.0
                s = float(parts[1].rstrip("%")) / 100.0
                lum = float(parts[2].rstrip("%")) / 100.0
                alpha = float(parts[3]) if len(parts) > 3 else 1.0
                r, g, b = colorsys.hls_to_rgb(h, lum, s)
                return (int(round(r * 255)), int(round(g * 255)), int(round(b * 255)), _clamp(alpha))
        except (ValueError, IndexError):
            return None
    for name, rgba in NAMED_COLORS.items():
        if lower == name:
            return rgba
    return None


def format_color(rgba: tuple[int, int, int, float] | None) -> str:
    if rgba is None:
        return "rgba(0,0,0,0)"
    r, g, b, a = rgba
    if a >= 0.999:
        return f"#{r:02x}{g:02x}{b:02x}"
    return f"rgba({r},{g},{b},{round(a, 3)})"


def composite(
    fg: tuple[int, int, int, float], bg: tuple[int, int, int, float]
) -> tuple[int, int, int, float]:
    """Alpha-composite ``fg`` over ``bg``."""

    a = fg[3] + bg[3] * (1 - fg[3])
    if a <= 0:
        return (0, 0, 0, 0.0)
    out = []
    for i in range(3):
        out.append((fg[i] * fg[3] + bg[i] * bg[3] * (1 - fg[3])) / a)
    return (int(round(out[0])), int(round(out[1])), int(round(out[2])), a)


def _rel_luminance(rgb: tuple[int, int, int]) -> float:
    def chan(v: int) -> float:
        s = v / 255.0
        return s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = rgb[0], rgb[1], rgb[2]
    return 0.2126 * chan(r) + 0.7152 * chan(g) + 0.0722 * chan(b)


def contrast_ratio(c1: tuple[int, int, int, float], c2: tuple[int, int, int, float]) -> float:
    """WCAG contrast ratio between two colours, compositing over white."""

    white = (255, 255, 255, 1.0)
    a = composite(c1, white)
    b = composite(c2, white)
    la = _rel_luminance(a)
    lb = _rel_luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def color_hsl(rgba: tuple[int, int, int, float]) -> tuple[float, float, float]:
    r, g, b = rgba[0] / 255.0, rgba[1] / 255.0, rgba[2] / 255.0
    h, lum, sat = colorsys.rgb_to_hls(r, g, b)
    return h * 360.0, sat, lum


def is_chromatic(rgba: tuple[int, int, int, float]) -> bool:
    if rgba[3] < 0.05:
        return False
    _, sat, lum = color_hsl(rgba)
    return sat >= 0.22 and 0.08 <= lum <= 0.92


def extract_colors(value: str) -> list[tuple[int, int, int, float]]:
    """Find every colour token in a CSS value (hex, rgb(), hsl(), named)."""

    out: list[tuple[int, int, int, float]] = []
    for m in _HEX_RE.finditer(value):
        c = parse_color(m.group(0))
        if c:
            out.append(c)
    for m in _FUNC_COLOR_RE.finditer(value):
        c = parse_color(m.group(0))
        if c:
            out.append(c)
    return out


def strip_css_functions(value: str, name_part: str) -> str:
    """Remove ``name_part(...)`` calls (handles nested parentheses)."""

    out: list[str] = []
    i = 0
    n = len(value)
    while i < n:
        if value[i : i + len(name_part)].lower() == name_part.lower():
            j = value.find("(", i)
            if j == -1:
                out.append(value[i])
                i += 1
                continue
            depth = 1
            k = j + 1
            while k < n and depth > 0:
                if value[k] == "(":
                    depth += 1
                elif value[k] == ")":
                    depth -= 1
                k += 1
            # keep the name without arguments so the property type is still visible
            i = k
            continue
        out.append(value[i])
        i += 1
    return "".join(out)


# ---------------------------------------------------------------------------
# Length helpers
# ---------------------------------------------------------------------------


def parse_px(value: str | None, font_size: float = 16.0) -> float | None:
    """Parse a CSS length into pixels. Returns None for auto/none/percent."""

    if value is None:
        return None
    v = value.strip().lower()
    if v in ("", "auto", "none", "normal", "inherit", "initial", "unset", "content", "fit-content"):
        return None
    if v.endswith("!important"):
        v = v[: -len("!important")].strip()
    m = re.match(r"^(-?\d*\.?\d+)(px|rem|em|pt|pc|in|cm|mm|vw|vh|%)?$", v)
    if not m:
        return None
    try:
        num = float(m.group(1))
    except ValueError:
        return None
    unit = m.group(2) or ""
    if unit == "px":
        return num
    if unit == "rem":
        return num * 16.0
    if unit == "em":
        return num * font_size
    if unit == "pt":
        return num * 4.0 / 3.0
    if unit == "pc":
        return num * 16.0
    if unit == "in":
        return num * 96.0
    if unit == "cm":
        return num * 96.0 / 2.54
    if unit == "mm":
        return num * 96.0 / 25.4
    return None


def parse_length(value: str | None, font_size: float = 16.0, viewport: float = 1280.0) -> float | None:
    """Parse px/rem/em/pt or a simple ``clamp(min, preferred vw, max)`` into pixels."""

    if not value:
        return None
    v = value.strip()
    m = re.match(
        r"^clamp\(\s*([\d.]+)px\s*,\s*([\d.]+)(vw|px|rem)\s*,\s*([\d.]+)px\s*\)$",
        v,
        re.I,
    )
    if m:
        lo = float(m.group(1))
        pref = float(m.group(2))
        unit = m.group(3).lower()
        hi = float(m.group(4))
        if unit == "vw":
            mid = pref / 100.0 * viewport
        elif unit == "rem":
            mid = pref * 16.0
        else:
            mid = pref
        return max(lo, min(mid, hi))
    return parse_px(v, font_size)


def parse_border_radius_px(value: str | None, font_size: float = 16.0) -> float | None:
    if not value:
        return None
    first = value.strip().split()[0]
    if first.endswith("%"):
        return None
    return parse_px(first, font_size)


def _split_top_level(text: str, sep: str) -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    depth_paren = 0
    depth_bracket = 0
    quote: str | None = None
    for ch in text:
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in ("'", '"'):
            quote = ch
            buf.append(ch)
        elif ch == "(":
            depth_paren += 1
            buf.append(ch)
        elif ch == ")":
            depth_paren = max(0, depth_paren - 1)
            buf.append(ch)
        elif ch == "[":
            depth_bracket += 1
            buf.append(ch)
        elif ch == "]":
            depth_bracket = max(0, depth_bracket - 1)
            buf.append(ch)
        elif ch == sep and depth_paren == 0 and depth_bracket == 0:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    parts.append("".join(buf))
    return parts


# ---------------------------------------------------------------------------
# HTML parsing
# ---------------------------------------------------------------------------


@dataclass
class HtmlNode:
    tag: str
    attrs: dict = field(default_factory=dict)
    children: list = field(default_factory=list)
    parent: HtmlNode | None = None

    def classes(self) -> list[str]:
        raw = self.attrs.get("class", "")
        return [c for c in raw.split() if c]

    def text_content(self) -> str:
        out: list[str] = []
        for child in self.children:
            if isinstance(child, str):
                out.append(child)
            elif child.tag not in SKIP_TAGS:
                out.append(child.text_content())
        return re.sub(r"\s+", " ", "".join(out)).strip()


class _TreeBuilder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = HtmlNode("#document")
        self.stack: list[HtmlNode] = [self.root]
        self.doctype = False

    def handle_decl(self, decl: str) -> None:
        if decl.lower().startswith("doctype"):
            self.doctype = True

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        node = HtmlNode(t, {k.lower(): (v if v is not None else "") for k, v in attrs})
        parent = self.stack[-1]
        node.parent = parent
        parent.children.append(node)
        if t not in VOID_TAGS:
            self.stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        node = HtmlNode(t, {k.lower(): (v if v is not None else "") for k, v in attrs})
        parent = self.stack[-1]
        node.parent = parent
        parent.children.append(node)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == t:
                del self.stack[i:]
                return

    def handle_data(self, data: str) -> None:
        if data:
            self.stack[-1].children.append(data)


def parse_html(html: str) -> tuple[HtmlNode, bool]:
    builder = _TreeBuilder()
    builder.feed(html)
    builder.close()
    return builder.root, builder.doctype


def find_first(node: HtmlNode, tag: str) -> HtmlNode | None:
    for child in node.children:
        if isinstance(child, HtmlNode):
            if child.tag == tag:
                return child
            found = find_first(child, tag)
            if found:
                return found
    return None


# ---------------------------------------------------------------------------
# CSS parsing
# ---------------------------------------------------------------------------


@dataclass
class CssRule:
    selector: str
    declarations: list[tuple[str, str, bool]]
    order: int
    media: str | None = None


def strip_css_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def parse_declarations(body: str) -> list[tuple[str, str, bool]]:
    out: list[tuple[str, str, bool]] = []
    for chunk in _split_top_level(body, ";"):
        chunk = chunk.strip()
        if not chunk or ":" not in chunk:
            continue
        prop, _, val = chunk.partition(":")
        prop = prop.strip().lower()
        val = val.strip()
        important = False
        if val.lower().endswith("!important"):
            important = True
            val = val[: -len("!important")].strip()
        if prop and val:
            out.append((prop, val, important))
    return out


def parse_stylesheet(css: str) -> tuple[list[CssRule], list[str]]:
    """Parse CSS text into flat rules (media-tagged) and media query strings."""

    css = strip_css_comments(css)
    rules: list[CssRule] = []
    media_queries: list[str] = []
    counter = itertools.count()

    def parse_block(text: str, media: str | None) -> None:
        i = 0
        n = len(text)
        while i < n:
            while i < n and text[i] in " \t\r\n;":
                i += 1
            if i >= n:
                break
            j = i
            depth_paren = 0
            while j < n:
                ch = text[j]
                if ch == "(":
                    depth_paren += 1
                elif ch == ")":
                    depth_paren = max(0, depth_paren - 1)
                elif depth_paren == 0 and ch in "{;":
                    break
                j += 1
            if j >= n:
                break
            if text[j] == ";":
                i = j + 1
                continue
            prelude = text[i:j].strip()
            k = j + 1
            depth = 1
            while k < n and depth > 0:
                if text[k] == "{":
                    depth += 1
                elif text[k] == "}":
                    depth -= 1
                k += 1
            body = text[j + 1 : k - 1]
            i = k
            if prelude.startswith("@"):
                lower = prelude.lower()
                if lower.startswith("@media"):
                    cond = prelude[len("@media") :].strip()
                    media_queries.append(cond)
                    parse_block(body, cond)
                elif lower.startswith(("@supports", "@layer", "@container")):
                    parse_block(body, media)
                continue
            decls = parse_declarations(body)
            if decls:
                rules.append(CssRule(prelude, decls, next(counter), media))

    parse_block(css, None)
    return rules, media_queries


# ---------------------------------------------------------------------------
# Selector matching (subset of CSS sufficient for deterministic audits)
# ---------------------------------------------------------------------------

_COMPOUND_TOKEN_RE = re.compile(
    r"""
    (?P<tag>^[a-zA-Z][\w-]*|^[*])
  | \#(?P<id>[\w-]+)
  | \.(?P<cls>[\w-]+)
  | \[(?P<attr>[^\]]+)\]
  | (?P<pseudo>::?[\w-]+(?:\([^()]*\))?)
    """,
    re.VERBOSE,
)


@dataclass
class Compound:
    tag: str | None = None
    id: str | None = None
    classes: list = field(default_factory=list)
    attrs: list = field(default_factory=list)
    pseudos: list = field(default_factory=list)

    def specificity(self) -> tuple[int, int, int]:
        ids = 1 if self.id else 0
        cls = len(self.classes) + len(self.attrs) + len(self.pseudos)
        tag = 1 if self.tag and self.tag != "*" else 0
        return (ids, cls, tag)


def parse_compound(text: str) -> Compound | None:
    text = text.strip()
    if not text:
        return None
    comp = Compound()
    pos = 0
    while pos < len(text):
        m = _COMPOUND_TOKEN_RE.match(text, pos)
        if not m or m.end() == pos:
            return None
        if m.group("tag"):
            comp.tag = m.group("tag").lower()
        elif m.group("id"):
            comp.id = m.group("id")
        elif m.group("cls"):
            comp.classes.append(m.group("cls"))
        elif m.group("attr"):
            comp.attrs.append(m.group("attr").strip())
        elif m.group("pseudo"):
            comp.pseudos.append(m.group("pseudo").lower())
        pos = m.end()
    return comp


def _has_dynamic_pseudo(compound: Compound) -> bool:
    for p in compound.pseudos:
        name = p.lstrip(":").split("(")[0]
        if name in HIDE_PSEUDOS:
            return True
    return False


def _match_attr(expr: str, node: HtmlNode) -> bool:
    m = re.match(r"^([\w-]+)\s*(?:([~|^$*]?=)\s*['\"]?([^'\"]*)['\"]?)?$", expr)
    if not m:
        return False
    name = m.group(1).lower()
    if name not in node.attrs:
        return False
    if not m.group(2):
        return True
    op = m.group(2)
    want = m.group(3) or ""
    have = node.attrs.get(name, "")
    if op == "=":
        return have == want
    if op == "~=":
        return want in have.split()
    if op == "^=":
        return have.startswith(want)
    if op == "$=":
        return have.endswith(want)
    if op == "*=":
        return want in have
    if op == "|=":
        return have == want or have.startswith(want + "-")
    return False


def _prev_element(node: HtmlNode) -> HtmlNode | None:
    if node.parent is None:
        return None
    prev = None
    for ch in node.parent.children:
        if ch is node:
            return prev
        if isinstance(ch, HtmlNode):
            prev = ch
    return None


def _match_pseudo(pseudo: str, node: HtmlNode) -> bool:
    name = pseudo.lstrip(":")
    if name == "root":
        return node.tag == "html"
    if name == "first-child":
        if node.parent is None:
            return False
        return next((c for c in node.parent.children if isinstance(c, HtmlNode)), None) is node
    if name == "last-child":
        if node.parent is None:
            return False
        kids = [c for c in node.parent.children if isinstance(c, HtmlNode)]
        return bool(kids) and kids[-1] is node
    if name.startswith("not(") and pseudo.endswith(")"):
        inner = parse_compound(name[4:-1])
        if inner is None:
            return False
        return not _match_compound(inner, node)
    if name.startswith(("is(", "where(")) and pseudo.endswith(")"):
        inner_list = [s.strip() for s in _split_top_level(name[name.index("(") + 1 : -1], ",")]
        for sel in inner_list:
            parsed = _parse_complex(sel)
            if parsed and _match_complex(parsed, len(parsed) - 1, node):
                return True
        return False
    return False


def _match_compound(comp: Compound, node: HtmlNode) -> bool:
    if comp.tag and comp.tag != "*" and node.tag != comp.tag:
        return False
    if comp.id and node.attrs.get("id") != comp.id:
        return False
    if comp.classes:
        node_classes = node.classes()
        if any(c not in node_classes for c in comp.classes):
            return False
    for a in comp.attrs:
        if not _match_attr(a, node):
            return False
    for p in comp.pseudos:
        pname = p.lstrip(":").split("(")[0]
        if pname in HIDE_PSEUDOS:
            return False
        if not _match_pseudo(p, node):
            return False
    return True


def _parse_complex(selector: str) -> list[tuple[Compound, str | None]] | None:
    """Split a complex selector into ``[(compound, combinator_to_left)]``."""

    s = selector.strip()
    if not s:
        return None
    if any(ch in s for ch in ("+", "~")) and not re.search(r"[\[\]()'\"]", s):
        return None
    parts: list[tuple[Compound, str | None]] = []
    buf = []
    combinator: str | None = None
    i = 0
    n = len(s)

    def flush() -> bool:
        nonlocal buf, combinator
        text = "".join(buf).strip()
        buf = []
        if not text:
            return True
        comp = parse_compound(text)
        if comp is None or _has_dynamic_pseudo(comp):
            return False
        parts.append((comp, combinator))
        combinator = None
        return True

    while i < n:
        ch = s[i]
        if ch == ">":
            if not flush():
                return None
            combinator = ">"
            i += 1
        elif ch in " \t\n\r":
            # peek for child combinator
            j = i
            while j < n and s[j] in " \t\n\r":
                j += 1
            if j < n and s[j] == ">":
                i = j
                continue
            if "".join(buf).strip():
                if not flush():
                    return None
                combinator = " "
            i = j
        else:
            buf.append(ch)
            i += 1
    if "".join(buf).strip():
        if not flush():
            return None
    if not parts:
        return None
    parts[0] = (parts[0][0], None)
    return parts


def _match_complex(parts: list[tuple[Compound, str | None]], idx: int, node: HtmlNode) -> bool:
    comp, _comb = parts[idx]
    if not _match_compound(comp, node):
        return False
    if idx == 0:
        return True
    comb = parts[idx][1]
    if comb == ">":
        return node.parent is not None and _match_complex(parts, idx - 1, node.parent)
    parent = node.parent
    while parent is not None:
        if _match_complex(parts, idx - 1, parent):
            return True
        parent = parent.parent
    return False


def selector_specificity(selector: str) -> tuple[int, int, int]:
    parts = _parse_complex(selector)
    if not parts:
        return (0, 0, 0)
    ids = sum(p[0].specificity()[0] for p in parts)
    cls = sum(p[0].specificity()[1] for p in parts)
    tags = sum(p[0].specificity()[2] for p in parts)
    return (ids, cls, tags)


def selector_matches(selector: str, node: HtmlNode) -> bool:
    parts = _parse_complex(selector)
    if not parts:
        return False
    return _match_complex(parts, len(parts) - 1, node)


# ---------------------------------------------------------------------------
# Styled node model shared by static and DOM modes
# ---------------------------------------------------------------------------


@dataclass
class StyledNode:
    index: int
    parent: int | None
    tag: str
    attrs: dict
    classes: list
    selector: str
    style: dict
    own_text: str
    text: str
    depth: int
    hidden: bool = False
    rect: dict | None = None
    extra: dict = field(default_factory=dict)

    @property
    def id(self) -> str:
        return self.attrs.get("id", "") or ""

    def cls_str(self) -> str:
        return " ".join(self.classes)

    def has_class_part(self, needle: str) -> bool:
        needle = needle.lower()
        return any(needle in c.lower() for c in self.classes)

    def style_px(self, prop: str, default: float | None = None) -> float | None:
        fs = self.font_size()
        val = self.style.get(prop)
        px = parse_px(val, fs)
        return px if px is not None else default

    def font_size(self) -> float:
        v = self.style.get("font-size", "16px")
        px = parse_px(v, 16.0)
        return px if px is not None else 16.0

    def font_weight(self) -> int:
        raw = str(self.style.get("font-weight", "400")).strip().lower()
        if raw in ("normal", ""):
            return 400
        if raw == "bold":
            return 700
        if raw in ("bolder", "lighter"):
            return 700 if raw == "bolder" else 300
        try:
            return int(float(raw))
        except ValueError:
            return 400

    def color_rgba(self) -> tuple[int, int, int, float]:
        return parse_color(self.style.get("color")) or (0, 0, 0, 1.0)

    def bg_rgba(self) -> tuple[int, int, int, float]:
        return parse_color(self.style.get("background-color")) or (0, 0, 0, 0.0)

    def line_height_ratio(self) -> float | None:
        fs = self.font_size()
        factor = self.style.get("_lh_factor")
        if factor:
            try:
                return float(factor)
            except ValueError:
                pass
        raw = str(self.style.get("line-height", "normal")).strip().lower()
        if raw in ("normal", ""):
            return 1.2
        px = parse_px(raw, fs)
        if px is None:
            try:
                return float(raw)
            except ValueError:
                return None
        if fs <= 0:
            return None
        return px / fs

    def has_border(self) -> bool:
        return self.border_count() > 0

    def is_frame(self) -> bool:
        """True when the border encloses the element (3+ sides) rather than a divider hairline."""

        return self.border_count() >= 3

    def border_count(self) -> int:
        count = 0
        for side in ("top", "right", "bottom", "left"):
            w = parse_px(self.style.get(f"border-{side}-width"), self.font_size()) or 0.0
            style = self.style.get(f"border-{side}-style", "none")
            if w > 0 and style not in ("none", "hidden"):
                count += 1
        return count

    def border_radius_px(self) -> float | None:
        return parse_border_radius_px(self.style.get("border-radius"), self.font_size())

    def node_children(self, nodes: list[StyledNode]) -> list[StyledNode]:
        return [n for n in nodes if n.parent == self.index]


def describe_node(node: HtmlNode, parent_sel: str = "") -> str:
    parts = [node.tag]
    if node.attrs.get("id"):
        parts.append("#" + node.attrs["id"])
    for c in node.classes():
        parts.append("." + c)
    return "".join(parts)


# ---------------------------------------------------------------------------
# Static cascade
# ---------------------------------------------------------------------------

_FONT_KEYWORDS = {"thin": 100, "extralight": 200, "light": 300, "normal": 400, "medium": 500, "semibold": 600, "bold": 700, "extrabold": 800, "black": 900}


def _resolve_vars(value: str, custom: dict[str, str], depth: int = 0) -> str:
    if depth > 6 or "var(" not in value:
        return value

    def repl(match: re.Match) -> str:
        inner = match.group(1).strip()
        name, _, fallback = inner.partition(",")
        name = name.strip()
        if name in custom:
            return _resolve_vars(custom[name], custom, depth + 1)
        return _resolve_vars(fallback.strip(), custom, depth + 1) if fallback else ""

    out = value
    for _ in range(6):
        new = re.sub(r"var\(([^()]*(?:\([^()]*\)[^()]*)*)\)", repl, out)
        if new == out:
            break
        out = new
    return out


def _expand_four(value: str) -> list[str]:
    toks = value.strip().split()
    if not toks:
        return ["0", "0", "0", "0"]
    if len(toks) == 1:
        return [toks[0]] * 4
    if len(toks) == 2:
        return [toks[0], toks[1], toks[0], toks[1]]
    if len(toks) == 3:
        return [toks[0], toks[1], toks[2], toks[1]]
    return toks[:4]


def _parse_border_shorthand(value: str) -> dict:
    v = value.strip().lower()
    res = {"width": "0px", "style": "none", "color": "currentcolor"}
    if v in ("none", "0", "hidden"):
        res["style"] = "none"
        return res
    for tok in v.split():
        if tok in ("none", "hidden", "solid", "dashed", "dotted", "double", "groove", "ridge", "inset", "outset"):
            res["style"] = tok
        elif tok in ("thin", "medium", "thick"):
            res["width"] = {"thin": "1px", "medium": "3px", "thick": "5px"}[tok]
        elif re.match(r"^[\d.]+(px|rem|em|pt)?$", tok) and not tok.startswith("0."):
            px = parse_px(tok)
            if px is not None:
                res["width"] = f"{px}px"
        elif tok == "0":
            res["width"] = "0px"
        elif parse_color(tok) is not None or tok.startswith("var("):
            res["color"] = tok
    return res


def _expand_declarations(decl: dict[str, str], parent_style: dict) -> dict[str, str]:
    """Expand CSS shorthands into longhands that our detectors read."""

    out = dict(decl)
    parent_fs = parse_px(parent_style.get("font-size", "16px")) or 16.0

    if "background" in decl:
        val = decl["background"]
        grad = "gradient(" in val.lower()
        if grad or "url(" in val.lower():
            out["background-image"] = val
            leftover = strip_css_functions(val, "gradient")
            leftover = strip_css_functions(leftover, "url")
            c = parse_color(leftover.strip()) if leftover.strip() else None
            if c is not None:
                out["background-color"] = format_color(c)
            elif "background-color" not in out:
                out["background-color"] = "rgba(0,0,0,0)"
        else:
            c = parse_color(val)
            if c is not None:
                out["background-color"] = format_color(c)
            out["background-image"] = "none"
    if "background-color" in decl:
        c = parse_color(decl["background-color"])
        if c is not None:
            out["background-color"] = format_color(c)
    if "background-image" in decl:
        out["background-image"] = decl["background-image"]

    for box in ("padding", "margin"):
        if box in decl:
            vals = _expand_four(decl[box])
            for side, v in zip(("top", "right", "bottom", "left"), vals, strict=True):
                px = parse_px(v, parent_fs)
                out[f"{box}-{side}"] = f"{px}px" if px is not None else v

    if "border" in decl:
        b = _parse_border_shorthand(decl["border"])
        for side in ("top", "right", "bottom", "left"):
            out[f"border-{side}-width"] = b["width"]
            out[f"border-{side}-style"] = b["style"]
            out[f"border-{side}-color"] = b["color"]
    for side in ("top", "right", "bottom", "left"):
        key = f"border-{side}"
        if key in decl:
            b = _parse_border_shorthand(decl[key])
            out[f"border-{side}-width"] = b["width"]
            out[f"border-{side}-style"] = b["style"]
            out[f"border-{side}-color"] = b["color"]
        wkey = f"border-{side}-width"
        if wkey in decl and wkey not in out:
            px = parse_px(decl[wkey], parent_fs)
            out[wkey] = f"{px}px" if px is not None else decl[wkey]
        skey = f"border-{side}-style"
        if skey in decl and skey not in out:
            out[skey] = decl[skey]
    if "border-color" in decl:
        vals = _expand_four(decl["border-color"])
        for side, v in zip(("top", "right", "bottom", "left"), vals, strict=True):
            out[f"border-{side}-color"] = v
    if "border-width" in decl:
        vals = _expand_four(decl["border-width"])
        for side, v in zip(("top", "right", "bottom", "left"), vals, strict=True):
            px = parse_px(v, parent_fs)
            out[f"border-{side}-width"] = f"{px}px" if px is not None else v
    if "border-style" in decl:
        vals = _expand_four(decl["border-style"])
        for side, v in zip(("top", "right", "bottom", "left"), vals, strict=True):
            out[f"border-{side}-style"] = v
    if "border-radius" in decl:
        out["border-radius"] = decl["border-radius"]
    return out


def _collect_custom_props(rules: list[CssRule]) -> dict[str, str]:
    custom: dict[str, str] = {}
    for rule in rules:
        if rule.media is not None:
            continue
        for prop, val, _imp in rule.declarations:
            if prop.startswith("--"):
                custom[prop] = val
    return custom


def _children_elements(node: HtmlNode) -> list[HtmlNode]:
    return [c for c in node.children if isinstance(c, HtmlNode)]


def build_static_nodes(root: HtmlNode, rules: list[CssRule]) -> list[StyledNode]:
    """Walk the parsed HTML tree and approximate computed styles."""

    custom = _collect_custom_props(rules)
    base_rules = [r for r in rules if r.media is None]
    # Pre-resolve selectors once
    parsed_rules: list[tuple[tuple[int, int, int], int, str, list[tuple[str, str, bool]]]] = []
    for r in base_rules:
        for sel in _split_top_level(r.selector, ","):
            sel = sel.strip()
            if not sel:
                continue
            spec = selector_specificity(sel)
            parsed_rules.append((spec, r.order, sel, r.declarations))

    styled: list[StyledNode] = []
    counter = itertools.count()

    def resolve_font_size(decl: dict[str, str], parent_fs: float) -> float:
        raw = decl.get("font-size")
        if not raw:
            return parent_fs
        v = raw.strip().lower()
        if v == "inherit":
            return parent_fs
        m = re.match(r"^([\d.]+)(rem|em|%|px|pt)?$", v)
        if not m:
            return parent_fs
        num = float(m.group(1))
        unit = m.group(2) or ""
        if unit == "rem":
            return num * 16.0
        if unit == "em":
            return num * parent_fs
        if unit == "%":
            return num / 100.0 * parent_fs
        if unit == "pt":
            return num * 4.0 / 3.0
        return num

    def resolve_line_height(
        decl: dict[str, str], font_size: float, parent_style: dict
    ) -> tuple[str, str]:
        """Return (line-height in px, unitless factor or '' when inherited as a length)."""

        raw = decl.get("line-height")
        if raw is None:
            factor = parent_style.get("_lh_factor") or ""
            if factor:
                try:
                    return f"{float(factor) * font_size:.2f}px", factor
                except ValueError:
                    factor = ""
            parent_lh_px = parse_px(parent_style.get("line-height"))
            if parent_lh_px is not None:
                return f"{parent_lh_px:.2f}px", ""
            return f"{font_size * 1.2:.2f}px", ""
        v = raw.strip().lower()
        if v == "normal":
            return f"{font_size * 1.2:.2f}px", ""
        if v == "inherit":
            factor = parent_style.get("_lh_factor") or ""
            parent_lh_px = parse_px(parent_style.get("line-height"))
            if factor:
                return f"{float(factor) * font_size:.2f}px", factor
            return f"{(parent_lh_px if parent_lh_px is not None else font_size * 1.2):.2f}px", ""
        try:
            num = float(v)
            return f"{num * font_size:.2f}px", v
        except ValueError:
            pass
        m = re.match(r"^([\d.]+)(%|em|rem|px)$", v)
        if m:
            num = float(m.group(1))
            unit = m.group(2)
            if unit == "%":
                return f"{num / 100.0 * font_size:.2f}px", ""
            if unit == "em":
                return f"{num * font_size:.2f}px", ""
            if unit == "rem":
                return f"{num * 16.0:.2f}px", ""
            return f"{num:.2f}px", ""
        return f"{font_size * 1.2:.2f}px", ""

    def walk(node: HtmlNode, parent_idx: int | None, parent_style: dict, parent_hidden: bool, depth: int) -> None:
        if node.tag in SKIP_TAGS or node.tag == "#document":
            for ch in _children_elements(node):
                walk(ch, parent_idx, parent_style, parent_hidden, depth)
            return

        matched: list[tuple[tuple[int, int, int], int, list[tuple[str, str, bool]]]] = []
        for spec, order, sel, decls in parsed_rules:
            if selector_matches(sel, node):
                matched.append((spec, order, decls))
        matched.sort(key=lambda x: (x[0], x[1]))

        non_important: dict[str, str] = {}
        important: dict[str, str] = {}
        for _spec, _order, decls in matched:
            for prop, val, imp in decls:
                target = important if imp else non_important
                target[prop] = _resolve_vars(val, custom)
        inline = node.attrs.get("style")
        if inline:
            for prop, val, imp in parse_declarations(inline):
                target = important if imp else non_important
                target[prop] = _resolve_vars(val, custom)
        merged = dict(non_important)
        merged.update(important)
        decl = _expand_declarations(merged, parent_style)

        parent_fs = parse_px(parent_style.get("font-size", "16px")) or 16.0
        font_size = resolve_font_size(decl, parent_fs)
        line_height, lh_factor = resolve_line_height(decl, font_size, parent_style)

        style: dict[str, str] = {}
        for prop in INHERITED_PROPS:
            if prop in decl:
                style[prop] = decl[prop]
            elif prop in parent_style:
                style[prop] = parent_style[prop]
            else:
                style[prop] = DEFAULT_STYLE.get(prop, "")
        style["font-size"] = f"{font_size:.2f}px"
        style["line-height"] = line_height
        style["_lh_factor"] = lh_factor
        style["color"] = format_color(parse_color(style.get("color")) or (0, 0, 0, 1.0))
        weight = str(style.get("font-weight", "400")).strip().lower()
        if weight in _FONT_KEYWORDS:
            weight = str(_FONT_KEYWORDS[weight])
        elif weight == "bolder":
            weight = "700"
        elif weight == "lighter":
            weight = "300"
        style["font-weight"] = weight

        for prop in (
            "display",
            "background-color",
            "background-image",
            "border-top-width",
            "border-right-width",
            "border-bottom-width",
            "border-left-width",
            "border-top-style",
            "border-right-style",
            "border-bottom-style",
            "border-left-style",
            "border-top-color",
            "border-right-color",
            "border-bottom-color",
            "border-left-color",
            "border-radius",
            "box-shadow",
            "padding-top",
            "padding-right",
            "padding-bottom",
            "padding-left",
            "margin-top",
            "margin-bottom",
            "max-width",
            "min-width",
            "width",
            "height",
            "min-height",
            "overflow",
            "overflow-x",
            "text-overflow",
            "object-fit",
            "position",
            "opacity",
        ):
            if prop in decl:
                style[prop] = decl[prop]
            else:
                style[prop] = DEFAULT_STYLE.get(prop, parent_style.get(prop, ""))

        if not style.get("display") and node.tag in BLOCK_DISPLAY_TAGS:
            style["display"] = "block"

        # normalise lengths we rely on (clamp() is evaluated at a 1280px reference in static mode)
        for prop in ("padding-top", "padding-right", "padding-bottom", "padding-left"):
            px = parse_length(style.get(prop), parent_fs)
            if px is not None:
                style[prop] = f"{px:.2f}px"
            elif style.get(prop) is None:
                style[prop] = "0px"
        for side in ("top", "right", "bottom", "left"):
            wkey = f"border-{side}-width"
            px = parse_px(style.get(wkey), parent_fs)
            style[wkey] = f"{px if px is not None else 0.0}px"
        for prop in ("width", "height", "min-width", "min-height", "max-width"):
            raw = style.get(prop, "auto")
            if raw and re.match(r"^[\d.]+(rem|em|pt)$", raw.strip().lower()):
                px = parse_px(raw, parent_fs)
                if px is not None:
                    style[prop] = f"{px}px"

        own_parts = [c for c in node.children if isinstance(c, str)]
        own_text = re.sub(r"\s+", " ", " ".join(own_parts)).strip()
        full_text = node.text_content()

        display_none = str(style.get("display", "")).lower() == "none"
        hidden = (
            parent_hidden
            or display_none
            or str(style.get("visibility", "")).lower() in ("hidden", "collapse")
            or "hidden" in node.attrs
        )

        idx = next(counter)
        styled.append(
            StyledNode(
                index=idx,
                parent=parent_idx,
                tag=node.tag,
                attrs=dict(node.attrs),
                classes=node.classes(),
                selector=describe_node(node),
                style=style,
                own_text=own_text,
                text=full_text,
                depth=depth,
                hidden=hidden,
                rect=None,
            )
        )
        for ch in _children_elements(node):
            if node.tag == "svg":
                break
            walk(ch, idx, style, hidden, depth + 1)

    walk(root, None, {}, False, 0)
    return styled


# ---------------------------------------------------------------------------
# Document meta
# ---------------------------------------------------------------------------


def build_meta(root: HtmlNode, css_text: str, rules: list[CssRule], media_queries: list[str], size_bytes: int) -> dict:
    html_node = find_first(root, "html")
    lang = ""
    if html_node is not None:
        lang = html_node.attrs.get("lang", "")
    viewport_meta = False
    for node_el in _iter_elements(root):
        if node_el.tag == "meta" and node_el.attrs.get("name", "").lower() == "viewport":
            viewport_meta = True
            break
    used_classes: set[str] = set()
    inline_style_count = 0
    legacy_tags = 0
    br_count = 0
    onclick_count = 0
    for n in _iter_elements(root):
        used_classes.update(n.classes())
        if "style" in n.attrs:
            inline_style_count += 1
        if n.tag in ("font", "center", "marquee"):
            legacy_tags += 1
        if n.tag == "br":
            br_count += 1
        if n.tag in ("div", "span") and ("onclick" in n.attrs or n.attrs.get("role") == "button"):
            onclick_count += 1
    has_focus_styles = bool(re.search(r":focus(-visible|-within)?\b", css_text))
    return {
        "lang": lang,
        "viewport_meta": viewport_meta,
        "css_rules": rules,
        "media_queries": media_queries,
        "css_text": css_text,
        "used_classes": used_classes,
        "inline_style_count": inline_style_count,
        "legacy_tags": legacy_tags,
        "br_count": br_count,
        "clickable_non_semantic": onclick_count,
        "has_focus_styles": has_focus_styles,
        "size_bytes": size_bytes,
        "doctype": True,
    }


def _iter_elements(node: HtmlNode):
    for ch in node.children:
        if isinstance(ch, HtmlNode):
            yield ch
            if ch.tag not in ("svg",):
                yield from _iter_elements(ch)


# ---------------------------------------------------------------------------
# Shared detector helpers
# ---------------------------------------------------------------------------


def element_children(nodes: list[StyledNode], parent_index: int) -> list[StyledNode]:
    return [n for n in nodes if n.parent == parent_index]


def is_chip(node: StyledNode) -> bool:
    if CHIP_CLASS_RE.search(node.cls_str()):
        return True
    r = node.border_radius_px()
    return bool(r and r >= 100 and node.tag in ("span", "div", "a", "button", "strong", "small", "em"))


def effective_background(node: StyledNode, nodes_by_index: dict[int, StyledNode]) -> tuple[tuple[int, int, int, float], list]:
    """Return (background colour behind a node, extra candidate colours from a gradient).

    Layers are collected from the element upward; translucent fills (e.g. a white
    22% pill over a purple gradient) are composited over the gradient stop or the
    nearest opaque ancestor instead of over plain white.
    """

    layers: list[tuple[int, int, int, float]] = []
    gradient_cols: list[tuple[int, int, int, float]] = []
    cur: StyledNode | None = node
    seen = 0
    while cur is not None and seen < 60:
        bg = cur.bg_rgba()
        bgi = cur.style.get("background-image", "none") or "none"
        if "gradient(" in bgi.lower():
            cols = [c for c in extract_colors(bgi) if c[3] > 0.05]
            if cols:
                gradient_cols = cols
                break
        if bg[3] > 0.05:
            layers.append(bg)
            if bg[3] >= 0.999:
                break
        cur = nodes_by_index.get(cur.parent) if cur.parent is not None else None
        seen += 1
    bases = gradient_cols if gradient_cols else [(255, 255, 255, 1.0)]
    finals: list[tuple[int, int, int, float]] = []
    for base in bases:
        col = composite(base, (255, 255, 255, 1.0))
        for layer in reversed(layers):
            col = composite(layer, col)
        finals.append(col)
    main = finals[0]
    others = finals[1:] if len(finals) > 1 else []
    return main, others


def estimate_text_width(text: str, font_size: float) -> float:
    width = 0.0
    for ch in text:
        if ch.isspace():
            width += 0.3 * font_size
        elif "\uac00" <= ch <= "\ud7a3" or "\u3131" <= ch <= "\u318e":
            width += 1.0 * font_size
        elif ch.isupper() or ch.isdigit():
            width += 0.62 * font_size
        else:
            width += 0.52 * font_size
    return width


def pixel_length(value: str | None, font_size: float) -> float | None:
    if value is None:
        return None
    raw = value.strip().lower()
    if raw.endswith("%"):
        return None
    px = parse_px(raw, font_size)
    return px


# ---------------------------------------------------------------------------
# Detector: page-level checks (run once per document)
# ---------------------------------------------------------------------------


def analyze_page(
    nodes: list[StyledNode],
    meta: dict,
    mode: str,
    findings: Findings,
    *,
    viewport: int | None = None,
    brief: dict | None = None,
) -> None:
    """Run every page-level deterministic detector on styled nodes."""

    from . import audit_typo_ko  # local import to avoid a module cycle

    by_index = {n.index: n for n in nodes}
    visible = [n for n in nodes if not n.hidden]
    text_nodes = [n for n in visible if n.own_text]

    findings.stats.update(
        {
            "elements": len(nodes),
            "visible_elements": len(visible),
            "text_nodes": len(text_nodes),
            "mode": mode,
        }
    )

    _detect_images(nodes, visible, meta, findings, mode, viewport)
    _detect_borders(nodes, visible, by_index, findings, mode, viewport)
    _detect_section_rhythm(visible, meta, findings, mode, viewport)
    _detect_css_slop(meta, findings, mode, viewport)
    _detect_pills(visible, findings, mode, viewport)
    _detect_card_grids(visible, findings, mode, viewport)
    _detect_palette(meta, findings, mode, viewport)
    _detect_radius_fonts(meta, visible, findings, mode, viewport)
    audit_typo_ko.check_typography(visible, meta, findings, mode, viewport)
    _detect_headings(visible, findings, mode, viewport)
    _detect_landmarks(visible, meta, findings, mode, viewport)
    _detect_hero_ctas(visible, findings, mode, viewport)
    _detect_touch_targets(visible, findings, mode, viewport)
    _detect_overflow_static(visible, findings, mode, viewport)
    _detect_fixed_widths_static(visible, findings, mode, viewport)
    _detect_essentials(visible, findings, mode, viewport, brief)
    _detect_breakpoints(meta, findings, mode, viewport)
    _detect_responsive_fluid(visible, meta, findings, mode, viewport)
    _detect_markup_quality(visible, meta, findings, mode, viewport)
    _detect_contrast(visible, text_nodes, by_index, findings, mode, viewport)
    _collect_gate_data(visible, nodes, meta, findings, mode)


def _detect_images(nodes, visible, meta, findings, mode, viewport) -> None:
    penalty_total = 0.0
    broken = []
    missing_alt = []
    for n in nodes:
        if n.tag != "img":
            continue
        src = (n.attrs.get("src") or n.attrs.get("data-src") or "").strip()
        if not src:
            broken.append({"selector": n.selector, "reason": "empty src"})
            findings.add("VF-01", "Image has an empty source", 1.0, selector=n.selector, viewport=viewport)
            penalty_total += 1.0
            continue
        alt = n.attrs.get("alt")
        if alt is None or not alt.strip():
            missing_alt.append({"selector": n.selector})
        if n.hidden:
            continue
        # distortion check
        object_fit = (n.style.get("object-fit") or "fill").lower()
        intrinsic = None
        rendered = None
        if mode == "dom":
            iw = n.extra.get("naturalWidth") or 0
            ih = n.extra.get("naturalHeight") or 0
            if iw > 0 and ih > 0:
                intrinsic = (iw, ih)
            if n.rect and n.rect.get("w", 0) > 0 and n.rect.get("h", 0) > 0:
                rendered = (n.rect["w"], n.rect["h"])
        else:
            intrinsic = _static_intrinsic_size(src, n)
            fs = n.font_size()
            w = pixel_length(n.style.get("width"), fs)
            h = pixel_length(n.style.get("height"), fs)
            if w is None and n.attrs.get("width", "").isdigit():
                w = float(n.attrs["width"])
            if h is None and n.attrs.get("height", "").isdigit():
                h = float(n.attrs["height"])
            if w and h:
                rendered = (w, h)
        if intrinsic and rendered and object_fit not in ("cover", "contain", "scale-down"):
            nat_ratio = intrinsic[0] / intrinsic[1]
            ren_ratio = rendered[0] / rendered[1]
            diff = abs(ren_ratio - nat_ratio) / nat_ratio
            if diff > 0.15:
                findings.add(
                    "VF-01",
                    f"Image distorted: intrinsic {intrinsic[0]}x{intrinsic[1]} rendered {rendered[0]:.0f}x{rendered[1]:.0f} without object-fit",
                    1.0,
                    selector=n.selector,
                    viewport=viewport,
                    slop="S10",
                    intrinsic=list(intrinsic),
                    rendered=[round(rendered[0], 1), round(rendered[1], 1)],
                )
                penalty_total += 1.0
        elif not n.attrs.get("width") and not n.attrs.get("height") and "height" not in n.style:
            findings.add(
                "VF-01",
                "Image has no intrinsic dimensions (width/height or aspect-ratio)",
                0.25,
                selector=n.selector,
                viewport=viewport,
            )
            penalty_total += 0.25
        if penalty_total >= 3.0:
            break
    findings.gate_data["broken_images"] = broken
    findings.gate_data["missing_alt"] = missing_alt
    findings.stats["images"] = sum(1 for n in nodes if n.tag == "img")


def _static_intrinsic_size(src: str, node: StyledNode) -> tuple[int, int] | None:
    if "data:image/svg" in src:
        try:
            head = urllib.parse.unquote(src.split(",", 1)[1][:400])
        except IndexError:
            head = ""
        m = re.search(r'viewBox=["\']\s*([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)', head)
        if m:
            w, h = float(m.group(3)), float(m.group(4))
            if w > 0 and h > 0:
                return (int(w), int(h))
        m = re.search(r'width=["\']([\d.]+)(?:px)?["\'][^>]*height=["\']([\d.]+)', head)
        if m:
            return (int(float(m.group(1))), int(float(m.group(2))))
    wa = node.attrs.get("width", "")
    ha = node.attrs.get("height", "")
    if wa.replace(".", "", 1).isdigit() and ha.replace(".", "", 1).isdigit():
        return (int(float(wa)), int(float(ha)))
    return None


def _detect_borders(nodes, visible, by_index, findings, mode, viewport) -> None:
    total = 0.0
    for n in visible:
        if not n.is_frame():
            continue
        bordered_ancestors = 0
        cur = by_index.get(n.parent) if n.parent is not None else None
        while cur is not None and cur.tag not in ("body", "html"):
            if not cur.hidden and cur.is_frame():
                bordered_ancestors += 1
            cur = by_index.get(cur.parent) if cur.parent is not None else None
        if bordered_ancestors >= 1:
            shadow = "box-shadow" in n.style and n.style.get("box-shadow", "none") != "none"
            penalty = min(1.0, 0.5 * bordered_ancestors + (0.25 if shadow else 0.0))
            msg = (
                f"Framed box nested inside {bordered_ancestors} framed ancestor(s)"
                + (" with its own shadow" if shadow else "")
            )
            findings.add(
                "VF-02",
                msg,
                0.0 if total >= 3.0 else penalty,
                selector=n.selector,
                viewport=viewport,
                slop="S03",
                bordered_ancestors=bordered_ancestors,
            )
            total += penalty


def _detect_section_rhythm(visible, meta, findings, mode, viewport) -> None:
    sections = [n for n in visible if n.tag == "section"]
    if len(sections) < 4:
        return
    tuples = []
    for s in sections:
        tuples.append((round(s.style_px("padding-top", 0) or 0), round(s.style_px("padding-bottom", 0) or 0)))
    from collections import Counter

    counts = Counter(tuples)
    rhythm, freq = counts.most_common(1)[0]
    if freq >= 4 and freq / len(tuples) >= 0.8:
        findings.add(
            "VF-03",
            f"{freq} of {len(tuples)} sections share identical vertical padding ({rhythm[0]}px/{rhythm[1]}px) — monotonous rhythm",
            2.0,
            selector="section",
            viewport=viewport,
            slop="S07",
            sections=len(tuples),
        )


def _iter_css_declarations(meta: dict):
    for rule in meta.get("css_rules", []):
        for prop, val, _imp in rule.declarations:
            yield rule.selector, prop, val


def _detect_css_slop(meta, findings, mode, viewport) -> None:
    grad_pen = 0.0
    glow_pen = 0.0
    for selector, prop, val in _iter_css_declarations(meta):
        lower = val.lower()
        if prop in ("background", "background-image") and "gradient(" in lower:
            colors = extract_colors(val)
            purple = False
            for c in colors:
                h, sat, lum = color_hsl(c)
                if sat >= 0.42 and 0.22 <= lum <= 0.82 and 220 <= h <= 318:
                    purple = True
                    break
            if purple and grad_pen < 3.0:
                findings.add(
                    "OR-01",
                    "Purple-blue gradient fill (template slop)",
                    1.5,
                    selector=selector.strip()[:120],
                    viewport=viewport,
                    slop="S06",
                    value=val[:160],
                )
                grad_pen += 1.5
        if prop == "box-shadow" and lower != "none":
            parts = [p.strip() for p in val.split(",")]
            for part in parts:
                cols = extract_colors(part)
                lengths = [parse_px(t) for t in part.split() if parse_px(t) is not None]
                blur = lengths[2] if len(lengths) >= 3 else 0.0
                for c in cols:
                    h, sat, lum = color_hsl(c)
                    if blur and blur >= 12 and sat >= 0.45 and c[3] > 0.15 and glow_pen < 3.0:
                        findings.add(
                            "OR-01",
                            f"Neon glow box-shadow (blur {blur:.0f}px, saturated colour)",
                            1.0,
                            selector=selector.strip()[:120],
                            viewport=viewport,
                            slop="S06",
                            value=part[:120],
                        )
                        glow_pen += 1.0
                        break


def _detect_pills(visible, findings, mode, viewport) -> None:
    pills = []
    for n in visible:
        if not n.own_text:
            continue
        r = n.border_radius_px()
        if r is not None and r >= 100:
            pills.append(n)
    if len(pills) >= 3:
        penalty = min(2.0, 0.5 * len(pills))
        findings.add(
            "OR-02",
            f"{len(pills)} pill badges (border-radius >= 100px) across the page",
            penalty,
            selector=pills[0].selector,
            viewport=viewport,
            slop="S06",
            count=len(pills),
            samples=[p.selector for p in pills[:6]],
        )
    findings.stats["pill_badges"] = len(pills)


def _is_card_like(n: StyledNode, nodes: list[StyledNode]) -> bool:
    if n.tag in ("section", "header", "footer", "main", "nav", "ul", "ol"):
        return False
    kids = element_children(nodes, n.index)
    if not kids:
        return False
    if n.has_border() or n.bg_rgba()[3] > 0.05:
        return True
    if n.style.get("box-shadow", "none") not in ("none", "", None):
        return True
    r = n.border_radius_px()
    if r and r > 0:
        return True
    return n.tag in ("article", "div", "li", "a")


def _inside_nav(node: StyledNode, by_index: dict[int, StyledNode]) -> bool:
    cur: StyledNode | None = node
    while cur is not None:
        if cur.tag in ("nav", "header", "footer", "ul", "ol"):
            return True
        cur = by_index.get(cur.parent) if cur.parent is not None else None
    return False


def _detect_card_grids(visible, findings, mode, viewport) -> None:
    by_index = {n.index: n for n in visible}
    groups = []
    for parent in visible:
        if parent.tag in ("ul", "ol", "nav", "select"):
            continue
        kids = [k for k in element_children(visible, parent.index)]
        if len(kids) < 3:
            continue
        buckets: dict[str, list[StyledNode]] = {}
        for k in kids:
            if _inside_nav(k, by_index):
                continue
            sig = k.tag + "." + ".".join(sorted(k.classes))
            buckets.setdefault(sig, []).append(k)
        for _sig, members in buckets.items():
            if len(members) < 3:
                continue
            card_like = [m for m in members if _is_card_like(m, visible)]
            if len(card_like) >= 3 and len(card_like) / len(kids) >= 0.5:
                groups.append((parent, members))
    penalty_total = 0.0
    for parent, members in groups:
        if penalty_total >= 3.0:
            break
        findings.add(
            "OR-03",
            f"{len(members)} identical sibling cards in a grid ({members[0].selector})",
            1.5,
            selector=parent.selector,
            viewport=viewport,
            count=len(members),
            item_selector=members[0].selector,
        )
        penalty_total += 1.5
    findings.stats["repeated_card_groups"] = len(groups)


def _detect_palette(meta, findings, mode, viewport) -> None:
    colors: dict[str, tuple[int, int, int, float]] = {}
    for _selector, _prop, val in _iter_css_declarations(meta):
        for c in extract_colors(val):
            if is_chromatic(c):
                colors[format_color(c)] = c
    findings.stats["chromatic_colors"] = len(colors)
    if len(colors) > 6:
        penalty = min(3.0, 0.5 + 0.4 * (len(colors) - 6))
        findings.add(
            "BR-01",
            f"{len(colors)} distinct chromatic colours in CSS (palette drift)",
            penalty,
            selector=":root",
            viewport=viewport,
            colors=sorted(colors)[:14],
        )


def _detect_radius_fonts(meta, visible, findings, mode, viewport) -> None:
    radii: dict[float, str] = {}
    families: dict[str, str] = {}
    for rule in meta.get("css_rules", []):
        for prop, val, _imp in rule.declarations:
            if prop == "border-radius":
                for tok in val.split():
                    px = parse_border_radius_px(tok)
                    if px is not None and px > 0:
                        radii.setdefault(px, rule.selector.strip()[:80])
            elif prop == "font-family":
                if "var(" in val.lower():
                    continue
                first = val.split(",")[0].strip().strip("'\"").lower()
                if first and first not in ("inherit", "initial", "unset"):
                    families.setdefault(first, rule.selector.strip()[:80])
    # DOM mode: also collect computed values from rendered nodes (catches inline/mixed)
    for n in visible:
        if n.own_text:
            fam = (n.style.get("font-family") or "").split(",")[0].strip().strip("'\"").lower()
            if fam:
                families.setdefault(fam, n.selector)
        r = n.border_radius_px()
        if r is not None and r > 0 and n.has_border() or (r and r > 0 and n.bg_rgba()[3] > 0.05):
            radii.setdefault(r, n.selector)
    findings.stats["distinct_radii"] = len(radii)
    findings.stats["font_families"] = sorted(families)
    if len(radii) > 3:
        penalty = min(2.0, (len(radii) - 3) * 0.5)
        findings.add(
            "BR-02",
            f"{len(radii)} distinct border-radius values: {sorted(round(r) for r in radii)[:10]}",
            penalty,
            selector=":root",
            viewport=viewport,
            radii=sorted(round(r) for r in radii)[:12],
        )
    if len(families) > 3:
        findings.add(
            "BR-02",
            f"{len(families)} distinct font families mixed: {sorted(families)[:6]}",
            1.0,
            selector=":root",
            viewport=viewport,
            families=sorted(families)[:8],
        )


def _detect_headings(visible, findings, mode, viewport) -> None:
    headings = [n for n in visible if n.tag in ("h1", "h2", "h3", "h4", "h5", "h6")]
    h1 = [h for h in headings if h.tag == "h1"]
    if not h1:
        findings.add("IA-01", "No visible h1 on the page", 2.0, selector="body", viewport=viewport)
        return
    if len(h1) > 1:
        findings.add(
            "IA-01",
            f"{len(h1)} h1 elements — keep exactly one",
            1.0,
            selector=h1[1].selector,
            viewport=viewport,
            count=len(h1),
        )
    prev = 0
    skip_pen = 0.0
    for h in headings:
        lvl = int(h.tag[1])
        if prev and lvl > prev + 1 and skip_pen < 2.0:
            findings.add(
                "IA-01",
                f"Heading level skipped: h{prev} -> h{lvl}",
                0.5,
                selector=h.selector,
                viewport=viewport,
            )
            skip_pen += 0.5
        prev = lvl
    findings.stats["headings"] = [h.tag for h in headings]


def _detect_landmarks(visible, meta, findings, mode, viewport) -> None:
    tags = {n.tag for n in visible}
    sections = [n for n in visible if n.tag == "section"]
    penalty = 0.0
    if len(sections) < 2:
        findings.add("IA-02", f"Only {len(sections)} section element(s) — content is not grouped", 1.0, selector="body", viewport=viewport)
        penalty += 1.0
    elif len(sections) > 12:
        findings.add("IA-02", f"{len(sections)} section elements — structure is fragmented", 1.0, selector="body", viewport=viewport)
        penalty += 1.0
    missing = [t for t in ("header", "main", "footer") if t not in tags]
    if len(missing) >= 2:
        findings.add("IA-02", f"Missing landmarks: {', '.join(missing)}", 1.0, selector="body", viewport=viewport)
    elif missing:
        findings.add("IA-02", f"Missing landmark: {', '.join(missing)}", 0.5, selector="body", viewport=viewport)
    findings.stats["sections"] = len(sections)


def _find_hero(visible) -> StyledNode | None:
    for n in visible:
        if n.has_class_part("hero"):
            return n
    for n in visible:
        if n.tag == "section":
            return n
    for n in visible:
        if n.tag == "main":
            kids = [k for k in visible if k.parent == n.index]
            if kids:
                return kids[0]
    return None


def _is_cta(n: StyledNode) -> bool:
    if n.tag == "button":
        return True
    if n.tag == "input" and n.attrs.get("type", "").lower() in ("submit", "button"):
        return True
    if n.attrs.get("role") == "button":
        return True
    if n.tag == "a" and (n.has_class_part("btn") or n.has_class_part("button") or n.has_class_part("cta")):
        return True
    return False


def _detect_hero_ctas(visible, findings, mode, viewport) -> None:
    by_index = {n.index: n for n in visible}
    hero = _find_hero(visible)
    if hero is None:
        return
    ctas: list[StyledNode] = []
    for n in visible:
        if not _is_cta(n):
            continue
        cur: StyledNode | None = n
        inside = False
        while cur is not None:
            if cur.index == hero.index:
                inside = True
                break
            cur = by_index.get(cur.parent) if cur.parent is not None else None
        if inside and not _inside_nav(n, by_index):
            ctas.append(n)
    if len(ctas) >= 3:
        findings.add(
            "IA-03",
            f"{len(ctas)} competing CTA controls inside the hero",
            2.0,
            selector=hero.selector,
            viewport=viewport,
            slop="S08",
            ctas=[c.own_text[:24] or c.selector for c in ctas[:6]],
        )
    findings.stats["hero_ctas"] = len(ctas)


def _estimate_control_size(n: StyledNode, mode: str) -> tuple[float | None, float | None]:
    if mode == "dom" and n.rect:
        return (n.rect.get("w"), n.rect.get("h"))
    fs = n.font_size()
    pad_t = n.style_px("padding-top", 0.0) or 0.0
    pad_b = n.style_px("padding-bottom", 0.0) or 0.0
    pad_l = n.style_px("padding-left", 0.0) or 0.0
    pad_r = n.style_px("padding-right", 0.0) or 0.0
    lh_ratio = n.line_height_ratio() or 1.2
    if n.style.get("height") and n.style.get("height") not in ("auto", ""):
        h = pixel_length(n.style.get("height"), fs)
    elif n.style.get("min-height") and n.style.get("min-height") not in ("auto", ""):
        h = pixel_length(n.style.get("min-height"), fs)
    else:
        h = fs * lh_ratio + pad_t + pad_b
    if n.style.get("width") and n.style.get("width") not in ("auto", ""):
        w = pixel_length(n.style.get("width"), fs)
    elif n.style.get("min-width") and n.style.get("min-width") not in ("auto", ""):
        w = pixel_length(n.style.get("min-width"), fs)
    else:
        text = n.own_text or n.text or "X"
        w = estimate_text_width(text[:24], fs) + pad_l + pad_r
    return (w, h)


def _detect_touch_targets(visible, findings, mode, viewport) -> None:
    by_index = {n.index: n for n in visible}
    total = 0.0
    checked = 0
    for n in visible:
        target = False
        if n.tag in ("button", "select", "textarea"):
            target = True
        elif n.tag == "input" and n.attrs.get("type", "text").lower() not in ("hidden",):
            target = True
        elif n.attrs.get("role") == "button":
            target = True
        elif n.tag == "a" and n.own_text and (
            n.has_class_part("btn") or n.has_class_part("button") or n.has_class_part("cta") or _inside_nav(n, by_index)
        ):
            target = True
        if not target:
            continue
        w, h = _estimate_control_size(n, mode)
        if w is None or h is None:
            continue
        checked += 1
        if w < 43.5 or h < 43.5:
            if total < 2.0:
                penalty = min(0.4, 2.0 - total)
                findings.add(
                    "US-01",
                    f"Touch target {w:.0f}x{h:.0f}px is below 44x44px ({n.own_text[:20] or n.tag})",
                    penalty,
                    selector=n.selector,
                    viewport=viewport,
                    width=round(w, 1),
                    height=round(h, 1),
                )
                total += penalty
    findings.stats["interactive_targets_checked"] = checked


def _detect_overflow_static(visible, findings, mode, viewport) -> None:
    if mode == "dom":
        return
    total = 0.0
    for n in visible:
        ws = (n.style.get("white-space") or "normal").lower()
        kids = [k for k in visible if k.parent == n.index]
        if ws == "nowrap" and len(kids) >= 4 and total < 2.0:
            penalty = min(1.0, 2.0 - total)
            findings.add(
                "US-02",
                f"nowrap row with {len(kids)} children will overflow narrow viewports",
                penalty,
                selector=n.selector,
                viewport=viewport,
                slop="S02",
            )
            total += penalty
        wb = (n.style.get("word-break") or "normal").lower()
        if wb == "break-all" and n.own_text and KOREAN_RE.search(n.own_text) and total < 2.0:
            penalty = min(0.5, 2.0 - total)
            findings.add(
                "US-02",
                "word-break: break-all splits Korean words mid-syllable",
                penalty,
                selector=n.selector,
                viewport=viewport,
                slop="S02",
            )
            total += penalty


def _detect_fixed_widths_static(visible, findings, mode, viewport) -> None:
    """Static heuristic for PL-02: fixed widths wider than a phone viewport."""

    if mode == "dom":
        return
    total = 0.0
    for n in visible:
        if n.tag in ("html", "body"):
            continue
        fs = n.font_size()
        w = pixel_length(n.style.get("width"), fs)
        if w is None or w <= 360:
            continue
        maxw = (n.style.get("max-width") or "none").replace(" ", "").lower()
        if "100%" in maxw or maxw.endswith("%"):
            continue
        if total >= 2.0:
            break
        penalty = min(1.0, 2.0 - total)
        findings.add(
            "PL-02",
            f"Fixed width {w:.0f}px exceeds a 390px viewport ({n.selector})",
            penalty,
            selector=n.selector,
            viewport=viewport,
            slop="S02",
            fixed_width=round(w, 1),
        )
        total += penalty


def _detect_essentials(visible, findings, mode, viewport, brief) -> None:
    tags = {n.tag for n in visible}
    missing = []
    if not any(n.tag == "h1" for n in visible):
        missing.append("h1 title")
    if not any(n.tag == "main" or n.attrs.get("role") == "main" for n in visible):
        missing.append("main region")
    if not any(_is_cta(n) for n in visible):
        missing.append("primary CTA")
    if "footer" not in tags and not any("contact" in (n.text or "").lower() for n in visible):
        missing.append("footer/contact")
    if brief and brief.get("required_keywords"):
        page_text = " ".join(n.text for n in visible if n.text)
        for kw in brief["required_keywords"]:
            if kw and kw not in page_text and kw.lower() not in page_text.lower():
                missing.append(f"keyword '{kw}'")
    for item in missing[:4]:
        findings.add("IN-01", f"Missing essential element: {item}", 1.0, selector="body", viewport=viewport)


def _detect_breakpoints(meta, findings, mode, viewport) -> None:
    queries = meta.get("media_queries", [])
    narrow = []
    for q in queries:
        ql = q.lower()
        nums = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)(?:px|em|rem)", ql)]
        px = max(nums) if nums else 0.0
        if "max-width" in ql and px <= 1024:
            narrow.append(q)
    if len(narrow) == 0:
        findings.add("PL-01", "No narrow-width media queries found", 2.0, selector=":root", viewport=viewport)
    elif len(narrow) == 1:
        findings.add("PL-01", f"Only one narrow breakpoint: {narrow[0][:60]}", 1.0, selector=":root", viewport=viewport)
    findings.stats["media_queries"] = len(queries)
    findings.stats["narrow_breakpoints"] = len(narrow)


def _detect_responsive_fluid(visible, meta, findings, mode, viewport) -> None:
    # viewport meta
    if not meta.get("viewport_meta"):
        findings.add("PL-03", "Missing viewport meta tag", 0.5, selector="head", viewport=viewport)
        findings.add("FQ-01", "Missing viewport meta tag", 0.5, selector="head", viewport=viewport)
    decl_text = []
    for rule in meta.get("css_rules", []):
        for prop, val, _imp in rule.declarations:
            decl_text.append((rule.selector.lower(), prop, val.lower()))
    img_nodes = [n for n in visible if n.tag == "img"]
    fluid_media = False
    for sel, prop, val in decl_text:
        if prop == "max-width" and "100%" in val and ("img" in sel or "svg" in sel or "video" in sel or "media" in sel or sel == "*"):
            fluid_media = True
    for n in img_nodes:
        mw = (n.style.get("max-width") or "").replace(" ", "")
        if "100%" in mw:
            fluid_media = True
    if img_nodes and not fluid_media:
        findings.add("PL-03", "Images are not constrained with max-width: 100%", 0.5, selector="img", viewport=viewport)
    flexible = False
    for _sel, prop, val in decl_text:
        if prop == "flex-wrap" and "wrap" in val:
            flexible = True
        if prop == "grid-template-columns" and ("auto-fit" in val or "auto-fill" in val or "minmax(" in val or "1fr" in val):
            flexible = True
        if prop == "display" and "grid" in val:
            flexible = True
    if not flexible:
        findings.add("PL-03", "No fluid grid/flex layout found", 0.5, selector="body", viewport=viewport)


def _detect_markup_quality(visible, meta, findings, mode, viewport) -> None:
    # FQ-01
    if not meta.get("lang"):
        findings.add("FQ-01", "html element has no lang attribute", 0.5, selector="html", viewport=viewport)
    tags = {n.tag for n in visible}
    missing = [t for t in ("header", "main", "footer") if t not in tags]
    if missing:
        penalty = 0.5 if len(missing) >= 2 else 0.25
        findings.add("FQ-01", f"Missing semantic landmarks: {', '.join(missing)}", penalty, selector="body", viewport=viewport)
    click_divs = meta.get("clickable_non_semantic", 0)
    if click_divs:
        findings.add(
            "FQ-01",
            f"{click_divs} clickable div/span without semantic button",
            min(0.5, 0.25 * click_divs),
            selector="body",
            viewport=viewport,
        )

    # FQ-02 dead CSS classes + duplicate selectors (duplicates are per media context)
    rules = meta.get("css_rules", [])
    used = meta.get("used_classes", set())
    css_classes: set[str] = set()
    selector_counts: dict[tuple[str, str], int] = {}
    for r in rules:
        norm = re.sub(r"\s+", " ", r.selector.strip())
        key = (r.media or "", norm)
        selector_counts[key] = selector_counts.get(key, 0) + 1
        for sel in _split_top_level(r.selector, ","):
            sel = re.sub(r"::?[\w-]+", "", sel)  # drop pseudo
            for m in re.finditer(r"\.([A-Za-z_][\w-]*)", sel):
                css_classes.add(m.group(1))
    dead = sorted(c for c in css_classes if c not in used)
    findings.stats["css_classes"] = len(css_classes)
    findings.stats["dead_css_classes"] = dead[:20]
    if css_classes and len(css_classes) >= 5 and len(dead) / len(css_classes) > 0.2:
        penalty = min(1.5, 0.5 + len(dead) / len(css_classes))
        findings.add(
            "FQ-02",
            f"{len(dead)} of {len(css_classes)} class selectors are unused in the markup",
            penalty,
            selector=":root",
            viewport=viewport,
            dead_classes=dead[:12],
        )
    dups = {f"{sel} @ {media or 'base'}": n for (media, sel), n in selector_counts.items() if n >= 2 and sel not in ("", "*")}
    if dups:
        penalty = 1.0 if len(dups) >= 2 else 0.5
        findings.add(
            "FQ-02",
            f"{len(dups)} selector(s) declared more than once: {', '.join(list(dups)[:4])}",
            penalty,
            selector=":root",
            viewport=viewport,
            duplicates={k: v for k, v in list(dups.items())[:6]},
        )

    # FQ-03 markup hygiene
    inline = meta.get("inline_style_count", 0)
    if inline > 6:
        penalty = 1.0 if inline > 12 else 0.5
        findings.add("FQ-03", f"{inline} inline style attributes", penalty, selector="body", viewport=viewport)
    legacy = meta.get("legacy_tags", 0)
    br = meta.get("br_count", 0)
    if legacy:
        findings.add("FQ-03", f"{legacy} legacy presentational tag(s) (font/center/marquee)", 0.5, selector="body", viewport=viewport)
    if br > 4:
        findings.add("FQ-03", f"{br} <br> tags used for layout", 0.5, selector="body", viewport=viewport)
    size = meta.get("size_bytes", 0)
    if size > 150_000:
        findings.add("FQ-03", f"HTML document is {size // 1024}KB", 0.5, selector="body", viewport=viewport)


def _detect_contrast(visible, text_nodes, by_index, findings, mode, viewport) -> None:
    failures = []
    faint_count = 0
    with_grad = 0
    for n in text_nodes:
        fg = n.color_rgba()
        if fg[3] <= 0.05:
            continue
        bg, grads = effective_background(n, by_index)
        fs = n.font_size()
        weight = n.font_weight()
        large = fs >= 24 or (fs >= 18.66 and weight >= 700)
        threshold = 3.0 if large else 4.5
        candidates = [bg] + (grads if grads else [])
        if len(candidates) > 1:
            with_grad += 1
        worst = None
        for cand in candidates:
            ratio = contrast_ratio(fg, cand)
            if worst is None or ratio < worst:
                worst = ratio
        ratio = worst if worst is not None else 21.0
        if ratio < threshold:
            failures.append(
                {
                    "selector": n.selector,
                    "text": n.own_text[:48],
                    "ratio": round(ratio, 2),
                    "threshold": threshold,
                    "font_size": round(fs, 1),
                }
            )
            if ratio < 3.0:
                faint_count += 1
    findings.gate_data["contrast_failures"] = failures
    findings.stats["contrast_checked"] = len(text_nodes)
    if failures:
        worst_fail = min(failures, key=lambda f: f["ratio"])
        findings.add(
            "G1",
            f"{len(failures)} text element(s) below WCAG AA contrast (worst {worst_fail['ratio']}:1)",
            0.0,
            selector=worst_fail["selector"],
            viewport=viewport,
            gate="G1",
        )
    if faint_count:
        penalty = min(1.0, 0.5 * faint_count)
        # US-04 contrast rule is 1 point
        findings.add(
            "US-04",
            f"{faint_count} text element(s) below 3.0:1 contrast",
            penalty,
            selector=failures[0]["selector"] if failures else "body",
            viewport=viewport,
            slop="S09",
            count=faint_count,
        )
    elif failures:
        findings.add(
            "US-04",
            f"{len(failures)} text element(s) below WCAG AA contrast",
            min(1.0, 0.25 * len(failures)),
            selector=failures[0]["selector"],
            viewport=viewport,
        )


def _collect_gate_data(visible, nodes, meta, findings, mode) -> None:
    # links
    ids_present = {n.attrs.get("id") for n in nodes if n.attrs.get("id")}
    bad_links = []
    for n in nodes:
        if n.tag != "a":
            continue
        href = n.attrs.get("href")
        if href is None:
            continue
        h = href.strip()
        if h in ("#", "", "javascript:void(0)", "javascript:;"):
            bad_links.append({"selector": n.selector, "href": h})
        elif h.startswith("#") and len(h) > 1 and h[1:] not in ids_present:
            bad_links.append({"selector": n.selector, "href": h, "reason": "fragment target missing"})
    findings.gate_data["bad_links"] = bad_links
    # form controls without labels
    labeled_for = {n.attrs.get("for") for n in nodes if n.tag == "label" and n.attrs.get("for")}
    unlabeled = []
    for n in nodes:
        if n.tag in ("input", "select", "textarea"):
            itype = n.attrs.get("type", "text").lower()
            if n.tag == "input" and itype in ("hidden", "submit", "button", "reset", "image"):
                continue
            if n.attrs.get("aria-label") or n.attrs.get("aria-labelledby"):
                continue
            if n.attrs.get("id") and n.attrs["id"] in labeled_for:
                continue
            # wrapping label?
            parent = n.parent
            wrapped = False
            idx = {x.index: x for x in nodes}
            cur = idx.get(parent) if parent is not None else None
            while cur is not None and cur.tag not in ("body", "main", "form"):
                if cur.tag == "label":
                    wrapped = True
                    break
                cur = idx.get(cur.parent) if cur.parent is not None else None
            if not wrapped:
                unlabeled.append({"selector": n.selector, "type": n.tag})
    findings.gate_data["unlabeled_controls"] = unlabeled
    findings.gate_data["mode"] = mode
    findings.gate_data["has_focus_styles"] = bool(meta.get("has_focus_styles"))


# ---------------------------------------------------------------------------
# Viewport-level checks (DOM mode geometry)
# ---------------------------------------------------------------------------


def run_viewport_checks(nodes: list[StyledNode], meta: dict, findings: Findings, viewport: int) -> None:
    """Geometry checks that only real browser rendering can establish."""

    visible = [n for n in nodes if not n.hidden]
    scroll_w = meta.get("scroll_width") or 0
    inner_w = meta.get("inner_width") or viewport
    if scroll_w > inner_w + 1:
        offenders = []
        for n in visible:
            r = n.rect
            if not r:
                continue
            right = r.get("x", 0) + r.get("w", 0)
            if r.get("w", 0) > 0 and (right > inner_w + 1 or r.get("x", 0) < -1):
                offenders.append({"selector": n.selector, "right": round(right, 1), "width": round(r.get("w", 0), 1)})
        offenders.sort(key=lambda o: -o["right"])
        top = offenders[:8]
        findings.add(
            "US-02",
            f"Horizontal overflow at {viewport}px: scrollWidth {scroll_w}px > viewport {inner_w}px",
            2.0,
            selector=top[0]["selector"] if top else "body",
            viewport=viewport,
            slop="S02",
            scroll_width=scroll_w,
            inner_width=inner_w,
            offenders=top,
        )
        findings.add(
            "PL-02",
            f"Layout overflows the {viewport}px viewport (scrollWidth {scroll_w}px)",
            2.0,
            selector=top[0]["selector"] if top else "body",
            viewport=viewport,
            slop="S02",
            offenders=top[:6],
        )
    # chip wrapping measured from real line boxes
    if viewport <= 500:
        wrap_pen = 0.0
        for n in visible:
            if not is_chip(n) or not n.own_text:
                continue
            lines = n.extra.get("lineCount") or 1
            if lines >= 2 and wrap_pen < 2.0:
                penalty = min(0.5, 2.0 - wrap_pen)
                findings.add(
                    "US-03",
                    f"Chip label wraps onto {lines} lines at {viewport}px ('{n.own_text[:16]}')",
                    penalty,
                    selector=n.selector,
                    viewport=viewport,
                    slop="S02",
                    lines=lines,
                )
                wrap_pen += penalty
    # overlap of clickable controls
    blocked = []
    for n in visible:
        if n.extra.get("hitBlocked"):
            blocked.append({"selector": n.selector, "text": (n.own_text or "")[:24]})
    if blocked:
        prev = findings.gate_data.setdefault("overlap", [])
        for b in blocked:
            item = dict(b)
            item["viewport"] = viewport
            prev.append(item)


# ---------------------------------------------------------------------------
# Static audit entry points
# ---------------------------------------------------------------------------


def extract_css(root: HtmlNode) -> str:
    chunks: list[str] = []

    def walk(node: HtmlNode) -> None:
        if node.tag == "style":
            chunks.append("".join(c for c in node.children if isinstance(c, str)))
        for ch in node.children:
            if isinstance(ch, HtmlNode) and ch.tag not in ("script",):
                walk(ch)

    walk(root)
    return "\n".join(chunks)


def audit_html_source(
    html: str,
    *,
    target: str = "<memory>",
    brief: dict | None = None,
    findings: Findings | None = None,
) -> Findings:
    """Audit raw HTML source with the zero-browser static analyzer."""

    findings = findings or Findings(mode="static")
    findings.mode = "static"
    root, doctype = parse_html(html)
    css_text = extract_css(root)
    rules, media_queries = parse_stylesheet(css_text)
    meta = build_meta(root, css_text, rules, media_queries, len(html.encode("utf-8")))
    meta["doctype"] = doctype
    nodes = build_static_nodes(root, rules)
    findings.static_nodes = nodes
    findings.static_meta = meta
    analyze_page(nodes, meta, "static", findings, viewport=None, brief=brief)
    findings.notes.append(
        "Static mode: HTML/CSS parsed without a browser; cascade is approximated from base rules and geometry checks are heuristic. Run without --static for real rendered measurements."
    )
    return findings


def audit_html_file(path: str | Path, *, brief: dict | None = None) -> Findings:
    p = Path(path)
    html = p.read_text(encoding="utf-8", errors="replace")
    return audit_html_source(html, target=str(p), brief=brief)


def audit_url_static(url: str, *, brief: dict | None = None, timeout: float = 20.0) -> Findings:
    req = urllib.request.Request(url, headers={"User-Agent": "gaji-critic/0.1 (+https://github.com/zciop/gaji-critic)"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - user-supplied audit target
        raw = resp.read()
        charset = resp.headers.get_content_charset() or "utf-8"
    html = raw.decode(charset, errors="replace")
    return audit_html_source(html, target=url, brief=brief)


def decode_data_uri(uri: str) -> bytes | None:
    if not uri or not uri.startswith("data:") or "," not in uri:
        return None
    head, _, data = uri.partition(",")
    try:
        if ";base64" in head:
            return base64.b64decode(data)
        return urllib.parse.unquote_to_bytes(data)
    except (ValueError, TypeError):
        return None
