import base64
import hashlib
import ipaddress
import json
import re
import struct
import sys
import time

from config import config
from config.global_config import GlobalConfig
from config.setting import Setting
from qt_owner import QtOwner
from tools.jm_crypto import JmCryptoTool
from tools.log import Log
from tools.str import Str
from tools.tool import ToolUtil
import platform
import urllib.parse
import urllib.request
from curl_cffi import CurlOpt, CurlHttpVersion


class ServerReq(object):
    SPACE_PIC = set()

    def __init__(self, url, params=None, method="POST") -> None:
        self.url = url
        self.json = ""
        self.resetCnt = 0
        self.resetUrl = []
        self.resetIndex = 0
        self.params = params
        self.method = method
        self.isParseRes = False

        host = ToolUtil.GetUrlHost(url)
        self.timeout = 5
        self.isOtherCloudFlare = host in GlobalConfig.OtherCloudflareDomain.value
        self.isUseHttps = True
        self.proxyUrl = ""
        self.proxy = {"http": None, "https": None}
        self.extend = {}
        self.cookies = {}
        self.curl_opt = {}
        self.isApi = False
        self.isImg = False
        self.isH3 = False
        self.isCdnIp = False
        self.isDohIp = False
        self.isReset = False
        host = ToolUtil.GetUrlHost(self.url)
        if (
            "https://" + host in GlobalConfig.Url2List.value
            or "https://" + host in (GlobalConfig.CdnApiUrl.value, GlobalConfig.ProxyApiUrl.value)
        ):
            self.isApi = True
            self.timeout = Setting.ApiTimeOut.GetIndexV()
            if self.method.upper() == "GET":
                self.url = self._EnsureLangParam(self.url, self.GetLang())

        if "https://" + host in GlobalConfig.PicUrlList.value or host in GlobalConfig.ImgAutoUrl.value:
            self.isImg = True
            self.timeout = Setting.ImgTimeOut.GetIndexV()

        self.SetIndex(Setting.ProxySelectIndex.value, Setting.ProxyImgSelectIndex.value)
        self.SetProxy(Setting.IsHttpProxy.value, Setting.HttpProxy.value, Setting.Sock5Proxy.value)

        self.now = int(time.time())
        self.headers = self.GetHeader(url, method)
        from qt_owner import QtOwner
        self.userName = QtOwner().user.userName
        if self.isApi and QtOwner().user.token :
            self.headers["authorization"] = "Bearer " + QtOwner().user.token
        if self.isApi:
            avs = ""
            if isinstance(QtOwner().user.cookie, dict):
                avs = QtOwner().user.cookie.get("AVS", "")
            if not avs and getattr(QtOwner().user, "sessionId", ""):
                avs = QtOwner().user.sessionId
            if avs:
                self.cookies["AVS"] = avs

        isDohIp = False
        if self.isCdnIp:
            self.ipList = self.GetProxyIpList()
        else:
            self.ipList = self.GetDohIpList()
            isDohIp = bool(self.ipList)
        self.SetCurlOpt(Setting.IsOpenHTTP3.value, Setting.EnableEch.value, QtOwner().echConfig, self.ipList, isDohIp=isDohIp)

    def GetLang(self):
        if QtOwner().language == 2:
            lang = "TW"
        else:
            lang = "CN"
        return lang

    @staticmethod
    def _EnsureLangParam(url: str, lang: str) -> str:
        if not url or not lang:
            return url
        parsed = urllib.parse.urlsplit(url)
        query_pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
        if any(k.lower() == "lang" and v != "" for k, v in query_pairs):
            return url
        if any(k.lower() == "lang" for k, _ in query_pairs):
            new_pairs = [
                (k, lang if k.lower() == "lang" and v == "" else v)
                for k, v in query_pairs
            ]
            new_query = urllib.parse.urlencode(new_pairs)
            return urllib.parse.urlunsplit(
                (parsed.scheme, parsed.netloc, parsed.path, new_query, parsed.fragment)
            )
        encoded_lang = "lang=" + urllib.parse.quote(str(lang), safe="")
        base, frag_sep, frag = url.partition("#")
        if "?" in base:
            sep = "" if base.endswith(("?", "&")) else "&"
            return f"{base}{sep}{encoded_lang}{frag_sep}{frag}"
        return f"{base}?{encoded_lang}{frag_sep}{frag}"

    def SetIndex(self, apiIndex, imgIndex, apiHost=None, imgHost=None):
        host = ToolUtil.GetUrlHost(self.url)
        self.proxyUrl = ""

        if self.isApi:
            if GlobalConfig.IsProxyUrlIndex(apiIndex):
                self.proxyUrl = GlobalConfig.ProxyApiDomain2.value
            if apiHost:
                self.url = self.url.replace(host, ToolUtil.GetUrlHost(apiHost))

        if self.isImg:
            if GlobalConfig.IsProxyUrlIndex(imgIndex):
                self.proxyUrl = GlobalConfig.ProxyImgDomain2.value
            if imgHost:
                self.url = self.url.replace(host, ToolUtil.GetUrlHost(imgHost))
        if self.isApi and self.proxyUrl and "?" not in self.url and not self.url.endswith("/"):
            self.url += "/"

        self.isCdnIp = False
        if self.isApi and not self.proxyUrl and GlobalConfig.IsCdnIndex(apiIndex):
            self.isCdnIp = True
        elif self.isImg and not self.proxyUrl and GlobalConfig.IsCdnIndex(imgIndex):
            self.isCdnIp = True

    @staticmethod
    def GetProxyIpList():
        raw = Setting.ProxyIpValue.value
        if not raw:
            return []
        ips = []
        for ip in str(raw).split(","):
            ip = ip.strip()
            if ip and ip not in ips:
                ips.append(ip)
        return ips

    @staticmethod
    def FormatResolveIps(dnsIpList):
        if not dnsIpList:
            return ""
        if isinstance(dnsIpList, list):
            rawIps = dnsIpList
        else:
            rawIps = [ip.strip() for ip in str(dnsIpList).split(",")]
        formatted = []
        for ip in rawIps:
            ip = str(ip).strip()
            if not ip:
                continue
            if ":" in ip and not ip.startswith("["):
                ip = f"[{ip}]"
            if ip not in formatted:
                formatted.append(ip)
        return ",".join(formatted)

    def GetTargetHost(self):
        if self.proxyUrl:
            return ToolUtil.GetUrlHost(self.proxyUrl)
        return ToolUtil.GetUrlHost(self.url)

    def GetDohIpList(self):
        if not Setting.EnableDoh.value:
            return []
        if self.isCdnIp:
            return []
        if not (self.isApi or self.isImg or self.proxyUrl):
            return []
        host = self.GetTargetHost()
        if not host:
            return []
        ipList = QtOwner().dohIpDict.get(host)
        return list(ipList) if ipList else []

    def SetProxy(self, proxyIndex, httpProxy, sock5Proxy):
        self.proxy = {"http": None, "https": None}
        if proxyIndex == 1:
            if httpProxy:
                self.proxy = {"http": httpProxy, "https": httpProxy}
        elif proxyIndex == 2 and sock5Proxy:
            raw = sock5Proxy.strip()
            scheme = "socks5"
            for prefix in ("http://", "https://", "socks5h://", "socks5://", "sock5://"):
                if raw.lower().startswith(prefix):
                    if prefix == "socks5h://":
                        scheme = "socks5h"
                    raw = raw[len(prefix):]
                    break
            try:
                parsed = urllib.parse.urlsplit(f"{scheme}://{raw}")
                if parsed.hostname and parsed.port:
                    proxy = f"{scheme}://{parsed.netloc}"
                    self.proxy = {"http": proxy, "https": proxy}
            except ValueError:
                pass
        elif proxyIndex == 3:
            proxy = urllib.request.getproxies()
            httpProxyStr = proxy.get("http") if isinstance(proxy, dict) else None
            httpsProxyStr = proxy.get("https") if isinstance(proxy, dict) else None
            socksProxyStr = proxy.get("socks") if isinstance(proxy, dict) else None
            if httpProxyStr or httpsProxyStr:
                p = httpProxyStr or httpsProxyStr
                self.proxy = {"http": p, "https": p}
            elif socksProxyStr:
                if "://" not in socksProxyStr:
                    socksProxyStr = "socks5://" + socksProxyStr
                self.proxy = {"http": socksProxyStr, "https": socksProxyStr}

    def SetCurlOpt(self, isHttp3=False, isEch=False, echConfig="", dnsIpList=None, isDohIp=False):
        self.ipList = dnsIpList
        self.isDohIp = bool(isDohIp and dnsIpList)
        self.isH3 = False
        self.curl_opt = dict()
        self.curl_opt[CurlOpt.HTTP_VERSION] = CurlHttpVersion.V2_0
        if self.isImg or isinstance(self, DownloadBookReq):
            self.curl_opt[CurlOpt.CONNECTTIMEOUT] = self.timeout
            self.curl_opt[CurlOpt.LOW_SPEED_LIMIT] = 1
            self.curl_opt[CurlOpt.LOW_SPEED_TIME] = 5
        host = self.GetTargetHost()
        isEch = isEch and (self.isImg or self.isApi or self.isOtherCloudFlare) and not self.proxyUrl
        if isEch and echConfig:
            self.curl_opt[CurlOpt.ECH] = f"ecl:{echConfig}"
        if dnsIpList:
            ipStr = self.FormatResolveIps(dnsIpList)

            if ipStr:
                if self.isDohIp:
                    resolveMap = {host: ipStr}
                    if not self.proxyUrl:
                        extraHosts = []
                        if self.isApi:
                            extraHosts.extend(GlobalConfig.Url2List.value)
                        elif self.isImg:
                            extraHosts.extend(GlobalConfig.PicUrlList.value)
                            extraHosts.extend(GlobalConfig.ImgAutoUrl.value)
                        dohIpDict = QtOwner().dohIpDict
                        for v in extraHosts:
                            host2 = ToolUtil.GetUrlHost(v)
                            if host2 and host2 not in resolveMap:
                                ips2 = dohIpDict.get(host2)
                                if ips2:
                                    ipStr2 = self.FormatResolveIps(ips2)
                                    if ipStr2:
                                        resolveMap[host2] = ipStr2
                    self.curl_opt[CurlOpt.RESOLVE] = [f"{h}:443:{ips}" for h, ips in resolveMap.items()]
                else:
                    self.curl_opt[CurlOpt.RESOLVE] = [f"{host}:443:{ipStr}"]
                    if self.isApi:
                        for v in GlobalConfig.Url2List.value:
                            host2 =  ToolUtil.GetUrlHost(v)
                            self.curl_opt[CurlOpt.RESOLVE].append(f"{host2}:443:{ipStr}")
                    elif self.isImg:
                        for v in GlobalConfig.PicUrlList.value:
                            host2 =  ToolUtil.GetUrlHost(v)
                            self.curl_opt[CurlOpt.RESOLVE].append(f"{host2}:443:{ipStr}")

        if isHttp3:
            self.curl_opt[CurlOpt.HTTP_VERSION] = CurlHttpVersion.V3
            self.isH3 = True

    def ResetToSwitchNextUrl(self):
        if not self.resetUrl:
            return False
        if self.resetIndex >= len(self.resetUrl):
            return False
        url = self.resetUrl[self.resetIndex]
        self.resetIndex += 1
        Log.Info("request switch url:{}->{}".format(self.url, url))
        self.url = url

        host = ToolUtil.GetUrlHost(url)
        oldCloudFlare = self.isOtherCloudFlare
        self.isOtherCloudFlare = host in GlobalConfig.OtherCloudflareDomain.value
        if oldCloudFlare != self.isOtherCloudFlare:
            if self.isOtherCloudFlare:
                self.ipList = self.GetProxyIpList()
                self.SetCurlOpt(self.isH3, Setting.EnableEch.value, QtOwner().echConfig, self.ipList)
            else:
                self.ipList = []
                self.SetCurlOpt(self.isH3, Setting.EnableEch.value, QtOwner().echConfig, self.ipList)
        elif not self.isCdnIp and Setting.EnableDoh.value and (self.isApi or self.isImg or self.proxyUrl):
            dohIps = self.GetDohIpList()
            self.SetCurlOpt(self.isH3, Setting.EnableEch.value, QtOwner().echConfig, dohIps, isDohIp=bool(dohIps))

        return True

    @staticmethod
    def _MaskProxy(proxy):
        if not isinstance(proxy, dict):
            return proxy
        masked = {}
        for k, v in proxy.items():
            if isinstance(v, str) and "@" in v:
                masked[k] = re.sub(r"(://|^)[^/\s]+@", r"\1***:***@", v)
            else:
                masked[k] = v
        return masked

    @staticmethod
    def _MaskUrl(url):
        if not isinstance(url, str) or not url:
            return url
        return re.sub(r"([?&](?:token|access_token|authorization)=)[^&#\s]+", r"\1***", url, flags=re.IGNORECASE)

    @staticmethod
    def _MaskParams(params):
        if not isinstance(params, dict):
            return params
        masked = {}
        for k, v in params.items():
            kl = str(k).lower()
            if any(s in kl for s in ("password", "passwd", "token", "secret", "authorization")):
                masked[k] = "***" if v else ""
            else:
                masked[k] = v
        return masked

    def GetPri(self):
        ech = False
        if CurlOpt.ECH in self.curl_opt:
            ech = True
        safeUrl = self._MaskUrl(self.url)
        if Setting.LogIndex.value <= 1:
            return "{}, ech:{}, url:{}, ip:{}, h3:{}, proxy:{}".format(
                self.__class__.__name__, ech, safeUrl, self.ipList, self.isH3, self._MaskProxy(self.proxy)
            )
        headers = dict()
        if self.headers:
            for k, v in self.headers.items():
                kl = str(k).lower()
                if kl in ("authorization", "cookie", "token"):
                    headers[k] = "***" if v else ""
                elif kl == "referer" and isinstance(v, str):
                    headers[k] = self._MaskUrl(v)
                else:
                    headers[k] = v
        proxy = self._MaskProxy(self.proxy)
        params = self.params
        if isinstance(
            self,
            (
                LoginReq2,
                RegisterReq2,
                RegisterConfirmReq2,
                ForgotPasswordReq2,
            ),
        ):
            params = {}
        else:
            params = self._MaskParams(params)
        return "{}, ech:{}, url:{}, ip:{}, proxy:{}, method:{}, headers:{}, params:{}".format(
            self.__class__.__name__, ech, safeUrl, self.ipList, proxy, self.method, headers, params
        )

    def __str__(self):
        return self.GetPri()

    def GetPlatform(self):
        if sys.platform == "win32":
            return sys.platform
        return platform.platform()

    def GetHeader(self, _url: str, method: str) -> dict:
        token, tokenparam = JmCryptoTool.token_and_tokenparam_v3(
            self.now, GlobalConfig.HeaderVer.value
        )

        header = {
            "tokenparam": tokenparam,
            "token": token,
            "accept-encoding": "gzip",
            "version": config.UpdateVersion,
        }
        if method == "POST":
            header["Content-Type"] = "application/x-www-form-urlencoded"
        elif method == "POST_JSON":
            header["Content-Type"] = "application/json"
        return header

    def GetHeader2(self, _url: str, method: str) -> dict:
        token, tokenparam = JmCryptoTool.token_and_tokenparam(
            self.now, GlobalConfig.HeaderVer.value, JmCryptoTool.APP_TOKEN_SECRET_2
        )

        header = {
            "tokenparam": tokenparam,
            "token": token,
            "user-agent": "Mozilla/5.0 (Linux; Android 7.1.2; DT1901A Build/N2G47O; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/86.0.4240.198 Mobile Safari/537.36",
            "accept-encoding": "gzip",
        }
        if method == "POST":
            header["Content-Type"] = "application/x-www-form-urlencoded"
        elif method == "POST_JSON":
            header["Content-Type"] = "application/json"
        return header

    def ParseData(self, data) -> str:
        return JmCryptoTool.decode_resp_data(data, ts=self.now)


class CheckUpdateReq(ServerReq):
    def __init__(self, url2List, isPre=False):
        method = "GET"
        data = dict()
        data["version"] = config.RealVersion
        data["platform"] = self.GetPlatform()
        params = ToolUtil.DictToUrl(data)
        if not isPre:
            newList = [v + "/version.txt?" + params for v in url2List[1:]]
            url = url2List[0] + "/version.txt?" + params
        else:
            newList = [v + "/version_pre.txt?" + params for v in url2List[1:]]
            url = url2List[0] + "/version_pre.txt?" + params
        super(self.__class__, self).__init__(url, {}, method)
        self.isParseRes = False
        self.useImgProxy = False
        self.resetUrl = newList
        self.resetCnt = len(url2List)

        self.headers['cache-control'] = 'no-cache'
        self.headers['expires'] = '0'
        self.headers['pragma'] = 'no-cache'


class CheckUpdateInfoReq(ServerReq):
    def __init__(self, url2List, newVersion):
        method = "GET"
        data = dict()
        data["version"] = config.RealVersion
        data["platform"] = self.GetPlatform()
        params = ToolUtil.DictToUrl(data)
        url = url2List[0] + "/{}.txt?".format(newVersion) + params
        super(self.__class__, self).__init__(url, {}, method)
        self.isParseRes = False
        self.useImgProxy = False
        self.resetUrl = [v + "/{}.txt?".format(newVersion) + params for v in url2List[1:]]
        self.resetCnt = len(url2List)

        self.headers['cache-control'] = 'no-cache'
        self.headers['expires'] = '0'
        self.headers['pragma'] = 'no-cache'


class CheckUpdateConfigReq(ServerReq):
    def __init__(self, url2List):
        method = "GET"
        data = dict()
        data["version"] = config.RealVersion
        data["platform"] = self.GetPlatform()
        params = ToolUtil.DictToUrl(data)
        url = url2List[0] + "/config.txt?" + params
        super(self.__class__, self).__init__(url, {}, method)
        self.isParseRes = False
        self.useImgProxy = False
        self.resetUrl = [v + "/config.txt?" + params for v in url2List[1:]]
        self.resetCnt = len(url2List)

        self.headers['cache-control'] = 'no-cache'
        self.headers['expires'] = '0'
        self.headers['pragma'] = 'no-cache'


class DownloadBookReq(ServerReq):
    @staticmethod
    def _AppendCacheBust(url):
        sep = "&" if "?" in url else "?"
        return "{}{}v={}".format(url, sep, int(time.time()))

    @staticmethod
    def _HasCacheBust(url):
        return "?v=" in url or "&v=" in url

    def __init__(self, url, loadPath="", cachePath="", savePath="", saveParam=(0, 0, ""), isReload=False, resetCnt=1):
        method = "Download"
        self.rawUrl = url.split("?", 1)[0]
        self.url = url
        if self.url in ServerReq.SPACE_PIC or self.rawUrl in ServerReq.SPACE_PIC:
            if not self._HasCacheBust(self.url):
                self.url = self._AppendCacheBust(self.url)
        self.loadPath = loadPath
        self.cachePath = cachePath
        self.savePath = savePath
        self.saveParam = saveParam
        self.isReload = isReload
        self.isReset = False
        super(self.__class__, self).__init__(self.url, {}, method)

        if "_3x4" in self.url:
            self.resetUrl.append(self.url.replace("_3x4", ""))

        self.resetCnt = max(resetCnt, len(self.resetUrl))
        self.headers = dict()
        self.headers["Accept-Encoding"] ="None"

    def MarkSpacePic(self):
        baseUrl = self.url.split("?", 1)[0]
        if baseUrl:
            ServerReq.SPACE_PIC.add(baseUrl)
        if self.rawUrl:
            ServerReq.SPACE_PIC.add(self.rawUrl)

    def TryRetrySpacePic(self):
        if self.resetCnt < 0:
            return False
        if not self._HasCacheBust(self.url):
            self.url = self._AppendCacheBust(self.url)
            Log.Info("request space pic bypass cache:{}".format(self.url))
            return True
        if self.ResetToSwitchNextUrl():
            if not self._HasCacheBust(self.url):
                self.url = self._AppendCacheBust(self.url)
            return True
        return False


class LoginReq2(ServerReq):
    def __init__(self, userId, passwd):
        method = "POST"
        url = GlobalConfig.GetApiUrl() + "/login"
        data = dict()
        data["username"] = userId
        data["password"] = passwd
        super(self.__class__, self).__init__(url, ToolUtil.DictToUrl(data), method)
        if "authorization" in self.headers:
            self.headers.pop("authorization")


class GetBookInfoReq2(ServerReq):
    def __init__(self, bookId):
        self.bookId = bookId
        url = GlobalConfig.GetApiUrl() + "/album"
        method = "GET"
        data = dict()

        data["lang"] = self.GetLang()
        data["comicName"] = ""
        data["id"] = bookId

        param = ToolUtil.DictToUrl(data)
        if param:
            url += "/?" + param
        super(self.__class__, self).__init__(url, {}, method)


class GetBookEpsScrambleReq2(ServerReq):
    def __init__(self, bookId, epsIndex, epsId):
        self.bookId = bookId
        self.epsIndex = epsIndex
        url = GlobalConfig.GetApiUrl() + "/chapter_view_template"
        method = "GET"
        data = dict()
        data["id"] = epsId
        data["mode"] = "vertical"
        data["page"] = "0"
        data["app_img_shunt"] = "NaN"

        param = ToolUtil.DictToUrl(data)
        if param:
            url += "/?" + param
        super(self.__class__, self).__init__(url, {}, method)
        self.headers = self.GetHeader2(url, method)


class GetBookEpsInfoReq2(ServerReq):
    def __init__(self, bookId, epsId, epsIndex):
        self.bookId = bookId
        url = GlobalConfig.GetApiUrl() + "/chapter"
        method = "GET"
        data = dict()
        data["comicName"] = ""
        data["skip"] = ""
        data["id"] = epsId
        self.epsIndex = epsIndex
        param = ToolUtil.DictToUrl(data)
        if param:
            url += "/?" + param
        super(self.__class__, self).__init__(url, {}, method)


class ReadBookInfoReq2(ServerReq):
    def __init__(self, bookId, epsId, epsIndex):
        self.bookId = bookId
        url = GlobalConfig.GetApiUrl() + "/comic_read"
        method = "GET"
        data = dict()
        data["lang"] = self.GetLang()
        data["id"] = epsId
        self.epsIndex = epsIndex
        param = ToolUtil.DictToUrl(data)
        if param:
            url += "/?" + param
        super(self.__class__, self).__init__(url, {}, method)


class GetSearchReq2(ServerReq):
    def __init__(self, search, sort="mr", page=1, search_type=None, y=None, m=None):

        data = dict()
        data["search_query"] = search
        if page >= 1:
            data['page'] = str(page)
        if sort:
            data["o"] = sort
        if search_type:
            data["search_type"] = search_type
        if y:
            data["y"] = y
        if m:
            data["m"] = m
        data["lang"] = self.GetLang()
        url = GlobalConfig.GetApiUrl() + "/search"

        param = ToolUtil.DictToUrl(data)
        if param:
            url += "/?" + param
        method = "GET"
        super(self.__class__, self).__init__(url, {}, method)


class GetCategoryReq2(ServerReq):
    def __init__(self):
        url = GlobalConfig.GetApiUrl() + "/categories"
        data = dict()
        data["lang"] = self.GetLang()
        param = ToolUtil.DictToUrl(data)
        if param:
            url += "/?" + param
        method = "GET"
        super(self.__class__, self).__init__(url, {}, method)


class GetSearchCategoryReq2(ServerReq):
    def __init__(self, category="0", page=1, sort="mr"):


        url = GlobalConfig.GetApiUrl() + "/categories/filter"

        data = dict()
        data["lang"] = self.GetLang()
        if page > 1:
            data['page'] = str(page)
        if sort:
            data["o"] = sort

        if category:
            data["c"] = category

        param = ToolUtil.DictToUrl(data)
        if param:
            url += "/?" + param
        method = "GET"
        super(self.__class__, self).__init__(url, {}, method)


class GetIndexInfoReq2(ServerReq):
    def __init__(self, page="0"):
        url = GlobalConfig.GetApiUrl() + "/promote"
        method = "GET"
        data = dict()
        data["page"] = page
        data["lang"] = self.GetLang()
        param = ToolUtil.DictToUrl(data)
        if param:
            url += "/?" + param

        super(self.__class__, self).__init__(url, {}, method)


class GetLatestInfoReq2(ServerReq):
    def __init__(self, page="0"):
        url = GlobalConfig.GetApiUrl() + "/latest"
        method = "GET"
        data = dict()
        data["page"] = page
        data["lang"] = self.GetLang()
        param = ToolUtil.DictToUrl(data)
        if param:
            url += "/?" + param

        super(self.__class__, self).__init__(url, {}, method)


class GetFavoritesReq2(ServerReq):
    def __init__(self, page=1, sort="mr", fid=""):
        url = GlobalConfig.GetApiUrl() + "/favorite"
        method = "GET"
        data = dict()
        data["page"] = page
        if fid:
            data["folder_id"] = fid
        else:
            data["folder_id"] = "0"
        data["o"] = sort
        data["lang"] = self.GetLang()

        param = ToolUtil.DictToUrl(data)
        self.now = int(time.time())
        if param:
            url += "/?" + param

        super(self.__class__, self).__init__(url, {}, method)


class AddFavoritesFoldReq2(ServerReq):
    def __init__(self, name=""):
        url = GlobalConfig.GetApiUrl() + "/favorite_folder"
        method = "POST"
        data = dict()
        data["folder_name"] = name
        data["type"] = "add"
        super(self.__class__, self).__init__(url, ToolUtil.DictToUrl(data), method)


class DelFavoritesFoldReq2(ServerReq):
    def __init__(self, fid=""):
        url = GlobalConfig.GetApiUrl() + "/favorite_folder"
        method = "POST"
        data = dict()
        data["folder_id"] = fid
        data["type"] = "del"
        super(self.__class__, self).__init__(url, ToolUtil.DictToUrl(data), method)

class MoveFavoritesFoldReq2(ServerReq):
    def __init__(self, bookId="", fid=""):
        url = GlobalConfig.GetApiUrl() + "/favorite_folder"
        method = "POST"
        data = dict()
        data["folder_id"] = fid
        data["type"] = "move"
        data["aid"] = bookId
        super(self.__class__, self).__init__(url, ToolUtil.DictToUrl(data), method)


class AddAndDelFavoritesReq2(ServerReq):
    def __init__(self, bookId=""):
        url = GlobalConfig.GetApiUrl() + "/favorite"
        method = "POST"
        data = dict()
        data["aid"] = bookId
        super(self.__class__, self).__init__(url, ToolUtil.DictToUrl(data), method)


class GetCommentReq2(ServerReq):
    def __init__(self, bookId="", page="1", readMode="manhua"):
        self.bookId = bookId
        url = GlobalConfig.GetApiUrl() + "/forum"
        method = "GET"
        data = dict()
        data["mode"] = readMode
        if bookId:
            data["aid"] = bookId
        data["page"] = page
        data["lang"] = self.GetLang()

        param = ToolUtil.DictToUrl(data)
        if param:
            url += "/?" + param
        super(self.__class__, self).__init__(url, {}, method)


class GetMyCommentReq2(ServerReq):
    def __init__(self, uid, page="1"):
        self.uid = uid
        url = GlobalConfig.GetApiUrl() + "/forum"
        method = "GET"
        data = dict()
        data["mode"] = "undefined"
        data["uid"] = uid
        data["page"] = page
        data["lang"] = self.GetLang()

        param = ToolUtil.DictToUrl(data)
        if param:
            url += "/?" + param
        super(self.__class__, self).__init__(url, {}, method)


class SendCommentReq2(ServerReq):
    def __init__(self, bookId="", comment="", cid=""):
        url = GlobalConfig.GetApiUrl() + "/comment"
        method = "POST"
        data = dict()
        data["comment"] = comment
        data["aid"] = bookId
        if cid:
            data["comment_id"] = cid
        super(self.__class__, self).__init__(url, ToolUtil.DictToUrl(data), method)


class GetHistoryReq2(ServerReq):
    def __init__(self, page=1):
        url = GlobalConfig.GetApiUrl() + "/watch_list"
        method = "GET"
        data = dict()
        data["page"] = page
        param = ToolUtil.DictToUrl(data)
        if param:
            url += "/?" + param
        super(self.__class__, self).__init__(url, {}, method)


class GetBuyComicsReq2(ServerReq):
    def __init__(self, bookId=""):
        url = GlobalConfig.GetApiUrl() + "/coin_buy_comics"
        method = "POST"
        data = dict()
        data["id"] = bookId
        super(self.__class__, self).__init__(url, ToolUtil.DictToUrl(data), method)

class GetWeekCategoriesReq2(ServerReq):
    def __init__(self, page=0):
        url = GlobalConfig.GetApiUrl() + "/week"
        method = "GET"
        data = dict()
        data["lang"] = self.GetLang()
        data["page"] = page
        param = ToolUtil.DictToUrl(data)
        if param:
            url += "/?" + param
        super(self.__class__, self).__init__(url, {}, method)


class GetSerializationReq2(ServerReq):
    def __init__(self, date=1, type="all", page=1):
        url = GlobalConfig.GetApiUrl() + "/serialization"
        method = "GET"
        data = dict()
        data["type"] = type
        data["date"] = date
        data["page"] = page
        data["lang"] = self.GetLang()
        param = ToolUtil.DictToUrl(data)
        if param:
            url += "/?" + param
        super(self.__class__, self).__init__(url, {}, method)

class GetWeekFilterReq2(ServerReq):
    def __init__(self, id, type, page=0):
        url = GlobalConfig.GetApiUrl() + "/week/filter?"
        method = "GET"
        data = dict()
        data["page"] = page
        data["id"] = id
        data["type"] = type
        data["lang"] = self.GetLang()
        url = url + ToolUtil.DictToUrl(data)
        super(self.__class__, self).__init__(url, {}, method)


class GetDailyReq2(ServerReq):
    def __init__(self, user_id):
        url = GlobalConfig.GetApiUrl() + "/daily?user_id=" + user_id
        method = "GET"
        super(self.__class__, self).__init__(url, {}, method)


class SignDailyReq2(ServerReq):
    def __init__(self, user_id, daily_id, date=""):
        url = GlobalConfig.GetApiUrl() + "/daily_chk"
        method = "POST"
        data = dict()
        data["user_id"] = user_id
        data["daily_id"] = daily_id
        if date:
            data["date"] = date
        super(self.__class__, self).__init__(url, ToolUtil.DictToUrl(data), method)

class RandomRecommendReq2(ServerReq):
    def __init__(self):
        url = GlobalConfig.GetApiUrl() + "/random_recommend?"
        method = "GET"
        data = dict()
        data["lang"] = self.GetLang()
        url = url + ToolUtil.DictToUrl(data)
        super(self.__class__, self).__init__(url, ToolUtil.DictToUrl(data), method)

class GetHotTagsReq2(ServerReq):
    def __init__(self):
        url = GlobalConfig.GetApiUrl() + "/hot_tags?"
        method = "GET"
        data = dict()
        data["lang"] = self.GetLang()
        url = url + ToolUtil.DictToUrl(data)
        super(self.__class__, self).__init__(url, ToolUtil.DictToUrl(data), method)


class GetPromoteListReq2(ServerReq):
    def __init__(self, promoteId, page=0):
        self.promoteId = str(promoteId)
        url = GlobalConfig.GetApiUrl() + "/promote_list"
        method = "GET"
        data = dict()
        data["id"] = str(promoteId)
        data["page"] = str(page)
        data["lang"] = self.GetLang()
        param = ToolUtil.DictToUrl(data)
        if param:
            url += "/?" + param
        super(self.__class__, self).__init__(url, {}, method)


class LikeReq2(ServerReq):
    def __init__(self, itemId, likeType=""):
        self.itemId = str(itemId)
        url = GlobalConfig.GetApiUrl() + "/like"
        method = "POST"
        data = dict()
        data["id"] = str(itemId)
        if likeType:
            data["like_type"] = likeType
        super(self.__class__, self).__init__(url, ToolUtil.DictToUrl(data), method)


class DelCommentReq2(ServerReq):
    def __init__(self, commentId, aid="", bid="", nid=""):
        self.commentId = str(commentId)
        url = GlobalConfig.GetApiUrl() + "/comment_delete"
        method = "POST"
        data = dict()
        data["comment_id"] = str(commentId)
        if aid:
            data["aid"] = str(aid)
        if bid:
            data["bid"] = str(bid)
        if nid:
            data["nid"] = str(nid)
        super(self.__class__, self).__init__(url, ToolUtil.DictToUrl(data), method)


class DelHistoryReq2(ServerReq):
    def __init__(self, bookId):
        self.bookId = str(bookId)
        url = GlobalConfig.GetApiUrl() + "/watch_list"
        method = "POST"
        data = dict()
        data["id"] = str(bookId)
        super(self.__class__, self).__init__(url, ToolUtil.DictToUrl(data), method)


class LogoutReq2(ServerReq):
    def __init__(self):
        url = GlobalConfig.GetApiUrl() + "/logout"
        method = "POST"
        super(self.__class__, self).__init__(url, {}, method)


class RegisterReq2(ServerReq):
    def __init__(self, userId, email, passwd, passwd2, sex="Male"):
        url = GlobalConfig.GetApiUrl() + "/register"
        method = "POST"
        data = dict()
        data["username"] = userId
        data["email"] = email
        data["password"] = passwd
        data["password_confirm"] = passwd2
        data["gender"] = sex
        super(self.__class__, self).__init__(url, ToolUtil.DictToUrl(data), method)
        self.headers.pop("authorization", None)


class RegisterConfirmReq2(ServerReq):
    def __init__(self, user, numcode="", password=""):
        url = GlobalConfig.GetApiUrl() + "/confirm"
        method = "POST"
        data = dict()
        data["username"] = user
        if numcode:
            data["numcode"] = str(numcode)
        if password:
            data["password"] = password
        super(self.__class__, self).__init__(url, ToolUtil.DictToUrl(data), method)
        self.headers.pop("authorization", None)


class ForgotPasswordReq2(ServerReq):
    def __init__(self, email):
        url = GlobalConfig.GetApiUrl() + "/forgot"
        method = "POST"
        data = dict()
        data["email"] = email
        super(self.__class__, self).__init__(url, ToolUtil.DictToUrl(data), method)
        self.headers.pop("authorization", None)


class GetFavoriteTagsReq2(ServerReq):
    def __init__(self):
        url = GlobalConfig.GetApiUrl() + "/tags_favorite"
        method = "GET"
        data = dict()
        data["lang"] = self.GetLang()
        param = ToolUtil.DictToUrl(data)
        if param:
            url += "/?" + param
        super(self.__class__, self).__init__(url, {}, method)


class UpdateFavoriteTagsReq2(ServerReq):
    def __init__(self, tags, opType="add"):
        url = GlobalConfig.GetApiUrl() + "/tags_favorite_update"
        method = "POST"
        data = dict()
        data["type"] = opType
        if isinstance(tags, (list, tuple, set)):
            data["tags"] = ",".join(str(t) for t in tags)
        else:
            data["tags"] = str(tags)
        super(self.__class__, self).__init__(url, ToolUtil.DictToUrl(data), method)


class GetTagBlockReq2(ServerReq):
    def __init__(self, action="form"):
        url = GlobalConfig.GetApiUrl() + "/tag_block"
        method = "GET"
        data = dict()
        if action:
            data["action"] = action
        data["lang"] = self.GetLang()
        param = ToolUtil.DictToUrl(data)
        if param:
            url += "/?" + param
        super(self.__class__, self).__init__(url, {}, method)


class SaveTagBlockReq2(ServerReq):
    def __init__(self, tags):
        url = GlobalConfig.GetApiUrl() + "/tag_block"
        method = "POST_JSON"
        payload = {"tags": list(tags or [])}
        super(self.__class__, self).__init__(url, payload, method)
        self.json = json.dumps(payload, ensure_ascii=False)


class GetNotificationsReq2(ServerReq):
    def __init__(self, notifType="all", page=1):
        url = GlobalConfig.GetApiUrl() + "/notifications"
        method = "GET"
        data = dict()
        if notifType:
            data["type"] = notifType
        data["page"] = str(page)
        data["lang"] = self.GetLang()
        param = ToolUtil.DictToUrl(data)
        if param:
            url += "/?" + param
        super(self.__class__, self).__init__(url, {}, method)


class UpdateNotificationReq2(ServerReq):
    def __init__(self, notifId, read=1):
        url = GlobalConfig.GetApiUrl() + "/notifications"
        method = "POST"
        data = dict()
        data["id"] = str(notifId)
        data["read"] = str(1 if read else 0)
        super(self.__class__, self).__init__(url, ToolUtil.DictToUrl(data), method)


class GetNotificationsUnreadReq2(ServerReq):
    def __init__(self):
        url = GlobalConfig.GetApiUrl() + "/notifications/unreadCount"
        method = "GET"
        data = dict()
        data["lang"] = self.GetLang()
        param = ToolUtil.DictToUrl(data)
        if param:
            url += "?" + param
        super(self.__class__, self).__init__(url, {}, method)


class PostSurveyReq2(ServerReq):
    def __init__(self, surveyId, answers=None):
        self.surveyId = str(surveyId)
        url = GlobalConfig.GetApiUrl() + "/qpoll_survey"
        method = "POST"
        data = dict()
        data["survey_id"] = self.surveyId
        for qid, ans in (answers or {}).items():
            data["survey[{}]".format(qid)] = str(ans)
        super(self.__class__, self).__init__(url, ToolUtil.DictToUrl(data), method)


class GetAlbumSerTrackReq2(ServerReq):
    def __init__(self, bookId):
        self.bookId = str(bookId)
        url = GlobalConfig.GetApiUrl() + "/album_sertracking"
        method = "GET"
        data = dict()
        data["id"] = str(bookId)
        data["lang"] = self.GetLang()
        param = ToolUtil.DictToUrl(data)
        if param:
            url += "/?" + param
        super(self.__class__, self).__init__(url, {}, method)


class ToggleAlbumSerTrackReq2(ServerReq):
    def __init__(self, bookId):
        self.bookId = str(bookId)
        url = GlobalConfig.GetApiUrl() + "/album_sertracking"
        method = "POST"
        data = dict()
        data["id"] = str(bookId)
        super(self.__class__, self).__init__(url, ToolUtil.DictToUrl(data), method)


class GetAlbumTrackListReq2(ServerReq):
    def __init__(self, page=1):
        url = GlobalConfig.GetApiUrl() + "/album_tracking"
        method = "POST"
        data = dict()
        data["page"] = str(page)
        super(self.__class__, self).__init__(url, ToolUtil.DictToUrl(data), method)


class DnsOverHttpsReq(ServerReq):
    @staticmethod
    def ParseAnswerIps(answer, recordType="A"):
        ips = []
        if not isinstance(answer, list):
            return ips
        qtype = str(recordType or "A").strip().upper()
        if qtype == "AAAA":
            allowedTypes = (28, "AAAA", None)
            targetVersion = 6
        else:
            allowedTypes = (1, "A", None)
            targetVersion = 4
        for item in answer:
            if not isinstance(item, dict):
                continue
            if item.get("type") not in allowedTypes:
                continue
            rawIp = str(item.get("data", "")).strip()
            if not rawIp:
                continue
            try:
                ipObj = ipaddress.ip_address(rawIp)
            except ValueError:
                continue
            if ipObj.version != targetVersion:
                continue
            if (ipObj.is_loopback or ipObj.is_link_local or ipObj.is_unspecified
                    or ipObj.is_multicast or ipObj.is_reserved):
                continue
            normIp = str(ipObj)
            if normIp not in ips:
                ips.append(normIp)
        return ips

    def _BuildQuery(self, recordType):
        return "?name={}&type={}".format(self.domain, recordType)

    def FallbackToIpv4(self, preferCurrentDoh=True):
        if not self.fallbackToIpv4 or self.recordType == "A" or not self.dohList:
            return False
        self.fallbackToIpv4 = False
        self.recordType = "A"
        orderedDoh = list(self.dohList)
        if preferCurrentDoh and self.url:
            curBase = self.url.split("?", 1)[0]
            if curBase in orderedDoh:
                orderedDoh.remove(curBase)
                orderedDoh.insert(0, curBase)
        query = self._BuildQuery("A")
        oldUrl = self.url
        self.url = orderedDoh[0] + query
        self.resetUrl = [addr + query for addr in orderedDoh[1:]]
        self.resetIndex = 0
        self.resetCnt = len(self.resetUrl)
        Log.Info("doh fallback to ipv4: {}->{}".format(oldUrl, self.url))
        host = ToolUtil.GetUrlHost(self.url)
        oldCloudFlare = self.isOtherCloudFlare
        self.isOtherCloudFlare = host in GlobalConfig.OtherCloudflareDomain.value
        if oldCloudFlare != self.isOtherCloudFlare:
            if self.isOtherCloudFlare:
                self.ipList = self.GetProxyIpList()
            else:
                self.ipList = []
            self.SetCurlOpt(self.isH3, Setting.EnableEch.value, QtOwner().echConfig, self.ipList)
        return True

    def __init__(self, domain="", dohAddress="", recordType=None, preferIpv6=False):
        host = ToolUtil.GetUrlHost(domain)
        self.domain = host
        dohList = []
        if isinstance(dohAddress, (list, tuple)):
            for addr in dohAddress:
                addr = str(addr).strip()
                if addr and addr not in dohList:
                    dohList.append(addr)
        elif isinstance(dohAddress, str) and dohAddress.strip():
            dohList.append(dohAddress.strip())
        if not dohList:
            if Setting.DohAddress.value:
                dohList.append(Setting.DohAddress.value.strip())
            for addr in GlobalConfig.DohUrlList.value:
                addr = str(addr).strip()
                if addr and addr not in dohList:
                    dohList.append(addr)
        self.dohList = dohList
        if recordType is not None:
            self.recordType = "AAAA" if str(recordType).strip().upper() == "AAAA" else "A"
        else:
            self.recordType = "AAAA" if preferIpv6 else "A"
        self.fallbackToIpv4 = bool(preferIpv6 and self.recordType == "AAAA")
        query = self._BuildQuery(self.recordType)
        url = (dohList[0] if dohList else "") + query
        method = "GET"
        header = dict()
        header["accept"] = "application/dns-json"
        header["Content-Type"] = "application/dns-json"
        super(self.__class__, self).__init__(url, {}, method)
        self.timeout = 5
        self.headers = header
        self.isParseRes = True
        if len(dohList) > 1:
            self.resetUrl = [addr + query for addr in dohList[1:]]
            self.resetCnt = len(self.resetUrl)


class GetEchConfigReq(ServerReq):
    TYPE_HTTPS = 65

    @staticmethod
    def build_dns_query(domain: str, qtype: int) -> bytes:
        parts = [b"\x00\x01\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00"]
        for label in domain.split("."):
            label_bytes = label.encode("idna")
            parts.append(bytes([len(label_bytes)]))
            parts.append(label_bytes)
        parts.append(b"\x00")
        parts.append(struct.pack("!HH", qtype, 1))
        return b"".join(parts)

    @staticmethod
    def _skip_dns_name(packet: bytes, offset: int) -> int:
        while offset < len(packet):
            length = packet[offset]
            if length & 0xC0 == 0xC0:
                return offset + 2
            if length == 0:
                return offset + 1
            offset += length + 1
        return offset

    @staticmethod
    def parse_https_record(data: bytes) -> str:
        if len(data) < 2:
            return ""
        offset = 2
        if offset < len(data) and data[offset] == 0:
            offset += 1
        else:
            offset = GetEchConfigReq._skip_dns_name(data, offset)
        while offset + 4 <= len(data):
            key, length = struct.unpack("!HH", data[offset: offset + 4])
            offset += 4
            if offset + length > len(data):
                break
            value = data[offset: offset + length]
            offset += length
            if key == 5:
                return base64.b64encode(value).decode("ascii")
        return ""

    @staticmethod
    def parse_dns_response(response: bytes) :
        if len(response) < 12:
            return ""
        ancount = struct.unpack("!H", response[6:8])[0]
        if ancount == 0:
            return ""

        offset = GetEchConfigReq._skip_dns_name(response, 12) + 4
        for _ in range(ancount):
            offset = GetEchConfigReq._skip_dns_name(response, offset)
            if offset + 10 > len(response):
                break
            rr_type = struct.unpack("!H", response[offset : offset + 2])[0]
            offset += 8
            data_len = struct.unpack("!H", response[offset : offset + 2])[0]
            offset += 2
            if offset + data_len > len(response):
                break
            data = response[offset : offset + data_len]
            offset += data_len
            if rr_type == GetEchConfigReq.TYPE_HTTPS:
                ech = GetEchConfigReq.parse_https_record(data)
                if ech:
                    return ech
        return ""

    def __init__(self, domain="", dohAddress=None):
        url = dohAddress[0]
        method = "POST"
        super(self.__class__, self).__init__(url, {}, method)
        headers = {
                    "Accept": "application/dns-message",
                   "Content-Type": "application/dns-message",
                    "version": config.RealVersion
        }
        self.timeout = 5
        self.params = self.build_dns_query(domain, GetEchConfigReq.TYPE_HTTPS)
        self.headers = headers
        self.isParseRes = False
        self.resetUrl = dohAddress[1:] if dohAddress else []
        self.resetCnt = len(self.resetUrl)

class SpeedTestPingReq(ServerReq):
    def __init__(self, url):
        url = url + "/latest"
        data = dict()
        data["page"] = "0"

        method = "GET"
        param = ToolUtil.DictToUrl(data)
        if param:
            url += "/?" + param
        super(self.__class__, self).__init__(url, {}, method)
        self.headers['cache-control'] = 'no-cache'
        self.headers['expires'] = '0'
        self.headers['pragma'] = 'no-cache'
        self.headers["authorization"] = ""
        self.userName = ""
        self.cookies = {}
        self.isReload = False
        self.timeout = 5


class SpeedTestPing2Req(ServerReq):
    def __init__(self, url):
        url = url + "/media/albums/1447694_3x4.jpg"
        method = "GET"
        super(self.__class__, self).__init__(url, {}, method)
        self.headers['cache-control'] = 'no-cache'
        self.headers['expires'] = '0'
        self.headers['pragma'] = 'no-cache'
        self.headers["authorization"] = ""
        self.userName = ""
        self.cookies = {}
        self.isReload = False
        self.timeout = 5


class SpeedTestReq(ServerReq):
    Index = 0
    URLS = [
        "/media/photos/292840/00002.webp",
    ]

    def __init__(self):
        url = SpeedTestReq.URLS[SpeedTestReq.Index]
        SpeedTestReq.Index += 1
        if SpeedTestReq.Index >= len(SpeedTestReq.URLS):
            SpeedTestReq.Index = 0

        url = GlobalConfig.GetImgUrl() + url
        method = "Download"
        super(self.__class__, self).__init__(url, {}, method)
        self.headers['cache-control'] = 'no-cache'
        self.headers['expires'] = '0'
        self.headers['pragma'] = 'no-cache'
        self.isReload = False
        self.resetCnt = 2
        self.isReset = False


class GetCfDnsReq(ServerReq):
    def __init__(self, domain):
        domain = ToolUtil.GetUrlHost(domain)
        url = "https://macapi1.com/app/picacomic/dns/resolve?domain={}".format(domain)
        method = "Get"
        self.domain = domain
        super(self.__class__, self).__init__(url, {}, method)


class GetIpInfoReq(ServerReq):
    def __init__(self, ip):
        url = f"https://parse.jpacg.cc/ipinfo?ip={ip}"
        method = "GET"
        super(self.__class__, self).__init__(url, {}, method)
        self.timeout = 5
        self.headers = {
            "version": config.RealVersion
        }
        self.isParseRes = False
        self.resetUrl = [f"https://parse2.jpacg.cc/ipinfo?ip={ip}", f"https://parse3.jpacg.cc/ipinfo?ip={ip}"]
        self.resetCnt = len(self.resetUrl)

class GetProxyIpInfoReq(ServerReq):
    def __init__(self, country=""):
        if country:
            url = f"https://check.jpacg.cc/resolve?proxyip=proxyip.{country}.cmliussss.net"
        else:
            url = f"https://check.jpacg.cc/resolve?proxyip=proxyip.cmliussss.net"
        method = "GET"
        super(self.__class__, self).__init__(url, {}, method)
        self.headers = {
            "version": config.RealVersion
        }
        self.isParseRes = False
        realUrl = ToolUtil.GetUrlHost(url)
        self.resetUrl = [url.replace(realUrl, "check2.jpacg.cc"), url.replace(realUrl, "check3.jpacg.cc")]
        self.resetCnt = len(self.resetUrl)

class GetBestCfIpReq(ServerReq):
    def __init__(self):
        url = f"https://parse.jpacg.cc/bestcf"
        method = "GET"
        super(self.__class__, self).__init__(url, {}, method)
        self.headers = {
            "version": config.RealVersion
        }
        self.isParseRes = False
        realUrl = ToolUtil.GetUrlHost(url)
        self.resetUrl = [url.replace(realUrl, "parse2.jpacg.cc"), url.replace(realUrl, "parse3.jpacg.cc")]
        self.resetCnt = len(self.resetUrl)


class GetJmServerReq(ServerReq):
    def __init__(self, urls=None, allowBackup=True):
        urlList = list(urls) if urls else GlobalConfig.GetJmServerUrls()
        urlList = [str(u).strip() for u in urlList if str(u).strip()]
        if not urlList:
            urlList = GlobalConfig.JMServerUrlList.def_value[:]
        url = urlList[0]
        method = "GET"
        super(self.__class__, self).__init__(url, {}, method)
        self.isParseRes = False
        self.allowBackup = bool(allowBackup)
        self.resetUrl = urlList[1:]
        self.resetCnt = len(self.resetUrl)
        self.timeout = 8
        self.headers = {
            "cache-control": "no-cache",
            "expires": "0",
            "pragma": "no-cache",
        }
        self.cookies = {}
        self.SetCurlOpt(False, False, "", [])
