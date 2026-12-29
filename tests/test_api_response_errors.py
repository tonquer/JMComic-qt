import json
import pickle
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from server import req, res, server, user_handler
from tools.status import Status


FAVORITE_MUTATIONS = (
    req.AddFavoritesFoldReq2,
    req.DelFavoritesFoldReq2,
    req.MoveFavoritesFoldReq2,
    req.AddAndDelFavoritesReq2,
)
API_REQUESTS = (
    req.LoginReq2,
    req.GetIndexInfoReq2,
    req.GetLatestInfoReq2,
    req.GetSearchReq2,
    req.GetDailyReq2,
    req.GetBookInfoReq2,
    req.GetFavoritesReq2,
    req.GetCommentReq2,
    req.GetMyCommentReq2,
    *FAVORITE_MUTATIONS,
)


class ApiResponseErrorTests(unittest.TestCase):
    def invoke_handler(self, request_type, code, body, back_param=17, status=Status.Ok):
        request = object.__new__(request_type)
        request.url = "https://user-marker:password-marker@example.test/path-marker?q=query-marker"
        request.timeout = 1
        request.resetCnt = 3
        request.ParseData = Mock(side_effect=lambda data: data)
        request.GetDohIpList = Mock()
        request.ResetToSwitchNextUrl = Mock()
        task = server.Task(request, back_param)
        task.status = status
        if code is not None:
            raw = SimpleNamespace(status_code=code, content=body, text=body.decode(errors="replace"))
            task.res = res.BaseRes(raw, False)
            task.res.GetText = Mock(wraps=task.res.GetText)
        callback = Mock()
        handle = server.Server().handler[request_type.__name__]
        with patch.object(user_handler.TaskBase, "taskObj", SimpleNamespace(taskBack=callback)), \
                patch.object(server.Server, "Send") as resend:
            handle(task)
        resend.assert_not_called()
        request.GetDohIpList.assert_not_called()
        request.ResetToSwitchNextUrl.assert_not_called()
        self.assertEqual(request.resetCnt, 3)
        if not back_param:
            callback.emit.assert_not_called()
            return task, None
        callback.emit.assert_called_once()
        callback_id, payload = callback.emit.call_args.args
        self.assertEqual(callback_id, back_param)
        return task, pickle.loads(payload)

    def assert_safe_error(self, request_type, code, logs, error_message):
        self.assertIsInstance(error_message, str)
        self.assertNotRegex(error_message, r"[<>\r\n]")
        self.assertEqual(len(logs.records), 1)
        record = logs.records[0]
        self.assertIsNone(record.exc_info)
        line = record.getMessage()
        self.assertIn(f"request={request_type.__name__}", line)
        self.assertIn("host=example.test", line)
        self.assertIn(f"code={code}", line)
        self.assertNotIn("marker", line)
        self.assertNotIn("marker", error_message)

    def test_http_5xx_before_json(self):
        responses = (
            (500, b""),
            (502, b"<html><script>body-marker</script></html>"),
            (503, b'{"code":200,"data":"body-marker","message":"body-marker"}'),
            (599, b"body-marker"),
        )
        for request_type in API_REQUESTS:
            for code, body in responses:
                with self.subTest(request=request_type.__name__, code=code):
                    with self.assertLogs(user_handler.Log.logger, "WARNING") as logs, \
                            patch.object(user_handler.json, "loads") as loads:
                        task, data = self.invoke_handler(request_type, code, body)
                    self.assertEqual(task.status, Status.Error)
                    self.assertEqual(data["st"], Status.Error)
                    self.assertEqual(set(data), {"st", "errorMsg"})
                    self.assert_safe_error(request_type, code, logs, data["errorMsg"])
                    self.assertIn(f"HTTP {code}", data["errorMsg"])
                    loads.assert_not_called()
                    task.req.ParseData.assert_not_called()
                    task.res.GetText.assert_not_called()

    def test_http_200_with_invalid_json(self):
        for request_type in API_REQUESTS:
            with self.subTest(request=request_type.__name__):
                with self.assertLogs(user_handler.Log.logger, "WARNING") as logs:
                    task, data = self.invoke_handler(request_type, 200, b"<html>body-marker</html>")
                self.assertEqual(task.status, Status.ParseError)
                self.assertEqual(data["st"], Status.ParseError)
                self.assert_safe_error(request_type, 200, logs, data["errorMsg"])
                task.req.ParseData.assert_not_called()
                task.res.GetText.assert_not_called()

    def test_http_5xx_still_sets_task_status_without_callback(self):
        with self.assertLogs(user_handler.Log.logger, "WARNING"):
            task, data = self.invoke_handler(req.GetSearchReq2, 500, b"", back_param=0)
        self.assertEqual(task.status, Status.Error)
        self.assertIsNone(data)

    def test_existing_transport_failure_keeps_its_status(self):
        task, data = self.invoke_handler(req.GetSearchReq2, None, b"", status=Status.NetError)
        self.assertEqual(task.status, Status.NetError)
        self.assertEqual(data, {"st": Status.NetError})

    def test_business_rejection_retains_messages(self):
        body = b'{"code":403,"errorMsg":"access denied","message":"please sign in"}'
        expected = {"st": Status.Error, "errorMsg": "access denied", "message": "please sign in"}
        for request_type in API_REQUESTS:
            # Book info has a separate non-200 HTTP branch tested below.
            for code in ((200,) if request_type is req.GetBookInfoReq2 else (200, 403)):
                with self.subTest(request=request_type.__name__, code=code):
                    with patch.object(user_handler.Log.logger, "warning"):
                        task, data = self.invoke_handler(request_type, code, body)
                    self.assertEqual(data, expected)
                    task.req.ParseData.assert_not_called()

    def test_book_http_4xx_keeps_text_message(self):
        for code in (401, 403, 404):
            with self.subTest(code=code):
                with self.assertLogs(user_handler.Log.logger, "WARNING") as logs:
                    task, data = self.invoke_handler(req.GetBookInfoReq2, code, b"not available")
                self.assertEqual(data, {"st": Status.Error, "message": "not available"})
                self.assert_safe_error(req.GetBookInfoReq2, code, logs, data["message"])
                task.req.ParseData.assert_not_called()

    def test_http_4xx_with_invalid_json_retains_existing_message(self):
        with self.assertLogs(user_handler.Log.logger, "WARNING") as logs:
            task, data = self.invoke_handler(req.GetSearchReq2, 403, b"legacy-body-marker")
        self.assertEqual(data, {"st": Status.ParseError, "errorMsg": "legacy-body-marker"})
        self.assertEqual(task.status, Status.Ok)
        self.assertNotIn("marker", logs.records[0].getMessage())

    def test_successful_search_and_favorite_mutation_results_are_unchanged(self):
        _, data = self.invoke_handler(req.GetSearchReq2, 200, b'{"code":200,"data":"{\\"total\\":0}"}')
        self.assertEqual(data, {"st": Status.Ok, "errorMsg": "", "message": "", "total": 0, "bookList": []})
        for request_type in FAVORITE_MUTATIONS:
            for status, expected in (("ok", Status.Ok), ("fail", Status.Error)):
                with self.subTest(request=request_type.__name__, status=status):
                    reply = json.dumps({"status": status, "msg": "operation result"})
                    body = json.dumps({"code": 200, "data": reply}).encode()
                    task, data = self.invoke_handler(request_type, 200, body)
                    self.assertEqual(data, {"st": expected, "errorMsg": "", "message": "operation result"})
                    task.req.ParseData.assert_called_once_with(reply)


if __name__ == "__main__":
    unittest.main()
