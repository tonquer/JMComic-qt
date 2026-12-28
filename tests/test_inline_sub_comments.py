import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication

import images_rc  # noqa: F401
from component.widget.comment_item_widget import CommentItemWidget
from component.widget.comment_widget import CommentWidget
from qt_owner import QtOwner
from tools.book import CommentInfo
from tools.status import Status
from tools.str import Str


def _make_comment(cid, name, content, subs=None):
    c = CommentInfo()
    c.id = cid
    c.name = name
    c.content = content
    c.date = "2026-12-20"
    c.level = 5
    c.title = "骑士"
    c.like = 3
    c.subComments = list(subs or [])
    return c


class InlineSubCommentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        Str.Reload()

    def test_click_comment_button_expands_inline_and_collapses(self):
        cw = CommentWidget()
        cw.resize(760, 600)
        cw.show()
        self.addCleanup(cw.close)

        sub1 = _make_comment("s1", "回复者1", "第一条子评论内容")
        sub2 = _make_comment("s2", "回复者2", "第二条子评论内容")
        parent_comment = _make_comment("c1", "楼主", "主评论内容", subs=[sub1, sub2])

        itemWidget = cw.listWidget.AddUserItem(parent_comment, 1, subCommentCallBack=cw.ToggleSubComment)
        self.app.processEvents()
        collapsed_h = cw.listWidget.item(0).sizeHint().height()

        itemWidget.OpenComment()
        self.app.processEvents()
        self.assertTrue(itemWidget.isSubCommentExpanded)
        self.assertIsNotNone(itemWidget.subCommentPanel)
        self.assertEqual(len(itemWidget.subCommentPanel.rows), 2)
        expanded_h = cw.listWidget.item(0).sizeHint().height()
        self.assertGreater(expanded_h, collapsed_h)

        # Collapse via button
        itemWidget.OpenComment()
        self.app.processEvents()
        self.assertFalse(itemWidget.isSubCommentExpanded)
        self.assertTrue(itemWidget.subCommentPanel.isHidden())

    def test_inline_reply_and_enter_key_do_not_trigger_outer_send(self):
        cw = CommentWidget()
        cw.bookId = "12345"
        cw.resize(760, 600)
        cw.show()
        self.addCleanup(cw.close)

        parent_comment = _make_comment("c1", "楼主", "主评论内容", subs=[])
        itemWidget = cw.listWidget.AddUserItem(parent_comment, 1, subCommentCallBack=cw.ToggleSubComment)
        itemWidget.OpenComment()
        self.app.processEvents()

        sent_requests = []
        with patch.object(cw, "AddHttpTask", side_effect=lambda r, cb, bp=None: sent_requests.append((r, cb, bp))), \
             patch.object(QtOwner, "CheckShowMsg"):
            panel = itemWidget.subCommentPanel
            panel.replyInput.setText("一条内联回复")
            # ShortcutOverride for Enter on replyInput must be accepted
            ev = QKeyEvent(QEvent.Type.ShortcutOverride, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier)
            self.assertTrue(panel.eventFilter(panel.replyInput, ev))
            self.assertTrue(ev.isAccepted())

            panel._OnSendReplyClicked()
            self.assertEqual(len(sent_requests), 1)
            r, cb, bp = sent_requests[0]
            self.assertIn("comment_id=c1", str(r.params))
            cb({"st": Status.Ok, "message": "ok"}, bp)
            self.assertEqual(len(panel.rows), 1)
            self.assertEqual(panel.replyInput.text(), "")
            self.assertEqual(itemWidget.commentsCount, 1)

    def test_stale_callback_ignored_after_clear(self):
        cw = CommentWidget()
        cw.bookId = "12345"
        parent_comment = _make_comment("c1", "楼主", "主评论", subs=[])
        itemWidget = cw.listWidget.AddUserItem(parent_comment, 1, subCommentCallBack=cw.ToggleSubComment)
        itemWidget.OpenComment()

        captured = []
        with patch.object(cw, "AddHttpTask", side_effect=lambda r, cb, bp=None: captured.append((cb, bp))), \
             patch.object(QtOwner, "CheckShowMsg") as mock_msg:
            itemWidget.subCommentPanel.replyInput.setText("回复")
            itemWidget.subCommentPanel._OnSendReplyClicked()
            cw.ClearCommentList()
            cb, bp = captured[0]
            cb({"st": Status.Ok, "message": "ok"}, bp)
            mock_msg.assert_not_called()

    def test_standalone_comment_item_keeps_legacy_fallback(self):
        w = CommentItemWidget(None)
        w.id = "c99"
        w.commentList = [_make_comment("s9", "u", "hi")]
        with patch.object(QtOwner, "OpenSubComment") as mock_open:
            w.OpenComment()
            mock_open.assert_called_once_with("c99", w, w.commentList)


if __name__ == "__main__":
    unittest.main()
