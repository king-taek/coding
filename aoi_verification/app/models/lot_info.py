"""결과 엑셀 제목의 **자재·Layer·S/M 추천값**(:func:`read_title_parts`) 과 카세트 슬롯
번호(:func:`read_active_slot`) 를 장비 파일에서 읽는다.

추천 제목(사용자 요청)::

    `{검증장비} {자재}_{Layer}_{S/M} 검증({기준장비} 기준).xlsx`
        →  `4F-AOI-03 TB500_RDL4_GFW 검증(AOI-24 기준).xlsx`

자재 = **제품 이름**(TB500·T254)이다(사용자 결정 2026-10-30).  S/M(스트립 마크, 예: GFW)
은 자재와 **따로** 한 칸으로 넣는다(사용자 요청 2026-10-30) — 슬롯 ``WaferInfo.ini`` 의
``InputLot=GFW-RDL4`` 에서 첫 하이픈 앞.  한때 장비 LOT ID(``TB500.INT895``)를 넣었는데
LOT ID 가 제품 이름으로 시작해 자재가 두 번 들어갔다(사용자 지적).

읽는 곳(실물 근거: 저장소 `dev/좌표 확인` 샘플 · `docs/WaferInfo.ini`)::

    Camtek  Params_WaferInfo.ini  SetupPath=c:\\job\\TB500_RDL4 - Multi\\Setup1\\...
            ProductInfo.ini       JobDesc=DEV=4DT-TB500-H-M1~LOT=TB500.INT888@6324~...
            WaferInfo.ini         InputLot=TBD-PIDS3           ← S/M = TBD
    KLA     정보파일(.001) 헤더   DeviceID "4DT-TB500-H-M1";  StepID "RDL4_AUTO_RBB";
                                  (S/M 은 없다 — 기준 쪽 Camtek 폴더에서 채운다)

⚠ ``InputLot`` 은 장비에 **손으로 넣는 값**이라 하이픈이 없으면 어디까지가 S/M 인지
  모른다 — 그때는 비워 둔다(가정: S/M 은 늘 첫 하이픈 앞).

⚠ **추천값일 뿐이다.**  Job 이름 모양이 제품마다 달라(`2D@R2-15966TA0-BW2_…`) 못 읽는
제품이 있다 — 그때는 칸을 비워 두고 저장 창에서 사용자가 채운다(사용자 결정: 제품코드 →
이름 표는 만들지 않는다).  틀린 값을 채우느니 비워 두게 규칙을 좁게 잡았다:
자재는 ``TB500``·``T254`` 처럼 **영문 1~2자 + 숫자 3자** 토큰, Layer 는 ``RDL4``·``PI4``
처럼 **아는 Layer 이름(RDL·PI·PIDS·UBM) + 숫자** 토큰(자재 토큰 **뒤**에서만, KLA 는
StepID 첫 토큰).

⚠ 슬롯 **하나만** 읽는다.  같은 로트의 슬롯은 자재·Layer 가 같다(사용자 확인).
  전부 읽으면 폴더 수만큼 왕복이 늘 뿐이다 — 슬롯 25개 자재에서 그 비용이 실제로
  문제가 됐던 전례가 있다(설정 화면 die 안내 스캔).

전 구간 fail-safe — 못 읽으면 빈 값.  저장 직전에 사용자가 고칠 수 있으므로 여기서
실패해도 흐름이 멈추지 않는다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from ..coords import kla_info
from ..coords.ini_text import cache_reads, is_file, read_ini_text

__all__ = ["TitleParts", "parse_title_parts", "read_title_parts", "read_active_slot",
           "slot_numbers_of", "wafer_name", "WaferIds", "read_wafer_ids"]

_INI_NAME = "WaferInfo.ini"
# `ActiveSlot=6` — 웨이퍼가 꽂혀 있던 **카세트 슬롯 번호**.  결과 엑셀 slot# 칸에
# slot명 아래 `(#6)` 으로 함께 찍는다(사용자 요청).
_ACTIVE_SLOT = re.compile(r"(?im)^\s*ActiveSlot\s*=\s*(\d+)\s*$")

# Camtek Job 이름 — 레시피 경로의 `\job\<이름>\`, 없으면 결과 경로의 `\ScanResults\<이름>\`.
_SETUP_PATH = re.compile(r"(?im)^\s*SetupPath\s*=.*?\\job\\([^\\\r\n]+)")
_RESULT_PATH = re.compile(r"(?im)^\s*ScanResultsPath\s*=.*?\\ScanResults\\([^\\\r\n]+)")
# ProductInfo.ini `JobDesc=DEV=4DT-TB500-H-M1~LOT=…`
_JOB_DEV = re.compile(r"(?im)^\s*JobDesc\s*=.*?DEV=([^~\r\n]+)")
# WaferInfo.ini `InputLot=GFW-RDL4` — S/M 은 첫 하이픈 앞.  ★ `UseLot` 도 같은 값을
# 갖지만(실물 확인) `InputLot` 만 본다 — 둘이 다를 때 무엇을 읽었는지 알 수 있게.
_INPUT_LOT = re.compile(r"(?im)^\s*InputLot\s*=[ \t]*(.*?)\s*$")
# 파일 이름에 쓸 수 없는 글자 — S/M 은 장비 문자열을 그대로 쓰므로 여기서 걸러 낸다.
_BAD_NAME_CHARS = re.compile(r'[\\/:*?"<>|]')
_TOKEN_SPLIT = re.compile(r"[\s_\-@~()]+")
_MATERIAL_TOKEN = re.compile(r"^[A-Z]{1,2}\d{3}$")     # TB500 · T254
# Layer 는 아는 이름만 — 모양만 보면 `ECO3`·`AUTO1` 같은 레시피 토큰도 Layer 로 잡힌다.
# 새 Layer 이름이 나오면 여기 더한다(못 읽으면 빈 칸 — 저장 창에서 채운다).
_LAYER_TOKEN = re.compile(r"^(?:RDL|PIDS|PI|UBM)\d{1,2}$")      # RDL4 · PI4 · PIDS3


@dataclass(frozen=True)
class TitleParts:
    """제목 추천값 — 못 읽은 칸은 빈 문자열."""
    material: str = ""     # 자재 — 예: TB500
    layer: str = ""        # Layer — 예: RDL4
    sm: str = ""           # S/M(스트립 마크) — 예: GFW


def _tokens(text: str) -> list[str]:
    return [t for t in _TOKEN_SPLIT.split((text or "").strip()) if t]


def parse_title_parts(job: str = "", device: str = "", step: str = "") -> TitleParts:
    """장비 문자열 셋에서 자재·Layer 를 고른다(순수 함수 — 헤드리스 테스트).

    - 자재: Job 이름 → 제품코드(DEV/DeviceID) 순으로 첫 자재 토큰.
    - Layer: KLA StepID 의 첫 토큰(``RDL4_AUTO_RBB`` → RDL4) → Job 이름에서 자재 토큰
      **뒤**의 첫 Layer 토큰(``TB500_RDL4 - Multi`` → RDL4).  자재 앞(`2D@R5-…`)은 보지
      않는다 — 레시피 접두가 Layer 처럼 생겼다.
    """
    material = ""
    job_tokens = _tokens(job)
    job_mat_at = -1
    for i, t in enumerate(job_tokens):
        if _MATERIAL_TOKEN.match(t):
            material, job_mat_at = t, i
            break
    if not material:
        material = next((t for t in _tokens(device) if _MATERIAL_TOKEN.match(t)), "")

    layer = ""
    step_tokens = _tokens(step)
    if step_tokens and _LAYER_TOKEN.match(step_tokens[0]):
        layer = step_tokens[0]
    elif job_mat_at >= 0:
        layer = next((t for t in job_tokens[job_mat_at + 1:]
                      if _LAYER_TOKEN.match(t)), "")
    return TitleParts(material=material, layer=layer)


def strip_mark(input_lot: str) -> str:
    """``InputLot`` 값 → S/M: 첫 하이픈 앞, 파일 이름에 못 쓰는 글자는 빼고 공백은 하나로.
    하이픈이 없으면 빈 값(어디까지가 S/M 인지 모른다)."""
    head, dash, _ = (input_lot or "").partition("-")
    if not dash:
        return ""
    return " ".join(_BAD_NAME_CHARS.sub("", head).split())


def _read_folder(folder: Path) -> TitleParts:
    """한 폴더의 Camtek INI 와 KLA 정보파일에서 추천값을 읽는다."""
    from ..coords.kla_info import read_device_step

    # ★ 부모는 보지 않는다 — 후보가 루트와 그 안의 슬롯뿐이라 슬롯의 부모는 루트(이미
    #   후보)이고, 루트의 부모는 관계없는 공용 폴더일 수 있다.
    text = read_ini_text(folder / "Params_WaferInfo.ini") or ""
    m = _SETUP_PATH.search(text) or _RESULT_PATH.search(text)
    job = m.group(1).strip() if m else ""
    product = read_ini_text(folder / "ProductInfo.ini") or ""
    m = _JOB_DEV.search(product)
    device = m.group(1).strip() if m else ""
    m = _INPUT_LOT.search(read_ini_text(folder / _INI_NAME) or "")
    sm = strip_mark(m.group(1)) if m else ""
    step = ""
    if not job and not device:              # Camtek 파일이 없으면 KLA 로 본다
        kdev, kstep = read_device_step(folder)
        device, step = kdev or "", kstep or ""
    tp = parse_title_parts(job, device, step)
    return TitleParts(material=tp.material, layer=tp.layer, sm=sm)


def read_layer(folder: Path) -> tuple[str, bool]:
    """웨이퍼 폴더 하나의 ``(Layer, KLA 인가)`` — 두 폴더가 맞는 짝인지 볼 때 쓴다.  여는 파일은 한둘이다."""
    text = read_ini_text(folder / "Params_WaferInfo.ini") or ""
    m = _SETUP_PATH.search(text) or _RESULT_PATH.search(text)
    if m:
        return parse_title_parts(job=m.group(1).strip()).layer, False
    device, step = kla_info.read_device_step(folder)
    return parse_title_parts(step=step or "").layer, bool(device)


def read_title_parts(root: Path) -> TitleParts:
    """``root`` 자신과 **첫 슬롯** 폴더에서 자재·Layer·S/M 추천값을 읽는다.

    칸을 따로 채운다 — 앞 폴더에서 못 읽은 칸만 다음 폴더로 메운다.
    """
    from .slot import list_slot_dirs

    got = TitleParts()
    try:
        root = Path(root)
        if not root.is_dir():
            return got
        candidates = [root]
        # 숨김 폴더는 표본에서 뺀다(설정 화면 die 안내와 같은 관습 — 결과 폴더 옆의
        # 점 폴더가 이름순 첫 자리를 차지하면 표본이 통째로 엉뚱해진다).  Windows 시스템
        # 폴더(`$RECYCLE.BIN`)도 `$` 가 글자·숫자보다 앞에 정렬돼 같은 일을 한다.
        candidates += [d for n, d in sorted(list_slot_dirs(root).items())
                       if not n.startswith((".", "$"))][:1]
        for folder in candidates:
            p = _read_folder(folder)
            got = TitleParts(material=got.material or p.material,
                             layer=got.layer or p.layer, sm=got.sm or p.sm)
            if got.material and got.layer and got.sm:
                break
    except Exception:
        pass
    return got


@cache_reads(256)
def read_active_slot(folder: Path) -> Optional[str]:
    """``folder`` 의 ``WaferInfo.ini`` 에서 ``ActiveSlot``(카세트 슬롯 번호) 를 읽는다.

    실물 근거(`docs/WaferInfo.ini`)::

        [AutoCycleInfo]
        ActiveSlot=5

    ⚠ :func:`read_title_parts` 처럼 **부모 폴더는 보지 않는다**.  자재·Layer 는 로트
    공통이라 아무 슬롯에서 읽어도 같지만 ``ActiveSlot`` 은 **웨이퍼 한 장의 값**이다 —
    슬롯 폴더 옆에 놓인 INI 를 읽으면 다른 웨이퍼의 번호를 그 슬롯에 붙인다.  못 찾으면
    번호 없이 slot명만 찍히므로, 잘못된 번호를 찍는 것보다 없는 편이 낫다.

    못 읽으면 ``None`` — 전 구간 fail-safe(엑셀 표기용 부가 정보라 흐름을 멈추지 않는다).
    """
    try:
        ini = Path(folder) / _INI_NAME
        if not is_file(ini):
            return None
        m = _ACTIVE_SLOT.search(read_ini_text(ini) or "")
        return m.group(1) if m else None
    except Exception:
        return None


# ``WaferInfo.ini`` 의 LOT · 웨이퍼 ID (관측: dev/좌표 확인 GX57527979 — ``GlobalLotId=FLU-1122N`` ·
# ``UseWaferID=GX57527979``).  LOT 은 ``GlobalLotId``, 비었으면 ``UseLot``.
_LOT_KEYS = ("GlobalLotId", "UseLot")
_WAFER_KEY = "UseWaferID"


def _ini_value(text: str, key: str) -> str:
    m = re.search(rf"(?im)^\s*{key}\s*=[ \t]*(.*?)\s*$", text)
    return m.group(1) if m else ""


@dataclass(frozen=True)
class WaferIds:
    """사진 폴더의 ``(LOT, 웨이퍼 ID, 카세트 슬롯)`` — 못 읽은 칸은 빈 문자열."""
    lot: str = ""
    wafer_id: str = ""
    slot: str = ""


def read_wafer_ids(folder: Path) -> WaferIds:
    """Defect 정보 조회의 LOT · Wafer ID · Slot# — **장비 파일에서만** 읽는다.

    Camtek ``WaferInfo.ini`` 를 먼저 보고, 빈 칸은 KLA 정보파일 헤더(``LotID`` · ``WaferID`` · ``Slot``)로
    채운다.  폴더 이름으로 짐작하지 않는다 — 사진만 복사한 폴더(Conder)는 빈 칸이다(현택님 결정
    2026-11-24: 못 읽으면 줄은 두고 '—').  :func:`read_active_slot` 처럼 부모 폴더는 보지 않는다.
    예외는 Zone 화면 하나뿐이다(``threshold.browse.read_lot_ids`` — 묶어 훑는 목록, 2026-12-05 R7).
    전 구간 fail-safe."""
    from ..coords import kla_info          # 무거운 import 순환을 피해 여기서

    folder = Path(folder)
    lot = wafer_id = ""
    try:
        text = read_ini_text(folder / _INI_NAME) or ""
        lot = next((v for v in (_ini_value(text, k) for k in _LOT_KEYS) if v), "")
        wafer_id = _ini_value(text, _WAFER_KEY)
    except Exception:
        pass
    slot = read_active_slot(folder) or ""
    if not (lot and wafer_id and slot):
        try:
            k_wid, k_slot = kla_info.read_header_ids(folder)
            wafer_id = wafer_id or (k_wid or "")
            slot = slot or (k_slot or "")
            lot = lot or (kla_info.read_lot_id(folder) or "")
        except Exception:
            pass
    return WaferIds(lot, wafer_id, slot)


@cache_reads(4096)
def wafer_name(folder: Path) -> tuple[str, str]:
    """화면에 폴더 이름 대신 적을 ``(WaferID, 카세트 슬롯 번호)`` (현택님 2026-12-31).

    Camtek ``WaferInfo.ini``, 그 파일이 없으면 KLA 정보파일 헤더.  WaferID 를 못 읽으면 폴더 이름, 번호를 못
    읽으면 빈 글자다.  **표시 전용** — 짝짓기나 'Defect 정보' 의 WaferID 칸에는 쓰지 않는다(거기는 못 읽으면 '—').
    NAS 를 읽으므로 일꾼에서 먼저 부른다."""
    folder = Path(folder)
    wid, no = "", read_active_slot(folder) or ""
    try:
        text = read_ini_text(folder / _INI_NAME) if is_file(folder / _INI_NAME) else ""
        if text:
            wid = _ini_value(text, _WAFER_KEY)
        else:
            k_wid, k_no = kla_info.read_header_ids(folder)
            wid, no = k_wid or "", k_no or ""
    except Exception:
        pass
    return wid or folder.name, no


def slot_numbers_of(scan, kla_folders=None) -> dict[str, str]:
    """``{slot명 → 카세트 슬롯 번호}`` — 기준 · 검증 폴더의 번호가 다르면 ``6 / 3`` 처럼 함께 적는다.
    번호를 못 읽은 슬롯은 넣지 않는다.  ``kla_folders`` = KLA 로 해석된 슬롯."""
    out: dict[str, str] = {}
    if scan is None:
        return out
    # KLA 로 해석된 슬롯만 정보파일을 본다 — 다른 폴더까지 보면 사진 수천 장 폴더를
    # 슬롯마다 한 번 더 훑는다(정보파일 후보를 찾는 열거).
    kla_slots = set(kla_folders or {})
    for name, slot in scan.slots.items():
        nums: list[str] = []
        for d in (slot.ref_dir, slot.val_dir):
            n = read_active_slot(Path(d)) if d else None
            if n is None and d and name in kla_slots:
                n = kla_info.read_slot_no(Path(d))
            if n and n not in nums:
                nums.append(n)
        if nums:
            out[name] = " / ".join(nums)
    return out
