import os
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.modules.setdefault("images_rc", types.ModuleType("images_rc"))

from PySide6.QtWidgets import QApplication

from qt_owner import QtOwner
from server.state_db import StateDbWorker
from task.task_local import LocalData
from tools.book import BookInfo
from view.download.download_db import DownloadDb
from view.download.download_item import DownloadEpsItem, DownloadItem
from view.download.download_status import DownloadStatus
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
        cls.app = QApplication.instance() or QApplication([])

    def _drain(self):
        StateDbWorker().Flush()
        self.app.processEvents()

    def test_all_state_dbs_execute_on_background_worker_with_wal(self):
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
                    self.assertEqual(tname, "DB-State")
                    self.assertEqual(journal, "wal")
            finally:
                for db in dbs:
                    db.Close()

    def test_async_callback_dispatched_on_main_thread(self):
        db = LocalFavoriteDb(":memory:")
        self.addCleanup(db.Close)
        seen = []
        db.Submit(
            lambda conn: threading.current_thread().name,
            callback=lambda worker_name: seen.append((worker_name, threading.main_thread().ident)),
        )
        self._drain()
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][0], "DB-State")
        self.assertEqual(seen[0][1], threading.main_thread().ident)

    def test_local_favorite_async_pagination_batch_import_and_stale_discard(self):
        db = LocalFavoriteDb(":memory:")
        self.addCleanup(db.Close)
        books = []
        for i in range(45):
            b = BookInfo()
            b.baseInfo.bookId = f"jm{i:03}"
            b.baseInfo.title = f"測試標題{i}"
            b.baseInfo.author = "作者A"
            b.baseInfo.category = ["單本"]
            b.baseInfo.tagList = ["純愛"]
            b.pageInfo.des = "簡介"
            books.append(b)
        db.AddBooksBatchAsync(books)
        db.Flush()

        res = db.SearchFavorite(1, 0, 0, 0, "测试标题")
        self.assertEqual(len(res), 20)

        fav_ids, authors = db.LoadAuthorSummary()
        self.assertEqual(len(fav_ids), 45)
        self.assertEqual(len(authors), 45)

        patches = [patch.object(QtOwner, name) for name in ("ShowLoading", "CloseLoading", "ShowError", "ShowMsg")]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        with patch("view.user.local_favorite_view.LocalFavoriteDb", return_value=db):
            view = LocalFavoriteView()
        self.addCleanup(view.close)
        self._drain()
        self.assertEqual(len(view.allBookIds), 45)

        self.assertTrue(view.AddFidByName("精选"))
        fid = view.GetFidByName("精选")
        self.assertGreater(fid, 0)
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
        self.assertNotIn("jm001", view.allBookIds)
        self.assertEqual(len(db.LoadMeta()[0]), 43)

    def test_history_async_load_upsert_and_batch_delete(self):
        db = HistoryDb(":memory:")
        self.addCleanup(db.Close)
        db.UpsertHistory("b1", "title1", 0, 3, "http://u", "p", 100)
        with patch("view.history.history_view.HistoryDb", return_value=db):
            view = HistoryView()
        self.addCleanup(view.close)
        self._drain()
        self.assertIn("b1", view.history)
        view.AddHistory("b2", "title2", 1, 5, "http://u2", "p2")
        self._drain()
        self.assertIn("b2", db.LoadHistory())
        view.BatchDelCallBack(["b1", "b2"])
        self._drain()
        self.assertEqual(db.LoadHistory(), {})

    def test_download_coalesced_batch_flush_and_persistence(self):
        db = DownloadDb(":memory:")
        self.addCleanup(db.Close)
        status = DownloadStatus()
        status.db = db
        task = DownloadItem()
        task.bookId = "10086"
        task.title = "测试漫画"
        task.epsIds = [1]
        task.categories = ["单本"]
        task.tags = ["全彩"]
        eps = DownloadEpsItem()
        eps.bookId = "10086"
        eps.epsId = 1
        eps.epsTitle = "第1话"
        eps.picCnt = 10
        eps.curPreDownloadIndex = 4
        eps.dirty = True
        task.epsInfo[1] = eps
        task.dirty = True
        status.UpdateTaskDB(task, immediate=True)
        self._drain()
        loaded = db.LoadDownload(status)
        self.assertIn("10086", loaded)
        self.assertEqual(loaded["10086"].categories, ["单本"])
        self.assertEqual(loaded["10086"].tags, ["全彩"])
        self.assertEqual(loaded["10086"].epsInfo[1].curPreDownloadIndex, 4)

    def test_local_read_nas_and_batch_sr_async_roundtrip(self):
        lr_db = LocalReadDb(":memory:")
        self.addCleanup(lr_db.Close)
        d = LocalData()
        d.id = "loc1"
        d.title = "本地本"
        d.file = "/tmp/a.zip"
        lr_db.AddLoadLocalBookAsync(d)
        lr_db.AddCategoryAsync("分类A", "loc1")
        lr_db.Flush()
        cat_book, book_cat, books = lr_db.LoadAll()
        self.assertIn("loc1", books)
        self.assertIn("loc1", cat_book.get("分类A", []))

        nas_db = NasDb(":memory:")
        self.addCleanup(nas_db.Close)
        ni = NasInfoItem()
        ni.nasId = 1
        ni.title = "NAS1"
        nas_db.AddNasDBAsync(ni)
        nu = NasUploadItem()
        nu.nasId = 1
        nu.bookId = "100"
        nu.title = "T"
        nas_db.AddUploadDBAsync(nu)
        nas_db.Flush()
        nas_dict, up_dict = nas_db.LoadAll()
        self.assertIn(1, nas_dict)
        self.assertIn("1-100", up_dict)

        sr_db = BatchSrToolDb(":memory:")
        self.addCleanup(sr_db.Close)
        item = BatchSrItem()
        item.index = 1
        item.fileName = "01.jpg"
        item.path = "/tmp/01.jpg"
        sr_db.AddBatchSrItemAsync(item)
        sr_db.Flush()
        self.assertIn(1, sr_db.LoadBatchSrItem())

    def test_no_qtsql_remaining_in_src(self):
        src_root = ROOT / "src"
        hits = []
        for py in src_root.rglob("*.py"):
            txt = py.read_text(encoding="utf-8", errors="ignore")
            if "QtSql" in txt or "QSqlDatabase" in txt or "QSqlQuery" in txt:
                hits.append(str(py.relative_to(ROOT)))
        self.assertEqual(hits, [], f"QtSql still referenced in: {hits}")


if __name__ == "__main__":
    unittest.main()
