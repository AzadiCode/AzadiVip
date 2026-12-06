# -*- coding: utf-8 -*-
# ═══ 03-core-storage ═══
# لایه‌ی ذخیره‌سازی: یک رابط واحد (MongoCol / MemCol) ⇒ منطق برنامه فقط یک مسیر کد دارد.
# بدون MONGODB_URI یا در صورت خطا، حالت حافظه فعال می‌شود (فقط توسعه/تست).
#
# مجموعه‌ها (collections):
#   users · consents · validations · requests · signals · signal_versions
#   participations (دفترکل) · daily_books · invoices · exceptions · audit · settings · referral_earnings


class DuplicateError(Exception):
    """درج رکوردی که با یک ایندکس یکتا تداخل دارد."""


# ── حالت حافظه ─────────────────────────────────────────────────────────
class MemCol:
    def __init__(self, name: str, lock: threading.RLock):
        self.name, self._lock = name, lock
        self._rows: list = []
        self._unique: list = []

    def ensure_index(self, fields, unique: bool = False) -> str:
        if unique:
            self._unique.append(tuple(fields if isinstance(fields, (list, tuple)) else [fields]))
        return "ok"

    @staticmethod
    def _match(doc: dict, flt: dict) -> bool:
        for k, cond in (flt or {}).items():
            val = doc.get(k)
            if isinstance(cond, dict) and any(str(x).startswith("$") for x in cond):
                for op, arg in cond.items():
                    if op == "$in" and val not in arg: return False
                    if op == "$nin" and val in arg: return False
                    if op == "$ne" and val == arg: return False
                    if op == "$lt" and not (val is not None and val < arg): return False
                    if op == "$lte" and not (val is not None and val <= arg): return False
                    if op == "$gt" and not (val is not None and val > arg): return False
                    if op == "$gte" and not (val is not None and val >= arg): return False
                    if op == "$exists" and ((k in doc) != bool(arg)): return False
            elif val != cond:
                return False
        return True

    def insert(self, doc: dict):
        with self._lock:
            for fields in self._unique:
                key = tuple(doc.get(f) for f in fields)
                if any(tuple(r.get(f) for f in fields) == key for r in self._rows):
                    raise DuplicateError(f"{self.name}:{fields}")
            self._rows.append(copy.deepcopy(doc))

    def get(self, flt: dict, sort=None) -> Optional[dict]:
        rows = self.find(flt, sort=sort, limit=1)
        return rows[0] if rows else None

    def find(self, flt: dict = None, sort=None, limit: int = 0, skip: int = 0) -> list:
        with self._lock:
            rows = [r for r in self._rows if self._match(r, flt)]
            for field, direction in reversed(_norm_sort(sort)):
                rows.sort(key=lambda r: (r.get(field) is None, r.get(field)), reverse=(direction < 0))
            if skip:
                rows = rows[skip:]
            if limit:
                rows = rows[:limit]
            return copy.deepcopy(rows)

    def count(self, flt: dict = None) -> int:
        with self._lock:
            return sum(1 for r in self._rows if self._match(r, flt))

    def update(self, flt: dict, set: dict = None, inc: dict = None, push: dict = None, many: bool = False) -> int:
        with self._lock:
            n = 0
            for r in self._rows:
                if self._match(r, flt):
                    _apply(r, set, inc, push)
                    n += 1
                    if not many:
                        break
            return n

    def find_and_update(self, flt: dict, set: dict = None, inc: dict = None, push: dict = None) -> Optional[dict]:
        with self._lock:
            for r in self._rows:
                if self._match(r, flt):
                    _apply(r, set, inc, push)
                    return copy.deepcopy(r)
            return None

    def upsert(self, flt: dict, set: dict):
        with self._lock:
            if not self.update(flt, set=set):
                self._rows.append(copy.deepcopy({**flt, **set}))


def _apply(row: dict, set, inc, push):
    for k, v in (set or {}).items():
        row[k] = copy.deepcopy(v)
    for k, v in (inc or {}).items():
        row[k] = (row.get(k) or 0) + v
    for k, v in (push or {}).items():
        row.setdefault(k, []).append(copy.deepcopy(v))


def _norm_sort(sort) -> list:
    if not sort:
        return []
    if isinstance(sort, tuple):
        return [sort]
    return list(sort)


# ── حالت Mongo ─────────────────────────────────────────────────────────
class MongoCol:
    def __init__(self, col):
        self._c = col

    def ensure_index(self, fields, unique: bool = False) -> str:
        """
        ساخت ایندکس بدون کرش‌کردن ربات (سازگار با دیتابیس قدیمی):
          ok       → ساخته شد (یا از قبل بود)
          repaired → ایندکس قدیمی با مشخصات متفاوت حذف و دوباره ساخته شد
          degraded → روی داده‌ی قدیمی رکورد تکراری هست؛ ایندکس «غیریکتا» ساخته شد (هیچ داده‌ای حذف نمی‌شود)
          failed   → ساخته نشد (فقط لاگ می‌شود)
        """
        fields = list(fields if isinstance(fields, (list, tuple)) else [fields])
        keys = [(f, ASCENDING) for f in fields]
        name = self._c.name
        try:
            self._c.create_index(keys, unique=unique)
            return "ok"
        except Exception as e:
            code = getattr(e, "code", None)
            if code in (85, 86):          # IndexOptionsConflict / IndexKeySpecsConflict
                try:
                    for iname, info in self._c.index_information().items():
                        if iname != "_id_" and [tuple(k) for k in info.get("key", [])] == keys:
                            self._c.drop_index(iname)
                    self._c.create_index(keys, unique=unique)
                    log.warning(f"[db] ایندکس قدیمی {name}{fields} با مشخصات جدید جایگزین شد")
                    return "repaired"
                except Exception as e2:
                    e, code = e2, getattr(e2, "code", None)
            if unique and (code == 11000 or "E11000" in str(e) or "duplicate key" in str(e).lower()):
                try:
                    self._c.create_index(keys, unique=False)
                except Exception:
                    pass
                log.error(f"[db] داده‌ی قدیمی {name}{fields} رکورد تکراری دارد؛ ایندکس یکتا ساخته نشد "
                          f"(ایندکس معمولی ساخته شد، هیچ داده‌ای حذف نشد). {str(e)[:200]}")
                return "degraded"
            log.error(f"[db] ساخت ایندکس {name}{fields} ناموفق بود: {str(e)[:300]}")
            return "failed"

    def insert(self, doc: dict):
        try:
            self._c.insert_one(copy.deepcopy(doc))
        except DuplicateKeyError as e:
            raise DuplicateError(str(e))

    def get(self, flt: dict, sort=None) -> Optional[dict]:
        rows = self.find(flt, sort=sort, limit=1)
        return rows[0] if rows else None

    def find(self, flt: dict = None, sort=None, limit: int = 0, skip: int = 0) -> list:
        cur = self._c.find(flt or {}, {"_id": 0})
        if sort:
            cur = cur.sort(_norm_sort(sort))
        if skip:
            cur = cur.skip(skip)
        if limit:
            cur = cur.limit(limit)
        return list(cur)

    def count(self, flt: dict = None) -> int:
        return self._c.count_documents(flt or {})

    def _ops(self, set, inc, push) -> dict:
        ops = {}
        if set: ops["$set"] = set
        if inc: ops["$inc"] = inc
        if push: ops["$push"] = push
        return ops

    def update(self, flt: dict, set: dict = None, inc: dict = None, push: dict = None, many: bool = False) -> int:
        ops = self._ops(set, inc, push)
        if not ops:
            return 0
        r = (self._c.update_many if many else self._c.update_one)(flt, ops)
        return r.matched_count

    def find_and_update(self, flt: dict, set: dict = None, inc: dict = None, push: dict = None) -> Optional[dict]:
        from pymongo import ReturnDocument
        return self._c.find_one_and_update(
            flt, self._ops(set, inc, push), projection={"_id": 0}, return_document=ReturnDocument.AFTER)

    def upsert(self, flt: dict, set: dict):
        self._c.update_one(flt, {"$set": set}, upsert=True)


# ── Storage ────────────────────────────────────────────────────────────
class Storage:
    NAMES = ("users", "consents", "validations", "requests", "signals", "signal_versions",
             "participations", "daily_books", "invoices", "exceptions", "audit", "settings",
             "referral_earnings", "media_assets")

    def __init__(self):
        self.is_memory = True
        self._lock = threading.RLock()
        db = None
        self.db_name = None
        self.degraded = []                     # ایندکس‌های یکتایی که به‌خاطر داده‌ی قدیمی غیریکتا ساخته شدند
        if MONGODB_URI and MongoClient:
            try:
                client = MongoClient(MONGODB_URI, serverSelectionTimeoutMS=10000)
                client.admin.command("ping")
                db_name = os.environ.get("MONGODB_DB", "").strip()
                db = client[db_name] if db_name else client.get_default_database(default="goldpass")
                self.db_name = db.name
                self.is_memory = False
                log.info(f"MongoDB متصل شد — دیتابیس: «{db.name}»")
            except Exception as e:
                log.error(f"MongoDB در دسترس نیست ({type(e).__name__}: {str(e)[:200]}) — حالت حافظه. "
                          f"آدرس/پسورد (کاراکترهای خاص باید URL-encode شوند) و Network Access/IP Whitelist را بررسی کنید.")
                db = None
        else:
            log.warning("MONGODB_URI تنظیم نشده — حالت حافظه (داده‌ها با ری‌استارت پاک می‌شوند)")
        for n in self.NAMES:
            setattr(self, n, MongoCol(db[n]) if db is not None else MemCol(n, self._lock))
        if db is not None:
            self._diagnose(client, db)
            self._backfill_keys()              # اول کلیدهای خالی داده‌ی قدیمی پر می‌شود، بعد ایندکس یکتا
        self._indexes()

    # ── تشخیص و مهاجرت داده‌ی قدیمی ──────────────────────────────────────
    def _diagnose(self, client, db):
        """گزارش تعداد رکوردها؛ اگر دیتابیس انتخاب‌شده خالی است ولی دیتابیس دیگری داده دارد هشدار می‌دهد."""
        try:
            nu = db["users"].estimated_document_count()
            log.info(f"[db] users={nu} participations={db['participations'].estimated_document_count()} "
                     f"signals={db['signals'].estimated_document_count()}")
            if nu == 0:
                others = []
                for name in client.list_database_names():
                    if name in ("admin", "local", "config", db.name):
                        continue
                    if client[name]["users"].estimated_document_count() > 0:
                        others.append(name)
                if others:
                    log.warning(f"[db] دیتابیس «{db.name}» خالی است ولی دیتابیس‌های {others} کاربر دارند. "
                                f"اگر داده‌ی قدیمی آن‌جاست، نام دیتابیس را در MONGODB_URI (بعد از / و قبل از ?) "
                                f"یا در متغیر MONGODB_DB بگذارید.")
        except Exception as e:
            log.info(f"[db] تشخیص اولیه انجام نشد: {str(e)[:120]}")

    def _fill_missing(self, col: str, field: str, maker, flt_extra: dict = None):
        """برای رکوردهایی که کلید یکتا ندارند مقدار می‌سازد (فقط پر می‌کند؛ چیزی حذف یا بازنویسی نمی‌شود)."""
        c = getattr(self, col)._c
        flt = {"$or": [{field: {"$exists": False}}, {field: None}, {field: ""}]}
        if flt_extra:
            flt = {"$and": [flt, flt_extra]}
        n = 0
        for d in c.find(flt):
            val = maker(d)
            if val is not None:
                c.update_one({"_id": d["_id"]}, {"$set": {field: val}})
                n += 1
        if n:
            log.warning(f"[db-migrate] {col}.{field}: {n} رکورد قدیمی کامل شد")

    def _backfill_keys(self):
        try:
            # users: uid رشته‌ای (مثلاً "123") → عدد؛ نام‌های قدیمی کلید → uid
            u = self.users._c
            for d in u.find({"uid": {"$type": "string"}}):
                raw = str(d["uid"]).strip()
                if raw.lstrip("-").isdigit():
                    u.update_one({"_id": d["_id"]}, {"$set": {"uid": int(raw)}})
            def _uid(d):
                for k in ("user_id", "id", "telegram_id", "tg_id", "chat_id"):
                    v = d.get(k)
                    if v is not None and str(v).lstrip("-").isdigit():
                        return int(v)
            self._fill_missing("users", "uid", _uid)
            # شناسه‌های یکتا
            self._fill_missing("validations", "vid", lambda d: new_id("V"))
            self._fill_missing("requests", "rid", lambda d: new_id("R"))
            self._fill_missing("exceptions", "eid", lambda d: new_id("E"))
            self._fill_missing("referral_earnings", "eid", lambda d: new_id("R"))
            self._fill_missing("participations", "pid", lambda d: new_id("P", 10))
            self._fill_missing("consents", "version", lambda d: "legacy")
            self._fill_missing("invoices", "invoice_id",
                               lambda d: (f"INV-{str(d['day']).replace('-', '')}-{d['uid']}"
                                          if d.get("day") and d.get("uid") is not None else new_id("INV")))
            # شماره‌ی ردیف دفترکل: ردیف‌های بدون seq بعد از بیشینه‌ی موجود، به ترتیب زمان کلیک
            pc = self.participations._c
            top = pc.find_one({"seq": {"$type": "number"}}, sort=[("seq", -1)])
            nxt = (top["seq"] if top else 0) + 1
            for d in list(pc.find({"$or": [{"seq": {"$exists": False}}, {"seq": None}]}).sort("clicked_at", 1)):
                pc.update_one({"_id": d["_id"]}, {"$set": {"seq": nxt}})
                nxt += 1
        except Exception as e:
            log.error(f"[db-migrate] پر کردن کلیدهای قدیمی ناموفق بود (ادامه می‌دهیم): {type(e).__name__}: {str(e)[:200]}")

    def _ix(self, col: str, fields, unique: bool = False):
        status = getattr(self, col).ensure_index(fields, unique=unique)
        if status == "degraded":
            self.degraded.append((col, fields))

    def retry_degraded(self):
        """بعد از مهاجرت کامل دوباره تلاش می‌کند ایندکس‌های یکتا ساخته شوند."""
        pending, self.degraded = self.degraded, []
        for col, fields in pending:
            try:
                c = getattr(self, col)._c
                keys = [(f, ASCENDING) for f in (fields if isinstance(fields, (list, tuple)) else [fields])]
                for iname, info in c.index_information().items():
                    if iname != "_id_" and [tuple(k) for k in info.get("key", [])] == keys and not info.get("unique"):
                        c.drop_index(iname)
            except Exception:
                pass
            self._ix(col, fields, unique=True)

    def _indexes(self):
        ix = self._ix
        ix("users", "uid", True)
        ix("consents", ["uid", "version"], True)
        ix("validations", "vid", True)
        ix("validations", "uid")
        ix("requests", "rid", True)
        ix("signals", "sid", True)
        ix("signal_versions", ["sid", "version"], True)
        ix("participations", "pid", True)
        ix("participations", ["uid", "signal_id"], True)   # ضدکلیک تکراری
        ix("participations", "seq", True)
        ix("participations", "day")
        ix("daily_books", "day", True)
        ix("invoices", "invoice_id", True)
        ix("invoices", ["uid", "day"], True)               # ضد صدور دوباره
        ix("exceptions", "eid", True)
        ix("audit", "at")
        ix("referral_earnings", "eid", True)
        ix("referral_earnings", "invoice_id", True)        # هر صورت‌حساب فقط یک سهم معرف
        ix("referral_earnings", "referrer")
        ix("media_assets", "key", True)

    @property
    def lock(self):
        return self._lock


storage = Storage()
