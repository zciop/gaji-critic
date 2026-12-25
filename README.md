# gaji-critic

**Your AI built a dashboard that looks fine. gaji-critic finds what "fine" hides.**

Open-source design critic for Korean and English UI. One command renders your page in real Chromium at 390, 768, and 1280px, scores what can be measured from HTML, CSS and the DOM, and names the exact elements that make it look AI-generated.

[![CI](https://github.com/zciop/gaji-critic/actions/workflows/ci.yml/badge.svg)](https://github.com/zciop/gaji-critic/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-black.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-black.svg)](pyproject.toml)
[![MCP read-only](https://img.shields.io/badge/MCP-read--only-black.svg)](src/gaji_critic/mcp_server.py)
[![한국어](https://img.shields.io/badge/README-한국어-black.svg)](README.ko.md)

**The 10-second version**
- **Measured, not guessed.** 59 of 100 rubric points are computed from HTML, CSS and the rendered DOM. The other 41 need a human designer and are always reported as `unmeasured`.
- **Korean + English first.** Catches missing `word-break: keep-all`, 10px gray body text, Latin-first font stacks, 390px chip wraps and clipped labels — each with its CSS selector and a fix hint.
- **Made for AI coding agents.** A read-only MCP server (`audit_ui`, `compare_ui`) for Claude Code and Cursor. Local only. No API keys, no paid calls, no telemetry.

```text
$ gaji-critic audit examples/sloppy-dashboard/index.html --static
gaji-critic 0.3.0 · static mode · examples/sloppy-dashboard/index.html
Deterministic score: 12.73 / 59 (21.6% · grade F)
Unmeasured (manual/VLM): 41 of 100 rubric points — not scored by the tool
Gates:  G1 FAIL  G2 FAIL  G3 UNVERIFIED  G4 UNVERIFIED
AI Slop: 10/10 detected (S01, S02, S03, S04, S05, S06, S07, S08, S09, S10)
Result: FAIL (exit code 1)
```

![Annotated gaji-critic report](docs/report-sloppy.png)

**Studio preset (v0.3, opt-in).** Six extra checks taken from real design reviews — accent stripes, redundant radio controls, native file inputs, asymmetric card padding, 390px single-character wraps, clipped chip labels. The 100-point rubric is unchanged; preset findings are advisory unless you pass `--preset-strict`.

```text
$ gaji-critic audit examples/preset-samples/p06-chip-clip-fail/index.html \
    --viewports 390,768,1024,1280,1440 --preset gaji-studio --preset-strict
gaji-critic 0.3.0 · dom mode · examples/preset-samples/p06-chip-clip-fail/index.html
Deterministic score: 52 / 59 (88.1% · grade B)
Unmeasured (manual/VLM): 41 of 100 rubric points — not scored by the tool
Gates:  G1 PASS  G2 PASS  G3 UNVERIFIED  G4 PASS
AI Slop: 0/10 detected (none)
Preset: gaji-studio v1.0 — 1/6 fail (strict)
  - P-01 accent_stripe: pass
  - P-02 redundant_radio: pass
  - P-03 native_file_input: pass
  - P-04 card_padding_symmetry: pass
  - P-05 single_char_wrap_390: pass
  - P-06 chip_text_clipping: FAIL ×5 — span.chip @390px
Result: FAIL (exit code 1)
```

**Lock what must not change.** Compare before and after, and fail the build if an edit touches a locked logo or CTA:

```bash
gaji-critic compare before.html after.html --lock ".wordmark,.btn-primary"
# change a locked wordmark → G3 FAIL with the exact diff → exit code 1
```

**What it will not do**
- It will not score taste, brand voice, or whether an edit matched your feedback. Those stay `unmeasured`.
- It will not report G3 as `pass` without locked selectors. No lock means `unverified`. DOM-only preset checks are also `unverified` in `--static` mode.
- It will not rewrite your page. It is a critic, not a generator.

**Install**

```bash
pip install "gaji-critic[playwright] @ git+https://github.com/zciop/gaji-critic.git"
python -m playwright install chromium
gaji-critic audit examples/sloppy-dashboard/index.html --out report.html
```

> Generation is solved. Taste, Korean typography, and honest measurement are not.
> `gaji-critic` is a *critic*, not a generator: it measures what can be measured from the document and the rendered DOM, reports the rest as **unmeasured**, and refuses to fill manual criteria with guesses.

---

## Why it exists

Most "UI checkers" either grade one thing (contrast, Lighthouse) or hand you an opaque score from a private model. `gaji-critic` is built for the work between them:

- **Korean / English mixed typesetting as a first-class citizen** — `word-break: keep-all`, line-height band, 12px floor, Latin-first font stacks that break Korean eojeols, 390px chip wrapping.
- **AI Slop as named, locatable signals** — S01–S10, each with the CSS selector that caused it and a fix hint.
- **Honest scoring** — auto rules are computed from HTML/CSS/DOM; manual / VLM criteria are labelled `unmeasured` and excluded from the deterministic score. The score always shows its measurable maximum (`59 / 100` in rubric v1).
- **Hard gates that points cannot offset** — accessibility, core function, locked elements, real rendering; a gate failure returns exit code `1` so CI can block.
- **Zero paid APIs** — pure Python standard library for static analysis; optional local Playwright for real browser rendering.

---

## Install

```bash
git clone https://github.com/zciop/gaji-critic.git
cd gaji-critic
pip install -e .                 # zero dependencies (static analyzer + CLI)
pip install -e ".[playwright]"   # adds real Chromium rendering (DOM mode)
pip install -e ".[mcp]"          # optional: stdio MCP server for Claude Code / Cursor (mcp>=1.30,<3)
python -m playwright install chromium
pip install -e ".[dev]"          # pytest + ruff
```

> PyPI publication is planned; until then install from git: `pip install git+https://github.com/zciop/gaji-critic.git`.

## One-line usage

```bash
# real browser render at 390 / 768 / 1280px + standalone visual HTML report
gaji-critic audit examples/sloppy-dashboard/index.html --out report.html --json-out report.json

# zero-browser static analysis (works anywhere, no Playwright needed)
gaji-critic audit examples/good-editorial/index.html --static --md-out report.md

# URL target, custom viewports, optional brief keywords
gaji-critic audit https://example.com --viewports 390,1280 --brief brief.json --out report.html

# opt-in studio preset (P-01..P-06), advisory by default; --preset-strict makes a preset failure exit 1
gaji-critic presets
gaji-critic audit examples/sloppy-dashboard/index.html --preset gaji-studio --viewports 390,768,1024,1280,1440
gaji-critic audit examples/preset-samples/p06-chip-clip-fail/index.html --viewports 390,768,1024,1280,1440 --preset gaji-studio --preset-strict

# before/after comparison with locked brand selectors (G3) + resolved/new slop diff
gaji-critic compare before.html after.html --lock ".brand-logo,.primary-cta" --json-out compare.json
gaji-critic compare before.html after.html --lock ".brand-logo" --preset gaji-studio --json-out compare.json

# optional read-only MCP server over stdio (needs the [mcp] extra)
gaji-critic-mcp
# or without installing: uv run --with mcp --with-editable . python -m gaji_critic.mcp_server
```

### CLI

```text
gaji-critic audit <url_or_file>
    [--viewports 390,768,1280] [--out report.html] [--json-out report.json]
    [--md-out report.md] [--static] [--brief brief.json]
    [--shots-dir DIR] [--no-screenshots]
    [--preset gaji-studio] [--preset-strict]

gaji-critic compare <before> <after>
    [--lock ".brand-logo,.primary-cta"] [--viewports 390,1280]
    [--static] [--json-out compare.json]
    [--preset gaji-studio] [--preset-strict]

gaji-critic presets [--json]  # list bundled preset overlays (gaji-studio: P-01..P-06)
gaji-critic rubric [--json]   # print the bundled rubric summary / full JSON
gaji-critic --version
```

**Modes**

| Mode | When | What it measures |
| --- | --- | --- |
| `dom` (default when Playwright is installed) | Renders the target in headless Chromium at every requested viewport | Computed styles, real geometry (overflow, touch targets, chip line boxes), contrast against the true background, console errors, overlap hit-testing, font loading, annotated screenshots |
| `static` (`--static`, or automatic fallback) | Parses HTML + embedded CSS with the standard library only | The same page-level detectors from an approximated CSS cascade; geometry checks degrade to documented heuristics |

**Exit codes** — `audit`: `0` all measured gates pass · `1` at least one mandatory gate failed (or, with `--preset-strict`, any preset check failed) · `2` usage / target error.
**Exit codes** — `compare`: `0` G3 passed, or G3 is `unverified` (no `--lock` given) and no gate regressed (and, with `--preset-strict`, no preset check fails on the after target) · `1` any locked selector was violated, a gate newly fails compared with `before`, or `--preset-strict` saw a failing preset check on the after target · `2` usage / target error.
**Exit codes** — `preset` checks are **advisory** by default: they never change the score or the exit code. With `--preset-strict`, a failing preset check exits `1`; the rubric score is still untouched.

---

## Example output

Static audit of the two shipped examples (`--static`, no browser):

```text
$ gaji-critic audit examples/good-editorial/index.html --static
gaji-critic 0.3.0 · static mode · examples/good-editorial/index.html
Deterministic score: 59 / 59 (100.0% · grade A+)
Unmeasured (manual/VLM): 41 of 100 rubric points — not scored by the tool
Gates:  G1 PASS  G2 PASS  G3 UNVERIFIED  G4 UNVERIFIED
AI Slop: 0/10 detected (none)
Result: PASS (exit code 0)

$ gaji-critic audit examples/sloppy-dashboard/index.html --static
gaji-critic 0.3.0 · static mode · examples/sloppy-dashboard/index.html
Deterministic score: 12.73 / 59 (21.6% · grade F)
Unmeasured (manual/VLM): 41 of 100 rubric points — not scored by the tool
Gates:  G1 FAIL  G2 FAIL  G3 UNVERIFIED  G4 UNVERIFIED
AI Slop: 10/10 detected (S01, S02, S03, S04, S05, S06, S07, S08, S09, S10)
Result: FAIL (exit code 1)

$ gaji-critic compare examples/sloppy-dashboard/index.html examples/good-editorial/index.html --static
gaji-critic 0.3.0 · compare · static mode
Before: 12.73 / 59 (21.6% · grade F) — FAIL
After:  59 / 59 (100.0% · grade A+) — PASS
Delta:  +46.27
Unmeasured (manual/VLM): 41 of 100 rubric points — not scored by the tool
Slop:   resolved 10 (S01, S02, S03, S04, S05, S06, S07, S08, S09, S10) · new 0 (none) · unchanged 0 (none)
Gates:  G1 FAIL→PASS · G2 FAIL→PASS · G3 UNVERIFIED→UNVERIFIED · G4 UNVERIFIED→UNVERIFIED
G3 Locked elements: UNVERIFIED — No locked_selectors were provided — G3 stays unverified (never auto-passed).
Edit accuracy (deterministic): 1 · locks 0/0 preserved · slop resolved 10/10 · new 0
Result: PASS (exit code 0)
```

Real Chromium render (`dom` mode, 390 / 768 / 1280px):

| Example | Deterministic score | AI Slop | Gates | Verdict |
| --- | --- | --- | --- | --- |
| `examples/good-editorial` (clean Korean+English editorial page) | **59 / 59** (100.0% · A+) | 0 / 10 | G1 PASS · G2 PASS · G3 UNVERIFIED · G4 PASS | PASS (exit 0) |
| `examples/sloppy-dashboard` (intentional AI-template dashboard) | **11.73 / 59** (19.9% · F) | 10 / 10 | G1 FAIL · G2 FAIL · G3 UNVERIFIED · G4 PASS | FAIL (exit 1) |

Sample report excerpts (from `examples/sloppy-dashboard`, static):

```text
### G1 · Accessibility (WCAG AA) — FAIL
- `contrast_aa` [fail] 30 text element(s) below WCAG AA contrast
  - {"selector": "span.pill", "text": "AI 기반 인사이트", "ratio": 2.8, "threshold": 4.5, "font_size": 10.0}
- `focus_visible` [fail] No :focus or :focus-visible style found in CSS
- `img_alt` [fail] 1 image(s) missing alt text
- `form_labels` [fail] 1 form control(s) without a label

### G2 · Core function — FAIL
- `internal_links` [fail] 7 empty or broken link(s)   (href="#")

AI Slop S01 — Korean text without word-break: keep-all (53 element(s))          selector: a.pill
AI Slop S03 — Framed box nested inside 2 framed ancestor(s)                    selector: div.mini-stat
AI Slop S04 — 10px text is below the 12px floor ('대시보드')                    selector: a.pill
AI Slop S06 — Purple-blue gradient fill (template slop)                        selector: .hero
AI Slop S08 — 4 competing CTA controls inside the hero                         selector: section.panel.hero
AI Slop S09 — 23 text element(s) below 3.0:1 contrast                          selector: div.logo
AI Slop S10 — Image distorted: intrinsic 120x120 rendered 360x90 without object-fit   selector: img.thumb
```

---

## Before/After comparison & Brand Lock (G3) — `compare` / `compare_ui`

A single-page audit cannot know whether an edit broke the brand. `gaji-critic compare <before> <after>` audits both targets with the same rubric and adds:

- **Score delta** — `before_score`, `after_score`, `delta` (deterministic points out of **59**; the remaining **41** manual/VLM points stay `unmeasured` for both targets).
- **Slop diff** — `resolved_ids`, `new_ids`, `unchanged_ids` (with names, severity and fix hints for each signal).
- **G3 — Locked elements preserved** — for every selector passed via `--lock` (e.g. `.brand-logo,.primary-cta`), both documents are searched and compared:
  - **static mode** (`--static`): tag, attributes (`class`, `href`, `src`, `alt`, `role`, `aria-*`, `style`, `data-*`), text content and the whole subtree (so an `<svg>` path or nested label change is caught too).
  - **DOM mode** (default when Playwright is installed, viewports 390/1280 by default): the above plus key **computed styles** (colour, background, font, line-height, borders, radius, shadow, display, opacity, padding, …) and a **geometry/box diff** (`dx/dy/dw/dh`; flagged when position moves > 24px or the box changes > max(4px, 5%)).
  - Any unexpected mutation → `G3 status: "fail"` with exact `diffs[]` evidence (kind, path, before, after). A selector absent from `before` stays `unverified`; a locked element removed in `after` fails with `missing_after`; a changed match count fails with `match_count`.
  - **No `--lock` → G3 stays `unverified`** (never auto-passed, never reported as `pass`).
- **Gate diff** — `gates.regressed` lists gates that newly fail compared with `before` (e.g. `pass → fail` or `unverified → fail`); `gates.improved` lists `fail → pass`.
- **Edit accuracy (honest, deterministic)** — `deterministic_fraction = (preserved locked selectors + resolved slop signals) / (locked selectors + before slop signals + new slop signals)`, with its components spelled out. Whether the edit matches the human brief/feedback is **subjective** and stays `unmeasured`; the rubric's 8 manual edit-accuracy points are never auto-awarded.

```bash
gaji-critic compare before.html after.html --lock ".brand-logo,.primary-cta" --json-out compare.json
# Playwright DOM mode is used automatically when installed; force the zero-browser analyzer with --static
gaji-critic compare before.html after.html --lock ".brand-logo" --static
```

---

## Gaji Studio preset (v0.3, opt-in) — `presets` / `--preset gaji-studio`

Real design reviews end with concrete verdicts: "no colored stripe on the left edge", "no radio circle when the whole card is the choice", "no raw file input". The preset layer turns six of those verdicts into deterministic checks **without touching rubric v1** — so v0.1/v0.2 scores stay comparable.

| ID | Key | Severity | What it checks | DOM / static |
| --- | --- | --- | --- | --- |
| **P-01** | `accent_stripe` | medium | Colored accent stripe on the left/top edge (`border-left/top ≥ 2px` with chroma > 12, inset box-shadow bar, `::before/::after` bar ≤ 4px). Uniform 4-side frames and circles are excluded. | DOM · static heuristic |
| **P-02** | `redundant_radio` | medium | Radio control (or a 12–24px circular marker) inside a card that is itself clickable (`label` / `button` / `a` / `role=button` / `aria-pressed` …). Plain `<fieldset>` forms pass. | DOM · static heuristic |
| **P-03** | `native_file_input` | high | A visible native `<input type="file">` (drawn, opacity > 0.05, rect > 4px, on-screen). `sr-only` / `display:none` + custom label passes. | DOM · static heuristic |
| **P-04** | `card_padding_symmetry` | medium | Card `padding-top` vs `padding-bottom` difference > 2px, top/bottom gap asymmetry, last child `margin-bottom ≠ 0`, or header title vs trailing control center offset > 2px. Collapsed cards (`aria-expanded="false"`, `<details:not([open])>`, `collaps*` class) are checked first. | DOM only |
| **P-05** | `single_char_wrap_390` | high | At 390px (≤ 430px): lines no wider than `font-size × 1.5` on 3+ lines, `word-break: break-all` splitting Korean into single syllables, or `td/th` content width < 2em with wrapped text. | DOM only |
| **P-06** | `chip_text_clipping` | high | Chips whose label is clipped: `scrollWidth > clientWidth + 1`, text range beyond the content box, or `text-overflow: ellipsis` with overflow — checked at every viewport (390/768/1024/1280/1440). | DOM only |

- **Advisory by default.** Preset failures never change the 100-point score or the exit code. `--preset-strict` makes any failing check exit `1` (CI gate).
- **Static mode stays honest.** P-01..P-03 fall back to labelled `static-heuristic` checks; P-04..P-06 stay `unverified` — never `pass`.
- **JSON contract (new key, existing keys unchanged):** `preset: { id, version, mode, status, advisory, strict, check_count, fail_count, unverified_count, failed_checks, summary, checks: [{ id, key, severity, status, mode, hit_count, hits: [{ selector, viewport, message, evidence, fix_hint }] }] }` where `status` is `pass | fail | unverified` per check and `pass | fail | partial | unverified` overall.
- **compare** adds `preset.resolved[]` / `preset.new[]` / `preset.unchanged[]` (`*_ids`) — which checks got fixed by an edit, which are new.
- **HTML / Markdown reports** add a `Preset — gaji-studio (X/6 fail)` section right after the gates.
- **Fixtures:** `examples/preset-samples/` holds 12 pages (fail + pass for each check) used by the test suite and the CI preset smoke.

Note: "learning" here is **not** machine learning — a review rejection becomes a deterministic rule, once, in the open.

---

## MCP server (optional, v0.2)

The optional `[mcp]` extra exposes two read-only tools over **stdio** — no HTTP listener, no paid API calls, no outbound telemetry. The core install stays zero-dependency; the SDK is imported lazily and both **mcp v2 (`MCPServer`)** and **mcp v1 (`FastMCP`)** are supported (`mcp>=1.30,<3`).

```bash
pip install -e ".[mcp]"
gaji-critic-mcp                      # stdio server, or: python -m gaji_critic.mcp_server
# zero-install style:
uv run --with "mcp>=1.30,<3" --with-editable . python -m gaji_critic.mcp_server
```

Copy `mcp.config.example.json` to `.mcp.json` (Claude Code) or `.cursor/mcp.json` (Cursor). It launches `uv run --with mcp --with-editable . python -m gaji_critic.mcp_server` from the gaji-critic checkout; for a global install use `"command": "gaji-critic-mcp"`.

| Tool | Arguments | Returns (lean structured JSON) |
| --- | --- | --- |
| `audit_ui` | `target: str`, `viewports: list[int] = [390, 1280]`, `static: bool = False`, `preset: str \| None = "gaji-studio"` | `score` (earned / 59, grade, 41 unmeasured), `passed`, `gates` with check status/messages, `slop` IDs + signal hits with CSS selectors and fix hints, `selector_evidence`, `fix_plan`, `preset` summary (P-01..P-06 status + hits) |
| `compare_ui` | `before: str`, `after: str`, `locked_selectors: list[str] = []`, `viewports: list[int] = [390, 1280]`, `static: bool = False`, `preset: str \| None = "gaji-studio"` | `before_score` / `after_score` / `delta`, `slop` resolved/new/unchanged, `gates` diff, `g3` status with per-selector checks and exact `diffs` (violations), `edit_accuracy`, `preset` resolved/new/unchanged diff |

- Preset evaluation is on by default (`preset="gaji-studio"`); pass `preset=None` to skip it. Preset results are advisory and never change the rubric score.
- DOM mode is used when Playwright Chromium is available (`pip install -e ".[mcp,playwright]" && python -m playwright install chromium`); otherwise the tools fall back to static analysis and say so.
- Manual/VLM criteria are reported as `unmeasured` — the MCP tools never invent subjective scores.
- No files are written and nothing is sent anywhere except loading the target the caller explicitly passes.

---

## How gaji-critic pairs with other design tools and skills

`gaji-critic` is a **measurement layer**, not a UI generator. It does not restyle or write pages, and it does not compete with design-direction or polish tools:

- Design skills such as **frontend-design**, **impeccable**, or **ui-ux-pro-max** focus on generating or refining a design direction, running polish passes, or supplying domain UI pattern guidance.
- `gaji-critic` audits the HTML/CSS/DOM that results: a deterministic, open rubric, KO/EN typography checks, named AI-slop signals with selectors, and — between an edit and its result — `compare_ui` with **G3 brand locks** so a polish pass cannot silently change a locked logo or CTA.
- A practical loop: *generate/refine with your design tool → audit with `audit_ui` → fix the listed selectors → compare before/after with `compare_ui` → gate the edit in CI on exit code `1`.*
- No affiliation or endorsement is implied; each project keeps its own license and scope. `gaji-critic` stays neutral and reports `unmeasured` for anything it cannot measure objectively.

---

## The rubric — 100 points (`src/gaji_critic/rubric/v1.json`)

Each category splits into **auto** (deterministic, scored by the tool) and **manual** (needs a designer or a VLM critic — reported as `unmeasured`).

| # | Category | Points | Auto | Manual (unmeasured) |
| --- | --- | ---: | ---: | ---: |
| 1 | Visual finish | 15 | 8 | 7 |
| 2 | Originality (Anti-Slop) | 12 | 8 | 4 |
| 3 | Brand consistency | 12 | 6 | 6 |
| 4 | Typography (KO/EN) | 12 | 9 | 3 |
| 5 | Information architecture | 10 | 6 | 4 |
| 6 | Usability | 10 | 7 | 3 |
| 7 | Intent fit | 10 | 4 | 6 |
| 8 | Edit accuracy | 8 | 0 | 8 |
| 9 | Platform responsiveness | 6 | 6 | 0 |
| 10 | Production file quality | 5 | 5 | 0 |
| | **Total** | **100** | **59** | **41** |

**Auto rules** (each is computed from HTML/CSS/DOM — nothing is hardcoded):

| Rule | Points | What it measures |
| --- | ---: | --- |
| VF-01 Image integrity & aspect ratio | 3 | broken/empty src, missing intrinsic dimensions, stretched without `object-fit` |
| VF-02 Border & shadow over-nesting | 3 | framed boxes inside framed boxes (card-in-card, triple borders) |
| VF-03 Section rhythm & spacing variation | 2 | ≥4 sections sharing identical vertical padding |
| OR-01 Generic gradient & neon glow | 3 | purple-blue gradient fills, saturated glow `box-shadow` |
| OR-02 Pill badge spam | 2 | ≥3 fully-rounded (≥100px radius) text badges |
| OR-03 Template card-grid repetition | 3 | repeated rows of ≥3 identical card siblings |
| BR-01 Palette discipline | 3 | >6 distinct chromatic colours in CSS |
| BR-02 Shape & type token consistency | 3 | >3 radii or >3 font families mixed |
| TY-01 Korean `word-break: keep-all` | 3 | Korean body text without `keep-all` |
| TY-02 Minimum font size & body legibility | 3 | <12px text, ultra-thin small text, long paragraphs <14px |
| TY-03 Line-height rhythm | 2 | body paragraphs outside 1.4–1.7 |
| TY-04 Font stack & fallback hygiene | 1 | Latin-first stacks (Arial before Malgun Gothic) |
| IA-01 Heading hierarchy | 2 | exactly one h1, no skipped levels |
| IA-02 Section structure & landmarks | 2 | 2–9 sections + header/main/footer |
| IA-03 Hero CTA competition | 2 | ≥3 competing CTAs in the hero |
| US-01 Touch targets ≥ 44px | 2 | interactive controls below 44×44px (real rects in DOM mode) |
| US-02 Horizontal overflow & mobile fit | 2 | scrollWidth > viewport at 390/768px (real) · nowrap rows (static heuristic) |
| US-03 Chip & label wrapping | 2 | chip text rendered on ≥2 lines at 390px (real line boxes) |
| US-04 Contrast legibility of secondary text | 1 | text below 3.0:1 (and below AA thresholds) |
| IN-01 Essential elements present | 4 | h1 · main · primary CTA · footer/contact · `--brief` keywords |
| PL-01 Responsive breakpoints | 2 | ≥2 narrow-width media queries (≤1024px) |
| PL-02 Fixed-width layout overflow | 2 | fixed widths >360px (static) · real overflow at 390/768px (DOM) |
| PL-03 Fluid media & grid | 2 | viewport meta, `img { max-width: 100% }`, wrapping/fluid grid |
| FQ-01 Semantic HTML & landmarks | 2 | `lang`, landmarks, no clickable div soup |
| FQ-02 Dead CSS & duplicate rules | 2 | unused class selectors, selectors declared twice in the same context |
| FQ-03 Markup hygiene & page weight | 1 | inline style soup, legacy tags, `<br>` layout, >150KB HTML |

### Mandatory gates (Pass / Fail — a failure cannot be offset by points)

| Gate | Checks |
| --- | --- |
| **G1 Accessibility (WCAG AA)** | text contrast 4.5:1 (large 3:1) against the true composited background · `:focus` / `:focus-visible` styles · `img alt` · form labels |
| **G2 Core function** | broken images · empty `href="#"` / dangling fragments · console/page errors (DOM) · clickable controls blocked by overlap (DOM) |
| **G3 Locked elements preserved** | locked logo/colour/copy unchanged between before and after — **measured by `gaji-critic compare` / `compare_ui`** with `--lock` selectors; a single-page `audit` reports it `unverified` |
| **G4 Real rendering** | actually rendered in Chromium at ≥2 viewports including 390px and 1280px — `unverified` in static mode |

### AI Slop signals (S01–S10)

| ID | Signal | Severity | Rules |
| --- | --- | --- | --- |
| S01 | Korean body text missing `word-break: keep-all` | high | TY-01 |
| S02 | Horizontal scroll or chip/button wrap at 390px | high | US-02, US-03, PL-02 |
| S03 | Card-in-card / triple nested borders | medium | VF-02 |
| S04 | 10–11px ultra-small, ultra-thin gray body text | high | TY-02 |
| S05 | System font fallback (Arial / Malgun Gothic) breaking Korean typesetting | medium | TY-04 |
| S06 | Purple-blue gradient + pill badge spam | medium | OR-01, OR-02 |
| S07 | Every section padded and sized identically | medium | VF-03 |
| S08 | Three or more competing CTAs in the hero | medium | IA-03 |
| S09 | Faint secondary text below 3.0:1 contrast | high | US-04 |
| S10 | Image aspect distortion (`object-fit` missing) | medium | VF-01 |

---

## Honesty rules baked into the code

- **Never a fake score.** Every deducted point comes from an `Evidence` object that carries the message, the CSS selector and (in DOM mode) the viewport. If nothing was detected, the rule stays at full points — and manual rules are `unmeasured`, never 0 or "assumed good".
- **Measured vs unmeasured is explicit.** `score.deterministic_max = 59`, `score.unmeasured_points = 41`, `score.honesty_note` states the coverage. A "100%" deterministic score means 59 of 59 *measurable* points, not a claim that the page is a 100/100 design.
- **Static heuristics are labelled.** `--static` documents that geometry checks are heuristic; `notes[]` in the report repeats it.
- **Gates say when they could not be measured.** `unverified` ≠ `pass`; the report lists `unverified_gates` separately from `failed_gates`.
- **Edit accuracy (8 pts) and locked-element preservation (G3)** are *not* guessed on a single page — they need a before/after pair: `gaji-critic compare --lock ...` / `compare_ui` computes the deterministic part (preserved locks + resolved slop) and leaves the subjective feedback match `unmeasured`.
- **Preset stays an overlay.** `--preset gaji-studio` never changes rubric v1, its 59/41 split, the slop signals or the gate verdict. Static-mode heuristic hits say `static-heuristic`; DOM-only checks say `unverified` in static mode. No expert-agreement rate is claimed yet: **not measured** (planned research, not a number in this repo).

## Report formats

- **JSON** (`--json-out`) — `score`, `gates[]` with per-check evidence, `categories[]`, `rules[]`, `slop.signals[]`, `fix_plan[]`, `unmeasured[]`, `evidence[]`, `notes[]`, `screenshots[]` (metadata; data URIs only in HTML), plus `preset` when `--preset` is given.
- **HTML** (`--out`) — standalone editorial-style visual report: score panel, gate cards, (optional) preset grid, slop grid, category bars, annotated screenshots with red boxes on offending elements (DOM mode), fix plan and full rule detail.
- **Markdown** (`--md-out`) — the same content for pull requests and terminals.
- **Compare JSON** (`gaji-critic compare --json-out`) — `before_score` / `after_score` / `delta`, `slop` resolved/new/unchanged, `gates` diff, `g3` checks with diffs, `edit_accuracy`, plus `before_summary` / `after_summary` and `preset` (when `--preset` is given).

## Development

```bash
pip install -e ".[dev]"
ruff check .
pytest -v
# optional DOM smoke (needs Playwright chromium)
python -m playwright install chromium
gaji-critic audit examples/sloppy-dashboard/index.html --json-out /tmp/sloppy.json ; echo "exit=$?"
```

Tests cover: rubric arithmetic and schema, deterministic scoring, gate pass/fail, `keep-all` dependence on CSS, contrast math, brief keywords, CLI JSON/HTML/Markdown output and exit codes, `compare_ui` (score delta, slop diff, G3 pass/fail/unverified, gate regression, edit-accuracy fraction, DOM signature logic), the MCP server (tool schemas, lean output, optional SDK build and real stdio handshake) and the gaji-studio preset (loader, static heuristics, DOM detectors on synthetic snapshots, 12 HTML fixtures audited in Chromium when Playwright is installed, advisory vs strict exit codes, report sections, MCP preset summary). CI runs `ruff`, `pytest` (Python 3.11 / 3.12), audit and preset static smoke checks on both examples, plus a Playwright DOM smoke job (including a 5-viewport preset smoke). The MCP tests run when `mcp` is installed (`uv run --with "mcp>=1.30,<3" --with pytest --with-editable . python -m pytest -q`) and are skipped otherwise.

## Roadmap

- **v0.1** — rubric v1 JSON · static HTML/CSS analyzer · Playwright DOM analyzer (390/768/1280) · KO/EN typography checks · CLI · Markdown / JSON / HTML reports · CI.
- **v0.2** — `compare` / `compare_ui` before/after comparison with locked selectors (**G3** + honest edit-accuracy summary) · optional read-only `mcp_server.py` (`audit_ui`, `compare_ui`; mcp v1/v2, stdio) · `mcp.config.example.json` · companion note for `frontend-design` / `impeccable` / `ui-ux-pro-max`.
- **v0.3 (this release)** — opt-in `gaji-studio` preset layer (**P-01..P-06**, advisory unless `--preset-strict`), `presets` command, preset sections in JSON / Markdown / HTML reports, preset summary in MCP `audit_ui` / `compare_ui`, 12 fixtures + tests + CI preset smoke, README first-10-seconds rewrite.
- **v0.4 (planned, not shipped)** — blind expert-agreement study on labelled pages; publish the agreement rate with its limits. No agreement number is claimed before it is measured.

## License

[MIT](LICENSE) © 2026 zciop
