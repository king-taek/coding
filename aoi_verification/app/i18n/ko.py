"""모든 사용자 노출 문자열(한국어)을 한 곳에 모아둔 모듈.

UI/로그/툴팁/오류 메시지 모두 이 모듈을 통해 참조합니다.
번역이나 일괄 수정 시 이 파일만 보면 됩니다.
"""

# ── 앱/메타 ────────────────────────────────────────────────────────────────
APP_TITLE = "AOI 레시피 검증"
# 개발자 크레딧 — 주요 화면/상태바 공통 표시.
CREDIT = "Developed by 임현택"

# ── 시작 스플래시(로고 + 로딩) ────────────────────────────────────────────
SPLASH_MODULES = "구성 요소를 불러오는 중"
SPLASH_PAGES = "화면을 준비하는 중"
SPLASH_UPDATE_CHECK = "업데이트를 확인하는 중"
SPLASH_UPDATE_DOWNLOADING = "새 버전 받는 중"
SPLASH_UPDATE_SKIP = "건너뛰기"   # = BTN_SKIP 과 같은 낱말
SPLASH_UPDATE_RESTARTING = "새 버전으로 다시 켜는 중"
SPLASH_READY = "준비 완료"

# ── 공통 버튼/액션 ─────────────────────────────────────────────────────────
BTN_OK = "확인"
BTN_CANCEL = "취소"
MSG_BTN_CLOSE = "닫기"
# 진행 중인 작업을 멈추는 버튼(로딩 오버레이) — '취소' 와 뜻이 다르다.
BTN_STOP = "중지"
BTN_SKIP = "건너뛰기"
BTN_KEEP_READ = "여기까지만"
LOADING_DONE_TITLE = "완료"
# 서버가 끊겨 기다리는 동안(`utils/nas_wait.py`) — 표제 자리에 뜬다.  30초가 넘으면 아래 말과 [다시 시도] · [중지].
LOADING_WAIT_FMT = "서버를 기다리는 중 · {s}초"
LOADING_LOST_TITLE = "서버에 연결되지 않습니다"
CANDIDATES_FAILED = "차순위 후보를 만들지 못했습니다"

# ── 로딩 오버레이(타이틀블록) ─────────────────────────────────────────────
# 단계 서수 — 다단계 여정에서 '전체의 어디쯤' 을 말한다.  단계 정보를 주지 않은
# 호출부에서는 이 줄 자체가 보이지 않는다(하위 호환: 문구 하나만 뜬다).
LOADING_STAGE_FMT = "단계 {idx:02d} / {total:02d}"
LOADING_COUNT_FMT = "진행 {done} / {total}"
# 무엇을 세는지 아는 문구에서만 (`loading_overlay._COUNT_FMT_OF`)
LOADING_COUNT_FOLDER_FMT = "폴더 {done} / {total}"
LOADING_COUNT_PHOTO_FMT = "사진 {done} / {total}"
LOADING_ETA_FMT = "남은 시간 약 {text}"
# 표본이 모자라거나(<5) 총량을 모르는 단계 — 없는 정보를 지어내지 않는다.
LOADING_ETA_UNKNOWN = "—"
DURATION_SEC_FMT = "{s}초"
DURATION_MIN_FMT = "{m}분 {s}초"
DURATION_HOUR_FMT = "{h}시간 {m}분"
# ※ BTN_BACK_TO_SETUP("← 설정으로")은 지웠다 — 화면마다 다른 뜻을 갖던 뒤로가기
#   버튼을 없애고 창 상단 여정 레일이 복귀를 통일해서 맡는다(구조개편 1안-A).
#   레일의 문구는 JOURNEY_RAIL_* 다.
BTN_START = "검증 시작"
# 시작 직후 — 무거운 구성 요소(영상 처리·가속)를 백그라운드에서 불러오는 동안의 표기.
# 창은 먼저 뜨고, 준비가 끝나면 원래 이름(BTN_START)으로 돌아오며 활성화된다.
BTN_START_PREPARING = "준비 중"
BTN_BROWSE = "폴더 선택…"
BTN_VERIFY = "검증"
BTN_EXCLUDE = "제외"
# 되돌리기 키는 앱 어디서나 Z(Ctrl+Z 도 받음, `ui/undo_keys.py`) — 라벨에도 같은 꼴로 적는다
#   (현택님 결정 2026-11-24).  선별·매칭·Overkill·Zone 이 이 라벨을 함께 쓴다.
BTN_UNDO = "되돌리기 (Z)"
BTN_UNDO_MANY_FMT = "{n}장 되돌리기 (Z)"      # 여러 장을 한 번에 옮긴 직후(후보 선별)
BTN_SELECT_MODE = "여러 장 고르기"
# Stage 1 좌측 패널 — 사진을 여러 장 고르면 헤더에 나타나는 일괄 액션.
# ★ 예전엔 클릭 선택이 아무 데도 연결되지 않아 '테두리만 생기고 할 수 있는 게 없는'
#   죽은 기능이었다.  라벨에 개수를 넣어 무엇에 적용되는지 분명히 한다.
BTN_INLINE_VERIFY_FMT = "선택 {n}장 검증"
BTN_INLINE_EXCLUDE_FMT = "선택 {n}장 제외"

# ── 다중 선택 다이얼로그 (Stage 1 선택 모드) ─────────────────────────────
BULK_SELECT_TITLE_FMT = "{panel} — 여러 장 고르기"
BULK_SELECT_SUMMARY_FMT = "선택됨: {n}장"
# ★ 페이지네이션 중에는 선택이 페이지를 넘어 유지되므로, 이 페이지에 보이는 것보다
#   훨씬 많은 사진이 함께 처리될 수 있다.  실행 직전에 그 간극을 화면이 말한다.
BULK_SELECT_SUMMARY_OFFPAGE_FMT = "선택됨: {n}장 (이 페이지 밖 {m}장 포함)"
BULK_SELECT_EMPTY = "표시할 사진이 없습니다."
BULK_GROUP_COUNT_FMT = " · {n} / {total}장"        # 웨이퍼 이름 옆 — 고른 장수 / 그 웨이퍼 전체(다른 쪽까지)
BULK_SELECT_ALL = "전체 선택"
BULK_DESELECT_ALL = "선택 해제"
# 사진 크기 슬라이더 / 페이지네이션 / 우클릭 확대 (대량 표시 대응)
BULK_SIZE_LABEL = "사진 크기"
BULK_PAGE_PREV = "◀ 이전"
BULK_PAGE_NEXT = "다음 ▶"
BULK_PAGE_LABEL_FMT = "페이지 {page} / {total}"
BULK_TILE_ZOOM_TOOLTIP = "더블클릭: 크게 보기"
BTN_MOVE_TO_EXCLUDE = "제외로 이동"
BTN_MOVE_TO_TARGET = "검증 대상으로 이동"
BTN_BACK_TO_CENTER = "다시 결정"
BTN_BATCH_EXCLUDE = "선택 항목 검증 제외"
BTN_BATCH_VERIFY = "선택 항목 검증 대상 지정"
BTN_VIEW_EXCLUDED_FMT = "검증 제외 사진 보기 ({n})"
# Stage 1 ‘선택 종료’ — 미결정 사진 모두 제외 처리 후 다음 단계로.
BTN_END_SELECTION = "선택 종료"
# Stage 1 에서 설정 화면으로 돌아갈 때 — 이미 내린 결정이 사라지므로 한 번 묻는다.
MATCH_CANCEL_CONFIRM_TITLE = "매칭 중단"
# ★ 중단은 '잠깐 멈춤' 이 아니다 — 정확도 사고를 막기 위해 계산 결과를 전부 버린다
#   (남기면 설정을 바꿔 다시 돌려도 1회차 결과가 재사용된다).  그 사실을 말해 준다.
MATCH_CANCEL_CONFIRM_FMT = (
    "진행 중인 매칭을 중단할까요?  ({done} / {total})\n"
    "\n"
    "계산한 결과는 저장되지 않습니다."
)
# 덜 복사된 웨이퍼 — 선별 화면 위 한 줄(온전하면 없다)과 그 버튼(2026-12-31).
GAP_SHORT_FMT = "{name} {total}장 중 {have}장만 있음"
GAP_CUT_FMT = "{name} 정보파일 끊김"
GAP_NO_FOLDER_FMT = "{name} 폴더 없음"
GAP_NO_PHOTO_FMT = "{name} 사진 없음"
GAP_UNREAD_FMT = "{name} 못 읽음"
GAP_MORE_FMT = " 외 {n}개"
GAP_DROPPED_FMT = "뺀 웨이퍼 {names}"
BTN_GAP_RECHECK = "다시 확인"
BTN_GAP_RECHECKING = "확인 중"
BTN_GAP_RESTART = "처음부터 다시 읽기"
BTN_GAP_DROP = "이 웨이퍼 빼기"
BTN_GAP_DROP_SOME = "웨이퍼 빼기"
BTN_GAP_UNDROP = "다시 넣기"
BTN_GAP_OPEN = "폴더 열기"
GAP_ADDED_FMT = "사진 {n}장을 더함"
GAP_NOTHING_NEW = "새로 온 사진 없음"
GAP_RESTART_CONFIRM_FMT = "지금까지 정하신 {n}장은 지워집니다."
GAP_RESTART_KEEP_FMT = "검증으로 고르신 {n}장은 다시 쓸지 여쭙습니다."
SELECT_BACK_CONFIRM_TITLE = "설정으로 돌아가기"
SELECT_BACK_CONFIRM_FMT = (
    "지금까지 결정한 {n}장이 사라지고 설정 화면으로 돌아갑니다.\n"
    "계속할까요?"
)
END_SELECTION_CONFIRM_TITLE = "선택 종료"
END_SELECTION_CONFIRM_FMT = (
    "남은 {n}장은 제외하고 다음으로 넘어갈까요?"
)
BULK_SELECT_EXCLUDED_TITLE = "검증 제외 사진"

BTN_EXPORT_EXCEL = "엑셀로 저장"
BTN_OPEN_SAVED_FILE = "파일 열기"
BTN_OPEN_SAVED_FOLDER = "폴더 열기"
BTN_RETRY_SAVE = "다시 시도"
BTN_NEW_SESSION = "새 검증 시작"
NEW_SESSION_CONFIRM_TITLE = "새 검증 시작"
NEW_SESSION_CONFIRM_BODY = (
    "아직 엑셀로 저장하지 않았습니다.  지금 새 검증을 시작하면 이번 결과가 사라집니다.\n"
    "계속할까요?"
)
# 끝낸 검증 기록이 남은 결과 — 버려도 같은 폴더로 다시 열린다(`ui/finished_flow.py`).
NEW_SESSION_CONFIRM_KEPT_BODY = (
    "아직 엑셀로 저장하지 않았습니다.  같은 폴더를 넣으시면 이 결과를 다시 열 수 있습니다.\n"
    "계속할까요?"
)
# 결과 화면 → 전용 검토 화면으로 되돌아가기(검토 결과는 그대로 보존된다).
BTN_BACK_TO_REVIEW = "← 검토 화면으로"
# 교차검증 결과에서는 2차 검토로만 돌아간다 — 이름이 그 사실을 말한다(B2).
BTN_BACK_TO_REVIEW_CROSS = "← 2차 검토로"   # 800px 창에 버튼 줄이 들게 짧게(뜻은 툴팁)
BACK_TO_REVIEW_CROSS_TIP = (
    "2차(검증 → 기준) 검토로 돌아갑니다.  1차 검토는 다시 열 수 없습니다 — "
    "빠진 짝은 [매치 없음 사진 검토] 로 더하세요")


# ── 셋업 페이지 ────────────────────────────────────────────────────────────
# 이전 값 "AOI Recipe Verificator" 는 (a) 오타(verificator → verifier) 이고
# (b) 나머지가 전부 한국어인 화면에 영어만 남아 있었다.
SETUP_TITLE = "AOI 레시피 검증"
SETUP_REF_GROUP = "기준 장비"
SETUP_VAL_GROUP = "검증 장비"
# 기준 1 ↔ 검증 여러 장비(`models/multi_val.py`).
MULTI_VAL_ADD_FMT = "+ 검증 장비 추가 ({n}/{max})"
MULTI_VAL_REMOVE = "이 검증 장비 빼기"
MULTI_VAL_ROW_FMT = "검증 {n}"
MULTI_VAL_MACHINE_PLACEHOLDER = "예) AOI-5"
MULTI_VAL_DEFAULT_MACHINE_FMT = "검증호기{n}"
MULTI_VAL_NO_CANDIDATE_FMT = "{machine} · 이 기준 사진의 후보를 찾지 못했습니다"
MULTI_VAL_LEG_FMT = "검증 장비 {n}/{total} ({machine}) — {msg}"
MULTI_VAL_RESULT_PICK = "검증 장비:"
MULTI_VAL_SUMMARY_SHEET = "장비별 요약"
MULTI_VAL_SUMMARY_COL_SLOT = "슬롯"
MULTI_VAL_SUMMARY_COL_REF_FMT = "기준 사진 ({machine})"
MULTI_VAL_STATUS_FOUND = "찾음"
MULTI_VAL_STATUS_MISSED = "놓침"
MULTI_VAL_STATUS_NO_SLOT = "비교 못 함(짝 슬롯 없음)"
MULTI_VAL_STATUS_CANNOT = "비교 못 함(좌표 못 읽음)"
MULTI_VAL_DUPLICATE_FMT = "같은 폴더가 두 번 들어 있습니다:\n{path}"
SETUP_FOLDER_LABEL = "최상위 폴더"
SETUP_MACHINE_LABEL = "호기 번호"
SETUP_THRESHOLD_LABEL = "유사도 임계치"
SETUP_FOLDER_PLACEHOLDER = "폴더를 끌어다 놓거나 선택"
SETUP_REF_FOLDER_PLACEHOLDER = "폴더를 끌어다 놓거나 선택 · 이전 결과 엑셀은 끌어다 놓기"
SETUP_MACHINE_PLACEHOLDER = "호기"

# ── 검증 단계 헤더 ─────────────────────────────────────────────────────────
# ★ 레일 이름을 그대로 쓴다 — "Stage 1" 은 레일의 ② 와 번호가 어긋났고(설정이 ①),
#   "(v2)" 는 사용자가 알 필요 없는 내부 판 번호였다.
STAGE1_TITLE = "후보 선별"
STAGE2_TITLE = "매칭 · 유사도 기반"
STAGE2_TITLE_COORD = "매칭 · 좌표 기반"
STAGE2_COORD_OFFSET_FMT = " · 보정 가로 {dx:+.0f} · 세로 {dy:+.0f} µm"
RESULT_TITLE = "결과"
# 결과 요약 — 핵심 수치는 타일로, 나머지는 문장으로.
RESULT_MACHINES_FMT = "기준 장비: {ref}    검증 장비: {val}"
# 입력한 폴더 주소 — 숫자 타일 아래, 기준·검증 한 줄씩.
RESULT_REF_ROOT_FMT = "기준  {path}"
RESULT_VAL_ROOT_FMT = "검증  {path}"
RESULT_SLOT_ONLY_REF_FMT = "슬롯 불일치(기준): {names}"
RESULT_SLOT_ONLY_VAL_FMT = "슬롯 불일치(검증): {names}"
# 폴더는 있는데 못 읽은 웨이퍼 — '한쪽에만 있다' 고 하지 않는다.
RESULT_UNREAD_REF_FMT = "폴더를 못 읽음(기준): {names}"
RESULT_UNREAD_VAL_FMT = "폴더를 못 읽음(검증): {names}"
# ★ 결과 타일은 '매치' / '매치 없음' 둘만 쓴다(현택님 2026-11-24 — '일치'·'미매칭' 안 씀).
#   검토가 끝난 뒤에는 '허용 초과' 도 사람이 남긴 매치라 '매치' 에 들어 있다 — 따로 세지 않는다.
#   낱말 규약: **매칭 = 과정/기능**(설정·중단·엔진), **매치 = 결과 한 건**(검토·확정).
STAT_MATCHED = "매치"
STAT_NO_MATCH = "매치 없음"
STAT_SLOT_MISMATCH = "슬롯 불일치"
# 상대 쪽을 못 읽어 **견줄 수 없던** 사진 — '매치 없음'(견줬는데 짝이 없음)과 따로 센다(2026-12-31).
STAT_CANNOT = "비교 못 함"
CANNOT_LINE_FMT = "{names} · {why}"
CANNOT_NO_COORD_FMT = "{side} 좌표 없음"
CANNOT_FRAME = "좌표 기준이 다름"
POOL_UNKNOWN_FMT = "{side} {n}장 자리 모름"
NAMES_MORE_FMT = "{names} 외 {n}장"
BTN_REREAD = "다시 읽기"
BTN_EYE_COMPARE = "눈으로 비교"
LOAD_REREAD = "좌표 다시 읽는 중"
REREAD_NONE = "새로 맞은 사진 없음"
RESAVE_NEEDED = "다시 저장 필요"
RESULT_DROPPED_FMT = "뺀 웨이퍼: {names}"
DROPPED_WORD = "뺀 웨이퍼"
# 교차검증(양방향) — '매치 없음' 을 어느 장비에만 있었는지로 나눈다.
STAT_ONLY_REF = "매치 없음(기준)"
STAT_ONLY_VAL = "매치 없음(검증)"
MATCH_REVIEW_TITLE = "매치 검토"

# ★ 패널 제목에 괄호 부연을 넣지 않는다.  이 제목은 `role=paneTitle` QLabel 이고
#   wordWrap 도 elide 도 없어 **말줄임표 없이 하드 클립**된다 — 실측(1024 폭)에서
#   "검증 대상 (검증하기로 한 사진들)" 은 189px 이 필요한데 자리는 135px 이라
#   "검증 대상 (검증하기로 " 까지만 보였다(1280 에서도 여유 0~1px).  부연은 툴팁으로
#   내리고 제목은 짧게 둔다.  회귀 가드: `dev/tests/test_pane_title_fits.py`.
PANEL_LEFT_CANDIDATES = "검증 후보"
PANEL_CENTER_DECIDE = "검증 결정할 사진"
PANEL_RIGHT_TARGETS = "검증 대상"

PANEL_MATCH_REF = "기준 사진"
PANEL_MATCH_CANDIDATES = "검증 장비 후보"
# 교차검증 두 번째 방향(검증 → 기준) — 큐가 검증 사진, 후보가 기준 사진이다.
PANEL_MATCH_REF_REVERSE = "검증 사진"
PANEL_MATCH_CANDIDATES_REVERSE = "기준 장비 후보"
# 선별·매칭·검토 화면 표제 뒤에 붙는다 — 지금 두 번째 방향이라는 것을 표제가 말한다.
CROSS_REVERSE_SUFFIX = " · 2차: 검증 → 기준"
# 교차검증 첫 방향 — 2차 화면에만 방향이 적히면 1차 화면은 '어느 방향인가' 가 비어 보인다.
CROSS_FORWARD_SUFFIX = " · 1차: 기준 → 검증"

# Stage 2 의 '매치 없음' 사진 팝업
BTN_VIEW_SKIPPED_FMT = "매치 없음 사진 보기 ({n})"
SKIPPED_DIALOG_TITLE = "매치 없음 사진"
SKIPPED_SECTION_NO_MATCH_FMT = "매치 없음 확정 ({n}장)"
SKIPPED_DIALOG_EMPTY = "매치 없음 사진이 없습니다."

# 매치 실패 사진 검토 다이얼로그 (#8)
BTN_REVIEW_UNMATCHED = "매치 없음 사진 검토"
UNMATCHED_REVIEW_TITLE = "매치 없음 사진 검토 — {n}장"
CANNOT_REVIEW_TITLE = "비교 못 함 — {n}장"            # 결과 화면의 [눈으로 비교] 로 연 때
UNMATCHED_REVIEW_PROGRESS_FMT = "남은 {left}장 중 {k}번째 — {slot}"
# 이 창에서 뜨는 안내·질문 시트의 제목(앱 이름 대신, 현택님 2026-11-24).
UNMATCHED_SHEET_TITLE = BTN_REVIEW_UNMATCHED
# 좌표로 매칭한 세션에서 이 화면만 유사도로 줄을 세운다는 사실을 알린다 (U-18).
#   좌표 모드로 검증했는데 후보 순서가 좌표와 무관해 보여 혼란을 준 지점이다.
UNMATCHED_REVIEW_COORD_NOTE = "후보 순서는 좌표 거리가 아니라 사진 유사도입니다"
UNMATCHED_REVIEW_NEAR_NOTE = "후보 순서는 사진 유사도가 아니라 좌표 거리입니다"      # [가까운 순]
# 후보의 자리(좌표로 매칭한 실행, 현택님 2026-12-31).  다른 die 에는 µm 를 적지 않는다 — 실제 거리를 모른다.
UNMATCHED_PLACE_SAME_FMT = "같은 die · {dist:,.0f} µm"
UNMATCHED_PLACE_NEXT = "옆 die"
UNMATCHED_PLACE_FAR_FMT = "{n}칸 떨어진 die"
UNMATCHED_PLACE_NONE = "자리 모름"
UNMATCHED_PLACE_UNSURE_FMT = "⚠ {place}"            # col / row 번호가 불확실한 웨이퍼
UNMATCHED_ORDER_SIM = "유사도 순"
UNMATCHED_ORDER_NEAR = "가까운 순"
UNMATCHED_REVIEW_NO_CANDIDATES = "이 슬롯에는 검증 장비 후보가 없습니다."
UNMATCHED_REVIEW_DONE_FMT = "Defect {n}개의 신규 매치를 확정했습니다."
UNMATCHED_REVIEW_EMPTY = "검토할 매치 없음 사진이 없습니다."
UNMATCHED_CONFIRM_ON_CLOSE = "선택한 대로 매치를 확정할까요?"
# [이전]·[다음] 이름은 크게 보기 창과 같게 둔다 — 같은 동작이다.
# 고른 짝을 모두 확정한다(다른 사진에서 고른 것까지) — 그래서 고른 수를 단다.
BTN_UNMATCHED_CONFIRM_FMT = "고른 짝 확정 ({n})"
UNMATCHED_PICK_MOVED = "앞 사진의 선택을 옮겼습니다"
BTN_UNMATCHED_SELECT_THIS = "이 후보로 선택"
BTN_UNMATCHED_NEXT = "다음 ▶"
BTN_UNMATCHED_PREV = "◀ 이전"

# ‘매칭 취소’ 결합 (#14) — 실패 검토가 `MissEntry.note` 에서 이 표시를 보고 해당
# 항목을 목록 뒤로 모은다(`unmatched_review_dialog._is_cancelled`).
#
# ⚠ **지금 이 표시를 note 에 남기는 생산자는 없다.**  예전 주석은 "결과 검토
#    (`result_page`)가 남긴다" 고 적었지만 `result_page._on_review_matches` 는 저장소에
#    존재하지 않고, note 를 쓰는 곳은 `main_window`(NOTE_UNMATCHED)와
#    `match_review_page`(NOTE_UNMATCHED_BY_USER) 둘뿐이라 둘 다 이 표식을 담지 않는다.
#    따라서 `_is_cancelled` 는 항상 False 이고 UNMATCHED_CANCELLED_SEPARATOR 도 그려지지
#    않는다 — 소비자 쪽 코드만 살아 있는 **휴면 경로**다.
#    남겨 두는 이유: 소비자(정렬·구분선)는 이미 있고 테스트도 있으므로, 생산자가
#    돌아오면 문자열 하나로 다시 이어진다.  지우면 그 결합을 다시 만들어야 한다.
#    이 사실은 `dev/tests/test_unmatched_cancelled_order.py` 가 못 박는다 —
#    생산자를 추가하면 그 테스트가 실패하며 이 주석을 고치라고 알려 준다.
CANCELLED_NOTE_MARK = "매칭 취소"
CANCELLED_NOTE = f"{CANCELLED_NOTE_MARK} (검토에서 삭제)"
UNMATCHED_CANCELLED_SEPARATOR = f"── {CANCELLED_NOTE_MARK} 목록 ──"

# ── 줌-뷰 윈도우 ───────────────────────────────────────────────────────────
ZOOM_TITLE_TARGETS = "검증 대상인 사진들 — {slot}"
ZOOM_TITLE_EXCLUDED = "검증하지 않을 사진 — {slot}"
ZOOM_TITLE_CANDIDATES = "검증 후보 사진들 — {slot}"
ZOOM_BTN_EXCLUDE = "검증에서 제외"
ZOOM_BTN_TO_TARGET = "검증 대상으로 변경"
ZOOM_BTN_TO_CENTER = "다시 결정"
# ★ 같은 동작(이 후보를 매치로 확정)을 하는 버튼이 두 화면에 있다 — 좌우 비교(BTN_MATCH_THIS) ·
#   줌 윈도우(여기).  **한 이름으로 둔다.**
ZOOM_BTN_PICK_MATCH = "이 후보로 매치"

# ── 단축키 ────────────────────────────────────────────────────────────────
SHORTCUT_TOOLTIP = (
    "단축키:  → = 검증   /   ← = 제외   /   Z = 되돌리기"
)

# ── 사진 크기 슬라이더 ────────────────────────────────────────────────────
IMAGE_SIZE_LABEL = BULK_SIZE_LABEL   # 같은 낱말은 대표 키 하나로(S20)
# 후보 패널 '슬롯 고르기' — 사진이 많아 지금 슬롯만 보일 때 다른 슬롯으로 넘어간다.
SLOT_JUMP_LABEL = "다른 슬롯으로 이동"
SLOT_JUMP_ITEM_FMT = "{slot} · {n}장"

# ── 유사도 엔진 모드 + 중앙 전처리 ────────────────────────────────────────
# 구형(유사도) 모드 — 명시적 스위치.  '펼치기 = 켜기' 였던 옛 동작을 없앴다.
LEGACY_SWITCH_TITLE = "유사도 매치"
LEGACY_MODE_HINT = "좌표가 없을 때"
# 판정 기준 이름 안에 넣을 짧은 이름(타일 라벨의 괄호까지 넣으면 괄호가 겹친다).
ENGINE_MODE_BASIC_SHORT = "기본"
ENGINE_MODE_EFFICIENCY_SHORT = "고효율"
# ── 상단 모드 배지 — "지금 무슨 모드야?"를 스크롤 없이 2초 안에 ───────────────────
# 채점자 5인이 전부 같은 지적을 했다: 판정 기준 문장이 엔진 카드 안(A안은 화면 밖,
# C안은 접힘 아래)에 있어, 무슨 엔진·무슨 수치로 도는지 알려면 찾아 내려가야 했다.
# 배지는 **판정 기준 값까지** 담는다 — 모드 이름만으로는 오조작을 못 막는다.
MODE_BADGE_CAPTION = "판정 기준"
# ★ (이름, 수치) 로 나눈다 — 이름은 한국어(본문 서체), 수치만 모노.  한 라벨에 모노를
#   걸면 모노 서체에 한글 글리프가 없어 문장 안에서 서체가 갈린다.
#   배지·C안 요약이 **같은 함수**(`SetupPage.judgement_text`)에서 문장을 받는다.
JUDGE_NAME_COORD = "좌표 매칭 · 허용 오차"
JUDGE_VALUE_COORD_FMT = "{tol:.0f} µm"
JUDGE_NAME_LEGACY_FMT = "유사도 매치 {sub} · 임계치"
JUDGE_VALUE_LEGACY_FMT = "{th:.0f}%"
COORD_NO_DATA_MSG = (
    "좌표 정보가 없습니다.\n\n"
    "이미지 파일명 또는 폴더에 좌표 데이터(Camtek LIVE / INI / KLA .001)가\n"
    "없어 좌표 매칭을 진행할 수 없습니다.\n\n"
    "매칭 설정에서 ‘유사도 매치’를 켠 뒤 다시 시작하세요."
)
SCORE_DIST_FMT = "{dist:.0f} µm"
# ★ 낱말은 '허용 초과' 다 — 통계 타일(STAT_OVER_TOLERANCE)·판정 칩(CHIP_OVER)·
#   탤리(TALLY_OVER_FMT)가 전부 그렇게 부른다.  여기만 '허용범위 초과' 였다.
SCORE_DIST_OVER_FMT = "{dist:.0f} µm (허용 초과)"
# 차순위 타일처럼 칩이 없는 좁은 자리 — 색 대신 낱말로 초과를 알린다(Q7, 사용자 결정 2026-12-05).
SCORE_DIST_OVER_SHORT_FMT = "{dist:.0f} µm 초과"
# 구형(유사도) 엔진의 점수 표기 — 좌표 모드의 µm 거리에 대응.  같은 포맷이 네 곳
# (매치 검토 행·차순위 타일·매칭 목록·실패 검토)에 흩어져 갈라져 있었다.
SCORE_SIMILARITY_FMT = "{pct:.1f}%"
ENGINE_MODE_BASIC = "기본 모드"
ENGINE_MODE_EFFICIENCY = "고효율 모드 (사진이 많을 때 권장)"
COORD_TOLERANCE_LABEL = "허용 오차"
COORD_TOLERANCE_TOOLTIP = "같은 Defect 로 볼 최대 좌표 거리 (µm)"
# 기준 폴더에서 읽어낸 die 크기 안내 — 허용 오차를 자재에 맞게 정하도록 돕는다.
# 값을 대신 바꾸지는 않는다(기존 결과가 조용히 달라지면 안 된다).
DIE_SIZE_DETECTED_FMT = "감지된 die {x:,.0f} × {y:,.0f} µm"     # 어느 파일에서 읽었는지는 툴팁
DIE_SIZE_SRC_KLA = "KLA .001 DiePitch"
# 폴더를 훑는 동안 보여 줄 문구.  ★ 빈 줄로 두지 않는다 — 이 스캔은 자재에 따라
# 1초를 넘고(슬롯 25 × 결함 3,000 실측 1.4초), 아무 표시도 없으면 '안내가 원래
# 없는 폴더' 와 구분되지 않는다.  진행을 모를 때도 멈춰 보이게 두지 않는다는
# 로딩바 규칙(CLAUDE.md)과 같은 취지다.
DIE_SIZE_CHECKING = "die 크기 확인 중"
# ⚠ **Camtek INI 좌표가 있는데 die pitch 를 못 정한 경우에만** 띄운다.
# KLA 슬롯·LIVE 파일명 슬롯은 die 크기 없이도 좌표가 나오므로 경고 대상이 아니다.
# 매칭 자체는 절대 wafer 좌표로 정상 동작한다 — 못 하는 건 die 단위 표기뿐이다.
# ★ 짧은 한 문장 — 이 라벨은 서식 없는 글자라 '**' 가 그대로 보였고, 파일 이름 안내는
#   사용자가 할 수 있는 일이 아니다(사용자 결정 2026-11-24, 설명 문장 금지).
DIE_SIZE_NOT_FOUND = "die 크기를 못 찾아 절대 좌표로 매칭합니다."
ENGINE_EFFICIENCY_CPU_ONLY = (
    "가속 장치(Intel GPU)가 없어 CPU만으로 고효율 모드를 실행합니다."
)
ACCEL_UNITS_FMT = "가속: {units}"

# ── 상태 바: 메모리 / 진행 ────────────────────────────────────────────────
MEMORY_USAGE_FMT = "메모리 사용량: {mb} MB"
MEMORY_PRESSURE_TOAST = "메모리 사용량이 높습니다 — 슬롯을 나눠 진행하면 빨라집니다"

# ※ 상태 바의 CPU/GPU 사용량 문구(USAGE_*)와 'Intel GPU 가속' 디바이스 표시는 제거했다.
#   상태바는 사용자가 행동을 바꿀 수 있는 정보만 담는다 — 메모리 압박은 '슬롯을 나눠
#   돌리라'는 행동으로 이어지지만, GPU 가동 여부로 사용자가 할 수 있는 일은 없었다.

# ── Stage 2 더 크게 보기 ───────────────────────────────────────────────────
EXPAND_VIEW_TOOLTIP = "크게 보기"

# ── 양식 파일 / 저장 파일 명명 ─────────────────────────────────────────────
# 결과 엑셀 제목 — "장비Layer_자재검증(장비기준)" (사용자 요청).
#   예: `4F-AOI-03 TB500_RDL4_GFW 검증(AOI-24 기준).xlsx`
# {tag} = "자재_Layer_S/M"(못 읽은 칸은 빠진다).  자재는 제품 이름(TB500)이고 Camtek Job
# 이름·KLA 헤더에서, S/M(스트립 마크)은 슬롯 WaferInfo.ini `InputLot` 의 첫 하이픈 앞에서
# 추천한다(`models/lot_info.py`, 사용자 결정·요청 2026-10-30).  모두 못
# 읽으면 아래 폴백 이름을 쓴다 — 저장 창에서 사용자가 칸을 채워 다시 만들 수 있다.
RESULT_FILE_TITLE_FMT = "{val} {tag} 검증({ref} 기준).xlsx"
RESULT_FILE_TITLE_FALLBACK_FMT = "{val} 검증 ({ref} 기준).xlsx"
# 교차검증은 양방향(기준→검증 + 검증→기준)이라 '어느 쪽 기준'이 없다 — 두 장비를 ↔ 로 묶는다.
#   예: `AOI-24 vs 4F-AOI-03 TB500_RDL4_GFW 교차검증.xlsx`
CROSS_FILE_TITLE_FMT = "{ref} vs {val} {tag} 교차검증.xlsx"
CROSS_FILE_TITLE_FALLBACK_FMT = "{ref} vs {val} 교차검증.xlsx"
TEMPLATE_NOT_FOUND_TITLE = "양식 파일 없음"
TEMPLATE_NOT_FOUND_BODY = (
    "‘양식’ 폴더 안의 ‘양식.xlsx’ 를 찾을 수 없습니다.\n"
    "기본 양식으로 결과를 생성합니다.\n\n"
    "확인한 경로: {path}"
)
# 엑셀 저장 성공을 결과 화면에 남기는 표시 — 저장 시트를 닫은 뒤에도 '저장했는가' 를
# 화면이 답한다(재저장·미저장 이탈을 확인창으로만 알게 되던 문제).
RESULT_SAVED_AT_FMT = "저장 완료 {time}"

# ── 로딩/진행 ──────────────────────────────────────────────────────────────
# ★ 로딩 문구에 진행 수치({done}/{total})를 넣지 마라.  진행 수치는 웨이퍼 맵 **옆의
#   모노 라벨**(LoadingOverlay._count_label)이 전담한다 — 문구에도 넣으면 같은 숫자가
#   한 화면에 두 번 보인다("썸네일 생성 중 147 / 480" + "147 / 480").  단일 출처 규칙.
LOAD_THUMBNAIL = "썸네일 생성 중"
# 교차검증 2차 선별에 들어가기 전 — 1차 동안 천천히 만들던 검증 사진 썸네일을 마저 만든다.
LOAD_THUMBNAIL_CROSS_B = "2차 선별용 썸네일 마무리 중"
LOAD_STAGE_PREP = "다음 단계 준비 중"
# ★ [검증 시작] 뒤의 세 단계.  단계가 바뀌면 진행바는 0 에서 다시 차는데(그 스냅은
#   올바른 동작이다), 여정 표시가 없으면 "다 됐다가 다시 0 이 됐다" 로 읽힌다.
#   바를 잇는 것이 답이 아니라, 화면이 '전체의 어디쯤' 을 말해야 한다 —
#   서수(`LOADING_STAGE_FMT`)와 이 스텝 행이 그 일을 한다.
#   ※ 문구 자체에는 서수를 붙이지 마라.  타이틀블록 캡션이 이미 말하므로 한 화면에
#     같은 사실이 두 번 적힌다.  세 단계는 LOAD_SCAN → LOAD_THUMBNAIL →
#     LOAD_STAGE_PREP 순으로 항상 함께 돈다(KLA 해석·수동 매핑은 그 사이에서
#     오버레이를 내리고 시트를 띄우므로 단계 수를 바꾸지 않는다).
LOAD_JOURNEY_STEPS = ("폴더 스캔", "썸네일", "매칭 준비")
# ※ 스텝 줄에는 수치를 적지 않는다(개선안 2a — 점 + 이름만).  현재 단계의 수치는
#   웨이퍼 맵 옆의 `LOADING_COUNT_FMT` 줄 하나가 말한다(단일 출처).
# 검토 화면 진입 — 행을 나눠 만드는 동안(수백 건이면 몇 초).
# 엑셀 저장 진행 — 어느 시트의 어느 슬롯인지 (구조개편 30안).
# ★ 저장이 오래 걸리는 이유는 시트를 두세 장 쓰기 때문이다(요약·미매칭에
#   사진을 각각 다시 임베드한다).  고정 문구 하나로는 그 사실이 전달되지 않아
#   '3분째 같은 문장' 이 됐다.  행 수치는 여기 넣지 않는다 — 진행 라벨의 몫이다.
EXPORT_PHASE_FMT = "엑셀로 저장 중 — {sheet} 시트 · {slot}"
LOAD_REVIEW_ROWS = "검토 목록 준비 중"
LOAD_FEATURE = "검증 장비 특징 추출 중"
LOAD_SCORING = "유사도 계산 중"
LOAD_COORD = "좌표 매칭 중"             # 좌표 모드는 유사도를 계산하지 않는다
PHASE_FEATURE = "이미지 특징 분석 중"
PHASE_SCORING = "유사도 계산 중"
PHASE_EMBED = "후보 찾는 중"      # 고효율 모드 1단계 — 유사도 계산 직전
PHASE_COORD = "좌표 매칭 중"                # 좌표 기반 매칭 v2
PHASE_COORD_PARSE = "좌표 읽는 중"         # 좌표 매칭 1단계
# 수동 모드: 첫 슬롯만 기다리고 나머지는 백그라운드 (#streaming).
# 선행 단계(특징 분석/임베딩) 동안에도 '유사도 계산' 으로 오인되지 않도록 중립 문구.
PRECOMPUTE_BG_STATUS_FMT = "백그라운드 유사도 계산: {idx} / {total} 슬롯 완료"
PRECOMPUTE_BG_DONE = "유사도 계산 완료"

# ── 자동 업데이트 ─────────────────────────────────────────────────────────
UPDATE_AVAILABLE_TITLE = "업데이트 있음"
# '있음' 은 실제로 새 버전이 있을 때만 쓴다.  최신이거나 확인에 실패한 결과까지 같은
# 제목으로 띄우면 제목과 본문이 정반대 사실을 말한다(제목만 읽은 사용자는 오해한다).
UPDATE_CHECK_TITLE = "업데이트 확인"
UPDATE_DONE_TITLE = "업데이트 완료"
UPDATE_FAILED_TITLE = "업데이트 실패"
UPDATE_AVAILABLE_BODY = "새 버전이 있습니다. 지금 업데이트할까요?"
# 버튼은 동작 이름으로 — '예/아니오' 는 질문을 다시 읽어야 뜻이 정해진다.
UPDATE_BTN_NOW = "지금 업데이트"
UPDATE_BTN_LATER = "나중에"
UPDATE_UNKNOWN_CURRENT = "최신 버전을 받아 적용할까요?"
UPDATE_DOWNLOADING = "새 버전 받는 중"
UPDATE_DONE_RESTART = "업데이트가 적용되었습니다.\n프로그램을 종료합니다. 다시 실행해 주세요."
# exe 배포본은 실행 중인 app 폴더를 바꿀 수 없어 새 버전을 받아두기만 하고, 다음 실행 때
# 런처가 교체한다.  '적용되었다' 고 하면 사실과 다르므로 문구를 나눈다.
UPDATE_DONE_RESTART_STAGED = (
    "새 버전을 받았습니다.\n프로그램을 종료합니다. 다시 실행하면 적용됩니다."
)
# 이번 업데이트로 필요한 패키지 목록(requirements.txt)이 바뀐 경우의 추가 안내.
# 자동 업데이트는 앱 소스만 바꾸고 **의존성은 다시 설치하지 않는다**(번들 런타임 보존).
UPDATE_DEPS_CHANGED = "\n\n새 구성이 필요합니다. 관리자에게 새 배포본을 요청하세요."
# exe 배포본에서 새 패키지 **설치가 실패해** 적용을 포기한 경우.
# 코드만 바꾸면 앱이 안 켜지므로 구버전을 그대로 유지하고, 무엇을 받아야 하는지 알려준다.
UPDATE_NEEDS_NEW_BUNDLE = (
    "이번 업데이트에 필요한 패키지를 설치하지 못해 적용하지 않았습니다.\n"
    "지금 버전은 그대로 사용하실 수 있습니다.\n\n"
    "인터넷 연결을 확인한 뒤 다시 시도해 주세요.\n"
    "계속 실패하면 관리자에게 새 배포본 ‘AOI_Verify’ 폴더 전체(zip)를 요청하세요.\n"
    "app 폴더만 바꾸면 앱이 실행되지 않습니다."
)
UPDATE_FAILED = "업데이트에 실패했습니다. 잠시 후 다시 시도해 주세요."
# git 작업 폴더(개발)에서의 업데이트 — 덮어쓰지 않고 git pull 만 한다.
UPDATE_GIT_FAILED = ("받지 못했습니다. 올리지 않은 커밋이나 수정한 파일이 있는지 "
                     "터미널에서 git status 로 확인해 주세요.")
UPDATE_GIT_NO_INSTALL = "git 작업 폴더에는 다른 브랜치를 설치하지 않습니다."
UPDATE_GIT_DEPS = "\n\n필요한 패키지 목록이 바뀌었습니다. requirements.txt 를 다시 설치해 주세요."
CLOSE_CONFIRM_TITLE = "진행 중인 검증이 있습니다"
CLOSE_CONFIRM_FMT = "지금 닫으면 사라지는 것: {lost}"
# 다음에 켰을 때 실제로 돌아오는 것 — 폴더·호기는 이어하기 띠, 고른 사진은 [그대로 쓰기] 로(`_close_back_line`).
CLOSE_BACK_FMT = "\n(다음에 켜면 {back}만 돌아옵니다)"
CLOSE_BACK_INPUT = "폴더·호기"
CLOSE_BACK_AND = "와 "
CLOSE_BACK_PICKS_FMT = "고른 사진 {n}장"
CLOSE_LOST_SELECT_FMT = "선별 결정 {n}장"
CLOSE_LOST_MATCH = "매칭 진행"
CLOSE_LOST_REVIEW = "검토 결과"
CLOSE_LOST_RESULT = "저장 안 한 결과"
CLOSE_RESULT_KEPT = "아직 엑셀로 저장하지 않았습니다.  같은 폴더를 넣으시면 이 결과를 다시 열 수 있습니다."
CLOSE_LOST_CROSS_FIRST = "1차 검토 결과"
CLOSE_CONFIRM_CLOSE = "닫기"
CLOSE_CONFIRM_KEEP = "계속 작업"
# 접힌 왼쪽 메뉴 — 아이콘 아래에 붙는 짧은 이름(76px 폭 안에 들어가야 한다).
# 왼쪽 메뉴 묶음 제목(현택님 2026-12-13 — 같은 기능끼리 묶고 선으로 가른다)
RAIL_GROUP_WORK = "작업"
RAIL_GROUP_VIEW = "Defect 보기"
RAIL_GROUP_RECIPE = "레시피 튜닝"
RAIL_SHORT_NAMES = {
    "match": "매칭", "image_info": "Defect 정보", "wafer_map": "Map",
    "extract": "추출", "gl": "GL", "threshold": "Overkill", "zone_origin": "Zone",
    "time_machine": "타임머신",
}
SETUP_SECTION_FOLDER = "1  폴더"
SETUP_SECTION_MODE = "2  방식"


# ── 개발자 모드 (메인 화면 Ctrl+Shift+D) ───────────────────────────────────
DEV_MODE_OFF = "개발자 모드를 껐습니다. 자동 업데이트는 기본 브랜치를 따릅니다."
DEV_MODE_BUTTON = "개발자 모드"
TMV_BUTTON = "타임머신 검증"
TMV_TITLE = "타임머신 검증 — 유사도 대조"
TMV_BODY = ("LOT 폴더를 한 줄에 하나씩 적습니다.  각 LOT 의 Step 들을 타임머신 방식(좌표)으로 짝짓고, 같은 기준 사진을 "
            "유사도 매치 기본 모드 점수로도 채점합니다.  어긋난 의심 사진은 한 쌍씩 보여 드리니 ←→ 로 매치 여부를 고르면 엑셀에 적힙니다.")
TMV_HIGH = "유사도 높음 ≥"
TMV_LOW = "유사도 낮음 <"
TMV_ADD = "폴더 추가"
TMV_START = "시작"
TMV_STOP = "멈춤"
TMV_STOPPED = "멈췄습니다"
TMV_NO_LOT = "LOT 폴더를 적어 주세요"
TMV_READING = "좌표를 읽는 중"
TMV_SAVE_TITLE = "타임머신 검증 엑셀 저장"
TMV_NAME_FMT = "타임머신_유사도검증_{ts}.xlsx"
TMV_DONE_FMT = "끝 — 비교 {n}쌍 · 놓침 의심 {missed} · 유사도 낮음 {low}"
TMV_SAVED_FMT = "저장했습니다 — {path}"
TMV_REVIEW_HEAD_FMT = "의심 {k} / {n} · 고른 것 {done}"
TMV_REVIEW_HINT = "→ 매치   ← 아님   ↑ 이전   ↓ 건너뛰기   Esc 끝내고 저장"
TMV_ASK_MISSED = "타임머신은 짝을 못 찾았지만 가장 닮은 사진입니다 — 기준 사진과 같은 Defect 입니까?"
TMV_ASK_LOWSIM = "타임머신이 짝으로 고른 사진입니다 — 기준 사진과 같은 Defect 입니까?"
TMV_PAIR_FMT = "{lot} · {base} → {target} · 웨이퍼 {wafer} · 유사도 {sim} · 좌표 거리 {dist} µm"
TMV_DEV_DIR = "프로그램 개발중"          # 바탕 화면에 이 폴더가 있으면 저장 창을 거기서 연다
TMV_BASE = "기준"
TMV_CANDIDATE = "후보"
TMV_NO_PHOTO = "사진을 읽지 못했습니다"
TMV_ANSWERED = "고른 답:"
TMV_ANS_MATCH = "매치"
TMV_ANS_NO = "아님"
TMV_FAILED_FMT = "실패했습니다: {detail}"
DEV_MODE_TITLE = "개발자 모드 — 업데이트 대상"

DEV_MODE_BODY = "브랜치를 비우면 기본 브랜치를 따릅니다.  끄기: Ctrl+Shift+D"
DEV_MODE_CURRENT_FMT = "지금 설치된 버전: {branch} @ {sha}  ({repo})"
DEV_MODE_CURRENT_UNKNOWN = "지금 설치된 버전: 알 수 없음"
DEV_MODE_REPO = "저장소 (소유자/이름)"
DEV_MODE_BRANCH = "브랜치"
DEV_MODE_BRANCH_DEFAULT_HINT = "비우면 기본 브랜치"
DEV_MODE_LOAD_BRANCHES = "브랜치 목록 불러오기"
DEV_MODE_LOADING_BRANCHES = "브랜치 목록을 불러오는 중"
DEV_MODE_BRANCHES_LOADED_FMT = "브랜치 {n}개를 불러왔습니다."
DEV_MODE_BRANCHES_FAILED = "브랜치 목록을 불러오지 못했습니다. 이름을 직접 적어 주세요."
DEV_MODE_CHECK = "업데이트 확인"
DEV_MODE_INSTALL = "이 브랜치로 설치"
DEV_MODE_RESET = "기본으로 되돌리기"
DEV_MODE_CLOSE = MSG_BTN_CLOSE   # 같은 낱말은 대표 키 하나로(S20)
DEV_MODE_OPEN_LOG = "로그 폴더 열기"
DEV_MODE_LOG_PATH_FMT = "app.log 위치: {path}"
DEV_MODE_CHECKING = "확인 중"
DEV_MODE_RESULT_UPDATE_FMT = "새 버전이 있습니다: {sha}  {message}"
DEV_MODE_RESULT_LATEST_FMT = "이미 이 버전입니다: {sha}"
DEV_MODE_RESULT_UNKNOWN_FMT = "확인할 수 없습니다 — {error}"
DEV_MODE_INSTALL_ASK_FMT = "{repo} 의 {branch} 브랜치({sha})를 설치할까요?"
LOAD_AUTO_MATCH = "자동 매치 진행 중"

# ── 자동 업데이트 진행 단계 (utils/updater.py → LoadingOverlay) ──────────────
# ★ 이 문구들은 `updater.download_and_apply(progress=…)` 이 단계마다 보고하는 phase 다.
#   `main_window._update_progress`(시그널) → `_on_update_progress` →
#   `LoadingOverlay.set_progress(done, total, message)` 로 **화면에 그대로 뜬다.**
#   예전엔 updater 안에 한글 리터럴로 박혀 있었고, 그래서 같은 오버레이의 첫 문구
#   (UPDATE_DOWNLOADING='업데이트 다운로드 중…')와 어긋난 채 '다운로드 중…' 으로
#   바뀌었다.  한 화면의 문구는 한 곳에서 정한다.
UPDATE_PHASE_DOWNLOAD = UPDATE_DOWNLOADING
UPDATE_PHASE_EXTRACT = "업데이트 압축 해제 중"
UPDATE_PHASE_PREPARE = "업데이트 준비 중"
UPDATE_PHASE_DEPS = "필요한 패키지 설치 중"
UPDATE_PHASE_APPLY = "업데이트 적용 중"
UPDATE_PHASE_WAIT_LOCK = "보안 검사가 새 파일 확인을 마치길 기다리는 중"
UPDATE_PHASE_DONE = "업데이트 완료"
# 사용자에게는 크게 두 단계로만 보인다 — 받는 일(다운로드) / 그 뒤 전부(설치: 압축 해제·
# 준비·패키지·적용).  `UPDATE_PHASE_DOWNLOAD` 만 1단계, 나머지 phase 는 2단계다.
UPDATE_JOURNEY_STEPS = ("다운로드", "설치")

# 업데이트 실패 사유 — `updater.last_error()` 에 담겨 main_window 가 CAUSE_PREFIX 뒤에
# 붙여 사용자에게 보여 준다(개발자용 로그가 아니다).
UPDATE_ERR_SSL_FMT = "SSL 인증서 오류 — {host} ({reason})"
UPDATE_ERR_TIMEOUT_FMT = "응답 시간 초과 — {host}"
UPDATE_ERR_CONNECT_FMT = "연결 실패 — {host} ({reason})"
UPDATE_ERR_HTTP_FMT = "HTTP {code} — {host}"
UPDATE_ERR_OTHER_FMT = "{kind} — {host} ({detail})"
UPDATE_ERR_GITHUB = "GitHub 연결 실패"
UPDATE_ERR_NO_SHA_API = "GitHub API 응답에 커밋 SHA 없음"
UPDATE_ERR_NO_SHA_ATOM = "github.com Atom 피드에서 커밋 SHA 를 찾지 못함"
UPDATE_ERR_MISSING_FILE_FMT = "필수 파일 누락: {rel}"
UPDATE_ERR_EMPTY_FILE_FMT = "파일이 비어 있음: {rel}"
UPDATE_ERR_STAT_FAIL_FMT = "파일 확인 실패: {rel} ({error})"
UPDATE_ERR_PIP_START_FMT = "패키지 설치를 시작하지 못했습니다 ({error})"
UPDATE_ERR_PIP_RC_FMT = "패키지 설치 실패 (pip 종료코드 {rc})"
UPDATE_ERR_VERIFY_FMT = "업데이트 준비 검증 실패 — {reason}"
UPDATE_ERR_LOCKED_FMT = ("보안 검사(백신 등)가 새 버전 폴더를 잡고 있어 마무리를 못 했습니다 — "
                         "잠시 후 다시 시도해 주세요. ({error})")

# ── 첫 실행 부트스트랩 콘솔 (utils/bootstrap.py) ───────────────────────────
# ★ 첫 실행 **콘솔 창**에 그대로 찍히는 문구다 — 사용자가 읽는다.  이 모듈은 의존성 설치
#   **전에** 도는데, ko.py 는 표준 라이브러리조차 import 하지 않는 순수 상수 모듈이라 안전하다.
BOOT_DEPS_INSTALLING = "필요한 패키지를 설치합니다 — 처음 1회, 인터넷이 필요하고 몇 분 걸립니다."
BOOT_DEPS_FAILED = "패키지 설치에 실패했습니다. 인터넷·프록시 설정을 확인한 뒤 다시 실행하세요."
BOOT_DEPS_DONE = "설치가 끝났습니다."

# ── 자동화 수준 (#3 올인원 모드) ───────────────────────────────────────────
AUTOMATION_TITLE = "자동화 수준"
AUTOMATION_USER_SELECT = "사진 직접 선택 + 매치는 자동"
AUTOMATION_AUTO_ALL = "모든 사진 자동 — 후보 선별 건너뛰기"
# 세그먼트에 들어가는 짧은 라벨.  긴 설명은 위 두 문구가 툴팁으로 맡는다 —
# 34px 세그먼트에 문장을 넣으면 '작게'라는 의도가 폭으로 되돌아온다.
AUTOMATION_USER_SELECT_SHORT = "사진 직접 선택"
AUTOMATION_AUTO_ALL_SHORT = "모든 사진 자동"
# ── 매치 검토 페이지 ───────────────────────────────────────────────────────
BTN_MARK_NO_MATCH = "매치 없음 ✕"
BTN_RESTORE_MATCH = "되돌리기 ↩"
# ※ [다음 예외로] 탐색 버튼은 사용자 결정으로 제거했다 — 그 문구도 함께 지웠다.
BTN_FINISH_REVIEW = "검토 완료"
# 교차검증 1차 검토의 완료 — 누르면 1차가 굳고 2차로 넘어간다(B2).
BTN_FINISH_REVIEW_CROSS_A = "1차 검토 완료 → 2차로"
RUNNERUP_TOOLTIP = "클릭하면 이 사진으로 매치를 교체합니다."
# A2 밀집 리스트 — 상단 집계 바 / 판정 칩 / 컴팩트 토글 (#A2)
TALLY_KEPT_FMT = "유지 {n}"
TALLY_OK_FMT = "매치 {n}"
TALLY_OVER_FMT = "허용 초과 {n}"
TALLY_NO_MATCH_FMT = "매치 없음 {n}"
# 자동이 짝을 하나도 못 찾은 기준 사진 — 목록에 줄이 없다.  정하신 낱말은 '매치 없음' 이지만 바로 옆 칩(손으로
# 되돌린 것)과 같은 말이 되므로 까닭으로 부른다(흠 6, 2026-12-31).
TALLY_COORD_FAILED_FMT = "후보 없음 {n}"
# 네 낱말이 서로 어떻게 다른지 화면에서 설명한다 (U-13) — 이름만 봐서는
# '매치 없음' 과 '매치 실패' 가 같은 말로 읽힌다.
TALLY_JUMP_TIP = "누르면 이 종류의 다음 줄로 갑니다"
TALLY_TOOLTIP = (
    "매치 — 허용 오차 안\n"
    "허용 초과 — 짝은 찾았지만 허용 오차를 넘음\n"
    "매치 없음 — 검토에서 직접 되돌림\n"
    "후보 없음 — 허용 오차의 3배 안에 후보가 없음"
)
CHIP_OVER = "허용 초과"
CHIP_NO_MATCH = "매치 없음"
# ★ 기호 한 글자('×'·'↩')였다 — 줄 삭제인지 닫기인지 읽히지 않았다(사용자 지적 2026-11-11, 안 A).
BTN_NO_MATCH_COMPACT = "✕ 매치 없음"
BTN_RESTORE_COMPACT = "↩ 되돌리기"
REVIEW_EMPTY_HINT = "자동 매치된 항목이 없습니다"
# 검토 리스트 컬럼 헤더 — ★ 이미지 세 종류를 **각자 자기 사진 위**에 놓기 위해
# 하나였던 'COL_IMAGES = 기준 · 검증 · 후보' 를 셋으로 쪼갰다(한 라벨이면 어느 것도
# 자기 사진 위에 없다).  폭 정렬은 match_review_page._sync_header_widths 가 맞춘다.
COL_SLOT = "슬롯"
COL_REF = "기준"
COL_VAL = "검증"
COL_CANDIDATES = "후보"
COL_DISTANCE = "거리(µm)"
# 구형(유사도) 엔진에서는 같은 열이 거리가 아니라 유사도를 보여준다.
COL_SIMILARITY = "유사도(%)"
COL_VERDICT = "판정"
VIEWER_CAND_TITLE_FMT = "검증 후보 {n}"
VIEWER_CAND_TITLE_CAP_FMT = "검증 후보 {n} · {cap}"
COMPARE_REF_CAPTION_FMT = "기준 — {name}"
COMPARE_VAL_CAPTION_FMT = "검증 — {name}"     # 교차검증 역방향
# 비교 뷰어 상단 조작 힌트.  확대/이동은 **마우스가 올라간 쪽 사진에만** 적용된다
# (사용자 결정) — 기준을 그대로 두고 후보만 파고들어 볼 수 있다.
COMPARE_HINT = "← → 후보 · 휠 확대 · F 맞춤 · 드래그 이동 · 우클릭 메뉴"
# 액션 버튼이 달려 열린 비교 뷰어 전용 — Enter 로 확정할 수 있다는 사실을 싣는다.
# 크게 보기 창이 이미 ←/→ + Enter + Esc 문법을 쓰므로,
# 같은 목적의 이 화면만 키가 다르면 손이 마지막에만 마우스로 옮겨 간다.
COMPARE_HINT_ACTION = "← → 후보 · Enter 선택 · 휠 확대 · F 맞춤 · 드래그 이동 · 우클릭 메뉴"
# 매치 검토에서 연 비교 창 — 창을 닫지 않고 목록의 앞 · 다음 줄로(현택님 고르심 2026-12-31).
COMPARE_HINT_ROWS = "↑ ↓ 줄 · ← → 후보 · Enter 매치"
COMPARE_ROW_PREV = "▲ 이전 줄"
COMPARE_ROW_NEXT = "다음 줄 ▼"
COMPARE_ROW_AT_FMT = "줄 {n} / {total}"
COMPARE_CAND_AT_FMT = "후보 {at}"
# 단일 풀스크린 뷰어 — 화면에 사진 말고는 아무 표시가 없어 확대가 되는 줄 모른다.
VIEWER_HINT = "휠 확대 · F 맞춤 · 드래그 이동 · Ctrl+C 복사 · Esc 닫기"
# Scan 범위 박스가 있는 뷰어 — 박스 밑 결함을 보려고 끄는 버튼.
VIEWER_CROP = "크롭하기"
VIEWER_CROP_CANCEL = "크롭 취소"
VIEWER_CROP_TIP = "드래그한 곳을 원본 화질 그대로 복사"
VIEWER_CROP_HINT = "복사할 곳을 드래그하세요"
VIEWER_COPIED_FULL = "원본 복사됨"
VIEWER_ORIG_WAIT = "원본을 불러오는 중"
VIEWER_COPIED_CROP = "복사됨 ({w}×{h}px)"
VIEWER_BOX_OFF = "박스 끄기"
VIEWER_BOX_ON = "박스 켜기"
VIEWER_BOX_TIP = "Scan 범위 박스를 숨기거나 다시 보여줍니다 (B)"
# Defect 의 Scan 사진 — 모든 크게 보기(Scan 이 있을 때).  '확인 중 · 있음 · 없음' 표시는 Overkill · Zone 에서만
VIEWER_SCAN_CHECKING = "Scan 사진 불러오는 중"
VIEWER_SCAN_YES = "Scan 있음"
VIEWER_SCAN_NONE = "Scan 없음"
VIEWER_SCAN_VIEW = "Scan image 보기"
VIEWER_SCAN_BACK = "Color 사진 보기"
VIEWER_SCAN_TIP = "이 Defect 가 찍힌 Scan 사진 전체를 보여 줍니다 — 이 Defect 는 빨강, 다른 Defect 는 노랑 선"
# ※ 검토 화면의 키보드 상호작용(↑↓ 줄 이동 · R 매치 없음 · Enter 검토 완료)과 키캡 힌트
#   줄, '확인 필요만' 필터는 제거했다.  '매치 없음'은 행마다 있는 ✕ 토글, '검토 완료'는
#   상단 버튼이 한다.  Enter 가 검토 전체를 끝내던 것은 특히 위험했다.

# ※ 배치안 스위처(LAYOUT_*)와 C안 요약(SETUP_DETAIL_*·SUMMARY_*) 문구는 제거했다 —
#   사용자가 '순서형' 배치를 확정하면서 비교용 스위처와 미선택 2안이 함께 사라졌다.
#   지금 판정 기준을 말하는 것은 상단 모드 배지(judgement_text) 하나다.

# ── 여정 레일(창 상단 상시 진행 지도, 구조개편 1안-A) ─────────────────────────
# ★ 이름은 **화면 표제와 같은 말**이어야 한다 — 레일이 "후보 선별" 이라 하고 화면이
#   "Stage 1 — 후보 선별" 이라 하면 사용자가 둘을 맞춰 보는 데 한 박자를 쓴다.
#   레일은 짧은 쪽(단계 이름)만 적고, 긴 표제는 화면이 계속 담당한다.
JOURNEY_RAIL_STEPS = ("설정", "후보 선별", "매칭", "매치 검토", "결과")
# Defect 추출 — 매칭·검토·결과 화면이 없다(사용자 결정: 3단계로 줄이기).
EXTRACT_JOURNEY_RAIL_STEPS = ("설정", "후보 선별", "저장")
# 교차검증 — 선별·매칭·검토를 기준→검증(1차), 검증→기준(2차) 두 번 돈다.
CROSS_JOURNEY_RAIL_STEPS = ("설정", "1차 선별", "1차 매칭", "1차 검토",
                            "2차 선별", "2차 매칭", "2차 검토", "결과")
JOURNEY_RAIL_BACK_TOOLTIP_FMT = "{step} 단계로 돌아갑니다 — 이후 결정은 폐기됩니다."
# 검토 화면에서 설정으로 되돌아갈 때.  선별·매칭은 각 화면이 이미 자기 확인 문구를
# 갖고 있어 그대로 쓰고, 검토에는 그런 경로가 없었으므로 여기서 묻는다.
JOURNEY_BACK_TO_SETUP_TITLE = "설정으로 돌아갈까요?"
JOURNEY_BACK_TO_SETUP_BODY = (
    "지금까지의 매칭·검토 결과가 모두 사라지고 처음부터 다시 시작합니다.\n"
    "저장하지 않은 결과는 복구할 수 없습니다.")
# 교차검증 2차에서 설정으로 — 이미 끝낸 1차 결과까지 사라진다는 것을 먼저 말한다(B1).
CROSS_FIRST_LOSS_LINE = "1차(기준 → 검증) 매칭·검토 결과도 함께 사라집니다."
JOURNEY_BACK_TO_SETUP_CROSS_BODY = (
    CROSS_FIRST_LOSS_LINE + "\n" + JOURNEY_BACK_TO_SETUP_BODY)
# F2 — 매칭·검토에서 후보 선별로 돌아간다(스캔은 그대로).
JOURNEY_BACK_TO_SELECT_TITLE = "후보 선별로 돌아갈까요?"
JOURNEY_BACK_TO_SELECT_BODY = "매칭 · 검토 결과는 버리고 고른 사진은 그대로 둡니다."
BTN_BACK_TO_SELECT = "선별로 돌아가기"

# ※ '모션 줄이기' 토글은 제거했다 — 모션은 항상 켜진다(사용자 결정).
LOAD_SCAN = "폴더 스캔 중"          # 여정 규칙은 LOAD_JOURNEY_STEPS 주석 참조
LOAD_EXPORT = "엑셀로 저장 중"
EXPORT_WRITING = "엑셀 파일 쓰는 중"

# ── 경고/안내 모달 ─────────────────────────────────────────────────────────
WARN_SAME_PATH_TITLE = "경로 확인"
WARN_SAME_PATH_BODY = (
    "기준 장비와 검증 장비의 경로가 동일합니다.\n"
    "정말로 같은 폴더를 비교할까요?"
)
WARN_PATH_NOT_EXIST = "선택한 경로가 존재하지 않습니다:\n{path}"
# 안내 시트 제목 — 앱 이름 대신 무슨 일인지 짧게(현택님 2026-11-24).
PATH_MISSING_TITLE = "경로 없음"
SCAN_FAIL_TITLE = "스캔 실패"
NO_IMAGES_TITLE = "사진 없음"
NO_SLOTS_TITLE = "슬롯 없음"
WARN_NO_SLOTS = "두 폴더에 공통된 슬롯이 존재하지 않습니다."
# 폴더 스캔이 실패했을 때 (U-05) — 예전엔 로딩만 켜진 채 앱이 잠긴 것처럼 보였다.
WARN_SCAN_FAILED_FMT = (
    "폴더를 읽는 중 문제가 생겼습니다.\n"
    "폴더가 그대로 있는지, 접근 권한이 있는지 확인한 뒤 다시 시도해 주세요.\n\n"
    "{detail}"
)
WARN_NO_IMAGES = "선택된 슬롯에 이미지가 없습니다."
SLOT_MAP_TITLE = "Slot 매핑"
SLOT_MAP_REF_LABEL = "기준 (남은 슬롯)"
SLOT_MAP_VAL_LABEL = "검증 (남은 슬롯)"
SLOT_MAP_ADD = "연결 ↔"
SLOT_MAP_REMOVE = "선택 해제"
SLOT_MAP_PAIRS_LABEL = "연결된 슬롯"
# 기능 UI 검토 A2 — 바로 앞 'KLA 장비는 어느 쪽?' 창의 [취소] 는 멈추는데 이 창의 [취소] 는
#   그대로 진행했다.  버튼이 하는 일을 이름에 적는다.
SLOT_MAP_STOP = "검증 중지"
SLOT_MAP_PROCEED = "이대로 진행"

# ── 일부 슬롯만 진행 (Setup) ───────────────────────────────────────────────
SLOT_SELECT_TITLE = "슬롯 선택"
# 다이얼로그 상단 — 지금 무엇이 진행되는지 **큰 글자로** 말한다(이전엔 '선택 3 / 24' 뿐).
SLOT_SELECT_COUNT_HEAD_FMT = "{total}개 중 {n}개 선택"
SLOT_SELECT_COUNT_HEAD_ALL = "모든 슬롯 선택 ({total}개)"
SLOT_SELECT_SEARCH_PLACEHOLDER = "슬롯 이름으로 찾기"
SLOT_SELECT_FILTER_HIT_FMT = "‘{q}’ 검색 결과 {n}개"
SLOT_SELECT_FILTER_NONE_FMT = "‘{q}’ 와 맞는 슬롯이 없습니다"
SLOT_SELECT_PICK_VISIBLE = "검색 결과 선택"
# 0개로 확인하면 호출부가 '전체 진행'으로 정규화한다 — 의도와 정반대라 막고 이유를 말한다.
SLOT_SELECT_NEED_ONE = "최소 한 개는 선택해야 합니다."
# ※ SLOT_SELECT_KEY_HINT 는 제거했다 — 타일 키보드 조작을 없앴으므로(사용자 결정)
#   안내할 키가 남지 않았다.  화면에 지키지 못할 약속을 적어 두지 않는다.
SLOT_SELECT_ALL = "전체 선택"
SLOT_SELECT_NONE = BULK_DESELECT_ALL   # 여러 장 고르기와 같은 낱말(S20)
# 타일 둘째 줄 — 그 슬롯에 사진이 몇 장인지(사용자 요청: "slot별로 몇 개 있는지 보이게").
# ★ 세는 것은 **결함 사진 장수**다(`models.slot.count_images`) — 웨이퍼 전경 사진은
#   빠지므로 검증이 실제로 도는 장수와 같다.  좌표 항목 수가 아니다.
# ★ 폴더를 열거해야 알 수 있어 워커가 채운다.  채워지기 전에는 빈칸이 아니라
#   '확인 중' 을 보여 준다(로딩바 계약과 같은 취지 — 모를 때도 멈춰 보이지 않게).
SLOT_SELECT_TILE_COUNT_FMT = "기준 {ref}장 · 검증 {val}장"
SLOT_SELECT_TILE_COUNT_NO_VAL_FMT = "기준 {ref}장 · 검증 {val}"    # 검증 칸이 '—' 면 '장' 을 붙이지 않는다
SLOT_SELECT_TILE_COUNT_PENDING = "확인 중"
SLOT_SELECT_TILE_COUNT_ONE_FMT = "사진 {n}장"
SLOT_SELECT_TILE_COUNT_NONE = "—"      # 검증 폴더에 그 슬롯이 없다
# 웨이퍼 이름 표시의 한 모양 — models.slot.wafer_title (번호를 모르면 이름만).
WAFER_SLOT_NO_FMT = "(#{no})"                 # 엑셀 B열의 `(#6)` 과 같은 표기(현택님 2026-12-31)
WAFER_TITLE_FMT = "{name}" + WAFER_SLOT_NO_FMT
SLOT_MAP_FOLDER_TIP_FMT = "폴더: {folder}"
# 진행 범위 타일 — 상태를 옆 라벨이 아니라 타일 자신이 말한다.
SCOPE_TITLE = "진행 범위"
SCOPE_ALL = "모든 슬롯"
SCOPE_SUBSET = "일부 슬롯만"
SCOPE_SUBSET_COUNT_FMT = "일부 슬롯 ({n}/{total})"
# 입력 유효성 — 왜 [검증 시작] 을 누를 수 없는지 눈에 보이게.
SETUP_INVALID_FOLDER = "폴더 없음"
SETUP_NO_PHOTOS = "사진 0장"
# 매칭 설정의 폴더 칸이 답한다(매칭 · 설정 A안 2026-12-31) — 사진 수가 아니라 폴더 수다.
SETUP_WAFER_COUNT_FMT = "웨이퍼 폴더 {n}개"
SETUP_WAFER_FOLDER = "웨이퍼 한 장 폴더 · 한 칸 위 LOT 폴더가 필요합니다"
SETUP_LOTS_FMT = "LOT 폴더 {n}개가 들어 있음 · 그중 하나를 넣으세요"
SETUP_LIFTED_FMT = "윗 LOT 폴더로 바꿈 · {name}"
# 맞는 짝인지 시작 전에 말한다(현택님 고르심 2026-12-31) — 검증 칸 아래 한 줄.
SETUP_PAIR_LAYER_FMT = "기준 {ref} · 검증 {val} — 공정이 다릅니다"
SETUP_PAIR_NONE = "기준과 같은 웨이퍼 없음"
SETUP_PAIR_SAME_FMT = "기준과 같은 웨이퍼 {n}장"
START_BLOCKED_HINT = "기준·검증 폴더를 먼저 지정하세요."
# 폴더 존재 확인이 아직 안 끝났을 때 — 네트워크 폴더는 응답이 느릴 수 있다 (P-15).
START_CHECKING_HINT = "폴더를 확인하는 중"
# 폴더는 다 골랐는데 아직 구성 요소를 불러오는 중일 때 — 곧 저절로 풀린다.
START_PREPARING_HINT = "구성 요소를 불러오는 중입니다. 잠시만 기다려 주세요."
# 그 불러오기가 실패한 경우(설치 손상 등) — 시작 버튼은 잠긴 채로 둔다.
BACKEND_LOAD_FAILED_FMT = (
    "영상 처리 구성 요소를 불러오지 못했습니다.\n"
    "프로그램을 다시 설치하거나 관리자에게 문의하세요.\n\n{err}")
# 후보 선별에서 검증 대상을 한 장도 고르지 않고 끝냈을 때(사용자 요청).
# ★ 막지 않고 **묻는다** — '전부 제외' 도 유효한 결정일 수 있다(그 폴더에 검증할
#   것이 없다는 결론).  다만 그대로 넘어가면 매칭할 사진이 0장이라 다음 화면이
#   통째로 비므로, 되돌릴 기회를 한 번 준다.
SELECT_NONE_CHOSEN_TITLE = "검증 대상이 없습니다"
SELECT_NONE_CHOSEN_BODY = (
    "검증 대상으로 고른 사진이 없습니다.\n"
    "한 장 이상 골라야 매칭할 수 있습니다."
)
SLOT_SELECT_NEED_REF = "먼저 기준 폴더를 선택하세요."

# 이전 결과 엑셀을 기준으로 쓰기 (기준 폴더 줄에 엑셀을 끌어다 놓기·붙여넣기)
EXCEL_REF_LOADING = "엑셀에서 기준 사진 꺼내는 중"
EXCEL_REF_DONE_TIP_FMT = "{name}\n사진 {photos}장 · 슬롯 {groups}개 · 좌표 {coords}장"
# F8② — 엑셀을 기준으로 넣은 뒤 기준 칸 아래 한 줄(오류가 있으면 오류가 먼저)
EXCEL_REF_NOTE_FMT = "엑셀 {name} — 사진 {photos}장 · 슬롯 {groups}개"
EXCEL_REF_ERR_NOFILE = "엑셀 파일을 찾을 수 없습니다."
EXCEL_REF_ERR_OPEN = "엑셀을 열 수 없습니다. 다른 프로그램에서 열려 있거나 손상된 파일일 수 있습니다."
EXCEL_REF_ERR_NOPHOTO = "이 엑셀에서 기준 사진을 찾지 못했습니다. 앱이 저장한 결과 엑셀인지 확인하세요."
EXCEL_REF_PICK_SHEETS_TITLE = "기준으로 쓸 시트 선택"
EXCEL_REF_PICK_SHEETS_HINT = "같은 슬롯 이름이 여러 시트(LOT)에 있습니다. 한 LOT 만 고르세요."
EXCEL_REF_SHEET_COUNT_FMT = "사진 {n}장"
EXCEL_REF_SHEET_SEARCH = "시트 이름으로 찾기"
EXCEL_REF_PARTIAL_FMT = "좌표가 없는 사진 {n}장은 이미지 유사도로만 비교합니다."
SLOT_SELECT_EMPTY = "기준 폴더에서 슬롯(하위 폴더)을 찾지 못했습니다."

# ── 기준 사진 재사용 (#6) ──────────────────────────────────────────────────
REF_REUSE_TITLE = "이전 기준 사진 재사용"
REF_REUSE_BODY_FMT = "이 기준 폴더에서 전에 고른 기준 사진 {n}장을 그대로 쓸까요?"
# KLA slot 해석 단계 — 로딩창에 현재 진행 단계(정보파일/OCR)를 실시간 표시.
LOAD_KLA_INFO = "KLA 정보파일 읽는 중"
LOAD_KLA_OCR = "KLA 웨이퍼 번호 읽는 중"
# 묻기 전에 정보파일(WaferID 헤더)로 KLA 쪽을 먼저 확인한다(B9 · R6, 사용자 결정 2026-12-05).
LOAD_KLA_DETECT = "KLA 장비인지 정보파일로 확인하는 중"
KLA_FOUND_SIDE = {"ref": "기준", "val": "검증", "both": "기준 · 검증"}
KLA_FOUND_FMT = "{side} 폴더를 KLA 장비로 확인 — WaferID 읽는 중"

# slot 매칭 실패 시 'KLA 가 어느 쪽?' 확인 — 호기가 K-n 이면 자동, 아니면 묻는다.
# 그림 카드 넷 + [취소](BTN_CANCEL) — 설명문 없음(현택님 2026-11-24, K1 A안).
KLA_ASK_TITLE = "KLA 장비는 어느 쪽?"
KLA_SIDE_REF = "기준"
KLA_SIDE_VAL = "검증"
KLA_SIDE_BOTH = "둘 다"
KLA_SIDE_NONE = "KLA 아님"

# ※ INFO_PHASE_TRANSITION_TITLE('단계 전환')·INFO_PHASE_A_TO_MATCH 는 제거했다 —
#   U-14 로 '선택지 없는 안내 모달' 을 없앨 때 문구만 남아 참조가 0건이었다
#   (`dev/tests/test_sheet_default_and_flow.py::test_phase_transition_modal_is_gone`).
INFO_ALREADY_MATCHED_SECTION = "이미 매치됨 (자동 제외)"

# ── 저장/엑셀 ──────────────────────────────────────────────────────────────
# 마지막 저장 직전에 뜨는 제목 확인창(사용자 요청).  여기서는 **이름만** 정한다 —
# 파일은 이 창에서 이름을 확정한 뒤에야 만들어진다(검증 시작 때 미리 만들지 않는다:
# 저장까지 안 간 세션마다 빈 xlsx 가 남았다).
SAVE_NAME_TITLE = "저장할 파일 이름"
SAVE_NAME_FOLDER_FMT = "저장 폴더: {path}"
# 이름 아래 칸들 — 추천값이 들어 있고, 고치면 위 이름이 따라 바뀐다(결과 B안 2026-12-31).
# 이 버튼은 이름을 손으로 고친 뒤에만 보인다(누르면 칸대로 되돌린다, 사용자 요청 2026-10-30).
SAVE_NAME_AUTO = "제목 자동 생성"
SAVE_NAME_FIELD_VAL = "검증 장비"
SAVE_NAME_FIELD_REF = "기준 장비"
SAVE_NAME_FIELD_MACHINE = "장비"
SAVE_NAME_FIELD_LAYER = "Layer"
SAVE_NAME_FIELD_MATERIAL = "자재"
SAVE_NAME_FIELD_SM = "S/M"
SAVE_NAME_OK = "이 이름으로 저장"
SAVE_NAME_EXISTS = "같은 이름 있음 · 다시 누르면 덮어씀"
SAVE_NAME_OVERWRITE = "덮어쓰기"
SAVE_NAME_CANCEL = BTN_CANCEL   # 같은 낱말은 대표 키 하나로(S20)
SAVE_NAME_EMPTY = "이름을 비워 둘 수 없습니다."
SAVE_NAME_BAD_CHARS = "파일 이름에 쓸 수 없는 문자가 있습니다:  \\ / : * ? \" < > |"
SAVE_DIALOG_TITLE = "결과 엑셀 저장 위치 선택"
SAVE_FILENAME_FMT = "AOI검증결과_{ref}_vs_{val}_{ts}.xlsx"
# 저장 결과 시트 제목 — 앱 이름 대신(현택님 2026-11-24).
SAVE_SUCCESS_TITLE = "저장 완료"
SAVE_FAIL_TITLE = "저장 실패"
SAVE_SUCCESS_FMT = "엑셀 저장 완료:\n{path}"
SAVE_SUCCESS_OTHER_FMT = "저장 완료:\n{path}"       # 그림 · HTML
SAVE_MISSED_FMT = "사진 {n}장 못 넣음"                 # 파일이 깨졌거나 그것만 읽히지 않은 사진
SAVE_UNREAD_FMT = "폴더를 못 읽은 웨이퍼: {names}"      # Defect 추출
SAVE_FAIL_FMT = "저장 실패 · {error}"
# ★ 가장 흔한 실패는 결과 파일이 엑셀에서 열려 있는 경우다.  OS 원문만 보여 주면
#   무엇을 해야 할지 알 수 없으므로 **다음 행동을 먼저** 말한다.
SAVE_FAIL_LOCKED_FMT = (
    "결과 파일에 쓸 수 없습니다.\n\n"
    "그 파일이 엑셀에서 열려 있으면 닫은 뒤 다시 시도해 주세요.\n"
    "(다른 프로그램이 쓰고 있거나 폴더 권한이 없을 때도 같은 오류가 납니다.)\n\n"
    "원문: {error}"
)
# ⚠ **엑셀 표기만 예외로 'Slot' 을 남긴다.**  화면 문구는 전부 '슬롯' 으로 통일했지만
#   (STAT_SLOT_MISMATCH·WARN_SLOT_MISMATCH_*·SLOT_MAP_TITLE·
#   LOT_COUNTS_PREFIX·WARN_NO_SLOTS·WARN_NO_IMAGES·LOAD_KLA_INFO), 시트 이름·헤더는
#   현장 양식과 맞춰야 하므로 확인 전까지 건드리지 않는다.  '미매칭' 은 화면과 같은
#   '매치 없음' 으로 바꿨다(현택님 2026-11-24) — 시트 이름·메모는 되읽는 곳이 없다
#   (`utils/excel_ref` 는 시트 이름 대신 머리줄로 배치를 고르고, 메모는 읽지 않는다).
SLOT_MISMATCH_SHEET = "Slot 불일치 목록"
SLOT_MISMATCH_UNREAD = {"ref": "기준 못 읽음", "val": "검증 못 읽음"}
SHEET_UNMATCHED = "매치 없음 사진"
# 미매칭 행 D열 — 결함 geometry(area/width/length/contrast) 표기.  Surface.flt 에서
# 환산해 파일명 아래 회색 글씨로 덧붙인다.  값을 못 얻을 때의 명시적 마커:
GEOM_NOT_SUPPORTED = "측정정보 미지원 자재"   # Surface.flt 자체가 없는 자재(예: KLA)
GEOM_NO_DATA = "측정정보 없음"               # Surface.flt 는 있으나 매칭 실패
GEOM_UNREAD = "측정정보를 못 읽음"            # 폴더나 파일을 못 읽었다(서버 끊김 등)
# KLA 결함 — 변환값(Camtek 좌표계) 아래에 KLA 자체 원본 좌표(XREL/YREL)도 표기.
# ★ 줄바꿈은 붙이지 않는다 — 줄을 잇는 쪽(엑셀 exporter)이 "\n" 을 앞에 붙인다.
EXPORT_KLA_NATIVE_FMT = "KLA원본 x {x:.0f} / y {y:.0f} ㎛"
# 결과 화면 — 체크박스 셋이 무엇에 걸리는 옵션인지 밝히는 캡션.  셋 다 [엑셀로
# 저장]에만 걸리는데 캡션이 없어 '화면 보기 옵션' 으로 오독됐다.
EXPORT_OPTIONS_CAPTION = "엑셀 저장 옵션"
# ── 저장 목적지 미리보기 (구조개편 31안) ─────────────────────────────────────
# ★ 누르기 전에 '무엇이 어디에 생기는가' 를 말한다.  두 상태다 — 저장 전과,
#   한 번 저장한 뒤(같은 파일에 덮어쓴다).  두 번째 저장이 대화상자 없이 조용히
#   덮어쓰던 것이 이 화면에서 가장 놀라운 동작이었다.
# ★ 전체 경로는 툴팁이 갖는다 — 긴 UNC 경로가 버튼 줄을 밀어내면 정작 버튼이 밀린다.
SAVE_TARGET_FMT = "저장 파일명: {name}"
SAVE_TARGET_AGAIN_FMT = "다시 저장: 같은 파일에 덮어씀 · {path}"

# 결과 화면 — 매치 없음 사진만 원본 화질로 임베드 옵션 (기본 해제).
EXPORT_UNMATCHED_ORIGINAL_LABEL = "매치 없음 사진만 원본 화질로 넣기"
EXPORT_UNMATCHED_ORIGINAL_TOOLTIP = "나머지 사진은 중간 화질"
# 결과 화면 — 사진을 원본 화질로 임베드 옵션 (기본 해제).
EXPORT_ORIGINAL_QUALITY_LABEL = "사진을 원본 화질로 넣기"
EXPORT_ORIGINAL_QUALITY_TOOLTIP = "파일이 커지고 저장이 느려집니다"

# ── 단일 사진 정보 ─────────────────────────────────────────────────────────
# 사진 한 장에서 뽑은 결함 계측.  `coords.single_info` 가 유일한 생산자이고 두 화면이
# **같은 수치**를 쓴다 — 엑셀 매치 없음 행(D열)은 `_FMT`(한 줄), 정보 화면은
# `_LABEL`/`_VALUE_FMT`(제도 시트 표의 2열).  셋은 한 자리에서 같은 값으로 채워진다.
# ⚠ 단위 글자가 다르다: 화면(`_VALUE_FMT`)은 µm, 엑셀 D열(`_FMT`)은 ㎛ 그대로 —
#   `utils/excel_ref` 가 D열 좌표 줄을 ㎛ 로 되읽는다(옛 결과 파일 호환).
DEFECT_RECIPE_ZONE_LABEL = "Recipe / Zone"
DEFECT_RECIPE_ZONE_VALUE_FMT = "{recipe} / {zone}"
DEFECT_RECIPE_ZONE_FMT = "recipe {recipe} / zone {zone}"
DEFECT_RECIPE_NONE_VALUE = "—"  # Surface.flt 에 recipe 칸이 없는 구형 장비
# 장비 Export 와 같은 Type('<검사>-<Zone>') · 종류 이름(EquipmentClassifications) · 분류 이름(Export Classify).
DEFECT_TYPE_LABEL = "type"
DEFECT_TYPE_VALUE_FMT = "{kind}-{zone}"
DEFECT_TYPE_NAME_LABEL = "검출 종류"
DEFECT_CLASS_LABEL = "재분류"
# Height.flt(3D) Defect 의 높이 — 장비 Export 의 Height 값.
DEFECT_HEIGHT_LABEL = "Height"
DEFECT_HEIGHT_VALUE_FMT = "{v} µm"
DEFECT_HEIGHT_FMT = "height {v:.2f} ㎛"
DEFECT_AREA_LABEL = "Area"
DEFECT_AREA_VALUE_FMT = "{v} µm²"
DEFECT_AREA_FMT = "area {v:.2f} ㎛²"
DEFECT_WIDTH_LABEL = "Width"
DEFECT_WIDTH_VALUE_FMT = "{v} µm"
DEFECT_WIDTH_FMT = "width {v:.2f} ㎛"
DEFECT_LENGTH_LABEL = "Length"
DEFECT_LENGTH_VALUE_FMT = "{v} µm"
DEFECT_LENGTH_FMT = "length {v:.2f} ㎛"
DEFECT_CONTRAST_LABEL = "Contrast"
DEFECT_CONTRAST_VALUE_FMT = "{v}"
DEFECT_CONTRAST_FMT = "contrast {v}"             # 엑셀 줄 — 화면 이름과 따로
# contrast 는 일부 자재(예: PI)만 측정 — 0 은 ‘측정 안 함’이라 0.00 대신 ‘—’.
DEFECT_CONTRAST_NONE_VALUE = "—"
DEFECT_COLROW_LABEL = "col / row"
DEFECT_COLROW_VALUE_FMT = "{col} / {row}"
DEFECT_COLROW_FMT = "col {col} / row {row}"
# 화면 번호(레시피 · LOT 시프트 적용)와 실제 die 번호가 다를 때만 — 매칭 · Wafer map 이 쓰는 번호.  엑셀 기준 복원이 이 줄을 읽는다(L1).
DEFECT_MAP_COLROW_LABEL = "맵 번호 col / row"
DEFECT_MAP_COLROW_FMT = "맵 번호 col {col} / row {row}"
DEFECT_XY_LABEL = "x / y"
DEFECT_XY_VALUE_FMT = "{x:.0f} / {y:.0f} µm"
DEFECT_XY_FMT = "x {x:.0f} / y {y:.0f} ㎛"
DEFECT_KLA_NATIVE_LABEL = "KLA원본 x / y"
# die pitch 를 못 찾아 die 로 쪼개지 못한 경우(source="camtek_abs") — 있는 사실만 적는다.
# col 도 상수 오프셋이라 제품에 따라 틀리므로 숫자 대신 경고를 적는다(사용자 결정 2026-10-25).
DEFECT_COL_ONLY_LABEL = "col / row"
DEFECT_COL_UNKNOWN_VALUE = "⚠ 확인 불가"
DEFECT_COL_UNKNOWN_FMT = "⚠ col / row 확인 불가 — die 격자 정보를 못 읽음 (장비 화면으로 확인)"
# 번호가 틀렸을 수 있을 때만 붙는 경고 — 정상이면 아무것도 붙이지 않는다(사용자 결정 2026-10-25).
DEFECT_NUMBER_WARN_LABEL = "⚠ 번호"
DEFECT_NUMBER_WARN_NO_TABLE = "장비 번호표·die 목록이 없고 계산이 서로 달라 확실하지 않은 col / row — 장비 화면으로 확인"
DEFECT_NUMBER_WARN_KLA_GUESS = "KLA 파일에 웨이퍼 중심이 없어 추정한 col / row — 장비 화면으로 확인"
DEFECT_NUMBER_WARN_TABLE_EDGE = "장비 번호표 범위가 웨이퍼보다 1칸 넓어 아직 확인하지 않은 col / row — 장비 화면으로 확인"
DEFECT_NUMBER_WARN_SHIFT_UNKNOWN = "화면 번호 시프트를 쓴 적 있는 레시피인데 Conder 맵으로 확인하지 못한 col / row — 한 칸 다를 수 있음, 장비 화면으로 확인"
DEFECT_NUMBER_WARN_SHIFT_DOUBT = "Conder 맵 불량 칸과 맞지 않는 col / row — 몇 칸 어긋났을 수 있음, 장비 화면으로 확인"
DEFECT_NUMBER_WARN_PITCH_UNCHECKED = "정보파일 없이 정한 col / row — 장비 화면으로 확인"
DEFECT_NUMBER_WARN_FMT = "⚠ {text}"
# Defect 정보 화면은 결론(`ZO_ROW_NUMBER_WARN`)을 첫 줄에 따로 적으므로 까닭 줄에서만 이 되풀이를 뺀다.  위 문장은 그대로 —
# 이전 엑셀을 다시 읽을 때 글자 그대로 견준다(`utils/excel_ref`).
DEFECT_NUMBER_WARN_TAILS = (" — 장비 화면으로 확인", ", 장비 화면으로 확인")
# 매칭·검토 화면 위 큰 경고 — col / row 를 장비 번호표 없이 계산한 웨이퍼(`coords.number_risk`).
# 좌표 매칭 중 좌표를 못 읽어 사진 모양(유사도)으로 짝을 찾은 사진 — 검토 화면.  {side} 는 왼쪽 열
# (교차검증 2차는 검증 사진이다).
REVIEW_NO_COORD_BANNER_FMT = ("⚠ 좌표를 못 읽은 {side} 사진 {n}장은 좌표 대신 사진 모양(유사도)으로 짝을 찾았습니다. "
                              "‘좌표 없음’ 표시가 붙은 줄을 직접 확인해 주세요.")
REVIEW_NO_COORD_TAG = "좌표 없음"
REVIEW_NO_COORD_TIP = "이 사진은 좌표를 못 읽어 사진 모양(유사도)으로 후보를 찾았습니다. 점수는 거리(µm)가 아니라 유사도입니다."
# 고효율 매칭 중 GPU 채점(임베딩)을 못 해 기본 모드 방식으로 채점한 사진 — 검토 화면(A1).  {side} 는 위와 같다.
REVIEW_FALLBACK_BANNER_FMT = ("⚠ {side} 사진 {n}장은 고효율(GPU) 채점을 못 해 기본 방식으로 채점했습니다. "
                              "이 점수는 다른 줄과 척도가 다르니 ‘기본 방식 점수’ 표시가 붙은 줄을 직접 확인해 주세요.")
REVIEW_FALLBACK_ALL = "고효율(GPU) 채점을 못 해 이번 매칭은 모두 기본 방식으로 채점했습니다 — 점수는 기본 모드와 같은 척도입니다."
REVIEW_FALLBACK_TAG = "기본 방식 점수"
REVIEW_FALLBACK_TIP = "고효율(GPU) 채점을 못 해 기본 방식으로 채점한 사진입니다. 점수 척도가 다른 줄과 다릅니다."
NUMBER_RISK_HEAD = "⚠ 틀릴 확률이 매우 높습니다!!  col / row 번호를 확실히 정하지 못한 웨이퍼가 있습니다"
NUMBER_RISK_BODY = ("장비 번호표·die 목록·Conder 맵으로 번호를 확정하지 못했습니다. 번호가 한 칸 어긋나면 좌표 매칭도 엇나갈 수 있으니 "
                    "아래 슬롯은 반드시 장비 화면으로 확인하세요")
NUMBER_RISK_SLOT_FMT = "{slot} ({n}장)"
NUMBER_RISK_MORE_FMT = " 외 {n}개 슬롯"
DEFECT_ABS_XY_LABEL = "wafer x / y"
DEFECT_ABS_XY_FMT = "wafer x {x:.0f} / y {y:.0f} ㎛"

# 화면 전용 라벨 — 파일 하나에서만 의미 있는 항목(엑셀에는 나가지 않는다).
IMAGE_INFO_LOADING = "사진 정보를 불러오는 중"
IMAGE_INFO_GROUP_FILE = "파일"
IMAGE_INFO_GROUP_DEFECT = "Defect 계측"
IMAGE_INFO_ROW_FILE = "파일명"
IMAGE_INFO_ROW_FOLDER = "폴더"
IMAGE_INFO_ROW_LOT = "LOT"
IMAGE_INFO_ROW_WAFER_ID = "웨이퍼"
IMAGE_INFO_ROW_SLOT = "슬롯"
IMAGE_INFO_UNKNOWN = "—"              # LOT · Wafer ID · Slot# 를 장비 파일에서 못 읽었을 때
IMAGE_INFO_ROW_ABS_XY = "절대 X / Y"
IMAGE_INFO_ROW_PIXEL = "픽셀 크기"
IMAGE_INFO_ABS_XY_FMT = "{x:.0f} / {y:.0f} µm"
IMAGE_INFO_PIXEL_FMT = "{v:.3f} µm/px"
# 판정 스탬프 — 측정정보 미지원/없음만 띄운다(GEOM_*).  '있음' 은 수치 행이 대신한다.

# 다이얼로그.
# ★ 메뉴 이름 = 화면 제목 = 이 화면을 여는 다른 버튼 이름(현택님 2026-11-24).
IMAGE_INFO_BUTTON = "Defect 정보"
IMAGE_INFO_TITLE = IMAGE_INFO_BUTTON
IMAGE_INFO_PICK = "사진 선택"
# 도구 화면 빈 화면 — 가운데 큰 [사진 선택]/[폴더 선택] 아래 짧은 한 줄(현택님 2026-11-24 B1 안 B).
EMPTY_DROP_HINT = "끌어다 놓기 가능"
EMPTY_RECENT_FMT = "{folder} 열기"          # 빈 화면 — 방금 다른 도구에서 연 폴더
IMAGE_INFO_LISTING = "사진 목록 읽는 중"
IMAGE_INFO_NO_PHOTOS = "사진 없음"
IMAGE_INFO_PHOTO_POS_FMT = "{i} / {n}   ← →"  # 여러 장 넘겨 보기 — 지금 사진 / 전체 + 방향키 힌트
# 여러 폴더(LOT 폴더 · 사진을 여러 폴더에서 고름)를 열었을 때 위 '폴더 고르기' 버튼과 목록.
IMAGE_INFO_GROUP_ALL_FMT = "전체 · {n}장"
IMAGE_INFO_GROUP_FMT = "{name} · {n}장"
IMAGE_INFO_GROUP_BTN_FMT = "{label}  ▾"
IMAGE_INFO_STRIP_DEFECTS_FMT = "Defect {n}개"   # 띠 썸네일 툴팁 — Scan 사진 한 장에 Defect 가 여럿
IMAGE_INFO_FILE_FILTER_FMT = "사진 파일 ({patterns})"
IMAGE_INFO_NO_FILE = "사진을 끌어다 놓거나 ‘사진 선택’(Ctrl+O) 을 누르세요"
IMAGE_INFO_EMPTY = "이 사진의 정보파일을 찾지 못했습니다"
IMAGE_INFO_COPY = "전체 복사"
# 업데이트 안내 — 업데이트 후 첫 실행 때 한 번(항목은 `i18n/whats_new.py`).
WHATS_NEW_TITLE = "업데이트 안내"
WHATS_NEW_KICKER_FMT = "업데이트 · {date}"
WHATS_NEW_OTHERS = "그 밖에 달라진 점"
WHATS_NEW_NOTICE = "주의"
WHATS_NEW_OK = "확인"
IMAGE_INFO_COPIED = "복사했습니다"

# ── Scan 이미지 (Color 결함 위치를 같은 폴더 Scan 사진에서 300㎛ 로 잘라 보임) ──
# Scan 이 없는 사진에서는 칸 자체를 만들지 않는다(사용자 결정) — '없음' 문구는 화면에 없다.
SCAN_IMAGE_TITLE = "Scan image"
SCAN_IMAGE_LOADING = "Scan 사진 불러오는 중"
# 불러오는 동안 문구 아래에서 도는 점 — 폭이 같은 프레임이라 글자가 흔들리지 않는다.
SCAN_IMAGE_LOADING_DOTS = ("●  ○  ○", "○  ●  ○", "○  ○  ●", "○  ●  ○")
SCAN_IMAGE_UNREADABLE = "Scan 이미지를 읽을 수 없음"
SCAN_IMAGE_OPEN_TIP = "전체 Scan 이미지 보기"
IMAGE_INFO_OPEN_TIP = "크게 보기"
# ── 흑백 Scan 사진만 넣었을 때 — 그 안에 찍힌 Defect 를 찾아 잘라 보인다(사용자 요청 2026-11-24) ──
IMAGE_INFO_ROW_SCAN = "Scan image"
IMAGE_INFO_ROW_DEFECT_PHOTO = "Color image"
# Color 사진이 없는 Defect(Surface.flt 에만 있음) — 파일 덩이에 Color image 대신 적는다.
IMAGE_INFO_ROW_FLT_DEFECT = "Defect"
IMAGE_INFO_FLT_DEFECT_FMT = "Surface.flt {n}번"
SCAN_DEFECT_COLOR_TITLE = "Color image"          # Scan 사진을 열었을 때 아래 칸 — 고른 Defect 의 Color 사진
SCAN_DEFECT_COLOR_MISSING = "이 Defect 의 Color 사진 파일이 없습니다"
SCAN_DEFECT_STEP_FMT = "Defect {i} / {n}"
SCAN_DEFECT_PREV = "◀"
SCAN_DEFECT_NEXT = "▶"
SCAN_DEFECT_NONE = "이 Scan 사진 안에 찍힌 Defect 가 없습니다."
# 찾지 못한 이유 — scan_image 상태 코드별.  없는 코드는 SCAN_DEFECT_FAIL_OTHER.
SCAN_DEFECT_FAIL = {
    "no_manifest": "폴더에 ScanResultImageList.txt 가 없어 이 Scan 사진의 위치를 모릅니다.",
    "unsupported_version": "ScanResultImageList.txt 형식을 읽을 수 없습니다.",
    "not_listed": "ScanResultImageList.txt 에 이 Scan 사진이 없습니다.",
    "no_pixel_size": "이 Scan 레시피의 픽셀 크기를 읽지 못해 Defect 위치를 계산할 수 없습니다.",
    "no_coordinates": "폴더에 ColorImageGrabingInfo.ini · Surface.flt 가 없어 Defect 를 찾을 수 없습니다.",
}
SCAN_DEFECT_FAIL_OTHER = "Scan 사진을 읽을 수 없습니다."
# 엑셀 — Scan 열 머리(2행)와, Scan 열이 생긴 시트에서 그 행만 Scan 이 없을 때의 칸 문구.
SCAN_EXCEL_HEADER_FMT = "{machine} Scan"
SCAN_EXCEL_HEADER = "Scan"
SCAN_EXCEL_NONE = "Scan 없음"
SCAN_EXCEL_UNREADABLE = "Scan 이미지를 읽을 수 없음"
SCAN_EXPORT_PHASE = "엑셀로 저장 중 — Scan 이미지 확인"

# ── 일반 상태 표시 ─────────────────────────────────────────────────────────
COUNT_PLUS_N_FMT = "+{n}"
# 진행 표시는 **두 등급**으로 나뉜다 — 슬롯명은 보조(mute), 수치는 모노 본문 잉크.
# 화면의 핵심 상태('몇 장 남았나')가 가장 약한 잉크에 묻혀 있던 것을 올린 결과다.
PROGRESS_SLOT_ONLY_FMT = "{slot} ·"
PROGRESS_COUNT_FMT = "{done} / {total}"
GROUP_HEADER_FMT = "{slot} · {count}장"

# ── UI 개선 (#11 / #13 / #16) ─────────────────────────────────────────────
# 사진 우클릭 메뉴 — 어느 화면이든 같은 세 항목(현택님 2026-11-24, ``widgets/photo_menu``).
CTX_VIEW_LARGER = "크게 보기"
CTX_PHOTO_INFO = "Defect 정보"
CTX_PHOTO_GL = "GL 히스토그램"
# 매치 검토 각 행 slot 라벨 아래 ‘크게 보기’ 버튼 — 좌우 비교 뷰어를 연다.
# ★ 확대 글리프(⤢/⧉ 등)를 **붙이지 않는다.**  이 글자들은 폰트 폴백이 플랫폼마다 달라
#   컬러 이모지로 렌더되는 경우가 있다(실측: 이 리눅스 캡처 박스에서 주황·파랑 화살표로
#   나왔다) — 무채색 도면 팔레트를 깨고, 대비 측정까지 오염시킨다.  버튼임은 테두리와
#   라운드가 말한다(role="rowAction").
BTN_VIEW_LARGER = CTX_VIEW_LARGER   # 같은 낱말은 대표 키 하나로(S20)
# 좌우 비교 뷰어에서 ‘이 후보로 매치’ 액션 버튼 (#4).
BTN_MATCH_THIS = "이 후보로 매치"
# 차순위 후보 ‘후보 한 줄 더 보기’ / ‘접기’ 버튼 (#5/#4).
# ★ 몇 개가 더 숨어 있는지 라벨에 싣는다 — 최대 50개까지 보관하므로 개수를 모르면
#   '몇 번 더 눌러야 하는가' 를 알 수 없다.  +N 타일·'매치 없음 사진 보기 (n)' 과
#   같은 개수 표기 관습이다.
RUNNERUP_MORE_ROW_FMT = "후보 한 줄 더 보기 +{n} ▾"
RUNNERUP_LESS_ROW = "접기 ▴"

# ── 앱 내 메시지 시트 버튼 (widgets/sheet_host.py) ─────────────────────────
# 별도 OS 창(QMessageBox)을 대체하므로 표준 버튼 라벨도 여기서 관리한다.
# ※ 확인/취소는 이미 있는 공통 버튼을 그대로 쓴다(같은 말을 두 번 정의하지 않는다).
MSG_BTN_OK = BTN_OK
MSG_BTN_CANCEL = BTN_CANCEL
MSG_BTN_YES = "예"
MSG_BTN_NO = "아니오"


# ---------------------------------------------------------------------------
# 화면에 직접 박혀 있던 문구를 모아 온 것 (U-12).  위젯에 리터럴을 남기면
# 같은 말이 화면마다 조금씩 달라지고, 고칠 때 한 곳을 빠뜨린다.
# ---------------------------------------------------------------------------
# 좌우 비교 뷰어
VIEWER_BTN_PREV = BTN_UNMATCHED_PREV   # 같은 낱말은 대표 키 하나로(S20)
VIEWER_BTN_NEXT = BTN_UNMATCHED_NEXT   # 같은 낱말은 대표 키 하나로(S20)
VIEWER_BTN_CLOSE = MSG_BTN_CLOSE
VIEWER_NO_CANDIDATES = "후보 없음"

# 매치 실패 검토
UNMATCHED_FAIL_LIST_TITLE = "매치 없음"
UNMATCHED_CAND_COUNT_FMT = "후보 {n}장 (유사도 순)"
UNMATCHED_CAND_COUNT_PLAIN_FMT = "후보 {n}장"     # 좌표로 매칭한 실행 — 순서는 옆의 두 버튼이 말한다
# 후보가 300장 이상인 좌표 세션 — 유사도를 다시 계산하지 않고 좌표 매칭이 만든
# 순서를 그대로 쓴다.  그때는 백분율이 거짓이 되므로 점수 자리에는 아래 문구를 쓰고,
# 순서 버튼은 [가까운 순] 에 선다 (C-2).
# ★ 점수 자리에 그대로 들어가므로 **백분율만큼 짧게** 유지한다 — 타일은 고정
#   크기라(`_CandidateTile`) 길면 잘린다(실측 굵은 서체: "100.0 %"=54px,
#   "계산 안 함"=55px, "유사도 계산 안 함"=95px).  무엇을 계산 안 했는지는 바로
#   위 후보 수 문구가 말해 준다.
SCORE_NOT_COMPUTED = "계산 안 함"
# 점수 계산을 시도했지만 실패한 후보 — 0% 와 구분한다(짧게 유지).
SCORE_FAILED = "계산 불가"
UNMATCHED_CAND_NONE = "후보 0장"
UNMATCHED_REF_PREFIX = "기준 — "

# 슬롯 매핑
SLOT_MAP_METHOD_INFO = "정보파일"
SLOT_MAP_NO_PHOTO = "사진파일 없음"
SLOT_MAP_UNREAD = "판독 실패"
SLOT_MAP_NO_PHOTO_LINE = "\n⚠ 사진파일 없음"
SLOT_MAP_UNREAD_LINE = "\n→ 판독 실패 (Slot 매핑)"

# 좌표 매칭 — 좌표를 못 읽은 사진의 사유 표기
COORD_MISSING = "좌표 정보가 없습니다"

# 결과/검토에서 '매치 없음' 으로 되돌린 항목의 사유(엑셀 메모)
NOTE_UNMATCHED = "매치 없음"
NOTE_UNMATCHED_BY_USER = "매치 없음 (사용자 검토)"

# 호기 이름을 비워 두었을 때 채우는 기본값
DEFAULT_REF_MACHINE = "기준호기"
DEFAULT_VAL_MACHINE = "검증호기"

# 예외 원인을 안내문 뒤에 덧붙일 때의 머리말
CAUSE_PREFIX = "\n\n[원인] "

# ── Overkill 튜닝(옛 이름 Threshold 미리보기, 현택님 2026-11-16) ──────────────────
# 앱 안 설명 문장은 두지 않는다 — 라벨 · 숫자 · 상태만(현택님 2026-11-14).
THRESH_PREVIEW_BUTTON = "Overkill 튜닝"
THRESH_PREVIEW_TITLE = "Overkill 튜닝"
SCAN_FOLDER_PICK_TITLE = "Scanresult 웨이퍼 폴더 또는 LOT 폴더 선택"   # Overkill · Zone 폴더 창 제목(S18)
OVERKILL_ADD_FOLDER = "폴더 선택"
OVERKILL_RATIO_DROP_FMT = "새로 빠짐 {n:,}"           # 비율 막대 범례 — 빨강
OVERKILL_RATIO_KEEP_FMT = "남음 {n:,}"                # 비율 막대 범례 — 회색
OVERKILL_RATIO_NONE_FMT = "빠지는 Defect 없음 · 남음 {n:,}"
OVERKILL_ADD_FOLDER_TIP = "웨이퍼 폴더 또는 LOT 폴더"
OVERKILL_MODE_MANUAL = "직접 조정"
OVERKILL_MODE_AUTO = "자동 추천"
OVERKILL_WAFERS = "웨이퍼 {n}"       # 좁은 왼쪽 목록 — '장' 까지 붙이면 LOT 이름이 잘린다
OVERKILL_CHIP_READING = "읽는 중 {i}/{n}"
OVERKILL_CHIP_READING_NOCOUNT = "읽는 중"
OVERKILL_CHIP_PARTIAL = "제외 {n}"
OVERKILL_CHIP_EX_RECIPE = "제외: 레시피 다름"
OVERKILL_CHIP_EX_OPTICS = "제외: 조명 다름"
OVERKILL_CHIP_EX_ZONE = "제외: Zone 값 다름 · {z}"
OVERKILL_CHIP_EX_ZONES = "제외: Zone 다름"
OVERKILL_CHIP_BASE = "기준: {name}"
OVERKILL_DIFF_TITLE = "{name} · 기준과 다른 값"
OVERKILL_DIFF_ITEM = "항목"
OVERKILL_DIFF_BASE = "기준"
OVERKILL_DIFF_OWN = "이 폴더"
OVERKILL_DIFF_SEC_FOLDER = "폴더"
OVERKILL_DIFF_EQUIP = "장비"
OVERKILL_DIFF_JOB = "Job"
OVERKILL_DIFF_LOT = "LOT"
OVERKILL_DIFF_UNKNOWN = "모름"
OVERKILL_DIFF_MORE = "{first} 외 {n}장"
OVERKILL_DIFF_SEC_RECIPE = "레시피"
OVERKILL_DIFF_SEC_OPTICS = "조명"
OVERKILL_DIFF_SEC_ZONE = "Zone"
OVERKILL_DIFF_RECIPE_NAME = "Recipe {n} 이름"
OVERKILL_DIFF_ZONE_DIRS = "레시피 폴더"
OVERKILL_DIFF_NONE = "없음"
OVERKILL_DIFF_HAS = "있음"
OVERKILL_DIFF_OPEN = "  ›"           # '제외: … 다름' 뒤 — 누르면 기준과 다른 값
OVERKILL_CHIP_MERGING = "합치는 중"           # 이 칩은 다 읽었고 다른 칩을 읽는 중 — 다 읽으면 합친다
OVERKILL_CHIP_EX_UNREAD = "제외: 못 읽음"
OVERKILL_CHIP_REMOVE_TIP = "빼기"
OVERKILL_LOT_PARTS = "{k}/{n}장 · {c:,}"          # LOT 줄 — 고른 웨이퍼 / 전체 · 고른 것의 Defect 합
OVERKILL_LOT_TOGGLE_TIP = "웨이퍼 목록 펴기 · 접기"
OVERKILL_LOT_ALL = "전부"
OVERKILL_LOT_NONE = "없음"
OVERKILL_LOT_BY_COUNT = "많은 순"
OVERKILL_LOT_BY_COUNT_TIP = "Defect 가 많은 웨이퍼부터 — 다시 누르면 폴더 순서"
OVERKILL_LOT_WAFER_TIP = "{name}\nDefect {n:,}개 — 눌러서 넣고 빼기"
OVERKILL_LOT_NONE_PICKED = "고른 웨이퍼가 없습니다 — 왼쪽 LOT 에서 웨이퍼를 고르세요."
OVERKILL_NOTICE_WAFER_PICKS_LOST = "뺀 웨이퍼의 꼭 잡기 {n}개도 빠졌습니다"
OVERKILL_VIEW_COLOR = "컬러"
OVERKILL_VIEW_SCAN = "스캔"
OVERKILL_VIEW_NO_COLOR = "이 폴더에는 컬러 사진이 없습니다"
OVERKILL_VIEW_NO_SCAN = "이 폴더에는 스캔 사진 목록이 없습니다"
OVERKILL_FILTER_ONLY = "{name} 만 보는 중 · {n:,}"
OVERKILL_UNDO = BTN_UNDO
OVERKILL_NOTICE_REMOVED = "{name} 뺌"
OVERKILL_NOTICE_PICKS_LOST = " · 꼭 잡기 {n}개도 빠짐"
OVERKILL_NOTICE_ADDED = "{name} 를 더했습니다 · 웨이퍼 {w}장 · Defect {n:,}개"
OVERKILL_NOTICE_ADDED_MANY = "폴더 {k}개를 더했습니다 · 웨이퍼 {w}장 · Defect {n:,}개"
OVERKILL_NOTICE_EXCLUDED = "{name} 는 합치지 않았습니다 · {why}"
OVERKILL_NOTICE_DUP = "이미 있습니다: {name}"
OVERKILL_NOTICE_BASE_RESET = "기준 레시피가 바뀌어 값을 처음으로 되돌렸습니다"
OVERKILL_NO_WAFER = "Surface.flt 가 든 웨이퍼 폴더가 없습니다."
OVERKILL_ALERT_PHOTOS_ONLY = "⚠ 결과 파일 없이 사진만 있어 뺀 웨이퍼 {n}장: {names}"
OVERKILL_ALERT_NO_FLT = "⚠ Surface.flt 가 없어 뺀 웨이퍼 {n}장: {names}"
OVERKILL_ALERT_CUT = "⚠ {name}: 장비가 Defect {cap:,}개에서 저장을 멈췄습니다. 나머지 Defect 는 파일에 없습니다."
OVERKILL_TAB_PICK = "꼭 잡기"
OVERKILL_FOLDERS = "폴더"
OVERKILL_STAT_DROP = "새로 빠짐"
OVERKILL_STAT_KEPT = "남음"
OVERKILL_STAT_ALL = "전체"
OVERKILL_STAT_PICKED = "꼭 잡기"
OVERKILL_STAT_MISSED = "놓침"
OVERKILL_STAT_OVERKILL_GONE = "Overkill 빠짐"
OVERKILL_STAT_ALL_ZONES = "모든 Zone · 꼭 잡기 {p:,} · Overkill 빠짐 {g:,}/{n:,}"   # 위 숫자는 이 Zone, 이 줄만 모든 Zone 합
OVERKILL_PICK_OPEN = "Defect 고르기"
OVERKILL_DETAIL_CLOSE = MSG_BTN_CLOSE   # 같은 낱말은 대표 키 하나로(S20)
OVERKILL_MARK_DEFECT = "Defect"         # 값 띠에서 바로 가르기(현택님 2026-11-24 안 D) — Z 로 되돌린다
OVERKILL_MARK_OVERKILL = "Overkill"
OVERKILL_PENDING_IN_AUTO_FMT = "고르는 중 {n}개 · 자동 추천에서 [적용]"
OVERKILL_NOTICE_UNDO_CLEARED = "폴더가 바뀌어 되돌리기(Z) 기록을 비웠습니다"
# 리뷰 결과(사람이 바꾼 분류) → 꼭 잡기 · Overkill 은 버튼 하나로 연다(현택님 2026-12-14) — 고르기만, [적용] 은 따로.
OVERKILL_CLASSIFY_NONE_BTN = "리뷰 결과 없음"      # 사람이 바꾼 분류가 없을 때 그 버튼의 글자(꺼짐)
OVERKILL_CLASSIFY_TITLE = "리뷰 결과 불러오기"
OVERKILL_CLASSIFY_SKIP = "안 씀"
OVERKILL_CLASSIFY_NONE = "바꾼 분류 없음"
OVERKILL_CLASSIFY_APPLY_FMT = "고르기 · Defect {d}개 · Overkill {o}개"
OVERKILL_APPLY = "적용"                           # 고르는 중인 것을 반영 — 바뀐 게 없으면 꺼진다
OVERKILL_APPLY_FMT = "적용 · {n}개 바뀜"
OVERKILL_APPLY_CANCEL = BTN_CANCEL   # 고르는 중인 것을 버리고 적용된 상태로
OVERKILL_LIST_SAVE_BTN = "목록 저장"             # 고른 것 → CSV(현택님 2026-11-24 안 B)
OVERKILL_LIST_FILTER = "CSV (*.csv)"
OVERKILL_LIST_FILE_FMT = "Overkill선택_{base}_{stamp}.csv"   # 도구_대상_날짜(2026-11-24 규칙)
OVERKILL_LIST_SAVED = "선택 목록 {n}개를 저장했습니다"
OVERKILL_LIST_SAVE_FAILED = "저장 실패 · {e}"
OVERKILL_SCAN_TAG = "Scan"
OVERKILL_SCAN_PROGRESS = "스캔 사진 불러오는 중 {done}/{total}"
OVERKILL_SCAN_WAIT = "Scan 사진 불러오는 중"
OVERKILL_LOADING_WAFERS = "Defect 읽는 중"
OVERKILL_RICH_PROGRESS = "내리기 준비 {p}%"
OVERKILL_RICH_FAIL = "내리기 준비를 하지 못했습니다"
THRESH_PREVIEW_LOADING = "Defect 읽는 중"
THRESH_PREVIEW_APPLYING = "고른 Defect 로 추천값 계산 중"
THRESH_PREVIEW_APPLY_FAIL = "추천값을 계산하지 못했습니다"
OVERKILL_LOAD_WAFER_FAIL = "못 읽음: {err}"
THRESH_PREVIEW_PHOTOS = "사진 짝 찾는 중"
THRESH_PREVIEW_FAILED = "이 폴더를 읽지 못했습니다."
THRESH_PREVIEW_NO_PIXEL = "픽셀 크기를 읽지 못해 µm 로 바꿀 수 없습니다."
THRESH_PREVIEW_CHECK_OK = "✓ 검산 {ok:,} / {n:,}"
THRESH_PREVIEW_CHECK_BAD = "⚠ 검산 {ok:,} / {n:,}"
THRESH_PREVIEW_ZONE = "Zone"
THRESH_PREVIEW_ZONE_COUNT = "Defect {n:,}개"
THRESH_PREVIEW_RECIPE = "Recipe {n}"
THRESH_PREVIEW_RECIPE_HEAD = "Recipe {n} · {name}"   # Overkill 튜닝 Zone 목록의 레시피 머리줄
THRESH_PREVIEW_DROPPED = "새로 빠짐"
THRESH_PREVIEW_RESET = "레시피 값으로 되돌리기"
THRESH_PREVIEW_RESET_TIP = "지금 보는 Zone 만"
THRESH_PREVIEW_NO_FILTER = "Feature Filter 없음"
THRESH_PREVIEW_DETECT_STAGE = "검출 단계 (Dark/Bright)"
THRESH_PREVIEW_DETECT_STAGE_HEAD = "{pol} 검출 단계"    # 기준 줄 머리, 극성마다 한 줄(아래 줄에 → 분류 이름)
THRESH_PREVIEW_RULE = "기준"
THRESH_PREVIEW_RULE_N = "기준 {n}"
THRESH_PREVIEW_RECIPE_VALUE = "레시피 {v}"
THRESH_PREVIEW_TAB_DROP = "새로 빠짐"
THRESH_PREVIEW_TAB_KEEP = "남음"
THRESH_PREVIEW_TAB_GOOD = "EDC Good"
THRESH_PREVIEW_NO_PHOTO = "사진 없음 {n}"
THRESH_PREVIEW_NONE_DROPPED = "새로 빠지는 Defect 없음"
THRESH_PREVIEW_NONE = "없음"
THRESH_PREVIEW_MORE = "더 보기 +{n}"
OVERKILL_SORT_BASE = "기본"               # 사진 칸 정렬 줄 — 새로 빠짐 = 기준에 가까운 순, 나머지 = 파일 순서
OVERKILL_SORT_LENGTH = "Length"
OVERKILL_CHIP_ADJUSTED = "조정 {v}"
OVERKILL_DEFECT_BOX = "Defect 표시"
OVERKILL_DEFECT_BOX_TIP = "Scan 사진에 Defect 자리를 빨간 상자로 표시합니다"
THRESH_PREVIEW_EXPORT = "HTML로 저장"
THRESH_PREVIEW_APPEARED = "새로 생김"
THRESH_PREVIEW_LOWEST = "▼ 최소 {v}"
THRESH_PREVIEW_RICH = "RichSurface 읽는 중"
THRESH_EXPORT_TITLE = "Overkill 튜닝 결과"
THRESH_EXPORT_SAVE_TITLE = "HTML 저장"
THRESH_EXPORT_FILTER = "HTML (*.html)"
THRESH_EXPORT_FAILED = "저장 실패 · {e}"
THRESH_EXPORT_PHOTOS = "HTML 사진 담는 중"
THRESH_EXPORT_OVERKILL_SHOWN = "Overkill 사진 {n:,} / {m:,}장(Zone 마다 견본)"
THRESH_EXPORT_ALL = "전체"
THRESH_EXPORT_CHANGES = "바꾼 기준"
THRESH_EXPORT_ITEM = "항목"
THRESH_EXPORT_OLD_NEW = "레시피 → 변경"
THRESH_EXPORT_SHAPE = "분포"
# 눌러 보는 보고서(현택님 2026-11-24 안 8)
REPORT_BEFORE = "변경 전"
REPORT_AFTER = "변경 후"
REPORT_MAP = "Defect Map"
REPORT_PHOTOS = "사진"
REPORT_PICKED = "고른 목록"
REPORT_WAFERS = "웨이퍼별"
REPORT_COPY = "복사"
REPORT_COPIED = "복사됨"
REPORT_CSV = "선택 목록 CSV"
REPORT_TAB_MARKED = "고른 것"
REPORT_CLASS = "분류"
REPORT_WAFER = "웨이퍼"
REPORT_RESULT = "결과"
REPORT_MARK = "표시"
REPORT_NO_PHOTO = "사진 없음"
REPORT_NONE = "없음"
REPORT_RECIPE = "레시피"
REPORT_CHANGED = "변경"
REPORT_OPTIONS_TITLE = "보고서 내보내기"
REPORT_OPT_DROP = "빠짐 견본 사진"
REPORT_OPT_KEEP = "남음 견본 사진"
REPORT_OPT_SCAN = "Scan 사진"
REPORT_OPT_MAP = "Defect Map"
REPORT_OPT_SIZE = "사진 크기"
REPORT_OPT_SIZE_FMT = "{n}px"
# 누르면 저장 위치 창이 한 번 더 뜬다 — 여기서 저장하지 않는다는 것을 이름이 말한다(B8).
REPORT_OPT_SAVE = "다음 · 저장 위치 고르기"

# ── Wafer map ────────────────────────────────────────────────────────────────
# ★ 메뉴 이름 = 화면 제목 = 결과 화면 버튼 이름(현택님 2026-11-24).  엑셀 시트 이름
#   (WAFER_MAP_SHEET)은 그대로 — 이전 결과 엑셀 읽기가 그 이름으로 시트를 건너뛴다.
WAFER_MAP_BUTTON = "Defect Map"
WAFER_MAP_TITLE = WAFER_MAP_BUTTON
WAFER_MAP_PICK_FOLDER = "폴더 선택"
WAFER_MAP_PICK_FOLDER_TITLE = "웨이퍼(슬롯) 폴더 또는 LOT 폴더 선택"
WAFER_MAP_NO_FOLDER = "‘폴더 선택’ 을 누르거나 사진을 끌어다 놓으세요"
WAFER_MAP_NO_IMAGES = "이 폴더에는 사진이 없습니다."
WAFER_MAP_FOLDER_MISSING = "폴더를 찾을 수 없습니다"
WAFER_MAP_PICK_OTHER_FOLDER = "다른 폴더 선택"
WAFER_MAP_BUILD_FAILED = "Defect Map 을 만드는 중 오류가 났습니다 — 폴더를 다시 골라 보세요(자세한 내용은 app.log)."
WAFER_MAP_BUILD_STOPPED = "맵 그리기를 멈췄습니다 — 폴더나 슬롯을 다시 고르면 처음부터 그립니다."
WAFER_MAP_NO_FRAME = "die 기하(pitch·웨이퍼 중심)를 찾지 못해 맵을 그릴 수 없습니다."
WAFER_MAP_SLOT_LABEL = "슬롯"
WAFER_MAP_ALL_SLOTS = "전체 (LOT 합산)"
WAFER_MAP_SIDE_REF_FMT = "기준 · {machine}"
WAFER_MAP_SIDE_VAL_FMT = "검증 · {machine}"
WAFER_MAP_LEGEND_MATCHED = "매치"
WAFER_MAP_LEGEND_UNMATCHED = "매치 없음"
WAFER_MAP_LEGEND_OTHER = "그 밖"                  # 매칭하지 않은 사진 — 선별에서 뺐거나 짝 슬롯이 없는 것
WAFER_MAP_LEGEND_DEFECT = "Defect"
# 사진 종류 칩 — 컬러 사진이 없는 Defect 가 있을 때만 나온다(현택님 2026-12-31 'C안')
WAFER_MAP_SHOTS = {"color": "컬러 사진", "gray": "흑백 사진만", "none": "사진 없음", "unsure": "사진 모름"}
WAFER_MAP_CHIP_FMT = "{label}  {n:,}"
WAFER_MAP_ALL_RECIPES = "전체"
WAFER_MAP_ZONES_OF_FMT = "{recipe} 의 Zone"
WAFER_MAP_ZONE_UNKNOWN = "Zone 모름"
WAFER_MAP_COPY_NUMBERS = "번호 복사"
WAFER_MAP_COPIED_FMT = "{n:,}개 복사함"
WAFER_MAP_COPY_HEAD = ("웨이퍼", "레시피", "Zone", "col", "row", "x (µm)", "y (µm)")
WAFER_MAP_TIP_FACET_FMT = "{recipe} · {zone}"
WAFER_MAP_COUNT_FMT = "{n}개"
WAFER_MAP_DEFECT_TOTAL_FMT = "Defect {n:,}개"
WAFER_MAP_PICKED_FMT = "고른 Defect {n:,}개"      # 네모로 고른 것 — 범례 뒤에 붙는다
WAFER_MAP_PICKED_NO_PHOTO_FMT = "사진 없음 {n:,}개"
WAFER_MAP_PICKED_POS_FMT = "({col}, {row})"       # 사진 왼쪽 아래 — 장비 화면 번호
WAFER_MAP_PICKED_MORE_FMT = "더 보기 +{n:,}"
WAFER_MAP_UNPLACED_FMT = "좌표 없음 {n}장"
WAFER_MAP_CENTER_ASSUMED = "중심 가정(±½ die)"
WAFER_MAP_GRID_COMPUTED = "die 격자: 계산값(장비 die 맵 없음)"
WAFER_MAP_PITCH_ASSUMED = "die 크기 추정(사진 좌표 기준 — 폴더에 die 크기 정보 없음, 위치 근사)"
WAFER_MAP_TIP_COLROW_FMT = "col {col} / row {row}"
WAFER_MAP_WARN_CUT_FMT = "장비가 Defect {cap:,}개에서 저장을 멈춤 — 그 뒤의 Defect 는 이 맵에 없음"
WAFER_MAP_WARN_CUT_LOT_FMT = "웨이퍼 {n}장은 장비가 저장 상한에서 멈춤 — 그 뒤의 Defect 는 이 맵에 없음"
WAFER_MAP_WARN_HEAD = "⚠ 이 Defect Map 은 실제와 다르게 그려졌을 수 있습니다"
WAFER_MAP_WARN_OFF_DIE_FMT = "die 가 없는 칸(또는 웨이퍼 밖)에 찍힌 Defect {n}개"
WAFER_MAP_WARN_MIXED_FRAMES = "합친 슬롯들의 die 격자가 서로 달라 다른 슬롯 점이 엉뚱한 칸에 찍힐 수 있음"
WAFER_MAP_WARN_MIXED_KINDS = "KLA · Camtek 사진이 섞임 — 노치 방향이 달라 위치가 틀릴 수 있음"
WAFER_MAP_WARN_UNPLACED_FMT = "좌표를 읽지 못해 맵에서 빠진 사진 {n}장"
WAFER_MAP_WARN_NUMBER_GUESS_FMT = "col / row 를 장비 번호표로 확정하지 못한 Defect {n}개 — 장비 화면으로 확인"
WAFER_MAP_WARN_NOTCH_UP_FMT = "노치가 위쪽인 맵으로 칸을 정한 사진 {n}장 — 아래쪽 맵과 같다고 보고 읽음, 장비 화면으로 확인"
WAFER_MAP_WARN_SHIFT_UNKNOWN_FMT = "화면 번호 시프트를 쓴 적 있는 레시피인데 맵으로 확인하지 못한 사진 {n}장 — col / row 가 한 칸 다를 수 있음, 장비 화면으로 확인"
WAFER_MAP_WARN_MAP_MISMATCH_FMT = "Conder 맵 불량 칸과 번호가 맞지 않는 사진 {n}장 — 몇 칸 어긋났는지 못 정해 번호를 그대로 씀, 장비 화면으로 확인"
WAFER_MAP_WARN_PITCH_UNCHECKED_FMT = "정보파일 없이 정한 col / row {n}개 — 장비 화면으로 확인"
WAFER_MAP_WARN_PITCH_ASSUMED = "die 크기 정보가 없어 사진으로 추정함 — die 칸은 맞지만 die 크기·웨이퍼 외곽은 근사"
WAFER_MAP_WARN_SIDE_FMT = "{side} — {reasons}"
# 칸·번호가 틀렸을 가능성이 큰 맵(번호 계산·die 없는 칸·격자 불일치) — 빨간 큰 배너 머리말
# (사용자 지시 2026-11-13 "틀릴 확률이 매우 높음!!!!! 뭐 이런식으로").
WAFER_MAP_DANGER_HEAD = (
    "⚠ 틀릴 확률이 매우 높습니다!!  이 Defect Map 의 die 위치·col / row 를 그대로 믿지 말고 "
    "반드시 장비 화면으로 확인하세요")
WAFER_MAP_DANGER_SHORT = "⚠ 틀릴 확률이 매우 높음!! 반드시 장비 화면으로 확인"
WAFER_MAP_SHEET_COL_WARN = "주의(칸이 틀렸을 수 있음)"
WAFER_MAP_DISCLAIMER = (
    "※ Defect Map 은 파일명·장비 파일로 다시 그린 참고용 그림입니다. "
    "die 위치와 판정은 반드시 장비 화면이나 원본 데이터로 확인하세요."
)
WAFER_MAP_HINT_FOLDER = "사진을 끌어다 놓으면 맵에 표시 · 점 더블클릭 = Defect 정보"
WAFER_MAP_HINT_SHEET = "점 더블클릭 = Defect 정보"
WAFER_MAP_TIP_NO_DIE = "die 인덱스 없음(절대좌표)"
# die 안쪽 x·y — 장비·Conder scan 과 같은 표기.  아래 X·Y 는 웨이퍼 중심 기준이라 다르다.
WAFER_MAP_TIP_DIE_FMT = "col {col} / row {row} · x {x:,.0f} / y {y:,.0f} µm"
WAFER_MAP_TIP_XY_FMT = "웨이퍼 중심 기준 X {x:,.0f} / Y {y:,.0f} µm"
WAFER_MAP_SHEET = "Wafer Map"
WAFER_MAP_SHEET_COL_SLOT = "슬롯"
WAFER_MAP_SHEET_COL_REF = "기준"
WAFER_MAP_SHEET_COL_VAL = "검증"
WAFER_MAP_SHEET_ALL = "전체 (LOT 합산)"
# Wafer Map 시트의 기준/검증 머리칸 — 요약 시트 머리(그룹 위 · AOI-N 아래)와 같은
# 두 줄 표기.  어느 호기의 맵인지 시트만 봐도 알 수 있어야 한다(사용자 지적).
WAFER_MAP_SHEET_COL_MACHINE_FMT = "{role}\n{machine}"
WAFER_MAP_PICK_SLOTS = "슬롯 선택…"
WAFER_MAP_LOT_ALL_FMT = "{lot} · 전체 슬롯 {total}개 합산"
WAFER_MAP_LOT_SUBSET_FMT = "{lot} · 슬롯 {n}/{total} 합산"
WAFER_MAP_LOADING_SCAN = "폴더 탐색 중 — 사진 목록 확인"
WAFER_MAP_LOADING_COORDS = "좌표 읽는 중"
# 보기 옵션 — die 색칠 · 노치 방향(90° 단위 회전) · 사진 1장만 보기.
WAFER_MAP_FILL_DIES = "die 색칠"
WAFER_MAP_FILL_DIES_TIP = "Defect 가 든 die 칸을 칠합니다"
WAFER_MAP_UNMATCHED_FIRST = "매치 없음 우선"
WAFER_MAP_UNMATCHED_FIRST_TIP = "섞인 칸은 매치 없음 색으로"
WAFER_MAP_DOT_SIZE = "점 크기"
WAFER_MAP_NOTCH_FMT = "노치: {dir}"
WAFER_MAP_NOTCH_DIRS = ("아래", "왼쪽", "위", "오른쪽")
WAFER_MAP_NOTCH_TIP = "90° 회전 (보기 전용)"
WAFER_MAP_ONE_IMAGE_FMT = "{name} · 사진 1장"
WAFER_MAP_IMAGES_FMT = "사진 {n}장"
WAFER_MAP_FULLSCREEN = "전체화면"
WAFER_MAP_FULLSCREEN_EXIT = "전체화면 나가기 (Esc)"
WAFER_MAP_FULLSCREEN_TIP = "맵만 전체화면 · Esc 로 복귀"
WAFER_MAP_NO_COORD = "이 사진을 맵에 찍지 못했습니다 — 좌표 또는 die 기하를 읽지 못했습니다."
# 고른 사진 map 이 떠 있을 때 사진을 더 넣으면 묻는다(사용자 요청 2026-11-24).
WAFER_MAP_MORE_TITLE_FMT = "사진 {n}장 더"
WAFER_MAP_MORE_ADD = "현재 map 에 추가"
WAFER_MAP_MORE_NEW = "새로 그리기"
WAFER_MAP_MOVED_FMT = "먼저 넣은 사진 {n}장의 위치가 바뀌었습니다."

# ── 왼쪽 메뉴 — [매칭](기본 화면)·메뉴 접기(사용자 요청 2026-10-30) ──
MATCH_NAV_BUTTON = "매칭"
RAIL_FOLD_TOOLTIP = "메뉴 접기 (아이콘만)"
RAIL_UNFOLD_TOOLTIP = "메뉴 펼치기"

# ── Defect 추출 (매칭 없이 한쪽 폴더에서 고른 사진을 엑셀로) ─────────────────
# 흐름: 설정(한쪽만) → 후보 선별(매칭과 같은 화면) → 요약 → 저장.
EXTRACT_BUTTON = "Defect 추출"
# ★ 짧게 둔다 — [Defect 추출] 과 같은 자리를 바꿔 쓰므로, 길면 800px 창에서 액션바가
#   페이지를 창보다 넓게 민다(실측: "← 매칭 검증으로" 일 때 864px > 840px).
EXTRACT_TITLE = "Defect 추출"
EXTRACT_GROUP = "LOT"
# 여러 LOT — LOT 카드에 줄을 늘린다(최대 10개).  줄마다 슬롯을 따로 고른다.
EXTRACT_FOLDER_PLACEHOLDER = "LOT 또는 wafer 폴더 (끌어다 놓기 가능)"
# 끌어다 놓은 폴더가 LOT 줄 최대 개수를 넘을 때.
EXTRACT_DROP_TOO_MANY_FMT = "LOT 은 최대 {max}개까지 넣을 수 있어 {n}개는 넣지 않았습니다."
EXTRACT_LOT_ADD_FMT = "+ LOT 추가 ({n}/{max})"
EXTRACT_LOT_REMOVE = "이 LOT 빼기"
EXTRACT_SLOT_BTN_ALL = "슬롯: 전체"
EXTRACT_SLOT_BTN_FMT = "슬롯: {n}/{total}"
EXTRACT_SLOT_NEED_FOLDER = "먼저 이 줄의 폴더를 선택하세요."
# 교차검증(양방향) 스위치 — 매칭 모드의 실행 옵션.  앱을 켤 때마다 꺼진 채 시작한다.
CROSS_SWITCH = "교차검증 (양방향)"
# 엑셀 — 검증에만 있는 사진 행의 메모.  기준 쪽은 NOTE_UNMATCHED.
NOTE_ONLY_VAL = "매치 없음 (검증에만 있음)"
# 엑셀 — 짝 없는 줄의 정보 칸 맨 위 두 줄(2026-12-31).  둘째 줄은 아래 이름 · 좌표가 어느 쪽 사진의 것인지다.
# 이전 결과 엑셀 읽기(`utils/excel_ref`)가 둘째 줄을 보고 그 아래부터 읽는다.
EXCEL_NO_MATCH = "매치 없음"
EXCEL_INFO_OF_REF = "기준 사진"
EXCEL_INFO_OF_VAL = "검증 사진"
EXTRACT_WAFER_MAP_SWITCH = "Wafer Map 시트 넣기"
BTN_EXTRACT_START = "추출 시작"
# 선별 화면을 추출에 쓸 때 바꿔 끼우는 문구(`SelectPage.set_extract_mode`) — 키는 매칭
# 문구 이름 그대로다.  추출에는 '검증' 이 없다(사용자 지적).  패널 제목은 짧게 둔다
# (`test_pane_title_fits` — 매칭 제목과 글자 수가 같다).
EXTRACT_SELECT_TEXT = {
    "PANEL_LEFT_CANDIDATES": "추출 후보",
    "PANEL_CENTER_DECIDE": "추출 결정할 사진",
    "PANEL_RIGHT_TARGETS": "추출 대상",
    "BTN_VERIFY": "추출",
    "BTN_BATCH_EXCLUDE": "선택 항목 추출 제외",
    "BTN_BATCH_VERIFY": "선택 항목 추출 대상 지정",
    "BTN_INLINE_VERIFY_FMT": "선택 {n}장 추출",
    "BTN_MOVE_TO_TARGET": "추출 대상으로 이동",
    "BTN_VIEW_EXCLUDED_FMT": "제외한 사진 보기 ({n})",
    "BULK_SELECT_EXCLUDED_TITLE": "제외한 사진",
    "END_SELECTION_CONFIRM_FMT": (
        "남은 {n}장의 미결정 사진을 모두 제외하고 저장 단계로 넘어갈까요?"),
    "SHORTCUT_TOOLTIP": "단축키:  → = 추출   /   ← = 제외   /   Z = 되돌리기",
    "ZOOM_TITLE_TARGETS": "추출 대상인 사진들 — {slot}",
}
# 로딩 오버레이 단계 — 추출에는 매칭이 없다(마지막 단계는 선별 화면 준비).
EXTRACT_LOAD_JOURNEY_STEPS = ("폴더 스캔", "썸네일", "선별 준비")
EXTRACT_BLOCKED_HINT = "LOT 또는 wafer 폴더를 먼저 지정하세요."
# ── 좌표로 찾기 — Defect 추출의 옵션(`coords/coord_query.py`, 사용자 결정 2026-12-21 · 22) ──
# 적은 die 좌표에 맞는 사진만 선별 화면으로 넘긴다.  비운 칸은 조건에서 빠진다.
COORD_QUERY_SWITCH = "좌표로 찾기"
COORD_QUERY_TOOLTIP = "die 안 좌표를 적으면 모든 슬롯에서 그 자리의 Defect 만 고릅니다 · 비운 칸은 상관없음"
COORD_QUERY_SPOT_LABEL = "찾을 자리"
COORD_QUERY_FIELDS = ("col", "row", "x", "y")       # 묶음 칸 안의 이름 — (col, row) · (x, y)
COORD_QUERY_ANY = "전체"                             # 빈칸 = 상관없음
COORD_QUERY_UNIT = "µm"
COORD_QUERY_BASIS_LABEL = "입력 기준"
COORD_QUERY_BASIS_CAMTEK = "Camtek"
COORD_QUERY_BASIS_KLA = "KLA"
COORD_QUERY_BASIS_TOOLTIP = "적는 x · y 를 본 장비 · col / row 는 이 앱이 보여 주는 번호"
BTN_COORD_QUERY_START = "좌표로 찾기 시작"
COORD_QUERY_BLOCKED_HINT = "찾을 자리를 하나 이상 적으세요."
COORD_QUERY_TOL_HINT = "허용 오차를 적으세요."
# 로딩 여정 — '좌표 읽기' 가 둘째에 낀다(여정 규칙은 LOAD_JOURNEY_STEPS 주석 참조).
COORD_QUERY_LOAD_JOURNEY_STEPS = ("폴더 스캔", "좌표 읽기", "썸네일", "선별 준비")
COORD_QUERY_FOUND_FMT = "사진 {total}장 중 {found}장을 찾았습니다 (슬롯 {wafers}개)."
COORD_QUERY_NO_COORD_FMT = "좌표를 읽지 못한 사진 {n}장은 보지 못했습니다."
COORD_QUERY_NO_PITCH_FMT = "die 간격을 몰라 KLA 값과 비교하지 못한 사진 {n}장은 보지 못했습니다."
COORD_QUERY_CROSS_FMT = (
    "입력 기준({basis})과 장비가 다른 사진 {n}장은 보정 없이 봤습니다.\n"
    "두 장비의 기준점 어긋남과 Notch 방향은 맞추지 않았으니 사진을 직접 확인하세요."
)
COORD_QUERY_NONE = "조건에 맞는 사진을 찾지 못했습니다.\n찾을 자리와 허용 오차를 다시 확인하세요."
COORD_QUERY_FAILED_FMT = "좌표를 읽지 못해 찾기를 멈췄습니다.\n{error}"
EXTRACT_AUTOMATION_USER_SELECT = "추출할 사진을 직접 고릅니다"
EXTRACT_AUTOMATION_AUTO_ALL = "모든 사진 자동 — 선별 없이 전부 추출"
EXTRACT_NONE_FOUND = "추출할 사진을 찾지 못했습니다.\n폴더를 다시 확인하세요."
EXTRACT_NONE_CHOSEN_TITLE = "고른 사진이 없습니다"
EXTRACT_NONE_CHOSEN_BODY = (
    "추출할 사진을 고르지 않았습니다.\n"
    "한 장 이상 골라야 추출할 수 있습니다."
)
EXTRACT_SUMMARY_TITLE = "Defect 추출"
EXTRACT_SUMMARY_FMT = "슬롯 {wafers}개 · Defect {n}개"
# 저장 방식 — Recipe 로 나눌지(사용자 결정: 시트 분리 / 열 나란히 둘 다, 요약 창에서 고른다).
# 줄마다 그림이 뜻을 말한다 — 설명문 없음(현택님 2026-11-24, K2 B안).
EXTRACT_SAVE_HOW = "저장 방식"      # F16 — 이름 시트 위쪽 머리줄
EXTRACT_DISCARD_TITLE = "저장하지 않고 끝낼까요?"
EXTRACT_DISCARD_BODY = "선별을 건너뛰었으므로 여기서 끝내면 스캔 결과가 사라지고, 다시 추출하려면 스캔부터 다시 합니다."
BTN_DISCARD_SCAN = "저장 안 하고 끝내기"
EXTRACT_SAVE_SINGLE = "한 시트로 저장"
EXTRACT_SAVE_SHEETS = "Recipe별 시트로 저장"
EXTRACT_SAVE_COLUMNS = "Recipe별 열로 저장"
# Recipe 이름(Surface.flt 의 recipe 코드 → RecipesInfo.ini 이름).  못 읽으면 아래로.
EXTRACT_RECIPE_NONE = "Recipe 없음"
EXTRACT_RECIPE_CODE_FMT = "Recipe {code}"
# 저장 첫 단계 — 엑셀에 넣을 사진을 미리 준비한다(로딩 때 만든 것이 있으면 즉시 끝난다).
EXPORT_PREPARE_IMAGES = "엑셀에 넣을 사진 준비 중"
# 저장 방식 창 왼쪽 아래 — 선별에서 왔으면 선별로, 아니면 설정으로(K2 B안: 한 낱말).
EXTRACT_SUMMARY_BACK = "돌아가기"
# 저장 파일 이름 — 결과 엑셀 제목 규칙에 '추출' 을 붙인 것(사용자 결정).
EXTRACT_FILE_TITLE_FMT = "{machine} {tag} Defect 추출.xlsx"
EXTRACT_FILE_TITLE_FALLBACK_FMT = "{machine} Defect 추출.xlsx"
# 엑셀 — 요약 시트 D열 머리(C열 사진의 파일명·계측·좌표 칸)와 Wafer Map 시트 머리.
EXTRACT_INFO_HEADER = "정보"
EXTRACT_MAP_SHEET_COL = "Defect 위치"

# 선별 화면 — 사진 가운데만 잘라 크게 보기(결함은 사진 정중앙).
CENTER_CROP_LABEL = "가운데 확대"
CENTER_CROP_FULL = "전체"

# 좌표 보정(KLA ↔ Camtek) — 매칭 직전, 사용자가 '같은 결함' 사진 쌍을 골라 어긋남을 뺀다.
# 보정은 매칭 계산에만 쓰이고 엑셀·화면 좌표는 바뀌지 않는다(사용자 지시).
COORD_CAL_TITLE = "좌표 보정 (KLA ↔ Camtek)"
COORD_CAL_HINT_FMT = "왼쪽 {src} 사진 → 오른쪽 같은 Defect 의 {dst} 사진 (3쌍쯤)"
COORD_CAL_SRC_HEAD_FMT = "{side} 사진 {n}장"
COORD_CAL_SRC_MORE_FMT = "가까운 짝 후보가 있는 사진만 보입니다 · 후보가 많은 {n}장은 생략"
COORD_CAL_SIDE_REF_FMT = "기준({dev})"
COORD_CAL_PICK_FIRST = "왼쪽에서 사진을 고르세요."
COORD_CAL_CANDS_HEAD_FMT = "같은 Defect 의 {dst} 사진 · 숫자는 보정 전 거리"
COORD_CAL_ANCHOR_FMT = "기준 ({dev})"
COORD_CAL_DIST_FMT = "{d:.0f} µm"
COORD_CAL_PAIRED_FMT = "✓ {i}번 쌍"
COORD_CAL_PAIRS_NONE = (
    "고른 쌍이 없습니다 — 이대로 [보정 건너뛰기] 하면 허용 오차({tol:.0f} µm)보다 큰 짝은 "
    "대부분 매치 없음으로 나옵니다.")
COORD_CAL_PAIR_ROW_FMT = "{i}.  {a}  ↔  {b}      가로 {dx:+.0f} · 세로 {dy:+.0f} µm"
COORD_CAL_RESULT_FMT = "보정값  가로 {dx:+.0f} µm · 세로 {dy:+.0f} µm   ({n}쌍 · 쌍별 남은 오차 최대 {r:.0f} µm)"
COORD_CAL_RESIDUAL_WARN_FMT = (
    "남은 오차가 큰 쌍이 있습니다(최대 {r:.0f} µm). 잘못 고른 쌍은 지우세요.")
KLA_INFO_BROKEN_FMT = (
    "KLA 정보파일(.001)이 비어 있는 슬롯이 {n}개 있습니다:\n{names}\n\n"
    "파일 이름의 WaferID 와 슬롯 번호가 상대 장비와 맞는 {k}개는 짝을 지었습니다.\n"
    "이 슬롯들은 KLA Defect 좌표가 없어 좌표 매칭이 안 됩니다. KLA 결과 파일을 확인하세요.")
WAFER_ID_TYPO_FMT = (
    "WaferID 가 조금 달라 오타로 보고 같은 웨이퍼로 짝지은 슬롯이 {n}개 있습니다:\n{rows}\n\n"
    "오타 쪽은 WaferID 끝 두 글자(체크 문자)가 맞지 않았습니다. 다른 웨이퍼면 결과를 확인하세요.")
WAFER_ID_TYPO_ROW_FMT = "  기준 {ref}  ↔  검증 {val}   ({d}글자 다름{slot})"
WAFER_ID_TYPO_SLOT_FMT = ", 슬롯 #{no} 같음"
COORD_CAL_AUTO_FMT = "자동 계산값  가로 {dx:+.0f} µm · 세로 {dy:+.0f} µm   (근거 {n}쌍)"
COORD_CAL_AUTO_WEAK_FMT = (
    "자동 계산은 근거가 부족합니다(맞는 짝 {n} / {need}쌍). "
    "같은 Defect 쌍을 직접 고르세요.")
COORD_CAL_AUTO_AMBIGUOUS_FMT = (
    "자동 계산이 한 값으로 모이지 않습니다(맞는 짝 {n}쌍 · 다른 후보 무리 {m}쌍). "
    "같은 Defect 쌍을 직접 고르세요.")
COORD_CAL_AUTO_DIFF_FMT = (
    "고른 쌍의 보정값이 자동 계산값(가로 {ax:+.0f} · 세로 {ay:+.0f} µm)과 {d:.0f} µm 다릅니다. "
    "같은 Defect 가 맞는지 확인하세요.")
COORD_CAL_AUTO_DIFF_WEAK_FMT = (
    "고른 쌍의 보정값이 자동 추정값(근거 부족 · 가로 {ax:+.0f} · 세로 {ay:+.0f} µm)과 {d:.0f} µm 다릅니다. "
    "같은 Defect 가 맞는지 확인하세요.")
COORD_CAL_FEW_PAIRS_FMT = (
    "쌍이 {n}개뿐이라 잘못 고른 쌍을 가려낼 수 없습니다 — {need}쌍 이상 고르세요(적용은 할 수 있습니다).")
COORD_CAL_UNDECIDED_TITLE = "좌표 보정을 정하지 못했습니다"
COORD_CAL_UNDECIDED_FMT = (
    "KLA 와 Camtek 의 기준점 차이(보정값)를 정하지 못한 채 매칭합니다.\n"
    "{why}\n\n"
    "두 장비의 차이가 허용 오차({tol:.0f} µm)보다 크면 대부분의 짝이 매치 없음으로 나올 수 있습니다. "
    "결과가 이상하면 이 경고를 떠올리세요.")
COORD_CAL_UNDECIDED_NO_CAND = "가까운 짝 후보가 있는 사진이 없었습니다(차이가 아주 크거나, 같은 웨이퍼가 아닐 수 있습니다)."
COORD_CAL_REMOVE = "지우기"
COORD_CAL_SKIP = "보정 건너뛰기"
COORD_CAL_APPLY = "보정 적용"
NOTCH_TITLE = "Notch 방향"
NOTCH_SIDE_FMT = "{side} · {machine}"
NOTCH_REF = "기준"
NOTCH_VAL = "검증"
NOTCH_DIRS = {"up": "위", "left": "왼쪽", "right": "오른쪽", "down": "아래"}
NOTCH_OK = "확인"
NOTCH_CANCEL = BTN_CANCEL
NOTCH_AUTO = "자동 감지"
NOTCH_CHECKING = "Notch 방향 확인 중"
KLA_SIDE_CHECKING = "KLA 장비 폴더 확인 중"
NOTCH_AUTO_BUSY = "검증 폴더를 네 방향으로 돌려 맞춰 보는 중"
NOTCH_AUTO_BUSY_FMT = "돌려 맞춰 보는 중 · {done} / {total}"   # 창 폭(460)에 한 줄로
NOTCH_AUTO_FOUND_FMT = "검증 Notch: {dir} (기준 사진 {hit}장이 짝을 찾았습니다)"
NOTCH_AUTO_UNSURE = "뚜렷한 방향을 찾지 못했습니다 — 직접 골라 주세요."
NOTCH_REF_CHANGED = "기준을 바꿨습니다 — [자동 감지] 로 검증 방향을 다시 맞춰 보세요"
NOTCH_FAIL_FMT = ("Notch 방향을 맞추지 못했습니다 — 웨이퍼 중심·die 크기를 읽을 수 없는 폴더가 있습니다.\n"
                  "{detail}")
NOTCH_LOG_FMT = "Notch 방향 보정(매칭 전용): {dirs}"

COORD_CAL_LOADING = "좌표 보정 준비 중"

# ── GL 히스토그램 뷰어 ────────────────────────────────────────────────────
GL_BUTTON = "GL 히스토그램"
IMAGE_INFO_GL = GL_BUTTON          # 이 화면을 여는 버튼 = 메뉴 이름
IMAGE_INFO_GL_CHECKING = "짝 Scan 을 찾는 중입니다 — 찾으면 켜집니다"
IMAGE_INFO_GL_NO_SCAN = "짝 Scan 을 못 찾아 GL 로 볼 수 없습니다"
IMAGE_INFO_GL_UNREAD = "사진을 읽지 못해 GL 로 볼 수 없습니다"
IMAGE_INFO_GL_COLOR = "컬러 사진은 GL 로 볼 수 없습니다"
# 못 누르는 동안 단추가 스스로 말하는 까닭(현택님이 고르신 안 2026-12-31).
IMAGE_INFO_GL_CHECKING_BTN = "Scan 찾는 중"
IMAGE_INFO_GL_NO_SCAN_BTN = "Scan 없음"
IMAGE_INFO_GL_UNREAD_BTN = "사진 못 읽음"
IMAGE_INFO_GL_COLOR_BTN = "컬러 Scan"
GL_COMING_SOON = "Coming soon"
GL_COMING_SOON_TOOLTIP = "GL 히스토그램 — 준비 중입니다"
GL_TITLE = GL_BUTTON
GL_OPEN = "사진 선택"
GL_OPEN_FILTER_FMT = "사진 ({patterns});;모든 파일 (*.*)"
GL_EMPTY_HINT = "사진을 열거나 이곳에 끌어다 놓으세요"
GL_LOADING = "사진을 불러오는 중"
GL_SAVING = "저장하는 중"
GL_SAVE_XLSX = "엑셀로 저장"
GL_SAVE_PNG = "색 칠한 PNG 저장"
GL_SAVE_PNG_SHORT = "그림으로 저장"
GL_SAVE_XLSX_TITLE = "GL 분석 엑셀 저장"
GL_SAVE_PNG_TITLE = "색 칠한 PNG 저장"
GL_SAVE_FAILED_FMT = "저장 실패 · {why}"
# 저장할 파일이 엑셀에 열려 있을 때 — OS 원문 대신 할 일을 먼저 말한다(결과 화면과 같은 안내).
GL_SAVE_LOCKED = "저장 실패 · 그 파일이 엑셀에서 열려 있으면 닫은 뒤 다시 저장해 주세요."
GL_NO_IMAGE = "먼저 사진을 열어 주세요."
GL_COMPARE = "두 사진 비교"
GL_COMPARE_CLOSE = "사진 하나로 돌아가기"
GL_CMP_PICK = "비교할 B 사진 고르기"
GL_CMP_MISMATCH_FMT = ("두 사진은 크기와 비트가 같아야 ROI 를 겹칠 수 있습니다. "
                       "A {a} · B {b}")
GL_CMP_CLOSED_FMT = "새 A 사진({a})이 B 와 크기나 비트가 달라 비교를 닫았습니다."

GL_TOOL_MOVE = "이동"
GL_TOOL_RECT = "사각형"
GL_TOOL_CIRCLE = "원"
GL_FIT = "맞춤"
GL_UNDO = BTN_UNDO              # 그림 버튼이라 툴팁으로 뜬다
GL_CLEAR = "모두 지우기"
GL_ROI_DEFECT = "Defect"
GL_DEFECT_GO = "Defect 위치"
GL_DEFECT_GO_OFF_TIP = "컬러 Defect 사진을 열면 쓸 수 있습니다"

GL_THR_LOW = "하한 이하 = 파랑"
GL_THR_HIGH = "상한 이상 = 빨강"
GL_THR_ORDER_NOTE = "하한은 상한보다 작아야 해서 상한 바로 아래에서 멈췄습니다."
GL_SCOPE_ALL = "사진 전체"
GL_SCOPE_ROI = "ROI 안쪽만"
GL_SCOPE_OFF = "끄기"
GL_SCOPE_LABEL = "색칠 범위"
GL_THR_EDIT_TIP = "끌어 옮기기 · 값 칩 눌러 입력 · ←→ 1, Shift 10"
GL_HIST = "GL 히스토그램"
GL_HIST_ALL = "사진 전체"
GL_HIST_BY_ROI = "ROI 별로 보기"
GL_HIST_BY_ROI_NEED = "ROI 를 먼저 그리면 켤 수 있습니다"
GL_HIST_BY_ROI_CMP = "두 사진 비교 중에는 쓸 수 없습니다"
GL_ZONE_LOW = "하한 이하"
GL_ZONE_MID = "사이"
GL_ZONE_HIGH = "상한 이상"

GL_COL_ROI = "ROI"
GL_COL_BOX = "위치·크기"
GL_COL_COUNT = "픽셀 수"
GL_COL_MEAN = "평균"
GL_COL_STD = "표준편차"
GL_COL_MIN = "최소"
GL_COL_MAX = "최대"
GL_COL_BELOW = "하한 이하"
GL_COL_ABOVE = "상한 이상"
GL_ROW_ALL = "사진 전체"

GL_STATUS_FMT = "x {x}  y {y}   GL {gl}"
GL_STATUS_ZOOM_FMT = "배율 {zoom}%"

GL_WARN_COLOR = "컬러 사진 · 밝기(0.299R+0.587G+0.114B)로 분석"
GL_WARN_JPEG = "JPEG 는 원본 GL 과 조금 다를 수 있음"
GL_WARN_COLOR_SHORT = "밝기로 분석"
GL_WARN_JPEG_SHORT = "JPEG"
GL_NOTE_SCAN_MISSING_SHORT = "Scan 없음 · 밝기로 분석"
GL_WARN_HUGE = "1억 화소 초과 · 느릴 수 있음"
GL_SCAN_FOUND_FMT = "Scan 사진 {name} 의 Defect 위치(300 µm) · 맞춤(F)으로 전체"
GL_SCAN_MISSING_FMT = "Scan 사진을 못 찾았습니다 — {why} · 컬러 사진 밝기로 분석"
GL_SCAN_WHY_UNKNOWN = "원인을 알 수 없음"
GL_SCAN_WHY = {
    "no_manifest": "폴더에 ScanResultImageList.txt 가 없음",
    "unsupported_version": "Scan 목록 형식(Version)이 다름",
    "no_coordinates": "이 사진의 Defect 좌표를 못 읽음",
    "no_pixel_size": "Scan 픽셀 크기를 못 읽음",
    "no_candidate": "Defect 위치를 담은 Scan 사진이 목록에 없음",
    "unreadable_scan": "Scan 사진을 읽다가 실패",
}

GL_RAW_TITLE = "RAW 사진 설정"
GL_RAW_WIDTH = "가로(px)"
GL_RAW_HEIGHT = "세로(px)"
GL_RAW_BITS = "비트"
GL_RAW_ENDIAN = "바이트 순서"
GL_RAW_LITTLE = "Little endian"
GL_RAW_BIG = "Big endian"
GL_RAW_HEADER = "헤더 크기(byte)"
GL_RAW_OK = "열기"
GL_RAW_CANCEL = BTN_CANCEL   # 같은 낱말은 대표 키 하나로(S20)

GL_XLSX_SHEET_STATS = "ROI 통계"
GL_XLSX_SHEET_HIST = "히스토그램"
GL_XLSX_SHEET_INFO = "분석 조건"
GL_XLSX_GL = "GL"

GL_CANVAS_NAME = "GL 사진 화면"
GL_TOO_SMALL = "도형이 너무 작습니다 (최소 2 px)"
GL_LOUPE_FMT = "X {x}  Y {y}  GL {gl}"
GL_LOUPE_LOW = "  ▼하한 이하"
GL_LOUPE_HIGH = "  ▲상한 이상"
GL_HIST_HOVER_FMT = "GL {a:,}–{b:,} · {items}"      # 사진에서 또렷이 남는 밝기 범위와 같다
GL_HIST_HOVER_ONE_FMT = "{n:,}개 ({pct:.2f}%)"
GL_HIST_HOVER_ITEM_FMT = "{name} {n:,}개 ({pct:.2f}%)"
GL_PNG_ROIS = "ROI 선·이름도 그리기"
GL_PNG_WRITE_FAILED = "PNG 파일을 쓸 수 없음"
GL_INFO_PHOTO = "사진"
GL_INFO_ANALYZED = "분석한 사진"
GL_INFO_SIZE = "크기"
GL_INFO_BITS = "GL 범위"
GL_INFO_LOW = "하한 이하"
GL_INFO_HIGH = "상한 이상"
GL_INFO_SCAN = "Scan 사진"
GL_INFO_B = "B 사진"
GL_COL_BELOW_PCT = "하한 이하 %"
GL_COL_ABOVE_PCT = "상한 이상 %"

# 끌어다 놓기 · 붙여넣기 (ui/drop_paths.py 를 쓰는 화면들의 짧은 안내)
DROP_ONE_AT_A_TIME = "한 번에 하나씩 놓아 주세요"
DROP_NO_PATH_IMAGE = "파일 위치가 없는 그림입니다 — 탐색기에서 파일을 복사해 붙여 넣으세요"
DROP_NOT_FOUND = "찾을 수 없는 경로입니다"
DROP_WRONG_KIND_FOLDER = "폴더나 사진을 놓아 주세요"
DROP_WRONG_KIND_IMAGE = "사진 파일을 놓아 주세요"
DROP_SETUP_FULL = "기준·검증 칸이 모두 차 있습니다 — 바꿀 칸 위에 놓으세요"
DROP_NOTHING_TO_PASTE = "붙여 넣을 파일이 없습니다 — 탐색기에서 파일을 복사하세요"
# 끌어놓기 표시(알약) — 놓으면 무슨 일이 일어나는지 / 왜 못 받는지
DROP_PILL_REF = "기준 폴더로"
DROP_PILL_VAL = "검증 폴더로"
DROP_PILL_EXCEL_REF = "엑셀로 기준 불러오기"
DROP_PILL_SETUP_FULL = "바꿀 칸 위에 놓으세요"
DROP_PILL_ADD_FOLDER = "폴더 추가"
DROP_PILL_OPEN_IMAGE = "사진 열기"
DROP_PILL_SHOW_ON_MAP = "맵에 표시"
DROP_PILL_FOLDER_MAP = "폴더 맵 보기"
DROP_PILL_ONLY_IMAGE = "사진만 받습니다"
DROP_PILL_ONLY_FOLDER_PHOTO = "폴더·사진만 받습니다"

# ── Overkill 튜닝 · Defect 고르기 팝업 — 왼쪽 Overkill · 오른쪽 Defect(후보 선별과 같은 짜임) ──
OVERKILL_PICK_TITLE = "Defect 고르기"
OVERKILL_PICK_ZONE_TIP = "Zone"
OVERKILL_PICK_COUNTS_FMT = "전체 {total} · 남음 {left}"
OVERKILL_PICK_VIEW_ZONE = "Zone별"
OVERKILL_PICK_REVIEW_DEFECT_FMT = "리뷰 Defect {n}개"        # 불러온 리뷰 결과만 모아 고친다(현택님 2026-12-22)
OVERKILL_PICK_REVIEW_OVERKILL_FMT = "리뷰 Overkill {n}"
OVERKILL_PICK_REVIEW_POS_FMT = "{total}장 중 {i}번째"
OVERKILL_PICK_REVIEW_CLASS_FMT = "리뷰 결과 {name}"
OVERKILL_PICK_PANE_OVERKILL = "Overkill"
OVERKILL_PICK_PANE_DEFECT = "Defect"
OVERKILL_PICK_PANE_FMT = "{name}  {n}"
OVERKILL_PICK_BTN_OVERKILL = "← Overkill"
OVERKILL_PICK_BTN_DEFECT = "Defect →"
OVERKILL_PICK_BTN_UNDO = BTN_UNDO
OVERKILL_PICK_BTN_CANCEL = BTN_CANCEL   # 같은 낱말은 대표 키 하나로(S20)
OVERKILL_PICK_BTN_APPLY_FMT = "적용 · Defect {n}개"
OVERKILL_PICK_ALL_PHOTOS = "전체 사진"
OVERKILL_PICK_DONE = "다 골랐습니다"
OVERKILL_PICK_LOADING = "불러오는 중"
OVERKILL_PICK_EMPTY = "사진 없음"
OVERKILL_PICK_RESULT_FMT = "적용하면 새로 빠짐 {drop} · Overkill로 고른 {n}개 중 {gone}개 빠짐"
OVERKILL_PICK_MISSED_FMT = "놓침 {k}"
OVERKILL_NOT_BY_FILTER = "검출 단계({name})가 잡은 Defect 입니다 — ‘검출 단계 (Dark/Bright)’ 하한으로만 빠집니다"
OVERKILL_NOT_BY_FILTER_FIXED = "검출 단계({name})가 잡은 Defect 입니다 — 이 종류의 하한은 앱에서 바꿀 수 없어 기준을 바꿔도 빠지지 않습니다"

# ── 어느 Zone에서 왔니?(Defect 분류별 조회, 현택님 이름 2026-11-23) ──────────────────
ZO_BUTTON = "어느 Zone에서 왔니?"
ZO_TITLE = "어느 Zone에서 왔니?"
ZO_ADD_FOLDER = "폴더 선택"
ZO_ADD_FOLDER_TIP = "웨이퍼 폴더 또는 LOT 폴더"
ZO_EMPTY = "웨이퍼 폴더 또는 LOT 폴더를 더하세요"
ZO_NO_INFO_FMT = "분류 정보 없음 {n}폴더(Surface.flt 없음): {names}"
ZO_LOADING = "Defect 읽는 중"
ZO_LOADING_WAFERS = "웨이퍼 읽는 중"
ZO_LOADING_PHOTOS = "사진 짝 찾는 중"
ZO_READING_MORE = "더 넣은 폴더 읽는 중"                 # 덮개 없이 알림 줄에(L7)
ZO_READING_MORE_FMT = "더 넣은 폴더 읽는 중 · {done} / {total}"
ZO_READ_FAIL = "못 읽음: {err}"
ZO_NO_PIXEL = "픽셀 크기를 못 읽어 크기(µm)는 비웠습니다"
ZO_CHIP_REMOVE_TIP = "빼기"
ZO_CAP_FMT = "장비 저장 상한({cap})에서 잘린 웨이퍼 {n}장 — 그 웨이퍼는 Defect 가 일부만 있습니다"
ZO_FACET_CLASS = "Bin"
ZO_FACET_CUR = "재분류"
ZO_FACET_TYPE = "검출 종류"
ZO_FACET_RECIPE = "Recipe"
ZO_FACET_ZONE = "Zone"
ZO_FACET_WAFER = "웨이퍼"
ZO_FACET_LOT = "LOT · 웨이퍼"
ZO_LOT_TOGGLE_TIP = "웨이퍼 목록 펴기 · 접기"
ZO_COORD_HEAD = "좌표"
ZO_COORD_COL = "col"
ZO_COORD_ROW = "row"
ZO_COORD_WARN_FMT = "번호가 확실하지 않은 웨이퍼 {n}장"
ZO_MIN_AREA = "Area ≥ (µm²)"
ZO_MIN_WIDTH = "Width ≥ (µm)"
ZO_MIN_LENGTH = "Length ≥ (µm)"
ZO_MIN_CONTRAST = "Contrast ≥"
ZO_PARAM_OPEN = "▸  파라미터 열기"
ZO_PARAM_CLOSE = "▾  파라미터 닫기"
ZO_CLEAR = "고른 것 모두 풀기"
ZO_CLASS_FMT = "{no} · {name}"
ZO_CLASS_UNKNOWN = "{no} · (이름 없음)"
ZO_TYPE_FMT = "Type {bits}"
ZO_RECIPE_FMT = "Recipe {n}"
ZO_ZONE_FMT = "Zone {n}"
ZO_UNKNOWN = "모름"
ZO_CAUGHT_FILTER = "기준 묶음"
ZO_CAUGHT_DARK = "검출 단계 Dark"
ZO_CAUGHT_BRIGHT = "검출 단계 Bright"
ZO_CAUGHT_DETECT = "검출 단계"
ZO_CAUGHT_HEIGHT = "Height"
ZO_SORT_WAFER = "웨이퍼 순"
ZO_SORT_TIP = "정렬"
ZO_VIEW_TILES = "사진"
ZO_VIEW_TABLE = "표"
ZO_MORE_FMT = "더 보기 +{n}"
ZO_NONE = "고른 조건에 맞는 Defect 가 없습니다"
ZO_NO_PHOTO = "사진 없음"
ZO_DETAIL_EMPTY = "사진이나 줄을 누르세요"
ZO_DETAIL_COLOR = "컬러 사진"
ZO_DETAIL_SCAN = "Scan image"     # 사진 정보 화면과 같은 칸 이름(S13)
ZO_DETAIL_SCAN_WAIT = "Scan 사진 불러오는 중"
ZO_DETAIL_SCAN_NONE = "Scan 없음"
ZO_ROW_LOT = "LOT"
ZO_ROW_WAFER = "웨이퍼"
ZO_ROW_SLOT = "슬롯"
ZO_ROW_COLROW = "col / row"
ZO_ROW_NUMBER_WARN = "번호 확실하지 않음 · 장비 화면 확인"
ZO_ROW_RECIPE = "Recipe"
ZO_ROW_ZONE = "Zone"
ZO_ROW_CLASS = "첫 분류"
ZO_ROW_CUR = "재분류"
ZO_ROW_TYPE = "검출 종류"
ZO_BTN_ENLARGE = BTN_VIEW_LARGER
ZO_BTN_INFO = IMAGE_INFO_BUTTON   # 이 화면을 여는 버튼 = 메뉴 이름
ZO_BTN_EXCEL = "엑셀로 저장"
ZO_BTN_EXCEL_TIP = "Defect 추출과 같은 양식"
ZO_EXCEL_NONE = "저장할 사진이 없습니다 — 사진 있는 Defect 를 고르세요"
ZO_NO_SLOT = "—"
ZO_COL_LOT = "LOT"
ZO_COL_WAFER = "웨이퍼"
ZO_COL_COLROW = "col / row"
ZO_COL_RECIPE = "Recipe"
ZO_COL_ZONE = "Zone"
ZO_COL_CLASS = "첫 분류"
ZO_COL_CUR = "재분류"
ZO_COL_TYPE = "검출 종류"
ZO_COL_AREA = "Area µm²"
ZO_COL_WIDTH = "Width µm"
ZO_COL_LENGTH = "Length µm"
ZO_COL_CONTRAST = "Contrast"
ZO_COL_HEIGHT = "Height µm"
ZO_COL_PHOTO = "사진"
ZO_LOADED_FMT = "불러온 폴더 {f} · 웨이퍼 {w}장 · Defect {n}개"
ZO_SHOWN_FMT = "{shown}개 표시"
ZO_NOTICE_REMOVED = "{name} 뺌"
ZO_FACET_CAP = "잘림"
ZO_TABLE_CAP_FMT = "표는 앞 {n}줄까지 보입니다 — 더 좁혀 고르거나 엑셀로 저장하세요"
ZO_EXCEL_NONE = "저장할 사진이 없습니다 — 사진 있는 Defect 를 고르세요"
ZO_EXCEL_BODY_FMT = "사진 있는 Defect {n}개 · 웨이퍼 {w}장"
ZO_EXCEL_NAME_FMT = "어느Zone_{lot}_{ts}.xlsx"
ZO_SAVE_XLSX_TITLE = "어느 Zone 엑셀 저장"                 # OS 저장 창 제목(P5)
ZO_UNIT = "개"


# ── 팝업 개선(UI/UX 전수조사 SA, 사본 시뮬레이션) ─────────────────────────
# P2 — 고른 것을 버리는 닫기는 한 번 묻는다
BTN_APPLY_CHANGES = "적용"
BTN_DISCARD_CLOSE = "버리고 닫기"
OVERKILL_PICK_CLOSE_ASK = "고른 내용을 적용할까요?\n[버리고 닫기] 를 누르면 이번에 바꾼 것이 사라집니다."
SLOT_MAP_CLOSE_ASK_FMT = "지어 둔 짝 {n}개를 적용할까요?\n[버리고 닫기] 를 누르면 그 슬롯들은 결과에 한쪽에만 있는 슬롯으로 남습니다."
# P9 — 질문 버튼에 하는 일을 적는다
BTN_KEEP_MATCHING = "계속 매칭"
BTN_STOP_MATCHING = "중단"
BTN_GO_BACK = "돌아가기"
BTN_START_NEW = "새로 시작"
BTN_BACK_TO_SETUP = "설정으로"
BTN_KEEP_SELECTING = "계속 고르기"
BTN_EXCLUDE_REST = "남은 사진 제외"
BTN_REUSE_REF = "그대로 쓰기"
BTN_PICK_AGAIN = "새로 고르기"
BTN_COMPARE_SAME = "같은 폴더 비교"
BTN_CONFIRM_MATCHES = "매치 확정"
BTN_CLOSE_WITHOUT = "확정 안 하고 닫기"
# P8 — 제목이 사실을 말한다
TITLE_EXCEL_REF_PARTIAL = "일부 사진에 좌표가 없습니다"
TITLE_MULTI_VAL_DUPLICATE = "같은 폴더가 두 번 들어갔습니다"
OPEN_SHORTCUT_TIP = "Ctrl+O 로 다시 열기"
TITLE_EXCEL_REF_FAILED = "엑셀을 기준으로 쓸 수 없습니다"
TITLE_FOLDER_NEEDED = "폴더를 먼저 지정하세요"
TITLE_NO_SLOTS = "슬롯이 없습니다"
TITLE_COORD_MATCH_STOPPED = "좌표 매칭을 멈췄습니다"
TITLE_BACKEND_LOAD_FAILED = "영상 처리 구성 요소를 불러오지 못했습니다"
# P11 — 매핑 창 위 알림 줄
SLOT_MAP_NOTES_HEAD = "스캔 확인"
# P20 — 이전 설정 복원 띠
RESUME_BAR_TEXT = "마치지 못한 검증이 있습니다 — 이전 입력값(폴더·호기·판정 기준)을 불러올 수 있습니다."
RESUME_BAR_LOAD = "이전 입력값 불러오기"
RESUME_BAR_CLEAR = "지우기"
# 끝낸 검증 다시 열기 — 위와 같은 띠
REOPEN_BAR_FMT = "{when} 에 끝낸 검증 · 매치 {matches} · 매치 없음 {misses}"
REOPEN_BAR_CANNOT_FMT = " · 비교 못 함 {n}"
REOPEN_BAR_OPEN = "다시 열기"
LOAD_REOPEN = "그때 파일이 그대로인지 확인 중"
REOPEN_FAILED_TITLE = "다시 열 수 없습니다"
REOPEN_FILES_FMT = "끝낸 뒤에 폴더의 파일이 바뀌었습니다.\n{counts}\n예: {name}"
REOPEN_GONE_FMT = "없어짐 {n}"
REOPEN_CHANGED_FMT = "바뀜 {n}"
REOPEN_ADDED_FMT = "새로 생김 {n}"
REOPEN_UNREACHABLE_FMT = "폴더를 읽지 못했습니다.  서버 연결을 확인하신 뒤 다시 눌러 주세요.\n{path}"
REOPEN_BROKEN = "저장해 둔 결과를 읽지 못했습니다.  [검증 시작] 으로 새로 하셔야 합니다."
# P21 — 크게 보기 실패
PHOTO_OPEN_FAILED = "사진을 열지 못했습니다 (파일이 옮겨졌거나 손상됨)"

# Defect 타임머신(사진 한 장의 자리를 같은 웨이퍼의 다른 공정에서 찾는다)
TM_BUTTON = "Defect 타임머신"
TM_TITLE = "Defect 타임머신"
TM_PICK = "폴더 선택"
TM_PICK_TITLE = "LOT 폴더 선택"
TM_OPENING = "폴더를 살펴보는 중"
TM_LOADING = "다른 공정에서 같은 자리를 찾는 중"
TM_LOADING_STEP_FMT = "읽는 중 — {name}"
TM_OPEN_TIP = "사진 · 폴더를 엽니다(끌어 놓아도 됩니다) — 지금 연 LOT 안이면 그 자리로 갑니다"
TM_BASE_TIP = "기준 Step — 이 Step 웨이퍼의 Defect 를 하나씩 넘깁니다"
TM_WAFER_TIP = "보고 있는 웨이퍼 — 웨이퍼는 아래 줄에 이어져 있어 ← → 로 넘어갑니다"
TM_WAFER_POS_FMT = "{name} · {k}/{n}"
TM_PREP_FMT = "준비 {k} / {n}"
TM_PREP_CANCEL_TIP = "준비 멈추기 (Esc) — 이미 보이는 칸은 그대로 둡니다"
TM_SIZE_LABEL = "크기"
TM_TAKE_TIP = "이 Defect 를 엑셀에 넣을 것으로 담습니다 (Space)"
TM_TILE_TIP = "두 번 누르면 크게 · 오른쪽 버튼은 메뉴(Defect 정보 등) · ← → 로 Defect 를 옮깁니다"
TM_TILE_BASE_FMT = "기준 ({c}, {r})"
TM_TILE_BASE_NUM_FMT = "기준 {num}"       # num 앞에 ⚠ 가 붙거나 '확인 불가'
TM_NUM_FMT = "({c}, {r})"
TM_TILE_MATCH_FMT = "{d:.0f} µm"
TM_TILE_MATCH_N_FMT = "{d:.0f} µm · 후보 {n}"
TM_MORE_FMT = "+{n}"
TM_MORE_TIP = "가려진 후보를 더 폅니다"
TM_LESS = "접기"
TM_LESS_TIP = "후보를 두 줄로 접습니다"
TM_TILE_PICKED_FMT = "고름 · {d:.0f} µm"
TM_TILE_CANDS_FMT = "후보 {n} · {d:.0f} µm"
TM_TILE_PENDING = "읽는 중"
TM_WARN_MARK = "⚠"
TM_TL_TIP_BASE = "기준 Step"
TM_TL_HIDE = "누르면 숨기기"
TM_TL_SHOW = "누르면 다시 보이기"
TM_SIDE_TITLE = "보일 Step"
TM_SEG_ALL = "전체"
TM_SEG_FIRST = "1차"
TM_SEG_RE = "재리뷰"
TM_SEG_ALL_TIP = "모든 Step 보이기"
TM_SEG_FIRST_TIP = "1차 리뷰 Step 만 보이기(재리뷰 Step 숨김)"
TM_SEG_RE_TIP = "재리뷰 Step 만 보이기(1차 Step 숨김)"
TM_CHIP_BASE = "기준"
TM_CHIP_RE = "재"
TM_BASKET_TOP_FMT = "★ 담음 {n}"
TM_ROUTE_TITLE = "어떻게 열까요?"
TM_ROUTE_FMT = "{name} 은 지금 연 LOT 밖에 있습니다."
TM_ROUTE_BASE = "기준으로 열기"
TM_ROUTE_ADD = "비교에 더하기"
TM_ROUTE_MANY_FMT = "{n}개를 넣었습니다."
TM_ROUTE_MANY_BASE = "첫째를 기준으로 열기"
TM_ROUTE_MANY_ADD = "모두 비교에 더하기"
TM_ALREADY_LOT = "이미 연 LOT 입니다"
TM_NOT_DEFECT = "Defect 사진이 아닙니다(Scan · 정렬 사진은 넘기지 않습니다)"
TM_JUMP_FMT = "{step} 사진과 짝인 기준 Defect 로 왔습니다"
TM_ASK_BASE_TITLE = "기준 Defect 를 못 찾았습니다"
TM_ASK_BASE_FMT = "지금 기준 웨이퍼에 이 사진과 짝인 Defect 가 없습니다. {step} 을 기준으로 볼까요?"
TM_ASK_BASE_YES = "기준으로 보기"
TM_BASKET_ASK_TITLE = "담은 Defect 가 있습니다"
TM_BASKET_ASK_FMT = "담은 Defect {n}개는 다른 자재를 열면 사라집니다."
TM_BASKET_DROP = "버리고 계속"
TM_BASKET_SAVE = "먼저 엑셀로 저장"
TM_CLOSE_BASKET_FMT = "담은 Defect {n}개를 아직 엑셀로 저장하지 않았습니다. 지금 닫으면 사라집니다."
TM_CLOSE_BASKET_QUIT = "그냥 닫기"
TM_CLOSE_LOST_BASKET_FMT = "담은 Defect {n}개"
TM_CAL_BANNER = "좌표 보정 실패. 수동 보정 진행해주세요."
TM_CAL_BTN = "좌표 수동 보정"
TM_CAL_NO_PAIRS = "고를 만한 Defect 쌍이 없습니다"
TM_NO_PAIR = "짝 없음"
TM_NO_PAIR_NEAR = "짝 없음 — 이 자리 근처(±1 die · 3×허용오차)에 Defect 사진이 없습니다"
# 못 본 Step — '짝 없음'(찍었는데 이 자리에 없음)과 나눠 Step 줄 · 엑셀 칸에 적는다(현택님이 고르신 안 2026-12-31).
TM_MISS_FOLDER = "폴더 없음"
TM_MISS_COORD = "좌표 없음"
TM_MISS_READ = "못 읽음"                   # 서버가 끊기는 등 읽기에 실패 — 있는지 없는지 모른다
TM_MISS_HALT = "멈춤"                      # 엑셀에는 'TM_EXCEL_ST_UNREAD' 로 적는다
TM_NO_WAFER = TM_MISS_FOLDER + " — 이 Step 에 같은 웨이퍼 폴더가 없습니다"
TM_NO_READ = TM_MISS_READ + " — 이 Step 의 폴더나 파일을 읽지 못했습니다"
TM_NO_COORD_FMT = "좌표를 못 읽은 사진 {n}장"
TM_OFFSET_FMT = "KLA↔Camtek 어긋남 ({dx:+.0f}, {dy:+.0f}) µm 보정"
TM_CAND_DIST_FMT = "{d:.0f} µm"
TM_CAND_TIP = "누르면 이 후보를 고릅니다(엑셀에 이 사진이 들어갑니다) · 두 번 누르면 크게"
TM_WARN_AMBIGUOUS = "웨이퍼 폴더가 여러 개 맞습니다 — 모두에서 찾았습니다"
TM_WARN_NO_OFFSET = "KLA↔Camtek 어긋남을 믿을 만하게 못 구해 보정 없이 찾았습니다"
TM_WARN_NOTCH = "KLA 노치가 아래가 아닙니다 — 돌리지 않고 찾았습니다"
TM_WARN_TARGET_NO_COORD = "기준 사진의 좌표를 읽지 못했습니다"
TM_WARN_FRAME = "이 Step 을 읽다 실패했습니다"
TM_WARN_KLA_EMPTY_FMT = "정보파일 {name} 이 비어 좌표를 읽을 수 없습니다"
TM_WARN_EMPTY_INFO_HERE = "정보파일이 빈 KLA 폴더가 있어 이름으로는 짝짓지 않았습니다"
TM_WARN_PARTIAL_ID = "이름이 잘린 웨이퍼 폴더와 짝지었습니다"
TM_NOTICE_CORRECTED_FMT = "{lot} 를 열었습니다 — 고른 폴더가 든 LOT 입니다"
TM_NOTICE_SKIPPED_FMT = "Scan · 정렬 · 전경 사진 {n}장 뺌 — Defect 사진이 아닙니다"
TM_NOTICE_ADDED_FMT = "{n}개 칸을 더했습니다"
TM_NOTICE_ADDED_NONE = "더할 새 칸이 없습니다 — 이미 있는 Step 입니다"
TM_NOTICE_BASKET_NONE = "담은 Defect 가 없습니다 — 기준 사진의 ☆ 나 Space 로 먼저 담아 주세요"
TM_NOTICE_FIRST_N_FMT = "Defect 사진이 {n}장이라 앞 {k}장만 아래 줄에 보입니다 — ← → 로는 전부 옮깁니다"
TM_STOPPED = "찾기를 멈췄습니다"
TM_RETRY = "다시 찾기"
TM_ABOVE_TITLE = "LOT 폴더를 골라 주세요"
TM_ABOVE_FMT = "{name} 폴더에는 LOT 가 {n}개 있습니다. 그 안의 LOT 폴더 하나를 골라 주세요."
TM_ABOVE_PICK = "폴더 다시 고르기"
TM_NOTHING = "이 폴더에서 Defect 사진이 든 웨이퍼 폴더를 찾지 못했습니다"
TM_NO_DEFECT = "이 웨이퍼에 Defect 사진이 없습니다"
TM_FAILED_FMT = "찾기에 실패했습니다: {detail}"
TM_BTN_EXCEL = ZO_BTN_EXCEL   # 같은 낱말은 대표 키 하나로(S20)
TM_BTN_EXCEL_TIP = "담은 Defect 를 Step 순서대로 한 시트에 사진으로 저장합니다"
TM_SAVE_XLSX_TITLE = "Defect 타임머신 엑셀 저장"
TM_EXCEL_NAME_FMT = "타임머신_{lot}_{ts}.xlsx"
TM_EXCEL_SHEET = "사진 대조"
TM_EXCEL_WAFERS_FMT = "{n}장"
TM_EXCEL_BASES_FMT = "{n}개"
TM_EXCEL_TITLE_FMT = "Defect 타임머신 — {lot} · 웨이퍼 {wafer} · 기준 {base}"
TM_BASE_BADGE = "★ 기준"
TM_EXCEL_CORNER = "웨이퍼 · die · 좌표"
TM_EXCEL_NO_FMT = "No {k}"
TM_EXCEL_ST_BASE = "기준"
TM_EXCEL_ST_MATCH = "매칭"
TM_EXCEL_ST_PICKED = "고른 후보"
TM_EXCEL_ST_NONE = "짝 없음"
TM_EXCEL_ST_CAND = "후보(허용오차 밖)"
TM_EXCEL_ST_UNPICKED = "후보(고르지 않음)"
TM_EXCEL_ST_UNREAD = "읽지 않음"
TM_FILL_FMT = "저장 전에 빠진 Step 읽는 중 — {name}"
TM_EXCEL_WAIT_TITLE = "아직 읽는 Step 이 있습니다"
TM_EXCEL_WAIT_FMT = "Step {n}개를 아직 읽고 있습니다. 지금 저장하면 그 칸은 '읽지 않음' 으로 적힙니다."
TM_EXCEL_WAIT_AFTER = "다 읽은 뒤 저장"
TM_EXCEL_WAIT_NOW = "지금 저장"
TM_EXCEL_WAIT_NOTICE = "Step 을 다 읽으면 저장 창을 엽니다"
TM_EXCEL_PROGRESS_FMT = "엑셀에 사진 넣는 중 — {k} / {n}"
