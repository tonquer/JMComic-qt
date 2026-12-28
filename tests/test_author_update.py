import os
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtWidgets import QApplication

import images_rc  # noqa: F401
from config import config
from config.setting import Setting
from qt_owner import QtOwner
from tools.book import BookInfo, FavoriteInfo
from tools.status import Status
from tools.str import Str
from view.user.author_update_view import AuthorUpdateView, _NormAuthor


def _make_book(bid, title, author, add_time, categories=None):
    b = BookInfo()
    b.baseInfo.bookId = str(bid)
    b.baseInfo.title = title
    b.baseInfo.author = author
    b.baseInfo.addTime = add_time
    b.baseInfo.category = list(categories or ["单本"])
    return b


class AuthorUpdateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        Str.Reload()

    def test_normalize_author_filters_placeholders_and_normalizes_script(self):
        self.assertEqual(_NormAuthor("未知"), "")
        self.assertEqual(_NormAuthor("Unknown"), "")
        self.assertEqual(_NormAuthor("   "), "")
        self.assertEqual(_NormAuthor("測試作者"), _NormAuthor("测试作者"))

    def test_pagination_search_author_filter_and_jump_spinbox_uncommitted(self):
        v = AuthorUpdateView()
        v.resize(960, 720)
        v.show()
        self.addCleanup(v.close)

        now = int(time.time())
        v._authorTotal = 2
        for i in range(45):
            author = "作者甲" if i % 2 == 0 else "作者乙"
            b = _make_book(f"id{i}", f"漫画标题{i}", author, now - i * 60)
            v._books[b.baseInfo.bookId] = b
            v._bookAuthor[b.baseInfo.bookId] = author
            v._bookAuthorKey[b.baseInfo.bookId] = _NormAuthor(author)
        v._RebuildAuthorFacets()
        v.Render(resetPage=True)

        self.assertEqual(v._pages, 3)
        self.assertEqual(v.bookList.count(), 20)

        # Jump via uncommitted spinBox lineEdit text
        v.spinBox.lineEdit().setText("2")
        v.JumpPage()
        self.assertEqual(v._page, 2)
        self.assertEqual(v.bookList.count(), 20)

        # Author filter panel lazy rebuild and apply
        v.ToggleAuthorFilter()
        self.assertFalse(v.authorScrollArea.isHidden())
        self.assertEqual(len(v._authorCheckboxes), 2)
        v._authorCheckboxes[_NormAuthor("作者乙")].setChecked(False)
        v.ApplyAuthorFilter()
        self.assertEqual(len(v._filteredBooks), 23)

        # Search filtering
        v.SearchTextChange("漫画标题0")
        self.assertEqual(len(v._filteredBooks), 1)

    def test_network_failures_do_not_advance_last_tick_or_last_refresh(self):
        v = AuthorUpdateView()
        self.addCleanup(v.close)
        old_tick = Setting.AuthorUpdateLastTick.value
        orig_user = config.LoginUserName
        config.LoginUserName = "tester"
        self.addCleanup(setattr, config, "LoginUserName", orig_user)
        self.addCleanup(Setting.AuthorUpdateLastTick.SetValue, old_tick)

        tasks = []
        with patch.object(v, "AddHttpTask", side_effect=lambda r, cb, bp=None: tasks.append((cb, bp))), \
             patch.object(QtOwner, "CheckShowMsg"):
            v.Refresh()
            self.assertEqual(len(tasks), 1)
            cb, bp = tasks[0]
            cb({"st": Status.NetError}, bp)

        self.assertFalse(v._running)
        self.assertEqual(v._lastRefresh, 0)
        self.assertEqual(Setting.AuthorUpdateLastTick.value, old_tick)

    def test_online_limits_persisted_and_enforced(self):
        old_fav = Setting.AuthorUpdateMaxFavPages.value
        old_auth = Setting.AuthorUpdateMaxAuthors.value
        self.addCleanup(Setting.AuthorUpdateMaxFavPages.SetValue, old_fav)
        self.addCleanup(Setting.AuthorUpdateMaxAuthors.SetValue, old_auth)

        v = AuthorUpdateView()
        self.addCleanup(v.close)
        v.favLimitSpin.setValue(5)
        v.authorLimitSpin.setValue(3)
        self.assertEqual(Setting.AuthorUpdateMaxFavPages.value, 5)
        self.assertEqual(Setting.AuthorUpdateMaxAuthors.value, 3)

        for i in range(10):
            v._AddAuthorCandidate(f"Author{i}", tick=100 + i)
        chosen = v._SelectOnlineAuthorKeys()
        self.assertEqual(len(chosen), 3)


if __name__ == "__main__":
    unittest.main()
