from datetime import datetime
import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from component.list.comic_list_widget import ComicListWidget
from config import config
from config.setting import Setting
from qt_owner import QtOwner
from server import Log, Status, req
from task.qt_task import QtTaskBase
from tools.book import BookInfo
from tools.str import Str


class TrackedComicsWidget(QWidget, QtTaskBase):
    """官方连载追更列表组件（对接 POST /album_tracking 与 POST /album_sertracking）。"""

    MAX_TRACKED = 500
    PAGE_SIZE = 20
    RECENT_DAYS = 3

    def __init__(self, parent=None):
        QWidget.__init__(self, parent)
        QtTaskBase.__init__(self)
        self.setObjectName("trackedComicsWidget")

        self._loaded = False
        self._dirty = False
        self._total = 0
        self._unfollowPending = 0
        self._unfollowSuccess = 0
        self._unfollowLastMsg = ""
        self._unfollowFailMsg = ""

        self._SetupUi()
        self.RefreshTheme()

    def _SetupUi(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(8)

        # 未登录提示
        self.loginPromptWidget = QFrame(self)
        self.loginPromptWidget.setObjectName("trackedLoginCard")
        loginLayout = QVBoxLayout(self.loginPromptWidget)
        loginLayout.setContentsMargins(24, 48, 24, 48)
        loginLayout.setSpacing(12)
        loginLayout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.loginPromptLabel = QLabel(
            Str.GetStr(Str.SerTrackNeedLogin) or "请先登录账号查看官方连载追更列表",
            self.loginPromptWidget,
        )
        self.loginPromptLabel.setAlignment(Qt.AlignmentFlag.AlignCenter)
        f = self.loginPromptLabel.font()
        f.setBold(True)
        self.loginPromptLabel.setFont(f)
        loginLayout.addWidget(self.loginPromptLabel)

        self.goLoginButton = QPushButton(Str.GetStr(Str.GoLogin) or "前往登录", self.loginPromptWidget)
        self.goLoginButton.setProperty("variant", "primary")
        self.goLoginButton.setCursor(Qt.PointingHandCursor)
        self.goLoginButton.setFixedHeight(34)
        self.goLoginButton.setMinimumWidth(130)
        self.goLoginButton.clicked.connect(QtOwner().OpenLogin)
        loginLayout.addWidget(self.goLoginButton, 0, Qt.AlignmentFlag.AlignCenter)
        root.addWidget(self.loginPromptWidget, 1)

        # 主内容区
        self.contentWidget = QWidget(self)
        contentLayout = QVBoxLayout(self.contentWidget)
        contentLayout.setContentsMargins(0, 0, 0, 0)
        contentLayout.setSpacing(8)

        # 顶部工具栏
        topBar = QHBoxLayout()
        topBar.setSpacing(8)
        self.countLabel = QLabel("", self.contentWidget)
        boldFont = self.countLabel.font()
        boldFont.setBold(True)
        self.countLabel.setFont(boldFont)
        topBar.addWidget(self.countLabel)

        topBar.addStretch(1)

        self.openNotifButton = QPushButton(Str.GetStr(Str.NotifTabComicFollow) or "漫画追更通知", self.contentWidget)
        self.openNotifButton.setCursor(Qt.PointingHandCursor)
        self.openNotifButton.setFixedHeight(32)
        self.openNotifButton.clicked.connect(lambda: QtOwner().OpenNotifications(tab="comic_follow"))
        topBar.addWidget(self.openNotifButton)

        self.refreshButton = QPushButton(Str.GetStr(Str.SubCommentRefresh) or "刷新", self.contentWidget)
        self.refreshButton.setCursor(Qt.PointingHandCursor)
        self.refreshButton.setFixedHeight(32)
        self.refreshButton.clicked.connect(self.RefreshDataFocus)
        topBar.addWidget(self.refreshButton)
        contentLayout.addLayout(topBar)

        # 漫画列表
        self.bookList = ComicListWidget(self.contentWidget)
        self.bookList.isDelMenu = True
        self.bookList.LoadCallBack = self.LoadNextPage
        self.bookList.DelCallBack = self.UnfollowBook
        self.bookList.BatchDelCallBack = self.BatchUnfollowBooks
        contentLayout.addWidget(self.bookList, 1)

        # 空状态提示
        self.emptyWidget = QWidget(self.contentWidget)
        emptyLayout = QVBoxLayout(self.emptyWidget)
        emptyLayout.setContentsMargins(16, 48, 16, 48)
        emptyLayout.setSpacing(8)
        emptyLayout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.emptyTitleLabel = QLabel(Str.GetStr(Str.SerTrackEmpty) or "还没有追更任何连载漫画", self.emptyWidget)
        self.emptyTitleLabel.setAlignment(Qt.AlignmentFlag.AlignCenter)
        etFont = self.emptyTitleLabel.font()
        etFont.setBold(True)
        self.emptyTitleLabel.setFont(etFont)
        self.emptyDescLabel = QLabel(
            Str.GetStr(Str.SerTrackEmptyDesc) or "在漫画详情页点击「追更」按钮，即可订阅官方连载更新通知",
            self.emptyWidget,
        )
        self.emptyDescLabel.setProperty("role", "muted")
        self.emptyDescLabel.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.emptyDescLabel.setWordWrap(True)
        emptyLayout.addWidget(self.emptyTitleLabel)
        emptyLayout.addWidget(self.emptyDescLabel)
        self.emptyWidget.setVisible(False)
        contentLayout.addWidget(self.emptyWidget, 1)

        # 底部分页条
        bottomBar = QHBoxLayout()
        bottomBar.setSpacing(8)
        self.hintLabel = QLabel("右键漫画卡片可取消追更，也支持多选模式批量取消追更", self.contentWidget)
        self.hintLabel.setProperty("role", "muted")
        bottomBar.addWidget(self.hintLabel, 1)

        self.pagesLabel = QLabel("1/1", self.contentWidget)
        bottomBar.addWidget(self.pagesLabel)

        self.spinBox = QSpinBox(self.contentWidget)
        self.spinBox.setMinimum(1)
        self.spinBox.setMaximum(1)
        self.spinBox.setFixedHeight(28)
        self.spinBox.setFixedWidth(68)
        bottomBar.addWidget(self.spinBox)

        self.jumpButton = QPushButton(Str.GetStr(Str.JumpPage) or "跳转", self.contentWidget)
        self.jumpButton.setCursor(Qt.PointingHandCursor)
        self.jumpButton.setFixedHeight(28)
        self.jumpButton.clicked.connect(self.JumpPage)
        bottomBar.addWidget(self.jumpButton)

        contentLayout.addLayout(bottomBar)
        root.addWidget(self.contentWidget, 1)

        self._UpdateHeaderState()
        self._SyncLoginState()

    def _IsUserLoggedIn(self) -> bool:
        return bool(getattr(QtOwner().user, "isLogin", False) or config.LoginUserName)

    def _SyncLoginState(self):
        loggedIn = self._IsUserLoggedIn()
        self.loginPromptWidget.setVisible(not loggedIn)
        self.contentWidget.setVisible(loggedIn)

    def Retranslate(self):
        self.loginPromptLabel.setText(Str.GetStr(Str.SerTrackNeedLogin) or "请先登录账号查看官方连载追更列表")
        self.goLoginButton.setText(Str.GetStr(Str.GoLogin) or "前往登录")
        self.openNotifButton.setText(Str.GetStr(Str.NotifTabComicFollow) or "漫画追更通知")
        self.refreshButton.setText(Str.GetStr(Str.SubCommentRefresh) or "刷新")
        self.emptyTitleLabel.setText(Str.GetStr(Str.SerTrackEmpty) or "还没有追更任何连载漫画")
        self.emptyDescLabel.setText(
            Str.GetStr(Str.SerTrackEmptyDesc) or "在漫画详情页点击「追更」按钮，即可订阅官方连载更新通知"
        )
        self.jumpButton.setText(Str.GetStr(Str.JumpPage) or "跳转")
        self._UpdateHeaderState()

    def RefreshTheme(self):
        isDark = Setting.ThemeIndex.autoValue == 1
        cardBg = "#22252D" if isDark else "#FFFFFF"
        cardBorder = "#2E333E" if isDark else "#E2E8F0"
        self.loginPromptWidget.setStyleSheet(
            f"QFrame#trackedLoginCard {{ background-color: {cardBg}; border: 1px solid {cardBorder}; border-radius: 12px; }}"
        )

    def MarkDirty(self):
        self._dirty = True

    def EnsureLoaded(self, force: bool = False):
        self._SyncLoginState()
        if not self._IsUserLoggedIn():
            return
        if force or self._dirty or not self._loaded:
            self._dirty = False
            self.RefreshDataFocus()

    def Clear(self):
        self.ClearTask()
        self._loaded = False
        self._dirty = False
        self._total = 0
        self._unfollowPending = 0
        self._unfollowSuccess = 0
        self._unfollowLastMsg = ""
        self._unfollowFailMsg = ""
        self.bookList.UpdatePage(1, 1)
        self.bookList.UpdateState()
        self.bookList.clear()
        self._UpdateHeaderState()
        self._SyncLoginState()

    def _VisibleBookCount(self) -> int:
        visible = 0
        for row in range(self.bookList.count()):
            item = self.bookList.item(row)
            if item is not None and not item.isHidden():
                visible += 1
        return visible

    def _UpdateHeaderState(self):
        visibleCount = self._VisibleBookCount()
        count = max(self._total, visibleCount)
        self.countLabel.setText(f"官方连载追更 {count} / {self.MAX_TRACKED}")
        self.pagesLabel.setText(self.bookList.GetPageStr())
        hasItems = visibleCount > 0
        self.bookList.setVisible(hasItems or not self._loaded)
        self.emptyWidget.setVisible(self._loaded and not hasItems)

    def RefreshDataFocus(self):
        self._SyncLoginState()
        if not self._IsUserLoggedIn():
            return
        self.bookList.UpdatePage(1, 1)
        self.bookList.UpdateState()
        self.bookList.clear()
        self.RefreshData(1)

    def RefreshData(self, page: int = 1):
        QtOwner().ShowLoading()
        self.AddHttpTask(req.GetAlbumTrackListReq2(page=page), self._LoadBack, int(page))

    def _FormatBookUpdateCategory(self, book: BookInfo):
        addTime = int(getattr(book.baseInfo, "addTime", 0) or 0)
        isRecent = False
        parts = []
        if addTime > 0:
            daysAgo = (time.time() - addTime) / 86400.0
            if 0 <= daysAgo <= self.RECENT_DAYS:
                isRecent = True
                parts.append(Str.GetStr(Str.SerTrackRecentUpdate) or "近期更新")
            try:
                dateStr = datetime.fromtimestamp(addTime).strftime("%Y-%m-%d")
                parts.append(f"更新于 {dateStr}")
            except Exception:
                pass
        if book.baseInfo.category:
            parts.extend([c for c in book.baseInfo.category if c])
        return " · ".join(parts), isRecent

    def _LoadBack(self, raw, page: int):
        QtOwner().CloseLoading()
        try:
            st = raw.get("st")
            if st == Status.Ok:
                self._loaded = True
                bookList = raw.get("bookList") or []
                total = int(raw.get("total") or 0)
                self._total = max(total, len(bookList)) if page == 1 else max(self._total, total)
                if page == 1:
                    maxPage = max(1, (self._total + self.PAGE_SIZE - 1) // self.PAGE_SIZE) if self._total > 0 else 1
                    self.bookList.UpdateMaxPage(maxPage)
                    self.spinBox.setMaximum(maxPage)
                self.bookList.UpdatePage(page, self.bookList.pages)
                self.spinBox.setValue(min(max(1, page), max(1, self.bookList.pages)))
                for book in bookList:
                    assert isinstance(book, BookInfo)
                    categoryStr, isRecent = self._FormatBookUpdateCategory(book)
                    title = book.baseInfo.title or f"JM{book.baseInfo.id}"
                    url = book.baseInfo.coverUrl
                    tags = ",".join(book.baseInfo.tagList) if isinstance(book.baseInfo.tagList, list) else ""
                    isShiled = QtOwner().IsInFilter(categoryStr, tags, title) if QtOwner().owner is not None else False
                    self.bookList.AddBookItem(
                        book.baseInfo.id,
                        title,
                        categoryStr,
                        url,
                        isShowToolButton=isRecent,
                        isShiled=isShiled,
                        rawBook=book,
                    )
                self._UpdateHeaderState()
            else:
                QtOwner().CheckShowMsg(raw)
        except Exception as es:
            Log.Error(es)
        finally:
            self.bookList.UpdateState()

    def LoadNextPage(self):
        if self.bookList.page < self.bookList.pages:
            self.RefreshData(self.bookList.page + 1)

    def JumpPage(self):
        page = int(self.spinBox.value())
        if 1 <= page <= self.bookList.pages:
            self.bookList.clear()
            self.RefreshData(page)

    def UnfollowBook(self, bookId):
        if not self._IsUserLoggedIn():
            QtOwner().ShowError(Str.GetStr(Str.NotLogin))
            return
        bookId = str(bookId or "").strip()
        if not bookId:
            return
        self._StartUnfollow([bookId])

    def BatchUnfollowBooks(self, bookIds):
        if not self._IsUserLoggedIn():
            QtOwner().ShowError(Str.GetStr(Str.NotLogin))
            return
        ids = [str(bid or "").strip() for bid in (bookIds or []) if str(bid or "").strip()]
        if not ids:
            return
        self._StartUnfollow(ids)

    def _StartUnfollow(self, bookIds):
        if self._unfollowPending <= 0:
            self._unfollowPending = 0
            self._unfollowSuccess = 0
            self._unfollowLastMsg = ""
            self._unfollowFailMsg = ""
        self._unfollowPending += len(bookIds)
        QtOwner().ShowLoading()
        for bookId in bookIds:
            self.AddHttpTask(req.ToggleAlbumSerTrackReq2(bookId), self._UnfollowBack, bookId)

    def _UnfollowBack(self, raw, bookId):
        st = raw.get("st")
        if st == Status.Ok:
            self.bookList.DelBookID(bookId)
            self._total = max(0, self._total - 1)
            self._unfollowSuccess += 1
            if raw.get("message"):
                self._unfollowLastMsg = raw["message"]
        else:
            err = raw.get("errorMsg") or raw.get("message") or ""
            if err:
                self._unfollowFailMsg = err
        self._unfollowPending = max(0, self._unfollowPending - 1)
        if self._unfollowPending == 0:
            QtOwner().CloseLoading()
            self._UpdateHeaderState()
            failMsg = self._unfollowFailMsg
            okMsg = self._unfollowLastMsg
            okCount = self._unfollowSuccess
            self._unfollowSuccess = 0
            self._unfollowLastMsg = ""
            self._unfollowFailMsg = ""
            if failMsg:
                QtOwner().ShowError(failMsg)
            elif okCount > 0:
                QtOwner().ShowMsg(okMsg if okMsg else (Str.GetStr(Str.SerTrackUnfollowed) or "已取消追更"))
            else:
                QtOwner().CheckShowMsg(raw)
