from functools import partial
import weakref

from PySide6 import QtWidgets
from shiboken6 import isValid

from interface.ui_comment import Ui_Comment
from qt_owner import QtOwner
from server import req, Status
from task.qt_task import QtTaskBase
from tools.log import Log
from tools.str import Str


class CommentWidget(QtWidgets.QWidget, Ui_Comment, QtTaskBase):
    def __init__(self, parent=None):
        QtWidgets.QWidget.__init__(self, parent)
        Ui_Comment.__init__(self)
        QtTaskBase.__init__(self)
        self.setupUi(self)
        self.spinBox.setMinimum(1)
        self.spinBox.setMaximum(1)
        self.listWidget.LoadCallBack = self.LoadNextPage

        self.bookId = ""
        self.pushButton.clicked.connect(self.SendComment)
        self.skipButton.clicked.connect(self.JumpPage)
        self.readMode = ["all", "manhua", "chat"]
        self.readIndex = 1
        self.cid = ""
        self.selectWidget.hide()
        self._commentSessionGen = 0

    def SwitchCurrent(self, **kwargs):
        bookId = kwargs.get("bookId", "")
        refresh = kwargs.get("refresh")
        if not bookId and refresh:
            self.pushButton.hide()
            self.commentLine.hide()
            self.bookId = ""
            self.ClearCommentList()
            self.listWidget.UpdatePage(1, 1)
            self.LoadComment()
            return

        if not bookId:
            return
        self.pushButton.setVisible(True)
        self.commentLine.setVisible(True)
        self.bookId = bookId
        self.ClearCommentList()
        self.listWidget.UpdatePage(1, 1)
        self.LoadComment()

    def ClearCommentList(self):
        self._commentSessionGen += 1
        self.listWidget.SetWheelStatus(True)
        self.listWidget.clear()
        self.listWidget.UpdatePage(1, 1)
        self.listWidget.UpdateState()
        self.spinBox.setValue(1)
        self.nums.setText(self.listWidget.GetPageStr())
        self.ClearTask()

    def JumpPage(self):
        try:
            page = int(self.spinBox.text())
            if page > self.listWidget.pages:
                return
            self._commentSessionGen += 1
            self.listWidget.SetWheelStatus(True)
            self.listWidget.page = page
            self.listWidget.clear()
            self.LoadComment()
        except Exception as es:
            Log.Error(es)

    def LoadComment(self):
        QtOwner().ShowLoading()
        self.AddHttpTask(
            req.GetCommentReq2(self.bookId, self.listWidget.page, self.readMode[self.readIndex]),
            self.GetCommentBack,
            self.listWidget.page,
        )

    def LoadNextPage(self):
        QtOwner().ShowLoading()
        self.AddHttpTask(
            req.GetCommentReq2(self.bookId, self.listWidget.page + 1, self.readMode[self.readIndex]),
            self.GetCommentBack,
            self.listWidget.page + 1,
        )

    def GetCommentBack(self, raw, page):
        QtOwner().CloseLoading()
        st = raw["st"]
        try:
            self.listWidget.UpdateState()
            if st == Status.Ok:
                comments = raw["commentList"]
                if page == 1:
                    total = raw["total"]
                    num = len(comments)
                    maxPages = (total - 1) // max(1, num) + 1
                    self.listWidget.UpdateMaxPage(maxPages)
                    self.spinBox.setMaximum(maxPages)
                self.spinBox.setValue(page)
                self.listWidget.UpdatePage(page, self.listWidget.pages)
                self.nums.setText(self.listWidget.GetPageStr())

                for index, info in enumerate(comments):
                    self.listWidget.AddUserItem(
                        info,
                        "",
                        subCommentCallBack=self.ToggleSubComment,
                        delCallBack=self.DeleteComment,
                    )
            else:
                QtOwner().CheckShowMsg(raw)
        except Exception as es:
            QtOwner().CheckShowMsg(raw)
            Log.Error(es)

    # ---------------- 内联子评论 ----------------

    def ToggleSubComment(self, itemWidget):
        if itemWidget is None or not isValid(itemWidget):
            return
        if itemWidget.isSubCommentExpanded:
            itemWidget.SetSubCommentExpanded(False)
            return

        panel = itemWidget.EnsureSubCommentPanel()
        if not getattr(panel, "_jmSignalsBound", False):
            panel._jmSignalsBound = True
            wRef = weakref.ref(itemWidget)
            panel.CollapseRequested.connect(lambda r=wRef: self._CollapseSubComment(r))
            panel.RefreshRequested.connect(lambda r=wRef: self._RefreshSubComment(r))
            panel.SendReplyRequested.connect(lambda text, r=wRef: self._SendSubCommentReply(r, text))
            panel.DeleteSubCommentRequested.connect(lambda cid, lid, r=wRef: self._DeleteSubComment(r, cid, lid))
            panel.AvatarLoadRequested.connect(self.listWidget.LoadSubCommentAvatar)

        itemWidget.SetSubCommentExpanded(True)
        if not panel.isLoaded:
            subs = list(getattr(itemWidget, "commentList", None) or [])
            panel.SetSubComments(subs, page=1, pages=1, total=len(subs), limit=max(1, len(subs)), append=False)
            itemWidget.SetCommentsCount(len(subs))
            self.listWidget.UpdateItemSizeByWidget(itemWidget)

    def _CollapseSubComment(self, wRef):
        itemWidget = wRef()
        if itemWidget is None or not isValid(itemWidget):
            return
        itemWidget.SetSubCommentExpanded(False)

    def _RefreshSubComment(self, wRef):
        itemWidget = wRef()
        if itemWidget is None or not isValid(itemWidget):
            return
        panel = itemWidget.EnsureSubCommentPanel()
        subs = list(getattr(itemWidget, "commentList", None) or [])
        panel.SetSubComments(subs, page=1, pages=1, total=len(subs), limit=max(1, len(subs)), append=False)
        itemWidget.SetCommentsCount(len(subs))
        self.listWidget.UpdateItemSizeByWidget(itemWidget)

    def _SendSubCommentReply(self, wRef, text: str):
        itemWidget = wRef()
        if itemWidget is None or not isValid(itemWidget):
            return
        commentId = getattr(itemWidget, "id", "")
        if not commentId:
            return
        panel = itemWidget.EnsureSubCommentPanel()
        panel.SetSending(True)
        gen = self._commentSessionGen
        self.AddHttpTask(
            req.SendCommentReq2(self.bookId, text, commentId),
            self._SendSubCommentReplyBack,
            (wRef, text, gen),
        )

    def _SendSubCommentReplyBack(self, raw, backParam):
        wRef, text, gen = backParam
        if gen != self._commentSessionGen:
            return
        itemWidget = wRef()
        if itemWidget is None or not isValid(itemWidget):
            return
        panel = itemWidget.subCommentPanel
        if panel is not None:
            panel.SetSending(False)
        st = raw.get("st")
        if st == Status.Ok:
            if panel is not None:
                panel.ClearInput()
            from tools.book import CommentInfo
            newSub = CommentInfo()
            newSub.id = f"local_{len(itemWidget.commentList) + 1}"
            newSub.content = text
            user = getattr(QtOwner(), "user", None)
            newSub.name = getattr(user, "name", "") or "我"
            newSub.level = getattr(user, "level", 1) or 1
            newSub.title = getattr(user, "title", "") or ""
            itemWidget.commentList.append(newSub)
            if panel is not None:
                subs = list(itemWidget.commentList)
                panel.SetSubComments(subs, page=1, pages=1, total=len(subs), limit=max(1, len(subs)), append=False)
            itemWidget.SetCommentsCount(len(itemWidget.commentList))
            self.listWidget.UpdateItemSizeByWidget(itemWidget)
            QtOwner().CheckShowMsg(raw)
        else:
            QtOwner().CheckShowMsg(raw)

    def _ResolveCommentAid(self, linkBookId: str = "") -> str:
        aid = str(linkBookId or "").strip()
        if aid and aid != "0":
            return aid
        return str(self.bookId or "").strip()

    def _ShowDeleteError(self, raw):
        if raw.get("errorMsg"):
            QtOwner().CheckShowMsg(raw)
        elif raw.get("message"):
            QtOwner().ShowError(raw["message"])
        else:
            QtOwner().CheckShowMsg(raw)

    def DeleteComment(self, itemWidget):
        if itemWidget is None or not isValid(itemWidget):
            return
        commentId = str(getattr(itemWidget, "id", "") or "").strip()
        if not commentId or commentId.startswith("local_"):
            return
        from component.dialog.bika_message_dialog import BikaMessageDialog
        if not BikaMessageDialog.Confirm(self, Str.GetStr(Str.Delete), Str.GetStr(Str.ConfirmDeleteComment)):
            return
        aid = self._ResolveCommentAid(getattr(itemWidget, "linkId", ""))
        QtOwner().ShowLoading()
        gen = self._commentSessionGen
        self.AddHttpTask(
            req.DelCommentReq2(commentId, aid=aid),
            self._DeleteCommentBack,
            (weakref.ref(itemWidget), commentId, gen),
        )

    def _DeleteCommentBack(self, raw, backParam):
        wRef, commentId, gen = backParam
        QtOwner().CloseLoading()
        if gen != self._commentSessionGen:
            return
        st = raw.get("st")
        if st == Status.Ok:
            itemWidget = wRef()
            self.listWidget.RemoveComment(
                itemWidget if (itemWidget is not None and isValid(itemWidget)) else None,
                commentId,
            )
            msg = raw.get("message")
            QtOwner().ShowMsg(msg if msg else Str.GetStr(Str.DeleteSuc))
        else:
            self._ShowDeleteError(raw)

    def _DeleteSubComment(self, wRef, commentId: str, linkId: str = ""):
        itemWidget = wRef()
        if itemWidget is None or not isValid(itemWidget):
            return
        commentId = str(commentId or "").strip()
        if not commentId or commentId.startswith("local_"):
            return
        from component.dialog.bika_message_dialog import BikaMessageDialog
        if not BikaMessageDialog.Confirm(self, Str.GetStr(Str.Delete), Str.GetStr(Str.ConfirmDeleteComment)):
            return
        aid = self._ResolveCommentAid(linkId or getattr(itemWidget, "linkId", ""))
        QtOwner().ShowLoading()
        gen = self._commentSessionGen
        self.AddHttpTask(
            req.DelCommentReq2(commentId, aid=aid),
            self._DeleteSubCommentBack,
            (wRef, commentId, gen),
        )

    def _DeleteSubCommentBack(self, raw, backParam):
        wRef, commentId, gen = backParam
        QtOwner().CloseLoading()
        if gen != self._commentSessionGen:
            return
        itemWidget = wRef()
        st = raw.get("st")
        if st == Status.Ok:
            if itemWidget is not None and isValid(itemWidget):
                itemWidget.commentList = [
                    sub
                    for sub in (getattr(itemWidget, "commentList", None) or [])
                    if str(getattr(sub, "id", "") or "") != str(commentId)
                ]
                panel = itemWidget.subCommentPanel
                if panel is not None:
                    subs = list(itemWidget.commentList)
                    panel.SetSubComments(
                        subs,
                        page=1,
                        pages=1,
                        total=len(subs),
                        limit=max(1, len(subs)),
                        append=False,
                    )
                itemWidget.SetCommentsCount(len(itemWidget.commentList))
                self.listWidget.UpdateItemSizeByWidget(itemWidget)
            msg = raw.get("message")
            QtOwner().ShowMsg(msg if msg else Str.GetStr(Str.DeleteSuc))
        else:
            self._ShowDeleteError(raw)

    def SendComment(self):
        data = self.commentLine.text()
        if not data:
            return
        self.commentLine.setText("")
        QtOwner().ShowLoading()
        self.AddHttpTask(req.SendCommentReq2(self.bookId, data, self.cid), callBack=self.SendCommentBack)

    def SendCommentBack(self, raw):
        try:
            QtOwner().CloseLoading()
            st = raw["st"]
            if st == Status.Ok:
                self.ClearCommentList()
                self.commentLine.setText("")
                self.listWidget.UpdatePage(1, 1)
                self.LoadComment()
                QtOwner().CheckShowMsg(raw)
            else:
                QtOwner().CheckShowMsg(raw)
        except Exception as es:
            QtOwner().CloseLoading()
            Log.Error(es)
