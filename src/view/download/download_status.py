from config import config
from config.setting import Setting
from task.qt_task import QtTaskBase
from tools.log import Log
from tools.status import Status
from tools.str import Str
from tools.tool import ToolUtil
from view.download.download_db import DownloadDb, SnapshotDownloadEps, SnapshotDownloadTask
from view.download.download_item import DownloadItem


class DownloadStatus(QtTaskBase):
    def __init__(self):
        QtTaskBase.__init__(self)
        self.db = DownloadDb()
        self.downloadingList = []  # 正在下载列表
        self.downloadList = []  # 下载队列
        self.downloadDict : dict[int, DownloadItem] = {}  # bookId ：downloadInfo
        self.convertList = []
        self.convertingList = []
        self._dirtyTasks = set()
        self._dbFlushTimer = None

    def SetNewStatus(self, task: DownloadItem, status, statusMsg=""):
        if status == task.status:
            return
        task.status = status
        task.statusMsg = statusMsg
        task.dirty = True
        assert isinstance(task, DownloadItem)
        if status == task.Waiting:
            self._SetTaskWait(task)
        elif status == task.Pause:
            self._SetTaskPause(task)
        elif status == task.Error:
            self._SetDownloadTaskNone(task)
            Log.Warn("Download error, bookId:{}, epsId:{}, index:{}, stMsg:{}".format(task.bookId, task.curDownloadEpsId, task.curDownloadPic, task.statusMsg))
        elif status == task.Downloading:
            self._SetTaskDownloading(task)
        elif status == task.Success:
            self._SetDownloadTaskNone(task)
        else:
            assert False
        self.UpdateTableItem(task)

    def SetNewCovertStatus(self, task, status, msg=""):
        assert isinstance(task, DownloadItem)
        if task.convertStatus == status:
            return
        task.convertStatus = status
        task.convertMsg = msg
        if status == task.Waiting:
            self._SetTaskConvertWait(task)
        elif status == task.Pause:
            self._SetTaskConvertPause(task)
        elif status == task.Error:
            self._SetTaskConvertNone(task)
            Log.Warn("Convert error, bookId:{}, epsId:{}, index:{}, stMsg:{}".format(task.bookId, task.curConvertEpsId, task.curConvertCnt, task.convertMsg))
        elif status == task.Converting:
            self._SetTaskConverting(task)
        elif status == task.ConvertSuccess:
            self._SetTaskConvertNone(task)
        else:
            assert False
        self.UpdateTableItem(task)

    def _SetTaskWait(self, task):
        if task in self.downloadingList:
            self.downloadingList.remove(task)
        if task not in self.downloadList:
            self.downloadList.append(task)
        return

    def _SetTaskConvertWait(self, task):
        task.convertStatus = task.Waiting
        if task in self.convertingList:
            self.convertingList.remove(task)
        if task not in self.convertList:
            self.convertList.append(task)
        return

    def _SetTaskDownloading(self, task):
        if task not in self.downloadingList:
            self.downloadingList.append(task)
        if task in self.downloadList:
            self.downloadList.remove(task)
        return

    def _SetTaskConverting(self, task):
        if task not in self.convertingList:
            self.convertingList.append(task)
        if task in self.convertList:
            self.convertList.remove(task)
        return

    def _SetTaskPause(self, task2):
        from task.task_download import TaskDownload
        TaskDownload().Cancel(task2.cleanFlag)
        self._SetDownloadTaskNone(task2)
        return

    def _SetTaskConvertPause(self, task2):
        task2.convertStatus = task2.Pause
        from task.task_waifu2x import TaskWaifu2x
        TaskWaifu2x().Cancel(task2.cleanFlag)
        self._SetTaskConvertNone(task2)
        return

    def _SetDownloadTaskNone(self, task):
        if task in self.downloadingList:
            self.downloadingList.remove(task)
        if task in self.downloadList:
            self.downloadList.remove(task)
        return

    def _SetTaskConvertNone(self, task):
        if task in self.convertingList:
            self.convertingList.remove(task)
        if task in self.convertList:
            self.convertList.remove(task)
        return

    def UpdateTableItem(self, task):
        return

    def _CollectDirtySnapshots(self, tasks):
        taskSnaps = []
        epsSnaps = []
        for task in tasks:
            if not isinstance(task, DownloadItem):
                continue
            if task.dirty:
                task.dirty = False
                taskSnaps.append(SnapshotDownloadTask(task))
            for info in task.epsInfo.values():
                if info.dirty:
                    info.dirty = False
                    epsSnaps.append(SnapshotDownloadEps(info))
        return taskSnaps, epsSnaps

    def FlushDirtyTasksToDB(self):
        if self._dbFlushTimer is not None and self._dbFlushTimer.isActive():
            self._dbFlushTimer.stop()
        if not self._dirtyTasks:
            return
        tasks = list(self._dirtyTasks)
        self._dirtyTasks.clear()
        taskSnaps, epsSnaps = self._CollectDirtySnapshots(tasks)
        if taskSnaps or epsSnaps:
            self.db.SaveBatchSnapshotsAsync(taskSnaps, epsSnaps)

    def UpdateTaskDB(self, task, immediate=False):
        assert isinstance(task, DownloadItem)
        hasDirty = task.dirty or any(info.dirty for info in task.epsInfo.values())
        if not hasDirty:
            return
        isActive = (task.status == task.Downloading) or (task.convertStatus == task.Converting)
        if immediate or not isActive or self._dbFlushTimer is None:
            self._dirtyTasks.discard(task)
            taskSnaps, epsSnaps = self._CollectDirtySnapshots((task,))
            if taskSnaps or epsSnaps:
                self.db.SaveBatchSnapshotsAsync(taskSnaps, epsSnaps)
        else:
            self._dirtyTasks.add(task)
            if not self._dbFlushTimer.isActive():
                self._dbFlushTimer.start()

    def TimeOutHandler(self):
        downloadNum = max(1, Setting.MultiNum.value)
        addNum = downloadNum - len(self.downloadingList)
        if addNum > 0:
            for task in list(self.downloadList):
                assert isinstance(task, DownloadItem)
                if task.status != task.Waiting:
                    self.downloadList.remove(task)
                    continue
                self.StartItemDownload(task)
                if task.status == task.Downloading:
                    addNum -= 1
                if addNum <= 0:
                    break

        convertNum = config.ConvertThreadNum
        addNum = convertNum - len(self.convertingList)
        if addNum > 0:
            for task in list(self.convertList):
                assert isinstance(task, DownloadItem)
                if task.convertStatus != task.Waiting:
                    self.convertList.remove(task)
                    continue

                self.StartItemConvert(task)
                if task.convertStatus == task.Converting:
                    addNum -= 1
                if addNum <= 0:
                    break

        for task in self.downloadingList:
            assert isinstance(task, DownloadItem)
            task.speedStr = ToolUtil.GetDownloadSize(task.speed) + "/s"
            task.speed = 0
            self.UpdateTableItem(task)
        return

    def StartItemDownload(self, task):
        assert isinstance(task, DownloadItem)
        newStatus = task.DownloadInit()
        self.SetNewStatus(task, newStatus)
        if newStatus != task.Downloading:
            return
        epsIndex, index, savePath, isInit = task.GetDownloadPath()
        task.lastSize = 0
        self.AddDownloadBook(task.bookId, epsIndex, index, self.DownloadStCallBack, self.DownloadCallBack, self.DownloadCompleteCallBack, task.bookId, savePath=savePath, cleanFlag=task.cleanFlag, isInit=isInit)
        self.UpdateTaskDB(task)
        return

    def DownloadStCallBack(self, data, taskId):
        task = self.downloadDict.get(taskId)
        if not task:
            return
        assert isinstance(task, DownloadItem)
        if task.status != task.Downloading:
            return
        st = data.get("st")
        task.statusMsg = st

        # 获取信息成功， 正式开始下载
        if st == Str.Success:
            maxPic = data.get("maxPic")
            title = data.get("title")
            bookName = data.get("bookName")
            author = data.get("author")
            task.DownloadInitCallBack(bookName, author, title, maxPic)
            self.StartItemDownload(task)
        elif st == Str.SpaceEps:
            # 空白章节
            newStatus = task.SkipCurEps()
            self.SetNewStatus(task, newStatus)
            if newStatus == task.Downloading:
                self.StartItemDownload(task)
        elif st == Str.Cache:
            # 进行下一个图片
            newStatus = task.DownloadSucCallBack()
            self.SetNewStatus(task, newStatus)
            if newStatus == task.Downloading:
                epsIndex, index, savePath, isInit = task.GetDownloadPath()
                task.lastSize = 0
                self.AddDownloadBook(task.bookId, epsIndex, index, self.DownloadStCallBack, self.DownloadCallBack, self.DownloadCompleteCallBack, task.bookId, savePath=savePath, cleanFlag=task.cleanFlag, isInit=isInit)
            return
        elif st in [Str.Reading, Str.ReadingEps, Str.ReadingPicture, Str.Downloading]:
            task.statusMsg = st
            self.UpdateTableItem(task)
        else:
            self.SetNewStatus(task, task.Error)
        return

    def DownloadCallBack(self, downloadSize, _, taskId):
        task = self.downloadDict.get(taskId)
        if not task:
            return
        if task.status != task.Downloading:
            return
        addSize = max(0, downloadSize - task.lastSize)
        # task.downloadLen = addSize
        task.speed += addSize
        task.lastSize = downloadSize
        return

    def DownloadCompleteCallBack(self, data, msg, taskId):
        task = self.downloadDict.get(taskId)
        if not task:
            return
        if task.status != task.Downloading:
            return
        if msg == Status.Ok:
            newStatus = task.DownloadSucCallBack()
            self.SetNewStatus(task, newStatus)
            if newStatus == task.Downloading:
                epsId, index, savePath, isInit = task.GetDownloadPath()
                task.lastSize = 0
                self.AddDownloadBook(task.bookId, epsId, index, self.DownloadStCallBack, self.DownloadCallBack, self.DownloadCompleteCallBack, task.bookId, savePath=savePath, cleanFlag=task.cleanFlag, isInit=isInit)
            self.UpdateTableItem(task)
            self.UpdateTaskDB(task, immediate=(newStatus != task.Downloading))
        elif msg == Str.SpacePic:
            newStatus = task.DownloadFailCallBack()
            self.SetNewStatus(task, newStatus)
            if newStatus == task.Downloading:
                epsIndex, index, savePath, isInit = task.GetDownloadPath()
                task.lastSize = 0
                self.AddDownloadBook(task.bookId, epsIndex, index, self.DownloadStCallBack, self.DownloadCallBack,
                                     self.DownloadCompleteCallBack, task.bookId, savePath=savePath,
                                     cleanFlag=task.cleanFlag, isInit=isInit)
            self.UpdateTableItem(task)
            self.UpdateTaskDB(task, immediate=(newStatus != task.Downloading))
        else:
            self.SetNewStatus(task, task.Error)
        return

    @staticmethod
    def _ResolveDownloadBookMeta(task):
        categories = list(getattr(task, "categories", None) or [])
        tags = list(getattr(task, "tags", None) or [])
        if not categories and not tags and getattr(task, "bookId", ""):
            from tools.book import BookMgr
            bookInfo = BookMgr().GetBook(task.bookId)
            if bookInfo is not None:
                categories = list(getattr(bookInfo, "categories", None) or [])
                tags = list(getattr(bookInfo, "tags", None) or [])
                if categories:
                    task.categories = categories
                if tags:
                    task.tags = tags
        return categories, tags

    def StartItemConvert(self, task):
        assert isinstance(task, DownloadItem)
        newStatus = task.ConvertInit()
        self.SetNewCovertStatus(task, newStatus)
        if newStatus != task.Converting:
            return
        loadPath, savePath = task.GetConvertPath()
        categories, tags = self._ResolveDownloadBookMeta(task)
        otherParams = {
            "bookId": task.bookId,
            "type": "download",
            "categories": categories,
            "tags": tags,
        }
        self.AddConvertTaskByPath(loadPath, savePath, self.AddItemConvertBack, task.bookId, cleanFlag=task.cleanFlag, otherParams=otherParams)
        self.UpdateTaskDB(task)
        return

    def AddItemConvertBack(self, data, st, backParam, tick, modelIndex=0):
        task = self.downloadDict.get(backParam)
        if not task:
            return
        if task.convertStatus != task.Converting:
            return

        assert isinstance(task, DownloadItem)
        if st == Status.Ok:
            newState = task.ConvertSucCallBack(tick)
            self.SetNewCovertStatus(task, newState)
            if newState == task.Converting:
                loadPath, savePath = task.GetConvertPath()
                categories, tags = self._ResolveDownloadBookMeta(task)
                otherParams = {
                    "bookId": task.bookId,
                    "type": "download",
                    "categories": categories,
                    "tags": tags,
                }
                self.AddConvertTaskByPath(loadPath, savePath, self.AddItemConvertBack, task.bookId, cleanFlag=task.cleanFlag, otherParams=otherParams)
            self.UpdateTableItem(task)
            self.UpdateTaskDB(task, immediate=(newState != task.Converting))
        else:
            self.SetNewCovertStatus(task, task.Error, st)
