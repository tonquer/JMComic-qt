import json
import time

from PySide6 import QtWidgets
from PySide6.QtWidgets import QMessageBox

from config.setting import Setting
from interface.ui_local_favorite import Ui_LocalFavorite
from qt_owner import QtOwner
from server import req, Log, config
from task.qt_task import QtTaskBase
from tools.book import BookMgr
from tools.status import Status
from tools.str import Str
from view.user.local_favorite_db import LocalFavoriteDb


class LocalFavoriteView(QtWidgets.QWidget, Ui_LocalFavorite, QtTaskBase):
    def __init__(self):
        super(self.__class__, self).__init__()
        Ui_LocalFavorite.__init__(self)
        QtTaskBase.__init__(self)
        self.setupUi(self)

        self.dealCount = 0
        self.dirty = False

        # self.bookList.InitBook(self.LoadNextPage)

        self.sortList = ["dd", "da"]
        # self.bookList.InstallDel()

        self.sortId = 1
        self.reupdateBookIds = set()
        self.maxSortId = 0
        self.bookList.isDelMenu = True
        self.bookList.isMoveMenu = True
        self.bookList.isCanBatch = True
        self.bookList.isLocalFavorite = True
        self.bookList.LoadCallBack = self.LoadNextPage
        self.bookList.DelCallBack = self.DelCallBack
        self.bookList.MoveCallBack = self.MoveCallBack

        self.bookList.BatchDelCallBack = self.BatchDelCallBack
        self.bookList.BatchMoveCallBack = self.BatchMoveCallBack

        self.resetCnt = 5
        self.sortIdCombox.currentIndexChanged.connect(self.RefreshDataFocus)
        self.sortKeyCombox.currentIndexChanged.connect(self.RefreshDataFocus)

        # TODO 判断是否使用本地
        # self.widget.hide()
        self.lineEdit.textChanged.connect(self.SearchTextChange)
        self.searchText = ""
        self.db = LocalFavoriteDb()
        self.allBookIds = set()
        # self.allDownButton.clicked.connect(self.OpenSomeBook)
        self.importButton.clicked.connect(self.ImportFavorite)
        self.startEpsUpdate.clicked.connect(self.StartUpdateEps)
        self.loadPage = 1
        self.maxPage = 1
        self.loadFidNum = 0
        self.loadFid = []
        self.folderDict = {}
        self.fidBookList = {}
        self._querySeq = 0
        self._metaLoaded = False
        self._pendingAddIds = set()
        self._pendingDelIds = set()
        self._totalFiltered = 0
        self.db.LoadMetaAsync(self._OnMetaLoaded)
        self.folderBox.currentIndexChanged.connect(self.RefreshDataFocus)
        self.updateEpsIds = []
        self.updateMax = 0
        self.updateRetryMap = {}
        # self.updateFailIds = []
        self.updateTick = 0

    def _OnMetaLoaded(self, data):
        bookIds, folders, fidBooks = data
        self._metaLoaded = True
        merged = (set(bookIds) | self._pendingAddIds) - self._pendingDelIds
        self.allBookIds = merged
        if not self.folderDict:
            self.folderDict = dict(folders)
        if not self.fidBookList:
            self.fidBookList = {k: set(v) for k, v in fidBooks.items()}
        if self.isVisible():
            self.InitFolder()
            self.RefreshDataFocus()

    def GetFidByName(self, name):
        for k, v in self.folderDict.items():
            if v == name:
                return k
        return 0

    def OpenSomeBook(self):
        name = self.folderBox.currentText()
        fid = self.GetFidByName(name)
        if fid > 0:
            books = list(self.fidBookList.get(fid, []))
        else:
            books = list(self.allBookIds)
        QtOwner().OpenSomeDownload(books)
        return

    def SwitchCurrent(self, **kwargs):
        refresh = kwargs.get("refresh")
        if refresh or self.bookList.count() <= 0:
            self.InitFolder()
            self.RefreshDataFocus()

    def ImportFavorite(self):
        if not config.LoginUserName:
            QtOwner().ShowError(Str.GetStr(Str.NotLogin))
            return

        from component.dialog.bika_message_dialog import BikaMessageDialog
        if not BikaMessageDialog.Confirm(self, Str.GetStr(Str.ImportFavorite), Str.GetStr(Str.ImportFavoriteNotice)):
            return
        self.SetEnable(False)
        QtOwner().ShowLoading()
        sort = "mr"
        fid = ""
        self.loadPage = 1
        self.maxPage = 1
        self.loadFidNum = 0
        self.loadFid = []
        self.AddHttpTask(req.GetFavoritesReq2(self.loadPage, sort, fid), self.ImportFavoriteBack, (self.loadPage, ""))
        return

    def ImportFavoriteBack(self, raw, v):
        (page, fidName) = v
        try:
            st = raw["st"]
            if st == Status.Ok:
                f = raw["favorite"]
                total = f.total
                count = f.count
                bookList = f.bookList
                if page == 1:
                    self.maxPage = (total - 1) // max(1, count) + 1
                    if not self.loadFid:
                        self.loadFid = [(k, v) for k,v in f.fold.items()]
                        self.loadFid.insert(0, ("", ""))
                        for name, _ in self.loadFid:
                            self.AddFidByName(name)
                self.SetTipText(f"{Str.GetStr(Str.ImportFavorite)}:{fidName}_{page}/{self.maxPage}")
                for book in bookList:
                    self.AddFavoritesAndFidName(book, fidName)
            else:
                QtOwner().CloseLoading()
                QtOwner().CheckShowMsg(raw)
        except Exception as es:
            Log.Error(es)
        finally:
            self.ImportNextFidFavorite()

    def ImportNextFidFavorite(self):
        if self.loadPage >= self.maxPage:
            if self.loadFidNum >= len(self.loadFid)-1:
                QtOwner().CloseLoading()
                QtOwner().ShowMsg(Str.GetStr(Str.Ok))
                self.SetEnable(True)
                self.SetTipText("")
                self.RefreshData()
                return
            else:
                sort = "mr"
                self.loadPage = 1
                self.maxPage = 1
                self.loadFidNum += 1
                name, fid = self.loadFid[self.loadFidNum]
                self.AddHttpTask(req.GetFavoritesReq2(self.loadPage, sort, fid), self.ImportFavoriteBack, (self.loadPage, name))
                return
        else:
            sort = "mr"
            self.loadPage += 1
            name, fid = self.loadFid[self.loadFidNum]
            self.AddHttpTask(req.GetFavoritesReq2(self.loadPage, sort, fid), self.ImportFavoriteBack, (self.loadPage, name))

    def SearchTextChange(self, text):
        self.searchText = text
        self.bookList.clear()
        self.LoadBookList()

    def LoadBookList(self):
        sortId = self.sortIdCombox.currentIndex()
        sortKey = self.sortKeyCombox.currentIndex()
        name = self.folderBox.currentText()
        fid = self.GetFidByName(name)
        self._querySeq += 1
        seq = self._querySeq
        self.db.SearchFavoritePageAsync(
            self.bookList.page, sortKey, sortId, fid, self.searchText,
            callback=lambda res, s=seq: self._OnPageLoaded(res, s),
        )

    def _OnPageLoaded(self, res, seq):
        if seq != self._querySeq:
            return
        total, bookList = res
        self._totalFiltered = total
        self.SearchLocalBack(bookList.values(), total=total)

    def SearchTextChangeBack(self, bookList):
        self.bookList.UpdatePage(1, 1)
        self.bookList.UpdateState()
        self.bookList.clear()
        for info in bookList:
            self.bookList.AddBookItemByBook(info, isShowHistory=True)
        self.UpdatePageNum()
        return

    def UpdatePageNum(self, total=None):
        maxFovorite = len(self.allBookIds) if total is None else total
        self.bookList.pages = max(0, (maxFovorite - 1)) // 20 + 1 if maxFovorite > 0 else 1
        self.pages.setText("{}/{}".format(self.bookList.page, self.bookList.pages) + Str.GetStr(Str.Page))
        self.nums.setText(Str.GetStr(Str.FavoriteNum) + ": {}".format(maxFovorite))
        self.spinBox.setValue(self.bookList.page)
        self.spinBox.setMaximum(self.bookList.pages)
        self.bookList.UpdateState()

    def RefreshDataFocus(self):
        self.bookList.UpdatePage(1, 1)
        self.bookList.UpdateState()
        self.bookList.clear()
        self.RefreshData()

    def DelCallBack(self, bookId):
        self.DelFavorites(bookId)
        self.bookList.DelBookID(bookId)
        # self.RefreshDataFocus()
        pass

    def BatchDelCallBack(self, bookIds):
        ids = [str(bid) for bid in bookIds if bid]
        if ids:
            for bid in ids:
                self.allBookIds.discard(bid)
                self._pendingAddIds.discard(bid)
                self._pendingDelIds.add(bid)
                for s in self.fidBookList.values():
                    s.discard(bid)
            self.db.DelFavoritesBatchAsync(ids)
        self.RefreshData()
        pass

    def IsHave(self, bookId):
        return str(bookId) in self.allBookIds

    def AddFavorites(self, bookInfo):
        bid = str(bookInfo.baseInfo.id)
        self.allBookIds.add(bid)
        self._pendingDelIds.discard(bid)
        self._pendingAddIds.add(bid)
        self.db.AddBookToDBAsync(bookInfo)

    def AddFavoritesAndFidName(self, bookInfo, fidName):
        bid = str(bookInfo.baseInfo.id)
        self.allBookIds.add(bid)
        self._pendingDelIds.discard(bid)
        self._pendingAddIds.add(bid)
        self.db.AddBookToDBAsync(bookInfo)
        fid = self.GetFidByName(fidName)
        if fid:
            self.fidBookList.setdefault(fid, set()).add(bid)
            self.db.UpdateBooksFavoriteFidAsync([bid], [fid])

    def DelFavorites(self, bookId):
        bid = str(bookId)
        self.allBookIds.discard(bid)
        self._pendingAddIds.discard(bid)
        self._pendingDelIds.add(bid)
        for s in self.fidBookList.values():
            s.discard(bid)
        self.db.DelFavoriteDBAsync(bid)

    def AddFidByName(self, name):
        if not name:
            return False
        for v in self.folderDict.values():
            if v == name:
                return False
        newFid = max(self.folderDict.keys(), default=0) + 1
        self.folderDict[newFid] = name
        self.fidBookList.setdefault(newFid, set())
        self.db.AddFavoriteFidAsync(name, fid=newFid)
        self.InitFolder()
        return True

    def DelFidByName(self, name):
        fid = 0
        for k, v in self.folderDict.items():
            if v == name:
                fid = k
                break
        if not fid:
            return False
        self.folderDict.pop(fid, None)
        self.fidBookList.pop(fid, None)
        self.db.DelFavoriteFidAsync(fid)
        self.InitFolder()
        return True

    def UpdateBookFid(self, bookList, fids):
        ids = [str(b) for b in bookList if b]
        validFids = [int(f) for f in fids if int(f) != 0]
        for bid in ids:
            for s in self.fidBookList.values():
                s.discard(bid)
            for fid in validFids:
                self.fidBookList.setdefault(fid, set()).add(bid)
        if ids:
            self.db.UpdateBooksFavoriteFidAsync(ids, validFids)
        return True

    def LoadNextPage(self):
        self.bookList.page += 1
        self.LoadBookList()

    def JumpPage(self):
        page = int(self.spinBox.text())
        if page > self.bookList.pages:
            return
        self.bookList.page = page
        self.bookList.clear()
        self.RefreshData()

    def RefreshData(self):
        QtOwner().ShowLoading()
        self.SearchTextChange(self.searchText)

    def SearchLocalBack(self, bookList, total=None):
        QtOwner().CloseLoading()
        for info in bookList:
            self.bookList.AddBookItemByBook(info, isShowHistory=True)
        self.UpdatePageNum(total=total)
        return

    def InitFolder(self):
        self.ClearFolder()
        items = list(self.folderDict.values())
        self.folderBox.addItems(items)
        return

    def ClearFolder(self):
        self.folderBox.currentIndexChanged.disconnect()
        self.folderBox.clear()
        self.folderBox.addItem(Str.GetStr(Str.All))
        self.folderBox.setCurrentIndex(0)
        self.folderBox.currentIndexChanged.connect(self.RefreshDataFocus)
        return


    def MoveCallBack(self, bookId):
        QtOwner().OpenLocalFavoriteFold(bookId, self.MoveOkBack, self.FoldChangeBack)
        return

    def BatchMoveCallBack(self, bookIds):
        self.lastMoveBookIds = bookIds[:]
        QtOwner().OpenLocalFavoriteFold(bookIds, self.MoveOkBack, self.FoldChangeBack)
        return

    def MoveOkBack(self):
        self.RefreshDataFocus()
        return

    def FoldChangeBack(self):
        self.RefreshDataFocus()
        return

    def SetTipText(self, str):
        self.tipText.setStyleSheet("background-color:transparent;color:{}".format("#d71345"))
        self.tipText.setText(str)

    def SetEnable(self, enable):
        self.importButton.setEnabled(enable)
        self.startEpsUpdate.setEnabled(enable)
        # self.allDownButton.setEnabled(enable)
        self.sortIdCombox.setEnabled(enable)
        self.sortKeyCombox.setEnabled(enable)
        self.folderBox.setEnabled(enable)

    def StartUpdateEps(self):
        self.updateEpsIds = []
        name = self.folderBox.currentText()
        fid = self.GetFidByName(name)
        if fid > 0:
            books = list(self.fidBookList.get(fid, []))
        else:
            books = list(self.allBookIds)
        if not books:
            return
        QtOwner().ShowLoading()
        self.updateEpsIds = books
        self.updateMax = len(books)
        self.updateRetryMap = {}
        # self.updateFailIds = []
        self.updateTick = int(time.time())
        self.SetEnable(False)
        self.StartUpdateEpsReq()

    def StartUpdateEpsReq(self):
        if not self.updateEpsIds:
            QtOwner().CloseLoading()
            self.SetEnable(True)
            self.SetTipText("")
            self.RefreshDataFocus()
            return
        bookId = self.updateEpsIds.pop(0)
        self.SetTipText(f"{Str.GetStr(Str.Update)}:{self.updateMax-len(self.updateEpsIds)}/{self.updateMax}")
        self.AddHttpTask(req.GetBookInfoReq2(bookId), self.StartUpdateEpsBack, bookId)
        return

    def StartUpdateEpsBack(self, raw, bookId):
        st = raw.get('st')
        try:
            if st == Status.Ok:
                info = BookMgr().GetBook(bookId)
                if not info:
                    return
                self.db.UpdateBookEpsNum(bookId, info.epsCount, info.baseInfo.addTime)
                self.db.UpdateBookInfo(info)
            else:
                retry = self.updateRetryMap.get(bookId, 0)
                if retry < 2:
                    self.updateRetryMap[bookId] = retry + 1
                    self.updateEpsIds.append(bookId)
                else:
                    Log.Warn("local favorite update eps failed after retries, skip bookId:{}, st:{}".format(bookId, st))
        except Exception as es:
            Log.Error(es)
        finally:
            self.StartUpdateEpsReq()

