import time

from PySide6.QtCore import QCoreApplication, QTimer, Qt
from PySide6.QtWidgets import QCheckBox, QWidget

from component.layout.flow_layout import FlowLayout
from config import config
from config.setting import Setting
from interface.ui_author_update import Ui_AuthorUpdate
from qt_owner import QtOwner
from server import Log, req
from task.qt_task import QtTaskBase
from tools.book import BookInfo, FavoriteInfo
from tools.langconv import ToZhHans
from tools.status import Status
from tools.str import Str


_PLACEHOLDER_AUTHORS = frozenset({
    "", "未知", "佚名", "无", "無", "none", "null", "n/a", "unknown", "various", "-", "—", "?", "？",
})


def _Tr(text):
    return QCoreApplication.translate("AuthorUpdate", text, None)


def _NormAuthor(name):
    """作者名归一化：去空白、转简体、小写，并过滤占位符。"""
    if not isinstance(name, str):
        return ""
    name = name.strip()
    if not name:
        return ""
    low = name.lower()
    if low in _PLACEHOLDER_AUTHORS:
        return ""
    try:
        name = ToZhHans(name)
    except Exception:
        pass
    low = name.lower()
    if low in _PLACEHOLDER_AUTHORS:
        return ""
    return low


class AuthorUpdateView(QWidget, Ui_AuthorUpdate, QtTaskBase):
    """关注作者更新：收集本地 + 云端收藏的作者，按作者搜索最新作品，支持分页、搜索与作者筛选。"""

    MAX_CONCURRENT = 4
    PAGE_SIZE = 20
    DEFAULT_MAX_FAVORITE_PAGES = 20
    DEFAULT_MAX_ONLINE_AUTHORS = 50
    AUTO_REFRESH_SECOND = 30 * 60
    RANGE_DAYS = [7, 30, 90, 0]

    def __init__(self, parent=None):
        QWidget.__init__(self, parent)
        Ui_AuthorUpdate.__init__(self)
        QtTaskBase.__init__(self)

        self._gen = 0
        self._running = False
        self._lastRefresh = 0
        self._lastAccount = ""
        self._queue = []
        self._inflight = 0
        self._favPages = 1
        self._favSucceeded = 0
        self._authorSucceeded = 0
        self._authors = {}          # norm_key -> display_name
        self._authorRecency = {}    # norm_key -> latest tick
        self._authorTotal = 0
        self._authorDone = 0
        self._favoriteIds = set()
        self._books = {}            # bookId -> BookInfo
        self._bookAuthor = {}       # bookId -> display author name
        self._bookAuthorKey = {}    # bookId -> norm author key
        self._newSince = 0

        self._searchText = ""
        self._filteredBooks = []
        self._page = 1
        self._pages = 1
        self._selectedAuthors = set()   # empty => all selected
        self._authorFacets = []         # [(key, display, count, latestTick)]
        self._authorCheckboxes = {}     # key -> QCheckBox
        self._authorPanelDirty = True

        self.setupUi(self)
        self.setObjectName("authorUpdateView")

        self.authorFlowLayout = FlowLayout(self.authorPanel)
        self.authorFlowLayout.setContentsMargins(4, 4, 4, 4)
        self.authorFlowLayout.setSpacing(6)
        self.authorScrollArea.hide()
        self.selectAllButton.hide()
        self.saveButton.hide()

        self.rangeBox.setCurrentIndex(1)
        self._InitOnlineLimitControls()

        self._searchTimer = QTimer(self)
        self._searchTimer.setSingleShot(True)
        self._searchTimer.setInterval(150)
        self._searchTimer.timeout.connect(self._FlushSearchText)

        self.lineEdit.textChanged.connect(self._OnSearchTextEdited)
        self.lineEdit.returnPressed.connect(self._FlushSearchText)
        self.refreshButton.clicked.connect(self.Refresh)
        self.rangeBox.currentIndexChanged.connect(lambda *_: self.Render(resetPage=True))
        self.hideFavoriteBox.stateChanged.connect(lambda *_: self.Render(resetPage=True))
        self.unfoldButton.clicked.connect(self.ToggleAuthorFilter)
        self.selectAllButton.clicked.connect(self.ToggleSelectAllAuthors)
        self.saveButton.clicked.connect(self.ApplyAuthorFilter)
        self.jumpButton.clicked.connect(self.JumpPage)
        self.bookList.LoadCallBack = self.LoadNextPage

        self.retranslateUi(self)
        self._UpdatePageControls()
        self._UpdateAuthorFilterLabel()

    def _InitOnlineLimitControls(self):
        self.favLimitSpin.setRange(1, 200)
        self.authorLimitSpin.setRange(1, 500)
        self.favLimitSpin.setValue(self._GetMaxFavoritePages())
        self.authorLimitSpin.setValue(self._GetMaxOnlineAuthors())
        self.favLimitSpin.valueChanged.connect(self._OnFavLimitChanged)
        self.authorLimitSpin.valueChanged.connect(self._OnAuthorLimitChanged)
        self.onlineLimitWidget.setVisible(True)

    def _OnFavLimitChanged(self, val):
        Setting.AuthorUpdateMaxFavPages.SetValue(max(1, int(val)))

    def _OnAuthorLimitChanged(self, val):
        Setting.AuthorUpdateMaxAuthors.SetValue(max(1, int(val)))

    def _GetMaxFavoritePages(self):
        try:
            v = int(Setting.AuthorUpdateMaxFavPages.value)
            return max(1, min(200, v))
        except Exception:
            return self.DEFAULT_MAX_FAVORITE_PAGES

    def _GetMaxOnlineAuthors(self):
        try:
            v = int(Setting.AuthorUpdateMaxAuthors.value)
            return max(1, min(500, v))
        except Exception:
            return self.DEFAULT_MAX_ONLINE_AUTHORS

    def retranslateUi(self, w):
        Ui_AuthorUpdate.retranslateUi(self, w)
        self.setWindowTitle(_Tr("作者更新"))
        self._UpdateAuthorFilterLabel()
        self._UpdatePageControls()

    def SwitchCurrent(self, **kwargs):
        refresh = kwargs.get("refresh")
        curAccount = str(config.LoginUserName or "")
        accountChanged = curAccount != self._lastAccount
        if self._running and not accountChanged:
            return
        if accountChanged or refresh or not self._lastRefresh or (time.time() - self._lastRefresh > self.AUTO_REFRESH_SECOND):
            self.Refresh()

    # ---------------- 搜索与作者筛选 ----------------

    def _OnSearchTextEdited(self, _text):
        self._searchTimer.start()

    def _FlushSearchText(self):
        if self._searchTimer.isActive():
            self._searchTimer.stop()
        self.SearchTextChange(self.lineEdit.text())

    def SearchTextChange(self, text):
        cleaned = str(text or "").strip()
        if cleaned == self._searchText:
            return
        self._searchText = cleaned
        self.Render(resetPage=True)

    def _MatchesSearch(self, book, bookId):
        if not self._searchText:
            return True
        needle = ToZhHans(self._searchText).lower()
        haystack = " ".join([
            str(bookId),
            str(book.baseInfo.title or ""),
            str(self._bookAuthor.get(bookId, "")),
            str(book.baseInfo.author or ""),
            ",".join(book.baseInfo.category or []),
            ",".join(book.baseInfo.tagList or []),
        ])
        return needle in ToZhHans(haystack).lower()

    def ToggleAuthorFilter(self):
        show = self.authorScrollArea.isHidden()
        if show:
            if self._authorPanelDirty:
                self._RebuildAuthorPanel()
            self.authorScrollArea.show()
            self.selectAllButton.show()
            self.saveButton.show()
            self._SyncAuthorScrollHeight()
        else:
            self.authorScrollArea.hide()
            self.selectAllButton.hide()
            self.saveButton.hide()
        self._UpdateAuthorFilterLabel()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not self.authorScrollArea.isHidden():
            self._SyncAuthorScrollHeight()

    def _SyncAuthorScrollHeight(self):
        w = max(240, self.authorScrollArea.viewport().width())
        h = self.authorFlowLayout.heightForWidth(w)
        if h <= 0:
            h = self.authorFlowLayout.sizeHint().height()
        target = min(180, max(44, h + 12))
        self.authorScrollArea.setFixedHeight(target)

    def ToggleSelectAllAuthors(self):
        if not self._authorCheckboxes:
            return
        allChecked = all(cb.isChecked() for cb in self._authorCheckboxes.values())
        for cb in self._authorCheckboxes.values():
            cb.setChecked(not allChecked)

    def ApplyAuthorFilter(self):
        if self._authorCheckboxes:
            checked = {k for k, cb in self._authorCheckboxes.items() if cb.isChecked()}
            if len(checked) == len(self._authorCheckboxes) or not checked:
                self._selectedAuthors = set()
            else:
                self._selectedAuthors = checked
        self.authorScrollArea.hide()
        self.selectAllButton.hide()
        self.saveButton.hide()
        self._UpdateAuthorFilterLabel()
        self.Render(resetPage=True)

    def _UpdateAuthorFilterLabel(self):
        total = len(self._authorFacets)
        if not self._selectedAuthors:
            self.authorNumLabel.setText(_Tr("全部 ({})").format(total))
        else:
            self.authorNumLabel.setText(_Tr("已选 {}/{}").format(len(self._selectedAuthors), total))
        expanded = not self.authorScrollArea.isHidden()
        self.unfoldButton.setText(_Tr("收起") if expanded else _Tr("展开"))

    def _ClearAuthorPanel(self):
        while self.authorFlowLayout.count():
            item = self.authorFlowLayout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self._authorCheckboxes.clear()

    def _RebuildAuthorPanel(self):
        self._ClearAuthorPanel()
        for key, display, count, _tick in self._authorFacets:
            cb = QCheckBox(f"{display} ({count})", self.authorPanel)
            cb.setChecked((not self._selectedAuthors) or (key in self._selectedAuthors))
            self.authorFlowLayout.addWidget(cb)
            self._authorCheckboxes[key] = cb
        self._authorPanelDirty = False
        self._UpdateAuthorFilterLabel()

    def _RebuildAuthorFacets(self):
        stats = {}  # key -> [display, count, latestTick]
        for bookId, book in self._books.items():
            key = self._bookAuthorKey.get(bookId, "")
            if not key:
                continue
            display = self._bookAuthor.get(bookId, key)
            tick = int(book.baseInfo.addTime or 0)
            entry = stats.get(key)
            if entry is None:
                stats[key] = [display, 1, tick]
            else:
                entry[1] += 1
                if tick > entry[2]:
                    entry[2] = tick
        self._authorFacets = sorted(
            [(k, v[0], v[1], v[2]) for k, v in stats.items()],
            key=lambda x: (-x[3], -x[2], x[1]),
        )
        validKeys = {x[0] for x in self._authorFacets}
        self._selectedAuthors &= validKeys
        self._authorPanelDirty = True
        if not self.authorScrollArea.isHidden():
            self._RebuildAuthorPanel()
            self._SyncAuthorScrollHeight()
        else:
            self._UpdateAuthorFilterLabel()

    # ---------------- 刷新流程 ----------------

    def Refresh(self):
        self._gen += 1
        gen = self._gen
        self._running = True
        self._lastAccount = str(config.LoginUserName or "")
        self._queue = []
        self._inflight = 0
        self._favPages = 1
        self._favSucceeded = 0
        self._authorSucceeded = 0
        self._authors = {}
        self._authorRecency = {}
        self._authorTotal = 0
        self._authorDone = 0
        self._favoriteIds = set()
        self._books = {}
        self._bookAuthor = {}
        self._bookAuthorKey = {}
        self._filteredBooks = []
        self._authorFacets = []
        self._authorPanelDirty = True
        self.refreshButton.setEnabled(False)
        self.bookList.clear()
        self.bookList.UpdateState(isLoading=True)
        self.msgLabel.setText(_Tr("正在读取收藏…"))
        self._LoadLocalFavorites(gen)

    def _LoadLocalFavorites(self, gen):
        owner = QtOwner().owner
        favView = getattr(owner, "localFavoriteView", None) if owner is not None else None
        db = getattr(favView, "db", None) if favView is not None else None
        if db is not None and hasattr(db, "LoadAuthorSummaryAsync"):
            db.LoadAuthorSummaryAsync(
                callback=lambda res, g=gen: self._OnLocalSummaryLoaded(res, g),
                errorCallback=lambda _err, g=gen: self._AfterLocalFavoritesLoaded(g),
            )
            return
        self._AfterLocalFavoritesLoaded(gen)

    def _OnLocalSummaryLoaded(self, res, gen):
        if gen != self._gen:
            return
        favIds, authorRows = res or (set(), [])
        self._favoriteIds.update(str(bid) for bid in favIds if bid)
        for authorName, tick, _bid in authorRows:
            self._AddAuthorCandidate(authorName, tick)
        self._AfterLocalFavoritesLoaded(gen)

    def _AfterLocalFavoritesLoaded(self, gen):
        if gen != self._gen:
            return
        if config.LoginUserName:
            self._queue.append(("fav", 1))
            self._Pump()
        elif self._authors:
            self._StartAuthors()
            self._Pump()
        else:
            self._running = False
            self.refreshButton.setEnabled(True)
            self.bookList.UpdateState(isLoading=False)
            self.msgLabel.setText(Str.GetStr(Str.NotLogin))

    def _AddAuthorCandidate(self, authorName, tick=0):
        key = _NormAuthor(authorName)
        if not key:
            return
        if key not in self._authors:
            self._authors[key] = str(authorName).strip()
        prevTick = self._authorRecency.get(key, 0)
        t = int(tick or 0)
        if t > prevTick:
            self._authorRecency[key] = t

    def _AddFavoriteBook(self, book):
        self._favoriteIds.add(str(book.baseInfo.id))
        author = book.baseInfo.author
        authors = author if isinstance(author, list) else [author]
        tick = int(getattr(book.baseInfo, "addTime", 0) or 0)
        for a in authors:
            self._AddAuthorCandidate(a, tick)

    def _Pump(self):
        while self._queue and self._inflight < self.MAX_CONCURRENT:
            kind, arg = self._queue.pop(0)
            self._inflight += 1
            if kind == "fav":
                self.AddHttpTask(req.GetFavoritesReq2(arg, "mr", ""), self._FavoriteBack, (self._gen, arg))
            else:
                self.AddHttpTask(req.GetSearchReq2(arg, "mr", 1, search_type="author"), self._AuthorBack, (self._gen, arg))
        if self._inflight == 0 and not self._queue:
            self._Finish()

    def _FavoriteBack(self, raw, v):
        gen, page = v
        if gen != self._gen:
            return
        self._inflight -= 1
        try:
            if raw.get("st") == Status.Ok:
                self._favSucceeded += 1
                f = raw["favorite"]
                assert isinstance(f, FavoriteInfo)
                for book in f.bookList:
                    self._AddFavoriteBook(book)
                if page == 1:
                    maxPages = self._GetMaxFavoritePages()
                    self._favPages = min(maxPages, (f.total - 1) // max(1, f.count) + 1)
                    for p in range(2, self._favPages + 1):
                        self._queue.append(("fav", p))
            else:
                Log.Warn("author update, load favorite fail, page:{}, st:{}".format(page, raw.get("st")))
                if page == 1:
                    QtOwner().CheckShowMsg(raw)
        except Exception as es:
            Log.Error(es)
        if self._inflight == 0 and not any(k == "fav" for k, _ in self._queue):
            self._StartAuthors()
        self._Pump()

    def _SelectOnlineAuthorKeys(self):
        maxAuthors = self._GetMaxOnlineAuthors()
        keys = sorted(self._authors.keys(), key=lambda k: (-self._authorRecency.get(k, 0), self._authors[k]))
        return keys[:maxAuthors]

    def _StartAuthors(self):
        if self._authorTotal:
            return
        selectedKeys = self._SelectOnlineAuthorKeys()
        self._authorTotal = len(selectedKeys)
        for key in selectedKeys:
            self._queue.append(("author", self._authors[key]))
        if self._authorTotal:
            self._UpdateProgress()

    def _AuthorBack(self, raw, v):
        gen, author = v
        if gen != self._gen:
            return
        self._inflight -= 1
        self._authorDone += 1
        try:
            if raw.get("st") == Status.Ok:
                self._authorSucceeded += 1
                key = _NormAuthor(author)
                for book in raw.get("bookList", []):
                    assert isinstance(book, BookInfo)
                    bAuthor = _NormAuthor(book.baseInfo.author)
                    if bAuthor and key not in bAuthor and bAuthor not in key:
                        continue
                    bookId = str(book.baseInfo.id)
                    if bookId not in self._books:
                        self._books[bookId] = book
                        self._bookAuthor[bookId] = author
                        self._bookAuthorKey[bookId] = key
            else:
                Log.Warn("author update, search fail, author:{}, st:{}".format(author, raw.get("st")))
        except Exception as es:
            Log.Error(es)
        self._UpdateProgress()
        self._Pump()

    def _UpdateProgress(self):
        self.msgLabel.setText(_Tr("正在检查作者 {}/{}").format(self._authorDone, self._authorTotal))

    def _Finish(self):
        if not self._running:
            return
        self._running = False
        self.refreshButton.setEnabled(True)
        self.bookList.UpdateState(isLoading=False)
        anySuccess = (self._authorSucceeded > 0) or (self._authorTotal == 0 and self._favSucceeded > 0)
        if anySuccess:
            now = int(time.time())
            self._newSince = Setting.AuthorUpdateLastTick.value
            Setting.AuthorUpdateLastTick.SetValue(now)
            self._lastRefresh = now
        self._RebuildAuthorFacets()
        self.Render(resetPage=True)

    # ---------------- 分页与渲染 ----------------

    def _UpdatePageControls(self):
        self._pages = max(1, (len(self._filteredBooks) - 1) // self.PAGE_SIZE + 1) if self._filteredBooks else 1
        self._page = max(1, min(self._page, self._pages))
        self.spinBox.setMaximum(self._pages)
        self.spinBox.setValue(self._page)
        self.pages.setText(f"{Str.GetStr(Str.Page)}：{self._page}/{self._pages}")
        self.bookList.UpdatePage(self._page, self._pages)

    def _AppendPageItems(self, page):
        start = (page - 1) * self.PAGE_SIZE
        end = start + self.PAGE_SIZE
        color = QtOwner().GetThemeColor()
        for book in self._filteredBooks[start:end]:
            bookId = str(book.baseInfo.id)
            self.bookList.AddBookItemByBook(book)
            item = self.bookList.item(self.bookList.count() - 1)
            widget = self.bookList.itemWidget(item) if item else None
            if not widget:
                continue
            parts = [self._bookAuthor.get(bookId, "")]
            if bookId in self._favoriteIds:
                parts.append(_Tr("已收藏"))
            if book.baseInfo.category:
                parts.append(",".join(book.baseInfo.category))
            widget.categoryLabel.setText(" · ".join(p for p in parts if p))
            if self._newSince and (book.baseInfo.addTime or 0) > self._newSince:
                widget.SetTitle(book.baseInfo.title, "<font color={}> ({})</font>".format(color, _Tr("新")))

    def LoadNextPage(self):
        if self._running or self._page >= self._pages:
            self.bookList.UpdateState(isLoading=False)
            return
        self._page += 1
        self._AppendPageItems(self._page)
        self._UpdatePageControls()
        self.bookList.UpdateState(isLoading=False)

    def JumpPage(self):
        if self._running:
            return
        # 兼容用户在 spinBox 键入数字但未失焦提交的场景
        try:
            self.spinBox.interpretText()
        except Exception:
            pass
        try:
            page = int(self.spinBox.text().strip())
        except Exception:
            page = self.spinBox.value()
        page = max(1, min(page, self._pages))
        self._page = page
        self.bookList.clear()
        self._AppendPageItems(self._page)
        self._UpdatePageControls()
        self.bookList.UpdateState(isLoading=False)

    def Render(self, resetPage=True):
        if self._running:
            return
        if not self._authorTotal and not self._books:
            self.bookList.clear()
            self._filteredBooks = []
            self._UpdatePageControls()
            self.msgLabel.setText(_Tr("收藏里没有找到作者信息"))
            return
        days = self.RANGE_DAYS[max(0, self.rangeBox.currentIndex())]
        minTick = int(time.time()) - days * 24 * 3600 if days else 0
        hideFavorite = self.hideFavoriteBox.isChecked()
        books = []
        newCount = 0
        for bookId, book in self._books.items():
            tick = int(book.baseInfo.addTime or 0)
            if minTick and tick < minTick:
                continue
            if hideFavorite and bookId in self._favoriteIds:
                continue
            if self._selectedAuthors and self._bookAuthorKey.get(bookId) not in self._selectedAuthors:
                continue
            if not self._MatchesSearch(book, bookId):
                continue
            books.append(book)
            if self._newSince and tick > self._newSince:
                newCount += 1
        books.sort(key=lambda b: int(b.baseInfo.addTime or 0), reverse=True)
        self._filteredBooks = books
        if resetPage:
            self._page = 1
        self._UpdatePageControls()
        self.bookList.clear()
        self._AppendPageItems(self._page)
        self.bookList.UpdateState(isLoading=False)
        msg = _Tr("{} 位作者，{} 部作品").format(self._authorTotal, len(books))
        if newCount:
            msg += _Tr("，{} 部新更新").format(newCount)
        self.msgLabel.setText(msg)
