import asyncio
from contextlib import suppress
import copy
import json
import os
import pickle
import re
import time
from datetime import timedelta

from curl_cffi.requests import exceptions

from config import config
from config.global_config import GlobalConfig
from config.setting import Setting
from task.qt_task import TaskBase
from server import req
from task.task_cache import TaskCache
from tools.jm_crypto import JmCryptoTool
from tools.jm_parser import JmParser
from tools.status import Status
from tools.log import Log
from tools.str import Str
from tools.tool import ToolUtil
from .error import ClassifyRequestError
from .server import handler, Task, Server
from curl_cffi import requests as requests2, CurlInfo


@handler(req.CheckUpdateReq)
class CheckUpdateHandler(object):
    def __call__(self, task):
        data = {"st": task.status, "data": ""}
        try:
            if not task.res.GetText() or task.status == Status.NetError:
                return
            if task.res.raw.status_code != 200:
                return
            verData = task.res.GetText()
            info = verData.replace("v", "").split(".")
            if len(info) >= 4:
                version = int(info[0]) * 1000 + int(info[1]) * 100 + int(info[2]) * 10 + int(info[3]) * 1
            else:
                version = int(info[0]) * 1000 + int(info[1]) * 100 + int(info[2]) * 10

            info2 = re.findall(r"\d+\d*", os.path.basename(config.RealVersion))
            if len(info2) >= 4:
                curversion = int(info2[0]) * 1000 + int(info2[1]) * 100 + int(info2[2]) * 10 + int(info2[3]) * 1
            else:
                curversion = int(info2[0]) * 1000 + int(info2[1]) * 100 + int(info2[2]) * 10
            from config.setting import Setting
            if not Setting.IsPreUpdate.value:
                version //= 10
                curversion //= 10

            if version > curversion:
                data["data"] = verData.replace("\r\n", "").replace("\n", "")
            else:
                data["data"] = "no"
        except Exception as es:
            pass
        finally:
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.CheckUpdateInfoReq)
class CheckUpdateInfoHandler(object):
    def __call__(self, task):
        data = {"st": task.status, "data": ""}
        try:
            if not task.res.GetText() or task.status == Status.NetError:
                return
            if task.res.raw.status_code != 200:
                data["st"] = Str.NotFound
                return

            raw = task.res.GetText()
            data["data"] = raw
            if not raw:
                data["st"] = Str.NotFound
        except Exception as es:
            pass
        finally:
            if task.bakParam:
                TaskBase.taskObj.taskBack.emit(task.bakParam, pickle.dumps(data))


@handler(req.CheckUpdateConfigReq)
class CheckUpdateConfigHandler(object):
    def __call__(self, task):
        data = {"st": task.status, "data": ""}
        try:
            if not task.res.GetText() or task.status == Status.NetError:
                return
            if task.res.raw.status_code != 200:
                data["st"] = Str.NotFound
                return
            raw = task.res.GetText()
            data["data"] = raw
            if not raw:
                data["st"] = Str.NotFound
        except Exception as es:
            pass
        finally:
            if task.bakParam:
                TaskBase.taskObj.taskBack.emit(task.bakParam, pickle.dumps(data))


@handler(req.LoginReq2)
class LoginReq2Handler(object):
    def __call__(self, task: Task):
        data = {"st": task.status}
        try:
            if task.status != Status.Ok:
                return
            v = JmParser.LoadsJson(task.res.raw.content, url=task.req.url, allowEmpty=False)
            code = v.get("code")
            data["errorMsg"] = v.get("errorMsg", "")
            data["message"] = v.get("message", "")
            if code != 200:
                data["st"] = Status.Error
                Log.Warn("登陆失败！！！, code:{}, text:{}".format(str(task.res.code), task.res.GetText()))
                return
            user = JmParser.ParseLogin2(task.req.ParseData(v.get("data")))

            cookie_dict = {}
            for cookie in task.res.raw.cookies.jar:
                cookie_dict[cookie.name] = cookie.value
            if user.sessionId and "AVS" not in cookie_dict:
                cookie_dict["AVS"] = user.sessionId


            Log.Info("Login suc, user_id:{}, cookie_keys:{}".format(user.uid, list(cookie_dict.keys())))
            st = Status.Ok
            user.cookie = cookie_dict
            data["st"] = st
            data["user"] = user
        except Exception as es:
            data["st"] = Status.ParseError
            data['errorMsg'] = task.res.GetText()
            Log.Warn("登陆失败！！！, code:{}, text:{}".format(str(task.res.code), task.res.GetText()))
            Log.Error(es)
        finally:

            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.GetIndexInfoReq2)
class GetIndexInfoReq2Handler(object):
    def __call__(self, task: Task):
        data = {"st": task.status}
        try:
            if task.status != Status.Ok:
                return
            v = JmParser.LoadsJson(task.res.raw.content, url=task.req.url, allowEmpty=False)
            code = v.get("code")
            data["errorMsg"] = v.get("errorMsg", "")
            data["message"] = v.get("message", "")
            if code != 200:
                data["st"] = Status.Error
                return
            cookies = task.res.raw.cookies
            cookie_keys = list(cookies.keys()) if hasattr(cookies, "keys") else []
            Log.Info("latest suc, cookie_keys:{}".format(cookie_keys))
            infos = JmParser.ParseIndex2(task.req.ParseData(v.get("data")))

            data["st"] = Status.Ok
            data["infos"] = infos
        except Exception as es:
            data["st"] = Status.ParseError
            data["errorMsg"] = task.res.GetText()
            Log.Warn("url:{}, data:{}".format(task.req.url, task.res.GetText()))
            Log.Error(es)
        finally:
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.GetLatestInfoReq2)
class GetLatestInfoReq2Handler(object):
    def __call__(self, task: Task):
        data = {"st": task.status}
        try:
            if task.status != Status.Ok:
                return
            v = JmParser.LoadsJson(task.res.raw.content, url=task.req.url, allowEmpty=False)
            code = v.get("code")
            data["errorMsg"] = v.get("errorMsg", "")
            data["message"] = v.get("message", "")
            if code != 200:
                data["st"] = Status.Error
                return

            bookInfo = JmParser.ParseLatest2(task.req.ParseData(v.get("data")))
            data["st"] = Status.Ok
            data["bookList"] = bookInfo
        except Exception as es:
            data["st"] = Status.ParseError
            data["errorMsg"] = task.res.GetText()
            Log.Warn("url:{}, data:{}".format(task.req.url, task.res.GetText()))
            Log.Error(es)
        finally:
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.GetFavoritesReq2)
class GetFavoritesReq2Handler(object):
    def __call__(self, task: Task):
        data = {"st": task.status}
        try:
            if task.status != Status.Ok:
                return
            v = JmParser.LoadsJson(task.res.raw.content, url=task.req.url, allowEmpty=False)
            code = v.get("code")
            data["errorMsg"] = v.get("errorMsg", "")
            data["message"] = v.get("message", "")
            if code != 200:
                data["st"] = Status.Error
                return
            f = JmParser.ParseFavoritesReq2(task.req.ParseData(v.get("data")))
            data["st"] = Status.Ok
            data["favorite"] = f
        except Exception as es:
            data["st"] = Status.ParseError
            data["errorMsg"] = task.res.GetText()
            Log.Warn("url:{}, data:{}".format(task.req.url, task.res.GetText()))
            Log.Error(es)
        finally:
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.AddFavoritesFoldReq2)
@handler(req.DelFavoritesFoldReq2)
@handler(req.MoveFavoritesFoldReq2)
@handler(req.AddAndDelFavoritesReq2)
@handler(req.UpdateFavoriteTagsReq2)
class ParseMsgReq2Handler(object):
    def __call__(self, task: Task):
        data = {"st": task.status}
        try:
            if task.status != Status.Ok:
                return
            v = JmParser.LoadsJson(task.res.raw.content, url=task.req.url, allowEmpty=False)
            code = v.get("code")
            data["errorMsg"] = v.get("errorMsg", "")
            data["message"] = v.get("message", "")
            if code != 200:
                if not data["errorMsg"] and v.get("data"):
                    try:
                        _, msg = JmParser.ParseMsgReq2(task.req.ParseData(v.get("data")))
                        if msg:
                            data["errorMsg"] = msg
                    except Exception:
                        pass
                data["st"] = Status.Error
                return
            if not v.get("data"):
                data["st"] = Status.Ok
                return
            st, msg = JmParser.ParseMsgReq2(task.req.ParseData(v.get("data")))
            data["st"] = st
            data["message"] = msg
        except Exception as es:
            data["st"] = Status.ParseError
            data["errorMsg"] = task.res.GetText()
            Log.Warn("url:{}, data:{}".format(task.req.url, task.res.GetText()))
            Log.Error(es)
        finally:
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.SaveTagBlockReq2)
class SaveTagBlockReq2Handler(object):

    def __call__(self, task: Task):
        data = {"st": task.status}
        try:
            if task.status != Status.Ok:
                return
            v = JmParser.LoadsJson(task.res.raw.content, url=task.req.url, allowEmpty=False)
            code = v.get("code")
            data["errorMsg"] = v.get("errorMsg", "") or ""
            data["message"] = v.get("message", "") or ""
            rawPayload = v.get("data")
            parsed = None
            if rawPayload:
                try:
                    parsed = JmParser.LoadsJson(task.req.ParseData(rawPayload), url=task.req.url)
                except Exception:
                    parsed = None
            msg = ""
            if isinstance(parsed, dict):
                msg = str(parsed.get("msg") or parsed.get("message") or "").strip()
            if code != 200:
                data["st"] = Status.Error
                if msg and not data["errorMsg"]:
                    data["errorMsg"] = msg
                return
            if isinstance(parsed, dict) and "status" in parsed:
                statusVal = parsed.get("status")
                if statusVal not in ("ok", "success", 1, "1", True):
                    data["st"] = Status.Error
                    if msg:
                        data["errorMsg"] = msg
                    return
            data["st"] = Status.Ok
            if msg:
                data["message"] = msg
            if isinstance(parsed, dict):
                data["data"] = parsed
        except Exception as es:
            data["st"] = Status.ParseError
            data["errorMsg"] = task.res.GetText()
            Log.Warn("url:{}, data:{}".format(task.req.url, task.res.GetText()))
            Log.Error(es)
        finally:
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.GetSearchReq2)
class GetSearchReq2Handler(object):
    def __call__(self, task: Task):
        data = {"st": task.status}
        try:
            if task.status != Status.Ok:
                return
            v = JmParser.LoadsJson(task.res.raw.content, url=task.req.url, allowEmpty=False)
            code = v.get("code")
            data["errorMsg"] = v.get("errorMsg", "")
            data["message"] = v.get("message", "")
            if code != 200:
                data["st"] = Status.Error
                return

            total, bookList = JmParser.ParseSearch2(task.req.ParseData(v.get("data")))
            data["st"] = Status.Ok
            data["total"] = total
            data["bookList"] = bookList
        except Exception as es:
            data["st"] = Status.ParseError
            data["errorMsg"] = task.res.GetText()
            Log.Warn("url:{}, data:{}".format(task.req.url, task.res.GetText()))
            Log.Error(es)
        finally:
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.GetCategoryReq2)
class GetCategoryReq2Handler(object):
    def __call__(self, task: Task):
        data = {"st": task.status}
        try:
            if task.status != Status.Ok:
                return
            v = JmParser.LoadsJson(task.res.raw.content, url=task.req.url, allowEmpty=False)
            code = v.get("code")
            data["errorMsg"] = v.get("errorMsg", "")
            data["message"] = v.get("message", "")
            if code != 200:
                data["st"] = Status.Error
                return

            categoryList, categoryTitle = JmParser.ParseCategory2(task.req.ParseData(v.get("data")))
            data["st"] = Status.Ok
            data["categoryList"] = categoryList
            data["categoryTitle"] = categoryTitle
        except Exception as es:
            data["st"] = Status.ParseError
            data["errorMsg"] = task.res.GetText()
            Log.Warn("url:{}, data:{}".format(task.req.url, task.res.GetText()))
            Log.Error(es)
        finally:
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.GetSearchCategoryReq2)
class GetSearchCategoryReq2Handler(object):
    def __call__(self, task: Task):
        data = {"st": task.status}
        try:
            if task.status != Status.Ok:
                return
            v = JmParser.LoadsJson(task.res.raw.content, url=task.req.url, allowEmpty=False)
            code = v.get("code")
            data["errorMsg"] = v.get("errorMsg", "")
            data["message"] = v.get("message", "")
            if code != 200:
                data["st"] = Status.Error
                return

            total, bookList = JmParser.ParseSearchCategory2(task.req.ParseData(v.get("data")))
            data["st"] = Status.Ok
            data["total"] = total
            data["bookList"] = bookList
        except Exception as es:
            data["st"] = Status.ParseError
            data["errorMsg"] = task.res.GetText()
            Log.Warn("url:{}, data:{}".format(task.req.url, task.res.GetText()))
            Log.Error(es)
        finally:
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.GetBookInfoReq2)
class GetBookInfoReq2Handler(object):
    def __call__(self, task):
        data = {"st": task.status}
        try:
            if task.status != Status.Ok:
                return
            if task.res.raw.status_code != 200:
                data["st"] = Status.Error
                msg = task.res.GetText()
                data["message"] = msg
                Log.Warn("GetBookInfoReq2 error, book_id={}, code={}, msg={}".format(task.req.bookId, task.res.raw.status_code, msg))
                return
            v = JmParser.LoadsJson(task.res.raw.content, url=task.req.url, allowEmpty=False)
            code = v.get("code")
            data["errorMsg"] = v.get("errorMsg", "")
            data["message"] = v.get("message", "")
            if code != 200:
                data["st"] = Status.Error
                return
            info, isFavorite = JmParser.ParseBookInfo2(task.req.ParseData(v.get("data")))
            from tools.book import BookMgr
            BookMgr().UpdateBookInfo(task.req.bookId, info)
            data["st"] = Status.Ok
            data["isFavorite"] = isFavorite
            data["isLiked"] = bool(getattr(info.baseInfo, "isLiked", False))
            data["bookInfo"] = info
        except Exception as es:
            data["st"] = Status.ParseError
            data["errorMsg"] = task.res.GetText()
            Log.Warn("url:{}, data:{}".format(task.req.url, task.res.GetText()))
            Log.Error(es)
        finally:
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.ReadBookInfoReq2)
class ReadBookInfoReq2Handler(object):
    def __call__(self, task):
        data = {"st": task.status}
        try:
            if task.status != Status.Ok:
                return
            v = JmParser.LoadsJson(task.res.raw.content, url=task.req.url, allowEmpty=False)
            code = v.get("code")
            data["errorMsg"] = v.get("errorMsg", "")
            data["message"] = v.get("message", "")
            if code != 200:
                data["st"] = Status.Error
                return
            epsInfo = JmParser.ParseReadBook2(task.req.ParseData(v.get("data")))
            epsInfo.index = task.req.epsIndex
            from tools.book import BookMgr
            BookMgr().UpdateBookEps(task.req.bookId, epsInfo)
            data["st"] = Status.Ok
            data["epsInfo"] = epsInfo
        except Exception as es:
            data["st"] = Status.ParseError
            data["errorMsg"] = task.res.GetText()
            Log.Warn("url:{}, data:{}".format(task.req.url, task.res.GetText()))
            Log.Error(es)
        finally:
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.GetBookEpsScrambleReq2)
class GetBookEpsScrambleReq2Handler(object):
    def __call__(self, task):
        data = {"st": task.status}
        try:
            if task.status != Status.Ok:
                return
            scrambleId = JmParser.ParseBookEpsScramble(task.res.raw.content)
            from tools.book import BookMgr
            BookMgr().UpdateBookEpsScrambleId(task.req.bookId, task.req.epsIndex, scrambleId)
            data["st"] = Status.Ok
            data["scrambleId"] = scrambleId
        except Exception as es:
            data["st"] = Status.ParseError
            Log.Error(es)
        finally:
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.GetBookEpsInfoReq2)
class GetBookEpsInfoReq2Handler(object):
    def __call__(self, task):
        data = {"st": task.status}
        try:
            if task.status != Status.Ok:
                return
            v = JmParser.LoadsJson(task.res.raw.content, url=task.req.url, allowEmpty=False)
            code = v.get("code")
            data["errorMsg"] = v.get("errorMsg", "")
            data["message"] = v.get("message", "")
            if code != 200:
                data["st"] = Status.Error
                return
            data["st"] = Status.Ok
        except Exception as es:
            data["st"] = Status.ParseError
            data["errorMsg"] = task.res.GetText()
            Log.Warn("url:{}, data:{}".format(task.req.url, task.res.GetText()))
            Log.Error(es)
        finally:
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.GetCommentReq2)
@handler(req.GetMyCommentReq2)
class GetCommentReq2Handler(object):
    def __call__(self, task):
        data = {"st": task.status}
        try:
            if task.status != Status.Ok:
                return
            v = JmParser.LoadsJson(task.res.raw.content, url=task.req.url, allowEmpty=False)
            code = v.get("code")
            data["errorMsg"] = v.get("errorMsg", "")
            data["message"] = v.get("message", "")
            if code != 200:
                data["st"] = Status.Error
                return
            commentList, total = JmParser.ParseBookComment(task.req.ParseData(v.get("data")))
            data["st"] = Status.Ok
            data["commentList"] = commentList
            data["total"] = total
        except Exception as es:
            data["st"] = Status.ParseError
            data["errorMsg"] = task.res.GetText()
            Log.Warn("url:{}, data:{}".format(task.req.url, task.res.GetText()))
            Log.Error(es)
        finally:
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.SendCommentReq2)
class SendCommentReq2Handler(object):
    def __call__(self, task):
        data = {"st": task.status}
        try:
            if task.status != Status.Ok:
                return
            v = JmParser.LoadsJson(task.res.raw.content, url=task.req.url, allowEmpty=False)
            code = v.get("code")
            data["errorMsg"] = v.get("errorMsg", "")
            data["message"] = v.get("message", "")
            if code != 200:
                data["st"] = Status.Error
                return
            msg = JmParser.ParseSendBookComment(task.req.ParseData(v.get("data")))
            data["st"] = Status.Ok
            data["message"] = msg
        except Exception as es:
            data["st"] = Status.ParseError
            data["errorMsg"] = task.res.GetText()
            Log.Warn("url:{}, data:{}".format(task.req.url, task.res.GetText()))
            Log.Error(es)
        finally:
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.GetHistoryReq2)
class GetHistoryReq2Handler(object):
    def __call__(self, task):
        data = {"st": task.status}
        try:
            if task.status != Status.Ok:
                return
            v = JmParser.LoadsJson(task.res.raw.content, url=task.req.url, allowEmpty=False)
            code = v.get("code")
            data["errorMsg"] = v.get("errorMsg", "")
            data["message"] = v.get("message", "")
            if code != 200:
                data["st"] = Status.Error
                return
            bookList, total = JmParser.ParseHistoryReq2(task.req.ParseData(v.get("data")))
            data["st"] = Status.Ok
            data["total"] = total
            data["bookList"] = bookList
        except Exception as es:
            data["st"] = Status.ParseError
            data["errorMsg"] = task.res.GetText()
            Log.Warn("url:{}, data:{}".format(task.req.url, task.res.GetText()))
            Log.Error(es)
        finally:
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.GetSerializationReq2)
class GetSerializationReq2Handler(object):
    def __call__(self, task):
        data = {"st": task.status}
        try:
            if task.status != Status.Ok:
                return
            v = JmParser.LoadsJson(task.res.raw.content, url=task.req.url, allowEmpty=False)
            code = v.get("code")
            data["errorMsg"] = v.get("errorMsg", "")
            data["message"] = v.get("message", "")
            if code != 200:
                data["st"] = Status.Error
                return
            bookList, total = JmParser.ParseSerializationReq2(task.req.ParseData(v.get("data")))
            data["st"] = Status.Ok
            data["total"] = total
            data["bookList"] = bookList
        except Exception as es:
            data["st"] = Status.ParseError
            data["errorMsg"] = task.res.GetText()
            Log.Warn("url:{}, data:{}".format(task.req.url, task.res.GetText()))
            Log.Error(es)
        finally:
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.RandomRecommendReq2)
class RandomRecommendReq2Handler(object):
    def __call__(self, task):
        data = {"st": task.status}
        try:
            if task.status != Status.Ok:
                return
            v = JmParser.LoadsJson(task.res.raw.content, url=task.req.url, allowEmpty=False)
            code = v.get("code")
            data["errorMsg"] = v.get("errorMsg", "")
            data["message"] = v.get("message", "")
            if code != 200:
                data["st"] = Status.Error
                return
            bookList, total = JmParser.ParseRandomRecommendReq2(task.req.ParseData(v.get("data")))
            data["st"] = Status.Ok
            data["total"] = total
            data["bookList"] = bookList
        except Exception as es:
            data["st"] = Status.ParseError
            data["errorMsg"] = task.res.GetText()
            Log.Warn("url:{}, data:{}".format(task.req.url, task.res.GetText()))
            Log.Error(es)
        finally:
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.GetHotTagsReq2)
class GetHotTagsReq2Handler(object):
    def __call__(self, task):
        data = {"st": task.status}
        try:
            if task.status != Status.Ok:
                return
            v = JmParser.LoadsJson(task.res.raw.content, url=task.req.url, allowEmpty=False)
            code = v.get("code")
            data["errorMsg"] = v.get("errorMsg", "")
            data["message"] = v.get("message", "")
            if code != 200:
                data["st"] = Status.Error
                return
            hotList = JmParser.ParseHotTagsReq2(task.req.ParseData(v.get("data")))
            data["st"] = Status.Ok
            data["tags"] = hotList
        except Exception as es:
            data["st"] = Status.ParseError
            data["errorMsg"] = task.res.GetText()
            Log.Warn("url:{}, data:{}".format(task.req.url, task.res.GetText()))
            Log.Error(es)
        finally:
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))

@handler(req.GetWeekCategoriesReq2)
@handler(req.GetWeekFilterReq2)
@handler(req.SignDailyReq2)
@handler(req.GetDailyReq2)
@handler(req.GetBuyComicsReq2)
class GetReqRawDataHandler(object):
    _PARSERS = {
        req.GetWeekCategoriesReq2: JmParser.ParseWeekCategoriesReq2,
        req.GetWeekFilterReq2: JmParser.ParseWeekFilterReq2,
        req.SignDailyReq2: JmParser.ParseSignDailyReq2,
        req.GetDailyReq2: JmParser.ParseDailyReq2,
        req.GetBuyComicsReq2: JmParser.ParseBuyComicsReq2,
    }

    def __call__(self, task):
        data = {"st": task.status}
        try:
            if task.status != Status.Ok:
                return
            v = JmParser.LoadsJson(task.res.raw.content, url=task.req.url, allowEmpty=False)
            code = v.get("code")
            data["errorMsg"] = v.get("errorMsg", "")
            data["message"] = v.get("message", "")
            if code != 200:
                data["st"] = Status.Error
                return
            if not v.get("data"):
                data["data"] = {}
                return

            decoded = task.req.ParseData(v.get("data"))
            parser = self._PARSERS.get(type(task.req))
            data2 = parser(decoded) if parser else JmParser.LoadsJson(decoded)
            data["st"] = Status.Ok
            data["data"] = data2
        except Exception as es:
            data["st"] = Status.ParseError
            data["errorMsg"] = task.res.GetText()
            Log.Warn("url:{}, data:{}".format(task.req.url, task.res.GetText()))
            Log.Error(es)
        finally:
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.GetPromoteListReq2)
class GetPromoteListReq2Handler(object):
    def __call__(self, task: Task):
        data = {"st": task.status}
        try:
            if task.status != Status.Ok:
                return
            code, rawData, errMsg, msg = JmParser.ParseEnvelope(task.res.raw.content, url=task.req.url)
            data["errorMsg"] = errMsg
            data["message"] = msg
            if code != 200:
                data["st"] = Status.Error
                return
            bookList, total = JmParser.ParsePromoteListReq2(task.req.ParseData(rawData))
            data["st"] = Status.Ok
            data["bookList"] = bookList
            data["total"] = total
        except Exception as es:
            data["st"] = Status.ParseError
            data["errorMsg"] = task.res.GetText()
            Log.Warn("url:{}, data:{}".format(task.req.url, task.res.GetText()))
            Log.Error(es)
        finally:
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.LikeReq2)
class LikeReq2Handler(object):
    def __call__(self, task: Task):
        data = {"st": task.status}
        try:
            if task.status != Status.Ok:
                return
            code, rawData, errMsg, msg = JmParser.ParseEnvelope(task.res.raw.content, url=task.req.url)
            data["errorMsg"] = errMsg
            data["message"] = msg
            if code != 200:
                data["st"] = Status.Error
                return
            st, resMsg = JmParser.ParseLikeReq2(task.req.ParseData(rawData))
            data["st"] = st
            data["message"] = resMsg
        except Exception as es:
            data["st"] = Status.ParseError
            data["errorMsg"] = task.res.GetText()
            Log.Warn("url:{}, data:{}".format(task.req.url, task.res.GetText()))
            Log.Error(es)
        finally:
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.DelCommentReq2)
class DelCommentReq2Handler(object):
    def __call__(self, task: Task):
        data = {"st": task.status}
        try:
            if task.status != Status.Ok:
                return
            code, rawData, errMsg, msg = JmParser.ParseEnvelope(task.res.raw.content, url=task.req.url)
            data["errorMsg"] = errMsg
            data["message"] = msg
            if code != 200:
                data["st"] = Status.Error
                return
            st, resMsg = JmParser.ParseCommentDeleteReq2(task.req.ParseData(rawData))
            data["st"] = st
            data["message"] = resMsg
        except Exception as es:
            data["st"] = Status.ParseError
            data["errorMsg"] = task.res.GetText()
            Log.Warn("url:{}, data:{}".format(task.req.url, task.res.GetText()))
            Log.Error(es)
        finally:
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.DelHistoryReq2)
class DelHistoryReq2Handler(object):
    def __call__(self, task: Task):
        data = {"st": task.status}
        try:
            if task.status != Status.Ok:
                return
            code, rawData, errMsg, msg = JmParser.ParseEnvelope(task.res.raw.content, url=task.req.url)
            data["errorMsg"] = errMsg
            data["message"] = msg
            if code != 200:
                data["st"] = Status.Error
                return
            st, resMsg = JmParser.ParseDelHistoryReq2(task.req.ParseData(rawData))
            data["st"] = st
            data["message"] = resMsg
        except Exception as es:
            data["st"] = Status.ParseError
            data["errorMsg"] = task.res.GetText()
            Log.Warn("url:{}, data:{}".format(task.req.url, task.res.GetText()))
            Log.Error(es)
        finally:
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.LogoutReq2)
@handler(req.RegisterReq2)
@handler(req.RegisterConfirmReq2)
@handler(req.ForgotPasswordReq2)
class AuthActionReq2Handler(object):
    def __call__(self, task: Task):
        data = {"st": task.status}
        try:
            if task.status != Status.Ok:
                return
            code, rawData, errMsg, msg = JmParser.ParseEnvelope(task.res.raw.content, url=task.req.url)
            data["errorMsg"] = errMsg
            data["message"] = msg
            if code != 200:
                data["st"] = Status.Error
                data["msg"] = errMsg or msg
                return
            decoded = task.req.ParseData(rawData) if rawData else ""
            st, resMsg, rawDict = JmParser.ParseAuthActionReq2(decoded)
            data["st"] = st
            data["message"] = resMsg or msg
            data["msg"] = data["message"] or errMsg
            data["data"] = rawDict
        except Exception as es:
            data["st"] = Status.ParseError
            data["errorMsg"] = task.res.GetText()
            data["msg"] = data["errorMsg"]
            Log.Warn("url:{}, data:{}".format(task.req.url, task.res.GetText()))
            Log.Error(es)
        finally:
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.GetFavoriteTagsReq2)
class GetFavoriteTagsReq2Handler(object):
    def __call__(self, task: Task):
        data = {"st": task.status}
        try:
            if task.status != Status.Ok:
                return
            code, rawData, errMsg, msg = JmParser.ParseEnvelope(task.res.raw.content, url=task.req.url)
            data["errorMsg"] = errMsg
            data["message"] = msg
            if code != 200:
                data["st"] = Status.Error
                return
            tags = JmParser.ParseFavoriteTagsReq2(task.req.ParseData(rawData))
            data["st"] = Status.Ok
            data["tags"] = tags
        except Exception as es:
            data["st"] = Status.ParseError
            data["errorMsg"] = task.res.GetText()
            Log.Warn("url:{}, data:{}".format(task.req.url, task.res.GetText()))
            Log.Error(es)
        finally:
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.GetTagBlockReq2)
class GetTagBlockReq2Handler(object):
    def __call__(self, task: Task):
        data = {"st": task.status}
        try:
            if task.status != Status.Ok:
                return
            code, rawData, errMsg, msg = JmParser.ParseEnvelope(task.res.raw.content, url=task.req.url)
            data["errorMsg"] = errMsg
            data["message"] = msg
            if code != 200:
                data["st"] = Status.Error
                return
            info = JmParser.ParseTagBlockReq2(task.req.ParseData(rawData))
            data["st"] = Status.Ok
            data["tagBlock"] = info
            data["data"] = info
        except Exception as es:
            data["st"] = Status.ParseError
            data["errorMsg"] = task.res.GetText()
            Log.Warn("url:{}, data:{}".format(task.req.url, task.res.GetText()))
            Log.Error(es)
        finally:
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.UpdateNotificationReq2)
@handler(req.ToggleAlbumSerTrackReq2)
class NotificationAndTrackActionReq2Handler(object):

    def __call__(self, task: Task):
        data = {"st": task.status}
        try:
            if task.status != Status.Ok:
                return
            v = JmParser.LoadsJson(task.res.raw.content, url=task.req.url, allowEmpty=False)
            code = v.get("code")
            data["errorMsg"] = v.get("errorMsg", "") or ""
            data["message"] = v.get("message", "") or ""
            rawPayload = v.get("data")
            parsed = None
            if rawPayload is not None and rawPayload != "":
                try:
                    decrypted = task.req.ParseData(rawPayload)
                    parsed = JmParser.LoadsJson(decrypted, url=task.req.url)
                except Exception:
                    parsed = None
            msg = ""
            if isinstance(parsed, dict):
                msg = str(parsed.get("msg") or parsed.get("message") or "").strip()
            elif isinstance(parsed, str):
                msg = parsed.strip()
            if code != 200:
                data["st"] = Status.Error
                if msg and not data["errorMsg"]:
                    data["errorMsg"] = msg
                return
            if isinstance(parsed, dict) and parsed.get("status") is not None:
                rawStatus = parsed.get("status")
                if rawStatus not in ("ok", "success", 1, "1", True, ""):
                    data["st"] = Status.Error
                    if msg:
                        data["errorMsg"] = msg
                        data["message"] = msg
                    return
            data["st"] = Status.Ok
            data["data"] = parsed
            if msg:
                data["message"] = msg
        except Exception as es:
            data["st"] = Status.ParseError
            data["errorMsg"] = task.res.GetText()
            Log.Warn("url:{}, data:{}".format(task.req.url, task.res.GetText()))
            Log.Error(es)
        finally:
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.PostSurveyReq2)
class PostSurveyReq2Handler(object):

    def __call__(self, task: Task):
        data = {"st": task.status}
        try:
            if task.status != Status.Ok:
                return
            code, rawData, errMsg, msg = JmParser.ParseEnvelope(task.res.raw.content, url=task.req.url)
            data["errorMsg"] = errMsg
            data["message"] = msg
            parsedRaw = None
            if rawData:
                try:
                    parsedRaw = task.req.ParseData(rawData)
                except Exception:
                    parsedRaw = None
            if code != 200:
                if parsedRaw:
                    _, surveySt, parsedMsg, answers = JmParser.ParseSurveySubmitReq2(parsedRaw)
                    if parsedMsg and not data["errorMsg"]:
                        data["errorMsg"] = parsedMsg
                    data["surveyStatus"] = surveySt
                    data["answers"] = answers
                data["st"] = Status.Error
                return
            st, surveySt, parsedMsg, answers = JmParser.ParseSurveySubmitReq2(parsedRaw if parsedRaw is not None else "{}")
            data["st"] = st
            data["surveyStatus"] = surveySt
            data["answers"] = answers
            if parsedMsg:
                data["message"] = parsedMsg
                if st != Status.Ok and not data["errorMsg"]:
                    data["errorMsg"] = parsedMsg
        except Exception as es:
            data["st"] = Status.ParseError
            data["errorMsg"] = task.res.GetText()
            Log.Warn("url:{}, data:{}".format(task.req.url, task.res.GetText()))
            Log.Error(es)
        finally:
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.GetNotificationsReq2)
class GetNotificationsReq2Handler(object):
    def __call__(self, task: Task):
        data = {"st": task.status}
        try:
            if task.status != Status.Ok:
                return
            code, rawData, errMsg, msg = JmParser.ParseEnvelope(task.res.raw.content, url=task.req.url)
            data["errorMsg"] = errMsg
            data["message"] = msg
            if code != 200:
                data["st"] = Status.Error
                return
            items, total = JmParser.ParseNotificationsReq2(task.req.ParseData(rawData))
            data["st"] = Status.Ok
            data["list"] = items
            data["total"] = total
        except Exception as es:
            data["st"] = Status.ParseError
            data["errorMsg"] = task.res.GetText()
            Log.Warn("url:{}, data:{}".format(task.req.url, task.res.GetText()))
            Log.Error(es)
        finally:
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.GetNotificationsUnreadReq2)
class GetNotificationsUnreadReq2Handler(object):
    def __call__(self, task: Task):
        data = {"st": task.status}
        try:
            if task.status != Status.Ok:
                return
            code, rawData, errMsg, msg = JmParser.ParseEnvelope(task.res.raw.content, url=task.req.url)
            data["errorMsg"] = errMsg
            data["message"] = msg
            if code != 200:
                data["st"] = Status.Error
                return
            unread = JmParser.ParseNotificationsUnreadReq2(task.req.ParseData(rawData))
            data["st"] = Status.Ok
            data["unread"] = unread
            data["data"] = unread
        except Exception as es:
            data["st"] = Status.ParseError
            data["errorMsg"] = task.res.GetText()
            Log.Warn("url:{}, data:{}".format(task.req.url, task.res.GetText()))
            Log.Error(es)
        finally:
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.GetAlbumSerTrackReq2)
class GetAlbumSerTrackReq2Handler(object):
    def __call__(self, task: Task):
        data = {"st": task.status}
        try:
            if task.status != Status.Ok:
                return
            code, rawData, errMsg, msg = JmParser.ParseEnvelope(task.res.raw.content, url=task.req.url)
            data["errorMsg"] = errMsg
            data["message"] = msg
            if code != 200:
                data["st"] = Status.Error
                return
            info = JmParser.ParseAlbumSerTrackReq2(task.req.ParseData(rawData))
            data["st"] = Status.Ok
            data["trackInfo"] = info
            data["data"] = info
        except Exception as es:
            data["st"] = Status.ParseError
            data["errorMsg"] = task.res.GetText()
            Log.Warn("url:{}, data:{}".format(task.req.url, task.res.GetText()))
            Log.Error(es)
        finally:
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.GetAlbumTrackListReq2)
class GetAlbumTrackListReq2Handler(object):
    def __call__(self, task: Task):
        data = {"st": task.status}
        try:
            if task.status != Status.Ok:
                return
            code, rawData, errMsg, msg = JmParser.ParseEnvelope(task.res.raw.content, url=task.req.url)
            data["errorMsg"] = errMsg
            data["message"] = msg
            if code != 200:
                data["st"] = Status.Error
                return
            bookList, total = JmParser.ParseAlbumTrackListReq2(task.req.ParseData(rawData))
            data["st"] = Status.Ok
            data["bookList"] = bookList
            data["total"] = total
        except Exception as es:
            data["st"] = Status.ParseError
            data["errorMsg"] = task.res.GetText()
            Log.Warn("url:{}, data:{}".format(task.req.url, task.res.GetText()))
            Log.Error(es)
        finally:
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


async def _CloseStreamResponse(r, finished: bool):
    if not finished:
        quitNow = getattr(r, "quit_now", None)
        if quitNow is not None:
            quitNow.set()
        streamTask = getattr(r, "astream_task", None)
        if streamTask is not None and not streamTask.done():
            streamTask.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await streamTask
            return
    with suppress(asyncio.CancelledError, Exception):
        await r.aclose()


@handler(req.DownloadBookReq)
class DownloadBookHandler(object):
    async def __call__(self, backData):
        task = backData
        ttfb_time = 0
        status_code = 0
        totalSize = 0
        if backData.status != Status.Ok:
            if backData.bakParam:
                TaskBase.taskObj.downloadBack.emit(backData.backParam, -backData.status, 0, b"")
            return

        fileSize = 0
        request = backData.req
        index = backData.index
        cfHit = False
        isFail = False
        data = b""
        try:
            try:
                r = await task.session.get(
                    request.url,
                    headers=request.headers,
                    timeout=None,
                    proxies=request.proxy,
                    stream=True,
                )
                streamFinished = False
                try:
                    ttfb_time = r.infos.get(CurlInfo.STARTTRANSFER_TIME)
                    status_code = r.status_code
                    cfHit = r.headers.get("cf-cache-status", False)

                    if r.status_code == 404 or r.status_code == 403:
                        backData.status = Status.Error
                        isReset = backData.req.ResetToSwitchNextUrl()
                        if isReset and backData.req.resetCnt >= 0:
                            backData.req.isReset = True
                            if backData.backParam:
                                TaskBase.taskObj.downloadBack.emit(backData.backParam, -Status.Resetting, fileSize, b"")
                            Server().ReDownload(backData)
                            return
                        else:
                            if backData.backParam:
                                TaskBase.taskObj.downloadBack.emit(backData.backParam, -Status.Error, fileSize, b"")
                            return
                    elif r.status_code != 200:
                        backData.status = Status.Error
                        if backData.backParam:
                            TaskBase.taskObj.downloadBack.emit(backData.backParam, -Status.Error, fileSize, b"")
                        return

                    contentLen = r.headers.get("Content-Length") or r.headers.get("content-length")
                    try:
                        expectedSize = int(contentLen) if contentLen is not None else 1024 * 512
                    except (TypeError, ValueError):
                        expectedSize = 1024 * 512

                    buf = bytearray()
                    send = 0
                    now = time.time()
                    cancelCheck = getattr(task, "cancelCheck", None)
                    cancelled = False
                    async for chunk in r.aiter_content():
                        if cancelCheck and cancelCheck():
                            cancelled = True
                            break
                        buf.extend(chunk)
                        chunkLen = len(chunk)
                        totalSize += chunkLen
                        send += chunkLen
                        cur = time.time()
                        if cur - now >= 0.1:
                            if backData.backParam:
                                TaskBase.taskObj.downloadBack.emit(backData.backParam, send, expectedSize, b"")
                            send = 0
                            now = cur
                    if cancelled:
                        del buf
                        return
                    streamFinished = True

                    data = bytes(buf)
                    del buf
                    fileSize = len(data)
                    if send > 0 and backData.backParam:
                        TaskBase.taskObj.downloadBack.emit(backData.backParam, send, fileSize, b"")
                finally:
                    await _CloseStreamResponse(r, streamFinished)

            except asyncio.CancelledError:
                raise
            except Exception as es:
                isFail = True
                task.status = ClassifyRequestError(es, isDownload=True)
                Log.Error(es)

            if len(data) < 20 or isFail:
                Log.Warn(f"download_error_picture, url:{backData.req.url}, data:{len(data)}, is_fail:{isFail}")
                if not data and not isFail and status_code == 200:
                    backData.req.MarkSpacePic()
                    if backData.req.TryRetrySpacePic():
                        backData.req.isReset = True
                        if backData.bakParam:
                            TaskBase.taskObj.downloadBack.emit(backData.backParam, -Status.Resetting, fileSize, b"")
                        Server().ReDownload(backData)
                        return
                    if backData.bakParam:
                        TaskBase.taskObj.downloadBack.emit(backData.bakParam, -Str.SpacePic, fileSize, b"")
                    return
                backData.req.ResetToSwitchNextUrl()
                if backData.req.resetCnt >= 0:
                    backData.req.isReset = True
                    if backData.bakParam:
                        TaskBase.taskObj.downloadBack.emit(backData.backParam, -Status.Resetting, fileSize, b"")
                    Server().ReDownload(backData)
                    return
                else:
                    if backData.status == Status.Ok:
                        backData.status = Status.DownloadBusy
                    if backData.bakParam:
                        TaskBase.taskObj.downloadBack.emit(backData.backParam, -backData.status, fileSize, b"")
                    return

            w, h, mat, isAni = await asyncio.to_thread(ToolUtil.GetPictureSize, data)

            if len(data) > 0 and backData.req.saveParam and not isAni:
                try:
                    saveParam = backData.req.saveParam
                    newData = await asyncio.to_thread(
                        ToolUtil.SegmentationPicture,
                        data,
                        saveParam[0],
                        saveParam[1],
                        saveParam[2],
                    )
                    if newData:
                        data = newData
                except Exception as es:
                    Log.Error(es)

            if backData.backParam and len(data) > 0:
                from task.task_download import TaskDownload
                TaskDownload().SetPicMeta(backData.backParam, (w, h, mat, isAni))

            if config.IsUseCache and len(data) > 0:
                try:
                    if backData.req.cachePath or backData.req.savePath:
                        if backData.req.cachePath:
                            TaskCache().AddCacheDiskPath(ToolUtil.GetPictureName(backData.req.cachePath, mat), data)

                        for path in [backData.req.savePath]:
                            filePath = path
                            if not path:
                                continue
                            await asyncio.to_thread(ToolUtil.SaveDownloadPicture, data, filePath, mat, isAni)
                            Log.Debug("add download cache, cachePath:{}".format(filePath))
                except Exception as es:
                    Log.Error(es)
                    if backData.bakParam:
                        TaskBase.taskObj.downloadBack.emit(backData.backParam, -2, fileSize, b"")
                    return

            if backData.bakParam:
                TaskBase.taskObj.downloadBack.emit(backData.backParam, 0, fileSize, data)

            Log.Info("response{}-> backId:{}, {}, st:{}, hit:{}".format(
                index, backData.backParam, backData.req.__class__.__name__,
                backData.status, cfHit))

        except asyncio.CancelledError:
            raise
        except Exception as es:
            backData.status = Status.DownloadFail
            Log.Error(es)
            if backData.bakParam:
                TaskBase.taskObj.downloadBack.emit(backData.backParam, -backData.status, fileSize, b"")
        finally:
            if task.req.isImg and isinstance(ttfb_time, (int, float)):
                TaskBase.taskObj.statuImgBack.emit(ttfb_time, backData.status, status_code, totalSize)


@handler(req.GetProxyIpInfoReq)
class GetProxyIpInfoReqHandler(object):
    def __call__(self, task):
        data = {"st": task.status, "data": task.res.GetText()}
        try:
            if task.status != Status.Ok:
                return

            from natsort import natsorted
            ips = json.loads(task.res.raw.content)
            allIps = []
            if isinstance(ips, list):
                for ip in ips:
                    v = ip.split(":")
                    if not v or not v[0]:
                        continue
                    allIps.append(v[0])
                data['list'] = natsorted(allIps)
            else:
                data['list'] = []
        except Exception as es:
            data["st"] = Status.ParseError
            Log.Error(es)
        finally:
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.GetCfDnsReq)
@handler(req.GetIpInfoReq)
class GetRawHandler(object):
    def __call__(self, task):
        data = {"st": task.status, "data": task.res.GetText()}
        try:
            if task.status != Status.Ok:
                return
            data['data'] = task.res.raw.content
        except Exception as es:
            data["st"] = Status.ParseError
            Log.Error(es)
        finally:
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.DnsOverHttpsReq)
class DnsOverHttpsReqHandler(object):
    def __call__(self, task):
        recordType = getattr(task.req, "recordType", "A")
        data = {"st": task.status, "data": task.res.GetText(), "recordType": recordType}
        isReset = False
        fallbackDirect = False
        try:
            if task.status != Status.Ok:
                return
            if task.res.raw.status_code != 200:
                data["st"] = Status.Error
                isReset = True
                return
            info = json.loads(task.res.raw.content)
            if not isinstance(info, dict):
                data["st"] = Status.ParseError
                isReset = True
                return
            answer = info.get("Answer")
            data['Answer'] = answer
            ips = req.DnsOverHttpsReq.ParseAnswerIps(answer, recordType)
            if not ips:
                dnsStatus = info.get("Status", 0)
                if recordType == "AAAA" and getattr(task.req, "fallbackToIpv4", False):
                    ipv4Ips = req.DnsOverHttpsReq.ParseAnswerIps(answer, "A")
                    if ipv4Ips:
                        data["recordType"] = "A"
                        return
                    if dnsStatus in (0, None):
                        fallbackDirect = True
                        data["st"] = Status.Error
                        return
                data["st"] = Status.Error
                isReset = True
        except Exception as es:
            data["st"] = Status.ParseError
            isReset = True
            Log.Error(es)
        finally:
            if fallbackDirect and task.req.FallbackToIpv4(preferCurrentDoh=True):
                task.req.isReset = True
                Server().Send(task.req, backParam=task.backParam)
                return
            if isReset and task.req.resetCnt >= 0 and task.req.ResetToSwitchNextUrl():
                task.req.isReset = True
                Server().Send(task.req, backParam=task.backParam)
                return
            if isReset and task.req.FallbackToIpv4(preferCurrentDoh=False):
                task.req.isReset = True
                Server().Send(task.req, backParam=task.backParam)
                return
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.GetEchConfigReq)
class GetEchConfigReqHandler(object):
    def __call__(self, task):
        data = {"st": task.status, "data": task.res.GetText()}
        isReset = False
        try:
            if task.status != Status.Ok:
                return

            if task.res.raw.status_code != 200:
                isReset = True

            info = task.res.raw.content
            data['data'] = task.req.parse_dns_response(info)
        except Exception as es:
            data["st"] = Status.ParseError
            Log.Error(es)
        finally:
            if isReset and task.req.resetCnt >= 0:
                task.req.ResetToSwitchNextUrl()
                task.req.isReset = True
                Server().Send(task.req, backParam=task.backParam)
                return
            else:
                if task.backParam:
                    TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.SpeedTestPingReq)
@handler(req.SpeedTestPing2Req)
class SpeedTestPingHandler(object):
    def __call__(self, task):
        data = {"st": task.status, "data": task.res.GetText()}
        if hasattr(task.res.raw, "elapsed"):
            if task.res.raw.status_code == 401 or task.res.raw.status_code == 200:
                if isinstance(task.res.raw.elapsed, timedelta):
                    data["data"] = str(
                        (task.res.raw.elapsed.seconds * 1000 + task.res.raw.elapsed.microseconds / 1000) // 4)
                else:
                    data["data"] = str(task.res.raw.elapsed * 1000 // 4)
            else:
                data["st"] = Status.Error
                data["data"] = "0"
            if task.bakParam:
                TaskBase.taskObj.taskBack.emit(task.bakParam, pickle.dumps(data))
        else:
            data["data"] = "0"
            if task.bakParam:
                TaskBase.taskObj.taskBack.emit(task.bakParam, pickle.dumps(data))


@handler(req.SpeedTestReq)
class SpeedTestHandler(object):
    async def __call__(self, backData):
        data = {"st": backData.status, "data": ""}
        if backData.status != Status.Ok:
            if backData.bakParam:
                TaskBase.taskObj.taskBack.emit(backData.bakParam, pickle.dumps(data))
        else:
            request = backData.req
            index = backData.index
            try:
                now = time.time()
                async with requests2.AsyncSession(
                    curl_options=copy.deepcopy(request.curl_opt), max_clients=1
                ) as session:
                    r = await session.get(
                        request.url,
                        headers=request.headers,
                        timeout=backData.timeout,
                        proxies=request.proxy,
                    )

                fileSize = int(r.headers.get('Content-Length', 0))
                getSize = len(r.content)


                consume = time.time() - now
                if consume == 0:
                    consume = 0.1
                downloadSize = getSize / consume
                speed = ToolUtil.GetDownloadSize(downloadSize)
                if backData.bakParam:
                    data["data"] = speed
                    TaskBase.taskObj.taskBack.emit(backData.bakParam, pickle.dumps(data))

            except asyncio.CancelledError:
                raise
            except Exception as es:
                Log.Error(es)
                data["st"] = Status.DownloadFail
                if backData.bakParam:
                    TaskBase.taskObj.taskBack.emit(backData.bakParam, pickle.dumps(data))


@handler(req.GetBestCfIpReq)
class GetBestCfIpReqHandler(object):
    def __call__(self, task):
        data = {"st": task.status, "data": task.res.GetText()}
        try:
            if task.status != Status.Ok:
                return

            data['list'] = ToolUtil.ExportIpsByStr(task.res.raw.text)
        except Exception as es:
            data["st"] = Status.ParseError
            Log.Error(es)
        finally:
            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))


@handler(req.GetJmServerReq)
class GetJmServerHandler(object):
    def __call__(self, task):
        data = {
            "st": task.status,
            "data": {},
            "domains": [],
            "source": "",
            "url": task.req.url,
            "isBackup": False,
        }
        needRetry = False
        try:
            if task.status == Status.Ok:
                raw = getattr(task.res, "raw", None)
                statusCode = getattr(raw, "status_code", 0) if raw is not None else 0
                if raw is not None and statusCode == 200:
                    content = raw.content if hasattr(raw, "content") else task.res.GetText()
                    parsed = JmCryptoTool.decode_host_config(content)
                    domains = GlobalConfig.ExtractHostDiscoveryUrls(parsed)
                    if domains:
                        data["st"] = Status.Ok
                        data["data"] = parsed
                        data["domains"] = domains
                        data["source"] = "online"
                        data["url"] = task.req.url
                        data["isBackup"] = False
                    else:
                        data["st"] = Status.ParseError
                        needRetry = True
                else:
                    data["st"] = Status.Error
                    needRetry = True
        except Exception as es:
            Log.Warn(f"get jm server parse fail, url:{task.req.url}, err:{es}")
            data["st"] = Status.ParseError
            needRetry = True
        finally:
            if needRetry and task.req.resetCnt >= 0 and task.req.ResetToSwitchNextUrl():
                task.req.isReset = True
                Server().Send(task.req, backParam=task.backParam)
                return

            if data["st"] != Status.Ok and getattr(task.req, "allowBackup", True):
                try:
                    backupData = JmCryptoTool.get_backup_host_config()
                    backupDomains = GlobalConfig.ExtractHostDiscoveryUrls(backupData)
                    if backupDomains:
                        data["errorSt"] = data["st"]
                        data["st"] = Status.Ok
                        data["data"] = backupData
                        data["domains"] = backupDomains
                        data["source"] = "backup"
                        data["isBackup"] = True
                        Log.Warn(
                            f"all jm server discovery urls failed (last st:{data['errorSt']}), fallback to built-in hostCode"
                        )
                except Exception as es:
                    Log.Error(es)

            if task.backParam:
                TaskBase.taskObj.taskBack.emit(task.backParam, pickle.dumps(data))

