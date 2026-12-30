import re

from PySide6 import QtWidgets
from PySide6.QtCore import QEvent, Qt, QSize, Signal
from PySide6.QtGui import QPixmap, QIcon

from component.widget.sub_comment_panel import MeasureLabelHeight, SubCommentPanel
from config import config
from config.setting import Setting
from interface.ui_comment_item import Ui_CommentItem
from qt_owner import QtOwner
from tools.log import Log
from tools.str import Str
from tools.svg_icon import RenderSvgIcon


class CommentItemWidget(QtWidgets.QWidget, Ui_CommentItem):
    PicLoad = Signal(int)
    HeightChanged = Signal()

    def __init__(self, parent):
        super(self.__class__, self).__init__(parent)
        Ui_CommentItem.__init__(self)
        self.setupUi(self)
        self.linkId = ""
        self.id = ""
        self.uid = ""
        self.url = ""
        self.path = ""
        self.index = 0
        self.isGame = False
        self.commentsCount = 0
        self.isSubCommentExpanded = False
        self.toggleSubCommentCallback = None
        self.delCallBack = None
        self.subCommentPanel = None

        self.picIcon.setCursor(Qt.PointingHandCursor)
        self.picIcon.setScaledContents(True)
        self.picIcon.setWordWrap(True)
        self.picIcon.SetPicture(QtOwner().globalPlaceholderImage)
        self.starButton.setIcon(QtOwner().globalCommentLikeIcon)
        self.starButton.setIconSize(QSize(30, 30))

        self.starButton.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.commentButton.setIcon(QtOwner().globalReplyIcon)
        self.commentButton.setIconSize(QSize(30, 30))
        self.commentButton.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.pictureData = None
        self.headData = None
        self.picIcon.installEventFilter(self)
        self.commentLabel.setWordWrap(True)
        self.nameLabel.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.titleLabel.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.commentLabel.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.linkLabel.setWordWrap(True)
        self.linkLabel.setVisible(False)
        self.linkLabel.installEventFilter(self)
        self.starButton.setCursor(Qt.PointingHandCursor)
        self.commentButton.setCursor(Qt.PointingHandCursor)
        self.commentButton.setProperty("expanded", "false")
        self.commentButton.setToolTip(Str.GetStr(Str.SubCommentExpand))
        if hasattr(self, "killButton"):
            self.killButton.setVisible(False)
            self.killButton.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            self.killButton.setCursor(Qt.PointingHandCursor)
        self.isLoadPicture = False
        self.commentList = []

    @staticmethod
    def _MeasureLabelHeight(label: QtWidgets.QLabel, width: int) -> int:
        return MeasureLabelHeight(label, width)

    def EnsureSubCommentPanel(self) -> SubCommentPanel:
        if self.subCommentPanel is None:
            self.subCommentPanel = SubCommentPanel(self)
            self.subCommentPanel.hide()
            self.subCommentPanel.LayoutChanged.connect(self.HeightChanged.emit)
            self.verticalLayout_2.addWidget(self.subCommentPanel)
        return self.subCommentPanel

    def SetSubCommentExpanded(self, expanded: bool):
        expanded = bool(expanded)
        self.isSubCommentExpanded = expanded
        if expanded:
            panel = self.EnsureSubCommentPanel()
            panel.show()
        elif self.subCommentPanel is not None:
            self.subCommentPanel.hide()

        self.commentButton.setProperty("expanded", "true" if expanded else "false")
        style = self.commentButton.style()
        if style is not None:
            style.unpolish(self.commentButton)
            style.polish(self.commentButton)
        self.commentButton.setToolTip(
            Str.GetStr(Str.SubCommentCollapse) if expanded else Str.GetStr(Str.SubCommentExpand)
        )
        self.HeightChanged.emit()

    def SetCommentsCount(self, count: int):
        self.commentsCount = max(0, int(count))
        self.commentButton.setText("({})".format(self.commentsCount))

    def UpdateContentWidth(self, availableWidth: int) -> QSize:
        targetW = max(320, int(availableWidth))
        margins = self.gridLayout.contentsMargins()
        hSpacing = max(0, self.horizontalLayout.spacing())
        rightW = max(160, targetW - 100 - margins.left() - margins.right() - hSpacing - 6)

        commentH = self._MeasureLabelHeight(self.commentLabel, rightW)
        self.commentLabel.setMinimumHeight(commentH)

        if not self.linkLabel.isHidden():
            linkH = self._MeasureLabelHeight(self.linkLabel, rightW)
            self.linkLabel.setMinimumHeight(linkH)
        else:
            self.linkLabel.setMinimumHeight(0)

        panelH = 0
        if self.subCommentPanel is not None:
            if not self.subCommentPanel.isHidden():
                panelH = self.subCommentPanel.UpdateContentWidth(rightW)
            else:
                self.subCommentPanel.setMinimumHeight(0)

        if self.layout() is not None:
            self.layout().invalidate()
            self.layout().activate()
        hint = self.layout().sizeHint() if self.layout() is not None else self.sizeHint()
        minBaseH = 164 + (panelH + 12 if panelH > 0 else 0)
        height = max(hint.height(), self.minimumSizeHint().height(), minBaseH)
        return QSize(targetW, height + 4)

    def GetTitle(self):
        return self.linkLabel.text()

    def SetLike(self, isLike=True):
        if isLike:
            p = QPixmap(QtOwner().globalCommentLikedImage)
        else:
            p = QPixmap(QtOwner().globalCommentLikeImage)
        nums = re.findall(r"\d+", self.starButton.text())
        if nums:
            num = int(nums[0]) + 1 if isLike else int(nums[0]) - 1
            self.starButton.setText("({})".format(str(num)))
        self.starButton.setIcon(QIcon(p.scaled(50, 50, Qt.KeepAspectRatio, Qt.SmoothTransformation)))
        self.starButton.setChecked(isLike)

    def SetPicture(self, data):
        self.pictureData = data
        self.picIcon.SetPicture(self.pictureData, self.headData)

    def SetPictureErr(self, status=Str.LoadingFail):
        self.picIcon.setText(Str.GetStr(status))

    def SetHeadData(self, data):
        self.headData = data
        self.picIcon.SetPicture(self.pictureData or QtOwner().globalPlaceholderImage, self.headData)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.MouseButtonPress:
            if event.button() == Qt.LeftButton:
                if obj == self.picIcon:
                    if self.pictureData:
                        QtOwner().OpenWaifu2xTool(self.pictureData)
                elif obj == self.linkLabel and self.linkId:
                    if self.isGame:
                        QtOwner().OpenGameInfo(self.linkId)
                    else:
                        QtOwner().OpenBookInfo(self.linkId, self.GetTitle())
                return True
            else:
                return False
        else:
            return super(self.__class__, self).eventFilter(obj, event)

    def OpenComment(self):
        if self.toggleSubCommentCallback:
            self.toggleSubCommentCallback(self)
            return
        QtOwner().OpenSubComment(self.id, self, self.commentList)

    def _ApplyDeleteButtonStyle(self):
        if not hasattr(self, "killButton"):
            return
        isDark = Setting.ThemeIndex.autoValue == 1
        if isDark:
            fg = "#FCA5A5"
            iconColor = "#F87171"
            bg = "rgba(239, 68, 68, 0.16)"
            hoverBg = "rgba(239, 68, 68, 0.28)"
            pressedBg = "rgba(239, 68, 68, 0.38)"
            border = "rgba(248, 113, 113, 0.55)"
        else:
            fg = "#DC2626"
            iconColor = "#DC2626"
            bg = "rgba(239, 68, 68, 0.10)"
            hoverBg = "rgba(239, 68, 68, 0.18)"
            pressedBg = "rgba(239, 68, 68, 0.28)"
            border = "rgba(220, 38, 38, 0.45)"
        self.killButton.setIcon(RenderSvgIcon("trash", iconColor, 15))
        self.killButton.setIconSize(QSize(15, 15))
        self.killButton.setMinimumHeight(26)
        self.killButton.setStyleSheet(
            f"QToolButton#killButton {{"
            f" color: {fg};"
            f" background-color: {bg};"
            f" border: 1px solid {border};"
            f" border-radius: 6px;"
            f" height: auto;"
            f" min-height: 22px;"
            f" padding: 2px 10px;"
            f" margin: 0px;"
            f" font-size: 12px;"
            f" font-weight: 600;"
            f"}}"
            f"QToolButton#killButton:hover {{"
            f" background-color: {hoverBg};"
            f" border: 1px solid {fg};"
            f"}}"
            f"QToolButton#killButton:pressed {{"
            f" background-color: {pressedBg};"
            f"}}"
        )

    def SetDeleteCallback(self, delCallBack=None):
        self.delCallBack = delCallBack
        if hasattr(self, "killButton"):
            if delCallBack is not None:
                self.killButton.setText(Str.GetStr(Str.Delete))
                self.killButton.setToolTip(Str.GetStr(Str.Delete))
                self._ApplyDeleteButtonStyle()
                self.killButton.setVisible(True)
            else:
                self.killButton.setVisible(False)

    def KillComment(self):
        try:
            if self.delCallBack:
                self.delCallBack(self)
                return
            if self.parent().parent().KillBack:
                self.parent().parent().KillBack(self.id)
        except Exception as es:
            Log.Error(es)
        return

    def paintEvent(self, event) -> None:
        if self.url and not self.isLoadPicture and config.IsLoadingPicture:
            self.isLoadPicture = True
            self.PicLoad.emit(self.index)
