from PySide6.QtWidgets import QWidget

from config import config
from interface.ui_history import Ui_History
from qt_owner import QtOwner
from server import req, Status, Log
from task.qt_task import QtTaskBase
from tools.str import Str


class RemoteHistoryView(QWidget, Ui_History, QtTaskBase):

    def __init__(self, parent=None):
        QWidget.__init__(self, parent)
        Ui_History.__init__(self)
        QtTaskBase.__init__(self)
        self.setupUi(self)
        self.bookList.LoadCallBack = self.LoadNextPage
        self.bookList.isDelMenu = True
        self.bookList.DelCallBack = self.DelCallBack
        self.bookList.BatchDelCallBack = self.BatchDelCallBack
        self._delPending = 0
        self._delSuccess = 0
        self._delLastOkMsg = ""
        self._delFailMsg = ""

    def SwitchCurrent(self, **kwargs):
        self.update()
        refresh = kwargs.get("refresh")
        if not config.LoginUserName:
            QtOwner().ShowError(Str.GetStr(Str.NotLogin))
            return
        if refresh or self.bookList.count() <= 0:
            self.RefreshDataFocus()

    def RefreshDataFocus(self):
        self.bookList.UpdatePage(1, 1)
        self.bookList.UpdateState()
        self.bookList.clear()
        self.RefreshData()

    def RefreshData(self, page=1):
        QtOwner().ShowLoading()
        self.AddHttpTask(req.GetHistoryReq2(page), self.SearchBack, page)

    def SearchBack(self, raw, v):
        page= v
        QtOwner().CloseLoading()
        self.bookList.UpdateState()
        try:
            st = raw["st"]
            if st == Status.Ok:
                bookList = raw["bookList"]
                total = raw["total"]
                if page == 1:
                    maxPage = (total - 1) // max(1, len(bookList)) + 1
                    self.bookList.UpdateMaxPage(maxPage)
                    self.spinBox.setMaximum(maxPage)
                self.bookList.UpdatePage(page, self.bookList.pages)
                self.nums.setText(self.bookList.GetPageStr())
                for book in bookList:
                    self.bookList.AddBookItemByBook(book)
            else:
                QtOwner().CheckShowMsg(raw)
        except Exception as es:
            Log.Error(es)

    def DelCallBack(self, bookId):
        if not config.LoginUserName:
            QtOwner().ShowError(Str.GetStr(Str.NotLogin))
            return
        bookId = str(bookId or "").strip()
        if not bookId:
            return
        from component.dialog.bika_message_dialog import BikaMessageDialog
        if not BikaMessageDialog.Confirm(self, Str.GetStr(Str.Delete), Str.GetStr(Str.ConfirmDeleteHistory)):
            return
        self._StartDeleteHistory([bookId])

    def BatchDelCallBack(self, bookIds):
        if not config.LoginUserName:
            QtOwner().ShowError(Str.GetStr(Str.NotLogin))
            return
        ids = [str(bid).strip() for bid in (bookIds or []) if str(bid or "").strip()]
        if not ids:
            return
        self._StartDeleteHistory(ids)

    def _StartDeleteHistory(self, bookIds):
        if self._delPending <= 0:
            self._delPending = 0
            self._delSuccess = 0
            self._delLastOkMsg = ""
            self._delFailMsg = ""
        self._delPending += len(bookIds)
        QtOwner().ShowLoading()
        for bookId in bookIds:
            self.AddHttpTask(req.DelHistoryReq2(bookId), self.DelHistoryBack, bookId)

    def DelHistoryBack(self, raw, bookId):
        st = raw.get("st")
        if st == Status.Ok:
            self.bookList.DelBookID(bookId)
            self._delSuccess += 1
            if raw.get("message"):
                self._delLastOkMsg = raw["message"]
        else:
            errMsg = raw.get("errorMsg") or raw.get("message") or ""
            if errMsg:
                self._delFailMsg = errMsg
        self._delPending = max(0, self._delPending - 1)
        if self._delPending == 0:
            QtOwner().CloseLoading()
            failMsg = self._delFailMsg
            okMsg = self._delLastOkMsg
            okCount = self._delSuccess
            self._delSuccess = 0
            self._delLastOkMsg = ""
            self._delFailMsg = ""
            if failMsg:
                QtOwner().ShowError(failMsg)
            elif okCount > 0:
                QtOwner().ShowMsg(okMsg if okMsg else Str.GetStr(Str.DeleteSuc))
            else:
                QtOwner().CheckShowMsg(raw)

    def LoadNextPage(self):
        self.RefreshData(self.bookList.page + 1)

    def JumpPage(self):
        page = int(self.spinBox.text())
        if page > self.bookList.pages:
            return
        self.bookList.clear()
        self.RefreshData(page)