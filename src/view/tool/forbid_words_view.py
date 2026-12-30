from functools import partial
import weakref

from PySide6.QtCore import Signal, QSize, Qt
from PySide6.QtWidgets import (
    QWidget,
    QListWidgetItem,
    QHBoxLayout,
    QVBoxLayout,
    QLineEdit,
    QPushButton,
    QLabel,
    QTabWidget,
    QFrame,
    QSizePolicy,
)

from component.dialog.base_mask_dialog import BaseMaskDialog
from component.layout.flow_layout import FlowLayout
from component.scroll.touch_scroll import InstallSmoothScroll
from component.scroll_area.smooth_scroll_area import SmoothScrollArea
from config import config
from config.setting import Setting
from interface.ui_forbid_words import Ui_ForbidWords
from qt_owner import QtOwner
from server import req, Status
from task.qt_task import QtTaskBase

from tools.category import CateGoryMgr
from tools.jm_parser import JmParser
from tools.langconv import Converter
from tools.str import Str


class ForbidWordsItem(QWidget):
    itemDeleted = Signal(QListWidgetItem)

    def __init__(self, text, item, isDel, *args, **kwargs):
        super(ForbidWordsItem, self).__init__(*args, **kwargs)
        self._item = item  # 保留list item的对象引用
        self.fid = ""
        self.text = text
        self.isDef = False
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 2, 6, 2)
        layout.setSpacing(8)
        if isDel:
            self.lineEdit = QLabel(text, self)
            self.pushButton = QPushButton(Str.GetStr(Str.Delete), self, clicked=self._DoDeleteItem)
            self.pushButton.setProperty("variant", "danger")
            self.pushButton.setMinimumWidth(58)
            self.pushButton.setFixedHeight(28)
            self.SetEditEnable(False)
        else:
            self.lineEdit = QLineEdit(text, self)
            self.lineEdit.setPlaceholderText("输入自定义屏蔽词...")
            self.lineEdit.setMinimumHeight(34)
            self.lineEdit.returnPressed.connect(self._DoDeleteItem)
            self.pushButton = QPushButton(Str.GetStr(Str.Save), self, clicked=self._DoDeleteItem)
            self.pushButton.setProperty("variant", "primary")
            self.pushButton.setMinimumWidth(68)
            self.pushButton.setFixedHeight(32)
            self.SetEditEnable(True)

        layout.addWidget(self.lineEdit, 1)
        layout.addWidget(self.pushButton)

    def SetCheckedStyle(self, checked: bool):
        if isinstance(self.lineEdit, QLabel):
            font = self.lineEdit.font()
            font.setBold(bool(checked))
            self.lineEdit.setFont(font)

    def SetEditEnable(self, isEnable):
        if isEnable:
            # self.lineEdit.setEnabled(True)
            # self.lineEdit.setFocusPolicy(Qt.ClickFocus)
            self.pushButton.setVisible(True)
        else:
            # self.lineEdit.setEnabled(False)
            # self.lineEdit.setFocusPolicy(Qt.NoFocus)
            self.pushButton.setVisible(False)

    def _DoDeleteItem(self):
        self.itemDeleted.emit(self._item)

    def sizeHint(self):
        # 决定item的高度
        return QSize(200, 40)


class ForbidWordsView(BaseMaskDialog, Ui_ForbidWords, QtTaskBase):
    MoveOkBack = Signal(str, list)
    FoldChange = Signal()
    AddFold = Signal(str)
    DelFold = Signal(str)
    InitBack = Signal()

    CLOUD_MIN_LEVEL = 8

    def __init__(self, parent, owner, bookId="", initialTab=0):
        BaseMaskDialog.__init__(self, parent)
        QtTaskBase.__init__(self)
        self.owner = weakref.ref(owner)
        self.setupUi(self.widget)
        InstallSmoothScroll(self.listWidget, vertical=True)
        self.widget.setMinimumSize(500, 540)
        self.widget.setMaximumWidth(620)
        titleLabel, subtitleLabel, divider = self.BuildDialogHeader(
            "屏蔽词设置", "管理本地过滤关键词与账号云端标签屏蔽"
        )
        self.verticalLayout.insertWidget(0, titleLabel)
        self.verticalLayout.insertWidget(1, subtitleLabel)
        self.verticalLayout.insertWidget(2, divider)

        # 将本地屏蔽词控件迁入 Tab 0，并新增 Tab 1（云端标签屏蔽），保持原有控件属性与测试兼容
        self.tabWidget = QTabWidget(self.widget)
        self.tabWidget.setObjectName("forbidTabWidget")
        self.localTab = QWidget(self.tabWidget)
        self.localTabLayout = QVBoxLayout(self.localTab)
        self.localTabLayout.setContentsMargins(0, 10, 0, 0)
        self.localTabLayout.setSpacing(10)

        self.verticalLayout.removeItem(self.horizontalLayout)
        self.verticalLayout.removeWidget(self.listWidget)
        self.verticalLayout.removeItem(self.horizontalLayout_2)
        self.localTabLayout.addLayout(self.horizontalLayout)
        self.localTabLayout.addWidget(self.listWidget, 1)
        self.localTabLayout.addLayout(self.horizontalLayout_2)

        self.cloudTab = QWidget(self.tabWidget)
        self._cloudLoaded = False
        self._cloudLoading = False
        self._cloudSaving = False
        self._cloudEditable = False
        self._cloudLastConfirmAt = ""
        self._cloudNextConfirm = ""
        self._cloudAllTags = []
        self._cloudInitialBlocked = []
        self._cloudBlockedTags = []
        self._SetupCloudTab()

        self.tabWidget.addTab(self.localTab, Str.GetStr(Str.LocalForbidTab) or "本地屏蔽词")
        self.tabWidget.addTab(self.cloudTab, Str.GetStr(Str.CloudTagBlockTab) or "云端标签屏蔽")
        self.verticalLayout.addWidget(self.tabWidget, 1)
        self.tabWidget.currentChanged.connect(self._OnTabChanged)

        self.listWidget.setSelectionMode(self.listWidget.SelectionMode.MultiSelection)
        self.listWidget.itemClicked.connect(self.SelectItem)
        self.listWidget.itemSelectionChanged.connect(self._SyncAllCheckStates)
        self.closeButton.clicked.connect(self.close)
        self.saveButton.clicked.connect(self._MoveBookToFold)
        self.editButton.clicked.connect(self.SwitchEdit)
        self.ConfigureFooterButtons(
            self.horizontalLayout_2,
            confirmButton=self.saveButton,
            cancelButton=self.closeButton,
            minButtonWidth=92,
            buttonHeight=34,
        )
        self.InitBack.connect(self.Init)
        self.isEditMode = False
        self.bookId = bookId
        self.isFoldChange = False

        self.Init()
        self.widget.adjustSize()
        self.listWidget.setFocus()
        self.categoryBox.setChecked(Setting.IsForbidCategory.value)
        self.tagBox.setChecked(Setting.IsForbidTag.value)
        self.titleBox.setChecked(Setting.IsForbidTitle.value)
        if initialTab in (0, 1):
            self.tabWidget.setCurrentIndex(initialTab)
            if initialTab == 1:
                self._EnsureCloudTabLoaded()

    def _SyncActionTexts(self):
        self.editButton.setText("完成编辑" if self.isEditMode else "编辑")
        self.closeButton.setText("关闭" if self.saveButton.isHidden() else "取消")

    def Init(self):
        self.isEditMode = False
        self.saveButton.setVisible(True)
        self.listWidget.clear()
        # self.AddAllItem()

        for name in getattr(CateGoryMgr(), "allCategorise", []):
            self.AddItem(name, isDef=True)
        for name in Setting.AddForbidWords.value:
            self.AddItem(name, isDef=False)
        self._SyncActionTexts()
        return

    def SelectItem(self, item):
        assert isinstance(item, QListWidgetItem)
        self._SyncItemVisual(item)
        return

    def _SyncItemVisual(self, item):
        if item is None:
            return
        selected = item.isSelected()
        item.setCheckState(Qt.Checked if selected else Qt.Unchecked)
        w = self.listWidget.itemWidget(item)
        if w is not None and hasattr(w, "SetCheckedStyle"):
            w.SetCheckedStyle(selected)

    def _SyncAllCheckStates(self):
        for i in range(self.listWidget.count()):
            item = self.listWidget.item(i)
            w = self.listWidget.itemWidget(item)
            if w is not None and isinstance(getattr(w, "lineEdit", None), QLineEdit):
                continue
            self._SyncItemVisual(item)

    def SwitchEdit(self):
        self.isEditMode = not self.isEditMode
        self.listWidget.scrollToBottom()
        self._SwitchEdit()

    def _SwitchEdit(self):
        if self.isEditMode:
            self.saveButton.hide()
            self.AddEditItem("")
            for i in range(self.listWidget.count()):
                item = self.listWidget.item(i)
                w = self.listWidget.itemWidget(item)
                # if i <= 0:
                #     continue
                if w.isDef :
                    continue
                w.SetEditEnable(True)
                # item.setFlags(item.flags() & ~Qt.ItemIsSelectable)
        else:
            self.saveButton.setVisible(True)

            # 删除最后一个
            row = self.listWidget.count() - 1
            item = self.listWidget.takeItem(row)
            # 删除widget
            self.listWidget.removeItemWidget(item)
            del item
            for i in range(self.listWidget.count()):
                item = self.listWidget.item(i)
                w = self.listWidget.itemWidget(item)
                w.SetEditEnable(False)
                # item.setFlags(item.flags() & Qt.ItemIsSelectable)

                # if w.fid == self.fid:
                #     item.setSelected(True)

        self._SyncActionTexts()
        return

    def AddItem(self, name, isDef=False):
        item = QListWidgetItem(self.listWidget)
        widget = ForbidWordsItem(name, item, True, self.listWidget)
        # 绑定删除信号
        widget.isDef = isDef
        widget.itemDeleted.connect(self._DoDeleteItem)
        # item.setCheckState(Qt.Checked)

        # item.setData(Qt.DisplayRole, "text")
        # item.setData(Qt.CheckStateRole, Qt.Checked)
        # item.setCheckable(True)
        # item.setFlags(item.flags() & Qt.ItemIsSelectable)
        item.setSizeHint(widget.sizeHint())
        self.listWidget.setItemWidget(item, widget)
        if Converter('zh-hans').convert(name) in Setting.ForbidWords.value:
            item.setCheckState(Qt.Checked)
            item.setSelected(True)
            widget.SetCheckedStyle(True)
        else:
            item.setCheckState(Qt.Unchecked)
            item.setSelected(False)
            widget.SetCheckedStyle(False)

        # if widget.fid == self.fid:
        #     item.setSelected(True)
        return

    def AddEditItem(self, name):

        item = QListWidgetItem(self.listWidget)
        widget = ForbidWordsItem(name, item, False, self.listWidget)
        # 绑定删除信号
        item.setSizeHint(widget.sizeHint()+QSize(0, 20))
        widget.itemDeleted.connect(self._DoAddItem)
        self.listWidget.setItemWidget(item, widget)
        return

    def AddAllItem(self):
        item = QListWidgetItem(self.listWidget)
        widget = ForbidWordsItem(Str.GetStr(Str.All), item, True, self.listWidget)
        item.setSizeHint(widget.sizeHint())
        self.listWidget.setItemWidget(item, widget)
        # if widget.fid == self.fid:
        #     item.setSelected(True)

    def _DoAddItem(self, item):

        # 根据item得到它对应的行数
        row = self.listWidget.indexFromItem(item).row()
        w = self.listWidget.itemWidget(item)
        name = w.lineEdit.text()
        if not name:
            return
        if name in Setting.AddForbidWords.value:
            QtOwner().ShowError(Str.GetStr(Str.AlreadyHave))
            return

        self.isEditMode = False
        self.AddFold.emit(w.lineEdit.text())
        self.InitBack.emit()
        # QtOwner().ShowLoading()
        # self.AddHttpTask(req.AddFavoritesFoldReq2(w.lineEdit.text()), self._DoAddItemBack, row)

    def _DoAddItemBack(self, raw, row):
        QtOwner().CloseLoading()
        if raw["st"] == Status.Ok:
            self.Init()
            self.isFoldChange = True
        QtOwner().CheckShowMsg(raw)

    def _DoDeleteItem(self, item):
        # 根据item得到它对应的行数
        row = self.listWidget.indexFromItem(item).row()
        w = self.listWidget.itemWidget(item)
        item = self.listWidget.takeItem(row)
        self.listWidget.removeItemWidget(item)
        self.DelFold.emit(w.lineEdit.text())
        del item
        self.isEditMode = False
        self.InitBack.emit()

    def _MoveBookToFold(self):
        fid = ""
        allcategory = []
        for i in range(self.listWidget.count()):
            item = self.listWidget.item(i)
            w = self.listWidget.itemWidget(item)
            if item.isSelected() and w.lineEdit.text():
                allcategory.append(Converter('zh-hans').convert(w.lineEdit.text()))
        Setting.ForbidWords.SetValue(allcategory)
        Setting.IsForbidTag.SetValue(self.tagBox.isChecked())
        Setting.IsForbidCategory.SetValue(self.categoryBox.isChecked())
        Setting.IsForbidTitle.SetValue(self.titleBox.isChecked())
        self.MoveOkBack.emit(self.bookId, allcategory)
        self.close()

    # def _MoveBookToFoldBack(self, raw):
    #     QtOwner().CloseLoading()
    #     QtOwner().CheckShowMsg(raw)
    #     if raw["st"] == Status.Ok:
    #         self.close()
    #         self.MoveOkBack.emit()

    def closeEvent(self, arg__1) -> None:
        self.closed.emit()
        self.Close()
        arg__1.accept()

    def Close(self):
        if self.isFoldChange:
            self.FoldChange.emit()

    # =========================================================================
    # 云端标签屏蔽（GET /tag_block?action=form, POST JSON /tag_block）
    # =========================================================================

    def _SetupCloudTab(self):
        layout = QVBoxLayout(self.cloudTab)
        layout.setContentsMargins(0, 10, 0, 0)
        layout.setSpacing(10)

        # 未登录提示区域
        self.cloudLoginBox = QWidget(self.cloudTab)
        loginLayout = QVBoxLayout(self.cloudLoginBox)
        loginLayout.setContentsMargins(16, 40, 16, 40)
        loginLayout.setSpacing(14)
        loginLayout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cloudLoginLabel = QLabel(
            Str.GetStr(Str.CloudTagNeedLogin) or "请先登录账号以管理云端设置",
            self.cloudLoginBox,
        )
        self.cloudLoginLabel.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cloudLoginLabel.setWordWrap(True)
        self.cloudLoginButton = QPushButton(
            Str.GetStr(Str.GoLogin) or "前往登录",
            self.cloudLoginBox,
        )
        self.cloudLoginButton.setProperty("variant", "primary")
        self.cloudLoginButton.setMinimumWidth(112)
        self.cloudLoginButton.setFixedHeight(34)
        self.cloudLoginButton.setCursor(Qt.PointingHandCursor)
        self.cloudLoginButton.clicked.connect(self._GoToLogin)
        loginLayout.addWidget(self.cloudLoginLabel)
        loginLayout.addWidget(self.cloudLoginButton, 0, Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.cloudLoginBox, 1)

        # 已登录内容容器
        self.cloudContentBox = QWidget(self.cloudTab)
        contentLayout = QVBoxLayout(self.cloudContentBox)
        contentLayout.setContentsMargins(0, 0, 0, 0)
        contentLayout.setSpacing(10)

        # 顶部工具栏
        topBar = QHBoxLayout()
        topBar.setSpacing(8)
        self.cloudCountLabel = QLabel("", self.cloudContentBox)
        self.cloudCountLabel.setProperty("role", "muted")
        self.cloudRefreshButton = QPushButton(
            Str.GetStr(Str.SubCommentRefresh) or "刷新",
            self.cloudContentBox,
        )
        self.cloudRefreshButton.setCursor(Qt.PointingHandCursor)
        self.cloudRefreshButton.setFixedHeight(30)
        self.cloudRefreshButton.clicked.connect(lambda: self.LoadCloudTagBlock(force=True))
        topBar.addWidget(self.cloudCountLabel, 1)
        topBar.addWidget(self.cloudRefreshButton)
        contentLayout.addLayout(topBar)

        # 等级门槛提示横幅（LV < 8）
        self.cloudLevelBanner = QLabel("", self.cloudContentBox)
        self.cloudLevelBanner.setWordWrap(True)
        self.cloudLevelBanner.setVisible(False)
        contentLayout.addWidget(self.cloudLevelBanner)

        # 滚动区：已屏蔽标签 + 可屏蔽标签 + 冷却时间提示
        self.cloudScrollArea = SmoothScrollArea(self.cloudContentBox)
        self.cloudScrollArea.setWidgetResizable(True)
        self.cloudScrollArea.setFrameShape(QFrame.Shape.NoFrame)
        self.cloudScrollInner = QWidget()
        innerLayout = QVBoxLayout(self.cloudScrollInner)
        innerLayout.setContentsMargins(2, 2, 6, 8)
        innerLayout.setSpacing(10)

        # 已屏蔽标签卡片
        self.blockedSection = QWidget(self.cloudScrollInner)
        blockedLayout = QVBoxLayout(self.blockedSection)
        blockedLayout.setContentsMargins(10, 10, 10, 10)
        blockedLayout.setSpacing(8)
        self.blockedHeaderLabel = QLabel(
            Str.GetStr(Str.BlockedTags) or "已屏蔽标签",
            self.blockedSection,
        )
        boldFont = self.blockedHeaderLabel.font()
        boldFont.setBold(True)
        self.blockedHeaderLabel.setFont(boldFont)
        blockedLayout.addWidget(self.blockedHeaderLabel)

        self.blockedTagsHost = QWidget(self.blockedSection)
        self.blockedFlowLayout = FlowLayout(self.blockedTagsHost)
        self.blockedFlowLayout.setContentsMargins(0, 0, 0, 0)
        self.blockedFlowLayout.setSpacing(6)
        blockedLayout.addWidget(self.blockedTagsHost)

        self.noBlockedLabel = QLabel(
            Str.GetStr(Str.NoBlockedTags) or "目前没有屏蔽的标签",
            self.blockedSection,
        )
        self.noBlockedLabel.setProperty("role", "muted")
        blockedLayout.addWidget(self.noBlockedLabel)

        self.unblockNoteLabel = QLabel(
            Str.GetStr(Str.UnblockTagNote) or "解除屏蔽不会自动收藏标签",
            self.blockedSection,
        )
        self.unblockNoteLabel.setProperty("role", "muted")
        self.unblockNoteLabel.setWordWrap(True)
        blockedLayout.addWidget(self.unblockNoteLabel)
        innerLayout.addWidget(self.blockedSection)

        # 可屏蔽标签卡片
        self.blockableSection = QWidget(self.cloudScrollInner)
        blockableLayout = QVBoxLayout(self.blockableSection)
        blockableLayout.setContentsMargins(10, 10, 10, 10)
        blockableLayout.setSpacing(8)
        self.blockableHeaderLabel = QLabel(
            Str.GetStr(Str.BlockableTags) or "可屏蔽标签",
            self.blockableSection,
        )
        self.blockableHeaderLabel.setFont(boldFont)
        blockableLayout.addWidget(self.blockableHeaderLabel)

        self.blockableTagsHost = QWidget(self.blockableSection)
        self.blockableFlowLayout = FlowLayout(self.blockableTagsHost)
        self.blockableFlowLayout.setContentsMargins(0, 0, 0, 0)
        self.blockableFlowLayout.setSpacing(6)
        blockableLayout.addWidget(self.blockableTagsHost)
        innerLayout.addWidget(self.blockableSection)

        # 上次修改与冷却时间提示
        self.cloudMetaBox = QWidget(self.cloudScrollInner)
        metaLayout = QVBoxLayout(self.cloudMetaBox)
        metaLayout.setContentsMargins(4, 2, 4, 2)
        metaLayout.setSpacing(4)
        self.cloudCooldownWarnLabel = QLabel("", self.cloudMetaBox)
        self.cloudCooldownWarnLabel.setWordWrap(True)
        self.cloudCooldownWarnLabel.setVisible(False)
        self.cloudLastConfirmLabel = QLabel("", self.cloudMetaBox)
        self.cloudLastConfirmLabel.setProperty("role", "muted")
        self.cloudLastConfirmLabel.setWordWrap(True)
        self.cloudLastConfirmLabel.setVisible(False)
        self.cloudNextConfirmLabel = QLabel("", self.cloudMetaBox)
        self.cloudNextConfirmLabel.setProperty("role", "muted")
        self.cloudNextConfirmLabel.setWordWrap(True)
        self.cloudNextConfirmLabel.setVisible(False)
        metaLayout.addWidget(self.cloudCooldownWarnLabel)
        metaLayout.addWidget(self.cloudLastConfirmLabel)
        metaLayout.addWidget(self.cloudNextConfirmLabel)
        innerLayout.addWidget(self.cloudMetaBox)
        innerLayout.addStretch(1)

        self.cloudScrollArea.setWidget(self.cloudScrollInner)
        contentLayout.addWidget(self.cloudScrollArea, 1)

        # 底部按钮栏
        self.cloudFooterLayout = QHBoxLayout()
        self.cloudFooterLayout.setContentsMargins(0, 4, 0, 0)
        self.cloudFooterLayout.setSpacing(10)
        self.cloudCloseButton = QPushButton("关闭", self.cloudContentBox)
        self.cloudCloseButton.setMinimumSize(QSize(92, 34))
        self.cloudCloseButton.setFixedHeight(34)
        self.cloudCloseButton.clicked.connect(self.close)
        self.cloudSaveButton = QPushButton(
            Str.GetStr(Str.SaveTagBlock) or "保存屏蔽设置",
            self.cloudContentBox,
        )
        self.cloudSaveButton.setProperty("variant", "primary")
        self.cloudSaveButton.setMinimumSize(QSize(112, 34))
        self.cloudSaveButton.setFixedHeight(34)
        self.cloudSaveButton.clicked.connect(self.SaveCloudTagBlock)
        self._ArrangeCloudFooter()
        contentLayout.addLayout(self.cloudFooterLayout)

        layout.addWidget(self.cloudContentBox, 1)
        self._ApplyCloudStyles()
        self._SyncCloudLoginState()

    def _ArrangeCloudFooter(self):
        while self.cloudFooterLayout.count():
            self.cloudFooterLayout.takeAt(0)
        self.cloudFooterLayout.addStretch(1)
        if self.IsConfirmOnLeft():
            self.cloudFooterLayout.addWidget(self.cloudSaveButton)
            self.cloudFooterLayout.addWidget(self.cloudCloseButton)
        else:
            self.cloudFooterLayout.addWidget(self.cloudCloseButton)
            self.cloudFooterLayout.addWidget(self.cloudSaveButton)

    def SyncFooterButtonOrder(self):
        super().SyncFooterButtonOrder()
        if hasattr(self, "cloudFooterLayout"):
            self._ArrangeCloudFooter()

    def _ApplyCloudStyles(self):
        isDark = Setting.ThemeIndex.autoValue == 1
        cardBg = "rgba(255, 255, 255, 0.04)" if isDark else "rgba(15, 23, 42, 0.03)"
        cardBorder = "rgba(255, 255, 255, 0.10)" if isDark else "rgba(15, 23, 42, 0.10)"
        warnBg = "rgba(245, 158, 11, 0.16)" if isDark else "rgba(245, 158, 11, 0.12)"
        warnColor = "#FBBF24" if isDark else "#B45309"
        warnBorder = "rgba(245, 158, 11, 0.45)"

        sectionStyle = (
            f"QWidget {{ background-color: {cardBg}; border: 1px solid {cardBorder}; border-radius: 10px; }}"
            "QLabel { background: transparent; border: none; }"
            "QWidget > QWidget { background: transparent; border: none; }"
        )
        self.blockedSection.setStyleSheet(sectionStyle)
        self.blockableSection.setStyleSheet(sectionStyle)
        self.cloudLevelBanner.setStyleSheet(
            f"QLabel {{ background-color: {warnBg}; color: {warnColor}; "
            f"border: 1px solid {warnBorder}; border-radius: 8px; padding: 8px 12px; font-weight: 600; }}"
        )
        self.cloudCooldownWarnLabel.setStyleSheet(
            f"QLabel {{ color: {warnColor}; font-weight: 600; }}"
        )

    def _IsUserLoggedIn(self) -> bool:
        return bool(getattr(QtOwner().user, "isLogin", False) or config.LoginUserName)

    def _IsCloudLevelLocked(self) -> bool:
        user = getattr(QtOwner(), "user", None)
        if user is None or not hasattr(user, "GetLevelInt"):
            return False
        lvl = user.GetLevelInt()
        return lvl is not None and lvl < self.CLOUD_MIN_LEVEL

    def _HasCloudChanges(self) -> bool:
        return set(self._cloudBlockedTags) != set(self._cloudInitialBlocked)

    def _SyncCloudLoginState(self):
        loggedIn = self._IsUserLoggedIn()
        self.cloudLoginBox.setVisible(not loggedIn)
        self.cloudContentBox.setVisible(loggedIn)
        if not loggedIn:
            return
        locked = self._IsCloudLevelLocked()
        if locked:
            lvl = QtOwner().user.GetLevelInt()
            baseMsg = Str.GetStr(Str.TagBlockLevelLocked) or "等级 8 开放使用"
            self.cloudLevelBanner.setText(f"{baseMsg}（当前等级：LV{lvl}）")
            self.cloudLevelBanner.setVisible(True)
        else:
            self.cloudLevelBanner.setVisible(False)
        self._UpdateCloudButtonsState()

    def _GoToLogin(self):
        self.close()
        QtOwner().OpenLogin()

    def _OnTabChanged(self, index: int):
        if index == 1:
            self._EnsureCloudTabLoaded()

    def _EnsureCloudTabLoaded(self):
        self._SyncCloudLoginState()
        if self._IsUserLoggedIn() and not self._cloudLoaded and not self._cloudLoading:
            self.LoadCloudTagBlock(force=False)

    def LoadCloudTagBlock(self, force=False):
        if not self._IsUserLoggedIn():
            self._SyncCloudLoginState()
            return
        if self._cloudLoading:
            return
        self._cloudLoading = True
        self._UpdateCloudButtonsState()
        QtOwner().ShowLoading()
        self.AddHttpTask(req.GetTagBlockReq2("form"), self.LoadCloudTagBlockBack)

    def LoadCloudTagBlockBack(self, raw):
        QtOwner().CloseLoading()
        self._cloudLoading = False
        if raw.get("st") == Status.Ok:
            info = raw.get("tagBlock") or raw.get("data") or {}
            self._cloudLoaded = True
            self._cloudEditable = bool(info.get("editable", False))
            self._cloudLastConfirmAt = str(info.get("last_confirm_at") or "").strip()
            self._cloudNextConfirm = str(info.get("confirm_next_preview") or "").strip()
            normalized = JmParser.NormalizeTagBlockList(info.get("tag_list"))
            self._cloudAllTags = [item["tag"] for item in normalized]
            self._cloudInitialBlocked = [item["tag"] for item in normalized if item["blocked"]]
            self._cloudBlockedTags = list(self._cloudInitialBlocked)
            self._RenderCloudTags()
        else:
            QtOwner().CheckShowMsg(raw)
            self._UpdateCloudButtonsState()

    @staticmethod
    def _ClearFlowLayout(layout):
        while layout.count():
            child = layout.takeAt(0)
            if child and child.widget():
                w = child.widget()
                w.setParent(None)
                w.deleteLater()

    def _RenderCloudTags(self):
        self._SyncCloudLoginState()
        self._ClearFlowLayout(self.blockedFlowLayout)
        self._ClearFlowLayout(self.blockableFlowLayout)

        locked = self._IsCloudLevelLocked()
        isDark = Setting.ThemeIndex.autoValue == 1
        primary = QtOwner().GetThemeColorList(0)
        softBg = QtOwner().GetThemeColorList(1)
        neutralBg = "rgba(255, 255, 255, 0.08)" if isDark else "rgba(15, 23, 42, 0.06)"
        neutralHover = "rgba(255, 255, 255, 0.14)" if isDark else "rgba(15, 23, 42, 0.11)"
        textColor = "#E2E8F0" if isDark else "#1E293B"

        blockedChipStyle = (
            f"QPushButton {{ background-color: {softBg}; color: {primary}; "
            f"border: 1px solid {primary}; border-radius: 13px; padding: 4px 12px; font-weight: 600; }}"
            f"QPushButton:hover {{ background-color: {primary}; color: #FFFFFF; }}"
            "QPushButton:disabled { opacity: 0.55; }"
        )
        blockableChipStyle = (
            f"QPushButton {{ background-color: {neutralBg}; color: {textColor}; "
            "border: 1px solid transparent; border-radius: 13px; padding: 4px 12px; }"
            f"QPushButton:hover {{ background-color: {neutralHover}; border-color: {primary}; color: {primary}; }}"
            "QPushButton:disabled { opacity: 0.55; }"
        )

        self.cloudCountLabel.setText(
            f"已屏蔽 {len(self._cloudBlockedTags)} / {len(self._cloudAllTags)} 个标签"
            if self._cloudAllTags
            else f"已屏蔽 {len(self._cloudBlockedTags)} 个标签"
        )

        for tag in self._cloudBlockedTags:
            btn = QPushButton(f"# {tag}  ×", self.blockedTagsHost)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setStyleSheet(blockedChipStyle)
            btn.setEnabled(not locked)
            btn.setToolTip(f"点击解除屏蔽：{tag}")
            btn.clicked.connect(partial(self._RemoveBlockedTag, tag))
            self.blockedFlowLayout.addWidget(btn)

        hasBlocked = len(self._cloudBlockedTags) > 0
        self.blockedTagsHost.setVisible(hasBlocked)
        self.noBlockedLabel.setVisible(not hasBlocked)

        blockedSet = set(self._cloudBlockedTags)
        blockable = [t for t in self._cloudAllTags if t not in blockedSet]
        for tag in blockable:
            btn = QPushButton(f"+ {tag}", self.blockableTagsHost)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setStyleSheet(blockableChipStyle)
            btn.setEnabled(not locked)
            btn.setToolTip(f"点击添加到云端屏蔽：{tag}")
            btn.clicked.connect(partial(self._AddBlockedTag, tag))
            self.blockableFlowLayout.addWidget(btn)
        self.blockableSection.setVisible(len(blockable) > 0)

        if self._cloudLastConfirmAt:
            tpl = Str.GetStr(Str.TagBlockLastConfirm) or "上次屏蔽设定时间：{}"
            self.cloudLastConfirmLabel.setText(tpl.format(self._cloudLastConfirmAt))
            self.cloudLastConfirmLabel.setVisible(True)
        else:
            self.cloudLastConfirmLabel.setVisible(False)

        if self._cloudNextConfirm:
            tpl = Str.GetStr(Str.TagBlockNextConfirm) or "下次可再次屏蔽标签时间：{}"
            self.cloudNextConfirmLabel.setText(tpl.format(self._cloudNextConfirm))
            self.cloudNextConfirmLabel.setVisible(True)
        else:
            self.cloudNextConfirmLabel.setVisible(False)

        if self._cloudLoaded and not self._cloudEditable and self._cloudNextConfirm and not locked:
            tpl = Str.GetStr(Str.TagBlockNotEditable) or "尚未到可再次屏蔽标签的时间：{}"
            self.cloudCooldownWarnLabel.setText(tpl.format(self._cloudNextConfirm))
            self.cloudCooldownWarnLabel.setVisible(True)
        else:
            self.cloudCooldownWarnLabel.setVisible(False)

        self._UpdateCloudButtonsState()

    def _AddBlockedTag(self, tag: str):
        if self._IsCloudLevelLocked():
            return
        if tag and tag not in self._cloudBlockedTags:
            self._cloudBlockedTags.append(tag)
            self._RenderCloudTags()

    def _RemoveBlockedTag(self, tag: str):
        if self._IsCloudLevelLocked():
            return
        if tag in self._cloudBlockedTags:
            self._cloudBlockedTags = [t for t in self._cloudBlockedTags if t != tag]
            self._RenderCloudTags()

    def _UpdateCloudButtonsState(self):
        self.cloudRefreshButton.setEnabled(not self._cloudLoading and not self._cloudSaving)
        locked = self._IsCloudLevelLocked()
        canSubmit = (
            self._IsUserLoggedIn()
            and not locked
            and not self._cloudLoading
            and not self._cloudSaving
            and len(self._cloudAllTags) > 0
            and self._HasCloudChanges()
        )
        self.cloudSaveButton.setEnabled(canSubmit)

    def SaveCloudTagBlock(self):
        if not self._IsUserLoggedIn():
            QtOwner().ShowError(Str.GetStr(Str.NotLogin))
            return
        if self._IsCloudLevelLocked():
            QtOwner().ShowError(Str.GetStr(Str.TagBlockLevelLocked) or "等级 8 开放使用")
            return
        if not self._cloudEditable:
            tpl = Str.GetStr(Str.TagBlockNotEditable) or "尚未到可再次屏蔽标签的时间：{}"
            QtOwner().ShowError(tpl.format(self._cloudNextConfirm))
            return
        if not self._HasCloudChanges():
            QtOwner().ShowError(Str.GetStr(Str.TagBlockNoChange) or "请至少修改一个过滤标签")
            return
        if self._cloudSaving:
            return
        self._cloudSaving = True
        self._UpdateCloudButtonsState()
        QtOwner().ShowLoading()
        self.AddHttpTask(req.SaveTagBlockReq2(list(self._cloudBlockedTags)), self.SaveCloudTagBlockBack)

    def SaveCloudTagBlockBack(self, raw):
        QtOwner().CloseLoading()
        self._cloudSaving = False
        if raw.get("st") == Status.Ok:
            msg = raw.get("message") or Str.GetStr(Str.TagBlockSaveSuc) or "成功设置"
            QtOwner().ShowMsg(msg)
            self.LoadCloudTagBlock(force=True)
        else:
            err = raw.get("errorMsg") or raw.get("message") or Str.GetStr(Str.TagBlockSaveFail) or "设置失败，请稍后再试"
            QtOwner().ShowError(err)
            self._UpdateCloudButtonsState()
