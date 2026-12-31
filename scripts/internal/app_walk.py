"""앱 걷기 — 앱 안에서 돈다(``app_check.py`` 가 앱마다 따로 띄운다).

사람이 하듯 창을 진짜로 누른다: 메뉴 · 단추 · 칸 · 지도의 점 · 단축키 · 끌어 넣기.  누를 때마다 창에 칠해진 그림, 보이는 칸,
도움말, 오류, 저장한 파일, 화면이 굳은 시간을 한 줄씩 적는다.  무엇이 맞는지는 모른다 — 기본 브랜치의 앱이 한 것과
견주는 일은 ``app_check.py`` 가 한다.

시간에 달린 것은 멈춰 둔다: 0.8초 넘는 타이머는 혼자 돌지 않고, 화면을 다 적은 뒤 한꺼번에 돌린다(알림이 사라지는 일 등).
움직임(접힘 · 화면 바뀜)도 우리가 16ms 씩 넘기며 칠해지는 그림을 하나하나 적는다 — 빠르거나 느린 컴퓨터에서도 같은 그림이 나온다.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import socket
import sys
import threading
import time
import traceback
from pathlib import Path

FRAME_MS = 16
LONG_MS = 800              # 이보다 긴 타이머는 화면을 적은 뒤에 돌린다
SETTLED = 3                # 그림이 이만큼 이어서 같으면 다 그려진 것
MOST = 140                 # 한 화면에서 누르는 것의 한도
TILE = 20                  # 움직이는 그림을 견주는 조각 크기
SAME = 2                   # 똑같이 생긴 칸(사진 타일 등)은 앞에서 이만큼과 맨 뒤 하나만


# ── 앱을 띄우기 전에 바꿔 두는 것 ────────────────────────────────────
class Clock:
    """긴 타이머를 붙들어 두었다가 ``pass_time`` 에 돌린다.  ``move()`` 뒤로는 짧은 것과 움직임도 ``tick`` 으로만 흐른다."""

    def __init__(self) -> None:
        self.now, self.moving = 0, False
        self.due: dict[int, tuple] = {}            # 짧은 한 번짜리 타이머 → (울릴 때, 타이머)
        self.anims: dict[int, object] = {}
        from PyQt6.QtCore import QTimer
        self.held: dict[int, object] = {}
        self.soon: dict[int, object] = {}          # 곧 울릴 한 번짜리
        self._start, self._stop, active = QTimer.start, QTimer.stop, QTimer.isActive
        self._active = active
        held, soon, start, stop = self.held, self.soon, self._start, self._stop

        def start_(t, ms=None):
            ms = t.interval() if ms is None else ms
            held.pop(id(t), None)
            self.due.pop(id(t), None)
            if self.moving and 0 < ms < LONG_MS and t.isSingleShot():
                stop(t)
                t.setInterval(ms)
                self.due[id(t)] = (self.now + ms, t)
                return None
            if ms < LONG_MS:
                soon[id(t)] = t
                return start(t, ms)
            stop(t)
            t.setInterval(ms)
            held[id(t)] = t

        def stop_(t):
            held.pop(id(t), None)
            self.due.pop(id(t), None)
            stop(t)

        def single(ms, *how):
            t = QTimer(how[-1].__self__ if isinstance(getattr(how[-1], "__self__", None), _qobject()) else None)
            t.setSingleShot(True)
            t.timeout.connect(how[-1])
            keep.add(t)
            t.timeout.connect(lambda: keep.discard(t))
            start_(t, ms)
        keep: set = set()
        QTimer.start, QTimer.stop = start_, stop_
        QTimer.isActive = lambda t: id(t) in held or id(t) in self.due or active(t)
        QTimer.singleShot = staticmethod(single)

    def ringing(self) -> bool:
        """곧 할 일이 남아 있는가."""
        from PyQt6 import sip
        for k, t in list(self.soon.items()):
            if sip.isdeleted(t) or not t.isSingleShot() or not self._active(t):
                del self.soon[k]
        return bool(self.soon)

    def pass_time(self) -> bool:
        from PyQt6 import sip
        once = [t for t in self.held.values() if not sip.isdeleted(t) and t.isSingleShot()]
        for t in once:
            self.held.pop(id(t), None)
            self._start(t, 0)
        return bool(once)


    def move(self) -> None:
        """앱의 움직임을 켜고, 그 시간을 우리가 넘긴다."""
        from PyQt6.QtCore import (QAbstractAnimation, QParallelAnimationGroup, QPropertyAnimation,
                                  QSequentialAnimationGroup, QVariantAnimation)
        from aoi_verification.app.ui import motion
        self.moving, motion.enabled = True, lambda: True
        run, state = QAbstractAnimation.start, QAbstractAnimation.state
        keep = QAbstractAnimation.DeletionPolicy.KeepWhenStopped

        def start(a, policy=keep):
            run(a, policy)
            if state(a) == QAbstractAnimation.State.Running:
                a.pause()                              # 멈춰 세우고 tick 이 자리를 옮긴다
                self.anims[id(a)] = a

        def seen_state(a):
            now = state(a)
            return QAbstractAnimation.State.Running if now == QAbstractAnimation.State.Paused and id(a) in self.anims else now
        for kind in (QVariantAnimation, QPropertyAnimation, QParallelAnimationGroup, QSequentialAnimationGroup):
            kind.start, kind.state = start, seen_state
        self._state = state

    def waiting(self) -> bool:
        """아직 흘려보낼 움직임이나 짧은 타이머가 있는가(끝없이 도는 것은 세지 않는다)."""
        from PyQt6 import sip
        from PyQt6.QtCore import QAbstractAnimation
        for k, a in list(self.anims.items()):
            if sip.isdeleted(a) or self._state(a) != QAbstractAnimation.State.Paused:
                del self.anims[k]
        self.due = {k: v for k, v in self.due.items() if not sip.isdeleted(v[1])}
        return bool(self.due) or any(a.totalDuration() >= 0 for a in self.anims.values())

    def tick(self) -> None:
        from PyQt6 import sip
        self.now += FRAME_MS
        for k, (when, t) in sorted(self.due.items(), key=lambda kv: kv[1][0]):
            if when <= self.now and self.due.pop(k, None) and not sip.isdeleted(t):
                self._start(t, 0)
        for a in list(self.anims.values()):
            if not sip.isdeleted(a):
                a.setCurrentTime(a.currentLoop() * a.duration() + a.currentTime() + FRAME_MS)


def korean_windows() -> None:
    """글자표를 안 적고 여는 글 파일을 받는 분 PC(한국어 Windows)처럼 cp949 로 읽고 쓰게 한다."""
    import builtins
    import io
    real = io.open

    def open_(file, mode="r", buffering=-1, encoding=None, *a, **k):
        if "b" not in mode and encoding in (None, "locale"):
            encoding = "cp949"
        return real(file, mode, buffering, encoding, *a, **k)
    io.open = builtins.open = open_
    # ``Path.read_text`` 는 UTF-8 모드에서 "utf-8" 을 먼저 채워 넘긴다 — 여기서도 Windows 처럼
    io.text_encoding = lambda encoding, stacklevel=2: "cp949" if encoding is None else encoding
    move = os.rename

    def rename(src, dst, *a, **k):               # Windows 는 같은 이름이 있으면 이름을 못 바꾼다
        if os.path.exists(dst) and not os.path.isdir(src):
            raise FileExistsError(183, "파일이 이미 있습니다", str(dst))
        return move(src, dst, *a, **k)
    os.rename = rename
    for name in ("resource", "fcntl", "termios", "pwd", "grp", "readline"):    # Windows 에 없는 모듈
        sys.modules[name] = None


def stop_the_clock() -> None:
    """오늘 날짜와 시각이 늘 같게 — 저장 이름 · '방금 저장함' 같은 글자가 돌릴 때마다 달라지지 않게."""
    import datetime as d
    real, at = d.datetime, (2026, 1, 2, 3, 4, 5)
    kind = type("kind", (type,), {"__instancecheck__": lambda cls, x: isinstance(x, real)})
    d.datetime = kind("datetime", (real,), {"now": classmethod(lambda cls, tz=None: real(*at, tzinfo=tz)),
                                            "today": classmethod(lambda cls: real(*at))})
    now, local, strftime = time.struct_time((*at, 4, 2, 0)), time.localtime, time.strftime
    time.localtime = lambda s=None: now if s is None else local(s)
    time.strftime = lambda f, t=None: strftime(f, now if t is None else t)


def _qobject():
    from PyQt6.QtCore import QObject
    return QObject


class Samples(dict):
    """부르는 이름 → 작업 자리 안의 경로.  부르는 순간 그것이 든 맨 위 폴더를 ``store`` 에서 베껴 놓는다.

    자료를 통째로 베끼면 한 장면에서만 쓰는 '모양' 1만 2천 장까지 걸음마다 훑는다.  장면마다 쓰는 자료를 손으로 적으면 빠져도 모르므로
    적지 않는다: 이름으로 부르면 그때 놓이고, 앱이 자료 폴더 맨 위를 훑거나 아직 없는 자료를 열면(``peek``) 읽기 직전에 마저 놓고
    한 일에 적는다 — 앱에게는 늘 전부 있는 것과 같다."""

    def __init__(self, paths: dict[str, str], store: Path, saw: dict) -> None:
        super().__init__(paths)
        self.store, self.saw, self.root = store, saw, Path(paths["자료"])
        self.tops, self.lock = {p.name for p in store.iterdir()}, threading.Lock()      # 아직 안 놓은 것
        self.ours = 0                                  # 우리가 훑는 동안의 스레드 번호 — 앱이 읽는 것과 가른다

    def __getitem__(self, name: str) -> str:
        path = super().__getitem__(name)
        if Path(path) != self.root:
            self.lay(path)
        return path

    def lay(self, path) -> int:
        """``path`` 가 든 맨 위 폴더를(자료 폴더 자체면 전부) 놓는다.  → 새로 놓은 수."""
        if not self.tops or not str(path).startswith(str(self.root)):
            return 0
        named = re.split(r"[\\/]", str(path)[len(str(self.root)) + 1:])[0]
        with self.lock:
            now = self.tops & {named} if named else set(self.tops)
            for top in now:
                src, half = self.store / top, self.root.parent / "놓는 중"
                (shutil.copytree if src.is_dir() else shutil.copy2)(src, half)
                there = str(self.root / top)
                files = [(there + p[len(str(half)):], s) for p, s in stamps(str(half))] if src.is_dir() else [(there, stamp(half.stat()))]
                self.saw["files"].update(files)        # 우리가 놓은 것은 앱이 만든 파일이 아니다
                half.rename(there)
            self.tops -= now
        return len(now)

    def peek(self, path) -> None:
        """앱이 자료 안의 ``path`` 를 읽으려 한다(감사 훅이 읽기 직전에 부른다)."""
        if self.tops and threading.get_ident() != self.ours and (n := self.lay(path)):
            self.saw["did"].append(f"이 장면에 넣지 않은 자료 {n}개까지 읽음")


# ── 걷기 ────────────────────────────────────────────────────────────
class Walk:
    def __init__(self, app, win, clock, out: Path, samples: dict[str, str], saw: dict) -> None:
        self.app, self.win, self.clock, self.out, self.samples, self.saw = app, win, clock, out, samples, saw
        self.lines = open(out / "steps.jsonl", "w", encoding="utf-8")
        self.at: list[str] = []            # 지금까지 온 길
        self.names: dict[str, int] = {}
        self.shots: set[str] = set()
        self.known = set(self.dialogs())   # 처음부터 있던 창
        self.done: set = set()
        self.blocked = 0.0
        self.frames: list = []             # 움직이는 동안 칠해진 그림들(조각마다 숫자 하나)
        self.steps = 0
        self.film_at: set[int] = set()     # 이 걸음들은 움직이는 그림도 파일로 남긴다
        self.pick = "웨이퍼"                # 폴더 고르기 창에 돌려줄 것
        self.guard()

    # -- 보기 --
    def dialogs(self) -> list:
        from PyQt6.QtWidgets import QDialog, QMenu
        kinds, pages = (QDialog, QMenu), self.win._setup_page._pages            # 도구 화면은 창이 아니라 쪽이다
        return [w for w in self.app.allWidgets() if isinstance(w, kinds) and w.isVisible() and not pages.isAncestorOf(w)]

    def windows(self) -> list:
        return sorted((w for w in self.app.topLevelWidgets() if w.isVisible() and w.width() > 1),
                      key=lambda w: (w is not self.win, type(w).__name__, w.width(), w.height()))

    def paint(self, w):
        """창에 **지금 칠해져 있는** 그림(다시 그리게 하지 않는다 — 안 고쳐 그린 자리도 그대로 보인다)."""
        return self.app.primaryScreen().grabWindow(w.winId()).toImage()

    def look(self) -> list:
        return [(w, *self.shot(w)) for w in self.windows()]

    def shot(self, w) -> tuple:
        px = pixels(self.paint(w))
        return px, hashlib.md5(px).hexdigest()[:16]

    def loading(self) -> bool:
        return any(w.isVisible() for w in self.app.allWidgets() if type(w).__name__ == "LoadingOverlay")

    def turn(self) -> None:
        from PyQt6.QtCore import QEvent
        t = time.perf_counter()
        self.app.processEvents()
        if not self.inside:            # processEvents 는 지우기로 한 칸(deleteLater)을 지우지 않는다.  열린 창 안에서는 지우지 않는다
            self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        self.blocked = max(self.blocked, time.perf_counter() - t)

    inside = 0

    def quiet(self) -> None:
        """다른 스레드가 바쁘면 그 일이 끝나 화면에 닿을 때까지 기다린다."""
        for _ in range(500):
            work = time.process_time() - time.thread_time()
            if work - self.worked < 0.0005:
                return
            self.worked = work
            time.sleep(0.004)
            self.turn()

    worked = 0.0

    def settle(self, limit: float = 90.0) -> list:
        """그림이 멈추고 뒤에서 일하는 것도 없을 때까지."""
        until, same, before, busy = time.time() + limit, 0, None, None
        while time.time() < until:
            while self.clock.moving and self.clock.waiting() and time.time() < until:
                self.quiet()                           # 뒤에서 하던 일이 끝난 뒤에 한 장 넘긴다 — 순서가 늘 같게
                self.clock.tick()
                self.film()
                same = 0
            for _ in range(4):
                self.turn()
                time.sleep(0.008)
            work = time.process_time() - time.thread_time()
            seen = self.look()
            now = [h for *_, h in seen]
            still = now == before and busy is not None and work - busy < 0.004 and not self.clock.ringing()
            same = same + 1 if still and not self.loading() else 0
            before, busy = now, work
            if same >= SETTLED:
                return seen
        self.saw["errors"].append(f"{limit:.0f}초가 지나도 화면이 멈추지 않음")
        return self.look()

    def film(self) -> None:
        """움직이는 동안 창이 칠해질 때마다 한 장 — 한 번에 두 번 칠해지면 그 사이 모습(출렁임)도 남는다."""
        from PyQt6.QtCore import QEvent, QObject
        walk, main = self, self.win

        class Painted(QObject):
            def eventFilter(self, w, e):                                                     # noqa: N802
                if w is main and e.type() == QEvent.Type.UpdateRequest and not walk.loading():
                    w.event(e)
                    px = pixels(walk.paint(w))
                    now = tiles(px)
                    if not walk.frames or walk.frames[-1].shape != now.shape or (walk.frames[-1] != now).any():
                        if walk.steps in walk.film_at:
                            save(walk.out / f"{walk.steps}-{len(walk.frames)}.png", px)
                        walk.frames.append(now)
                    return True
                return False
        if self.camera is None:
            self.camera = Painted()
            main.installEventFilter(self.camera)
        self.turn()

    camera = None

    def parts(self, w) -> list:
        """창 안에 보이는 칸들 [종류, 이름, 도움말, x, y, w, h]."""
        from PyQt6.QtCore import QPoint
        from PyQt6.QtWidgets import QWidget
        got = []
        for c in [w, *w.findChildren(QWidget)]:
            if c.isVisible() and not c.visibleRegion().isEmpty():
                p, r = c.mapTo(w, QPoint(0, 0)), c.visibleRegion().boundingRect()
                got.append([type(c).__name__, name_of(c), plain(c.toolTip()) or plain(c.accessibleName()),
                            p.x() + r.x(), p.y() + r.y(), r.width(), r.height()])
        return got

    # -- 적기 --
    def note(self, what: str, seen=None) -> None:
        import numpy as np
        seen = self.settle() if seen is None else seen
        self.saw["did"] += self.files()
        key = " › ".join([*self.at, what])
        n = self.names[key] = self.names.get(key, 0) + 1
        shots = []
        for w, px, h in seen:
            if h not in self.shots:
                self.shots.add(h)
                save(self.out / f"{h}.png", px)
                (self.out / f"{h}.json").write_text(json.dumps(self.parts(w), ensure_ascii=False), encoding="utf-8")
            shots.append([type(w).__name__, h])
        same = [f for f in self.frames if f.shape == self.frames[-1].shape]
        if same:
            np.save(self.out / f"{self.steps}.npy", np.stack(same))
        step = {"n": self.steps, "key": key + (f" ({n}번째)" if n > 1 else ""), "shots": shots, "frames": len(same),
                "blocked": round(self.blocked, 3),
                "opens": self.saw["opens"], **{k: self.saw[k][:] for k in ("errors", "did")}}
        self.lines.write(json.dumps(step, ensure_ascii=False) + "\n")
        self.lines.flush()
        self.steps += 1
        self.last_did = " ".join(self.saw["did"])
        self.blocked, self.saw["opens"], self.frames = 0.0, 0, []
        self.saw["errors"].clear()
        self.saw["did"].clear()

    def after(self, what: str) -> None:
        """누른 뒤의 화면을 적고, 시간이 지난 뒤의 모습이 다르면 그것도 적는다."""
        seen = self.settle()
        self.note(what, seen)
        if self.clock.pass_time():
            later = self.settle()
            if [h for *_, h in later] != [h for *_, h in seen] or self.saw["errors"] or self.saw["did"]:
                self.note(f"{what} … 조금 뒤", later)

    def files(self) -> list[str]:
        """새로 생기거나 바뀐 파일과 그 속."""
        out, opens = [], self.saw["opens"]
        self.samples.ours = threading.get_ident()
        for root in (Path(self.samples[k]) for k in ("저장", "자료", "결과")):
            new = [(p, now) for p, now in stamps(str(root)) if self.saw["files"].get(p) != now]
            self.saw["files"].update(new)
            if not self.at_start:
                out.extend(f"파일 {p.name}: {inside(p)}" for p in sorted(Path(p) for p, _ in new))
        self.samples.ours = 0
        kept = Path.home() / ".aoi_verification_cache" / "ui_prefs.json"       # 다음에 켤 때 기억하는 것
        if kept.is_file():
            try:
                now = json.loads(kept.read_text(encoding="utf-8"))
            except ValueError:
                now = {"(읽을 수 없는 설정 파일)": kept.read_bytes()[:200].decode("utf-8", "replace")}
            was = self.saw["files"].get(kept, {})
            if now != was:
                self.saw["files"][kept] = now
                if not self.at_start:                       # 통째로 적으면 뒤쪽 값이 잘려 안 보인다
                    out.extend(f"기억해 둔 설정이 바뀜: {k} = {json.dumps(now.get(k), ensure_ascii=False)[:200]}"
                               for k in sorted(set(was) | set(now)) if was.get(k) != now.get(k))
        self.at_start, self.saw["opens"] = False, opens
        return out

    at_start = True

    # -- 누르기 --
    def click(self, w, pos=None, *, twice=False, right=False) -> None:
        """창의 그 자리를 누른다 — 위에 덮인 것이 있으면 그것이 눌린다."""
        from PyQt6.QtCore import Qt
        from PyQt6.QtTest import QTest
        top = w.window()
        pos = w.mapTo(top, pos if pos is not None else w.visibleRegion().boundingRect().center())
        button = Qt.MouseButton.RightButton if right else Qt.MouseButton.LeftButton
        QTest.mouseMove(top.windowHandle(), pos)
        self.app.processEvents()
        self.quiet()                                   # 마우스를 올리면 뒤에서 하는 일(지도 점의 사진)이 끝난 뒤에 누른다
        if not w_alive(w):
            return
        t = time.perf_counter()
        (QTest.mouseDClick if twice else QTest.mouseClick)(top.windowHandle(), button, pos=pos)
        self.app.processEvents()
        if not self.nested:
            self.blocked = max(self.blocked, time.perf_counter() - t)
        self.nested = False

    nested = False

    def key(self, w, key) -> None:
        """글쇠 하나 — 누르는 순간 그 칸이 없어질 수 있어 떼는 것은 남아 있을 때만."""
        from PyQt6 import sip
        from PyQt6.QtTest import QTest
        t = time.perf_counter()
        QTest.keyPress(w, key)
        if not sip.isdeleted(w) and w.isVisible():
            QTest.keyRelease(w, key)
        self.app.processEvents()
        if not self.nested:
            self.blocked = max(self.blocked, time.perf_counter() - t)

    def guard(self) -> None:
        """누르는 동안 열린 창(답을 기다리는 창은 누르기가 끝나지 않는다)을 돌본다."""
        from PyQt6.QtCore import QTimer
        t = QTimer(self.app)
        t.setInterval(30)

        def tick():
            new = [d for d in self.dialogs() if d not in self.known]
            if new:
                t.stop()
                self.nested = True
                self.visit(new[-1])
                self.nested = True
                t.start()
        t.timeout.connect(tick)
        t.start()

    def visit(self, d) -> None:
        """새로 열린 창 — 적고, 안의 것을 눌러 보고, 안 닫혔으면 Esc 로 닫는다."""
        from PyQt6 import sip
        from PyQt6.QtCore import Qt
        from PyQt6.QtTest import QTest
        from PyQt6.QtWidgets import QMenu
        self.known.add(d)
        self.inside += 1
        self.guard()
        here = plain(d.windowTitle()) or type(d).__name__

        def open_():
            return not sip.isdeleted(d) and d.isVisible()
        self.at.append(f"[{here}]")
        try:
            if isinstance(d, QMenu):
                acts = [a for a in d.actions() if a.isEnabled() and not a.isSeparator()]
                self.note("열림: " + " · ".join(plain(a.text()) for a in d.actions() if not a.isSeparator()))
                names = tuple(a.text() for a in acts)
                left = [a for a in acts if (names, a.text()) not in self.done]
                if left:
                    self.done.add((names, left[0].text()))
                    self.saw["did"].append(f"고름: {plain(left[0].text())}")
                    QTest.mouseClick(d, Qt.MouseButton.LeftButton, pos=d.actionGeometry(left[0]).center())
                else:
                    d.close()
                return
            self.after("열림")
            if type(d).__name__ not in OWN_SCENE and len(self.at) < 6:
                blue = [t[0] for t in self.targets(d) if t[1].property("role") == "primary"][-1:]
                self.press_all(d, open_, type(d).__name__, skip=(*CLOSES, *blue))     # 같은 종류의 창은 한 장면에서 한 번만 다 눌러 본다
                ways = [t for t in self.targets(d) if t[0] in blue or any(c in t[0] for c in CLOSES)] if open_() else []
                ways.sort(key=lambda t: ((type(d), t[0]) in self.done, t[0] not in blue))        # 닫는 길은 여러 번 열릴 때 돌아가며
                if ways:
                    self.done.add((type(d), ways[0][0]))
                    self.press(*ways[0])
            if open_():
                self.key(d, Qt.Key.Key_Escape)
                self.turn()
            if open_():
                d.close()
        finally:
            self.at.pop()
            self.inside -= 1
            self.known.discard(d)

    def targets(self, root) -> list:
        """``root`` 안에서 누를 수 있는 것 [(이름표, 칸, 어떻게)] — 만들어진 차례대로."""
        from PyQt6.QtWidgets import (QAbstractButton, QAbstractItemView, QAbstractSlider, QAbstractSpinBox, QComboBox,
                                     QLineEdit, QScrollBar, QWidget)
        kinds = ((QAbstractButton, "단추"), (QComboBox, "고르기"), (QScrollBar, None), (QAbstractSlider, "막대"),
                 (QAbstractSpinBox, "숫자"), (QLineEdit, "입력"), (QAbstractItemView, "목록"))
        got, count = [], {}
        for w in root.findChildren(QWidget):
            if not w.isVisible() or not w.isEnabled() or w.width() < 3 or w.height() < 3:
                continue
            how = next((k for c, k in kinds if isinstance(w, c)), "칸" if mouse_made(w) else None)
            if how is None or isinstance(w.parentWidget(), (QComboBox, QAbstractSpinBox)) or covered(w):
                continue
            name = re.sub(r"-?\d+", "#", name_of(w))         # 사진 이름 · 숫자만 다른 것은 같은 칸으로 센다
            tag = f"{type(w).__name__} ‘{name}’" if name else type(w).__name__
            count[tag] = count.get(tag, 0) + 1
            got.append((tag, count[tag], w, how))
        kept = {}
        for tag, n, w, how in got:                         # 똑같은 칸이 많으면 앞 몇 개와 맨 뒤만
            if n <= SAME or n == count[tag]:
                kept[f"{tag} {'맨 뒤' if n > SAME else n}" if n > 1 else tag] = (w, how)
        return [(k, *v) for k, v in kept.items()]

    def press_all(self, root, still=lambda: True, here: str = "", skip=(), again=None) -> None:
        """``root`` 안의 것을 아직 안 누른 것부터 하나씩.  ``here`` 가 같으면 이미 누른 것으로 친다.
        빼기 · 지우기를 눌러 화면이 비면 ``again`` 으로 다시 채우고 잇는다."""
        here, page, most, refills = here or self.at[0], self.page(), 0, 6
        for _ in range(MOST):
            if not still() or self.page() != page:
                return
            there = self.targets(root)
            most = max(most, len(there))
            if again and refills and len(there) * 2 < most:
                refills -= 1
                again()
                there = self.targets(root)
            rest = [(k, w, how) for k, w, how in there
                    if (here, k) not in self.done and not any(s in k for s in skip)]
            # 저장 단추는 켜지자마자(뒤에서 초기화하면 다시 꺼진다).  파란 단추(검토 완료 …)는 뒤로, 적용은 맨 뒤 — 먼저 누르면
            # 화면이 끝난다.  거르기 줄(직접 그린 칸)과 적는 칸은 단추 뒤 — 겹쳐 걸러 표가 0줄이 된 다음에 표를 열지 않게.  이름이 아니라 모양으로 가려야 이름만 바꾼 변경에서 차례가 그대로다
            todo = min(rest, key=rank, default=None)
            if todo is None:
                break
            if "‘적용" in todo[0]:          # 고른 것을 되돌린 채 적용하면 내보낼 것이 없다 — 고르는 단추를 한 번 더 누르고 적용한다
                for k, w, how in there:
                    if how == "단추" and w.isEnabled() and re.search("→’|‘←", k) and (here, "다시 " + k) not in self.done:
                        self.done.add((here, "다시 " + k))
                        self.click(w)
                        self.after(f"다시 누름 {k}")
            self.done.add((here, todo[0]))
            self.press(*todo)
        else:
            self.saw["did"].append("누를 것이 한도를 넘음")
        for k, w, how in self.targets(root):              # 무엇을 담거나 고른 뒤라야 내보낼 것이 생긴다
            if how == "단추" and w.isCheckable() and not w.isChecked() and "담" in k + w.toolTip() \
                    and still() and self.page() == page and (here, "켬 " + k) not in self.done:
                self.done.add((here, "켬 " + k))
                self.click(w)                             # 담는 칸은 눌렀다 다시 눌러 비어 있다 — 켠 채로 둔다
                self.after(f"켬 {k}")
        for k, w, how in self.targets(root):
            if how == "단추" and re.search(SAVE_WORDS, k) and still() and self.page() == page \
                    and (here, "다시 " + k) not in self.done and not any(s in k for s in skip):
                self.done.add((here, "다시 " + k))
                self.press(k, w, how)
        if still() and self.page() == page:
            self.keys(root, still, here)

    def bring(self, w) -> bool:
        """스크롤 안에 가려진 것이면 보이는 데로 옮긴다."""
        from PyQt6.QtWidgets import QScrollArea
        area = w.parentWidget()
        while area is not None and w.visibleRegion().isEmpty():
            if isinstance(area, QScrollArea):
                area.ensureWidgetVisible(w)
                self.turn()
            area = area.parentWidget()
        return not w.visibleRegion().isEmpty()

    def press(self, key: str, w, how: str) -> None:
        from PyQt6 import sip
        from PyQt6.QtCore import QPoint, Qt
        from PyQt6.QtTest import QTest
        if not self.bring(w):
            return
        if how == "단추":
            checkable, menus = w.isCheckable(), 1
            self.click(w)
            self.after(f"누름 {key}")
            while menus < 8 and "고름: " in self.last_did and not sip.isdeleted(w) and w.isVisible():     # 메뉴의 다음 것
                menus += 1
                self.last_did = ""
                self.click(w)
                self.after(f"누름 {key}")
            if checkable and not sip.isdeleted(w) and w.isVisible() and w.isEnabled():
                self.click(w)
                self.after(f"다시 누름 {key}")
        elif how == "고르기":
            was = w.currentIndex()
            for i in [i for i in range(w.count()) if i != was][:3] + [was]:
                if sip.isdeleted(w) or not w.isVisible():
                    return
                w.setCurrentIndex(i)
                w.activated.emit(i)
                self.after(f"고름 {type(w).__name__} ‘{plain(w.itemText(i))}’")
        elif how in ("막대", "숫자"):
            w.setFocus()
            for k in (Qt.Key.Key_PageUp, Qt.Key.Key_Down) if how == "막대" else (Qt.Key.Key_Up, Qt.Key.Key_Down):
                if not sip.isdeleted(w) and w.isVisible():
                    self.key(w, k)
                    self.after(f"{key} {k.name[4:]}")
        elif how == "입력":
            if w.isReadOnly():
                return
            was = w.text()
            w.setFocus()
            w.selectAll()
            QTest.keyClicks(w, "12")
            self.key(w, Qt.Key.Key_Return)
            self.after(f"적음 {key}")
            if not sip.isdeleted(w) and w.isVisible():
                w.selectAll()
                w.insert(was)                          # 한글은 QTest 가 누르지 못한다
                self.key(w, Qt.Key.Key_Return)
                self.after(f"되돌려 적음 {key}")
        elif how == "목록":
            bar = w.horizontalScrollBar()
            if bar.isVisible() and bar.maximum():       # 오른쪽에 가려진 칸(숫자 열)도 한 번 찍는다
                bar.setValue(bar.maximum())
                self.after(f"{key} 오른쪽 끝")
                bar.setValue(0)
            m = w.model()
            for r in sorted({0, (m.rowCount() if m else 0) - 1} - {-1}):
                if sip.isdeleted(w) or not w.isVisible():
                    return
                rect = w.visualRect(m.index(r, 0))
                if rect.isValid() and w.viewport().rect().contains(rect.center()):
                    self.click(w.viewport(), rect.center())
                    self.after(f"{key} {r + 1}째 줄")
        else:
            spots = hot_spots(self.paint(w.window()), w) or [w.visibleRegion().boundingRect().center()]
            for i, p in enumerate(spots, 1):
                at = f" {i}번 자리" if len(spots) > 1 else ""
                for do, kw in (("누름", {}), ("두 번 누름", {"twice": True}), ("오른쪽 누름", {"right": True})):
                    if sip.isdeleted(w) or not w.isVisible() or not w.visibleRegion().contains(QPoint(p)):
                        return
                    self.click(w, p, **kw)
                    self.after(f"{do} {key}{at}")

    last_did = ""

    def keys(self, root, still, here: str) -> None:
        """이 화면에 걸린 단축키를 하나씩."""
        from PyQt6 import sip
        from PyQt6.QtGui import QShortcut
        from PyQt6.QtTest import QTest
        page, seen = self.page(), {}
        for s in root.findChildren(QShortcut):
            if s.isEnabled() and not s.key().isEmpty():
                seen.setdefault(s.key().toString(), s.key())
        for name, seq in seen.items():
            if name == "Esc" or (here, name) in self.done or not still() or self.page() != page or sip.isdeleted(root):
                continue
            self.done.add((here, name))
            heard: list = []
            links = [s.activated.connect(lambda: heard.append(1)) for s in root.findChildren(QShortcut) if s.key() == seq]
            for _ in range(5):                         # 창이 막 켜질 때 누른 글쇠는 가끔 버려진다 — 들릴 때까지
                root.window().activateWindow()
                root.setFocus()
                self.turn()
                QTest.keySequence(root, seq)
                if heard or sip.isdeleted(root):
                    break
            for link in links:
                try:
                    root.disconnect(link)
                except (RuntimeError, TypeError):      # 누르는 동안 창이 닫혀 이미 끊겼다
                    pass
            self.after(f"글쇠 {name}")

    # -- 화면 옮기기 · 폴더 넣기 --
    def page(self) -> tuple:
        from PyQt6.QtWidgets import QStackedWidget
        s = self.win.findChild(QStackedWidget)
        setup = self.win._setup_page
        return type(s.currentWidget()).__name__ if s else "", getattr(setup, "_page_key", "")

    def drop(self, name: str, *paths) -> None:
        """창 가운데에 폴더를 끌어다 놓는다."""
        from PyQt6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
        from PyQt6.QtGui import QDragEnterEvent, QDropEvent
        w = self.win.childAt(QPoint(self.win.width() * 3 // 5, self.win.height() // 2))
        while w is not None and not w.acceptDrops():
            w = w.parentWidget()
        if w is None:
            self.note(f"넣음 {name}: 받는 자리가 없음")
            return
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
        act, left, none = Qt.DropAction.CopyAction, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
        at = w.rect().center()
        t = time.perf_counter()
        self.app.sendEvent(w, QDragEnterEvent(at, act, mime, left, none))
        self.app.sendEvent(w, QDropEvent(QPointF(at), act, mime, left, none))
        self.blocked = max(self.blocked, time.perf_counter() - t)
        self.after(f"넣음 {name}")


def stamps(folder: str):
    """폴더 안 모든 파일의 (경로, (고친 때, 크기)).  걸음마다 부르는데 파일이 1만 개가 넘어, 경로 객체를 만들고 차례를 맞추면
    점검 시간의 절반이 여기서 갔다(실측 2026-12-30)."""
    try:
        entries = list(os.scandir(folder))
    except OSError:                    # 아직 없는 저장 폴더
        return
    for e in entries:
        if e.is_dir(follow_symlinks=False):
            yield from stamps(e.path)
        elif e.is_file():
            yield e.path, stamp(e.stat())


def stamp(st) -> tuple:
    return st.st_mtime_ns, st.st_size


# ── 그림 · 이름 · 자리 ─────────────────────────────────────────────────────
def pixels(image):
    """그림 → RGB 숫자판."""
    import numpy as np
    from PyQt6.QtGui import QImage
    img = image.convertToFormat(QImage.Format.Format_RGB888)
    p = img.constBits()
    p.setsize(img.sizeInBytes())
    return np.frombuffer(p, np.uint8).reshape(img.height(), img.bytesPerLine())[:, :img.width() * 3].reshape(
        img.height(), img.width(), 3).copy()


def save(path: Path, px) -> None:
    import cv2
    path.write_bytes(cv2.imencode(".png", px[:, :, ::-1], [cv2.IMWRITE_PNG_COMPRESSION, 1])[1].tobytes())


def tiles(px):
    """그림을 ``TILE`` 칸씩 잘라 조각마다 숫자 하나 — 다른지뿐 아니라 어디가 다른지도 알 수 있다."""
    import numpy as np
    h, w = px.shape[:2]
    a = np.zeros((-(-h // TILE) * TILE, -(-w // TILE) * TILE, 3), np.uint32)
    a[:h, :w] = px
    each = np.random.default_rng(0).integers(1, 2**32, (TILE, TILE, 3), np.uint32)
    return np.einsum("yixjc,ijc->yx", a.reshape(a.shape[0] // TILE, TILE, a.shape[1] // TILE, TILE, 3), each)


def plain(text) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", str(text or ""))).strip()


def name_of(w) -> str:
    """칸의 이름 — 적힌 글자, 없으면 도움말이나 부르는 이름."""
    for get in ("text", "placeholderText", "title", "currentText"):
        f = getattr(w, get, None)
        if callable(f):
            try:
                got = plain(f())
            except TypeError:
                continue
            if got:
                return got[:40]
    return (plain(w.accessibleName()) or plain(w.toolTip()) or w.objectName().removeprefix("qt_"))[:40]


def w_alive(w) -> bool:
    from PyQt6 import sip
    return not sip.isdeleted(w) and w.isVisible()


SAVE_WORDS = "저장|출력|엑셀|내보내|복사"


def rank(x) -> float:
    """누를 차례(작은 것부터).  저장 단추는 켜지자마자(뒤에서 초기화하면 다시 꺼진다).  거르기 줄 · 적는 칸은 단추 뒤(겹쳐 걸러 표가
    0줄이 되기 전에), 파란 단추(검토 완료 …)는 그 뒤(화면이 끝난다), 취소 · 닫기 · 새 검증은 더 뒤(한 일이 지워진다),
    [적용] 은 맨 뒤.  화면을 끝내는 것은 이름보다 모양으로 가려야 이름만 바꾼 변경에서 차례가 그대로다."""
    name, w, how = x
    if re.search(SAVE_WORDS, name):
        return 0
    if "‘적용" in name:
        return 4
    if re.search("취소|닫기|새 검증|‘✕’", name):   # 되돌리기는 여기 넣지 않는다 — [✓ 검증] 뒤에 되돌려 0장이 됐다
        return 3
    if w.property("role") == "primary":
        return 2
    return 1.5 if how in ("칸", "입력") else 1


def mouse_made(w) -> bool:
    """앱이 스스로 누르기를 받게 만든 칸인가."""
    names = ("mousePressEvent", "mouseReleaseEvent", "mouseDoubleClickEvent")
    return any(n in vars(c) for c in type(w).__mro__ if c.__module__.startswith("aoi_verification") for n in names)


def covered(w) -> bool:
    """보이는 자리 한가운데를 다른 칸이 덮고 있어 눌러도 닿지 않는가(스크롤 밖이면 아직 모른다)."""
    area = w.visibleRegion().boundingRect()
    if area.isEmpty():
        return False
    top = w.window().childAt(w.mapTo(w.window(), area.center()))
    return top is not None and not (top is w or w.isAncestorOf(top) or top.isAncestorOf(w))


def hot_spots(window_image, w) -> list:
    """직접 그린 칸에서 색이 또렷한 자리(지도의 점 · 그래프의 막대) 셋 — 칸 기준 좌표."""
    import cv2
    import numpy as np
    from PyQt6.QtCore import QPoint
    if w.width() < 200 or w.height() < 120:
        return []
    px = pixels(window_image)
    o, r = w.mapTo(w.window(), QPoint(0, 0)), w.visibleRegion().boundingRect()
    px = px[o.y() + r.y():o.y() + r.bottom() + 1, o.x() + r.x():o.x() + r.right() + 1].astype(np.int16)
    vivid = ((px.max(axis=2) - px.min(axis=2)) > 90).astype(np.uint8)
    n, _, stats, centers = cv2.connectedComponentsWithStats(vivid)
    spots = [centers[i] for i in range(1, n) if 9 <= stats[i][cv2.CC_STAT_AREA] <= 900]
    if not spots:
        return []
    return [QPoint(int(spots[i][0]) + r.x(), int(spots[i][1]) + r.y()) for i in sorted({0, len(spots) // 2, len(spots) - 1})]


def inside(p: Path) -> str:
    """저장한 파일의 속을 짧게 — 엑셀은 시트마다 칸 글자와 그림 수."""
    if p.suffix == ".xlsx":
        import openpyxl
        try:
            book = openpyxl.load_workbook(p)
        except Exception as e:
            return f"열리지 않음({type(e).__name__})"
        said = []
        for ws in book:
            cells = [f"{c.coordinate}={c.value}" for row in ws.iter_rows() for c in row if c.value is not None]
            cells += [f"{c.coordinate} 색 {c.fill.fgColor.rgb} {c.font.color.rgb if c.font.color else ''}"
                      for row in ws.iter_rows() for c in row if c.fill.fill_type]
            size = [f"{k}{d.width:.0f}" for k, d in sorted(ws.column_dimensions.items())]
            sure = hashlib.md5("\n".join(cells + size).encode()).hexdigest()[:8]
            said.append(f"{ws.title} 칸 {len(cells)} · 그림 {len(ws._images)} · {sure}")
        return " / ".join(said)
    return hashlib.md5(p.read_bytes()).hexdigest()[:8]


# ── 장면 ────────────────────────────────────────────────────────────
TOOLS = {
    "Defect 정보": ("image_info", ("사진", "웨이퍼", "KLA LOT")),
    "Defect Map": ("wafer_map", ("웨이퍼", "기록만", "Step LOT", "KLA LOT")),
    "어느 Zone": ("zone_origin", ("기록 웨이퍼", "여러 레시피", "슬롯 LOT")),
    "타임머신": ("time_machine", ("Step LOT",)),
    "GL": ("gl", ("큰 사진", "사진")),
    "Overkill": ("threshold", ("기록 웨이퍼", "여러 레시피")),
}

OWN_SCENE = ("ImageInfoDialog", "WaferMapDialog", "ZoneOriginDialog", "TimeMachineDialog", "GlViewerDialog",
             "ThresholdPreviewDialog")               # 제 장면이 따로 있는 화면 — 다른 데서 열리면 열린 모습만 적는다


def rail(walk: Walk, key: str) -> None:
    """왼쪽 메뉴를 눌러 그 화면으로 간다."""
    b = walk.win._setup_page._nav_buttons.get(key)
    if b is None:
        walk.note(f"메뉴에 {key} 가 없음")
    else:
        walk.click(b)


def tool(walk: Walk, name: str) -> None:
    key, inputs = TOOLS[name]
    walk.at = [name]
    rail(walk, key)
    walk.after("빈 화면")
    page = walk.win._setup_page
    for sample in inputs:                              # 첫 자료는 [폴더 선택] 을 눌러서, 나머지는 끌어다 놓아서
        walk.at, walk.pick = [name, sample], sample
        walk.samples[sample]                           # 누르기 전에 놓는다 — 누르는 동안 베끼면 화면이 굳은 시간에 섞인다
        if sample != inputs[0]:
            walk.drop(sample, walk.samples[sample])
        walk.press_all(page.tool_dialog(key), again=lambda: walk.drop(f"{sample} 다시", walk.samples[sample]))


def flow(walk: Walk, ref: str, val: str | None) -> None:
    """폴더를 넣고 시작부터 결과까지 — 쪽마다 있는 것을 다 눌러 본 뒤 파란(primary) 단추로 넘어간다."""
    from PyQt6.QtWidgets import QStackedWidget
    setup = walk.win._setup_page
    if val is None:
        rail(walk, "extract")
        walk.after("추출 화면")
        walk.drop("폴더", walk.samples[ref])
    else:
        walk.drop("기준", walk.samples[ref])
        walk.drop("검증", walk.samples[val])
    walk.click(setup.start_btn)
    walk.after("시작")
    for _ in range(6):
        kind = walk.page()[0]
        if kind == "SetupPage":
            break
        walk.at = [walk.at[0], kind]
        walk.press_all(walk.win.findChild(QStackedWidget).currentWidget(), here=kind, skip=LEAVES)
        if walk.page()[0] != kind:
            continue
        go = [t for t in walk.targets(walk.win) if any(s in t[0] for s in ONWARD)]
        if not go:
            break
        walk.press(*go[-1])
        if walk.page()[0] == kind:
            break


CLOSES = ("취소", "닫기", "중지")
ONWARD = ("선택 종료", "검토 완료", "결과 보기")          # 다음 쪽으로 가는 단추
LEAVES = (*ONWARD, "JourneyRail", "새로 시작", "처음", "중단", "취소", "뒤로")


def settings(walk: Walk) -> None:
    """설정 화면 — 폴더를 넣기 전과 뒤에 있는 것을 다 누른다(시작만 빼고)."""
    setup = walk.win._setup_page
    skip = ("시작’",)
    for mode, folders in (("매칭", ("기준 LOT", "검증 LOT")), ("추출", ("기준 LOT",))):
        walk.at = ["설정", mode]
        if mode == "추출":
            rail(walk, "extract")
            walk.after("빈 화면")
        for f in folders:
            walk.drop(f, walk.samples[f])
        walk.press_all(setup._pages.currentWidget(), here=mode, skip=skip,
                       again=lambda: [walk.drop(f"{f} 다시", walk.samples[f]) for f in folders])
        walk.drop("사진 한 장", walk.samples["사진"])
        walk.drop("상관없는 파일", walk.samples["글"])


def menu(walk: Walk) -> None:
    """창 크기 셋에서 메뉴를 차례로 눌러 화면을 옮기고, 화면 밖(위 · 왼쪽 줄)의 것도 누른다."""
    setup = walk.win._setup_page
    for w, h in ((1280, 860), (1000, 660), (1680, 1000)):
        walk.win.resize(w, h)
        for fold in ("펼침", "접힘"):
            walk.at = ["메뉴", f"{walk.win.width()}×{walk.win.height()} {fold}"]
            walk.after("처음")
            for key in list(setup._nav_buttons):
                rail(walk, key)
                walk.after(f"‘{key}’ 로")
            rail(walk, "match")
            walk.after("돌아옴")
            fold_button = next(b for k, b, _ in walk.targets(walk.win) if "메뉴 접기" in k or "메뉴 펼치기" in k)
            walk.click(fold_button)
            walk.after("접기 단추")
    walk.at = ["메뉴", "밖"]
    gone = list(setup._nav_buttons.values())
    walk.press_all(walk.win, skip=[k for k, w, _ in walk.targets(walk.win) if w in gone or setup._pages.isAncestorOf(w)])


def shapes(walk: Walk) -> None:
    """Defect Map 에 있을 수 있는 폴더 모양을 차례로 넣는다 — 사진이 아주 많거나 기록만 있는 폴더."""
    walk.at = ["폴더 모양"]
    rail(walk, "wafer_map")
    for d in sorted(Path(walk.samples["모양"]).iterdir()):
        walk.samples[d.name] = str(d)
        walk.drop(d.name, d)


SCENES = {name: tool for name in TOOLS}
SCENES["폴더 모양"] = lambda walk, _: shapes(walk)
SCENES["설정"] = lambda walk, _: settings(walk)
SCENES["메뉴"] = lambda walk, _: menu(walk)
SCENES["매칭"] = lambda walk, _: walk.at.append("매칭") or flow(walk, "기준 LOT", "검증 LOT")
SCENES["KLA 매칭"] = lambda walk, _: walk.at.append("KLA 매칭") or flow(walk, "KLA LOT", "Camtek LOT")
SCENES["추출"] = lambda walk, _: walk.at.append("추출") or flow(walk, "기준 LOT", None)


# ── 띄우기 ──────────────────────────────────────────────────────────
def start(tree: Path, scene: str, out: Path, samples: dict[str, str], store: Path, film: list[int]) -> None:
    import random
    random.seed(0)
    os.chdir(tree)
    sys.path.insert(0, str(tree))
    saw = {"errors": [], "did": [], "opens": 0, "files": {}}
    samples = Samples(samples, store, saw)
    clock = Clock()
    stop_the_clock()
    from PyQt6.QtCore import QTimer, QUrl, qInstallMessageHandler
    from PyQt6.QtGui import QDesktopServices
    from PyQt6.QtWidgets import QApplication, QFileDialog
    home, main_thread = str(samples["자료"]), threading.get_ident()

    def opened(event, args):
        if event in ("open", "os.scandir", "os.listdir") and str(args[0]).startswith(home):
            samples.peek(args[0])
            if threading.get_ident() == main_thread:
                saw["opens"] += 1
    sys.addaudithook(opened)
    QDesktopServices.openUrl = lambda u: saw["did"].append(f"밖으로 엶: {Path(QUrl(u).toLocalFile() or QUrl(u).toString()).name}") or True

    class Heard(logging.Handler):
        def emit(self, r):
            saw["errors"].append(f"로그 {r.levelname}: " + re.sub(r"\d+", "#", r.getMessage().split("\n")[0])[:160])
    qInstallMessageHandler(lambda kind, _c, text: saw["errors"].append("Qt: " + re.sub(r"0x[0-9a-f]+|\d+", "#", text)[:160]))
    korean_windows()
    import main as entry
    from aoi_verification.app.ui.main_window import MainWindow
    from aoi_verification.app.utils import updater
    updater.check_for_update = lambda *a, **k: None

    def no_net(*_a, **_k):
        raise OSError("점검 중에는 인터넷을 쓰지 않는다")
    socket.getaddrinfo = socket.create_connection = no_net

    def pressed(*_):
        app = QApplication.instance()
        app.setCursorFlashTime(0)

        def broke(t, v, tb):
            where = traceback.extract_tb(tb)[-1] if tb else None
            saw["errors"].append(f"오류 {t.__name__}: {re.sub(r'0x[0-9a-f]+', '#', str(v))[:160]}" + (f" ({Path(where.filename).name})" if where else ""))
        sys.excepthook = broke
        threading.excepthook = lambda a: broke(a.exc_type, a.exc_value, a.exc_traceback)
        logging.getLogger().addHandler(Heard(logging.WARNING))
        win = next(w for w in app.topLevelWidgets() if isinstance(w, MainWindow))
        win.resize(1280, 860)
        walk = Walk(app, win, clock, out, samples, saw)
        walk.film_at = set(film)
        samples[walk.pick]                             # 폴더 고르기 창이 열리기 전에 놓는다(``tool`` 과 같은 까닭)

        def answer(dlg):
            """폴더 · 파일 고르기 창 — 뜨지 않고 이 장면의 것을 고른 것으로 친다."""
            name = Path((dlg.selectedFiles() or [""])[0]).name
            save = dlg.acceptMode() == QFileDialog.AcceptMode.AcceptSave
            got = Path(samples["저장"], name or "이름없음") if save else Path(samples[walk.pick])
            if not save and dlg.fileMode() != QFileDialog.FileMode.Directory and got.is_dir():
                got = Path(samples["사진"])
            if not save and dlg.fileMode() == QFileDialog.FileMode.Directory and got.is_file():
                got = got.parent
            saw["did"].append(f"{'저장' if save else '고르기'} 창 ‘{dlg.windowTitle()}’: {got.name}")

            def give():
                dlg.fileSelected.emit(str(got))
                dlg.filesSelected.emit([str(got)])
                dlg.finished.emit(1)
            QTimer.singleShot(0, give)
        QFileDialog.open = lambda dlg, *_: answer(dlg)
        try:
            walk.after("켜짐")
            clock.move()
            SCENES[scene](walk, scene)
            walk.note("끝")
        except BaseException:
            walk.saw["errors"].append("점검이 멈춤: " + traceback.format_exc()[-900:])
            walk.note("끝까지 못 감", [])
        (out / "done").write_text("")
        sys.stdout.flush()
        os._exit(0)
    QApplication.exec = pressed
    entry.main()


if __name__ == "__main__":
    import faulthandler
    faulthandler.enable()
    a = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    start(Path(a["tree"]), a["scene"], Path(a["out"]), a["samples"], Path(a["store"]), a["film"])
