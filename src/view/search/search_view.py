import datetime
import json
import re

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QHelpEvent
from PySide6.QtWidgets import QWidget

from config.setting import Setting
from interface.ui_search import Ui_Search
from qt_owner import QtOwner
from server import req, Log, Status, config
from task.qt_task import QtTaskBase
from tools.langconv import Converter
from tools.str import Str


class SearchView(QWidget, Ui_Search, QtTaskBase):
    def __init__(self, parent=None):
        QWidget.__init__(self, parent)
        Ui_Search.__init__(self)
        QtTaskBase.__init__(self)
        self.setupUi(self)
        self.isInit = False
        self.categories = ""
        self.text = ""
        self.isLocal = True
        self.isTitle = True
        self.isDes = True
        self.isCategory = True
        self.isTag = True
        self.isAuthor = True
        self.isSearch2 = False
        self.bookList.LoadCallBack = self.LoadNextPage
        self.sortCombox.currentIndexChanged.connect(self.ChangeSort)
        self.typeBox.currentIndexChanged.connect(self.ChangeSort)
        self.monthBox.currentIndexChanged.connect(self.ChangeSort)
        self.yearBox.currentIndexChanged.connect(self.ChangeSort)
        self.searchButton.clicked.connect(self.lineEdit.Search)
        self.jumpPage.clicked.connect(self.JumpPage)
        now = datetime.datetime.now()
        for year in reversed(range(2012, now.year+1)):
            self.yearBox.addItem(str(year))
        # self.searchLabel.installEventFilter(self)

    def InitWord(self):
        self.lineEdit.LoadCacheWord()
        self.lineEdit.SetCacheWord()
        return

    def Stop(self):
        self.lineEdit.SaveCacheWord()

    def SwitchSearch2Visite(self, enable):
        if not self.isSearch2:
            return
        self.sortCombox.setVisible(enable)
        self.label.setVisible(enable)
        self.spinBox.setVisible(enable)
        self.jumpPage.setVisible(enable)

    def SwitchCurrent(self, **kwargs):
        self.update()
        text = kwargs.get("text")
        recoment = kwargs.get("recoment")
        self.SwitchSearch2Visite(True)
        if recoment == 1:
            self.SwitchSearch2Visite(False)
            # bookId = kwargs.get("bookId")
            relatedList = kwargs.get("relatedList")
            self.bookList.clear()
            for v in relatedList:
                self.bookList.AddBookItemByBook(v)
            return
        if text and (re.match('JM\d+', text) or re.match('jm\d+', text)):
            QtOwner().OpenBookInfo(text.lower().replace("jm", ""))
            return

        if text is not None:
            self.text = text
            self.lineEdit.setText(self.text)
            self.bookList.clear()

            self.lineEdit.AddCacheWord(self.text)
            self.SendSearch(1)
        pass

    def SendSearchBack(self, raw, page):
        QtOwner().CloseLoading()
        try:
            self.bookList.UpdateState()
            st = raw["st"]
            if st == Status.Ok:
                total = raw["total"]
                bookList = raw["bookList"]
                if page == 1:
                    maxPages = (total - 1) // max(1, len(bookList)) + 1
                    self.bookList.UpdateMaxPage(maxPages)
                    self.spinBox.setMaximum(maxPages)
                self.spinBox.setValue(page)
                self.bookList.UpdatePage(page, self.bookList.pages)
                self.label.setText(self.bookList.GetPageStr())
                for v in bookList:
                    self.bookList.AddBookItemByBook(v)
            else:
                # QtWidgets.QMessageBox.information(self, '未搜索到结果', "未搜索到结果", QtWidgets.QMessageBox.Yes)
                # QtOwner().ShowError(Str.GetStr(st))
                QtOwner().CheckShowMsg(raw)
        except Exception as es:
            Log.Error(es)
        pass

    def SendSearch(self, page):
        # if not config.LoginUserName:
        #     QtOwner().ShowError(Str.GetStr(Str.NotLogin))
        #     return
        QtOwner().ShowLoading()
        sortList = ["mr", "mv", "mp", "tf"]
        sort = sortList[self.sortCombox.currentIndex()]
        searchTypeList = ["site", "work", "author", "tag", "character"]
        year = ""
        month = ""
        searchType = searchTypeList[self.typeBox.currentIndex()]
        if self.yearBox.currentIndex() > 0:
            year = self.yearBox.currentText()
        if self.monthBox.currentIndex() > 0:
            month = self.monthBox.currentText()
        self.AddHttpTask(req.GetSearchReq2(self.text, sort, page,search_type=searchType, y=year, m=month), self.SendSearchBack, page)

    def JumpPage(self):
        page = int(self.spinBox.text())
        if page > self.bookList.pages:
            return
        self.bookList.page = page
        self.bookList.clear()
        self.SendSearch(page)
        return

    def LoadNextPage(self):
        if self.isSearch2 and self.jumpPage.isHidden():
            return
        self.SendSearch(self.bookList.page + 1)
        return

    def ChangeSort(self, pos):
        self.bookList.page = 1
        self.bookList.clear()
        self.SendSearch(1)

    # def eventFilter(self, obj, event):
    #     if event.type() == QEvent.MouseButtonPress:
    #         if event.button() == Qt.LeftButton:
    #             help = QHelpEvent(QEvent.Type.ToolTip, event.pos(), event.globalPos())
    #             QtOwner().app.postEvent(self.searchLabel, help)
    #             return True
    #         else:
    #             return False
    #     else:
    #         return super(self.__class__, self).eventFilter(obj, event)