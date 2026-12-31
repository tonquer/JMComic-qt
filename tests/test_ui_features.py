# -*- coding: utf-8 -*-
import time
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QKeyEvent, QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialogButtonBox, QLabel, QLineEdit, QPushButton, QWidget

from tests._helpers import ROOT, SettingsGuardMixin, ensure_qapp
from component.dialog.base_mask_dialog import BaseMaskDialog
from component.dialog.bika_message_dialog import BikaMessageDialog
from component.dialog.show_close_dialog import ShowCloseDialog
from component.label.comic_label import ComicLabel
from component.list.tag_list_widget import TagListWidget
from component.list.user_list_widget import UserListWidget
from component.widget.comment_item_widget import CommentItemWidget
from component.widget.comment_widget import CommentWidget
from component.widget.navigation_widget import NavigationWidget
from config import config
from config.setting import Setting
from qt_owner import QtOwner
from server import req
from tools.book import BookInfo, CommentInfo
from tools.status import Status
from view.download.download_dir_view import DownloadDirView
from view.download.download_format_widget import DownloadFormatWidget
from view.help.help_log_widget import HelpLogWidget
from view.nas.nas_add_view import NasAddView
from view.setting.setting_sr_select_view import SettingSrSelectView
from view.tool.forbid_words_view import ForbidWordsView
from view.tool.local_fold_view import LocalFoldView
from view.user.author_update_view import AuthorUpdateView, _NormAuthor
from view.user.favorite_view import FavoriteView
from view.user.local_favorite_fold_view import LocalFavoriteFoldView
from view.user.login_new_view import LoginNewView


def _layout_buttons(layout):
    return [
        layout.itemAt(i).widget()
        for i in range(layout.count())
        if isinstance(layout.itemAt(i).widget(), QPushButton)
    ]


def _make_comment(cid, name, content, subs=None):
    c = CommentInfo()
    c.id, c.name, c.content, c.date, c.level, c.title, c.like = cid, name, content, "2026-12-20", 5, "骑士", 3
    c.subComments = list(subs or [])
    return c


class DialogThemeAndWidgetTests(SettingsGuardMixin, unittest.TestCase):
    reset_settings_to_default = True

    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapp(reload_str=True)

    def setUp(self):
        super().setUp()
        self.parent = QWidget()
        self.parent.resize(1000, 700)
        self.addCleanup(self.parent.deleteLater)

    def test_dialog_button_order_modes_and_dynamic_sync(self):
        Setting.DialogButtonStyle.SetValue(1)
        self.assertTrue(BaseMaskDialog.IsConfirmOnLeft())
        Setting.DialogButtonStyle.SetValue(2)
        self.assertFalse(BaseMaskDialog.IsConfirmOnLeft())
        Setting.DialogButtonStyle.SetValue(0)
        with patch("component.dialog.base_mask_dialog.sys.platform", "win32"):
            self.assertTrue(BaseMaskDialog.IsConfirmOnLeft())
        with patch("component.dialog.base_mask_dialog.sys.platform", "darwin"):
            self.assertFalse(BaseMaskDialog.IsConfirmOnLeft())
        with patch("component.dialog.base_mask_dialog.sys.platform", "linux"):
            style = self.app.style()
            for hint, expected in (
                (QDialogButtonBox.ButtonLayout.WinLayout.value, True),
                (QDialogButtonBox.ButtonLayout.MacLayout.value, False),
            ):
                with patch.object(style, "styleHint", return_value=hint):
                    self.assertIs(expected, BaseMaskDialog.IsConfirmOnLeft())

        Setting.DialogButtonStyle.SetValue(1)
        dialogs = [
            (BikaMessageDialog(self.parent, "标题", "内容"), lambda d: (d.confirmButton, d.cancelButton)),
            (ShowCloseDialog(self.parent), lambda d: (d.button, d.cancelButton)),
            (SettingSrSelectView(self.parent), lambda d: (d.saveButton, d.closeButton)),
            (DownloadDirView(self.parent), lambda d: (d.saveDir, d.closeButton)),
            (DownloadFormatWidget(self.parent), lambda d: (d.saveButton, d.closeButton)),
        ]
        for dlg, get_pair in dialogs:
            self.addCleanup(dlg.deleteLater)
            ok_btn, cancel_btn = get_pair(dlg)
            btns = _layout_buttons(dlg._footerConfig[0])
            self.assertEqual((ok_btn.property("variant"), ok_btn.isDefault(), ok_btn.shortcut()), ("primary", True, QKeySequence()))
            self.assertLess(btns.index(ok_btn), btns.index(cancel_btn))

        Setting.DialogButtonStyle.SetValue(2)
        for dlg, get_pair in dialogs:
            ok_btn, cancel_btn = get_pair(dlg)
            dlg.SyncFooterButtonOrder()
            btns = _layout_buttons(dlg._footerConfig[0])
            self.assertLess(btns.index(cancel_btn), btns.index(ok_btn))

    def test_nas_fold_forbid_and_tag_list_widgets(self):
        Setting.DialogButtonStyle.SetValue(1)
        nas = NasAddView(self.parent)
        self.addCleanup(nas.deleteLater)
        self.assertEqual(nas.passEdit.echoMode(), QLineEdit.EchoMode.Password)
        nas.comboBox.setCurrentIndex(2)
        self.assertTrue(nas.label_user.isHidden() and nas.label_address.isHidden())

        fake_owner = MagicMock(categoryBook={"分类A": []}, bookCategory={})
        local_fold = LocalFoldView(self.parent, fake_owner, bookId="b1")
        self.addCleanup(local_fold.deleteLater)
        local_fold.SwitchEdit()
        self.assertEqual((local_fold.editButton.text(), local_fold.closeButton.text()), ("完成编辑", "关闭"))
        with patch.object(local_fold, "close") as mock_close:
            local_fold._MoveBookToFold()
            mock_close.assert_called_once()

        # ForbidWordsView checkbox click sync
        fv = ForbidWordsView(self.parent, fake_owner)
        self.addCleanup(fv.deleteLater)
        fv.AddItem("耽美花園", isDef=True)
        fv.show()
        self.app.processEvents()
        item = fv.listWidget.item(0)
        rect = fv.listWidget.visualItemRect(item)
        QTest.mouseClick(fv.listWidget.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(rect.left() + 10, rect.center().y()))
        self.app.processEvents()
        self.assertTrue(item.isSelected() and item.checkState() == Qt.CheckState.Checked)

        # LocalFavoriteFoldView & TagListWidget blank guard
        fake_fav = MagicMock(fidBookList={}, folderDict={"f1": "测试夹"})
        with patch.object(QtOwner(), "_owner", return_value=MagicMock(localFavoriteView=fake_fav)):
            fav_fold = LocalFavoriteFoldView(self.parent, bookIds="b1")
            self.addCleanup(fav_fold.deleteLater)
            self.assertEqual(_layout_buttons(fav_fold.horizontalLayout_2), [fav_fold.saveButton, fav_fold.closeButton])

        tags = TagListWidget(None)
        self.addCleanup(tags.close)
        self.assertIsNone(tags.AddItem(""))
        self.assertIsNone(tags.AddItem("   "))
        self.assertIsNotNone(tags.AddItem("全彩"))
        self.assertEqual(tags.count(), 1)

    def test_themes_semantic_colors_help_log_and_multiline_comment(self):
        for name in ("dark_orange", "dark_pink", "light_orange", "light_pink"):
            qss = (ROOT / "res" / "theme" / f"{name}.qss").read_text(encoding="utf-8")
            self.assertIn("PicACG-qt Modern Theme", qss)
            self.assertNotIn("{primary}", qss)

        Setting.ThemeIndex.autoValue = 1
        Setting.ThemeColorIndex.SetValue(0)
        self.assertEqual((QtOwner().GetSemanticColor("primary"), QtOwner().GetSemanticColor("danger")), ("#FF8A1F", "#EF4444"))

        log_w = HelpLogWidget()
        self.addCleanup(log_w.deleteLater)
        log_w.AddLog(20, "info https://example.com")
        self.assertNotIn("#ff4081", log_w.textBrowser.toHtml().lower())

        ComicLabel.ResetThemeCache()
        lbl = ComicLabel()
        self.addCleanup(lbl.deleteLater)
        lbl.SetSelect(True)
        self.assertIsNotNone(lbl.selectSvg)

        ul = UserListWidget(None)
        self.addCleanup(ul.deleteLater)
        ul.resize(700, 600)
        ul.show()
        ul.AddUserItem({"_id": "1", "content": "单行评论", "_user": {"_id": "u1", "name": "A", "level": 1, "title": "T"}, "likesCount": 1, "commentsCount": 1}, 1)
        ul.AddUserItem({"_id": "2", "content": "第一行\n\n第二行\nhttps://example.com\n第五行继续测试", "_user": {"_id": "u2", "name": "B", "level": 3, "title": "T"}, "likesCount": 2, "commentsCount": 2}, 2)
        self.app.processEvents()
        s1 = ul.item(1).sizeHint().height()
        self.assertGreater(s1, ul.item(0).sizeHint().height() + 30)
        ul.resize(360, 600)
        self.app.processEvents()
        self.assertGreaterEqual(ul.item(1).sizeHint().height(), s1)


class InlineCommentAndAuthorUpdateTests(SettingsGuardMixin, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapp(reload_str=True)

    def test_inline_sub_comments_expand_reply_stale_and_legacy_fallback(self):
        cw = CommentWidget()
        cw.bookId = "12345"
        cw.resize(760, 600)
        cw.show()
        self.addCleanup(cw.close)

        parent_c = _make_comment("c1", "楼主", "主评论", subs=[_make_comment("s1", "回复1", "子评论")])
        item_w = cw.listWidget.AddUserItem(parent_c, 1, subCommentCallBack=cw.ToggleSubComment)
        self.app.processEvents()
        collapsed_h = cw.listWidget.item(0).sizeHint().height()

        item_w.OpenComment()
        self.app.processEvents()
        self.assertTrue(item_w.isSubCommentExpanded and len(item_w.subCommentPanel.rows) == 1)
        self.assertGreater(cw.listWidget.item(0).sizeHint().height(), collapsed_h)

        # Inline reply & Enter key does not trigger outer send
        sent = []
        with patch.object(cw, "AddHttpTask", side_effect=lambda r, cb, bp=None: sent.append((r, cb, bp))), \
             patch.object(QtOwner, "CheckShowMsg") as mock_msg:
            panel = item_w.subCommentPanel
            panel.replyInput.setText("一条内联回复")
            ev = QKeyEvent(QEvent.Type.ShortcutOverride, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier)
            self.assertTrue(panel.eventFilter(panel.replyInput, ev) and ev.isAccepted())

            panel._OnSendReplyClicked()
            self.assertIn("comment_id=c1", str(sent[0][0].params))
            sent[0][1]({"st": Status.Ok, "message": "ok"}, sent[0][2])
            self.assertEqual((len(panel.rows), panel.replyInput.text(), item_w.commentsCount), (2, "", 2))

            # Stale callback ignored after ClearCommentList
            panel.replyInput.setText("过期回复")
            panel._OnSendReplyClicked()
            cw.ClearCommentList()
            mock_msg.reset_mock()
            sent[-1][1]({"st": Status.Ok, "message": "ok"}, sent[-1][2])
            mock_msg.assert_not_called()

        # Standalone CommentItemWidget keeps legacy OpenSubComment fallback
        standalone = CommentItemWidget(None)
        standalone.id = "c99"
        standalone.commentList = [_make_comment("s9", "u", "hi")]
        with patch.object(QtOwner, "OpenSubComment") as mock_open:
            standalone.OpenComment()
            mock_open.assert_called_once_with("c99", standalone, standalone.commentList)

    def test_author_update_filter_pagination_limits_and_error_handling(self):
        self.assertEqual((_NormAuthor("未知"), _NormAuthor("Unknown"), _NormAuthor("   ")), ("", "", ""))
        self.assertEqual(_NormAuthor("測試作者"), _NormAuthor("测试作者"))

        v = AuthorUpdateView()
        v.resize(960, 720)
        v.show()
        self.addCleanup(v.close)

        now = int(time.time())
        v._authorTotal = 2
        for i in range(45):
            author = "作者甲" if i % 2 == 0 else "作者乙"
            b = BookInfo()
            b.baseInfo.bookId, b.baseInfo.title, b.baseInfo.author, b.baseInfo.addTime = f"id{i}", f"漫画标题{i}", author, now - i * 60
            v._books[b.baseInfo.bookId] = b
            v._bookAuthor[b.baseInfo.bookId] = author
            v._bookAuthorKey[b.baseInfo.bookId] = _NormAuthor(author)
        v._RebuildAuthorFacets()
        v.Render(resetPage=True)
        self.assertEqual((v._pages, v.bookList.count()), (3, 20))

        v.spinBox.lineEdit().setText("2")
        v.JumpPage()
        self.assertEqual(v._page, 2)

        v.ToggleAuthorFilter()
        v._authorCheckboxes[_NormAuthor("作者乙")].setChecked(False)
        v.ApplyAuthorFilter()
        self.assertEqual(len(v._filteredBooks), 23)
        v.SearchTextChange("漫画标题0")
        self.assertEqual(len(v._filteredBooks), 1)

        # Online limits persisted & enforced
        v.favLimitSpin.setValue(5)
        v.authorLimitSpin.setValue(3)
        self.assertEqual((Setting.AuthorUpdateMaxFavPages.value, Setting.AuthorUpdateMaxAuthors.value), (5, 3))
        for i in range(10):
            v._AddAuthorCandidate(f"Author{i}", tick=100 + i)
        self.assertEqual(len(v._SelectOnlineAuthorKeys()), 3)

        # Network error does not advance last_tick or last_refresh
        old_tick = Setting.AuthorUpdateLastTick.value
        orig_user = config.LoginUserName
        config.LoginUserName = "tester"
        self.addCleanup(setattr, config, "LoginUserName", orig_user)
        tasks = []
        with patch.object(v, "AddHttpTask", side_effect=lambda r, cb, bp=None: tasks.append((cb, bp))), \
             patch.object(QtOwner, "CheckShowMsg"):
            v.Refresh()
            tasks[0][0]({"st": Status.NetError}, tasks[0][1])
        self.assertEqual((v._running, v._lastRefresh, Setting.AuthorUpdateLastTick.value), (False, 0, old_tick))

    def test_auth_login_cards_logout_and_favorite_tabs_smoke(self):
        # LoginNewView native register / change-pwd cards + DoH IPv6 checkbox
        lv = LoginNewView()
        self.addCleanup(lv.deleteLater)
        self.addCleanup(lv.close)
        self.assertTrue(hasattr(lv, "dohIpv6Box") and lv.dohIpv6Box.text() == "优先使用IPv6")
        self.assertFalse(lv.registerMascotLabel.pixmap().isNull())
        self.assertFalse(lv.changePwdMascotLabel.pixmap().isNull())
        lv.userManagerWidget.SwitchMode(lv.userManagerWidget.MODE_FORGOT)
        self.assertEqual(lv.authActionStack.currentIndex(), 1)
        lv.userManagerWidget.PrefillConfirmUser("bob")
        self.assertEqual((lv.authActionStack.currentIndex(), lv.verfyEdit.text()), (0, "bob"))

        # Native logout dispatches LogoutReq2 with auth header & cookie before clearing session
        logout_reqs = []
        fake_nav = SimpleNamespace(
            AddHttpTask=logout_reqs.append,
            nameLabel=QLabel(), titleLabel=QLabel(), levelLabel=QLabel(), favorite=QLabel(), coins=QLabel(),
            _SetUserInfoVisible=lambda v: None, picLabel=SimpleNamespace(SetPicture=lambda b: None),
            signMap={}, signButton=QPushButton(), tmpSignView=None, pushButton=QPushButton(),
        )
        u = QtOwner().user
        old_state = (u.isLogin, u.jwttoken, u.sessionId, dict(u.cookie))
        self.addCleanup(lambda: (setattr(u, "isLogin", old_state[0]), setattr(u, "jwttoken", old_state[1]), setattr(u, "sessionId", old_state[2]), setattr(u, "cookie", old_state[3])))
        u.isLogin, u.jwttoken, u.sessionId, u.cookie = True, "jwt-t", "avs-t", {"AVS": "avs-t"}
        with patch("component.widget.navigation_widget.Setting.SaveSetting", lambda: None):
            NavigationWidget.Logout(fake_nav)
        self.assertIsInstance(logout_reqs[0], req.LogoutReq2)
        self.assertEqual((logout_reqs[0].headers.get("authorization"), logout_reqs[0].cookies.get("AVS")), ("Bearer jwt-t", "avs-t"))
        self.assertFalse(u.isLogin)

        # FavoriteView has 3 tabs (albums / tracked / favorite tags)
        fv = FavoriteView()
        self.addCleanup(fv.deleteLater)
        self.assertEqual(fv.tabWidget.count(), 3)

    def test_proxy_update_domains_no_change_and_confirm_cancel(self):
        from config.global_config import GlobalConfig
        from component.dialog.bika_message_dialog import BikaMessageDialog
        from tools.str import Str

        lv = LoginNewView()
        self.addCleanup(lv.deleteLater)
        self.addCleanup(lv.close)
        pw = lv.proxyWidget

        old_urls = GlobalConfig.Url2List.value[:]
        old_cdn = GlobalConfig.CdnApiUrl.value
        old_proxy = GlobalConfig.ProxyApiUrl.value
        old_enable_doh = Setting.EnableDoh.value
        def restore_cfg():
            GlobalConfig.Url2List.set_value(old_urls)
            GlobalConfig.CdnApiUrl.set_value(old_cdn)
            GlobalConfig.ProxyApiUrl.set_value(old_proxy)
            Setting.EnableDoh._value = old_enable_doh
        self.addCleanup(restore_cfg)

        self.assertTrue(hasattr(lv, "updateDomainButton"))
        self.assertEqual(lv.updateDomainButton.text(), Str.GetStr(Str.UpdateDomain))

        # Clicking button dispatches GetJmServerReq and disables button while in-flight
        dispatched = []
        with patch.object(lv, "AddHttpTask", side_effect=lambda rq, cb=None, backParam="": dispatched.append((rq, cb))):
            pw.UpdateDomains()
            pw.UpdateDomains()  # duplicate click ignored while in-flight
        self.assertEqual(len(dispatched), 1)
        self.assertIsInstance(dispatched[0][0], req.GetJmServerReq)
        self.assertFalse(lv.updateDomainButton.isEnabled())

        # 1) Unchanged domains -> toast no-update, no dialog
        msgs = []
        with patch.object(QtOwner(), "ShowMsg", side_effect=msgs.append), \
                patch.object(BikaMessageDialog, "Confirm") as mock_confirm:
            pw.UpdateDomainsBack({"st": Status.Ok, "domains": old_urls[:], "isBackup": False})
        self.assertTrue(lv.updateDomainButton.isEnabled())
        self.assertEqual(lv.updateDomainButton.text(), Str.GetStr(Str.UpdateDomain))
        mock_confirm.assert_not_called()
        self.assertEqual(msgs, [Str.GetStr(Str.DomainNoUpdate)])

        # 2) Changed domains + Cancel -> dialog shown with diff, config untouched
        new_urls = [
            "https://www.new1.vip",
            "https://www.new2.club",
            "https://www.new3.vip",
            "https://www.new4.cc",
        ]
        confirm_texts = []
        with patch.object(BikaMessageDialog, "Confirm", side_effect=lambda p, title, text, **kw: (confirm_texts.append(text), False)[1]) as mock_confirm, \
                patch.object(GlobalConfig, "SaveSetting") as mock_save:
            pw.UpdateDomainsBack({"st": Status.Ok, "domains": new_urls, "isBackup": False})
        mock_confirm.assert_called_once()
        self.assertIn("www.new1.vip", confirm_texts[0])
        self.assertIn("→", confirm_texts[0])
        mock_save.assert_not_called()
        self.assertEqual(GlobalConfig.Url2List.value, old_urls)

        # 3) Changed domains + Confirm -> updates GlobalConfig, persists, triggers DoH refresh, shows success toast
        msgs.clear()
        Setting.EnableDoh._value = 1
        lv.label_api_1.setText("50ms")
        with patch.object(BikaMessageDialog, "Confirm", return_value=True), \
                patch.object(GlobalConfig, "SaveSetting") as mock_save, \
                patch.object(pw, "InitDohDns") as mock_doh, \
                patch.object(QtOwner(), "ShowMsg", side_effect=msgs.append):
            pw.UpdateDomainsBack({"st": Status.Ok, "domains": new_urls, "isBackup": False})
        self.assertEqual(GlobalConfig.Url2List.value, new_urls)
        self.assertEqual(GlobalConfig.CdnApiUrl.value, "https://www.new1.vip")
        self.assertEqual(GlobalConfig.ProxyApiUrl.value, "https://www.new1.vip")
        self.assertEqual(lv.label_api_1.text(), "")
        mock_save.assert_called_once()
        mock_doh.assert_called_once()
        self.assertEqual(msgs, [Str.GetStr(Str.DomainUpdateSuc)])

        # 4) Failure shows error toast
        errs = []
        with patch.object(QtOwner(), "ShowError", side_effect=errs.append):
            pw.UpdateDomainsBack({"st": Status.NetError, "domains": []})
        self.assertEqual(len(errs), 1)
        self.assertIn(Str.GetStr(Status.NetError), errs[0])


if __name__ == "__main__":
    unittest.main()
