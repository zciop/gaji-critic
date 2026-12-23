# gaji-critic

**오픈소스 디자인 비평기 · 한/영 UI 슬롭(Slop) 감사 CLI** — 결정형 100점 루브릭, 점수로 상쇄할 수 없는 4개 필수 게이트, 10가지 AI Slop 시그널을 실제 HTML/CSS와 실제 Chromium 렌더에서 측정합니다. **v0.2**에서는 전/후 `compare` 명령(**승인 요소 보존 G3**)과 선택형 읽기 전용 **MCP 서버**(`audit_ui`, `compare_ui`)가 추가됐습니다.

[![CI](https://github.com/zciop/gaji-critic/actions/workflows/ci.yml/badge.svg)](https://github.com/zciop/gaji-critic/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-black.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-black.svg)](pyproject.toml)
[![Playwright optional](https://img.shields.io/badge/Playwright-optional-black.svg)](https://playwright.dev/python/)
[![MCP optional](https://img.shields.io/badge/MCP-optional-black.svg)](src/gaji_critic/mcp_server.py)
[![English](https://img.shields.io/badge/README-English-black.svg)](README.md)

> 생성은 해결됐습니다. 취향, 한글 조판, 그리고 정직한 측정은 아직 아닙니다.

`gaji-critic`은 생성기가 아니라 **비평기(critic)** 입니다. 디자이너를 대신한다고 거짓말하지 않습니다. 문서와 렌더된 DOM에서 측정할 수 있는 것만 측정하고, 나머지는 **측정 안 함(unmeasured)** 으로 정직하게 보고하며, 사람이 판단할 기준을 추측으로 채우지 않습니다.

---

## 왜 필요한가

대부분의 "UI 검사기"는 한 가지만 채점하거나(대비, Lighthouse) 비공개 모델의 불투명한 점수 하나를 던져 줍니다. `gaji-critic`은 그 사이의 실무를 위해 만들어졌습니다.

- **한/영 혼용 조판을 1급 시민으로** — `word-break: keep-all`, 행간 1.4~1.7, 12px 하한, 한글 어절을 찢는 영문 우선 폰트 스택, 390px에서 꺾이는 칩.
- **AI Slop을 이름과 좌표로** — S01~S10, 각각 원인이 된 CSS 셀렉터와 수정 힌트를 함께 출력.
- **정직한 점수 계산** — 자동 규칙은 HTML/CSS/DOM에서 실제로 계산하고, 수동·VLM 기준은 `unmeasured`로 표시해 결정형 점수에서 제외합니다. 점수에는 항상 측정 가능한 최대치(`루브릭 v1 기준 59 / 100`)가 함께 표시됩니다.
- **점수로 상쇄할 수 없는 게이트** — 접근성, 핵심 기능, 승인 요소 보존, 실제 렌더링. 게이트가 실패하면 종료 코드 `1`을 반환해 CI에서 차단할 수 있습니다.
- **유료 API 0원** — 정적 분석은 파이썬 표준 라이브러리만 사용, 실제 브라우저 렌더는 선택형 로컬 Playwright.

---

## 설치

```bash
git clone https://github.com/zciop/gaji-critic.git
cd gaji-critic
pip install -e .                 # 의존성 0개 (정적 분석기 + CLI)
pip install -e ".[playwright]"   # 실제 Chromium 렌더(DOM 모드) 추가
pip install -e ".[mcp]"          # 선택: Claude Code / Cursor용 stdio MCP 서버 (mcp>=1.30,<3)
python -m playwright install chromium
pip install -e ".[dev]"          # pytest + ruff
```

> PyPI 등록은 예정되어 있습니다. 그 전까지는 git에서 설치하세요: `pip install git+https://github.com/zciop/gaji-critic.git`

## 한 줄 사용법

```bash
# 390 / 768 / 1280px 실제 브라우저 렌더 + 단독 HTML 시각 리포트
gaji-critic audit examples/sloppy-dashboard/index.html --out report.html --json-out report.json

# 브라우저 없는 정적 분석 (Playwright 없이 어디서든 동작)
gaji-critic audit examples/good-editorial/index.html --static --md-out report.md

# URL 대상, 뷰포트 지정, 브리프 키워드 검사
gaji-critic audit https://example.com --viewports 390,1280 --brief brief.json --out report.html

# 전/후 비교 + 잠금 브랜드 선택자(G3) + 해결/신규 슬롭 차이
gaji-critic compare before.html after.html --lock ".brand-logo,.primary-cta" --json-out compare.json

# 선택: stdio 읽기 전용 MCP 서버 ([mcp] 추가 기능 필요)
gaji-critic-mcp
# 설치 없이: uv run --with mcp --with-editable . python -m gaji_critic.mcp_server
```

### CLI

```text
gaji-critic audit <url_or_file>
    [--viewports 390,768,1280] [--out report.html] [--json-out report.json]
    [--md-out report.md] [--static] [--brief brief.json]
    [--shots-dir DIR] [--no-screenshots]

gaji-critic compare <before> <after>
    [--lock ".brand-logo,.primary-cta"] [--viewports 390,1280]
    [--static] [--json-out compare.json]

gaji-critic rubric [--json]      # 번들 루브릭 요약 / 전체 JSON 출력
gaji-critic --version
```

**모드**

| 모드 | 언제 | 측정 내용 |
| --- | --- | --- |
| `dom` (Playwright가 설치되면 기본) | 요청한 모든 뷰포트에서 헤드리스 Chromium으로 렌더 | 계산된 스타일, 실제 기하(오버플로, 터치 타깃, 칩 줄바꿈), 실제 합성 배경 대비, 콘솔 에러, 겹침 히트 테스트, 폰트 로딩, 빨간 박스 주석 스크린샷 |
| `static` (`--static` 또는 자동 폴백) | 표준 라이브러리만으로 HTML + 내장 CSS 파싱 | 같은 페이지 단위 검출기를 근사 캐스케이드 위에서 실행, 기하 검사는 문서화된 휴리스틱으로 대체 |

**종료 코드** — `audit`: `0` 측정된 게이트 모두 통과 · `1` 필수 게이트 하나 이상 실패 · `2` 사용법/대상 오류.
**종료 코드** — `compare`: `0` G3 통과, 또는 G3가 `unverified`(`--lock` 미지정)이고 새로 실패한 게이트가 없음 · `1` 잠금 선택자가 변했거나 `before` 대비 게이트가 새로 실패함 · `2` 사용법/대상 오류.

---

## 출력 예시

포함된 두 예시에 대한 정적 감사(`--static`, 브라우저 없음):

```text
$ gaji-critic audit examples/good-editorial/index.html --static
gaji-critic 0.2.0 · static mode · examples/good-editorial/index.html
Deterministic score: 59 / 59 (100.0% · grade A+)
Unmeasured (manual/VLM): 41 of 100 rubric points — not scored by the tool
Gates:  G1 PASS  G2 PASS  G3 UNVERIFIED  G4 UNVERIFIED
AI Slop: 0/10 detected (none)
Result: PASS (exit code 0)

$ gaji-critic audit examples/sloppy-dashboard/index.html --static
gaji-critic 0.2.0 · static mode · examples/sloppy-dashboard/index.html
Deterministic score: 12.73 / 59 (21.6% · grade F)
Unmeasured (manual/VLM): 41 of 100 rubric points — not scored by the tool
Gates:  G1 FAIL  G2 FAIL  G3 UNVERIFIED  G4 UNVERIFIED
AI Slop: 10/10 detected (S01, S02, S03, S04, S05, S06, S07, S08, S09, S10)
Result: FAIL (exit code 1)

$ gaji-critic compare examples/sloppy-dashboard/index.html examples/good-editorial/index.html --static
gaji-critic 0.2.0 · compare · static mode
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

실제 Chromium 렌더(`dom` 모드, 390 / 768 / 1280px):

| 예시 | 결정형 점수 | AI Slop | 게이트 | 판정 |
| --- | --- | --- | --- | --- |
| `examples/good-editorial` (깔끔한 한·영 에디토리얼 페이지) | **59 / 59** (100.0% · A+) | 0 / 10 | G1 PASS · G2 PASS · G3 UNVERIFIED · G4 PASS | PASS (exit 0) |
| `examples/sloppy-dashboard` (의도적인 AI 템플릿 대시보드) | **11.73 / 59** (19.9% · F) | 10 / 10 | G1 FAIL · G2 FAIL · G3 UNVERIFIED · G4 PASS | FAIL (exit 1) |

리포트 발췌 (`examples/sloppy-dashboard`, 정적):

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

## 전/후 비교·브랜드 잠금(G3) — `compare` / `compare_ui`

단일 페이지 감사만으로는 수정이 브랜드를 망가뜨렸는지 알 수 없습니다. `gaji-critic compare <before> <after>`는 두 대상을 같은 루브릭으로 감사하고 다음을 더합니다.

- **점수 차이** — `before_score`, `after_score`, `delta` (결정형 점수 **59점** 만점, 나머지 **41점** 수동/VLM 기준은 양쪽 모두 `unmeasured` 유지).
- **슬롭 차이** — `resolved_ids`, `new_ids`, `unchanged_ids`(각 시그널의 이름·심각도·수정 힌트 포함).
- **G3 — 승인 요소 보존** — `--lock`으로 넘긴 선택자(예: `.brand-logo,.primary-cta`)마다 두 문서에서 요소를 찾아 비교합니다.
  - **정적 모드**(`--static`): 태그, 속성(`class`, `href`, `src`, `alt`, `role`, `aria-*`, `style`, `data-*`), 텍스트, 하위 트리 전체(따라서 `<svg>` path나 내부 라벨 변경도 검출).
  - **DOM 모드**(Playwright 설치 시 기본, 기본 뷰포트 390/1280px): 위 항목에 더해 주요 **계산 스타일**(색, 배경, 폰트, 행간, 테두리, radius, shadow, display, opacity, padding 등)과 **기하/박스 차이**(`dx/dy/dw/dh`; 위치 24px 초과 이동 또는 박스 크기가 max(4px, 5%) 초과 변할 때 위반).
  - 예상 못 한 변경이 있으면 정확한 `diffs[]` 근거와 함께 `G3 status: "fail"`. `before`에 없던 선택자는 `unverified`, `after`에서 사라진 잠금 요소는 `missing_after`, 일치 개수가 다르면 `match_count`로 실패합니다.
  - **`--lock`이 없으면 G3는 `unverified` 유지** — 자동 통과시키지 않습니다.
- **게이트 차이** — `gates.regressed`는 `before` 대비 새로 실패한 게이트(`pass → fail`, `unverified → fail`), `gates.improved`는 `fail → pass`.
- **수정 정확성(정직한 결정형 비율)** — `deterministic_fraction = (보존된 잠금 선택자 + 해결된 슬롭) / (잠금 선택자 + 이전 슬롭 + 신규 슬롭)`, 구성 요소를 함께 표시. 사람의 브리프/피드백과 얼마나 맞는지는 **주관적**이므로 `unmeasured`로 남기고, 루브릭의 수동 8점을 자동 부여하지 않습니다.

```bash
gaji-critic compare before.html after.html --lock ".brand-logo,.primary-cta" --json-out compare.json
# Playwright가 있으면 DOM 모드 자동 사용; 브라우저 없는 분석은 --static
gaji-critic compare before.html after.html --lock ".brand-logo" --static
```

---

## MCP 서버 (선택, v0.2)

선택형 `[mcp]` 추가 기능은 **stdio**로 읽기 전용 도구 2개를 제공합니다 — HTTP 리스너 없음, 유료 API 호출 0, 외부 텔레메트리 0. 핵심 설치는 의존성 0개 그대로이며 SDK는 지연 임포트하고 **mcp v2(`MCPServer`)**와 **mcp v1(`FastMCP`)**를 모두 지원합니다(`mcp>=1.30,<3`).

```bash
pip install -e ".[mcp]"
gaji-critic-mcp                      # stdio 서버, 또는 python -m gaji_critic.mcp_server
# 별도 설치 없이:
uv run --with "mcp>=1.30,<3" --with-editable . python -m gaji_critic.mcp_server
```

`mcp.config.example.json`을 `.mcp.json`(Claude Code) 또는 `.cursor/mcp.json`(Cursor)으로 복사해 쓰세요. gaji-critic 체크아웃에서 `uv run --with mcp --with-editable . python -m gaji_critic.mcp_server`를 실행합니다. 전역 설치라면 `"command": "gaji-critic-mcp"`를 쓰면 됩니다.

| 도구 | 인자 | 반환(간결한 구조화 JSON) |
| --- | --- | --- |
| `audit_ui` | `target: str`, `viewports: list[int] = [390, 1280]`, `static: bool = False` | `score`(59점 만점, 등급, 41점 unmeasured), `passed`, 검사 상태/메시지가 담긴 `gates`, CSS 셀렉터·수정 힌트가 담긴 `slop` ID/시그널, `selector_evidence`, `fix_plan` |
| `compare_ui` | `before: str`, `after: str`, `locked_selectors: list[str] = []`, `viewports: list[int] = [390, 1280]`, `static: bool = False` | `before_score` / `after_score` / `delta`, `slop` 해결/신규/유지, `gates` 차이, 선택자별 검사·정확한 `diffs`(위반)가 담긴 `g3`, `edit_accuracy` |

- Playwright Chromium이 있으면 DOM 모드를 사용하고(`pip install -e ".[mcp,playwright]" && python -m playwright install chromium`), 없으면 정적 분석으로 폴백하면서 그 사실을 알려 줍니다.
- 수동/VLM 기준은 `unmeasured`로 보고하며, MCP 도구는 주관적 점수를 지어내지 않습니다.
- 파일 쓰기 없음, 호출자가 명시적으로 넘긴 대상 외의 외부 전송 없음.

---

## 다른 디자인 도구·스킬과의 관계

`gaji-critic`은 UI 생성기가 아니라 **측정 계층**입니다. 화면을 다시 꾸미거나 쓰지 않으며, 디자인 방향·폴리시 도구와 경쟁하지 않습니다.

- **frontend-design**, **impeccable**, **ui-ux-pro-max** 같은 디자인 스킬은 디자인 방향 생성·다듬기, 폴리시 패스, 도메인 UI 패턴 가이드에 집중합니다.
- `gaji-critic`은 그 결과로 나온 HTML/CSS/DOM을 감사합니다. 공개된 결정형 루브릭, 한/영 타이포그래피 검사, 셀렉터가 붙은 AI 슬롭 시그널, 그리고 수정 전/후를 **G3 브랜드 잠금**과 함께 비교해 폴리시 패스가 잠긴 로고나 CTA를 몰래 바꾸지 못하게 합니다.
- 실무 루프: *디자인 도구로 생성/다듬기 → `audit_ui`로 감사 → 제시된 셀렉터 수정 → `compare_ui`로 전/후 비교 → CI에서 종료 코드 `1`로 차단.*
- 제휴나 보증 관계를 의미하지 않습니다. 각 프로젝트는 자체 라이선스와 범위를 유지하며, `gaji-critic`은 중립적으로 동작하고 객관적으로 측정할 수 없는 항목은 `unmeasured`로 보고합니다.

---

## 루브릭 — 100점 (`src/gaji_critic/rubric/v1.json`)

각 영역은 **자동**(결정형, 도구가 채점)과 **수동**(디자이너 또는 VLM 비평가 필요 — `unmeasured`로 보고)으로 나뉩니다.

| # | 영역 | 배점 | 자동 | 수동 (미측정) |
| --- | --- | ---: | ---: | ---: |
| 1 | 시각 완성도 | 15 | 8 | 7 |
| 2 | 독창성 (Anti-Slop) | 12 | 8 | 4 |
| 3 | 브랜드 일관성 | 12 | 6 | 6 |
| 4 | 타이포그래피 (한/영) | 12 | 9 | 3 |
| 5 | 정보구조 (IA) | 10 | 6 | 4 |
| 6 | 사용성 | 10 | 7 | 3 |
| 7 | 의도 부합 | 10 | 4 | 6 |
| 8 | 수정 정확성 | 8 | 0 | 8 |
| 9 | 플랫폼 대응 | 6 | 6 | 0 |
| 10 | 제작 파일 품질 | 5 | 5 | 0 |
| | **합계** | **100** | **59** | **41** |

**자동 규칙** (모두 HTML/CSS/DOM에서 실제로 계산 — 하드코딩된 점수 없음):

| 규칙 | 배점 | 측정 내용 |
| --- | ---: | --- |
| VF-01 이미지 무결성·비율 | 3 | 빈 src·깨진 이미지, 원본 크기 미지정, `object-fit` 없이 왜곡 |
| VF-02 테두리·그림자 중첩 | 3 | 프레임 안의 프레임(카드 안 카드, 3중 테두리) |
| VF-03 섹션 리듬·여백 변화 | 2 | 세로 패딩이 똑같은 섹션 4개 이상 |
| OR-01 상투적 그라데이션·네온 글로우 | 3 | 보라-파랑 그라데이션, 채도 높은 글로우 `box-shadow` |
| OR-02 알약 배지 도배 | 2 | 완전 둥근(반경 ≥100px) 텍스트 배지 3개 이상 |
| OR-03 템플릿형 카드 그리드 반복 | 3 | 동일한 카드 자식 3개 이상이 한 묶음으로 반복 |
| BR-01 팔레트 절제 | 3 | CSS에 서로 다른 유채색 6개 초과 |
| BR-02 도형·폰트 토큰 일관성 | 3 | 반경 3종 초과 또는 폰트 패밀리 3종 초과 혼용 |
| TY-01 한글 `word-break: keep-all` | 3 | 한글 본문에 `keep-all` 누락 |
| TY-02 최소 글자 크기·본문 가독성 | 3 | 12px 미만, 작고 얇은 글씨, 14px 미만 장문 문단 |
| TY-03 행간 리듬 | 2 | 본문 문단 행간이 1.4~1.7 밖 |
| TY-04 폰트 스택·폴백 위생 | 1 | 영문 우선 스택(Arial이 Malgun Gothic보다 앞) |
| IA-01 헤딩 계층 | 2 | h1 정확히 하나, 단계 건너뜀 없음 |
| IA-02 섹션 구조·랜드마크 | 2 | 섹션 2~9개 + header/main/footer |
| IA-03 첫 화면 CTA 경합 | 2 | 히어로 안 CTA 3개 이상 |
| US-01 터치 타깃 ≥ 44px | 2 | 44×44px 미만 상호작용 요소(DOM은 실제 사각형) |
| US-02 가로 오버플로·모바일 대응 | 2 | 390/768px에서 scrollWidth > 뷰포트(실측) · nowrap 행(정적 휴리스틱) |
| US-03 칩·라벨 꺾임 | 2 | 390px에서 칩 텍스트가 2줄 이상(실제 줄 박스) |
| US-04 보조 텍스트 명도 대비 | 1 | 3.0:1 미만(및 AA 기준 미달) |
| IN-01 필수 요소 존재 | 4 | h1 · main · 주 CTA · 푸터/연락처 · `--brief` 키워드 |
| PL-01 반응형 브레이크포인트 | 2 | 좁은 폭(≤1024px) 미디어 쿼리 2개 이상 |
| PL-02 고정폭 레이아웃 넘침 | 2 | 360px 초과 고정폭(정적) · 390/768px 실측 넘침(DOM) |
| PL-03 유동 미디어·그리드 | 2 | 뷰포트 메타, `img { max-width: 100% }`, 줄바꿈/유동 그리드 |
| FQ-01 시맨틱 HTML·랜드마크 | 2 | `lang`, 랜드마크, 클릭되는 div 남발 없음 |
| FQ-02 죽은 CSS·중복 규칙 | 2 | 사용되지 않는 클래스 선택자, 같은 컨텍스트 중복 선언 |
| FQ-03 마크업 위생·페이지 용량 | 1 | 인라인 스타일 남발, 레거시 태그, `<br>` 레이아웃, 150KB 초과 HTML |

### 필수 게이트 (Pass / Fail — 점수로 상쇄 불가)

| 게이트 | 검사 |
| --- | --- |
| **G1 접근성 (WCAG AA)** | 실제 합성 배경 대비 본문 4.5:1(대형 3:1) · `:focus`/`:focus-visible` 스타일 · `img alt` · 폼 라벨 |
| **G2 핵심 기능** | 깨진 이미지 · 빈 `href="#"`/없는 프래그먼트 · 콘솔/페이지 에러(DOM) · 겹침으로 클릭 불가한 버튼(DOM) |
| **G3 승인 요소 보존** | 전/후 비교에서 잠금 로고·컬러·카피 불변 — **`gaji-critic compare` / `compare_ui`로 `--lock` 선택자 검증**; 단일 페이지 `audit`에서는 `unverified` |
| **G4 실제 렌더링** | 390px·1280px 포함 2개 이상 뷰포트에서 Chromium으로 실제 렌더 — 정적 모드에서는 `unverified` |

### AI Slop 시그널 (S01–S10)

| ID | 시그널 | 심각도 | 규칙 |
| --- | --- | --- | --- |
| S01 | 한글 본문에 `word-break: keep-all` 누락 | high | TY-01 |
| S02 | 390px 가로 스크롤·칩/버튼 2줄 꺾임 | high | US-02, US-03, PL-02 |
| S03 | 카드 안 카드·사각 테두리 3중 중첩 | medium | VF-02 |
| S04 | 10~11px 극소형·극얇은 회색 본문 남발 | high | TY-02 |
| S05 | 시스템 폰트 폴백(Arial/Malgun Gothic)으로 깨진 한글 조판 | medium | TY-04 |
| S06 | 보라-파랑 그라데이션 + 둥근 알약 배지 도배 | medium | OR-01, OR-02 |
| S07 | 모든 섹션 패딩·높이가 기계적으로 동일 | medium | VF-03 |
| S08 | 첫 화면(Hero)에 3개 이상 CTA 경합 | medium | IA-03 |
| S09 | 대비 3.0:1 미달의 흐릿한 보조 문구 | high | US-04 |
| S10 | 이미지 비율 왜곡(`object-fit` 누락) | medium | VF-01 |

---

## 코드에 박아 넣은 정직성 원칙

- **가짜 점수 없음.** 모든 감점은 메시지·CSS 셀렉터·(DOM 모드에서는)뷰포트를 담은 `Evidence` 객체에서 나옵니다. 검출이 없으면 규칙은 만점으로 남고, 수동 규칙은 `unmeasured`로 남습니다(0점도 "괜찮다고 가정"도 아님).
- **측정값과 미측정값을 분리.** `score.deterministic_max = 59`, `score.unmeasured_points = 41`, `score.honesty_note`가 커버리지를 명시합니다. 결정형 100%는 "측정 가능한 59점 만점"이라는 뜻이지 100/100 디자인이라는 주장이 아닙니다.
- **정적 휴리스틱은 표기.** `--static`은 기하 검사가 휴리스틱임을 리포트 `notes[]`에 반복해 적습니다.
- **측정 못 한 게이트는 그렇다고 말합니다.** `unverified` ≠ `pass`이며, 리포트는 `failed_gates`와 `unverified_gates`를 따로 나열합니다.
- **수정 정확성(8점)과 잠금 요소 보존(G3)** 은 단일 페이지에서 추측하지 않습니다 — 전/후 쌍이 필요합니다. `gaji-critic compare --lock ...` / `compare_ui`가 결정형 부분(보존 잠금 + 해결 슬롭)을 계산하고, 주관적 피드백 일치는 `unmeasured`로 남깁니다.

## 리포트 형식

- **JSON** (`--json-out`) — `score`, 검사별 근거가 담긴 `gates[]`, `categories[]`, `rules[]`, `slop.signals[]`, `fix_plan[]`, `unmeasured[]`, `evidence[]`, `notes[]`, `screenshots[]`(메타데이터, data URI는 HTML에만).
- **HTML** (`--out`) — 단독 에디토리얼 스타일 시각 리포트: 점수 패널, 게이트 카드, 슬롭 그리드, 영역 막대, 문제 요소에 빨간 박스를 찍은 주석 스크린샷(DOM 모드), 수정 계획, 전체 규칙 상세.
- **Markdown** (`--md-out`) — PR과 터미널을 위한 같은 내용.
- **비교 JSON** (`gaji-critic compare --json-out`) — `before_score` / `after_score` / `delta`, `slop` 해결/신규/유지, `gates` 차이, `diffs`가 담긴 `g3` 검사, `edit_accuracy`, 그리고 `before_summary` / `after_summary`.

## 개발

```bash
pip install -e ".[dev]"
ruff check .
pytest -v
# 선택: DOM 스모크 (Playwright chromium 필요)
python -m playwright install chromium
gaji-critic audit examples/sloppy-dashboard/index.html --json-out /tmp/sloppy.json ; echo "exit=$?"
```

테스트 범위: 루브릭 산술·스키마, 결정형 채점, 게이트 통과/실패, `keep-all`의 CSS 의존성, 대비 계산, 브리프 키워드, CLI JSON/HTML/Markdown 출력과 종료 코드, `compare_ui`(점수 차이, 슬롭 차이, G3 통과/실패/unverified, 게이트 회귀, 수정 정확성 비율, DOM 서명 로직), MCP 서버(도구 스키마, 간결한 출력, 선택형 SDK 빌드 및 실제 stdio 핸드셰이크). CI는 `ruff`, `pytest`(Python 3.11/3.12), 두 예시 감사 스모크, Playwright DOM 스모크 잡을 실행합니다. MCP 테스트는 `mcp`가 설치됐을 때만 실행되고(`uv run --with "mcp>=1.30,<3" --with pytest --with-editable . python -m pytest -q`) 아니면 건너뜁니다.

## 로드맵

- **v0.1** — 루브릭 v1 JSON · 정적 HTML/CSS 분석기 · Playwright DOM 분석기(390/768/1280) · 한/영 타이포 검사 · CLI · Markdown/JSON/HTML 리포트 · CI.
- **v0.2 (이번 배포)** — 잠금 선택자 포함 전/후 비교 `compare` / `compare_ui`(**G3** + 정직한 수정 정확성 요약) · 선택형 읽기 전용 `mcp_server.py`(`audit_ui`, `compare_ui`; mcp v1/v2, stdio) · `mcp.config.example.json` · `frontend-design` / `impeccable` / `ui-ux-pro-max` 동반 사용 안내.
- **v0.3** — 30~50개 라벨링 페이지로 전문가 블라인드 일치도 측정·공개.

## 라이선스

[MIT](LICENSE) © 2026 zciop
