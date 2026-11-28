# -*- coding: utf-8 -*-
# ═══ 03-share-store ═══
# ذخیره‌سازی سیستم سهم از سود: حساب‌ها، سیگنال‌ها، علامت‌ها، دفتر دوره‌ها، صورتحساب‌ها، تنظیمات.
# روی Mongo یا (برای تست/پشتیبان) حافظه کار می‌کند؛ API هر دو یکی است.

import copy as _copy


class _MemCursor(list):
    pass


class _MemTable:
    """جدول حافظه‌ای کوچک با زیرمجموعه‌ای از API پای‌مانگو (فقط برابری و چند عملگر ساده)."""

    def __init__(self):
        self.rows = []
        self._lock = threading.RLock()

    @staticmethod
    def _cmp(val, cond):
        if isinstance(cond, dict):
            for op, ref in cond.items():
                if op == "$in" and val not in ref: return False
                if op == "$nin" and val in ref: return False
                if op == "$ne" and val == ref: return False
                if op == "$lt" and not (val is not None and val < ref): return False
                if op == "$lte" and not (val is not None and val <= ref): return False
                if op == "$gt" and not (val is not None and val > ref): return False
                if op == "$gte" and not (val is not None and val >= ref): return False
            return True
        return val == cond

    def _m(self, doc, flt):
        return all(self._cmp(doc.get(k), c) for k, c in (flt or {}).items())

    def insert_one(self, doc):
        with self._lock:
            self.rows.append(_copy.deepcopy(doc))

    def find_one(self, flt=None, proj=None):
        with self._lock:
            for r in self.rows:
                if self._m(r, flt):
                    return _copy.deepcopy(r)
        return None

    def find(self, flt=None, proj=None):
        with self._lock:
            return _MemCursor(_copy.deepcopy(r) for r in self.rows if self._m(r, flt))

    def update_one(self, flt, upd, upsert=False):
        with self._lock:
            for r in self.rows:
                if self._m(r, flt):
                    self._apply(r, upd)
                    return True
            if upsert:
                base = {k: v for k, v in (flt or {}).items() if not isinstance(v, dict)}
                self._apply(base, upd)
                self.rows.append(base)
                return True
        return False

    @staticmethod
    def _apply(doc, upd):
        for k, v in (upd.get("$set") or {}).items():
            doc[k] = _copy.deepcopy(v)
        for k, v in (upd.get("$inc") or {}).items():
            doc[k] = (doc.get(k) or 0) + v

    def delete_one(self, flt):
        with self._lock:
            for i, r in enumerate(self.rows):
                if self._m(r, flt):
                    del self.rows[i]
                    return True
        return False


def _deep_merge(base: dict, patch: dict) -> dict:
    out = _copy.deepcopy(base)
    for k, v in (patch or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = _copy.deepcopy(v)
    return out


class ShareStore:
    def __init__(self, st):
        self._st = st
        self._lock = threading.RLock()
        if st._is_memory:
            self.accounts = _MemTable()
            self.signals = _MemTable()
            self.marks = _MemTable()
            self.periods = _MemTable()
            self.invoices = _MemTable()
            self.verifications = _MemTable()
            self.referrals = _MemTable()
            self.login_requests = _MemTable()
        else:
            db = st._client.get_database()
            self.accounts = db["share_accounts"]
            self.signals = db["share_signals"]
            self.marks = db["share_marks"]
            self.periods = db["share_periods"]
            self.invoices = db["share_invoices"]
            self.verifications = db["share_verifications"]
            self.referrals = db["share_referrals"]
            self.login_requests = db["share_login_requests"]
            try:
                self.accounts.create_index("uid", unique=True)
                self.accounts.create_index("login")
                self.signals.create_index("id", unique=True)
                self.signals.create_index("day")
                self.marks.create_index([("uid", 1), ("signal_id", 1)], unique=True)
                self.periods.create_index([("uid", 1), ("period_key", 1)], unique=True)
                self.invoices.create_index("id", unique=True)
                self.invoices.create_index("uid")
                self.verifications.create_index([("uid", 1), ("day", 1)], unique=True)
                self.verifications.create_index("status")
                self.referrals.create_index("code")
                self.referrals.create_index([("referrer_uid", 1), ("invitee_uid", 1)], unique=True)
                self.login_requests.create_index("id", unique=True)
                self.login_requests.create_index([("uid", 1), ("status", 1)])
            except Exception as e:
                log.warning(f"share indexes: {e}")

    # ── helpers ──
    def _find(self, tbl, flt=None, sort=None, reverse=False, limit=0):
        if self._st._is_memory:
            rows = list(tbl.find(flt))
        else:
            rows = list(tbl.find(flt or {}, {"_id": 0}))
        if sort:
            rows.sort(key=lambda r: (r.get(sort) is None, r.get(sort)), reverse=reverse)
        return rows[:limit] if limit else rows

    def _one(self, tbl, flt):
        if self._st._is_memory:
            return tbl.find_one(flt)
        d = tbl.find_one(flt, {"_id": 0})
        return d

    def _set(self, tbl, flt, fields, upsert=False):
        if self._st._is_memory:
            return tbl.update_one(flt, {"$set": fields}, upsert=upsert)
        r = tbl.update_one(flt, {"$set": fields}, upsert=upsert)
        return bool(r.matched_count or r.upserted_id)

    # ── config ──
    def get_config(self) -> dict:
        if self._st._is_memory:
            saved = dict(self._st._meta.get("share_config") or {})
        else:
            saved = dict(self._st._meta.find_one({"_id": "share_config"}) or {})
            saved.pop("_id", None)
        return _deep_merge(SHARE_DEFAULTS, saved)

    def set_config(self, patch: dict) -> dict:
        allowed_top = set(SHARE_DEFAULTS.keys())
        clean = {k: v for k, v in (patch or {}).items() if k in allowed_top}
        # اعتبارسنجی نوع‌ها
        for k in ("sub_enabled", "share_enabled", "unmarked_counts_as_taken",
                  "price_tracker_enabled", "auto_tx_verify"):
            if k in clean: clean[k] = bool(clean[k])
        for k in ("tier_lock_days", "period_lock_days", "track_lock_days", "trial_days",
                  "loss_expire_days", "due_hours", "remind_hours", "mark_reminder_hour",
                  "open_signal_grace_hours", "access_days", "credit_start",
                  "credit_discount_threshold", "special_signal_min_credit", "video_keep_days",
                  "report_day", "report_hour", "price_tracker_interval_min"):
            if k in clean:
                try: clean[k] = int(clean[k])
                except Exception: clean.pop(k)
        for k in ("loss_pct_reduction", "min_pct", "min_invoice", "credit_discount_pct", "ref_discount_pct",
                  "ref_discount_cap"):
            if k in clean:
                try: clean[k] = max(0.0, float(clean[k]))
                except Exception: clean.pop(k)
        for k in ("credit_approve", "credit_reject", "credit_suspicious"):   # می‌توانند منفی باشند
            if k in clean:
                try: clean[k] = float(clean[k])
                except Exception: clean.pop(k)
        for k in ("verify_note", "wallet_address"):
            if k in clean:
                clean[k] = str(clean[k])[:500]
        if "tiers" in clean:
            tiers = {}
            for key, t in (clean["tiers"] or {}).items():
                if key not in SHARE_DEFAULTS["tiers"] or not isinstance(t, dict): continue
                tt = {}
                if "lot" in t:
                    try: tt["lot"] = max(0.001, float(t["lot"]))
                    except Exception: pass
                if "pct" in t:
                    try: tt["pct"] = min(100.0, max(0.0, float(t["pct"])))
                    except Exception: pass
                for tx in ("label", "range"):
                    if tx in t: tt[tx] = str(t[tx])[:40]
                tiers[key] = tt
            clean["tiers"] = tiers
        if "period_mult" in clean:
            pm = {}
            for key, v in (clean["period_mult"] or {}).items():
                if key in ("daily", "weekly"):
                    try: pm[key] = min(5.0, max(0.1, float(v)))
                    except Exception: pass
            clean["period_mult"] = pm
        if "contract_size" in clean:
            cs = {}
            for key, v in (clean["contract_size"] or {}).items():
                try: cs[str(key).upper()[:12]] = max(0.0001, float(v))
                except Exception: pass
            clean["contract_size"] = cs
        if "pay_info" in clean:
            clean["pay_info"] = str(clean["pay_info"])[:1500]
        cur = self.get_config()
        merged_saved = _deep_merge({k: cur[k] for k in clean}, clean)
        if self._st._is_memory:
            saved = dict(self._st._meta.get("share_config") or {})
            saved = _deep_merge(saved, merged_saved)
            self._st._meta["share_config"] = saved
        else:
            cur_saved = dict(self._st._meta.find_one({"_id": "share_config"}) or {})
            cur_saved.pop("_id", None)
            new_saved = _deep_merge(cur_saved, merged_saved)
            self._st._meta.update_one({"_id": "share_config"}, {"$set": new_saved}, upsert=True)
        return self.get_config()

    # ── accounts ──
    def get_account(self, uid: int):
        return self._one(self.accounts, {"uid": int(uid)})

    def save_account(self, uid: int, fields: dict, upsert=False):
        return self._set(self.accounts, {"uid": int(uid)}, fields, upsert=upsert)

    def create_account(self, doc: dict):
        self.accounts.insert_one(doc)

    def list_accounts(self, flt=None):
        return self._find(self.accounts, flt, sort="joined_at", reverse=True)

    def find_account_by_login(self, login: str):
        return self._one(self.accounts, {"login": login})

    # ── signals ──
    def next_signal_no(self) -> int:
        with self._lock:
            if self._st._is_memory:
                n = int(self._st._meta.get("signal_counter") or 0) + 1
                self._st._meta["signal_counter"] = n
                return n
            doc = self._st._meta.find_one_and_update(
                {"_id": "signal_counter"}, {"$inc": {"n": 1}}, upsert=True, return_document=True)
            return int(doc.get("n") or 1)

    def create_signal(self, doc: dict):
        self.signals.insert_one(doc)

    def get_signal(self, sid: str):
        return self._one(self.signals, {"id": sid})

    def update_signal(self, sid: str, fields: dict) -> bool:
        return self._set(self.signals, {"id": sid}, fields)

    def list_signals(self, flt=None, limit=0, reverse=True):
        return self._find(self.signals, flt, sort="created_at", reverse=reverse, limit=limit)

    # ── marks ──
    def set_mark(self, uid: int, sid: str, taken: bool):
        self._set(self.marks, {"uid": int(uid), "signal_id": sid},
                  {"uid": int(uid), "signal_id": sid, "taken": bool(taken),
                   "marked_at": now_ir().isoformat()}, upsert=True)

    def get_marks(self, uid: int) -> dict:
        return {m["signal_id"]: bool(m.get("taken")) for m in self._find(self.marks, {"uid": int(uid)})}

    def list_marks_for_signal(self, sid: str):
        return self._find(self.marks, {"signal_id": sid})

    # ── periods ledger ──
    def add_period(self, row: dict) -> bool:
        if self._st._is_memory and self.periods.find_one({"uid": row["uid"], "period_key": row["period_key"]}):
            return False
        try:
            self.periods.insert_one(row)
            return True
        except Exception as e:  # تکراری (idempotent)
            log.warning(f"period insert skipped: {e}")
            return False

    def list_periods(self, uid: int, limit: int = 30):
        return self._find(self.periods, {"uid": int(uid)}, sort="period_end", reverse=True, limit=limit)

    # ── invoices ──
    def create_invoice(self, doc: dict):
        self.invoices.insert_one(doc)

    def get_invoice(self, iid: str):
        return self._one(self.invoices, {"id": iid})

    def update_invoice(self, iid: str, fields: dict) -> bool:
        return self._set(self.invoices, {"id": iid}, fields)

    def list_invoices(self, flt=None, limit=0):
        return self._find(self.invoices, flt, sort="created_at", reverse=True, limit=limit)

    # ── verifications (فاز ۲: تأیید راستگویی) ──
    def upsert_verification(self, doc: dict):
        self._set(self.verifications, {"uid": doc["uid"], "day": doc["day"]}, doc, upsert=True)

    def get_verification(self, uid: int, day: str):
        return self._one(self.verifications, {"uid": int(uid), "day": day})

    def get_verification_by_id(self, vid: str):
        return self._one(self.verifications, {"id": vid})

    def update_verification(self, vid: str, fields: dict) -> bool:
        return self._set(self.verifications, {"id": vid}, fields)

    def list_verifications(self, flt=None, limit: int = 0):
        return self._find(self.verifications, flt, sort="created_at", reverse=True, limit=limit)

    def delete_verifications(self, flt):
        """حذف رکوردهای قدیمی/منقضی (نگهداری ویدیوها)."""
        if self._st._is_memory:
            with self._lock:
                self.verifications.rows = [r for r in self.verifications.rows if not self.verifications._m(r, flt)]
            return
        try:
            self.verifications.delete_many(flt)
        except Exception as e:
            log.warning(f"delete_verifications: {e}")

    # ── referrals (فاز ۳: رفرال) ──
    def insert_referral(self, doc: dict) -> bool:
        try:
            self.referrals.insert_one(doc)
            return True
        except Exception as e:
            log.warning(f"insert_referral: {e}")
            return False

    def find_referral(self, flt: dict):
        return self._one(self.referrals, flt)

    def list_referrals(self, flt=None, limit: int = 0):
        return self._find(self.referrals, flt, sort="created_at", reverse=True, limit=limit)

    def update_referral(self, flt: dict, fields: dict) -> bool:
        return self._set(self.referrals, flt, fields)

    # ── login requests (تغییر شماره‌ی حساب با تأیید ادمین) ──
    def insert_login_request(self, doc: dict):
        self.login_requests.insert_one(doc)

    def get_login_request(self, rid: str):
        return self._one(self.login_requests, {"id": rid})

    def update_login_request(self, rid: str, fields: dict) -> bool:
        return self._set(self.login_requests, {"id": rid}, fields)

    def list_login_requests(self, flt=None, limit: int = 0):
        return self._find(self.login_requests, flt, sort="created_at", reverse=True, limit=limit)

    # ── نشانگرهای meta (مثلاً گزارش ماهانه‌ی ارسال‌شده) ──
    def meta_get(self, key: str):
        if self._st._is_memory:
            return (self._st._meta.get(key) or {}).get("v") if isinstance(self._st._meta.get(key), dict) else self._st._meta.get(key)
        d = self._st._meta.find_one({"_id": key})
        return (d or {}).get("v") if d else None

    def meta_set(self, key: str, value):
        if self._st._is_memory:
            self._st._meta[key] = {"v": value}
        else:
            self._st._meta.update_one({"_id": key}, {"$set": {"v": value}}, upsert=True)


share_store = ShareStore(storage)
