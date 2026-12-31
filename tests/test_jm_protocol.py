# -*- coding: utf-8 -*-
import ast
from datetime import datetime
import hashlib
import json
import os
import pickle
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from PySide6.QtGui import QImage

from tests._helpers import (
    ROOT,
    encrypt_jm_payload,
    make_encrypted_envelope,
    make_fake_task,
    make_striped_png,
)
from qt_owner import QtOwner
from server import req
from server.res import BaseRes
from server.server import Server, Task
import server.user_handler  # noqa: F401 - register @handler callbacks
from task.qt_task import TaskBase
from tools.jm_crypto import JmCryptoTool
from tools.jm_parser import JmParser
from tools.status import Status
from tools.str import Str
from tools.tool import ToolUtil
from tools.user import User


class JmCryptoAndSlicesTests(unittest.TestCase):
    def test_decode_resp_data_variants_and_errors(self):
        ts = 1700566805
        payload = json.dumps({"id": 123456, "title": "测试漫画", "tags": ["中文", "完结"]}, ensure_ascii=False)
        encoded = encrypt_jm_payload(payload, ts)
        self.assertEqual(JmCryptoTool.decode_resp_data(encoded, ts=ts), payload)

        # Explicit bytes + fallback APP_TOKEN_SECRET_2
        payload2 = json.dumps({"ok": True})
        enc2 = encrypt_jm_payload(payload2, ts, JmCryptoTool.APP_TOKEN_SECRET_2)
        self.assertEqual(
            JmCryptoTool.decode_resp_data(enc2.encode("ascii"), ts, JmCryptoTool.APP_TOKEN_SECRET_2),
            payload2,
        )
        self.assertEqual(JmCryptoTool.decode_resp_data(enc2, ts=ts), payload2)

        # Exact AES block boundary (16 bytes) & empty input
        block = "0123456789abcdef"
        self.assertEqual(JmCryptoTool.decode_resp_data(encrypt_jm_payload(block, 1700000000), ts=1700000000), block)
        self.assertEqual(JmCryptoTool.decode_resp_data("", ts=ts), "")
        self.assertEqual(JmCryptoTool.decode_resp_data(b"", ts=ts), "")

        # Wrong key raises
        with self.assertRaises((ValueError, UnicodeDecodeError)):
            JmCryptoTool.decode_resp_data(encoded, ts=ts + 1)

    def test_tokens_md5_and_segmentation_boundaries(self):
        ts = 1700566805
        token, tp = JmCryptoTool.token_and_tokenparam(ts, "2.1.17", JmCryptoTool.APP_TOKEN_SECRET_2)
        self.assertEqual(tp, "1700566805,2.1.17")
        self.assertEqual(token, hashlib.md5(f"{ts}{JmCryptoTool.APP_TOKEN_SECRET_2}".encode("utf-8")).hexdigest())

        tok3, tp3 = JmCryptoTool.token_and_tokenparam_v3(ts)
        self.assertEqual(tp3, f"{ts},{JmCryptoTool.APP_VERSION_DEFAULT}")
        self.assertEqual(tok3, hashlib.md5(f"{ts}{JmCryptoTool.APP_DATA_SECRET}".encode("utf-8")).hexdigest())

        with self.assertRaises(TypeError):
            JmCryptoTool.md5hex(12345)

        self.assertEqual(JmCryptoTool.get_segmentation_num(100, 220980, "00001"), 0)
        self.assertEqual(JmCryptoTool.get_segmentation_num(250000, 220980, "00001"), 10)
        d_421925 = hashlib.md5(b"42192500001").hexdigest()
        d_421926 = hashlib.md5(b"42192600001").hexdigest()
        self.assertEqual(JmCryptoTool.get_segmentation_num(421925, 220980, "00001"), (ord(d_421925[-1]) % 10) * 2 + 2)
        self.assertEqual(JmCryptoTool.get_segmentation_num(421926, 220980, "00001"), (ord(d_421926[-1]) % 8) * 2 + 2)

    def test_segmentation_picture_and_to_disk(self):
        raw = make_striped_png(20, 35)
        self.assertEqual(ToolUtil.SegmentationPicture(raw, 100, 220980, "00001"), raw)

        out10 = ToolUtil.SegmentationPicture(raw, 250000, 220980, "00001")
        self.assertNotEqual(out10, raw)
        q10 = QImage()
        self.assertTrue(q10.loadFromData(out10))
        self.assertEqual((q10.width(), q10.height()), (20, 35))
        self.assertEqual(q10.pixelColor(5, 1).getRgb()[:3], (0, 0, 255))
        self.assertEqual(q10.pixelColor(5, 33).getRgb()[:3], (255, 0, 0))

        with tempfile.TemporaryDirectory() as tmp:
            dst = os.path.join(tmp, "out.webp")
            self.assertTrue(ToolUtil.SegmentationPictureToDisk(raw, 250000, 220980, "00001", dst, "webp"))
            self.assertGreater(os.path.getsize(dst), 20)

        self.assertFalse(hasattr(ToolUtil, "_SegmentWithQt"))
        with patch("tools.image_codec.GetSrModule", return_value=None):
            with self.assertRaises(RuntimeError):
                ToolUtil.SegmentationPicture(raw, 250000, 220980, "00001")
            with tempfile.TemporaryDirectory() as tmp:
                dst = os.path.join(tmp, "out2.webp")
                with self.assertRaises(RuntimeError):
                    ToolUtil.SegmentationPictureToDisk(raw, 250000, 220980, "00001", dst, "webp")

    def test_no_pil_jmcomic_or_task_multi_remaining_in_src(self):
        pil_hits, jmcomic_hits, multi_hits = [], [], []
        for py in (ROOT / "src").rglob("*.py"):
            txt = py.read_text(encoding="utf-8", errors="ignore")
            rel = str(py.relative_to(ROOT))
            if "task_multi" in txt or "TaskMulti" in txt:
                multi_hits.append(rel)
            try:
                tree = ast.parse(txt)
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                names = (
                    [a.name for a in node.names]
                    if isinstance(node, ast.Import)
                    else ([node.module or ""] if isinstance(node, ast.ImportFrom) else [])
                )
                for name in names:
                    if name == "PIL" or name.startswith("PIL."):
                        pil_hits.append(rel)
                    if name == "jmcomic" or name.startswith("jmcomic."):
                        jmcomic_hits.append(rel)
        self.assertEqual(pil_hits, [], f"PIL still imported in: {pil_hits}")
        self.assertEqual(jmcomic_hits, [], f"jmcomic still imported in: {jmcomic_hits}")
        self.assertEqual(multi_hits, [], f"TaskMulti still referenced in: {multi_hits}")


class JmParserAndUserStateTests(unittest.TestCase):
    def test_str_check_and_toolutil_compat(self):
        Str.Reload()
        Str.CheckStr()
        for name in ("ParseBookInfo", "ParseLogin2", "ParseBookInfo2", "ParseReadBook2", "ParseBookComment"):
            self.assertIs(getattr(ToolUtil, name), getattr(JmParser, name))

    def test_parse_core_endpoints(self):
        books, total = JmParser.ParsePromoteListReq2(json.dumps({
            "total": "42",
            "list": [
                {"id": "422866", "name": "测试漫画", "author": "作者A", "category": {"title": "同人"}, "category_sub": {"title": "漢化"}}
            ],
        }))
        self.assertEqual((total, len(books), books[0].id, books[0].baseInfo.category), (42, 1, "422866", ["同人", "漢化"]))

        self.assertEqual(JmParser.ParseLikeReq2(json.dumps({"code": 200, "status": "success", "msg": "ok"})), (Status.Ok, "ok"))
        self.assertEqual(JmParser.ParseLikeReq2(json.dumps({"code": 200, "status": "fail", "msg": "dup"})), (Status.Error, "dup"))
        self.assertEqual(JmParser.ParseCommentDeleteReq2(json.dumps({"status": "ok", "msg": "del"})), (Status.Ok, "del"))
        self.assertEqual(JmParser.ParseDelHistoryReq2(json.dumps({"status": 1, "msg": "del"})), (Status.Ok, "del"))

        user = JmParser.ParseLogin2(json.dumps({
            "uid": "1874413", "username": "alice", "email": "alice@example.invalid",
            "s": "avs_val", "level": 8, "jwttoken": "jwt-xyz", "ad_free": True, "badges": ["vip"],
        }))
        self.assertEqual((user.uid, user.sessionId, user.adFree, user.badges), ("1874413", "avs_val", True, ["vip"]))

        self.assertEqual(JmParser.ParseAuthActionReq2("")[:2], (Status.Ok, ""))
        self.assertEqual(JmParser.ParseAuthActionReq2(json.dumps({"status": "ok", "msg": "sent"}))[:2], (Status.Ok, "sent"))
        self.assertEqual(JmParser.ParseFavoriteTagsReq2(json.dumps({"list": ["全彩", "中文"]})), ["全彩", "中文"])

        items, n_total = JmParser.ParseNotificationsReq2(json.dumps({"total": 2, "list": [{"id": "1", "read": 0}]}))
        self.assertEqual((n_total, items[0]["id"]), (2, "1"))

        t_books, t_cnt = JmParser.ParseAlbumTrackListReq2(json.dumps({"totalCnt": 9, "item": [{"id": "555", "name": "连载A"}]}))
        self.assertEqual((t_cnt, t_books[0].id), (9, "555"))

    def test_parse_cloud_tags_unread_sertrack_and_survey(self):
        self.assertEqual(
            JmParser.NormalizeFavoriteTags([
                {"tag": "全彩", "updated_at": "2026-04-01"},
                {"tag": "全彩", "updated_at": "2026-04-02"},
                {"tag": "  "},
                "純愛",
            ]),
            [{"tag": "全彩", "updated_at": "2026-04-01"}, {"tag": "純愛", "updated_at": ""}],
        )
        tb = JmParser.ParseTagBlockReq2(json.dumps({
            "editable": True, "last_confirm_at": "2026-04-01 10:00:00",
            "tag_list": [{"tag": "NTR", "blocked": True}, {"tag": "獵奇", "selected": True}, "純愛"],
        }))
        self.assertEqual(
            JmParser.NormalizeTagBlockList(tb["tag_list"]),
            [{"tag": "NTR", "blocked": True}, {"tag": "獵奇", "blocked": True}, {"tag": "純愛", "blocked": False}],
        )

        # Unread breakdown, legacy, and scalar fallback
        unread = JmParser.ParseNotificationsUnreadReq2(json.dumps({"comic_follow": 2, "site_notice": 1, "survey": 3}))
        self.assertEqual((unread["total"], JmParser.GetNotificationUnreadTotal(unread)), (6, 6))
        self.assertEqual(JmParser.ParseNotificationsUnreadReq2(json.dumps({"total": 5}))["total"], 5)
        self.assertEqual(JmParser.ParseNotificationsUnreadReq2("4")["total"], 4)

        # Sertrack variants
        self.assertTrue(JmParser.ParseAlbumSerTrackReq2("true")["tracked"])
        self.assertFalse(JmParser.ParseAlbumSerTrackReq2('"0"')["tracked"])
        self.assertTrue(JmParser.ParseAlbumSerTrackReq2(json.dumps({"is_tracking": 1}))["tracked"])
        self.assertFalse(JmParser.ParseAlbumSerTrackReq2(json.dumps({"track": 0}))["tracked"])

        # Survey open / completed / closed
        now = datetime(2026, 6, 15, 12, 0, 0)
        base = {
            "id": "9001", "type": "qpoll_survey", "title": "问卷",
            "start_at": "2026-06-01 00:00:00", "end_at": "2026-06-30 23:59:59",
            "is_qpolled": 0, "bonus_type": "jcoin", "bonus_type_cname": "JCoin", "bonus_value": 50,
            "notice_qpoll": [
                {"QID": 12, "content": "Q2", "status": "1", "sort": 2},
                {"QID": 11, "content": "Q1", "status": "1", "sort": 1},
                {"QID": 13, "content": "Hidden", "status": "0", "sort": 3},
            ],
            "answers": "",
        }
        open_s = JmParser.ParseNotificationSurvey(base, now=now)
        self.assertEqual((open_s["status"], [q["id"] for q in open_s["questions"]]), ("open", ["11", "12"]))
        self.assertEqual(JmParser.ParseNotificationSurvey(dict(base, is_qpolled=1, answers='{"11": 5}'), now=now)["status"], "completed")
        self.assertEqual(JmParser.ParseNotificationSurvey(dict(base, end_at="2026-06-10 00:00:00"), now=now)["status"], "closed")
        self.assertIsNone(JmParser.ParseNotificationSurvey({"id": "1", "type": "site_notice"}))

    def test_loads_json_with_trailing_php_warning_and_errors(self):
        trailing = "[2026-12-29 22:49:54] /www/wwwroot/18comic/tmp/logs/php_runtime.log 沒有寫入權限"
        url = "https://www.cdngwc.net/latest/?page=0&lang=CN"
        with patch("tools.jm_parser.Log.Warn") as mock_warn:
            obj = JmParser.LoadsJson(('{"code":200,"data":"abc"}' + trailing).encode("utf-8"), url=url, allowEmpty=False)
        self.assertEqual(obj, {"code": 200, "data": "abc"})
        mock_warn.assert_called_once()

        with patch("tools.jm_parser.Log.Warn") as mock_warn:
            self.assertEqual(JmParser.LoadsJson(b'\xef\xbb\xbf{"code":200}', url=url, allowEmpty=False), {"code": 200})
            mock_warn.assert_not_called()

        for bad in (b"502 Bad Gateway", b"<html>Error</html>", b'{"code":200,"data":"trunc'):
            with self.assertRaises(json.JSONDecodeError):
                JmParser.LoadsJson(bad, url=url, allowEmpty=False)
        with self.assertRaises(ValueError):
            JmParser.LoadsJson(b"", url=url, allowEmpty=False)

    def test_parse_book_info2_duplicate_sort_fields_and_book_mgr_cache(self):
        from tools.book import BookMgr

        Str.Reload()
        longName = "超长番外标题" * 20
        payload = {
            "id": 264793,
            "series_id": "264793",
            "name": "测试连载",
            "likes": "120",
            "total_views": "9999",
            "addtime": "1700000000",
            "price": "10",
            "purchased": "false",
            "author": ["作者甲"],
            "tags": ["全彩"],
            "works": ["原作"],
            "actors": ["角色"],
            "description": "简介",
            "comment_total": "15",
            "total_photos": "188",
            "liked": "0",
            "is_favorite": "1",
            "real_link": "https://example.invalid/real",
            "related_list": [
                {"id": 300001, "name": "相关本1", "author": "关联作者"},
                {"id": "300002", "name": "相关本2", "author": ["A", "B"]},
            ],
            "series": [
                {"id": 1000, "sort": "0", "name": "序章"},
                {"id": "1001", "sort": "1", "name": ""},
                {"id": "1002", "sort": "1", "name": ""},
                {"id": "1003", "sort": "1", "name": "番外"},
                {"id": "1004", "sort": "1.5", "name": "插曲"},
                {"id": "1005", "sort": "2", "name": ""},
                {"id": "1006", "sort": "3", "name": longName},
                {"id": "1007", "sort": "3", "name": longName},
            ],
        }
        book, isFav = JmParser.ParseBookInfo2(json.dumps(payload))
        self.assertTrue(isFav)
        self.assertEqual((book.id, book.baseInfo.price, book.baseInfo.purchased, book.baseInfo.isLiked), ("264793", 10, False, False))
        self.assertEqual((book.pageInfo.pages, book.baseInfo.realLink), (188, "https://example.invalid/real"))
        self.assertEqual(len(book.related_list), 2)
        self.assertEqual((book.related_list[0].id, book.related_list[0].baseInfo.author), ("300001", "关联作者"))
        self.assertEqual((book.related_list[1].baseInfo.author, book.related_list[1].baseInfo.authorList), ("A, B", ["A", "B"]))

        eps = book.pageInfo.epsInfo
        self.assertEqual(list(eps.keys()), list(range(8)))
        self.assertEqual((eps[0].epsId, eps[0].sort, eps[0].sortName, eps[0].title), ("1000", 0, "0", "第0话_序章"))
        self.assertEqual((eps[1].title, eps[2].title, eps[3].title), ("第1话 (1)", "第1话 (2)", "第1话_番外"))
        self.assertEqual((eps[4].sortName, eps[4].title, eps[5].title), ("1.5", "第1.5话_插曲", "第2话"))
        # Every episode maps to a distinct sanitized download directory name (including long truncated titles)
        saveNames = [ToolUtil.GetCanSaveName(eps[i].title).lower() for i in range(8)]
        self.assertEqual(len(saveNames), len(set(saveNames)))

        # Free comic with purchased="" and single-chapter images fallback
        singleBook, singleFav = JmParser.ParseBookInfo2({
            "id": "500001", "name": "单本", "price": "0", "purchased": "",
            "liked": True, "is_favorite": False, "images": ["00001.webp", "00002.webp"],
        })
        self.assertEqual((singleFav, singleBook.baseInfo.price, singleBook.baseInfo.purchased, singleBook.baseInfo.isLiked), (False, 0, True, True))
        self.assertEqual((singleBook.pageInfo.pages, singleBook.pageInfo.epsInfo[0].epsId, singleBook.pageInfo.epsInfo[0].sortName), (2, "500001", "1"))

        # Empty/malformed payload does not crash
        emptyBook, emptyFav = JmParser.ParseBookInfo2("")
        self.assertEqual((emptyBook.id, emptyFav, len(emptyBook.pageInfo.epsInfo)), ("", False, 1))

        # BookMgr.UpdateBookInfo syncs related_list and avoids cross-episode picture leakage on reorder/deletion
        mgr = BookMgr()
        oldBooks = dict(mgr.books)
        self.addCleanup(lambda: (mgr.books.clear(), mgr.books.update(oldBooks)))
        mgr.books.clear()

        listStub = JmParser.ParseBookInfo({"id": 264793, "name": "列表缓存"})
        mgr.UpdateBookInfoList([listStub])
        mgr.UpdateBookInfo("264793", book)
        cached = mgr.GetBook("264793")
        self.assertEqual(len(cached.related_list), 2)

        # Populate chapter pictures for epsId 1001 (index 1) and 1005 (index 5)
        cached.pageInfo.epsInfo[1].pictureUrl = {0: "/media/photos/1001/00001.webp"}
        cached.pageInfo.epsInfo[1].scrambleId = 220980
        cached.pageInfo.epsInfo[5].pictureUrl = {0: "/media/photos/1005/00001.webp"}
        cached.pageInfo.epsInfo[5].scrambleId = 220980

        # Refresh with reordered & trimmed series (1005 moved to index 0, new 1009 at index 1)
        refreshed, _ = JmParser.ParseBookInfo2({
            "id": "264793", "name": "测试连载", "price": "10", "purchased": True,
            "series": [
                {"id": "1005", "sort": "2", "name": ""},
                {"id": "1009", "sort": "3", "name": "新章"},
            ],
        })
        mgr.UpdateBookInfo("264793", refreshed)
        cached = mgr.GetBook("264793")
        self.assertEqual(list(cached.pageInfo.epsInfo.keys()), [0, 1])
        self.assertTrue(cached.baseInfo.purchased)
        self.assertEqual(cached.pageInfo.epsInfo[0].epsId, "1005")
        self.assertEqual(cached.pageInfo.epsInfo[0].pictureUrl, {0: "/media/photos/1005/00001.webp"})
        self.assertEqual(cached.pageInfo.epsInfo[1].epsId, "1009")
        self.assertEqual(cached.pageInfo.epsInfo[1].pictureUrl, {})
        self.assertEqual(cached.pageInfo.epsInfo[1].scrambleId, 0)

    def test_user_level_favorite_tags_and_unread_cache(self):
        u = User()
        self.assertIsNone(u.GetLevelInt())
        u.level = "LV12"
        self.assertEqual(u.GetLevelInt(), 12)
        u.level = "bad"
        self.assertIsNone(u.GetLevelInt())

        u.SetFavoriteTags([{"tag": "全彩", "updated_at": "2026-01-01"}])
        u.AddFavoriteTagsCache(["純愛", "全彩"])
        self.assertEqual(u.GetFavoriteTagNames(), ["全彩", "純愛"])
        u.RemoveFavoriteTagsCache(["全彩"])
        self.assertEqual(u.GetFavoriteTagNames(), ["純愛"])

        u.SetUnreadNotifications({"comic_follow": 2, "site_notice": 1, "survey": 1})
        self.assertEqual(u.GetUnreadNotificationCount(), 4)
        u.Logout()
        self.assertEqual(u.favoriteTags, [])
        self.assertEqual(u.GetUnreadNotificationCount(), 0)


class JmApiHandlersTests(unittest.TestCase):
    def test_new_requests_registered_headers_tokens_and_auto_lang(self):
        handlers = Server().handler
        for cls in (
            req.GetPromoteListReq2, req.LikeReq2, req.DelCommentReq2, req.DelHistoryReq2,
            req.LogoutReq2, req.RegisterReq2, req.RegisterConfirmReq2, req.ForgotPasswordReq2,
            req.GetFavoriteTagsReq2, req.UpdateFavoriteTagsReq2, req.GetTagBlockReq2, req.SaveTagBlockReq2,
            req.GetNotificationsReq2, req.UpdateNotificationReq2, req.GetNotificationsUnreadReq2,
            req.PostSurveyReq2, req.GetAlbumSerTrackReq2, req.ToggleAlbumSerTrackReq2, req.GetAlbumTrackListReq2,
        ):
            self.assertIn(cls.__name__, handlers)

        # JSON body, masking, v3 vs v2 token
        r_tb = req.SaveTagBlockReq2(["NTR", "重口"])
        self.assertEqual((r_tb.method, json.loads(r_tb.json)), ("POST_JSON", {"tags": ["NTR", "重口"]}))
        r_reg = req.RegisterReq2("bob", "bob@example.invalid", "pw123", "pw123")
        self.assertNotIn("pw123", r_reg.GetPri())

        r_api = req.GetIndexInfoReq2()
        self.assertEqual(r_api.headers["token"], JmCryptoTool.token_and_tokenparam_v3(r_api.now, req.GlobalConfig.HeaderVer.value)[0])
        r_scr = req.GetBookEpsScrambleReq2("100", 0, "100")
        self.assertEqual(
            r_scr.headers["token"],
            JmCryptoTool.token_and_tokenparam(r_scr.now, req.GlobalConfig.HeaderVer.value, JmCryptoTool.APP_TOKEN_SECRET_2)[0],
        )

        # Auto lang param for API GET only
        old_lang = QtOwner().language
        self.addCleanup(setattr, QtOwner(), "language", old_lang)
        QtOwner().language = 2
        self.assertEqual(parse_qs(urlsplit(req.GetHistoryReq2(page=1).url).query).get("lang"), ["TW"])
        self.assertNotIn("lang=", req.DelHistoryReq2("422866").url)
        self.assertEqual(req.ServerReq._EnsureLangParam("https://example.invalid/a?lang=&x=1", "TW"), "https://example.invalid/a?lang=TW&x=1")

    def test_handlers_encrypted_dispatch_and_php_warning_compat(self):
        trailing = b"[2026-12-29 22:49:54] php_runtime.log permission denied"
        emitted = []
        fake_task_obj = SimpleNamespace(taskBack=SimpleNamespace(emit=lambda bp, raw: emitted.append((bp, pickle.loads(raw)))))

        with patch("server.user_handler.TaskBase.taskObj", fake_task_obj), patch("tools.jm_parser.Log.Warn") as mock_warn:
            for r, payload, extra in (
                (req.GetAlbumTrackListReq2(page=1), {"totalCnt": 3, "item": [{"id": "999", "name": "追更本"}]}, b""),
                (req.GetLatestInfoReq2(0), [{"id": "422866", "name": "最新", "author": "A", "category": {"title": "同人"}}], trailing),
                (req.GetNotificationsUnreadReq2(), {"total": 3, "comic_follow": 2, "site_notice": 1}, trailing),
            ):
                t = Task(r, backParam=100)
                body = make_encrypted_envelope(payload, r.now) + extra
                t.res = BaseRes(SimpleNamespace(content=body, text=body.decode("utf-8"), status_code=200), False)
                Server().handler[r.__class__.__name__](t)

        self.assertEqual([e[1]["st"] for e in emitted], [Status.Ok, Status.Ok, Status.Ok])
        self.assertEqual(emitted[0][1]["bookList"][0].id, "999")
        self.assertEqual(emitted[1][1]["bookList"][0].id, "422866")
        self.assertEqual(emitted[2][1]["unread"]["total"], 3)
        self.assertEqual(mock_warn.call_count, 2)

    def test_action_handlers_auth_tag_block_and_survey(self):
        emitted = []
        with patch.object(TaskBase.taskObj, "taskBack") as mock_sig:
            mock_sig.emit.side_effect = lambda bp, raw: emitted.append((bp, pickle.loads(raw)))

            # Auth action ok & error
            r_ok = req.RegisterReq2("bob", "bob@example.invalid", "pw123", "pw123")
            t_ok = Task(r_ok, backParam=1)
            b_ok = make_encrypted_envelope({"status": "ok", "msg": "註冊成功"}, r_ok.now)
            t_ok.res = BaseRes(SimpleNamespace(content=b_ok, text=b_ok.decode("utf-8"), status_code=200), False)
            Server().handler["RegisterReq2"](t_ok)
            self.assertEqual((emitted[-1][1]["st"], emitted[-1][1]["msg"]), (Status.Ok, "註冊成功"))

            r_err = req.ForgotPasswordReq2("bad@example.invalid")
            t_err = Task(r_err, backParam=2)
            b_err = make_encrypted_envelope(None, r_err.now, code=400, error_msg="信箱不存在")
            t_err.res = BaseRes(SimpleNamespace(content=b_err, text=b_err.decode("utf-8"), status_code=200), False)
            Server().handler["ForgotPasswordReq2"](t_err)
            self.assertEqual((emitted[-1][1]["st"], emitted[-1][1]["msg"]), (Status.Error, "信箱不存在"))

            # SaveTagBlockReq2: code 200 without status, status=error, code=400 with data.msg
            tb_handler = Server().handler["SaveTagBlockReq2"]
            for code, payload, exp_st, key, exp_msg in (
                (200, {"msg": "成功設置"}, Status.Ok, "message", "成功設置"),
                (200, {"status": "error", "msg": "冷卻中"}, Status.Error, "errorMsg", "冷卻中"),
                (400, {"msg": "等級不足"}, Status.Error, "errorMsg", "等級不足"),
            ):
                r = req.SaveTagBlockReq2(["NTR"])
                tb_handler(make_fake_task(r, {"code": code, "errorMsg": "", "data": encrypt_jm_payload(payload, r.now)}))
                self.assertEqual((emitted[-1][1]["st"], emitted[-1][1][key]), (exp_st, exp_msg))

            # PostSurveyReq2: ok / completed / fail
            survey_handler = Server().handler["PostSurveyReq2"]
            r_sv = req.PostSurveyReq2("9001", {"11": "5"})
            self.assertIn("survey_id=9001", r_sv.params)
            for payload, exp_st, exp_s in (
                ({"status": "ok", "msg": "提交成功", "answers": {"11": "5"}}, Status.Ok, "ok"),
                ({"status": "completed", "answers": {"11": "3"}}, Status.Ok, "completed"),
                ({"status": "fail", "msg": "已結束"}, Status.Error, "fail"),
            ):
                survey_handler(make_fake_task(r_sv, {"code": 200, "data": encrypt_jm_payload(payload, r_sv.now)}))
                self.assertEqual((emitted[-1][1]["st"], emitted[-1][1].get("surveyStatus")), (exp_st, exp_s))

    def test_host_discovery_crypto_polling_and_backup_fallback(self):
        from config.global_config import GlobalConfig

        # Built-in backup hostCode decrypts to APK v2.1.17 expected hosts
        backup = JmCryptoTool.get_backup_host_config()
        self.assertEqual(
            GlobalConfig.ExtractHostDiscoveryUrls(backup),
            [
                "https://www.cdnaspa.vip",
                "https://www.cdnaspa.club",
                "https://www.cdnplaystation6.vip",
                "https://www.cdnplaystation6.cc",
            ],
        )

        # Multi-node discovery URLs (c02 -> c01 -> c03) & clean request headers
        r = req.GetJmServerReq()
        self.assertEqual(r.url, "https://rup4a04-c02.tos-cn-hongkong.bytepluses.com/newsvr-2025.txt")
        self.assertEqual(
            r.resetUrl,
            [
                "https://rup4a04-c01.tos-ap-southeast-1.bytepluses.com/newsvr-2025.txt",
                "https://rup4a04-c03.tos-cn-beijing.bytepluses.com.cn/newsvr-2025.txt",
            ],
        )
        self.assertEqual(r.resetCnt, 2)
        self.assertNotIn("token", r.headers)
        self.assertNotIn("authorization", r.headers)
        self.assertEqual(r.cookies, {})

        handler_fn = Server().handler["GetJmServerReq"]
        emitted = []
        with patch.object(TaskBase.taskObj, "taskBack") as mock_sig:
            mock_sig.emit.side_effect = lambda bp, raw: emitted.append((bp, pickle.loads(raw)))

            # 1) Online 200 encrypted payload succeeds
            online_payload = {
                "Server": ["www.new-api-1.cc", "https://www.new-api-2.cc/"],
                "jm3_Server": [["www.new-api-1.cc", "線路1"], ["www.new-api-2.cc", "線路2"]],
            }
            enc = encrypt_jm_payload(online_payload, "", JmCryptoTool.API_DOMAIN_SERVER_SECRET)
            t_ok = Task(req.GetJmServerReq(), backParam=10)
            t_ok.res = BaseRes(SimpleNamespace(content=enc.encode("utf-8"), text=enc, status_code=200), False)
            handler_fn(t_ok)
            self.assertEqual(emitted[-1][1]["st"], Status.Ok)
            self.assertEqual(emitted[-1][1]["source"], "online")
            self.assertFalse(emitted[-1][1]["isBackup"])
            self.assertEqual(emitted[-1][1]["domains"], ["https://www.new-api-1.cc", "https://www.new-api-2.cc"])

            # 2) HTTP 404 on c02 retries next node (c01) via Server().Send
            r_retry = req.GetJmServerReq()
            r_retry.resetCnt -= 1  # simulate first attempt decrement
            t_404 = Task(r_retry, backParam=11)
            t_404.res = BaseRes(SimpleNamespace(content=b"not found", text="not found", status_code=404), False)
            sent_reqs = []
            with patch.object(Server(), "Send", side_effect=lambda rq, backParam="": sent_reqs.append((rq.url, backParam))):
                handler_fn(t_404)
            self.assertEqual(sent_reqs, [("https://rup4a04-c01.tos-ap-southeast-1.bytepluses.com/newsvr-2025.txt", 11)])

            # 3) All nodes exhausted falls back to built-in backup hostCode
            r_fail = req.GetJmServerReq()
            r_fail.resetCnt = -1
            t_fail = Task(r_fail, backParam=12)
            t_fail.status = Status.TimeOut
            handler_fn(t_fail)
            self.assertEqual(emitted[-1][1]["st"], Status.Ok)
            self.assertEqual(emitted[-1][1]["source"], "backup")
            self.assertTrue(emitted[-1][1]["isBackup"])
            self.assertEqual(emitted[-1][1]["errorSt"], Status.TimeOut)
            self.assertEqual(len(emitted[-1][1]["domains"]), 4)

            # 4) allowBackup=False returns error without backup
            r_nobak = req.GetJmServerReq(allowBackup=False)
            r_nobak.resetCnt = -1
            t_nobak = Task(r_nobak, backParam=13)
            t_nobak.status = Status.NetError
            handler_fn(t_nobak)
            self.assertEqual(emitted[-1][1]["st"], Status.NetError)
            self.assertFalse(emitted[-1][1]["isBackup"])


if __name__ == "__main__":
    unittest.main()
