# -*- coding: utf-8 -*-
# ═══ 05-share-service ═══
# لایه‌ی سرویس سیستم «سهم از سود»: حساب، سیگنال، علامت، تسویه‌ی دوره‌ای، صورتحساب، تعلیق/رفع تعلیق.
# بدون وابستگی به تلگرام/فلسک: اعلان‌ها به‌صورت «events» برگردانده می‌شوند و ربات ارسالشان می‌کند.
# بستن سیگنال → ثبت خودکار در آرشیو/کارنامه + محاسبه سود/زیان اعضا (کارت نتیجه در ماژول ۱۲).

from datetime import date as _d, timedelta as _td

SHARE_TIERS = ("small", "medium", "large")
SHARE_PERIODS = ("daily", "weekly")
_SHARE_OP_LOCK = threading.RLock()   # تسویه/صورتحساب هم‌زمان با API دوبار اجرا نشود


class ShareError(Exception):
    """خطای قابل‌نمایش به کاربر (پیام فارسی)"""


# ── کمکی‌ها ───────────────────────────────────────────────────────────
def _today_ir() -> _d:
    return now_ir().date()


def _iso_dt(s):
    try:
        return datetime.fromisoformat(s) if s else None
    except Exception:
        return None


def _days_since(iso_ts, now=None) -> float:
    dt = _iso_dt(iso_ts)
    if not dt:
        return 10 ** 6
    return ((now or now_ir()) - dt).total_seconds() / 86400.0


def _user_set(uid: int, fields: dict):
    if storage._is_memory:
        with storage._lock:
            if uid in storage._users:
                storage._users[uid].update(fields)
    else:
        storage._users.update_one({"uid": int(uid)}, {"$set": fields})


def _money(x) -> float:
    return round(float(x or 0.0), 2)


def _tg_name(u: dict) -> str:
    return (u or {}).get("full_name") or ("@" + u["username"] if (u or {}).get("username") else "") or str((u or {}).get("uid", ""))


def share_lock_left(acc: dict, field: str, lock_days: int) -> int:
    """چند روز تا آزاد شدن تغییر (۰ = آزاد)"""
    ts = acc.get(field)
    if not ts or lock_days <= 0:
        return 0
    left = lock_days - _days_since(ts)
    return max(0, int(left) + (1 if left > int(left) else 0))


# ── دسترسی (پنجره‌ی VIP) ──────────────────────────────────────────────
def share_grant_access(uid: int, cfg: dict = None, force: bool = False) -> Optional[datetime]:
    """پنجره‌ی دسترسی کاربر مسیر سهم را تا access_days روز بعد تمدید می‌کند (فقط وقتی کمتر از نصف مانده)."""
    cfg = cfg or share_store.get_config()
    days = max(1, int(cfg.get("access_days", 45)))
    u = storage.get_user(uid)
    if not u:
        return None
    now = now_ir()
    cur = _iso_dt(u.get("vip_expiry"))
    if not force and cur and (cur - now).total_seconds() > days * 86400 / 2:
        return cur
    new_exp = now + _td(days=days)
    _user_set(uid, {"vip_expiry": new_exp.isoformat(), "vip_plan": "share", "track": "free",
                    "is_blocked": False, "warned_expired": False, "grace_until": None})
    return new_exp


def share_cut_access(uid: int):
    _user_set(uid, {"vip_expiry": (now_ir() - _td(seconds=1)).isoformat(), "grace_until": None})


def share_prepare_user(u: dict) -> dict:
    """قبل از ساخت پاسخ /api/me: برای کاربر مسیر سهم، پنجره‌ی دسترسی را سالم نگه می‌دارد."""
    try:
        if u.get("track") == "free":
            acc = share_store.get_account(u["uid"])
            if acc and acc.get("status") == "active":
                share_grant_access(u["uid"])
                fresh = storage.get_user(u["uid"])
                if fresh:
                    return fresh
    except Exception as e:
        log.warning(f"share_prepare_user: {e}")
    return u


def share_me_fields(u: dict) -> dict:
    out = {"track": u.get("track") or "sub", "share": None, "sub_enabled": False}
    try:
        cfg = share_store.get_config()
        out["sub_enabled"] = bool(cfg.get("sub_enabled"))
        acc = share_store.get_account(u["uid"])
        if acc and acc.get("status") in ("active", "suspended"):
            unpaid = [i for i in share_store.list_invoices({"uid": u["uid"]}) if i.get("status") in ("unpaid", "submitted")]
            out["share"] = {"status": acc["status"], "tier": acc.get("tier"), "period": acc.get("period"),
                            "unpaid_count": len(unpaid),
                            "unpaid_total": _money(sum(float(i.get("amount") or 0) for i in unpaid))}
    except Exception as e:
        log.warning(f"share_me_fields: {e}")
    return out


# ── حساب‌ها ───────────────────────────────────────────────────────────
def share_user_lot(acc: dict, cfg: dict) -> float:
    return float(tier_info(cfg, acc.get("tier") or "small")["lot"])


def share_account_view(acc: dict, cfg: dict) -> dict:
    today = _today_ir()
    trial_until = acc.get("trial_until")
    trial_left = 0
    if trial_until:
        try:
            trial_left = max(0, (_d.fromisoformat(trial_until) - today).days + 1)
        except Exception:
            pass
    credit = int(acc.get("credit", cfg.get("credit_start", 50)) or 0)
    discount = share_discount_units(acc, cfg)
    reduced_pct = effective_pct(cfg, acc["tier"], acc["period"], True, discount)
    return {
        "uid": acc["uid"], "login": acc.get("login") or "", "tier": acc["tier"], "period": acc["period"],
        "status": acc.get("status", "active"), "suspended_reason": acc.get("suspended_reason") or "",
        "joined_at": acc.get("joined_at"), "trial_until": trial_until, "trial_days_left": trial_left,
        "lot": share_user_lot(acc, cfg), "pct": effective_pct(cfg, acc["tier"], acc["period"], False, discount),
        "pct_reduced": reduced_pct, "discount_units": discount,
        "credit": credit, "credit_discount": credit_discount_units(credit, cfg),
        "ref_discount": ref_discount_units_for(uid=acc["uid"]),
        "loss_carry": _money(acc.get("loss_carry")), "loss_since": acc.get("loss_since"),
        "pending_fee": _money(acc.get("pending_fee")), "settled_through": acc.get("settled_through"),
        "locks": {
            "tier": share_lock_left(acc, "tier_changed_at", int(cfg.get("tier_lock_days", 30))),
            "period": share_lock_left(acc, "period_changed_at", int(cfg.get("period_lock_days", 7))),
            "track": share_lock_left(acc, "track_changed_at", int(cfg.get("track_lock_days", 30))),
        },
    }


def _validate_login(login) -> str:
    login = re.sub(r"[^\w\-\.@ ]", "", str(login or "").strip())[:40]
    return login


def share_request_login_change(uid: int, new_login: str) -> dict:
    """شماره‌ی حساب بعد از عضویت قفل است؛ تغییر فقط با درخواست و تأیید ادمین."""
    acc = share_store.get_account(uid)
    if not acc or acc.get("status") not in ("active", "suspended"):
        raise ShareError("حساب سهم فعال ندارید")
    new_login = _validate_login(new_login)
    if not new_login:
        raise ShareError("شماره‌ی حساب جدید را وارد کنید")
    if new_login == (acc.get("login") or ""):
        raise ShareError("شماره‌ی حساب جدید همان فعلی است")
    if [r for r in share_store.list_login_requests({"uid": uid, "status": "pending"})]:
        raise ShareError("درخواست تغییر شماره‌ی حساب قبلاً ثبت شده و منتظر بررسی ادمین است")
    req = {"id": uuid.uuid4().hex[:10], "uid": int(uid), "current_login": acc.get("login") or "",
           "requested_login": new_login, "status": "pending",
           "created_at": now_ir().isoformat(), "decided_at": None}
    share_store.insert_login_request(req)
    return req


def share_login_request_resolve(rid: str, action: str) -> dict:
    if action not in ("approve", "reject"):
        raise ShareError("عملیات نامعتبر است")
    req = share_store.get_login_request(rid)
    if not req or req.get("status") != "pending":
        raise ShareError("درخواستی برای بررسی نیست")
    share_store.update_login_request(rid, {"status": action, "decided_at": now_ir().isoformat()})
    if action == "approve":
        share_store.save_account(req["uid"], {"login": req["requested_login"]})
    return share_store.get_login_request(rid)


def share_join(uid: int, tier: str, period: str, login: str = "") -> dict:
    cfg = share_store.get_config()
    if not cfg.get("share_enabled"):
        raise ShareError("شراکت در سود فعلاً غیرفعال است")
    if tier not in SHARE_TIERS:
        raise ShareError("سطح حساب نامعتبر است")
    if period not in SHARE_PERIODS:
        raise ShareError("دوره‌ی تسویه نامعتبر است")
    user = storage.get_user(uid)
    if not user:
        raise ShareError("کاربر یافت نشد")
    with _SHARE_OP_LOCK:
        old = share_store.get_account(uid)
        today = _today_ir()
        now = now_ir()
        if old and old.get("status") in ("active", "suspended"):
            raise ShareError("شما قبلاً در شراکت در سود عضو هستید")
        # اگر قبلاً عضو بوده و رفته: بدهی/ضرر جبران‌نشده‌ی قبلی حفظ می‌شود (جلوگیری از سوءاستفاده)
        if old:
            lock = share_lock_left(old, "track_changed_at", int(cfg.get("track_lock_days", 30)))
            if lock:
                raise ShareError(f"تغییر مسیر هر {cfg.get('track_lock_days', 30)} روز یک‌بار مجاز است ({lock} روز دیگر)")
            fields = {"tier": tier, "period": period, "login": _validate_login(login) or old.get("login", ""),
                      "status": "active", "suspended_reason": "", "track_changed_at": now.isoformat(),
                      "tier_changed_at": now.isoformat(), "period_changed_at": now.isoformat(),
                      "settled_through": (today - _td(days=1)).isoformat(), "joined_at": now.isoformat()}
            share_store.save_account(uid, fields)
        else:
            trial_days = max(0, int(cfg.get("trial_days", 3)))
            doc = {"uid": int(uid), "login": _validate_login(login), "tier": tier, "period": period,
                   "status": "active", "suspended_reason": "", "joined_at": now.isoformat(),
                   "trial_until": (today + _td(days=trial_days - 1)).isoformat() if trial_days else None,
                   "tier_changed_at": now.isoformat(), "period_changed_at": now.isoformat(),
                   "track_changed_at": now.isoformat(),
                   "credit": int(cfg.get("credit_start", 50)),
                   "loss_carry": 0.0, "loss_since": None, "pending_fee": 0.0,
                   "settled_through": (today - _td(days=1)).isoformat(),
                   "last_mark_reminder": None}
            share_store.create_account(doc)
        share_grant_access(uid, cfg, force=True)
    # فاز ۳: فعال‌شدن عضو جدید، رفرال معرف او را فعال می‌کند (تخفیف برای هر دو)
    try:
        referral_on_active(uid)
    except Exception as e:
        log.warning(f"referral_on_active({uid}): {e}")
    return share_store.get_account(uid)


def share_change_settings(uid: int, patch: dict) -> dict:
    cfg = share_store.get_config()
    with _SHARE_OP_LOCK:
        acc = share_store.get_account(uid)
        if not acc or acc.get("status") not in ("active", "suspended"):
            raise ShareError("حساب سهم فعال ندارید")
        upd = {}
        now_s = now_ir().isoformat()
        tier = patch.get("tier")
        if tier and tier != acc["tier"]:
            if tier not in SHARE_TIERS:
                raise ShareError("سطح نامعتبر است")
            left = share_lock_left(acc, "tier_changed_at", int(cfg.get("tier_lock_days", 30)))
            if left:
                raise ShareError(f"تغییر سطح حساب هر {cfg.get('tier_lock_days', 30)} روز یک‌بار ممکن است ({left} روز دیگر)")
            upd.update(tier=tier, tier_changed_at=now_s)
        period = patch.get("period")
        if period and period != acc["period"]:
            if period not in SHARE_PERIODS:
                raise ShareError("دوره نامعتبر است")
            left = share_lock_left(acc, "period_changed_at", int(cfg.get("period_lock_days", 7)))
            if left:
                raise ShareError(f"تغییر دوره‌ی تسویه هر {cfg.get('period_lock_days', 7)} روز یک‌بار ممکن است ({left} روز دیگر)")
            upd.update(period=period, period_changed_at=now_s)
        if "login" in patch:
            # شماره‌ی حساب قفل است: تغییر فقط با درخواست و تأیید ادمین
            share_request_login_change(uid, patch.get("login"))
        if upd:
            share_store.save_account(uid, upd)
    return share_store.get_account(uid)


def share_leave(uid: int) -> dict:
    cfg = share_store.get_config()
    with _SHARE_OP_LOCK:
        acc = share_store.get_account(uid)
        if not acc or acc.get("status") not in ("active", "suspended"):
            raise ShareError("حساب سهم فعال ندارید")
        left = share_lock_left(acc, "track_changed_at", int(cfg.get("track_lock_days", 30)))
        if left:
            raise ShareError(f"تغییر مسیر هر {cfg.get('track_lock_days', 30)} روز یک‌بار ممکن است ({left} روز دیگر)")
        if [i for i in share_store.list_invoices({"uid": uid}) if i.get("status") in ("unpaid", "submitted")]:
            raise ShareError("ابتدا صورتحساب‌های پرداخت‌نشده را تسویه کنید")
        # پایان مسیر: آخرین تسویه برای دوره‌های گذشته انجام شود
        settle_account(acc, cfg)
        acc = share_store.get_account(uid)
        if acc.get("pending_fee", 0) > 0 or [i for i in share_store.list_invoices({"uid": uid}) if i.get("status") in ("unpaid", "submitted")]:
            raise ShareError("صورتحساب جدیدی صادر شد؛ ابتدا آن را پرداخت کنید")
        share_store.save_account(uid, {"status": "left", "track_changed_at": now_ir().isoformat()})
        share_cut_access(uid)
        _user_set(uid, {"track": "sub"})
    return share_store.get_account(uid)


# ── سیگنال‌ها ─────────────────────────────────────────────────────────
def _num(v, name):
    try:
        f = float(str(v).replace(",", "").strip())
        if f <= 0:
            raise ValueError
        return f
    except Exception:
        raise ShareError(f"مقدار «{name}» نامعتبر است")


def _clean_signal_fields(d: dict, partial=False) -> dict:
    out = {}
    if not partial or "symbol" in d:
        out["symbol"] = (str(d.get("symbol") or "XAUUSD").upper().strip()[:12]) or "XAUUSD"
    if not partial or "direction" in d:
        dr = str(d.get("direction") or "").lower()
        if dr not in ("buy", "sell"):
            raise ShareError("جهت باید buy یا sell باشد")
        out["direction"] = dr
    if not partial or "entry" in d:
        out["entry"] = _num(d.get("entry"), "ورود")
    if not partial or "sl" in d:
        out["sl"] = _num(d.get("sl"), "حد ضرر")
    if not partial or "tps" in d:
        raw = d.get("tps") or []
        if isinstance(raw, str):
            raw = [x for x in re.split(r"[,\s]+", raw) if x]
        tps = [_num(x, "TP") for x in raw][:6]
        if not tps:
            raise ShareError("حداقل یک TP لازم است")
        out["tps"] = tps
    if "note" in d:
        out["note"] = str(d.get("note") or "")[:300]
    return out


def _signal_sanity(sig: dict):
    e, s = float(sig["entry"]), float(sig["sl"])
    buy = sig["direction"] == "buy"
    if (buy and s >= e) or (not buy and s <= e):
        raise ShareError("حد ضرر نسبت به جهت معامله منطقی نیست")
    for tp in sig["tps"]:
        if (buy and tp <= e) or (not buy and tp >= e):
            raise ShareError("TPها نسبت به جهت معامله منطقی نیستند")


def share_signal_create(data: dict) -> dict:
    f = _clean_signal_fields(data)
    _signal_sanity(f)
    now = now_ir()
    no = share_store.next_signal_no()
    sig = {"id": uuid.uuid4().hex[:10], "no": no, **f, "note": f.get("note", ""),
           "special": bool(data.get("special")),
           "created_at": now.isoformat(), "day": now.date().isoformat(), "status": "open",
           "result": None, "exit_price": None, "pnl_per_lot": None, "pips": None, "r_multiple": None,
           "closed_at": None}
    share_store.create_signal(sig)
    return sig


def share_signal_update(sid: str, data: dict) -> dict:
    sig = share_store.get_signal(sid)
    if not sig:
        raise ShareError("سیگنال یافت نشد")
    if sig["status"] != "open":
        raise ShareError("فقط سیگنال باز قابل ویرایش است")
    f = _clean_signal_fields(data, partial=True)
    merged = {**sig, **f}
    _signal_sanity(merged)
    share_store.update_signal(sid, f)
    return share_store.get_signal(sid)


def _archive_result(result: str, pnl_per_lot: float) -> str:
    """نگاشت نتیجه‌ی سیگنال سهم به نتیجه‌ی آرشیو (win/loss/be)."""
    if result == "be": return "be"
    return "win" if (pnl_per_lot or 0) > 0 else ("loss" if (pnl_per_lot or 0) < 0 else "be")


def share_signal_close(sid: str, result: str, price=None) -> dict:
    sig = share_store.get_signal(sid)
    if not sig:
        raise ShareError("سیگنال یافت نشد")
    if sig["status"] != "open":
        raise ShareError("این سیگنال قبلاً بسته شده است")
    cfg = share_store.get_config()
    result = str(result or "").lower()
    try:
        ex = signal_exit_price(sig, result, price)
    except Exception:
        raise ShareError("نتیجه یا قیمت خروج نامعتبر است")
    m = signal_metrics(sig, ex, cfg)
    fields = {"status": "closed", "result": result, "exit_price": ex, "closed_at": now_ir().isoformat(), **m}
    share_store.update_signal(sid, fields)
    sig = share_store.get_signal(sid)
    # (الف) بلافاصله و خودکار: معامله در آرشیو/کارنامه ثبت شود (همان ساختار هفتگی‌ی موجود)
    try:
        storage.create_trade({
            "week_start": storage.week_monday(sig["day"]),
            "day": _d.fromisoformat(sig["day"]).weekday() + 1,
            "hashtag": f"#share-{sig.get('no', '')}",
            "symbol": sig["symbol"], "direction": sig["direction"],
            "result": _archive_result(result, sig.get("pnl_per_lot") or 0.0),
            "pips": sig.get("pips"), "reward": sig.get("r_multiple"),
            "note": (f"سیگنال سهم #{sig.get('no', '')}" + (" · ویژه" if sig.get("special") else ""))[:300],
            "before_image": "", "after_image": "",
        })
        log.info(f"📚 signal #{sig.get('no')} archived to weekly journal")
    except Exception as e:
        log.error(f"archive signal #{sid}: {e}")
    return sig


def share_signal_void(sid: str) -> dict:
    sig = share_store.get_signal(sid)
    if not sig:
        raise ShareError("سیگنال یافت نشد")
    if sig["status"] == "void":
        return sig
    share_store.update_signal(sid, {"status": "void", "closed_at": now_ir().isoformat()})
    return share_store.get_signal(sid)


def share_is_taken(marks: dict, sid: str, cfg: dict) -> bool:
    if sid in marks:
        return bool(marks[sid])
    return bool(cfg.get("unmarked_counts_as_taken"))


def share_set_mark(uid: int, sid: str, taken: bool) -> dict:
    acc = share_store.get_account(uid)
    if not acc or acc.get("status") != "active":
        raise ShareError("حساب شراکت در سود فعال نداری")
    sig = share_store.get_signal(sid)
    if not sig or sig.get("status") == "void":
        raise ShareError("سیگنال معتبر نیست")
    if str(sig.get("day")) <= str(acc.get("settled_through") or ""):
        raise ShareError("دوره‌ی این سیگنال قبلاً تسویه شده است")
    if str(sig.get("day")) < str((_iso_dt(acc.get("joined_at")) or now_ir()).date().isoformat()):
        raise ShareError("این سیگنال مربوط به قبل از عضویت شماست")
    share_store.set_mark(uid, sid, bool(taken))
    return sig


def share_user_signal_rows(uid: int, limit: int = 40) -> list:
    cfg = share_store.get_config()
    acc = share_store.get_account(uid)
    marks = share_store.get_marks(uid)
    lot = share_user_lot(acc, cfg) if acc else 0.0
    joined = (_iso_dt(acc.get("joined_at")) or now_ir()).date().isoformat() if acc else "9999"
    rows = []
    for s in share_store.list_signals(limit=limit):
        if s.get("status") == "void":
            continue
        taken = share_is_taken(marks, s["id"], cfg)
        pnl = None
        if s.get("status") == "closed" and taken and s.get("pnl_per_lot") is not None:
            pnl = user_trade_pnl(s["pnl_per_lot"], lot)
        rows.append({
            "id": s["id"], "no": s.get("no"), "symbol": s["symbol"], "direction": s["direction"],
            "entry": s["entry"], "sl": s["sl"], "tps": s.get("tps") or [], "note": s.get("note", ""),
            "special": bool(s.get("special")),
            "status": s["status"], "result": s.get("result"), "exit_price": s.get("exit_price"),
            "pips": s.get("pips"), "r_multiple": s.get("r_multiple"), "pnl_per_lot": s.get("pnl_per_lot"),
            "created_at": s["created_at"], "closed_at": s.get("closed_at"), "day": s.get("day"),
            "mark": marks.get(s["id"]), "taken": taken, "my_pnl": pnl,
            "markable": bool(acc and acc.get("status") == "active"
                             and str(s.get("day")) > str(acc.get("settled_through") or "")
                             and str(s.get("day")) >= joined),
        })
    return rows


# ── تسویه ─────────────────────────────────────────────────────────────
def _periods_to_settle(acc: dict, today: _d) -> list:
    start = _d.fromisoformat(acc.get("settled_through") or (today - _td(days=1)).isoformat()) + _td(days=1)
    out, seen = [], set()
    d = start
    while d < today:
        key, ps, pe = period_bounds(d, acc["period"])
        if pe < today and key not in seen:
            seen.add(key)
            out.append((key, max(ps, start), pe))
        d += _td(days=1)
    return out


def settle_account(acc: dict, cfg: dict, today: _d = None, events: list = None) -> list:
    """دوره‌های کامل‌شده‌ی یک حساب را تسویه می‌کند؛ لیست دوره‌های ثبت‌شده را برمی‌گرداند."""
    today = today or _today_ir()
    events = events if events is not None else []
    if acc.get("status") not in ("active", "suspended"):
        return []
    uid = acc["uid"]
    now = now_ir()
    grace_h = float(cfg.get("open_signal_grace_hours", 48))
    joined_day = (_iso_dt(acc.get("joined_at")) or now).date().isoformat()
    marks = share_store.get_marks(uid)
    lot = share_user_lot(acc, cfg)
    tier = acc["tier"]
    carry, since = float(acc.get("loss_carry") or 0.0), acc.get("loss_since")
    pending = float(acc.get("pending_fee") or 0.0)
    settled_through = acc.get("settled_through")
    trial_until = _d.fromisoformat(acc["trial_until"]) if acc.get("trial_until") else None
    discount_units = share_discount_units(acc, cfg)   # تخفیف اعتبار + رفرال (واحد درصد)
    done = []

    with _SHARE_OP_LOCK:
        for key, ps, pe in _periods_to_settle(acc, today):
            sigs = [s for s in share_store.list_signals({"day": {"$gte": ps.isoformat(), "$lte": pe.isoformat()}}, reverse=False)
                    if s.get("status") != "void" and str(s.get("day")) >= joined_day]
            blocked = False
            gross, trades = 0.0, 0
            for s in sigs:
                if s["status"] == "open":
                    if _days_since(s["created_at"], now) * 24 > grace_h:
                        continue          # سیگنال بازِ کهنه از محاسبه حذف می‌شود
                    blocked = True
                    break
                if not share_is_taken(marks, s["id"], cfg):
                    continue
                gross += user_trade_pnl(s.get("pnl_per_lot") or 0.0, lot)
                trades += 1
            if blocked:
                break                       # تا بسته‌شدن سیگنال صبر کن؛ دوره‌های بعدی هم منتظر می‌مانند
            waived = bool(trial_until and pe <= trial_until)
            row = apply_period(cfg, tier, acc["period"], carry, since, gross, pe, waived=waived,
                               discount_units=discount_units)
            carry, since = row["carry_after"], row["loss_since"]
            led = {"uid": uid, "period_key": key, "period": acc["period"], "period_start": ps.isoformat(),
                   "period_end": pe.isoformat(), "tier": tier, "lot": lot, "trades": trades,
                   "settled_at": now.isoformat(), **{k: row[k] for k in (
                       "gross", "carry_before", "expired_carry", "taxable", "pct", "reduced", "fee", "waived")},
                   "carry_after": carry}
            if share_store.add_period(led):
                pending += row["fee"]
                done.append(led)
            settled_through = pe.isoformat()
            if trades or row["fee"] or row["expired_carry"]:
                events.append({"kind": "period", "uid": uid, "row": led})

        upd = {"loss_carry": round(carry, 2), "loss_since": since, "pending_fee": round(pending, 2),
               "settled_through": settled_through}
        inv = None
        if pending >= float(cfg.get("min_invoice", 1.0)) and pending > 0:
            # مبلغ یکتا: فراکشن سنتِ مخصوص کاربر تا پرداخت‌ها قابل تفکیک/تطبیق باشد
            unique_amt = round(round(pending, 2) + (int(uid) % 100) / 100.0, 2)
            inv = {"id": uuid.uuid4().hex[:10], "uid": uid, "amount": unique_amt, "base_amount": round(pending, 2),
                   "periods": [p["period_key"] for p in done] or [], "status": "unpaid",
                   "created_at": now.isoformat(),
                   "due_at": (now + _td(hours=int(cfg.get("due_hours", 48)))).isoformat(),
                   "reminded": False, "tx_id": "", "note": ""}
            share_store.create_invoice(inv)
            upd["pending_fee"] = 0.0
            events.append({"kind": "invoice", "uid": uid, "invoice": inv})
        share_store.save_account(uid, upd)
    return done


def settle_all(events: list = None) -> list:
    cfg = share_store.get_config()
    events = events if events is not None else []
    today = _today_ir()
    for acc in share_store.list_accounts({"status": {"$in": ["active", "suspended"]}}):
        try:
            settle_account(acc, cfg, today, events)
        except Exception as e:
            log.error(f"settle {acc.get('uid')}: {e}")
    return events


# ── صورتحساب‌ها ───────────────────────────────────────────────────────
def share_invoice_submit(uid: int, iid: str, tx_id: str) -> dict:
    inv = share_store.get_invoice(iid)
    if not inv or inv["uid"] != uid:
        raise ShareError("صورتحساب یافت نشد")
    if inv["status"] not in ("unpaid", "submitted"):
        raise ShareError("این صورتحساب قابل ثبت پرداخت نیست")
    tx_id = str(tx_id or "").strip()[:120]
    if len(tx_id) < 8:
        raise ShareError("شناسه‌ی تراکنش (TXID) را کامل بفرست")
    share_store.update_invoice(iid, {"status": "submitted", "tx_id": tx_id, "submitted_at": now_ir().isoformat()})
    return share_store.get_invoice(iid)


def _restore_if_clear(uid: int):
    """اگر تعلیق به‌خاطر صورتحساب بوده و دیگر بدهی سررسیدگذشته‌ای نیست، دسترسی برگردد."""
    acc = share_store.get_account(uid)
    if not acc or acc.get("status") != "suspended":
        return False
    now = now_ir()
    for i in share_store.list_invoices({"uid": uid}):
        if i["status"] == "unpaid" and (_iso_dt(i.get("due_at")) or now) < now:
            return False
    share_store.save_account(uid, {"status": "active", "suspended_reason": ""})
    share_grant_access(uid, force=True)
    return True


def share_invoice_resolve(iid: str, action: str, note: str = "") -> dict:
    inv = share_store.get_invoice(iid)
    if not inv:
        raise ShareError("صورتحساب یافت نشد")
    cfg = share_store.get_config()
    now = now_ir()
    if action == "approve":
        share_store.update_invoice(iid, {"status": "paid", "paid_at": now.isoformat(), "note": note[:200]})
    elif action == "waive":
        share_store.update_invoice(iid, {"status": "waived", "paid_at": now.isoformat(), "note": note[:200]})
    elif action == "reject":
        share_store.update_invoice(iid, {"status": "unpaid", "tx_id": "", "note": note[:200] or "تراکنش تأیید نشد",
                                         "due_at": (now + _td(hours=int(cfg.get("due_hours", 48)))).isoformat(),
                                         "reminded": False})
    else:
        raise ShareError("عملیات نامعتبر")
    restored = _restore_if_clear(inv["uid"])
    return {"invoice": share_store.get_invoice(iid), "restored": restored}


def share_invoice_tick(events: list = None) -> list:
    """یادآوری و تعلیق بابت صورتحساب‌های پرداخت‌نشده."""
    cfg = share_store.get_config()
    events = events if events is not None else []
    now = now_ir()
    remind_h = float(cfg.get("remind_hours", 24))
    for inv in share_store.list_invoices({"status": "unpaid"}):
        created = _iso_dt(inv.get("created_at")) or now
        due = _iso_dt(inv.get("due_at")) or now
        if not inv.get("reminded") and (now - created).total_seconds() >= remind_h * 3600 and now < due:
            share_store.update_invoice(inv["id"], {"reminded": True})
            events.append({"kind": "invoice_reminder", "uid": inv["uid"], "invoice": inv})
        if now >= due:
            acc = share_store.get_account(inv["uid"])
            if acc and acc.get("status") == "active":
                share_store.save_account(inv["uid"], {"status": "suspended", "suspended_reason": "invoice_overdue"})
                share_cut_access(inv["uid"])
                events.append({"kind": "suspended", "uid": inv["uid"], "invoice": inv})
    return events


def share_admin_set_suspend(uid: int, suspend: bool) -> dict:
    acc = share_store.get_account(uid)
    if not acc:
        raise ShareError("حساب یافت نشد")
    if suspend:
        share_store.save_account(uid, {"status": "suspended", "suspended_reason": "admin"})
        share_cut_access(uid)
    else:
        share_store.save_account(uid, {"status": "active", "suspended_reason": ""})
        share_grant_access(uid, force=True)
    return share_store.get_account(uid)


# ── نمای کلی برای ادمین/کاربر ─────────────────────────────────────────
def share_state_for_user(uid: int) -> dict:
    cfg = share_store.get_config()
    acc = share_store.get_account(uid)
    active = bool(acc and acc.get("status") in ("active", "suspended"))
    state = {
        "enabled": bool(cfg.get("share_enabled")), "sub_enabled": bool(cfg.get("sub_enabled")),
        "config": {
            "tiers": cfg["tiers"], "period_mult": cfg["period_mult"], "trial_days": cfg["trial_days"],
            "loss_pct_reduction": cfg["loss_pct_reduction"], "min_pct": cfg["min_pct"],
            "loss_expire_days": cfg["loss_expire_days"], "min_invoice": cfg["min_invoice"],
            "due_hours": cfg["due_hours"], "tier_lock_days": cfg["tier_lock_days"],
            "period_lock_days": cfg["period_lock_days"], "track_lock_days": cfg["track_lock_days"],
            "unmarked_counts_as_taken": cfg["unmarked_counts_as_taken"],
            "pay_info": cfg.get("pay_info") or "",
        },
        "account": share_account_view(acc, cfg) if active else None,
        "signals": [], "invoices": [], "periods": [], "totals": {},
    }
    if active:
        sigs = share_user_signal_rows(uid)
        state["signals"] = sigs
        state["invoices"] = share_store.list_invoices({"uid": uid}, limit=20)
        periods = share_store.list_periods(uid, limit=30)
        state["periods"] = periods
        today = _today_ir().isoformat()
        state["totals"] = {
            "today_pnl": _money(sum(s["my_pnl"] or 0 for s in sigs if s["day"] == today)),
            "paid_total": _money(sum(float(i.get("amount") or 0) for i in state["invoices"] if i["status"] == "paid")),
            "owed_total": _money(sum(float(i.get("amount") or 0) for i in state["invoices"] if i["status"] in ("unpaid", "submitted"))),
            "gross_total": _money(sum(float(p.get("gross") or 0) for p in periods)),
        }
        # فاز ۲ و ۳: وضعیت اعتبارسنجی و رفرال کاربر
        try:
            state["verify"] = trust_state_for_user(uid)
        except Exception as e:
            log.warning(f"trust_state_for_user: {e}")
        try:
            state["referral"] = referral_state_for_user(uid)
        except Exception as e:
            log.warning(f"referral_state_for_user: {e}")
    return state


def share_admin_overview() -> dict:
    accounts = share_store.list_accounts()
    invoices = share_store.list_invoices()
    users = {}
    rows = []
    for a in accounts[:300]:
        u = storage.get_user(a["uid"]) or {}
        rows.append({"uid": a["uid"], "name": _tg_name(u), "username": u.get("username", ""), "tier": a.get("tier"),
                     "period": a.get("period"), "status": a.get("status"), "login": a.get("login", ""),
                     "credit": int(a.get("credit", 50) or 0),
                     "loss_carry": _money(a.get("loss_carry")), "joined_at": a.get("joined_at"),
                     "reason": a.get("suspended_reason", "")})
    unpaid = [i for i in invoices if i["status"] in ("unpaid", "submitted")]
    return {
        "counts": {"active": len([a for a in accounts if a.get("status") == "active"]),
                   "suspended": len([a for a in accounts if a.get("status") == "suspended"]),
                   "left": len([a for a in accounts if a.get("status") == "left"])},
        "money": {"paid": _money(sum(float(i["amount"]) for i in invoices if i["status"] == "paid")),
                  "unpaid": _money(sum(float(i["amount"]) for i in unpaid)),
                  "submitted": len([i for i in invoices if i["status"] == "submitted"])},
        "accounts": rows,
    }


def share_invoices_admin(status: str = "", limit: int = 100) -> list:
    flt = {"status": status} if status else None
    out = []
    for i in share_store.list_invoices(flt, limit=limit):
        u = storage.get_user(i["uid"]) or {}
        out.append({**i, "name": _tg_name(u), "username": u.get("username", "")})
    return out
