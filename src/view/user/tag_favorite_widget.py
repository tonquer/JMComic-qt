from functools import partial

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from component.layout.flow_layout import FlowLayout
from component.scroll_area.smooth_scroll_area import SmoothScrollArea
from config import config
from config.setting import Setting
from qt_owner import QtOwner
from server import Log, Status, req
from task.qt_task import QtTaskBase
from tools.jm_parser import JmParser
from tools.str import Str


class TagFavoriteWidget(QWidget, QtTaskBase):
    """云端标签收藏管理组件（对接 GET /tags_favorite 与 POST /tags_favorite_update）。"""

    MAX_FAVORITE_TAGS = 50
    tagsUpdated = Signal()

    def __init__(self, parent=None):
        QWidget.__init__(self, parent)
        QtTaskBase.__init__(self)
        self.setObjectName("tagFavoriteWidget")
        self._tags = []             # [{"tag": str, "updated_at": str}]
        self._loaded = False
        self._loading = False
        self._updating = False
        self._editMode = False
        self._selectedTags = set()
        self._SetupUi()
        self.RefreshTheme()

    def _SetupUi(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(10)

        # 顶部工具栏
        topBar = QHBoxLayout()
        topBar.setSpacing(8)
        self.countLabel = QLabel("", self)
        boldFont = self.countLabel.font()
        boldFont.setBold(True)
        self.countLabel.setFont(boldFont)
        topBar.addWidget(self.countLabel)

        self.tagInput = QLineEdit(self)
        self.tagInput.setPlaceholderText("输入要收藏的标签...")
        self.tagInput.setMinimumHeight(32)
        self.tagInput.setMaximumWidth(240)
        self.tagInput.returnPressed.connect(self.AddTagFromInput)
        topBar.addWidget(self.tagInput)

        self.addButton = QPushButton(Str.GetStr(Str.Favorite) or "收藏", self)
        self.addButton.setProperty("variant", "primary")
        self.addButton.setCursor(Qt.PointingHandCursor)
        self.addButton.setFixedHeight(32)
        self.addButton.clicked.connect(self.AddTagFromInput)
        topBar.addWidget(self.addButton)

        topBar.addStretch(1)

        self.refreshButton = QPushButton(Str.GetStr(Str.SubCommentRefresh) or "刷新", self)
        self.refreshButton.setCursor(Qt.PointingHandCursor)
        self.refreshButton.setFixedHeight(32)
        self.refreshButton.clicked.connect(lambda: self.LoadTags(force=True))
        topBar.addWidget(self.refreshButton)

        self.manageButton = QPushButton(Str.GetStr(Str.ManageTags) or "管理标签", self)
        self.manageButton.setCursor(Qt.PointingHandCursor)
        self.manageButton.setFixedHeight(32)
        self.manageButton.clicked.connect(self.ToggleEditMode)
        topBar.addWidget(self.manageButton)

        self.blockSettingButton = QPushButton(Str.GetStr(Str.CloudTagBlockTab) or "云端标签屏蔽", self)
        self.blockSettingButton.setCursor(Qt.PointingHandCursor)
        self.blockSettingButton.setFixedHeight(32)
        self.blockSettingButton.clicked.connect(self._OpenCloudTagBlock)
        topBar.addWidget(self.blockSettingButton)
        root.addLayout(topBar)

        # 批量管理条（仅在管理模式下显示）
        self.editBarWidget = QWidget(self)
        editBar = QHBoxLayout(self.editBarWidget)
        editBar.setContentsMargins(10, 6, 10, 6)
        editBar.setSpacing(8)
        self.selectedLabel = QLabel("", self.editBarWidget)
        editBar.addWidget(self.selectedLabel, 1)

        self.selectAllButton = QPushButton("全选", self.editBarWidget)
        self.selectAllButton.setCursor(Qt.PointingHandCursor)
        self.selectAllButton.setFixedHeight(28)
        self.selectAllButton.clicked.connect(self.ToggleSelectAll)
        editBar.addWidget(self.selectAllButton)

        self.deleteSelectedButton = QPushButton(Str.GetStr(Str.Delete) or "删除", self.editBarWidget)
        self.deleteSelectedButton.setProperty("variant", "danger")
        self.deleteSelectedButton.setCursor(Qt.PointingHandCursor)
        self.deleteSelectedButton.setFixedHeight(28)
        self.deleteSelectedButton.clicked.connect(self.DeleteSelectedTags)
        editBar.addWidget(self.deleteSelectedButton)

        self.cancelEditButton = QPushButton(Str.GetStr(Str.Cancel) or "取消", self.editBarWidget)
        self.cancelEditButton.setCursor(Qt.PointingHandCursor)
        self.cancelEditButton.setFixedHeight(28)
        self.cancelEditButton.clicked.connect(self.ExitEditMode)
        editBar.addWidget(self.cancelEditButton)
        self.editBarWidget.setVisible(False)
        root.addWidget(self.editBarWidget)

        # 标签列表滚动容器
        self.scrollArea = SmoothScrollArea(self)
        self.scrollArea.setWidgetResizable(True)
        self.scrollArea.setFrameShape(QFrame.Shape.NoFrame)
        self.scrollContent = QWidget()
        scrollLayout = QVBoxLayout(self.scrollContent)
        scrollLayout.setContentsMargins(4, 4, 4, 8)
        scrollLayout.setSpacing(10)

        self.tagsHost = QWidget(self.scrollContent)
        self.tagsFlowLayout = FlowLayout(self.tagsHost)
        self.tagsFlowLayout.setContentsMargins(0, 0, 0, 0)
        self.tagsFlowLayout.setSpacing(8)
        scrollLayout.addWidget(self.tagsHost)

        # 空状态提示
        self.emptyWidget = QWidget(self.scrollContent)
        emptyLayout = QVBoxLayout(self.emptyWidget)
        emptyLayout.setContentsMargins(16, 48, 16, 48)
        emptyLayout.setSpacing(8)
        emptyLayout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.emptyTitleLabel = QLabel(Str.GetStr(Str.NoFavoriteTags) or "还没有收藏的标签", self.emptyWidget)
        self.emptyTitleLabel.setAlignment(Qt.AlignmentFlag.AlignCenter)
        emptyTitleFont = self.emptyTitleLabel.font()
        emptyTitleFont.setBold(True)
        self.emptyTitleLabel.setFont(emptyTitleFont)
        self.emptyDescLabel = QLabel(
            "点标签即可查看相关作品，可在上方输入标签名收藏，或在漫画详情/分类页右键标签收藏",
            self.emptyWidget,
        )
        self.emptyDescLabel.setProperty("role", "muted")
        self.emptyDescLabel.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.emptyDescLabel.setWordWrap(True)
        emptyLayout.addWidget(self.emptyTitleLabel)
        emptyLayout.addWidget(self.emptyDescLabel)
        scrollLayout.addWidget(self.emptyWidget)
        scrollLayout.addStretch(1)

        self.scrollArea.setWidget(self.scrollContent)
        root.addWidget(self.scrollArea, 1)

        self.hintLabel = QLabel(
            Str.GetStr(Str.FavoriteTagHint) or "点击标签即可搜索相关作品，管理模式下可批量取消收藏",
            self,
        )
        self.hintLabel.setProperty("role", "muted")
        self.hintLabel.setWordWrap(True)
        root.addWidget(self.hintLabel)

        self._UpdateHeaderState()

    def _IsUserLoggedIn(self) -> bool:
        return bool(getattr(QtOwner().user, "isLogin", False) or config.LoginUserName)

    def _OpenCloudTagBlock(self):
        QtOwner().OpenCloudTagBlock()

    def Retranslate(self):
        self.addButton.setText(Str.GetStr(Str.Favorite) or "收藏")
        self.refreshButton.setText(Str.GetStr(Str.SubCommentRefresh) or "刷新")
        self.blockSettingButton.setText(Str.GetStr(Str.CloudTagBlockTab) or "云端标签屏蔽")
        self.deleteSelectedButton.setText(Str.GetStr(Str.Delete) or "删除")
        self.cancelEditButton.setText(Str.GetStr(Str.Cancel) or "取消")
        self.emptyTitleLabel.setText(Str.GetStr(Str.NoFavoriteTags) or "还没有收藏的标签")
        self.hintLabel.setText(
            Str.GetStr(Str.FavoriteTagHint) or "点击标签即可搜索相关作品，管理模式下可批量取消收藏"
        )
        self._UpdateHeaderState()

    def RefreshTheme(self):
        isDark = Setting.ThemeIndex.autoValue == 1
        barBg = "rgba(255, 255, 255, 0.05)" if isDark else "rgba(15, 23, 42, 0.04)"
        barBorder = "rgba(255, 255, 255, 0.10)" if isDark else "rgba(15, 23, 42, 0.10)"
        self.editBarWidget.setStyleSheet(
            f"QWidget {{ background-color: {barBg}; border: 1px solid {barBorder}; border-radius: 8px; }}"
            "QLabel { background: transparent; border: none; }"
        )
        self._RenderTags()

    def EnsureLoaded(self, force=False):
        if not self._IsUserLoggedIn():
            return
        if force or not self._loaded:
            self.LoadTags(force=force)

    def LoadTags(self, force=False):
        if not self._IsUserLoggedIn():
            QtOwner().ShowError(Str.GetStr(Str.NotLogin))
            return
        if self._loading:
            return
        self._loading = True
        self._UpdateHeaderState()
        QtOwner().ShowLoading()
        self.AddHttpTask(req.GetFavoriteTagsReq2(), self.LoadTagsBack)

    def LoadTagsBack(self, raw):
        QtOwner().CloseLoading()
        self._loading = False
        try:
            if raw.get("st") == Status.Ok:
                self._loaded = True
                rawTags = raw.get("tags") or []
                self._tags = JmParser.NormalizeFavoriteTags(rawTags)
                QtOwner().user.SetFavoriteTags(self._tags)
                valid = {item["tag"] for item in self._tags}
                self._selectedTags.intersection_update(valid)
                if not self._tags and self._editMode:
                    self._editMode = False
                self._RenderTags()
                self.tagsUpdated.emit()
            else:
                QtOwner().CheckShowMsg(raw)
        except Exception as es:
            Log.Error(es)
        finally:
            self._UpdateHeaderState()

    def SyncFromUserCache(self):
        self._tags = list(getattr(QtOwner().user, "favoriteTags", []) or [])
        valid = {item["tag"] for item in self._tags}
        self._selectedTags.intersection_update(valid)
        self._RenderTags()

    def Clear(self):
        self._tags = []
        self._loaded = False
        self._loading = False
        self._updating = False
        self._editMode = False
        self._selectedTags.clear()
        self.tagInput.clear()
        self._RenderTags()

    def ToggleEditMode(self):
        if not self._editMode and not self._tags:
            return
        self._editMode = not self._editMode
        if not self._editMode:
            self._selectedTags.clear()
        self._RenderTags()

    def ExitEditMode(self):
        self._editMode = False
        self._selectedTags.clear()
        self._RenderTags()

    def ToggleSelectAll(self):
        allNames = {item["tag"] for item in self._tags}
        if self._selectedTags == allNames:
            self._selectedTags.clear()
        else:
            self._selectedTags = set(allNames)
        self._RenderTags()

    def AddTagFromInput(self):
        rawText = self.tagInput.text().strip()
        if not rawText:
            return
        tags = [t.strip().lstrip("#").strip() for t in rawText.replace("，", ",").split(",")]
        tags = [t for t in tags if t]
        if not tags:
            return
        self.AddFavoriteTags(tags, clearInput=True)

    def AddFavoriteTags(self, tags, clearInput=False):
        if not self._IsUserLoggedIn():
            QtOwner().ShowError(Str.GetStr(Str.NotLogin))
            return
        if self._updating:
            return
        if isinstance(tags, str):
            tagList = [t.strip() for t in tags.split(",") if t.strip()]
        else:
            tagList = [str(t or "").strip() for t in (tags or []) if str(t or "").strip()]
        if not tagList:
            return
        existing = {item["tag"] for item in self._tags}
        newTags = [t for t in tagList if t not in existing]
        if not newTags:
            QtOwner().ShowMsg("标签已在云端收藏中")
            if clearInput:
                self.tagInput.clear()
            return
        self._updating = True
        self._UpdateHeaderState()
        QtOwner().ShowLoading()
        self.AddHttpTask(
            req.UpdateFavoriteTagsReq2(newTags, opType="add"),
            self.UpdateTagsBack,
            ("add", newTags, clearInput),
        )

    def DeleteSelectedTags(self):
        if not self._selectedTags:
            return
        ordered = [item["tag"] for item in self._tags if item["tag"] in self._selectedTags]
        self.RemoveFavoriteTags(ordered)

    def RemoveFavoriteTags(self, tags):
        if not self._IsUserLoggedIn():
            QtOwner().ShowError(Str.GetStr(Str.NotLogin))
            return
        if self._updating:
            return
        if isinstance(tags, str):
            tagList = [t.strip() for t in tags.split(",") if t.strip()]
        else:
            tagList = [str(t or "").strip() for t in (tags or []) if str(t or "").strip()]
        if not tagList:
            return
        self._updating = True
        self._UpdateHeaderState()
        QtOwner().ShowLoading()
        self.AddHttpTask(
            req.UpdateFavoriteTagsReq2(tagList, opType="remove"),
            self.UpdateTagsBack,
            ("remove", tagList, False),
        )

    def UpdateTagsBack(self, raw, meta):
        QtOwner().CloseLoading()
        self._updating = False
        opType, tagList, clearInput = meta
        try:
            if raw.get("st") == Status.Ok:
                if opType == "add":
                    QtOwner().user.AddFavoriteTagsCache(tagList)
                    if clearInput:
                        self.tagInput.clear()
                else:
                    QtOwner().user.RemoveFavoriteTagsCache(tagList)
                    self._selectedTags.difference_update(tagList)
                    self._editMode = False
                self.SyncFromUserCache()
                self.tagsUpdated.emit()
                msg = raw.get("message")
                QtOwner().ShowMsg(msg if msg else (Str.GetStr(Str.AddFavoriteSuc) if opType == "add" else Str.GetStr(Str.DelFavoriteSuc)))
                self.LoadTags(force=True)
            else:
                QtOwner().CheckShowMsg(raw)
        except Exception as es:
            Log.Error(es)
        finally:
            self._UpdateHeaderState()

    def _OnTagClicked(self, tag: str):
        if self._editMode:
            if tag in self._selectedTags:
                self._selectedTags.remove(tag)
            else:
                self._selectedTags.add(tag)
            self._RenderTags()
        else:
            QtOwner().OpenSearch2Tag(tag)

    def _ShowTagContextMenu(self, tag: str, _pos):
        if self._editMode:
            return
        menu = QMenu(self)
        searchAction = menu.addAction(Str.GetStr(Str.Search) or "搜索")
        copyAction = menu.addAction(Str.GetStr(Str.Copy) or "复制")
        menu.addSeparator()
        removeAction = menu.addAction(Str.GetStr(Str.RemoveTagFavorite) or "取消云端标签收藏")

        chosen = menu.exec(QCursor.pos())
        if chosen == searchAction:
            QtOwner().OpenSearch2Tag(tag)
        elif chosen == copyAction:
            QtOwner().CopyText(tag)
        elif chosen == removeAction:
            self.RemoveFavoriteTags([tag])

    def _ClearFlow(self):
        while self.tagsFlowLayout.count():
            child = self.tagsFlowLayout.takeAt(0)
            if child and child.widget():
                w = child.widget()
                w.setParent(None)
                w.deleteLater()

    def _RenderTags(self):
        self._ClearFlow()
        isDark = Setting.ThemeIndex.autoValue == 1
        primary = QtOwner().GetThemeColorList(0)
        softBg = QtOwner().GetThemeColorList(1)
        tagBorder = "rgba(255, 138, 31, 0.35)" if Setting.ThemeColorIndex.value == 0 else "rgba(244, 91, 147, 0.35)"
        neutralBg = "rgba(255, 255, 255, 0.06)" if isDark else "rgba(15, 23, 42, 0.04)"
        textColor = "#E2E8F0" if isDark else "#1E293B"

        normalStyle = (
            f"QPushButton {{ background-color: {softBg}; color: {primary}; "
            f"border: 1px solid {tagBorder}; border-radius: 15px; padding: 6px 14px; font-weight: 500; }}"
            f"QPushButton:hover {{ background-color: {primary}; color: #FFFFFF; border-color: {primary}; }}"
        )
        editUnselectedStyle = (
            f"QPushButton {{ background-color: {neutralBg}; color: {textColor}; "
            f"border: 1px solid {tagBorder}; border-radius: 15px; padding: 6px 14px; }}"
            f"QPushButton:hover {{ border-color: {primary}; color: {primary}; }}"
        )
        editSelectedStyle = (
            f"QPushButton {{ background-color: {primary}; color: #FFFFFF; "
            f"border: 1px solid {primary}; border-radius: 15px; padding: 6px 14px; font-weight: 600; }}"
        )

        for item in self._tags:
            tag = item.get("tag", "")
            updatedAt = item.get("updated_at", "")
            if not tag:
                continue
            selected = self._editMode and tag in self._selectedTags
            labelText = f"✓ # {tag}" if selected else f"# {tag}"
            if updatedAt and not self._editMode:
                tip = f"#{tag}\n更新于：{updatedAt}\n左键搜索，右键管理"
            elif self._editMode:
                tip = f"点击勾选/取消：{tag}"
            else:
                tip = f"#{tag}\n左键搜索，右键管理"
            btn = QPushButton(labelText, self.tagsHost)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip(tip)
            btn.setProperty("tagName", tag)
            if self._editMode:
                btn.setStyleSheet(editSelectedStyle if selected else editUnselectedStyle)
            else:
                btn.setStyleSheet(normalStyle)
                btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                btn.customContextMenuRequested.connect(partial(self._ShowTagContextMenu, tag))
            btn.clicked.connect(partial(self._OnTagClicked, tag))
            self.tagsFlowLayout.addWidget(btn)

        hasTags = len(self._tags) > 0
        self.tagsHost.setVisible(hasTags)
        self.emptyWidget.setVisible(not hasTags)
        self._UpdateHeaderState()

    def _UpdateHeaderState(self):
        self.countLabel.setText(f"已收藏 {len(self._tags)} / {self.MAX_FAVORITE_TAGS}")
        busy = self._loading or self._updating
        self.refreshButton.setEnabled(not busy)
        self.addButton.setEnabled(not busy)
        self.tagInput.setEnabled(not busy)
        self.manageButton.setEnabled((not busy) and (bool(self._tags) or self._editMode))
        self.manageButton.setText(
            (Str.GetStr(Str.CancelManageTags) or "取消管理")
            if self._editMode
            else (Str.GetStr(Str.ManageTags) or "管理标签")
        )
        self.editBarWidget.setVisible(self._editMode)
        if self._editMode:
            self.selectedLabel.setText(f"已选择 {len(self._selectedTags)} 项")
            allSelected = len(self._tags) > 0 and len(self._selectedTags) == len(self._tags)
            self.selectAllButton.setText("取消全选" if allSelected else "全选")
            self.deleteSelectedButton.setEnabled((not busy) and len(self._selectedTags) > 0)
