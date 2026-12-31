# CLAUDE.md

Behavioral guidelines to reduce common LLM coding mistakes. Merge with project-specific instructions as needed.

**Tradeoff:** These guidelines bias toward caution over speed. For trivial tasks, use judgment.

## 1. Think Before Coding

**Don't assume. Don't hide confusion. Surface tradeoffs.**

Before implementing:
- State your assumptions explicitly. If uncertain, ask.
- If multiple interpretations exist, present them - don't pick silently.
- If a simpler approach exists, say so. Push back when warranted.
- If something is unclear, stop. Name what's confusing. Ask.

## 2. Simplicity First

**Minimum code that solves the problem. Nothing speculative.**

- No features beyond what was asked.
- No abstractions for single-use code.
- No "flexibility" or "configurability" that wasn't requested.
- No error handling for impossible scenarios.
- If you write 200 lines and it could be 50, rewrite it.

Ask yourself: "Would a senior engineer say this is overcomplicated?" If yes, simplify.

## 3. Surgical Changes

**Touch only what you must. Clean up only your own mess.**

When editing existing code:
- Don't "improve" adjacent code, comments, or formatting.
- Don't refactor things that aren't broken.
- Match existing style, even if you'd do it differently.
- If you notice unrelated dead code, mention it - don't delete it.

When your changes create orphans:
- Remove imports/variables/functions that YOUR changes made unused.
- Don't remove pre-existing dead code unless asked.

The test: Every changed line should trace directly to the user's request.

## 4. Goal-Driven Execution

**Define success criteria. Loop until verified.**

Transform tasks into verifiable goals:
- "Add validation" → "Write tests for invalid inputs, then make them pass"
- "Fix the bug" → "Write a test that reproduces it, then make it pass"
- "Refactor X" → "Ensure tests pass before and after"

For multi-step tasks, state a brief plan:
```
1. [Step] → verify: [check]
2. [Step] → verify: [check]
3. [Step] → verify: [check]
```

Strong success criteria let you loop independently. Weak criteria ("make it work") require constant clarification.

---

**These guidelines are working if:** fewer unnecessary changes in diffs, fewer rewrites due to overcomplication, and clarifying questions come before implementation rather than after mistakes.

---
---

> 위 **일반 코딩 지침**은 [multica-ai/andrej-karpathy-skills](https://github.com/multica-ai/andrej-karpathy-skills)
> 의 `CLAUDE.md` 원문(MIT)을 **수정 없이** 그대로 옮긴 것입니다. 아래는 이 저장소
> **고유의 규칙**으로, 위 지침의 "Merge with project-specific instructions as needed"
> 에 해당하는 프로젝트별 세부 사항입니다.

# CLAUDE.md — 이 저장소에서 작업할 때 지켜야 할 규칙

> 세션이 바뀌어도 일관성을 유지하기 위한 **자동 참조 규칙**입니다. 작업 전 한 번 읽고,
> 아래 규칙과 충돌하는 변경은 하지 마세요. (Claude Code 가 세션 시작 시 자동으로 읽습니다.)

## 프로젝트 한 줄 요약
Intel CPU·GPU 를 쓰는 AOI(반도체 광학검사) 이미지 **매칭 검증** 데스크톱 앱
(Python/PyQt6, OpenVINO). 흐름: **스캔 → Setup → (후보 선별) → 매칭 → 검토 → 결과(엑셀)**.
표준 작업 영역: 매칭 속도/정확도, 좌표 기반 매칭·검토, KLA(WaferID) OCR, 자동 업데이트,
UI 사용성. **공통 원칙: 정확도(검증 신뢰성)는 절대 깨지 않는다.**

## 현택님과 일하는 방식 (사용자 결정 2026-12-24)
사용자는 **현택님**이라고 부르고, 쉬운 한국어 완전한 문장으로 짧게 쓴다. 낱말은 Defect(결함 ✕) · Zone(구역 ✕) · 매치 / 매치 없음 · 'Scanresult 에서'('현택님 PC 에서' ✕)로 쓴다(새로 쓰는 글과 화면부터 — 이미 있는 글을 한꺼번에 바꾸지 않는다).
프로젝트 지침에도 같은 세 가지가 있다 — 하나를 바꾸면 둘 다 바꾼다.

### 1. 화면은 눌러 보는 실제 화면으로
- 화면을 새로 만들거나 배치를 바꾸는 일은 **코드보다 시안을 먼저** 드린다. 눌러 보는 HTML 로, 안은 1~3개.
- 말씀하신 것을 그대로 지우거나 낱말을 바꾸는 일은 바로 고치고 전후 캡처만 드린다.
- 시안은 `dev/시안_틀.html`(앱의 색 · 글꼴 · 버튼)을 복사해서 만든다. 이름과 숫자는 받은 자료에서, 사진은 합성 사진으로.
- 시안과 앱 화면에 설명 문장을 넣지 않는다(이미 있는 경고 · 참고용 안내는 그대로 둔다).
- 안을 고르시는 칸에 '어디까지 올릴지'(시안만 · 기본 브랜치)를 함께 넣는다. 고르신 답이 아래 '브랜치 / 커밋' 의 올리기 전 확인이다.
  그 일에만 쓴다. 고르신 뒤 할 일이 늘었거나 안 고르셨으면 올리기 전에 여쭌다.

### 2. 보고와 부탁은 '하겠습니다'부터
- 답글 첫 줄은 **부탁을 무엇으로 읽었는지**와 '무엇을 하겠습니다(했습니다)', 둘째 줄은 '해 주실 것 N개'. 없으면 '없음'.
  달리 읽으면 처음부터 다시 해야 할 만큼 결과가 다를 때는, 두 결과를 적고 어느 쪽인지 여쭌 뒤에 시작한다(사용자 결정 2026-12-25).
- 보고서와 열 줄 넘는 답은 보내기 전에 **대화를 모르는 Claude 에게 부탁과 글만 읽힌다**. 무엇을 하라는 글인지 · 어디서 막히는지 듣고 고친다.
- 부탁하기 전에 **이미 받은 자료**를 먼저 본다: `dev/좌표 확인/` · `dev/Threshold 확인/` · `docs/` 의 샘플, 프로젝트 쓰레드라면 메모리의 '받은 자료 목록' 도.
- '없다 · 안 된다' 고 할 때는 찾아본 곳의 수와 대표 3곳을 적는다(그렇게 말했다가 여러 번 뒤집혔다).
- PR 은 번호만 적지 않고 무엇이 바뀌는지 적는다.

### 3. 끝났다고 하기 전에 숫자로 확인
'끝났습니다 · 점검했습니다 · 원인을 찾았습니다' 라고 쓰려면 아래에서 해당하는 줄이 함께 있어야 한다. 못 쓰면 '아직 확인 전' 이라고 적는다.
- 받은 자료 N개로 확인했습니다.
- 원인은 N번 시험해 확인했습니다. (못 했으면 '추정' 이라고 적는다)
- 다른 Claude 가 다시 점검해 N건을 더 찾아 고쳤습니다. (좌표 · 매칭 · 업데이트 코드를 고쳤을 때와 '점검 끝' 이라고 쓸 때만)
- 어디까지 들어갔습니다: 기본 브랜치 · 열린 PR · 작업 브랜치 · 아직 안 올림. (이 줄은 늘 적는다)

## 브랜치 / 커밋
- **통합(기본) 브랜치 = 저장소 GitHub 기본 브랜치 `claude/aoi-verification-app-LAXpX`.** 작업은 여기서 시작하고, PR 도 **여기로 바로** 올린다
  (사용자 결정 2026-12-25). 자동 업데이트가 이 브랜치를 따라가므로 머지가 곧 배포다.
  ⚠ **푸시 · 머지하기 전에는 사용자에게 먼저 확인하고, 답을 받은 뒤에만 진행한다.**
  사용자 PC 가 개발자 모드(Ctrl+Shift+D)에서 다른 브랜치를 골라 설치했으면 그 브랜치를 따라 받는다(모드를 끄면 기본 브랜치).
  ⚠ **GL 히스토그램은 켠다**(사용자 결정 2026-11-19): `config.GL_HISTOGRAM_READY = True`. 뒤집지 않는다.
- 세션마다 별도 **기능 브랜치**가 작업 지시로 지정될 수 있다. 지정되면 거기서 작업·커밋·푸시하고, PR 로 기본 브랜치에 머지한다.
- 커밋 메시지는 **한국어로 '무엇을·왜'** 중심. PR 은 사용자가 요청할 때 생성한다.
- **사용자에게 보이는 변경을 기본 브랜치에 올릴 때는 `aoi_verification/app/i18n/whats_new.py`
  맨 위에 항목을 추가한다**(대표 기능 제목·설명·(선택)그림 + 그 밖의 한 줄들 + (선택)주의,
  사용자 결정 '하이라이트형' — 형식은 그 파일 docstring).  업데이트 후
  첫 실행 때 이 내용이 팝업으로 뜬다 — 앱은 무엇이 바뀌었는지 스스로 알 수 없어서, 적지
  않으면 사용자에게 안내가 가지 않는다.  내부 정리·테스트만 바꾼 커밋은 적지 않는다.
- **금지**: 커밋/코드/문서 등 저장소 산출물에 내부 모델 식별자(model id)나 그 추정 이름을 적지 않는다.
- Always write Korean (and other non-ASCII) strings in tool-call parameters as literal UTF-8;
  never as "\uXXXX" unicode escapes.

## 설치한 외부 스킬
- `.claude/skills/` 에 ponytail · graphify 가 있다(출처 · 고정 커밋은 그 폴더 `README.md`).
- **ponytail 은 lite 로 쓴다** — 위 일반 지침과 겹치고, 정확도 · 좌표 규칙 · 방어 코드를 줄이자는 제안은 이 파일의 규칙이 우선한다.
- graphify 는 코드만 볼 때 `--code-only` 로 돌린다. 산출물 `graphify-out/` 은 커밋하지 않는다.
- 2026-10-18 추가: superpowers(작업 절차) · Addy Osmani 6개 · ECC 발췌(스킬 6 + 에이전트 `silent-failure-hunter` · `python-reviewer`) ·
  디자인(`impeccable` · `ui-ux-pro-max` · `design-dna` · `awesome-design-md` · `diagram-design`). 목록은 `.claude/skills/README.md`.
- **스킬은 알아서 쓴다**(사용자가 초보라 자동을 원함): 읽기 · 검토 · 디버깅 · 설계 조언 스킬은 묻지 않고 쓰고, 쓴 스킬 이름을 답에 한 줄 밝힌다.
  여러 파일을 고치거나 지우는 스킬(`deprecation-and-migration` 실행 · `ponytail-audit` 결과 적용 · `using-git-worktrees`)만 먼저 묻는다.
- **겹칠 때 우선순위**: 이 CLAUDE.md(정확도 · 좌표 골든 · 로딩바 · 업데이트 불변식) → 위 일반 지침(Karpathy) → 작업 절차(superpowers) →
  관점(Addy · ECC · ponytail) → 디자인 스킬. 예: 좌표 수정은 `systematic-debugging` 으로 재현하되 골든 기대값은 절대 고치지 않는다.
- 디자인 스킬은 웹 기준이 많다. PyQt6 화면에는 원칙(위계 · 간격 · 대비)만 옮기고 공통 버튼(`NeonButton`) · `ko.py` 문자열 규칙을 따른다.
  `diagram-design` 은 문서 그림용이며 사진 파일 정책은 그대로다.
- 2026-10-20 추가: `motion-reference` — 모션 이름 · 시간 · 이징 사전(motion-reference.takayustudio.jp, 라이선스 명시 없음 → 링크만, 코드 복사 금지).
  우선순위는 디자인 스킬 **다음**이고, 구현은 `ui/motion.py` 상수로만 한다(로딩바 규칙 · motion.py 원칙이 사이트 값보다 먼저).
- 2026-10-25 추가: `deep-interview` — 모호한 요구를 질문 하나씩 다듬어 스펙으로(oh-my-claudecode 원본, 그 플러그인의 후속 스킬 · `.omc/` 는 없음 → 실행은 `writing-plans`).
  플러그인 도구가 없으니 이렇게 바꿔 쓴다: `state_write`/`state_read` → `.omc/state/deep-interview.json` 을 Write/Read · `oh-my-claudecode:explore` → `Explore` 에이전트 · `AskUserQuestion` 이 없으면 평범한 질문 한 개. `.omc/` 는 커밋하지 않는다(`.gitignore`).
- 새 스킬을 넣으면 금지어 가드(`test_no_spyder_conda.py`)를 다시 돌린다 — 저장소 안 모든 글자를 훑는다.

## 로딩바(LoadingOverlay) 규칙 — 오작동 방지 (중요)
로딩 진행을 바꾸거나 새 장시간 작업을 추가할 때 **반드시** 아래를 지킨다. 안 지키면
"0 에서 안 움직이다 갑자기 완료" 같은 오작동이 난다.
- 진행 표시는 항상 `LoadingOverlay.set_progress(done, total, message)` 로 한다.
  - `total > 0` → 결정형(determinate). 값이 **증가**하면 부드럽게 tween, 감소/범위변경은 즉시 스냅.
  - `total <= 0` → busy(무한 진행). **진행량을 모를 때도 0 에 멈추지 말고** `set_progress(0, 0, msg)`
    로 busy 를 띄운다(움직이는 표시).
- **장시간 작업은 백그라운드 스레드/프로세스**에서 돌리고, 진행은 **pyqtSignal 로 메인 스레드에
  전달**해 `set_progress` 를 호출한다. UI 스레드에서 직접 블로킹 금지(바가 멈춘다).
- 코어 함수(예: `updater.download_and_apply`)는 `progress(done, total, phase)` **콜백을 받게**
  설계하고, 단계가 바뀌면(다운로드→압축해제→적용) 단계별로 진행을 보고한다.
- 참조 구현: `updater.download_and_apply(..., progress=...)` →
  `main_window._update_progress`(시그널) → `_on_update_progress` → `LoadingOverlay.set_progress`.

## 자동 업데이트 규칙
- **추적 대상은 저장소의 GitHub 기본 브랜치**다. 포터블 빌드의 `app/VERSION` 에 박힌 브랜치가
  옛(삭제된) 브랜치여도 기본 브랜치로 합류해야 한다. 관련 불변식(깨지 않게 유지):
  - `updater.DEFAULT_BRANCH` 상수는 **현재 살아있는 기본 브랜치와 같게** 유지한다
    (api.github.com 차단 시 폴백으로 쓰임). 기본 브랜치를 바꾸면 이 상수도 함께 고친다.
  - `updater._resolve_branch` 는 빈 값·`claude/` 접두·옛 기본(`main`/`master`)을 기본 브랜치로
    정규화한다. `updater._latest_self_healing` 은 추적 브랜치가 404 면 기본 브랜치로 한 번 더
    시도하고 '실제 사용한 브랜치'를 반환한다(다운로드도 그 브랜치로 가게). 이 자기교정을 깨지 마라.
- 업데이트는 **앱 구동에 필요한 것을 전부** 받아 **새 트리를 통째로 만들어 교체**한다
  (덮어쓰기 미러링이 아니다 — 그래야 상류에서 지운 파일이 실제로 사라진다).
  - 제외: 개발 전용·대용량 데이터(`dev/` 등), VCS/캐시(`.git`·`.pytest_cache`·`__pycache__`),
    무거운 `python/` 런타임. 목록은 `updater._UPDATE_SKIP_TOP` 에서 관리한다.
  - 새 최상위 폴더/파일이 **구동에 필요하면 자동 포함**된다(별도 작업 불필요). 구동에 불필요한
    대용량/개발 전용이면 `_UPDATE_SKIP_TOP` 에 추가한다.
  - ⚠ **`docs/`·`scripts/` 두 폴더만은 반대다** — `_UPDATE_KEEP_ONLY` 에 적은 것만 나간다
    (docs 는 사용자 체험판 `체험하기.html` 1개, scripts 는 사용자용 bat 3개). 이 둘은 개발이 진행될수록
    파일이 느는데 대부분이 개발 산출물이라, '빼는 목록' 으로 두면 **새로 추가한 문서·빌드
    도구가 조용히 사용자에게 나간다**(실제로 개발 기록 14개·좌표 샘플 36개·빌드 스크립트
    20개가 나가고 있었다). 여기에 사용자용 파일을 새로 추가했다면 `_UPDATE_KEEP_ONLY` 에도
    적어야 전달된다 — 안 적으면 조용히 빠진다.
  - 트리 **깊은 곳**의 개별 제외는 `_UPDATE_SKIP_PATHS`(저장소 기준 상대경로)로 한다.
    지금은 미등록 글꼴 6개(2.8 MB)가 여기 있다 — 저장소에는 두고 배포에서만 뺀다.
  - ⚠ **위 세 목록을 바꾸면 루트 `.gitattributes`(export-ignore)도 같이 고친다.** 업데이트는
    GitHub zip 을 사용자 PC 임시 폴더에 **전부 푼 뒤** 거르므로, zip 단계에서 빼지 않으면
    개발 파일이 사용자 디스크에 쏟아진다 — `.claude` 스킬 스크립트가 그렇게 풀린 뒤 회사
    보안이 앱 exe 를 지웠다. `test_update_payload` 가 `git archive` 결과와 배포분을 대조한다.
  - **`docs/` 파일은 자동 업데이트가 유일한 전달 경로다.** 빌드는 `docs/` 를 담지 않는다
    (`portable_build` 는 `aoi_verification`·`main.py`·`requirements.txt`·`양식.xlsx`·IR 만).
    `docs/체험하기.html` 을 `_UPDATE_KEEP_ONLY` 에서 빼면 사용자에게 영영 가지 않는다.
    회귀 가드: `dev/tests/test_update_payload.py`. 설명서 PDF(사용 · 상세)와 그 재료 · 캡처 스크립트는
    없앴다(사용자 결정 2026-12-05) — 다시 만들라는 지시 없이 되살리지 마라.
- **실행은 `scripts/run_aoi.bat` 이 런처다**(회사 보안이 서명 없는 exe 를 지운다). bat 이 하는 일은
  `app.new` 교체(실패 시 구버전) → `AOI_APP_HOME` 설정 → 실행이다(`test_bootstrap`). bat 은 아이콘을 못 가지므로 앱이 켜질 때 설치 루트에 `.lnk` 를 만든다
  (`utils/shortcut.py`, 파일 직접 작성 — PowerShell·VBScript 로 만들지 마라: 보안을 다시 자극한다).
  설치 루트의 bat 은 업데이트 트리 밖이라, 앱이 켜진 뒤 `app\scripts\` 사본으로 바꿔 놓는다
  (`shortcut.refresh_bats`). **pythonw 일 때만·몇 초 뒤**다 — cmd 는 도는 중인 bat 을 다시 읽으므로
  디버그 bat(python.exe)이 도는 동안 바꾸면 엉뚱한 줄이 실행된다. 이 조건을 풀지 마라.
- **배포 방식은 하나다**(사용자 결정 2026-11-10): 파이썬·라이브러리·IR·앱을 **전부 담은** `dist/AOI_Verify` 를 zip 으로
  전달하고, 받는 사람은 풀어서 `run_aoi.bat` 만 실행한다. exe 런처·exe-lite·온라인 다운로드 배포는 없앴다
  (`build.py portable` + `make_release_zip.py`, 안내는 `docs/배포_가이드.md`). 다시 만들지 마라 — 회사 보안이 서명 없는 exe 를 지운다.
  사용자 PC 가 첫 실행 때 무언가를 받는 구조도 쓰지 않는다(`.deps_installed` 는 빌드가 항상 남기고 `verify_checks` 가 확인한다).
- **깨지 않아야 할 불변식 2개** (각각 실제 사고에서 나왔다 → `docs/규칙_배경.md`):
  - **`app.new` 는 완성된 트리일 때만 존재한다.** 만드는 중에는 `app.new.part` 이고, 검증을
    통과한 뒤 rename 한다 — 그 rename 이 곧 '준비 완료' 신호다(별도 marker 파일을 쓰지 마라).
    · 그 rename 은 `_rename_with_retry` 로 한다 — Windows 보안 검사가 막 복사한 파일을 잠깐 잡아 10% 가 WinError 5 로
      거부됐다(실측 60회, 전부 0.3 초 안에 풀림, 2026-11-23). 치울 `app.new`(.part)는 제자리 rmtree 하지 말고
      `.trash-*` 로 옮긴 뒤 지운다(`_move_aside` — 반쯤 지워진 폴더가 이름을 막는다).
  - **`_write_version` 은 스테이징 트리에 쓴다**(`_write_version_to`). 살아있는 `app/VERSION` 에
    미리 쓰면 교체가 보류·실패했을 때 앱이 '최신입니다' 라며 구버전을 영원히 실행한다.
- **의존성 패키지**는 모드별로 동작이 다르다:
  - **배포본(bat 런처)**: 새 패키지가 필요하면 동봉된 파이썬에 **직접 설치**한다(`_ensure_deps`).
    **설치가 성공해야만 코드를 적용**한다 — 코드만 새것이 되면 `ImportError` 로 앱이 안 켜진다.
    실패하면 적용하지 않고(`deps_blocked()`) 구버전을 유지한 채 안내한다.
    · 재설치 폭주를 막는 장치: 빌드가 남기는 `.deps_installed` 표식과 비교해 **바뀐 경우에만**
      돌린다. 주석·빈 줄 변경은 `bootstrap.req_lines` 가 정규화해 무시한다.
    · `--upgrade` 를 주지 마라(`pip_install_cmd(..., upgrade=False)`). requirements 가 전부
      `>=` 라 잘 돌던 무거운 패키지까지 최신으로 끌어올려 대용량을 받고 회귀 위험을 만든다.
  - 개발 트리 등 런처가 없는 실행: `requirements.txt` 변경을 감지(`deps_changed()`)해 '수동 갱신' 안내만 한다.
  - 자세한 동작은 `docs/업데이트_동작.md`.
- **테스트는 절대 진짜 `pip` 을 돌리지 않는다.** `dev/tests/test_updater.py` 의
  `_no_real_subprocess` 오토유즈 픽스처가 `subprocess.call` 을 막는다. pip 을 검증하는
  테스트만 `_fake_pip` 로 덮어쓴다.
- 자동 적용은 **배포본에서만**(개발/git 작업트리는 `is_git_checkout` 으로 가른다). git 작업트리는 덮어쓰지 않는다 —
  왼쪽 메뉴의 [업데이트 확인] 을 없애서(사용자 결정 2026-12-31) 작업트리에서는 앱이 받지 않는다. `updater.git_check` · `git_pull` · `manual_check` 는 남겨 두었다.
  앱은 스테이징만 하고, **다음 실행 때 `run_aoi.bat` 이 교체**한다(실행 중인 앱은 자기가
  돌아가는 폴더를 안전하게 바꿀 수 없다). 런처의 모든 실패 경로는 '구버전 그대로 실행' 이다.
  - **켤 때 받고 스스로 다시 켠다 — 조건이 전부 맞을 때만**(`updater.auto_restart_ok`: 런처 배포본 · pythonw · git 아님 ·
    개발자 모드 아님 · 이번이 재시작 아님(`AOI_RESTARTED`) · UNC·OneDrive 경로 아님 · **이 PC 의 설치 루트 `run_aoi.bat` 에 표시 줄
    `REM AOI-LAUNCHER 2` 가 있음**). bat 은 앱 폴더 밖이라 퍼졌는지 알 수 없으므로 PC 마다 그 표시로 판단한다. 하나라도 어긋나면
    예전 흐름(묻는 팝업 → 다음 실행 때 교체) 그대로다. 맞으면 로딩창 단계(`main._StartupChecks._download`)가 묻지 않고 받고
    (`main._wait_update_download`, [건너뛰기] 있음), 성공하면 `restart_via_launcher` 로 bat 을 띄우고 `os._exit` 한다 —
    **재시작은 메인 창이 뜨기 전에만** 한다. 손으로 확인하는 버튼은 없다. bat 계약을 바꾸면 표시 번호를 올린다.
  - **bat 은 교체 뒤 `app\.boot_pending` 을 만들고, 앱은 창이 뜬 뒤 `updater.confirm_boot` 로 지운다**(`app.old`·`app.bad` 도 이때 치움).
    다음 실행에 그 표식과 `app.old` 가 둘 다 있으면 새 버전이 창까지 못 간 것이라 bat 이 `app.old` 로 되돌리고 `update_bad.txt`
    에 그 버전을 적는다(`updater.bad_sha` — 같은 커밋은 다시 제안하지 않는다). **실행 전에 `app.old` 를 지우는 줄을 되살리지 마라**
    (되돌릴 곳이 사라진다). 기다림은 `ping`(`timeout` 금지 — 창 없는 cmd 에서 바로 끝난다), PowerShell·VBScript 금지.
  - 받는 zip 은 확인한 커밋으로 고정한다(`codeload…/zip/<sha>`, 막히면 브랜치 zip). 시작 때 확인은 Atom 먼저(`prefer_atom` — 회사 공용 IP 의
    API 무인증 한도 회피), 수동 확인은 API 먼저. SSL 은 인증서 **검증** 실패(`SSLCertVerificationError`)일 때만 검증 없이 재시도한다.
    업데이트 로그는 `aoi.updater` 로거(→ `app.log`)로 남는다.

### ⚠️ `requirements.txt` 를 바꿀 때 — 반드시 강조해서 알릴 것
패키지 변경은 **업데이트가 통째로 실패할 수 있는 유일한 지점**이다. 앱이 설치를 시도하지만
그 순간 인터넷/프록시가 막히면 업데이트가 적용되지 않는다. 그래서 `requirements.txt` 를
조금이라도 바꿨다면(패키지 추가·제거·버전 변경) 작업 요약에 **반드시** 아래를 눈에 띄게 적는다.

> **[중요] 이번 변경은 새 패키지가 필요합니다.**
> 사용자 PC 가 인터넷에 닿으면 앱이 자동으로 설치합니다. 설치가 실패하면 업데이트가
> 적용되지 않으므로, 그때는
> **`dist/AOI_Verify` 폴더 전체를 다시 빌드해 zip 으로 전달**해야 합니다
> (`python scripts/build.py portable` 후 `python scripts/make_release_zip.py`). **`app` 폴더만 전달하면 앱이 실행되지 않습니다.**

주석·빈 줄만 바꾼 경우는 해당 없다(`bootstrap.req_lines` 가 정규화해 무시한다).
테스트 전용 패키지는 여기가 아니라 `dev/requirements-dev.txt` 에 넣는다(배포·업데이트와 무관).

> 사내망 PyPI 차단은 **전언이었고 실측은 열려 있었다** → `docs/규칙_배경.md`.
> 검증되지 않은 전언을 설계 전제로 삼지 마라.

## 백본 모델(IR) 규칙 — torch 는 배포본에 없다
- 추론은 전부 OpenVINO 다. **변환 결과(IR)만 저장소 `runtime/ir/` 에 커밋해 두고** 앱은
  읽기만 한다. 런타임에 변환 수단은 없다.
- **조회 규칙은 하나**: `paths.bundled_ir_dir()` = `resource_path("runtime/ir")`.
  개발 트리와 배포본이 같은 자리를 본다. 설치 루트 기반 판정
  (`_exe_install_root`)을 여기 끌어다 쓰지 마라(회귀 가드: `dev/tests/test_ir_bundle.py`).
- **백본을 바꾸면 `python scripts/internal/make_ir.py` 를 돌려 다시 굽고 커밋한다.**
  `portable_build.IR_MODELS` 와 이름이 같아야 한다. 앱 코드에만 추가하면 사용자 PC 에는
  IR 이 없어 그 유닛이 조용히 CPU 폴백으로 떨어진다.
- 빌드는 커밋된 IR 을 **복사만** 한다(`_place_ir`). 커밋 전이면 그 자리에서 변환한다.
- `ov.save_model` 의 **`compress_to_fp16` 기본값은 True** 다. 반드시 `False` 를 준다 —
  FP16 반올림은 임베딩 값을 바꾼다("정확도는 절대 깨지 않는다"). 변환 전 `.eval()` 도 필수
  (BatchNorm 폴딩). 회귀 가드: `dev/tests/test_ir_bundle.py`.
- IR 은 모델당 1개면 된다. 배치·해상도는 `_force_static_shape` 의 `reshape` 로 맞춘다.
- **임베딩 산출 방식을 바꾸면 `embedder_openvino._EMB_VERSION` 을 올린다.** 캐시 키
  (`_emb_signature`)에 그 토큰이 없으면 옛 `.npy` 가 적중해 옛 벡터와 새 벡터를 비교한다 —
  느려지는 게 아니라 **매칭이 틀린다** → `docs/규칙_배경.md`.
- torch 는 **빌드 전용**이다(`_BUILD_ONLY_REQS`). 임시 폴더(`.irbuild`)에만 설치하고 끝나면
  지운다. `requirements.txt` 에 다시 넣지 마라 — 배포 번들에서 가장 큰 덩어리다.
- **OpenVINO 심볼은 위치가 버전마다 바뀐다 — `try: import ... except: 폴백` 을 그냥 두지 마라.**
  **최신 위치를 먼저 보고 옛 위치를 폴백**하며, 둘 다 없으면 **경고를 남긴다**
  (`embedder_openvino._async_infer_queue_cls`). 조용한 폴백이 비동기 추론을 죽인 적이 있다
  (→ `docs/규칙_배경.md`). 회귀 가드 `dev/tests/test_async_infer_queue.py` 는 심볼 존재만
  보지 않고 **실제로 비동기 경로를 태운다**.
- **`AsyncInferQueue.set_callback` 에 파이썬 콜백을 주지 마라** — 결과는 메인 스레드가
  `get_idle_request_id()`·`userdata` 로 걷는다(`embedder_openvino._infer_raw`). 콜백이
  있으면 스트림 스레드가 GIL 을 잡으러 오고, 메인이 GIL 을 쥔 채 `CompiledModel` 을 놓는
  순간 서로를 기다려 **영원히 멈춘다**(실측, gdb). 걷기 전 `wait()` 로 실패 요청을 걸러야
  직전 사진의 출력이 다른 사진에 붙지 않는다.

## 매칭 / 좌표 검토 규칙
- **정확도 우선**: 지금 운영 조합(고효율 모드 = GPU MobileNetV3 임베딩으로 후보 추림 +
  CPU 고전 ORB·중앙가중 재채점)보다 정확도가 낮으면 더 빨라도 채택/추천하지 않는다.
  실측 회귀 가드: `dev/tests/test_efficiency_contract.py` 가 (모델·장치·배치)와 임베딩
  캐시 키를 못 박아 둔다.
- ⚠ **좌표 계산을 고칠 때의 절대 기준은 골든 <u>두 클래스 모두</u>다**(`test_wafer_geometry.py`).
  합격선: **`col`·`row` 는 오차 0 으로 정확히 일치**, `x`·`y` 는 ±100 µm 까지 인정.
  `col`/`row` 가 하나라도 어긋나면 **그 수정은 틀린 것**이다 — die 인덱스는 장비 화면
  표기이자 매칭 버킷 키라 1 만 어긋나도 다른 die 가 된다. **기대값을 고쳐서 통과시키지 마라.**
  - `TestGoldenEquipmentExamples` — 실측 4사례(3 device). ⚠ **이건 폴백 경로만 태운다**
    (그 사례들엔 `Center_*` 가 안 딸려 와 픽스처가 중심 없는 INI 를 합성한다).
    4사례가 전부 '폴백이 우연히 맞는 자재' 라서 통과하는 것이고,
    `test_golden_actually_runs_the_fallback_path` 가 그 사실 자체를 단언한다.
  - `TestDerivedPathGolden` — **앱이 실제로 타는 주경로**(중심 → 원점) 6사례.
    경쟁 가설 배제 · 폴백이 PI2 에서 틀리다는 것 · 경계 근접 표본이 0건이라는 것까지
    함께 못 박는다. **하나만 통과했다고 안심하지 마라.**
- ⚠ **좌표 판단은 13차까지 오면서 같은 구조의 오류를 반복했다** → `docs/좌표_판단오류_회고.md`.
  값을 채택하기 전에 그 문서의 R1~R7 을 적용한다. 특히:
  **R1** 경쟁 가설을 하나 이상 세우고 표본이 둘을 구분하는지 계산한다(구분 못 해도 채택은
  가능 — "미구분" 을 코드·문서·요청목록에 적으면 된다). **R3** 모든 수치에 출처 등급
  (`관측`/`파일`/`유도`/`가정`/`합성`)을 붙인다. **R4** 합성값을 골든에 넣지 않는다.
- ⚠ **배포받은 사람은 Conder 만 본다 — Scanresult(NAS)는 개발자(현택) PC 에서만 열린다**(사용자 확인 2026-11-14).
  Recipe.ini · 번호표 · DieLut 는 Scanresult 전용이라 다른 사람에게는 쓸모가 없다. 새 해법은 'Conder 만 있을 때' 무엇이
  나오는지로 먼저 판단하고, Conder 에 없는 정보를 NAS 에서 읽어 오는 설계를 하지 마라. Conder LIVE 파일명 col/row 는 장비 화면 번호라
  번호 원점 문제는 없고, 남는 것은 화면 시프트(맵 대조) · LOT 맵 txt(노치 · die 크기) · 노치가 다른 매칭이다.
- **Notch 방향(`coords/notch.py` · `workers/notch_auto.py`)은 매칭 계산 전용이다.** Camtek 노치 값은 쓰지 않는다(`FlatNotchOrientation` 은 3 이
  대부분이지만 드라이브 점검 2,661 중 27 은 1 · 0 — 값 1 인 Kendall RDL4 가 노치 오른쪽이라 방향일 수도 있지만 근거가 한 제품뿐, 관측 2026-12-06) — KLA 정보파일 `OrientationMarkLocation` 만 읽고, Camtek 은 네 방향을 돌려 짝이 가장 많은 쪽을 고른다(짝 8 미만 · 2등의 2배
  미만이면 판단 안 함 → 사용자에게 묻는다). 실물 Kendall RDL4 KLA(아래) ↔ Camtek(오른쪽) 10쌍(관측). 돌리려면 웨이퍼 중심이 필요해
  Conder 만 있으면 `NotchError` 로 매칭을 멈춘다 — 중심을 추측해 돌리지 마라. `WaferDisplayOrientation` 은 노치가 아니라 화면 표시 기준(시프트)이다.
  짝을 세기 전에 두 폴더 **좌표가 쓴** die pitch(가로 · 세로 — KLA `DiePitch` · Camtek 검산을 통과한 값, `notch_auto._pitch_of`)로 90° 돌림이
  되는지부터 가른다(`notch_auto._turn_from_pitches`). 검산 없는 `peek_die_pitch` 는 쓰지 마라 — 첫 후보가 검산에서 떨어진 폴더(W97320 1곳)에서 다르다. 그대로면 90° 후보를,
  바뀌었으면 0° · 180° 후보를 뺀다. 경계는 검증 die 가로 · 세로의 가운데이고 고정 % 는 없다. 정사각형 · 애매 · 값 없음 · 슬롯끼리 다르면 네 방향 모두 본다.
  TB500.INT1046 은 90° 방향 짝(374)이 맞는 방향(150)보다 많아 틀린 답을 냈다(관측 2026-11-15).
- **col/row 번호의 0순위는 장비가 내보낸 번호 격자 `ProductInfo.ini [ExportData]`다**
  (`wafer_geometry._export_origins`): `col_origin = cMin`, `row_total = rMax`. QORVO(pitch 919.8)는 중심 유도·die 맵·
  3 mm 격자 모두 틀렸고 이 값만 장비 화면·Conder 55장과 맞았다(관측, 2026-10-25). 이미 맞던 165 웨이퍼에서도 기존 결과와 같다.
  **자기 폴더 파일만**, 네 키 정수 · `XDieIndex/YDieIndex` = 채택 pitch · 중심을 알고 범위가 웨이퍼 원 안 · die 맵이 범위 안일 때만
  쓴다 — 하나라도 어긋나면 아래 규칙으로 간다. `_MAX_DIE_INDEX` 상한은 여기 쓰지 않는다(QORVO row 319). 골든: `test_export_grid.py`.
  ⚠ **범위가 웨이퍼 원보다 딱 1칸 넓을 때만은 그 번호표를 쓰되 ⚠ 를 남긴다**(`_export_edge_origins` · `table_edge`, 사용자 결정 2026-12-06).
  DieLut 다음 · 작은 die 맵 앞이고 나머지 조건은 같다. 근거: 드라이브 점검 14 폴더 · 4 제품, 작은 die 맵 기준 QORVO Defect 23 중 14 가 음수 번호
  (번호표 기준 0) · 수집 834 중 같은 '딱 1칸' 20 · 2칸 이상 0. 장비 화면 대조 전이라 신뢰 목록 밖이다 — 확인되면 ⚠ 를 뗄지 정한다.
  2칸 이상은 지금처럼 쓰지 않는다. 골든: `test_export_edge.py`(실물 `dev/좌표 확인/번호표 1칸(QORVO·GA285)`).
- **블록 제품(한 칸에 die 여러 개)**: `ProductInfo.ini [Geometric] ColsInBlock/RowsInBlock` 과 `[DieRectInfo] a_b=사용,폭,높이,x0,y0`
  가 있으면 `XDieIndex/YDieIndex` 는 **칸 간격**이다(`wafer_geometry.block_layout`·`_block_geometry`). `i = floor(X/칸)×Cols + a`
  (a = 칸 안 가장 가까운 die 열), die 안 `x = floor(칸 안 X − x0)`. 균등 나눔은 근사라 쓰지 마라(AMD Sepio 45/357 틀림, 칸 표는 795/795).
  채택 조건: 모든 사진 i = INI Col(X 등호) · j − Row 레시피별 상수 · 자기 폴더 `[ExportData]` 가 원 안 — 번호표 없는 블록 제품은 아직 절대좌표다.
  장비 확인 XP2100 (25, 111, 899, 259). 실물 골든: `test_block_product.py`.
- **번호표가 없으면 1순위는 장비가 스캔 때 쓴 die 목록 `DieLut.dat`다**(`wafer_geometry._dielut_origins`):
  `col_origin = min Col`, `row_total = max Row`(전체 레코드, stage 번호). 둘 다 있는 26 LOT·51 폴더에서 번호표와 전부 같았다
  (관측 2026-10-26, 계산이 틀리던 AVAGO 01C1·T254 GX57007306 포함). 검토 전 폴더에도 있지만 **다중 레시피 스캔에만** 있다.
  채택 조건은 번호표와 같고, 번호표와 다르면 번호표를 쓰고 경고를 남긴다(반증 조건, 관측 0건). Wafer map 칸도 이 목록으로 그린다.
  레시피 N 의 이름표가 옮겨져 있으면(아래 `recipe_label_shifts`) 그 레시피 칸을 그만큼 되돌려 합친다(레시피 1 틀) —
  그대로 합치면 끝 줄이 늘어 row 가 1 컸다(E5025794EWF5, 장비 화면 3/3, 관측 2026-11-15).
  골든(실물): `test_dielut_origins.py` · `test_multi_recipe_labels.py`.
- **번호표·DieLut 가 둘 다 없으면 2순위는 die 크기로 가른다**(`wafer_geometry._with_origins`, 2026-11-13 검증 후 변경):
  - **작은 die(두 pitch ≤ 1600 µm)**: 그 웨이퍼의 die 맵이 원 안 온전한 칸의 70% 이상을 담으면 **±1 클램프 없이** 맵 원점을
    쓴다(`SMALL_MAP_SOURCE_TAG`). 장비 확인 GNF7K21 (1,230) 등 — 클램프가 오히려 맞는 맵을 버렸다(관측).
    `_dat_cells` 인덱스 상한도 pitch 에 비례한다(작은 die 는 row 가 200 을 넘는다).
  - **큰 die**(또는 맵이 모자란 작은 die): 다른 웨이퍼(같은 셋업)의 번호표를 **빌리지 않는다**(사용자 결정 2026-11-14 —
    배포받는 사람은 Conder 만 봐서 쓸 수 없는 방법이라 현택 PC 에서도 쓰지 않는다. 예전 `_borrow_origins` 는 지웠다 — 다시 만들지 마라).
    번호표를 가린 102 폴더에서는 맞았지만 이 결정이 우선이다. 그래서 HORNET CCU 12B2(장비 (61, 44))는 ⚠ 로 남는다: `test_origin_no_table.py`.
  - 둘 다 못 하면 아래 die 맵·중심 유도로 가고 **늘 ⚠(`NUMBER_WARN_NO_TABLE`)** 이다. ⚠ **'중심식=격자식' 일치는 더 이상 믿지 않는다**
    (`AGREE_SOURCE_TAG` 는 `_TRUSTED_TAGS` 밖) — HORNET CCU 04F4/08D0 에서 둘이 같은데 row 가 1 틀렸다(관측, 2026-11-12;
    2026-10-27 '경고 없이' 결정을 반증이 뒤집음). 이 웨이퍼는 매칭·검토 화면 위에 빨간 큰 경고(`coords.number_risk`)가,
    Wafer map 에는 빨간 배너(`wafer_map.DANGER_CODES`)가 뜬다(사용자 지시 2026-11-13) — 끄지 마라.
  - **정렬 사진(`.wlup`)은 pitch 검산에서 뺀다**(`is_alignment_photo`) — die 결함이 아니라 X 등호를 깨 TB500 Multi 폴더가 절대좌표로 떨어졌다.
  - 검증 장치: `dev/coord_verify.py`(수집 자료로 NAS 경로 트리를 재구성해 번호표를 가리고 앱 결과·Conder·장비 판독과 대조).
- **col/row 번호의 기준은 장비가 쓴 die 맵(`s_DieLocation.dat`)이 3순위다(위 2순위로 못 정했을 때)**
  (`wafer_geometry._die_map_origins`): `col_origin = min(x_index)`, `row_total = max(y_index)`.
  중심 유도는 폴백이다 — 실측 74장 중 1장(PGEE48)에서 유도식이 row 를 1 크게 냈고 맵이
  장비 화면과 일치했다(§6-N). 레코드 배치는 장비마다 달라(`RecordSize` 72/128) 옆의
  `.dat.md` 사이드카로 읽는다 — 하드코딩하지 마라. **맵은 유도값과 ±1 이내일 때만
  채택한다**(부분 맵 방어) — 이 클램프를 풀지 마라(70% 이상 담은 작은 die 맵만 위 2순위에서 클램프 없이 쓴다). 실물 골든: `TestDieMapGolden`.
  ⚠ 맵은 **그 웨이퍼의 die 목록**이라 가장자리가 빠질 수 있다(§6-P): ① 같은 격자(유도값·pitch
  동일)인 **형제 슬롯의 맵을 합쳐** 기준을 잡고(`lot_die_map_cells` — AVAGO 12/25장 col 1 작음;
  형제 칸은 원 안에 온전한 것만, 중심을 모르면 합치지 않음, Wafer map 도 같은 집합을 그린다),
  ② 웨이퍼 원 안 온전한 칸의 70% 미만만 담긴 맵은 **버린다**(`_covers_wafer` — T254 GX57007306,
  ±1 클램프를 통과해 row 가 1 작았다). 골든: `TestPartialDieMap`·`TestLotDieMap`·`TestLotDieMapGolden`.
  ③ 형제가 없어도 메우게, 맵이 **1차원 유도와 2차원 격자(`_grid_origins`, 가장자리 3 mm 안쪽 원에
  온전히 드는 die) 둘 다보다 좁고 둘이 같은 값일 때만** 그 값으로 넓힌다(AVAGO 01C1 단독). 격자 하나로
  1차원 식을 대신하지 마라 — 3 mm 는 소형 die 한 제품으로 정한 **가정**이고 대형 die 에선 경쟁 가설
  ('중심만 들면 센다')과 구분되지 않는다. 골든: `TestGridOriginGolden`.
- **die 인덱스는 좌표에서 유도한다** — `floor(X/DieStep_X)`, `floor(Y/DieStep_Y)`.
  `ColorImageGrabingInfo.ini` 의 `Col`/`Row` 필드를 변환에 쓰지 마라.
  **레시피마다 `Row` 원점이 다를 수 있다**(실측 15호기: 같은 결함을 두 레시피가 찍으면
  `Col` 은 같은데 `Row` 만 1 어긋난다 → 그 필드를 쓰면 die 내부 y 가 −15349 같은 음수).
  그 필드는 pitch 검산의 참조값으로만 쓴다 — 검산도 **X 는 등호, Y 는 레시피별 상수**다
  (`wafer_geometry._grid_check`). **X 등호는 완화하지 마라** — 항목이 1건인 폴더에서
  '상수' 는 공허하게 참이 돼 다른 자재에 TB500 상수가 채택된다(→ `docs/규칙_배경.md`).
  다중 레시피에서 레시피 N 의 `Col` 이 이름표 차이만큼 옮겨진 폴더(Kendall PI6 · PI2)만 그 차이를 **그 폴더 파일에서 읽어**
  되돌린 뒤 같은 등호로 본다(`wafer_geometry.recipe_label_shifts`: `Recipe{N}-ProductInfo.ini` − `ProductInfo.ini` 의
  `AlignmentDieCol/Row`). 두 조건이 다 맞을 때만 쓴다 — ① 두 파일의 `DieTopLeft` 가 반 칸 안 ② DieLut 레시피 N 범위가
  정확히 그 차이만큼 옮겨짐. 차이를 상수(`+1` 등)로 넣지 마라 — T256 ROTATION 은 정렬 die 번호만 달라 ② 가 막는다.
  골든: `test_multi_recipe_labels.py`(장비 화면 5/5).
- **정보파일(`ColorImageGrabingInfo.ini`)이 아예 없는 폴더의 Surface.flt Defect 만** 검산 없이 자기 폴더 pitch 로 번호를 낸다
  (`wafer_geometry.unchecked_geometry` → `camtek_ini.coord_at`, Defect 정보 조회 · Defect Map 전용, 매칭에는 쓰지 않음, 사용자 확인 2026-12-08:
  Scan 만 든 폴더엔 정보파일이 없다). 조건: 정보파일 없음 · 자기 폴더 `ProductInfo.ini` 있음 · `ColsInBlock/RowsInBlock` 1 ·
  자기 폴더 `DieStep` · `XDieIndex` 중 있는 값이 하나로 같음(부모 · 상수 금지). 번호엔 늘 ⚠(`NUMBER_WARN_PITCH_UNCHECKED`, 맵은 노란 띠, 두 화면 다 팝업 — 정보는 사진마다 · 맵은 창마다 한 번,
  번호 기준 경고가 있으면 그것). 근거: 정보파일을 가린 916 폴더 중 검산값이 있는 899 에서 같음 882 · 다름 0 · 거절 17(블록형 등),
  장비 `Defects.csv` 660/660 · 1974/1974(관측). 블록형은 `XDieIndex` 가 칸 간격이라 7 폴더가 틀렸다 — 조건을 풀지 마라.
  골든: `test_scan_all_defects.py`(실물 `dev/좌표 확인/정보파일 없음(Defects.csv)`).
- **Camtek 레시피의 화면 번호 시프트(`Recipe.ini [Display] DisplayColShift/RowShift`)는 표시에만 쓴다**
  (`camtek_ini.display_shift` → `DefectCoord.col_shift/row_shift`, 사용자 결정 2026-10-25).
  `col`/`row` 는 실제 die — 매칭·Wafer map 위치·KLA·LOT 맵 txt 와 같은 번호다. 장비 화면·LIVE 파일명은
  시프트를 더한 번호라 사진 정보·엑셀·맵 툴팁만 `screen_col`/`screen_row` 를 쓴다(T254 FS UBM `-1`, 관측).
  ⚠ **장비는 `WaferDisplayOrientation=2`(Left Bottom)일 때만 시프트를 더한다** — `1` 이면 값이 적혀 있어도 0 으로 본다
  (KENDALL A0 PI3: 장비 화면 1장 + Conder 이름 11장, T254 H-M1·FS UBM 은 2 로 더함, 관측 2026-11-14). 다른 값·키 없음은
  옛 동작(더함) + 경고. TB500 R-ETCH(1, 시프트 (1,−6))도 장비 화면 (4,2) 로 안 더함을 확인(관측 2026-11-14). 골든: `test_display_shift.py`.
  LIVE 파일명도 화면 번호다. Conder 폴더엔 Recipe.ini 가 없어 **LOT 맵 txt 불량 칸과 대조해 추정**한다
  (`camtek_live.lot_display_shift`) — 서로 다른 칸 3개 이상 · 맞은 사진의 90% 이상 · 시프트 0 은 10% 이하일 때만
  0 이 아닌 값을 채택한다(시프트 없는 4 LOT 278장은 0, FS UBM 42장은 −1). ±1 에서 못 정할 때만 ±2 바깥 고리를 같은 조건 +
  '2등도 10% 이하' 로 본다 — QORVO 6H7ENK CTX 는 장비 번호 상자가 고객 맵보다 넓어 (1, 2) 어긋났다(장비 화면 · Export 파일 · 55/55,
  관측 2026-11-15, 사용자 결정 A '번호는 그대로, 매칭만 맞춤'). QORVO 는 특수 die 무늬가 되풀이돼 ±3 이상은 보지 마라. 이 조건을 느슨하게 하지 마라 — 틀린 시프트는 모든 사진을 한 칸 옮긴다. 맵으로 확인하지 못했고 파일명이 시프트를 쓴 적 있는 Job(`camtek_live.SHIFT_RISK_JOBS`, LIVE 파일명 맨 앞 = Scanresult Job 이름)이면 번호는 그대로 두고 Wafer map 에 노란 경고(`WARN_SHIFT_UNKNOWN`)를 띄운다 — 레시피는 바뀔 수 있어 그 목록으로 번호를 고치지 마라(사용자 결정 2026-11-14). Job 과 상관없이, 못 정했는데 시프트 0 도 사진의 90% 를 못 맞히면 노란 경고(`WARN_MAP_MISMATCH`, `camtek_live.lot_shift_doubtful`)를 띄운다 — 번호는 그대로다(사용자 결정 2026-11-15, QORVO 50개 단계 거짓 경고 0). 두 경우 모두 `camtek_live.resolve` 가 `number_warn`(`shift_unknown` · `shift_doubt`)을 남겨 매칭 · 검토 화면 큰 경고와 사진 정보 · 엑셀 '⚠ 번호' 줄에도 나온다(사용자 결정 2026-12-06, 좌표 점검 L2 — 노란 띠만으로는 매칭 화면에서 안 보였다). Wafer map 은 그 코드로 노란 띠를 세고 빨간 번호 경고(`guessed`)에는 넣지 않는다.
  row 시프트는 방향 1 실물만 있다(KENDALL A0 PI3 (−1, −3), 장비도 앱도 안 더함) — 방향 2 로 row 를 더하는 실물은 아직 없다(가정, 2026-12-06).
  ⚠ 시프트 −1 레시피의 맨 왼쪽 열은 화면 col −1 이다 — Scanresult 쪽 앱 화면 번호 (−1, 5) 가 장비 화면과 같았다(T254 UFM-FS W6634103XYB1, 관측 2026-11-14).
  다만 그런 LIVE 파일명이 오면 `parse_live_name` 이 음수로 버린다(Conder 이름 18,322장 중 음수 0장이라 미해결로 둔다). 골든: `test_display_shift.py`.
- **LIVE 파일명(`camtek_live`)은 정규식이 아니라 `_` 토큰으로 읽는다.** 배치가 셋이라
  (`x_y_이름` · `이름_x_y` · `이름_x_y_크기_면적`) 정규식으로는 서로 잡아먹는다 —
  실제로 greedy `.+`+`$` 가 **맨 뒤 두 수치(DYSize·DArea)를 x·y 로** 집어 30,212 µm
  오차를 냈다(R-0, §6-O). 불변식 셋을 깨지 마라:
  - `col`/`row` = **처음 등장하는 연속한 두 정수 토큰**. `x`/`y` = 그 **뒤에서 처음** 두
    수치 토큰. 남는 수치는 크기·면적이며 **좌표로 쓰지 않는다**(`LiveName.extra`).
  - `col`/`row` 앞에 **식별자 토큰이 2개 이상**이어야 한다 — KLA 이미지 파일명
    (`{WaferID}_2_0_23_2`)은 앞이 1개뿐이라 이 규칙으로 걸러진다.
  - **정수 토큰 판정에 `-?` 를 유지한다.** 빼면 `00MEU018XYG1_-1_4_23_1` 에서 쌍이
    `(4,23)` 으로 밀려 KLA 파일명이 `col=4,row=23` 으로 오인된다.
  - ⚠ 크기·면적 배치는 **실물 미확보**(근거는 참고 저장소 주석뿐). 순서가 반대인
    경쟁 가설을 표본이 구분하지 못한다 — 테스트에 그 사실이 적혀 있으니 지우지 마라.
- **LIVE 파일명의 col/row 토큰은 보정하지 않는다** — `camtek_ini` 와 같은
  규약이다. 예전에 row 를 −1 하던 코드는 되돌려진 변경(`CAMTEK_ROW_TOTAL` 7→6)의
  잔재였고, INI↔LIVE 가 1 어긋난 채 ±1 게이트에 가려져 있다가 실측에서 터졌다.
  **±1 게이트의 여유는 장비 간 규약 차이용 예산이지 우리 소스 간 불일치를 덮는 용도가
  아니다** — 소스 간에는 차이 0 으로 맞추고 테스트로 못 박는다(→ `docs/규칙_배경.md`).
- **LIVE 파일명 전용 LOT(기하 파일 없음)의 Wafer map 은 LOT 폴더의 `<WaferID>.txt`
  (ROWCT/COLCT/RowData)가 die 맵이다** (`coords.wafer_txt`). 파일명 `col` = 맵 열(왼쪽부터 0),
  `row` = **아래부터 0** — 실측 9 LOT 결함 칸 185 중 184 가 불량 bin(다른 해석은 반증).
  `<슬롯 폴더 이름>.txt` 가 없으면 폴더 이름이 줄었거나 메모가 붙은 경우만 메운다(`wafer_txt._named_like`, Conder CTY
  `00NUR031XY` ↔ `00NUR031XYE5.txt`): 폴더 이름 첫 토큰이 맵 이름 안에 있고 그 글자의 과반을 덮는 맵이 LOT(맵 2장 이상)에
  **딱 하나**일 때만 쓰고, 맵 머리 `WAFER` 는 그 맵 이름과 같아야 한다. 둘 이상이면 고르지 않는다 — 이 조건을 느슨하게 하지 마라.
  불변식: `FNLOC` 가 180·0 이 아니면 방향 미확인이라 쓰지 않는다(경고). **0 은 180 과 같은 칸 배치**로 읽는다
  (불량 bin 적중 51/51, 다른 방향 ≤ 9, 관측 2026-11-14). 표본이 적어 그 맵을 쓴 점이 있으면 Wafer map 에 늘 노란 경고(`WARN_NOTCH_UP`)를 띄운다(사용자 지시 2026-11-14). 사진 점은 die 칸 밖으로 넘치지 않게 칸 안으로 붙인다
  (`wafer_map._inside`, camtek_live 만 — 파일명 x·y 가 die 크기를 살짝 넘는 값이 있다). `XDIES/YDIES` 는 die **크기**다
  (간격 아님 — T254 같은 레시피 `DieSize` 와 일치, 다른 제품은 미확인)이고 같은 웨이퍼라도
  파일마다 달랐으므로 **LOT 사진이 전부 그 안에 들고, die 칸 범위 × 크기가 지름의 1.15배 이하일 때만** 쓴다
  (`_txt_fits_wafer` — 단위를 잘못 적은 값이 수집 맵 2,911장 중 136장, 사진 검사만으로는 통과해 점이 전부 웨이퍼 밖에
  경고 없이 찍혔다, 관측 2026-11-12). pitch 추정은 **슬롯 단위로
  하지 마라** — 사진 수에 따라 슬롯마다 격자가 달라져 LOT 합산에서 (3,3)이 (9,3)에 찍혔다.
  같은 LOT(`camtek_live.lot_key`) 사진 전체로 한 번 추정하고 die 맵이 원을 채우게 맞춘다
  (`_fit_to_wafer`, 사진 좌표가 하한). 회귀 가드: `test_wafer_txt.py`.
- **Defect Map 고르기(`coords/map_facets.py` · `wafer_map_dialog._MiniMaps`, 현택님 2026-12-31 'C안. 작은 맵을 누르기')는 보기 전용이다** — 경고 띠 ·
  좌표 · 개수 계산은 늘 맵 전체로 한다. 사진 종류는 컬러 · 흑백만(Scan) · 없음 · 모름 넷이고, 못 읽어 가르지 못한 것을 '없음' 이라고 하지 않는다. 흑백 여부는
  레시피마다 Scan **한 장의 크기**로 셈한다(수천 장을 열지 않게, 가정) — 눌러 여는 것은 실제 크기로 정한다. 끌면 확대와 상관없이 **언제나 이동**, 오른쪽 끌기 = 네모 고르기다(현택님 2026-12-31 'B안', 화면에 설명 글은 쓰지 않는다).
  가드: `test_wafer_map_facets.py` · `test_wafer_map_pick.py`.
- **Wafer map 경고**: 칸이 틀렸을 수 있는 맵(die 없는 칸에 찍힌 점·슬롯 간 격자 불일치·
  좌표 없는 사진·die 크기 추정)은 `wafer_map.map_warnings` 로 판정해 화면 위 배너로 알린다.
  중심 가정·계산 격자는 거의 늘 붙어 배너에 넣지 않는다(범례만).  LIVE 파일명 맵에 늘 붙이던
  재검토 당부는 뺐다(사용자 결정 2026-11-13 — Conder 1575장 번호 일치, XDIES 단위 검사 추가 뒤).
  번호 계산·die 없는 칸·격자 불일치·KLA 와 Camtek 섞임(`WARN_MIXED_KINDS` — 노치가 다를 수 있다, 돌려 맞추지 않는다)은
  빨간 큰 배너다(`DANGER_CODES`). 맵 아래에는 '참고용' 안내가
  상시 붙는다(`WAFER_MAP_DISCLAIMER`, 사용자 요청).
- **한 매칭 실행 안에서 Camtek 좌표 프레임은 하나여야 한다**(`coords.resolve_batch`).
  pitch 검산은 웨이퍼 폴더마다 독립이라 ref 는 통과하고 val 은 실패할 수 있는데, 그러면
  row 규약이 달라(`row_total−y_index` vs `−Row`) `(col,row) ±1` 게이트가 절대 안 맞아
  **그 슬롯이 통째로 '매치 실패'** 가 된다. 섞이면 전부 절대좌표로 내린다.
  단, 상대가 **KLA · Conder 뿐인 슬롯**은 절대좌표와 애초에 견줄 수 없으므로 die 단위로 두고 못 읽은 웨이퍼만 뺀다(`coords.keep_die_frame`, 2026-12-31 —
  한 장 때문에 전부 매치 0 이 됐다). 양쪽 다 Camtek 이면 손대지 않는다. 뺀 웨이퍼는 '매치 없음' 이 아니라 '비교 못 함'(`MissEntry.cannot`)이다.
- **두 Scanresult 스캔의 번호 출발점 차이는 매칭 사본에서만 뺀다**(`coords/scan_start.py`, 사용자 결정 A 2026-11-15 '번호 그대로, 매칭만 맞춤').
  스캔마다 `S = (Δc − col_origin, row_total − Δr)`(Δ = `WaferMapRecipe.ini [Input_Update]` RefPoint1 − CustPoint1, 기준은 앱이 실제로 쓴 값)이고
  슬롯의 검증 쪽 `camtek_ini` 좌표에서 `S_val − S_ref` 를 뺀다(notch 회전 **전**). 보통 스캔끼리는 0 이다(0 이 아닌 것은 모두 QORVO 이고 (1, 2):
  6H7ENK CTX 6412 — 두 스캔에 같이 찍힌 Defect 5개로 확인 · W97218 의 AOI-11 과 AOI-6 'PR RW' 스캔 — 번호표가 둘 다 있는 14쌍, 빼면 같은 자리 사진 10 → 66장(65장이 같은 die), 관측 2026-12-26). `Enable=1 · PointsSet=1 · Mirror=0 · ImportFlippedMap=0 ·
  ShiftDie 0 · 두 기준점 쌍의 Δ 같음` 이 아니거나 한쪽 폴더라도 모르면 손대지 않는다(EDGE 레시피는 `Enable=0`). 화면 · 엑셀 · Wafer map 번호에 새게 하지 마라. 골든: `test_scan_start.py`.
- 좌표 기반 매칭(`workers/coord_matcher.py`)의 후보 게이트는 **(col,row) ±1 이내**다(정답 도구
  AOI Data Viewer VBA `Module_Compare`: `Abs(col차)<=1 And Abs(row차)<=1`). KLA↔Camtek 처럼
  두 장비의 die 인덱스가 1 어긋날 수 있어 정확 일치만 하면 매칭이 전멸한다. 순수 헬퍼
  `_match_neighbors` 로 분리해 헤드리스 테스트한다.
- **KLA ↔ Camtek 좌표 보정(`coords/calibration.py`)은 매칭 계산 전용이다**(사용자 지시).
  매칭 직전 보정 화면에서 고른 쌍의 `Camtek − KLA` 중앙값을 `SimilarityConfig.coord_offset` 로
  넘기고, `CoordScheduler` 가 **자기 사본에만** KLA 좌표를 옮긴다(`apply_offset`). resolve 캐시·
  엑셀·화면 좌표에 새게 하지 마라. 사용자 결정: 평행이동만·실행 전체 1회·저장 안 함.
  어긋남(TB500 RDL4 ≈ +87, −91 µm)은 두 레시피의 die 기준점 정의 차이라 웨이퍼·장비와 무관하게
  일정했지만 제품별로는 미확인이다 → **값을 저장·하드코딩하지 말고** 실행마다 `auto_offset` 으로
  추정한다(사용자 결정). 추정은 **실행 전체 슬롯으로** 한다 — 웨이퍼 한 장이면 결함이 몰린 곳에서
  틀린 값이 나왔다. 믿을 만하면 화면 없이 바로 적용하고(값은 매칭 화면 제목에), 근거 부족(`is_confident` 거짓)일 때만 쌍을 고르게 한다(사용자 결정 2026-10-25). 표 모으기는 `AUTO_TIME_LIMIT_S`(20초)에서 멈추고 모인 표로 판단한다 — 결함은 슬롯을 번갈아 훑는다. → `docs/좌표_KLA_Camtek_오프셋.md`
- **고르는 동안 좌표를 미리 읽은 것(`workers/coord_prefetch.py`)은 폴더가 그대로일 때만 쓴다**(사용자 결정 2026-12-31). '파일 없음' 은 읽기 실패로 세지 않아
  서버가 잠깐 끊기거나 정보파일이 늦게 생기면 빈 좌표가 기억된다. 그래서 읽기 앞뒤와 [선택 종료] 때(`finish`) 폴더 목록을 견주고, 하나라도 다르거나 못 읽었으면
  기억을 모두 버려 매칭이 처음부터 읽는다. 이 확인을 빼지 마라. 가드: `test_coord_prefetch.py`.
- **검토하는 동안 준비한 것(`workers/review_ahead.py`)도 같다** — 확실한 Scan 조각만 들고 있다가 저장 직전에 폴더를 견주고, 의심되면 전부 버린다. 유사도는
  검토 전용 보관처(`review_scores`)에만 넣는다. 준비한 엑셀이 그렇지 않은 엑셀과 바이트까지 같아야 한다(`test_review_ahead.py`).
- **서버가 끊기면 기다린다(`utils/nas_wait.py`, 사용자 결정 2026-12-31).** 화면이 로딩을 띄운 일은 `with nas_wait.wait_here(Job(stop))` 안에서 돌리고, 일을 버릴 때는
  **반드시 `stop` 을 켠다**(안 켜면 뒤에서 끝없이 기다린다). 화면 스레드와 뒤에서 미리 읽는 스레드는 기다리지 않는다. 새로 NAS 를 읽는 코드는 `os.path.exists` · `Path.is_file`
  대신 `nas_wait` 의 함수를 쓴다 — 끊긴 것이 '없음' 이 되면 웨이퍼가 말없이 빠진다.
- **끝낸 검증 다시 열기(`ui/finished_flow.py`)**: 검토 · 결과가 읽는 상태를 새로 더하면 `MatchPage.RUN_ATTRS` 나 `multi_val_flow._LEG_ATTRS` 에도 적는다 — 빠지면 다시 연
  화면에서 조용히 사라진다. 새 클래스를 담으면 `finished_flow._types()` 에도 적는다.
- 좌표 기반 매칭의 검토 후보 노출 규칙:
  - (col,row) ±1 이내 val 후보 중 **최소 거리 ≤ `CONFIDENT_DIST`(=20)** 면 '거의 정확히 일치'로 보고
    **1장만**, 그 외에는 **3×tol 이내 후보를 전부**(거리 오름차순=점수 내림차순) 차순위로 보여준다.
  - score 인코딩은 검토 타일 역산과 round-trip 되게 유지한다: `dist≤tol → 1-dist/tol`(양수),
    `tol<dist≤3tol → -(dist/tol)`(음수='허용범위 초과'). 후보 선택 로직은 순수 헬퍼
    `_select_coord_candidates` 로 분리해 헤드리스 테스트한다.
- **Scan image(Color 결함 → 같은 폴더 `.t.` Scan 사진의 300㎛ Crop)는 `coords/scan_image.py`
  하나가 계산한다** — 단일 사진 정보 화면과 결과 엑셀이 같은 함수를 쓴다(두 벌 금지).
  불변식: 좌표는 `u = W/2 + (결함X − 중심X)/px_x`(Y 동일, 실제 JPEG W/H, 반전·2배 보정 없음,
  EXIF 회전 미적용 raw), 픽셀 크기를 못 읽으면 **실패**(0.77 폴백 금지), 후보는 coverage →
  정규화 중심거리 → 이름순.  Scan 이 없으면 화면 칸·엑셀 열을 만들지 않는다(엑셀은 한 장이라도
  있으면 열을 넣는다 — 사용자 결정 '묶어서').  골든: `test_scan_image.py`(실측 11쌍).
- **좌표로 찾기(`coords/coord_query.py`)는 Defect 추출의 옵션이다**(사용자 결정 2026-12-21 · 22). Setup 에서 적은
  `col` · `row` · `x` · `y` 에 맞는 사진만 선별 화면으로 넘긴다(빈칸 = 상관없음, 판정 표는 그 모듈 docstring).
  불변식: 번호 ±1 은 **넷 다 적었을 때만**(col · row 만이면 정확히 같아야 한다 — 아니면 die 9칸이 나온다) ·
  `col`/`row` 는 화면 번호(`screen_col`/`screen_row`) · 입력 기준(Camtek / KLA)과 사진 장비가 다르면 **보정 없이** 보고
  경고만 띄운다(기준 · 검증 짝이 없어 어긋남을 추정할 수 없다 — 값을 상수로 넣지 마라) · KLA 기준 `y` 는 그 폴더 좌표가
  쓴 die 간격으로만 뒤집고 모르면 판정하지 않는다 · 절대좌표 사진은 판정하지 않는다. 입력칸은 '좌표 묶음'(3안)이고
  값 · 스위치는 기억하지 않는다. 가드: `test_coord_query.py` · `test_coord_query_ui.py`.
- **교차검증(양방향, `models/cross_check.py`)**: 기준→검증(A) 검토가 끝나면 검증→기준(B)을
  같은 선별·매칭·검토 화면으로 한 번 더 돈다(사용자 결정 2026-10-24). 불변식:
  B 의 **큐**에서만 A 매칭 검증 사진을 뺀다(다시 나타나지 않음). B 의 **후보 풀은 기준 사진
  전부**다 — A 매칭 기준 사진을 빼면 '기준 1 ↔ 검증 2' 의 둘째 사진이 거짓 '검증에만 있음' 이 된다.
  B 결과는 큐 방향(`ref_path`=검증 사진)이라 `swap` 으로 정방향으로 돌려 합친다.
  회귀 가드: `test_cross_check.py`.
- **KLA Wafer map 칸은 `.001` 의 검사 목록(`SampleTestPlan`)이다**(`wafer_geometry.kla_test_plan`, 사용자 지적 2026-12-05 —
  계산 격자는 검사 안 한 die 를 그렸다). 적힌 개수와 읽은 쌍 수가 다르거나 목록이 없으면 계산 격자로 돌아간다. 실물 49 파일 결함 975개 전부 목록 안.
- **화면에 적는 웨이퍼 이름은 폴더 이름이 아니라 `WaferID(#N)` 이다**(예: `34155087EWC0(#20)`, 현택님 2026-12-31, `slot.wafer_title`). 폴더만 있으면 `lot_info.wafer_name`
  (일꾼에서 먼저 부른다), 매칭 결과는 `FinalResult.title` 을 쓴다. **표시만이다** — slot명(짝짓기 키)과 타임머신의 '같은 웨이퍼인가' 는 바꾸지 않는다. 가드: `test_wafer_names.py`.
- **WaferID 오타 짝짓기**(`slot.typo_pairs`, 사용자 확정 2026-12-06): 이름 2글자 · 카세트 슬롯 번호가 같으면 4글자까지.
  단 한쪽은 SEMI 체크 문자가 깨지고 다른 쪽은 맞아야 하고(둘 다 맞으면 서로 다른 웨이퍼 — 실물 927쌍 중 57쌍이 2글자 차이),
  슬롯 번호가 다르면 안 묶고, 후보가 딱 하나일 때만. 이 안전장치를 풀지 마라. '같은 슬롯 = 같은 웨이퍼' 는 아직 실물 확인 전(개발자 모드 슬롯번호.tsv).
- KLA(WaferID) 장비 쪽 판정은 **기준/검증/둘다/KLA 아님**(`ref`/`val`/`both`/`None`) 네 경우를
  모두 지원한다(`main_window._ask_kla_side`·`_kla_resolve_impl`). 한쪽만 추가하지 말 것.
- KLA 폴더의 slot명(WaferID)은 **정보파일이 1순위, OCR 이 폴백**이다. 정보파일은 폴더 안의
  비-사진 파일(`.001` 이거나 **확장자가 아예 없을 수 있음**, 1~2개)이고 헤더에
  `WaferID "XXXX";` 가 명시돼 있다 — `coords.kla_info.read_wafer_id` 가 후보를 전부 훑는다.
  **사진 파일명 prefix 로 WaferID 를 추측하지 마라**(되돌린 방식 → `docs/규칙_배경.md`).
  윈도 썸네일 캐시 `Thumbs.db`(`.db`)는 후보에서 뺀다(`kla_info._NON_INFO_SUFFIXES`) — 후보가 둘이 되면 좌표용
  `_find_info_file` 이 정보파일을 못 골라 그 폴더 좌표가 통째로 빠졌다(CTY RDL4 7장, `test_kla_thumbs_db.py`).
  정보파일이 **비어** 헤더가 없으면(실측: .001 이 0~1 바이트) 정보파일 **이름**의 WaferID 를 쓰되,
  KLA 폴더명 끝 슬롯 번호 = 상대 폴더 `ActiveSlot` 일 때만 짝짓고 경고한다(`slot.wafer_ids_from_broken_info`,
  사용자 결정 2026-10-25). 이름 하나만으로 짝짓지 마라.
  정보파일은 사진과 무관하므로 **사진 0장 폴더도 식별**된다 — 그래서 `drop_empty_unmatched` 는
  KLA 해석 **뒤**(`_after_slot_resolved`)에 돌고, 짝은 찾았지만 한쪽 사진이 0장인 슬롯은
  `push_one_sided_to_unmatched` 로 '기준/검증 전용' 에 되돌려 결과에 남긴다
  (그냥 두면 결과에서 통째로 사라진다).

## UI 사용성 관습
- **클릭 대상은 크고 명확하게.** 작은 기본 체크박스(예: `QListWidgetItem` 체크) 대신
  **타일/카드 전체가 클릭영역**인 토글을 쓴다. 선택 상태는 네온 보더+배경으로 강조하고
  손가락 커서를 준다. 참조 패턴: `widgets/bulk_select_dialog.py`(`_SelectTile`/`_relayout_grids`),
  `widgets/slot_select_dialog.py`(`_SlotTile`). 그리드는 viewport 폭 기반으로 열 수를 동적
  계산해 **가로 스크롤이 생기지 않게** 한다.
- **화면이 툭 바뀌지 않게**(사용자 결정 2026-12-22 '14곳 전부'): 줄 · 띠 · 칩을 보이고 숨길 때는 `setVisible` 대신
  `motion.reveal`(크기를 몰고 매 틱 재배치를 끝낸다 — 그냥 숨기면 카드가 한두 프레임 늦게 줄어 남은 줄이 벌어졌다 붙는다),
  큰 영역이 통째로 바뀔 때는 `motion.swap_over`(옛 모습의 **사본**을 얹어 흐린다 — 살아 있는 화면에 이펙트를 걸지 마라),
  체크박스는 `widgets/check_box.CheckBox` 를 쓴다. 떨림은 테스트로 안 잡힌다 — 창에 칠해진 프레임을 잡아 확인한다.
- 공통 버튼은 `widgets/neon_button.py`(`NeonButton`, role=primary/ghost) 를 쓴다.
- 사용자 노출 문자열은 `app/i18n/ko.py` 에 모은다(한국어). 위젯에 직접 하드코딩하지 않는다.

## 파일 구성 관습
- 문서는 `docs/`. 사용자가 실행하는 스크립트는 `scripts/`(`run_aoi*.bat`·`run_this_before.py`·
  `update_app.bat`·`build.py`·`make_release_zip.py`).
  빌드/내부 도구는 `scripts/internal/`
  (`make_portable.bat`·`portable_build.py`·
  `verify_no_forbidden.py`). 경로를 바꾸면 이를 호출하는 곳(run_this_before·빌드 bat·README·문서)도
  함께 고친다.
- **`aoi_verification/app/`** 가 앱 본체: `ui/`(pages·widgets), `workers/`(매칭·OCR·내보내기 등
  백그라운드), `coords/`(좌표 파서), `models/`, `similarity/`, `utils/`(`updater`·`paths`·`image_io`),
  `i18n/`, `learning/`.
- **`dev/` = 사용자가 직접 건드리지 않는 개발 전용 모음.** `dev/tests/`(테스트)·
  `dev/requirements-dev.txt`(테스트 도구)·`dev/양식.xlsx`(엑셀 출력 템플릿)·`dev/시안_틀.html`(화면 시안 틀)·`dev/골든/`(정하신 답).
  옮길 때 함께 고칠 참조:
  - 테스트 경로: `pytest.ini` 의 `testpaths = dev/tests` (※ `pytest.ini` 는 루트 앵커라 이동 금지 —
    `python -m pytest` 가 루트에서 testpaths 로 찾는다).
  - `dev/tests/conftest.py`·`dev/tests/test_no_spyder_conda.py` 는 루트를 `parents[2]` 로 잡는다.
  - 양식 템플릿: `paths.template_path()` 가 `dev/양식.xlsx` 를 1순위로 찾는다. 포터블 빌드는
    `portable_build.py`/`updater` 가 `dev/양식.xlsx` → 앱 루트 `양식.xlsx` 로 복사한다.
  - 자동 업데이트: `updater._UPDATE_SKIP_TOP` 가 `dev/` 를 통째로 건너뛰되 `dev/양식.xlsx` 만 앱
    루트로 따로 복사한다(구동 필수). `dev/` 에 새 개발 데이터를 넣어도 자동으로 제외된다.
- **루트 앵커(이동 금지)**: `README.md`·`main.py`·`requirements.txt`·`pytest.ini`·`.gitignore`·
  `.vscode/`(VS Code 가 `${workspaceFolder}/.vscode/` 만 읽음)·`CLAUDE.md`·`aoi_verification/`
  (`main.py` 가 `from aoi_verification …` 로 import — 루트에 있어야 함).
- **단일 리소스 파일**은 그 파일 하나만을 위한 폴더를 새로 만들지 않는다.

## 사진 파일 정책 — 저장소에 이미지를 쌓지 않는다
저장소에 남기는 것은 **파일명뿐**이다.  실제 사진은 지우고 이름만 그 폴더의
`사진목록.txt` 에 한 줄씩 남긴다(주석은 `#`).  앱 아이콘·로고(`ui/assets/`)만 예외다 —
구동에 필요해서 남긴다.  업데이트 안내 그림(`ui/assets/whats_new_*.png`)도 같은 예외지만 **합성 그림만** 쓴다
(실제 결함 사진 금지).
빈 화면 배경(`ui/assets/empty_preview_*.jpg`)도 같은 예외다 — **합성 사진 화면만**, `scripts/internal/make_empty_previews.py` 로 다시 만든다.

- **결함 사진(좌표 확인용 샘플)** — `dev/좌표 확인/`, `docs/…좌표 예시…/`,
  `docs/RDL4 LOT files…/`.  좌표는 **파일명과 옆의 INI/`.001` 에만** 있고 픽셀은 쓰지
  않는다.  파서(`camtek_ini`·`camtek_live`·`kla_info`)의 `resolve` 는 경로만 받아
  `stem` 으로 조회하므로 사진 실물이 없어도 그대로 돈다.  ⚠ **이름을 고치면 좌표
  해석이 달라진다** — 원본 그대로 유지할 것.  골든 테스트는 폴더를 glob 하지 말고
  `사진목록.txt` 를 읽는다(`test_wafer_geometry._photo_names`).
- 새로 사진이 필요해지면 같은 규칙을 따른다 — 커밋 전에 지우고 이름만 남긴다.
  `Thumbs.db` 처럼 **썸네일이 박혀 있는 부산물도 사진으로 친다**(실제로 지운 결함 사진
  7장이 그 안에 남아 있었다).

## 보안 가드 (회사 정책)
- 회사에서 **금지한 외부 패키지 매니저/IDE 계열 도구**를 코드·문서·의존성에 도입하지 않는다
  (구체 목록·패턴은 `scripts/internal/verify_no_forbidden.py` 와 테스트
  `dev/tests/test_no_spyder_conda.py` 가 보유). 금지 키워드를 문서에 적기만 해도 가드가 실패하니,
  이름을 직접 쓰지 말고 가드를 참조한다.
- 커밋 전 `python scripts/internal/verify_no_forbidden.py` 가 통과해야 한다(`run_this_before.py` 도 실행).

## 테스트
- 테스트 도구 설치(1회): `python -m pip install -r dev/requirements-dev.txt`.
- 커밋 전 전체 통과 확인: **`QT_QPA_PLATFORM=offscreen python -m pytest -q -n auto`** (약 21초).
  `-n auto` 는 파일 단위 병렬(pytest-xdist). 빼면 같은 스위트가 2분 가까이 걸린다.
- **커밋하기 전에 `python scripts/internal/check_before_merge.py` 를 돌린다**(2026-12-26 다시 만듦). 여기서 통과한 그대로가 아니면 `git push` 가 막힌다.
  전체 테스트를 돌리고, 기본 브랜치의 앱과 고친 앱을 똑같이 눌러(`app_check.py`) 달라진 곳을 모두 적는다(참고 — 막지 않는다).
  검토가 확인한 흠은 고치고, 부탁하신 대로인 것만 그 말씀을 까닭으로 적는다(`--because`). 처음에는 15분, 그다음부터 10분쯤 걸리니 뒤에서 돌린다(끊기면 다시 돌리면 이어진다). 규칙 시험(4초쯤)이 먼저고, 지면 거기서 멈춘다. 앱이 바뀌었으면 앱을 견주기 시작할 때 '따로 검토' 부탁문이 나온다 — **끝나기를 기다리지 말고 바로** 이 일을 모르는 서브에이전트(sonnet)에게 맡기고, `견주기.txt` 까지 본 답을 `--review` 로 넘긴다(안 본 답은 통과하지 않는다). 300초 넘게 멈춘 시험은 끊고 실패로 센다(`conftest.STUCK_S`). 두 폴더에서 동시에 돌리지 않는다(같은 임시 자리를 쓴다). 골든(현택님이 정하신 답)에 걸리면 `dev/골든/읽어주세요.md` 대로 한다.
- 작업 중 빠른 확인: `-m "not ui"` 를 더하면 Qt 테스트를 빼고 순수 로직만 (약 10초).
  `ui` 마커는 conftest 가 `qapp`·`styled_qapp` 사용 여부로 **자동 부여**한다(파일에 안 적는다).
- **Qt 테마는 세션당 1회만 적용한다.** 모듈마다 `theme.apply_to_app` 을 부르는 `qapp` 픽스처를
  새로 만들지 말고 conftest 의 **`styled_qapp`** 을 받아 쓴다 — `setStyleSheet` 은 부를수록
  비싸져서, 21회 호출이 스위트 시간의 절반(82초)을 먹은 적이 있다(→ `docs/규칙_배경.md`).
  QSS **문자열만** 검사하는 테스트는 `theme.render_qss` 로 렌더해 문자열을 직접 본다
  (앱에 적용할 필요가 없다 — 참조: `test_sheet_size_and_edge`).
- **정적 `QTimer.singleShot(ms, lambda: self...)` 금지** — 람다가 위젯보다 오래 살아 죽은
  객체를 만지면 PyQt6 가 프로세스를 끝낸다(간헐 세그폴트·abort 의 실제 원인이었다).
  바운드 메서드를 넘기거나 `ui/deferred.call_later(owner, ms, fn)` 을 쓴다.  가드:
  `dev/tests/test_deferred_call.py`.  테스트의 `deleteLater()` 는 `processEvents()` 로
  처리되지 않으므로 conftest 의 `_flush_deferred_deletes` 가 테스트마다 처리한다 — 빼지 마라.
- **GC 는 화면 스레드에서만 돈다**(`ui/teardown.collect_on_gui_thread`, `main.py` 가 켠다) — `gc.enable()` 로 되돌리지 마라.
  사진 읽는 일꾼이 닫힌 창을 치우면 빈 람다를 타이머가 불러 프로세스가 꺼진다(실측 core dump, 2026-12-26).
- **`eventFilter` 에는 `@tolerate_teardown`(`ui/teardown.py`)을 붙인다.** GC 가 순환을 치울 때
  파이썬 속성을 먼저 비우고 C++ 창을 지우는데, `~QWidget` 이 그 사이 이벤트를 필터에 통과시켜
  `AttributeError` → abort 가 났다(실측 core dump, 앱에서는 종료 경로). 가드:
  `dev/tests/test_teardown_event_filter.py`.
- 무거운 의존성(cv2/openvino/torch/PyQt6)은 환경에 없을 수 있어 `pytest.importorskip` 으로
  게이트한다(모듈 단위 import 도 포함). **순수 로직은 무거운 의존성 없이** 단위 테스트되게 설계
  (예: 좌표 후보 선택 `_select_coord_candidates`, 업데이트 브랜치 정규화/자기교정).
- UI 동작은 `QT_QPA_PLATFORM=offscreen` + `pytest.importorskip("PyQt6.QtWidgets")` 로 헤드리스
  검증한다(참조: `dev/tests/test_match_review_clamp.py`·`test_slot_select_dialog.py`).
- 동작/리소스(로딩바·자동 업데이트·매칭/좌표 규칙·레시피 배선·UI 토글)를 바꾸면 그에 대응하는
  테스트를 추가/갱신한다.
