

class User:
    def __init__(self) -> None:
        super().__init__()
        self.uid = ""
        self.isLogin = False
        self.userName = ""
        self.title = ""
        self.level = ""
        self.exp = ""
        self.nex_exp = ""
        self.favorites = 0
        self.canFavorites = 0
        self.coin = 0
        self.gender = ""
        self.email = ""
        self.photo = ""
        self.sessionId = ""
        self.adFree = False
        self.adFreeBefore = ""
        self.invitationQrcode = ""
        self.badges = []
        self.userAttr = {}
        self.cookie = {}
        self.jwttoken = ""
        self.favoriteTags = []
        self.unreadNotifications = {}

    @property
    def token(self):
        return self.jwttoken

    def GetLevelInt(self):
        raw = str(self.level or "").strip()
        if not raw:
            return None
        if raw.upper().startswith("LV"):
            raw = raw[2:].strip()
        try:
            return int(raw)
        except Exception:
            return None

    def SetFavoriteTags(self, tags):
        from tools.jm_parser import JmParser
        self.favoriteTags = JmParser.NormalizeFavoriteTags(tags)
        return self.favoriteTags

    def GetFavoriteTagNames(self):
        return [item["tag"] for item in self.favoriteTags if item.get("tag")]

    def HasFavoriteTag(self, tag: str) -> bool:
        target = str(tag or "").strip()
        if not target:
            return False
        return any(item.get("tag") == target for item in self.favoriteTags)

    def AddFavoriteTagsCache(self, tags):
        existing = {item["tag"] for item in self.favoriteTags if item.get("tag")}
        if isinstance(tags, str):
            items = [t.strip() for t in tags.split(",") if t.strip()]
        else:
            items = [str(t or "").strip() for t in (tags or []) if str(t or "").strip()]
        for t in items:
            if t not in existing:
                self.favoriteTags.append({"tag": t, "updated_at": ""})
                existing.add(t)

    def RemoveFavoriteTagsCache(self, tags):
        if isinstance(tags, str):
            removeSet = {t.strip() for t in tags.split(",") if t.strip()}
        else:
            removeSet = {str(t or "").strip() for t in (tags or []) if str(t or "").strip()}
        if not removeSet:
            return
        self.favoriteTags = [item for item in self.favoriteTags if item.get("tag") not in removeSet]

    def SetUnreadNotifications(self, unread):
        from tools.jm_parser import JmParser
        if isinstance(unread, dict):
            normalized = dict(unread)
            normalized["total"] = JmParser.GetNotificationUnreadTotal(normalized)
            self.unreadNotifications = normalized
        else:
            self.unreadNotifications = {"total": max(0, JmParser._SafeInt(unread, 0))}
        return self.unreadNotifications

    def GetUnreadNotificationCount(self) -> int:
        from tools.jm_parser import JmParser
        return JmParser.GetNotificationUnreadTotal(self.unreadNotifications)

    def Logout(self):
        # 只清理内存里的登录态，不动本地已下载的漫画和阅读记录
        self.isLogin = False
        self.uid = ""
        self.userName = ""
        self.title = ""
        self.level = ""
        self.exp = ""
        self.nex_exp = ""
        self.favorites = 0
        self.canFavorites = 0
        self.coin = 0
        self.gender = ""
        self.email = ""
        self.photo = ""
        self.sessionId = ""
        self.adFree = False
        self.adFreeBefore = ""
        self.invitationQrcode = ""
        self.badges = []
        self.userAttr = {}
        self.cookie = {}
        self.jwttoken = ""
        self.favoriteTags = []
        self.unreadNotifications = {}
        return

    @property
    def imgUrl(self):
        if self.uid:
            return "/media/users/{}.jpg".format(self.uid)
        return ""

    @property
    def name(self):
        return self.userName

    # @property
    # def title(self):
    #     return self.userAttr.get("稱號", "")
    #
    # @property
    # def level(self):
    #     return self.userAttr.get("等級", "")
    #
    # @property
    # def canFavorites(self):
    #     return int(self.userAttr.get("可收藏數", 0))
    #
    # @property
    # def medalNum(self):
    #     return int(self.userAttr.get("勳章", 0))
    #
    # @property
    # def coin(self):
    #     return int(self.userAttr.get("JCoins", 0))