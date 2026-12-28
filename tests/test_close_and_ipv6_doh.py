import json
import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QApplication

from config.setting import Setting
from qt_owner import QtOwner
from server import Status, req
from server.user_handler import DnsOverHttpsReqHandler
from view.user.login_proxy_new_widget import LoginProxyNewWidget


class TestCloseDialogAndIpv6Doh(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        QtOwner().SetApp(cls.app)

    def test_dns_over_https_aaaa_parse_and_fallback_to_ipv4(self):
        r = req.DnsOverHttpsReq("www.cdnbtd.cc", ["https://doh1.example/dns-query", "https://doh2.example/dns-query"], preferIpv6=True)
        self.assertEqual(r.recordType, "AAAA")
        self.assertTrue(r.fallbackToIpv4)
        self.assertIn("type=AAAA", r.url)

        ips6 = req.DnsOverHttpsReq.ParseAnswerIps([
            {"type": 28, "data": "2606:4700::1"},
            {"type": 28, "data": "::1"},
            {"type": 1, "data": "1.2.3.4"},
        ], "AAAA")
        self.assertEqual(ips6, ["2606:4700::1"])

        ips4 = req.DnsOverHttpsReq.ParseAnswerIps([
            {"type": 28, "data": "2606:4700::1"},
            {"type": 1, "data": "1.2.3.4"},
        ], "A")
        self.assertEqual(ips4, ["1.2.3.4"])

        ok = r.FallbackToIpv4(preferCurrentDoh=True)
        self.assertTrue(ok)
        self.assertEqual(r.recordType, "A")
        self.assertFalse(r.fallbackToIpv4)
        self.assertIn("type=A", r.url)
        self.assertTrue(r.url.startswith("https://doh1.example/dns-query"))

    def test_doh_handler_triggers_direct_ipv4_fallback_on_empty_aaaa(self):
        r = req.DnsOverHttpsReq("www.cdnbtd.cc", ["https://doh1.example/dns-query"], preferIpv6=True)
        payload = json.dumps({"Status": 0, "Answer": []}).encode("utf-8")
        task = SimpleNamespace(
            req=r,
            status=Status.Ok,
            backParam="bp1",
            res=SimpleNamespace(GetText=lambda: payload.decode(), raw=SimpleNamespace(status_code=200, content=payload)),
        )
        sent = []
        with patch("server.user_handler.Server") as mock_srv:
            mock_srv.return_value.Send.side_effect = lambda rq, backParam=None: sent.append((rq, backParam))
            DnsOverHttpsReqHandler()(task)
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0][0].recordType, "A")
        self.assertEqual(sent[0][1], "bp1")

    def test_route_ip_summary_compacts_multiple_ipv6(self):
        self.assertEqual(
            LoginProxyNewWidget._FormatRouteIpSummary(["2606:4700::1", "2606:4700::2"]),
            "2606:4700::1 +1",
        )
        self.assertEqual(
            LoginProxyNewWidget._FormatRouteIpSummary(["1.2.3.4", "5.6.7.8"]),
            "1.2.3.4, 5.6.7.8",
        )

    def test_login_new_view_has_doh_ipv6_checkbox(self):
        from view.user.login_new_view import LoginNewView
        view = LoginNewView()
        try:
            self.assertTrue(hasattr(view, "dohIpv6Box"))
            self.assertEqual(view.dohIpv6Box.text(), "优先使用IPv6")
        finally:
            view.close()
            view.deleteLater()

    def test_main_view_close_event_shows_close_dialog_when_tip_enabled(self):
        from view.main.main_view import MainView
        from component.dialog.show_close_dialog import ShowCloseDialog

        orig_save = Setting.SaveSetting
        Setting.SaveSetting = classmethod(lambda cls: None)
        old_tip = Setting.IsNotShowCloseTip.value
        old_type = QtOwner().closeType
        try:
            Setting.IsNotShowCloseTip.SetValue(0)
            QtOwner().closeType = 1
            shown = []

            class FakeCloseDialog:
                def __init__(self, parent):
                    self.parent = parent
                    self.loaded = False

                def LoadSetting(self):
                    self.loaded = True

                def show(self):
                    shown.append(self)

            main = MainView()
            main.show()
            self.app.processEvents()
            ev = QCloseEvent()
            with patch("view.main.main_view.ShowCloseDialog", FakeCloseDialog):
                main.closeEvent(ev)
            self.assertFalse(ev.isAccepted())
            self.assertEqual(len(shown), 1)
            self.assertTrue(shown[0].loaded)

            # Also verify real ShowCloseDialog uses JMComic wording
            dlg = ShowCloseDialog(main)
            self.assertEqual(dlg.titleLabel.text(), "要离开禁漫了吗？")
            dlg.close()
            dlg.deleteLater()
            main.hide()
            main.deleteLater()
        finally:
            Setting.IsNotShowCloseTip.SetValue(old_tip)
            QtOwner().closeType = old_type
            Setting.SaveSetting = orig_save


if __name__ == "__main__":
    unittest.main()
