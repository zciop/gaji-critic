"""Korean/English typography checks for gaji-critic.

Detectors for rubric rules TY-01..TY-04 and the static chip-wrap heuristic
used by US-03. They operate on :class:`gaji_critic.audit_html.StyledNode`
objects, so the same code path serves static HTML analysis and rendered DOM
snapshots.
"""

from __future__ import annotations

from . import audit_html as core

KOREAN_RE = core.KOREAN_RE
BLOCK_TEXT_TAGS = core.BLOCK_TEXT_TAGS

# Latin-first system fonts that break Korean typesetting when they lead the stack.
BAD_LATIN_FONTS = ("arial", "helvetica", "tahoma", "verdana", "segoe ui", "trebuchet ms")
KOREAN_CAPABLE_FONTS = (
    "pretendard",
    "noto sans kr",
    "noto sans korean",
    "apple sd gothic neo",
    "malgun gothic",
    "nanum gothic",
    "nanumgothic",
    "nanum square",
    "nanumsquare",
    "gothic a1",
    "ibm plex sans kr",
    "spoqa han sans",
    "spoqa han sans neo",
    "noto serif kr",
    "nanum myeongjo",
    "gmarket sans",
    "sandoll",
)


def _parse_families(value: str) -> list[str]:
    return [tok.strip().strip("'\"").strip().lower() for tok in value.split(",") if tok.strip()]


def check_typography(visible, meta, findings, mode: str, viewport: int | None) -> None:
    text_nodes = [n for n in visible if n.own_text]
    korean_nodes = [n for n in text_nodes if KOREAN_RE.search(n.own_text)]

    _check_keep_all(korean_nodes, findings, mode, viewport)
    _check_font_sizes(text_nodes, findings, mode, viewport)
    _check_line_height(text_nodes, findings, mode, viewport)
    _check_font_stacks(korean_nodes, meta, visible, findings, mode, viewport)
    if mode == "static":
        _check_chip_wrap_static(visible, findings, viewport)

    findings.stats["korean_text_nodes"] = len(korean_nodes)


def _check_keep_all(korean_nodes, findings, mode, viewport) -> None:
    if not korean_nodes:
        return
    violations = []
    for n in korean_nodes:
        wb = (n.style.get("word-break") or "normal").strip().lower()
        if wb != "keep-all":
            violations.append(n)
    if not violations:
        return
    longest = max(len(KOREAN_RE.findall(n.own_text)) for n in violations)
    penalty = 3.0 if longest >= 12 else 2.0
    findings.add(
        "TY-01",
        f"Korean text without word-break: keep-all ({len(violations)} element(s); words break mid-eojeol)",
        penalty,
        selector=violations[0].selector,
        viewport=viewport,
        slop="S01",
        count=len(violations),
        samples=[v.selector for v in violations[:5]],
    )


def _check_font_sizes(text_nodes, findings, mode, viewport) -> None:
    tiny = 0.0
    thin = 0.0
    long_small = 0.0
    tiny_samples = []
    thin_samples = []
    for n in text_nodes:
        fs = n.font_size()
        weight = n.font_weight()
        text = n.own_text
        if fs < 12.0:
            if tiny < 3.0:
                penalty = min(0.5, 3.0 - tiny)
                findings.add(
                    "TY-02",
                    f"{fs:.0f}px text is below the 12px floor ('{text[:24]}')",
                    penalty,
                    selector=n.selector,
                    viewport=viewport,
                    slop="S04",
                    font_size=round(fs, 2),
                    text=text[:40],
                )
                tiny += penalty
                tiny_samples.append(n.selector)
        elif fs < 13.5 and weight <= 300:
            if thin < 3.0:
                penalty = min(0.5, 3.0 - thin)
                findings.add(
                    "TY-02",
                    f"Ultra-thin {weight} weight at {fs:.1f}px ('{text[:24]}')",
                    penalty,
                    selector=n.selector,
                    viewport=viewport,
                    slop="S04",
                    font_size=round(fs, 2),
                    font_weight=weight,
                )
                thin += penalty
                thin_samples.append(n.selector)
        elif fs < 14.0 and len(text) >= 40 and n.tag in BLOCK_TEXT_TAGS:
            if long_small < 3.0:
                penalty = min(0.25, 3.0 - long_small)
                findings.add(
                    "TY-02",
                    f"Paragraph text at {fs:.1f}px (below 14px body minimum)",
                    penalty,
                    selector=n.selector,
                    viewport=viewport,
                    font_size=round(fs, 2),
                )
                long_small += penalty
    findings.stats["tiny_text_elements"] = len(tiny_samples)


def _check_line_height(text_nodes, findings, mode, viewport) -> None:
    total = 0.0
    for n in text_nodes:
        if n.tag not in BLOCK_TEXT_TAGS or len(n.own_text) < 40:
            continue
        ratio = n.line_height_ratio()
        if ratio is None:
            continue
        if ratio < 1.4 - 1e-6 or ratio > 1.7 + 1e-6:
            if total >= 2.0:
                break
            penalty = min(0.5, 2.0 - total)
            findings.add(
                "TY-03",
                f"Line-height {ratio:.2f} is outside the readable 1.4–1.7 band",
                penalty,
                selector=n.selector,
                viewport=viewport,
                line_height_ratio=round(ratio, 3),
            )
            total += penalty


def _check_font_stacks(korean_nodes, meta, visible, findings, mode, viewport) -> None:
    if not korean_nodes:
        return
    stacks: list[tuple[str, str]] = []
    for rule in meta.get("css_rules", []):
        for prop, val, _imp in rule.declarations:
            if prop == "font-family":
                stacks.append((rule.selector.strip()[:100], val))
    for n in visible:
        if n.own_text:
            fam = n.style.get("font-family") or ""
            if fam:
                stacks.append((n.selector, fam))
    reported = 0.0
    for selector, stack in stacks:
        fams = _parse_families(stack)
        if not fams:
            continue
        bad_idx = None
        for i, f in enumerate(fams):
            if any(b in f for b in BAD_LATIN_FONTS):
                bad_idx = i
                break
        kr_idx = None
        for i, f in enumerate(fams):
            if any(k in f for k in KOREAN_CAPABLE_FONTS):
                kr_idx = i
                break
        violation = False
        if bad_idx is not None:
            if kr_idx is None:
                # Latin-only stack on a Korean page
                violation = True
            elif bad_idx < kr_idx:
                violation = True
            elif "arial" in fams[bad_idx] and "malgun gothic" in " ".join(fams):
                violation = True
        if violation and reported < 1.0:
            findings.add(
                "TY-04",
                f"Latin-first system font stack on Korean text: {', '.join(fams[:4])}",
                1.0,
                selector=selector,
                viewport=viewport,
                slop="S05",
                stack=fams[:6],
            )
            reported += 1.0


def _check_chip_wrap_static(visible, findings, viewport) -> None:
    """Predict chips whose fixed width is narrower than their label."""

    total = 0.0
    for n in visible:
        if not n.own_text or not core.is_chip(n):
            continue
        if total >= 2.0:
            break
        fs = n.font_size()
        ws = (n.style.get("white-space") or "normal").lower()
        if ws == "nowrap":
            overflow = (n.style.get("overflow") or "visible").lower()
            ellipsis = (n.style.get("text-overflow") or "clip").lower()
            if overflow in ("hidden", "clip") and ellipsis != "ellipsis":
                penalty = min(0.25, 2.0 - total)
                findings.add(
                    "US-03",
                    f"Chip clips its label without ellipsis ('{n.own_text[:16]}')",
                    penalty,
                    selector=n.selector,
                    viewport=viewport,
                    slop="S02",
                )
                total += penalty
            continue
        avail = None
        for prop in ("width", "max-width"):
            px = core.pixel_length(n.style.get(prop), fs)
            if px is not None and px > 0:
                avail = px if avail is None else min(avail, px)
        if avail is None:
            continue
        pad = (n.style_px("padding-left", 0.0) or 0.0) + (n.style_px("padding-right", 0.0) or 0.0)
        border = 0.0
        for side in ("left", "right"):
            w = n.style_px(f"border-{side}-width", 0.0) or 0.0
            st = n.style.get(f"border-{side}-style", "none")
            if w > 0 and st not in ("none", "hidden"):
                border += w
        content_width = max(0.0, avail - pad - border)
        est = core.estimate_text_width(n.own_text, fs)
        if len(n.own_text) >= 4 and est > content_width * 1.02:
            penalty = min(0.5, 2.0 - total)
            findings.add(
                "US-03",
                f"Chip is {avail:.0f}px wide but its label '{n.own_text[:16]}' needs ~{est:.0f}px — wraps to two lines",
                penalty,
                selector=n.selector,
                viewport=viewport,
                slop="S02",
                available_px=round(content_width, 1),
                estimated_text_px=round(est, 1),
            )
            total += penalty
