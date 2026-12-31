from collections import OrderedDict
import json
import re
from typing import Any, Dict, List, Tuple, Union

from tools.jm_crypto import JmCryptoTool
from tools.log import Log
from tools.status import Status


class JmParser:


    @staticmethod
    def LoadsJson(
        result: Union[str, bytes, dict, list, None],
        url: str = "",
        allowEmpty: bool = True,
    ) -> Any:
        if result is None or result == "" or result == b"":
            if allowEmpty:
                return {}
            raise ValueError("empty json content")
        if isinstance(result, (dict, list)):
            return result
        if isinstance(result, bytes):
            result = result.decode("utf-8", errors="ignore")
        try:
            return json.loads(result)
        except json.JSONDecodeError:
            stripped = result.lstrip("\ufeff \t\r\n")
            if stripped.startswith(("{", "[")):
                try:
                    obj, end = json.JSONDecoder().raw_decode(stripped)
                except json.JSONDecodeError:
                    pass
                else:
                    trailing = stripped[end:].strip()
                    if trailing:
                        if url:
                            Log.Warn("url:{}, json trailing data:{}".format(url, trailing))
                        else:
                            Log.Warn("json trailing data:{}".format(trailing))
                    return obj
            raise

    @staticmethod
    def _SafeInt(value: Any, default: int = 0) -> int:
        if value is None or value == "":
            return default
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    @staticmethod
    def ParseEnvelope(rawContent: Union[str, bytes, dict], url: str = "") -> Tuple[int, Any, str, str]:
        raw = JmParser.LoadsJson(rawContent, url=url)
        if not isinstance(raw, dict):
            return 0, "", "", ""
        code = JmParser._SafeInt(raw.get("code"), 0)
        return code, raw.get("data"), raw.get("errorMsg", "") or "", raw.get("message", "") or ""

    @staticmethod
    def ParseMsgReq2(result: Union[str, bytes, dict]) -> Tuple[str, str]:
        raw = JmParser.LoadsJson(result)
        if not isinstance(raw, dict):
            return Status.Error, str(raw) if raw else ""
        status = raw.get("status")
        msg = raw.get("msg") or raw.get("message") or ""
        if status in ("ok", "success", 1, "1", True):
            return Status.Ok, msg
        return Status.Error, msg

    @staticmethod
    def ParseMsg(data: Union[str, bytes]) -> Tuple[bool, str]:
        if isinstance(data, bytes):
            data = data.decode("utf-8", errors="ignore")
        isSuc = False
        msg = ""
        errList = re.findall(r"(?<=toastr\[\'error\'\]\(\").*\"", data)
        if errList:
            msg = "\n".join(errList)

        mo = re.search(r"(?<=toastr\[\'success\'\]\(\").*\"", data)
        if mo:
            isSuc = True
            msg = mo.group().strip("\"")
        return isSuc, msg


    @staticmethod
    def ParseBookInfo(v: dict):
        from tools.book import BookInfo
        b = BookInfo()
        b.baseInfo.id = str(v.get("id", "")) if v.get("id") is not None else ""
        b.baseInfo.author = v.get("author")
        b.baseInfo.title = v.get("name")
        b.baseInfo.coverUrl = "/media/albums/{}_3x4.jpg".format(b.baseInfo.id)
        updateAt = v.get("update_at")
        if isinstance(updateAt, int):
            b.baseInfo.addTime = updateAt
        elif isinstance(updateAt, str) and updateAt.isdigit():
            b.baseInfo.addTime = int(updateAt)
        categoryObj = v.get("category")
        if isinstance(categoryObj, dict):
            category = categoryObj.get("title")
            if category:
                b.baseInfo.category.append(category)
        subCategoryObj = v.get("category_sub")
        if isinstance(subCategoryObj, dict):
            category = subCategoryObj.get("title")
            if category:
                b.baseInfo.category.append(category)
        return b

    @staticmethod
    def ParseBookList(rawList: list) -> list:
        data = []
        for v in rawList or []:
            if isinstance(v, dict):
                data.append(JmParser.ParseBookInfo(v))
        return data

    @staticmethod
    def ParseIndex2(result: Union[str, bytes, list]) -> list:
        from tools.book import IndexInfo
        parseData = []
        raw = JmParser.LoadsJson(result)
        for v in raw or []:
            info = IndexInfo()
            bookList = JmParser.ParseBookList(v.get("content", []))
            info.title = v.get("title", "")
            info.id = v.get("id", "")
            info.slug = v.get("slug", "")
            info.type = v.get("type", "")
            info.bookList = bookList
            info.filter_val = v.get("filter_val", "")
            parseData.append(info)
        return parseData

    @staticmethod
    def ParseLatest2(result: Union[str, bytes, list]) -> list:
        raw = JmParser.LoadsJson(result)
        return JmParser.ParseBookList(raw if isinstance(raw, list) else raw.get("list", []))

    @staticmethod
    def ParsePromoteListReq2(result: Union[str, bytes, dict]) -> Tuple[list, int]:
        raw = JmParser.LoadsJson(result)
        if isinstance(raw, list):
            bookList = JmParser.ParseBookList(raw)
            return bookList, len(bookList)
        bookList = JmParser.ParseBookList(raw.get("list", []) or raw.get("content", []))
        total = JmParser._SafeInt(raw.get("total"), len(bookList))
        return bookList, total

    @staticmethod
    def ParseSearch2(result: Union[str, bytes, dict]) -> Tuple[int, list]:
        raw = JmParser.LoadsJson(result)
        total = JmParser._SafeInt(raw.get("total"), 0)
        bookList = JmParser.ParseBookList(raw.get("content", []))
        return total, bookList


    @staticmethod
    def ParseCategory2(result: Union[str, bytes, dict]) -> Tuple[list, OrderedDict]:
        from tools.book import Category
        raw = JmParser.LoadsJson(result)
        categoryList = []
        for v in raw.get("categories", []):
            b = Category()
            b.id = v.get("id")
            b.name = v.get("name")
            b.slug = v.get("slug")
            b.type = v.get("type")
            b.total = v.get("total_albums")
            for v2 in v.get("sub_categories", []):
                b2 = Category()
                b2.id = v2.get("CID")
                b2.name = v2.get("name")
                b2.slug = v2.get("slug")
                b.sub_categories.append(b2)
            categoryList.append(b)
        categoryTitle = OrderedDict()
        for v in raw.get("blocks", []):
            categoryTitle[v.get("title")] = v.get("content")
        return categoryList, categoryTitle

    @staticmethod
    def ParseSearchCategory2(result: Union[str, bytes, dict]) -> Tuple[int, list]:
        raw = JmParser.LoadsJson(result)
        total = JmParser._SafeInt(raw.get("total"), 0)
        bookList = JmParser.ParseBookList(raw.get("content", []))
        return total, bookList

    @staticmethod
    def ParseSerializationReq2(result: Union[str, bytes, dict]) -> Tuple[list, int]:
        raw = JmParser.LoadsJson(result)
        bookList = JmParser.ParseBookList(raw.get("list", []))
        total = JmParser._SafeInt(raw.get("total"), 0)
        return bookList, total

    @staticmethod
    def ParseRandomRecommendReq2(result: Union[str, bytes, list]) -> Tuple[list, int]:
        raw = JmParser.LoadsJson(result)
        bookList = JmParser.ParseBookList(raw if isinstance(raw, list) else raw.get("list", []))
        return bookList, len(bookList)

    @staticmethod
    def ParseHotTagsReq2(result: Union[str, bytes, list]) -> List[str]:
        raw = JmParser.LoadsJson(result)
        if isinstance(raw, list):
            return raw
        return []


    @staticmethod
    def _DedupeEpisodeTitles(items: List[Tuple[Any, str]]) -> None:
        from tools.tool import ToolUtil

        maxLen = 254 // 3 - 1
        entries = []
        counts: Dict[str, int] = {}
        for epsInfo, baseTitle in items:
            normKey = ToolUtil.GetCanSaveName(baseTitle).lower()
            entries.append((epsInfo, baseTitle, normKey))
            counts[normKey] = counts.get(normKey, 0) + 1

        usedKeys = set()
        groupSeq: Dict[str, int] = {}
        for epsInfo, baseTitle, normKey in entries:
            if counts[normKey] == 1 and normKey not in usedKeys:
                epsInfo.title = baseTitle
                usedKeys.add(normKey)
                continue

            seq = groupSeq.get(normKey, 0) + 1
            while True:
                suffix = " ({})".format(seq)
                candidate = baseTitle + suffix
                candKey = ToolUtil.GetCanSaveName(candidate).lower()
                if candKey == normKey or candKey in usedKeys:
                    basePrefix = ToolUtil.GetCanSaveName(baseTitle)[: max(1, maxLen - len(suffix))].rstrip(" .")
                    candidate = (basePrefix or "_") + suffix
                    candKey = ToolUtil.GetCanSaveName(candidate).lower()
                if candKey not in usedKeys:
                    groupSeq[normKey] = seq
                    usedKeys.add(candKey)
                    epsInfo.title = candidate
                    break
                seq += 1

    @staticmethod
    def ParseBookInfo2(result: Union[str, bytes, dict]):
        from tools.book import BookEps, BookInfo
        from tools.str import Str

        raw = JmParser.LoadsJson(result)
        if not isinstance(raw, dict):
            raw = {}
        b = BookInfo()
        rawId = raw.get("id")
        bookId = str(rawId).strip() if rawId is not None else ""
        b.baseInfo.bookId = bookId
        if bookId:
            b.baseInfo.coverUrl = "/media/albums/{}_3x4.jpg".format(bookId)

        rawSeriesId = raw.get("series_id")
        seriesId = str(rawSeriesId).strip() if rawSeriesId is not None else ""
        if seriesId and seriesId != "0":
            b.baseInfo.series_id = seriesId

        b.baseInfo.title = raw.get("name") or ""
        b.baseInfo.likes = raw.get("likes")
        b.baseInfo.views = raw.get("total_views")
        addTime = raw.get("addtime", "")
        if isinstance(addTime, int):
            b.baseInfo.addTime = addTime
        elif isinstance(addTime, str) and addTime.isdigit():
            b.baseInfo.addTime = int(addTime)

        b.baseInfo.price = JmParser._SafeInt(raw.get("price"), 0)
        rawPurchased = raw.get("purchased")
        if rawPurchased == "":
            b.baseInfo.purchased = b.baseInfo.price <= 0
        elif rawPurchased is not None:
            b.baseInfo.purchased = JmParser._ToBoolFlag(rawPurchased)

        b.baseInfo.authorList = raw.get("author") or []
        b.baseInfo.tagList = raw.get("tags", []) or []
        b.baseInfo.workList = raw.get("works", []) or []
        b.baseInfo.actorList = raw.get("actors", []) or []
        b.baseInfo.realLink = str(raw.get("real_link") or "").strip()
        b.pageInfo.des = raw.get("description") or ""
        b.pageInfo.commentNum = JmParser._SafeInt(raw.get("comment_total"), 0)
        totalPhotos = JmParser._SafeInt(raw.get("total_photos"), 0)
        if totalPhotos > 0:
            b.pageInfo.pages = totalPhotos
        b.baseInfo.isLiked = JmParser._ToBoolFlag(raw.get("liked", False))
        isFavorite = JmParser._ToBoolFlag(raw.get("is_favorite", False))

        for relatedDict in raw.get("related_list", []) or []:
            if not isinstance(relatedDict, dict):
                continue
            related = BookInfo()
            rawRelId = relatedDict.get("id")
            relId = str(rawRelId).strip() if rawRelId is not None else ""
            related.baseInfo.id = relId
            if relId:
                related.baseInfo.coverUrl = "/media/albums/{}_3x4.jpg".format(relId)
            related.baseInfo.title = relatedDict.get("name", "") or ""
            relAuthor = relatedDict.get("author", "")
            if isinstance(relAuthor, list):
                related.baseInfo.authorList = [str(a).strip() for a in relAuthor if str(a or "").strip()]
                related.baseInfo.author = ", ".join(related.baseInfo.authorList)
            else:
                relAuthorStr = str(relAuthor or "").strip()
                related.baseInfo.author = relAuthorStr
                related.baseInfo.authorList = [relAuthorStr] if relAuthorStr else []
            b.related_list.append(related)

        series = raw.get("series", [])
        if isinstance(series, list) and series:
            epsTitleItems = []
            for v in series:
                if not isinstance(v, dict):
                    continue
                index = len(epsTitleItems)
                epsInfo = BookEps()
                epsInfo.index = index
                rawSort = v.get("sort")
                sortLabel = str(rawSort).strip() if rawSort is not None else ""
                if not sortLabel:
                    sortLabel = str(index + 1)
                epsInfo.sortName = sortLabel
                epsInfo.sort = JmParser._SafeInt(sortLabel, index + 1)
                epsName = str(v.get("name") or "").strip()
                if epsName:
                    baseTitle = Str.GetStr(Str.EpisodeTitleWithName).format(sortLabel, epsName)
                else:
                    baseTitle = Str.GetStr(Str.EpisodeTitle).format(sortLabel)
                rawEpsId = v.get("id")
                epsInfo.epsId = str(rawEpsId).strip() if rawEpsId is not None else ""
                epsInfo.epsName = epsName
                b.pageInfo.epsInfo[epsInfo.index] = epsInfo
                epsTitleItems.append((epsInfo, baseTitle))
            if epsTitleItems:
                JmParser._DedupeEpisodeTitles(epsTitleItems)
        if not b.pageInfo.epsInfo:
            epsInfo = BookEps()
            epsInfo.index = 0
            epsInfo.sort = 1
            epsInfo.sortName = "1"
            epsInfo.title = Str.GetStr(Str.EpisodeTitle).format(1)
            epsInfo.epsUrl = "/photo/{}".format(bookId)
            epsInfo.epsId = bookId
            b.pageInfo.epsInfo[0] = epsInfo
            images = raw.get("images")
            if isinstance(images, list) and images:
                b.pageInfo.pages = len(images)
        return b, isFavorite

    @staticmethod
    def ParseBookEpsScramble(data: Union[str, bytes]) -> int:
        try:
            text = data.decode("utf-8", errors="ignore") if isinstance(data, bytes) else str(data)
            mo = re.search(r"(?<=var scramble_id = )\w+", text)
            return int(mo.group())
        except Exception as es:
            Log.Error(es)
            return JmCryptoTool.SCRAMBLE_ID_DEFAULT

    @staticmethod
    def ParseReadBook2(result: Union[str, bytes, dict]):
        from tools.book import BookEps
        raw = JmParser.LoadsJson(result)
        epsInfo = BookEps()
        epsInfo.epsId = raw.get("id")
        epsInfo.series_id = raw.get("series_id")
        epsInfo.epsName = raw.get("name")
        allIds = []
        for v in raw.get("images", []) or []:
            page = v.get("page")
            image = v.get("image")
            allIds.append((page, image))

        for index, v in enumerate(sorted(allIds, key=lambda a: a[0])):
            _, image = v
            mo = re.search(r"(?<=media/photos/{}/).*\?".format(epsInfo.epsId), image)
            if mo:
                name = mo.group().strip("?")
            else:
                name = str(image).split("/")[-1].split("?")[0]
            epsInfo.pictureName[index] = name.split(".")[0]
            epsInfo.pictureUrl[index] = "/media/photos/{}/{}".format(epsInfo.epsId, name)
        epsInfo.allIndex = sorted(epsInfo.pictureUrl.keys())
        epsInfo.scrambleId = raw.get("scramble_id", "")
        return epsInfo


    @staticmethod
    def ParseBookComment(result: Union[str, bytes, dict]) -> Tuple[list, int]:
        from tools.book import CommentInfo
        raw = JmParser.LoadsJson(result)
        commentList = []
        total = JmParser._SafeInt(raw.get("total"), 0)
        for v in raw.get("list", []) or []:
            b = CommentInfo()
            b.id = v.get("CID")
            b.uid = v.get("UID")
            expinfo = v.get("expinfo") or {}
            b.title = expinfo.get("level_name")
            b.level = expinfo.get("level")
            b.name = v.get("username")
            photo = v.get("photo")
            if photo and photo != "nopic-Male.gif" and photo != "nopic-Female.gif":
                b.headUrl = "/media/users/" + photo
            b.content = v.get("content")
            b.like = v.get("likes")
            b.date = v.get("addtime")
            b.linkBookName = v.get("name")
            b.linkBookId = v.get("AID")
            for v2 in v.get("replys", []) or []:
                b2 = CommentInfo()
                b2.id = v2.get("CID")
                b2.uid = v2.get("UID")
                expinfo2 = v2.get("expinfo") or {}
                b2.title = expinfo2.get("level_name")
                b2.level = expinfo2.get("level")
                b2.name = v2.get("username")
                photo2 = v2.get("photo")
                if photo2 and photo2 != "nopic-Male.gif" and photo2 != "nopic-Female.gif":
                    b2.headUrl = "/media/users/" + photo2
                b2.content = v2.get("content")
                b2.like = v2.get("likes")
                b2.date = v2.get("addtime")
                b2.linkBookName = v2.get("name")
                b2.linkBookId = v2.get("AID")
                b.subComments.append(b2)
            commentList.append(b)
        return commentList, total

    @staticmethod
    def ParseSendBookComment(result: Union[str, bytes, dict]) -> str:
        raw = JmParser.LoadsJson(result)
        return raw.get("msg", "") if isinstance(raw, dict) else ""

    @staticmethod
    def ParseLikeReq2(result: Union[str, bytes, dict]) -> Tuple[str, str]:
        raw = JmParser.LoadsJson(result)
        if not isinstance(raw, dict):
            return Status.Error, ""
        status = raw.get("status")
        msg = raw.get("msg", "")
        if status in ("success", "ok", 1, "1", True):
            return Status.Ok, msg
        return Status.Error, msg

    @staticmethod
    def ParseCommentDeleteReq2(result: Union[str, bytes, dict]) -> Tuple[str, str]:
        return JmParser.ParseMsgReq2(result)


    @staticmethod
    def ParseLogin2(result: Union[str, bytes, dict]):
        from tools.user import User
        raw = JmParser.LoadsJson(result)
        u = User()
        u.uid = raw.get("uid")
        u.userName = raw.get("username")
        u.email = raw.get("email", "")
        u.photo = raw.get("photo", "")
        u.sessionId = raw.get("s", "")
        u.title = raw.get("level_name")
        u.level = raw.get("level")
        u.coin = raw.get("coin")
        u.gender = raw.get("gender")
        u.favorites = raw.get("album_favorites")
        u.canFavorites = raw.get("album_favorites_max")
        u.exp = raw.get("exp", 0)
        u.nex_exp = raw.get("nextLevelExp", 0)
        u.jwttoken = raw.get("jwttoken")
        u.adFree = bool(raw.get("ad_free", False))
        u.adFreeBefore = raw.get("ad_free_before", "") or ""
        u.invitationQrcode = raw.get("invitation_qrcode", "") or ""
        u.badges = raw.get("badges", []) or []
        return u

    @staticmethod
    def ParseAuthActionReq2(result: Union[str, bytes, dict]) -> Tuple[str, str, dict]:
        raw = JmParser.LoadsJson(result)
        if not isinstance(raw, dict):
            return Status.Ok, str(raw) if raw else "", {}
        if not raw:
            return Status.Ok, "", {}
        msg = raw.get("msg") or raw.get("message") or ""
        if "status" in raw:
            st, parsedMsg = JmParser.ParseMsgReq2(raw)
            return st, parsedMsg, raw
        return Status.Ok, msg, raw


    @staticmethod
    def ParseFavoritesReq2(result: Union[str, bytes, dict]):
        from tools.book import FavoriteInfo
        f = FavoriteInfo()
        raw = JmParser.LoadsJson(result)
        f.total = JmParser._SafeInt(raw.get("total"), 0)
        f.count = JmParser._SafeInt(raw.get("count"), 0)
        f.bookList = JmParser.ParseBookList(raw.get("list", []))
        folderDict = {}
        f.fold = folderDict
        for v in raw.get("folder_list", []) or []:
            folderDict[v.get("name")] = v.get("FID")
        return f

    @staticmethod
    def ParseHistoryReq2(result: Union[str, bytes, dict]) -> Tuple[list, int]:
        raw = JmParser.LoadsJson(result)
        bookList = JmParser.ParseBookList(raw.get("list", []))
        total = JmParser._SafeInt(raw.get("total"), 0)
        return bookList, total

    @staticmethod
    def ParseDelHistoryReq2(result: Union[str, bytes, dict]) -> Tuple[str, str]:
        return JmParser.ParseMsgReq2(result)

    @staticmethod
    def ParseFavoriteTagsReq2(result: Union[str, bytes, dict, list]) -> list:
        raw = JmParser.LoadsJson(result)
        if isinstance(raw, list):
            return raw
        if isinstance(raw, dict):
            tags = raw.get("list", [])
            return tags if isinstance(tags, list) else []
        return []

    @staticmethod
    def NormalizeFavoriteTags(tags) -> list:
        if not isinstance(tags, list):
            return []
        result = []
        seen = set()
        for item in tags:
            tag = ""
            updatedAt = ""
            if isinstance(item, dict):
                tag = str(item.get("tag") or item.get("name") or "").strip()
                updatedAt = str(item.get("updated_at") or item.get("updatedAt") or "").strip()
            elif item is not None:
                tag = str(item).strip()
            if not tag or tag in seen:
                continue
            seen.add(tag)
            result.append({"tag": tag, "updated_at": updatedAt})
        return result

    @staticmethod
    def NormalizeTagBlockList(tagList) -> list:
        if not isinstance(tagList, list):
            return []
        result = []
        seen = set()
        for item in tagList:
            tag = ""
            blocked = False
            if isinstance(item, dict):
                tag = str(item.get("tag") or item.get("name") or "").strip()
                if "blocked" in item:
                    blocked = bool(item.get("blocked"))
                else:
                    blocked = bool(item.get("selected", False))
            elif item is not None:
                tag = str(item).strip()
                blocked = False
            if not tag or tag in seen:
                continue
            seen.add(tag)
            result.append({"tag": tag, "blocked": blocked})
        return result

    @staticmethod
    def ParseTagBlockReq2(result: Union[str, bytes, dict]) -> dict:
        raw = JmParser.LoadsJson(result)
        if not isinstance(raw, dict):
            return {
                "editable": False,
                "last_confirm_at": "",
                "confirm_next_preview": "",
                "tag_list": [],
            }
        info = dict(raw)
        info["editable"] = bool(raw.get("editable", False))
        info.setdefault("last_confirm_at", "")
        info.setdefault("confirm_next_preview", "")
        info.setdefault("tag_list", [])
        return info


    @staticmethod
    def ParseNotificationsReq2(result: Union[str, bytes, dict, list]) -> Tuple[list, int]:
        raw = JmParser.LoadsJson(result)
        if isinstance(raw, list):
            return raw, len(raw)
        if not isinstance(raw, dict):
            return [], 0
        items = raw.get("list", [])
        if not isinstance(items, list):
            items = []
        total = JmParser._SafeInt(raw.get("total"), len(items))
        return items, total

    @staticmethod
    def GetNotificationUnreadTotal(unread: dict) -> int:
        if not isinstance(unread, dict):
            return JmParser._SafeInt(unread, 0)
        partKeys = ("comic_follow", "site_notice", "survey")
        if any(k in unread for k in partKeys):
            return sum(max(0, JmParser._SafeInt(unread.get(k), 0)) for k in partKeys)
        if "total" in unread:
            return max(0, JmParser._SafeInt(unread.get("total"), 0))
        if "unread" in unread:
            return max(0, JmParser._SafeInt(unread.get("unread"), 0))
        return 0

    @staticmethod
    def ParseNotificationsUnreadReq2(result: Union[str, bytes, dict]) -> dict:
        raw = JmParser.LoadsJson(result)
        if isinstance(raw, dict):
            info = dict(raw)
            if "comic_follow" in info:
                info["comic_follow"] = max(0, JmParser._SafeInt(info.get("comic_follow"), 0))
            if "site_notice" in info:
                info["site_notice"] = max(0, JmParser._SafeInt(info.get("site_notice"), 0))
            if "survey" in info:
                info["survey"] = max(0, JmParser._SafeInt(info.get("survey"), 0))
            if "total" not in info:
                info["total"] = JmParser.GetNotificationUnreadTotal(info)
            else:
                info["total"] = max(0, JmParser._SafeInt(info.get("total"), 0))
            return info
        total = max(0, JmParser._SafeInt(raw, 0))
        return {"total": total}

    @staticmethod
    def _ParseSurveyDatetime(value):
        from datetime import datetime
        if value is None or value == "":
            return None
        if isinstance(value, (int, float)):
            try:
                return datetime.fromtimestamp(float(value))
            except Exception:
                return None
        text = str(value).strip()
        if not text:
            return None
        if text.isdigit():
            try:
                return datetime.fromtimestamp(int(text))
            except Exception:
                return None
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
            try:
                return datetime.strptime(text[:19], fmt)
            except Exception:
                continue
        try:
            return datetime.fromisoformat(text.replace(" ", "T").replace("Z", "+00:00")).replace(tzinfo=None)
        except Exception:
            return None

    @staticmethod
    def NormalizeSurveyAnswers(rawAnswers) -> dict:
        data = rawAnswers
        if isinstance(data, str):
            text = data.strip()
            if not text:
                return {}
            try:
                data = json.loads(text)
            except Exception:
                return {}
        if isinstance(data, list):
            out = {}
            for entry in data:
                if not isinstance(entry, dict):
                    continue
                qid = entry.get("question_id")
                if qid is None:
                    qid = entry.get("id")
                val = entry.get("value")
                if val is None:
                    val = entry.get("answer")
                if qid is not None and val is not None:
                    out[str(qid)] = str(val)
            return out
        if isinstance(data, dict):
            return {str(k): str(v) for k, v in data.items() if v is not None}
        return {}

    @staticmethod
    def ParseNotificationSurvey(item: dict, now=None):
        from datetime import datetime
        if not isinstance(item, dict) or item.get("type") != "qpoll_survey":
            return None
        nowDt = now if isinstance(now, datetime) else datetime.now()
        startDt = JmParser._ParseSurveyDatetime(item.get("start_at"))
        endDt = JmParser._ParseSurveyDatetime(item.get("end_at"))
        isPolled = item.get("is_qpolled") in (True, 1, "1")
        if isPolled:
            status = "completed"
        elif endDt is None or endDt < nowDt or (startDt is not None and startDt > nowDt):
            status = "closed"
        else:
            status = "open"

        bonusMap = {"noads": "ad_free", "exp": "exp", "jcoin": "coin"}
        bonusKey = bonusMap.get(str(item.get("bonus_type") or "").strip())
        reward = None
        if bonusKey:
            reward = {
                "type": bonusKey,
                "name": str(item.get("bonus_type_cname") or ""),
                "amount": JmParser._SafeInt(item.get("bonus_value"), 0),
            }

        rawQuestions = item.get("notice_qpoll")
        questions = []
        if isinstance(rawQuestions, list):
            activeQs = [
                q for q in rawQuestions
                if isinstance(q, dict) and str(q.get("status", "1")) == "1"
            ]
            activeQs.sort(key=lambda q: JmParser._SafeInt(q.get("sort"), 0))
            for q in activeQs:
                qid = q.get("QID")
                if qid is None:
                    qid = q.get("id", "")
                questions.append({
                    "id": str(qid),
                    "title": str(q.get("content") or ""),
                })

        return {
            "id": str(item.get("id") or ""),
            "status": status,
            "questions": questions,
            "reward": reward,
            "answers": JmParser.NormalizeSurveyAnswers(item.get("answers")),
            "start_at": str(item.get("start_at") or ""),
            "end_at": str(item.get("end_at") or ""),
        }

    @staticmethod
    def ParseSurveySubmitReq2(result: Union[str, bytes, dict]) -> Tuple[str, str, str, dict]:
        raw = JmParser.LoadsJson(result)
        if not isinstance(raw, dict):
            return Status.Error, "", str(raw) if raw else "", {}
        surveyStatus = str(raw.get("status") or "").strip()
        msg = str(raw.get("msg") or raw.get("message") or "").strip()
        answers = JmParser.NormalizeSurveyAnswers(raw.get("answers"))
        if surveyStatus in ("ok", "completed"):
            return Status.Ok, surveyStatus, msg, answers
        return Status.Error, surveyStatus, msg, answers

    @staticmethod
    def _ToBoolFlag(value) -> bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return value != 0
        if isinstance(value, str):
            low = value.strip().lower()
            if low in ("", "0", "false", "no", "none", "null", "off"):
                return False
            if low in ("1", "true", "yes", "on", "ok"):
                return True
            return True
        return bool(value)

    @staticmethod
    def ParseAlbumSerTrackReq2(result: Union[str, bytes, dict]) -> dict:
        raw = JmParser.LoadsJson(result)
        if isinstance(raw, dict):
            info = dict(raw)
            tracked = None
            for key in ("tracked", "is_tracking", "is_tracked", "track", "is_track"):
                if key in info:
                    tracked = JmParser._ToBoolFlag(info.get(key))
                    break
            if tracked is None and "data" in info and not isinstance(info.get("data"), (dict, list)):
                tracked = JmParser._ToBoolFlag(info.get("data"))
            info["tracked"] = bool(tracked) if tracked is not None else False
            return info
        return {"tracked": JmParser._ToBoolFlag(raw)}

    @staticmethod
    def ParseAlbumTrackListReq2(result: Union[str, bytes, dict]) -> Tuple[list, int]:
        raw = JmParser.LoadsJson(result)
        if not isinstance(raw, dict):
            return [], 0
        rawItems = raw.get("item")
        if rawItems is None:
            rawItems = raw.get("list", [])
        bookList = JmParser.ParseBookList(rawItems or [])
        total = JmParser._SafeInt(raw.get("totalCnt", raw.get("total")), len(bookList))
        return bookList, total


    @staticmethod
    def ParseWeekCategoriesReq2(result: Union[str, bytes, dict]) -> dict:
        raw = JmParser.LoadsJson(result)
        return raw if isinstance(raw, dict) else {}

    @staticmethod
    def ParseWeekFilterReq2(result: Union[str, bytes, dict]) -> dict:
        raw = JmParser.LoadsJson(result)
        return raw if isinstance(raw, dict) else {}


    @staticmethod
    def ParseDailyReq2(result: Union[str, bytes, dict]) -> dict:
        raw = JmParser.LoadsJson(result)
        return raw if isinstance(raw, dict) else {}

    @staticmethod
    def ParseSignDailyReq2(result: Union[str, bytes, dict]) -> dict:
        raw = JmParser.LoadsJson(result)
        return raw if isinstance(raw, dict) else {}

    @staticmethod
    def ParseBuyComicsReq2(result: Union[str, bytes, dict]) -> dict:
        raw = JmParser.LoadsJson(result)
        return raw if isinstance(raw, dict) else {}
