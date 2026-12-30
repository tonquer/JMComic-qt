import json

from PySide6 import QtWidgets

from config import config
from interface.ui_favorite import Ui_Favorite
from qt_owner import QtOwner
from server import req, Log
from task.qt_task import QtTaskBase
from tools.book import FavoriteInfo
from tools.status import Status
from tools.str import Str
from view.user.tag_favorite_widget import TagFavoriteWidget
from view.user.tracked_comics_widget import TrackedComicsWidget


class FavoriteView(QtWidgets.QWidget, Ui_Favorite, QtTaskBase):
    def __init__(self):
        super(self.__class__, self).__init__()
        Ui_Favorite.__init__(self)
        QtTaskBase.__init__(self)
        self.setupUi(self)

        # 将漫画收藏迁入 Tab 0，并新增 Tab 1（云端标签收藏），保持原有控件属性与逻辑不变
        self.tabWidget = QtWidgets.QTabWidget(self)
        self.tabWidget.setObjectName("favoriteTabWidget")
        self.comicTab = QtWidgets.QWidget(self.tabWidget)
        comicLayout = QtWidgets.QVBoxLayout(self.comicTab)
        comicLayout.setContentsMargins(0, 6, 0, 0)
        comicLayout.setSpacing(6)
        self.gridLayout_2.removeItem(self.gridLayout_3)
        self.gridLayout_2.removeItem(self.gridLayout_4)
        comicLayout.addLayout(self.gridLayout_3, 1)
        comicLayout.addLayout(self.gridLayout_4)

        self.tagFavoriteWidget = TagFavoriteWidget(self.tabWidget)
        self.tagFavoriteWidget.tagsUpdated.connect(self._OnFavoriteTagsUpdated)
        self.trackedComicsWidget = TrackedComicsWidget(self.tabWidget)
        self.tabWidget.addTab(self.comicTab, Str.GetStr(Str.ComicFavoriteTab) or "漫画收藏")
        self.tabWidget.addTab(self.tagFavoriteWidget, Str.GetStr(Str.TagFavoriteTab) or "标签收藏")
        self.tabWidget.addTab(self.trackedComicsWidget, Str.GetStr(Str.SerTrackTab) or "连载追更")
        self.gridLayout_2.addWidget(self.tabWidget, 0, 0, 1, 1)
        self.tabWidget.currentChanged.connect(self._OnTabChanged)

        self.dealCount = 0
        self.dirty = False

        # self.bookList.InitBook(self.LoadNextPage)

        self.sortList = ["mr", "mp"]
        # self.bookList.InstallDel()

        self.sortId = 1
        # self.reupdateBookIds = set()
        # self.allFavoriteIds = dict()
        # self.maxSortId = 0
        self.bookList.isFavorite = True
        self.bookList.isDelMenu = True
        self.bookList.LoadCallBack = self.LoadNextPage
        self.bookList.MoveCallBack = self.MoveCallBack
        self.bookList.DelCallBack = self.DelCallBack
        self.bookList.BatchDelCallBack = self.BatchDelCallBack
        self.resetCnt = 5
        self.folderBox.addItem(Str.GetStr(Str.All))
        self.sortCombox.currentIndexChanged.connect(self.RefreshDataFocus)
        self.folderBox.currentIndexChanged.connect(self.RefreshDataFocus)
        self.folderDict = {}

    def retranslateUi(self, Favorite):
        Ui_Favorite.retranslateUi(self, Favorite)
        if hasattr(self, "tabWidget"):
            self.tabWidget.setTabText(0, Str.GetStr(Str.ComicFavoriteTab) or "漫画收藏")
            self.tabWidget.setTabText(1, Str.GetStr(Str.TagFavoriteTab) or "标签收藏")
            self.tabWidget.setTabText(2, Str.GetStr(Str.SerTrackTab) or "连载追更")
        if hasattr(self, "tagFavoriteWidget"):
            self.tagFavoriteWidget.Retranslate()
        if hasattr(self, "trackedComicsWidget"):
            self.trackedComicsWidget.Retranslate()

    def RefreshTheme(self):
        if hasattr(self, "tagFavoriteWidget"):
            self.tagFavoriteWidget.RefreshTheme()
        if hasattr(self, "trackedComicsWidget"):
            self.trackedComicsWidget.RefreshTheme()

    def _OnFavoriteTagsUpdated(self):
        owner = QtOwner().owner
        categoryView = getattr(owner, "categoryView", None) if owner is not None else None
        if categoryView is not None and hasattr(categoryView, "SyncFavoriteTagsFromCache"):
            categoryView.SyncFavoriteTagsFromCache()

    def _OnTabChanged(self, index):
        if not (QtOwner().user.isLogin or config.LoginUserName):
            return
        if index == 1:
            self.tagFavoriteWidget.EnsureLoaded(force=False)
        elif index == 2:
            self.trackedComicsWidget.EnsureLoaded(force=False)
        elif index == 0 and self.bookList.count() <= 0:
            self.RefreshDataFocus()

    def SwitchCurrent(self, **kwargs):
        refresh = kwargs.get("refresh")
        tab = kwargs.get("tab")
        if not (QtOwner().user.isLogin or config.LoginUserName):
            QtOwner().ShowError(Str.GetStr(Str.NotLogin))
            return
        if tab in (0, 1, 2) and self.tabWidget.currentIndex() != tab:
            old = self.tabWidget.blockSignals(True)
            self.tabWidget.setCurrentIndex(tab)
            self.tabWidget.blockSignals(old)
        if self.tabWidget.currentIndex() == 1:
            self.tagFavoriteWidget.EnsureLoaded(force=bool(refresh))
        elif self.tabWidget.currentIndex() == 2:
            self.trackedComicsWidget.EnsureLoaded(force=bool(refresh))
        elif refresh or self.bookList.count() <= 0:
            self.RefreshDataFocus()

    # def UpdatePageNum(self):
    #     maxFovorite = len(self.allFavoriteIds)
    #     self.bookList.pages = max(0, (maxFovorite-1)) // 20 + 1
    #     self.pages.setText("{}/{}".format(self.bookList.page, self.bookList.pages) + Str.GetStr(Str.Page))
    #     self.nums.setText(Str.GetStr(Str.FavoriteNum) + ": {}".format(maxFovorite))
    #     self.spinBox.setValue(self.bookList.page)
    #     self.spinBox.setMaximum(self.bookList.pages)
    #     self.bookList.UpdateState()

    def RefreshDataFocus(self):
        self.bookList.UpdatePage(1, 1)
        self.bookList.UpdateState()
        self.bookList.clear()
        self.RefreshData()

    def DelCallBack(self, bookId):
        QtOwner().ShowLoading()
        self.AddHttpTask(req.AddAndDelFavoritesReq2(bookId), self.DelAndFavoritesBack, bookId)
        pass

    def BatchDelCallBack(self, bookIds):
        QtOwner().ShowLoading()
        for bookId in bookIds:
            self.AddHttpTask(req.AddAndDelFavoritesReq2(bookId), self.DelAndFavoritesBack, bookId)

    def MoveCallBack(self, bookId):
        name = self.folderBox.currentText()
        fid = self.folderDict.get(name, "")
        QtOwner().OpenFavoriteFold(bookId, fid, self.MoveOkBack, self.FoldChangeBack)
        return

    def MoveOkBack(self):
        self.RefreshDataFocus()
        return

    def FoldChangeBack(self):
        self.RefreshDataFocus()
        return

    def DelAndFavoritesBack(self, raw, bookId):
        QtOwner().CloseLoading()
        st = raw["st"]
        if st == Status.Ok:
            self.bookList.DelBookID(bookId)
            # self.RefreshDataFocus()
        QtOwner().CheckShowMsg(raw)

    def LoadNextPage(self):
        self.RefreshData(self.bookList.page + 1)

    def JumpPage(self):
        page = int(self.spinBox.text())
        if page > self.bookList.pages:
            return
        self.bookList.clear()
        self.RefreshData(page)

    def RefreshData(self, page=1):
        QtOwner().ShowLoading()
        sort = self.sortList[self.sortCombox.currentIndex()]
        name = self.folderBox.currentText()
        index = max(0, self.folderBox.currentIndex())
        fid = self.folderDict.get(name, "")
        self.AddHttpTask(req.GetFavoritesReq2(page, sort, fid), self.SearchBack, (page, index))

    def SearchBack(self, raw, v):
        page, index = v
        QtOwner().CloseLoading()
        try:
            st = raw["st"]
            if st == Status.Ok:
                f = raw["favorite"]
                assert isinstance(f, FavoriteInfo)
                total = f.total
                count = f.count
                bookList = f.bookList
                if page == 1:
                    maxPage = (total - 1) // max(1, count) + 1
                    self.bookList.UpdateMaxPage(maxPage)
                    self.spinBox.setMaximum(maxPage)
                    if not self.folderDict:
                        self.folderDict = f.fold.copy()
                        self.InitFolder(index)
                self.bookList.UpdatePage(page, self.bookList.pages)
                self.nums.setText(self.bookList.GetPageStr())
                for book in bookList:
                    self.bookList.AddBookItemByBook(book)
            else:
                QtOwner().CheckShowMsg(raw)
        except Exception as es:
            Log.Error(es)
        finally:
            self.bookList.UpdateState()

    def InitFolder(self, index):
        self.ClearFolder()
        items = list(self.folderDict.keys())
        self.folderBox.addItems(items)
        self.folderBox.setCurrentIndex(index)
        return

    def ClearFolder(self):
        self.folderBox.currentIndexChanged.disconnect()
        self.folderBox.clear()
        self.folderBox.addItem(Str.GetStr(Str.All))
        self.folderBox.setCurrentIndex(0)
        self.folderBox.currentIndexChanged.connect(self.RefreshDataFocus)
        return
