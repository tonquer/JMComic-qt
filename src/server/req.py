import base64
import hashlib
import ipaddress
import json
import re
import struct
import time

from config import config
from config.global_config import GlobalConfig
from config.setting import Setting
from qt_owner import QtOwner
from tools.log import Log
from tools.str import Str
from tools.tool import ToolUtil
import platform
import urllib.parse
import urllib.request
from curl_cffi import CurlOpt, CurlHttpVersion


class ServerReq(object):
    SPACE_PIC = set()  # 优先使用CDN，如果出现空白图片则回源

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
        # self.isUseHttps = bool(Setting.IsUseHttps.value)
        self.proxyUrl = ""
        self.proxy = {"http": None, "https": None}
        self.extend = {}
        self.cookies = {}
        self.curl_opt = {}
        self.isApi = False
        self.isImg = False
        self.isRegister = False
        self.isH3 = False
        self.isCdnIp = False
        self.isDohIp = False
        self.isReset = False
        host = ToolUtil.GetUrlHost(self.url)
        if "https://" + host in GlobalConfig.Url2List.value :
            self.isApi = True
            self.timeout = Setting.ApiTimeOut.GetIndexV()

        if "https://" + host in GlobalConfig.PicUrlList.value or host in GlobalConfig.ImgAutoUrl.value:
            self.isImg = True
            self.timeout = Setting.ImgTimeOut.GetIndexV()

        if "https://" + host in GlobalConfig.UrlList.value or "https://" + host == GlobalConfig.Url.value:
            self.isRegister = True

        # if Setting.ProxySelectIndex.value == 5:
        #     host = ToolUtil.GetUrlHost(url)
        #     if host in GlobalConfig.Url2List.value:
        #         self.proxyUrl = config.ProxyApiDomain
        #     elif host == GlobalConfig.Url.value:
        #         self.proxyUrl = config.ProxyApiDomain
        #     elif host in GlobalConfig.PicUrlList.value:
        #         self.proxyUrl = config.ProxyImgDomain
        self.SetIndex(Setting.ProxySelectIndex.value, Setting.ProxyImgSelectIndex.value)
        self.SetProxy(Setting.IsHttpProxy.value, Setting.HttpProxy.value, Setting.Sock5Proxy.value)
            
        self.now = int(time.time())
        self.headers = self.GetHeader(url, method)
        from qt_owner import QtOwner
        self.userName = QtOwner().user.userName
        if self.isApi and QtOwner().user.token :
            ## 图片不设置该值，否则cf-cache-status返回BYPASS
            self.headers["authorization"] = "Bearer " + QtOwner().user.token

        # self.cookies = dict(QtOwner().cookie)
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
        elif self.isRegister and not self.proxyUrl and GlobalConfig.IsCdnIndex(apiIndex):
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
        if not (self.isApi or self.isImg or self.isRegister or self.proxyUrl):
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
            self.curl_opt[CurlOpt.CONNECTTIMEOUT] = self.timeout # 建立连接超时：5 秒
            self.curl_opt[CurlOpt.LOW_SPEED_LIMIT] = 1 # 最低速度阈值：1 byte/s
            self.curl_opt[CurlOpt.LOW_SPEED_TIME] = 5 # 持续时间阈值：5 秒
        host = self.GetTargetHost()
        isEch = isEch and (self.isImg or self.isApi or self.isRegister or self.isOtherCloudFlare) and not self.proxyUrl
        # allUrls = GlobalConfig.DohUrlList.value[:]
        # allUrls.extend(GlobalConfig.NoHttp3Url.value[:])
        # allUrls.append(Setting.DohAddress.value)
        # for ignoreUrl in allUrls:
        #     if host in ignoreUrl:
        #         isEch = False
        #         break
        if isEch and echConfig:
            self.curl_opt[CurlOpt.ECH] = f"ecl:{echConfig}"
        if dnsIpList:
            ipStr = self.FormatResolveIps(dnsIpList)

            if ipStr:
                if self.isDohIp:
                    resolveMap = {host: ipStr}
                    if not self.proxyUrl:
                        extraHosts = []
                        if self.isRegister:
                            extraHosts.extend(GlobalConfig.UrlList.value)
                            if GlobalConfig.Url.value not in GlobalConfig.UrlList.value:
                                extraHosts.append(GlobalConfig.Url.value)
                        elif self.isApi:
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
                    if self.isRegister:
                        for v in GlobalConfig.UrlList.value:
                            host2 =  ToolUtil.GetUrlHost(v)
                            self.curl_opt[CurlOpt.RESOLVE].append(f"{host2}:443:{ipStr}")
                        if GlobalConfig.Url.value not in GlobalConfig.UrlList.value:
                            v = GlobalConfig.Url.value
                            host2 =  ToolUtil.GetUrlHost(v)
                            self.curl_opt[CurlOpt.RESOLVE].append(f"{host2}:443:{ipStr}")

                    elif self.isApi:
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
        elif not self.isCdnIp and Setting.EnableDoh.value and (self.isApi or self.isImg or self.isRegister or self.proxyUrl):
            dohIps = self.GetDohIpList()
            self.SetCurlOpt(self.isH3, Setting.EnableEch.value, QtOwner().echConfig, dohIps, isDohIp=bool(dohIps))

        return True
        # host = ToolUtil.GetUrlHost(self.url)
        # if host in self.resetUrlHost:
        #     index = self.resetUrlHost.index(host)
        #     if index >= len(self.resetUrlHost)-1:
        #         return False
        #     newHost = self.resetUrlHost[index+1]
        #     host = ToolUtil.GetUrlHost(self.url)
        #     self.url = self.url.replace(host, newHost)
        #     Log.Info("request 404 switch:{}->{}".format(host, newHost))
        #     return True
        # else:
        #     newUrl = self.resetUrl[0]
        #     host = ToolUtil.GetUrlHost(self.url)
        #     self.url = self.url.replace(host, newHost)
        #     Log.Info("request 404 switch:{}->{}".format(host, newHost))
        #     return True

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
        if isinstance(self, (LoginReq2, RegisterReq, RegisterVerifyMailReq, ResetPasswordReq)):
            params = {}
        else:
            params = self._MaskParams(params)
        return "{}, ech:{}, url:{}, ip:{}, proxy:{}, method:{}, headers:{}, params:{}".format(
            self.__class__.__name__, ech, safeUrl, self.ipList, proxy, self.method, headers, params
        )

    def __str__(self):
        return self.GetPri()

    def GetHeader(self, _url: str, method: str) -> dict:
        param = "{}{}".format(self.now, "18comicAPP")
        token = hashlib.md5(param.encode("utf-8")).hexdigest()
        # if Setting.UerAgent.value:
        #     ua = Setting.UerAgent.value
        # else:
        #     ua = "Mozilla/5.0 (Linux; Android 7.1.2; DT1901A Build/N2G47O; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/86.0.4240.198 Mobile Safari/537.36"

        header = {
            "tokenparam": "{},{}".format(self.now, GlobalConfig.HeaderVer.value),
            "token": token,
            # "user-agent": ua,
            "accept-encoding": "gzip",
            "version": config.UpdateVersion,
        }
        if method == "POST":
            header["Content-Type"] = "application/x-www-form-urlencoded"
        return header

    def GetHeader2(self, _url: str, method: str) -> dict:
        param = "{}{}".format(self.now, "18comicAPPContent")
        token = hashlib.md5(param.encode("utf-8")).hexdigest()

        header = {
            "tokenparam": "{},{}".format(self.now, GlobalConfig.HeaderVer.value),
            "token": token,
            "user-agent": "Mozilla/5.0 (Linux; Android 7.1.2; DT1901A Build/N2G47O; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/86.0.4240.198 Mobile Safari/537.36",
            "accept-encoding": "gzip",
        }
        if method == "POST":
            header["Content-Type"] = "application/x-www-form-urlencoded"
        return header

    def GetWebHeader2(self) -> dict:
        return \
        {
            # "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
            # "Upgrade-Insecure-Requests": "1",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/114.0.0.0 Safari/537.36 Edg/114.0.1823.43"
        }

    def GetWebHeader(self) -> dict:
        header = {
        # 'authority': '18comic.org',
          "accept":"text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7",
          "accept-encoding":"gzip, deflate, br",
           # "cookie": 'ipcountry=CN; ipm5=6846bee8bfbb7323e83d0f32c635eae9',
          "accept-language":"zh-CN,zh;q=0.9",
           # "content-type": "application/x-www-form-urlencoded",
           "upgrade-insecure-requests":"1",
            # 'sec-ch-ua':'"Not.A/Brand";v="8", "Chromium";v="114", "Microsoft Edge";v="114"',
            # 'sec-ch-ua-mobile': '?0',
            # 'sec-ch-ua-platform': '"Windows"',
            # 'sec-fetch-dest': 'document',
            # 'sec-fetch-mode': 'navigate',
            # 'sec-fetch-site': 'none',
            # 'sec-fetch-user': '?1',
            'user-agent': "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/114.0.0.0 Safari/537.36 Edg/114.0.1823.43"
        }
        if self.method.lower() == "post" or self.method.lower() == "post2":
            header["content-type"] = "application/x-www-form-urlencoded"
        return header

    def GetWebError(self, text):
        if not text:
            return ""
        if isinstance(text, bytes):
            text = text.decode("utf-8", errors="ignore")
        if "Edge IP Restricted" in text:
            return "Edge IP Restricted"
        elif "Just a moment..." in text:
            return Str.GetStr(Str.NeedGoogle)
        elif "Sorry, you have been blocked" in text:
            return "Sorry, you have been blocked"
        else:
            return text

    def ParseData(self, data) -> str:
        # param = "{}{}".format(self.now, "18comicAPPContent")
        # key = hashlib.md5(param.encode("utf-8")).hexdigest()
        # aes = AES.new(key.encode("utf-8"), AES.MODE_ECB)
        # byteData = base64.b64decode(data.encode("utf-8"))
        # result = aes.decrypt(byteData)
        # unpad = lambda s: s[0:-s[-1]]
        # result2 = unpad(result)
        # newData = result2.decode()
        # return newData
        from jmcomic import JmCryptoTool
        return JmCryptoTool.decode_resp_data(data, ts=self.now)


# 检查更新
class CheckUpdateReq(ServerReq):
    def __init__(self, url2List, isPre=False):
        method = "GET"
        data = dict()
        data["version"] = config.RealVersion
        data["platform"] = platform.platform()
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


# 检查更新
class CheckUpdateInfoReq(ServerReq):
    def __init__(self, url2List, newVersion):
        method = "GET"
        data = dict()
        data["version"] = config.RealVersion
        data["platform"] = platform.platform()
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


# 检查更新配置
class CheckUpdateConfigReq(ServerReq):
    def __init__(self, url2List):
        method = "GET"
        data = dict()
        data["version"] = config.RealVersion
        data["platform"] = platform.platform()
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


# 下载图片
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
        # if Setting.UerAgent.value:
        #     ua = Setting.UerAgent.value
        # else:
        #     ua = "Mozilla/5.0 (Linux; Android 7.1.2; DT1901A Build/N2G47O; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/86.0.4240.198 Mobile Safari/537.36"

        # self.headers["Accept-Encoding"] ="None"
        # self.headers["user-agent"] = ua


# 注册前，需要获取cookie
class LoginCheck301Req(ServerReq):
    def __init__(self):
        method = "Get2"
        url = GlobalConfig.Url.value
        super(self.__class__, self).__init__(url, {}, method)
        self.headers = self.GetWebHeader()


class LoginPreReq(ServerReq):
    def __init__(self):
        method = "Get2"
        url = GlobalConfig.Url.value + "/login"
        super(self.__class__, self).__init__(url, {}, method)
        self.headers = self.GetWebHeader()


# 登陆
# class LoginReq(ServerReq):
#     def __init__(self, userId, passwd):
#         method = "POST"
#         url = GlobalConfig.Url.value + "/login"
#
#         header = self.GetHeader(url, method)
#         data = dict()
#         data["username"] = userId
#         data["password"] = passwd
#         data["submit_login"] = ""
#         super(self.__class__, self).__init__(url, header, ToolUtil.DictToUrl(data), method)


# 登陆
class LoginReq2(ServerReq):
    def __init__(self, userId, passwd):
        method = "POST"
        url = GlobalConfig.GetApiUrl() + "/login"
        data = dict()
        data["username"] = userId
        data["password"] = passwd
        super(self.__class__, self).__init__(url, ToolUtil.DictToUrl(data), method)
        if "authorization" in self.headers:
            # self.headers["authorization"] = ""
            self.headers.pop("authorization")


# 注册
class RegisterReq(ServerReq):
    def __init__(self, userId, email, passwd, passwd2, sex="Male",  ver=""):
        # [Male, Female]

        method = "POST2"
        url = GlobalConfig.Url.value + "/signup"
        data = dict()
        data["username"] = userId
        data["password"] = passwd
        data["email"] = email
        # data["uicode"] = ""
        data["verification"] = ver
        data["password_confirm"] = passwd2
        data["gender"] = sex
        data["age"] = "on"
        data["terms"] = "on"
        data["submit_signup"] = ""
        super(self.__class__, self).__init__(url, ToolUtil.DictToUrl(data), method)
        self.headers = self.GetWebHeader()
        self.headers["referer"] = url

# 重新获取注册验证
class RegisterVerifyMailReq(ServerReq):
    def __init__(self, user, password):
        method = "POST2"
        url = GlobalConfig.Url.value + "/confirm"

        data = dict()
        data["username"] = user
        data["password"] = password
        data["submit_confirm"] = "發送EMAIL"
        super(self.__class__, self).__init__(url, ToolUtil.DictToUrl(data), method)
        self.headers = self.GetWebHeader()
        self.headers["referer"] = url


# 重置密码
class ResetPasswordReq(ServerReq):
    def __init__(self, email):
        method = "POST2"
        url = GlobalConfig.Url.value + "/lost"

        data = dict()
        data["email"] = email
        data["submit_lost"] = "恢復密碼"
        super(self.__class__, self).__init__(url, ToolUtil.DictToUrl(data), method)
        self.headers = self.GetWebHeader()
        self.headers["referer"] = url


# 验证码图片
class GetCaptchaReq(ServerReq):
    def __init__(self):
        method = "Get2"
        url = GlobalConfig.Url.value + "/captcha"

        data = dict()
        super(self.__class__, self).__init__(url, ToolUtil.DictToUrl(data), method)
        self.headers = self.GetWebHeader()
        self.headers['Referer'] = GlobalConfig.Url.value + "/signup"


# 账号验证
class VerifyMailReq(ServerReq):
    def __init__(self, url):
        method = "GET2"
        host = ToolUtil.GetUrlHost(url)
        url = url.replace("\r", "").replace("\n", "").replace(" ", "").replace(host, ToolUtil.GetUrlHost(GlobalConfig.Url.value))

        super(self.__class__, self).__init__(url, {}, method)
        self.headers = self.GetWebHeader()

# 获得UserInfo
# class GetUserInfoReq(ServerReq):
#     def __init__(self):
#         method = "GET"
#         url = GlobalConfig.Url.value + "/user"
#
#         header = self.GetHeader(url, method)
#         data = dict()
#         super(self.__class__, self).__init__(url, header, data, method)


# 本子信息
# class GetBookInfoReq(ServerReq):
#     def __init__(self, bookId):
#         self.bookId = bookId
#         url = GlobalConfig.Url.value + "/album/{}".format(bookId)
#         method = "GET"
#         super(self.__class__, self).__init__(url, self.GetHeader(url, method), {}, method)


# 本子信息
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


# 获得scramble_id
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


# 章节信息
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


# 本子信息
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


# 获取一个章节的图片地址
# class GetBookImgUrl(ServerReq):
#     def __init__(self, bookId, epsId):
#         from tools.book import BookMgr
#         book = BookMgr().GetBook(bookId)
#         epsInfo = book.pageInfo.epsInfo.get(epsId)
#         url = GlobalConfig.Url.value + epsInfo.epsUrl
#         method = "Get"
#         self.bookId = bookId
#         self.epsId = epsId
#         super(self.__class__, self).__init__(url, self.GetHeader(url, method), {}, method)


# 搜索请求
# class GetSearchReq(ServerReq):
#     def __init__(self, search, page=1, mainCategory="", subCategory="", sort="mr", sortDay="a"):
#         # sort []&t=t&o=tf
#
#         # 所有，今日，本周，本月
#         # t= [a, t, w, m]
#
#         # 最新，最多点击，最多图片, 最多爱心
#         # o = [mr, mv, mp, tf]
#
#         # 其他漫画，another
#         # 同人志, doujin, [汉化：chinese, 日语：japanese， CG:CG, cosplay:cosplay]
#         # 韩漫  hanman
#         # 美漫  meiman
#         # 短片 short, [汉化：chinese, 日语：japanese]
#         # 单本 single, [汉化：chinese, 日语：japanese]
#
#         data = {"search_query": search}
#
#         if page > 1:
#             data['page'] = str(page)
#         if sortDay:
#             data['t'] = sortDay
#         if sort:
#             data["o"] = sort
#         url = GlobalConfig.Url.value + "/search/photos"
#         if mainCategory:
#             url += "/" + mainCategory
#             if subCategory:
#                 url += "/sub/" + subCategory
#
#         param = ToolUtil.DictToUrl(data)
#         if param:
#             url += "/?" + param
#         method = "GET"
#         super(self.__class__, self).__init__(url, self.GetHeader(url, method),
#                                              {}, method)


# 搜索请求
class GetSearchReq2(ServerReq):
    def __init__(self, search, sort="mr", page=1, search_type=None, y=None, m=None):

        # 最新，最多点击，最多图片, 最多爱心
        # o = [mr, mv, mp, tf]
        # search_type=[site, work, author, tag, character]
        # y=年份
        # m=月份
        # lang = TW, CN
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


# 分類请求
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


# 分類搜索请求
class GetSearchCategoryReq2(ServerReq):
    def __init__(self, category="0", page=1, sort="mr"):
        # sort []&t=t&o=tf

        # 最新，总排行，月排行，周排行， 日排行，最多图片, 最多爱心
        # o = [mr, mv, mv_m, mv_w, mv_t, mp, tf]

        # 最新, 同人, 单本, 短篇， 其他，韩漫， 美漫， CosPlay， 3D
        # category = ["0", "doujin", "single", "short", "another", "hanman", "meiman", "doujin_cosplay", "3D"]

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


# 获得首页
# class GetIndexInfoReq(ServerReq):
#     def __init__(self):
#         url = GlobalConfig.Url.value
#         method = "GET"
#         super(self.__class__, self).__init__(url, self.GetHeader(url, method),
#                                              {}, method)


# 获得首页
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


# 获得最近更新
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


# 获得收藏
class GetFavoritesReq2(ServerReq):
    def __init__(self, page=1, sort="mr", fid=""):
        # 收藏时间, 更新时间
        # o = [mr, mp]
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


# 添加收藏文件夹
class AddFavoritesFoldReq2(ServerReq):
    def __init__(self, name=""):
        url = GlobalConfig.GetApiUrl() + "/favorite_folder"
        method = "POST"
        data = dict()
        data["folder_name"] = name
        data["type"] = "add"
        super(self.__class__, self).__init__(url, ToolUtil.DictToUrl(data), method)


# 删除收藏文件夹
class DelFavoritesFoldReq2(ServerReq):
    def __init__(self, fid=""):
        url = GlobalConfig.GetApiUrl() + "/favorite_folder"
        method = "POST"
        data = dict()
        data["folder_id"] = fid
        data["type"] = "del"
        super(self.__class__, self).__init__(url, ToolUtil.DictToUrl(data), method)

# 移动收藏文件夹
class MoveFavoritesFoldReq2(ServerReq):
    def __init__(self, bookId="", fid=""):
        url = GlobalConfig.GetApiUrl() + "/favorite_folder"
        method = "POST"
        data = dict()
        data["folder_id"] = fid
        data["type"] = "move"
        data["aid"] = bookId
        super(self.__class__, self).__init__(url, ToolUtil.DictToUrl(data), method)


# 添加收藏
class AddAndDelFavoritesReq2(ServerReq):
    def __init__(self, bookId=""):
        url = GlobalConfig.GetApiUrl() + "/favorite"
        method = "POST"
        data = dict()
        data["aid"] = bookId
        super(self.__class__, self).__init__(url, ToolUtil.DictToUrl(data), method)


# 获得收藏
# class GetFavoritesReq(ServerReq):
#     def __init__(self, page=1, sort="mr"):
#         # 收藏时间, 更新时间
#         # o = [mr, mp]
#         data = dict()
#         data["o"] = sort
#         if page > 1:
#             data['page'] = str(page)
#         param = ToolUtil.DictToUrl(data)
#         url = GlobalConfig.Url.value + "/user/" + config.LoginUserName + "/favorite/albums/?" + param
#         method = "GET"
#
#         super(self.__class__, self).__init__(url, self.GetHeader(url, method),
#                                              {}, method)


# 添加收藏
# class AddFavoritesReq(ServerReq):
#     def __init__(self, bookId=""):
#         url = GlobalConfig.Url.value + "/ajax/favorite_album"
#         method = "POST"
#         header = self.GetHeader(url, method)
#         data = dict()
#         data["album_id"] = bookId
#         data["fid"] = 0
#
#         header["origin"] = GlobalConfig.Url.value
#         header["referer"] = GlobalConfig.Url.value + "/album/{}/".format(bookId)
#         super(self.__class__, self).__init__(url, header,
#                                              ToolUtil.DictToUrl(data), method)


# 删除收藏
# class DelFavoritesReq(ServerReq):
#     def __init__(self, bookId=""):
#         url = GlobalConfig.Url.value + "/ajax/remove_album_playlist"
#         method = "POST"
#         header = self.GetHeader(url, method)
#         data = dict()
#         data["video_id"] = bookId
#         data["list"] = "favorites"
#         super(self.__class__, self).__init__(url, header,
#                                              ToolUtil.DictToUrl(data), method)


# 获得评论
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


# 获得评论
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


# 发送评论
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


# 获取观看记录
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


# Jcoin购买
class GetBuyComicsReq2(ServerReq):
    def __init__(self, bookId=""):
        url = GlobalConfig.GetApiUrl() + "/coin_buy_comics"
        method = "POST"
        data = dict()
        data["id"] = bookId
        super(self.__class__, self).__init__(url, ToolUtil.DictToUrl(data), method)

# 获取周推荐分类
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


# 获取每周连载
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

# 获取周推荐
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


# 获取深夜食堂
class GetBlogsReq2(ServerReq):
    def __init__(self, blog_type="dinner", search_query="", page=1):
        url = GlobalConfig.GetApiUrl() + "/blogs?"
        method = "GET"
        data = dict()
        data["blog_type"] = blog_type
        data["page"] = page
        data["search_query"] = search_query
        url = url + ToolUtil.DictToUrl(data)
        super(self.__class__, self).__init__(url, {}, method)


# 获取深夜食堂
class GetBlogInfoReq2(ServerReq):
    def __init__(self, id):
        url = GlobalConfig.GetApiUrl() + "/blog?"
        method = "GET"
        data = dict()
        data["id"] = id
        url = url + ToolUtil.DictToUrl(data)
        super(self.__class__, self).__init__(url, {}, method)


# 获取深夜食堂
class GetBlogForumReq2(ServerReq):
    def __init__(self, bid, page=1, mode="blog"):
        url = GlobalConfig.GetApiUrl() + "/forum?"
        method = "GET"
        data = dict()
        data["bid"] = bid
        data["page"] = page
        data["mode"] = mode
        url = url + ToolUtil.DictToUrl(data)
        super(self.__class__, self).__init__(url, {}, method)

# 获取签到信息
class GetDailyReq2(ServerReq):
    def __init__(self, user_id):
        url = GlobalConfig.GetApiUrl() + "/daily?user_id=" + user_id
        method = "GET"
        super(self.__class__, self).__init__(url, {}, method)


# 签到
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

#
class RandomRecommendReq2(ServerReq):
    def __init__(self):
        url = GlobalConfig.GetApiUrl() + "/random_recommend?"
        method = "GET"
        data = dict()
        data["lang"] = self.GetLang()
        url = url + ToolUtil.DictToUrl(data)
        super(self.__class__, self).__init__(url, ToolUtil.DictToUrl(data), method)

#
class GetHotTagsReq2(ServerReq):
    def __init__(self):
        url = GlobalConfig.GetApiUrl() + "/hot_tags?"
        method = "GET"
        data = dict()
        data["lang"] = self.GetLang()
        url = url + ToolUtil.DictToUrl(data)
        super(self.__class__, self).__init__(url, ToolUtil.DictToUrl(data), method)



# 查看评论
# class LookCommentReq(ServerReq):
#     def __init__(self, bookId="", page=1):
#         data = dict()
#         if bookId:
#             # 漫画评论
#             url = GlobalConfig.Url.value + "/ajax/album_pagination"
#             data["video_id"] = bookId
#         else:
#             # 全部评论
#             url = GlobalConfig.Url.value + "/ajax/forum_more"
#         method = "POST"
#         header = self.GetHeader(url, method)
#
#         data["page"] = page
#         super(self.__class__, self).__init__(url, header, ToolUtil.DictToUrl(data), method)


# 回复评论
# class ReplySubCommentReq(ServerReq):
#     def __init__(self, replyId="", comment=""):
#         url = GlobalConfig.Url.value + "/ajax/forum_more"
#         method = "POST"
#         header = self.GetHeader(url, method)
#         data = dict()
#         data["comment_id"] = replyId
#         data["comment"] = comment
#         data["forum_subject"] = 1
#         data["originator"] = ""
#         data["is_reply"] = 1
#         data["video_id"] = 0
#         super(self.__class__, self).__init__(url, header, ToolUtil.DictToUrl(data), method)

# Doh域名解析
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


# Doh域名解析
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
        # self.resetUrl = ["https://parse.jpacg.cc/jmserve", "https://parse2.jpacg.cc/jmserve"]
        # self.resetCnt = 3

# 测试Ping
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


# 测试Ping
class SpeedTestPing2Req(ServerReq):
    def __init__(self, url):
        # url = url + "/cdn-cgi/trace"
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
        # "/media/photos/295840/00001.jpg"
        # "/media/photos/295840/00002.jpg",
        "/media/photos/292840/00002.webp",
        # "/media/photos/295840/00004.jpg",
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


class GetJmServerReq(ServerReq):
    def __init__(self):
        url = GlobalConfig.JMServerUrl.value
        method = "GET"
        super(self.__class__, self).__init__(url, {}, method)
        self.resetUrl = ["https://parse.jpacg.cc/jmserve", "https://parse2.jpacg.cc/jmserve"]
        self.resetCnt = 3
        self.timeout = 5


# 通过cf优选ip
class GetCfDnsReq(ServerReq):
    def __init__(self, domain):
        domain = ToolUtil.GetUrlHost(domain)
        url = "https://macapi1.com/app/picacomic/dns/resolve?domain={}".format(domain)
        method = "Get"
        self.domain = domain
        super(self.__class__, self).__init__(url, {}, method)


# Doh域名解析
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

# 获取proxyip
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

# 获取bestcf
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
