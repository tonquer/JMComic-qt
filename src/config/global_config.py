import urllib.parse

from config.setting import Setting
from tools.log import Log
from tools.singleton import Singleton


class GlobalItem(object):
    def __init__(self, default):
        self.value = list(default) if isinstance(default, list) else default
        self.def_value = list(default) if isinstance(default, list) else default

    def is_same(self):
        return self.value == self.def_value

    def set_value(self, value):
        if isinstance(self.def_value, int):
            self.value = int(value)
        elif isinstance(self.def_value, list):
            if isinstance(value, str):
                self.value = [v.strip() for v in value.split(",") if v.strip()] if value.strip() else []
            else:
                self.value = list(value)
        else:
            self.value = value


class GlobalConfig:
    Ver = GlobalItem(92)
    VerTime = GlobalItem("2026-10-7")

    # web url
    WebDnsList = GlobalItem([])
    JmFbUrl = GlobalItem("https://jmcomicog.net")

    # mobile url

    # Url2 = GlobalItem("https://www.jmapinode.biz")
    # PicUrl2 = GlobalItem("https://cdn-msp.jmapinodeudzn.net")
    Url2List = GlobalItem(["https://www.cdnbtd.cc",
                           "https://www.cdnutc.cc",
                           "https://www.cdngwc.net",
                           "https://www.cdngwc.club"])

    ProxyApiDomain2 = GlobalItem("jm2-api.jpacg.cc")
    ProxyImgDomain2 = GlobalItem("jm2-img.jpacg.cc")

    PicUrlList = GlobalItem(
        [
            "https://cdn-msp.jmapiproxy1.cc",
            "https://cdn-msp.jmapiproxy3.cc",
            "https://cdn-msp.jmapinodeudzn.net",
            "https://cdn-msp.jmdanjonproxy.xyz",
        ])

    ImgAutoUrl = GlobalItem([
        "cdn-msp2.jmapiproxy1.cc",
        "cdn-msp2.jmapiproxy3.cc",
        "cdn-msp2.jmapinodeudzn.net",
        "cdn-msp3.jmapinodeudzn.net",
        "cdn-msp3.jmapiproxy1.cc",
        "cdn-msp3.jmapiproxy3.cc",
    ])

    # ApiAutoUrl = GlobalItem([
    #     "www.cdn-mspjmapiproxy.xyz",
    # ])

    CdnApiUrl = GlobalItem("https://www.cdngwc.net")
    CdnImgUrl = GlobalItem("https://cdn-msp.jmapiproxy3.cc")
    ProxyApiUrl = GlobalItem("https://www.cdngwc.net")
    ProxyImgUrl = GlobalItem("https://cdn-msp.jmapiproxy3.cc")
    HeaderVer = GlobalItem("2.1.17")
    JMServerUrl = GlobalItem("https://rup4a04-c02.tos-cn-hongkong.bytepluses.com/newsvr-2025.txt")
    JMServerUrlList = GlobalItem([
        "https://rup4a04-c02.tos-cn-hongkong.bytepluses.com/newsvr-2025.txt",
        "https://rup4a04-c01.tos-ap-southeast-1.bytepluses.com/newsvr-2025.txt",
        "https://rup4a04-c03.tos-cn-beijing.bytepluses.com.cn/newsvr-2025.txt",
    ])

    # 非CF域名
    # NoHttp3Url = GlobalItem([
    #     "rup4a04-c01.tos-ap-southeast-1.bytepluses.com",
    #     "jpacg.cc",
    # ])

    DohUrlList = GlobalItem(["https://parse.jpacg.cc/parse",
                             "https://doh.pub/dns-query",
                             "https://parse2.jpacg.cc/parse",
                             "https://parse3.jpacg.cc/parse",
                             "https://dot.pub/dns-query"])

    EchDomain = GlobalItem("cloudflare-ech.com")

    # 其他cloudflare域名，启用ech和ip分流
    OtherCloudflareDomain = GlobalItem([
        "raw3.jpacg.cc",
        "app3.jpacg.cc",
        "check.jpacg.cc",
        "parse3.jpacg.cc",
        "macapi1.com"])

    ProxyIpList = GlobalItem([
"158.180.231.216",
"163.47.42.64",
"43.170.8.95",
"150.136.219.11",
"159.89.91.17",
"165.232.51.34",
"172.174.11.248",
"198.199.84.192",
"43.153.105.7",
"43.170.25.96",
"103.7.138.56",
"107.151.188.57",
"107.172.32.207",
"129.213.150.222",
"147.75.230.33",
"192.9.250.241",
"47.251.95.178",
"152.70.232.72",
"95.216.46.85",
"159.203.34.9",
"107.172.145.153",
"46.224.21.216",
"91.99.20.251",
"159.60.146.82",
"204.168.238.95",
"62.238.51.190",
])
    BestCfIpList = GlobalItem([
"104.18.40.104",
"172.64.229.155",
"198.41.208.26",
"172.66.2.153",  # CF 电信优选
"8.35.211.230",  # CF 电信优选
"172.66.0.115",  # CF 电信优选
"188.164.248.227", # CF 电信优选
"104.26.10.124",  # CF 联通优选
"172.67.73.123",  # CF 联通优选
"104.26.11.206",  # CF 联通优选
"104.26.1.248",  # CF 联通优选
"104.17.189.152",  # CF 移动优选
"104.17.173.109",  # CF 移动优选
"91.193.58.106",  # CF 移动优选
"104.17.61.57",  # CF 移动优选
"2606:4700:0:f920:12e9:bef7:bd1b:bf3",
"2606:4700:0:77:ba66:ef50:489c:299d",
"2606:4700:0:a0:6574:f93:6c28:17c5",
"2606:4700::2d:a321:64d3",
"2606:4700:0:a0:a55f:f7f9:5a17:8b8e",
"2606:4700:0:e0:9996:e26c:4b53:e69a",
"2606:4700:0:a0:65dc:517c:ad49:a2fd",
"2606:4700:0:f920:12c2:bb61:198a:ca56",
"2606:4700:0:e0:c653:a255:83dc:d0c"])

    def __init__(self):
        pass

    @staticmethod
    def GetApiUrl():
        return GlobalConfig.GetApiUrl2(Setting.ProxySelectIndex.value)

    @staticmethod
    def IsCdnIndex(index):
        return index == 5

    @staticmethod
    def IsProxyUrlIndex(index):
        return index == 6

    @staticmethod
    def GetApiUrl2(index):
        if GlobalConfig.IsCdnIndex(index):
            return GlobalConfig.CdnApiUrl.value
        elif GlobalConfig.IsProxyUrlIndex(index):
            return GlobalConfig.ProxyApiUrl.value
        urls = GlobalConfig.Url2List.value
        if not urls:
            return GlobalConfig.CdnApiUrl.value
        if index < 1 or index > len(urls):
            return urls[0]
        return urls[index - 1]

    @staticmethod
    def GetJmServerUrls():
        urls = []
        candidates = [GlobalConfig.JMServerUrl.value]
        if isinstance(GlobalConfig.JMServerUrlList.value, list):
            candidates.extend(GlobalConfig.JMServerUrlList.value)
        for u in candidates:
            u = str(u).strip() if u else ""
            if u and u not in urls:
                urls.append(u)
        if not urls:
            urls = GlobalConfig.JMServerUrlList.def_value[:]
        return urls

    @staticmethod
    def NormalizeApiUrl(url):
        if not url:
            return ""
        text = str(url).strip().rstrip("/")
        if not text:
            return ""
        if "://" not in text:
            text = "https://" + text.lstrip("/")
        parsed = urllib.parse.urlsplit(text)
        if not parsed.netloc:
            return ""
        scheme = (parsed.scheme or "https").lower()
        return f"{scheme}://{parsed.netloc.lower()}"

    @staticmethod
    def ExtractHostDiscoveryUrls(data):
        if not isinstance(data, dict):
            return []
        rawHosts = []
        serverList = data.get("Server")
        if isinstance(serverList, list) and serverList:
            rawHosts.extend(serverList)
        else:
            jm3List = data.get("jm3_Server")
            if isinstance(jm3List, list) and jm3List:
                for entry in jm3List:
                    if isinstance(entry, (list, tuple)) and entry:
                        rawHosts.append(entry[0])
                    elif isinstance(entry, str):
                        rawHosts.append(entry)
            else:
                settingList = data.get("Setting")
                if isinstance(settingList, list) and settingList:
                    rawHosts.extend(settingList)

        urls = []
        for item in rawHosts:
            normalized = GlobalConfig.NormalizeApiUrl(item)
            if normalized and normalized not in urls:
                urls.append(normalized)
        return urls

    @staticmethod
    def ApplyApiDomains(newUrls):
        normalized = []
        for url in newUrls or []:
            u = GlobalConfig.NormalizeApiUrl(url)
            if u and u not in normalized:
                normalized.append(u)
        if not normalized:
            return False
        GlobalConfig.Url2List.set_value(normalized)
        curCdn = GlobalConfig.NormalizeApiUrl(GlobalConfig.CdnApiUrl.value)
        if curCdn not in normalized:
            GlobalConfig.CdnApiUrl.set_value(normalized[0])
        curProxy = GlobalConfig.NormalizeApiUrl(GlobalConfig.ProxyApiUrl.value)
        if curProxy not in normalized:
            GlobalConfig.ProxyApiUrl.set_value(normalized[0])
        GlobalConfig.SaveSetting()
        return True

    @staticmethod
    def GetImgUrl():
        return GlobalConfig.GetImgUrl2(Setting.ProxyImgSelectIndex.value)

    @staticmethod
    def GetImgUrl2(index):
        if GlobalConfig.IsCdnIndex(index):
            return GlobalConfig.CdnImgUrl.value
        elif GlobalConfig.IsProxyUrlIndex(index):
            return GlobalConfig.ProxyImgUrl.value
        elif index >= 7:
            return GlobalConfig.PicUrlList.value[0]
        return GlobalConfig.PicUrlList.value[index-1]


    @staticmethod
    def LoadSetting():
        try:
            newKv = {}
            for k, v in dict(Setting.GlobalConfig.value).items():
                Log.Debug("load global setting, k={}, v={}".format(k, v))
                newKv[k] = v
            oldV = newKv.get("Ver", 0)
            if GlobalConfig.Ver.value > oldV:
                Log.Debug("can not load old config, ver:{}->{}".format(oldV, GlobalConfig.Ver.value))
            else:
                for k, v in newKv.items():
                    value = getattr(GlobalConfig, k, "")
                    if isinstance(value, GlobalItem):
                        value.set_value(v)
        except Exception as es:
            Log.Error(es)
        pass

    @staticmethod
    def SaveSetting():
        saveData = {}
        try:
            for name in dir(GlobalConfig):
                value = getattr(GlobalConfig, name)
                if isinstance(value, GlobalItem) and not value.is_same():
                    saveData[name] = value.value
            if saveData:
                saveData["Ver"] = GlobalConfig.Ver.value
            Setting.GlobalConfig.SetValue(saveData)
        except Exception as es:
            Log.Error(es)
        pass

    @staticmethod
    def SetSetting(k, v):
        value = getattr(GlobalConfig, k)
        if isinstance(value, GlobalItem):
            Log.Info("set setting, k:{}, v:{}".format(k, v))
            value.set_value(v)
            GlobalConfig.SaveSetting()

    # 下载配置文件
    @staticmethod
    def UpdateSetting(data):
        allKvs = {}
        for v in data.replace("\r", "").split("\n"):
            if not v or "=" not in v:
                continue
            k, v2 = v.split("=", 1)
            k = k.strip()
            v2 = v2.strip()
            if not k:
                continue
            allKvs[k] = v2
        try:
            ver = int(allKvs.get("Ver", 0))
        except (ValueError, TypeError):
            ver = 0
        if ver > GlobalConfig.Ver.value:
            Log.Info("update setting, {}".format(allKvs))
            for name, value in allKvs.items():
                item = getattr(GlobalConfig, name, None)
                if isinstance(item, GlobalItem):
                    item.set_value(value)
            GlobalConfig.SaveSetting()
            return True
        return False
