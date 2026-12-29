import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from PySide6.QtCore import QEvent, QEventLoop, QPoint, QPointF, QRect, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QImage, QMouseEvent, QPainter, QPixmap, QRegion, QWheelEvent
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QScrollBar,
    QScroller,
    QStackedWidget,
    QStyle,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

import images_rc  # noqa: F401
from component.list.comic_item_delegate import COMIC_CARD_ROLE, ComicCardData, ComicItemDelegate
from component.list.comic_list_widget import ComicListWidget
from component.list.comic_row_cache import RowTile
from component.widget.animation_stack_widget import AnimationStackWidget
from config import config
from config.setting import Setting, SettingValue
from view.download.download_all_item import DownloadAllItem


def _wait(ms: int):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


class _DummyPage(QWidget):
    def SwitchCurrent(self, **kwargs):
        pass


class _ListPage(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.bookList = ComicListWidget(self)
        layout.addWidget(self.bookList)

    def SwitchCurrent(self, **kwargs):
        pass


class ComicListScrollSyncTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._saved_settings = {}
        for name in dir(Setting):
            val = getattr(Setting, name)
            if isinstance(val, SettingValue):
                self._saved_settings[name] = dict(val.__dict__)
        save_patch = patch.object(Setting, "SaveSettingV", return_value=None)
        save_patch.start()
        self.addCleanup(save_patch.stop)
        self.addCleanup(self._restore_settings)

    def _restore_settings(self):
        for name, state in self._saved_settings.items():
            val = getattr(Setting, name)
            val.__dict__.clear()
            val.__dict__.update(state)

    def _build_window(self, item_count=30):
        win = QMainWindow()
        total = QStackedWidget()
        sub = AnimationStackWidget()
        list_page = _ListPage()
        detail_page = _DummyPage()
        read_page = _DummyPage()
        sub.addWidget(list_page)
        sub.addWidget(detail_page)
        sub.subStackList = [0, 1]
        total.addWidget(sub)
        total.addWidget(read_page)
        win.setCentralWidget(total)
        win.resize(1200, 700)
        win.show()
        _wait(30)

        lst = list_page.bookList
        for i in range(item_count):
            lst.AddBookItem(f"id_{i}", f"Book {i}", "Cat", "")
        _wait(30)

        def _cleanup():
            try:
                lst.vScrollBar.Stop()
            except Exception:
                pass
            try:
                win.close()
                win.deleteLater()
            except Exception:
                pass
            QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            QApplication.processEvents()

        self.addCleanup(_cleanup)
        return win, total, sub, lst

    def _assert_items_aligned(self, lst: ComicListWidget):
        # Pure delegate mode: zero child QWidgets inside viewport
        self.assertEqual(lst.viewport().findChildren(QWidget), [])
        self.assertIsInstance(lst.itemDelegate(), ComicItemDelegate)
        self.assertTrue(lst.viewport().testAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent))
        vp_rect = lst.viewport().rect()
        for row in range(lst.count()):
            item = lst.item(row)
            if item.isHidden():
                continue
            card = lst.itemWidget(item)
            self.assertIsInstance(card, ComicCardData)
            vr = lst.visualRect(lst.indexFromItem(item))
            self.assertTrue(vr.isValid(), f"row {row} invalid visualRect")
            if vp_rect.contains(vr.center()):
                self.assertEqual(
                    lst.indexAt(vr.center()).row(),
                    row,
                    f"row {row} hit-test mismatch: visualRect={vr} scroll={lst.verticalScrollBar().value()}",
                )

    def test_mid_scroll_down_and_return_keeps_items_aligned(self):
        _, _, sub, lst = self._build_window()

        lst.vScrollBar.ScrollValue(500)
        _wait(40)
        sub.SwitchWidgetByIndex(1)
        _wait(350)
        sub.SwitchWidgetByIndex(0)
        _wait(350)

        self._assert_items_aligned(lst)
        lst.vScrollBar.ScrollTo(0)
        _wait(800)
        self._assert_items_aligned(lst)
        vr0 = lst.visualRect(lst.indexFromItem(lst.item(0)))
        self.assertEqual(vr0.y(), 0)
        self.assertEqual(lst.indexAt(vr0.center()).row(), 0)

    def test_mid_scroll_up_and_return_does_not_clip_first_row(self):
        _, _, sub, lst = self._build_window()

        lst.vScrollBar.ScrollTo(500)
        _wait(800)
        lst.vScrollBar.ScrollValue(-500)
        _wait(40)
        sub.SwitchWidgetByIndex(1)
        _wait(350)
        sub.SwitchWidgetByIndex(0)
        _wait(350)

        self._assert_items_aligned(lst)
        lst.vScrollBar.ScrollTo(0)
        _wait(800)
        self._assert_items_aligned(lst)
        vr0 = lst.visualRect(lst.indexFromItem(lst.item(0)))
        vr5 = lst.visualRect(lst.indexFromItem(lst.item(5)))
        self.assertEqual(vr0.y(), 0)
        self.assertEqual(lst.indexAt(vr5.center()).row(), 5)

    def test_mid_scroll_enter_read_view_and_return_keeps_items_aligned(self):
        _, total, _, lst = self._build_window()

        lst.vScrollBar.ScrollValue(400)
        _wait(40)
        total.setCurrentIndex(1)
        _wait(450)
        total.setCurrentIndex(0)
        _wait(50)

        self._assert_items_aligned(lst)

    def test_direct_scrollbar_change_while_hidden_stays_aligned(self):
        _, total, _, lst = self._build_window()

        total.setCurrentIndex(1)
        _wait(20)
        QScrollBar.setValue(lst.verticalScrollBar(), 320)
        _wait(20)
        self._assert_items_aligned(lst)

        total.setCurrentIndex(0)
        _wait(30)
        self._assert_items_aligned(lst)

    def test_clear_stops_running_smooth_scroll_animation(self):
        _, _, _, lst = self._build_window()

        lst.vScrollBar.ScrollValue(600)
        _wait(40)
        lst.clear()
        for i in range(30):
            lst.AddBookItem(f"new_{i}", f"New Book {i}", "Cat", "")
        _wait(450)

        self.assertEqual(lst.verticalScrollBar().value(), 0)
        self._assert_items_aligned(lst)

    def test_smooth_scroll_syncs_after_external_value_change(self):
        _, _, _, lst = self._build_window()

        lst.vScrollBar.ScrollTo(1200)
        _wait(900)
        QScrollBar.setValue(lst.verticalScrollBar(), 0)
        _wait(20)
        lst.vScrollBar.ScrollValue(120)
        _wait(700)

        self.assertEqual(lst.verticalScrollBar().value(), 120)
        self._assert_items_aligned(lst)

    def test_qscroller_mid_flick_hide_and_show_keeps_items_aligned(self):
        def _cleanup_widget(w):
            try:
                if hasattr(w, "vScrollBar") and w.vScrollBar is not None:
                    w.vScrollBar.Stop()
            except Exception:
                pass
            try:
                w.close()
                w.deleteLater()
            except Exception:
                pass
            QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            QApplication.processEvents()

        lst = ComicListWidget(None)
        lst.resize(1000, 600)
        lst.show()
        self.addCleanup(_cleanup_widget, lst)
        _wait(30)
        for i in range(30):
            lst.AddBookItem(f"g_{i}", f"Book {i}", "Cat", "")
        _wait(30)

        # Always-on touch-only gesture (never hijacks mouse LeftMouseButtonGesture)
        self.assertTrue(QScroller.hasScroller(lst.viewport()))
        self.assertNotEqual(QScroller.grabbedGesture(lst.viewport()), Qt.GestureType(0))
        self.assertTrue(lst.viewport().testAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents))
        self.assertIsNotNone(lst.vScrollBar)

        scroller = QScroller.scroller(lst.viewport())
        scroller.scrollTo(QPointF(0, 600), 400)
        _wait(40)
        lst.hide()
        _wait(500)
        lst.show()
        _wait(30)

        self._assert_items_aligned(lst)

    def test_trackpad_pixel_delta_scrolls_immediately_and_coexists_with_touch(self):
        from component.scroll_area.smooth_scroll_area import SmoothScrollArea
        from component.tab.base_table_widget import BaseTableWidget

        _, _, _, lst = self._build_window()
        ev = QWheelEvent(
            QPointF(200, 200),
            QPointF(200, 200),
            QPoint(0, -45),
            QPoint(0, -45),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.ScrollUpdate,
            False,
        )
        QApplication.sendEvent(lst.viewport(), ev)
        self.assertEqual(lst.verticalScrollBar().value(), 45)

        area = SmoothScrollArea(None)
        self.addCleanup(lambda: (area.close(), area.deleteLater(), QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)))
        self.assertTrue(QScroller.hasScroller(area.viewport()))
        self.assertNotEqual(QScroller.grabbedGesture(area.viewport()), Qt.GestureType(0))
        self.assertTrue(area.viewport().testAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents))
        table = BaseTableWidget(None)
        self.addCleanup(lambda: (table.close(), table.deleteLater(), QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)))
        self.assertTrue(QScroller.hasScroller(table.viewport()))
        self.assertNotEqual(QScroller.grabbedGesture(table.viewport()), Qt.GestureType(0))
        self.assertTrue(table.viewport().testAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents))

    def test_touch_swipe_suppresses_item_click_while_normal_click_works(self):
        _, _, _, lst = self._build_window()
        clicked_rows = []
        lst.itemClicked.disconnect(lst.SelectItem)
        lst.itemClicked.connect(lambda it: clicked_rows.append(lst.row(it)))

        vp = lst.viewport()
        vr0 = lst.visualRect(lst.indexFromItem(lst.item(0)))
        pt = QPointF(vr0.center())

        # 1. Normal mouse click works even while mouse-wheel SmoothScrollBar is gliding
        lst.vScrollBar.ScrollValue(300)
        _wait(30)
        vr0 = lst.visualRect(lst.indexFromItem(lst.item(0)))
        pt = QPointF(vr0.center())
        QApplication.sendEvent(
            vp,
            QMouseEvent(
                QMouseEvent.Type.MouseButtonPress,
                pt,
                pt,
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            ),
        )
        # Simulate SmoothScrollBar advancing a few pixels between mouse press and release
        QScrollBar.setValue(lst.verticalScrollBar(), lst.verticalScrollBar().value() + 12)
        QApplication.sendEvent(
            vp,
            QMouseEvent(
                QMouseEvent.Type.MouseButtonRelease,
                pt,
                pt,
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            ),
        )
        self.assertEqual(clicked_rows, [0])
        lst.vScrollBar.Stop()
        QScrollBar.setValue(lst.verticalScrollBar(), 0)

        # 2. Touch/RDP swipe (QScroller Dragging / active touch) suppresses item click
        clicked_rows.clear()
        vr0 = lst.visualRect(lst.indexFromItem(lst.item(0)))
        pt = QPointF(vr0.center())
        guard = vp._bikaTouchGuard
        guard._touchActive = True
        QApplication.sendEvent(
            vp,
            QMouseEvent(
                QMouseEvent.Type.MouseButtonPress,
                pt,
                pt,
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            ),
        )
        guard._OnScrollerStateChanged(QScroller.State.Dragging)
        QScrollBar.setValue(lst.verticalScrollBar(), 60)
        QApplication.sendEvent(
            vp,
            QMouseEvent(
                QMouseEvent.Type.MouseButtonRelease,
                pt,
                pt,
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            ),
        )
        guard._OnScrollerStateChanged(QScroller.State.Inactive)
        guard._touchActive = False
        self.assertEqual(clicked_rows, [])

        # 3. Real mouse click right after touch scroll settles still works immediately
        QScrollBar.setValue(lst.verticalScrollBar(), 0)
        vr0 = lst.visualRect(lst.indexFromItem(lst.item(0)))
        pt = QPointF(vr0.center())
        QApplication.sendEvent(
            vp,
            QMouseEvent(
                QMouseEvent.Type.MouseButtonPress,
                pt,
                pt,
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            ),
        )
        QApplication.sendEvent(
            vp,
            QMouseEvent(
                QMouseEvent.Type.MouseButtonRelease,
                pt,
                pt,
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            ),
        )
        self.assertEqual(clicked_rows, [0])

    def test_delegate_render_rounded_cover_batch_hover_and_download_all_compat(self):
        _, _, _, lst = self._build_window(item_count=6)
        img = QImage(300, 420, QImage.Format.Format_RGB32)
        img.fill(QColor("#F45B93"))
        img.setDevicePixelRatio(1.5)

        card0 = lst.itemWidget(lst.item(0))
        card0.SetQImage(img)
        self.assertIsNotNone(card0._roundedPixmap)
        self.assertFalse(card0._roundedPixmap.isNull())
        self.assertIsInstance(card0._drawOffsetX, int)
        self.assertIsInstance(card0._drawOffsetY, int)

        # Batch select & hover rendering
        lst.OpenBatch()
        card0.SetSelect(True)
        vr0 = lst.visualRect(lst.indexFromItem(lst.item(0)))
        ev = QMouseEvent(
            QMouseEvent.Type.MouseMove,
            QPointF(vr0.center()),
            QPointF(vr0.center()),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        lst.mouseMoveEvent(ev)
        self.assertEqual(lst._hoveredRow, 0)

        # Render full widget to pixmap without errors
        canvas = QPixmap(lst.size())
        lst.render(canvas)
        self.assertFalse(canvas.isNull())

        # DownloadAllItem compatibility with ComicCardData
        items = DownloadAllItem.MakeAllItem(lst)
        self.assertEqual(len(items), 6)
        self.assertEqual(items[0].bookId, "id_0")
        self.assertEqual(items[0].title, "Book 0")

    def test_lazy_load_fires_once_and_cancels_on_clear(self):
        loaded_rows = []
        lst = ComicListWidget(None)
        lst.resize(900, 600)
        lst.LoadingPicture = lambda row: loaded_rows.append(row)
        lst.show()
        self.addCleanup(lambda: (lst.vScrollBar.Stop(), lst.close(), lst.deleteLater(), QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)))

        old_flag = config.IsLoadingPicture
        config.IsLoadingPicture = True
        self.addCleanup(setattr, config, "IsLoadingPicture", old_flag)

        lst.AddBookItem("b0", "Book 0", "Cat", "https://example.com/a.jpg")
        lst.AddBookItem("b1", "Book 1", "Cat", "https://example.com/b.jpg")
        lst.viewport().repaint()
        _wait(30)
        self.assertEqual(loaded_rows, [0, 1])

        # Repainting again must not re-trigger lazy load
        lst.viewport().repaint()
        _wait(30)
        self.assertEqual(loaded_rows, [0, 1])

        # Clearing before queued flush drops stale pending loads
        loaded_rows.clear()
        lst.clear()
        lst.AddBookItem("b2", "Book 2", "Cat", "https://example.com/c.jpg")
        lst._ScheduleLazyLoad(lst.model().index(0, 0))
        lst.clear()
        _wait(30)
        self.assertEqual(loaded_rows, [])

    def test_smooth_scroll_bar_adapts_interval_to_refresh_rate(self):
        _, _, _, lst = self._build_window()
        sb = lst.vScrollBar

        with patch.object(sb, "_GetRefreshRate", return_value=60.0):
            self.assertEqual(sb._UpdateTimerInterval(), 17)
        with patch.object(sb, "_GetRefreshRate", return_value=120.0):
            self.assertEqual(sb._UpdateTimerInterval(), 8)
        with patch.object(sb, "_GetRefreshRate", return_value=144.0):
            self.assertEqual(sb._UpdateTimerInterval(), 7)
        with patch.object(sb, "_GetRefreshRate", return_value=240.0):
            self.assertEqual(sb._UpdateTimerInterval(), 4)

    def test_dwm_vsync_pacer_drives_scroll_and_falls_back_on_error(self):
        import time
        from component.scroll.smooth_scroll_bar import _DwmVsyncPacer

        _, _, _, lst = self._build_window()
        sb = lst.vScrollBar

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

        pacer = _DwmVsyncPacer()
        pacer._dwm = _FakeDwm()
        pacer._available = True
        self.addCleanup(pacer.Shutdown)

        with patch.object(_DwmVsyncPacer, "Instance", return_value=pacer):
            sb.ScrollValue(120)
            _wait(600)
        self.assertEqual(sb.value(), 120)
        self.assertGreater(pacer._dwm.calls, 2)

        # Fallback to QTimer if DwmFlush returns non-zero error code
        pacer2 = _DwmVsyncPacer()
        pacer2._dwm = _FakeDwm(fail_after=1)
        pacer2._available = True
        self.addCleanup(pacer2.Shutdown)

        with patch.object(_DwmVsyncPacer, "Instance", return_value=pacer2):
            sb.ScrollValue(120)
            _wait(600)
        self.assertEqual(sb.value(), 240)
        self.assertFalse(pacer2.IsAvailable())

    def test_smooth_scroll_bar_120hz_175dpi_tail_steps_exact_physical_pixels(self):
        _, _, _, lst = self._build_window(item_count=40)
        sb = lst.vScrollBar
        vp = lst.viewport()

        # Verify ComicListWidget wired sub-pixel viewport on vScrollBar
        self.assertIs(sb._GetSubPixelViewport(), vp)

        sb.ResetValue(0)
        sb._SmoothScrollBar__endValue = 120.0
        sb._SmoothScrollBar__value = 120
        sb._SmoothScrollBar__currentPos = 0.0

        dt = 1.0 / 120.0
        phys_positions = [0]
        with patch.object(sb, "_GetRefreshRate", return_value=120.0), \
             patch.object(vp, "devicePixelRatioF", return_value=1.75):
            for _ in range(120):
                sb._Advance(dt)
                eff = sb.value() + sb.subOffset
                eff_phys = eff * 1.75
                self.assertAlmostEqual(eff_phys, round(eff_phys), places=5)
                phys_positions.append(int(round(eff_phys)))
                if sb.value() == 120 and abs(sb.subOffset) < 1e-9:
                    break

        self.assertEqual(sb.value(), 120)
        self.assertEqual(sb.subOffset, 0.0)
        deltas = [b - a for a, b in zip(phys_positions, phys_positions[1:])]
        # Zero 0px frozen frames during the entire 120Hz scroll
        self.assertTrue(all(d >= 1 for d in deltas), f"frozen/reverse frame in deltas={deltas}")
        # Deceleration tail glides at exact 1 physical pixel per frame
        self.assertTrue(all(d == 1 for d in deltas[-8:]), f"jittery tail deltas={deltas[-12:]}")

        # Delegate renders cleanly while non-zero subOffset is active
        sb._subOffset = 1.0 / 1.75 - 1.0
        canvas = QPixmap(lst.size())
        lst.render(canvas)
        self.assertFalse(canvas.isNull())
        sb.Stop()
        self.assertEqual(sb.subOffset, 0.0)

    def test_smooth_scroll_bar_nonzero_origin_no_duplicate_final_frame_and_reverse(self):
        import math

        _, _, _, lst = self._build_window(item_count=40)
        sb = lst.vScrollBar
        vp = lst.viewport()
        dpr = 1.75
        dt = 1.0 / 120.0

        for start_val, end_val in ((2, 122), (3, 123), (121, 1)):
            sb.ResetValue(start_val)
            sb._SmoothScrollBar__endValue = float(end_val)
            sb._SmoothScrollBar__value = end_val
            sb._SmoothScrollBar__currentPos = float(start_val)
            sb._SmoothScrollBar__ticker._active = True

            def _rendered_phys():
                return -math.floor(-(sb.value() + sb.subOffset) * dpr + 0.5)

            phys_seq = [_rendered_phys()]
            with patch.object(sb, "_GetRefreshRate", return_value=120.0), \
                 patch.object(vp, "devicePixelRatioF", return_value=dpr):
                for _ in range(160):
                    sb._Advance(dt)
                    phys_seq.append(_rendered_phys())
                    if not sb._SmoothScrollBar__ticker.isActive():
                        break

            self.assertEqual(sb.value(), end_val)
            self.assertEqual(sb.subOffset, 0.0)
            deltas = [b - a for a, b in zip(phys_seq, phys_seq[1:])]
            if end_val > start_val:
                self.assertTrue(all(d >= 1 for d in deltas), f"{start_val}->{end_val} bad deltas={deltas}")
            else:
                self.assertTrue(all(d <= -1 for d in deltas), f"{start_val}->{end_val} bad deltas={deltas}")

        # Reverse wheel input cancels remaining forward target distance immediately
        sb.ResetValue(100)
        sb._SmoothScrollBar__ticker._active = True
        sb._SmoothScrollBar__currentPos = 100.0
        sb._SmoothScrollBar__endValue = 360.0
        sb._SmoothScrollBar__value = 360
        sb.ScrollValue(-120)
        self.assertEqual(sb._SmoothScrollBar__endValue, 0.0)
        sb.Stop()

    def test_high_dpi_card_cache_and_200dpi_partial_scroll_update(self):
        _, _, _, lst = self._build_window(item_count=20)
        vp = lst.viewport()
        sb = lst.vScrollBar
        ComicItemDelegate.ResetThemeCache()

        # First render populates card pixmap cache; second render hits cache without re-rendering
        delegate = lst.itemDelegate()
        render_calls = [0]
        orig_render = delegate._RenderCardContent

        def _counting_render(*args, **kwargs):
            render_calls[0] += 1
            return orig_render(*args, **kwargs)

        with patch.object(delegate, "_RenderCardContent", side_effect=_counting_render):
            canvas = QPixmap(lst.size())
            lst.render(canvas)
            first_count = render_calls[0]
            self.assertGreater(first_count, 0)
            lst.render(canvas)
            self.assertEqual(render_calls[0], first_count)

            # Updating a card invalidates only that card
            card0 = lst.GetCardData(lst.item(0))
            card0.SetTitle("Updated Title")
            lst.render(canvas)
            self.assertEqual(render_calls[0], first_count + 1)

        # At 200% DPI (integer 2.0), scrolling with unchanged subOffset skips full viewport repaint;
        # changing subOffset or fractional 175% DPI still triggers full viewport repaint.
        full_updates = [0]
        orig_update = vp.update

        def _track_update(*args):
            if not args:
                full_updates[0] += 1
            return orig_update(*args)

        sb._subOffset = -0.5
        lst._lastScrollSubOffset = -0.5
        with patch.object(vp, "devicePixelRatioF", return_value=2.0), \
             patch.object(vp, "update", side_effect=_track_update):
            lst.scrollContentsBy(0, -1)
            self.assertEqual(full_updates[0], 0)
            sb._subOffset = 0.0
            lst.scrollContentsBy(0, -1)
            self.assertEqual(full_updates[0], 1)

        with patch.object(vp, "devicePixelRatioF", return_value=1.75), \
             patch.object(vp, "update", side_effect=_track_update):
            lst._lastScrollSubOffset = 0.0
            sb._subOffset = 0.0
            lst.scrollContentsBy(0, -1)
            self.assertEqual(full_updates[0], 2)

        # Card cache stays within byte budget and releases entries on clear()
        self.assertGreater(len(delegate._cardPixmapCache), 0)
        self.assertLessEqual(delegate._cardCacheBytes, delegate._CARD_CACHE_MAX_BYTES)
        lst.clear()
        self.assertEqual(len(delegate._cardPixmapCache), 0)
        self.assertEqual(delegate._cardCacheBytes, 0)

    def test_large_window_multi_origin_cache_avoids_thrashing_and_respects_global_cap(self):
        win, _, _, lst = self._build_window(item_count=100)
        win.resize(1920, 1080)
        _wait(30)
        delegate = lst.itemDelegate()
        sb = lst.vScrollBar

        def _scroll_trajectory(start_y: int, end_y: int):
            sb.ResetValue(start_y)
            QApplication.processEvents()
            sb._SmoothScrollBar__endValue = float(end_y)
            sb._SmoothScrollBar__value = end_y
            sb._SmoothScrollBar__currentPos = float(start_y)
            sb._SmoothScrollBar__ticker._active = True
            with patch.object(sb, "_GetRefreshRate", return_value=120.0):
                for _ in range(160):
                    sb._Advance(1.0 / 120.0)
                    QApplication.processEvents()
                    if not sb._SmoothScrollBar__ticker.isActive():
                        break

        # 1) Default viewport-aware budget: both 0->120 and 200->320 (4 rows visible) hit 100% after warmup
        for start_y, end_y in ((0, 120), (200, 320)):
            delegate.ClearCardCache()
            sb.ResetValue(start_y)
            lst.viewport().repaint()
            _scroll_trajectory(start_y, end_y)
            render_calls = [0]
            orig_render = delegate._RenderCardContent

            def _count_render(*args, **kwargs):
                render_calls[0] += 1
                return orig_render(*args, **kwargs)

            with patch.object(delegate, "_RenderCardContent", side_effect=_count_render):
                _scroll_trajectory(start_y, end_y)
            self.assertEqual(
                render_calls[0],
                0,
                msg=f"unexpected cache misses on {start_y}->{end_y}: {render_calls[0]}",
            )
            self.assertLessEqual(delegate._cardCacheBytes, delegate._CARD_CACHE_MAX_BYTES)

        # 2) Tight budget smaller than visible working set (fits ~10 physical cards):
        #    visible cached cards stay pinned (no full-set LRU thrashing); overflow cards draw directly.
        delegate.ClearCardCache()
        dpr = lst.viewport().devicePixelRatioF() or 1.0
        first_hint = lst.item(0).sizeHint()
        one_card_bytes = int(round(first_hint.width() * dpr)) * int(round(first_hint.height() * dpr)) * 4
        delegate._CARD_CACHE_MAX_BYTES = one_card_bytes * 10
        _scroll_trajectory(200, 320)
        pinned_keys_before = set(delegate._cardPixmapCache.keys())
        self.assertGreaterEqual(len(pinned_keys_before), 8)
        self.assertLessEqual(delegate._cardCacheBytes, delegate._CARD_CACHE_MAX_BYTES)

        paint_calls = [0]
        render_calls = [0]
        orig_paint = delegate.paint
        orig_render = delegate._RenderCardContent

        def _count_paint(*args, **kwargs):
            paint_calls[0] += 1
            return orig_paint(*args, **kwargs)

        def _count_render2(*args, **kwargs):
            render_calls[0] += 1
            return orig_render(*args, **kwargs)

        with patch.object(delegate, "paint", side_effect=_count_paint), \
             patch.object(delegate, "_RenderCardContent", side_effect=_count_render2):
            lst.viewport().repaint()
            lst.viewport().repaint()

        # Pinned visible cards were NOT evicted; only the uncached overflow cards re-rendered
        self.assertEqual(set(delegate._cardPixmapCache.keys()), pinned_keys_before)
        self.assertGreater(paint_calls[0], 0)
        self.assertLess(render_calls[0], paint_calls[0])

        # Scrolling far away makes old rows off-screen and evictable
        sb.ResetValue(2000)
        QApplication.processEvents()
        lst.viewport().repaint()
        self.assertNotEqual(set(delegate._cardPixmapCache.keys()), pinned_keys_before)
        self.assertLessEqual(delegate._cardCacheBytes, delegate._CARD_CACHE_MAX_BYTES)

        # 3) Multi-list global byte cap holds across concurrent ComicListWidget instances
        #    and visible lists do not evict each other's on-screen cards.
        del delegate._CARD_CACHE_MAX_BYTES
        win2, _, _, lst2 = self._build_window(item_count=40)
        win2.resize(1200, 700)
        _wait(30)
        lst2.viewport().repaint()
        self.assertLessEqual(
            ComicItemDelegate._TotalGlobalCacheBytes(),
            ComicItemDelegate._GLOBAL_CACHE_MAX_BYTES,
        )

        # Simulate tight global cap across two simultaneously visible lists:
        # list A's pinned on-screen cards must NOT be evicted when list B paints.
        d1 = lst.itemDelegate()
        d2 = lst2.itemDelegate()
        d1.ClearCardCache()
        d2.ClearCardCache()
        lst.viewport().repaint()
        d1_keys = set(d1._cardPixmapCache.keys())
        self.assertGreater(len(d1_keys), 0)
        tight_global = d1._cardCacheBytes + one_card_bytes * 2
        with patch.object(ComicItemDelegate, "_GLOBAL_CACHE_MAX_BYTES", tight_global):
            lst2.viewport().repaint()
            self.assertEqual(set(d1._cardPixmapCache.keys()), d1_keys)
            self.assertLessEqual(ComicItemDelegate._TotalGlobalCacheBytes(), tight_global)
            # Once list A is hidden, list B may reclaim list A's cache under the same global cap
            win.hide()
            QApplication.processEvents()
            lst2.viewport().repaint()
            self.assertLess(len(d1._cardPixmapCache), len(d1_keys))
            self.assertLessEqual(ComicItemDelegate._TotalGlobalCacheBytes(), tight_global)

    def test_long_list_partial_scroll_evicts_offscreen_cards_past_64_items(self):
        _, _, _, lst = self._build_window(item_count=220)
        delegate = lst.itemDelegate()
        sb = lst.vScrollBar
        vp = lst.viewport()

        for _ in range(61):
            sb.ScrollValue(120)
            sb._SmoothScrollBar__ticker._timer.stop()
            with patch.object(sb, "_GetRefreshRate", return_value=120.0):
                for _ in range(160):
                    sb._Advance(1.0 / 120.0)
                    QApplication.processEvents()
                    if not sb._SmoothScrollBar__ticker.isActive():
                        break

        # Visible rows near the end (~68..79) must be cached and early off-screen rows evicted
        vp_rect = vp.rect()
        visible_rows = [
            r for r in range(lst.count())
            if vp_rect.intersects(lst.visualRect(lst.model().index(r, 0)))
        ]
        self.assertGreater(len(visible_rows), 0)
        self.assertGreater(min(visible_rows), 63)
        cached_rows = {entry[3] for entry in delegate._cardPixmapCache.values()}
        for r in visible_rows:
            self.assertIn(r, cached_rows, msg=f"visible row {r} missing from cache after 61 partial scrolls")
        self.assertLessEqual(len(delegate._cardPixmapCache), delegate._CARD_CACHE_MAX)

    def test_placeholder_then_cover_backfill_purges_stale_cache_versions(self):
        win, _, _, lst = self._build_window(item_count=100)
        win.resize(1920, 1080)
        _wait(30)
        delegate = lst.itemDelegate()
        sb = lst.vScrollBar
        vp = lst.viewport()
        dpr = vp.devicePixelRatioF() or 1.0

        def _make_cover(card: ComicCardData, idx: int) -> QImage:
            img = QImage(
                max(1, int(round(card.coverW * dpr))),
                max(1, int(round(card.coverH * dpr))),
                QImage.Format.Format_ARGB32_Premultiplied,
            )
            img.setDevicePixelRatio(dpr)
            img.fill(QColor(40 + (idx * 7) % 180, 90 + (idx * 11) % 140, 160))
            img.setText("bika_rounded", "1")
            return img

        def _scroll_trajectory(start_y: int, end_y: int):
            sb.ResetValue(start_y)
            QApplication.processEvents()
            sb._SmoothScrollBar__endValue = float(end_y)
            sb._SmoothScrollBar__value = end_y
            sb._SmoothScrollBar__currentPos = float(start_y)
            sb._SmoothScrollBar__ticker._active = True
            with patch.object(sb, "_GetRefreshRate", return_value=120.0):
                for _ in range(160):
                    sb._Advance(1.0 / 120.0)
                    QApplication.processEvents()
                    if not sb._SmoothScrollBar__ticker.isActive():
                        break

        def _stale_entries():
            uid_to_ver = {}
            for r in range(lst.count()):
                c = lst.itemWidget(lst.item(r))
                if isinstance(c, ComicCardData):
                    uid_to_ver[c._uid] = c._cacheVersion
            return [
                k for k in delegate._cardPixmapCache
                if uid_to_ver.get(k[0]) != k[1]
            ]

        # 1) Paint top 21 placeholder cards first
        delegate.ClearCardCache()
        sb.ResetValue(0)
        vp.repaint()
        QApplication.processEvents()
        self.assertGreaterEqual(len(delegate._cardPixmapCache), 21)

        # 2) Backfill covers for cards 0..20 one by one; stale placeholder versions must be purged
        for i in range(21):
            card = lst.itemWidget(lst.item(i))
            card.SetQImage(_make_cover(card, i))
            QApplication.processEvents()
        self.assertEqual(_stale_entries(), [])
        self.assertEqual(
            delegate._cardCacheBytes,
            sum(entry[1] for entry in delegate._cardPixmapCache.values()),
        )

        # 3) Scroll to 200 px to reveal 4th row (cards 21..27) as placeholders, then backfill covers
        sb.ResetValue(200)
        vp.repaint()
        QApplication.processEvents()
        for i in range(21, 28):
            card = lst.itemWidget(lst.item(i))
            card.SetQImage(_make_cover(card, i))
            QApplication.processEvents()
        self.assertEqual(_stale_entries(), [])

        # 4) Warm up 200 -> 320 px, then repeat trajectory: 0 stale entries and 0 content re-renders
        _scroll_trajectory(200, 320)
        self.assertEqual(_stale_entries(), [])
        self.assertEqual(
            delegate._cardCacheBytes,
            sum(entry[1] for entry in delegate._cardPixmapCache.values()),
        )

        render_calls = [0]
        orig_render = delegate._RenderCardContent

        def _count_render(*args, **kwargs):
            render_calls[0] += 1
            return orig_render(*args, **kwargs)

        with patch.object(delegate, "_RenderCardContent", side_effect=_count_render):
            _scroll_trajectory(200, 320)
        self.assertEqual(
            render_calls[0],
            0,
            msg=f"stale placeholder versions caused {render_calls[0]} re-renders at dpr={dpr}",
        )
        self.assertEqual(_stale_entries(), [])

        # 5) Same valid version keeps both non-hover and hover paint states when budget allows,
        #    and a subsequent version bump purges both states together.
        card0 = lst.itemWidget(lst.item(0))
        sb.ResetValue(0)
        lst._hoveredRow = -1
        vp.repaint()
        lst._hoveredRow = 0
        vp.repaint()
        card0_keys = [k for k in delegate._cardPixmapCache if k[0] == card0._uid and k[1] == card0._cacheVersion]
        self.assertEqual(len(card0_keys), 2)
        card0.SetQImage(_make_cover(card0, 99))
        self.assertEqual(
            [k for k in delegate._cardPixmapCache if k[0] == card0._uid and k[1] != card0._cacheVersion],
            [],
        )
        self.assertEqual(
            delegate._cardCacheBytes,
            sum(entry[1] for entry in delegate._cardPixmapCache.values()),
        )

        # 6) Destroying a parent window clears its child ComicItemDelegate cache immediately
        #    and leaves no invalid C++ delegate behind for global-cap eviction.
        win_tmp, _, _, lst_tmp = self._build_window(item_count=30)
        d_tmp = lst_tmp.itemDelegate()
        lst_tmp.viewport().repaint()
        self.assertGreater(len(d_tmp._cardPixmapCache), 0)
        win_tmp.close()
        win_tmp.deleteLater()
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        QApplication.processEvents()
        self.assertEqual(len(d_tmp._cardPixmapCache), 0)
        self.assertEqual(d_tmp._cardCacheBytes, 0)
        self.assertNotIn(d_tmp, ComicItemDelegate._activeDelegates)

    def test_inactive_hover_cache_yields_to_newly_revealed_cards(self):
        win, _, _, lst = self._build_window(item_count=100)
        win.resize(1920, 1080)
        _wait(30)
        delegate = lst.itemDelegate()
        sb = lst.vScrollBar
        vp = lst.viewport()
        dpr = vp.devicePixelRatioF() or 1.0

        # Pre-populate covers for all 100 cards to isolate hover cache pressure from backfill
        for i in range(lst.count()):
            card = lst.itemWidget(lst.item(i))
            img = QImage(
                max(1, int(round(card.coverW * dpr))),
                max(1, int(round(card.coverH * dpr))),
                QImage.Format.Format_ARGB32_Premultiplied,
            )
            img.setDevicePixelRatio(dpr)
            img.fill(QColor(50 + (i * 5) % 160, 80 + (i * 9) % 150, 150))
            img.setText("bika_rounded", "1")
            card.SetQImage(img)
        QApplication.processEvents()

        def _scroll_trajectory(start_y: int, end_y: int):
            sb.ResetValue(start_y)
            QApplication.processEvents()
            sb._SmoothScrollBar__endValue = float(end_y)
            sb._SmoothScrollBar__value = end_y
            sb._SmoothScrollBar__currentPos = float(start_y)
            sb._SmoothScrollBar__ticker._active = True
            with patch.object(sb, "_GetRefreshRate", return_value=120.0):
                for _ in range(160):
                    sb._Advance(1.0 / 120.0)
                    QApplication.processEvents()
                    if not sb._SmoothScrollBar__ticker.isActive():
                        break

        # 1) Paint top 21 cards, then sweep mouse over first 14 cards and leave viewport
        delegate.ClearCardCache()
        sb.ResetValue(0)
        vp.repaint()
        QApplication.processEvents()

        for row in range(14):
            vr = lst.visualRect(lst.model().index(row, 0))
            pos = QPointF(vr.center())
            ev = QMouseEvent(
                QEvent.Type.MouseMove,
                pos,
                pos,
                Qt.MouseButton.NoButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            )
            QApplication.sendEvent(vp, ev)
            vp.repaint()
            QApplication.processEvents()
            self.assertEqual(lst._hoveredRow, row)

        QApplication.sendEvent(lst, QEvent(QEvent.Type.Leave))
        vp.repaint()
        QApplication.processEvents()
        self.assertEqual(lst._hoveredRow, -1)

        # 2) Warm up 200 -> 320 px (revealing 4th row), then repeat: inactive hover entries
        #    must yield so all 28 visible cards are cached with 0 content re-renders.
        _scroll_trajectory(200, 320)
        render_calls = [0]
        orig_render = delegate._RenderCardContent

        def _count_render(*args, **kwargs):
            render_calls[0] += 1
            return orig_render(*args, **kwargs)

        with patch.object(delegate, "_RenderCardContent", side_effect=_count_render):
            _scroll_trajectory(200, 320)

        self.assertEqual(
            render_calls[0],
            0,
            msg=f"inactive hover cache caused {render_calls[0]} re-renders at dpr={dpr}",
        )
        self.assertEqual(
            delegate._cardCacheBytes,
            sum(entry[1] for entry in delegate._cardPixmapCache.values()),
        )
        self.assertLessEqual(
            delegate._cardCacheBytes,
            delegate._EffectiveCacheBudget(lst, dpr),
        )

        # 3) Active hovered row's hover pixmap remains protected while hovered
        sb.ResetValue(200)
        QApplication.processEvents()
        vr10 = lst.visualRect(lst.model().index(10, 0))
        pos10 = QPointF(vr10.center())
        ev10 = QMouseEvent(
            QEvent.Type.MouseMove,
            pos10,
            pos10,
            Qt.MouseButton.NoButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(vp, ev10)
        vp.repaint()
        QApplication.processEvents()
        self.assertEqual(lst._hoveredRow, 10)
        card10 = lst.itemWidget(lst.item(10))
        hover_keys_10 = [
            k for k in delegate._cardPixmapCache
            if k[0] == card10._uid and k[1] == card10._cacheVersion and bool(k[6])
        ]
        self.assertEqual(len(hover_keys_10), 1)
        render_calls[0] = 0
        with patch.object(delegate, "_RenderCardContent", side_effect=_count_render):
            vp.repaint()
        self.assertEqual(render_calls[0], 0)

    def test_stationary_cursor_scroll_updates_hover_without_dual_highlight(self):
        win, _, _, lst = self._build_window(item_count=100)
        win.resize(1920, 1080)
        QApplication.processEvents()
        delegate = lst.itemDelegate()
        vp = lst.viewport()
        sb = lst.vScrollBar

        # Align a card under QCursor.pos() by moving the offscreen window so mapFromGlobal(QCursor.pos())
        # lands at card 0's center, without altering system cursor state.
        sb.ResetValue(200)
        QApplication.processEvents()
        vr0 = lst.visualRect(lst.model().index(0, 0))
        target_local = QPoint(vr0.center().x(), max(10, vr0.bottom() - 55))
        global_cur = QCursor.pos()
        vp_in_win = vp.mapTo(win, QPoint(0, 0))
        win.move(global_cur - target_local - vp_in_win)
        QApplication.processEvents()

        # Verify mapping and trigger initial hover on row 0
        mapped = vp.mapFromGlobal(QCursor.pos())
        self.assertEqual(lst.indexAt(mapped).row(), 0)
        ev0 = QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(mapped),
            QPointF(global_cur),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(vp, ev0)
        QApplication.processEvents()
        self.assertEqual(lst._hoveredRow, 0)

        # Record rows and hover flags actually painted by the delegate
        painted_hover_rows = []
        orig_paint = delegate.paint

        def _spy_paint(painter, option, index):
            owner = delegate.parent()
            is_hover = (owner._hoveredRow == index.row()) if hasattr(owner, "_hoveredRow") else False
            painted_hover_rows.append((index.row(), is_hover, bool(option.state & QStyle.StateFlag.State_MouseOver)))
            return orig_paint(painter, option, index)

        # Scroll down 120 px in 10 px pixel steps while keeping cursor stationary
        with patch.object(delegate, "paint", side_effect=_spy_paint):
            for _ in range(12):
                wev = QWheelEvent(
                    QPointF(mapped),
                    QPointF(global_cur),
                    QPoint(0, -10),
                    QPoint(0, 0),
                    Qt.MouseButton.NoButton,
                    Qt.KeyboardModifier.NoModifier,
                    Qt.ScrollPhase.ScrollUpdate,
                    False,
                )
                QApplication.sendEvent(vp, wev)
                QApplication.processEvents()

        new_row = lst.indexAt(vp.mapFromGlobal(QCursor.pos())).row()
        self.assertNotEqual(new_row, 0)
        self.assertGreater(new_row, 0)
        self.assertEqual(lst._hoveredRow, new_row)
        # Even on partial local scrolls, both old row 0 and new hovered row must have been repainted
        painted_rows = {row for row, _, _ in painted_hover_rows}
        self.assertIn(0, painted_rows)
        self.assertIn(new_row, painted_rows)

        # Full repaint with stale State_MouseOver on row 0 must STILL highlight ONLY new_row (never dual hover)
        hover_in_full = []

        def _spy_full(painter, option, index):
            if index.row() == 0:
                option.state |= QStyle.StateFlag.State_MouseOver
            res = orig_paint(painter, option, index)
            card = index.data(COMIC_CARD_ROLE)
            if card is not None:
                # Check which key was most recently moved to end of cache
                last_key = next(reversed(delegate._cardPixmapCache))
                if last_key[0] == card._uid:
                    hover_in_full.append((index.row(), bool(last_key[6])))
            return res

        with patch.object(delegate, "paint", side_effect=_spy_full):
            vp.repaint()
            QApplication.processEvents()

        hovered_in_full = [row for row, is_h in hover_in_full if is_h]
        self.assertEqual(hovered_in_full, [new_row])

    def test_list_bottom_reverse_input_not_swallowed_by_paging(self):
        win, _, _, lst = self._build_window(item_count=40)
        win.resize(1200, 700)
        QApplication.processEvents()
        sb = lst.vScrollBar
        sb._SmoothScrollBar__ticker._GetRefreshRate = lambda: 120.0
        sb._SmoothScrollBar__ticker._timer.stop()

        loads = []
        lst.UpdatePage(1, 2)
        lst.LoadCallBack = lambda: loads.append(True)
        hi = sb.maximum()
        self.assertGreater(hi, 200)

        # 1) Approaching bottom with remaining sub-pixel offset: reverse input must NOT trigger paging or stop ticker
        sb.ResetValue(hi - 120)
        sb.ScrollValue(120)
        sb._SmoothScrollBar__ticker._timer.stop()
        # Simulate being at integer maximum with -0.5 subOffset (1 physical px short of bottom at 200%)
        QScrollBar.setValue(sb, hi)
        sb._subOffset = -0.5
        sb._SmoothScrollBar__currentPos = hi - 0.5
        sb._SmoothScrollBar__endValue = float(hi)
        sb._SmoothScrollBar__ticker._active = True

        sb.ScrollValue(-120)
        self.assertEqual(len(loads), 0, msg="reverse input near bottom wrongly triggered RequestNextPage")
        self.assertTrue(sb._SmoothScrollBar__ticker.isActive(), msg="reverse input was swallowed and stopped ticker")
        self.assertLess(sb._SmoothScrollBar__endValue, hi)
        sb._Advance(1.0 / 120.0)
        self.assertLess(sb._SmoothScrollBar__currentPos, hi - 0.5)

        # 2) Resting at physical bottom + reverse UP: must scroll up without requesting next page
        sb.ResetValue(hi)
        sb.ScrollValue(-120)
        self.assertEqual(len(loads), 0)
        self.assertTrue(sb._SmoothScrollBar__ticker.isActive())

        # 3) Resting at physical bottom + scroll DOWN: must request next page once
        sb.ResetValue(hi)
        sb.ScrollValue(120)
        self.assertEqual(len(loads), 1)
        self.assertTrue(lst.isLoadingPage)

        # 4) While loading, further downward input does not double-load and reverse input still works
        sb.ScrollValue(120)
        self.assertEqual(len(loads), 1)
        sb.ScrollValue(-120)
        self.assertTrue(sb._SmoothScrollBar__ticker.isActive())

        # 5) Last page (page == pages): downward input at bottom never triggers LoadCallBack
        lst.UpdatePage(2, 2)
        sb.ResetValue(hi)
        sb.ScrollValue(120)
        self.assertEqual(len(loads), 1)

    def test_delegate_dpr_switch_purges_stale_cache_and_isolates_export(self):
        win, _, _, lst = self._build_window(item_count=100)
        win.resize(1920, 1080)
        QApplication.processEvents()
        delegate = lst.itemDelegate()
        vp = lst.viewport()
        sb = lst.vScrollBar
        vp_dpr = float(vp.devicePixelRatioF() or 1.0)
        foreign_dpr = 2.0 if abs(vp_dpr - 2.0) > 0.1 else 1.75

        sb.ResetValue(200)
        QApplication.processEvents()
        delegate.ClearCardCache()

        # 1) Warm up delegate on a foreign DPR paint device (simulating old DPR cache occupying budget)
        visible_rows = [
            r for r in range(lst.count())
            if vp.rect().intersects(lst.visualRect(lst.model().index(r, 0)))
        ]
        self.assertGreaterEqual(len(visible_rows), 20)

        sample_vr = lst.visualRect(lst.model().index(visible_rows[0], 0))
        off_pm = QPixmap(round(sample_vr.width() * foreign_dpr), round(sample_vr.height() * foreign_dpr))
        off_pm.setDevicePixelRatio(foreign_dpr)
        p = QPainter(off_pm)
        for row in visible_rows:
            idx = lst.model().index(row, 0)
            opt = QStyleOptionViewItem()
            opt.rect = QRect(0, 0, sample_vr.width(), sample_vr.height())
            delegate.paint(p, opt, idx)
        p.end()
        self.assertGreater(len(delegate._cardPixmapCache), 0)
        self.assertTrue(all(abs(k[4] - round(foreign_dpr, 3)) <= 1e-3 for k in delegate._cardPixmapCache))

        # 2) First viewport repaint at vp_dpr purges all stale foreign-DPR entries and builds vp_dpr cache;
        #    second viewport repaint must achieve 0 content re-renders!
        vp.repaint()
        QApplication.processEvents()
        self.assertTrue(all(abs(k[4] - round(vp_dpr, 3)) <= 1e-3 for k in delegate._cardPixmapCache))
        self.assertEqual(
            delegate._cardCacheBytes,
            sum(entry[1] for entry in delegate._cardPixmapCache.values()),
        )

        render_calls = [0]
        orig_render = delegate._RenderCardContent

        def _count(*args, **kwargs):
            render_calls[0] += 1
            return orig_render(*args, **kwargs)

        with patch.object(delegate, "_RenderCardContent", side_effect=_count):
            vp.repaint()
            QApplication.processEvents()
        self.assertEqual(render_calls[0], 0, msg="viewport repaint after DPR purge should hit 100% cache")

        # 3) One-off export at foreign_dpr must NOT clear or evict the warm vp_dpr screen cache
        p2 = QPainter(off_pm)
        opt0 = QStyleOptionViewItem()
        opt0.rect = QRect(0, 0, sample_vr.width(), sample_vr.height())
        delegate.paint(p2, opt0, lst.model().index(visible_rows[0], 0))
        p2.end()

        render_calls[0] = 0
        with patch.object(delegate, "_RenderCardContent", side_effect=_count):
            vp.repaint()
            QApplication.processEvents()
        self.assertEqual(render_calls[0], 0, msg="foreign-DPR export must not invalidate warm viewport cache")

    def test_paint_pass_opaque_card_bg_skip_matches_full_bg_pixels(self):
        win_opt, _, _, lst_opt = self._build_window(item_count=30)
        win_ref, _, _, lst_ref = self._build_window(item_count=30)
        for win in (win_opt, win_ref):
            win.resize(620, 500)
        QApplication.processEvents()

        dpr = float(lst_opt.viewport().devicePixelRatioF() or 1.0)
        for lst in (lst_opt, lst_ref):
            card0 = lst.itemWidget(lst.item(0))
            for i in range(lst.count()):
                img = QImage(
                    max(1, round(card0.coverW * dpr)),
                    max(1, round(card0.coverH * dpr)),
                    QImage.Format.Format_ARGB32_Premultiplied,
                )
                img.fill(QColor((i * 37) % 255, (i * 73) % 255, (i * 113) % 255))
                img.setDevicePixelRatio(dpr)
                img.setText("bika_rounded", "1")
                lst.itemWidget(lst.item(i)).SetQImage(img)
            lst.viewport().repaint()
            QApplication.processEvents()

        # Verify warm cache actually shrinks the background fill region during BeginPaintPass
        del_opt = lst_opt.itemDelegate()
        full_reg = lst_opt.viewport().rect()
        reduced = del_opt.BeginPaintPass(lst_opt, lst_opt.viewport(), QRegion(full_reg), lst_opt._paintPassId + 1)
        del_opt.EndPaintPass()
        self.assertEqual(del_opt._activePassId, -1)
        full_area = full_reg.width() * full_reg.height()
        reduced_area = sum(rc.width() * rc.height() for rc in reduced)
        self.assertLess(reduced_area, full_area * 0.5, msg="warm opaque card cache must cut majority of bg fill area")

        # Reference widget fills full event region without subtracting opaque card interiors
        del_ref = lst_ref.itemDelegate()
        orig_bp = del_ref.BeginPaintPass
        del_ref.BeginPaintPass = lambda owner, vp, reg, pp: (orig_bp(owner, vp, reg, pp), reg)[1]

        for step_idx in range(12):
            if step_idx in (0, 6):
                for lst in (lst_opt, lst_ref):
                    lst.vScrollBar.ScrollValue(120)
                    lst.vScrollBar._SmoothScrollBar__ticker._timer.stop()
            hov = (step_idx % 5) - 1
            for lst in (lst_opt, lst_ref):
                lst._hoveredRow = hov
                lst.vScrollBar._Advance(1.0 / 120.0)
                QApplication.processEvents()
            self.assertEqual(
                lst_opt.viewport().grab().toImage(),
                lst_ref.viewport().grab().toImage(),
                msg=f"opaque card bg subtraction diverged from full bg fill at step {step_idx}",
            )


    def _large_row_list(self):
        win, _, _, lst = self._build_window(item_count=84)
        if lst.viewport().devicePixelRatioF() != 2.0:
            self.skipTest("Run with QT_SCALE_FACTOR=2 to exercise physical row storage")
        win.resize(1920, 1080)
        QApplication.processEvents()
        for i in range(lst.count()):
            card = lst.itemWidget(lst.item(i))
            image = QImage(card.coverW * 2, card.coverH * 2, QImage.Format_RGB32)
            image.fill(QColor((i * 37) % 255, 90, 130))
            image.setDevicePixelRatio(2)
            image.setText("bika_rounded", "1")
            card.SetQImage(image)
        lst.itemDelegate().ClearCardCache()
        lst.vScrollBar.ResetValue(200)
        lst.viewport().repaint()
        return lst

    def _drain_rows(self, lst):
        delegate = lst.itemDelegate()
        rows = delegate.rowCache
        for _ in range(100):
            QApplication.processEvents()
            self.assertLessEqual(delegate._TotalGlobalCacheBytes(), delegate._GLOBAL_CACHE_MAX_BYTES)
            self.assertLessEqual(delegate._cardCacheBytes + rows.bytes, delegate._CARD_CACHE_MAX_BYTES)
            if not rows._timer.isActive():
                break
        self.assertFalse(rows._timer.isActive())
        self.assertIsNone(rows._building)
        self.assertEqual(rows.bytes, sum(plan.cost for plan in rows._rows))
        self.assertEqual(delegate._cardCacheBytes, sum(e[1] for e in delegate._cardPixmapCache.values()))

    def test_dynamic_rows_batch_prefetch_reverse_and_release(self):
        lst = self._large_row_list()
        vp = lst.viewport()
        sb = lst.vScrollBar
        delegate = lst.itemDelegate()
        rows = delegate.rowCache
        self.assertEqual(len(rows._rows), 0)
        # A single pass must not synchronously assemble a complete row.
        QApplication.processEvents()
        self.assertIsNotNone(rows._building)
        self.assertFalse(rows._rows)
        sb.ResetValue(180)
        self.assertIsNone(rows._building)
        self._drain_rows(lst)
        self.assertTrue(rows._rows)
        for value, direction in ((800, 1), (1800, 1), (3000, 1), (1300, -1)):
            sb.ResetValue(value)
            self._drain_rows(lst)
            self.assertEqual(rows._direction, direction)
            rects = [lst.visualRect(lst.model().index(p.start, 0)) for p in rows._rows]
            self.assertTrue(any(r.intersects(vp.rect()) for r in rects))
            self.assertTrue(any((r.top() >= vp.height() if direction > 0 else r.bottom() < 0)
                                for r in rects), (value, rects))
        # The same pixels are shared by whole-row and single-card paints.
        tiles = [e for e in delegate._cardPixmapCache.values() if isinstance(e[0], RowTile)]
        self.assertTrue(tiles)
        self.assertTrue(all(e[1] == 0 for e in tiles))
        self.assertTrue(all(any(e[0].image is pm for pm in rows._rows.values()) for e in tiles))
        strip = QRegion(0, vp.height() - 10, vp.width(), 10)
        try:
            self.assertEqual(delegate.BeginPaintPass(lst, vp, strip, lst._paintPassId), strip)
            self.assertFalse(delegate._passCacheHits)
        finally:
            delegate.EndPaintPass()
        with patch.object(delegate, "_RenderCardContent", wraps=delegate._RenderCardContent) as render:
            vp.repaint(strip)
            render.assert_not_called()
        lst.hide()
        self.assertFalse(rows._timer.isActive())
        self.assertTrue(lst._hiddenCacheTimer.isActive())
        self.assertGreater(rows.bytes, 0)
        lst._hiddenCacheTimer.start(1)
        _wait(30)
        self.assertEqual(rows.bytes, 0)
        self.assertFalse(any(isinstance(e[0], RowTile) for e in delegate._cardPixmapCache.values()))

    def test_mixed_heights_and_wide_rows_match_uncached_pixels(self):
        lst = self._large_row_list()
        dg = lst.itemDelegate()
        vp = lst.viewport()
        for width, height, mixed in ((2160, 1320, False), (2560, 1440, False), (1920, 1080, True)):
            lst.window().resize(width, height)
            if mixed:
                for i in range(0, lst.count(), 2):
                    lst.itemWidget(lst.item(i)).SetTitle("A long two-line book title with several words more")
            lst.doItemsLayout()
            QApplication.processEvents()
            dg.ClearCardCache()
            lst.vScrollBar.ResetValue(200)
            vp.repaint()
            self._drain_rows(lst)
            self.assertTrue(dg.rowCache._rows, width)
            if mixed:
                self.assertNotEqual(lst.item(0).sizeHint().height(), lst.item(1).sizeHint().height())
                # 视口左上角落在短标题下方的空白区，仍需找到同行其他卡片。
                lst.vScrollBar.ResetValue(lst.item(0).sizeHint().height() + lst.item(1).sizeHint().height() + 1)
                self._drain_rows(lst)
                self.assertTrue(any(7 in p.indices for p in dg.rowCache._rows))
            lst.vScrollBar._subOffset = -0.5
            cached = vp.grab().toImage()
            dg.ClearCardCache()
            with patch.object(dg.rowCache, "enabled", False):
                original = vp.grab().toImage()
            self.assertEqual(cached, original, width)

    def test_rows_survive_small_resize_hide_and_single_card_changes(self):
        lst = self._large_row_list()
        self._drain_rows(lst)
        dg = lst.itemDelegate()
        rendered = []
        original = dg._RenderCardContent

        def observe(*args):
            rendered.append(args[2].index)
            return original(*args)

        with patch.object(dg, "_RenderCardContent", side_effect=observe):
            lst.window().resize(1919, 1080)
            self._drain_rows(lst)
            lst.hide()
            lst.show()
            self._drain_rows(lst)
            lst.viewport().repaint()
            self.assertFalse(lst._hiddenCacheTimer.isActive())
            self.assertEqual(rendered, [])
            card = lst.itemWidget(lst.item(8))
            card.SetTitle("Changed")
            self._drain_rows(lst)
            self.assertEqual(rendered, [8])
            rendered.clear()
            card.SetSelect(True)
            self._drain_rows(lst)
            lst.viewport().repaint()
            self.assertEqual(rendered, [8])

    def test_hidden_books_replan_without_scrolling(self):
        lst = self._large_row_list()
        self._drain_rows(lst)
        dg = lst.itemDelegate()
        for i in range(1, 22):
            lst.DelBookID(f"id_{i}")
        self._drain_rows(lst)
        self.assertTrue(any(p.indices[:2] == (0, 22) for p in dg.rowCache._rows))
        with patch.object(dg, "_RenderCardContent", wraps=dg._RenderCardContent) as render:
            lst.viewport().repaint()
            lst.viewport().repaint()
            render.assert_not_called()

    def test_cover_dpr_refresh_only_visible_and_rejects_old_callbacks(self):
        _, _, _, lst = self._build_window(item_count=84)
        dpr = lst.viewport().devicePixelRatioF()
        old = 1.0 if dpr != 1 else 2.0
        cards = [lst.itemWidget(lst.item(i)) for i in (0, 83)]

        def image(ratio):
            img = QImage(round(250 * ratio), round(340 * ratio), QImage.Format_RGB32)
            img.fill(QColor("red"))
            img.setDevicePixelRatio(ratio)
            img.setText("bika_rounded", "1")
            return img

        for card in cards:
            card.SetPicture(b"source")
            card.SetQImage(image(old))
        with patch.object(lst, "AddQImageTask", side_effect=[11, 12, 13]) as submit, \
                patch.object(lst, "ClearQImageTaskById") as cancel:
            QApplication.sendEvent(lst, QEvent(QEvent.Type.DevicePixelRatioChange))
            lst.viewport().repaint()
            _wait(30)
            lst.viewport().repaint()
            _wait(30)
            self.assertEqual(submit.call_count, 1)
            args = submit.call_args.args
            self.assertEqual(args[1], dpr)
            lst.Waifu2xPictureBack(b"enhanced", 0, lst.model().index(0, 0), 0)
            cancel.assert_called_once_with(11)
            args[5](image(old), args[6])
            self.assertEqual(cards[0].cacheImageTaskId, 12)
            new = submit.call_args.args
            new[5](image(dpr), new[6])
            self.assertEqual(cards[0]._roundedPixmap.devicePixelRatio(), dpr)
            lst.vScrollBar.ResetValue(lst.vScrollBar.maximum())
            lst.viewport().repaint()
            _wait(30)
            self.assertEqual(submit.call_count, 3)
            self.assertEqual(cards[1].cacheImageTaskId, 13)

    def test_dynamic_rows_match_uncached_pixels_after_changes(self):
        lst = self._large_row_list()
        vp = lst.viewport()
        delegate = lst.itemDelegate()
        rows = delegate.rowCache
        self._drain_rows(lst)
        draws = []
        orig = rows.draw

        def observed(*args):
            result = orig(*args)
            draws.append(len(result))
            return result

        def compare():
            with patch.object(rows, "draw", side_effect=observed):
                full = vp.grab().toImage()
            with patch.object(rows, "draw", return_value=set()):
                tiles = vp.grab().toImage()
            delegate.ClearCardCache()
            with patch.object(rows, "enabled", False):
                original = vp.grab().toImage()
            self.assertEqual(full, original)
            self.assertEqual(tiles, original)
            vp.repaint()
            self._drain_rows(lst)

        compare()
        self.assertGreater(draws[-1], 0)
        lst.vScrollBar._subOffset = -0.5
        lst._UpdateHoverRow(10)
        compare()
        lst._UpdateHoverRow(-1)
        card = lst.GetCardData(lst.item(10))
        card.SetTitle("Changed during row reuse")
        compare()
        card.SetSelect(True)
        compare()
        card.SetSelect(None)
        lst.item(0).setHidden(True)
        QApplication.processEvents()
        compare()
        lst.clear()
        self.assertEqual(rows.bytes, 0)
        self.assertFalse(rows._timer.isActive())

    def test_directional_cover_loading_and_shared_row_budget(self):
        lst = self._large_row_list()
        self._drain_rows(lst)
        dg = lst.itemDelegate()
        # 7 cards per line. At 200 px, rows 0..27 are visible, 28..34 are next.
        loaded = []
        lst.LoadingPicture = loaded.append
        for i in range(28, 49):
            card = lst.GetCardData(lst.item(i))
            card.url = f"test/{i}"
            card._roundedPixmap = None
            card.isLoadPicture = False
        with patch.object(config, "IsLoadingPicture", True):
            dg.ClearCardCache()
            lst.vScrollBar.ResetValue(0)
            lst.vScrollBar.ResetValue(200)
            lst.viewport().repaint()
            _wait(40)
            self.assertEqual(loaded, list(range(28, 35)))
            lst.viewport().repaint()
            _wait(20)
            self.assertEqual(len(loaded), 7)
        self.assertGreater(dg.rowCache.bytes, 0)
        # Another list may reclaim offscreen rows, but not evict visible slices.
        visible = {key for key, entry in dg._cardPixmapCache.items() if entry[3] < 28}
        other = self._large_row_list()
        self._drain_rows(other)
        self.assertTrue(visible.issubset(dg._cardPixmapCache))
        self.assertLessEqual(dg._TotalGlobalCacheBytes(), dg._GLOBAL_CACHE_MAX_BYTES)
        lst.hide()
        self._drain_rows(other)
        self.assertTrue(other.itemDelegate().rowCache._rows)
        self.assertEqual(dg.rowCache.bytes, 0)
        other.clear()
        self.assertEqual(other.itemDelegate().rowCache.bytes, 0)


if __name__ == "__main__":
    unittest.main()
