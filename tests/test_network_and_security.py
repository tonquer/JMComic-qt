# -*- coding: utf-8 -*-
import asyncio
import importlib.util
import json
import os
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtGui import QCloseEvent

from tests._helpers import ROOT, SettingsGuardMixin, ensure_qapp
from component.dialog.show_close_dialog import ShowCloseDialog
from config.setting import Setting
from qt_owner import QtOwner
from server import Status, req
from server.session_pool import AsyncSessionPool
from server.user_handler import DnsOverHttpsReqHandler
from task.task_download import FileData
from task.task_upload import QtUpTask, TaskUpload
from task.upload_local import LocalClient
from task.upload_webdav import WebdavClient
from tools.singleton import Singleton
from tools.str import Str
from tools.tool import ToolUtil
from view.nas.nas_item import NasInfoItem
from view.user.login_proxy_new_widget import LoginProxyNewWidget


class SecurityNetworkAndDohTests(SettingsGuardMixin, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapp()
        QtOwner().SetApp(cls.app)

    def test_speed_test_ping_does_not_leak_user_token(self):
        for r in (req.SpeedTestPingReq("https://example.invalid"), req.SpeedTestPing2Req("https://example.invalid")):
            self.assertEqual(r.headers.get("authorization"), "")
            self.assertEqual(r.userName, "")
            self.assertEqual(r.cookies, {})

    def test_get_pri_masks_passwords_and_tokens_everywhere(self):
        with patch.object(Setting.LogIndex, "_value", 2):
            self.assertNotIn("login-secret-pw", req.LoginReq2("alice", "login-secret-pw").GetPri())
            token_req = req.ServerReq("https://example.invalid/?token=my-app-token", {"passwd": "secret-password"}, "GET")
            token_req.headers["token"] = "my-app-token"
            token_req.headers["Referer"] = "https://example.invalid/?token=my-app-token"
            pri = token_req.GetPri()
            self.assertNotIn("my-app-token", pri)
            self.assertNotIn("secret-password", pri)

        with patch.object(Setting.LogIndex, "_value", 1):
            self.assertNotIn("my-app-token", req.ServerReq("https://example.invalid/?token=my-app-token", {}, "GET").GetPri())

    def test_get_ech_config_req_reset_cnt(self):
        self.assertEqual(req.GetEchConfigReq("example.com", ["https://doh1", "https://doh2"]).resetCnt, 1)

    def test_ech_timer_timeout_does_not_refetch_doh(self):
        from view.user.login_new_view import LoginNewView
        calls = []
        fake_self = SimpleNamespace(
            InitEchConfig=lambda: calls.append("ech"),
            proxyWidget=SimpleNamespace(InitDohDns=lambda **kw: calls.append(("doh", kw))),
        )
        LoginNewView.HourTimeOut(fake_self)
        self.assertEqual(calls, ["ech"])

    def test_session_pool_no_thrash_on_non_api_and_no_toctou_leak(self):
        async def run():
            created = []

            class FakeSession:
                def __init__(self):
                    self.closed = False
                    created.append(self)

                async def close(self):
                    await asyncio.sleep(0.01)
                    self.closed = True

            pool = AsyncSessionPool("test", maxSessions=2)
            pool._CreateSession = lambda request, maxClients=None: FakeSession()

            api_req = SimpleNamespace(isApi=True, userName="userA", isH3=False, ipList=["1.1.1.1"], curl_opt={})
            non_api_req = SimpleNamespace(isApi=False, userName="", isH3=False, ipList=["2.2.2.2"], curl_opt={})

            e1 = await pool.Acquire(api_req)
            await pool.Release(e1)
            e2 = await pool.Acquire(non_api_req)
            await pool.Release(e2)
            self.assertFalse(e1.retired)
            self.assertFalse(e1.session.closed)

            new_req = SimpleNamespace(isApi=True, userName="userA", isH3=False, ipList=["3.3.3.3"], curl_opt={})
            a, b = await asyncio.gather(pool.Acquire(new_req), pool.Acquire(new_req))
            self.assertIs(a, b)
            self.assertEqual(a.activeCount, 2)
            await pool.Release(a)
            await pool.Release(b)
            await pool.CloseAll()
            self.assertTrue(all(s.closed for s in created))

        asyncio.run(run())

    def test_dns_over_https_aaaa_parse_and_ipv4_fallback(self):
        r = req.DnsOverHttpsReq("www.cdnbtd.cc", ["https://doh1.example/dns-query"], preferIpv6=True)
        self.assertEqual((r.recordType, r.fallbackToIpv4), ("AAAA", True))
        self.assertEqual(
            req.DnsOverHttpsReq.ParseAnswerIps([
                {"type": 28, "data": "2606:4700::1"}, {"type": 28, "data": "::1"}, {"type": 1, "data": "1.2.3.4"},
            ], "AAAA"),
            ["2606:4700::1"],
        )
        self.assertEqual(
            req.DnsOverHttpsReq.ParseAnswerIps([{"type": 28, "data": "2606:4700::1"}, {"type": 1, "data": "1.2.3.4"}], "A"),
            ["1.2.3.4"],
        )

        # Handler triggers direct IPv4 fallback when AAAA answer is empty
        payload = json.dumps({"Status": 0, "Answer": []}).encode("utf-8")
        task = SimpleNamespace(
            req=r, status=Status.Ok, backParam="bp1",
            res=SimpleNamespace(GetText=lambda: payload.decode(), raw=SimpleNamespace(status_code=200, content=payload)),
        )
        sent = []
        with patch("server.user_handler.Server") as mock_srv:
            mock_srv.return_value.Send.side_effect = lambda rq, backParam=None: sent.append((rq, backParam))
            DnsOverHttpsReqHandler()(task)
        self.assertEqual([(sent[0][0].recordType, sent[0][1])], [("A", "bp1")])

        self.assertEqual(LoginProxyNewWidget._FormatRouteIpSummary(["2606:4700::1", "2606:4700::2"]), "2606:4700::1 +1")
        self.assertEqual(LoginProxyNewWidget._FormatRouteIpSummary(["1.2.3.4", "5.6.7.8"]), "1.2.3.4, 5.6.7.8")


class StorageToolAndCloseTests(SettingsGuardMixin, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapp()
        QtOwner().SetApp(cls.app)

    def test_get_can_save_name_and_strict_ip_validation(self):
        self.assertEqual(ToolUtil.GetCanSaveName(".. "), "_")
        self.assertEqual(ToolUtil.GetCanSaveName("CON"), "_CON")
        self.assertEqual(ToolUtil.GetCanSaveName("nul.txt"), "_nul.txt")
        self.assertEqual(ToolUtil.GetCanSaveName("abc\x01\x1fdef."), "abcdef")

        self.assertTrue(ToolUtil.IsipAddress("127.0.0.1"))
        self.assertTrue(ToolUtil.IsipAddress("::1"))
        self.assertTrue(ToolUtil.IsipAddress("[fe80::1%eth0]"))
        self.assertFalse(ToolUtil.IsipAddress("999.999.999.999"))
        self.assertFalse(ToolUtil.IsipAddress("example.com"))

    def test_webdav_defaults_and_local_upload_samefile_guard(self):
        client = WebdavClient()
        nas_info = NasInfoItem()
        nas_info.address, nas_info.port, nas_info.user, nas_info.passwd = "https://dav.example.com/root", 8443, "u", "p"
        client.Init(nas_info)
        self.assertTrue(client.client.verify)
        self.assertIn(":8443", client.address)
        client.DisConnect()

        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "a.zip")
            Path(src).write_bytes(b"payload")
            local = LocalClient()
            local.Init(SimpleNamespace(path=tmp))
            self.assertEqual(local.Upload(src, tmp), Str.Ok)
            self.assertTrue(os.path.exists(src))

    def test_qt_owner_null_safety_and_build_translate_multiline(self):
        owner = QtOwner()
        orig = (owner._owner, owner._app, owner._localServer)
        owner._owner = owner._app = owner._localServer = None
        try:
            self.assertEqual((owner.owner, owner.app, owner.localServer), (None, None, None))
        finally:
            owner._owner, owner._app, owner._localServer = orig

        spec = importlib.util.spec_from_file_location("build_translate_mod", ROOT / "script" / "build_translate.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        with tempfile.TemporaryDirectory() as tmp:
            ts = Path(tmp) / "sample.ts"
            ts.write_text(
                '<TS><context><message><source>第一行\n第二行 &amp; 测试</source>'
                '<translation type="unfinished"></translation></message></context></TS>',
                encoding="utf-8",
            )
            mod.fill_hk_translations(ts)
            out = ts.read_text(encoding="utf-8")
            self.assertNotIn('type="unfinished"', out)
            self.assertIn("&amp;", out)

    def test_filedata_reuses_meta_and_make_zip_compression(self):
        with patch.object(ToolUtil, "GetPictureSize", side_effect=AssertionError("should not probe")):
            fd = FileData(b"dummy", meta=(100, 200, "jpg", False))
            self.assertEqual((fd.w, fd.h, fd.fmt, fd.isAnima), (100, 200, "jpg", False))

        with tempfile.TemporaryDirectory() as tmp:
            src_dir = os.path.join(tmp, "src")
            os.makedirs(src_dir)
            Path(src_dir, "01.jpg").write_bytes(b"\xff\xd8\xff" + b"0" * 100)
            Path(src_dir, "meta.txt").write_bytes(b"hello world " * 20)
            out_zip = os.path.join(tmp, "out.zip")
            t = QtUpTask(1)
            t.srcDir, t.desFile, t.nasInfo = src_dir, out_zip, SimpleNamespace(isCbz=False)
            self.assertEqual(TaskUpload.MakeZipFile(t), Str.Ok)
            with zipfile.ZipFile(out_zip, "r") as zf:
                self.assertEqual(zf.getinfo("01.jpg").compress_type, zipfile.ZIP_STORED)
                self.assertEqual(zf.getinfo("meta.txt").compress_type, zipfile.ZIP_DEFLATED)

    def test_singleton_is_thread_safe(self):
        init_count = 0

        class _TestSingle(Singleton):
            def __init__(self):
                nonlocal init_count
                init_count += 1

        results, barrier = [], threading.Barrier(8)
        threads = [threading.Thread(target=lambda: (barrier.wait(), results.append(_TestSingle()))) for _ in range(8)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        self.assertEqual((len({id(x) for x in results}), init_count), (1, 1))

    def test_main_view_close_event_shows_close_dialog_when_tip_enabled(self):
        from view.main.main_view import MainView

        old_type = QtOwner().closeType
        self.addCleanup(setattr, QtOwner(), "closeType", old_type)
        Setting.IsNotShowCloseTip.SetValue(0)
        QtOwner().closeType = 1
        shown = []

        class FakeCloseDialog:
            def __init__(self, parent):
                self.loaded = False

            def LoadSetting(self):
                self.loaded = True

            def show(self):
                shown.append(self)

        main = MainView()
        self.addCleanup(main.deleteLater)
        self.addCleanup(main.hide)
        main.show()
        self.app.processEvents()
        ev = QCloseEvent()
        with patch("view.main.main_view.ShowCloseDialog", FakeCloseDialog):
            main.closeEvent(ev)
        self.assertFalse(ev.isAccepted())
        self.assertEqual((len(shown), shown[0].loaded), (1, True))

        dlg = ShowCloseDialog(main)
        self.addCleanup(dlg.deleteLater)
        self.assertEqual(dlg.titleLabel.text(), "要离开禁漫了吗？")


if __name__ == "__main__":
    unittest.main()
