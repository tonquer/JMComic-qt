import os
import random
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from PySide6.QtCore import QElapsedTimer, QEvent, QEventLoop, QObject, QPoint, QPointF, QRectF, QSizeF, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QApplication

import images_rc  # noqa: F401
from component.scroll.vsync_pacer import DwmVsyncPacer, VsyncEasingAnimation
from task.task_download import FileData
from tools.status import Status
from tools.str import Str
from view.read.read_enum import ReadMode
from view.read.read_new_graphics import ReadNewGraphics
from view.read.read_new_graphics_item import ReadNewGraphicsItem
from view.read.read_new_scroller import ReadNewScroller


def _wait(ms: int):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def _cleanup_reader_view(view):
    try:
        view._scroller.stop()
    except Exception:
        pass
    for attr in (
        "_spin_timer",
        "_sw_anim",
        "_sw_kinetic",
        "_page_anim",
        "_decode_refresh",
        "_anim_refetch",
        "_page_auto_timer",
    ):
        obj = getattr(view, attr, None)
        if obj is not None and hasattr(obj, "stop"):
            try:
                obj.stop()
            except Exception:
                pass
    try:
        view._scene.removeEventFilter(view)
    except Exception:
        pass
    try:
        view._scene.clear()
    except Exception:
        pass
    try:
        view._items = []
    except Exception:
        pass
    try:
        view.close()
        view.deleteLater()
    except Exception:
        pass
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QApplication.processEvents()


class _FakeStripView(QObject):
    autoScrollChanged = Signal(bool)

    def __init__(self, total=4000.0, viewport_len=800.0, mode=ReadMode.UpDown):
        super().__init__()
        self._total = float(total)
        self._vp_len = float(viewport_len)
        self._mode = mode
        self._pos = 0.0
        self.snap_calls = 0
        self.history = []

    def _viewport_len(self) -> float:
        return self._vp_len

    def _scroll_min_s(self) -> float:
        return self._pos

    def _set_scroll_min_s(self, s: float):
        hi = max(0.0, self._total - self._vp_len)
        self._pos = max(0.0, min(hi, float(s)))
        self.history.append(self._pos)

    def _scroll_by_s(self, d: float):
        self._set_scroll_min_s(self._pos + d)

    def _pan_cross(self, dx: float, dy: float):
        pass

    def _snap_rest(self):
        self.snap_calls += 1


class ReadScrollerVsyncTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_wheel_scroll_accumulates_smoothly_and_lands_exact(self):
        view = _FakeStripView()
        scroller = ReadNewScroller(view)

        scroller.scroll_by(150.0)
        _wait(40)
        mid = view._scroll_min_s()
        self.assertGreater(mid, 0.0)
        self.assertLess(mid, 150.0)

        # Second wheel tick accumulates onto target without resetting backwards
        scroller.scroll_by(150.0)
        _wait(50)
        self.assertGreaterEqual(view._scroll_min_s(), mid)

        _wait(650)
        self.assertAlmostEqual(view._scroll_min_s(), 300.0, places=2)
        self.assertFalse(scroller._wheel_ticker.isActive())
        self.assertGreaterEqual(view.snap_calls, 1)

    def test_viewport_shift_during_wheel_scroll_preserves_compensation(self):
        view = _FakeStripView()
        scroller = ReadNewScroller(view)

        scroller.scroll_by(200.0)
        _wait(40)
        # Simulate upstream image height correction shifting viewport +80px
        view._set_scroll_min_s(view._scroll_min_s() + 80.0)
        scroller.on_viewport_shifted(80.0)
        _wait(650)

        self.assertAlmostEqual(view._scroll_min_s(), 280.0, places=2)

    def test_end_tracking_retargets_when_content_grows(self):
        view = _FakeStripView(total=1200.0, viewport_len=800.0)
        scroller = ReadNewScroller(view)

        scroller.scroll_by(500.0)
        self.assertTrue(scroller.is_end_tracking())
        view._total = 1500.0
        scroller.retarget_end()
        _wait(750)

        self.assertAlmostEqual(view._scroll_min_s(), 700.0, places=2)

    def test_auto_scroll_advances_and_stops_at_end(self):
        view = _FakeStripView(total=1000.0, viewport_len=800.0)
        scroller = ReadNewScroller(view)
        states = []
        view.autoScrollChanged.connect(states.append)

        scroller.start_auto(1200.0)
        self.assertTrue(scroller.is_auto_scrolling())
        _wait(300)

        self.assertAlmostEqual(view._scroll_min_s(), 200.0, places=2)
        self.assertFalse(scroller.is_auto_scrolling())
        self.assertEqual(states, [True, False])

    def test_kinetic_flick_decelerates_and_stops(self):
        view = _FakeStripView()
        scroller = ReadNewScroller(view)
        scroller._vel = 0.8  # 800 px/s
        scroller._kinetic.start()
        _wait(120)
        self.assertGreater(view._scroll_min_s(), 40.0)
        scroller.stop()
        self.assertFalse(scroller._kinetic.isActive())

    def test_vsync_easing_animation_driven_by_dwm_pacer_and_fallback(self):
        class _FakeDwm:
            def __init__(self, fail_after=None):
                self.calls = 0
                self.fail_after = fail_after

            def DwmFlush(self):
                self.calls += 1
                time.sleep(0.008)
                if self.fail_after is not None and self.calls > self.fail_after:
                    return -1
                return 0

        pacer = DwmVsyncPacer()
        pacer._dwm = _FakeDwm()
        pacer._available = True
        self.addCleanup(pacer.Shutdown)

        vals = []
        done = []
        anim = VsyncEasingAnimation()
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setDuration(100)
        anim.valueChanged.connect(vals.append)
        anim.finished.connect(lambda: done.append(True))

        with patch.object(DwmVsyncPacer, "Instance", return_value=pacer):
            anim.start()
            _wait(250)

        self.assertEqual(done, [True])
        self.assertGreater(len(vals), 3)
        self.assertAlmostEqual(vals[-1], 1.0, places=4)
        self.assertGreater(pacer._dwm.calls, 2)

        # Fallback to QTimer if DwmFlush errors out mid-animation
        pacer2 = DwmVsyncPacer()
        pacer2._dwm = _FakeDwm(fail_after=1)
        pacer2._available = True
        self.addCleanup(pacer2.Shutdown)

        done2 = []
        anim2 = VsyncEasingAnimation()
        anim2.setStartValue(0.0)
        anim2.setEndValue(1.0)
        anim2.setDuration(80)
        anim2.finished.connect(lambda: done2.append(True))

        with patch.object(DwmVsyncPacer, "Instance", return_value=pacer2):
            anim2.start()
            _wait(250)

        self.assertEqual(done2, [True])
        self.assertFalse(pacer2.IsAvailable())

    def test_graphics_item_bounding_rect_covers_1to1_tolerance_and_seam_pad(self):
        item = ReadNewGraphicsItem(0)
        item.set_geometry(100.0, 200.0)
        item.set_seam_pad((0.0, 0.0, 0.0, 1.0))

        # 1 device pixel larger than logical _w/_h at dpr=1.5
        dpr = 1.5
        img = QImage(151, 301, QImage.Format_ARGB32_Premultiplied)
        img.setDevicePixelRatio(dpr)
        pm = QPixmap.fromImage(img)

        draw_rect = item._pixmap_draw_rect(pm)
        self.assertAlmostEqual(draw_rect.width(), 151 / dpr, places=5)
        self.assertAlmostEqual(draw_rect.height(), 301 / dpr, places=5)

        bounds = item.boundingRect()
        # Main pixmap + bottom seam pad must stay inside boundingRect()
        seam_bottom = draw_rect.y() + draw_rect.height() + 1.0
        self.assertLessEqual(bounds.left(), draw_rect.left())
        self.assertLessEqual(bounds.top(), draw_rect.top())
        self.assertGreaterEqual(bounds.right(), draw_rect.right())
        self.assertGreaterEqual(bounds.bottom(), seam_bottom)

    def test_graphics_item_fallback_movie_frame_restores_hidpi_1to1_dpr(self):
        class _FakeQMovie:
            def __init__(self, pm):
                self._pm = pm

            def currentPixmap(self):
                return QPixmap(self._pm)

        dpr = 1.5
        item = ReadNewGraphicsItem(0)
        item.set_geometry(100.0, 100.0)
        # Simulates QMovie.setScaledSize(150x150) producing a dpr=1.0 QPixmap
        frame = QPixmap(150, 150)
        frame.fill(QColor(255, 0, 0))
        item._movie = _FakeQMovie(frame)

        recorded = []
        orig_draw = item._draw_padded_pixmap

        def _capture(painter, pm, sr, rect):
            recorded.append((pm.devicePixelRatio(), rect))
            return orig_draw(painter, pm, sr, rect)

        canvas = QPixmap(200, 200)
        canvas.setDevicePixelRatio(dpr)
        canvas.fill(QColor(0, 0, 0))
        painter = QPainter(canvas)
        try:
            with patch.object(item, "_draw_padded_pixmap", side_effect=_capture):
                item.paint(painter, None, None)
        finally:
            painter.end()

        self.assertEqual(len(recorded), 1)
        self.assertAlmostEqual(recorded[0][0], dpr, places=5)
        self.assertAlmostEqual(recorded[0][1].width(), 100.0, places=5)
        self.assertAlmostEqual(recorded[0][1].height(), 100.0, places=5)

    def test_get_decode_to_size_handles_single_axis_clamped_aspect(self):
        view = ReadNewGraphics.__new__(ReadNewGraphics)
        view.devicePixelRatioF = lambda: 1.0

        # Width matches 1.0x exactly, height clamped from 400 -> 480 (1.2x): must resize
        fd_clamped = FileData(b"")
        fd_clamped.w = 1200
        fd_clamped.h = 400
        self.assertEqual(
            view._get_decode_to_size(QSizeF(1200.0, 480.0), fd_clamped),
            (1200.0, 480.0),
        )

        # Exact physical match: skip resize
        fd_exact = FileData(b"")
        fd_exact.w = 1200
        fd_exact.h = 1800
        self.assertEqual(
            view._get_decode_to_size(QSizeF(1200.0, 1800.0), fd_exact),
            (0, 0),
        )

        # Tiny source exceeding DECODE_UPSCALE_MAX_SCALE (4x): skip upscale
        fd_tiny = FileData(b"")
        fd_tiny.w = 100
        fd_tiny.h = 100
        self.assertEqual(
            view._get_decode_to_size(QSizeF(1000.0, 1000.0), fd_tiny),
            (0, 0),
        )

    def test_scroll_contents_by_repaints_viewport_on_fractional_dpi_steps(self):
        class _DummyViewport:
            def __init__(self):
                self.updates = 0

            def update(self):
                self.updates += 1

        view = ReadNewGraphics.__new__(ReadNewGraphics)
        vp = _DummyViewport()
        view._opengl = False
        view._correcting_len = True
        view.viewport = lambda: vp
        view.devicePixelRatioF = lambda: 1.5

        with patch("PySide6.QtWidgets.QGraphicsView.scrollContentsBy", return_value=None):
            # dy=-1 at dpr=1.5 -> -1.5 physical px (fractional) -> full viewport update
            ReadNewGraphics.scrollContentsBy(view, 0, -1)
            self.assertEqual(vp.updates, 1)

            # dy=-2 at dpr=1.5 -> -3.0 physical px (integer) -> no extra update
            ReadNewGraphics.scrollContentsBy(view, 0, -2)
            self.assertEqual(vp.updates, 1)

            # OpenGL mode already uses FullViewportUpdate -> no extra update
            view._opengl = True
            ReadNewGraphics.scrollContentsBy(view, 0, -1)
            self.assertEqual(vp.updates, 1)

    def test_download_and_waifu_callbacks_guard_session_gen_and_active_counters(self):
        view = ReadNewGraphics.__new__(ReadNewGraphics)
        item = ReadNewGraphicsItem(0)
        item._reply = 101
        item._waifu_reply = 202
        view._items = [item]
        view._session_gen = 2
        view._active_downloads = 1
        view._active_waifu2x = 1
        down_calls = []
        view._download_around_current = lambda: down_calls.append(True)

        # Stale session callbacks must be ignored completely
        fd = FileData(b"old")
        ReadNewGraphics._on_finished(view, fd, Str.Ok, 0, gen=1)
        ReadNewGraphics._on_waifu_finished(view, fd, Status.Ok, 0, 1.0, gen=1)
        self.assertEqual(view._active_downloads, 1)
        self.assertEqual(view._active_waifu2x, 1)
        self.assertEqual(item._reply, 101)
        self.assertEqual(item._waifu_reply, 202)
        self.assertIsNone(item.file_data)

        # Duplicate callback when reply is already None must not decrement other active tasks
        item._reply = None
        item._waifu_reply = None
        ReadNewGraphics._on_finished(view, fd, Str.Ok, 0, gen=2)
        ReadNewGraphics._on_waifu_finished(view, fd, Status.Ok, 0, 1.0, gen=2)
        self.assertEqual(view._active_downloads, 1)
        self.assertEqual(view._active_waifu2x, 1)

    def test_start_waifu2x_does_not_leak_counter_when_enqueue_fails(self):
        class _DummyTask:
            def AddCovertData(self, *args, **kwargs):
                return 0

        class _DummyView:
            category = []
            tags = []

        class _DummyTool:
            def GetManualSrOverride(self):
                return None

        view = ReadNewGraphics.__new__(ReadNewGraphics)
        view._first_show = False
        view._active_waifu2x = 0
        view._session_gen = 1
        view.update_tool_label = lambda idx: None
        item = ReadNewGraphicsItem(0)
        item.file_data = FileData(b"img")

        with patch.object(ReadNewGraphics, "MAX_CONCURRENT_WAIFU2X", 2), \
             patch.object(ReadNewGraphics, "read_view", _DummyView()), \
             patch.object(ReadNewGraphics, "qtTool", _DummyTool()), \
             patch.object(ReadNewGraphics, "read_task", _DummyTask()), \
             patch("view.read.read_new_graphics.ToolUtil.GetLookScaleModel", return_value={"model_name": "m", "scale": 2}):
            ok = ReadNewGraphics._start_waifu2x(view, item)

        self.assertFalse(ok)
        self.assertEqual(view._active_waifu2x, 0)
        self.assertIsNone(item._waifu_reply)

    def test_wheel_event_accumulates_hires_page_turns_and_throttles_trackpad_edge(self):
        class _FakeWheelEv:
            def __init__(self, ax=0, ay=0, px=0, py=0):
                self._ad = QPoint(ax, ay)
                self._pd = QPoint(px, py)
                self.accepted = False

            def pixelDelta(self):
                return self._pd

            def angleDelta(self):
                return self._ad

            def modifiers(self):
                return Qt.NoModifier

            def position(self):
                return QPointF(10, 10)

            def accept(self):
                self.accepted = True

        class _DummyTool:
            def CloseScrollAndTurn(self):
                pass

        # 1) Page mode: 4 small hi-res wheel steps of -30 each -> 1 page flip
        view = ReadNewGraphics.__new__(ReadNewGraphics)
        view._mode = ReadMode.LeftRight
        view._page_dragging = False
        view._page_wheel_accum = 0.0
        view._page_wheel_clock = QElapsedTimer()
        view._edge_px_accum = 0.0
        view._edge_px_clock = QElapsedTimer()
        view._edge_scroll_trigger = 3
        view._edge_start = 0
        view._edge_end = 0
        view._release_initial_hold = lambda: None
        view._at_content_start = lambda: False
        view._at_content_end = lambda: False
        flips = []
        view._flip_page = lambda n: flips.append(n)
        view._note_edge_scroll = lambda *a, **k: None

        with patch.object(ReadNewGraphics, "qtTool", _DummyTool()):
            for _ in range(3):
                ev = _FakeWheelEv(ay=-30)
                ReadNewGraphics.wheelEvent(view, ev)
                self.assertTrue(ev.accepted)
            self.assertEqual(flips, [])
            ev4 = _FakeWheelEv(ay=-30)
            ReadNewGraphics.wheelEvent(view, ev4)
            self.assertTrue(ev4.accepted)
            self.assertEqual(flips, [1])

        # 2) Continuous mode: 5 tiny 10px trackpad events at end must NOT trigger chapter switch
        view._mode = ReadMode.UpDown
        view._at_content_end = lambda: True
        view._scroller = type("_S", (), {"stop": lambda self: None})()
        view._scroll_by_s = lambda d: None
        edge_hits = []
        view._note_edge_scroll = lambda fwd, s, e: edge_hits.append((fwd, s, e))
        view._reset_edge_counts = lambda: None

        with patch.object(ReadNewGraphics, "qtTool", _DummyTool()):
            for _ in range(5):
                ev = _FakeWheelEv(py=-10)
                ReadNewGraphics.wheelEvent(view, ev)
                self.assertTrue(ev.accepted)
            self.assertEqual(edge_hits, [])
            # Crossing 120px accumulated overscroll counts as 1 edge tick
            ev_big = _FakeWheelEv(py=-80)
            ReadNewGraphics.wheelEvent(view, ev_big)
            self.assertEqual(len(edge_hits), 1)

    def test_flip_page_multi_step_slides_by_one_viewport_and_loads_immediately(self):
        view = ReadNewGraphics.__new__(ReadNewGraphics)
        view._mode = ReadMode.LeftRight
        view._items = [ReadNewGraphicsItem(i) for i in range(5)]
        view._page = 1
        view._page_anim_enabled = True
        view._page_pan = QPointF(5.0, 5.0)
        view._page_scroll = 20.0
        view._stop_page_anim = lambda commit=True: None
        view._max_page = lambda: 4
        view._page_axis_len = lambda: 800.0
        slides = []
        loads = []
        view._start_page_slide = lambda *args: slides.append(args)
        view._load_visible = lambda: loads.append(True)

        ReadNewGraphics._flip_page(view, 3)
        self.assertEqual(view._page, 4)
        # Slides from +L (800.0) adjacent to old_page=1 at -L (-800.0), not 3*L (2400.0)
        self.assertEqual(slides, [(800.0, 0.0, 0, 1, -800.0)])
        self.assertEqual(loads, [True])

    def test_stop_page_anim_without_commit_skips_show_page(self):
        class _DummyAnim:
            def __init__(self):
                self.stopped = False

            def isRunning(self):
                return True

            def stop(self):
                self.stopped = True

        view = ReadNewGraphics.__new__(ReadNewGraphics)
        view._page_anim = _DummyAnim()
        view._page_anim_mode = "slide"
        view._page_anim_nb = 2
        view._page_anim_shift = 1
        view._page = 1
        view._max_page = lambda: 5
        shows = []
        view._show_page = lambda *args: shows.append(args)

        ReadNewGraphics._stop_page_anim(view, commit=False)
        self.assertTrue(view._page_anim.stopped)
        self.assertEqual(shows, [])
        self.assertIsNone(view._page_anim_mode)
        self.assertEqual(view._page, 2)

    def test_vsync_ticker_absorbs_dwm_wakeup_jitter_at_120hz(self):
        from component.scroll.vsync_pacer import VsyncTicker

        dts = []
        ticker = VsyncTicker(dts.append)
        ticker._active = True
        ticker._usingVsync = True
        ticker._lastNs = 0

        with patch.object(ticker, "_GetRefreshRate", return_value=120.0):
            base = 1_000_000_000
            # First tick uses exact 1/120s instead of random wheel-to-vblank phase
            ticker._OnVsyncTick(base)
            # Simulated DwmFlush +-0.6ms wakeup noise around 8.333ms
            ticker._OnVsyncTick(base + 7_800_000)
            ticker._OnVsyncTick(base + 16_700_000)
            ticker._OnVsyncTick(base + 24_500_000)
            # One genuinely dropped frame (~16.5ms -> 2/120s)
            ticker._OnVsyncTick(base + 41_000_000)

        period = 1.0 / 120.0
        self.assertAlmostEqual(dts[0], period, places=6)
        self.assertAlmostEqual(dts[1], period, places=6)
        self.assertAlmostEqual(dts[2], period, places=6)
        self.assertAlmostEqual(dts[3], period, places=6)
        self.assertAlmostEqual(dts[4], 2.0 * period, places=6)

    def test_reader_tail_120hz_175dpi_software_steps_exact_physical_pixels(self):
        class _FakeBar:
            def __init__(self, hi=3200):
                self._val = 0
                self._min = 0
                self._max = hi

            def minimum(self):
                return self._min

            def maximum(self):
                return self._max

            def value(self):
                return self._val

            def setValue(self, v):
                self._val = max(self._min, min(self._max, int(v)))

        class _DummyVp:
            def __init__(self, owner):
                self.updates = 0
                self._owner = owner

            def update(self):
                self.updates += 1

            def parent(self):
                return self._owner

        class _HiDpiSoftwareView(QObject):
            def __init__(self):
                super().__init__()
                self._opengl = False
                self._mode = ReadMode.UpDown
                self._total = 4000.0
                self._sub = 0.0
                self._sub_applied = 0.0
                self._soft_sub_offset = (0.0, 0.0)
                self._bar_obj = _FakeBar()
                self._vp = _DummyVp(self)
                self.transform_calls = []

            def _viewport_len(self):
                return 800.0

            def _bar(self):
                return self._bar_obj

            def verticalScrollBar(self):
                return self._bar_obj

            def horizontalScrollBar(self):
                return self._bar_obj

            def viewport(self):
                return self._vp

            def devicePixelRatioF(self):
                return 1.75

            def _snap_rest(self):
                pass

            def setTransform(self, *a):
                self.transform_calls.append(a)

            def _s_to_bar(self, s):
                return ReadNewGraphics._s_to_bar(self, s)

            def _scroll_min_s(self):
                return ReadNewGraphics._scroll_min_s(self)

            def _set_scroll_min_s(self, s, snap=False):
                return ReadNewGraphics._set_scroll_min_s(self, s, snap=snap)

        view = _HiDpiSoftwareView()
        vp = view._vp
        transform_calls = view.transform_calls

        scroller = ReadNewScroller(view)
        scroller._wheel_ticker._GetRefreshRate = lambda: 120.0
        scroller._target_s = 120.0
        scroller._anim_pos = 0.0

        dt = 1.0 / 120.0
        phys_positions = [0]
        for _ in range(120):
            scroller._wheel_tick(dt)
            cur_s = view._scroll_min_s()
            cur_phys = cur_s * 1.75
            # Must always align to an exact integer physical pixel
            self.assertAlmostEqual(cur_phys, round(cur_phys), places=5)
            phys_positions.append(int(round(cur_phys)))
            if abs(cur_s - 120.0) <= 1e-6:
                break

        self.assertEqual(phys_positions[-1], int(round(120.0 * 1.75)))
        self.assertEqual(transform_calls, [])
        deltas = [b - a for a, b in zip(phys_positions, phys_positions[1:])]
        # Every single frame must advance monotonically by >= 1 physical pixel (zero frozen frames)
        self.assertTrue(all(d >= 1 for d in deltas), f"frozen or reverse frame in deltas={deltas}")
        # Tail must settle smoothly at 1 physical pixel per frame without 2/0/1 oscillation
        self.assertTrue(all(d == 1 for d in deltas[-8:]), f"jittery tail deltas={deltas[-12:]}")

        # Verify item.paint applies _soft_sub_offset in software mode
        view._set_scroll_min_s(1.0 / 1.75)
        self.assertAlmostEqual(view._soft_sub_offset[1], -(view._sub), places=6)
        item = ReadNewGraphicsItem(0)
        item.set_geometry(100.0, 100.0)
        pm = QPixmap(175, 175)
        pm.fill(QColor("#ffffff"))
        pm.setDevicePixelRatio(1.75)
        item.pixmap = pm
        drawn_rects = []
        item._draw_padded_pixmap = lambda _p, _pm, _sr, rect: drawn_rects.append(rect)
        img = QImage(200, 200, QImage.Format.Format_ARGB32)
        painter = QPainter(img)
        item.paint(painter, None, vp)
        painter.end()
        self.assertEqual(len(drawn_rects), 1)
        self.assertAlmostEqual(drawn_rects[0].y(), view._soft_sub_offset[1], places=6)

    def test_dwm_pacer_overwrites_coalesced_timestamp_and_skips_stale_restart(self):
        from component.scroll.vsync_pacer import VsyncTicker

        pacer = DwmVsyncPacer()
        pacer._available = True
        self.addCleanup(pacer.Shutdown)

        # Simulate GUI busy across 3 VBlanks (8.33, 16.67, 25.00 ms): _pendingTickNs must update to latest
        dts = []
        ticker = VsyncTicker(dts.append)
        ticker._active = True
        ticker._usingVsync = True
        ticker._lastNs = 0

        pacer._subscribers[id(ticker)] = lambda t=ticker: t
        base = 1_000_000_000
        step = int(round(1_000_000_000 / 120.0))

        with patch.object(ticker, "_GetRefreshRate", return_value=120.0):
            # Tick 0 dispatched immediately
            pacer._pending = True
            pacer._pendingTickNs = base
            pacer._DispatchTick()

            # Simulate 3 VBlanks arriving while _pending is still True (GUI blocked)
            for k in (1, 2, 3):
                tick_ns = base + k * step
                with pacer._lock:
                    pacer._pendingTickNs = tick_ns
                    if pacer._pending:
                        pacer._coalescedTicks += 1
                        pacer._totalCoalescedTicks += 1
                    else:
                        pacer._pending = True
            pacer._DispatchTick()
            self.assertEqual(pacer._lastCoalescedTicks, 2)

            # Next tick at 4 * step (33.33ms)
            pacer._pending = True
            pacer._pendingTickNs = base + 4 * step
            pacer._DispatchTick()

        period = 1.0 / 120.0
        self.assertAlmostEqual(dts[0], period, places=5)
        self.assertAlmostEqual(dts[1], 3.0 * period, places=5)
        self.assertAlmostEqual(dts[2], period, places=5)

        # Restarted ticker ignores stale tick produced before start()
        dts2 = []
        t2 = VsyncTicker(dts2.append)
        t2._active = True
        t2._usingVsync = True
        t2._lastNs = 0
        t2._startNs = base + 10 * step
        with patch.object(t2, "_GetRefreshRate", return_value=120.0):
            t2._OnVsyncTick(base + 5 * step)  # stale pre-start tick
            self.assertEqual(dts2, [])
            t2._OnVsyncTick(base + 11 * step)
            self.assertEqual(len(dts2), 1)

    def test_dwm_pacer_loop_coalesces_vblanks_with_latest_timestamp(self):
        from component.scroll.vsync_pacer import VsyncTicker

        pacer = DwmVsyncPacer()
        self.addCleanup(pacer.Shutdown)

        # Disconnect queued Qt signal so _pending stays True until we call _DispatchTick()
        pacer.vsyncTick.disconnect(pacer._DispatchTick)
        emits = []
        pacer.vsyncTick.connect(lambda: emits.append(True), Qt.ConnectionType.DirectConnection)

        flushed3 = threading.Event()
        release_end = threading.Event()
        fake_times = iter([
            2_000_000_000,
            2_000_000_000 + 8_333_333,
            2_000_000_000 + 16_666_667,
            2_000_000_000 + 25_000_000,
        ])

        class _StepDwm:
            def __init__(self):
                self.calls = 0

            def DwmFlush(self):
                self.calls += 1
                if self.calls <= 3:
                    return 0
                flushed3.set()
                release_end.wait(timeout=2.0)
                return 0

        pacer._dwm = _StepDwm()
        pacer._available = True

        received_ns = []
        t = VsyncTicker(lambda _dt: None)
        t._OnVsyncTick = lambda ns: received_ns.append(ns)

        with patch("component.scroll.vsync_pacer.time.perf_counter_ns", side_effect=lambda: next(fake_times, 2_033_333_333)):
            self.assertTrue(pacer.Subscribe(t))
            self.assertTrue(flushed3.wait(timeout=2.0))
            # 3 VBlanks arrived before GUI dispatched: only 1 signal emitted, 2 coalesced
            self.assertEqual(len(emits), 1)
            pacer._DispatchTick()
            self.assertEqual(pacer._lastCoalescedTicks, 2)
            self.assertEqual(received_ns, [2_000_000_000 + 16_666_667])
            pacer.Shutdown()
            release_end.set()
            if pacer._thread is not None:
                pacer._thread.join(timeout=2.0)

    def test_vsync_ticker_residual_snapping_and_mismatch_unlock(self):
        from component.scroll.vsync_pacer import VsyncTicker

        for nominal_hz, interval_ms, count, expected_ms in (
            (120.0, 10.00, 100, 1000.0),
            (120.0, 10.50, 100, 1050.0),
            (144.0, 1000.0 / 120.0, 100, 100000.0 / 120.0),
            (120.0, 9.20, 100, 920.0),
            (165.0, 6.25, 160, 1000.0),
            (144.0, 1000.0 / 140.0, 140, 1000.0),
            (240.0, 1000.0 / 235.0, 235, 1000.0),
        ):
            dts = []
            ticker = VsyncTicker(dts.append)
            ticker._active = True
            ticker._usingVsync = True
            base = 10_000_000_000
            ticker._lastNs = base
            with patch.object(ticker, "_GetRefreshRate", return_value=nominal_hz):
                for i in range(1, count + 1):
                    ticker._OnVsyncTick(base + int(round(i * interval_ms * 1_000_000)))
            total_ms = sum(dts) * 1000.0
            self.assertAlmostEqual(
                total_ms,
                expected_ms,
                delta=1.0,
                msg=f"hz={nominal_hz} interval={interval_ms}: got {total_ms}ms vs {expected_ms}ms",
            )
            # After convergence, per-frame dt must match input interval without periodic sawtooth jumps
            steady_ms = [dt * 1000.0 for dt in dts[25:]]
            self.assertLess(
                max(steady_ms) - min(steady_ms),
                0.05,
                msg=f"hz={nominal_hz} interval={interval_ms}: periodic dt jitter {min(steady_ms):.3f}..{max(steady_ms):.3f}ms",
            )
            self.assertTrue(ticker._snapUnlocked)

        # 165Hz nominal vs 160Hz actual at 800 px/s must settle to uniform 5px/frame without 4/6px stutter
        dts_165 = []
        t165 = VsyncTicker(dts_165.append)
        t165._active = True
        t165._usingVsync = True
        base = 20_000_000_000
        t165._lastNs = base
        with patch.object(t165, "_GetRefreshRate", return_value=165.0):
            for i in range(1, 161):
                t165._OnVsyncTick(base + int(round(i * 6.25 * 1_000_000)))
            pos = 0.0
            prev_px = 0
            px_steps = []
            for dt in dts_165:
                pos += 800.0 * dt
                cur_px = int(round(pos))
                px_steps.append(cur_px - prev_px)
                prev_px = cur_px
            self.assertTrue(all(s == 5 for s in px_steps[20:]), f"stuttery steady steps={px_steps[15:40]}")

            # Returning to matching 165Hz cadence cleanly re-locks snapping
            last_t = base + int(round(160 * 6.25 * 1_000_000))
            period_ns = 1_000_000_000.0 / 165.0
            for j in range(1, 20):
                t165._OnVsyncTick(last_t + int(round(j * period_ns)))
            self.assertFalse(t165._snapUnlocked)

        # Fixed refresh rate with random zero-mean wakeup jitter must stay locked without false unlock
        rng = random.Random(42)
        for hz, jitter_ms in ((120.0, 0.6), (240.0, 0.5)):
            dts_jit = []
            t_jit = VsyncTicker(dts_jit.append)
            t_jit._active = True
            t_jit._usingVsync = True
            base_ns = 30_000_000_000
            t_jit._lastNs = base_ns
            period_s = 1.0 / hz
            with patch.object(t_jit, "_GetRefreshRate", return_value=hz):
                for i in range(1, 121):
                    jit_ns = int(round(rng.uniform(-jitter_ms, jitter_ms) * 1_000_000))
                    t_jit._OnVsyncTick(base_ns + int(round(i * period_s * 1_000_000_000)) + jit_ns)
            self.assertFalse(t_jit._snapUnlocked, f"false unlock at {hz}Hz under +-{jitter_ms}ms jitter")
            for dt in dts_jit:
                self.assertAlmostEqual(dt, period_s, places=6)

    def test_dwm_pacer_isolates_callback_exceptions_and_updates_timer_interval(self):
        from component.scroll.vsync_pacer import VsyncTicker

        pacer = DwmVsyncPacer()
        pacer._available = True
        self.addCleanup(pacer.Shutdown)

        fail_mode = {"kind": "runtime"}
        first_calls = []
        second_calls = []

        def _first_cb(dt):
            first_calls.append(dt)
            if fail_mode["kind"] == "runtime":
                raise RuntimeError("transient callback runtime error")
            if fail_mode["kind"] == "value":
                raise ValueError("transient callback value error")

        t1 = VsyncTicker(_first_cb)
        t2 = VsyncTicker(second_calls.append)
        t1._active = t1._usingVsync = True
        t2._active = t2._usingVsync = True
        pacer._subscribers[id(t1)] = lambda t=t1: t
        pacer._subscribers[id(t2)] = lambda t=t2: t

        base = 5_000_000_000
        step = 8_333_333
        logged_errors = []
        logged_warns = []
        with patch.object(t1, "_GetRefreshRate", return_value=120.0), \
             patch.object(t2, "_GetRefreshRate", return_value=120.0), \
             patch("tools.log.Log.Error", side_effect=logged_errors.append), \
             patch("tools.log.Log.Warn", side_effect=logged_warns.append):
            pacer._pending = True
            pacer._pendingTickNs = base
            pacer._DispatchTick()
            self.assertEqual(len(second_calls), 1)
            self.assertIn(id(t1), pacer._subscribers)

            # Repeated identical errors within throttle window are suppressed while t2 keeps running
            for k in range(1, 10):
                pacer._pending = True
                pacer._pendingTickNs = base + k * step
                pacer._DispatchTick()
            self.assertEqual(len(second_calls), 10)
            self.assertEqual(len(logged_errors), 1)

            # Different exception type logs immediately and reports previously suppressed count
            fail_mode["kind"] = "value"
            pacer._pending = True
            pacer._pendingTickNs = base + 10 * step
            pacer._DispatchTick()
            self.assertEqual(len(second_calls), 11)
            self.assertIn(id(t1), pacer._subscribers)
            self.assertEqual(len(logged_errors), 2)
            self.assertEqual(len(logged_warns), 1)
            self.assertIn("9", logged_warns[0])

            # Same ValueError repeated within window is suppressed, then logs again after >= 5s
            pacer._pending = True
            pacer._pendingTickNs = base + 11 * step
            pacer._DispatchTick()
            self.assertEqual(len(logged_errors), 2)

            pacer._pending = True
            pacer._pendingTickNs = base + 10 * step + DwmVsyncPacer._ERROR_LOG_INTERVAL_NS
            pacer._DispatchTick()
            self.assertEqual(len(logged_errors), 3)
            self.assertEqual(len(logged_warns), 2)

            # Live subscriber recovers once error stops
            fail_mode["kind"] = None
            pacer._pending = True
            pacer._pendingTickNs = base + 11 * step + DwmVsyncPacer._ERROR_LOG_INTERVAL_NS
            pacer._DispatchTick()
            self.assertEqual(len(first_calls), 14)
            self.assertEqual(len(second_calls), 14)
            self.assertNotIn(id(t1), pacer._errorLogState)
        self.assertEqual(len(logged_errors), 3)

        # Fallback timer adapts interval dynamically when screen refresh rate changes
        hz_box = {"hz": 60.0}
        t3 = VsyncTicker(lambda _dt: None)
        t3._active = True
        t3._usingVsync = False
        t3._clock.start()
        with patch.object(t3, "_GetRefreshRate", side_effect=lambda: hz_box["hz"]):
            t3._UpdateTimerInterval()
            self.assertEqual(t3._timer.interval(), 17)
            hz_box["hz"] = 144.0
            t3._OnTimerTick()
            self.assertEqual(t3._timer.interval(), 7)
        t3.stop()

    def test_trackpad_pixel_scroll_and_drag_avoid_fractional_dpi_drift(self):
        class _FakeBar:
            def __init__(self, hi=3200):
                self._val = 0
                self._min = 0
                self._max = hi

            def minimum(self):
                return self._min

            def maximum(self):
                return self._max

            def value(self):
                return self._val

            def setValue(self, v):
                self._val = max(self._min, min(self._max, int(v)))

        class _DummyVp:
            def update(self):
                pass

        for dpr in (1.0, 1.25, 1.5, 1.75):
            class _View(QObject):
                autoScrollChanged = Signal(bool)

                def __init__(self, d=dpr):
                    super().__init__()
                    self._opengl = False
                    self._mode = ReadMode.UpDown
                    self._total = 4000.0
                    self._sub = 0.0
                    self._sub_applied = 0.0
                    self._soft_sub_offset = (0.0, 0.0)
                    self._bar_obj = _FakeBar()
                    self._vp = _DummyVp()
                    self._dpr = d

                def _viewport_len(self):
                    return 800.0

                def _bar(self):
                    return self._bar_obj

                def verticalScrollBar(self):
                    return self._bar_obj

                def horizontalScrollBar(self):
                    return self._bar_obj

                def viewport(self):
                    return self._vp

                def devicePixelRatioF(self):
                    return self._dpr

                def _pan_cross(self, dx, dy):
                    pass

                def _snap_rest(self):
                    pass

                def _s_to_bar(self, s):
                    return ReadNewGraphics._s_to_bar(self, s)

                def _scroll_min_s(self):
                    return ReadNewGraphics._scroll_min_s(self)

                def _set_scroll_min_s(self, s, snap=False):
                    return ReadNewGraphics._set_scroll_min_s(self, s, snap=snap)

            view = _View()
            scroller = ReadNewScroller(view)
            # 120 small 1px trackpad steps forward, then 120 steps back
            for _ in range(120):
                scroller.scroll_pixel(1.0)
            self.assertAlmostEqual(view._scroll_min_s(), 120.0, delta=1.0 / dpr)
            for _ in range(120):
                scroller.scroll_pixel(-1.0)
            self.assertAlmostEqual(view._scroll_min_s(), 0.0, delta=1.0 / dpr)

            # Same round-trip via mouse drag
            scroller.begin_drag()
            y = 500.0
            scroller.drag_move(QPointF(100.0, y))
            for _ in range(120):
                y -= 1.0
                scroller.drag_move(QPointF(100.0, y))
            self.assertAlmostEqual(view._scroll_min_s(), 120.0, delta=1.0 / dpr)
            for _ in range(120):
                y += 1.0
                scroller.drag_move(QPointF(100.0, y))
            self.assertAlmostEqual(view._scroll_min_s(), 0.0, delta=1.0 / dpr)
            scroller.stop()

    def _make_standalone_reader_view(self, item_count=8, w=600, h=420):
        view = ReadNewGraphics()
        self.addCleanup(_cleanup_reader_view, view)
        view._download_around_current = lambda: None
        view._waifu2x_around_current = lambda: None
        view._decode_visible = lambda vis=None: None
        try:
            view.indexChanged.disconnect(view.after_index_change)
        except Exception:
            pass
        view.after_index_change = lambda idx: None
        view._mode = ReadMode.UpDown
        view._first_show = False
        view.resize(w, h)
        view.show()
        view._update_cross()
        view._items = [ReadNewGraphicsItem(i) for i in range(item_count)]
        for it in view._items:
            it._def_aspect = 1.5
            view._scene.addItem(it)
        view._relayout_all()
        return view

    def test_auto_scroll_relayout_syncs_position_without_jump_back(self):
        view = self._make_standalone_reader_view(item_count=8, w=600, h=420)
        view._set_scroll_min_s(1600.0)
        view._scroller.start_auto(20.0)
        self.assertTrue(view._scroller.is_auto_scrolling())

        view.resize(800, 420)
        view._update_cross()
        view._relayout_keep_anchor()
        pos_after_relayout = view._scroll_min_s()
        self.assertGreater(pos_after_relayout, 1900.0)

        view._scroller._auto_tick(1.0 / 120.0)
        pos_next = view._scroll_min_s()
        self.assertGreaterEqual(pos_next, pos_after_relayout - 1.0)
        self.assertAlmostEqual(pos_next, pos_after_relayout + 20.0 / 120.0, delta=1.5)
        view._scroller.stop()

    def test_index_updates_on_small_crossing_and_stale_drag_does_not_fling(self):
        # 1) Page index refreshes even on <16px scroll crossing image boundary
        view = self._make_standalone_reader_view(item_count=4, w=600, h=420)

        emitted = []
        view.indexChanged.connect(emitted.append)
        boundary = view._items[1]._s
        view._set_scroll_min_s(boundary - 5.0)
        view._load_visible()
        self.assertEqual(view._cur_idx, 0)

        # Advance only 10px (<16px throttle) across item 0 -> item 1 boundary
        view._set_scroll_min_s(boundary + 5.0)
        self.assertEqual(view._cur_idx, 1)
        self.assertIn(1, emitted)

        # 2) Stale drag samples after stationary pause must NOT launch kinetic flick
        fake = _FakeStripView()
        scroller = ReadNewScroller(fake)
        scroller._kclock.start()
        scroller._samples = [(0, 0.0), (50, 100.0)]  # fast 2 px/ms drag
        with patch.object(scroller._kclock, "elapsed", return_value=450):
            scroller.end_drag()
        self.assertFalse(scroller._kinetic.isActive())

        # 3) Reverse wheel input cancels remaining old-direction momentum
        scroller2 = ReadNewScroller(_FakeStripView())
        scroller2._wheel_ticker._active = True
        scroller2._anim_pos = 100.0
        scroller2._target_s = 360.0
        scroller2.scroll_by(-120.0)
        self.assertEqual(scroller2._target_s, 0.0)
        scroller2.stop()

    def test_offscreen_spinner_does_not_keep_vsync_ticker_active(self):
        view = self._make_standalone_reader_view(item_count=6, w=600, h=420)
        view._set_scroll_min_s(0.0)

        # Only item 5 (far off-screen) has an active indeterminate download
        view._items[5]._reply = object()
        view._items[5]._progress = None
        view._sync_spin_timer()
        self.assertFalse(view._spin_timer.isActive())

        # Even if started manually, _on_spin stops it immediately while off-screen
        view._spin_timer.start()
        view._on_spin(1.0 / 120.0)
        self.assertFalse(view._spin_timer.isActive())

        # Once item 0 (visible) is downloading, _sync_spin_timer starts and keeps it active
        view._items[0]._reply = object()
        view._items[0]._progress = None
        view._sync_spin_timer()
        self.assertTrue(view._spin_timer.isActive())
        view._on_spin(1.0 / 120.0)
        self.assertTrue(view._spin_timer.isActive())

        # Hiding the reader stops the spinner and prevents new downloads from restarting it
        view.hide()
        self.assertFalse(view._spin_timer.isActive())
        view._items[5]._reply = object()
        view._items[5]._progress = None
        view._sync_spin_timer()
        self.assertFalse(view._spin_timer.isActive())
        _wait(60)
        self.assertFalse(view._spin_timer.isActive())

        # Re-showing the reader restores spinner for visible active downloading item
        view.show()
        self.assertTrue(view._spin_timer.isActive())
        view._spin_timer.stop()

    def test_wheel_event_scroll_end_clears_pixel_gesture_with_zero_and_nonzero_delta(self):
        class _FakePhaseWheelEv:
            def __init__(self, py=0, phase=Qt.ScrollPhase.NoScrollPhase):
                self._pd = QPoint(0, py)
                self._ad = QPoint(0, 0)
                self._phase = phase
                self.accepted = False

            def pixelDelta(self):
                return self._pd

            def angleDelta(self):
                return self._ad

            def phase(self):
                return self._phase

            def modifiers(self):
                return Qt.NoModifier

            def position(self):
                return QPointF(10, 10)

            def accept(self):
                self.accepted = True

        class _DummyTool:
            def CloseScrollAndTurn(self):
                pass

        fake_view = _FakeStripView()
        scroller = ReadNewScroller(fake_view)

        view = ReadNewGraphics.__new__(ReadNewGraphics)
        view._mode = ReadMode.UpDown
        view._scroller = scroller
        view._page_dragging = False
        view._edge_px_accum = 0.0
        view._edge_px_clock = QElapsedTimer()
        view._edge_scroll_trigger = 3
        view._edge_start = 0
        view._edge_end = 0
        view._release_initial_hold = lambda: None
        view._at_content_start = lambda: False
        view._at_content_end = lambda: False
        view._note_edge_scroll = lambda *a, **k: None
        view._reset_edge_counts = lambda: None

        with patch.object(ReadNewGraphics, "qtTool", _DummyTool()):
            # 1) Active pixel gesture finalized by zero-delta ScrollEnd
            ev_move = _FakePhaseWheelEv(py=-15, phase=Qt.ScrollPhase.ScrollUpdate)
            ReadNewGraphics.wheelEvent(view, ev_move)
            self.assertIsNotNone(scroller._pixel_pos)
            self.assertAlmostEqual(fake_view._scroll_min_s(), 15.0, places=4)
            snap_before = fake_view.snap_calls

            ev_end_zero = _FakePhaseWheelEv(py=0, phase=Qt.ScrollPhase.ScrollEnd)
            ReadNewGraphics.wheelEvent(view, ev_end_zero)
            self.assertTrue(ev_end_zero.accepted)
            self.assertIsNone(scroller._pixel_pos)
            self.assertEqual(fake_view.snap_calls, snap_before + 1)

            # 2) Non-zero ScrollEnd applies final displacement first, then clears gesture state
            ev_move2 = _FakePhaseWheelEv(py=-10, phase=Qt.ScrollPhase.ScrollUpdate)
            ReadNewGraphics.wheelEvent(view, ev_move2)
            self.assertAlmostEqual(fake_view._scroll_min_s(), 25.0, places=4)

            ev_end_nonzero = _FakePhaseWheelEv(py=-5, phase=Qt.ScrollPhase.ScrollEnd)
            ReadNewGraphics.wheelEvent(view, ev_end_nonzero)
            self.assertTrue(ev_end_nonzero.accepted)
            self.assertAlmostEqual(fake_view._scroll_min_s(), 30.0, places=4)
            self.assertIsNone(scroller._pixel_pos)
        scroller.stop()


if __name__ == "__main__":
    unittest.main()
