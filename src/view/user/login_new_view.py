import base64
import time

from PySide6 import QtWidgets
from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QPixmap

from component.dialog.base_mask_dialog import BaseMaskDialog
from component.label.gif_label import GifLabel
from config.global_config import GlobalConfig
from config.setting import Setting
from interface.ui_login_new import Ui_LoginNew
from qt_owner import QtOwner
from server import req
from task.qt_task import QtTaskBase
from tools.log import Log
from tools.str import Str
from view.user.login_new_widget import LoginNewWidget
from view.user.login_proxy_new_widget import LoginProxyNewWidget
from view.user.register_new_widget import RegisterNewWidget
from view.user.user_manager_new_widget import UserManagerNewWidget


class LoginNewView(QtWidgets.QWidget, Ui_LoginNew, QtTaskBase):

    def __init__(self):
        super(self.__class__, self).__init__()
        Ui_LoginNew.__init__(self)
        QtTaskBase.__init__(self)
        self.setupUi(self)
        self.widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.widget.setMinimumWidth(340)
        self.widget.setMaximumWidth(400)
        self._InitLoginMascot()
        self.tabWidget.setCurrentIndex(0)
        self.tabWidget.currentChanged.connect(self.CheckInit)
        self.loginWidget = LoginNewWidget(self)
        self.proxyWidget = LoginProxyNewWidget(self)
        self.registerWidget = RegisterNewWidget(self)
        self.userManagerWidget = UserManagerNewWidget(self)
        self.isInit = False
        self.echConfigIndex = 0
        self.dohDomainList = []
        # 每5分钟更新echconfig
        self.timer = QTimer(self)
        self.timer.setInterval(1000*(15*60))
        self.timer.timeout.connect(self.HourTimeOut)

    def retranslateUi(self, Nas):
        self.tab_4.setStyleSheet("")
        Ui_LoginNew.retranslateUi(self, self)
        if hasattr(self, "proxyWidget") and self.proxyWidget:
            self.proxyWidget.RefreshRouteBaseTexts()

    def SwitchCurrent(self, **kwargs):
        if not self.isInit:
            self.isInit = True
            self.Init()
        refresh = kwargs.get("refresh")
        index = kwargs.get("page")
        if not refresh:
            return
        if index != None:
            self.tabWidget.setCurrentIndex(index)
        self.CheckInit()
        pass

    def CheckInit(self):
        if self.tabWidget.currentIndex() == 3:
            self.proxyWidget.Init()
        elif self.tabWidget.currentIndex() == 1:
            self.registerWidget.Init()
        elif self.tabWidget.currentIndex() == 0:
            self.loginWidget.Init()

    def Init(self):
        self.timer.start()
        self.InitEchConfig()
        self.proxyWidget.InitDohDns(force=True)

    def HourTimeOut(self):
        self.InitEchConfig()
        self.proxyWidget.InitDohDns(force=True)

    def InitEchConfig(self):
        # self.echConfigIndex = 0
        self.dohDomainList = GlobalConfig.DohUrlList.value[:]
        if Setting.DohAddress.value and Setting.DohAddress.value in self.dohDomainList:
            self.dohDomainList.remove(Setting.DohAddress.value)
        if Setting.DohAddress.value:
            self.dohDomainList.insert(0, Setting.DohAddress.value)
        if not self.dohDomainList:
            return
        request = req.GetEchConfigReq(GlobalConfig.EchDomain.value, self.dohDomainList)
        self.AddHttpTask(request, self.InitEchConfigBack)

    def InitEchConfigBack(self, raw):
        try:
            st = raw.get("st")
            data = raw.get('data')
            if st != Str.Ok or not data:
                self.echTick.setText("error")
                self.echTick.setStyleSheet("background-color:transparent;color:{}".format("#d71345"))
                Log.Warn("not fetch ech config")
                self.timer.stop()
                self.timer.setInterval(1000*(1*60))
                self.timer.start()
            else:
                QtOwner().echConfig = data
                day = time.strftime(Str.GetStr(Str.UpdateTime)+'：%Y-%m-%d-%H:%M:%S', time.localtime(time.time()))
                self.echTick.setText(day),
                self.echTick.setStyleSheet("background-color:transparent;color:{}".format(QtOwner().GetThemeColor()))
                Log.Info(f"update ech config, {data}")
                self.timer.stop()
                self.timer.setInterval(1000 * (15 * 60))
                self.timer.start()
        except Exception as es:
            Log.Error(es)

    def _LoadMascotPixmap(self, resourcePath: str, dpr: float = 2.0):
        pixmap = QPixmap(resourcePath)
        if pixmap.isNull():
            Log.Warn(f"mascot pixmap missing: {resourcePath}")
            return None
        pixmap.setDevicePixelRatio(dpr)
        return pixmap

    def _WrapCardWithMascot(self, parent, cardWidget, containerName: str, spacerName: str, labelName: str, pixmap, overlap: int):
        container = QtWidgets.QWidget(parent)
        container.setObjectName(containerName)
        container.setStyleSheet(f"QWidget#{containerName} {{ background-color: transparent; border: none; }}")
        containerLayout = QtWidgets.QVBoxLayout(container)
        containerLayout.setSpacing(0)
        containerLayout.setContentsMargins(0, 0, 0, 0)

        spacer = None
        label = None
        if pixmap is not None:
            dpr = pixmap.devicePixelRatio() or 1.0
            mascotWidth = int(round(pixmap.width() / dpr))
            mascotHeight = int(round(pixmap.height() / dpr))

            spacer = QtWidgets.QWidget(container)
            spacer.setObjectName(spacerName)
            spacer.setStyleSheet(f"QWidget#{spacerName} {{ background-color: transparent; border: none; }}")
            spacer.setFixedHeight(max(0, mascotHeight - overlap))
            containerLayout.addWidget(spacer)

        cardWidget.setParent(container)
        containerLayout.addWidget(cardWidget)

        if pixmap is not None:
            label = QtWidgets.QLabel(container)
            label.setObjectName(labelName)
            label.setStyleSheet(f"QLabel#{labelName} {{ background-color: transparent; border: none; }}")
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            label.setFixedSize(mascotWidth, mascotHeight)
            label.setPixmap(pixmap)
            label.raise_()

            container.installEventFilter(self)
            cardWidget.installEventFilter(self)

        return container, spacer, label

    def _UpdateCardMascotGeometry(self, label, card, overlap: int):
        if label is None or card is None:
            return
        x = card.x() + (card.width() - label.width()) // 2
        y = card.y() - (label.height() - overlap)
        label.move(x, y)
        label.raise_()

    def _InitLoginMascot(self):
        self._mascotOverlap = 5
        self._mascotIsHiding = False
        normalPixmap = self._LoadMascotPixmap(":/png/icon/bika_login_normal.png")
        hidePixmap = self._LoadMascotPixmap(":/png/icon/bika_login_hide.png")
        if normalPixmap is None or hidePixmap is None:
            return

        self._mascotNormalPixmap = normalPixmap
        self._mascotHidePixmap = hidePixmap

        idx = self.horizontalLayout.indexOf(self.widget)
        if idx >= 0:
            self.horizontalLayout.removeWidget(self.widget)

        self.loginCardContainer, self.loginMascotSpacer, self.loginMascotLabel = self._WrapCardWithMascot(
            self.tab,
            self.widget,
            "loginCardContainer",
            "loginMascotSpacer",
            "loginMascotLabel",
            self._mascotNormalPixmap,
            self._mascotOverlap,
        )
        if idx >= 0:
            self.horizontalLayout.insertWidget(idx, self.loginCardContainer)

        self.passwdEdit_2.installEventFilter(self)
        self._UpdateLoginMascotGeometry()

    def _UpdateLoginMascotGeometry(self):
        self._UpdateCardMascotGeometry(
            getattr(self, "loginMascotLabel", None),
            getattr(self, "widget", None),
            getattr(self, "_mascotOverlap", 0),
        )

    def _SetLoginMascotHide(self, isHide: bool):
        if not hasattr(self, "loginMascotLabel") or self.loginMascotLabel is None or self._mascotIsHiding == isHide:
            return
        self._mascotIsHiding = isHide
        self.loginMascotLabel.setPixmap(self._mascotHidePixmap if isHide else self._mascotNormalPixmap)

    def eventFilter(self, watched, event):
        if watched is getattr(self, "passwdEdit_2", None):
            if event.type() == QEvent.Type.FocusIn:
                self._SetLoginMascotHide(True)
            elif event.type() == QEvent.Type.FocusOut:
                self._SetLoginMascotHide(False)
        elif event.type() in (
            QEvent.Type.Resize,
            QEvent.Type.Move,
            QEvent.Type.Show,
            QEvent.Type.LayoutRequest,
        ):
            if watched in (getattr(self, "loginCardContainer", None), getattr(self, "widget", None)):
                self._UpdateLoginMascotGeometry()
        return super().eventFilter(watched, event)