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
        self._InitRegisterCardAndMascot()
        self._InitChangePwdCardAndMascot()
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
        if hasattr(self, "registerWidget") and self.registerWidget:
            self.registerWidget.RefreshNativeUiTexts()
        if hasattr(self, "userManagerWidget") and self.userManagerWidget:
            self.userManagerWidget.RefreshNativeUiTexts()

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
            self._UpdateRegisterMascotGeometry()
        elif self.tabWidget.currentIndex() == 2:
            self.userManagerWidget.Init()
            self._UpdateChangePwdMascotGeometry()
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

    def _ClearLayoutOnly(self, layout):
        while layout.count() > 0:
            item = layout.takeAt(0)
            if item is None:
                continue
            subLayout = item.layout()
            if subLayout is not None:
                self._ClearLayoutOnly(subLayout)

    def _InitRegisterCardAndMascot(self):
        self._registerMascotOverlap = 5
        self.label.setText("")
        self.label.hide()
        self.verPicture.hide()

        # 让滚动区域撑满注册页，由内部弹性空白居中卡片（窗口较矮时可平滑滚动）
        self.horizontalLayout_4.removeItem(self.horizontalSpacer_3)
        self.horizontalLayout_4.removeItem(self.horizontalSpacer_4)
        self.scrollArea_2.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.scrollAreaWidgetContents_2.setStyleSheet(
            "QWidget#scrollAreaWidgetContents_2 { background-color: transparent; border: none; }"
        )

        # 拆出旧表单布局并保留控件，重排成与登录页一致的卡片结构
        self._ClearLayoutOnly(self.verticalLayout_8)
        self.verticalLayout_8.setSpacing(12)
        self.verticalLayout_8.setContentsMargins(9, 9, 9, 9)

        self.registerCard = QtWidgets.QWidget(self.scrollAreaWidgetContents_2)
        self.registerCard.setObjectName("registerCard")
        self.registerCard.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.registerCard.setMinimumWidth(340)
        self.registerCard.setMaximumWidth(400)

        cardLayout = QtWidgets.QVBoxLayout(self.registerCard)
        cardLayout.setSpacing(10)
        cardLayout.setContentsMargins(28, 24, 28, 28)

        for fieldLabel, fieldEdit in (
            (self.user, self.userEdit),
            (self.name, self.nameEdit),
            (self.passwd, self.passwdEdit),
            (self.verLabel, self.verEdit),
        ):
            fieldLabel.setParent(self.registerCard)
            fieldLabel.setMinimumSize(0, 0)
            fieldLabel.setMaximumSize(16777215, 16777215)
            fieldEdit.setParent(self.registerCard)
            fieldEdit.setMinimumWidth(0)
            cardLayout.addWidget(fieldLabel)
            cardLayout.addWidget(fieldEdit)

        genderLayout = QtWidgets.QHBoxLayout()
        genderLayout.setSpacing(16)
        self.gender_Male.setParent(self.registerCard)
        self.gender_Female.setParent(self.registerCard)
        genderLayout.addWidget(self.gender_Male)
        genderLayout.addWidget(self.gender_Female)
        genderLayout.addItem(
            QtWidgets.QSpacerItem(40, 20, QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Minimum)
        )
        cardLayout.addLayout(genderLayout)

        self.registerButton.setParent(self.registerCard)
        cardLayout.addWidget(self.registerButton)

        self._registerMascotPixmap = self._LoadMascotPixmap(":/png/icon/bika_register_mascot.png")
        (
            self.registerCardContainer,
            self.registerMascotSpacer,
            self.registerMascotLabel,
        ) = self._WrapCardWithMascot(
            self.scrollAreaWidgetContents_2,
            self.registerCard,
            "registerCardContainer",
            "registerMascotSpacer",
            "registerMascotLabel",
            self._registerMascotPixmap,
            self._registerMascotOverlap,
        )

        centerRow = QtWidgets.QHBoxLayout()
        centerRow.addItem(
            QtWidgets.QSpacerItem(40, 20, QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Minimum)
        )
        centerRow.addWidget(self.registerCardContainer)
        centerRow.addItem(
            QtWidgets.QSpacerItem(40, 20, QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Minimum)
        )

        self.verticalLayout_8.addItem(
            QtWidgets.QSpacerItem(20, 40, QtWidgets.QSizePolicy.Policy.Minimum, QtWidgets.QSizePolicy.Policy.Expanding)
        )
        self.verticalLayout_8.addLayout(centerRow)
        self.verticalLayout_8.addItem(
            QtWidgets.QSpacerItem(20, 40, QtWidgets.QSizePolicy.Policy.Minimum, QtWidgets.QSizePolicy.Policy.Expanding)
        )

        self._UpdateRegisterMascotGeometry()

    def _UpdateRegisterMascotGeometry(self):
        self._UpdateCardMascotGeometry(
            getattr(self, "registerMascotLabel", None),
            getattr(self, "registerCard", None),
            getattr(self, "_registerMascotOverlap", 0),
        )

    def _InitChangePwdCardAndMascot(self):
        self._changePwdMascotOverlap = 5

        # 隐藏旧版多段提示文字、外部链接与分割线
        for oldWidget in (
            self.label_7,
            self.label_8,
            self.commandLinkButton,
            self.commandLinkButton2,
            self.line,
            self.label_2,
            self.line_2,
            self.label_4,
            self.line_3,
            self.label_11,
            self.sendButton,
        ):
            oldWidget.hide()

        # 让滚动区域撑满验证页并保持透明无边框，内部弹性空白居中卡片
        self.horizontalLayout_8.removeItem(self.horizontalSpacer_5)
        self.horizontalLayout_8.removeItem(self.horizontalSpacer_6)
        self.scrollArea.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.scrollAreaWidgetContents.setStyleSheet(
            "QWidget#scrollAreaWidgetContents { background-color: transparent; border: none; }"
        )

        self._ClearLayoutOnly(self.verticalLayout_7)
        self.verticalLayout_7.setSpacing(12)
        self.verticalLayout_7.setContentsMargins(9, 9, 9, 9)

        self.changePwdCard = QtWidgets.QWidget(self.scrollAreaWidgetContents)
        self.changePwdCard.setObjectName("changePwdCard")
        self.changePwdCard.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.changePwdCard.setMinimumWidth(340)
        self.changePwdCard.setMaximumWidth(400)

        cardLayout = QtWidgets.QVBoxLayout(self.changePwdCard)
        cardLayout.setSpacing(12)
        cardLayout.setContentsMargins(28, 24, 28, 28)

        # 顶部两页切换：邮箱验证 (RegisterConfirmReq2) / 找回密码 (ForgotPasswordReq2)
        switchLayout = QtWidgets.QHBoxLayout()
        switchLayout.setSpacing(8)
        self.confirmTabBtn = QtWidgets.QPushButton(self.changePwdCard)
        self.confirmTabBtn.setObjectName("confirmTabBtn")
        self.confirmTabBtn.setMinimumHeight(34)
        self.forgotTabBtn = QtWidgets.QPushButton(self.changePwdCard)
        self.forgotTabBtn.setObjectName("forgotTabBtn")
        self.forgotTabBtn.setMinimumHeight(34)
        switchLayout.addWidget(self.confirmTabBtn, 1)
        switchLayout.addWidget(self.forgotTabBtn, 1)
        cardLayout.addLayout(switchLayout)

        self.changePwdDivider = QtWidgets.QFrame(self.changePwdCard)
        self.changePwdDivider.setObjectName("registerDivider")
        self.changePwdDivider.setFixedHeight(1)
        cardLayout.addWidget(self.changePwdDivider)

        self.authActionStack = QtWidgets.QStackedWidget(self.changePwdCard)
        self.authActionStack.setObjectName("authActionStack")
        self.authActionStack.setStyleSheet("QStackedWidget#authActionStack { background-color: transparent; border: none; }")

        # 第 0 页：邮箱验证 (RegisterConfirmReq2：验证码激活 / 重发验证信)
        self.confirmPage = QtWidgets.QWidget(self.authActionStack)
        self.confirmPage.setObjectName("confirmPage")
        self.confirmPage.setStyleSheet("QWidget#confirmPage { background-color: transparent; border: none; }")
        confirmLayout = QtWidgets.QVBoxLayout(self.confirmPage)
        confirmLayout.setSpacing(10)
        confirmLayout.setContentsMargins(0, 2, 0, 0)

        subModeLayout = QtWidgets.QHBoxLayout()
        subModeLayout.setSpacing(16)
        self.confirmCodeRadio = QtWidgets.QRadioButton(self.confirmPage)
        self.confirmCodeRadio.setObjectName("confirmCodeRadio")
        self.confirmCodeRadio.setChecked(True)
        self.resendCodeRadio = QtWidgets.QRadioButton(self.confirmPage)
        self.resendCodeRadio.setObjectName("resendCodeRadio")
        self.confirmSubGroup = QtWidgets.QButtonGroup(self)
        self.confirmSubGroup.addButton(self.confirmCodeRadio, 0)
        self.confirmSubGroup.addButton(self.resendCodeRadio, 1)
        subModeLayout.addWidget(self.confirmCodeRadio)
        subModeLayout.addWidget(self.resendCodeRadio)
        subModeLayout.addItem(
            QtWidgets.QSpacerItem(40, 20, QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Minimum)
        )
        confirmLayout.addLayout(subModeLayout)

        for fieldLabel, fieldEdit in (
            (self.label_3, self.verfyEdit),
            (self.label_12, self.sendEdit),
            (self.label_9, self.verfyPsEdit),
        ):
            fieldLabel.setParent(self.confirmPage)
            fieldLabel.setMinimumSize(0, 0)
            fieldLabel.setMaximumSize(16777215, 16777215)
            fieldEdit.setParent(self.confirmPage)
            fieldEdit.setMinimumWidth(0)
            confirmLayout.addWidget(fieldLabel)
            confirmLayout.addWidget(fieldEdit)

        self.verfyButton.setParent(self.confirmPage)
        self.verfyButton.setProperty("variant", "primary")
        confirmLayout.addWidget(self.verfyButton)
        confirmLayout.addStretch(1)
        self.authActionStack.addWidget(self.confirmPage)

        # 第 1 页：找回密码 (ForgotPasswordReq2)
        self.forgotPage = QtWidgets.QWidget(self.authActionStack)
        self.forgotPage.setObjectName("forgotPage")
        self.forgotPage.setStyleSheet("QWidget#forgotPage { background-color: transparent; border: none; }")
        forgotLayout = QtWidgets.QVBoxLayout(self.forgotPage)
        forgotLayout.setSpacing(10)
        forgotLayout.setContentsMargins(0, 2, 0, 0)

        self.label_10.setParent(self.forgotPage)
        self.label_10.setMinimumSize(0, 0)
        self.label_10.setMaximumSize(16777215, 16777215)
        self.resetEdit.setParent(self.forgotPage)
        self.resetEdit.setMinimumWidth(0)
        self.resetButton.setParent(self.forgotPage)
        self.resetButton.setProperty("variant", "primary")
        forgotLayout.addWidget(self.label_10)
        forgotLayout.addWidget(self.resetEdit)
        forgotLayout.addWidget(self.resetButton)
        forgotLayout.addStretch(1)
        self.authActionStack.addWidget(self.forgotPage)

        cardLayout.addWidget(self.authActionStack)

        self._changePwdMascotPixmap = self._LoadMascotPixmap(":/png/icon/bika_change_pwd.png")
        (
            self.changePwdCardContainer,
            self.changePwdMascotSpacer,
            self.changePwdMascotLabel,
        ) = self._WrapCardWithMascot(
            self.scrollAreaWidgetContents,
            self.changePwdCard,
            "changePwdCardContainer",
            "changePwdMascotSpacer",
            "changePwdMascotLabel",
            self._changePwdMascotPixmap,
            self._changePwdMascotOverlap,
        )

        centerRow = QtWidgets.QHBoxLayout()
        centerRow.addItem(
            QtWidgets.QSpacerItem(40, 20, QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Minimum)
        )
        centerRow.addWidget(self.changePwdCardContainer)
        centerRow.addItem(
            QtWidgets.QSpacerItem(40, 20, QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Minimum)
        )

        self.verticalLayout_7.addItem(
            QtWidgets.QSpacerItem(20, 40, QtWidgets.QSizePolicy.Policy.Minimum, QtWidgets.QSizePolicy.Policy.Expanding)
        )
        self.verticalLayout_7.addLayout(centerRow)
        self.verticalLayout_7.addItem(
            QtWidgets.QSpacerItem(20, 40, QtWidgets.QSizePolicy.Policy.Minimum, QtWidgets.QSizePolicy.Policy.Expanding)
        )

        self._UpdateChangePwdMascotGeometry()

    def _UpdateChangePwdMascotGeometry(self):
        self._UpdateCardMascotGeometry(
            getattr(self, "changePwdMascotLabel", None),
            getattr(self, "changePwdCard", None),
            getattr(self, "_changePwdMascotOverlap", 0),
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
            elif watched in (getattr(self, "registerCardContainer", None), getattr(self, "registerCard", None)):
                self._UpdateRegisterMascotGeometry()
            elif watched in (getattr(self, "changePwdCardContainer", None), getattr(self, "changePwdCard", None)):
                self._UpdateChangePwdMascotGeometry()
        return super().eventFilter(watched, event)