import os
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from PySide6.QtCore import QElapsedTimer, QEvent, QEventLoop, QObject, QPoint, QPointF, QRectF, QSize, QSizeF, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPainter, QPixmap, QWheelEvent
from PySide6.QtWidgets import QApplication

import images_rc  # noqa: F401
from component.scroll.vsync_pacer import DwmVsyncPacer, VsyncEasingAnimation, VsyncTicker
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

    def test_vsync_ticker_residual_snapping_and_mismatch_unlock(self):
        from component.scroll.vsync_pacer import VsyncTicker

        for nominal_hz, interval_ms, expected_ms in (
            (120.0, 10.00, 1000.0),
            (120.0, 10.50, 1050.0),
            (144.0, 1000.0 / 120.0, 100000.0 / 120.0),
            (120.0, 9.20, 920.0),
        ):
            dts = []
            ticker = VsyncTicker(dts.append)
            ticker._active = True
            ticker._usingVsync = True
            base = 10_000_000_000
            ticker._lastNs = base
            with patch.object(ticker, "_GetRefreshRate", return_value=nominal_hz):
                for i in range(1, 101):
                    ticker._OnVsyncTick(base + int(round(i * interval_ms * 1_000_000)))
            total_ms = sum(dts) * 1000.0
            self.assertAlmostEqual(
                total_ms,
                expected_ms,
                delta=1.0,
                msg=f"hz={nominal_hz} interval={interval_ms}: got {total_ms}ms vs {expected_ms}ms",
            )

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
        with patch.object(t1, "_GetRefreshRate", return_value=120.0), \
             patch.object(t2, "_GetRefreshRate", return_value=120.0), \
             patch("tools.log.Log.Error", side_effect=logged_errors.append):
            pacer._pending = True
            pacer._pendingTickNs = base
            pacer._DispatchTick()
            self.assertEqual(len(second_calls), 1)
            self.assertIn(id(t1), pacer._subscribers)

            fail_mode["kind"] = "value"
            pacer._pending = True
            pacer._pendingTickNs = base + step
            pacer._DispatchTick()
            self.assertEqual(len(second_calls), 2)
            self.assertIn(id(t1), pacer._subscribers)

            # Live subscriber recovers once error stops
            fail_mode["kind"] = None
            pacer._pending = True
            pacer._pendingTickNs = base + 2 * step
            pacer._DispatchTick()
            self.assertEqual(len(first_calls), 3)
            self.assertEqual(len(second_calls), 3)
        self.assertEqual(len(logged_errors), 2)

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

        def _cleanup():
            try:
                view._scroller.stop()
                view._spin_timer.stop()
                view._sw_anim.stop()
                view._sw_kinetic.stop()
                view._page_anim.stop()
                view._decode_refresh.stop()
                view._anim_refetch.stop()
                view._page_auto_timer.stop()
            except Exception:
                pass
            try:
                view._scene.removeEventFilter(view)
                view._scene.clear()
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

        self.addCleanup(_cleanup)
        view._download_around_current = lambda: None
        view._waifu2x_around_current = lambda: None
        view._decode_visible = lambda vis=None: None
        view._maybe_decode = lambda item: None
        view.update_tool_label = lambda idx: None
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
        view._spin_timer.stop()

    def test_last_image_resize_near_end_no_jump_back_and_index_synced(self):
        # 1) Last image grows near old end (1/2/3 px) during auto-scroll, kinetic flick, and wheel end-tracking
        for dist_from_end in (1.0, 2.0, 3.0):
            for motion in ("auto", "kinetic", "wheel"):
                view = self._make_standalone_reader_view(item_count=8, w=600, h=420)
                view._anchoring = True
                old_max = max(0.0, view._total - view._viewport_len())
                start_s = old_max - dist_from_end
                view._set_scroll_min_s(start_s)
                view._was_at_end = view._at_end()
                view._load_visible()

                if motion == "auto":
                    view._scroller.start_auto(20.0)
                    view._scroller._auto._timer.stop()
                elif motion == "kinetic":
                    view._scroller._vel = 0.1
                    view._scroller._kinetic_pos = view._scroll_min_s()
                    view._scroller._kinetic._active = True
                else:
                    view._scroller.scroll_to(old_max)
                    view._scroller._wheel_ticker._timer.stop()

                last_item = view._items[-1]
                last_item._reply = object()
                fd = FileData(b"img")
                fd.w = 600
                fd.h = 1800
                fd.isAnima = False
                fd.fmt = "jpg"
                view._on_finished(fd, Str.Ok, 7)

                pos_after_fill = view._scroll_min_s()
                new_max = max(0.0, view._total - view._viewport_len())
                self.assertGreater(new_max, old_max + 500.0)
                # Motion must preserve anchor continuity rather than snapping to new_max then jumping back
                self.assertLess(pos_after_fill, new_max - 200.0, msg=f"dist={dist_from_end} motion={motion}")
                self.assertEqual(view._cur_idx, view.current_index())

                dt = 1.0 / 120.0
                if motion == "auto":
                    view._scroller._auto_tick(dt)
                elif motion == "kinetic":
                    view._scroller._kinetic_tick(dt)
                else:
                    view._scroller._wheel_tick(dt)
                pos_next = view._scroll_min_s()
                self.assertGreaterEqual(
                    pos_next,
                    pos_after_fill - 1.0,
                    msg=f"jump back detected for dist={dist_from_end} motion={motion}: {pos_after_fill} -> {pos_next}",
                )
                view._scroller.stop()

        # 2) Last image shrinks while stationary near end (1/2/3 px): cached _cur_idx must stay synced with current_index()
        for dist_from_end in (1.0, 2.0, 3.0):
            view = self._make_standalone_reader_view(item_count=8, w=600, h=420)
            view._anchoring = True
            old_max = max(0.0, view._total - view._viewport_len())
            view._set_scroll_min_s(old_max - dist_from_end)
            view._was_at_end = view._at_end()
            view._load_visible()
            self.assertEqual(view._cur_idx, 7)

            emitted = []
            view.indexChanged.connect(emitted.append)
            last_item = view._items[-1]
            last_item._reply = object()
            fd = FileData(b"img")
            fd.w = 600
            fd.h = 300
            fd.isAnima = False
            fd.fmt = "jpg"
            view._on_finished(fd, Str.Ok, 7)

            self.assertEqual(view.current_index(), 6)
            self.assertEqual(view._cur_idx, 6, msg=f"stale _cur_idx for dist={dist_from_end}")
            self.assertIn(6, emitted)

        # 3) sync_position must also update _kinetic_pos
        fake = _FakeStripView()
        scroller = ReadNewScroller(fake)
        scroller._kinetic_pos = 100.0
        scroller.sync_position(750.0)
        self.assertEqual(scroller._kinetic_pos, 750.0)
        self.assertEqual(scroller._auto_pos, 750.0)

    def test_single_page_fit_width_reverse_wheel_and_boundary_flip(self):
        class _DummyTool:
            def CloseScrollAndTurn(self):
                pass

        # 1) Long page (600x2400): reversing wheel cancels forward momentum immediately
        view = self._make_standalone_reader_view(item_count=3, w=600, h=420)
        view._mode = ReadMode.Samewight
        for it in view._items:
            it._size = QSize(600, 2400)
            it._size_known = True
        view._relayout_all()

        def _send_wheel(angle_y):
            ev = QWheelEvent(
                QPointF(100, 100),
                QPointF(100, 100),
                QPoint(0, 0),
                QPoint(0, angle_y),
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
                Qt.ScrollPhase.NoScrollPhase,
                False,
            )
            with patch.object(ReadNewGraphics, "qtTool", _DummyTool()):
                QApplication.sendEvent(view.viewport(), ev)
            view._sw_anim._timer.stop()

        with patch.object(view._sw_anim, "_GetRefreshRate", return_value=120.0):
            _send_wheel(-120)
            view._on_sw_anim_tick(1.0 / 120.0)
            pos1 = view._page_scroll
            self.assertGreater(pos1, 0.0)
            # Second forward notch, immediately reversed by a backward notch
            _send_wheel(-120)
            _send_wheel(120)
            view._on_sw_anim_tick(1.0 / 120.0)
            self.assertLess(view._page_scroll, pos1)
            self.assertEqual(view._page, 0)

        # 2) Shorter tall page (600x900): overshooting target mid-page clamps to bottom instead of flipping early
        view2 = self._make_standalone_reader_view(item_count=3, w=600, h=420)
        view2._mode = ReadMode.Samewight
        for it in view2._items:
            it._size = QSize(600, 900)
            it._size_known = True
        view2._relayout_all()
        max_s = view2._page_scroll_max(0)
        self.assertGreater(max_s, 100.0)

        with patch.object(view2._sw_anim, "_GetRefreshRate", return_value=120.0):
            view2._sw_scroll_by(400.0)
            view2._sw_anim._timer.stop()
            view2._on_sw_anim_tick(1.0 / 120.0)
            self.assertEqual(view2._page, 0)
            self.assertLess(view2._page_scroll, max_s - 10.0)

            # Another +400 exceeds max_s while still mid-page -> must NOT flip yet, clamps target to max_s
            view2._sw_scroll_by(400.0)
            view2._sw_anim._timer.stop()
            self.assertEqual(view2._page, 0)
            self.assertAlmostEqual(view2._sw_target, max_s, places=5)

            # Advance to bottom
            for _ in range(200):
                if not view2._sw_anim.isActive():
                    break
                view2._on_sw_anim_tick(1.0 / 120.0)
            self.assertAlmostEqual(view2._page_scroll, max_s, delta=0.6)
            self.assertEqual(view2._page, 0)

            # Now already at bottom -> next forward wheel flips to page 1 top
            view2._sw_scroll_by(400.0)
            self.assertEqual(view2._page, 1)
            self.assertEqual(view2._page_scroll, 0.0)

            # Already at page 1 top -> backward wheel flips back to page 0 bottom
            view2._sw_scroll_by(-400.0)
            self.assertEqual(view2._page, 0)
            self.assertAlmostEqual(view2._page_scroll, max_s, delta=0.6)

    def test_vsync_ticker_small_frequency_mismatch_smooth_without_periodic_spikes(self):
        from component.scroll.vsync_pacer import VsyncTicker

        for nominal_hz, input_hz in ((165.0, 160.0), (240.0, 235.0), (120.0, 119.0)):
            dts = []
            ticker = VsyncTicker(dts.append)
            ticker._active = True
            ticker._usingVsync = True
            base = 20_000_000_000
            ticker._lastNs = base
            count = int(input_hz)
            step_ns = 1_000_000_000.0 / input_hz
            with patch.object(ticker, "_GetRefreshRate", return_value=nominal_hz):
                for i in range(1, count + 1):
                    ticker._OnVsyncTick(base + int(round(i * step_ns)))
            total_ms = sum(dts) * 1000.0
            self.assertAlmostEqual(total_ms, 1000.0, delta=0.5, msg=f"{nominal_hz}/{input_hz}: total={total_ms}")
            # After brief unlock & residual bleed (~12 frames), steady-state steps match exact input interval
            expected_step = 1.0 / input_hz
            steady = dts[15:]
            self.assertTrue(
                all(abs(dt - expected_step) <= 1e-4 for dt in steady),
                msg=f"{nominal_hz}/{input_hz}: periodic spikes remain in steady={steady[:10]}",
            )
            # Even during unlock bleed, no single step jumps by >10% over expected input period
            self.assertLessEqual(
                max(dts),
                expected_step * 1.10,
                msg=f"{nominal_hz}/{input_hz}: max step {max(dts)*1000:.3f}ms too large",
            )

    def test_kinetic_coast_distance_invariant_across_refresh_rates(self):
        # Continuous ReadNewScroller._kinetic_tick
        expected_dist = ReadNewScroller.KINETIC_TAU * (2.0 - ReadNewScroller.KINETIC_STOP)
        for dt_ms in (4.167, 8.333, 16.667, 25.0):
            fake = _FakeStripView(total=10000.0, viewport_len=800.0)
            scroller = ReadNewScroller(fake)
            scroller._vel = 2.0
            scroller._kinetic_pos = 0.0
            scroller._kinetic._active = True
            for _ in range(1000):
                if not scroller._kinetic.isActive():
                    break
                scroller._kinetic_tick(dt_ms / 1000.0)
            self.assertFalse(scroller._kinetic.isActive())
            self.assertAlmostEqual(
                scroller._kinetic_pos,
                expected_dist,
                delta=0.05,
                msg=f"continuous dt={dt_ms}ms coasted {scroller._kinetic_pos} vs {expected_dist}",
            )

        # Single-page fit-width ReadNewGraphics._on_sw_kinetic
        view = self._make_standalone_reader_view(item_count=2, w=600, h=420)
        view._mode = ReadMode.Samewight
        for it in view._items:
            it._size = QSize(600, 4000)
            it._size_known = True
        view._relayout_all()
        for dt_ms in (4.167, 8.333, 16.667, 25.0):
            view._page_scroll = 0.0
            view._sw_vel = 2.0
            view._sw_kinetic._active = True
            for _ in range(1000):
                if not view._sw_kinetic.isActive():
                    break
                view._on_sw_kinetic(dt_ms / 1000.0)
            self.assertFalse(view._sw_kinetic.isActive())
            self.assertAlmostEqual(
                view._page_scroll,
                expected_dist,
                delta=0.05,
                msg=f"samewight dt={dt_ms}ms coasted {view._page_scroll} vs {expected_dist}",
            )

    def test_zero_delta_scroll_end_hidden_spinner_and_125dpi_tail_dedup(self):
        class _DummyTool:
            def CloseScrollAndTurn(self):
                pass

        # 1) Zero-delta ScrollEnd clears _pixel_pos; non-zero ScrollEnd applies delta then clears
        view = self._make_standalone_reader_view(item_count=6, w=600, h=420)
        view._set_scroll_min_s(0.0)
        with patch.object(ReadNewGraphics, "qtTool", _DummyTool()):
            ev_move = QWheelEvent(
                QPointF(100, 100), QPointF(100, 100),
                QPoint(0, -1), QPoint(0, 0),
                Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                Qt.ScrollPhase.ScrollUpdate, False,
            )
            QApplication.sendEvent(view.viewport(), ev_move)
            self.assertIsNotNone(view._scroller._pixel_pos)

            ev_end_zero = QWheelEvent(
                QPointF(100, 100), QPointF(100, 100),
                QPoint(0, 0), QPoint(0, 0),
                Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                Qt.ScrollPhase.ScrollEnd, False,
            )
            QApplication.sendEvent(view.viewport(), ev_end_zero)
            self.assertIsNone(view._scroller._pixel_pos)

            ev_end_delta = QWheelEvent(
                QPointF(100, 100), QPointF(100, 100),
                QPoint(0, -5), QPoint(0, 0),
                Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                Qt.ScrollPhase.ScrollEnd, False,
            )
            before_s = view._scroll_min_s()
            QApplication.sendEvent(view.viewport(), ev_end_delta)
            self.assertGreater(view._scroll_min_s(), before_s)
            self.assertIsNone(view._scroller._pixel_pos)

        # 2) Hidden window must NOT start spin timer even when an item has an active request
        view.hide()
        view._items[5]._reply = object()
        view._items[5]._progress = None
        view._items[0]._reply = object()
        view._items[0]._progress = None
        view._sync_spin_timer()
        self.assertFalse(view._spin_timer.isActive())

        # Showing again with only offscreen item 5 active keeps timer stopped
        view._items[0]._reply = None
        view.show()
        self.assertFalse(view._spin_timer.isActive())

        # Showing with visible item 0 active starts timer
        view._items[0]._reply = object()
        view._sync_spin_timer()
        self.assertTrue(view._spin_timer.isActive())
        view._spin_timer.stop()

        # 3) Software 125% 120Hz scroll_by(401) must have no duplicate 0-physical-pixel final tick
        import math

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

        class _FakeVp:
            def update(self):
                pass

        class _SoftView(QObject):
            def __init__(self):
                super().__init__()
                self._mode = ReadMode.UpDown
                self._opengl = False
                self._sub = 0.0
                self._sub_applied = 0.0
                self._soft_sub_offset = (0.0, 0.0)
                self._total = 4000.0
                self._vp_len = 418.0
                self._bar_obj = _FakeBar(3582)
                self._vp = _FakeVp()

            def _viewport_len(self):
                return self._vp_len

            def _bar(self):
                return self._bar_obj

            def verticalScrollBar(self):
                return self._bar_obj

            def horizontalScrollBar(self):
                return self._bar_obj

            def viewport(self):
                return self._vp

            def devicePixelRatioF(self):
                return 1.25

            def _snap_rest(self):
                pass

            def _s_to_bar(self, s):
                return ReadNewGraphics._s_to_bar(self, s)

            def _scroll_min_s(self):
                return ReadNewGraphics._scroll_min_s(self)

            def _set_scroll_min_s(self, s, snap=False):
                return ReadNewGraphics._set_scroll_min_s(self, s, snap=snap)

        sv = _SoftView()
        sc = ReadNewScroller(sv)
        sc.scroll_by(401.0)
        sc._wheel_ticker._timer.stop()
        phys_seq = [int(round(sv._scroll_min_s() * 1.25))]
        with patch.object(sc._wheel_ticker, "_GetRefreshRate", return_value=120.0):
            for _ in range(300):
                if not sc._wheel_ticker.isActive():
                    break
                sc._wheel_tick(1.0 / 120.0)
                phys_seq.append(int(round(sv._scroll_min_s() * 1.25)))
        deltas = [b - a for a, b in zip(phys_seq, phys_seq[1:])]
        self.assertTrue(all(d >= 1 for d in deltas), msg=f"duplicate 0px frame in deltas={deltas[-10:]}")
        self.assertAlmostEqual(sv._scroll_min_s(), 400.8, delta=0.01)

    def test_vsync_ticker_jittered_small_mismatch_and_ntsc_119_88_no_anomalies(self):
        from component.scroll.vsync_pacer import VsyncTicker

        cases = (
            (120.0, 120.0, 0.10, True),
            (120.0, 119.0, 0.0, False),
            (120.0, 119.0, 0.10, False),
            (165.0, 160.0, 0.0, False),
            (165.0, 160.0, 0.25, False),
            (240.0, 235.0, 0.10, False),
            (120.0, 119.88, 0.0, False),
        )
        for nominal_hz, input_hz, jitter_ms, expect_locked in cases:
            dts = []
            ticker = VsyncTicker(dts.append)
            ticker._active = True
            ticker._usingVsync = True
            base = 30_000_000_000
            ticker._lastNs = base
            mean_period = 1.0 / input_hz
            with patch.object(ticker, "_GetRefreshRate", return_value=nominal_hz):
                for i in range(1, 1201):
                    t_ms = (i * 1000.0 / input_hz) + ((i % 2) * jitter_ms)
                    ticker._OnVsyncTick(base + int(round(t_ms * 1_000_000)))
            steady = dts[15:]
            anomalies = [dt for dt in steady if abs(dt - mean_period) > 0.10 * mean_period]
            self.assertEqual(
                len(anomalies),
                0,
                msg=f"{nominal_hz}/{input_hz} J={jitter_ms}: {len(anomalies)} anomalies, max={max(steady)*1000:.3f}ms",
            )
            if expect_locked:
                self.assertTrue(all(abs(dt - 1.0 / nominal_hz) <= 1e-6 for dt in steady))
            total_ms = sum(dts) * 1000.0
            expected_total_ms = 1200.0 * 1000.0 / input_hz
            self.assertAlmostEqual(
                total_ms,
                expected_total_ms,
                delta=2.0,
                msg=f"{nominal_hz}/{input_hz} J={jitter_ms}: total={total_ms:.2f} vs {expected_total_ms:.2f}",
            )

    def test_dwm_pacer_throttles_repeated_error_logs_and_loop_coalesces(self):
        from component.scroll.vsync_pacer import VsyncTicker

        pacer = DwmVsyncPacer()
        pacer._available = True
        self.addCleanup(pacer.Shutdown)

        def _always_fail(_dt):
            raise RuntimeError("persistent tick error")

        t1 = VsyncTicker(_always_fail)
        t1._active = t1._usingVsync = True
        pacer._subscribers[id(t1)] = lambda t=t1: t

        base = 10_000_000_000
        step = 8_333_333
        logged = []
        with patch.object(t1, "_GetRefreshRate", return_value=120.0), \
             patch("tools.log.Log.Error", side_effect=logged.append):
            # 60 consecutive failures within 0.5s -> logged only once
            for i in range(60):
                pacer._pending = True
                pacer._pendingTickNs = base + i * step
                pacer._DispatchTick()
            self.assertEqual(len(logged), 1)
            # After >=1s, logs again with suppressed count
            pacer._pending = True
            pacer._pendingTickNs = base + 1_100_000_000
            pacer._DispatchTick()
            self.assertEqual(len(logged), 2)
            self.assertIn("suppressed 59", str(logged[1]))

        # Direct _Loop() coalescing test with fake DwmFlush and clock
        pacer2 = DwmVsyncPacer()
        pacer2._available = True
        self.addCleanup(pacer2.Shutdown)
        pacer2._subscribers[1] = lambda: object()
        pacer2._activeEvent.set()
        times = iter([100_000_000, 108_333_333, 116_666_666])
        emitted = []

        class _FakeDwm:
            def __init__(self):
                self.calls = 0

            def DwmFlush(self):
                self.calls += 1
                if self.calls > 3:
                    pacer2._stop = True
                    return 0
                return 0

        pacer2._dwm = _FakeDwm()
        with patch.object(pacer2, "vsyncTick") as mock_sig, \
             patch("component.scroll.vsync_pacer.time.perf_counter_ns", side_effect=lambda: next(times)):
            mock_sig.emit.side_effect = lambda: emitted.append(pacer2._pendingTickNs)
            pacer2._Loop()
        # Only 1 emit while _pending stayed True; _pendingTickNs updated to latest timestamp and 2 ticks coalesced
        self.assertEqual(len(emitted), 1)
        self.assertEqual(pacer2._pendingTickNs, 116_666_666)
        self.assertEqual(pacer2._coalescedTicks, 2)

    def test_on_loaded_unknown_size_does_not_requeue_duplicate_decode(self):
        view = self._make_standalone_reader_view(item_count=4, w=600, h=420)
        view._set_scroll_min_s(0.0)
        # Restore real _decode_visible so _correct_len -> _load_visible exercises decode scheduling
        view._decode_visible = lambda vis=None: ReadNewGraphics._decode_visible(view, vis)

        enqueued = []

        class _FakeTask:
            def AddQImageTask(self, *args, **kwargs):
                enqueued.append((args, kwargs))
                return len(enqueued)

        item = view._items[0]
        fd = FileData(b"rawbytes")
        fd.w = 0
        fd.h = 0
        fd.isAnima = False
        fd.fmt = "jpg"
        item.file_data = fd
        item._size = QSize()
        item._size_known = False
        item._decoding = 1
        item._decode_seq = 1
        item._waifu2x_state = -1

        img = QImage(600, 900, QImage.Format.Format_ARGB32)
        img.fill(QColor("#336699"))

        with patch.object(ReadNewGraphics, "read_task", _FakeTask()):
            view._on_loaded(img, (0, False, view._session_gen, 1))

        self.assertEqual(len(enqueued), 0, msg="duplicate decode task queued during _on_loaded -> _correct_len")
        self.assertTrue(item._size_known)
        self.assertIsNotNone(item.pixmap)
        self.assertIsNone(item._decoding)

    def test_scroll_end_with_delta_clears_edge_overscroll_accumulator(self):
        class _DummyTool:
            def CloseScrollAndTurn(self):
                pass

        view = self._make_standalone_reader_view(item_count=4, w=600, h=420)
        view._set_scroll_min_s(0.0)
        past_start = []
        view.scrolledPastStart.connect(lambda: past_start.append(True))

        with patch.object(ReadNewGraphics, "qtTool", _DummyTool()):
            # Scroll past top by 80px delivered directly on ScrollEnd -> must clear _edge_px_accum
            ev_end_80 = QWheelEvent(
                QPointF(100, 100), QPointF(100, 100),
                QPoint(0, 80), QPoint(0, 0),
                Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                Qt.ScrollPhase.ScrollEnd, False,
            )
            QApplication.sendEvent(view.viewport(), ev_end_80)
            self.assertEqual(view._edge_px_accum, 0.0)
            self.assertEqual(view._edge_start, 0)

            # New gesture within 350ms scrolling past top by 50px must NOT carry previous 80px over 120px threshold
            ev_next_50 = QWheelEvent(
                QPointF(100, 100), QPointF(100, 100),
                QPoint(0, 50), QPoint(0, 0),
                Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                Qt.ScrollPhase.ScrollUpdate, False,
            )
            QApplication.sendEvent(view.viewport(), ev_next_50)
            self.assertAlmostEqual(view._edge_px_accum, -50.0, places=5)
            self.assertEqual(view._edge_start, 0)
            self.assertEqual(past_start, [])

    def test_reader_dpr_change_retriggers_decode_and_checks_noscale_dpr(self):
        view = self._make_standalone_reader_view(item_count=3, w=602, h=422)
        view._set_scroll_min_s(0.0)
        view._decode_visible = lambda vis=None: ReadNewGraphics._decode_visible(view, vis)

        dispatched = []
        cleared = []

        class _FakeTask:
            def AddQImageTask(self, data, radio, toW, toH, model, callBack=None, backParam=None, **kwargs):
                tid = len(dispatched) + 1
                dispatched.append((tid, float(radio), float(toW), float(toH), backParam))
                return tid

            def ClearQImageTaskById(self, tid):
                cleared.append(tid)

        item = view._items[0]
        fd = FileData(b"x" * 2048)
        fd.w = 2400
        fd.h = 3600
        fd.isAnima = False
        fd.fmt = "jpg"
        item.file_data = fd
        item._size = QSize(2400, 3600)
        item._size_known = True
        item._waifu2x_state = -1

        cur_dpr = [1.0]
        view.devicePixelRatioF = lambda: cur_dpr[0]

        with patch.object(ReadNewGraphics, "read_task", _FakeTask()):
            view._update_cross()
            view._start_decode_if_ready(item)
            self.assertEqual(len(dispatched), 1)
            tid1, r1, w1, h1, bp1 = dispatched[0]
            self.assertAlmostEqual(r1, 1.0, places=3)

            # Deliver DPR=1.0 bitmap
            img1 = QImage(int(round(w1)), int(round(h1)), QImage.Format.Format_ARGB32)
            img1.setDevicePixelRatio(1.0)
            img1.fill(QColor("#112233"))
            view._on_loaded(img1, bp1)
            self.assertIsNotNone(item.pixmap)

            # Increase DPR across 1.25 -> 1.5 -> 1.75 -> 2.0 while logical width stays constant
            for next_dpr in (1.25, 1.5, 1.75, 2.0):
                cur_dpr[0] = next_dpr
                view._update_cross()
                view._refresh_decodes()
                # Old pixmap remains as placeholder while re-decoding
                self.assertIsNotNone(item.pixmap)

            self.assertEqual(len(dispatched), 5, msg="each DPR change must dispatch a new decode task")
            self.assertEqual([d[1] for d in dispatched], [1.0, 1.25, 1.5, 1.75, 2.0])
            self.assertGreaterEqual(len(cleared), 3, msg="superseded in-flight decode tasks must be cancelled")

            # Stale late callback from 1.25x must be rejected by decodeSeq
            stale_bp = dispatched[1][4]
            stale_img = QImage(750, 1125, QImage.Format.Format_ARGB32)
            stale_img.setDevicePixelRatio(1.25)
            view._on_loaded(stale_img, stale_bp)
            self.assertAlmostEqual(item.pixmap.devicePixelRatioF(), 1.0, places=3)

            # Latest 2.0x callback is accepted
            latest_bp = dispatched[-1][4]
            hi_img = QImage(int(round(dispatched[-1][2] * 2.0)), int(round(dispatched[-1][3] * 2.0)), QImage.Format.Format_ARGB32)
            hi_img.setDevicePixelRatio(2.0)
            view._on_loaded(hi_img, latest_bp)
            self.assertAlmostEqual(item.pixmap.devicePixelRatioF(), 2.0, places=3)
            self.assertEqual(item.pixmap.width(), int(round(dispatched[-1][2] * 2.0)))

            # No-scale branch (tiny image where _get_decode_to_size returns 0, 0): DPR change syncs pixmap DPR
            item2 = view._items[1]
            fd2 = FileData(b"y" * 256)
            fd2.w = 64
            fd2.h = 64
            fd2.isAnima = False
            fd2.fmt = "png"
            item2.file_data = fd2
            item2._size = QSize(64, 64)
            item2._size_known = True
            item2._waifu2x_state = -1
            cur_dpr[0] = 1.0
            view._start_decode_if_ready(item2)
            bp_tiny = dispatched[-1][4]
            tiny_img = QImage(64, 64, QImage.Format.Format_ARGB32)
            tiny_img.setDevicePixelRatio(1.0)
            view._on_loaded(tiny_img, bp_tiny)
            self.assertAlmostEqual(item2.pixmap.devicePixelRatioF(), 1.0, places=3)
            before_cnt = len(dispatched)
            cur_dpr[0] = 2.0
            view._refresh_decodes()
            self.assertEqual(len(dispatched), before_cnt)
            self.assertAlmostEqual(item2.pixmap.devicePixelRatioF(), 2.0, places=3)

    def test_vsync_ticker_refresh_rate_switch_and_240hz_paired_delay(self):
        # 1) 60 Hz with +2.5ms residual switching to 240 Hz must NOT double the first 240 Hz step
        dts = []
        hz = [60.0]
        ticker = VsyncTicker(lambda dt: dts.append(dt), dtMax=0.05)
        ticker._GetRefreshRate = lambda: hz[0]
        ticker._active = True
        ticker._usingVsync = True
        t_ns = 1_000_000_000
        ticker._OnVsyncTick(t_ns)
        for i in range(4):
            t_ns += round(1e9 / 60.0)
            ticker._OnVsyncTick(t_ns)
        # Step 5: +2.5 ms jitter at 60 Hz -> snapped with +2.5 ms residual
        t_ns += round(1e9 / 60.0 + 2.5e6)
        ticker._OnVsyncTick(t_ns)
        # Switch nominal + input to 240 Hz
        hz[0] = 240.0
        dts_240 = []
        for _ in range(30):
            t_ns += round(1e9 / 240.0)
            prev_len = len(dts)
            ticker._OnVsyncTick(t_ns)
            dts_240.append(dts[prev_len])
        period_240 = 1.0 / 240.0
        self.assertLessEqual(
            max(dts_240),
            period_240 * 1.06,
            msg=f"first 240Hz step inflated after 60->240Hz switch: {dts_240[:6]}",
        )
        self.assertGreaterEqual(min(dts_240), period_240 * 0.94)
        # Long pause still respects dtMax cap and clears residual
        t_ns += 120_000_000
        ticker._OnVsyncTick(t_ns)
        self.assertAlmostEqual(dts[-1], 0.05, places=6)
        self.assertAlmostEqual(ticker._carryResidual, 0.0, places=9)

        # 2) 240 Hz paired delay sequence [+0.35, +0.70, +0.35, 0...] ms must NOT amplify >10%
        dts2 = []
        ticker2 = VsyncTicker(lambda dt: dts2.append(dt), dtMax=0.05)
        ticker2._GetRefreshRate = lambda: 240.0
        ticker2._active = True
        ticker2._usingVsync = True
        base_ns = 2_000_000_000
        ticker2._lastNs = base_ns
        ticker2._lastPeriod = 1.0 / 240.0
        pattern = [0.35, 0.70, 0.35] + [0.0] * 17
        for i in range(1, 1201):
            offset_ms = pattern[(i - 1) % 20]
            ts_ns = base_ns + round((i * 1000.0 / 240.0 + offset_ms) * 1_000_000.0)
            ticker2._OnVsyncTick(ts_ns)
        over_10pct = [dt for dt in dts2[15:] if abs(dt - period_240) / period_240 > 0.10]
        self.assertEqual(
            len(over_10pct),
            0,
            msg=f"240Hz paired delay amplified {len(over_10pct)} steps >10% (max={max(dts2[15:])*1000:.3f}ms)",
        )
        expected_total = 1200.0 / 240.0
        self.assertLess(abs(sum(dts2) - expected_total), 0.001)

    def test_touchpad_pixel_scroll_skips_redundant_rest_snaps(self):
        class _DummyTool:
            def CloseScrollAndTurn(self):
                pass

        view = self._make_standalone_reader_view(item_count=8, w=602, h=422)
        dpr = max(1.0, float(view.devicePixelRatioF() or 1.0))
        view._set_scroll_min_s(1.0 / dpr)

        snap_calls = [0]
        orig_snap = view._snap_rest

        def _count_snap():
            snap_calls[0] += 1
            return orig_snap()

        with patch.object(ReadNewGraphics, "qtTool", _DummyTool()), \
             patch.object(view, "_snap_rest", side_effect=_count_snap):
            for _ in range(120):
                ev = QWheelEvent(
                    QPointF(100, 100), QPointF(100, 100),
                    QPoint(0, -1), QPoint(0, 0),
                    Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                    Qt.ScrollPhase.ScrollUpdate, False,
                )
                QApplication.sendEvent(view.viewport(), ev)
            self.assertEqual(snap_calls[0], 0, msg="active pixel gesture must not call _snap_rest on every event")

            # Final ScrollEnd triggers rest snap once
            ev_end = QWheelEvent(
                QPointF(100, 100), QPointF(100, 100),
                QPoint(0, 0), QPoint(0, 0),
                Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                Qt.ScrollPhase.ScrollEnd, False,
            )
            QApplication.sendEvent(view.viewport(), ev_end)
            self.assertEqual(snap_calls[0], 1)

    def test_samewight_auto_page_shows_tail_stops_on_hide_and_dedups_tail(self):
        class _DummyTool:
            def __init__(self):
                self.closed = 0

            def CloseScrollAndTurn(self):
                self.closed += 1

        # 1) Auto page turn in Samewight must display every page's tail before flipping
        for img_h in (720, 900, 1100, 1200):
            view = self._make_standalone_reader_view(item_count=3, w=600, h=420)
            view.set_mode(ReadMode.Samewight.value, isForce=True)
            for it in view._items:
                it._size = QSize(600, img_h)
                it._size_known = True
            view._show_page(0, 0)
            QApplication.processEvents()
            axis_len = view._page_axis_len()
            max_s = view._page_scroll_max(0)
            extent = view._page_scroll_extent(0)

            seen_intervals = [(view._page_scroll, view._page_scroll + axis_len)]
            tool = _DummyTool()
            with patch.object(ReadNewGraphics, "qtTool", tool):
                for _ in range(10):
                    view._on_page_auto()
                    if view._page > 0:
                        break
                    seen_intervals.append((view._page_scroll, view._page_scroll + axis_len))

            self.assertEqual(view._page, 1, msg=f"failed to advance to next page for 600x{img_h}")
            self.assertAlmostEqual(seen_intervals[-1][0], max_s, delta=0.5, msg=f"skipped tail for 600x{img_h}")
            # Verify union of visible intervals covers [0, extent] continuously
            seen_intervals.sort()
            covered_end = 0.0
            for lo, hi in seen_intervals:
                self.assertLessEqual(lo, covered_end + 0.5)
                covered_end = max(covered_end, hi)
            self.assertGreaterEqual(covered_end, extent - 0.5)
            view._stop_page_auto()

        # 2) hideEvent must stop page-mode auto timer for both Samewight and normal single-page modes
        for mode in (ReadMode.Samewight, ReadMode.LeftRight):
            view = self._make_standalone_reader_view(item_count=3, w=600, h=420)
            view.set_mode(mode.value, isForce=True)
            view._show_page(0, 0)
            view.set_auto_scroll(0.3)
            self.assertTrue(view.is_auto)
            self.assertTrue(view._page_auto_timer.isActive())
            view.hide()
            QApplication.processEvents()
            self.assertFalse(view.is_auto, msg=f"page auto remained active after hide in {mode}")
            self.assertFalse(view._page_auto_timer.isActive())

        # 3) Samewight tail step at 125% DPR, 120 Hz, 401 px must not repeat final physical offset
        view_sw = self._make_standalone_reader_view(item_count=2, w=441, h=211)
        view_sw.set_mode(ReadMode.Samewight.value, isForce=True)
        view_sw._items[0]._size = QSize(600, 1800)
        view_sw._items[0]._size_known = True
        view_sw._show_page(0, 0)
        view_sw.devicePixelRatioF = lambda: 1.25
        view_sw._sw_anim._GetRefreshRate = lambda: 120.0
        view_sw._sw_anim._timer.stop()
        view_sw._sw_animate_to(401.0)
        view_sw._sw_anim._timer.stop()
        phys_positions = []
        for _ in range(300):
            if not view_sw._sw_anim.isActive():
                break
            view_sw._on_sw_anim_tick(1.0 / 120.0)
            phys_positions.append(round(-view_sw._items[0].pos().y() * 1.25))
        self.assertGreaterEqual(len(phys_positions), 2)
        self.assertNotEqual(
            phys_positions[-1],
            phys_positions[-2],
            msg=f"Samewight repeated final physical offset: tail={phys_positions[-5:]}",
        )

    def test_drag_owns_position_until_release(self):
        for mode in (ReadMode.UpDown, ReadMode.Samewight):
            view = self._make_standalone_reader_view()
            view._mode = mode
            for item in view._items:
                item._size = QSize(600, 1800)
                item._size_known = True
            if mode == ReadMode.Samewight:
                view._show_page(0, 0)
            else:
                view._relayout_all()
                view._set_scroll_min_s(0)
            QApplication.processEvents()
            with patch.object(ReadNewGraphics, "qtTool") as tool, patch.object(ReadNewGraphics, "frame") as frame:
                frame.helpLabel.isHidden.return_value = True
                tool.IsStartScrollAndTurn.return_value = False
                for kind, y in ((QEvent.MouseButtonPress, 360), (QEvent.MouseMove, 300),
                                (QEvent.MouseMove, 240), (QEvent.MouseButtonRelease, 240)):
                    pos = QPointF(50, y)
                    if kind == QEvent.MouseButtonRelease:
                        for px, angle in ((0, 120), (60, 0)):
                            view.wheelEvent(QWheelEvent(pos, pos, QPoint(0, px), QPoint(0, angle),
                                                        Qt.LeftButton, Qt.NoModifier, Qt.NoScrollPhase, False))
                            self.assertFalse(view._scroller._wheel_ticker.isActive() or view._sw_anim.isActive())
                            offset = view._page_scroll if mode == ReadMode.Samewight else view._scroll_min_s()
                            self.assertAlmostEqual(offset, 120, delta=1)
                    event = QMouseEvent(kind, pos, pos, Qt.NoButton if kind == QEvent.MouseMove else Qt.LeftButton,
                                        Qt.NoButton if kind == QEvent.MouseButtonRelease else Qt.LeftButton, Qt.NoModifier)
                    QApplication.sendEvent(view.viewport(), event)
                    if kind != QEvent.MouseButtonRelease:
                        _wait(15)
                kinetic = view._sw_kinetic if mode == ReadMode.Samewight else view._scroller._kinetic
                self.assertTrue(kinetic.isActive())
                kinetic.stop()

    def test_page_swipe_ignores_tail_but_allows_independent_edge_gestures(self):
        view = self._make_standalone_reader_view(item_count=2)
        view.set_mode(ReadMode.LeftRight.value, isForce=True)
        view._page_anim_enabled = False
        view._show_page(0, 0)
        view._edge_scroll_trigger = 3
        pos = QPointF(30, 30)

        def send(delta, phase):
            view.wheelEvent(QWheelEvent(pos, pos, QPoint(0, delta), QPoint(),
                                        Qt.NoButton, Qt.NoModifier, phase, False))

        with patch.object(ReadNewGraphics, "qtTool") as tool:
            for delta, page, change in ((-60, 1, tool.OpenNextEps), (60, 0, tool.OpenLastEps)):
                send(delta, Qt.ScrollBegin)
                send(delta, Qt.ScrollUpdate)
                for _ in range(3):
                    send(delta, Qt.ScrollMomentum)
                send(delta, Qt.ScrollEnd)
                self.assertEqual(view._page, page)
                change.assert_not_called()
                for _ in range(3):
                    send(delta, Qt.ScrollBegin)
                    send(0, Qt.ScrollEnd)
                change.assert_called_once()

    def test_samewight_pixel_gesture_and_drag_respect_page_bounds(self):
        class _DummyTool:
            def IsStartScrollAndTurn(self):
                return False

            def CloseScrollAndTurn(self):
                pass

        def _send_px(view, dy, phase):
            pos = QPointF(30, 30)
            ev = QWheelEvent(
                pos, pos, QPoint(0, dy), QPoint(0, 0),
                Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                phase, False,
            )
            QApplication.sendEvent(view.viewport(), ev)
            QApplication.processEvents()

        # 1) Short images (600x400): 7x1px gesture must NOT jump 0->7; >=60px flips ONCE and ignores momentum
        view = self._make_standalone_reader_view(item_count=8, w=600, h=420)
        view.set_mode(ReadMode.Samewight.value, isForce=True)
        for it in view._items:
            it._size = QSize(600, 400)
            it._size_known = True
        view._show_page(0, 0)
        QApplication.processEvents()

        with patch.object(ReadNewGraphics, "qtTool", _DummyTool()):
            for i in range(7):
                _send_px(view, -1, Qt.ScrollPhase.ScrollBegin if i == 0 else Qt.ScrollPhase.ScrollUpdate)
            _send_px(view, 0, Qt.ScrollPhase.ScrollEnd)
            self.assertEqual(view._page, 0)

            # Single swipe pushing 90px + 120px momentum flips at most ONCE (0 -> 1)
            _send_px(view, -30, Qt.ScrollPhase.ScrollBegin)
            self.assertEqual(view._page, 0)
            _send_px(view, -35, Qt.ScrollPhase.ScrollUpdate)
            self.assertEqual(view._page, 1)
            _send_px(view, -80, Qt.ScrollPhase.ScrollUpdate)
            _send_px(view, -120, Qt.ScrollPhase.ScrollMomentum)
            self.assertEqual(view._page, 1, msg="trailing updates/momentum flipped extra pages")
            _send_px(view, 0, Qt.ScrollPhase.ScrollEnd)

            # Backward at top of page 1: 7x1px stays on page 1; >=60px flips once back to page 0
            for i in range(7):
                _send_px(view, 1, Qt.ScrollPhase.ScrollBegin if i == 0 else Qt.ScrollPhase.ScrollUpdate)
            _send_px(view, 0, Qt.ScrollPhase.ScrollEnd)
            self.assertEqual(view._page, 1)
            _send_px(view, 65, Qt.ScrollPhase.ScrollBegin)
            _send_px(view, 80, Qt.ScrollPhase.ScrollMomentum)
            _send_px(view, 0, Qt.ScrollPhase.ScrollEnd)
            self.assertEqual(view._page, 0)

        # 2) Long images (600x720 & 600x900): 4x80px and 6x80px must clamp to tail instead of skipping it
        for img_h, count in ((720, 4), (900, 6)):
            v2 = self._make_standalone_reader_view(item_count=4, w=600, h=420)
            v2.set_mode(ReadMode.Samewight.value, isForce=True)
            for it in v2._items:
                it._size = QSize(600, img_h)
                it._size_known = True
            v2._show_page(0, 0)
            QApplication.processEvents()
            max_s = v2._page_scroll_max(0)

            with patch.object(ReadNewGraphics, "qtTool", _DummyTool()):
                for i in range(count):
                    _send_px(v2, -80, Qt.ScrollPhase.ScrollBegin if i == 0 else Qt.ScrollPhase.ScrollUpdate)
                # Momentum after reaching bottom must not flip page
                _send_px(v2, -100, Qt.ScrollPhase.ScrollMomentum)
                _send_px(v2, 0, Qt.ScrollPhase.ScrollEnd)
                self.assertEqual(v2._page, 0, msg=f"pixel gesture skipped tail of 600x{img_h}")
                self.assertAlmostEqual(v2._page_scroll, max_s, delta=0.5)

                # New gesture while already at bottom flips cleanly to page 1
                _send_px(v2, -65, Qt.ScrollPhase.ScrollBegin)
                _send_px(v2, 0, Qt.ScrollPhase.ScrollEnd)
                self.assertEqual(v2._page, 1)
                self.assertAlmostEqual(v2._page_scroll, 0.0, delta=0.5)

                # Top reverse from mid-page clamps to 0.0 first without flipping back
                v2._page_scroll = 50.0
                v2._place_page(1, 0.0)
                _send_px(v2, 80, Qt.ScrollPhase.ScrollBegin)
                _send_px(v2, 0, Qt.ScrollPhase.ScrollEnd)
                self.assertEqual(v2._page, 1)
                self.assertAlmostEqual(v2._page_scroll, 0.0, delta=0.5)

        # 3) Mouse drag in Samewight respects page bounds and flips at most once per drag without kinetic slide
        v3 = self._make_standalone_reader_view(item_count=4, w=600, h=420)
        v3.set_mode(ReadMode.Samewight.value, isForce=True)
        for it in v3._items:
            it._size = QSize(600, 720)
            it._size_known = True
        v3._show_page(0, 0)
        v3._scene.removeEventFilter(v3)
        QApplication.processEvents()
        max_s3 = v3._page_scroll_max(0)

        with patch.object(ReadNewGraphics, "qtTool", _DummyTool()):
            vp = v3.viewport()
            QApplication.sendEvent(vp, QMouseEvent(
                QEvent.Type.MouseButtonPress, QPointF(100, 350), QPointF(100, 350),
                Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
            ))
            # Drag up 320px (> max_s=299.6): clamps to tail on page 0
            QApplication.sendEvent(vp, QMouseEvent(
                QEvent.Type.MouseMove, QPointF(100, 30), QPointF(100, 30),
                Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
            ))
            self.assertEqual(v3._page, 0)
            self.assertAlmostEqual(v3._page_scroll, max_s3, delta=0.5)
            # Continue dragging another 70px past bottom -> flips ONCE to page 1
            QApplication.sendEvent(vp, QMouseEvent(
                QEvent.Type.MouseMove, QPointF(100, -40), QPointF(100, -40),
                Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
            ))
            self.assertEqual(v3._page, 1)
            # Further drag within same press must not skip page 2
            QApplication.sendEvent(vp, QMouseEvent(
                QEvent.Type.MouseMove, QPointF(100, -140), QPointF(100, -140),
                Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
            ))
            self.assertEqual(v3._page, 1)
            QApplication.sendEvent(vp, QMouseEvent(
                QEvent.Type.MouseButtonRelease, QPointF(100, -140), QPointF(100, -140),
                Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
            ))
            self.assertFalse(v3._sw_kinetic.isActive())

    def test_offscreen_item_reentry_redecodes_after_resize_or_dpr_change(self):
        for kind in ("loaded", "inflight"):
            for change_kind in ("resize", "dpr"):
                view = self._make_standalone_reader_view(item_count=8, w=602, h=422)
                view._set_scroll_min_s(0.0)
                view._refresh_index()
                view._decode_visible = lambda vis=None: ReadNewGraphics._decode_visible(view, vis)

                requests = []
                cancelled = []

                class _FakeTask:
                    def AddQImageTask(self, data, radio, toW, toH, model, callBack=None, backParam=None, **kwargs):
                        tid = len(requests) + 1
                        requests.append((tid, float(radio), float(toW), float(toH), backParam))
                        return tid

                    def ClearQImageTaskById(self, tid):
                        cancelled.append(tid)

                cur_dpr = [1.0]
                view.devicePixelRatioF = lambda: cur_dpr[0]

                item = view._items[0]
                item.file_data = FileData(b"fixture", (2400, 3600, "jpg", False))
                item._size = QSize(2400, 3600)
                item._size_known = True
                item._waifu2x_state = -1

                with patch.object(ReadNewGraphics, "read_task", _FakeTask()):
                    view._update_cross()
                    view._start_decode_if_ready(item)
                    self.assertEqual(len(requests), 1)
                    orig_bp = requests[0][4]
                    old_img = QImage(600, 900, QImage.Format.Format_ARGB32)
                    old_img.setDevicePixelRatio(1.0)
                    old_img.fill(QColor("#224466"))
                    if kind == "loaded":
                        view._on_loaded(old_img, orig_bp)
                        self.assertIsNotNone(item.pixmap)

                    # Scroll far away so item 0 leaves pre-decode window
                    view._set_scroll_min_s(view._items[7]._s)
                    QApplication.processEvents()
                    self.assertNotIn(0, view.visible_indices())

                    # Change window size or DPR while item 0 is offscreen, then flush _refresh_decodes
                    if change_kind == "resize":
                        view.resize(802, 422)
                        QApplication.processEvents()
                    else:
                        cur_dpr[0] = 2.0
                    view._update_cross()
                    view._refresh_decodes()
                    self.assertEqual(len(requests), 1, msg="item 0 was offscreen during change")

                    # Scroll back to item 0 -> _load_visible must detect stale target and re-dispatch once
                    view._set_scroll_min_s(0.0)
                    view._load_visible()
                    self.assertEqual(
                        len(requests),
                        2,
                        msg=f"re-entry failed to re-decode for kind={kind}, change={change_kind}",
                    )
                    if kind == "inflight":
                        self.assertIn(1, cancelled)
                        # Late callback from cancelled task #1 must be rejected by decodeSeq
                        view._on_loaded(old_img, orig_bp)
                        self.assertIsNone(item.pixmap)
                    else:
                        # Old pixmap stays as placeholder while new decode is in flight
                        self.assertIsNotNone(item.pixmap)

                    # Second _load_visible and explicit _refresh_decodes must NOT duplicate the request
                    view._load_visible()
                    view._refresh_decodes()
                    self.assertEqual(len(requests), 2)

    def test_samewight_post_flip_gesture_does_not_switch_chapter_but_independent_overscroll_does(self):
        class _DummyTool:
            def __init__(self):
                self.chapter_requests = []

            def CloseScrollAndTurn(self):
                pass

            def OpenNextEps(self):
                self.chapter_requests.append("next")

            def OpenLastEps(self):
                self.chapter_requests.append("previous")

        def _send_px(view, delta, phase):
            pos = QPointF(30, 30)
            ev = QWheelEvent(
                pos, pos, QPoint(0, -delta), QPoint(0, 0),
                Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                phase, False,
            )
            QApplication.sendEvent(view.viewport(), ev)
            QApplication.processEvents()

        unhandled = []
        orig_excepthook = sys.excepthook

        def _capture_exc(exc_type, exc_value, exc_tb):
            unhandled.append((exc_type, exc_value))

        sys.excepthook = _capture_exc
        try:
            # 1) Flipping 0 -> 1 (last page): trailing ScrollMomentum, ScrollUpdate, or ScrollEnd-with-delta
            #    within the same gesture must NOT trigger scrolledPastEnd
            for trail_phase in (Qt.ScrollPhase.ScrollMomentum, Qt.ScrollPhase.ScrollUpdate):
                view = self._make_standalone_reader_view(item_count=2, w=600, h=420)
                view.set_mode(ReadMode.Samewight.value, isForce=True)
                for it in view._items:
                    it._size = QSize(600, 400)
                    it._size_known = True
                view._show_page(0, 0)
                QApplication.processEvents()

                tool = _DummyTool()
                past_end = []
                past_start = []
                view.scrolledPastEnd.connect(lambda: past_end.append(True))
                view.scrolledPastStart.connect(lambda: past_start.append(True))

                with patch.object(ReadNewGraphics, "qtTool", tool):
                    _send_px(view, 60, Qt.ScrollPhase.ScrollBegin)
                    self.assertEqual(view._page, 1)
                    self.assertTrue(view._sw_gesture_flipped)
                    for _ in range(3):
                        _send_px(view, 120, trail_phase)
                    _send_px(view, 120, Qt.ScrollPhase.ScrollEnd)
                    self.assertEqual(past_end, [], msg=f"post-flip {trail_phase} wrongly triggered chapter switch")
                    self.assertEqual(tool.chapter_requests, [])
                    self.assertFalse(view._sw_gesture_flipped)

                    # Momentum while already at last page must NOT trigger chapter switch
                    for _ in range(4):
                        _send_px(view, 120, Qt.ScrollPhase.ScrollMomentum)
                    self.assertEqual(past_end, [], msg="ScrollMomentum at edge wrongly triggered chapter switch")
                    self.assertEqual(tool.chapter_requests, [])

                    # Independent new active gestures starting at last page DO trigger scrolledPastEnd -> OpenNextEps
                    for _ in range(view._edge_scroll_trigger):
                        _send_px(view, 120, Qt.ScrollPhase.ScrollBegin)
                        _send_px(view, 0, Qt.ScrollPhase.ScrollEnd)
                    self.assertEqual(len(past_end), 1)
                    self.assertEqual(tool.chapter_requests, ["next"])

                    # 2) Reverse flip 1 -> 0 (first page): trailing backward updates/momentum must NOT trigger scrolledPastStart
                    _send_px(view, -60, Qt.ScrollPhase.ScrollBegin)
                    self.assertEqual(view._page, 0)
                    self.assertTrue(view._sw_gesture_flipped)
                    for _ in range(3):
                        _send_px(view, -120, trail_phase)
                    _send_px(view, 0, Qt.ScrollPhase.ScrollEnd)
                    self.assertEqual(past_start, [], msg=f"reverse post-flip {trail_phase} wrongly triggered prev chapter")
                    self.assertEqual(tool.chapter_requests, ["next"])

                    # Independent backward gestures starting at first page DO trigger scrolledPastStart -> OpenLastEps
                    for _ in range(view._edge_scroll_trigger):
                        _send_px(view, -120, Qt.ScrollPhase.ScrollBegin)
                        _send_px(view, 0, Qt.ScrollPhase.ScrollEnd)
                    self.assertEqual(len(past_start), 1)
                    self.assertEqual(tool.chapter_requests, ["next", "previous"])

            # 3) NoScrollPhase flip lock blocks immediate overscroll, and resets after >260ms timeout
            v_np = self._make_standalone_reader_view(item_count=2, w=600, h=420)
            v_np.set_mode(ReadMode.Samewight.value, isForce=True)
            for it in v_np._items:
                it._size = QSize(600, 400)
                it._size_known = True
            v_np._show_page(0, 0)
            QApplication.processEvents()
            tool_np = _DummyTool()
            np_end = []
            v_np.scrolledPastEnd.connect(lambda: np_end.append(True))

            with patch.object(ReadNewGraphics, "qtTool", tool_np):
                _send_px(v_np, 60, Qt.ScrollPhase.NoScrollPhase)
                self.assertEqual(v_np._page, 1)
                for _ in range(3):
                    _send_px(v_np, 120, Qt.ScrollPhase.NoScrollPhase)
                self.assertEqual(np_end, [], msg="NoScrollPhase post-flip burst wrongly triggered chapter switch")
                self.assertEqual(tool_np.chapter_requests, [])

                _wait(280)
                for _ in range(v_np._edge_scroll_trigger):
                    _send_px(v_np, 120, Qt.ScrollPhase.NoScrollPhase)
                self.assertEqual(len(np_end), 1)
                self.assertEqual(tool_np.chapter_requests, ["next"])
        finally:
            sys.excepthook = orig_excepthook
        self.assertEqual(unhandled, [], msg=f"unhandled Qt slot exceptions: {unhandled}")

    def test_continuous_resize_debounces_visible_redecodes_without_blocking_new_or_reentry(self):
        view = self._make_standalone_reader_view(item_count=8, w=602, h=422)
        view._set_scroll_min_s(0.0)
        view._refresh_index()
        view._decode_visible = lambda vis=None: ReadNewGraphics._decode_visible(view, vis)

        requests = []
        cancelled = []

        class _FakeTask:
            def AddQImageTask(self, data, radio, toW, toH, model, callBack=None, backParam=None, **kwargs):
                tid = len(requests) + 1
                requests.append((tid, float(radio), float(toW), float(toH), backParam))
                return tid

            def ClearQImageTaskById(self, tid):
                cancelled.append(tid)

        with patch.object(ReadNewGraphics, "read_task", _FakeTask()):
            # Pre-load 5 images with existing bitmaps; keep item 5 undecoded (no pixmap)
            for it in view._items[:5]:
                it.file_data = FileData(b"fixture", (2400, 3600, "jpg", False))
                it._size = QSize(2400, 3600)
                it._size_known = True
                it._waifu2x_state = -1
                view._start_decode_if_ready(it)
                img = QImage(600, 900, QImage.Format.Format_ARGB32)
                img.fill(QColor("#113355"))
                view._on_loaded(img, requests[-1][4])

            _wait(220)
            initial = len(requests)
            self.assertEqual(initial, 5)
            self.assertEqual(cancelled, [])

            # 1) Continuous 20-step resize from 602 -> 802 (idle existing bitmaps): must defer re-decodes
            for i in range(1, 21):
                view.resize(602 + 200 * i // 20, 422)
                QApplication.processEvents()
            immediate = len(requests) - initial
            self.assertEqual(immediate, 0, msg="continuous resize must debounce visible placeholder re-decodes")
            self.assertEqual(cancelled, [], msg="continuous resize must not churn/cancel tasks on every step")

            # While debounce timer is still active, an item with NO placeholder pixmap still decodes immediately
            new_it = view._items[5]
            new_it.file_data = FileData(b"newfixture", (2400, 3600, "jpg", False))
            new_it._size = QSize(2400, 3600)
            new_it._size_known = True
            new_it._waifu2x_state = -1
            self.assertTrue(view._decode_refresh.isActive())
            view._start_decode_if_ready(new_it)
            self.assertEqual(len(requests) - initial, 1, msg="item without placeholder must decode immediately")

            # After 180ms debounce settles, only the 5 stale visible items re-decode once (0 cancellations)
            _wait(230)
            self.assertEqual(len(requests) - initial, 6)
            self.assertEqual(cancelled, [])

            # 2) Second continuous 20-step resize while the previous 5 re-decode tasks are STILL IN FLIGHT
            #    (and item 5's first decode is also in flight): must defer until settled, then cancel/re-submit ONCE!
            before_second_req = len(requests)
            before_second_cancel = len(cancelled)
            for i in range(1, 21):
                view.resize(802 + 200 * i // 20, 422)
                QApplication.processEvents()
            self.assertEqual(
                len(requests) - before_second_req,
                0,
                msg="in-flight decode tasks must not churn/re-dispatch on every resize step",
            )
            self.assertEqual(
                len(cancelled) - before_second_cancel,
                0,
                msg="in-flight decode tasks must not be cancelled on every resize step",
            )
            _wait(230)
            # Only the 5 items in the active decode window [0..4] are refreshed & cancelled once each
            self.assertEqual(len(requests) - before_second_req, 5)
            self.assertEqual(len(cancelled) - before_second_cancel, 5)

    def test_ctrl_wheel_zoom_burst_debounces_first_step_and_inflight(self):
        class _DummyTool:
            def CloseScrollAndTurn(self):
                pass

        view = self._make_standalone_reader_view(item_count=8, w=602, h=422)
        try:
            view.zoomChanged.disconnect(view.after_zoom_change)
        except Exception:
            pass
        view.after_zoom_change = lambda z: None
        view._set_scroll_min_s(0.0)
        view._refresh_index()
        view._decode_visible = lambda vis=None: ReadNewGraphics._decode_visible(view, vis)

        requests = []
        cancelled = []

        class _FakeTask:
            def AddQImageTask(self, data, radio, toW, toH, model, callBack=None, backParam=None, **kwargs):
                tid = len(requests) + 1
                requests.append((tid, float(radio), float(toW), float(toH), backParam))
                return tid

            def ClearQImageTaskById(self, tid):
                cancelled.append(tid)

        def _send_ctrl_wheel(delta_y=120):
            pos = QPointF(300.0, 210.0)
            ev = QWheelEvent(
                pos,
                pos,
                QPoint(),
                QPoint(0, delta_y),
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.ControlModifier,
                Qt.ScrollPhase.NoScrollPhase,
                False,
            )
            QApplication.sendEvent(view.viewport(), ev)
            QApplication.processEvents()

        with patch.object(ReadNewGraphics, "read_task", _FakeTask()), \
             patch.object(ReadNewGraphics, "qtTool", _DummyTool()):
            for it in view._items[:5]:
                it.file_data = FileData(b"fixture", (2400, 3600, "jpg", False))
                it._size = QSize(2400, 3600)
                it._size_known = True
                it._waifu2x_state = -1
                view._start_decode_if_ready(it)
                img = QImage(600, 900, QImage.Format.Format_ARGB32)
                img.fill(QColor("#224466"))
                view._on_loaded(img, requests[-1][4])

            _wait(220)
            initial = len(requests)
            self.assertEqual(initial, 5)
            self.assertEqual(cancelled, [])

            # 1) 5 consecutive Ctrl+wheel zoom-in steps: even step 1 must NOT submit intermediate sizes
            for step in range(5):
                _send_ctrl_wheel(120)
                if step == 0:
                    self.assertEqual(
                        len(requests) - initial,
                        0,
                        msg="first Ctrl+wheel step must not submit intermediate decode requests",
                    )
            self.assertEqual(len(requests) - initial, 0)
            self.assertEqual(cancelled, [])

            _wait(230)
            new_reqs = requests[initial:]
            self.assertEqual(len(new_reqs), 5)
            self.assertEqual(cancelled, [])
            widths = {round(r[2]) for r in new_reqs}
            self.assertEqual(len(widths), 1, msg=f"only final zoom width should be submitted, got {widths}")

            # 2) While those 5 zoom re-decodes are STILL IN FLIGHT, zoom out 3 steps: defer until settled
            before_out_req = len(requests)
            before_out_cancel = len(cancelled)
            for _ in range(3):
                _send_ctrl_wheel(-120)
            self.assertEqual(len(requests) - before_out_req, 0)
            self.assertEqual(len(cancelled) - before_out_cancel, 0)

            _wait(230)
            self.assertEqual(len(requests) - before_out_req, 5)
            self.assertEqual(len(cancelled) - before_out_cancel, 5)

    def test_software_viewport_opaque_and_draw_background_parity(self):
        from PySide6.QtWidgets import QGraphicsView

        class _RefItem(ReadNewGraphicsItem):
            def _draw_padded_pixmap(self, painter, pm, sr, rect):
                # 强制对照组走基类平滑矩形绘制，不共享新增的 exact_1to1 快路径
                saved = getattr(self, "_paint_view_dpr", None)
                self._paint_view_dpr = -1.0
                try:
                    super()._draw_padded_pixmap(painter, pm, sr, rect)
                finally:
                    self._paint_view_dpr = saved

        class _RefView(ReadNewGraphics):
            def drawBackground(self, painter, rect):
                QGraphicsView.drawBackground(self, painter, rect)

        dpr = float(QApplication.primaryScreen().devicePixelRatio() or 1.0)
        view = self._make_standalone_reader_view(item_count=5, w=360, h=280)
        vp = view.viewport()
        self.assertTrue(vp.testAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent))
        self.assertFalse(vp.autoFillBackground())

        ref = _RefView()

        def _cleanup_ref():
            try:
                ref._scroller.stop()
                ref._spin_timer.stop()
                ref._sw_anim.stop()
                ref._sw_kinetic.stop()
                ref._page_anim.stop()
                ref._decode_refresh.stop()
                ref._anim_refetch.stop()
                ref._page_auto_timer.stop()
                ref._scene.removeEventFilter(ref)
                ref._scene.clear()
                ref._items = []
                ref.close()
                ref.deleteLater()
            except Exception:
                pass
            QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            QApplication.processEvents()

        self.addCleanup(_cleanup_ref)
        ref._download_around_current = lambda: None
        ref._waifu2x_around_current = lambda: None
        ref._decode_visible = lambda vis=None: None
        ref._maybe_decode = lambda item: None
        ref.update_tool_label = lambda idx: None
        try:
            ref.indexChanged.disconnect(ref.after_index_change)
        except Exception:
            pass
        ref.after_index_change = lambda idx: None
        ref._mode = ReadMode.UpDown
        ref._first_show = False
        ref.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.FullViewportUpdate)
        ref.resize(360, 280)
        ref.show()
        ref._update_cross()
        ref._items = [_RefItem(i) for i in range(5)]
        for it in ref._items:
            it._def_aspect = 1.5
            ref._scene.addItem(it)
        ref._relayout_all()

        for v in (view, ref):
            for idx, it in enumerate(v._items):
                pw, ph = max(1, round(it._w * dpr)), max(1, round(it._h * dpr))
                if idx == 1:
                    im = QImage(pw, ph, QImage.Format.Format_ARGB32_Premultiplied)
                    im.fill(QColor(120, 40, 200, 128))
                else:
                    # 使用逐物理行条纹图而非纯色图，确保能捕获 1:1 快路径与平滑路径间的任何半像素/行跳差异
                    im = QImage(pw, ph, QImage.Format.Format_RGB32)
                    p = QPainter(im)
                    for row_y in range(ph):
                        p.fillRect(0, row_y, pw, 1, QColor((idx * ph + row_y) % 251, (row_y * 7) % 255, 160))
                    p.end()
                pm = QPixmap.fromImage(im)
                pm.setDevicePixelRatio(dpr)
                it.pixmap = pm
                it.update()

        for s in (0.0, 1.0 / dpr, 120.0, 120.0 + 1.0 / dpr, 460.0):
            view._set_scroll_min_s(s)
            ref._set_scroll_min_s(s)
            view.viewport().repaint()
            ref.viewport().repaint()
            QApplication.processEvents()
            self.assertEqual(
                view.viewport().grab().toImage(),
                ref.viewport().grab().toImage(),
                msg=f"optimized software reader drawBackground/1:1 blit diverged at s={s}",
            )

    def test_reader_physical_pixel_step_uniform_across_directions_and_offsets(self):
        from PySide6.QtWidgets import QWidget

        class _CountingReader(ReadNewGraphics):
            paints = 0

            def paintEvent(self, event):
                self.paints += 1
                super().paintEvent(event)

            def after_index_change(self, idx):
                pass

            def _download_around_current(self):
                pass

            def _waifu2x_around_current(self):
                pass

            def _decode_visible(self, vis=None):
                pass

        for direction, read_mode in (
            ("vertical", ReadMode.UpDown),
            ("ltr", ReadMode.LeftRightScroll),
            ("rtl", ReadMode.RightLeftScroll),
        ):
            vertical = direction == "vertical"
            for offset in (0, 1):
                host = QWidget()
                w, h = (322, 242) if vertical else (242, 322)
                host.resize(w + 8, h + 8)
                view = _CountingReader(read_mode, host)
                view.setGeometry(offset, offset, w, h)
                try:
                    for i in range(4):
                        view.add_image(i, QSize(600, 600))
                    host.show()
                    QApplication.processEvents()
                    window_id = host.winId()
                    self.assertTrue(bool(window_id))
                    dpr = float(view.devicePixelRatioF() or 1.0)
                    for item in view._items:
                        pw, ph = round(item._w * dpr), round(item._h * dpr)
                        pm = QPixmap(pw, ph)
                        painter = QPainter(pm)
                        extent = ph if vertical else pw
                        for k in range(extent):
                            color = QColor((item.index * extent + k) % 251, 80, 100)
                            if vertical:
                                painter.fillRect(0, k, pw, 1, color)
                            else:
                                x = pw - 1 - k if direction == "rtl" else k
                                painter.fillRect(x, 0, 1, ph, color)
                        painter.end()
                        pm.setDevicePixelRatio(dpr)
                        item.pixmap = pm
                        item.update()

                    view.viewport().repaint()
                    QApplication.processEvents()

                    start = round(view._items[1]._s * dpr) - 6
                    view._set_scroll_min_s(start / dpr)
                    sc = view.scroller
                    sc.start_auto(120.0 / dpr)
                    sc._auto._timer.stop()

                    positions = []
                    sampled = []
                    for step_i in range(16):
                        if step_i:
                            sc._auto_tick(1.0 / 120.0)
                        QApplication.processEvents()
                        QApplication.processEvents()
                        positions.append(round(view._scroll_min_s() * dpr))
                        before_paints = view.paints
                        img = host.screen().grabWindow(window_id).toImage()
                        self.assertFalse(img.isNull())
                        self.assertEqual(
                            view.paints,
                            before_paints,
                            msg=f"grabWindow triggered extra repaint ({direction}, dpr={dpr}, offset={offset})",
                        )
                        px = img.pixelColor(8, 37) if vertical else img.pixelColor(37, 8)
                        sampled.append(px.red())
                    sc.stop()

                    self.assertEqual(
                        positions,
                        list(range(start, start + 16)),
                        msg=f"scroll position not uniform ({direction}, dpr={dpr}, offset={offset})",
                    )
                    pixel_steps = [(b - a) % 251 for a, b in zip(sampled, sampled[1:])]
                    self.assertEqual(
                        pixel_steps,
                        [1] * 15,
                        msg=(
                            f"non-unit rendered pixel steps for {direction} "
                            f"dpr={dpr} offset={offset}: {pixel_steps}"
                        ),
                    )
                finally:
                    try:
                        view._scroller.stop()
                        view._spin_timer.stop()
                        view._decode_refresh.stop()
                        view._anim_refetch.stop()
                        view._page_auto_timer.stop()
                        view._scene.removeEventFilter(view)
                        view._scene.clear()
                        view._items = []
                    except Exception:
                        pass
                    host.close()
                    host.deleteLater()
                    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                    QApplication.processEvents()


if __name__ == "__main__":
    unittest.main()
