import base64
import hashlib
import io
import ipaddress
import json
import math
import os
import re
import threading
import time
import uuid
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from lxml import etree

from config import config
from config.setting import Setting
from tools.langconv import Converter
from tools.log import Log
from tools.status import Status
from view.read.read_perf_probe import timed


class CTime(object):
    def __init__(self):
        self._t1 = time.time()

    def Refresh(self, clsName, des='', checkTime=100):
        t2 = time.time()
        diff = int((t2 - self._t1) * 1000)
        if diff >= checkTime:
            text = 'CTime2 consume:{} ms, {}.{}'.format(diff, clsName, des)
            Log.Warn(text)
        self._t1 = t2
        return diff


def time_me(fn):
    def _wrapper(*args, **kwargs):
        start = time.time()
        rt = fn(*args, **kwargs)
        diff = int((time.time() - start) * 1000)
        if diff >= 50:
            clsName = args[0]
            strLog = 'time_me consume,{} ms, {}.{}'.format(diff, clsName, fn.__name__)
            Log.Warn(strLog)
        return rt

    return _wrapper


class ToolUtil(object):
    AllUseFormat = [
        ".jpg", ".png", ".gif", ".webp", ".bmp", ".apng", ".jpeg", ".jxl", ".avif",
        ".heic", ".heif", ".tiff", ".tif", ".jp2", ".j2k", ".tga", ".ico", ".cur",
        ".psd", ".pnm", ".ppm", ".pgm", ".pbm",
    ]
    AllFormatStr = [v.replace(".", "") for v in AllUseFormat]
    _AllUseFormatSet = frozenset(AllUseFormat)
    SrNeedConvertFormat = []                             # sr_vulkan 3.3.0+ 支持全部格式直入超分
    QtNeedConvertFormat = ["jxl", "avif", "heif", "heic", "psd", "jp2", "j2k", "tga"]  # Qt 默认不原生支持，无 sr 编解码时需转 PNG
    SrExportAnimaFormat = ["gif", "webp", "apng", "jxl"] # sr_vulkan 3.3.0+ 原生支持动图导出（含 GIF；按 HAS_AVIF_ENCODE 追加 avif）
    SrExportFormat = ["bmp", "png", "jpg", "gif", "apng", "webp", "jxl", "tiff", "tga", "ico", "jp2"]  # sr_vulkan 3.3.0+ 原生支持导出（按 HAS_AVIF_ENCODE 追加 avif）
    AnimaFormat = ["gif", "webp", "apng", "jxl"]         # 支持的动图导出格式（按 HAS_AVIF_ENCODE 追加 avif）
    NeedConvertFormat = QtNeedConvertFormat

    @staticmethod
    def _HasKnownPictureExt(path: str) -> bool:
        if not path:
            return False
        _, ext = os.path.splitext(path)
        return ext.lower() in ToolUtil._AllUseFormatSet

    @staticmethod
    def _StripKnownPictureExt(path: str) -> str:
        if not path:
            return path
        stem, ext = os.path.splitext(path)
        if ext.lower() in ToolUtil._AllUseFormatSet:
            return stem
        return path

    @staticmethod
    def IsSrNeedConvertFormat(mat: str) -> bool:
        return False

    @staticmethod
    def GetSrExportFormats():
        from tools.image_codec import HasSrAvifEncode
        fmts = list(ToolUtil.SrExportFormat)
        if HasSrAvifEncode() and "avif" not in fmts:
            fmts.append("avif")
        return fmts

    @staticmethod
    def GetSrExportAnimaFormats():
        from tools.image_codec import HasSrAvifEncode
        fmts = list(ToolUtil.SrExportAnimaFormat)
        if HasSrAvifEncode() and "avif" not in fmts:
            fmts.append("avif")
        return fmts

    @staticmethod
    def GetConvertAnimaFormats():
        from tools.image_codec import HasSrAvifEncode
        fmts = list(ToolUtil.AnimaFormat)
        if HasSrAvifEncode() and "avif" not in fmts:
            fmts.append("avif")
        return fmts

    @staticmethod
    def DictToUrl(paramDict):
        assert isinstance(paramDict, dict)
        data = ''
        for k, v in paramDict.items():
            data += quote(str(k)) + '=' + quote(str(v))
            data += '&'
        return data.strip('&')


    @staticmethod
    def ParseFromData(desc, src):
        try:
            if not src:
                return
            if isinstance(src, str):
                src = json.loads(src)
            for k, v in src.items():
                setattr(desc, k, v)
        except Exception as es:
            Log.Error(src)


    @staticmethod
    def GetUrlHost(url):
        host = url.replace("https://", "")
        host = host.replace("http://", "")
        host = host.split("/")[0]
        return host

    @staticmethod
    def GetDateStr(createdTime):
        timeArray = time.strptime(createdTime, "%Y-%m-%dT%H:%M:%S.%f%z")
        tick = int(time.mktime(timeArray) - time.timezone)
        now = int(time.time())
        day = int((int(now - time.timezone) / 86400) - (int(tick - time.timezone) / 86400))
        return time.localtime(tick), day

    @staticmethod
    def GetUpdateStr(createdTime):
        if not createdTime:
            return ""
        timeArray = time.strptime(createdTime, "%Y-%m-%dT%H:%M:%S.%f%z")
        tick = int(time.mktime(timeArray) - time.timezone)
        return ToolUtil.GetUpdateStrByTick(tick)

    @staticmethod
    def GetUpdateStrByTick(tick):
        now = int(time.time())
        day = (now - tick) // (24 * 3600)
        hour = (now - tick) // 3600
        minute = (now - tick) // 60
        second = (now - tick)

        from tools.str import Str
        if day > 0:
            return "{}".format(day) + Str.GetStr(Str.DayAgo)
        elif hour > 0:
            return "{}".format(hour) + Str.GetStr(Str.HourAgo)
        elif minute > 0:
            return "{}".format(minute) + Str.GetStr(Str.MinuteAgo)
        else:
            return "{}".format(second) + Str.GetStr(Str.SecondAgo)

    @staticmethod
    def GetDownloadSize(downloadLen):
        kb = downloadLen / 1024.0
        if kb <= 0.1:
            size = str(downloadLen) + "bytes"
        else:
            mb = kb / 1024.0
            if mb <= 0.1:
                size = str(round(kb, 2)) + "kb"
            else:
                size = str(round(mb, 2)) + "mb"
        return size

    @staticmethod
    def GetLookScaleModel(category, w, h, mat="jpg", tags=None, manualOverride=None):
        if not config.CanWaifu2x:
            return {}
        if isinstance(manualOverride, dict) and manualOverride.get("model_name"):
            data = ToolUtil.GetModelByIndex(
                manualOverride.get("model_name", Setting.LookModelName.value),
                manualOverride.get("scale", Setting.LookScale.value),
                mat,
            )
            if not data:
                return {}
            if min(w, h) > 3000:
                data["scale"] = 1
            elif min(w, h) > 2000:
                data["scale"] = 1.5
            data["rule_name"] = "手动覆盖"
            data["rule_reason"] = "当前阅读临时手动覆盖"
            return data

        if Setting.LookUseSrRules.value:
            from tools.sr_rules import SrRuleEngine
            match = SrRuleEngine.Evaluate(
                w, h,
                categories=category,
                tags=tags,
                scene="look",
                check_availability=True,
                fallback_model=Setting.LookModelName.value,
            )
            if not match.should_sr:
                return {}
            data = ToolUtil.GetModelByIndex(match.model_name, match.scale, mat)
            if not data:
                return {}
            data["rule_name"] = match.rule_name
            data["rule_reason"] = match.reason
            data["is_rule"] = True
            return data

        data = ToolUtil.GetModelByIndex(Setting.LookModelName.value, Setting.LookScale.value, mat)
        if not data:
            return {}
        # 放大倍数不能过大，如果图片超过4k了，QImage无法显示出来，bug
        if min(w, h) > 3000:
            data["scale"] = 1
        elif min(w, h) > 2000:
            data["scale"] = 1.5
        return data

    @staticmethod
    def GetDownloadScaleModel(w, h, mat, categories=None, tags=None):
        if not config.CanWaifu2x:
            return {}
        if Setting.DownloadUseSrRules.value:
            from tools.sr_rules import SrRuleEngine
            match = SrRuleEngine.Evaluate(
                w, h,
                categories=categories,
                tags=tags,
                scene="download",
                check_availability=True,
                fallback_model=Setting.DownloadModelName.value,
            )
            if not match.should_sr:
                return {
                    "skip_sr": True,
                    "scale": 0,
                    "model": 0,
                    "model_name": "",
                    "format": mat,
                    "rule_name": match.rule_name,
                    "rule_reason": match.reason,
                }
            data = ToolUtil.GetModelByIndex(match.model_name, match.scale, mat)
            if not data:
                return {}
            data["rule_name"] = match.rule_name
            data["rule_reason"] = match.reason
            data["is_rule"] = True
            return data
        return ToolUtil.GetModelByIndex(Setting.DownloadModelName.value, Setting.DownloadScale.value, mat)

    @staticmethod
    def _ExtractJxlCodestream(data):
        if not data or len(data) < 2:
            return b""
        if data[:2] == b"\xff\x0a":
            return data[:256]
        if len(data) >= 12 and data[:12] == b"\x00\x00\x00\x0cJXL \x0d\x0a\x87\x0a":
            import struct
            out = bytearray()
            pos = 12
            n = len(data)
            while pos + 8 <= n and len(out) < 256:
                size, btype = struct.unpack(">I4s", data[pos:pos + 8])
                hdr = 8
                if size == 1:
                    if pos + 16 > n:
                        break
                    size = struct.unpack(">Q", data[pos + 8:pos + 16])[0]
                    hdr = 16
                elif size == 0:
                    size = n - pos
                if size < hdr or pos + size > n:
                    break
                payload = data[pos + hdr:pos + size]
                if btype == b"jxlc":
                    return payload[:256]
                elif btype == b"jxlp":
                    if len(payload) > 4:
                        out.extend(payload[4:4 + (256 - len(out))])
                        if payload[0] & 0x80:
                            break
                pos += size
            return bytes(out)
        return b""

    @staticmethod
    def ParseJxlHeader(data):
        """纯 Python 解析 JPEG XL codestream 头部，返回 (width, height, is_animated) 或 None。
        不调用 Qt 接口，可在后台线程安全使用（避免与主线程 QMovie 死锁）。"""
        cs = ToolUtil._ExtractJxlCodestream(data)
        if len(cs) < 3 or cs[:2] != b"\xff\x0a":
            return None
        try:
            bit_pos = 16
            total_bits = len(cs) * 8

            def read_bits(n):
                nonlocal bit_pos
                if bit_pos + n > total_bits:
                    raise ValueError("EOF")
                val = 0
                for i in range(n):
                    byte_idx = (bit_pos + i) >> 3
                    bit_idx = (bit_pos + i) & 7
                    val |= ((cs[byte_idx] >> bit_idx) & 1) << i
                bit_pos += n
                return val

            def read_u32(bit_counts):
                sel = read_bits(2)
                bits = bit_counts[sel]
                return read_bits(bits) if bits else 0

            def read_size_header():
                div8 = read_bits(1)
                if div8:
                    ysize = (1 + read_bits(5)) * 8
                else:
                    ysize = 1 + read_u32((9, 13, 18, 30))
                ratio = read_bits(3)
                if ratio == 0:
                    if div8:
                        xsize = (1 + read_bits(5)) * 8
                    else:
                        xsize = 1 + read_u32((9, 13, 18, 30))
                elif ratio == 1:
                    xsize = ysize
                elif ratio == 2:
                    xsize = (ysize * 12) // 10
                elif ratio == 3:
                    xsize = (ysize * 4) // 3
                elif ratio == 4:
                    xsize = (ysize * 3) // 2
                elif ratio == 5:
                    xsize = (ysize * 16) // 9
                elif ratio == 6:
                    xsize = (ysize * 5) // 4
                else:
                    xsize = ysize * 2
                return xsize, ysize

            def skip_preview_header():
                div8 = read_bits(1)
                if div8:
                    read_bits(5)
                else:
                    read_u32((6, 8, 10, 12))
                ratio = read_bits(3)
                if ratio == 0:
                    if div8:
                        read_bits(5)
                    else:
                        read_u32((6, 8, 10, 12))

            width, height = read_size_header()
            all_default = read_bits(1)
            if all_default:
                return width, height, False
            extra_fields = read_bits(1)
            if not extra_fields:
                return width, height, False
            orientation_minus_1 = read_bits(3)
            if orientation_minus_1 in (4, 5, 6, 7):
                width, height = height, width
            if read_bits(1):  # have_intrinsic_size
                read_size_header()
            if read_bits(1):  # have_preview
                skip_preview_header()
            have_animation = bool(read_bits(1))
            return width, height, have_animation
        except Exception:
            return None

    @staticmethod
    def IsJxlAnimated(data):
        info = ToolUtil.ParseJxlHeader(data)
        return bool(info and info[2])

    @staticmethod
    def GetAnimationFormat(data):
        if not data:
            return ""
        from tools.image_codec import ProbeImage
        info = ProbeImage(data)
        if info is not None:
            return info[2].upper() if info[3] else ""

        if ToolUtil.IsJxlAnimated(data):
            return "JXL"
        return ""

    @timed
    @staticmethod
    def GetPictureSize(data):
        if not data:
            return 0, 0, "jpg", False

        from tools.image_codec import ProbeImage
        info = ProbeImage(data)
        if info is not None:
            return info

        jxlInfo = ToolUtil.ParseJxlHeader(data)
        if jxlInfo:
            return jxlInfo[0], jxlInfo[1], "jxl", jxlInfo[2]
        return 0, 0, "jpg", False

    @staticmethod
    def GetCanUseData(data):
        if not data:
            return data
        from tools.image_codec import HasSrDecodeRaw, HasSrAnimDecoder, ProbeImage, ConvertBySr
        if HasSrDecodeRaw() and HasSrAnimDecoder():
            return data

        from qt_owner import QtOwner
        info = ProbeImage(data)
        if info is None:
            return data
        _, _, mat, isAni = info
        if mat in ToolUtil.QtNeedConvertFormat and mat not in QtOwner().allSupportFmt:
            target = "webp" if isAni else "png"
            isSuc, newData = ConvertBySr(data, target)
            if isSuc:
                return newData
            isSuc, newData = ToolUtil.ConvertPicture(data, target, isAni=isAni)
            if isSuc:
                return newData
        return data

    @staticmethod
    def GetCanConvertUseData(data):
        if not data:
            return data
        from tools.image_codec import ProbeImage, ConvertBySr
        info = ProbeImage(data)
        if info is None:
            return data
        _, _, mat, isAni = info
        if ToolUtil.IsSrNeedConvertFormat(mat):
            isSuc, newData = ConvertBySr(data, "png")
            if isSuc:
                return newData
            isSuc, newData = ToolUtil.ConvertPicture(data, "png", isAni=isAni)
            if isSuc:
                return newData
        return data

    # @staticmethod
    # def GetLookModel(category):
    #     if Setting.LookModel.value == 0:
    #         if "Cosplay" in category or "cosplay" in category or "CosPlay" in category or "COSPLAY" in category:
    #             return 2
    #         return 3
    #     else:
    #         return Setting.LookModel.value

    # @staticmethod
    # def GetModelAndScale(model):
    #     if not model:
    #         return "cunet", 1, 1
    #     index = model.get('index', 0)
    #     scale = model.get('scale', 0)
    #     noise = model.get('noise', 0)
    #     if index == 0:
    #         model = "anime_style_art_rgb"
    #     elif index == 1:
    #         model = "cunet"
    #     elif index == 2:
    #         model = "photo"
    #     else:
    #         model = "anime_style_art_rgb"
    #     return model, noise, scale

    @staticmethod
    def GetModelByIndex(modelName, scale, mat="jpg"):
        if not config.CanWaifu2x:
            return {}
        from tools.sr_models import SrModelManager
        data = {"scale": scale}
        data["model"] = SrModelManager.ResolveModelIndex(modelName)
        data["model_name"] = modelName
        return data

    @staticmethod
    def GetShowModelName(name):
        from tools.sr_models import SrModelManager
        return SrModelManager.GetDisplayName(name)

    _WIN_RESERVED_NAMES = frozenset({
        "CON", "PRN", "AUX", "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    })

    @staticmethod
    def GetCanSaveName(name):
        # 限制文件夹名称为255/3的长度，防止路径穿越与 Windows 保留设备名
        cleaned = re.sub(r'[\x00-\x1f\\/:*?"<>|]', '', str(name or ''))
        cleaned = cleaned[:254 // 3 - 1].strip(" .")
        if not cleaned or cleaned in (".", ".."):
            return "_"
        stem = cleaned.split(".", 1)[0].upper()
        if stem in ToolUtil._WIN_RESERVED_NAMES:
            cleaned = "_" + cleaned
        return cleaned

    @staticmethod
    def LoadCachePicture(filePath):
        try:
            c = CTime()
            path = ""
            if ToolUtil._HasKnownPictureExt(filePath):
                candidates = [filePath]
            else:
                candidates = [filePath + mat for mat in ToolUtil.AllUseFormat]
            for path in candidates:
                if not os.path.isfile(path):
                    continue
                data = None
                with open(path, "rb") as f:
                    data = f.read()
                    if len(data) < 20:
                        Log.Debug(f"load_fail_picture, {path}")
                        continue

                return data
            c.Refresh("LoadCache", path)
        except Exception as es:
            Log.Error(es)
        return None

    @staticmethod
    def _AtomicWriteBytes(path, data):
        parentDir = os.path.dirname(path)
        if parentDir:
            os.makedirs(parentDir, exist_ok=True)
        tmpPath = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
        try:
            with open(tmpPath, "wb") as f:
                f.write(data)
            os.replace(tmpPath, path)
        except Exception:
            try:
                if os.path.exists(tmpPath):
                    os.remove(tmpPath)
            except OSError:
                pass
            raise

    @staticmethod
    def SavePicture(data, path, format):
        if path and data:
            path = ToolUtil.GetPictureName(path, format)
            ToolUtil._AtomicWriteBytes(path, data)

    @staticmethod
    def SaveConvertPicture(data, path, format, isAni=False, rawFormat=""):
        from qt_owner import QtOwner
        from tools.image_codec import NormalizeFormat
        if path and data:
            normFormat = NormalizeFormat(format) or format
            normRaw = NormalizeFormat(rawFormat) if rawFormat else normFormat
            newFormat = QtOwner().GetConvertFmtRule(normRaw, isAni=isAni)
            if isAni and newFormat not in ToolUtil.GetConvertAnimaFormats():
                newFormat = normFormat

            if newFormat != normFormat and newFormat in ToolUtil.AllFormatStr:
                isSuc, newData = ToolUtil.ConvertPicture(data, newFormat, isAni)
                path = ToolUtil._StripKnownPictureExt(path)
                if isSuc:
                    path = ToolUtil.GetPictureName(path, newFormat)
                else:
                    path = ToolUtil.GetPictureName(path, normFormat)
            else:
                newData = data
                path = ToolUtil.GetPictureName(path, normFormat)
            ToolUtil._AtomicWriteBytes(path, newData)

    @staticmethod
    def SaveDownloadPicture(data, path, format, isAni=False):
        from qt_owner import QtOwner
        from tools.image_codec import NormalizeFormat
        if path and data:
            normFormat = NormalizeFormat(format) or format
            newFormat = QtOwner().GetDownFmtRule(normFormat, isAni=isAni)
            if isAni and newFormat not in ToolUtil.GetConvertAnimaFormats():
                newFormat = normFormat

            if newFormat != normFormat and newFormat in ToolUtil.AllFormatStr:
                isSuc, newData = ToolUtil.ConvertPicture(data, newFormat, isAni)
                path = ToolUtil._StripKnownPictureExt(path)
                if isSuc:
                    path = ToolUtil.GetPictureName(path, newFormat)
                else:
                    path = ToolUtil.GetPictureName(path, normFormat)
            else:
                newData = data
                path = ToolUtil.GetPictureName(path, normFormat)
            ToolUtil._AtomicWriteBytes(path, newData)

    @staticmethod
    def ConvertPicture(data, fmt, isAni=False):
        from tools.image_codec import ConvertImageBytes
        return ConvertImageBytes(data, fmt, isAni=isAni)

    @staticmethod
    def GetPictureName(path, format):
        if path and not ToolUtil._HasKnownPictureExt(path):
            path = path + "." + format
        return path

    @staticmethod
    def IsHaveFile(filePath):
        try:
            if os.path.isfile(filePath):
                return True
            return False
        except Exception as es:
            Log.Error(es)
        return False

    @staticmethod
    def IsHavePictureFile(filePath):
        try:
            if not filePath:
                return False
            if os.path.isfile(filePath) and os.path.getsize(filePath) > 0:
                return True
            lowerPath = filePath.lower()
            hasExt = any(lowerPath.endswith(ext) for ext in ToolUtil.AllUseFormat)
            if not hasExt:
                for ext in ToolUtil.AllUseFormat:
                    path = filePath + ext
                    if os.path.isfile(path) and os.path.getsize(path) > 0:
                        return True
            return False
        except Exception as es:
            Log.Error(es)
        return False

    @staticmethod
    def DiffDays(d1, d2):
        return (int(d1 - time.timezone) // 86400) - (int(d2 - time.timezone) // 86400)

    @staticmethod
    def GetCurZeroDatatime(tick):
        from datetime import timedelta
        from datetime import datetime
        now = datetime.fromtimestamp(tick)
        delta = timedelta(hours=now.hour, minutes=now.minute, seconds=now.second)
        zeroDatetime = now - delta
        return int(time.mktime(zeroDatetime.timetuple()))

    @staticmethod
    def GetTimeTickEx(strDatetime):
        if not strDatetime:
            return 0
        timeArray = time.strptime(strDatetime, "%Y-%m-%d %H:%M:%S")
        tick = int(time.mktime(timeArray))
        return tick

    @staticmethod
    def Escape(s):
        s = s.replace("&", "&amp;")
        s = s.replace("<", "&lt;")
        s = s.replace(">", "&gt;")
        s = s.replace('"', "&quot;")
        s = s.replace('\'', "&#x27;")
        s = s.replace('\n', '<br/>')
        s = s.replace('  ', '&nbsp;')
        s = s.replace(' ', '&emsp;')
        return s

    @staticmethod
    def GetPictureFormat(data):
        _, _, mat, _ = ToolUtil.GetPictureSize(data)
        return mat or "jpg"


    @staticmethod
    def ParseBookInfo(v):
        from tools.book import BookInfo
        b = BookInfo()
        b.baseInfo.id = v.get("id")
        b.baseInfo.author = v.get("author")
        b.baseInfo.title = v.get("name")
        b.baseInfo.coverUrl = "/media/albums/{}_3x4.jpg".format(b.baseInfo.id)
        if isinstance(v.get("update_at"), int):
            b.baseInfo.addTime = v.get("update_at")
        if isinstance(v.get('update_at'), str) and v.get('update_at').isdigit():
            b.baseInfo.addTime = int(v.get("update_at"))
        category = v.get("category", {}).get("title")
        if category:
            b.baseInfo.category.append(category)
        category = v.get("category_sub", {}).get("title")
        if category:
            b.baseInfo.category.append(category)
        return b

    @staticmethod
    def ParseBookList(rawList):
        data = []
        for v in rawList:
            data.append(ToolUtil.ParseBookInfo(v))
        return data

    # 解析首页结果
    @staticmethod
    def ParseIndex2(result):
        parseData = []
        raw = json.loads(result)
        for v in raw:
            from tools.book import IndexInfo
            info = IndexInfo()
            bookList = ToolUtil.ParseBookList(v.get("content", []))
            info.title = v.get("title", "")
            info.id = v.get("id", "")
            info.slug = v.get("slug", "")
            info.type = v.get("type", "")
            info.bookList = bookList
            info.filter_val = v.get("filter_val", "")
            parseData.append(info)
        return parseData

    # 解析最近更新
    @staticmethod
    def ParseLatest2(result):
        raw = json.loads(result)
        bookList = ToolUtil.ParseBookList(raw)
        return bookList

    @staticmethod
    def ParseFavoritesReq2(result):
        bookList = []
        from tools.book import FavoriteInfo
        f = FavoriteInfo()
        raw = json.loads(result)
        f.total = int(raw.get("total"))
        f.count = int(raw.get("count"))
        f.bookList = ToolUtil.ParseBookList(raw.get("list", []))
        folderDict = {}
        f.fold = folderDict
        for v in raw.get("folder_list", []):
            folderDict[v.get("name")] = v.get("FID")
        return f

    @staticmethod
    def ParseMsgReq2(result):
        raw = json.loads(result)
        status = raw.get("status")
        msg = raw.get("msg")
        if status == "ok":
            return Status.Ok, msg
        return Status.Error, msg

    @staticmethod
    def ParseLogin2(result):
        raw = json.loads(result)
        from tools.user import User
        u = User()
        u.uid = raw.get("uid")
        u.userName = raw.get("username")
        u.title = raw.get("level_name")
        u.level = raw.get("level")
        u.coin = raw.get("coin")
        u.gender = raw.get("gender")
        u.favorites = raw.get('album_favorites')
        u.canFavorites = raw.get('album_favorites_max')
        u.exp = raw.get('exp', 0)
        u.nex_exp = raw.get('nextLevelExp', 0)
        u.jwttoken = raw.get('jwttoken')
        return u

    # 解析搜索结果
    @staticmethod
    def ParseSearch2(result):
        raw = json.loads(result)
        total = int(raw.get("total"))
        bookList = ToolUtil.ParseBookList(raw.get("content", []))
        return total, bookList

    # 解析搜索结果
    @staticmethod
    def ParseRecommend2(result):
        raw = json.loads(result)
        # total = int(raw.get("total"))
        bookList = ToolUtil.ParseBookList(raw.get("content", []))
        return len(bookList), bookList

    # 解析搜索结果
    @staticmethod
    def ParseCategory2(result):
        raw = json.loads(result)
        categoryList = []
        for v in raw.get("categories", []):
            from tools.book import Category
            b = Category()
            categoryId = v.get("id")
            b.id = categoryId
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

    # 解析搜索结果
    @staticmethod
    def ParseSearchCategory2(result):
        raw = json.loads(result)
        total = int(raw.get("total"))
        bookList = ToolUtil.ParseBookList(raw.get("content", []))
        return total, bookList

    @staticmethod
    def ParseBookInfo2(result):
        raw = json.loads(result)
        from tools.book import BookInfo, RelatedInfo
        b = BookInfo()
        bookId = raw["id"]
        b.baseInfo.coverUrl = "/media/albums/{}_3x4.jpg".format(bookId)
        b.baseInfo.bookId = bookId
        if raw.get('series_id') and raw.get('series_id') != "0":
            b.baseInfo.series_id = raw.get('series_id')
        b.baseInfo.title = raw.get('name')
        b.baseInfo.likes = raw.get('likes')
        b.baseInfo.views = raw.get('total_views')
        addTime = raw.get("addtime", "")
        if isinstance(addTime, str) and addTime.isdigit():
            b.baseInfo.addTime = int(addTime)

        if raw.get('price'):
            b.baseInfo.price = raw.get('price', 0)
        if raw.get('purchased'):
            b.baseInfo.purchased = raw.get('purchased', True)
        b.baseInfo.authorList = raw.get("author")
        b.baseInfo.tagList = raw.get("tags", [])
        b.baseInfo.workList = raw.get("works", [])
        b.baseInfo.actorList = raw.get("actors", [])
        b.pageInfo.des = raw.get("description")
        b.pageInfo.commentNum = int(raw.get("comment_total"))
        isFavorite = raw.get("is_favorite")
        for relatedDict in  raw.get("related_list", []):
            related = BookInfo()
            related.baseInfo.id = relatedDict.get("id", "")
            related.baseInfo.coverUrl = "/media/albums/{}_3x4.jpg".format(related.id)
            related.baseInfo.title = relatedDict.get("name", "")
            related.baseInfo.author = [relatedDict.get("author", "")]
            b.related_list.append(related)

        from tools.book import BookEps
        ## 264793不按sort顺序
        series = raw.get("series", [])
        if series:
            for index, v in enumerate(series):
                epsInfo = BookEps()
                epsInfo.index = index
                epsInfo.sort = int(v.get("sort"))
                from tools.str import Str
                if v.get("name"):
                    epsInfo.title = Str.GetStr(Str.EpisodeTitleWithName).format(epsInfo.index+1, v.get("name"))
                else:
                    epsInfo.title = Str.GetStr(Str.EpisodeTitle).format(epsInfo.index+1)
                epsInfo.epsId = v.get('id')
                epsInfo.epsName = v.get("name")
                b.pageInfo.epsInfo[epsInfo.index] = epsInfo
        else:
            from tools.str import Str
            epsInfo = BookEps()
            epsInfo.title = Str.GetStr(Str.EpisodeTitle).format(1)
            epsInfo.epsUrl = "/photo/{}".format(bookId)
            epsInfo.epsId = bookId
            b.pageInfo.epsInfo[0] = epsInfo
            # 单章本子：详情里直接带了图片列表，图片数就是总页数
            images = raw.get("images")
            if isinstance(images, list) and images:
                b.pageInfo.pages = len(images)
        return b, isFavorite

    @staticmethod
    def ParseBookEpsScramble(data):
        try:
            mo = re.search(r"(?<=var scramble_id = )\w+", data.decode("utf-8"))
            return int(mo.group())
        except Exception as es:
            Log.Error(es)
            return 220980

    @staticmethod
    def ParseBookEpsInfo2(result):
        raw = json.loads(result)
        from tools.book import BookEps
        epsInfo = BookEps()
        epsInfo.epsId = raw.get("id")
        epsInfo.aid = raw.get("series_id")
        epsInfo.epsName = raw.get("name")
        for info in raw.get("series", []):
            if str(info.get("id")) == str(epsInfo.epsId):
                epsInfo.sort = int(info.get("sort"))
        allIds = []
        idMap = {}
        for name in raw.get("images", []):
            mo = re.search(r"\d+", name)
            if not mo:
                continue
            picId = mo.group()
            allIds.append(int(picId) -1)
        for index, picId in enumerate(sorted(allIds)):
                idMap[picId] = index
        for name in raw.get("images", []):
            mo = re.search(r"\d+", name)
            if not mo:
                continue
            picId = mo.group()
            index = idMap.get(int(picId)-1)
            epsInfo.pictureName[index] = name.split(".")[0]
            epsInfo.pictureUrl[index] = "/media/photos/{}/{}".format(epsInfo.epsId, name)
        epsInfo.allIndex = sorted(epsInfo.pictureUrl.keys())
        return epsInfo

    # 解析搜索结果
    @staticmethod
    def ParseReadBook2(result):
        raw = json.loads(result)
        from tools.book import BookEps
        epsInfo = BookEps()
        epsInfo.epsId = raw.get("id")
        epsInfo.series_id = raw.get("series_id")
        epsInfo.epsName = raw.get("name")
        # for info in raw.get("series", []):
        #     if str(info.get("id")) == str(epsInfo.epsId):
        #         epsInfo.sort = int(info.get("sort"))
        allIds = []
        idMap = {}
        for v in raw.get("images", []):
            page = v.get("page")
            image = v.get("image")
            allIds.append((page, image))

        # for index, picId in enumerate(sorted(allIds)):
        #     idMap[picId] = index
        for index, v in enumerate(sorted(allIds, key=lambda a:a[0])):
            _, image = v
            mo = re.search(r"(?<=media/photos/{}/).*\?".format(epsInfo.epsId), image)
            name = mo.group().strip("?")
            epsInfo.pictureName[index] = name.split(".")[0]
            epsInfo.pictureUrl[index] = "/media/photos/{}/{}".format(epsInfo.epsId, name)
        epsInfo.allIndex = sorted(epsInfo.pictureUrl.keys())
        epsInfo.scrambleId = raw.get("scramble_id", "")
        return epsInfo

    @staticmethod
    def ParseBookComment(result):
        raw = json.loads(result)
        from tools.book import CommentInfo
        commentList = []
        total = int(raw.get("total", 0))
        for v in raw.get("list", []):
            b = CommentInfo()
            b.id = v.get("CID")
            b.uid = v.get("UID")
            b.title = v.get("expinfo", {}).get("level_name")
            b.level = v.get("expinfo", {}).get("level")
            b.name = v.get("username")
            photo = v.get("photo")
            if photo != "nopic-Male.gif" and photo != "nopic-Female.gif":
                b.headUrl = "/media/users/" + photo
            b.content = v.get("content")
            b.like = v.get("likes")
            b.date = v.get("addtime")
            b.linkBookName = v.get("name")
            b.linkBookId = v.get("AID")
            for v2 in v.get("replys", []):
                b2 = CommentInfo()
                b2.id = v2.get("CID")
                b2.uid = v2.get("UID")
                b2.title = v2.get("expinfo", {}).get("level_name")
                b2.level = v2.get("expinfo", {}).get("level")
                b2.name = v2.get("username")
                photo = v2.get("photo")
                if photo != "nopic-Male.gif" and photo != "nopic-Female.gif":
                    b2.headUrl = "/media/users/" + photo
                b2.content = v2.get("content")
                b2.like = v2.get("likes")
                b2.date = v2.get("addtime")
                b2.linkBookName = v2.get("name")
                b2.linkBookId = v2.get("AID")
                b.subComments.append(b2)
            commentList.append(b)
        return commentList, total

    @staticmethod
    def ParseSendBookComment(result):
        raw = json.loads(result)
        return raw.get("msg", "")

    @staticmethod
    def MergeUrlParams(url, data: dict):
        if not data:
            return url
        if url[-1] != "/":
            url += "/?"
        for key, value in data.items():
            url += "{}={}".format(key, value)
            url += "&"
        return url.strip("&")

    # 解析登录结果
    @staticmethod
    def ParseMsg(data):
        if isinstance(data, bytes):
            data = data.decode("utf-8")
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
    def ParseHistoryReq2(result):
        raw = json.loads(result)
        bookList = ToolUtil.ParseBookList(raw.get("list", []))
        total = int(raw.get("total", 0))
        return bookList, total

    @staticmethod
    def ParseSerializationReq2(result):
        raw = json.loads(result)
        bookList = ToolUtil.ParseBookList(raw.get("list", []))
        total = int(raw.get("total", 0))
        return bookList, total

    @staticmethod
    def ParseRandomRecommendReq2(result):
        raw = json.loads(result)
        bookList = ToolUtil.ParseBookList(raw)
        return bookList, len(bookList)

    @staticmethod
    def ParseHotTagsReq2(result):
        raw = json.loads(result)
        if isinstance(raw, list):
            return raw
        return []

    # 解析用户信息
    # @staticmethod
    # def ParseUserInfo(data):
    #     from tools.user import User
    #     user = User()
    #     user.isLogin = True
    #     soup = BeautifulSoup(data, features="lxml")
    #     tag = soup.find("img", class_="header-personal-avatar")
    #     user.imgUrl = tag.attrs.get("src", "")
    #     tag = soup.find("div", class_="header-right-username")
    #     user.userName = tag.text
    #
    #     infos = soup.find_all("div", class_="header-profile-row")
    #     userAttr = {}
    #     for tag in infos:
    #         pass
    #         nameTag = tag.find("div", class_="header-profile-row-name")
    #         nameValue = tag.find("div", class_="header-profile-row-value")
    #         if nameTag and nameValue:
    #             name = nameTag.text.replace(" ", "").replace("\n", "")
    #             value = nameValue.text.replace(" ", "").replace(
    #                 "\n", "")
    #             userAttr[name] = value
    #     user.userAttr = userAttr
    #     return user

    # 解析收藏
    # @staticmethod
    # def ParseFavorite(data):
    #     soup = BeautifulSoup(data, features="lxml")
    #     tag = soup.find("div", class_="pull-left m-l-20")
    #     text = tag.text.replace("\n", "").replace(" ", "")
    #     data = re.findall(r"\d+", text)
    #     curNum = int(data[0])
    #     maxNum = int(data[1])
    #     tags = soup.find_all("div", class_="thumb-overlay")
    #     books = []
    #     for tag in tags:
    #         from tools.book import BookInfo
    #         info = BookInfo()
    #         info.baseInfo.bookUrl = tag.parent.attrs.get("href")
    #         if not info.baseInfo.bookUrl:
    #             continue
    #         info.baseInfo.bookId = re.search(r"(?<=/album/)\w*", info.baseInfo.bookUrl).group()
    #         info.baseInfo.coverUrl = tag.img.attrs.get("src", "")
    #         if info.baseInfo.coverUrl and "http" not in info.baseInfo.coverUrl:
    #             info.baseInfo.coverUrl = GlobalConfig.Url.value + info.baseInfo.coverUrl
    #         info.baseInfo.title = tag.img.attrs.get("title")
    #         for tag2 in tag.find_next_siblings():
    #             className = " ".join(tag2.attrs.get('class', []))
    #             if className == "video-title title-truncate":
    #                 info.baseInfo.title = tag2.text.replace("\n", "").strip()
    #                 pass
    #         books.append(info)
    #     return curNum, maxNum, books

    # 解析首页结果
    # @staticmethod
    # def ParseIndex(data):
    #     soup = BeautifulSoup(data, features="lxml")
    #     tags = soup.find_all("div", class_="thumb-overlay-albums")
    #     from tools.book import BookInfo
    #     books = []
    #     for tag in tags:
    #         info = BookInfo()
    #         info.baseInfo.bookUrl = tag.parent.attrs.get("href")
    #         info.baseInfo.bookId = re.search("(?<=/album/)\w*", info.baseInfo.bookUrl).group()
    #         info.baseInfo.coverUrl = tag.img.attrs.get("data-src")
    #         info.baseInfo.title = tag.img.attrs.get("title")
    #         for tag2 in tag.parent.find_next_siblings():
    #             className = " ".join(tag2.attrs.get('class', []))
    #             if className == "title-truncate hidden-xs":
    #                 info.baseInfo.author = tag2.a.text.replace("\n", "").strip()
    #             elif className == "title-truncate tags":
    #                 info.baseInfo.tagStr = tag2.text.replace("標籤: ", "").replace("\n", "").strip()
    #             elif className == "video-views pull-left hidden-xs":
    #                 info.baseInfo.date = tag2.text.replace("\n", "").strip()
    #         books.append(info)
    #     return books

    # 解析评论
    # @staticmethod
    # def ParseComment(data):
    #     soup = BeautifulSoup(data, features="lxml")
    #
    #     allComment = []
    #     ToolUtil.ParseCommentData(soup, allComment)
    #     return allComment

    # @staticmethod
    # def ParseCommentData(tag, allComment, isSubComment=False):
    #     from tools.book import CommentInfo
    #     tags = tag.find_all("div", class_="timeline")
    #     for tag in tags:
    #         info = CommentInfo()
    #         index = tag.attrs.get("data-cid")
    #         if not index:
    #             continue
    #         if not isSubComment and "{" in index:
    #             continue
    #         info.id = index
    #         userTag = tag.find("div", class_="timeline-left")
    #         info.headUrl = userTag.a.img.attrs.get("src", "")
    #         info.level = userTag.div.text.strip("\n ")
    #
    #         rightTag = tag.find("div", class_="timeline-right")
    #         nameTag = rightTag.find("span", class_="timeline-username")
    #         info.name = nameTag.text.strip("\n ")
    #
    #         titleTag = rightTag.find("div", class_="timeline-user-title")
    #         info.title = titleTag.text.strip("\n ")
    #
    #         commentTag = rightTag.find("div", class_="timeline-content")
    #         info.content = commentTag.text.strip("\n ")
    #
    #         timeTag = rightTag.find("div", class_="timeline-date")
    #         info.date = timeTag.text.strip("\n ")
    #
    #         commentLinkTag = rightTag.find("div", class_="timeline-ft")
    #         if commentLinkTag:
    #             linkBookUrl = commentLinkTag.a.attrs.get("href").replace("\\/", "/")
    #             info.linkBookId = re.search(r"(?<=/album/)\w*", linkBookUrl).group()
    #             info.linkBookName = linkBookUrl.replace("/album/{}/".format(info.linkBookId), "").strip("\n ")
    #         allComment.append(info)
    #         otherTag = tag.find("div", class_="other-timelines")
    #         if otherTag:
    #             ToolUtil.ParseCommentData(otherTag, info.subComments, True)

    # 解析搜索结果
    # @staticmethod
    # def ParseSearch(data):
    #     soup = BeautifulSoup(data, features="lxml")
    #     tags = soup.find_all("div", class_="thumb-overlay")
    #     from tools.book import BookInfo
    #     books = []
    #     for tag in tags:
    #         info = BookInfo()
    #         info.baseInfo.bookUrl = tag.parent.attrs.get("href")
    #         info.baseInfo.bookId = re.search(r"(?<=/album/)\w*", info.baseInfo.bookUrl).group()
    #         info.baseInfo.coverUrl = tag.img.attrs.get("data-original")
    #         info.baseInfo.title = tag.img.attrs.get("title")
    #         for tag2 in tag.parent.find_next_siblings():
    #             className = " ".join(tag2.attrs.get('class', []))
    #             if className == "title-truncate hidden-xs":
    #                 info.baseInfo.author = tag2.a.text.replace("\n", "").strip()
    #             elif className == "title-truncate tags":
    #                 info.baseInfo.tagStr = tag2.text.replace("標籤: ", "").replace("\n", "").strip()
    #             elif className == "video-views pull-left hidden-xs":
    #                 info.baseInfo.date = tag2.text.replace("\n", "").strip()
    #         books.append(info)
    #     maxPage = 1
    #
    #     pageTag = soup.find("ul", class_="pagination pagination-lg")
    #     if pageTag:
    #         allPage = pageTag.find_all("option")
    #         for v in allPage:
    #             maxPage = max(maxPage, int(v.text))
    #     return maxPage, books

    # 解析图片Url地址
    # @staticmethod
    # def ParsePictureUrl(data):
    #     soup = BeautifulSoup(data, features="lxml")
    #     infos = soup.find_all("div", id=re.compile(r"page_\d+"))
    #     # infos = soup.find_all("div")
    #     mo = re.search(r"(?<=var scramble_id = )\w+", data)
    #     minAid = int(mo.group())
    #     mo = re.search(r"(?<=var aid = )\w+", data)
    #     aid = int(mo.group())
    #     pictureUrl = {}
    #     pictureName = {}
    #     for tag in infos:
    #         tag2 = tag.find_next_sibling()
    #         url = tag2.get("data-original")
    #         id = re.search(r"\d+", tag2.get("id")).group()
    #         pictureName[int(id)-1] = id
    #         pictureUrl[int(id)-1] = url
    #     return aid, minAid, pictureUrl, pictureName

    # 获得图片分割数
    @staticmethod
    def GetSegmentationNum(epsId, scramble_id, pictureName):
        scramble_id = int(scramble_id)
        epsId = int(epsId)
        if epsId < scramble_id:
            num = 0
        elif epsId < 268850:
            num = 10
        elif epsId > 421926:
            string = str(epsId) + pictureName
            string = string.encode()
            string = hashlib.md5(string).hexdigest()
            num = ord(string[-1])
            num %= 8
            num = num * 2 + 2
        else:
            string = str(epsId) + pictureName
            string = string.encode()
            string = hashlib.md5(string).hexdigest()
            num = ord(string[-1])
            num %= 10
            num = num * 2 + 2
        return num


    @staticmethod
    def _SegmentWithQt(imgData, num, toFormat=""):
        from PySide6.QtCore import QBuffer, QIODevice
        from PySide6.QtGui import QImage, QPainter
        srcImg = QImage()
        if not srcImg.loadFromData(imgData):
            return imgData
        w, h = srcImg.width(), srcImg.height()
        if w <= 0 or h <= 0:
            return imgData
        desImg = QImage(w, h, srcImg.format())
        painter = QPainter(desImg)
        try:
            rem = h % num
            copyHeight = h // num
            blocks = []
            totalH = 0
            for i in range(num):
                endH = copyHeight * (i + 1) + (rem if i == num - 1 else 0)
                blocks.append((totalH, endH))
                totalH = endH
            dstY = 0
            for start, end in reversed(blocks):
                coH = end - start
                painter.drawImage(0, dstY, srcImg, 0, start, w, coH)
                dstY += coH
        finally:
            painter.end()
        fmt = (toFormat or ToolUtil.GetPictureFormat(imgData) or "jpg").upper()
        if fmt == "JPG":
            fmt = "JPEG"
        buf = QBuffer()
        buf.open(QIODevice.WriteOnly)
        if desImg.save(buf, fmt):
            return bytes(buf.data())
        return imgData

    # 图片分割合成（使用 sr_vulkan.convertSlices 原生释放 GIL 处理）
    @staticmethod
    def SegmentationPicture(imgData, epsId, scramble_id, bookId):
        num = ToolUtil.GetSegmentationNum(epsId, scramble_id, bookId)
        if num <= 1 or not imgData:
            return imgData
        try:
            from tools.image_codec import GetSrModule
            sr = GetSrModule()
            if sr is not None and hasattr(sr, "convertSlices"):
                res = sr.convertSlices(imgData, num)
                if isinstance(res, dict) and res.get("data"):
                    return res["data"]
                err = res.get("error") if isinstance(res, dict) else res
                Log.Warn(f"sr_vulkan.convertSlices failed, fallback to Qt: {err}")
        except Exception as es:
            Log.Warn(f"sr_vulkan.convertSlices exception, fallback to Qt: {es}")
        return ToolUtil._SegmentWithQt(imgData, num)

    # 图片分割合成并写入磁盘
    @staticmethod
    def SegmentationPictureToDisk(imgData, epsId, scramble_id, bookId, path, toFormat):
        num = ToolUtil.GetSegmentationNum(epsId, scramble_id, bookId)
        fmt = (toFormat or "").lower()
        if fmt == "jpeg":
            fmt = "jpg"
        data = imgData
        if num > 1 and imgData:
            try:
                from tools.image_codec import GetSrModule
                sr = GetSrModule()
                if sr is not None and hasattr(sr, "convertSlices"):
                    res = sr.convertSlices(imgData, num, format=fmt)
                    if isinstance(res, dict) and res.get("data"):
                        ToolUtil._AtomicWriteBytes(path, res["data"])
                        return True
            except Exception as es:
                Log.Warn(f"sr_vulkan.convertSlices to disk exception: {es}")
            data = ToolUtil._SegmentWithQt(imgData, num, toFormat=fmt)
        elif fmt:
            converted = ToolUtil.ConvertPicture(imgData, fmt)
            if converted:
                data = converted
        if not data:
            return False
        ToolUtil._AtomicWriteBytes(path, data)
        return True

    @staticmethod
    def IsSameName(name1, name2):
        return Converter('zh-hans').convert(name1) == Converter('zh-hans').convert(name2)


    # @staticmethod
    # def GetPictureFormat(data):
    #     import imghdr
    #     mat = imghdr.what(None, data)
    #     if mat:
    #         return mat
    #     return "jpg"

    @staticmethod
    def GetStrMaxLen(str, maxLen=6):
        if len(str) > maxLen:
            return str[:maxLen] + "..."
        else:
            return str

    @staticmethod
    def GetRealUrl(url, path):
        if path:
            return url + "/static/" + path
        else:
            return url

    @staticmethod
    def GetRealPath(path, direction):
        if path:
            data = "{}/{}".format(direction, path)
            return data
        else:
            return path

    @staticmethod
    def GetMd5RealPath(path, direction):
        if path:
            a = hashlib.md5(path.encode("utf-8")).hexdigest()
            return "{}/{}.jpg".format(direction, a)
        else:
            return path

    @staticmethod
    def SaveFile(data, filePath):
        if not data:
            return
        if not filePath:
            return

        try:
            fileDir = os.path.dirname(filePath)

            if not os.path.isdir(fileDir):
                os.makedirs(fileDir, exist_ok=True)

            with open(filePath, "wb+") as f:
                f.write(data)

            Log.Debug("add chat cache, cachePath:{}".format(filePath))

        except Exception as es:
            Log.Error(es)

    @staticmethod
    def GetComicInfoXml(epsId, picNum, bookInfo):
        from lxml import etree
        from tools.book import BookInfo
        assert isinstance(bookInfo, BookInfo)
        root = etree.Element("ComicInfo")

        title = etree.SubElement(root, "Title")  # 标题
        title.text = bookInfo.baseInfo.title

        publish = etree.SubElement(root, "Publisher")  # 标题
        publish.text = config.ProjectName

        writer = etree.SubElement(root, "Writer")  # 作者
        writer.text = bookInfo.baseInfo.author
        if bookInfo.baseInfo.authorList:
            writer.text = bookInfo.baseInfo.authorList[0]

        desc = etree.SubElement(root, "Summary")  # 摘要
        desc.text = bookInfo.pageInfo.des

        bookId = etree.SubElement(root, "BookId")  # 当前章节
        bookId.text = str(bookInfo.baseInfo.id)

        series = etree.SubElement(root, "Series")  # 当前章节
        series.text = str(bookInfo.baseInfo.title)

        number = etree.SubElement(root, "Number")  # 当前章节
        number.text = str(epsId+1)

        count = etree.SubElement(root, "Count")  # 总章节
        count.text = str(bookInfo.pageInfo.maxEps() + 1)

        genre = etree.SubElement(root, "Genre")  # 分类
        genre.text = ",".join(bookInfo.baseInfo.category)

        tags = etree.SubElement(root, "Tags")
        tags.text = ",".join(bookInfo.baseInfo.tagList)

        everyoneTags = ["无h", "無h"]
        isNotH = ToolUtil.IsHaveAssignTag(bookInfo.baseInfo.tagList, everyoneTags)
        ageRating = etree.SubElement(root, "AgeRating")  # R18+  Everyone
        if isNotH:
            ageRating.text = "Everyone"
        else:
            ageRating.text = "R18+"

        pageCount = etree.SubElement(root, "PageCount")  # ue
        pageCount.text = str(picNum)

        blackAndWhite = etree.SubElement(root, "BlackAndWhite")  # Yes No
        everyoneTags = ["全彩", "cosplay"]
        isColor = ToolUtil.IsHaveAssignTag(bookInfo.baseInfo.tagList, everyoneTags)
        if isColor:
            blackAndWhite.text = "No"
        else:
            blackAndWhite.text = "Yes"

        manga = etree.SubElement(root, "Manga")  # Yes No
        everyoneTags = ["cosplay"]
        isCos = ToolUtil.IsHaveAssignTag(bookInfo.baseInfo.tagList, everyoneTags)
        if isCos:
            manga.text = "No"
        else:
            manga.text = "Yes"

        tree = etree.ElementTree(root)
        buffer = io.BytesIO()
        tree.write(buffer, pretty_print=True, xml_declaration=True, encoding='UTF-8')
        data = buffer.getvalue()
        buffer.close()
        return data

    @staticmethod
    def IsHaveAssignTag(tagList, assignList):
        isHave = False
        for tag in tagList:
            for noHtag in assignList:
                if noHtag.lower() in tag.lower():
                    isHave = True
                    break
        return  isHave

    @staticmethod
    def IsipAddress(hostname) -> bool:
        if isinstance(hostname, bytes):
            try:
                hostname = hostname.decode("ascii")
            except UnicodeDecodeError:
                return False
        if not isinstance(hostname, str) or not hostname:
            return False
        candidate = hostname.strip()
        if candidate.startswith("[") and candidate.endswith("]"):
            candidate = candidate[1:-1]
        # 兼容 IPv6 zone id（如 fe80::1%eth0 或 fe80::1%25eth0）
        if "%" in candidate:
            candidate = candidate.split("%", 1)[0]
        try:
            ipaddress.ip_address(candidate)
            return True
        except ValueError:
            return False

    @staticmethod
    def HasIpv6() -> bool:
        """Returns True if the system can bind an IPv6 address."""
        host = "::1"
        sock = None
        has_ipv6 = False
        import socket
        if socket.has_ipv6:
            # has_ipv6 returns true if cPython was compiled with IPv6 support.
            # It does not tell us if the system has IPv6 support enabled. To
            # determine that we must bind to an IPv6 address.
            # https://github.com/urllib3/urllib3/pull/611
            # https://bugs.python.org/issue658327
            try:
                sock = socket.socket(socket.AF_INET6)
                sock.bind((host, 0))
                has_ipv6 = True
            except Exception:
                pass

        if sock:
            sock.close()
        return has_ipv6

    @staticmethod
    def ExportIpsByStr(text):
        _IPV4 = re.compile(
            r'(?<![\w.])' r'(?:25[0-5]|2[0-4]\d|1?\d?\d)' r'(?:\.(?:25[0-5]|2[0-4]\d|1?\d?\d)){3}' r'(?![\w.])')
        _IPV6 = re.compile(r'(?<![0-9A-Fa-f:])([0-9A-Fa-f:]{2,39})(?![0-9A-Fa-f:])')
        found, seen = [], set()
        for raw in _IPV4.findall(text) + _IPV6.findall(text):
            if not raw or raw in seen:
                continue
            try:
                ip = ipaddress.ip_address(raw)
            except ValueError:
                continue
            if (ip.is_loopback or ip.is_link_local or ip.is_unspecified
                    or ip.is_multicast or ip.is_reserved):
                continue
            seen.add(raw)
            found.append(raw)
        return found
