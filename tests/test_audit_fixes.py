import asyncio
import importlib.util
import os
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from config.setting import Setting
from qt_owner import QtOwner
from server import req
from server.session_pool import AsyncSessionPool
from task.task_download import FileData
from task.task_upload import QtUpTask, TaskUpload
from task.upload_local import LocalClient
from task.upload_webdav import WebdavClient
from tools.log import Log
from tools.singleton import Singleton
from tools.status import Status
from tools.str import Str
from tools.tool import ToolUtil
from tools.user import User


class SecurityAndNetworkFixTests(unittest.TestCase):
    def test_speed_test_ping_does_not_leak_user_token(self):
        r = req.SpeedTestPingReq("https://example.invalid")
        self.assertEqual(r.headers.get("authorization"), "")
        self.assertEqual(r.userName, "")
        self.assertEqual(r.cookies, {})

        r2 = req.SpeedTestPing2Req("https://example.invalid")
        self.assertEqual(r2.headers.get("authorization"), "")
        self.assertEqual(r2.userName, "")
        self.assertEqual(r2.cookies, {})

    def test_get_pri_masks_passwords_and_tokens_everywhere(self):
        with patch.object(Setting.LogIndex, "_value", 2):
            login = req.LoginReq2("alice", "login-secret-pw")
            pri_login = login.GetPri()
            self.assertNotIn("login-secret-pw", pri_login)

            token_req = req.ServerReq(
                "https://example.invalid/?token=my-app-token",
                {"passwd": "secret-password", "normal": "ok"},
                "GET",
            )
            token_req.headers["token"] = "my-app-token"
            token_req.headers["Referer"] = "https://example.invalid/?token=my-app-token"
            pri_token = token_req.GetPri()
            self.assertNotIn("my-app-token", pri_token)
            self.assertNotIn("secret-password", pri_token)

        with patch.object(Setting.LogIndex, "_value", 1):
            token_req = req.ServerReq("https://example.invalid/?token=my-app-token", {}, "GET")
            self.assertNotIn("my-app-token", token_req.GetPri())

    def test_get_ech_config_req_reset_cnt(self):
        ech_req = req.GetEchConfigReq("example.com", ["https://doh1", "https://doh2"])
        self.assertEqual(ech_req.resetCnt, 1)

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


class StorageToolAndNasFixTests(unittest.TestCase):
    def test_get_can_save_name_blocks_traversal_and_reserved_names(self):
        self.assertEqual(ToolUtil.GetCanSaveName(".. "), "_")
        self.assertEqual(ToolUtil.GetCanSaveName(". "), "_")
        self.assertEqual(ToolUtil.GetCanSaveName("   "), "_")
        self.assertEqual(ToolUtil.GetCanSaveName("CON"), "_CON")
        self.assertEqual(ToolUtil.GetCanSaveName("nul.txt"), "_nul.txt")
        self.assertEqual(ToolUtil.GetCanSaveName("abc\x01\x1fdef."), "abcdef")

    def test_is_ip_address_uses_strict_ipaddress_validation(self):
        self.assertTrue(ToolUtil.IsipAddress("127.0.0.1"))
        self.assertTrue(ToolUtil.IsipAddress("::1"))
        self.assertTrue(ToolUtil.IsipAddress("[fe80::1%eth0]"))
        self.assertFalse(ToolUtil.IsipAddress("999.999.999.999"))
        self.assertFalse(ToolUtil.IsipAddress("example.com"))

    def test_webdav_defaults_and_local_upload_samefile_guard(self):
        from view.nas.nas_item import NasInfoItem
        client = WebdavClient()
        nas_info = NasInfoItem()
        nas_info.address = "https://dav.example.com/root"
        nas_info.port = 8443
        nas_info.user = "u"
        nas_info.passwd = "p"
        client.Init(nas_info)
        self.assertTrue(client.client.verify)
        self.assertIn(":8443", client.address)
        client.DisConnect()

        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "a.zip")
            with open(src, "wb") as f:
                f.write(b"payload")
            local = LocalClient()
            local.Init(SimpleNamespace(path=tmp))
            st = local.Upload(src, tmp)
            self.assertEqual(st, Str.Ok)
            self.assertTrue(os.path.exists(src))

    def test_qt_owner_null_safety_and_build_translate_multiline(self):
        owner = QtOwner()
        orig_owner, orig_app, orig_srv = owner._owner, owner._app, owner._localServer
        owner._owner = None
        owner._app = None
        owner._localServer = None
        try:
            self.assertIsNone(owner.owner)
            self.assertIsNone(owner.app)
            self.assertIsNone(owner.localServer)
        finally:
            owner._owner, owner._app, owner._localServer = orig_owner, orig_app, orig_srv

        spec = importlib.util.spec_from_file_location("build_translate_mod", ROOT / "script" / "build_translate.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        with tempfile.TemporaryDirectory() as tmp:
            ts = Path(tmp) / "sample.ts"
            ts.write_text(
                "<TS><context><message><source>第一行\n第二行 &amp; 测试</source>"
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
            with open(os.path.join(src_dir, "01.jpg"), "wb") as f:
                f.write(b"\xff\xd8\xff" + b"0" * 100)
            with open(os.path.join(src_dir, "meta.txt"), "wb") as f:
                f.write(b"hello world " * 20)
            out_zip = os.path.join(tmp, "out.zip")
            t = QtUpTask(1)
            t.srcDir = src_dir
            t.desFile = out_zip
            t.nasInfo = SimpleNamespace(isCbz=False)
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

        results = []
        barrier = threading.Barrier(8)

        def worker():
            barrier.wait()
            results.append(_TestSingle())

        threads = [threading.Thread(target=worker) for _ in range(8)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        self.assertEqual(len({id(x) for x in results}), 1)
        self.assertEqual(init_count, 1)


if __name__ == "__main__":
    unittest.main()
