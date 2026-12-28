import math
import weakref

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QScrollBar

from component.scroll.vsync_pacer import (
    DwmVsyncPacer as _DwmVsyncPacer,
    GetWidgetRefreshRate,
    VsyncTicker,
)


class SmoothScrollBar(QScrollBar):
    MoveEvent = Signal()
    # Exponential smoothing with a minimum-speed finish floor so scrolling glides
    # smoothly across consecutive wheel ticks and stops crisply without late 1px twitches.
    SMOOTHING_RATE = 10.5
    MIN_FINISH_SPEED = 95.0
    SNAP_EPSILON = 0.5

    def __init__(self, parent=None):
        QScrollBar.__init__(self, parent)
        self.__ticker = VsyncTicker(
            self._Advance,
            widget=self,
            parent=self,
            dtMax=0.05,
        )
        self.__smoothingRate = self.SMOOTHING_RATE
        self.__currentPos = float(self.value())
        self.__endValue = float(self.value())
        self.__value = self.value()
        self._subOffset = 0.0
        self._subPixelViewportRef = None

    @property
    def subOffset(self) -> float:
        return self._subOffset

    def SetSubPixelViewport(self, viewport) -> None:
        self._subPixelViewportRef = weakref.ref(viewport) if viewport is not None else None
        if viewport is None:
            self._subOffset = 0.0

    def _GetSubPixelViewport(self):
        return self._subPixelViewportRef() if self._subPixelViewportRef is not None else None

    def _ClearSubOffset(self) -> None:
        if abs(self._subOffset) > 1e-9:
            self._subOffset = 0.0
            vp = self._GetSubPixelViewport()
            if vp is not None:
                try:
                    vp.update()
                except RuntimeError:
                    pass

    def _GetRefreshRate(self) -> float:
        return GetWidgetRefreshRate(self)

    def _UpdateTimerInterval(self) -> int:
        return self.__ticker._UpdateTimerInterval()

    def _StopDriver(self):
        self.__ticker.stop()
        self._ClearSubOffset()

    def _Advance(self, dt: float):
        clampedTarget = max(self.minimum(), min(self.maximum(), int(round(self.__endValue))))
        if not self.isVisible():
            self._StopDriver()
            QScrollBar.setValue(self, clampedTarget)
            self.__value = self.value()
            self.__currentPos = float(self.__value)
            self.MoveEvent.emit()
            return

        hz = self.__ticker._GetRefreshRate()
        vp = self._GetSubPixelViewport()
        dpr = 1.0
        useSubPixel = False
        if vp is not None:
            try:
                dpr = float(vp.devicePixelRatioF() or 1.0)
                useSubPixel = dpr > 1.0 + 1e-6
            except RuntimeError:
                vp = None

        if useSubPixel:
            physStepPerFrame = max(1, int(round(120.0 / hz)))
            minSpeed = (physStepPerFrame * hz) / dpr
            snapEps = min(self.SNAP_EPSILON, 0.5 / dpr)
        else:
            stepPerFrame = max(1, int(round(120.0 / hz)))
            minSpeed = stepPerFrame * hz
            snapEps = self.SNAP_EPSILON

        diff = clampedTarget - self.__currentPos
        if abs(diff) <= snapEps:
            self.__currentPos = float(clampedTarget)
        else:
            step = diff * (1.0 - math.exp(-self.__smoothingRate * dt))
            minStep = minSpeed * dt
            if abs(step) < minStep:
                step = math.copysign(min(abs(diff), minStep), diff)
            self.__currentPos += step
            if abs(clampedTarget - self.__currentPos) <= snapEps:
                self.__currentPos = float(clampedTarget)

        def _finish_at_target():
            oldSub = self._subOffset
            self._subOffset = 0.0
            if self.value() != clampedTarget:
                QScrollBar.setValue(self, clampedTarget)
            if vp is not None and abs(oldSub) > 1e-9:
                try:
                    vp.update()
                except RuntimeError:
                    pass
            self.__ticker.stop()
            self.__value = self.value()
            self.__currentPos = float(self.__value)
            self.MoveEvent.emit()

        if abs(clampedTarget - self.__currentPos) <= snapEps:
            _finish_at_target()
            return

        if useSubPixel:
            # 与 ComicItemDelegate.paint 使用同一负向取整规则（-floor(-x*dpr+0.5)），
            # 确保半物理像素边界处（如 175% 下 2->122）收尾与实际渲染像素严格一致，不出现末两帧重复画面。
            targetPhys = -math.floor(-clampedTarget * dpr + 0.5)
            snappedPhys = -math.floor(-self.__currentPos * dpr + 0.5)
            if snappedPhys == targetPhys or (diff > 0 and snappedPhys >= targetPhys) or (diff < 0 and snappedPhys <= targetPhys):
                _finish_at_target()
                return
            snapped = snappedPhys / dpr
            snapped = max(float(self.minimum()), min(float(self.maximum()), snapped))
            nextVal = max(self.minimum(), min(self.maximum(), int(math.floor(snapped + 0.5))))
            newSub = snapped - nextVal
            if abs(newSub) < 1e-9:
                newSub = 0.0
            oldSub = self._subOffset
            self._subOffset = newSub
            if nextVal != self.value():
                QScrollBar.setValue(self, nextVal)
            if vp is not None and abs(newSub - oldSub) > 1e-9:
                try:
                    vp.update()
                except RuntimeError:
                    pass
        else:
            self._subOffset = 0.0
            nextVal = max(self.minimum(), min(self.maximum(), int(math.floor(self.__currentPos + 0.5))))
            if nextVal != self.value():
                QScrollBar.setValue(self, nextVal)

    def setValue(self, value):
        target = max(self.minimum(), min(self.maximum(), int(round(value))))
        isAnimating = self.__ticker.isActive()
        if target == self.value() and (not isAnimating or abs(self.__currentPos - target) <= self.SNAP_EPSILON):
            self._StopDriver()
            self.__value = target
            self.__currentPos = float(target)
            return
        if not self.isVisible():
            self._StopDriver()
            QScrollBar.setValue(self, target)
            self.__value = self.value()
            self.__currentPos = float(self.__value)
            self.MoveEvent.emit()
            return
        self.MoveEvent.emit()
        self.__endValue = float(target)
        self.__value = target
        if not isAnimating:
            self.__currentPos = float(self.value())
            self.__ticker.start()

    def ScrollValue(self, value):
        if not self.__ticker.isActive():
            self.__value = self.value()
        else:
            rem = self.__endValue - self.__currentPos
            # 反向输入时取消尚未走完的原方向距离，避免反向滚动仍继续向前滑的延迟感
            if rem * value < 0.0:
                self.__value = self.__currentPos
        self.__value += value
        self.__value = max(self.minimum(), self.__value)
        self.__value = min(self.maximum(), self.__value)
        self.setValue(self.__value)

    def ScrollTo(self, value):
        self.__value = value
        self.__value = max(self.minimum(), self.__value)
        self.__value = min(self.maximum(), self.__value)
        self.setValue(self.__value)

    def Stop(self):
        self._StopDriver()
        self.__value = self.value()
        self.__currentPos = float(self.__value)

    def ResetValue(self, value):
        self._StopDriver()
        target = max(self.minimum(), min(self.maximum(), int(round(value))))
        QScrollBar.setValue(self, target)
        self.__value = self.value()
        self.__currentPos = float(self.__value)

    def hideEvent(self, event):
        self.Stop()
        QScrollBar.hideEvent(self, event)

    def mousePressEvent(self, event):
        self._StopDriver()
        QScrollBar.mousePressEvent(self, event)
        self.__value = self.value()
        self.__currentPos = float(self.__value)

    def mouseReleaseEvent(self, event):
        self._StopDriver()
        QScrollBar.mouseReleaseEvent(self, event)
        self.__value = self.value()
        self.__currentPos = float(self.__value)

    def mouseMoveEvent(self, event):
        self._StopDriver()
        QScrollBar.mouseMoveEvent(self, event)
        self.__value = self.value()
        self.__currentPos = float(self.__value)
