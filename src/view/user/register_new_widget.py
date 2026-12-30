from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QLineEdit

from qt_owner import QtOwner
from server import req, Status
from tools.str import Str


class RegisterNewWidget:
    def __init__(self, owner):
        self.owner = owner
        self.isInit = False
        self.owner.registerButton.clicked.connect(self.ClickButton)
        # 原生接口无需网页验证码与旧版网页线路单选，隐藏验证码图片区并将验证码输入框复用为「确认密码」
        self.owner.verPicture.hide()
        self.owner.passwdEdit.setEchoMode(QLineEdit.EchoMode.Password)
        self.owner.verEdit.setEchoMode(QLineEdit.EchoMode.Password)
        self.RefreshNativeUiTexts()

    def RefreshNativeUiTexts(self):
        self.owner.label.setText("")
        self.owner.label.hide()
        self.owner.verPicture.hide()
        if hasattr(self.owner, "user"):
            self.owner.user.setText("邮箱")
        self.owner.userEdit.setPlaceholderText("请输入邮箱")
        if hasattr(self.owner, "name"):
            self.owner.name.setText("用户名")
        self.owner.nameEdit.setPlaceholderText("请输入用户名")
        if hasattr(self.owner, "passwd"):
            self.owner.passwd.setText("密码")
        self.owner.passwdEdit.setPlaceholderText("请输入密码")
        self.owner.verLabel.setText("确认密码")
        self.owner.verEdit.setPlaceholderText("请再次输入密码")

    def OpenUrl(self, url):
        QDesktopServices.openUrl(QUrl(url))

    def InitDohDns(self, force=False, extraUrls=None):
        # 原生注册走 API 分流域名，不再依赖旧网页注册域名的独立 DoH 查询
        return False

    def Init(self):
        if not self.isInit:
            self.isInit = True
            self.RefreshNativeUiTexts()
        return

    def ClickButton(self):
        self.Register()

    def Register(self):
        email = self.owner.userEdit.text().strip()
        userName = self.owner.nameEdit.text().strip()
        passwd = self.owner.passwdEdit.text()
        passwd2 = self.owner.verEdit.text()
        checkedBtn = self.owner.sexGroup.checkedButton()
        sex = checkedBtn.objectName().replace("gender_", "") if checkedBtn else "Male"
        for v in (email, userName, passwd, passwd2):
            if not v:
                QtOwner().ShowError(Str.GetStr(Str.NotSpace))
                return
        if passwd != passwd2:
            QtOwner().ShowError("两次输入的密码不一致")
            return

        QtOwner().ShowLoading()
        self.owner.AddHttpTask(
            req.RegisterReq2(userName, email, passwd, passwd2, sex),
            self.RegisterBack,
            backParam=userName,
        )
        return

    def RegisterBack(self, raw, userName=""):
        QtOwner().CloseLoading()
        st = raw["st"]
        msg = raw.get("message") or raw.get("msg") or raw.get("errorMsg") or ""
        if st == Status.Ok:
            QtOwner().ShowMsg(msg if msg else Str.GetStr(Str.RegisterSuc))
            userManager = getattr(self.owner, "userManagerWidget", None)
            if userManager and hasattr(userManager, "PrefillConfirmUser") and userName:
                userManager.PrefillConfirmUser(userName)
            tabWidget = getattr(self.owner, "tabWidget", None)
            if tabWidget is not None and tabWidget.count() > 2:
                tabWidget.setCurrentIndex(2)
        else:
            QtOwner().ShowError(msg if msg else Str.GetStr(st))
