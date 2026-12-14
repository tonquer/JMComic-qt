import time

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QComboBox, QCheckBox, QPushButton, QLabel

from component.list.comic_list_widget import ComicListWidget
from config import config
from config.setting import Setting
from qt_owner import QtOwner
from server import req, Log
from task.qt_task import QtTaskBase
from tools.book import BookInfo, FavoriteInfo
from tools.langconv import Converter
from tools.status import Status
from tools.str import Str


def _Tr(text):
    return QCoreApplication.translate("AuthorUpdate", text, None)


def _NormAuthor(name):
    """作者名归一化：去空白、转简体、小写，用于去重和匹配搜索结果。"""
    if not isinstance(name, str):
        return ""
    name = name.strip()
    if not name:
        return ""
    try:
        name = Converter('zh-hans').convert(name)
    except Exception:
        pass
    return name.lower()


class AuthorUpdateView(QWidget, QtTaskBase):
    """关注作者更新：收集收藏（云端 + 本地）里的作者，按作者搜索最新作品，合并后按更新时间排序。"""

    MAX_CONCURRENT = 4          # 同时在飞的请求数
    MAX_FAVORITE_PAGES = 200    # 云端收藏最多读多少页（防止异常数据导致死循环）
    AUTO_REFRESH_SECOND = 30 * 60   # 切回本页时，距上次刷新超过这个时间才自动重新检查
    RANGE_DAYS = [7, 30, 90, 0]     # 0 = 全部

    def __init__(self):
        QWidget.__init__(self)
        QtTaskBase.__init__(self)
        self.setObjectName("authorUpdateView")

        layout = QVBoxLayout(self)
        bar = QHBoxLayout()
        self.rangeBox = QComboBox(self)
        for _ in self.RANGE_DAYS:
            self.rangeBox.addItem("")
        self.rangeBox.setCurrentIndex(1)
        self.hideFavoriteBox = QCheckBox(self)
        self.refreshButton = QPushButton(self)
        self.msgLabel = QLabel(self)
        bar.addWidget(self.rangeBox)
        bar.addWidget(self.hideFavoriteBox)
        bar.addWidget(self.refreshButton)
        bar.addStretch(1)
        bar.addWidget(self.msgLabel)
        layout.addLayout(bar)
        self.bookList = ComicListWidget(self)
        layout.addWidget(self.bookList)

        self.rangeBox.currentIndexChanged.connect(self.Render)
        self.hideFavoriteBox.stateChanged.connect(self.Render)
        self.refreshButton.clicked.connect(self.Refresh)

        self._gen = 0               # 每次刷新 +1，丢弃旧一轮的回调
        self._running = False
        self._lastRefresh = 0
        self._queue = []            # 待发请求 [(kind, arg)]
        self._inflight = 0
        self._favPages = 1          # 云端收藏总页数
        self._authors = {}          # 归一化作者名 -> 原始作者名
        self._authorTotal = 0
        self._authorDone = 0
        self._favoriteIds = set()
        self._books = {}            # bookId -> BookInfo
        self._bookAuthor = {}       # bookId -> 命中的作者原名
        self._newSince = 0          # 比这个时间更新的标记为"新"
        self.retranslateUi(self)

    def retranslateUi(self, w):
        self.setWindowTitle(_Tr("作者更新"))
        names = [_Tr("最近7天"), _Tr("最近30天"), _Tr("最近90天"), _Tr("全部")]
        for i, name in enumerate(names):
            self.rangeBox.setItemText(i, name)
        self.hideFavoriteBox.setText(_Tr("隐藏已收藏"))
        self.refreshButton.setText(_Tr("刷新"))

    def SwitchCurrent(self, **kwargs):
        if not config.LoginUserName:
            QtOwner().ShowError(Str.GetStr(Str.NotLogin))
            return
        if self._running:
            return
        if not self._lastRefresh or time.time() - self._lastRefresh > self.AUTO_REFRESH_SECOND:
            self.Refresh()

    # ---------------- 刷新流程 ----------------

    def Refresh(self):
        if not config.LoginUserName:
            QtOwner().ShowError(Str.GetStr(Str.NotLogin))
            return
        self._gen += 1
        self._running = True
        self._queue = []
        self._inflight = 0
        self._favPages = 1
        self._authors = {}
        self._authorTotal = 0
        self._authorDone = 0
        self._favoriteIds = set()
        self._books = {}
        self._bookAuthor = {}
        self.refreshButton.setEnabled(False)
        self.bookList.clear()
        self._LoadLocalFavorites()
        self.msgLabel.setText(_Tr("正在读取收藏…"))
        self._queue.append(("fav", 1))
        self._Pump()

    def _LoadLocalFavorites(self):
        try:
            view = QtOwner().localFavoriteView
            books = view.db.SearchFavorite(-1, 0, 0, 0, "")
        except Exception as es:
            Log.Error(es)
            return
        for bookId, info in books.items():
            self._AddFavoriteBook(info)

    def _AddFavoriteBook(self, book):
        self._favoriteIds.add(str(book.baseInfo.id))
        author = book.baseInfo.author
        if isinstance(author, list):
            authors = author
        else:
            authors = [author]
        for a in authors:
            key = _NormAuthor(a)
            if key and key not in self._authors:
                self._authors[key] = a.strip()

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
                f = raw["favorite"]
                assert isinstance(f, FavoriteInfo)
                for book in f.bookList:
                    self._AddFavoriteBook(book)
                if page == 1:
                    self._favPages = min(self.MAX_FAVORITE_PAGES, (f.total - 1) // max(1, f.count) + 1)
                    for p in range(2, self._favPages + 1):
                        self._queue.append(("fav", p))
            else:
                Log.Warn("author update, load favorite fail, page:{}, st:{}".format(page, raw.get("st")))
                if page == 1:
                    QtOwner().CheckShowMsg(raw)
        except Exception as es:
            Log.Error(es)
        # 收藏页全部返回后（队列里没有收藏页、也没有在飞的请求）进入作者阶段
        if self._inflight == 0 and not any(k == "fav" for k, _ in self._queue):
            self._StartAuthors()
        self._Pump()

    def _StartAuthors(self):
        if self._authorTotal:
            return
        self._authorTotal = len(self._authors)
        for name in self._authors.values():
            self._queue.append(("author", name))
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
                key = _NormAuthor(author)
                for book in raw.get("bookList", []):
                    assert isinstance(book, BookInfo)
                    bAuthor = _NormAuthor(book.baseInfo.author)
                    # author 搜索可能是模糊匹配，只保留作者名对得上的
                    if bAuthor and key not in bAuthor and bAuthor not in key:
                        continue
                    bookId = str(book.baseInfo.id)
                    if bookId not in self._books:
                        self._books[bookId] = book
                        self._bookAuthor[bookId] = author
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
        now = int(time.time())
        # "新"标记：比上一次刷新完成时间更新的作品
        self._newSince = Setting.AuthorUpdateLastTick.value
        Setting.AuthorUpdateLastTick.SetValue(now)
        self._lastRefresh = now
        self.Render()

    # ---------------- 显示 ----------------

    def Render(self):
        if self._running:
            return
        if not self._authorTotal:
            self.bookList.clear()
            self.msgLabel.setText(_Tr("收藏里没有找到作者信息"))
            return
        days = self.RANGE_DAYS[max(0, self.rangeBox.currentIndex())]
        minTick = int(time.time()) - days * 24 * 3600 if days else 0
        hideFavorite = self.hideFavoriteBox.isChecked()
        books = []
        for bookId, book in self._books.items():
            tick = book.baseInfo.addTime or 0
            if minTick and tick < minTick:
                continue
            if hideFavorite and bookId in self._favoriteIds:
                continue
            books.append(book)
        books.sort(key=lambda b: b.baseInfo.addTime or 0, reverse=True)

        self.bookList.clear()
        newCount = 0
        color = QtOwner().GetThemeColor()
        for book in books:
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
                newCount += 1
                widget.SetTitle(book.baseInfo.title, "<font color={}> ({})</font>".format(color, _Tr("新")))
        self.bookList.UpdatePage(1, 1)
        self.bookList.UpdateState()
        msg = _Tr("{} 位作者，{} 部作品").format(self._authorTotal, len(books))
        if newCount:
            msg += _Tr("，{} 部新更新").format(newCount)
        self.msgLabel.setText(msg)
