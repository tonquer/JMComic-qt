import time

from PySide6 import QtWidgets
from PySide6.QtCore import QCoreApplication, QTimer

from interface.ui_local_history import Ui_LocalHistory
from tools.langconv import ToZhHans
from tools.str import Str
from view.history.history_db import HistoryDb, QtHistoryData


class HistoryView(QtWidgets.QWidget, Ui_LocalHistory):
    def __init__(self):
        super(self.__class__, self).__init__()
        Ui_LocalHistory.__init__(self)
        self.setupUi(self)

        self.pageNums = 20
        self.bookList.isHistory = True
        self.bookList.LoadCallBack = self.LoadNextPage
        self.bookList.BatchDelCallBack = self.BatchDelCallBack
        self.history = {}
        self._deletedIds = set()
        self.db = HistoryDb()
        self.db.LoadHistoryAsync(self._OnHistoryLoaded)
        self.bookList.isDelMenu = True
        self.bookList.DelCallBack = self.DelCallBack
        self.searchText = ""
        self._searchTimer = QTimer(self)
        self._searchTimer.setSingleShot(True)
        self._searchTimer.setInterval(150)
        self._searchTimer.timeout.connect(self._FlushSearchText)
        self.lineEdit.textChanged.connect(self._OnSearchTextEdited)

    def _OnHistoryLoaded(self, loaded):
        if loaded:
            for bookId, info in loaded.items():
                if bookId in self._deletedIds:
                    continue
                existing = self.history.get(bookId)
                if existing is None or info.tick > existing.tick:
                    self.history[bookId] = info
        if self.isVisible():
            self.RefreshList()

    def _OnSearchTextEdited(self, _text):
        self._searchTimer.start()

    def _FlushSearchText(self):
        self.SearchTextChange(self.lineEdit.text())

    def SearchTextChange(self, text):
        self.searchText = text.strip()
        self.RefreshList()

    def GetFilteredHistory(self):
        sortedList = list(self.history.values())
        if self.searchText:
            rawTokens = [t for t in self.searchText.lower().split() if t]
            hansTokens = [ToZhHans(t) for t in rawTokens]
            filtered = []
            for info in sortedList:
                bookId = str(info.bookId or "").lower()
                name = str(info.name or "").lower()
                nameHans = ToZhHans(name)
                matched = True
                for rawTok, hansTok in zip(rawTokens, hansTokens):
                    if (rawTok not in bookId
                            and rawTok not in name
                            and hansTok not in nameHans):
                        matched = False
                        break
                if matched:
                    filtered.append(info)
            sortedList = filtered
        sortedList.sort(key=lambda a: a.tick, reverse=True)
        return sortedList

    def RefreshList(self):
        filteredList = self.GetFilteredHistory()
        self.bookList.clear()
        self.bookList.page = 1
        self.bookList.pages = max(1, (len(filteredList) - 1) // self.pageNums + 1) if filteredList else 1
        self.spinBox.setValue(1)
        self.spinBox.setMaximum(self.bookList.pages)
        self.bookList.UpdateState()
        self.UpdatePageLabel(len(filteredList))
        self.RefreshData(self.bookList.page, filteredList)

    def SwitchCurrent(self, **kwargs):
        refresh = kwargs.get("refresh")
        if not refresh:
            return
        self.update()
        self.RefreshList()

    def GetHistory(self, bookId):
        return self.history.get(bookId)

    def DelHistory(self, bookId):
        self._deletedIds.add(str(bookId))
        self.db.DelHistoryAsync(bookId)

    def AddHistory(self, bookId, name, epsId, index, url, path):
        tick = int(time.time())
        self._deletedIds.discard(str(bookId))
        info = self.history.get(bookId)
        if not info:
            info = QtHistoryData()
            self.history[bookId] = info
        info.bookId = bookId
        info.name = name
        info.epsId = epsId
        info.picIndex = index
        info.url = url
        info.path = path
        info.tick = tick
        self.db.UpsertHistoryAsync(bookId, name, epsId, index, url, path, tick)

    def LoadHistory(self):
        self.history = self.db.LoadHistory()

    def JumpPage(self):
        page = int(self.spinBox.text())
        if page > self.bookList.pages:
            return
        self.bookList.page = page
        self.bookList.clear()
        self.RefreshData(page)
        self.UpdatePageLabel()

    def LoadNextPage(self):
        self.bookList.page += 1
        self.RefreshData(self.bookList.page)
        self.UpdatePageLabel()

    def RefreshData(self, page, sortedList=None):
        if sortedList is None:
            sortedList = self.GetFilteredHistory()
        self.bookList.UpdateState()
        start = (page - 1) * self.pageNums
        end = start + self.pageNums
        for info in sortedList[start:end]:
            self.bookList.AddBookItemByHistory(info)

    def UpdatePageLabel(self, total=None):
        if total is None:
            total = len(self.GetFilteredHistory())
        self.nums.setText(QCoreApplication.translate("LocalHistory", u"\u8bb0\u5f55\u6570\uff1a", None) + str(total))
        self.pages.setText(Str.GetStr(Str.Page) + "：{}/{}".format(str(self.bookList.page), str(self.bookList.pages)))

    def BatchDelCallBack(self, bookIds):
        ids = []
        for bookId in bookIds:
            self.history.pop(bookId, None)
            self._deletedIds.add(str(bookId))
            ids.append(bookId)
            self.bookList.DelBookID(bookId)
        if ids:
            self.db.DelHistoryBatchAsync(ids)
        total = len(self.GetFilteredHistory())
        self.bookList.pages = max(1, (total - 1) // self.pageNums + 1) if total else 1
        self.spinBox.setMaximum(self.bookList.pages)
        self.UpdatePageLabel(total)

    def DelCallBack(self, bookId):
        if bookId not in self.history:
            return
        self.history.pop(bookId)
        self.DelHistory(bookId)
        self.bookList.DelBookID(bookId)
        total = len(self.GetFilteredHistory())
        self.bookList.pages = max(1, (total - 1) // self.pageNums + 1) if total else 1
        self.spinBox.setMaximum(self.bookList.pages)
        self.UpdatePageLabel(total)
