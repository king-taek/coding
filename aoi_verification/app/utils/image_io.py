"""이미지 입출력/리사이즈 헬퍼.

Pillow 기반으로 안전한 리사이즈를 수행하고, 캐시가 있으면 재사용한다.
모든 함수는 동기지만 _작업 스레드_ 에서 호출하는 것을 전제로 한다.
"""

from __future__ import annotations

import io
import logging
import os
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Optional

import numpy as np
from PIL import Image, ImageOps

from .. import config
from . import cache, nas_wait, paths

_LOG = logging.getLogger("aoi.image_io")


# ---------------------------------------------------------------------------
# Pillow open helper — robust against truncated images
# ---------------------------------------------------------------------------
Image.MAX_IMAGE_PIXELS = None  # 매우 큰 AOI 이미지를 허용


_held = threading.local()


@contextmanager
def read_once(src: Path):
    """이 안에서 같은 원본을 여러 크기로 만들어도 파일은 한 번만 읽는다(NAS 왕복을 아낀다).

    스레드마다 따로다 — 썸네일 일꾼끼리 섞이지 않는다."""
    _held.src, _held.data = str(src), None
    try:
        yield
    finally:
        _held.src = _held.data = None


def _open(src: Path, *, draft_long_edge: Optional[int] = None) -> Image.Image:
    """이미지 로드 + EXIF 회전 보정.

    ``draft_long_edge`` 가 주어지면 JPEG 일 때 libjpeg 의 빠른 다운스케일
    디코드를 사용한다 (전체 해상도로 디코드 후 리사이즈하는 것보다
    3~5× 빠름). 다른 포맷에는 영향이 없다.
    """
    return nas_wait.retry(lambda: _open_now(src, draft_long_edge), src)


def _open_now(src: Path, draft_long_edge: Optional[int]) -> Image.Image:
    path = str(src)
    if getattr(_held, "src", None) == path:
        if _held.data is None:
            _held.data = Path(path).read_bytes()
        img = Image.open(io.BytesIO(_held.data))
    else:
        img = Image.open(path)
    if draft_long_edge is not None:
        try:
            # libjpeg 가 1/2, 1/4, 1/8 스케일로 다운스케일 디코드.
            img.draft("RGB", (draft_long_edge, draft_long_edge))
        except Exception:
            pass
    img.load()
    try:
        # exif_transpose 는 돌릴 게 없어도 image.copy() 를 돌려준다 —
        # 사진 1장마다 원본 전체를 한 벌 더 복사하는 셈이다.  회전 태그가
        # 실제로 있을 때만 부른다(Pillow 의 판정 조건과 동일: 2~8).
        if img.getexif().get(0x0112, 1) in (2, 3, 4, 5, 6, 7, 8):   # Orientation
            img = ImageOps.exif_transpose(img)
    except Exception:
        pass
    return img


def _fit_long_edge(img: Image.Image, long_edge: int) -> Image.Image:
    w, h = img.size
    if max(w, h) <= long_edge:
        return img.copy()
    if w >= h:
        new_w = long_edge
        new_h = int(round(h * long_edge / w))
    else:
        new_h = long_edge
        new_w = int(round(w * long_edge / h))
    return img.resize((new_w, new_h), Image.LANCZOS)


def _to_rgb(img: Image.Image) -> Image.Image:
    if img.mode in ("RGB",):
        return img
    if img.mode in ("RGBA", "LA"):
        bg = Image.new("RGB", img.size, (0, 0, 0))
        bg.paste(img, mask=img.split()[-1])
        return bg
    return img.convert("RGB")


# ---------------------------------------------------------------------------
# Public — cached thumbnail / mid generation
# ---------------------------------------------------------------------------
def get_thumb_path(src: Path, *,
                   tier: Optional["config.SizingTier"] = None,
                   via_mid: bool = False) -> Path:
    """썸네일 캐시 파일 경로를 보장 (없으면 생성).

    ``tier`` 가 주어지면 해당 화질 티어로 생성/캐시.  주어지지 않았고 세션
    티어 (``set_active_tier`` 로 등록) 가 있으면 그것을 사용 — 그래야 백그라
    운드 풀이 pre-warm 한 캐시와 UI 가 같은 파일을 가리킨다.  둘 다 없으면
    기본 200px/Q80 으로 생성.

    ``via_mid`` 면 없을 때 원본 대신 중간 이미지에서 줄여 만든다(중간 이미지도 없으면 먼저 만든다) —
    둘 다 쓸 화면이 원본을 두 번 읽지 않게.
    """
    if tier is None:
        tier = _active_tier
    pixels = (lambda: get_mid_path(src, tier=tier)) if via_mid else None
    if tier is None:
        return _ensure_resized(src, size_option="thumb",
                               long_edge=config.Sizing.THUMB_PX,
                               jpeg_q=config.Sizing.THUMB_JPEG_Q,
                               extra="", pixels=pixels)
    return _ensure_resized(src, size_option="thumb",
                           long_edge=int(tier.thumb_px),
                           jpeg_q=int(tier.thumb_q),
                           extra=f"t{tier.thumb_px}q{tier.thumb_q}", pixels=pixels)


def thumb_px() -> int:
    """지금 세션의 썸네일 긴 변."""
    return int(_active_tier.thumb_px) if _active_tier else config.Sizing.THUMB_PX


def peek_thumb(src: Path) -> Optional[Path]:
    """이미 만들어 둔 썸네일이 있으면 그 경로 — 만들지 않으므로 화면 스레드에서 불러도 된다."""
    t = _active_tier
    out = cache.cache_path(Path(src), "thumb", extra=f"t{t.thumb_px}q{t.thumb_q}" if t else "")
    try:
        return out if out.stat().st_size > 0 and _jpeg_complete(out) else None
    except OSError:
        return None


def get_map_thumb_path(src: Path) -> Path:
    """Wafer map 툴팁용 **저화질** 썸네일(:data:`config.Sizing.MAP_THUMB_PX`).

    화질 티어와 무관하게 항상 같은 작은 파일이다 — 맵 위에서 사진은 '무엇인지 알아볼'
    용도라 화질보다 즉시성이 먼저다.  상세는 더블클릭(사진 정보 시트)이 맡는다."""
    return _ensure_resized(src, size_option="thumb",
                           long_edge=config.Sizing.MAP_THUMB_PX,
                           jpeg_q=config.Sizing.MAP_THUMB_JPEG_Q,
                           extra=f"map{config.Sizing.MAP_THUMB_PX}")


def get_mid_path(src: Path, *,
                 tier: Optional["config.SizingTier"] = None) -> Path:
    """중간 이미지 캐시 파일 경로를 보장 (없으면 생성).

    ``tier`` 미지정 시 세션 티어 (``set_active_tier``) → 기본 800px/Q85 순으로
    fallback.  UI 와 백그라운드 풀이 같은 캐시 파일을 보도록 일치시킨다.
    """
    if tier is None:
        tier = _active_tier
    if tier is None:
        return _ensure_resized(src, size_option="mid",
                               long_edge=config.Sizing.MID_PX,
                               jpeg_q=config.Sizing.MID_JPEG_Q,
                               extra="")
    return _ensure_resized(src, size_option="mid",
                           long_edge=int(tier.mid_px),
                           jpeg_q=int(tier.mid_q),
                           extra=f"t{tier.mid_px}q{tier.mid_q}")


# ---------------------------------------------------------------------------
# 세션 단위 티어 — 스캔 직후 MainWindow 가 등록하면 그 이후의 무인자
# get_thumb_path / get_mid_path 가 같은 캐시 키를 사용 (백그라운드 pre-warm
# 과 UI 가 같은 파일을 보도록).  세션 종료 시 None 으로 클리어 권장.
# ---------------------------------------------------------------------------
_active_tier: Optional["config.SizingTier"] = None


def set_active_tier(tier: Optional["config.SizingTier"]) -> None:
    """세션 시작 시 활성 티어 등록 → 캐시 키 정합 보장."""
    global _active_tier
    _active_tier = tier


def _ensure_resized(src: Path, *, size_option: str,
                    long_edge: int, jpeg_q: int,
                    extra: str = "", pixels=None) -> Path:
    """``pixels`` — 캐시가 없을 때 원본 대신 읽을 파일을 돌려주는 함수(그때만 부른다)."""
    out = cache.cache_path(src, size_option, extra=extra)  # type: ignore[arg-type]
    try:                                  # exists()+stat() 2회 → stat() 1회로
        if out.stat().st_size > 0 and _jpeg_complete(out):
            return out
    except OSError:
        pass
    try:
        # JPEG 빠른 디코드를 위해 draft 힌트를 함께 전달.
        img = _open(pixels() if pixels else src, draft_long_edge=long_edge)
    except Exception as exc:  # pragma: no cover — handled by caller
        raise RuntimeError(f"이미지 로드 실패: {src} ({exc})") from exc
    img = _to_rgb(_fit_long_edge(img, long_edge))
    out.parent.mkdir(parents=True, exist_ok=True)
    # ★ 캐시 파일에 곧장 쓰지 않는다 — 쓰는 도중 끊기면(앱 종료·디스크 가득) 크기만 있는 잘린
    #   JPEG 가 '적중' 으로 믿겨 영원히 깨진 썸네일을 낸다.  같은 폴더 임시 파일에 완성한 뒤
    #   `os.replace`(원자적)로 바꾼다.  `.jpg` 로 끝나 prune_old_cache 가 치운다.
    paths.save_via_temp(out, lambda tmp: img.save(str(tmp), format="JPEG", quality=jpeg_q, optimize=True))
    return out


def _jpeg_complete(path: Path) -> bool:
    """캐시 JPEG 가 끝 표식(EOI ``FF D9``)까지 있는가 — 잘린 파일을 '적중' 으로 믿지 않는다.

    열어서 디코드하는 것보다 훨씬 싸다(끝 2바이트만 읽음).  읽다가 실패해도 '없는 것'으로
    보고 다시 만든다."""
    try:
        with open(path, "rb") as f:
            f.seek(-2, os.SEEK_END)
            ok = f.read(2) == b"\xff\xd9"
    except OSError:
        return False
    if not ok:
        _LOG.info("잘린 캐시 파일을 다시 만든다: %s", path)
    return ok


# ---------------------------------------------------------------------------
# Cropping for similarity ROI (centered) + numpy gray conversion
# ---------------------------------------------------------------------------
def center_roi_gray(src: Path,
                    roi_ratio: Optional[float] = None,
                    long_edge: Optional[int] = None,
                    cfg=None,
                    side=None) -> np.ndarray:
    """중심 ROI 를 잘라낸 후 그레이스케일 NumPy 배열로 돌려준다.

    유사도 파이프라인(pHash·SSIM·ORB) 모두가 공유하는 1차 전처리.

    ``cfg`` (SimilarityConfig) 가 주어지고 전처리 토글이 켜져 있으면 KLA/중앙
    변환을 **계산 전용**으로 적용 — 화면 표시 이미지는 영향 없음.  ``side``
    ('ref'/'val') 에 따라 중앙 30% crop 을 선택 적용한다.  cfg=None 또는 모든
    토글 OFF 면 현행과 동일 동작 (기본 모드 불변).
    """
    if roi_ratio is None:
        roi_ratio = config.Sizing.ROI_RATIO
    if long_edge is None:
        long_edge = config.Sizing.SIMILARITY_PX
    # 중앙 영역만 사용 옵션 (#7/#2) — side(ref/val) 에 적용.  비율은 cfg.center_ratio
    # (0=기본 0.3).  defect 이 정중앙인 AOI 이미지에서 'defect 신호'만 보는 변형용.
    if cfg is not None and getattr(cfg, "_center_crop_for", None) is not None:
        if cfg._center_crop_for(side):
            roi_ratio = (cfg._center_crop_ratio()
                         if getattr(cfg, "_center_crop_ratio", None) is not None
                         else 0.3)

    img = _open(src)
    img = _to_rgb(img)
    w, h = img.size
    rw = int(round(w * roi_ratio))
    rh = int(round(h * roi_ratio))
    x0 = (w - rw) // 2
    y0 = (h - rh) // 2
    img = img.crop((x0, y0, x0 + rw, y0 + rh))
    img = _fit_long_edge(img, long_edge)
    gray = np.asarray(img.convert("L"), dtype=np.uint8)
    return gray


def preprocessed_roi_gray(src: Path,
                          roi_ratio: Optional[float] = None,
                          long_edge: Optional[int] = None,
                          cfg=None,
                          side=None) -> np.ndarray:
    """CLAHE + Gaussian blur 까지 적용된 중심 ROI gray (CNN/유사도 공유).

    pHash·SSIM·ORB·CNN 모두가 같은 도메인 전처리 위에 동작하도록 일원화하기
    위해 만들어진 헬퍼. CV2 가 있으면 CLAHE 를 적용하고, 없으면 단순 ROI gray.
    """
    gray = center_roi_gray(src, roi_ratio=roi_ratio, long_edge=long_edge,
                           cfg=cfg, side=side)
    try:
        import cv2
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        gray = clahe.apply(gray)
        gray = cv2.GaussianBlur(gray, (3, 3), 0)
    except Exception:
        pass
    return gray


# ---------------------------------------------------------------------------
# Qt 픽스맵 공용 로더 — 위젯에서 매번 직접 작성하던 try/scale/fallback 패턴을 통합.
# Qt 가용 환경에서만 의미 있음. QPixmap 은 import 시점에서만 만들 수 있어 함수
# 내부에서 lazy import.
# ---------------------------------------------------------------------------
def pil_to_qimage(im):
    """PIL 이미지 → 독립 ``QImage``(버퍼를 복사한다) — 앱 전체가 이것 하나를 쓴다.  워커 스레드에서 불러도 된다.

    흑백(L)은 Grayscale8 로 둔다(RGB 로 늘리면 메모리 3배).  알파는 버린다 — 검사 사진은 JPEG 다."""
    from PyQt6.QtGui import QImage
    if im.mode != "L":
        im = im.convert("RGB")
    fmt = (QImage.Format.Format_Grayscale8 if im.mode == "L"
           else QImage.Format.Format_RGB888)
    data = im.tobytes()
    return QImage(data, im.width, im.height, len(im.mode) * im.width, fmt).copy()


def read_qimage_fit(path, size: int):
    """사진 파일 → ``size`` × ``size`` 안에 비율을 지켜 줄인 ``QImage``(못 읽으면 None).  워커 스레드에서 불러도 된다.

    Overkill 튜닝 · 어느 Zone 의 목록 썸네일 일꾼이 같이 쓴다(C6, 2026-12-05) — 어느 캐시(중간 · 썸네일 · 저화질)를
    읽을지는 화면이 정한다."""
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QImage
    img = QImage(str(path))
    if img.isNull():
        return None
    return img.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)


def load_thumb_qpixmap(path: "Path", size: int, *,
                       kind: str = "thumb"):
    """캐시된 썸네일/중간 이미지를 ``size`` x ``size`` 박스에 맞춰 스케일된
    ``QPixmap`` 으로 돌려준다. 캐시 미스/파일 오류 시 어두운 회색 fallback.

    ``kind`` 는 ``"thumb"`` 또는 ``"mid"``.  각각 ``get_thumb_path`` /
    ``get_mid_path`` 를 사용.

    GUI 스레드에서만 호출해야 한다 (QPixmap 은 main-thread only).

    ★ 결과는 :func:`cached_tile_pixmap` 과 **같은 LRU** 에 담는다(키 앞에 종류
    토큰을 붙여 서로 섞이지 않는다).  매치 검토는 행마다 이 함수를 부르고 크기
    슬라이더를 움직일 때마다 다시 부르는데, 캐시가 없던 시절엔 그때마다 디스크
    재읽기 + SmoothTransformation 이 GUI 스레드에서 반복돼 스크롤이 끊겼다.
    세션 전환의 ``clear_tile_cache`` 가 이것도 함께 비운다(staleness 방지).
    """
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QColor, QPixmap

    key = ("thumbq", str(path), int(size), str(kind))
    cache_obj = _get_tile_cache()
    cached = cache_obj.get(key)
    if cached is not None:
        return cached

    fallback = QPixmap(size, size)
    fallback.fill(QColor(20, 28, 40))
    try:
        cache_path_fn = get_mid_path if kind == "mid" else get_thumb_path
        tp = cache_path_fn(Path(path))
        pix = QPixmap(str(tp))
        if pix.isNull():
            return fallback          # 실패는 캐시하지 않는다 — 다음에 다시 시도
        scaled = pix.scaled(
            size, size,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
    except Exception:
        return fallback
    cache_obj.put(key, scaled)
    return scaled


# ---------------------------------------------------------------------------
# 타일 픽스맵 LRU 캐시 (#렉) — 후보 선별에서 결정마다 타일을 재생성해도 디스크
# 재로딩/스케일을 반복하지 않도록 스케일 완료된 QPixmap 을 RAM 에 둔다.
# GUI 스레드 전용(QPixmap main-thread only).
# ---------------------------------------------------------------------------
_tile_pixmap_cache = None        # lazy 생성 (LRUPixmapCache)


def _get_tile_cache():
    global _tile_pixmap_cache
    if _tile_pixmap_cache is None:
        from .lru_pixmap_cache import LRUPixmapCache
        _tile_pixmap_cache = LRUPixmapCache(config.PIXMAP_CACHE_MAX_BYTES)
    return _tile_pixmap_cache


def clear_tile_cache() -> None:
    """타일 픽스맵 캐시를 비운다 (세션 전환 시 호출 — staleness 방지)."""
    if _tile_pixmap_cache is not None:
        _tile_pixmap_cache.clear()


def cached_tile_pixmap(src: "Path", size: int, *,
                       prefer_mid: bool = False, dim: bool = False):
    """``size`` 박스에 맞춰 스케일(+옵션 dim) 완료된 QPixmap 을 캐시에서 반환.

    같은 (경로·크기·prefer_mid·dim) 조합은 한 번만 디스크에서 로드·스케일하고
    이후엔 RAM 히트.
    GUI 스레드에서만 호출 (QPixmap main-thread only).
    """
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QColor, QPainter, QPixmap

    key = (str(src), int(size), bool(prefer_mid), bool(dim))
    cache_obj = _get_tile_cache()
    cached = cache_obj.get(key)
    if cached is not None:
        return cached

    failed = False          # 실패한 회색 칸은 캐시하지 않는다 — 다음에 다시 시도(load_thumb_qpixmap 과 같다)
    try:
        tp = get_mid_path(Path(src)) if prefer_mid else get_thumb_path(Path(src))
        pix = QPixmap(str(tp))
        if pix.isNull():
            failed = True
            pix = QPixmap(size, size)
            pix.fill(QColor(20, 28, 40))
        pix = pix.scaled(
            size, size,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
    except Exception:
        failed = True
        pix = QPixmap(size, size)
        pix.fill(QColor(20, 28, 40))

    if dim:
        faded = QPixmap(pix.size())
        faded.fill(Qt.GlobalColor.transparent)
        p = QPainter(faded)
        p.setOpacity(0.35)
        p.drawPixmap(0, 0, pix)
        p.end()
        pix = faded

    if not failed:
        cache_obj.put(key, pix)
    return pix
