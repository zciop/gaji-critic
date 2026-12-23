# gaji-critic

**Open-source design critic & Korean/English UI slop audit CLI** — a deterministic 100-point rubric, four mandatory Pass/Fail gates and ten AI-slop signals, measured from real HTML/CSS and a real Chromium render.

[![CI](https://github.com/zciop/gaji-critic/actions/workflows/ci.yml/badge.svg)](https://github.com/zciop/gaji-critic/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-black.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-black.svg)](pyproject.toml)
[![Playwright optional](https://img.shields.io/badge/Playwright-optional-black.svg)](https://playwright.dev/python/)
[![한국어](https://img.shields.io/badge/README-한국어-black.svg)](README.ko.md)

> Generation is solved. Taste, Korean typography, and honest measurement are not.

`gaji-critic` is a *critic*, not a generator. It does not pretend to replace a designer: it measures what can be measured from the document and the rendered DOM, reports the rest as **unmeasured**, and refuses to fill manual criteria with guesses.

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
```

### CLI

```text
gaji-critic audit <url_or_file>
    [--viewports 390,768,1280] [--out report.html] [--json-out report.json]
    [--md-out report.md] [--static] [--brief brief.json]
    [--shots-dir DIR] [--no-screenshots]

gaji-critic rubric [--json]      # print the bundled rubric summary / full JSON
gaji-critic --version
```

**Modes**

| Mode | When | What it measures |
| --- | --- | --- |
| `dom` (default when Playwright is installed) | Renders the target in headless Chromium at every requested viewport | Computed styles, real geometry (overflow, touch targets, chip line boxes), contrast against the true background, console errors, overlap hit-testing, font loading, annotated screenshots |
| `static` (`--static`, or automatic fallback) | Parses HTML + embedded CSS with the standard library only | The same page-level detectors from an approximated CSS cascade; geometry checks degrade to documented heuristics |

**Exit codes** — `0` all measured gates pass · `1` at least one mandatory gate failed · `2` usage / target error.

---

## Example output

Static audit of the two shipped examples (`--static`, no browser):

```text
$ gaji-critic audit examples/good-editorial/index.html --static
gaji-critic 0.1.0 · static mode · examples/good-editorial/index.html
Deterministic score: 59 / 59 (100.0% · grade A+)
Unmeasured (manual/VLM): 41 of 100 rubric points — not scored by the tool
Gates:  G1 PASS  G2 PASS  G3 UNVERIFIED  G4 UNVERIFIED
AI Slop: 0/10 detected (none)
Result: PASS (exit code 0)

$ gaji-critic audit examples/sloppy-dashboard/index.html --static
gaji-critic 0.1.0 · static mode · examples/sloppy-dashboard/index.html
Deterministic score: 12.73 / 59 (21.6% · grade F)
Unmeasured (manual/VLM): 41 of 100 rubric points — not scored by the tool
Gates:  G1 FAIL  G2 FAIL  G3 UNVERIFIED  G4 UNVERIFIED
AI Slop: 10/10 detected (S01, S02, S03, S04, S05, S06, S07, S08, S09, S10)
Result: FAIL (exit code 1)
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
| **G3 Locked elements preserved** | locked logo/colour/copy unchanged between before and after — **requires a before/after pair; reported `unverified` in v0.1 (compare_ui lands in v0.2)** |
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
- **Edit accuracy (8 pts) and locked-element preservation (G3)** are *not* guessed on a single page — they need before/after pairs (v0.2 `compare_ui`).

## Report formats

- **JSON** (`--json-out`) — `score`, `gates[]` with per-check evidence, `categories[]`, `rules[]`, `slop.signals[]`, `fix_plan[]`, `unmeasured[]`, `evidence[]`, `notes[]`, `screenshots[]` (metadata; data URIs only in HTML).
- **HTML** (`--out`) — standalone editorial-style visual report: score panel, gate cards, slop grid, category bars, annotated screenshots with red boxes on offending elements (DOM mode), fix plan and full rule detail.
- **Markdown** (`--md-out`) — the same content for pull requests and terminals.

## Development

```bash
pip install -e ".[dev]"
ruff check .
pytest -v
# optional DOM smoke (needs Playwright chromium)
python -m playwright install chromium
gaji-critic audit examples/sloppy-dashboard/index.html --json-out /tmp/sloppy.json ; echo "exit=$?"
```

Tests cover: rubric arithmetic and schema, deterministic scoring, gate pass/fail, `keep-all` dependence on CSS, contrast math, brief keywords, CLI JSON/HTML/Markdown output and exit codes. CI runs `ruff`, `pytest` (Python 3.11 / 3.12) and audit smoke checks on both examples, plus a Playwright DOM smoke job.

## Roadmap

- **v0.1 (this release)** — rubric v1 JSON · static HTML/CSS analyzer · Playwright DOM analyzer (390/768/1280) · KO/EN typography checks · CLI · Markdown / JSON / HTML reports · CI.
- **v0.2** — `mcp_server.py` (`audit_ui`, `compare_ui`) for Claude Code / Cursor · before/after comparison with locked selectors (G3 + edit accuracy) · GitHub Action template.
- **v0.3** — blind expert-agreement study on 30–50 labelled pages; publish agreement rate against the deterministic rubric.

## License

[MIT](LICENSE) © 2026 zciop
