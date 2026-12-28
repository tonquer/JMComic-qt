import os.path
import time
from contextlib import closing

from config.setting import Setting
from server.state_db import AsyncSqliteDb
from tools.book import BookInfo
from tools.langconv import ToZhHans
from tools.log import Log


_SQL_UPSERT_FAVORITE = (
    "INSERT INTO favorite(bookId, author, title, coverUrl, category, tagList, description, tick, max_eps_num, last_uptick) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
    "ON CONFLICT(bookId) DO UPDATE SET "
    "author=?, title=?, coverUrl=?, category=?, tagList=?, description=?, "
    "max_eps_num=CASE WHEN excluded.max_eps_num > 0 THEN excluded.max_eps_num ELSE favorite.max_eps_num END, "
    "last_uptick=CASE WHEN excluded.last_uptick > 0 THEN excluded.last_uptick ELSE favorite.last_uptick END"
)


def _SplitCsv(raw):
    if not raw:
        return []
    return [x.strip() for x in str(raw).split(",") if x.strip()]


def _SnapshotBook(book, tick=None):
    assert isinstance(book, BookInfo)
    now = int(time.time()) if tick is None else int(tick)
    bookId = str(book.baseInfo.bookId)
    authorRaw = book.baseInfo.author or (",".join(book.baseInfo.authorList) if getattr(book.baseInfo, "authorList", None) else "")
    author = ToZhHans(authorRaw)
    title = ToZhHans(book.baseInfo.title or "")
    coverUrl = str(book.baseInfo.coverUrl or "")
    category = ToZhHans(",".join(book.baseInfo.category or []))
    tagList = ToZhHans(",".join(book.baseInfo.tagList or []))
    des = ToZhHans(getattr(book.pageInfo, "des", "") or "")
    maxEps = int(getattr(book, "epsCount", 0) or 0)
    try:
        upTick = int(book.baseInfo.addTime or 0)
    except (TypeError, ValueError):
        upTick = 0
    return (
        bookId, author, title, coverUrl, category, tagList, des, now, maxEps, upTick,
        author, title, coverUrl, category, tagList, des,
    )


def _RowToBook(row):
    info = BookInfo()
    bookId = str(row[0] or "")
    info.baseInfo.bookId = bookId
    info.baseInfo.author = row[1] or ""
    info.baseInfo.authorList = _SplitCsv(row[1])
    info.baseInfo.title = row[2] or ""
    info.baseInfo.coverUrl = row[3] or ""
    info.baseInfo.category = _SplitCsv(row[4])
    info.baseInfo.tagList = _SplitCsv(row[5])
    info.pageInfo.des = row[6] or ""
    info.localMaxEps = int(row[8] or 0)
    info.baseInfo.addTime = int(row[9] or 0)
    return info


class LocalFavoriteDb(AsyncSqliteDb):
    def __init__(self, dbPath=None):
        if dbPath is None:
            dbPath = os.path.join(Setting.GetStatePath(), "favorite.db")
        AsyncSqliteDb.__init__(self, dbPath)

    def _InitSchema(self, conn):
        conn.execute(
            """
            create table if not exists favorite(
            bookId varchar primary key,
            author varchar,
            title varchar,
            coverUrl varchar,
            category varchar,
            tagList varchar,
            description varchar,
            tick int DEFAULT 0,
            max_eps_num int DEFAULT 0,
            last_uptick int DEFAULT 0
            )
            """
        )
        conn.execute(
            """
            create table if not exists favorite_fold(
            fid INTEGER primary key autoincrement,
            name varchar,
            tick int,
            UNIQUE(name)
            )
            """
        )
        conn.execute(
            """
            create table if not exists favorite_fid(
            fid int,
            bookId varchar
            )
            """
        )
        conn.execute("create index if not exists idx_favorite_fid_fid on favorite_fid(fid)")
        conn.execute("create index if not exists idx_favorite_fid_book on favorite_fid(bookId)")
        self._EnsureColumns(conn, "favorite", [
            ("max_eps_num", "ALTER TABLE favorite ADD COLUMN max_eps_num int DEFAULT 0"),
            ("last_uptick", "ALTER TABLE favorite ADD COLUMN last_uptick int DEFAULT 0"),
        ])

    @staticmethod
    def _EnsureColumns(conn, tableName, columns):
        existing = set()
        with closing(conn.execute(f"PRAGMA table_info('{tableName}')")) as cur:
            for row in cur:
                existing.add(str(row[1]).lower())
        for colName, sql in columns:
            if colName.lower() in existing:
                continue
            try:
                conn.execute(sql)
            except Exception as es:
                Log.Warn(es)

    @staticmethod
    def _LoadMetaImpl(conn):
        bookIds = set()
        with closing(conn.execute("SELECT bookId FROM favorite")) as cur:
            for row in cur:
                bookIds.add(str(row[0]))
        folders = {}
        with closing(conn.execute("SELECT fid, name FROM favorite_fold")) as cur:
            for row in cur:
                folders[int(row[0])] = row[1]
        fidBooks = {}
        with closing(conn.execute("SELECT fid, bookId FROM favorite_fid")) as cur:
            for row in cur:
                fidBooks.setdefault(int(row[0]), set()).add(str(row[1]))
        return bookIds, folders, fidBooks

    def LoadMeta(self):
        return self.RunSync(self._LoadMetaImpl)

    def LoadMetaAsync(self, callback, errorCallback=None):
        self.Submit(self._LoadMetaImpl, callback=callback, errorCallback=errorCallback)

    @staticmethod
    def _LoadAuthorSummaryImpl(conn):
        favoriteIds = set()
        authors = []
        with closing(conn.execute(
            "SELECT bookId, author, tick, last_uptick FROM favorite ORDER BY tick DESC"
        )) as cur:
            for row in cur:
                bid = str(row[0] or "")
                if bid:
                    favoriteIds.add(bid)
                authorRaw = row[1] or ""
                tick = int(row[2] or 0)
                upTick = int(row[3] or 0)
                for a in _SplitCsv(authorRaw):
                    authors.append((a, max(tick, upTick), bid))
        return favoriteIds, authors

    def LoadAuthorSummary(self):
        return self.RunSync(self._LoadAuthorSummaryImpl)

    def LoadAuthorSummaryAsync(self, callback, errorCallback=None):
        self.Submit(self._LoadAuthorSummaryImpl, callback=callback, errorCallback=errorCallback)

    @staticmethod
    def _DelFavoritesImpl(conn, bookIds):
        if not bookIds:
            return True
        params = [(str(bid),) for bid in bookIds]
        with conn:
            conn.executemany("DELETE FROM favorite WHERE bookId=?", params)
            conn.executemany("DELETE FROM favorite_fid WHERE bookId=?", params)
        return True

    def DelFavoriteDB(self, bookId):
        self.RunSync(lambda conn: self._DelFavoritesImpl(conn, (str(bookId),)))

    def DelFavoriteDBAsync(self, bookId, callback=None):
        bid = str(bookId)
        self.Submit(lambda conn: self._DelFavoritesImpl(conn, (bid,)), callback=callback)

    def DelFavoritesBatch(self, bookIds):
        ids = tuple(str(b) for b in bookIds if b)
        if ids:
            self.RunSync(lambda conn: self._DelFavoritesImpl(conn, ids))

    def DelFavoritesBatchAsync(self, bookIds, callback=None):
        ids = tuple(str(b) for b in bookIds if b)
        if not ids:
            return
        self.Submit(lambda conn: self._DelFavoritesImpl(conn, ids), callback=callback)

    @staticmethod
    def _AddBooksImpl(conn, rows):
        if not rows:
            return True
        with conn:
            conn.executemany(_SQL_UPSERT_FAVORITE, rows)
        return True

    def AddBookToDB(self, book):
        row = _SnapshotBook(book)
        self.RunSync(lambda conn: self._AddBooksImpl(conn, (row,)))

    def AddBookToDBAsync(self, book, callback=None):
        row = _SnapshotBook(book)
        self.Submit(lambda conn: self._AddBooksImpl(conn, (row,)), callback=callback)

    def AddBooksBatch(self, books):
        now = int(time.time())
        rows = tuple(_SnapshotBook(b, tick=now) for b in books)
        if rows:
            self.RunSync(lambda conn: self._AddBooksImpl(conn, rows))

    def AddBooksBatchAsync(self, books, callback=None):
        now = int(time.time())
        rows = tuple(_SnapshotBook(b, tick=now) for b in books)
        if not rows:
            return
        self.Submit(lambda conn: self._AddBooksImpl(conn, rows), callback=callback)

    @staticmethod
    def _AddFavoriteFidImpl(conn, name, fid, tick):
        try:
            with conn:
                if fid is not None:
                    conn.execute("INSERT INTO favorite_fold(fid, name, tick) VALUES (?, ?, ?)", (int(fid), str(name), int(tick)))
                else:
                    conn.execute("INSERT INTO favorite_fold(name, tick) VALUES (?, ?)", (str(name), int(tick)))
            return True
        except Exception as es:
            Log.Warn(es)
            return False

    def AddFavoriteFid(self, name, fid=None):
        return self.RunSync(lambda conn: self._AddFavoriteFidImpl(conn, name, fid, int(time.time())))

    def AddFavoriteFidAsync(self, name, fid=None, callback=None):
        tick = int(time.time())
        self.Submit(lambda conn: self._AddFavoriteFidImpl(conn, name, fid, tick), callback=callback)

    @staticmethod
    def _DelFavoriteFidImpl(conn, fid):
        with conn:
            conn.execute("DELETE FROM favorite_fold WHERE fid=?", (int(fid),))
            conn.execute("DELETE FROM favorite_fid WHERE fid=?", (int(fid),))
        return True

    def DelFavoriteFid(self, fid):
        return self.RunSync(lambda conn: self._DelFavoriteFidImpl(conn, fid))

    def DelFavoriteFidAsync(self, fid, callback=None):
        self.Submit(lambda conn: self._DelFavoriteFidImpl(conn, fid), callback=callback)

    @staticmethod
    def _DelBookFavoriteFidImpl(conn, bookId):
        with conn:
            conn.execute("DELETE FROM favorite_fid WHERE bookId=?", (str(bookId),))
        return True

    def DelBookFavoriteFid(self, book_id):
        return self.RunSync(lambda conn: self._DelBookFavoriteFidImpl(conn, book_id))

    def AddBookFavoriteFid(self, bookId, fid):
        def _op(conn):
            with conn:
                conn.execute("DELETE FROM favorite_fid WHERE bookId=?", (str(bookId),))
                if int(fid) != 0:
                    conn.execute("INSERT INTO favorite_fid(fid, bookId) VALUES (?, ?)", (int(fid), str(bookId)))
            return True
        return self.RunSync(_op)

    @staticmethod
    def _UpdateBooksFavoriteFidImpl(conn, bookIds, fids):
        validFids = [int(f) for f in fids if int(f) != 0]
        with conn:
            conn.executemany("DELETE FROM favorite_fid WHERE bookId=?", [(str(b),) for b in bookIds])
            if validFids:
                pairs = [(fid, str(b)) for b in bookIds for fid in validFids]
                conn.executemany("INSERT INTO favorite_fid(fid, bookId) VALUES (?, ?)", pairs)
        return True

    def UpdateBookFavoriteFid(self, bookId, fids):
        return self.RunSync(lambda conn: self._UpdateBooksFavoriteFidImpl(conn, (str(bookId),), list(fids)))

    def UpdateBooksFavoriteFidAsync(self, bookIds, fids, callback=None):
        ids = tuple(str(b) for b in bookIds if b)
        validFids = tuple(int(f) for f in fids if int(f) != 0)
        if not ids:
            return
        self.Submit(lambda conn: self._UpdateBooksFavoriteFidImpl(conn, ids, validFids), callback=callback)

    @staticmethod
    def _UpdateBookEpsNumImpl(conn, bookId, epsNum, updateTick):
        with conn:
            conn.execute(
                "UPDATE favorite SET max_eps_num=?, last_uptick=? WHERE bookId=?",
                (int(epsNum or 0), int(updateTick or 0), str(bookId)),
            )
        return True

    def UpdateBookEpsNum(self, bookId, epsNum, updateTick):
        return self.RunSync(lambda conn: self._UpdateBookEpsNumImpl(conn, bookId, epsNum, updateTick))

    def UpdateBookEpsNumAsync(self, bookId, epsNum, updateTick, callback=None):
        self.Submit(lambda conn: self._UpdateBookEpsNumImpl(conn, bookId, epsNum, updateTick), callback=callback)

    @staticmethod
    def _UpdateBookInfoImpl(conn, params):
        with conn:
            conn.execute(
                "UPDATE favorite SET description=?, title=?, coverUrl=?, author=?, tagList=? WHERE bookId=?",
                params,
            )
        return True

    def _MakeUpdateBookInfoParams(self, book):
        tagStr = ToZhHans(",".join(book.baseInfo.tagList or []))
        author = ToZhHans(",".join(book.baseInfo.authorList or []) if getattr(book.baseInfo, "authorList", None) else (book.baseInfo.author or ""))
        coverUrl = str(book.baseInfo.coverUrl or "")
        des = ToZhHans(getattr(book.pageInfo, "des", "") or "")
        title = ToZhHans(book.baseInfo.title or "")
        return (des, title, coverUrl, author, tagStr, str(book.baseInfo.bookId))

    def UpdateBookInfo(self, book):
        params = self._MakeUpdateBookInfoParams(book)
        return self.RunSync(lambda conn: self._UpdateBookInfoImpl(conn, params))

    def UpdateBookInfoAsync(self, book, callback=None):
        params = self._MakeUpdateBookInfoParams(book)
        self.Submit(lambda conn: self._UpdateBookInfoImpl(conn, params), callback=callback)

    @staticmethod
    def _LoadFoldImpl(conn):
        data = {}
        with closing(conn.execute("SELECT fid, name FROM favorite_fold")) as cur:
            for row in cur:
                data[int(row[0])] = row[1]
        return data

    def LoadFold(self):
        return self.RunSync(self._LoadFoldImpl)

    @staticmethod
    def _LoadBookFoldImpl(conn):
        data = {}
        with closing(conn.execute("SELECT fid, bookId FROM favorite_fid")) as cur:
            for row in cur:
                data.setdefault(int(row[0]), set()).add(str(row[1]))
        return data

    def LoadBookFold(self):
        return self.RunSync(self._LoadBookFoldImpl)

    @staticmethod
    def _BuildSearchWhere(fid, searchText):
        clauses = ["1=1"]
        params = []
        if fid and int(fid) != 0:
            clauses.append("bookId IN (SELECT bookId FROM favorite_fid WHERE fid=?)")
            params.append(int(fid))
        if searchText:
            likeVal = f"%{ToZhHans(searchText)}%"
            clauses.append(
                "(book.title LIKE ? OR book.author LIKE ? OR book.description LIKE ? "
                "OR book.tagList LIKE ? OR book.bookId LIKE ? OR book.category LIKE ?)"
            )
            params.extend([likeVal] * 6)
        return " AND ".join(clauses), params

    @staticmethod
    def _BuildOrderBy(sortKey, sortId):
        if sortKey == 0:
            if sortId == 0:
                return "ORDER BY book.last_uptick DESC, book.tick DESC, book.bookId ASC"
            return "ORDER BY book.last_uptick ASC, book.tick ASC, book.bookId ASC"
        if sortKey == 1:
            if sortId == 0:
                return "ORDER BY book.tick DESC, book.bookId ASC"
            return "ORDER BY book.tick ASC, book.bookId ASC"
        return "ORDER BY book.tick DESC, book.bookId ASC"

    @classmethod
    def _SearchFavoriteImpl(cls, conn, page, sortKey=0, sortId=0, fid=0, searchText="", pageSize=20):
        whereSql, params = cls._BuildSearchWhere(fid, searchText)
        orderSql = cls._BuildOrderBy(sortKey, sortId)
        sql = (
            "SELECT bookId, author, title, coverUrl, category, tagList, description, tick, max_eps_num, last_uptick "
            f"FROM favorite AS book WHERE {whereSql} {orderSql}"
        )
        queryParams = list(params)
        if page > 0:
            sql += " LIMIT ?, ?"
            queryParams.extend([(int(page) - 1) * int(pageSize), int(pageSize)])
        data = {}
        with closing(conn.execute(sql, queryParams)) as cur:
            for row in cur:
                info = _RowToBook(row)
                data[info.baseInfo.bookId] = info
        return data

    @classmethod
    def _SearchFavoritePageImpl(cls, conn, page, sortKey=0, sortId=0, fid=0, searchText="", pageSize=20):
        whereSql, params = cls._BuildSearchWhere(fid, searchText)
        with closing(conn.execute(f"SELECT COUNT(*) FROM favorite AS book WHERE {whereSql}", params)) as cur:
            row = cur.fetchone()
            total = int(row[0]) if row else 0
        books = cls._SearchFavoriteImpl(conn, page, sortKey, sortId, fid, searchText, pageSize=pageSize)
        return total, books

    def SearchFavorite(self, page, sortKey=0, sortId=0, fid=0, searchText=""):
        return self.RunSync(lambda conn: self._SearchFavoriteImpl(conn, page, sortKey, sortId, fid, searchText))

    def SearchFavoriteAsync(self, page, sortKey=0, sortId=0, fid=0, searchText="", callback=None, errorCallback=None):
        self.Submit(
            lambda conn: self._SearchFavoriteImpl(conn, page, sortKey, sortId, fid, searchText),
            callback=callback,
            errorCallback=errorCallback,
        )

    def SearchFavoritePageAsync(self, page, sortKey=0, sortId=0, fid=0, searchText="", pageSize=20, callback=None, errorCallback=None):
        self.Submit(
            lambda conn: self._SearchFavoritePageImpl(conn, page, sortKey, sortId, fid, searchText, pageSize=pageSize),
            callback=callback,
            errorCallback=errorCallback,
        )
