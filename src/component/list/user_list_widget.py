from functools import partial
import weakref

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QListWidgetItem, QFrame, QListWidget
from shiboken6 import isValid

from component.list.base_list_widget import BaseListWidget
from component.widget.comment_item_widget import CommentItemWidget
from config import config
from qt_owner import QtOwner
from tools.status import Status
from tools.str import Str
from tools.tool import ToolUtil


class UserListWidget(BaseListWidget):
    def __init__(self, parent):
        BaseListWidget.__init__(self, parent)
        self.resize(800, 600)
        self.setFlow(QListWidget.TopToBottom)
        self.setFrameShape(QFrame.NoFrame)
        self.setFocusPolicy(Qt.NoFocus)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._lastLayoutWidth = 0
        self._subAvatarSeq = 0
        self._subAvatarWidgets = {}

    def clear(self) -> None:
        self._subAvatarWidgets.clear()
        super().clear()

    def _GetContentWidth(self) -> int:
        vpW = self.viewport().width() if self.viewport() is not None else 0
        if vpW > 120:
            return vpW
        return max(self.width() - 16, 480)

    def UpdateItemSize(self, item, widget=None):
        if item is None:
            return
        if widget is None:
            widget = self.itemWidget(item)
        if widget is None:
            return
        width = self._GetContentWidth()
        if hasattr(widget, "UpdateContentWidth"):
            size = widget.UpdateContentWidth(width)
        else:
            widget.adjustSize()
            size = widget.sizeHint()
        item.setSizeHint(size)

    def UpdateItemSizeByWidget(self, widget):
        if widget is None or not isValid(widget):
            return
        targetItem = None
        idx = getattr(widget, "index", -1)
        if 0 <= idx < self.count():
            cand = self.item(idx)
            if cand is not None and self.itemWidget(cand) is widget:
                targetItem = cand
        if targetItem is None:
            for row in range(self.count()):
                cand = self.item(row)
                if cand is not None and self.itemWidget(cand) is widget:
                    targetItem = cand
                    break
        if targetItem is None:
            return
        self.UpdateItemSize(targetItem, widget)
        self.updateGeometries()
        if self.vScrollBar is not None:
            self.vScrollBar.ResetValue(self.vScrollBar.value())

    def UpdateAllItemSizes(self):
        width = self._GetContentWidth()
        self._lastLayoutWidth = width
        for row in range(self.count()):
            item = self.item(row)
            if item is not None:
                self.UpdateItemSize(item)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        width = self._GetContentWidth()
        if abs(width - self._lastLayoutWidth) >= 2:
            self.UpdateAllItemSizes()

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self.UpdateAllItemSizes)

    def AddUserItem(
        self,
        info,
        floor,
        isSub=False,
        subCommentCallBack=None,
        hideKillButton=False,
        likeCallBack=None,
        delCallBack=None,
    ):
        index = self.count()
        widget = CommentItemWidget(self)
        widget.index = index
        widget.setFocusPolicy(Qt.NoFocus)
        accent = QtOwner().GetSemanticColor("accent")

        if isinstance(info, dict):
            content = info.get("content") or info.get("description") or ""
            user = info.get("_user") or {}
            name = info.get("title") or user.get("name", "")
            level = user.get("level", 1)
            title = user.get("title", "")
            cid = info.get("_id", "") or info.get("url", "")
            dateStr = info.get("created_at", "")
            likesCount = info.get("likesCount", 0)
            commentsCount = info.get("commentsCount", 0)
            avatar = info.get("avatar") or user.get("avatar") or {}
            if isinstance(avatar, dict):
                url = ToolUtil.GetRealUrl(avatar.get("fileServer", ""), avatar.get("path", ""))
            else:
                url = str(avatar or "")
            subComments = list(info.get("subComments") or [])
            linkId = ""
            linkName = ""
            commentUid = str(user.get("_id", "") or info.get("uid", "") or "")
        else:
            content = getattr(info, "content", "") or ""
            name = getattr(info, "name", "") or ""
            level = getattr(info, "level", 1) or 1
            title = getattr(info, "title", "") or ""
            cid = str(getattr(info, "id", "") or "")
            dateStr = getattr(info, "date", "") or ""
            likesCount = getattr(info, "like", 0)
            subComments = list(getattr(info, "subComments", None) or [])
            commentsCount = len(subComments)
            url = getattr(info, "headUrl", "") or ""
            linkId = str(getattr(info, "linkBookId", "") or "")
            linkName = getattr(info, "linkBookName", "") or ""
            commentUid = str(getattr(info, "uid", "") or "")

        widget.linkId = linkId
        if widget.linkId and widget.linkId != "0":
            widget.linkLabel.setText("<u><font color={}>{}</font></u>".format(accent, linkName))
            widget.linkLabel.setVisible(True)

        if isSub:
            widget.commentButton.hide()
        else:
            try:
                widget.SetCommentsCount(int(commentsCount))
            except (TypeError, ValueError):
                widget.SetCommentsCount(len(subComments))
            widget.toggleSubCommentCallback = subCommentCallBack

        if likeCallBack:
            widget.starButton.clicked.connect(partial(likeCallBack, cid))

        widget.id = cid
        widget.uid = commentUid
        currentUid = str(getattr(getattr(QtOwner(), "user", None), "uid", "") or "").strip()
        canDelete = bool(
            delCallBack
            and not hideKillButton
            and cid
            and not str(cid).startswith("local_")
            and currentUid
            and commentUid
            and str(commentUid).strip() == currentUid
        )
        widget.SetDeleteCallback(delCallBack if canDelete else None)
        widget.commentLabel.setText(content)
        widget.nameLabel.setText(name)
        widget.levelLabel.setText("Lv{}".format(level))
        widget.titleLabel.setText((" " + title + " ") if title else "")
        if not title:
            widget.titleLabel.hide()
        widget.url = url
        widget.path = ToolUtil.GetRealPath(cid, "user")
        widget.dateLabel.setText(str(dateStr))
        if likesCount == "":
            widget.starButton.hide()
        else:
            widget.starButton.setText("({})".format(likesCount))
        if floor != "" and hasattr(widget, "indexLabel"):
            widget.indexLabel.setText(f"{floor}{Str.GetStr(Str.Floor)}")
        elif hasattr(widget, "indexLabel"):
            widget.indexLabel.setText("")
        widget.commentList = subComments

        item = QListWidgetItem(self)
        item.setFlags(item.flags() & ~Qt.ItemIsSelectable)
        self.setItemWidget(item, widget)
        self.UpdateItemSize(item, widget)
        widget.PicLoad.connect(self.LoadingPicture)
        widget.HeightChanged.connect(partial(self.UpdateItemSizeByWidget, widget))
        return widget

    def RemoveComment(self, widget=None, commentId=""):
        targetRow = -1
        for row in range(self.count()):
            item = self.item(row)
            if item is None:
                continue
            rowWidget = self.itemWidget(item)
            if widget is not None and rowWidget is widget:
                targetRow = row
                break
            if commentId and rowWidget is not None and str(getattr(rowWidget, "id", "")) == str(commentId):
                targetRow = row
                break
        if targetRow < 0:
            return False
        item = self.takeItem(targetRow)
        if item is not None:
            del item
        for row in range(self.count()):
            it = self.item(row)
            w = self.itemWidget(it) if it is not None else None
            if w is not None:
                w.index = row
        self.updateGeometries()
        if self.vScrollBar is not None:
            self.vScrollBar.ResetValue(self.vScrollBar.value())
        return True

    def LoadSubCommentAvatar(self, rowWidget):
        if rowWidget is None or not isValid(rowWidget) or not rowWidget.url or not config.IsLoadingPicture:
            return
        self._subAvatarSeq += 1
        seq = self._subAvatarSeq
        self._subAvatarWidgets[seq] = weakref.ref(rowWidget)
        self.AddDownloadTask(rowWidget.url, rowWidget.path, completeCallBack=self._SubAvatarComplete, backParam=seq)

    def _SubAvatarComplete(self, data, status, seq):
        ref = self._subAvatarWidgets.pop(seq, None)
        if ref is None:
            return
        rowWidget = ref()
        if rowWidget is None or not isValid(rowWidget):
            return
        if status == Status.Ok and data:
            rowWidget.SetPicture(data)
        else:
            rowWidget.SetPictureErr(status)

    def LoadingPicture(self, index):
        item = self.item(index)
        widget = self.itemWidget(item)
        if not isinstance(widget, CommentItemWidget):
            return
        if widget.url:
            self.AddDownloadTask(widget.url, widget.path, completeCallBack=self.LoadingPictureComplete, backParam=index)

    def LoadingPictureComplete(self, data, status, index):
        item = self.item(index)
        widget = self.itemWidget(item)
        if not isinstance(widget, CommentItemWidget):
            return
        if status == Status.Ok:
            widget.SetPicture(data)
        else:
            widget.SetPictureErr(status)
        return
