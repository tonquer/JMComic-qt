from functools import partial

from PySide6.QtCore import Qt
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QMenu

from component.layout.flow_layout import FlowLayout
from component.list.comic_list_widget import ComicListWidget
from component.scroll_area.smooth_scroll_area import SmoothScrollArea
from config import config
from config.setting import Setting
from interface.ui_category import Ui_Category
from qt_owner import QtOwner
from server import req, Status, Log
from task.qt_task import QtTaskBase
from tools.book import Category
from tools.jm_parser import JmParser
from tools.str import Str


class CategoryView(QWidget, Ui_Category, QtTaskBase):
    def __init__(self, parent=None):
        QWidget.__init__(self, parent)
        Ui_Category.__init__(self)
        QtTaskBase.__init__(self)
        self.setupUi(self)
        self.isInit = False
        self.isInitNew = False
        # self.bookWidgetList = []
        self.newIndex = 1
        self.indexCategory = {}
        self.tabWidget.currentChanged.connect(self.SwitchTab)
        self.jumpPage.clicked.connect(self._JumpPage)
        self.sortCombox.currentIndexChanged.connect(self.SwitchSort)
        self.sortList = ["mr", "mv", "mv_m", "mv_w", "mv_t", "mp", "tf"]
        self.allIndexWidget = {}
        self.subCategoryIndex = 0
        self.subBox.currentIndexChanged.connect(self.SwitchSubTab)
        self.hotTags = []
        self.hotTagWidget = None
        self.hotTagLayout = None
        self.favoriteTags = []
        self.favoriteTagsLoaded = False
        self.favoriteTagWidget = None
        self.favoriteTagLayout = None

    def _IsUserLoggedIn(self):
        return bool(getattr(QtOwner().user, "isLogin", False) or config.LoginUserName)

    def SwitchCurrent(self, **kwargs):
        refresh = kwargs.get("refresh")
        if refresh and not self.isInit:
            self.Init()
        else:
            if self._IsUserLoggedIn() and not self.favoriteTagsLoaded:
                self.LoadFavoriteTags()
            else:
                self.SyncFavoriteTagsFromCache()
            # 由于会出现列表图片错位问题，暂时只能切换tab解决
            index = self.tabWidget.currentIndex()
            self.tabWidget.setCurrentIndex(0)
            self.tabWidget.setCurrentIndex(index)
        pass

    def Init(self):
        QtOwner().ShowLoading()
        self.AddHttpTask(req.GetHotTagsReq2(), self.InitHotTagsBack)
        self.AddHttpTask(req.GetCategoryReq2(), self.InitBack)
        if self._IsUserLoggedIn():
            self.LoadFavoriteTags()

    def LoadFavoriteTags(self):
        if not self._IsUserLoggedIn():
            self.ClearFavoriteTags()
            return
        self.AddHttpTask(req.GetFavoriteTagsReq2(), self.InitFavoriteTagsBack)

    def InitFavoriteTagsBack(self, raw):
        try:
            if raw.get("st") == Status.Ok:
                self.favoriteTagsLoaded = True
                tags = JmParser.NormalizeFavoriteTags(raw.get("tags") or [])
                QtOwner().user.SetFavoriteTags(tags)
                self.favoriteTags = tags
                self.UpdateFavoriteTags()
        except Exception as es:
            Log.Error(es)

    def SyncFavoriteTagsFromCache(self):
        if not self._IsUserLoggedIn():
            self.ClearFavoriteTags()
            return
        self.favoriteTags = list(getattr(QtOwner().user, "favoriteTags", []) or [])
        self.UpdateFavoriteTags()

    def ClearFavoriteTags(self):
        self.favoriteTags = []
        self.favoriteTagsLoaded = False
        self.UpdateFavoriteTags()

    def RefreshTheme(self):
        self.UpdateFavoriteTags()

    def _ShowTagMenu(self, tag: str, _pos):
        tag = str(tag or "").strip()
        if not tag:
            return
        menu = QMenu(self)
        searchAct = menu.addAction(Str.GetStr(Str.Search) or "搜索")
        copyAct = menu.addAction(Str.GetStr(Str.Copy) or "复制")
        favAct = None
        isFav = QtOwner().user.HasFavoriteTag(tag)
        if self._IsUserLoggedIn():
            menu.addSeparator()
            favAct = menu.addAction(
                (Str.GetStr(Str.RemoveTagFavorite) or "取消云端标签收藏")
                if isFav
                else (Str.GetStr(Str.AddTagFavorite) or "收藏标签到云端")
            )
        chosen = menu.exec(QCursor.pos())
        if chosen == searchAct:
            self.SearchTitle(tag)
        elif chosen == copyAct:
            QtOwner().CopyText(tag)
        elif favAct is not None and chosen == favAct:
            opType = "remove" if isFav else "add"
            QtOwner().ShowLoading()
            self.AddHttpTask(
                req.UpdateFavoriteTagsReq2([tag], opType=opType),
                self._ToggleFavoriteTagBack,
                (opType, tag),
            )

    def _ToggleFavoriteTagBack(self, raw, meta):
        QtOwner().CloseLoading()
        opType, tag = meta
        if raw.get("st") == Status.Ok:
            if opType == "add":
                QtOwner().user.AddFavoriteTagsCache([tag])
            else:
                QtOwner().user.RemoveFavoriteTagsCache([tag])
            self.SyncFavoriteTagsFromCache()
            owner = QtOwner().owner
            favView = getattr(owner, "favoriteView", None) if owner is not None else None
            if favView is not None and hasattr(favView, "tagFavoriteWidget"):
                favView.tagFavoriteWidget.SyncFromUserCache()
            msg = raw.get("message")
            QtOwner().ShowMsg(
                msg if msg else (Str.GetStr(Str.AddFavoriteSuc) if opType == "add" else Str.GetStr(Str.DelFavoriteSuc))
            )
        else:
            QtOwner().CheckShowMsg(raw)

    def UpdateFavoriteTags(self):
        if self.favoriteTagWidget is None or self.favoriteTagLayout is None:
            return
        while self.favoriteTagLayout.count():
            child = self.favoriteTagLayout.takeAt(0)
            if child and child.widget():
                child.widget().deleteLater()
        if not self._IsUserLoggedIn() or not self.favoriteTags:
            self.favoriteTagWidget.setVisible(False)
            return
        primary = QtOwner().GetThemeColorList(0)
        softBg = QtOwner().GetThemeColorList(1)
        tagBorder = "rgba(255, 138, 31, 0.35)" if Setting.ThemeColorIndex.value == 0 else "rgba(244, 91, 147, 0.35)"
        chipStyle = (
            f"QPushButton {{ background-color: {softBg}; color: {primary}; "
            f"border: 1px solid {tagBorder}; border-radius: 13px; padding: 4px 12px; }}"
            f"QPushButton:hover {{ background-color: {primary}; color: #FFFFFF; border-color: {primary}; }}"
        )
        for item in self.favoriteTags:
            tag = item.get("tag", "")
            updatedAt = item.get("updated_at", "")
            if not tag:
                continue
            box = QPushButton(f"# {tag}")
            box.setCursor(Qt.PointingHandCursor)
            box.setStyleSheet(chipStyle)
            box.setToolTip(f"#{tag}\n更新于：{updatedAt}" if updatedAt else f"#{tag}")
            box.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            box.customContextMenuRequested.connect(partial(self._ShowTagMenu, tag))
            box.clicked.connect(partial(self.SearchTitle, tag))
            self.favoriteTagLayout.addWidget(box)
        self.favoriteTagWidget.setVisible(True)

    def InitHotTagsBack(self, raw):
        try:
            QtOwner().CloseLoading()
            st = raw["st"]
            if st == Status.Ok:
                tags = raw.get("tags") or []
                self.hotTags = [str(tag).strip() for tag in tags if tag and str(tag).strip()]
                self.UpdateHotTags()
            else:
                QtOwner().CheckShowMsg(raw)
        except Exception as es:
            Log.Error(es)

    def UpdateHotTags(self):
        if self.hotTagWidget is None or self.hotTagLayout is None:
            return
        while self.hotTagLayout.count():
            child = self.hotTagLayout.takeAt(0)
            if child and child.widget():
                child.widget().deleteLater()
        if not self.hotTags:
            self.hotTagWidget.setVisible(False)
            return
        for tag in self.hotTags:
            box = QPushButton(tag)
            box.setCursor(Qt.PointingHandCursor)
            box.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            box.customContextMenuRequested.connect(partial(self._ShowTagMenu, tag))
            box.clicked.connect(partial(self.SearchTitle, tag))
            box.setMinimumWidth(160)
            self.hotTagLayout.addWidget(box)
        self.hotTagWidget.setVisible(True)

    def InitBack(self, raw):
        try:
            QtOwner().CloseLoading()
            st = raw["st"]
            if st == Status.Ok:
                self.isInit = True
                categoryList = raw["categoryList"]
                categoryTitle = raw["categoryTitle"]
                self.AddTitleTab(categoryTitle)
                for category in categoryList:
                    assert isinstance(category, Category)
                    self.indexCategory[self.newIndex] = category
                    self.AddTab(category)
                    self.newIndex += 1
                self.tabWidget.setCurrentIndex(0)

            else:
                QtOwner().CheckShowMsg(raw)
        except Exception as es:
            Log.Error(es)
            self.isInit = False

    def AddTitleTab(self, categoryTitle):
        scroll = SmoothScrollArea()
        scroll.setWidgetResizable(True)
        tab = QWidget()
        verticalLayout = QVBoxLayout(tab)

        self.hotTagWidget = QWidget(tab)
        hotVLayout = QVBoxLayout(self.hotTagWidget)
        hotVLayout.setContentsMargins(0, 0, 0, 0)
        hotVLayout.addWidget(QLabel(Str.GetStr(Str.HotTags)))
        self.hotTagLayout = FlowLayout()
        hotVLayout.addLayout(self.hotTagLayout)
        self.hotTagWidget.setVisible(False)
        verticalLayout.addWidget(self.hotTagWidget)

        self.favoriteTagWidget = QWidget(tab)
        favVLayout = QVBoxLayout(self.favoriteTagWidget)
        favVLayout.setContentsMargins(0, 4, 0, 4)
        favHeader = QHBoxLayout()
        favHeader.setContentsMargins(0, 0, 0, 0)
        favHeader.addWidget(QLabel(Str.GetStr(Str.CloudTagFavorite) or "云端标签收藏"))
        favHeader.addStretch(1)
        self.manageFavTagButton = QPushButton(Str.GetStr(Str.ManageTags) or "管理标签", self.favoriteTagWidget)
        self.manageFavTagButton.setCursor(Qt.PointingHandCursor)
        self.manageFavTagButton.clicked.connect(lambda: QtOwner().OpenFavoriteTags())
        favHeader.addWidget(self.manageFavTagButton)
        favVLayout.addLayout(favHeader)
        self.favoriteTagLayout = FlowLayout()
        favVLayout.addLayout(self.favoriteTagLayout)
        self.favoriteTagWidget.setVisible(False)
        verticalLayout.addWidget(self.favoriteTagWidget)

        for title, contentList in categoryTitle.items():
            verticalLayout.addWidget(QLabel(title))
            layout = FlowLayout()
            for text in contentList:
                box = QPushButton(text)
                box.setCursor(Qt.PointingHandCursor)
                box.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                box.customContextMenuRequested.connect(partial(self._ShowTagMenu, text))
                box.clicked.connect(partial(self.SearchTitle, text))
                box.setMinimumWidth(160)
                layout.addWidget(box)
            verticalLayout.addLayout(layout)
        self.UpdateHotTags()
        self.UpdateFavoriteTags()
        scroll.setWidget(tab)
        self.tabWidget.addTab(scroll, Str.GetStr(Str.Classify))
        return

    def SearchTitle(self, text):
        QtOwner().OpenSearch(text)

    def UpdateSubBox(self, index):
        category = self.indexCategory.get(index)
        if not category:
            self.subBox.setVisible(False)
            return
        assert isinstance(category, Category)
        if not category.sub_categories:
            self.subBox.setVisible(False)
            return
        self.subBox.setVisible(True)
        self.subBox.currentIndexChanged.disconnect()
        self.subBox.clear()
        allSub = [Category(Str.GetStr(Str.All))]
        allSub.extend(category.sub_categories)
        for v in allSub:
            self.subBox.addItem(v.name)
        self.subBox.currentIndexChanged.connect(self.SwitchSubTab)

    def AddTab(self, category):
        assert isinstance(category, Category)
        tab = QWidget()
        verticalLayout = QVBoxLayout(tab)
        newListWidget = ComicListWidget(tab)
        newListWidget.LoadCallBack = self.LoadNextPage
        tab.bookWidget = newListWidget
        verticalLayout.addWidget(newListWidget)
        # self.bookWidgetList.append(newListWidget)
        self.allIndexWidget[self.tabWidget.count()] = newListWidget
        self.tabWidget.addTab(tab, category.name)

    def SwitchSort(self):
        self.SwitchTab(self.tabWidget.currentIndex(), isForce=True, isChangeSub=False)

    def SwitchSubTab(self, subIndex, page=1, isForce=True):
        index = self.tabWidget.currentIndex()
        bookWidget = self.allIndexWidget.get(index)
        if not isinstance(bookWidget, ComicListWidget):
            return
        category = self.indexCategory.get(index)
        if not category:
            return
        assert isinstance(category, Category)
        self.spinBox.setMaximum(bookWidget.pages)
        self.spinBox.setValue(page)
        self.label.setText(bookWidget.GetPageStr())

        if bookWidget.count() > 0 and not isForce:
            return

        QtOwner().ShowLoading()
        bookWidget.clear()
        sortId = self.sortList[self.sortCombox.currentIndex()]
        self.AddHttpTask(req.GetSearchCategoryReq2(self.GetSlug(), page=page, sort=sortId), self._SearchCategoryBack, (page, index))
        pass

    def GetSlug(self):
        index = self.tabWidget.currentIndex()
        category = self.indexCategory.get(index)
        if not category:
            return ""
        assert isinstance(category, Category)
        subIndex = self.subBox.currentIndex()
        if not subIndex:
            return category.slug
        if category.sub_categories and subIndex <= len(category.sub_categories):
            subCategory = category.sub_categories[subIndex - 1]
            if subCategory.slug:
                slug = category.slug + "_" + subCategory.slug
            else:
                slug = category.slug
            return slug
        else:
            return category.slug

    def SwitchTab(self, index, page=1, isForce=False, isChangeSub=True):
        if isChangeSub:
            self.UpdateSubBox(index)
        if index == 0:
            self.subCategoryIndex = 0
            self.spinBox.setVisible(False)
            self.label.setVisible(False)
            self.jumpPage.setVisible(False)
            self.sortCombox.setVisible(False)
            return
        else:
            self.spinBox.setVisible(True)
            self.label.setVisible(True)
            self.jumpPage.setVisible(True)
            self.sortCombox.setVisible(True)
        bookWidget = self.allIndexWidget.get(index)
        if not isinstance(bookWidget, ComicListWidget):
            return
        category = self.indexCategory.get(index)
        if not category:
            return
        assert isinstance(category, Category)
        self.spinBox.setMaximum(bookWidget.pages)
        self.spinBox.setValue(page)
        self.label.setText(bookWidget.GetPageStr())

        if bookWidget.count() > 0 and not isForce:
            return

        QtOwner().ShowLoading()
        bookWidget.clear()
        sortId = self.sortList[self.sortCombox.currentIndex()]
        self.AddHttpTask(req.GetSearchCategoryReq2(self.GetSlug(), page=page, sort=sortId), self._SearchCategoryBack, (page, index))

    def _JumpPage(self):
        index = self.tabWidget.currentIndex()
        w = self.tabWidget.widget(index)
        index = self.tabWidget.currentIndex()
        bookWidget = self.allIndexWidget.get(index)
        if not isinstance(bookWidget, ComicListWidget):
            return
        category = self.indexCategory.get(index)
        if not category:
            return
        page = int(self.spinBox.text())
        if page > bookWidget.pages:
            return
        self.SwitchTab(index, page, True, False)

    def _SearchCategoryBack(self, raw, v):
        page, index = v
        QtOwner().CloseLoading()
        bookWidget = self.allIndexWidget.get(index)
        # w = self.tabWidget.widget(index)
        # bookWidget = getattr(w, "bookWidget", "")
        assert isinstance(bookWidget, ComicListWidget)
        bookWidget.UpdateState()

        if raw["st"] == Status.Ok:
            bookList = raw["bookList"]
            total = raw["total"]
            if page == 1:
                maxPages = (total - 1) // max(1, len(bookList)) + 1
                bookWidget.UpdateMaxPage(maxPages)
                self.spinBox.setMaximum(maxPages)
            bookWidget.UpdatePage(page, bookWidget.pages)
            self.label.setText(bookWidget.GetPageStr())
            for v in bookList:
                bookWidget.AddBookItemByBook(v)
        else:
            QtOwner().CheckShowMsg(raw)

    def LoadNextPage(self):
        index = self.tabWidget.currentIndex()
        w = self.tabWidget.widget(index)
        bookWidget = self.allIndexWidget.get(index)
        if not isinstance(bookWidget, ComicListWidget):
            return
        QtOwner().ShowLoading()
        category = self.indexCategory.get(index)
        assert isinstance(category, Category)
        sortId = self.sortList[self.sortCombox.currentIndex()]
        self.AddHttpTask(req.GetSearchCategoryReq2(self.GetSlug(), bookWidget.page + 1, sortId), self._SearchCategoryBack, (bookWidget.page + 1, index))
        return