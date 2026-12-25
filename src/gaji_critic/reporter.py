"""Report renderers for gaji-critic: Markdown, JSON and a standalone HTML report."""

from __future__ import annotations

import html
import json

STATUS_LABEL = {
    "pass": "PASS",
    "fail": "FAIL",
    "unverified": "UNVERIFIED",
    "partial": "PARTIAL",
    "measured": "MEASURED",
    "unmeasured": "UNMEASURED",
}


def render_json(report: dict, *, indent: int = 2) -> str:
    """Serialize the report. Embedded screenshot data URIs are dropped from JSON
    (the HTML report keeps them); screenshot metadata and file paths stay."""

    lean = dict(report)
    lean["screenshots"] = [
        {k: v for k, v in shot.items() if k != "data_uri"} for shot in report.get("screenshots", [])
    ]
    return json.dumps(lean, ensure_ascii=False, indent=indent)


def _fmt(v: float | int | None) -> str:
    if v is None:
        return "—"
    if isinstance(v, float) and not v.is_integer():
        return f"{v:g}"
    return str(int(v)) if isinstance(v, (int, float)) else str(v)


def _gate_short(report: dict) -> str:
    return " · ".join(f"{g['id']} {STATUS_LABEL.get(g['status'], g['status'])}" for g in report["gates"])


def _preset_short(preset: dict) -> str:
    mode = "strict" if preset.get("strict") else "advisory"
    return f"{preset['id']} v{preset['version']} — {preset.get('summary', '')} ({mode})"


def _preset_markdown(preset: dict) -> list[str]:
    lines: list[str] = []
    lines.append(f"## Preset — {_preset_short(preset)}")
    lines.append("")
    lines.append(
        "- The preset is an opt-in overlay: it never changes the 100-point rubric score "
        "(59 measured / 41 unmeasured)."
    )
    if preset.get("advisory"):
        lines.append(
            "- **Advisory run** — preset failures do not affect the exit code. "
            "Add `--preset-strict` to fail the run on any preset failure."
        )
    else:
        lines.append("- **Strict run (`--preset-strict`)** — any failing preset check exits 1.")
    lines.append("")
    lines.append("| Check | Status | Mode | Hits | Rule |")
    lines.append("| --- | --- | --- | ---: | --- |")
    for c in preset["checks"]:
        lines.append(
            f"| {c['id']} · `{c['key']}` | **{STATUS_LABEL.get(c['status'], c['status'])}** | "
            f"{c.get('mode', '')} | {c.get('hit_count', 0)} | {c.get('title_en', '')} |"
        )
    lines.append("")
    for c in preset["checks"]:
        if c["status"] == "fail":
            lines.append(f"### {c['id']} · {c['key']} — FAIL (×{c['hit_count']})")
            lines.append("")
            for h in c["hits"][:8]:
                sel = f" `{h['selector']}`" if h.get("selector") else ""
                vp = f" @{h['viewport']}px" if h.get("viewport") else ""
                lines.append(f"- [{c.get('severity', '')}] {h['message']}{sel}{vp}")
            if c.get("fix_hint"):
                lines.append(f"- **Fix:** {c['fix_hint']}")
            lines.append("")
        elif c["status"] == "unverified":
            lines.append(f"### {c['id']} · {c['key']} — UNVERIFIED")
            lines.append("")
            lines.append(f"- {c.get('message', 'DOM-only check')}")
            lines.append("")
    return lines


def render_markdown(report: dict) -> str:
    lines: list[str] = []
    sc = report["score"]
    lines.append(f"# gaji-critic audit — {report['target']}")
    lines.append("")
    lines.append(
        f"`{report['mode']}` mode · rubric `{report['rubric']['id']}` · {report['generated_at']} · "
        f"viewports: {', '.join(str(v) + 'px' for v in report['viewports']) or 'static'}"
    )
    lines.append("")
    lines.append("## Result")
    lines.append("")
    verdict = "PASS" if report["passed"] else "FAIL"
    lines.append(f"- **Verdict: {verdict}** (exit code `{report['exit_code']}`)")
    lines.append(
        f"- **Deterministic score: {_fmt(sc['deterministic_earned'])} / {_fmt(sc['deterministic_max'])}** "
        f"({sc['deterministic_percent']}% · grade {sc['deterministic_grade']})"
    )
    lines.append(
        f"- **Unmeasured: {_fmt(sc['unmeasured_points'])} of {sc['rubric_total']} rubric points** — "
        "manual / VLM criteria, not scored by the tool"
    )
    lines.append(f"- **Gates:** {_gate_short(report)}")
    lines.append(f"- **AI Slop signals detected:** {report['slop']['detected_count']} / {report['slop']['total_signals']}"
                 + (f" ({', '.join(report['slop']['detected_ids'])})" if report["slop"]["detected_ids"] else ""))
    lines.append("")
    lines.append("## Mandatory gates")
    lines.append("")
    lines.append("| Gate | Name | Status |")
    lines.append("| --- | --- | --- |")
    for g in report["gates"]:
        lines.append(f"| {g['id']} | {g['name_en']} ({g['name_ko']}) | **{STATUS_LABEL.get(g['status'], g['status'])}** |")
    lines.append("")
    for g in report["gates"]:
        lines.append(f"### {g['id']} · {g['name_en']} — {STATUS_LABEL.get(g['status'], g['status'])}")
        for c in g["checks"]:
            lines.append(f"- `{c['id']}` [{c['status']}] {c['message']}")
            for item in c.get("items", [])[:6]:
                lines.append(f"  - `{json.dumps(item, ensure_ascii=False)}`")
        lines.append("")
    if report.get("preset"):
        lines.extend(_preset_markdown(report["preset"]))
    lines.append("## Categories")
    lines.append("")
    lines.append("| Category | Auto earned | Auto max | Manual (unmeasured) | Total |")
    lines.append("| --- | ---: | ---: | ---: | ---: |")
    for c in report["categories"]:
        lines.append(
            f"| {c['id']} · {c['name_en']} | {_fmt(c['auto_points_earned'])} | {_fmt(c['auto_points_max'])} | "
            f"{_fmt(c['manual_points'])} | {_fmt(c['points_max'])} |"
        )
    lines.append("")
    lines.append("## AI Slop signals")
    lines.append("")
    for s in report["slop"]["signals"]:
        mark = "DETECTED" if s["detected"] else "clear"
        lines.append(f"- **{s['id']}** [{s['severity']}] {s['name_en']} — {mark}" + (f" ×{s['count']}" if s["detected"] else ""))
        for h in s["hits"][:3]:
            sel = f" `{h['selector']}`" if h.get("selector") else ""
            vp = f" @{h['viewport']}px" if h.get("viewport") else ""
            lines.append(f"  - {h['message']}{sel}{vp}")
    lines.append("")
    lines.append("## Fix plan (ordered by points lost)")
    lines.append("")
    if not report["fix_plan"]:
        lines.append("No deterministic deductions.")
    for i, f in enumerate(report["fix_plan"], 1):
        lines.append(
            f"{i}. **{f['rule_id']} · {f['title_en']}** (−{_fmt(f['points_lost'])} pts)"
            + (f" — `{f['first_selector']}`" if f.get("first_selector") else "")
        )
        lines.append(f"   - {f['fix_en']}")
        lines.append(f"   - {f['fix_ko']}")
    lines.append("")
    lines.append("## Notes")
    for n in report.get("notes", []):
        lines.append(f"- {n}")
    lines.append("")
    lines.append(
        f"_Generated by {report['tool']['name']} {report['tool']['version']} · "
        f"{sc['honesty_note']}_"
    )
    lines.append("")
    return "\n".join(lines)


def _esc(v: object) -> str:
    return html.escape(str(v), quote=True)


def _status_class(status: str) -> str:
    return {"pass": "st-pass", "fail": "st-fail", "unverified": "st-unv", "none": "st-pass"}.get(status, "st-unv")


def _render_html_body(report: dict) -> str:
    sc = report["score"]
    verdict_word = "PASS" if report["passed"] else "FAIL"
    verdict_cls = "ok" if report["passed"] else "bad"
    ev_by_rule: dict[str, list] = {}
    for ev in report.get("evidence", []):
        ev_by_rule.setdefault(ev["rule_id"], []).append(ev)

    gates_html = []
    for g in report["gates"]:
        checks = []
        for c in g["checks"]:
            items = "".join(
                f"<li><code>{_esc(json.dumps(i, ensure_ascii=False))}</code></li>" for i in c.get("items", [])[:8]
            )
            more = f"<ul class='items'>{items}</ul>" if items else ""
            checks.append(
                f"<li class='check'><span class='chk-id'>{_esc(c['id'])}</span>"
                f"<span class='badge {_status_class(c['status'])}'>{_esc(STATUS_LABEL.get(c['status'], c['status']))}</span>"
                f"<span class='chk-msg'>{_esc(c['message'])}</span>{more}</li>"
            )
        gates_html.append(
            f"<article class='gate {_status_class(g['status'])}'>"
            f"<header><span class='gate-id'>{_esc(g['id'])}</span>"
            f"<h3>{_esc(g['name_en'])} <small>{_esc(g['name_ko'])}</small></h3>"
            f"<span class='badge {_status_class(g['status'])}'>{_esc(STATUS_LABEL.get(g['status'], g['status']))}</span></header>"
            f"<p class='gate-desc'>{_esc(g['description_en'])}</p>"
            f"<ul class='checks'>{''.join(checks)}</ul></article>"
        )

    slop_html = []
    for s in report["slop"]["signals"]:
        det = s["detected"]
        hits = "".join(
            f"<li><span>{_esc(h['message'])}</span>"
            + (f"<code>{_esc(h['selector'])}</code>" if h.get("selector") else "")
            + (f"<em>@{_esc(h['viewport'])}px</em>" if h.get("viewport") else "")
            + "</li>"
            for h in s["hits"][:4]
        )
        hits_block = f"<ul class='hits'>{hits}</ul>" if hits else ""
        cls = "slop-card hit" if det else "slop-card"
        slop_html.append(
            f"<article class='{cls}'><header><span class='slop-id'>{_esc(s['id'])}</span>"
            f"<span class='sev sev-{_esc(s['severity'])}'>{_esc(s['severity'])}</span>"
            f"<span class='slop-state'>{'DETECTED ×' + str(s['count']) if det else 'clear'}</span></header>"
            f"<h3>{_esc(s['name_en'])}</h3><p class='ko'>{_esc(s['name_ko'])}</p>{hits_block}</article>"
        )

    cats_rows = []
    for c in report["categories"]:
        pct = (c["auto_points_earned"] / c["auto_points_max"] * 100) if c["auto_points_max"] else 0
        cats_rows.append(
            f"<tr><th scope='row'><span class='cat-id'>{_esc(c['id'])}</span> {_esc(c['name_en'])}"
            f"<small>{_esc(c['name_ko'])}</small></th>"
            f"<td class='num'>{_fmt(c['auto_points_earned'])} / {_fmt(c['auto_points_max'])}</td>"
            f"<td class='bar-cell'><span class='bar'><i style='width:{pct:.1f}%'></i></span></td>"
            f"<td class='num unmeasured'>{_fmt(c['manual_points'])}</td>"
            f"<td class='num'>{_fmt(c['points_max'])}</td></tr>"
        )

    rules_rows = []
    for r in report["rules"]:
        ev_items = ""
        if r["evidence"]:
            ev_items = "<details><summary>Evidence</summary><ul>" + "".join(
                f"<li><code>{_esc(e.get('selector') or '—')}</code> {_esc(e['message'])}"
                + (f" <em>@{_esc(e['viewport'])}px</em>" if e.get("viewport") else "")
                + f" <b>−{_fmt(e['penalty'])}</b></li>"
                for e in r["evidence"][:16]
            ) + "</ul></details>"
        if r["mode"] == "manual":
            pts = f"<span class='unmeasured'>{_fmt(r['points_max'])} unmeasured</span>"
            st = "<span class='badge st-unv'>UNMEASURED</span>"
        else:
            pts = f"{_fmt(r['points_earned'])} / {_fmt(r['points_max'])}"
            st = f"<span class='badge {_status_class(r['status'] if r['status'] != 'partial' else 'fail')}'>{_esc(r['status'].upper())}</span>"
        rules_rows.append(
            f"<tr><td><code>{_esc(r['id'])}</code></td><td>{_esc(r['title_en'])}<small>{_esc(r['title_ko'])}</small></td>"
            f"<td class='num'>{pts}</td><td>{st}</td><td>{ev_items}</td></tr>"
        )

    shots_html = []
    for shot in report.get("screenshots", []):
        uri = shot.get("data_uri")
        if not uri:
            continue
        marked = shot.get("marked_elements", 0)
        shots_html.append(
            f"<figure class='shot'><img alt='{_esc(shot['label'])} rendered page' src='{uri}'>"
            f"<figcaption><b>{_esc(shot['label'])}</b> — {_esc(marked)} element(s) marked with red boxes</figcaption></figure>"
        )
    preset = report.get("preset")
    off = 1 if preset else 0
    preset_section = ""
    if preset:
        preset_cards = []
        for c in preset["checks"]:
            hits_html = ""
            if c["hits"]:
                hits_html = "<ul class='hits'>" + "".join(
                    f"<li><span>{_esc(h['message'])}</span>"
                    + (f"<code>{_esc(h['selector'])}</code>" if h.get("selector") else "")
                    + (f"<em>@{_esc(h['viewport'])}px</em>" if h.get("viewport") else "")
                    + "</li>"
                    for h in c["hits"][:5]
                ) + "</ul>"
            status_word = STATUS_LABEL.get(c["status"], c["status"])
            cls = "slop-card hit" if c["status"] == "fail" else "slop-card"
            fix_html = (
                f"<p class='ko'>fix: {_esc(c.get('fix_hint', ''))}</p>"
                if c["status"] == "fail" and c.get("fix_hint")
                else ""
            )
            msg_html = f"<p class='ko'>{_esc(c['message'])}</p>" if c.get("message") else ""
            preset_cards.append(
                f"<article class='{cls}'><header><span class='slop-id'>{_esc(c['id'])}</span>"
                f"<span class='sev sev-{_esc(c.get('severity', ''))}'>{_esc(c.get('severity', ''))}</span>"
                f"<span class='slop-state'>{_esc(status_word)}"
                + (f" ×{c['hit_count']}" if c.get("hit_count") else "")
                + f"</span></header><h3>{_esc(c.get('key', ''))}</h3>"
                f"<p class='ko'>{_esc(c.get('title_en', ''))}</p>{msg_html}{hits_html}{fix_html}</article>"
            )
        mode_word = "strict" if preset.get("strict") else "advisory"
        preset_section = (
            "<section id='preset'><div class='sec-head'><span class='sec-num'>02</span>"
            f"<h2>Preset — {_esc(preset['id'])} v{_esc(preset['version'])}</h2>"
            f"<span class='sec-sub'>{_esc(preset.get('summary', ''))} · {mode_word} · "
            "does not change the 100-point rubric score</span></div>"
            f"<div class='slop-grid'>{''.join(preset_cards)}</div></section>\n\n"
        )

    shots_section = (
        f"<section id='shots'><div class='sec-head'><span class='sec-num'>{4 + off:02d}</span><h2>Rendered captures</h2></div>"
        + "".join(shots_html)
        + "</section>"
        if shots_html
        else ""
    )

    fixes_html = []
    for i, f in enumerate(report["fix_plan"], 1):
        sel = f"<code>{_esc(f['first_selector'])}</code>" if f.get("first_selector") else ""
        fixes_html.append(
            f"<li><div class='fix-head'><span class='fix-idx'>{i:02d}</span>"
            f"<b>{_esc(f['rule_id'])} · {_esc(f['title_en'])}</b>"
            f"<span class='loss'>−{_fmt(f['points_lost'])} pts</span></div>"
            f"<p class='fix-en'>{_esc(f['fix_en'])}</p><p class='ko'>{_esc(f['fix_ko'])}</p>{sel}</li>"
        )
    fixes_section = (
        f"<section id='fixes'><div class='sec-head'><span class='sec-num'>{5 + off:02d}</span><h2>Fix plan</h2>"
        "<span class='sec-sub'>ordered by deterministic points lost</span></div>"
        + (f"<ol class='fixes'>{''.join(fixes_html)}</ol>" if fixes_html else "<p class='empty'>No deterministic deductions. Manual/VLM review still applies.</p>")
        + "</section>"
    )

    notes_html = "".join(f"<li>{_esc(n)}</li>" for n in report.get("notes", []))
    mode_label = "Real browser render (Playwright DOM)" if report["mode"] == "dom" else "Static HTML/CSS parse (no browser)"
    vp_label = ", ".join(f"{v}px" for v in report["viewports"]) or "—"

    return f"""
<header class="masthead">
  <div class="mast-left"><span class="brand">gaji-critic</span><span class="brand-sub">design audit report</span></div>
  <div class="mast-right"><span class="mono">{_esc(report['generated_at'])}</span></div>
</header>

<main>
<section class="hero" id="result">
  <p class="eyebrow">Audited target</p>
  <h1 class="target">{_esc(report['target'])}</h1>
  <p class="meta-line"><span class="mono">{_esc(mode_label)}</span><span class="dot">·</span><span class="mono">rubric {_esc(report['rubric']['id'])}</span><span class="dot">·</span><span class="mono">viewports {_esc(vp_label)}</span></p>

  <div class="verdict-grid">
    <div class="score-box">
      <p class="eyebrow">Deterministic score</p>
      <p class="score-big"><span class="earned">{_fmt(sc['deterministic_earned'])}</span><span class="slash">/</span><span class="max">{_fmt(sc['deterministic_max'])}</span></p>
      <p class="score-sub"><b>{sc['deterministic_percent']}%</b> of measurable points · grade <b>{_esc(sc['deterministic_grade'])}</b></p>
      <div class="meter"><i style="width:{sc['deterministic_percent']:.1f}%"></i></div>
    </div>
    <div class="verdict-box {verdict_cls}">
      <p class="eyebrow">Mandatory gates</p>
      <p class="verdict-word">{verdict_word}</p>
      <p class="score-sub">exit code <b>{report['exit_code']}</b> · {_esc(_gate_short(report))}</p>
      <p class="unmeasured-note"><b>{_fmt(sc['unmeasured_points'])} pts unmeasured</b> — manual / VLM criteria ({_fmt(sc['rubric_total'])} total rubric points). Never filled in with guesses.</p>
    </div>
  </div>
</section>

<section id="gates">
  <div class="sec-head"><span class="sec-num">01</span><h2>Mandatory gates</h2><span class="sec-sub">a gate failure cannot be offset by points</span></div>
  <div class="gates">{''.join(gates_html)}</div>
</section>

{preset_section}<section id="slop">
  <div class="sec-head"><span class="sec-num">{2 + off:02d}</span><h2>AI Slop signals</h2><span class="sec-sub">{report['slop']['detected_count']} of {report['slop']['total_signals']} detected</span></div>
  <div class="slop-grid">{''.join(slop_html)}</div>
</section>

<section id="categories">
  <div class="sec-head"><span class="sec-num">{3 + off:02d}</span><h2>Rubric — 100 points</h2><span class="sec-sub">auto vs manual split</span></div>
  <div class="table-wrap">
  <table class="cats">
    <thead><tr><th scope="col">Category</th><th scope="col">Auto earned</th><th scope="col">Measured</th><th scope="col">Manual</th><th scope="col">Total</th></tr></thead>
    <tbody>{''.join(cats_rows)}</tbody>
  </table>
  </div>
</section>

{shots_section}

{fixes_section}

<section id="rules">
  <div class="sec-head"><span class="sec-num">{6 + off:02d}</span><h2>Rule detail</h2><span class="sec-sub">every deterministic deduction with its selector</span></div>
  <div class="table-wrap">
  <table class="rules">
    <thead><tr><th scope="col">Rule</th><th scope="col">Title</th><th scope="col">Points</th><th scope="col">Status</th><th scope="col">Evidence</th></tr></thead>
    <tbody>{''.join(rules_rows)}</tbody>
  </table>
  </div>
</section>

<section id="notes">
  <div class="sec-head"><span class="sec-num">{7 + off:02d}</span><h2>Notes</h2></div>
  <ul class="notes">{notes_html}</ul>
</section>
</main>

<footer>
  <p>{_esc(sc['honesty_note'])}</p>
  <p class="mono">{_esc(report['tool']['name'])} {_esc(report['tool']['version'])} · report schema {_esc(report['schema_version'])}</p>
</footer>
"""


HTML_CSS = """
:root{
  --paper:#f4f0e7; --paper-2:#ece6d9; --ink:#171512; --ink-2:#4d4740; --muted:#6f675c;
  --line:#cdc5b4; --accent:#b8432a; --ok:#2f6b4f; --bad:#b3261e; --unv:#8a6a1f; --card:#faf7f1;
}
@media (prefers-color-scheme: dark){
  :root{
    --paper:#141311; --paper-2:#1c1a17; --ink:#f0ebe0; --ink-2:#c7c0b2; --muted:#98917f;
    --line:#3a352d; --accent:#e0704f; --ok:#6fbb92; --bad:#f0857a; --unv:#d9b45a; --card:#1b1917;
  }
}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--paper);color:var(--ink);font-family:"Pretendard","Noto Sans KR","Apple SD Gothic Neo","Malgun Gothic",sans-serif;font-size:16px;line-height:1.62;word-break:keep-all;overflow-wrap:anywhere}
.mono,code,em{font-family:ui-monospace,"SFMono-Regular",Menlo,Consolas,monospace}
code{font-size:.86em;background:var(--paper-2);padding:.08em .35em;border:1px solid var(--line);word-break:break-all}
.masthead{display:flex;justify-content:space-between;align-items:baseline;gap:16px;flex-wrap:wrap;padding:20px clamp(16px,4vw,56px);border-bottom:1px solid var(--ink)}
.brand{font-size:1.25rem;font-weight:800;letter-spacing:-.02em}
.brand-sub{margin-left:10px;color:var(--muted);font-size:.85rem;letter-spacing:.08em;text-transform:uppercase}
.mast-right .mono{font-size:.78rem;color:var(--muted)}
main{max-width:1120px;margin:0 auto;padding:0 clamp(16px,4vw,56px)}
section{padding:clamp(36px,5vw,64px) 0;border-bottom:1px solid var(--line)}
.eyebrow{margin:0 0 8px;font-size:.72rem;letter-spacing:.14em;text-transform:uppercase;color:var(--muted);font-weight:600}
.hero{padding-top:clamp(40px,6vw,84px)}
.target{font-size:clamp(1.6rem,4.2vw,2.8rem);line-height:1.22;margin:0 0 12px;letter-spacing:-.02em;font-weight:800}
.meta-line{margin:0 0 36px;color:var(--muted);font-size:.82rem;display:flex;flex-wrap:wrap;gap:8px}
.dot{opacity:.5}
.verdict-grid{display:grid;grid-template-columns:1.25fr 1fr;gap:clamp(20px,4vw,48px);align-items:start}
.score-big{margin:0;display:flex;align-items:baseline;gap:8px;font-variant-numeric:tabular-nums}
.score-big .earned{font-size:clamp(3.4rem,10vw,6rem);font-weight:800;line-height:1;letter-spacing:-.04em}
.score-big .slash{font-size:1.6rem;color:var(--muted)}
.score-big .max{font-size:1.7rem;color:var(--ink-2)}
.score-sub{margin:10px 0 0;color:var(--ink-2);font-size:.95rem}
.meter{height:6px;background:var(--paper-2);margin-top:16px;border:1px solid var(--line)}
.meter i{display:block;height:100%;background:var(--ink)}
.verdict-box{border-top:2px solid var(--ink);padding-top:14px}
.verdict-box.bad{border-top-color:var(--bad)}
.verdict-box.ok{border-top-color:var(--ok)}
.verdict-word{font-size:clamp(2rem,5vw,3rem);font-weight:800;margin:0;letter-spacing:-.02em}
.verdict-box.bad .verdict-word{color:var(--bad)}
.verdict-box.ok .verdict-word{color:var(--ok)}
.unmeasured-note{margin:14px 0 0;font-size:.85rem;color:var(--muted);border-left:2px solid var(--line);padding-left:12px}
.sec-head{display:flex;align-items:baseline;gap:14px;flex-wrap:wrap;margin-bottom:26px}
.sec-num{font-family:ui-monospace,monospace;font-size:.8rem;color:var(--muted);border:1px solid var(--line);padding:1px 6px}
.sec-head h2{margin:0;font-size:clamp(1.35rem,2.6vw,1.9rem);letter-spacing:-.02em}
.sec-sub{color:var(--muted);font-size:.85rem}
.gates{display:grid;grid-template-columns:repeat(auto-fit,minmax(270px,1fr));gap:20px}
.gate{border:1px solid var(--line);background:var(--card);padding:18px 18px 8px;border-top-width:3px}
.gate.st-pass{border-top-color:var(--ok)}
.gate.st-fail{border-top-color:var(--bad)}
.gate.st-unv{border-top-color:var(--unv)}
.gate header{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.gate-id{font-family:ui-monospace,monospace;font-weight:700}
.gate h3{margin:0;font-size:1.02rem;flex:1;min-width:120px}
.gate h3 small,.cats small,.rules small{display:block;color:var(--muted);font-weight:400;font-size:.78rem}
.gate-desc{font-size:.83rem;color:var(--muted);margin:8px 0 12px}
.badge{display:inline-block;font-size:.68rem;font-weight:700;letter-spacing:.08em;padding:1px 7px;border:1px solid currentColor;white-space:nowrap}
.st-pass.badge{color:var(--ok)} .st-fail.badge{color:var(--bad)} .st-unv.badge{color:var(--unv)}
.checks{list-style:none;margin:0;padding:0}
.check{padding:9px 0;border-top:1px solid var(--line);font-size:.86rem;display:flex;flex-wrap:wrap;gap:6px 10px;align-items:baseline}
.chk-id{font-family:ui-monospace,monospace;color:var(--muted);font-size:.78rem}
.chk-msg{flex:1 1 100%;color:var(--ink-2)}
.items{margin:4px 0 0;padding-left:16px;flex:1 1 100%;font-size:.76rem}
.items code{background:transparent;border:0;padding:0}
.slop-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:14px}
.slop-card{border:1px solid var(--line);padding:14px 16px;background:transparent;opacity:.62}
.slop-card.hit{opacity:1;background:var(--card);border-left:3px solid var(--bad)}
.slop-card header{display:flex;gap:8px;align-items:center;font-size:.74rem;margin-bottom:6px}
.slop-id{font-family:ui-monospace,monospace;font-weight:700}
.sev{text-transform:uppercase;letter-spacing:.06em;border:1px solid var(--line);padding:0 5px;font-size:.66rem}
.sev-high{color:var(--bad);border-color:var(--bad)}
.slop-state{margin-left:auto;font-size:.72rem;color:var(--muted)}
.slop-card.hit .slop-state{color:var(--bad);font-weight:700}
.slop-card h3{margin:0;font-size:.92rem;line-height:1.4}
.ko{margin:4px 0 0;font-size:.8rem;color:var(--muted)}
.hits{margin:10px 0 0;padding-left:16px;font-size:.76rem;color:var(--ink-2)}
.hits li{margin-bottom:4px}
.hits em{color:var(--muted);font-style:normal}
.table-wrap{width:100%;overflow-x:auto}
table{border-collapse:collapse;width:100%;font-size:.88rem}
th,td{text-align:left;padding:9px 10px;border-bottom:1px solid var(--line);vertical-align:top}
thead th{font-size:.72rem;letter-spacing:.08em;text-transform:uppercase;color:var(--muted);border-bottom:1px solid var(--ink)}
td.num,th.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.cat-id{font-family:ui-monospace,monospace;font-size:.78rem;color:var(--muted)}
.bar-cell{min-width:110px}
.bar{display:block;height:6px;background:var(--paper-2);border:1px solid var(--line)}
.bar i{display:block;height:100%;background:var(--ink)}
.unmeasured,.unmeasured-note{color:var(--muted)}
.shot{margin:0 0 28px}
.shot img{width:100%;height:auto;display:block;border:1px solid var(--line)}
.shot figcaption{font-size:.82rem;color:var(--muted);margin-top:8px}
.fixes{list-style:none;margin:0;padding:0}
.fixes li{border-top:1px solid var(--line);padding:16px 0}
.fix-head{display:flex;gap:10px;align-items:baseline;flex-wrap:wrap}
.fix-idx{font-family:ui-monospace,monospace;color:var(--muted)}
.loss{margin-left:auto;font-weight:700;color:var(--bad);white-space:nowrap}
.fix-en{margin:8px 0 0;font-size:.9rem}
.empty{color:var(--muted)}
.notes{font-size:.86rem;color:var(--ink-2);padding-left:18px}
details summary{cursor:pointer;font-size:.78rem;color:var(--muted)}
details ul{margin:6px 0 0;padding-left:16px;font-size:.76rem}
footer{padding:28px clamp(16px,4vw,56px) 48px;max-width:1120px;margin:0 auto;font-size:.8rem;color:var(--muted)}
@media (max-width:720px){
  .verdict-grid{grid-template-columns:1fr}
  table{font-size:.82rem}
  th,td{padding:8px 6px}
}
"""


def render_html(report: dict) -> str:
    body = _render_html_body(report)
    title = f"gaji-critic report — {report['target']}"
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_esc(title)}</title>
<style>{HTML_CSS}</style>
</head>
<body>
{body}
</body>
</html>
"""
