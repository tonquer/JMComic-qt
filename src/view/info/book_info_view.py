import os
import re
import shutil
from datetime import datetime
from functools import partial

from PySide6 import QtWidgets, QtCore, QtGui
from PySide6.QtCore import Qt, QSize, QEvent, Signal
from PySide6.QtGui import QColor, QFont, QPixmap, QIcon, QCursor
from PySide6.QtWidgets import QListWidgetItem, QLabel, QScroller, QPushButton, QMessageBox, QMenu, QListWidget, QFrame

from component.button.icon_tool_button import IconToolButton
from component.layout.flow_layout import FlowLayout
from config.setting import Setting
from interface.ui_book_info import Ui_BookInfo
from qt_owner import QtOwner
from server import req, ToolUtil, config, Status
from task.qt_task import QtTaskBase
from task.task_cache import TaskCache
from tools.book import BookMgr, BookInfo
from tools.str import Str
from tools.svg_icon import RenderSvgIcon


class BookInfoView(QtWidgets.QWidget, Ui_BookInfo, QtTaskBase):
    ReloadHistory = Signal()

    def __init__(self):
        super(self.__class__, self).__init__()
        Ui_BookInfo.__init__(self)
        QtTaskBase.__init__(self)
        self._rawCoverPixmap = None
        self._coverShadow = None
        self.setupUi(self)
        self.bookId = ""
        self.url = ""
        self.path = ""
        self.bookName = ""
        self.lastEpsId = -1
        self.lastIndex = 0
        self.pictureData = None
        self._rawCoverPixmap = None
        self.isFavorite = False
        self.isLike = False
        self._likeLoading = False
        self._likedBookIds = set()
        self.isTracked = False
        self._trackLoading = False
        # 统计总页数（多章本子要逐章查询图片数）
        self._pageCountGen = 0
        self._pageCountQueue = []
        self._pageCountInflight = 0
        self._pageCountDone = 0
        self._pageCountTotal = 0
        self._pageCountSum = 0
        self._pageCountFail = 0

        self.picture.installEventFilter(self)
        self.picture.setCursor(Qt.PointingHandCursor)
        self.picture.setAlignment(Qt.AlignCenter)
        self._coverShadow = QtWidgets.QGraphicsDropShadowEffect(self.picture)
        self._coverShadow.setBlurRadius(20)
        self._coverShadow.setOffset(0, 4)
        self.picture.setGraphicsEffect(self._coverShadow)
        self._SetCoverEmptyState(True)
        self.label.setVisible(False)
        self.title.setWordWrap(True)
        self.title.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.autorList.setSpacing(0)
        self.autorList.setCursor(Qt.PointingHandCursor)
        self.autorList.clicked.connect(self.ClickAutorItem)
        self.autorList.setContextMenuPolicy(Qt.CustomContextMenu)
        self.autorList.customContextMenuRequested.connect(self.CopyClickAutorItem)

        self.idLabel.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.description.setTextInteractionFlags(Qt.TextBrowserInteraction)

        self.likeButton = IconToolButton(self.tab)
        self.likeButton.setObjectName("likeButton")
        self.likeButton.setMinimumSize(QSize(40, 40))
        self.likeButton.setText(Str.GetStr(Str.Like))
        favIdx = self.horizontalLayout_2.indexOf(self.favoriteButton)
        self.horizontalLayout_2.insertWidget(max(0, favIdx), self.likeButton)
        self.likeButton.clicked.connect(self.AddLike)

        self.trackButton = IconToolButton(self.tab)
        self.trackButton.setObjectName("trackButton")
        self.trackButton.setMinimumSize(QSize(40, 40))
        self.trackButton.setText(Str.GetStr(Str.SerTrack) or "追更")
        favIdxAfter = self.horizontalLayout_2.indexOf(self.favoriteButton)
        self.horizontalLayout_2.insertWidget(max(0, favIdxAfter + 1), self.trackButton)
        self.trackButton.clicked.connect(self.ToggleSerTrack)

        for actionBtn in (
            self.likeButton,
            self.favoriteButton,
            self.trackButton,
            self.localButton,
            self.commentButton,
            self.downloadButton,
            self.uploadButton,
            self.clearButton,
        ):
            actionBtn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            actionBtn.setIconSize(QSize(20, 20))
            actionBtn.setCursor(Qt.PointingHandCursor)
        self._RefreshActionButtons()
        self.commentButton.clicked.connect(self.OpenComment)
        self.description.adjustSize()
        self.title.adjustSize()

        # self.tagsList.clicked.connect(self.ClickTagsItem)
        # self.tagsList.setContextMenuPolicy(Qt.CustomContextMenu)
        # self.tagsList.customContextMenuRequested.connect(self.CopyClickTagsItem)

        self.epsListWidget.setFlow(QListWidget.LeftToRight)
        self.epsListWidget.setWrapping(True)
        self.epsListWidget.setFrameShape(QListWidget.NoFrame)
        self.epsListWidget.setResizeMode(QListWidget.Adjust)

        self.epsListWidget.clicked.connect(self.OpenReadImg)

        self.listWidget.setFlow(QListWidget.LeftToRight)
        self.listWidget.setWrapping(True)
        self.listWidget.setFrameShape(QFrame.NoFrame)
        self.listWidget.setResizeMode(QListWidget.Adjust)
        self.listWidget.clicked.connect(self.OpenReadImg2)
        if Setting.IsGrabGesture.value:
            QScroller.grabGesture(self.epsListWidget, QScroller.ScrollerGestureType.LeftMouseButtonGesture)
        # QScroller.grabGesture(self.epsListWidget, QScroller.LeftMouseButtonGesture)
        # self.epsListWidget.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        # self.epsListWidget.verticalScrollBar().setStyleSheet(QssDataMgr().GetData('qt_list_scrollbar'))
        # self.epsListWidget.verticalScrollBar().setSingleStep(30)
        self.userIconData = None

        # self.epsListWidget.verticalScrollBar().rangeChanged.connect(self.ChageMaxNum)
        self.epsListWidget.setMinimumHeight(300)
        self.commentNum = 0
        self.ReloadHistory.connect(self.LoadHistory)
        self.readOffline.clicked.connect(self.StartRead2)
        self.flowLayout = FlowLayout(self.tagList)
        self.uploadButton.clicked.connect(self.ShowMenu)
        self.buyButton.setVisible(False)
        self.buyButton.clicked.connect(self.DoBuyBook)
        self.commandLinkButton.clicked.connect(self.OpenRecommend)

        self.mainButton.setVisible(False)
        self.mainButton.clicked.connect(self.OpenMainJmID)

        # self.toolMenu = QMenu(self.uploadButton)
        # self.uploadButton.setMenu(self.toolMenu)

    def retranslateUi(self, view):
        Ui_BookInfo.retranslateUi(self, view)
        self.RefreshTheme()

    def RefreshTheme(self):
        isDark = Setting.ThemeIndex.autoValue == 1
        primary = QtOwner().GetThemeColorList(0)
        softBg = QtOwner().GetThemeColorList(1)
        accentText = QtOwner().GetThemeColorList(2)
        cardBg = "#22252D" if isDark else "#FFFFFF"
        cardBorder = "#2E333E" if isDark else "#E2E8F0"
        textColor = "#E8ECF2" if isDark else "#1E293B"
        if Setting.ThemeColorIndex.value == 0:
            hoverBg = "rgba(255, 138, 31, 0.26)" if isDark else "rgba(249, 115, 22, 0.16)"
            tagBorder = "rgba(255, 138, 31, 0.40)" if isDark else "rgba(249, 115, 22, 0.35)"
        else:
            hoverBg = "rgba(244, 91, 147, 0.26)" if isDark else "rgba(236, 72, 153, 0.16)"
            tagBorder = "rgba(244, 91, 147, 0.40)" if isDark else "rgba(236, 72, 153, 0.35)"

        self.autorList.setStyleSheet(
            f"""
            QListWidget {{
                background-color: transparent;
                border: none;
                padding: 0px;
                margin: 0px;
            }}
            QListWidget::item {{
                background-color: {softBg};
                color: {accentText};
                border: 1px solid {tagBorder};
                border-radius: 8px;
                min-height: 0px;
                padding: 0px;
                margin: 0px 4px;
            }}
            QListWidget::item:hover {{
                background-color: {hoverBg};
                border: 1px solid {primary};
                border-radius: 8px;
                color: {accentText};
            }}
            """
        )
        self.autorList.UpdateItemStyles()

        self.tagList.setStyleSheet(
            f"""
            QPushButton {{
                background-color: {softBg};
                color: {accentText};
                border: 1px solid transparent;
                border-radius: 12px;
                padding: 0px 12px;
                height: 24px;
                min-height: 24px;
                max-height: 24px;
                font-weight: 500;
            }}
            QPushButton:hover {{
                background-color: {primary};
                border: 1px solid {primary};
                border-radius: 12px;
                color: #FFFFFF;
            }}
            """
        )
        itemQss = f"""
            QListWidget {{
                background-color: transparent;
                border: none;
            }}
            QListWidget::item {{
                background-color: {cardBg};
                color: {textColor};
                border: 1px solid {cardBorder};
                border-radius: 8px;
                padding: 4px 10px;
            }}
            QListWidget::item:hover,
            QListWidget::item:selected {{
                background-color: {primary};
                border: 1px solid {primary};
                border-radius: 8px;
                color: #FFFFFF;
            }}
        """
        self.epsListWidget.setStyleSheet(itemQss)
        self.listWidget.setStyleSheet(itemQss)
        self._RefreshActionButtons()
        self._UpdateCoverShadow()
        if self._rawCoverPixmap is not None and not self._rawCoverPixmap.isNull():
            self._SetRoundedCoverPixmap(self._rawCoverPixmap)

    def _UpdateCoverShadow(self):
        if self._coverShadow is None:
            return
        isDark = Setting.ThemeIndex.autoValue == 1
        if self.picture.property("empty"):
            self._coverShadow.setColor(QColor(0, 0, 0, 0))
        else:
            self._coverShadow.setColor(QColor(0, 0, 0, 115) if isDark else QColor(15, 23, 42, 42))

    def _SetCoverEmptyState(self, isEmpty: bool):
        if self.picture.property("empty") != isEmpty:
            self.picture.setProperty("empty", isEmpty)
            self.picture.style().unpolish(self.picture)
            self.picture.style().polish(self.picture)
        self._UpdateCoverShadow()

    def _RefreshActionButtons(self):
        isDark = Setting.ThemeIndex.autoValue == 1
        iconColor = "#CBD5E1" if isDark else "#475569"
        hoverBg = "#2F3440" if isDark else "#EEF1F5"
        pressedBg = "#232731" if isDark else "#E2E8F0"
        textColor = "#E8ECF2" if isDark else "#1E293B"

        actionBtnQss = f"""
            QToolButton {{
                background-color: transparent;
                color: {textColor};
                border: none;
                border-radius: 8px;
                padding: 6px 12px;
                height: 36px;
                min-height: 36px;
            }}
            QToolButton:hover {{
                background-color: {hoverBg};
            }}
            QToolButton:pressed {{
                background-color: {pressedBg};
            }}
        """
        for btn in (
            getattr(self, "likeButton", None),
            self.favoriteButton,
            getattr(self, "trackButton", None),
            self.localButton,
            self.commentButton,
            self.downloadButton,
            self.uploadButton,
            self.clearButton,
        ):
            if btn is not None:
                btn.setStyleSheet(actionBtnQss)

        self.commentButton.setIcon(RenderSvgIcon("comment", iconColor, 20))
        self.downloadButton.setIcon(RenderSvgIcon("download", iconColor, 20))
        self.uploadButton.setIcon(RenderSvgIcon("cloud_upload", iconColor, 20))
        self.UpdateFavoriteIcon()

    def UpdateFavoriteIcon(self):
        isDark = Setting.ThemeIndex.autoValue == 1
        primary = QtOwner().GetThemeColorList(0)
        iconColor = "#CBD5E1" if isDark else "#475569"
        mutedColor = "#64748B" if isDark else "#94A3B8"
        dangerColor = "#EF4444" if isDark else "#DC2626"

        if getattr(self, "likeButton", None) is not None:
            if getattr(self, "isLike", False):
                self.likeButton.setIcon(RenderSvgIcon("heart_filled", primary, 20))
                self.likeButton.setText(Str.GetStr(Str.Liked))
            else:
                self.likeButton.setIcon(RenderSvgIcon("heart", iconColor, 20))
                self.likeButton.setText(Str.GetStr(Str.Like))

        if getattr(self, "isFavorite", False):
            self.favoriteButton.setIcon(RenderSvgIcon("star_filled", primary, 20))
        else:
            self.favoriteButton.setIcon(RenderSvgIcon("star", iconColor, 20))

        if getattr(self, "trackButton", None) is not None:
            if getattr(self, "isTracked", False):
                self.trackButton.setIcon(RenderSvgIcon("bell_filled", primary, 20))
                self.trackButton.setText(Str.GetStr(Str.SerTracked) or "已追更")
            else:
                self.trackButton.setIcon(RenderSvgIcon("bell", iconColor, 20))
                self.trackButton.setText(Str.GetStr(Str.SerTrack) or "追更")

        bookId = getattr(self, "bookId", "")
        owner = QtOwner().owner if getattr(QtOwner(), "_owner", None) else None
        localFavView = getattr(owner, "localFavoriteView", None) if owner is not None else None
        if bookId and localFavView is not None and localFavView.IsHave(bookId):
            self.localButton.setIcon(RenderSvgIcon("bookmark_filled", primary, 20))
        else:
            self.localButton.setIcon(RenderSvgIcon("bookmark", iconColor, 20))

        hasCache = False
        if bookId:
            cachePaths = self._GetBookCachePaths(bookId)
            hasDiskCache = bool(Setting.SavePath.value) and any(os.path.isdir(p) for p in cachePaths)
            hasCache = hasDiskCache or TaskCache().HasMemData(bookId)
        if hasCache:
            self.clearButton.setIcon(RenderSvgIcon("trash", dangerColor, 20))
        else:
            self.clearButton.setIcon(RenderSvgIcon("trash", mutedColor, 20))

    def Clear(self):
        self.ClearTask()
        self.epsListWidget.clear()

    def OpenMainJmID(self):
        text = self.mainButton.text()
        if text and (re.match('JM\d+', text) or re.match('jm\d+', text)):
            bookId = text.lower().replace("jm", "")
            self.OpenBook(bookId)

    def SwitchCurrent(self, **kwargs):
        self.update()
        bookId = kwargs.get("bookId")
        if bookId:
            self.bookId = str(bookId)
            self.idLabel.setText("JM" +str(self.bookId))
            self.OpenBook(self.bookId)

        bookName = kwargs.get("bookName")
        if bookName:
            self.bookName = bookName
            self.title.setText(bookName)
        pass

    def OpenBook(self, bookId):
        self.commandLinkButton.setVisible(False)
        self.bookId = bookId
        self.isLike = str(bookId) in self._likedBookIds
        self._likeLoading = False
        self.isTracked = False
        self._trackLoading = False
        self.UpdateFavoriteIcon()
        if QtOwner().isOfflineModel:
            self.tabWidget.setCurrentIndex(1)
        else:
            self.tabWidget.setCurrentIndex(0)
        self.setFocus()
        self.Clear()
        self.show()
        QtOwner().ShowLoading()
        self.buyButton.setVisible(False)
        self.AddHttpTask(req.GetBookInfoReq2(self.bookId), self.OpenBookBack)
        if not QtOwner().isOfflineModel and (QtOwner().user.isLogin or config.LoginUserName):
            self._FetchSerTrackState(self.bookId)

    def OpenRecommend(self):
        info = BookMgr().GetBook(self.bookId)
        if not info:
            return
        if not info.related_list:
            return
        QtOwner().OpenRecomment(self.bookId, info.related_list)

    def OpenBookBack(self, raw):
        QtOwner().CloseLoading()
        self.ClearTags()
        self.autorList.clear()
        info = BookMgr().GetBook(self.bookId)
        st = raw["st"]
        self.UpdateDownloadEps()
        if info:
            isFavorite = raw.get('isFavorite')
            self.isFavorite = bool(isFavorite)
            self.isLike = bool(raw.get("isLiked", getattr(info.baseInfo, "isLiked", False))) or (
                str(self.bookId) in self._likedBookIds
            )
            info.baseInfo.isLiked = self.isLike
            assert isinstance(info, BookInfo)
            for author in info.baseInfo.authorList:
                author = str(author or "").strip()
                if author:
                    self.autorList.AddItem(author)
            if info.related_list:
                self.commandLinkButton.setVisible(True)

            self.UpdateTitlePages()
            # /album 已解析 total_photos（单章回退 images），无需逐章请求 comic_read 统计页数
            # self.StartCountPages(info)
            font = QFont()
            font.setPointSize(12)
            font.setBold(True)
            self.likeLabel.setText("{}".format(info.baseInfo.likes))
            self.viewLabel.setText("{}".format(info.baseInfo.views))
            self.title.setFont(font)
            self.idLabel.setText("JM"+str(info.baseInfo.id))
            self.commentNum = info.pageInfo.commentNum
            self.commentButton.setText("({})".format(info.pageInfo.commentNum))
            self.bookName = info.baseInfo.title
            self.description.setPlainText(info.pageInfo.des)
            if info.baseInfo.series_id and str(info.baseInfo.series_id) != str(info.baseInfo.id):
                self.mainButton.setVisible(True)
                self.mainButton.setText("JM"+str(info.baseInfo.series_id))
            else:
                self.mainButton.setVisible(False)
            if info.baseInfo.addTime:
                dt_object = datetime.fromtimestamp(info.baseInfo.addTime)
                date_string = dt_object.strftime("%Y-%m-%d %H:%M:%S")
                self.lastUpTime.setText(date_string)
            # for name in info.categories:
            #     self.categoriesList.AddItem(name)
            for name in info.baseInfo.tagList:
                name = str(name or "").strip()
                if name:
                    self.AddTags(name)
            for name in info.baseInfo.workList:
                name = str(name or "").strip()
                if name:
                    self.AddTags(Str.GetStr(Str.WorksName) + "#" + name)
            for name in info.baseInfo.actorList:
                name = str(name or "").strip()
                if name:
                    self.AddTags(Str.GetStr(Str.ActorsName) + "#" + name)
            # self.starButton.setText(str(info.totalLikes))
            # self.views.setText(str(info.totalViews))
            # self.isFavorite = info.isFavourite
            # self.isLike = info.isLiked
            self.UpdateFavoriteIcon()
            self._rawCoverPixmap = None
            self.picture.setPixmap(QPixmap())
            self._SetCoverEmptyState(True)
            self.picture.setText(Str.GetStr(Str.LoadingPicture))
            self.url = info.baseInfo.coverUrl
            self.path = ToolUtil.GetRealPath(self.bookId, "cover")
            # dayStr = ToolUtil.GetUpdateStr(info.pageInfo.createDate)
            # self.updateTick.setText(str(dayStr) + Str.GetStr(Str.Updated))
            otherParams = {"bookId": self.bookId, "type": "cover"}
            if config.IsLoadingPicture:
                if QtOwner().isOfflineModel:
                    self.AddDownloadTask(self.url, self.path, completeCallBack=self.UpdatePicture, otherParams=otherParams)
                else:
                    self.AddDownloadTask(self.url, self.path, completeCallBack=self.UpdatePicture, isReload=True, otherParams=otherParams)
            self.UpdateEpsData()
            self.lastEpsId = -1
            self.LoadHistory()
            self.UpdateBuyButtong(info)
        else:
            if QtOwner().isOfflineModel:
                self.path = ToolUtil.GetRealPath(self.bookId, "cover")
                self.AddDownloadTask(self.url, self.path, completeCallBack=self.UpdatePicture)
            # QtWidgets.QMessageBox.information(self, '加载失败', msg, QtWidgets.QMessageBox.Yes)
            QtOwner().CheckShowMsg(raw)

        # if st == Status.UnderReviewBook:
        #     QtOwner().ShowError(Str.GetStr(st))

        return

    PAGE_COUNT_CONCURRENT = 3

    def UpdateTitlePages(self, extra=""):
        info = BookMgr().GetBook(self.bookId)
        if not info:
            return
        title = info.baseInfo.title
        color = QtOwner().GetThemeColor()
        if info.pageInfo.pages:
            title += "<font color={}>{}</font>".format(color, "(" + str(info.pageInfo.pages) + "P)")
        elif extra:
            title += "<font color={}>{}</font>".format(color, "(" + extra + ")")
        self.title.setText(title)

    def StartCountPages(self, info):
        """多章本子：逐章请求图片列表并累加，得到整本总页数（已算过的直接用缓存）。"""
        self._pageCountGen += 1
        self._pageCountQueue = []
        self._pageCountInflight = 0
        if info.pageInfo.pages or QtOwner().isOfflineModel:
            return
        eps = [(index, info.pageInfo.epsInfo[index].epsId) for index in sorted(info.pageInfo.epsInfo.keys())]
        eps = [(index, epsId) for index, epsId in eps if epsId]
        if not eps:
            return
        self._pageCountQueue = eps
        self._pageCountTotal = len(eps)
        self._pageCountDone = 0
        self._pageCountSum = 0
        self._pageCountFail = 0
        self._PumpCountPages()

    def _PumpCountPages(self):
        while self._pageCountQueue and self._pageCountInflight < self.PAGE_COUNT_CONCURRENT:
            index, epsId = self._pageCountQueue.pop(0)
            self._pageCountInflight += 1
            self.AddHttpTask(req.ReadBookInfoReq2(self.bookId, epsId, index), self._CountPagesBack,
                             (self._pageCountGen, self.bookId))
        if self._pageCountTotal > 1:
            self.UpdateTitlePages(QtCore.QCoreApplication.translate("BookInfo", "统计页数 {}/{}", None).format(self._pageCountDone, self._pageCountTotal))

    def _CountPagesBack(self, raw, v):
        gen, bookId = v
        if gen != self._pageCountGen or bookId != self.bookId:
            return
        self._pageCountInflight -= 1
        self._pageCountDone += 1
        epsInfo = raw.get("epsInfo")
        if raw.get("st") == Status.Ok and epsInfo:
            self._pageCountSum += epsInfo.pages
        else:
            self._pageCountFail += 1
        if self._pageCountDone < self._pageCountTotal:
            self._PumpCountPages()
            return
        info = BookMgr().GetBook(self.bookId)
        if info and not self._pageCountFail and self._pageCountSum:
            info.pageInfo.pages = self._pageCountSum
            self.UpdateTitlePages()
        elif self._pageCountSum:
            # 有章节失败：显示已统计到的下限
            self.UpdateTitlePages("≥{}P".format(self._pageCountSum))
        else:
            self.UpdateTitlePages()

    def UpdateBuyButtong(self, info):
        self.buyButton.setVisible(False)
        if info.baseInfo.price > 0 and not info.baseInfo.purchased:
            self.buyButton.setVisible(True)
            self.buyButton.setText(Str.GetStr(Str.BuyWithJcoin).format(info.baseInfo.price))

    def DoBuyBook(self):
        QtOwner().ShowLoading()
        self.AddHttpTask(req.GetBuyComicsReq2(self.bookId), callBack=self.DoBuyBookBack)

    def DoBuyBookBack(self, raw):
        QtOwner().CloseLoading()
        st = raw["st"]
        data = raw.get("data", {})
        if data.get("status") == "ok":
            self.buyButton.setVisible(False)
        if data.get("msg"):
            QtOwner().ShowMsg(data.get("msg"))

        return

    def UpdateDownloadEps(self):
        info = QtOwner().downloadView.GetDownloadInfo(self.bookId)
        self.listWidget.clear()
        if info:
            from view.download.download_item import DownloadItem
            from view.download.download_item import DownloadEpsItem
            assert isinstance(info, DownloadItem)
            # downloadIds = QtOwner().owner.downloadForm.GetDownloadCompleteEpsId(self.bookId)
            maxEpsId = max(info.epsIds)
            for i in range(0, maxEpsId+1):
                epsInfo = info.epsInfo.get(i)

                item = QListWidgetItem(self.listWidget)
                if not epsInfo:
                    label = QLabel(str(i + 1) + "-" + Str.GetStr(Str.NotDownload))
                    item.setToolTip(Str.GetStr(Str.NotDownload))
                else:
                    assert isinstance(epsInfo, DownloadEpsItem)
                    label = QLabel(str(i + 1) + "-" + epsInfo.epsTitle)
                    item.setToolTip(epsInfo.epsTitle)

                label.setAlignment(Qt.AlignCenter)
                font = QFont()
                font.setPointSize(11)
                font.setWeight(QFont.Weight.DemiBold)
                label.setFont(font)
                # label.setWordWrap(True)
                # label.setContentsMargins(20, 10, 20, 10)
                # if index in downloadIds:
                #     item.setBackground(QColor(18, 161, 130))
                # else:
                #     item.setBackground(QColor(0, 0, 0, 0))
                item.setSizeHint(label.sizeHint() + QSize(20, 20))
                item.index = i
                self.listWidget.setItemWidget(item, label)
        return
    # def LoadingPictureComplete(self, data, status):
    #     if status == Status.Ok:
    #         self.userIconData = data
    #         self.user_icon.SetPicture(data)

    def ClearTags(self):
        while 1:
            child = self.flowLayout.takeAt(0)
            if not child:
                break
            if child.widget():
                child.widget().setParent(None)
            del child
        return

    def AddTags(self, name):
        box = QPushButton(name)
        box.setCursor(Qt.PointingHandCursor)
        # box.setMinimumWidth(160)
        # self.allBox[text] = box
        box.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        box.customContextMenuRequested.connect(self.CopyClickTagsItem)
        box.clicked.connect(self.ClickTagsItem)
        self.flowLayout.addWidget(box)
        return

    def _SetRoundedCoverPixmap(self, rawPixmap: QtGui.QPixmap):
        self._rawCoverPixmap = rawPixmap
        if rawPixmap.isNull():
            self.picture.setPixmap(QPixmap())
            self._SetCoverEmptyState(True)
            return
        isDark = Setting.ThemeIndex.autoValue == 1
        radio = self.devicePixelRatio()
        maxW = max(120, min(self.picture.width(), self.picture.maximumWidth()) - 12)
        maxH = max(120, min(self.picture.height(), self.picture.maximumHeight()) - 12)
        scaled = rawPixmap.scaled(
            int(maxW * radio),
            int(maxH * radio),
            QtCore.Qt.KeepAspectRatio,
            Qt.SmoothTransformation,
        )
        scaled.setDevicePixelRatio(radio)
        w = max(1, int(round(scaled.width() / radio)))
        h = max(1, int(round(scaled.height() / radio)))
        rounded = QtGui.QPixmap(int(w * radio), int(h * radio))
        rounded.setDevicePixelRatio(radio)
        rounded.fill(Qt.transparent)
        painter = QtGui.QPainter(rounded)
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
        painter.setRenderHint(QtGui.QPainter.SmoothPixmapTransform, True)

        clipPath = QtGui.QPainterPath()
        clipPath.addRoundedRect(QtCore.QRectF(0, 0, w, h), 10.0, 10.0)
        painter.save()
        painter.setClipPath(clipPath)
        painter.drawPixmap(0, 0, scaled)
        painter.restore()

        # 紧贴封面真实边缘的 1px 细腻描边，避免留白黑边/白边
        borderColor = QColor(255, 255, 255, 32) if isDark else QColor(15, 23, 42, 26)
        painter.setPen(QtGui.QPen(borderColor, 1.0))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(QtCore.QRectF(0.5, 0.5, w - 1.0, h - 1.0), 9.5, 9.5)
        painter.end()

        self._SetCoverEmptyState(False)
        self.picture.setPixmap(rounded)

    def UpdatePicture(self, data, status):
        if status == Status.Ok:
            self.pictureData = data
            pic = QtGui.QPixmap()
            pic.loadFromData(data)
            self._SetRoundedCoverPixmap(pic)
            if Setting.CoverIsOpenWaifu.value:
                w, h, mat, _ = ToolUtil.GetPictureSize(self.pictureData)
                if max(w, h) <= Setting.CoverMaxNum.value:
                    model = ToolUtil.GetCoverScaleModel(Setting.CoverLookScale.value, mat)
                    self.AddConvertTask(self.path, self.pictureData, model, self.Waifu2xPictureBack)
        else:
            self._rawCoverPixmap = None
            self.picture.setPixmap(QPixmap())
            self._SetCoverEmptyState(True)
            self.picture.setText(Str.GetStr(Str.LoadingFail))
        return

    def Waifu2xPictureBack(self, data, waifuId, index, tick, modelIndex=0):
        if data:
            pic = QtGui.QPixmap()
            pic.loadFromData(data)
            self._SetRoundedCoverPixmap(pic)
        return

    def GetEpsBack(self, raw):
        st = raw["st"]
        if st == Status.Ok:
            self.UpdateEpsData()
            self.lastEpsId = -1
            self.LoadHistory()
            return
        else:
            QtOwner().CheckShowMsg(raw)
            # QtOwner().ShowError(Str.GetStr(Str.ChapterLoadFail) + ", {}".format(Str.GetStr(st)))
        return

    def UpdateEpsData(self):
        self.epsListWidget.clear()
        info = BookMgr().GetBook(self.bookId)
        if not info:
            return
        assert isinstance(info, BookInfo)
        self.startRead.setEnabled(True)
        # downloadIds = QtOwner().owner.downloadForm.GetDownloadCompleteEpsId(self.bookId)
        for index in sorted(info.pageInfo.epsInfo.keys()):
            epsInfo = info.pageInfo.epsInfo.get(index)
            label = QLabel(epsInfo.title)
            label.setAlignment(Qt.AlignCenter)
            font = QFont()
            font.setPointSize(11)
            font.setWeight(QFont.Weight.DemiBold)
            label.setFont(font)
            # label.setWordWrap(True)
            # label.setContentsMargins(20, 10, 20, 10)
            item = QListWidgetItem(self.epsListWidget)
            # if index in downloadIds:
            #     item.setBackground(QColor(18, 161, 130))
            # else:
            #     item.setBackground(QColor(0, 0, 0, 0))
            item.setSizeHint(label.sizeHint() + QSize(20, 20))
            item.setToolTip(epsInfo.title)
            item.index = index
            self.epsListWidget.setItemWidget(item, label)

        return

    # def ChageMaxNum(self):
    #     maxHeight = self.epsListWidget.verticalScrollBar().maximum()
    #     print(maxHeight)
    #     self.epsListWidget.setMinimumHeight(maxHeight)

    def AddDownload(self):
        QtOwner().OpenEpsInfo(self.bookId)
        return

    def AddLike(self):
        if not self.bookId or self._likeLoading:
            return
        if self.isLike:
            QtOwner().ShowMsg(Str.GetStr(Str.AlreadyLiked))
            return
        self._likeLoading = True
        QtOwner().ShowLoading()
        self.AddHttpTask(req.LikeReq2(self.bookId), self.AddLikeBack, str(self.bookId))

    def AddLikeBack(self, raw, bookId):
        QtOwner().CloseLoading()
        self._likeLoading = False
        if str(bookId) != str(self.bookId):
            return
        st = raw.get("st")
        if st == Status.Ok:
            self.isLike = True
            self._likedBookIds.add(str(bookId))
            info = BookMgr().GetBook(self.bookId)
            if info:
                info.baseInfo.isLiked = True
                rawLikes = str(getattr(info.baseInfo, "likes", "") or "").strip()
                if rawLikes.isdigit():
                    info.baseInfo.likes = str(int(rawLikes) + 1)
                    self.likeLabel.setText("{}".format(info.baseInfo.likes))
            self.UpdateFavoriteIcon()
            msg = raw.get("message")
            QtOwner().ShowMsg(msg if msg else Str.GetStr(Str.LikeSuc))
        else:
            if raw.get("errorMsg"):
                QtOwner().CheckShowMsg(raw)
            elif raw.get("message"):
                QtOwner().ShowError(raw["message"])
            else:
                QtOwner().CheckShowMsg(raw)

    def _FetchSerTrackState(self, bookId):
        bookId = str(bookId or "").strip()
        if not bookId:
            return
        self.AddHttpTask(req.GetAlbumSerTrackReq2(bookId), self._GetSerTrackBack, bookId)

    def _GetSerTrackBack(self, raw, bookId):
        if str(bookId) != str(self.bookId):
            return
        if raw.get("st") == Status.Ok:
            trackInfo = raw.get("trackInfo") or {}
            self.isTracked = bool(trackInfo.get("tracked"))
            self.UpdateFavoriteIcon()

    def ToggleSerTrack(self):
        if not self.bookId or self._trackLoading:
            return
        if not (QtOwner().user.isLogin or config.LoginUserName):
            QtOwner().ShowError(Str.GetStr(Str.NotLogin))
            return
        self._trackLoading = True
        QtOwner().ShowLoading()
        self.AddHttpTask(req.ToggleAlbumSerTrackReq2(self.bookId), self._ToggleSerTrackBack, str(self.bookId))

    def _ToggleSerTrackBack(self, raw, bookId):
        QtOwner().CloseLoading()
        self._trackLoading = False
        if str(bookId) != str(self.bookId):
            return
        if raw.get("st") == Status.Ok:
            self.isTracked = not self.isTracked
            self.UpdateFavoriteIcon()
            self._FetchSerTrackState(bookId)
            owner = QtOwner().owner if getattr(QtOwner(), "_owner", None) else None
            favView = getattr(owner, "favoriteView", None) if owner is not None else None
            if favView is not None and hasattr(favView, "trackedComicsWidget"):
                favView.trackedComicsWidget.MarkDirty()
            msg = raw.get("message")
            QtOwner().ShowMsg(msg if msg else (Str.GetStr(Str.SerTrackUpdated) or "追更状态已更新"))
        else:
            QtOwner().CheckShowMsg(raw)

    def AddFavorite(self):
        if not config.LoginUserName:
            QtOwner().ShowError(Str.GetStr(Str.NotLogin))
            return
        QtOwner().ShowLoading()
        self.AddHttpTask(req.AddAndDelFavoritesReq2(self.bookId), self.AddFavoriteBack)

    @staticmethod
    def _GetBookCachePaths(bookId):
        cacheRoot = Setting.GetCachePath()
        bid = str(bookId)
        imgPath = os.path.join(cacheRoot, "book_new", bid)
        waifuPath = os.path.join(cacheRoot, "waifu2x", "book_new", bid)
        legacyImgPath = os.path.join(cacheRoot, "book", bid)
        legacyWaifuPath = os.path.join(cacheRoot, "waifu2x", "book", bid)
        return imgPath, waifuPath, legacyImgPath, legacyWaifuPath

    def ClearCache(self):
        if not self.bookId:
            return
        imgPath, waifuPath, legacyImgPath, legacyWaifuPath = self._GetBookCachePaths(self.bookId)
        from component.dialog.bika_message_dialog import BikaMessageDialog
        if BikaMessageDialog.Confirm(self, Str.GetStr(Str.ClearCache), Str.GetStr(Str.ConfirmClearBookCache).format(imgPath, waifuPath)):
            if Setting.SavePath.value:
                allPaths = [imgPath, waifuPath, legacyImgPath, legacyWaifuPath]
                for cacheDir in allPaths:
                    if os.path.isdir(cacheDir):
                        shutil.rmtree(cacheDir, True)
                TaskCache().RemoveCacheDiskByPrefixes(allPaths)
            TaskCache().ClearMemData(self.bookId)
        self.UpdateFavoriteIcon()

    def DelFavoriteBack(self, raw):
        if not config.LoginUserName:
            QtOwner().ShowError(Str.GetStr(Str.NotLogin))
            return
        st = raw["st"]
        if st == Status.Ok:
            self.isFavorite = False
            self.UpdateFavoriteIcon()
            QtOwner().CheckShowMsg(raw)
        else:
            QtOwner().CheckShowMsg(raw)

    def AddFavoriteBack(self, raw):
        QtOwner().CloseLoading()
        st = raw["st"]
        if st == Status.Ok:
            self.isFavorite = not self.isFavorite
            self.UpdateFavoriteIcon()
            if self.isFavorite:
                QtOwner().OpenFavoriteFold(self.bookId)
        QtOwner().CheckShowMsg(raw)

    def AddLocalFavorite(self):
        if QtOwner().localFavoriteView.IsHave(self.bookId):
            QtOwner().localFavoriteView.DelFavorites(self.bookId)
            QtOwner().ShowMsg(Str.GetStr(Str.DelFavoriteSuc))
            self.UpdateFavoriteIcon()
        else:
            bookInfo = BookMgr().GetBook(self.bookId)
            if bookInfo:
                QtOwner().localFavoriteView.AddFavorites(bookInfo)
                QtOwner().ShowMsg(Str.GetStr(Str.AddFavoriteSuc))
                self.UpdateFavoriteIcon()
                QtOwner().OpenLocalFavoriteFold(self.bookId)

    def OpenComment(self):
        QtOwner().OpenComment(self.bookId)

    def OpenReadImg(self, modelIndex):
        index = modelIndex.row()
        item = self.epsListWidget.item(index)
        if not item:
            return
        book = BookMgr().GetBook(self.bookId)
        if not book:
            return
        self.OpenReadIndex(item.index)

    def OpenReadImg2(self, modelIndex):
        index = modelIndex.row()
        item = self.listWidget.item(index)
        if not item:
            return
        if not QtOwner().downloadView.IsDownloadEpsId(self.bookId, item.index):
            QtOwner().ShowError(Str.GetStr(Str.NotDownload))
            return
        self.OpenReadIndex(index, isOffline=True)

    def OpenReadIndex(self, epsId, pageIndex=-1, isOffline=False):
        QtOwner().OpenReadView(self.bookId, epsId, pageIndex=pageIndex, isOffline=isOffline)
        # self.stackedWidget.setCurrentIndex(1)

    def StartRead(self):
        if self.lastEpsId >= 0:
            self.OpenReadIndex(self.lastEpsId, self.lastIndex)
        else:
            self.OpenReadIndex(0)
        return

    def StartRead2(self):
        if self.lastEpsId >= 0:
            if not QtOwner().downloadView.IsDownloadEpsId(self.bookId, self.lastEpsId):
                QtOwner().ShowError(Str.GetStr(Str.NotDownload))
                return
            self.OpenReadIndex(self.lastEpsId, self.lastIndex, isOffline=True)
        else:
            if not QtOwner().downloadView.IsDownloadEpsId(self.bookId, 0):
                QtOwner().ShowError(Str.GetStr(Str.NotDownload))
                return
            self.OpenReadIndex(0, isOffline=True)
        return

    def LoadHistory(self):
        info = QtOwner().historyView.GetHistory(self.bookId)
        if not info:
            self.startRead.setText(Str.GetStr(Str.LookFirst))
            self.readOffline.setText(Str.GetStr(Str.LookFirst))
            return
        if self.lastEpsId == info.epsId:
            self.lastIndex = info.picIndex
            self.startRead.setText(Str.GetStr(Str.LastLook) + str(self.lastEpsId + 1) + Str.GetStr(Str.Chapter) + str(info.picIndex + 1) + Str.GetStr(Str.Page))
            self.readOffline.setText(Str.GetStr(Str.LastLook) + str(self.lastEpsId + 1) + Str.GetStr(Str.Chapter) + str(
                info.picIndex + 1) + Str.GetStr(Str.Page))
            return
        item = self.epsListWidget.item(info.epsId)
        if not item:
            return
        item.setBackground(QColor(238, 162, 164))
        self.lastEpsId = info.epsId
        self.lastIndex = info.picIndex
        self.startRead.setText(Str.GetStr(Str.LastLook) + str(self.lastEpsId + 1) + Str.GetStr(Str.Chapter) + str(info.picIndex + 1) + Str.GetStr(Str.Page))
        self.readOffline.setText(Str.GetStr(Str.LastLook) + str(self.lastEpsId + 1) + Str.GetStr(Str.Chapter) + str(info.picIndex + 1) + Str.GetStr(Str.Page))

    def ClickAutorItem(self, modelIndex):
        index = modelIndex.row()
        item = self.autorList.item(index)
        if not item:
            return
        widget = self.autorList.itemWidget(item)
        text = widget.text()
        QtOwner().OpenSearch2Author(text)
        return

    @staticmethod
    def _ExtractTagName(rawText: str) -> str:
        text = str(rawText or "").strip()
        if not text:
            return ""
        texts = text.split("#", 2)
        if len(texts) > 1:
            return texts[1].strip()
        return texts[0].strip()

    def ClickTagsItem(self):
        text = self.sender().text()
        newText = self._ExtractTagName(text)
        QtOwner().OpenSearch2(newText)
        return

    def ToggleCloudFavoriteTag(self, tag: str):
        tag = str(tag or "").strip()
        if not tag:
            return
        if not (getattr(QtOwner().user, "isLogin", False) or config.LoginUserName):
            QtOwner().ShowError(Str.GetStr(Str.NotLogin))
            return
        isFav = QtOwner().user.HasFavoriteTag(tag)
        opType = "remove" if isFav else "add"
        QtOwner().ShowLoading()
        self.AddHttpTask(
            req.UpdateFavoriteTagsReq2([tag], opType=opType),
            self.ToggleCloudFavoriteTagBack,
            (opType, tag),
        )

    def ToggleCloudFavoriteTagBack(self, raw, meta):
        QtOwner().CloseLoading()
        opType, tag = meta
        if raw.get("st") == Status.Ok:
            if opType == "add":
                QtOwner().user.AddFavoriteTagsCache([tag])
            else:
                QtOwner().user.RemoveFavoriteTagsCache([tag])
            owner = QtOwner().owner
            if owner is not None:
                favView = getattr(owner, "favoriteView", None)
                if favView is not None and hasattr(favView, "tagFavoriteWidget"):
                    favView.tagFavoriteWidget.SyncFromUserCache()
                catView = getattr(owner, "categoryView", None)
                if catView is not None and hasattr(catView, "SyncFavoriteTagsFromCache"):
                    catView.SyncFavoriteTagsFromCache()
            msg = raw.get("message")
            QtOwner().ShowMsg(
                msg if msg else (Str.GetStr(Str.AddFavoriteSuc) if opType == "add" else Str.GetStr(Str.DelFavoriteSuc))
            )
        else:
            QtOwner().CheckShowMsg(raw)

    def _ShowTagContextMenu(self, rawText: str, isAuthor: bool = False):
        tag = rawText.strip() if isAuthor else self._ExtractTagName(rawText)
        if not tag:
            return
        menu = QMenu(self)
        copyAction = menu.addAction(Str.GetStr(Str.Copy) or "复制")
        searchAction = menu.addAction(Str.GetStr(Str.Search) or "搜索")
        favAction = None
        if getattr(QtOwner().user, "isLogin", False) or config.LoginUserName:
            menu.addSeparator()
            isFav = QtOwner().user.HasFavoriteTag(tag)
            favAction = menu.addAction(
                (Str.GetStr(Str.RemoveTagFavorite) or "取消云端标签收藏")
                if isFav
                else (Str.GetStr(Str.AddTagFavorite) or "收藏标签到云端")
            )
        chosen = menu.exec(QCursor.pos())
        if chosen == copyAction:
            QtOwner().CopyText(rawText)
        elif chosen == searchAction:
            if isAuthor:
                QtOwner().OpenSearch2Author(tag)
            else:
                QtOwner().OpenSearch2(tag)
        elif favAction is not None and chosen == favAction:
            self.ToggleCloudFavoriteTag(tag)

    def CopyClickTagsItem(self):
        sender = self.sender()
        if sender is None:
            return
        self._ShowTagContextMenu(sender.text(), isAuthor=False)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.MouseButtonPress:
            if event.button() == Qt.LeftButton:
                if obj == self.picture:
                    if self.pictureData:
                        QtOwner().OpenWaifu2xTool(self.pictureData)
                # elif obj == self.user_name:
                #     QtOwner().owner.searchForm.SearchCreator(self.user_name.text())
                return True
            else:
                return False
        else:
            return super(self.__class__, self).eventFilter(obj, event)

    def keyPressEvent(self, ev):
        key = ev.key()
        if Qt.Key_Escape == key:
            self.close()
        return super(self.__class__, self).keyPressEvent(ev)

    # def CopyClickCategoriesItem(self, pos):
    #     index = self.categoriesList.indexAt(pos)
    #     item = self.categoriesList.itemFromIndex(index)
    #     if index.isValid() and item:
    #         text = item.text()
    #         QtOwner().CopyText(text)

    def CopyClickAutorItem(self, pos):
        index = self.autorList.indexAt(pos)
        item = self.autorList.itemFromIndex(index)
        if index.isValid() and item:
            widget = self.autorList.itemWidget(item)
            text = widget.text()
            self._ShowTagContextMenu(text, isAuthor=True)

    def ShowMenu(self):
        if not self.bookName:
            return
        if not self.bookId:
            return
        toolMenu = QMenu(self.uploadButton)
        toolMenu.clear()
        title = self.bookName
        if not title:
            return
        nasDict = QtOwner().owner.nasView.nasDict
        action = toolMenu.addAction(Str.GetStr(Str.NetNas))
        action.setEnabled(False)

        if not nasDict:
            action = toolMenu.addAction(Str.GetStr(Str.CvSpace))
            action.setEnabled(False)
        else:
            for k, v in nasDict.items():
                action = toolMenu.addAction(v.showTitle)
                if QtOwner().nasView.IsInUpload(k, self.bookId):
                    action.setEnabled(False)
                action.triggered.connect(partial(self.NasUploadHandler, k, self.bookId))
        toolMenu.exec(QCursor().pos())

    def NasUploadHandler(self, nasId, bookId):
        QtOwner().nasView.AddNasUpload(nasId, bookId)
        return
