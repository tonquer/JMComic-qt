from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QLineEdit

from qt_owner import QtOwner
from server import req, Status
from tools.str import Str


class UserManagerNewWidget:
    """App 原生验证与找回密码卡片（RegisterConfirmReq2 / ForgotPasswordReq2 双界面切换）"""

    MODE_CONFIRM = 0
    MODE_FORGOT = 1

    def __init__(self, owner):
        self.owner = owner
        self.currentMode = self.MODE_CONFIRM
        self.isResendMode = False
        self.confirmUserEdit = self.owner.verfyEdit
        self.owner.verfyPsEdit.setEchoMode(QLineEdit.EchoMode.Password)

        if hasattr(self.owner, "confirmTabBtn"):
            self.owner.confirmTabBtn.clicked.connect(lambda: self.SwitchMode(self.MODE_CONFIRM))
        if hasattr(self.owner, "forgotTabBtn"):
            self.owner.forgotTabBtn.clicked.connect(lambda: self.SwitchMode(self.MODE_FORGOT))
        if hasattr(self.owner, "confirmCodeRadio"):
            self.owner.confirmCodeRadio.toggled.connect(self._OnConfirmSubModeToggled)

        self.owner.verfyButton.clicked.connect(self.SubmitConfirm)
        self.owner.resetButton.clicked.connect(self.ResetPassword)
        if hasattr(self.owner, "sendButton"):
            self.owner.sendButton.clicked.connect(self.VerifyEmail)
        if hasattr(self.owner, "commandLinkButton"):
            self.owner.commandLinkButton.clicked.connect(self.OpenUrl)
        if hasattr(self.owner, "commandLinkButton2"):
            self.owner.commandLinkButton2.clicked.connect(self.OpenUrl2)

        self.RefreshNativeUiTexts()
        self.SwitchMode(self.MODE_CONFIRM)
        self.SwitchConfirmSubMode(False)

    @staticmethod
    def _ApplyButtonVariant(button, variant: str):
        if button is None:
            return
        button.setProperty("variant", variant)
        style = button.style()
        if style is not None:
            style.unpolish(button)
            style.polish(button)
        button.update()

    def SwitchMode(self, mode: int):
        self.currentMode = self.MODE_FORGOT if mode == self.MODE_FORGOT else self.MODE_CONFIRM
        if hasattr(self.owner, "authActionStack"):
            self.owner.authActionStack.setCurrentIndex(self.currentMode)
        self._ApplyButtonVariant(
            getattr(self.owner, "confirmTabBtn", None),
            "primary" if self.currentMode == self.MODE_CONFIRM else "secondary",
        )
        self._ApplyButtonVariant(
            getattr(self.owner, "forgotTabBtn", None),
            "primary" if self.currentMode == self.MODE_FORGOT else "secondary",
        )
        if hasattr(self.owner, "_UpdateChangePwdMascotGeometry"):
            self.owner._UpdateChangePwdMascotGeometry()

    def _OnConfirmSubModeToggled(self, checked: bool):
        self.SwitchConfirmSubMode(not checked)

    def SwitchConfirmSubMode(self, isResend: bool):
        self.isResendMode = bool(isResend)
        if hasattr(self.owner, "confirmCodeRadio") and hasattr(self.owner, "resendCodeRadio"):
            if self.isResendMode and not self.owner.resendCodeRadio.isChecked():
                self.owner.resendCodeRadio.setChecked(True)
            elif not self.isResendMode and not self.owner.confirmCodeRadio.isChecked():
                self.owner.confirmCodeRadio.setChecked(True)

        if hasattr(self.owner, "label_12"):
            self.owner.label_12.setVisible(not self.isResendMode)
        self.owner.sendEdit.setVisible(not self.isResendMode)
        if hasattr(self.owner, "label_9"):
            self.owner.label_9.setVisible(self.isResendMode)
        self.owner.verfyPsEdit.setVisible(self.isResendMode)
        self.owner.verfyButton.setText("重新发送验证码" if self.isResendMode else "验证邮箱")
        if hasattr(self.owner, "_UpdateChangePwdMascotGeometry"):
            self.owner._UpdateChangePwdMascotGeometry()

    def RefreshNativeUiTexts(self):
        if hasattr(self.owner, "confirmTabBtn"):
            self.owner.confirmTabBtn.setText("邮箱验证")
        if hasattr(self.owner, "forgotTabBtn"):
            self.owner.forgotTabBtn.setText("找回密码")
        if hasattr(self.owner, "confirmCodeRadio"):
            self.owner.confirmCodeRadio.setText("验证码验证")
        if hasattr(self.owner, "resendCodeRadio"):
            self.owner.resendCodeRadio.setText("重发验证信")

        if hasattr(self.owner, "label_3"):
            self.owner.label_3.setText("用户名")
        self.owner.verfyEdit.setPlaceholderText("请输入用户名")
        if hasattr(self.owner, "label_12"):
            self.owner.label_12.setText("验证码")
        self.owner.sendEdit.setPlaceholderText("请输入邮箱验证码")
        if hasattr(self.owner, "label_9"):
            self.owner.label_9.setText("密码")
        self.owner.verfyPsEdit.setPlaceholderText("请输入注册密码")
        self.owner.verfyButton.setText("重新发送验证码" if self.isResendMode else "验证邮箱")

        if hasattr(self.owner, "label_10"):
            self.owner.label_10.setText("邮箱")
        self.owner.resetEdit.setPlaceholderText("请输入注册邮箱")
        self.owner.resetButton.setText("发送重置邮件")

        for oldWidgetName in (
            "label_7",
            "label_8",
            "commandLinkButton",
            "commandLinkButton2",
            "line",
            "label_2",
            "line_2",
            "label_4",
            "line_3",
            "label_11",
            "sendButton",
        ):
            w = getattr(self.owner, oldWidgetName, None)
            if w is not None:
                w.hide()

    def PrefillConfirmUser(self, userName: str):
        userName = (userName or "").strip()
        if not userName:
            return
        self.SwitchMode(self.MODE_CONFIRM)
        self.SwitchConfirmSubMode(False)
        self.owner.verfyEdit.setText(userName)
        self.owner.sendEdit.setFocus()

    def Init(self):
        return

    def OpenUrl(self):
        QDesktopServices.openUrl(QUrl("https://discord.com/invite/V74p7HM"))

    def OpenUrl2(self):
        QDesktopServices.openUrl(QUrl("https://t.me/hcomic18"))

    def SubmitConfirm(self):
        if self.isResendMode:
            self.RegisterVerifyEmail()
        else:
            self.VerifyEmail()

    def RegisterVerifyEmail(self):
        userName = self.owner.verfyEdit.text().strip()
        password = self.owner.verfyPsEdit.text()
        if not userName or not password:
            QtOwner().ShowError(Str.GetStr(Str.NotSpace))
            return
        QtOwner().ShowLoading()
        self.owner.AddHttpTask(req.RegisterConfirmReq2(user=userName, password=password), self._Back)

    def ResetPassword(self):
        email = self.owner.resetEdit.text().strip()
        if not email:
            QtOwner().ShowError(Str.GetStr(Str.NotSpace))
            return
        QtOwner().ShowLoading()
        self.owner.AddHttpTask(req.ForgotPasswordReq2(email), self._Back)

    def VerifyEmail(self):
        code = self.owner.sendEdit.text().strip()
        if not code:
            QtOwner().ShowError(Str.GetStr(Str.NotSpace))
            return

        userName = self.owner.verfyEdit.text().strip()
        if not userName:
            QtOwner().ShowError(Str.GetStr(Str.NotSpace))
            return
        QtOwner().ShowLoading()
        self.owner.AddHttpTask(req.RegisterConfirmReq2(user=userName, numcode=code), self._Back)

    def _Back(self, raw):
        QtOwner().CloseLoading()
        st = raw["st"]
        msg = raw.get("message") or raw.get("msg") or raw.get("errorMsg") or ""
        if st == Status.Ok:
            QtOwner().ShowMsg(msg if msg else Str.GetStr(Str.Ok))
        else:
            QtOwner().ShowError(msg if msg else Str.GetStr(st))
