from collections import deque
import ctypes
import sys
import threading
import time
import weakref

from PySide6.QtCore import QElapsedTimer, QObject, QTimer, Qt, Signal
from PySide6.QtWidgets import QApplication

try:
    from shiboken6 import isValid as _isQtObjectValid
except Exception:
    _isQtObjectValid = None


def _IsSubscriberAlive(sub) -> bool:
    if sub is None:
        return False
    if isinstance(sub, QObject) and _isQtObjectValid is not None:
        try:
            return bool(_isQtObjectValid(sub))
        except Exception:
            return False
    return True


def GetWidgetRefreshRate(widget=None) -> float:
    """Return the monitor refresh rate (clamped to [60, 480] Hz) for widget or primary screen."""
    rate = 0.0
    try:
        win = (
            widget.window()
            if _IsSubscriberAlive(widget) and hasattr(widget, "window")
            else None
        )
        if _IsSubscriberAlive(win):
            handle = win.windowHandle()
            if handle is not None and handle.screen() is not None:
                rate = float(handle.screen().refreshRate())
    except Exception:
        rate = 0.0
    if rate <= 0.0:
        try:
            screen = QApplication.primaryScreen()
            if screen is not None:
                rate = float(screen.refreshRate())
        except Exception:
            rate = 0.0
    if rate < 60.0:
        return 60.0
    if rate > 480.0:
        return 480.0
    return rate


class DwmVsyncPacer(QObject):
    """Windows DWM VSync pacer backed by a single idle-parked daemon thread calling DwmFlush().

    Eliminates integer-millisecond QTimer vs monitor refresh-rate beat drift (e.g. 8ms/125Hz
    against a 120Hz monitor) without requiring OpenGL or GPU driver support. Automatically
    falls back to QTimer on non-Windows platforms, offscreen tests, or if DwmFlush fails.
    """

    vsyncTick = Signal()
    dwmFailed = Signal()

    _ERROR_LOG_INTERVAL_NS = 5_000_000_000
    _instance = None

    @classmethod
    def Instance(cls):
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def __init__(self):
        super().__init__()
        self._lock = threading.Lock()
        self._subscribers = {}  # id(sub) -> weakref.ref(sub)
        self._errorLogState = {}  # id(sub) -> [errType, lastLogNs, suppressedCount]
        self._activeEvent = threading.Event()
        self._stop = False
        self._pending = False
        self._pendingTickNs = 0
        self._coalescedTicks = 0
        self._lastCoalescedTicks = 0
        self._totalCoalescedTicks = 0
        self._fallbackReason = ""
        self._thread = None
        self._dwm = None
        self._available = False

        if sys.platform != "win32":
            self._fallbackReason = "non-windows"
        else:
            app = QApplication.instance()
            plat = app.platformName().lower() if app is not None else ""
            if plat == "offscreen":
                self._fallbackReason = "offscreen"
            else:
                try:
                    dwm = ctypes.windll.dwmapi
                    _ = dwm.DwmFlush
                    self._dwm = dwm
                    self._available = True
                    if app is not None:
                        app.aboutToQuit.connect(self.Shutdown)
                except Exception:
                    self._available = False
                    self._fallbackReason = "dwm-unavailable"

        self.vsyncTick.connect(self._DispatchTick, Qt.ConnectionType.QueuedConnection)
        self.dwmFailed.connect(self._OnDwmFailed, Qt.ConnectionType.QueuedConnection)

    def IsAvailable(self) -> bool:
        return self._available and not self._stop

    def Subscribe(self, subscriber) -> bool:
        if not self.IsAvailable():
            return False
        subKey = id(subscriber)
        try:
            ref = weakref.ref(subscriber, lambda _r, k=subKey: self._OnSubscriberGone(k))
        except TypeError:
            ref = lambda s=subscriber: s
        with self._lock:
            self._subscribers[subKey] = ref
            if self._thread is None:
                self._thread = threading.Thread(
                    target=self._Loop,
                    name="SmoothScroll-VSync",
                    daemon=True,
                )
                self._thread.start()
            self._activeEvent.set()
        return True

    def _OnSubscriberGone(self, subKey: int) -> None:
        with self._lock:
            self._subscribers.pop(subKey, None)
            self._errorLogState.pop(subKey, None)
            if not self._subscribers:
                self._activeEvent.clear()

    def Unsubscribe(self, subscriber) -> None:
        subKey = id(subscriber)
        with self._lock:
            self._subscribers.pop(subKey, None)
            self._errorLogState.pop(subKey, None)
            if not self._subscribers:
                self._activeEvent.clear()

    def Shutdown(self) -> None:
        self._stop = True
        self._available = False
        with self._lock:
            self._subscribers.clear()
            self._errorLogState.clear()
        self._activeEvent.set()

    def _Loop(self) -> None:
        while not self._stop:
            self._activeEvent.wait()
            if self._stop:
                break
            try:
                hr = self._dwm.DwmFlush()
            except Exception:
                hr = -1
            if self._stop:
                break
            if hr != 0:
                self._available = False
                self._fallbackReason = f"dwm-flush-failed:{hr}"
                self._activeEvent.clear()
                self.dwmFailed.emit()
                break
            tickNs = time.perf_counter_ns()
            emit = False
            with self._lock:
                if not self._subscribers:
                    continue
                self._pendingTickNs = tickNs
                if self._pending:
                    self._coalescedTicks += 1
                    self._totalCoalescedTicks += 1
                else:
                    self._pending = True
                    emit = True
            if not emit:
                continue
            try:
                self.vsyncTick.emit()
            except Exception:
                self._available = False
                self._fallbackReason = "emit-failed"
                self._activeEvent.clear()
                self.dwmFailed.emit()
                break

    def _LogSubscriberError(self, subKey: int, err: Exception, nowNs: int) -> None:
        errType = type(err)
        shouldLog = False
        suppressedToReport = 0
        prevErrName = ""
        with self._lock:
            state = self._errorLogState.get(subKey)
            if state is None:
                self._errorLogState[subKey] = [errType, nowNs, 0]
                shouldLog = True
            elif state[0] is not errType:
                suppressedToReport = state[2]
                prevErrName = state[0].__name__
                self._errorLogState[subKey] = [errType, nowNs, 0]
                shouldLog = True
            elif (nowNs - state[1]) >= self._ERROR_LOG_INTERVAL_NS:
                suppressedToReport = state[2]
                prevErrName = state[0].__name__
                state[1] = nowNs
                state[2] = 0
                shouldLog = True
            else:
                state[2] += 1
        if shouldLog:
            try:
                from tools.log import Log
                if suppressedToReport > 0:
                    Log.Warn(
                        f"DwmVsyncPacer suppressed {suppressedToReport} repeated "
                        f"{prevErrName} callback error(s)"
                    )
                Log.Error(err)
            except Exception:
                pass

    def _ClearSubscriberError(self, subKey: int) -> None:
        suppressedToReport = 0
        prevErrName = ""
        with self._lock:
            state = self._errorLogState.pop(subKey, None)
            if state is not None and state[2] > 0:
                suppressedToReport = state[2]
                prevErrName = state[0].__name__
        if suppressedToReport > 0:
            try:
                from tools.log import Log
                Log.Warn(
                    f"DwmVsyncPacer subscriber recovered after suppressing "
                    f"{suppressedToReport} repeated {prevErrName} callback error(s)"
                )
            except Exception:
                pass

    def _DispatchTick(self) -> None:
        with self._lock:
            self._pending = False
            nowNs = self._pendingTickNs or time.perf_counter_ns()
            self._pendingTickNs = 0
            self._lastCoalescedTicks = self._coalescedTicks
            self._coalescedTicks = 0
            items = list(self._subscribers.items())
        dead = []
        for subKey, ref in items:
            sub = ref()
            if not _IsSubscriberAlive(sub):
                dead.append(subKey)
                continue
            try:
                sub._OnVsyncTick(nowNs)
            except Exception as err:
                if not _IsSubscriberAlive(sub):
                    dead.append(subKey)
                else:
                    self._LogSubscriberError(subKey, err, nowNs)
            else:
                if subKey in self._errorLogState:
                    self._ClearSubscriberError(subKey)
        if dead:
            with self._lock:
                for subKey in dead:
                    self._subscribers.pop(subKey, None)
                    self._errorLogState.pop(subKey, None)
                if not self._subscribers:
                    self._activeEvent.clear()

    def _OnDwmFailed(self) -> None:
        with self._lock:
            self._pending = False
            self._pendingTickNs = 0
            self._coalescedTicks = 0
            items = list(self._subscribers.items())
            self._subscribers.clear()
            self._errorLogState.clear()
        for _, ref in items:
            sub = ref()
            if not _IsSubscriberAlive(sub):
                continue
            try:
                sub._FallbackToTimer()
            except Exception as err:
                if _IsSubscriberAlive(sub):
                    try:
                        from tools.log import Log
                        Log.Error(err)
                    except Exception:
                        pass


class VsyncTicker(QObject):
    """Per-frame callback driver locked to Windows DWM VSync with automatic QTimer fallback."""

    def __init__(self, callback, widget=None, parent=None, dtMax: float = 0.05):
        super().__init__(parent)
        try:
            self._callbackRef = weakref.WeakMethod(callback)
            self._callbackStrong = None
        except TypeError:
            self._callbackRef = None
            self._callbackStrong = callback
        self._widgetRef = weakref.ref(widget) if widget is not None else None
        self._dtMax = float(dtMax)
        self._active = False
        self._usingVsync = False
        self._lastNs = 0
        self._startNs = 0
        self._snapResidual = 0.0
        self._snapUnlocked = False
        self._mismatchStreak = 0
        self._mismatchSign = 0
        self._matchStreak = 0
        self._errWindow = deque(maxlen=16)

        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._OnTimerTick)
        self._clock = QElapsedTimer()

    def _InvokeCallback(self, dt: float) -> None:
        cb = self._callbackRef() if self._callbackRef is not None else self._callbackStrong
        if cb is None:
            self.stop()
            return
        cb(dt)

    def isActive(self) -> bool:
        return self._active

    def _GetWidget(self):
        return self._widgetRef() if self._widgetRef is not None else None

    def _GetRefreshRate(self) -> float:
        w = self._GetWidget()
        if w is not None and hasattr(w, "_GetRefreshRate"):
            try:
                return float(w._GetRefreshRate())
            except RuntimeError:
                pass
        return GetWidgetRefreshRate(w)

    def _UpdateTimerInterval(self) -> int:
        hz = self._GetRefreshRate()
        intervalMs = max(2, int(round(1000.0 / hz)))
        if self._timer.interval() != intervalMs:
            self._timer.setInterval(intervalMs)
        return intervalMs

    def _ResetSnapState(self) -> None:
        self._snapResidual = 0.0
        self._snapUnlocked = False
        self._mismatchStreak = 0
        self._mismatchSign = 0
        self._matchStreak = 0
        self._errWindow.clear()

    def _BleedResidual(self, period: float) -> float:
        if self._snapResidual == 0.0:
            return 0.0
        maxBleed = 0.05 * period
        if abs(self._snapResidual) <= maxBleed:
            bleed = self._snapResidual
            self._snapResidual = 0.0
        elif self._snapResidual > 0.0:
            bleed = maxBleed
            self._snapResidual -= maxBleed
        else:
            bleed = -maxBleed
            self._snapResidual += maxBleed
        return bleed

    def start(self) -> None:
        if self._active:
            return
        self._active = True
        self._ResetSnapState()
        pacer = DwmVsyncPacer.Instance()
        if pacer.Subscribe(self):
            self._usingVsync = True
            # 首帧置 0，让第一次 VBlank 使用标准单帧周期 1/Hz，避免滚轮触发与 VBlank 相位随机导致的极小首步；
            # 同时记录 _startNs，跳过早于本次 start() 积压在队列里的旧时间戳。
            self._lastNs = 0
            self._startNs = time.perf_counter_ns()
        else:
            self._usingVsync = False
            self._clock.start()
            self._lastNs = 0
            self._startNs = 0
            self._UpdateTimerInterval()
            self._timer.start()

    def stop(self) -> None:
        self._active = False
        self._lastNs = 0
        self._startNs = 0
        self._ResetSnapState()
        if self._usingVsync:
            DwmVsyncPacer.Instance().Unsubscribe(self)
            self._usingVsync = False
        if self._timer.isActive():
            self._timer.stop()

    def _FallbackToTimer(self) -> None:
        self._usingVsync = False
        self._startNs = 0
        self._ResetSnapState()
        if self._active:
            self._clock.start()
            self._lastNs = 0
            self._UpdateTimerInterval()
            if not self._timer.isActive():
                self._timer.start()

    def _OnVsyncTick(self, nowNs: int) -> None:
        if not self._active or not self._usingVsync:
            return
        period = 1.0 / self._GetRefreshRate()
        if self._lastNs == 0:
            if self._startNs > 0 and nowNs < self._startNs:
                return
            dt = min(self._dtMax, period)
            self._lastNs = nowNs
            self._ResetSnapState()
            self._InvokeCallback(dt)
            return

        rawDelta = (nowNs - self._lastNs) / 1_000_000_000.0
        if rawDelta <= 0.0:
            return
        rawDt = max(0.001, rawDelta)
        self._lastNs = nowNs

        if rawDt >= self._dtMax:
            self._snapResidual = 0.0
            self._mismatchStreak = 0
            self._mismatchSign = 0
            self._matchStreak = 0
            self._errWindow.clear()
            self._InvokeCallback(self._dtMax)
            return

        nearestFrames = max(1, int(round(rawDt / period)))
        rawErr = rawDt - nearestFrames * period
        self._errWindow.append((rawErr, nearestFrames))
        winCount = len(self._errWindow)
        winFrames = sum(f for _, f in self._errWindow)
        winErr = sum(e for e, _ in self._errWindow)
        meanBiasRatio = abs(winErr / winFrames) / period if winFrames > 0 else 0.0

        if self._snapUnlocked:
            bleed = self._BleedResidual(period)
            dt = min(self._dtMax, max(0.001, rawDt + bleed))
            if abs(rawErr) <= 0.08 * period:
                self._matchStreak += 1
                if (
                    self._matchStreak >= 12
                    and winCount >= 12
                    and meanBiasRatio <= 0.008
                    and abs(self._snapResidual) <= 1e-9
                ):
                    self._snapUnlocked = False
                    self._mismatchStreak = 0
                    self._mismatchSign = 0
                    self._matchStreak = 0
            else:
                self._matchStreak = 0
            self._InvokeCallback(dt)
            return

        # 吸收 DwmFlush 线程唤醒 ±0.5ms 系统调度抖动并保留余差：
        # 零均值抖动下锁定精确刷新周期倍，防止收尾阶段 1px 步长撕成 0/2px 颤抖；
        # 若出现持续单向失配（混刷多屏 / VRR / 小幅刷新率偏差），通过滑窗均值偏差
        # 识别并退出吸附，同时限速释放余差，避免单帧集中补偿造成周期性顿挫。
        effectiveDt = rawDt + self._snapResidual
        frames = int(round(effectiveDt / period))
        effErr = effectiveDt - frames * period

        if abs(rawErr) > 0.08 * period:
            sign = 1 if rawErr > 0 else -1
            if sign == self._mismatchSign:
                self._mismatchStreak += 1
            else:
                self._mismatchSign = sign
                self._mismatchStreak = 1
        else:
            self._mismatchStreak = 0
            self._mismatchSign = 0

        sustainedMismatch = (
            winCount >= 8
            and meanBiasRatio > 0.016
            and abs(winErr) >= max(0.20 * period, 0.0012)
        )

        if sustainedMismatch:
            self._snapUnlocked = True
            self._matchStreak = 0
            bleed = self._BleedResidual(period)
            dt = min(self._dtMax, max(0.001, rawDt + bleed))
        elif frames >= 1 and abs(effErr) <= 0.25 * period and self._mismatchStreak < 3:
            snapped = frames * period
            if snapped > self._dtMax:
                dt = self._dtMax
                self._snapResidual = 0.0
            else:
                dt = snapped
                self._snapResidual = effErr
        elif abs(rawErr) <= 0.25 * period and self._mismatchStreak < 2:
            bleed = self._BleedResidual(period)
            dt = min(self._dtMax, max(0.001, rawDt + bleed))
        else:
            if self._mismatchStreak >= 2:
                self._snapUnlocked = True
                self._matchStreak = 0
                bleed = self._BleedResidual(period)
                dt = min(self._dtMax, max(0.001, rawDt + bleed))
            else:
                dt = min(self._dtMax, max(0.001, effectiveDt))
                self._snapResidual = 0.0

        self._InvokeCallback(dt)

    def _OnTimerTick(self) -> None:
        if not self._active or self._usingVsync:
            self._timer.stop()
            return
        self._UpdateTimerInterval()
        nowNs = self._clock.nsecsElapsed() if self._clock.isValid() else self._lastNs + self._timer.interval() * 1_000_000
        dt = min(self._dtMax, max(0.001, (nowNs - self._lastNs) / 1_000_000_000.0))
        self._lastNs = nowNs
        self._InvokeCallback(dt)


def _EaseOutCubic(t: float) -> float:
    return 1.0 - (1.0 - t) ** 3


class VsyncEasingAnimation(QObject):
    """VSync-paced float easing animation (replaces 60Hz QVariantAnimation/QPropertyAnimation for 120Hz+ smoothness)."""

    valueChanged = Signal(float)
    progressChanged = Signal(float)
    finished = Signal()

    def __init__(self, widget=None, parent=None, easing=None):
        super().__init__(parent)
        self._startVal = 0.0
        self._endVal = 1.0
        self._durationMs = 220.0
        self._elapsedMs = 0.0
        self._easing = easing if callable(easing) else _EaseOutCubic
        self._ticker = VsyncTicker(self._OnStep, widget=widget, parent=self)

    def setStartValue(self, val: float) -> None:
        self._startVal = float(val)

    def setEndValue(self, val: float) -> None:
        self._endVal = float(val)

    def setDuration(self, ms: int) -> None:
        self._durationMs = max(1.0, float(ms))

    def setEasing(self, easing) -> None:
        self._easing = easing if callable(easing) else _EaseOutCubic

    def isRunning(self) -> bool:
        return self._ticker.isActive()

    def start(self) -> None:
        self._elapsedMs = 0.0
        self._ticker.start()

    def stop(self) -> None:
        self._ticker.stop()

    def _OnStep(self, dt: float) -> None:
        self._elapsedMs += dt * 1000.0
        t = min(1.0, self._elapsedMs / self._durationMs)
        eased = float(self._easing(t))
        val = self._startVal + (self._endVal - self._startVal) * eased
        if t >= 1.0:
            self._ticker.stop()
            self.progressChanged.emit(1.0)
            self.valueChanged.emit(self._endVal)
            self.finished.emit()
        else:
            self.progressChanged.emit(t)
            self.valueChanged.emit(val)
