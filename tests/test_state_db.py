# -*- coding: utf-8 -*-
import os
import tempfile
import threading
import unittest
from unittest.mock import patch

from tests._helpers import ROOT, ensure_qapp
from config.setting import Setting
from qt_owner import QtOwner
from server.state_db import StateDbWorker
from task.task_local import LocalData
from tools.book import BookInfo
from view.download.download_db import DownloadDb
from view.download.download_item import DownloadEpsItem, DownloadItem
from view.download.download_status import DownloadStatus
from view.download.download_view import DownloadView
from view.history.history_db import HistoryDb
from view.history.history_view import HistoryView
from view.nas.nas_db import NasDb
from view.nas.nas_item import NasInfoItem, NasUploadItem
from view.tool.batch_sr_tool_db import BatchSrToolDb
from view.tool.batch_sr_tool_view import BatchSrItem
from view.tool.local_read_db import LocalReadDb
from view.user.local_favorite_db import LocalFavoriteDb
from view.user.local_favorite_view import LocalFavoriteView


class StateDbMigrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapp()

    def _drain(self):
        StateDbWorker().Flush()
        self.app.processEvents()

    def test_all_state_dbs_use_background_worker_wal_and_main_thread_callback(self):
        with tempfile.TemporaryDirectory() as tmp:
            dbs = [
                LocalFavoriteDb(os.path.join(tmp, "favorite.db")),
                HistoryDb(os.path.join(tmp, "history.db")),
                DownloadDb(os.path.join(tmp, "download.db")),
                LocalReadDb(os.path.join(tmp, "local_read.db")),
                NasDb(os.path.join(tmp, "nas.db")),
                BatchSrToolDb(os.path.join(tmp, "batch_sr_tool.db")),
            ]
            try:
                main_tid = threading.current_thread().ident
                for db in dbs:
                    tid, tname, journal = db.RunSync(
                        lambda conn: (
                            threading.current_thread().ident,
                            threading.current_thread().name,
                            conn.execute("PRAGMA journal_mode").fetchone()[0].lower(),
                        )
                    )
                    self.assertNotEqual(tid, main_tid)
                    self.assertEqual((tname, journal), ("DB-State", "wal"))

                seen = []
                dbs[0].Submit(
                    lambda conn: threading.current_thread().name,
                    callback=lambda name: seen.append((name, threading.current_thread().ident)),
                )
                self._drain()
                self.assertEqual(seen, [("DB-State", threading.main_thread().ident)])
            finally:
                for db in dbs:
                    db.Close()

    def test_local_favorite_async_pagination_batch_import_and_stale_discard(self):
        db = LocalFavoriteDb(":memory:")
        self.addCleanup(db.Close)
        books = []
        for i in range(45):
            b = BookInfo()
            b.baseInfo.bookId, b.baseInfo.title, b.baseInfo.author = f"jm{i:03}", f"測試標題{i}", "作者A"
            b.baseInfo.category, b.baseInfo.tagList, b.pageInfo.des = ["單本"], ["純愛"], "簡介"
            books.append(b)
        db.AddBooksBatchAsync(books)
        db.Flush()

        res = db.SearchFavorite(1, 0, 0, 0, "测试标题")
        self.assertEqual(len(res), 20)
        self.assertEqual(len(db.LoadAuthorSummary()[0]), 45)

        for name in ("ShowLoading", "CloseLoading", "ShowError", "ShowMsg"):
            p = patch.object(QtOwner, name)
            p.start()
            self.addCleanup(p.stop)
        with patch("view.user.local_favorite_view.LocalFavoriteDb", return_value=db):
            view = LocalFavoriteView()
        self.addCleanup(view.close)
        self._drain()
        self.assertEqual(len(view.allBookIds), 45)

        self.assertTrue(view.AddFidByName("精选"))
        fid = view.GetFidByName("精选")
        view.UpdateBookFid(["jm001", "jm002"], [fid])
        self._drain()
        self.assertEqual(db.LoadBookFold().get(fid), {"jm001", "jm002"})

        shown = []
        view.bookList.AddBookItemByBook = lambda book, **kwargs: shown.append(book.baseInfo.bookId)
        view._querySeq = 10
        view._OnPageLoaded((45, res), seq=9)
        self.assertEqual(shown, [])

        view.BatchDelCallBack(["jm001", "jm002"])
        self._drain()
        self.assertEqual(len(db.LoadMeta()[0]), 43)

    def test_history_download_local_nas_and_batch_sr_roundtrips(self):
        # History
        h_db = HistoryDb(":memory:")
        self.addCleanup(h_db.Close)
        h_db.UpsertHistory("b1", "title1", 0, 3, "http://u", "p", 100)
        with patch("view.history.history_view.HistoryDb", return_value=h_db):
            h_view = HistoryView()
        self.addCleanup(h_view.close)
        self._drain()
        self.assertIn("b1", h_view.history)
        h_view.AddHistory("b2", "title2", 1, 5, "http://u2", "p2")
        self._drain()
        self.assertIn("b2", h_db.LoadHistory())
        h_view.BatchDelCallBack(["b1", "b2"])
        self._drain()
        self.assertEqual(h_db.LoadHistory(), {})

        # Download coalesced flush
        d_db = DownloadDb(":memory:")
        self.addCleanup(d_db.Close)
        status = DownloadStatus()
        status.db = d_db
        task = DownloadItem()
        task.bookId, task.title, task.epsIds = "10086", "测试漫画", [1]
        task.categories, task.tags, task.dirty = ["单本"], ["全彩"], True
        eps = DownloadEpsItem()
        eps.bookId, eps.epsId, eps.epsTitle, eps.picCnt, eps.curPreDownloadIndex, eps.dirty = "10086", 1, "第1话", 10, 4, True
        task.epsInfo[1] = eps
        status.UpdateTaskDB(task, immediate=True)
        self._drain()
        loaded = d_db.LoadDownload(status)["10086"]
        self.assertEqual((loaded.categories, loaded.tags, loaded.epsInfo[1].curPreDownloadIndex), (["单本"], ["全彩"], 4))

        # LocalRead / NAS / BatchSR
        lr_db = LocalReadDb(":memory:")
        self.addCleanup(lr_db.Close)
        d = LocalData()
        d.id, d.title, d.file = "loc1", "本地本", "/tmp/a.zip"
        lr_db.AddLoadLocalBookAsync(d)
        lr_db.AddCategoryAsync("分类A", "loc1")
        lr_db.Flush()
        cat_book, _, books = lr_db.LoadAll()
        self.assertIn("loc1", books)
        self.assertIn("loc1", cat_book.get("分类A", []))

        nas_db = NasDb(":memory:")
        self.addCleanup(nas_db.Close)
        ni, nu = NasInfoItem(), NasUploadItem()
        ni.nasId, ni.title = 1, "NAS1"
        nu.nasId, nu.bookId, nu.title = 1, "100", "T"
        nas_db.AddNasDBAsync(ni)
        nas_db.AddUploadDBAsync(nu)
        nas_db.Flush()
        nas_dict, up_dict = nas_db.LoadAll()
        self.assertIn(1, nas_dict)
        self.assertIn("1-100", up_dict)

        sr_db = BatchSrToolDb(":memory:")
        self.addCleanup(sr_db.Close)
        item = BatchSrItem()
        item.index, item.fileName, item.path = 1, "01.jpg", "/tmp/01.jpg"
        sr_db.AddBatchSrItemAsync(item)
        sr_db.Flush()
        self.assertIn(1, sr_db.LoadBatchSrItem())

    def test_download_view_restores_saved_tasks_on_startup(self):
        with tempfile.TemporaryDirectory() as tmp:
            saved = DownloadItem()
            saved.bookId, saved.title, saved.epsIds = "100", "Saved Book", [0]
            db = DownloadDb(os.path.join(tmp, "download.db"))
            db.AddDownloadDBAsync(saved)
            db.Flush()
            db.Close()

            with patch.object(Setting, "GetStatePath", return_value=tmp), \
                    patch("view.download.download_view.QtOwner"):
                view = DownloadView()
                try:
                    self._drain()
                    self.assertEqual(list(view.downloadDict), ["100"])
                    self.assertEqual(view.tableWidget.rowCount(), 1)
                finally:
                    view.db.Close()
                    view.deleteLater()

    def test_no_qtsql_remaining_in_src(self):
        hits = [
            str(py.relative_to(ROOT))
            for py in (ROOT / "src").rglob("*.py")
            if any(k in py.read_text(encoding="utf-8", errors="ignore") for k in ("QtSql", "QSqlDatabase", "QSqlQuery"))
        ]
        self.assertEqual(hits, [], f"QtSql still referenced in: {hits}")


if __name__ == "__main__":
    unittest.main()
