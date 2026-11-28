# -*- coding: utf-8 -*-
# ═══ 02-core-storage ═══
# لایه‌ی ذخیره‌سازی (Mongo + حافظه)، مهاجرت داده‌ی قدیمی، کمکی‌های کد تخفیف

# ══════════════════════════════════════════════════════════════════════
# STORAGE (MongoDB + Memory fallback)
# ══════════════════════════════════════════════════════════════════════
class Storage:
    def __init__(self):
        self._is_memory = False
        self._lock = threading.Lock()  # ← جلوگیری از race condition روی دیکشنری‌های حافظه (Flask threaded + bot thread)
        if MONGODB_URI:
            try:
                self._client = MongoClient(MONGODB_URI, serverSelectionTimeoutMS=10000)
                self._client.admin.command('ping')
                db = self._client.get_database()
                self._users = db["users"]
                self._payments = db["payments"]
                self._subscriptions = db["subscriptions"]
                self._meta = db["meta"]
                self._trades = db["trades"]
                self._archive_views = db["archive_views"]
                self._users.create_index("uid", unique=True)
                self._payments.create_index("payment_id", unique=True)
                self._trades.create_index("id", unique=True)
                self._trades.create_index("week_start")
                self._archive_views.create_index("uid", unique=True)
                log.info("✅ MongoDB متصل شد")
            except Exception as e:
                log.warning(f"⚠️ MongoDB خطا: {e}. Memory mode")
                self._use_memory()
        else:
            log.warning("⚠️ MONGODB_URI تنظیم نشده. Memory mode")
            self._use_memory()
    
    def _use_memory(self):
        self._is_memory = True
        self._users = {}
        self._payments = {}
        self._subscriptions = {}
        self._meta = {}
        self._trades = {}
        self._archive_views = {}
    
    # ── Users ──
    def ensure_user(self, uid: int, username: str = "", full_name: str = "") -> dict:
        if self._is_memory:
            with self._lock:
                if uid in self._users:
                    u = self._users[uid]
                    if username: u["username"] = username
                    if full_name: u["full_name"] = full_name
                    # ✅ اضافه کردن default برای used_discount (اگر وجود ندارد)
                    u.setdefault("used_discount", False)
                    u.setdefault("track", None)
                    u.setdefault("referred_by", None)
                    return u
                new = {
                    "uid": uid, "username": username, "full_name": full_name,
                    "vip_expiry": None, "vip_plan": None,
                    "is_blocked": False, "last_link": None,
                    "warned_expired": False, "grace_until": None,
                    "track": None, "referred_by": None,
                    "created_at": now_ir().isoformat(),
                }
                self._users[uid] = new
                return new
        else:
            doc = self._users.find_one({"uid": uid})
            if doc:
                update = {}
                if username and doc.get("username") != username: update["username"] = username
                if full_name and doc.get("full_name") != full_name: update["full_name"] = full_name
                
                # ✅ اگر used_discount در دیتابیس نیست، اضافه کن
                if "used_discount" not in doc:
                    update["used_discount"] = False
                if "track" not in doc:
                    update["track"] = None
                if "referred_by" not in doc:
                    update["referred_by"] = None
                
                if update:
                    self._users.update_one({"uid": uid}, {"$set": update})
                    doc.update(update)
                doc.pop("_id", None)
                return doc
            new = {
                "uid": uid, "username": username, "full_name": full_name,
                "vip_expiry": None, "vip_plan": None,
                "is_blocked": False, "last_link": None,
                "warned_expired": False, "grace_until": None,
                "track": None, "referred_by": None,
                "created_at": now_ir().isoformat(),
            }
            self._users.insert_one(new)
            return new
    
    def get_user(self, uid: int) -> Optional[dict]:
        if self._is_memory:
            return self._users.get(uid)
        doc = self._users.find_one({"uid": uid})
        if doc: doc.pop("_id", None)
        return doc
    
    def get_all_users(self) -> list:
        if self._is_memory:
            return list(self._users.values())
        return list(self._users.find({}, {"_id": 0}))
    
    def get_vip_users(self) -> list:
        now = now_ir()
        result = []
        users = self.get_all_users()
        for u in users:
            if u.get("grace_until"):
                try:
                    if datetime.fromisoformat(u["grace_until"]) > now:
                        result.append(u); continue
                except: pass
            if u.get("vip_expiry"):
                try:
                    if datetime.fromisoformat(u["vip_expiry"]) > now:
                        result.append(u)
                except: pass
        return result
    
    def activate_vip(self, uid: int, plan: str, days: int) -> Optional[datetime]:
        if self._is_memory:
            with self._lock:
                user = self._users.get(uid)
                if not user: return None
                if user.get("vip_expiry"):
                    try:
                        current = datetime.fromisoformat(user["vip_expiry"])
                        base = current if current > now_ir() else now_ir()
                    except:
                        base = now_ir()
                else:
                    base = now_ir()
                new_expiry = base + timedelta(days=days)
                user["vip_expiry"] = new_expiry.isoformat()
                user["vip_plan"] = plan
                user["is_blocked"] = False
                user["warned_expired"] = False
                user["grace_until"] = None
                return new_expiry
        
        user = self.get_user(uid)
        if not user: return None
        if user.get("vip_expiry"):
            try:
                current = datetime.fromisoformat(user["vip_expiry"])
                base = current if current > now_ir() else now_ir()
            except:
                base = now_ir()
        else:
            base = now_ir()
        new_expiry = base + timedelta(days=days)
        self._users.update_one({"uid": uid}, {"$set": {
            "vip_expiry": new_expiry.isoformat(),
            "vip_plan": plan,
            "is_blocked": False,
            "warned_expired": False,
            "grace_until": None,
        }})
        return new_expiry
    
    def save_invite_link(self, uid: int, link: str):
        if self._is_memory:
            if uid in self._users: self._users[uid]["last_link"] = link
        else:
            self._users.update_one({"uid": uid}, {"$set": {"last_link": link}})
    
    # ── Payments ──
    def create_payment(self, uid: int, plan: str, amount: float) -> str:
        payment_id = hashlib.md5(f"{uid}{time.time()}".encode()).hexdigest()[:12]
        payment = {
            "payment_id": payment_id,
            "uid": uid, "plan": plan, "amount_usd": amount,
            "created_at": now_ir().isoformat(), "status": "pending",
        }
        if self._is_memory:
            self._payments[payment_id] = payment
        else:
            self._payments.insert_one(payment)
        return payment_id
    
    def get_payment(self, payment_id: str) -> Optional[dict]:
        if self._is_memory:
            return self._payments.get(payment_id)
        doc = self._payments.find_one({"payment_id": payment_id})
        if doc: doc.pop("_id", None)
        return doc
    
    def get_user_pending_payment(self, uid: int) -> Optional[dict]:
        if self._is_memory:
            for p in self._payments.values():
                if p.get("uid") == uid and p.get("status") == "pending":
                    return p
            return None
        doc = self._payments.find_one({"uid": uid, "status": "pending"})
        if doc: doc.pop("_id", None)
        return doc
    
    def approve_payment(self, payment_id: str) -> bool:
        if self._is_memory:
            with self._lock:
                p = self._payments.get(payment_id)
                if p and p["status"] == "pending":
                    p["status"] = "approved"
                    p["approved_at"] = now_ir().isoformat()
                    return True
                return False
        else:
            result = self._payments.update_one(
                {"payment_id": payment_id, "status": "pending"},
                {"$set": {"status": "approved", "approved_at": now_ir().isoformat()}}
            )
            return result.modified_count > 0
    
    def reject_payment(self, payment_id: str) -> bool:
        if self._is_memory:
            with self._lock:
                p = self._payments.get(payment_id)
                if p and p["status"] == "pending":
                    p["status"] = "rejected"
                    return True
                return False
        else:
            result = self._payments.update_one(
                {"payment_id": payment_id, "status": "pending"},
                {"$set": {"status": "rejected"}}
            )
            return result.modified_count > 0
    
    def cancel_payment(self, payment_id: str) -> bool:
        if self._is_memory:
            with self._lock:
                p = self._payments.get(payment_id)
                if p and p["status"] == "pending":
                    p["status"] = "cancelled"
                    return True
                return False
        else:
            result = self._payments.update_one(
                {"payment_id": payment_id, "status": "pending"},
                {"$set": {"status": "cancelled"}}
            )
            return result.modified_count > 0

    def claim_payment_activation(self, payment_id: str) -> Optional[dict]:
        """
        اتمی: یک پرداخت approved-و-هنوز-فعال‌نشده را «claim» می‌کند — یعنی فقط
        دقیقاً یک فراخوانی همزمان می‌تواند موفق شود (چه دو تب مرورگر، چه دابل‌کلیک،
        چه ربات و وب‌اپ هم‌زمان). بدون این قفل/فیلتر، دو درخواست هم‌زمان می‌توانستند
        هر دو از چک «approved and not activated» رد شوند و VIP را دوبار تمدید کنند.
        در صورت موفقیت خودِ payment را برمی‌گرداند، وگرنه None.
        """
        if self._is_memory:
            with self._lock:
                p = self._payments.get(payment_id)
                if not p or p.get("status") != "approved" or p.get("activated"):
                    return None
                p["activated"] = True
                p["activated_at"] = now_ir().isoformat()
                return dict(p)
        else:
            doc = self._payments.find_one_and_update(
                {"payment_id": payment_id, "status": "approved", "activated": {"$ne": True}},
                {"$set": {"activated": True, "activated_at": now_ir().isoformat()}},
            )
            if doc:
                doc.pop("_id", None)
            return doc
    
    @staticmethod
    def is_receipt_submitted(p: dict) -> bool:
        """پرداخت فقط وقتی برای ادمین قابل‌نمایش است که کاربر رسید (tx_id) را ثبت کرده باشد"""
        return bool(p.get("submitted_at")) and bool((p.get("tx_id") or "").strip())

    def get_all_pending_payments(self) -> list:
        if self._is_memory:
            return [p for p in self._payments.values() if p.get("status") == "pending"]
        return list(self._payments.find({"status": "pending"}, {"_id": 0}))
    
    def get_user_payments(self, uid: int) -> list:
        if self._is_memory:
            return [p for p in self._payments.values() if p.get("uid") == uid]
        return list(self._payments.find({"uid": uid}, {"_id": 0}))
    
    # ── Trades (ژورنال معاملات / آرشیو ساختاریافته) ──
    @staticmethod
    def week_monday(date_str: str) -> str:
        """تاریخ ورودی (YYYY-MM-DD) را به دوشنبه‌ی همان هفته (YYYY-MM-DD) گرد می‌کند."""
        try:
            d = datetime.strptime(date_str, "%Y-%m-%d").date()
        except Exception:
            d = now_ir().date()
        monday = d - timedelta(days=d.weekday())  # weekday(): Monday=0 ... Sunday=6
        return monday.isoformat()

    def create_trade(self, data: dict) -> str:
        trade_id = uuid.uuid4().hex[:12]
        trade = {
            "id": trade_id,
            "week_start": data["week_start"],
            "day": int(data["day"]),
            "order": int(time.time() * 1000),
            "hashtag": (data.get("hashtag") or "").strip()[:40],
            "symbol": (data.get("symbol") or "").strip()[:20],
            "direction": data.get("direction") if data.get("direction") in ("buy", "sell") else None,
            "result": data.get("result") if data.get("result") in ("win", "loss", "be") else "win",
            "pips": data.get("pips"),
            "reward": data.get("reward"),
            "note": (data.get("note") or "").strip()[:300],
            "before_image": data.get("before_image") or "",
            "after_image": data.get("after_image") or "",
            "created_at": now_ir().isoformat(),
        }
        if self._is_memory:
            with self._lock:
                self._trades[trade_id] = trade
        else:
            self._trades.insert_one(dict(trade))
        return trade_id

    def update_trade(self, trade_id: str, data: dict) -> bool:
        fields = {}
        if "hashtag" in data: fields["hashtag"] = (data.get("hashtag") or "").strip()[:40]
        if "symbol" in data: fields["symbol"] = (data.get("symbol") or "").strip()[:20]
        if "note" in data: fields["note"] = (data.get("note") or "").strip()[:300]
        if "reward" in data: fields["reward"] = data.get("reward")
        if "direction" in data and data["direction"] in ("buy", "sell", None):
            fields["direction"] = data["direction"]
        if "result" in data and data["result"] in ("win", "loss", "be"):
            fields["result"] = data["result"]
        if "pips" in data: fields["pips"] = data["pips"]
        if "day" in data:
            try: fields["day"] = int(data["day"])
            except (TypeError, ValueError): pass
        if "week_start" in data and data["week_start"]: fields["week_start"] = data["week_start"]
        if "before_image" in data: fields["before_image"] = data.get("before_image") or ""
        if "after_image" in data: fields["after_image"] = data.get("after_image") or ""
        if not fields:
            return False
        if self._is_memory:
            with self._lock:
                t = self._trades.get(trade_id)
                if not t: return False
                t.update(fields)
                return True
        else:
            result = self._trades.update_one({"id": trade_id}, {"$set": fields})
            return result.matched_count > 0

    def delete_trade(self, trade_id: str) -> bool:
        if self._is_memory:
            with self._lock:
                return self._trades.pop(trade_id, None) is not None
        else:
            result = self._trades.delete_one({"id": trade_id})
            return result.deleted_count > 0

    def get_week_trades(self, week_start: str) -> list:
        if self._is_memory:
            items = [dict(t) for t in self._trades.values() if t.get("week_start") == week_start]
        else:
            items = list(self._trades.find({"week_start": week_start}, {"_id": 0}))
        items.sort(key=lambda t: (t.get("day", 0), t.get("order", 0)))
        return items

    def get_archive_weeks(self, limit: int = 30) -> list:
        """لیست هفته‌هایی که حداقل یک معامله دارند، جدیدترین اول."""
        if self._is_memory:
            weeks = {t.get("week_start") for t in self._trades.values() if t.get("week_start")}
        else:
            weeks = set(self._trades.distinct("week_start"))
        return sorted(weeks, reverse=True)[:limit]

    # ── Archive Views (بازدید بخش برآیند) ──
    def record_archive_view(self, uid: int):
        ts = now_ir().isoformat()
        if self._is_memory:
            with self._lock:
                self._archive_views[uid] = {"uid": uid, "last_seen": ts}
        else:
            self._archive_views.update_one({"uid": uid}, {"$set": {"uid": uid, "last_seen": ts}}, upsert=True)

    def get_archive_views(self) -> list:
        if self._is_memory:
            items = list(self._archive_views.values())
        else:
            items = list(self._archive_views.find({}, {"_id": 0}))
        items.sort(key=lambda v: v.get("last_seen") or "", reverse=True)
        return items

    # ── Promo (جشنواره‌ی تخفیف اولین عضویت) ──
    def get_promo(self) -> dict:
        """{'active': bool, 'started_at': epoch|None}؛ پیش‌فرض: غیرفعال"""
        default = {"active": False, "started_at": None}
        if self._is_memory:
            return dict(self._meta.get("promo") or default)
        doc = self._meta.find_one({"_id": "promo"})
        if not doc:
            return default
        return {"active": bool(doc.get("active")), "started_at": doc.get("started_at")}

    def set_promo(self, active: bool) -> dict:
        """فعال‌سازی = شروع ۲۴ ساعت جدید؛ غیرفعال‌سازی = خاموش فوری"""
        cur = self.get_promo()
        new = {"active": bool(active), "started_at": time.time() if active else cur.get("started_at")}
        if self._is_memory:
            self._meta["promo"] = new
        else:
            self._meta.update_one({"_id": "promo"}, {"$set": new}, upsert=True)
        return new

    # ── کد تخفیف مخفی ──
    def get_secret_code_cfg(self) -> dict:
        """مقدار پیش‌فرض داخل کد + هر چیزی که ادمین از پنل ذخیره کرده (اولویت با پنل)"""
        cfg = dict(SECRET_CODE_DEFAULTS)
        if self._is_memory:
            saved = dict(self._meta.get("secret_code") or {})
        else:
            saved = dict(self._meta.find_one({"_id": "secret_code"}) or {})
        for k in ("code", "active", "type", "value", "max_uses"):
            if k in saved:
                cfg[k] = saved[k]
        cfg["code"] = str(cfg.get("code") or "").strip()
        cfg["active"] = bool(cfg.get("active"))
        cfg["type"] = "fixed" if str(cfg.get("type")).lower() == "fixed" else "percent"
        try: cfg["value"] = float(cfg.get("value") or 0)
        except Exception: cfg["value"] = 0.0
        try: cfg["max_uses"] = max(0, int(cfg.get("max_uses") or 0))
        except Exception: cfg["max_uses"] = 0
        return cfg

    def set_secret_code_cfg(self, fields: dict) -> dict:
        fields = {k: v for k, v in fields.items() if k in ("code", "active", "type", "value", "max_uses")}
        if self._is_memory:
            cur = dict(self._meta.get("secret_code") or {})
            cur.update(fields)
            self._meta["secret_code"] = cur
        else:
            self._meta.update_one({"_id": "secret_code"}, {"$set": fields}, upsert=True)
        return self.get_secret_code_cfg()

    def count_code_uses(self, code_key: str, uid: Optional[int] = None, exclude_payment_id: Optional[str] = None) -> int:
        """تعداد استفاده‌ی «واقعی» از کد: پرداخت تاییدشده، یا در انتظار با رسید ثبت‌شده.
        (پرداخت‌های لغو/ردشده یا هنوز بدون رسید، کد را مصرف‌شده حساب نمی‌کنند؛ پس بستن و باز کردن پنجره‌ی خرید کدِ کاربر را نمی‌سوزاند)"""
        if not code_key:
            return 0
        if self._is_memory:
            n = 0
            with self._lock:
                for p in self._payments.values():
                    if p.get("secret_code") != code_key: continue
                    if uid is not None and p.get("uid") != uid: continue
                    if exclude_payment_id and p.get("payment_id") == exclude_payment_id: continue
                    if p.get("status") == "approved" or (p.get("status") == "pending" and self.is_receipt_submitted(p)):
                        n += 1
            return n
        q = {"secret_code": code_key, "$or": [
            {"status": "approved"},
            {"status": "pending", "submitted_at": {"$nin": [None, ""]}, "tx_id": {"$nin": [None, ""]}},
        ]}
        if uid is not None: q["uid"] = uid
        if exclude_payment_id: q["payment_id"] = {"$ne": exclude_payment_id}
        return self._payments.count_documents(q)

    # ── Notifications (Internal WebApp) ──
    def _ensure_notifications_collection(self):
        """مطمئن شو collection notifications وجود دارد"""
        if not hasattr(self, '_notifications_col'):
            if self._is_memory:
                self._notifications_col = []
            else:
                self._notifications_col = self._client.get_database()["notifications"]
        return self._notifications_col

    def create_notification(self, title: str, body: str, icon: str = "chart",
                        target: str = "all", user_ids: list = None) -> str:
        """ایجاد اعلان داخلی"""
        col = self._ensure_notifications_collection()
        
        notif_id = hashlib.md5(f"{title}{time.time()}".encode()).hexdigest()[:16]
        notification = {
            "notif_id": notif_id,
            "title": title,
            "body": body,
            "icon": icon,
            "target": target,  # all, vip, specific
            "user_ids": user_ids or [],
            "created_at": now_ir().isoformat(),
        }
        
        if self._is_memory:
            col.append(notification)
        else:
            col.insert_one(notification)
        
        return notif_id

    def get_notifications_after(self, since_iso: str, uid: int, is_vip: bool) -> list:
        """گرفتن اعلان‌های جدید برای کاربر خاص"""
        col = self._ensure_notifications_collection()
        
        if self._is_memory:
            result = []
            for n in col:
                if n.get("created_at", "") <= since_iso:
                    continue
                
                target = n.get("target", "all")
                if target == "all":
                    result.append(n)
                elif target == "vip" and is_vip:
                    result.append(n)
                elif target == "specific" and uid in n.get("user_ids", []):
                    result.append(n)
            
            result.sort(key=lambda x: x.get("created_at", ""), reverse=True)
            return result[:20]
        else:
            query = {"created_at": {"$gt": since_iso}}
            cursor = col.find(query, {"_id": 0}).sort("created_at", -1).limit(50)
            
            result = []
            for n in cursor:
                target = n.get("target", "all")
                if target == "all":
                    result.append(n)
                elif target == "vip" and is_vip:
                    result.append(n)
                elif target == "specific" and uid in n.get("user_ids", []):
                    result.append(n)
            
            return result[:20]

    def get_recent_notifications(self, uid: int, is_vip: bool, max_age_min: int) -> list:
        """اعلان‌های اخیرِ مربوط به این کاربر (فقط در بازه‌ی max_age_min دقیقه‌ی اخیر).
        مقایسه با زمان سرور انجام می‌شود (نه ساعت کلاینت) تا اختلاف منطقه‌ی زمانی باعث تکرار نشود."""
        col = self._ensure_notifications_collection()
        cutoff = (now_ir() - timedelta(minutes=max_age_min)).isoformat()
        if self._is_memory:
            src = [n for n in col if n.get("created_at", "") > cutoff]
        else:
            src = list(col.find({"created_at": {"$gt": cutoff}}, {"_id": 0}).sort("created_at", -1).limit(50))
        out = []
        for n in src:
            target = n.get("target", "all")
            if target == "all" or (target == "vip" and is_vip) or (target == "specific" and uid in n.get("user_ids", [])):
                out.append(n)
        out.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        return out[:20]

    def _ensure_alerts_collection(self):
        if not hasattr(self, "_alerts_col"):
            if self._is_memory:
                self._alerts_col = {}
            else:
                col = self._client.get_database()["notif_alerts"]
                try:
                    col.create_index([("uid", 1), ("notif_id", 1)], unique=True)
                    col.create_index("ts", expireAfterSeconds=3 * 86400)   # پاکسازی خودکار بعد از ۳ روز
                except Exception as e:
                    log.warning(f"notif_alerts index error: {e}")
                self._alerts_col = col
        return self._alerts_col

    def claim_notification_alerts(self, uid: int, notifs: list, max_alerts: int, min_gap_sec: int) -> list:
        """فقط اعلان‌هایی را برمی‌گرداند که هنوز سهمیه‌ی هشدارشان (max_alerts) برای این کاربر تمام نشده
        و از هشدار قبلی‌شان حداقل min_gap_sec گذشته است؛ همان لحظه یک هشدار از سهمیه کم می‌کند.
        شمارنده سمت سرور است، پس چند تب/چند دستگاه/Service Worker هم نمی‌توانند از سقف رد شوند."""
        col = self._ensure_alerts_collection()
        now_ts = time.time()
        allowed = []
        for n in notifs:
            nid = n.get("notif_id")
            if not nid:
                continue
            try:
                if self._is_memory:
                    with self._lock:
                        rec = col.get((uid, nid))
                        if rec and (rec["count"] >= max_alerts or now_ts - rec["last"] < min_gap_sec):
                            continue
                        col[(uid, nid)] = {"count": (rec["count"] + 1) if rec else 1, "last": now_ts}
                    allowed.append(n)
                else:
                    res = col.update_one(
                        {"uid": uid, "notif_id": nid, "count": {"$lt": max_alerts}, "last_ts": {"$lte": now_ts - min_gap_sec}},
                        {"$inc": {"count": 1}, "$set": {"last_ts": now_ts}})
                    if res.modified_count == 1:
                        allowed.append(n)
                        continue
                    try:
                        col.insert_one({"uid": uid, "notif_id": nid, "count": 1, "last_ts": now_ts,
                                        "ts": datetime.now(timezone.utc)})
                        allowed.append(n)
                    except DuplicateKeyError:
                        pass      # سهمیه تمام شده یا هنوز زود است
            except Exception as e:
                log.error(f"claim_notification_alerts error: {e}")   # در خطا اسپم نکن
        return allowed

    # ── Stats ──
    def get_stats(self) -> dict:
        users = self.get_all_users()
        payments = []
        if self._is_memory:
            payments = list(self._payments.values())
        else:
            payments = list(self._payments.find({}, {"_id": 0}))
        
        _all_vip = self.get_vip_users()
        vip_users = [u for u in _all_vip if u.get("track") != "free"]
        approved = [p for p in payments if p.get("status") == "approved"]
        total_revenue = sum(p.get("amount_usd", 0) for p in approved)
        
        return {
            "total_users": len(users),
            "vip_users": len(vip_users),
            "share_users": len([u for u in _all_vip if u.get("track") == "free"]),
            "total_revenue": total_revenue,
            "pending_payments": len([p for p in payments
                                     if p.get("status") == "pending" and self.is_receipt_submitted(p)]),
        }
    # ── Push Subscriptions ──
    def _ensure_push_subs_collection(self):
        if not hasattr(self, '_push_subs_col'):
            if self._is_memory:
                self._push_subs_col = []
            else:
                self._push_subs_col = self._client.get_database()["push_subscriptions"]
                self._push_subs_col.create_index("endpoint", unique=True)
        return self._push_subs_col

    def save_push_subscription(self, uid: int, subscription: dict) -> bool:
        """ذخیره اشتراک push کاربر"""
        col = self._ensure_push_subs_collection()
        endpoint = subscription.get("endpoint")
        
        doc = {
            "endpoint": endpoint,
            "uid": uid,
            "keys": subscription.get("keys", {}),
            "created_at": now_ir().isoformat(),
        }
        
        try:
            if self._is_memory:
                with self._lock:
                    # Remove existing
                    self._push_subs_col = [s for s in self._push_subs_col if s.get("endpoint") != endpoint]
                    self._push_subs_col.append(doc)
            else:
                col.update_one(
                    {"endpoint": endpoint},
                    {"$set": doc},
                    upsert=True
                )
            return True
        except Exception as e:
            log.error(f"Save push sub error: {e}")
            return False

    def get_user_push_subscriptions(self, uid: int) -> list:
        col = self._ensure_push_subs_collection()
        if self._is_memory:
            return [s for s in self._push_subs_col if s.get("uid") == uid]
        else:
            return list(col.find({"uid": uid}, {"_id": 0}))

    def get_all_push_subscriptions(self, target: str = "all", user_ids: list = None) -> list:
        """گرفتن همه اشتراک‌ها بر اساس target"""
        col = self._ensure_push_subs_collection()
        
        if self._is_memory:
            all_subs = self._push_subs_col
        else:
            all_subs = list(col.find({}, {"_id": 0}))
        
        if target == "all":
            return all_subs
        
        # نیاز به فیلتر بر اساس کاربران
        all_users = self.get_all_users()
        now = now_ir()
        
        valid_uids = set()
        for u in all_users:
            if target == "vip":
                if u.get("vip_expiry"):
                    try:
                        exp = datetime.fromisoformat(u["vip_expiry"])
                        if exp > now:
                            valid_uids.add(u.get("uid"))
                    except: pass
            elif target == "specific":
                if u.get("uid") in (user_ids or []):
                    valid_uids.add(u.get("uid"))
        
        return [s for s in all_subs if s.get("uid") in valid_uids]

    def remove_push_subscription(self, endpoint: str):
        col = self._ensure_push_subs_collection()
        if self._is_memory:
            with self._lock:
                self._push_subs_col = [s for s in self._push_subs_col if s.get("endpoint") != endpoint]
        else:
            col.delete_one({"endpoint": endpoint})



storage = Storage()


# ══════════════════════════════════════════════════════════════════════
# LEGACY MIGRATION — انتقال کاربران/اشتراک‌های ربات قدیمی (تک‌داکیومنتی) به ساختار جدید
# ══════════════════════════════════════════════════════════════════════
# ربات قدیمی همه‌چیز را در یک داکیومنت واحد نگه می‌داشت:
#   collection "azadi_bot_data" ← document {_id: "main", users: {"<uid>": {...}},
#                                          pending_payments: {...}, pending_subscriptions: {...}}
# ساختار جدید: collectionهای جدا (users / payments / meta). شناسه‌ی کاربر (uid تلگرام) در هر دو
# یکی است، پس کاربر قدیمی بدون هیچ کاری از سمت خودش اشتراکش را در وب‌اپ می‌بیند.
LEGACY_COLLECTION = os.environ.get("LEGACY_COLLECTION", "azadi_bot_data")

def _parse_dt(s):
    try:
        d = datetime.fromisoformat(s)
        return d if d.tzinfo else d.replace(tzinfo=IRAN_TZ)
    except Exception:
        return None

def migrate_legacy_data(force: bool = False) -> dict:
    """
    یک‌بار اجرا می‌شود (با فلگ در collection meta) و idempotent است:
      • کاربران: اگر نبودند ساخته می‌شوند؛ اگر بودند، فقط «انقضای دیرتر» و فیلدهای خالی پر می‌شود
        (هیچ‌وقت اشتراک کاربر جدید کم نمی‌شود)
      • مهلت (grace) فعال قدیمی به زمان اشتراک واقعی تبدیل می‌شود
      • اشتراک‌های «آماده فعال‌سازی» قدیمی → پرداخت approved با activated=False (دکمه فعال‌سازی می‌آید)
      • پرداخت‌های approved قدیمی → تاریخچه (activated=True)؛ pending قدیمی → در پنل ادمین می‌آید
    """
    if storage._is_memory:
        return {"skipped": "memory-mode"}
    try:
        flag = storage._meta.find_one({"_id": "legacy_migration"})
        if flag and not force:
            return {"skipped": "already-done", **{k: v for k, v in flag.items() if k != "_id"}}

        legacy_uri = os.environ.get("LEGACY_MONGODB_URI", "").strip()
        if legacy_uri and legacy_uri != MONGODB_URI:
            legacy_db = MongoClient(legacy_uri, serverSelectionTimeoutMS=10000).get_database()
        else:
            legacy_db = storage._client.get_database()

        doc = legacy_db[LEGACY_COLLECTION].find_one({"_id": "main"})
        if not doc:
            log.info("ℹ️ Legacy migration: داده‌ی ربات قدیمی پیدا نشد (فلگ ثبت نشد)")
            return {"skipped": "no-legacy-doc"}

        now = now_ir()
        stats = {"users_created": 0, "users_merged": 0, "active_carried": 0,
                 "ready_subs": 0, "payments": 0}

        # ── کاربران ──
        for key, lu in (doc.get("users") or {}).items():
            try:
                uid = int(lu.get("uid") or key)
            except Exception:
                continue

            # زمان مؤثر = دیرتر بین انقضای اشتراک و مهلت فعال
            cands = [d for d in (_parse_dt(lu.get("vip_expiry")), _parse_dt(lu.get("grace_until"))) if d]
            grace = _parse_dt(lu.get("grace_until"))
            eff = max(cands) if cands else None
            if grace and grace <= now:
                eff = _parse_dt(lu.get("vip_expiry"))

            cur = storage._users.find_one({"uid": uid})
            if not cur:
                new = {
                    "uid": uid,
                    "username": lu.get("username") or "",
                    "full_name": lu.get("full_name") or "",
                    "vip_expiry": eff.isoformat() if eff else None,
                    "vip_plan": lu.get("vip_plan"),
                    "is_blocked": bool(lu.get("is_blocked")),
                    "last_link": lu.get("last_link"),
                    "warned_expired": bool(lu.get("warned_expired")),
                    "grace_until": None,
                    "used_discount": False,
                    "created_at": lu.get("created_at") or now.isoformat(),
                    "migrated_from_legacy": True,
                }
                storage._users.insert_one(new)
                stats["users_created"] += 1
            else:
                upd = {}
                cur_exp = _parse_dt(cur.get("vip_expiry"))
                if eff and (not cur_exp or eff > cur_exp):
                    upd.update({"vip_expiry": eff.isoformat(), "vip_plan": lu.get("vip_plan") or cur.get("vip_plan"),
                                "is_blocked": False, "warned_expired": bool(eff <= now and lu.get("warned_expired"))})
                for f in ("username", "full_name", "last_link"):
                    if not cur.get(f) and lu.get(f): upd[f] = lu[f]
                if upd:
                    upd["migrated_from_legacy"] = True
                    storage._users.update_one({"uid": uid}, {"$set": upd})
                    stats["users_merged"] += 1
            if eff and eff > now:
                stats["active_carried"] += 1

        # ── اشتراک‌های آماده فعال‌سازی (پرداخت تاییدشده‌ای که هنوز فعال نشده) ──
        for sub_id, sub in (doc.get("pending_subscriptions") or {}).items():
            if sub.get("status") != "ready":
                continue
            r = storage._payments.update_one(
                {"payment_id": sub_id},
                {"$setOnInsert": {
                    "payment_id": sub_id, "uid": int(sub["uid"]), "plan": sub.get("plan", "monthly"),
                    "amount_usd": 0, "status": "approved", "activated": False,
                    "created_at": sub.get("created_at") or now.isoformat(),
                    "approved_at": sub.get("created_at") or now.isoformat(),
                    "tx_id": "legacy-ready-subscription", "submitted_at": sub.get("created_at") or now.isoformat(),
                    "migrated_from_legacy": True}},
                upsert=True)
            if r.upserted_id is not None:
                stats["ready_subs"] += 1

        # ── پرداخت‌های قدیمی: approved = تاریخچه، pending = برای بررسی ادمین ──
        for pid, lp in (doc.get("pending_payments") or {}).items():
            st = lp.get("status")
            if st not in ("approved", "pending"):
                continue
            base = {"payment_id": pid, "uid": int(lp["uid"]), "plan": lp.get("plan", "monthly"),
                    "amount_usd": lp.get("amount_usd", 0), "status": st,
                    "created_at": lp.get("created_at") or now.isoformat(),
                    "migrated_from_legacy": True}
            if st == "approved":
                base.update({"activated": True, "approved_at": lp.get("approved_at"),
                             "tx_id": "legacy", "submitted_at": lp.get("created_at")})
            else:
                base.update({"tx_id": "legacy-receipt-in-old-bot-chat", "submitted_at": lp.get("created_at") or now.isoformat()})
            r = storage._payments.update_one({"payment_id": pid}, {"$setOnInsert": base}, upsert=True)
            if r.upserted_id is not None:
                stats["payments"] += 1

        stats["done_at"] = now.isoformat()
        storage._meta.update_one({"_id": "legacy_migration"}, {"$set": stats}, upsert=True)
        log.info(f"✅ Legacy migration انجام شد: {stats}")
        return stats
    except Exception as e:
        log.error(f"❌ Legacy migration خطا: {e}")
        return {"error": str(e)}


# ══════════════════════════════════════════════════════════════════════
# PROMO HELPERS — تنها مرجع اعتبار کد تخفیف جشنواره
# ══════════════════════════════════════════════════════════════════════
def promo_seconds_left(promo: dict) -> int:
    if not promo.get("active") or not promo.get("started_at"):
        return 0
    return max(0, int(promo["started_at"] + PROMO_HOURS * 3600 - time.time()))

def is_first_membership(user: dict) -> bool:
    """اولین عضویت: نه اشتراکی داشته و نه پرداخت تاییدشده‌ای"""
    if user.get("vip_expiry"):
        return False
    return not any(p.get("status") == "approved" for p in storage.get_user_payments(user["uid"]))

def promo_state_for(user: dict) -> dict:
    promo = storage.get_promo()
    left = promo_seconds_left(promo)
    # جشنواره برای همه کاربران (چه اشتراک داشته باشند چه نه) در بازه‌ی فعال قابل استفاده است
    eligible = True
    live = bool(promo["active"]) and left > 0
    return {
        "active": bool(promo["active"]),
        "percent": DISCOUNT_PERCENT,
        # کد فقط وقتی برای کاربر فاش می‌شود که واقعاً قابل استفاده است
        "code": DISCOUNT_CODE if (live and DISCOUNT_CODE) else "",
        "seconds_left": left,
        "eligible": eligible,
    }


# ══════════════════════════════════════════════════════════════════════
# کد تخفیف مخفی — کمکی‌ها
# ══════════════════════════════════════════════════════════════════════
def match_secret_code(code: str) -> Optional[dict]:
    """اگر کد وارد‌شده همان کد مخفیِ «فعال» باشد، تنظیماتش را برمی‌گرداند؛ وگرنه None
    (برای غیرفعال/اشتباه/ناقص یک جواب یکسان می‌دهیم تا وجود کد لو نرود)"""
    cfg = storage.get_secret_code_cfg()
    stored = cfg["code"]
    if not cfg["active"] or not stored or not code:
        return None
    v = cfg["value"]
    if cfg["type"] == "percent" and not (0 < v <= 100): return None
    if cfg["type"] == "fixed" and v <= 0: return None
    if not hmac.compare_digest(code.strip().upper().encode("utf-8"), stored.upper().encode("utf-8")):
        return None
    return {"key": stored.upper(), "type": cfg["type"], "value": v,
            "max_uses": cfg["max_uses"], "plans": list(cfg["plans"])}

def secret_code_price(price: float, secret: dict) -> float:
    new = price - secret["value"] if secret["type"] == "fixed" else price * (100 - secret["value"]) / 100
    return round(max(new, 0.0), 2)

# محدودیت حدس‌زدن کد (جلوگیری از brute-force): ۸ تلاش ناموفق در ۱۰ دقیقه
_CODE_FAILS: dict = {}
_CODE_FAILS_LOCK = threading.Lock()
CODE_MAX_FAILS, CODE_FAIL_WINDOW = 8, 600

def _code_attempts_blocked(uid: int) -> bool:
    now = time.time()
    with _CODE_FAILS_LOCK:
        lst = [t for t in _CODE_FAILS.get(uid, []) if now - t < CODE_FAIL_WINDOW]
        _CODE_FAILS[uid] = lst
        return len(lst) >= CODE_MAX_FAILS

def _code_attempt_failed(uid: int):
    with _CODE_FAILS_LOCK:
        _CODE_FAILS.setdefault(uid, []).append(time.time())


