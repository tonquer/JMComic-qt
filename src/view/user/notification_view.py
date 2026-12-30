from functools import partial
import html
import math
import re

from PySide6.QtCore import QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFont, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QRadioButton,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from component.scroll_area.smooth_scroll_area import SmoothScrollArea
from config import config
from config.setting import Setting
from qt_owner import QtOwner
from server import Log, Status, req
from task.qt_task import QtTaskBase
from tools.jm_parser import JmParser
from tools.str import Str


def _StripHtml(text) -> str:
    raw = str(text or "")
    cleaned = re.sub(r"<[^>]*>", " ", raw)
    cleaned = html.unescape(cleaned).replace("\xa0", " ")
    return re.sub(r"\s+", " ", cleaned).strip()


def _IsItemRead(item: dict) -> bool:
    if not isinstance(item, dict):
        return True
    val = item.get("read")
    return val in (True, 1, "1")


def _FormatNotificationTitle(item: dict) -> str:
    if not isinstance(item, dict):
        return ""
    notifType = str(item.get("type") or "")
    if notifType in ("site_notice", "qpoll_survey"):
        return str(item.get("title") or "").strip() or Str.GetStr(Str.NotificationCenter)
    content = item.get("content")
    if isinstance(content, list):
        tpl = Str.GetStr(Str.NotifSeriesUpdateTitle) or "[连载更新] 追更漫画有 {} 部更新"
        return tpl.format(len(content))
    title = str(item.get("title") or "").strip()
    if title:
        return title
    comicTitle = str(item.get("comicTitle") or "").strip()
    return comicTitle or Str.GetStr(Str.NotifTabComicFollow)


def _FormatNotificationPreview(item: dict) -> str:
    if not isinstance(item, dict):
        return ""
    content = item.get("content")
    if isinstance(content, list):
        titles = [str(entry.get("comicTitle") or "").strip() for entry in content if isinstance(entry, dict)]
        titles = [t for t in titles if t]
        return "、".join(titles)
    return _StripHtml(content)


def _FormatTypeLabel(item: dict) -> str:
    notifType = str(item.get("type") or "") if isinstance(item, dict) else ""
    if notifType == "qpoll_survey":
        return Str.GetStr(Str.NotifTabSurvey) or "问卷调查"
    if notifType == "site_notice":
        return Str.GetStr(Str.NotifTabSiteNotice) or "站内通知"
    return Str.GetStr(Str.NotifTabComicFollow) or "漫画追更"


def _FormatRewardText(reward: dict) -> str:
    if not isinstance(reward, dict):
        return ""
    rType = reward.get("type")
    name = str(reward.get("name") or "").strip()
    amount = int(reward.get("amount") or 0)
    if rType == "ad_free":
        return name or "免广告体验"
    label = "J-Coin" if rType == "coin" and not name else (name or rType or "")
    if amount > 0:
        return "{} {}".format(label, amount).strip()
    return label


def _ExtractComicIdFromUrl(urlStr: str) -> str:
    text = str(urlStr or "").strip()
    if not text:
        return ""
    m = re.search(r"/comic/detail\?[^#]*\bid=(\d+)", text)
    if m:
        return m.group(1)
    m = re.search(r"/album/(\d+)", text)
    if m:
        return m.group(1)
    return ""


def _MakeBodyFont(pointSize: float = 11.0, bold: bool = False) -> QFont:
    font = QFont(QApplication.font())
    font.setFamilies(["Microsoft YaHei UI", "PingFang SC", "Segoe UI", "Noto Sans CJK SC", "sans-serif"])
    font.setPointSizeF(float(pointSize))
    font.setBold(bool(bold))
    font.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
    font.setStyleStrategy(
        QFont.StyleStrategy.PreferAntialias | QFont.StyleStrategy.PreferQuality
    )
    return font


class _AutoResizeTextBrowser(QTextBrowser):
    """自适应全文高度、不透明背景（保留 Windows ClearType 锐利渲染）的通知正文控件。"""

    def __init__(self, parent=None, minHeight: int = 80):
        super().__init__(parent)
        self._minHeight = max(40, int(minHeight))
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.document().setDocumentMargin(2)
        self.document().contentsChanged.connect(self.SyncHeight)

    def SyncHeight(self):
        vw = self.viewport().width()
        if vw <= 20:
            vw = max(240, self.width() - 8)
        doc = self.document()
        doc.setTextWidth(float(vw))
        docHeight = math.ceil(doc.size().height()) + 16
        target = max(self._minHeight, docHeight)
        if self.minimumHeight() != target or self.maximumHeight() != target:
            self.setFixedHeight(target)

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self.SyncHeight)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.SyncHeight()


class NotificationView(QWidget, QtTaskBase):
    PAGE_SIZE = 20
    TABS = (
        ("all", Str.NotifTabAll, "全部"),
        ("comic_follow", Str.NotifTabComicFollow, "漫画追更"),
        ("site_notice", Str.NotifTabSiteNotice, "站内通知"),
        ("survey", Str.NotifTabSurvey, "问卷调查"),
    )

    def __init__(self, parent=None):
        QWidget.__init__(self, parent)
        QtTaskBase.__init__(self)
        self.setObjectName("notificationView")
        self.setWindowTitle(Str.GetStr(Str.NotificationCenter) or "站内通知")

        self._activeTab = "all"
        self._page = 1
        self._total = 0
        self._pages = 1
        self._items = []
        self._selectedId = ""
        self._loading = False
        self._loadedOnce = False
        self._markingIds = set()
        self._batchMarkPending = 0
        self._surveySubmitting = False
        self._surveyAnswers = {}          # surveyId -> {qid: val}
        self._surveyMissing = set()       # missing qids for active survey
        self._surveyError = ""
        self._surveyRadioGroups = []      # keep QButtonGroup refs alive
        self._reqGen = 0

        self._SetupUi()
        self.RefreshTheme()

    def _SetupUi(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(10)

        # 未登录提示面板
        self.loginPromptWidget = QFrame(self)
        self.loginPromptWidget.setObjectName("notifLoginCard")
        loginLayout = QVBoxLayout(self.loginPromptWidget)
        loginLayout.setContentsMargins(24, 56, 24, 56)
        loginLayout.setSpacing(12)
        loginLayout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.loginPromptLabel = QLabel(Str.GetStr(Str.NotifNeedLogin) or "请先登录账号查看站内通知", self.loginPromptWidget)
        self.loginPromptLabel.setAlignment(Qt.AlignmentFlag.AlignCenter)
        loginFont = self.loginPromptLabel.font()
        loginFont.setPointSize(11)
        loginFont.setBold(True)
        self.loginPromptLabel.setFont(loginFont)
        loginLayout.addWidget(self.loginPromptLabel)

        self.goLoginButton = QPushButton(Str.GetStr(Str.GoLogin) or "前往登录", self.loginPromptWidget)
        self.goLoginButton.setProperty("variant", "primary")
        self.goLoginButton.setCursor(Qt.PointingHandCursor)
        self.goLoginButton.setFixedHeight(36)
        self.goLoginButton.setMinimumWidth(140)
        self.goLoginButton.clicked.connect(QtOwner().OpenLogin)
        loginLayout.addWidget(self.goLoginButton, 0, Qt.AlignmentFlag.AlignCenter)
        root.addWidget(self.loginPromptWidget, 1)

        # 主内容面板
        self.contentWidget = QWidget(self)
        contentLayout = QVBoxLayout(self.contentWidget)
        contentLayout.setContentsMargins(0, 0, 0, 0)
        contentLayout.setSpacing(10)

        # 顶部工具栏：分类标签 + 快捷操作
        topBar = QHBoxLayout()
        topBar.setSpacing(8)
        self._tabButtons = {}
        self._tabGroup = QButtonGroup(self)
        self._tabGroup.setExclusive(True)
        for key, strId, fallback in self.TABS:
            btn = QPushButton(Str.GetStr(strId) or fallback, self.contentWidget)
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFixedHeight(32)
            btn.setProperty("notifTab", True)
            if key == self._activeTab:
                btn.setChecked(True)
            btn.clicked.connect(partial(self.SelectTab, key))
            self._tabGroup.addButton(btn)
            self._tabButtons[key] = btn
            topBar.addWidget(btn)

        topBar.addStretch(1)

        self.manageTrackButton = QPushButton(Str.GetStr(Str.SerTrackManage) or "管理追更列表", self.contentWidget)
        self.manageTrackButton.setCursor(Qt.PointingHandCursor)
        self.manageTrackButton.setFixedHeight(32)
        self.manageTrackButton.clicked.connect(QtOwner().OpenTrackedComics)
        topBar.addWidget(self.manageTrackButton)

        self.markPageReadButton = QPushButton(Str.GetStr(Str.NotifMarkPageRead) or "本页全标已读", self.contentWidget)
        self.markPageReadButton.setCursor(Qt.PointingHandCursor)
        self.markPageReadButton.setFixedHeight(32)
        self.markPageReadButton.clicked.connect(self.MarkCurrentPageRead)
        topBar.addWidget(self.markPageReadButton)

        self.refreshButton = QPushButton(Str.GetStr(Str.SubCommentRefresh) or "刷新", self.contentWidget)
        self.refreshButton.setCursor(Qt.PointingHandCursor)
        self.refreshButton.setFixedHeight(32)
        self.refreshButton.clicked.connect(lambda: self.Refresh(forceUnread=True))
        topBar.addWidget(self.refreshButton)

        contentLayout.addLayout(topBar)

        # 左右分栏：左侧通知列表，右侧详情/问卷面板
        self.splitter = QSplitter(Qt.Orientation.Horizontal, self.contentWidget)
        self.splitter.setChildrenCollapsible(False)

        # 左侧容器
        leftPane = QWidget(self.splitter)
        leftLayout = QVBoxLayout(leftPane)
        leftLayout.setContentsMargins(0, 0, 4, 0)
        leftLayout.setSpacing(8)

        self.notifListWidget = QListWidget(leftPane)
        self.notifListWidget.setObjectName("notifListWidget")
        self.notifListWidget.setFrameShape(QFrame.Shape.NoFrame)
        self.notifListWidget.setSpacing(6)
        self.notifListWidget.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.notifListWidget.itemClicked.connect(self._OnListItemClicked)
        leftLayout.addWidget(self.notifListWidget, 1)

        self.emptyListLabel = QLabel(Str.GetStr(Str.NotifEmpty) or "暂无通知", leftPane)
        self.emptyListLabel.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.emptyListLabel.setProperty("role", "muted")
        self.emptyListLabel.setVisible(False)
        leftLayout.addWidget(self.emptyListLabel, 1)

        # 分页控制条
        pageBar = QHBoxLayout()
        pageBar.setSpacing(6)
        self.prevPageButton = QPushButton(Str.GetStr(Str.LastPage) or "上一页", leftPane)
        self.prevPageButton.setCursor(Qt.PointingHandCursor)
        self.prevPageButton.setFixedHeight(28)
        self.prevPageButton.clicked.connect(self.PrevPage)
        pageBar.addWidget(self.prevPageButton)

        self.pageInfoLabel = QLabel("1/1", leftPane)
        self.pageInfoLabel.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pageBar.addWidget(self.pageInfoLabel, 1)

        self.nextPageButton = QPushButton(Str.GetStr(Str.NextPage) or "下一页", leftPane)
        self.nextPageButton.setCursor(Qt.PointingHandCursor)
        self.nextPageButton.setFixedHeight(28)
        self.nextPageButton.clicked.connect(self.NextPage)
        pageBar.addWidget(self.nextPageButton)

        self.pageSpin = QSpinBox(leftPane)
        self.pageSpin.setMinimum(1)
        self.pageSpin.setMaximum(1)
        self.pageSpin.setFixedHeight(28)
        self.pageSpin.setFixedWidth(64)
        pageBar.addWidget(self.pageSpin)

        self.jumpButton = QPushButton(Str.GetStr(Str.JumpPage) or "跳转", leftPane)
        self.jumpButton.setCursor(Qt.PointingHandCursor)
        self.jumpButton.setFixedHeight(28)
        self.jumpButton.clicked.connect(self.JumpPage)
        pageBar.addWidget(self.jumpButton)

        leftLayout.addLayout(pageBar)

        # 右侧详情容器
        self.detailScrollArea = SmoothScrollArea(self.splitter)
        self.detailScrollArea.setWidgetResizable(True)
        self.detailScrollArea.setFrameShape(QFrame.Shape.NoFrame)
        self.detailContainer = QWidget()
        self.detailLayout = QVBoxLayout(self.detailContainer)
        self.detailLayout.setContentsMargins(10, 4, 10, 12)
        self.detailLayout.setSpacing(10)
        self.detailScrollArea.setWidget(self.detailContainer)

        self.splitter.addWidget(leftPane)
        self.splitter.addWidget(self.detailScrollArea)
        self.splitter.setStretchFactor(0, 4)
        self.splitter.setStretchFactor(1, 6)
        self.splitter.setSizes([380, 560])

        contentLayout.addWidget(self.splitter, 1)
        root.addWidget(self.contentWidget, 1)

        self._UpdateTabBadges()
        self._UpdatePageControls()
        self._RenderDetailPlaceholder()
        self._SyncLoginState()

    def _IsUserLoggedIn(self) -> bool:
        return bool(getattr(QtOwner().user, "isLogin", False) or config.LoginUserName)

    def _SyncLoginState(self):
        loggedIn = self._IsUserLoggedIn()
        self.loginPromptWidget.setVisible(not loggedIn)
        self.contentWidget.setVisible(loggedIn)

    def retranslateUi(self, _view=None):
        self.setWindowTitle(Str.GetStr(Str.NotificationCenter) or "站内通知")
        self.loginPromptLabel.setText(Str.GetStr(Str.NotifNeedLogin) or "请先登录账号查看站内通知")
        self.goLoginButton.setText(Str.GetStr(Str.GoLogin) or "前往登录")
        self.manageTrackButton.setText(Str.GetStr(Str.SerTrackManage) or "管理追更列表")
        self.markPageReadButton.setText(Str.GetStr(Str.NotifMarkPageRead) or "本页全标已读")
        self.refreshButton.setText(Str.GetStr(Str.SubCommentRefresh) or "刷新")
        self.emptyListLabel.setText(Str.GetStr(Str.NotifEmpty) or "暂无通知")
        self.prevPageButton.setText(Str.GetStr(Str.LastPage) or "上一页")
        self.nextPageButton.setText(Str.GetStr(Str.NextPage) or "下一页")
        self.jumpButton.setText(Str.GetStr(Str.JumpPage) or "跳转")
        self._UpdateTabBadges()
        self._UpdatePageControls()
        self._RenderList()
        self._RenderSelectedDetail()

    def RefreshTheme(self):
        isDark = Setting.ThemeIndex.autoValue == 1
        primary = QtOwner().GetThemeColorList(0)
        softBg = QtOwner().GetThemeColorList(1)
        accentText = QtOwner().GetThemeColorList(2)
        cardBg = "#22252D" if isDark else "#FFFFFF"
        cardBorder = "#2E333E" if isDark else "#E2E8F0"
        textColor = "#E8ECF2" if isDark else "#1E293B"
        mutedColor = "#94A3B8" if isDark else "#64748B"

        tabQss = f"""
            QPushButton[notifTab="true"] {{
                background-color: {cardBg};
                color: {textColor};
                border: 1px solid {cardBorder};
                border-radius: 14px;
                padding: 4px 14px;
                font-weight: 500;
            }}
            QPushButton[notifTab="true"]:hover {{
                border-color: {primary};
                color: {accentText};
            }}
            QPushButton[notifTab="true"]:checked {{
                background-color: {softBg};
                border-color: {primary};
                color: {accentText};
                font-weight: 700;
            }}
        """
        for btn in self._tabButtons.values():
            btn.setStyleSheet(tabQss)

        self.notifListWidget.setStyleSheet(
            f"""
            QListWidget#notifListWidget {{
                background-color: transparent;
                border: none;
                outline: none;
            }}
            QListWidget#notifListWidget::item {{
                background-color: {cardBg};
                border: 1px solid {cardBorder};
                border-radius: 10px;
                padding: 2px;
            }}
            QListWidget#notifListWidget::item:selected {{
                background-color: {softBg};
                border: 1.5px solid {primary};
            }}
            QListWidget#notifListWidget::item:hover {{
                border-color: {primary};
            }}
            """
        )
        self.loginPromptWidget.setStyleSheet(
            f"QFrame#notifLoginCard {{ background-color: {cardBg}; border: 1px solid {cardBorder}; border-radius: 12px; }}"
        )
        self.emptyListLabel.setStyleSheet(f"color: {mutedColor}; padding: 32px;")
        self._RenderList()
        self._RenderSelectedDetail()

    def SwitchCurrent(self, **kwargs):
        self._SyncLoginState()
        if not self._IsUserLoggedIn():
            return
        tab = kwargs.get("tab")
        if tab in self._tabButtons and tab != self._activeTab:
            self._activeTab = tab
            self._tabButtons[tab].setChecked(True)
            self._page = 1
            self._selectedId = ""
            self.Refresh(forceUnread=True)
            return
        refresh = bool(kwargs.get("refresh"))
        if refresh or not self._loadedOnce:
            self.Refresh(forceUnread=True)
        else:
            self._UpdateTabBadges()

    def Clear(self):
        self._reqGen += 1
        self.ClearTask()
        self._items = []
        self._total = 0
        self._page = 1
        self._pages = 1
        self._selectedId = ""
        self._loadedOnce = False
        self._loading = False
        self._markingIds.clear()
        self._batchMarkPending = 0
        self._surveySubmitting = False
        self._surveyAnswers.clear()
        self._surveyMissing.clear()
        self._surveyError = ""
        self.notifListWidget.clear()
        self._UpdateTabBadges()
        self._UpdatePageControls()
        self._RenderDetailPlaceholder()
        self._SyncLoginState()

    def SelectTab(self, tabKey: str):
        if tabKey not in self._tabButtons:
            return
        self._tabButtons[tabKey].setChecked(True)
        if tabKey == self._activeTab and self._loadedOnce:
            return
        self._activeTab = tabKey
        self._page = 1
        self._selectedId = ""
        self._surveyMissing.clear()
        self._surveyError = ""
        self.LoadNotifications(page=1)

    def Refresh(self, forceUnread: bool = False):
        self._SyncLoginState()
        if not self._IsUserLoggedIn():
            return
        if forceUnread:
            self.RefreshUnreadCount()
        self.LoadNotifications(page=self._page)

    def RefreshUnreadCount(self):
        if not self._IsUserLoggedIn():
            return
        self._reqGen += 1
        gen = self._reqGen
        self.AddHttpTask(req.GetNotificationsUnreadReq2(), self._UnreadBack, gen)

    def _UnreadBack(self, raw, _gen):
        if not self._IsUserLoggedIn():
            return
        if raw.get("st") == Status.Ok:
            unread = raw.get("unread") or {}
            QtOwner().UpdateUnreadNotifications(unread)
            self._UpdateTabBadges()

    def SyncUnreadFromUserCache(self):
        self._UpdateTabBadges()

    def _UpdateTabBadges(self):
        unread = getattr(QtOwner().user, "unreadNotifications", None) or {}
        counts = {
            "all": JmParser.GetNotificationUnreadTotal(unread),
            "comic_follow": max(0, JmParser._SafeInt(unread.get("comic_follow"), 0)),
            "site_notice": max(0, JmParser._SafeInt(unread.get("site_notice"), 0)),
            "survey": max(0, JmParser._SafeInt(unread.get("survey"), 0)),
        }
        for key, strId, fallback in self.TABS:
            btn = self._tabButtons.get(key)
            if btn is None:
                continue
            title = Str.GetStr(strId) or fallback
            cnt = counts.get(key, 0)
            btn.setText("{} ({})".format(title, "99+" if cnt > 99 else cnt) if cnt > 0 else title)

    def _ApiTypeForTab(self, tabKey: str) -> str:
        if tabKey == "survey":
            return "qpoll_survey"
        return tabKey or "all"

    def LoadNotifications(self, page: int = 1):
        self._SyncLoginState()
        if not self._IsUserLoggedIn():
            return
        page = max(1, int(page))
        self._page = page
        self._loading = True
        self._reqGen += 1
        gen = self._reqGen
        apiType = self._ApiTypeForTab(self._activeTab)
        QtOwner().ShowLoading()
        self.AddHttpTask(req.GetNotificationsReq2(notifType=apiType, page=page), self._LoadBack, (gen, self._activeTab, page))

    def _LoadBack(self, raw, ctx):
        gen, tabKey, page = ctx
        QtOwner().CloseLoading()
        self._loading = False
        if tabKey != self._activeTab or page != self._page:
            return
        if raw.get("st") != Status.Ok:
            QtOwner().CheckShowMsg(raw)
            return
        self._loadedOnce = True
        self._items = [dict(x) for x in (raw.get("list") or []) if isinstance(x, dict)]
        self._total = max(len(self._items), int(raw.get("total") or 0))
        self._pages = max(1, (self._total + self.PAGE_SIZE - 1) // self.PAGE_SIZE) if self._total > 0 else 1
        self._UpdatePageControls()
        self._RenderList()

        # 若当前选中项在新列表中仍存在则刷新详情，否则清空或保留提示
        selected = self._FindItemById(self._selectedId)
        if selected is not None:
            self._RenderDetail(selected)
        elif self._items:
            self._selectedId = ""
            self._RenderDetailPlaceholder()
        else:
            self._selectedId = ""
            self._RenderDetailPlaceholder()

    def _UpdatePageControls(self):
        self.prevPageButton.setEnabled(self._page > 1)
        self.nextPageButton.setEnabled(self._page < self._pages)
        self.pageSpin.setMaximum(max(1, self._pages))
        self.pageSpin.setValue(min(max(1, self._page), max(1, self._pages)))
        self.pageInfoLabel.setText(f"{self._page}/{self._pages} · 共 {self._total} 条")
        hasUnread = any(not _IsItemRead(item) for item in self._items)
        self.markPageReadButton.setEnabled(hasUnread and self._batchMarkPending == 0)

    def PrevPage(self):
        if self._page > 1:
            self.LoadNotifications(self._page - 1)

    def NextPage(self):
        if self._page < self._pages:
            self.LoadNotifications(self._page + 1)

    def JumpPage(self):
        target = int(self.pageSpin.value())
        if 1 <= target <= self._pages and target != self._page:
            self.LoadNotifications(target)

    def _FindItemById(self, notifId: str):
        target = str(notifId or "")
        if not target:
            return None
        for item in self._items:
            if str(item.get("id") or "") == target:
                return item
        return None

    def _RenderList(self):
        self.notifListWidget.clear()
        if not self._items:
            self.notifListWidget.setVisible(False)
            self.emptyListLabel.setVisible(True)
            self._UpdatePageControls()
            return
        self.notifListWidget.setVisible(True)
        self.emptyListLabel.setVisible(False)

        isDark = Setting.ThemeIndex.autoValue == 1
        primary = QtOwner().GetThemeColorList(0)
        textColor = "#E8ECF2" if isDark else "#1E293B"
        mutedColor = "#94A3B8" if isDark else "#64748B"

        for item in self._items:
            notifId = str(item.get("id") or "")
            isRead = _IsItemRead(item)
            survey = JmParser.ParseNotificationSurvey(item)

            rowWidget = QWidget()
            rowLayout = QVBoxLayout(rowWidget)
            rowLayout.setContentsMargins(10, 8, 10, 8)
            rowLayout.setSpacing(4)

            metaRow = QHBoxLayout()
            metaRow.setSpacing(6)
            dotLabel = QLabel("●" if not isRead else "○", rowWidget)
            dotLabel.setStyleSheet(f"color: {mutedColor if isRead else primary}; font-size: 10px;")
            metaRow.addWidget(dotLabel)

            typeLabel = QLabel(_FormatTypeLabel(item), rowWidget)
            typeLabel.setStyleSheet(f"color: {mutedColor if isRead else primary}; font-size: 12px; font-weight: 600;")
            metaRow.addWidget(typeLabel)

            dateText = str(item.get("date") or "").strip()
            if dateText:
                dateLabel = QLabel(f"· {dateText}", rowWidget)
                dateLabel.setStyleSheet(f"color: {mutedColor}; font-size: 12px;")
                metaRow.addWidget(dateLabel)

            if survey is not None:
                badgeText, badgeStyle = self._SurveyBadgeStyle(survey["status"], isDark)
                badge = QLabel(badgeText, rowWidget)
                badge.setStyleSheet(badgeStyle)
                metaRow.addWidget(badge)

            metaRow.addStretch(1)
            stateText = Str.GetStr(Str.NotifRead if isRead else Str.NotifUnread) or ("已读" if isRead else "未读")
            stateLabel = QLabel(stateText, rowWidget)
            stateLabel.setStyleSheet(f"color: {mutedColor if isRead else primary}; font-size: 11px;")
            metaRow.addWidget(stateLabel)
            rowLayout.addLayout(metaRow)

            titleLabel = QLabel(_FormatNotificationTitle(item), rowWidget)
            titleLabel.setWordWrap(True)
            titleFont = titleLabel.font()
            titleFont.setBold(not isRead)
            titleLabel.setFont(titleFont)
            titleLabel.setStyleSheet(f"color: {mutedColor if isRead else textColor}; font-size: 13px;")
            rowLayout.addWidget(titleLabel)

            preview = _FormatNotificationPreview(item)
            if preview:
                if len(preview) > 72:
                    preview = preview[:72] + "…"
                previewLabel = QLabel(preview, rowWidget)
                previewLabel.setWordWrap(False)
                previewLabel.setStyleSheet(f"color: {mutedColor}; font-size: 12px;")
                rowLayout.addWidget(previewLabel)

            listItem = QListWidgetItem(self.notifListWidget)
            listItem.setData(Qt.ItemDataRole.UserRole, notifId)
            listItem.setSizeHint(QSize(260, max(76, rowWidget.sizeHint().height() + 8)))
            self.notifListWidget.addItem(listItem)
            self.notifListWidget.setItemWidget(listItem, rowWidget)
            if notifId and notifId == self._selectedId:
                listItem.setSelected(True)

        self._UpdatePageControls()

    def _SurveyBadgeStyle(self, status: str, isDark: bool):
        if status == "completed":
            bg = "#14532D" if isDark else "#DCFCE7"
            fg = "#86EFAC" if isDark else "#15803D"
            text = Str.GetStr(Str.SurveyCompleted) or "已完成"
        elif status == "closed":
            bg = "#334155" if isDark else "#E2E8F0"
            fg = "#CBD5E1" if isDark else "#475569"
            text = Str.GetStr(Str.SurveyClosed) or "已结束"
        else:
            bg = "#7C2D12" if isDark else "#FFEDD5"
            fg = "#FDBA74" if isDark else "#C2410C"
            text = Str.GetStr(Str.SurveyOpen) or "进行中"
        return text, f"background-color: {bg}; color: {fg}; border-radius: 6px; padding: 1px 6px; font-size: 11px; font-weight: 600;"

    def _OnListItemClicked(self, listItem: QListWidgetItem):
        notifId = str(listItem.data(Qt.ItemDataRole.UserRole) or "")
        self.SelectNotificationById(notifId)

    def SelectNotificationById(self, notifId: str):
        item = self._FindItemById(notifId)
        if item is None:
            return
        self._selectedId = str(item.get("id") or "")
        self._surveyMissing.clear()
        self._surveyError = ""
        self._RenderDetail(item)
        if not _IsItemRead(item):
            self.SetNotificationRead(self._selectedId, 1, silent=True)

    def SetNotificationRead(self, notifId: str, readFlag: int, silent: bool = False):
        notifId = str(notifId or "").strip()
        if not notifId or notifId in self._markingIds or not self._IsUserLoggedIn():
            return
        self._markingIds.add(notifId)
        self.AddHttpTask(
            req.UpdateNotificationReq2(notifId, read=1 if readFlag else 0),
            self._MarkReadBack,
            (notifId, 1 if readFlag else 0, silent),
        )

    def _MarkReadBack(self, raw, ctx):
        notifId, readFlag, silent = ctx
        self._markingIds.discard(notifId)
        if raw.get("st") == Status.Ok:
            item = self._FindItemById(notifId)
            if item is not None:
                item["read"] = readFlag
            self._RenderList()
            if self._selectedId == notifId:
                self._RenderSelectedDetail()
            self.RefreshUnreadCount()
            if not silent:
                msg = raw.get("message") or (
                    Str.GetStr(Str.NotifMarkRead) if readFlag else Str.GetStr(Str.NotifMarkUnread)
                )
                if msg:
                    QtOwner().ShowMsg(msg)
        elif not silent:
            QtOwner().CheckShowMsg(raw)

    def MarkCurrentPageRead(self):
        if not self._IsUserLoggedIn() or self._batchMarkPending > 0:
            return
        unreadIds = [
            str(item.get("id") or "")
            for item in self._items
            if str(item.get("id") or "") and not _IsItemRead(item) and str(item.get("id") or "") not in self._markingIds
        ]
        if not unreadIds:
            return
        self._batchMarkPending = len(unreadIds)
        self._UpdatePageControls()
        for notifId in unreadIds:
            self._markingIds.add(notifId)
            self.AddHttpTask(
                req.UpdateNotificationReq2(notifId, read=1),
                self._BatchMarkReadBack,
                notifId,
            )

    def _BatchMarkReadBack(self, raw, notifId):
        self._markingIds.discard(notifId)
        if raw.get("st") == Status.Ok:
            item = self._FindItemById(notifId)
            if item is not None:
                item["read"] = 1
        self._batchMarkPending = max(0, self._batchMarkPending - 1)
        if self._batchMarkPending == 0:
            self._RenderList()
            self._RenderSelectedDetail()
            self.RefreshUnreadCount()

    def _ClearDetailLayout(self):
        self._surveyRadioGroups.clear()
        while self.detailLayout.count():
            child = self.detailLayout.takeAt(0)
            widget = child.widget()
            if widget is not None:
                widget.deleteLater()

    def _RenderDetailPlaceholder(self):
        self._ClearDetailLayout()
        isDark = Setting.ThemeIndex.autoValue == 1
        mutedColor = "#94A3B8" if isDark else "#64748B"
        lbl = QLabel(Str.GetStr(Str.NotifSelectHint) or "请在左侧选择一条通知查看详情", self.detailContainer)
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl.setStyleSheet(f"color: {mutedColor}; padding: 64px 16px; font-size: 13px;")
        self.detailLayout.addStretch(1)
        self.detailLayout.addWidget(lbl)
        self.detailLayout.addStretch(1)

    def _RenderSelectedDetail(self):
        item = self._FindItemById(self._selectedId)
        if item is None:
            self._RenderDetailPlaceholder()
        else:
            self._RenderDetail(item)

    def _RenderDetail(self, item: dict):
        self._ClearDetailLayout()
        isDark = Setting.ThemeIndex.autoValue == 1
        primary = QtOwner().GetThemeColorList(0)
        cardBg = "#22252D" if isDark else "#FFFFFF"
        cardBorder = "#2E333E" if isDark else "#E2E8F0"
        textColor = "#E8ECF2" if isDark else "#1E293B"
        mutedColor = "#94A3B8" if isDark else "#64748B"

        card = QFrame(self.detailContainer)
        card.setObjectName("notifDetailCard")
        card.setStyleSheet(
            f"QFrame#notifDetailCard {{ background-color: {cardBg}; border: 1px solid {cardBorder}; border-radius: 12px; }}"
        )
        cardLayout = QVBoxLayout(card)
        cardLayout.setContentsMargins(16, 14, 16, 16)
        cardLayout.setSpacing(10)

        # 标题与已读/未读切换按钮
        headerRow = QHBoxLayout()
        headerRow.setSpacing(8)
        titleLabel = QLabel(_FormatNotificationTitle(item), card)
        titleLabel.setWordWrap(True)
        titleLabel.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        tFont = _MakeBodyFont(14.0, bold=True)
        titleLabel.setFont(tFont)
        titleLabel.setStyleSheet(f"color: {textColor};")
        headerRow.addWidget(titleLabel, 1)

        isRead = _IsItemRead(item)
        notifId = str(item.get("id") or "")
        toggleBtn = QPushButton(
            (Str.GetStr(Str.NotifMarkUnread) or "标为未读") if isRead else (Str.GetStr(Str.NotifMarkRead) or "标为已读"),
            card,
        )
        toggleBtn.setCursor(Qt.PointingHandCursor)
        toggleBtn.setFixedHeight(28)
        toggleBtn.clicked.connect(partial(self.SetNotificationRead, notifId, 0 if isRead else 1, False))
        headerRow.addWidget(toggleBtn)
        cardLayout.addLayout(headerRow)

        # 元信息行
        metaRow = QHBoxLayout()
        metaRow.setSpacing(8)
        metaText = _FormatTypeLabel(item)
        dateText = str(item.get("date") or "").strip()
        if dateText:
            metaText += f" · {dateText}"
        metaLabel = QLabel(metaText, card)
        metaLabel.setStyleSheet(f"color: {mutedColor}; font-size: 12px;")
        metaRow.addWidget(metaLabel)

        survey = JmParser.ParseNotificationSurvey(item)
        if survey is not None:
            bText, bStyle = self._SurveyBadgeStyle(survey["status"], isDark)
            sBadge = QLabel(bText, card)
            sBadge.setStyleSheet(bStyle)
            metaRow.addWidget(sBadge)

        readPill = QLabel(
            (Str.GetStr(Str.NotifRead) or "已读") if isRead else (Str.GetStr(Str.NotifUnread) or "未读"),
            card,
        )
        if isRead:
            readPill.setStyleSheet(
                f"background-color: {'#334155' if isDark else '#E2E8F0'}; color: {mutedColor}; border-radius: 6px; padding: 1px 7px; font-size: 11px;"
            )
        else:
            readPill.setStyleSheet(
                f"background-color: {primary}; color: #FFFFFF; border-radius: 6px; padding: 1px 7px; font-size: 11px; font-weight: 600;"
            )
        metaRow.addWidget(readPill)
        metaRow.addStretch(1)
        cardLayout.addLayout(metaRow)

        divider = QFrame(card)
        divider.setFrameShape(QFrame.Shape.HLine)
        divider.setStyleSheet(f"background-color: {cardBorder}; max-height: 1px;")
        cardLayout.addWidget(divider)

        # 正文内容
        if survey is not None:
            self._BuildSurveyBody(card, cardLayout, item, survey, isDark, primary, cardBg, cardBorder, textColor, mutedColor)
        elif isinstance(item.get("content"), list):
            self._BuildComicFollowBody(card, cardLayout, item.get("content"), isDark, primary, cardBorder, textColor, mutedColor)
        else:
            self._BuildHtmlBody(card, cardLayout, item.get("content"), textColor, cardBg, primary)

        self.detailLayout.addWidget(card)
        self.detailLayout.addStretch(1)

    def _BuildHtmlBody(self, parent, layout, content, textColor: str, cardBg: str, primary: str):
        text = str(content or "").strip()
        if not text:
            return
        browser = _AutoResizeTextBrowser(parent, minHeight=80)
        browser.setObjectName("notifContentBrowser")
        browser.setOpenExternalLinks(False)
        browser.setOpenLinks(False)
        browser.anchorClicked.connect(self._OnDetailLinkClicked)

        # 使用不透明背景与系统清晰字体策略，避免 Windows Qt 透明视口导致 ClearType 降级发虚
        bodyFont = _MakeBodyFont(11.0, bold=False)
        browser.setFont(bodyFont)
        browser.document().setDefaultFont(bodyFont)

        browser.setStyleSheet(
            f"""
            QTextBrowser#notifContentBrowser {{
                background-color: {cardBg};
                color: {textColor};
                border: none;
                padding: 2px 0px;
                selection-background-color: {primary};
                selection-color: #FFFFFF;
            }}
            """
        )

        pal = browser.palette()
        bgColor = QColor(cardBg)
        fgColor = QColor(textColor)
        pal.setColor(QPalette.ColorRole.Base, bgColor)
        pal.setColor(QPalette.ColorRole.Window, bgColor)
        pal.setColor(QPalette.ColorRole.Text, fgColor)
        pal.setColor(QPalette.ColorRole.WindowText, fgColor)
        browser.setPalette(pal)
        browser.viewport().setPalette(pal)
        browser.viewport().setAutoFillBackground(True)
        browser.document().setDefaultStyleSheet(
            f"""
            body, div, p, li, span {{
                font-family: "Microsoft YaHei UI", "PingFang SC", "Segoe UI", sans-serif;
                font-size: 11pt;
                line-height: 175%;
                color: {textColor};
            }}
            p {{
                margin-top: 0px;
                margin-bottom: 10px;
            }}
            a {{
                color: {primary};
                text-decoration: none;
            }}
            """
        )
        if "<" in text and ">" in text:
            # 去掉服务端偶发写死的过小字号样式，确保桌面端阅读清晰
            cleanedHtml = re.sub(
                r"(?i)font-size\s*:\s*\d+(?:\.\d+)?(?:px|pt|em|rem)\s*;?",
                "",
                text,
            )
            browser.setHtml(f"<div>{cleanedHtml}</div>")
        else:
            escaped = html.escape(text).replace("\r\n", "\n").replace("\r", "\n")
            paragraphs = [
                "<p>{}</p>".format(part.replace("\n", "<br/>"))
                for part in escaped.split("\n\n")
                if part.strip()
            ]
            browser.setHtml("".join(paragraphs) if paragraphs else f"<p>{escaped}</p>")
        browser.SyncHeight()
        layout.addWidget(browser)

    def _OnDetailLinkClicked(self, url: QUrl):
        urlStr = url.toString()
        comicId = _ExtractComicIdFromUrl(urlStr)
        if comicId:
            QtOwner().OpenBookInfo(comicId)
            return
        if url.scheme() in ("http", "https"):
            QDesktopServices.openUrl(url)

    def _BuildComicFollowBody(self, parent, layout, entries: list, isDark: bool, primary: str, cardBorder: str, textColor: str, mutedColor: str):
        rowBg = "#2A2E38" if isDark else "#F8FAFC"
        if not entries:
            emptyLbl = QLabel(Str.GetStr(Str.NotifEmpty) or "暂无更新条目", parent)
            emptyLbl.setStyleSheet(f"color: {mutedColor};")
            layout.addWidget(emptyLbl)
            return
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            comicId = str(entry.get("comicId") or entry.get("id") or "").strip()
            comicTitle = str(entry.get("comicTitle") or entry.get("name") or f"JM{comicId}").strip()
            updateDate = str(entry.get("updateDate") or "").strip()

            rowFrame = QFrame(parent)
            rowFrame.setStyleSheet(
                f"QFrame {{ background-color: {rowBg}; border: 1px solid {cardBorder}; border-radius: 8px; }}"
            )
            rLayout = QHBoxLayout(rowFrame)
            rLayout.setContentsMargins(12, 8, 12, 8)
            rLayout.setSpacing(10)

            infoCol = QVBoxLayout()
            infoCol.setSpacing(2)
            if updateDate:
                dateLbl = QLabel(updateDate, rowFrame)
                dateLbl.setStyleSheet(f"color: {mutedColor}; font-size: 11px; border: none;")
                infoCol.addWidget(dateLbl)
            titleLbl = QLabel(comicTitle, rowFrame)
            titleLbl.setWordWrap(True)
            titleLbl.setStyleSheet(f"color: {textColor}; font-size: 13px; font-weight: 600; border: none;")
            infoCol.addWidget(titleLbl)
            rLayout.addLayout(infoCol, 1)

            if comicId:
                openBtn = QPushButton(Str.GetStr(Str.Open) or "打开", rowFrame)
                openBtn.setCursor(Qt.PointingHandCursor)
                openBtn.setFixedHeight(30)
                openBtn.setStyleSheet(
                    f"QPushButton {{ background-color: {primary}; color: #FFFFFF; border: none; border-radius: 6px; padding: 4px 12px; font-weight: 600; }}"
                )
                openBtn.clicked.connect(partial(QtOwner().OpenBookInfo, comicId))
                rLayout.addWidget(openBtn)

            layout.addWidget(rowFrame)

    def _BuildSurveyBody(self, parent, layout, item: dict, survey: dict, isDark: bool, primary: str, cardBg: str, cardBorder: str, textColor: str, mutedColor: str):
        status = survey["status"]
        reward = survey.get("reward")
        surveyId = survey["id"]
        questions = survey.get("questions") or []

        if status == "closed":
            banner = QLabel(Str.GetStr(Str.SurveyClosedDesc) or "此问卷调查已结束，感谢您的关注", parent)
            banner.setWordWrap(True)
            banner.setStyleSheet(
                f"background-color: {'#2A2E38' if isDark else '#F1F5F9'}; color: {mutedColor}; "
                f"border: 1px solid {cardBorder}; border-radius: 8px; padding: 10px 12px;"
            )
            layout.addWidget(banner)
            return

        if status == "completed":
            rewardText = _FormatRewardText(reward)
            doneTitle = Str.GetStr(Str.SurveyDone) or "已完成问卷作答"
            bannerText = f"✓ {doneTitle}" + (f"（已获得奖励：{rewardText}）" if rewardText else "")
            banner = QLabel(bannerText, parent)
            banner.setWordWrap(True)
            banner.setStyleSheet(
                f"background-color: {'#14532D' if isDark else '#ECFDF5'}; "
                f"color: {'#86EFAC' if isDark else '#047857'}; "
                f"border: 1px solid {'#166534' if isDark else '#A7F3D0'}; "
                f"border-radius: 8px; padding: 10px 12px; font-weight: 600;"
            )
            layout.addWidget(banner)

            if questions:
                recHeader = QLabel(Str.GetStr(Str.SurveyRecord) or "您的作答记录", parent)
                recHeader.setStyleSheet(f"color: {textColor}; font-weight: 700; margin-top: 6px;")
                layout.addWidget(recHeader)
                answers = survey.get("answers") or {}
                for idx, q in enumerate(questions, 1):
                    qLabel = QLabel(f"{idx}. {q['title']}", parent)
                    qLabel.setWordWrap(True)
                    qLabel.setStyleSheet(f"color: {textColor}; font-size: 13px; margin-top: 4px;")
                    layout.addWidget(qLabel)

                    optRow = QHBoxLayout()
                    optRow.setSpacing(8)
                    chosen = str(answers.get(q["id"]) or "")
                    for score in ("1", "2", "3", "4", "5"):
                        rb = QRadioButton(f"{score} 分", parent)
                        rb.setEnabled(False)
                        rb.setChecked(chosen == score)
                        optRow.addWidget(rb)
                    optRow.addStretch(1)
                    layout.addLayout(optRow)

            hintLbl = QLabel(Str.GetStr(Str.SurveyScaleHint) or "评分说明：1分表示非常不满意，5分表示非常满意", parent)
            hintLbl.setWordWrap(True)
            hintLbl.setStyleSheet(f"color: {mutedColor}; font-size: 12px; margin-top: 6px;")
            layout.addWidget(hintLbl)
            return

        # status == "open"
        if str(item.get("content") or "").strip():
            self._BuildHtmlBody(parent, layout, item.get("content"), textColor, cardBg, primary)

        rewardText = _FormatRewardText(reward)
        inviteText = (
            f"完成问卷可获得奖励：{rewardText}" if rewardText else "欢迎参与本次站内问卷调查，请按实际情况评分："
        )
        inviteBanner = QLabel(inviteText, parent)
        inviteBanner.setWordWrap(True)
        inviteBanner.setStyleSheet(
            f"background-color: {'#3A2A1C' if isDark else '#FFF7ED'}; "
            f"color: {'#FDBA74' if isDark else '#9A3412'}; "
            f"border: 1px solid {'#7C2D12' if isDark else '#FED7AA'}; "
            f"border-radius: 8px; padding: 8px 12px; font-size: 12px;"
        )
        layout.addWidget(inviteBanner)

        curAnswers = self._surveyAnswers.setdefault(surveyId, {})
        for idx, q in enumerate(questions, 1):
            qid = q["id"]
            isMissing = qid in self._surveyMissing
            qBox = QFrame(parent)
            if isMissing:
                qBox.setStyleSheet(
                    "QFrame { border: 1.5px solid #DC2626; border-radius: 8px; padding: 6px; }"
                )
            else:
                qBox.setStyleSheet("QFrame { border: none; }")
            qLayout = QVBoxLayout(qBox)
            qLayout.setContentsMargins(6, 4, 6, 4)
            qLayout.setSpacing(6)

            qTitle = QLabel(f"{idx}. {q['title']}", qBox)
            qTitle.setWordWrap(True)
            qTitle.setStyleSheet(
                f"color: {'#F87171' if isMissing else textColor}; font-size: 13px; font-weight: 600; border: none;"
            )
            qLayout.addWidget(qTitle)

            optRow = QHBoxLayout()
            optRow.setSpacing(12)
            group = QButtonGroup(qBox)
            self._surveyRadioGroups.append(group)
            for score in ("1", "2", "3", "4", "5"):
                rb = QRadioButton(f"{score} 分", qBox)
                rb.setCursor(Qt.PointingHandCursor)
                rb.setChecked(curAnswers.get(qid) == score)
                rb.toggled.connect(partial(self._OnSurveyAnswerToggled, surveyId, qid, score))
                group.addButton(rb)
                optRow.addWidget(rb)
            optRow.addStretch(1)
            qLayout.addLayout(optRow)

            if isMissing:
                reqLbl = QLabel(Str.GetStr(Str.SurveyRequired) or "此题为必填项", qBox)
                reqLbl.setStyleSheet("color: #EF4444; font-size: 11px; font-weight: 600; border: none;")
                qLayout.addWidget(reqLbl)

            layout.addWidget(qBox)

        hintLbl = QLabel(Str.GetStr(Str.SurveyScaleHint) or "评分说明：1分表示非常不满意，5分表示非常满意", parent)
        hintLbl.setWordWrap(True)
        hintLbl.setStyleSheet(f"color: {mutedColor}; font-size: 12px;")
        layout.addWidget(hintLbl)

        if self._surveyMissing:
            missLbl = QLabel(
                (Str.GetStr(Str.SurveyMissing) or "还有 {} 题尚未作答，请完成后再提交").format(len(self._surveyMissing)),
                parent,
            )
            missLbl.setStyleSheet("color: #EF4444; font-weight: 600; font-size: 12px;")
            layout.addWidget(missLbl)

        if self._surveyError:
            errLbl = QLabel(self._surveyError, parent)
            errLbl.setWordWrap(True)
            errLbl.setStyleSheet("color: #EF4444; font-size: 12px;")
            layout.addWidget(errLbl)

        submitBtn = QPushButton(
            (Str.GetStr(Str.SurveySubmitting) or "提交中...") if self._surveySubmitting else (Str.GetStr(Str.SurveySubmit) or "提交问卷"),
            parent,
        )
        submitBtn.setObjectName("surveySubmitButton")
        submitBtn.setProperty("variant", "primary")
        submitBtn.setCursor(Qt.PointingHandCursor)
        submitBtn.setFixedHeight(36)
        submitBtn.setEnabled(not self._surveySubmitting and len(questions) > 0)
        submitBtn.clicked.connect(partial(self.SubmitActiveSurvey, item, survey))
        layout.addWidget(submitBtn)

    def _OnSurveyAnswerToggled(self, surveyId: str, qid: str, score: str, checked: bool):
        if not checked:
            return
        self._surveyAnswers.setdefault(surveyId, {})[qid] = score
        if qid in self._surveyMissing:
            self._surveyMissing.discard(qid)
            self._RenderSelectedDetail()

    def SubmitActiveSurvey(self, item: dict, survey: dict):
        if self._surveySubmitting or not self._IsUserLoggedIn():
            return
        surveyId = survey["id"]
        answers = dict(self._surveyAnswers.get(surveyId) or {})
        missing = [q["id"] for q in survey.get("questions") or [] if not answers.get(q["id"])]
        if missing:
            self._surveyMissing = set(missing)
            self._surveyError = ""
            self._RenderSelectedDetail()
            return
        self._surveyMissing.clear()
        self._surveyError = ""
        self._surveySubmitting = True
        self._RenderSelectedDetail()
        QtOwner().ShowLoading()
        self.AddHttpTask(
            req.PostSurveyReq2(surveyId, answers),
            self._SubmitSurveyBack,
            (str(item.get("id") or ""), answers),
        )

    def _SubmitSurveyBack(self, raw, ctx):
        notifId, submittedAnswers = ctx
        QtOwner().CloseLoading()
        self._surveySubmitting = False
        if raw.get("st") == Status.Ok:
            returnedAnswers = raw.get("answers") or submittedAnswers
            item = self._FindItemById(notifId)
            if item is not None:
                item["is_qpolled"] = True
                item["answers"] = dict(returnedAnswers)
                item["read"] = 1
            self._surveyError = ""
            self._RenderList()
            if self._selectedId == notifId:
                self._RenderSelectedDetail()
            self.RefreshUnreadCount()
            msg = raw.get("message") or Str.GetStr(Str.SurveySubmitSuc) or "问卷提交成功"
            QtOwner().ShowMsg(msg)
        else:
            self._surveyError = raw.get("errorMsg") or raw.get("message") or Str.GetStr(Str.SurveySubmitFail) or "问卷提交失败，请稍后再试"
            if self._selectedId == notifId:
                self._RenderSelectedDetail()
            QtOwner().ShowError(self._surveyError)
