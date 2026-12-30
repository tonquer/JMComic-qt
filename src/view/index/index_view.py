import datetime
import json

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QWidget, QVBoxLayout, QPushButton

from component.list.comic_list_widget import ComicListWidget
from interface.ui_index import Ui_Index
from qt_owner import QtOwner
from server import req, Log, Status
from task.qt_task import QtTaskBase
from tools.book import IndexInfo
from tools.str import Str


class IndexView(QWidget, Ui_Index, QtTaskBase):
    def __init__(self, parent=None):
        QWidget.__init__(self, parent)
        Ui_Index.__init__(self)
        QtTaskBase.__init__(self)
        self.setupUi(self)
        self.isInit = False
        self.isInitNew = False
        self.bookWidgetList = []
        self.bookWidgetList.append(self.newListWidget)
        self.newIndex = 0
        self.randomListWidget = self.AddTab(Str.GetStr(Str.RandomRecommend))
        self.randomIndex = 1
        self.randomRefreshButton = QPushButton(f"{Str.GetStr(Str.ChangeBatch)} (F5)", self.widget)
        self.randomRefreshButton.setObjectName("randomRefreshButton")
        self.randomRefreshButton.setMinimumSize(96, 0)
        self.randomRefreshButton.setToolTip(f"{Str.GetStr(Str.ChangeBatch)} (F5)")
        self.randomRefreshButton.clicked.connect(self.RefreshRandomRecommend)
        self.horizontalLayout.addWidget(self.randomRefreshButton)
        self.randomRefreshShortcut = QShortcut(QKeySequence(Qt.Key.Key_F5), self)
        self.randomRefreshShortcut.setContext(Qt.ShortcutContext.WindowShortcut)
        self.randomRefreshShortcut.setEnabled(False)
        self.randomRefreshShortcut.activated.connect(self._OnRandomRefreshShortcut)
        self.tabWidget.currentChanged.connect(self.SwitchCheck)
        self.newListWidget.LoadCallBack = self.LoadNextPage
        self.jumpButton.clicked.connect(self.JumpPage)
        self.filterTypes = ['novels', 'library']
        self.allIndex = {}
        self._promoteLoadedTabs = set()
        self._promotePageSize = {}
        self.weekIndex = -1
        now = datetime.datetime.now()
        self.weekBox.setCurrentIndex(now.weekday())
        self.categoryBox.currentIndexChanged.connect(self.LoadSerializationInfo)
        self.weekBox.currentIndexChanged.connect(self.LoadSerializationInfo)
        self._SetBottomBarMode(showWidget=True, showWeek=False, showPaging=True, showRandom=False)

    def _SetBottomBarMode(self, showWidget: bool, showWeek: bool, showPaging: bool, showRandom: bool):
        self.widget.setVisible(showWidget)
        self.weekBox.setVisible(showWeek)
        self.categoryBox.setVisible(showWeek)
        self.pages.setVisible(showPaging)
        self.spinBox.setVisible(showPaging)
        self.jumpButton.setVisible(showPaging)
        self.randomRefreshButton.setVisible(showRandom)
        self._SyncRandomShortcut()

    def _SyncRandomShortcut(self):
        if hasattr(self, "randomRefreshShortcut"):
            isRandomActive = self.isVisible() and self.tabWidget.currentIndex() == self.randomIndex
            self.randomRefreshShortcut.setEnabled(bool(isRandomActive))

    def showEvent(self, event):
        super().showEvent(event)
        self._SyncRandomShortcut()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._SyncRandomShortcut()

    def retranslateUi(self, Index):
        Ui_Index.retranslateUi(self, Index)
        if hasattr(self, "randomIndex") and self.randomIndex < self.tabWidget.count():
            self.tabWidget.setTabText(self.randomIndex, Str.GetStr(Str.RandomRecommend))
        if hasattr(self, "randomRefreshButton"):
            self.randomRefreshButton.setText(f"{Str.GetStr(Str.ChangeBatch)} (F5)")
            self.randomRefreshButton.setToolTip(f"{Str.GetStr(Str.ChangeBatch)} (F5)")

    def SwitchCurrent(self, **kwargs):
        self.update()
        refresh = kwargs.get("refresh")
        if refresh and not self.isInit:
            self.Init()
        pass

    def Init(self):
        QtOwner().ShowLoading()
        self.AddHttpTask(req.GetIndexInfoReq2(), self.InitBack)

    def InitBack(self, raw):
        try:
            QtOwner().CloseLoading()
            st = raw["st"]
            if st == Status.Ok:
                self.isInit = True
                infos = raw["infos"]
                index = self.tabWidget.count()
                for info in infos:
                    assert isinstance(info, IndexInfo)
                    if info.type in self.filterTypes:
                        continue
                    self.allIndex[index] = info
                    w = self.AddTab(info.title)
                    if self.weekIndex < 0:
                        self.weekIndex = index
                        self.bookWidgetList[self.weekIndex].LoadCallBack = self.LoadNextPage
                    elif str(getattr(info, "id", "") or "").strip():
                        w.LoadCallBack = self.LoadNextPage
                    for v in info.bookList:
                        w.AddBookItemByBook(v)
                    index += 1
                self.tabWidget.setCurrentIndex(0)
            else:
                QtOwner().CheckShowMsg( raw)
            self.GetLatestInfo()
        except Exception as es:
            Log.Error(es)
            self.isInit = False

    def AddTab(self, name):
        tab = QWidget()
        verticalLayout = QVBoxLayout(tab)
        newListWidget = ComicListWidget(tab)
        verticalLayout.addWidget(newListWidget)
        self.bookWidgetList.append(newListWidget)
        self.tabWidget.addTab(tab, name)
        return newListWidget

    def SwitchCheck(self, index):
        if index == self.newIndex:
            QtOwner().ShowLoading()
            self._SetBottomBarMode(showWidget=True, showWeek=False, showPaging=True, showRandom=False)
            self.spinBox.setValue(1)
            self.newListWidget.clear()
            self.GetLatestInfo()
        elif index == self.randomIndex:
            self._SetBottomBarMode(showWidget=True, showWeek=False, showPaging=False, showRandom=True)
            if self.randomListWidget.count() <= 0:
                self.GetRandomRecommend()
        elif index == self.weekIndex:
            self._SetBottomBarMode(showWidget=True, showWeek=True, showPaging=True, showRandom=False)
            self.bookWidgetList[self.weekIndex].clear()
            self.spinBox.setValue(1)
            self.GetSerializationInfo()
        elif index in self.allIndex:
            info = self.allIndex[index]
            promoteId = str(getattr(info, "id", "") or "").strip()
            if promoteId:
                self._SetBottomBarMode(showWidget=True, showWeek=False, showPaging=True, showRandom=False)
                bookWidget = self.bookWidgetList[index]
                if index not in self._promoteLoadedTabs:
                    self.spinBox.setMaximum(999)
                    self.spinBox.setValue(1)
                    self.GetPromoteListInfo(index, page=1, replace=True)
                else:
                    maxPage = max(1, int(getattr(bookWidget, "pages", 1) or 1))
                    curPage = max(1, min(maxPage, int(getattr(bookWidget, "page", 1) or 1)))
                    self.spinBox.setMaximum(maxPage)
                    self.spinBox.setValue(curPage)
            else:
                self._SetBottomBarMode(showWidget=False, showWeek=False, showPaging=False, showRandom=False)
        else:
            self._SetBottomBarMode(showWidget=False, showWeek=False, showPaging=False, showRandom=False)
        return

    def JumpPage(self):
        curIndex = self.tabWidget.currentIndex()
        if curIndex == self.newIndex:
            self.newListWidget.clear()
            self.GetLatestInfo(self.spinBox.value())
        elif curIndex == self.weekIndex:
            self.bookWidgetList[self.weekIndex].clear()
            self.GetSerializationInfo(self.spinBox.value())
        elif curIndex in self.allIndex:
            self.GetPromoteListInfo(curIndex, page=self.spinBox.value(), replace=True)

    def RefreshRandomRecommend(self):
        self.GetRandomRecommend()

    def _OnRandomRefreshShortcut(self):
        if self.isVisible() and self.tabWidget.currentIndex() == self.randomIndex:
            self.RefreshRandomRecommend()

    def keyPressEvent(self, event):
        if (
            event.key() == Qt.Key.Key_F5
            and self.isVisible()
            and self.tabWidget.currentIndex() == self.randomIndex
        ):
            event.accept()
            self.RefreshRandomRecommend()
            return
        super().keyPressEvent(event)

    def GetRandomRecommend(self):
        QtOwner().ShowLoading()
        self.AddHttpTask(req.RandomRecommendReq2(), self.GetRandomRecommendBack)

    def GetRandomRecommendBack(self, raw):
        QtOwner().CloseLoading()
        st = raw["st"]
        self.randomListWidget.UpdateState()
        if st == Status.Ok:
            bookList = raw.get("bookList") or []
            self.randomListWidget.clear()
            for v in bookList:
                self.randomListWidget.AddBookItemByBook(v)
            self.randomListWidget.UpdatePage(1, 1)
        else:
            QtOwner().CheckShowMsg(raw)

    def GetPromoteListInfo(self, tabIndex, page=1, replace=False):
        info = self.allIndex.get(tabIndex)
        if not info:
            return
        promoteId = str(getattr(info, "id", "") or "").strip()
        if not promoteId:
            return
        page = max(1, int(page))
        QtOwner().ShowLoading()
        self.AddHttpTask(
            req.GetPromoteListReq2(promoteId, page - 1),
            self.GetPromoteListBack,
            (tabIndex, page, bool(replace)),
        )

    def GetPromoteListBack(self, raw, backParam):
        tabIndex, page, replace = backParam
        QtOwner().CloseLoading()
        if tabIndex < 0 or tabIndex >= len(self.bookWidgetList):
            return
        bookWidget = self.bookWidgetList[tabIndex]
        bookWidget.UpdateState()
        st = raw["st"]
        if st == Status.Ok:
            bookList = raw.get("bookList") or []
            total = int(raw.get("total") or 0)
            self._promoteLoadedTabs.add(tabIndex)
            if replace:
                bookWidget.clear()
            if not bookList:
                maxPage = max(1, page - 1) if page > 1 else 1
                bookWidget.UpdatePage(maxPage, maxPage)
                if self.tabWidget.currentIndex() == tabIndex:
                    self.spinBox.setMaximum(maxPage)
                    self.spinBox.setValue(maxPage)
                return
            for v in bookList:
                bookWidget.AddBookItemByBook(v)
            if page == 1 or tabIndex not in self._promotePageSize:
                self._promotePageSize[tabIndex] = max(1, len(bookList))
            pageSize = self._promotePageSize.get(tabIndex, max(1, len(bookList)))
            if total > 0:
                maxPage = max(page, (total - 1) // pageSize + 1)
            else:
                maxPage = 999
            bookWidget.UpdatePage(page, maxPage)
            if self.tabWidget.currentIndex() == tabIndex:
                self.spinBox.setMaximum(maxPage)
                self.spinBox.setValue(page)
        else:
            QtOwner().CheckShowMsg(raw)

    def GetLatestInfo(self, page=1):
        QtOwner().ShowLoading()
        self.AddHttpTask(req.GetLatestInfoReq2(page-1), self.GetLatestInfoBack, page)

    def GetLatestInfoBack(self, raw, page):
        QtOwner().CloseLoading()
        st = raw["st"]
        self.newListWidget.UpdateState()
        if st == Status.Ok:
            self.isInitNew = True
            bookList = raw["bookList"]
            for v in bookList:
                self.newListWidget.AddBookItemByBook(v)
            self.spinBox.setValue(page)
            self.spinBox.setMaximum(999)
            self.newListWidget.UpdatePage(page, 999)
        else:
            QtOwner().CheckShowMsg(raw)

    def LoadSerializationInfo(self):
        if self.weekIndex < 0 or self.weekIndex >= len(self.bookWidgetList):
            return
        self.bookWidgetList[self.weekIndex].clear()
        self.GetSerializationInfo()

    def GetSerializationInfo(self, page=1):
        QtOwner().ShowLoading()
        day = self.weekBox.currentIndex() + 1
        if day > 7:
            day = 0
        typeIndex = ["all", "manga", "hanman"]
        type = typeIndex[self.categoryBox.currentIndex()]
        self.AddHttpTask(req.GetSerializationReq2(day, type, page), self.GetSerializationBack, page)

    def GetSerializationBack(self, raw, page):
        QtOwner().CloseLoading()
        st = raw["st"]
        bookWidget = self.bookWidgetList[self.weekIndex]
        bookWidget.UpdateState()
        if st == Status.Ok:
            bookList = raw["bookList"]
            if not bookList:
                maxPage = max(1, page - 1)
                self.spinBox.setMaximum(maxPage)
                self.spinBox.setValue(maxPage)
                bookWidget.UpdatePage(maxPage, maxPage)
                return
            for v in bookList:
                bookWidget.AddBookItemByBook(v)
            self.spinBox.setMaximum(999)
            self.spinBox.setValue(page)
            bookWidget.UpdatePage(page, 999)
        else:
            QtOwner().CheckShowMsg(raw)

    def LoadNextPage(self):
        curIndex = self.tabWidget.currentIndex()
        if curIndex == self.newIndex:
            self.GetLatestInfo(self.newListWidget.page + 1)
        elif curIndex == self.weekIndex:
            self.GetSerializationInfo(self.bookWidgetList[self.weekIndex].page + 1)
        elif curIndex in self.allIndex:
            bookWidget = self.bookWidgetList[curIndex]
            if bookWidget.page < bookWidget.pages:
                self.GetPromoteListInfo(curIndex, page=bookWidget.page + 1, replace=False)