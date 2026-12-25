"""Optional Playwright-based real-render DOM/CSS analyzer.

Renders the target in headless Chromium at each requested viewport, collects a
computed-style + geometry snapshot, runs the same page-level detectors used by
the static analyzer plus viewport-specific checks (horizontal overflow, chip
wrapping, overlapping controls, console errors, real font loading), and can
annotate the rendered page with red boxes for the visual HTML report.

Requires the optional dependency group: ``pip install "gaji-critic[playwright]"``
followed by ``python -m playwright install chromium``.
"""

from __future__ import annotations

import base64
import re
from pathlib import Path

from . import audit_html as core

DEFAULT_VIEWPORTS = (390, 768, 1280)

DOM_SNAPSHOT_JS = r"""
() => {
  const SKIP = ['script', 'style', 'meta', 'link', 'title', 'base', 'noscript', 'template'];
  const els = Array.from(document.querySelectorAll('*')).filter(el => !SKIP.includes(el.tagName.toLowerCase()));
  window.__gcEls = els;
  const indexOf = new Map();
  els.forEach((el, i) => indexOf.set(el, i));
  const STYLE_KEYS = [
    'color', 'backgroundColor', 'backgroundImage', 'fontSize', 'lineHeight', 'fontWeight', 'fontFamily',
    'wordBreak', 'whiteSpace', 'letterSpacing', 'textAlign', 'display', 'visibility', 'opacity',
    'borderTopWidth', 'borderRightWidth', 'borderBottomWidth', 'borderLeftWidth',
    'borderTopStyle', 'borderRightStyle', 'borderBottomStyle', 'borderLeftStyle',
    'borderTopColor', 'borderRightColor', 'borderBottomColor', 'borderLeftColor',
    'marginTop', 'marginRight', 'marginBottom', 'marginLeft',
    'alignItems', 'justifyContent', 'flexWrap', 'clipPath',
    'borderRadius', 'boxShadow', 'paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft',
    'maxWidth', 'minHeight', 'width', 'height', 'overflow', 'overflowX', 'textOverflow', 'objectFit', 'position'
  ];
  const kebab = (s) => s.replace(/[A-Z]/g, (m) => '-' + m.toLowerCase());
  const pick = (el, i) => {
    const cs = getComputedStyle(el);
    const rect = el.getBoundingClientRect();
    const cls = (typeof el.className === 'string' ? el.className : '').split(/\s+/).filter(Boolean);
    let selector = el.tagName.toLowerCase();
    if (el.id) selector += '#' + el.id;
    for (const c of cls) selector += '.' + c;
    let own = '';
    for (const node of el.childNodes) {
      if (node.nodeType === 3) own += ' ' + node.textContent;
    }
    own = own.replace(/\s+/g, ' ').trim();
    let lineCount = 1;
    if (own && own.length <= 120) {
      try {
        const range = document.createRange();
        range.selectNodeContents(el);
        const rects = Array.from(range.getClientRects()).filter(r => r.width > 0 && r.height > 0);
        const tops = new Set(rects.map(r => Math.round(r.top / 4)));
        lineCount = Math.max(1, tops.size);
      } catch (e) { lineCount = 1; }
    }
    const textLines = [];
    let textMaxRight = null;
    if (own) {
      try {
        const textRects = [];
        for (const node of el.childNodes) {
          if (node.nodeType !== 3 || !node.textContent || !node.textContent.trim()) continue;
          const range = document.createRange();
          range.selectNodeContents(node);
          for (const r of Array.from(range.getClientRects())) {
            if (r.width > 0 && r.height > 0) textRects.push(r);
          }
        }
        textRects.sort((a, b) => (a.top - b.top) || (a.left - b.left));
        const lines = [];
        for (const r of textRects) {
          const cy = r.top + r.height / 2;
          let line = null;
          for (const l of lines) {
            if (Math.abs(l.cy - cy) <= Math.max(2, r.height * 0.45)) { line = l; break; }
          }
          if (line) {
            line.left = Math.min(line.left, r.left);
            line.right = Math.max(line.right, r.right);
          } else {
            lines.push({ cy, left: r.left, right: r.right });
          }
        }
        lines.sort((a, b) => a.cy - b.cy);
        for (const l of lines) textLines.push(Math.round((l.right - l.left) * 10) / 10);
        if (lines.length) {
          textMaxRight = Math.round((Math.max(...lines.map(l => l.right)) - rect.left) * 10) / 10;
        }
      } catch (e) { /* ignore */ }
    }
    const attrs = {};
    for (const k of ['href', 'src', 'alt', 'type', 'role', 'aria-label', 'aria-hidden', 'for', 'lang', 'name', 'content', 'onclick', 'target', 'aria-expanded', 'aria-pressed', 'aria-selected', 'aria-checked', 'aria-controls', 'open', 'disabled']) {
      if (el.hasAttribute(k)) attrs[k] = el.getAttribute(k);
    }
    if (el.hasAttribute('style')) attrs.style = '';
    if (el.hasAttribute('hidden')) attrs.hidden = '';
    const extra = {
      lineCount,
      textLines,
      textMaxRight,
      scrollWidth: el.scrollWidth,
      clientWidth: el.clientWidth,
      scrollHeight: el.scrollHeight,
      clientHeight: el.clientHeight
    };
    const pseudo = {};
    for (const p of ['::before', '::after']) {
      try {
        const ps = getComputedStyle(el, p);
        const content = ps.content;
        if (!content || content === 'none' || content === 'normal') continue;
        pseudo[p.slice(2)] = {
          content,
          width: ps.width,
          height: ps.height,
          backgroundColor: ps.backgroundColor,
          borderRadius: ps.borderRadius,
          display: ps.display,
          position: ps.position
        };
      } catch (e) { /* ignore */ }
    }
    if (pseudo.before || pseudo.after) extra.pseudo = pseudo;
    const tag = el.tagName.toLowerCase();
    if (tag === 'img') {
      extra.naturalWidth = el.naturalWidth || 0;
      extra.naturalHeight = el.naturalHeight || 0;
      extra.complete = !!el.complete;
      extra.currentSrc = el.currentSrc || '';
    }
    const interactive = tag === 'button' || tag === 'a' || tag === 'input' || tag === 'select' || tag === 'textarea' || el.getAttribute('role') === 'button';
    if (interactive) {
      const cx = rect.left + rect.width / 2;
      const cy = rect.top + rect.height / 2;
      let blocked = false;
      if (rect.width > 0 && rect.height > 0 && cy >= 0 && cy <= window.innerHeight && cx >= 0 && cx <= window.innerWidth) {
        const hit = document.elementFromPoint(cx, cy);
        blocked = !(hit && (hit === el || el.contains(hit) || hit.contains(el)));
      }
      extra.hitBlocked = blocked;
    }
    const style = {};
    for (const k of STYLE_KEYS) style[kebab(k)] = cs[k];
    const hidden = cs.display === 'none' || cs.visibility === 'hidden' || (rect.width === 0 && rect.height === 0 && cs.display === 'none');
    return {
      tag, id: el.id || '', classes: cls, selector,
      parent: el.parentElement && indexOf.has(el.parentElement) ? indexOf.get(el.parentElement) : null,
      attrs, style,
      rect: { x: rect.left + window.scrollX, y: rect.top + window.scrollY, w: rect.width, h: rect.height },
      own_text: own, text: (el.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 600),
      extra, hidden
    };
  };
  const nodes = els.map(pick);
  let cssText = '';
  try {
    for (const sheet of Array.from(document.styleSheets)) {
      try {
        for (const rule of Array.from(sheet.cssRules)) cssText += rule.cssText + '\n';
      } catch (e) { /* cross-origin sheet */ }
    }
  } catch (e) { /* ignore */ }
  const htmlEl = document.documentElement;
  const body = document.body;
  return {
    nodes,
    inner_width: window.innerWidth,
    scroll_width: Math.max(htmlEl.scrollWidth, body ? body.scrollWidth : 0),
    scroll_height: Math.max(htmlEl.scrollHeight, body ? body.scrollHeight : 0),
    css_text: cssText,
    html_meta: {
      lang: htmlEl.getAttribute('lang') || '',
      viewport_meta: !!document.querySelector('meta[name="viewport"]'),
      doctype: !!document.doctype,
      title: document.title || '',
      html_length: htmlEl.outerHTML.length
    },
    fonts_status: (document.fonts && document.fonts.status) ? document.fonts.status : 'unavailable'
  };
}
"""


class DomAuditUnavailable(RuntimeError):
    """Raised when Playwright or its browser binaries are not available."""


def playwright_available() -> bool:
    try:
        import playwright.sync_api  # noqa: F401
    except Exception:
        return False
    return True


def _resolve_url(target: str) -> str:
    if target.startswith(("http://", "https://", "file://")):
        return target
    p = Path(target).expanduser()
    if not p.exists():
        raise FileNotFoundError(f"Target not found: {target}")
    return p.resolve().as_uri()


def _nodes_from_snapshot(snapshot: dict) -> list[core.StyledNode]:
    out: list[core.StyledNode] = []
    hidden_flags: dict[int, bool] = {}
    depth_map: dict[int, int] = {}
    for snap in snapshot["nodes"]:
        idx = len(out)
        parent = snap.get("parent")
        hidden = bool(snap.get("hidden")) or (parent is not None and hidden_flags.get(parent, False))
        hidden_flags[idx] = hidden
        depth = (depth_map.get(parent, -1) + 1) if parent is not None else 0
        depth_map[idx] = depth
        attrs = dict(snap.get("attrs") or {})
        if snap.get("id") and "id" not in attrs:
            attrs["id"] = snap["id"]
        out.append(
            core.StyledNode(
                index=idx,
                parent=parent,
                tag=snap["tag"],
                attrs=attrs,
                classes=list(snap.get("classes") or []),
                selector=snap.get("selector") or snap["tag"],
                style=dict(snap.get("style") or {}),
                own_text=snap.get("own_text") or "",
                text=snap.get("text") or "",
                depth=depth,
                hidden=hidden,
                rect=snap.get("rect"),
                extra=dict(snap.get("extra") or {}),
            )
        )
    return out


def _meta_from_snapshot(snapshot: dict, nodes: list[core.StyledNode]) -> dict:
    css_text = snapshot.get("css_text") or ""
    rules, media_queries = core.parse_stylesheet(css_text)
    html_meta = snapshot.get("html_meta") or {}
    used_classes: set[str] = set()
    inline_style_count = 0
    legacy = 0
    br_count = 0
    clickable_non_semantic = 0
    for n in nodes:
        used_classes.update(n.classes)
        if "style" in n.attrs:
            inline_style_count += 1
        if n.tag in ("font", "center", "marquee"):
            legacy += 1
        if n.tag == "br":
            br_count += 1
        if n.tag in ("div", "span") and ("onclick" in n.attrs or n.attrs.get("role") == "button"):
            clickable_non_semantic += 1
    return {
        "lang": html_meta.get("lang", ""),
        "viewport_meta": bool(html_meta.get("viewport_meta")),
        "css_rules": rules,
        "media_queries": media_queries,
        "css_text": css_text,
        "used_classes": used_classes,
        "inline_style_count": inline_style_count,
        "legacy_tags": legacy,
        "br_count": br_count,
        "clickable_non_semantic": clickable_non_semantic,
        "has_focus_styles": bool(re.search(r":focus(-visible|-within)?\b", css_text)),
        "size_bytes": int(html_meta.get("html_length") or 0),
        "doctype": bool(html_meta.get("doctype")),
        "scroll_width": snapshot.get("scroll_width") or 0,
        "inner_width": snapshot.get("inner_width") or 0,
        "title": html_meta.get("title", ""),
    }


def audit_dom(
    target: str,
    *,
    viewports: tuple[int, ...] | list[int] = DEFAULT_VIEWPORTS,
    brief: dict | None = None,
    screenshots: bool = True,
    highlight: bool = True,
    timeout_ms: int = 30000,
    collect_nodes: bool = False,
) -> core.Findings:
    """Render ``target`` (URL or local file) in Chromium and audit the real DOM.

    When ``collect_nodes`` is true, the per-viewport ``StyledNode`` snapshots are
    kept on ``findings.collected_nodes[viewport]`` so ``compare_ui`` can check
    locked selectors against computed styles and geometry. They are never serialized.
    (Snapshots are in fact always kept in memory now, because the preset layer reads
    them; the flag is kept for API compatibility.)
    """

    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:  # pragma: no cover - depends on optional extra
        raise DomAuditUnavailable(
            'Playwright is not installed. Install with: pip install "gaji-critic[playwright]" '
            "&& python -m playwright install chromium"
        ) from exc

    url = _resolve_url(target)
    viewports = sorted({int(v) for v in viewports if int(v) > 0})
    if not viewports:
        viewports = list(DEFAULT_VIEWPORTS)

    findings = core.Findings(mode="dom")
    findings.stats["viewports"] = viewports
    findings.gate_data["overlap"] = []
    console_errors: list[str] = []
    rendered: list[int] = []
    fonts_status = None

    try:
        pw_ctx = sync_playwright().start()
    except Exception as exc:
        raise DomAuditUnavailable(f"Could not start Playwright: {exc}") from exc

    browser = None
    try:
        try:
            browser = pw_ctx.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
        except Exception as exc:
            raise DomAuditUnavailable(
                f"Could not launch Chromium ({exc}). Run: python -m playwright install --with-deps chromium"
            ) from exc

        first_snapshot = None
        for vp in viewports:
            context = browser.new_context(viewport={"width": vp, "height": 900}, device_scale_factor=1)
            page = context.new_page()
            page.on("pageerror", lambda err, bag=console_errors: bag.append(f"pageerror: {err}"))
            page.on(
                "console",
                lambda msg, bag=console_errors: bag.append(f"console.{msg.type}: {msg.text}")
                if msg.type == "error"
                else None,
            )
            try:
                page.goto(url, wait_until="load", timeout=timeout_ms)
            except Exception as exc:  # timeout on slow external assets: continue with what loaded
                findings.notes.append(f"navigation at {vp}px: {exc}")
            try:
                page.evaluate("() => (document.fonts && document.fonts.ready) ? document.fonts.ready.then(() => true) : true")
            except Exception:
                pass
            page.wait_for_timeout(200)
            snapshot = page.evaluate(DOM_SNAPSHOT_JS)
            nodes = _nodes_from_snapshot(snapshot)
            meta = _meta_from_snapshot(snapshot, nodes)
            fonts_status = snapshot.get("fonts_status")
            rendered.append(vp)
            # Keep the per-viewport StyledNode snapshots in memory: the preset layer
            # (P-01..P-06) evaluates the rendered DOM at every viewport, and compare_ui
            # needs them for locked selectors. They are never serialized.
            findings.collected_nodes[vp] = nodes

            if first_snapshot is None:
                first_snapshot = (snapshot, nodes, meta)
                core.analyze_page(nodes, meta, "dom", findings, viewport=vp, brief=brief)
                core.run_viewport_checks(nodes, meta, findings, vp)
            else:
                core.run_viewport_checks(nodes, meta, findings, vp)

            if screenshots:
                _capture(page, nodes, findings, vp, url, highlight=highlight, page_vp=viewports[0])
            context.close()
    finally:
        if browser is not None:
            try:
                browser.close()
            except Exception:
                pass
        try:
            pw_ctx.stop()
        except Exception:
            pass

    if not rendered:
        raise DomAuditUnavailable("No viewport could be rendered.")

    findings.gate_data["console_errors"] = sorted(set(console_errors))
    findings.gate_data["viewports_rendered"] = rendered
    findings.gate_data["fonts_status"] = fonts_status
    findings.notes.append(
        f"DOM mode: rendered in Chromium at {', '.join(str(v) + 'px' for v in rendered)}; "
        "page-level detectors ran on the smallest viewport snapshot and geometry checks on every viewport."
    )
    if fonts_status:
        findings.notes.append(f"document.fonts.status = {fonts_status}")
    return findings


def _capture(
    page, nodes: list[core.StyledNode], findings: core.Findings, vp: int, url: str, *, highlight: bool, page_vp: int
) -> None:
    """Capture clean PNG + annotated JPEG screenshot for the report."""

    out_png = None
    out_jpg = None
    try:
        out_png = page.screenshot(full_page=True, type="png")
    except Exception:
        out_png = None

    marked = 0
    if highlight:
        try:
            sel_to_idx: dict[str, list[int]] = {}
            for n in nodes:
                sel_to_idx.setdefault(n.selector, []).append(n.index)
            wanted: set[int] = set()
            for ev in findings.evidence:
                if not ev.selector:
                    continue
                if ev.viewport in (None, vp, page_vp):
                    if ev.selector in sel_to_idx:
                        wanted.update(sel_to_idx[ev.selector][:4])
            if wanted:
                page.evaluate(
                    """(idxs) => {
                        const els = window.__gcEls || [];
                        window.__gcMarked = [];
                        for (const i of idxs) {
                            const el = els[i];
                            if (!el) continue;
                            el.setAttribute('data-gc-marked', '1');
                            window.__gcMarked.push(el);
                        }
                        const st = document.createElement('style');
                        st.id = '__gc_style';
                        st.textContent = '[data-gc-marked]{outline:3px solid #d6452b !important;outline-offset:2px !important;box-shadow:0 0 0 5px rgba(214,69,43,.18) !important;}';
                        document.head.appendChild(st);
                    }""",
                    sorted(wanted),
                )
                marked = len(wanted)
        except Exception as exc:
            findings.notes.append(f"highlight injection failed at {vp}px: {exc}")

    try:
        out_jpg = page.screenshot(full_page=True, type="jpeg", quality=72)
    except Exception:
        out_jpg = None

    if highlight and marked:
        try:
            page.evaluate(
                """() => {
                    const st = document.getElementById('__gc_style');
                    if (st) st.remove();
                    for (const el of (window.__gcMarked || [])) el.removeAttribute('data-gc-marked');
                    window.__gcMarked = [];
                }"""
            )
        except Exception:
            pass

    shot = {
        "viewport": vp,
        "label": f"{vp}px",
        "marked_elements": marked,
    }
    if out_jpg:
        shot["data_uri"] = "data:image/jpeg;base64," + base64.b64encode(out_jpg).decode("ascii")
        shot["bytes"] = len(out_jpg)
    if out_png:
        shot["png_bytes"] = len(out_png)
        shot["png_b64"] = base64.b64encode(out_png).decode("ascii")
        shot["size"] = _image_size(out_png)
    findings.screenshots.append(shot)
    findings.stats.setdefault("screenshots", []).append(
        {"viewport": vp, "marked_elements": marked, "bytes": len(out_jpg or b"")}
    )


def _image_size(png: bytes) -> tuple[int, int] | None:
    if len(png) < 24 or png[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    w = int.from_bytes(png[16:20], "big")
    h = int.from_bytes(png[20:24], "big")
    return (w, h)


def strip_png_payload(findings: core.Findings) -> None:
    """Remove raw PNG payloads before JSON serialization (keeps JPEG data URI)."""

    for shot in findings.screenshots:
        shot.pop("png_b64", None)


def save_screenshots(findings: core.Findings, directory: str | Path) -> list[str]:
    """Write clean PNG screenshots from ``findings.screenshots`` to ``directory``."""

    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    saved: list[str] = []
    for shot in findings.screenshots:
        b64 = shot.get("png_b64")
        if not b64:
            continue
        path = directory / f"viewport-{shot['viewport']}px.png"
        path.write_bytes(base64.b64decode(b64))
        shot["png_path"] = str(path)
        saved.append(str(path))
    return saved

