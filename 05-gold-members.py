# -*- coding: utf-8 -*-
# ═══ 05-gold-members ═══
# سرویس اعضا (همگی همگام/sync و بدون تلگرام): تنظیمات، نقش‌ها، سابقه‌ی رویدادها،
# ثبت‌نام، اعتبارسنجی و اعتبارسنجی مجدد، گروه کارمزدی، لات ثابت و درخواست‌های تغییر.

class GoldError(Exception):
    """خطای قابل‌نمایش به مدیر/کاربر؛ متن از مخزن مرکزی گرفته می‌شود."""
    def __init__(self, key: str, **kw):
        self.key = key
        self.text = t(key, **kw)
        super().__init__(self.text)


# ══════════════════════════════════════════════════════════════════════
# تنظیمات
# ══════════════════════════════════════════════════════════════════════
_settings_cache = {"at": 0.0, "v": None}

def cfg() -> dict:
    """تنظیمات فعلی = پیش‌فرض‌ها + مقادیر ذخیره‌شده (کش ۵ ثانیه‌ای)."""
    if _settings_cache["v"] is None or time.time() - _settings_cache["at"] > 5:
        doc = storage.settings.get({"key": "main"}) or {}
        vals = _settings_defaults()
        vals.update(doc.get("values", {}))
        # مهاجرت تنظیم قدیمی: گروه بالاتر از ۵۰۰ دلار اکنون نرخ پیش‌فرض قطعی ۱۰٪ دارد.
        if vals.get("fee_pct_high") is None:
            vals["fee_pct_high"] = 10.0
        _settings_cache.update(at=time.time(), v=vals)
    return dict(_settings_cache["v"])


def _coerce_setting(typ: str, raw):
    s = str(raw).strip()
    if typ.endswith("?") and s.lower() in ("none", "null", "-", "خالی", ""):
        return None
    base = typ.rstrip("?")
    if base in ("float", "int"):
        n = norm_number(s)
        if n is None:
            raise ValueError("عدد معتبر نیست")
        return float(n) if base == "float" else int(n)
    if base == "bool":
        if s.lower() in ("1", "true", "yes", "on", "بله"): return True
        if s.lower() in ("0", "false", "no", "off", "خیر"): return False
        raise ValueError("فقط بله/خیر (1 یا 0)")
    return s


_CLEARABLE_TEXT_SETTINGS = {                       # متن‌های دلخواه: «-» یعنی برگشت به پیش‌فرض؛ مقدار = حداکثر طول
    "channel_notice_text": 700, "card_notice_title": 28, "card_notice_note": 170,
    "card_notice_cta": 34, "card_notice_warn": 190, "card_notice_foot": 40, "card_notice_cap": 24, "channel_link": 200,
}


def set_setting(key: str, raw, actor: int):
    if key not in SETTINGS_SCHEMA:
        raise GoldError("err_setting_unknown")
    typ = SETTINGS_SCHEMA[key][0]
    try:
        val = _coerce_setting(typ, raw)
        if key == "timezone":
            ZoneInfo(val)
        if key == "day_start_hour" and not 0 <= val <= 23:
            raise ValueError("بین ۰ تا ۲۳")
        if key in _CLEARABLE_TEXT_SETTINGS and val == "-":
            val = ""
        if key in _CLEARABLE_TEXT_SETTINGS and len(val) > _CLEARABLE_TEXT_SETTINGS[key]:
            raise ValueError(f"حداکثر {_CLEARABLE_TEXT_SETTINGS[key]} نویسه")
        if key == "channel_link" and val and not re.match(r"^(https?://)?t\.me/\S+$|^@\w{4,}$", val):
            raise ValueError("لینک t.me یا @یوزرنیم کانال")
        if key == "channel_post_mode" and val not in ("notice", "teaser"):
            raise ValueError("فقط notice یا teaser")
        if key == "card_lang" and val not in ("fa", "en", "mix"):
            raise ValueError("فقط fa یا en یا mix")
        if key == "card_footer" and val is not None and len(val) > 60:
            raise ValueError("حداکثر ۶۰ نویسه")
        if key in ("lot_step", "btc_lot_step", "btc_lot_min", "btc_lot_max", "btc_contract_size",
                   "btc_pip_size", "btc_ref_gold_stop") and val <= 0:
            raise ValueError("باید بزرگ‌تر از صفر باشد")
        if (key.startswith("fee_pct") or key == "referral_pct") and val is not None and not 0 <= val <= 100:
            raise ValueError("بین ۰ تا ۱۰۰")
    except Exception as e:
        msg = str(e)
        raise GoldError("err_setting_value", detail=msg if re.search(r"[\u0600-\u06FF]", msg) else "مقدار واردشده معتبر نیست")
    old = cfg().get(key)
    doc = storage.settings.get({"key": "main"}) or {}
    values = dict(doc.get("values", {}))
    values[key] = val
    storage.settings.upsert({"key": "main"}, {"values": values})
    _settings_cache["v"] = None
    audit(actor, "setting.change", key, {"old": old, "new": val})
    return val


# ══════════════════════════════════════════════════════════════════════
# نقش‌ها و سابقه
# ══════════════════════════════════════════════════════════════════════
def role_of(uid: int) -> Optional[str]:
    if uid in OWNER_IDS: return "owner"
    if uid in REVIEWER_IDS: return "reviewer"
    return None

def can(uid: int, perm: str) -> bool:
    perms = ROLE_PERMS.get(role_of(uid) or "", set())
    return "*" in perms or perm in perms

def audit(actor, action: str, target: str, data: dict = None):
    """سابقه‌ی غیرقابل‌حذف؛ هیچ تابعی برای حذف/ویرایش این مجموعه وجود ندارد."""
    storage.audit.insert({"at": now_iso(), "actor": actor, "action": action,
                          "target": str(target), "data": data or {}})


# ══════════════════════════════════════════════════════════════════════
# زمان و روز معاملاتی
# ══════════════════════════════════════════════════════════════════════
def trading_day(dt: datetime = None) -> str:
    s = cfg()
    return trading_day_of(dt or utcnow(), s["timezone"], s["day_start_hour"])

def day_bounds(day: str):
    s = cfg()
    return day_bounds_utc(day, s["timezone"], s["day_start_hour"])

def fmt_dt(value) -> str:
    """نمایش زمان به منطقه‌ی زمانی تنظیم‌شده، با قالب ثابت."""
    if not value:
        return "—"
    dt = parse_iso(value) if isinstance(value, str) else value
    return jalali_str(dt.astimezone(ZoneInfo(cfg()["timezone"])).strftime("%Y-%m-%d %H:%M"))   # تاریخ شمسی

def fmt_time(value) -> str:
    """فقط ساعت و دقیقه به وقت منطقه‌ی زمانی تنظیم‌شده (برای پست کانال)."""
    if not value:
        return "—"
    dt = parse_iso(value) if isinstance(value, str) else value
    return dt.astimezone(ZoneInfo(cfg()["timezone"])).strftime("%H:%M")

def fmt_money(x) -> str:
    v = q2(x)
    return f"-${abs(v):,.2f}" if v < 0 else f"${v:,.2f}"

def fmt_pnl(x) -> str:
    v = q2(x)
    if v > 0:
        return f"▲ +${v:,.2f}"
    return f"▼ {fmt_money(v)}" if v < 0 else fmt_money(v)

def fmt_price(x) -> str:
    return f"{D(x):.2f}"

def fmt_lot(x) -> str:
    return f"{D(x):.2f}"

def fmt_pips(x, signed: bool = False) -> str:
    """پیپ: بدون اعشار اگر گرد باشد (45)، وگرنه یک رقم (45.5)؛ signed ⇒ علامت + / − هم نشان داده می‌شود."""
    v = D(x).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    body = f"{abs(v):f}"
    if body.endswith(".0"):
        body = body[:-2]
    if v > 0 and signed:
        return f"+{body}"
    return f"-{body}" if v < 0 else body

def fmt_rr(x) -> str:
    """نسبت ریسک به ریوارد به شکل 1:2 یا 1:1.7؛ نامشخص ⇒ —"""
    if x is None:
        return "—"
    body = f"{D(x).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP):f}"
    if body.endswith(".0"):
        body = body[:-2]
    return f"1:{body}"

def fmt_pct(x) -> str:
    if x is None:
        return "تعیین نشده"
    v = D(x).normalize()
    return f"{v:f}٪"


# ══════════════════════════════════════════════════════════════════════
# کاربران
# ══════════════════════════════════════════════════════════════════════
def _new_user(uid: int, username: str, full_name: str) -> dict:
    return {
        "uid": uid, "username": username or "", "full_name": full_name or "",
        "created_at": now_iso(),
        "reg_step": None,                # balance → lot → video → consent → done
        "validation": "draft",           # draft | pending | approved | resubmit | rejected | suspended
        "prev_validation": None,
        "declared_balance": None, "verified_balance": None,
        "lot": None, "fee_group": None, "fee_pct": None,
        "pending_change": None,          # {lot?, fee_pct?, fee_group?, effective_day}
        "warnings": 0, "restricted": False, "restrict_reason": "",
        "consent_version": None, "submitted_at": None,
        "approved_at": None, "last_verified_at": None,
        "awaiting": None,                # ورودی بعدی مورد انتظار از این کاربر
        "referrer": None, "referred_at": None,   # معرف مستقیم (یک‌بار ثبت می‌شود و تغییر نمی‌کند)
    }

def ensure_user(uid: int, username: str = "", full_name: str = "") -> dict:
    u = storage.users.get({"uid": uid})
    if u:
        upd = {}
        if username and u.get("username") != username: upd["username"] = username
        if full_name and u.get("full_name") != full_name: upd["full_name"] = full_name
        if upd:
            storage.users.update({"uid": uid}, set=upd)
            u.update(upd)
        return u
    doc = _new_user(uid, username, full_name)
    try:
        storage.users.insert(doc)
    except DuplicateError:
        return storage.users.get({"uid": uid})
    return doc

def get_user(uid: int) -> Optional[dict]:
    return storage.users.get({"uid": uid})

def need_user(uid: int) -> dict:
    u = get_user(uid)
    if not u:
        raise GoldError("err_user_not_found")
    return u

def patch_user(uid: int, **fields) -> dict:
    storage.users.update({"uid": uid}, set=fields)
    updated = get_user(uid)
    # تغییر هرکدام از این فیلدها کارت اختصاصی را عوض می‌کند؛ پیش‌ساخت در پس‌زمینه صف می‌شود.
    if updated and set(fields).intersection({"full_name", "username", "declared_balance", "verified_balance", "lot", "fee_pct"}):
        refresh = globals().get("schedule_referral_card_refresh")
        if refresh:
            refresh(uid)
    return updated

def set_awaiting(uid: int, value: Optional[dict]):
    storage.users.update({"uid": uid}, set={"awaiting": value})

def user_label(u: dict) -> str:
    """برچسب متنی ساده (برای دکمه‌ها): نام + @یوزرنیم؛ بدون نام، شناسه‌ی عددی."""
    if not u:
        return "—"
    name = u.get("full_name") or str(u.get("uid") or "—")
    return f"{name} @{u['username']}" if u.get("username") else name

def user_ref(u: Optional[dict] = None, uid: Optional[int] = None, full: bool = False) -> Raw:
    """نمایش خوانا برای ادمین داخل پیام‌ها (HTML):
    • کاربر یوزرنیم دارد  → @یوزرنیم (با full=True: نام + @یوزرنیم)
    • یوزرنیم ندارد       → لینک مستقیم پروفایل (tg://user?id=…) با نام او
    فقط شناسه‌ی عددی داده شود، کاربر از دیتابیس خوانده می‌شود؛ اگر پیدا نشد، لینک با خود شناسه."""
    if u is None and uid is not None:
        u = get_user(uid)
    uid = (u or {}).get("uid", uid)
    if uid is None:
        return Raw("—")
    if u and u.get("username"):
        handle = "@" + _html.escape(str(u["username"]))
        name = u.get("full_name")
        return Raw(f"{_html.escape(name)} {handle}" if (full and name) else handle)
    name = (u or {}).get("full_name") or str(uid)
    return Raw(f'<a href="tg://user?id={int(uid)}">{_html.escape(name)}</a>')

def overdue_count(uid: int) -> int:
    return storage.invoices.count({"uid": uid, "status": "Overdue"})

def access_state(u: Optional[dict]) -> str:
    """ok | not_registered | pending | resubmit | rejected | suspended | restricted | overdue"""
    if not u or u.get("validation") in (None, "draft"):
        return "not_registered"
    v = u["validation"]
    if v != "approved":
        return v
    if u.get("restricted"):
        return "restricted"
    if cfg()["block_on_overdue"] and overdue_count(u["uid"]) > 0:
        return "overdue"
    return "ok"

def profile_for_day(u: dict, day: str) -> dict:
    """لات و نرخ معتبر برای یک روز؛ تغییرهای در انتظار از روز مؤثر به بعد اعمال می‌شوند."""
    pc = u.get("pending_change")
    if pc and pc.get("effective_day", "9999") <= day:
        upd = {k: pc[k] for k in ("lot", "fee_pct", "fee_group") if k in pc}
        upd["pending_change"] = None
        u = patch_user(u["uid"], **upd)
    return u

def _schedule_change(u: dict, **changes) -> str:
    """تغییر لات/نرخ فقط برای مشارکت‌های آینده: مؤثر از روز معاملاتی بعد."""
    eff = next_day(trading_day())
    pc = dict(u.get("pending_change") or {})
    pc.update(changes)
    pc["effective_day"] = eff
    patch_user(u["uid"], pending_change=pc)
    return eff


def group_label(key) -> str:
    """نام گروه کارمزدی مطابق مبنای فعلی (لات یا موجودی) و آستانه‌های تنظیم‌شده."""
    s = cfg()
    if s.get("fee_basis") == "lot":
        a, b = _lotfmt(s["fee_lot_tier1_max"]), _lotfmt(s["fee_lot_tier2_max"])
        labels = {"low": f"لات تا {a}", "mid": f"لات بیشتر از {a} تا {b}", "high": f"لات بیشتر از {b}"}
    else:
        a, b = s["fee_tier1_max"], s["fee_tier2_max"]
        labels = {"low": f"موجودی کمتر از {a:g} دلار", "mid": f"موجودی {a:g} تا {b:g} دلار",
                  "high": f"موجودی بالاتر از {b:g} دلار"}
    return _latin_digits(labels.get(key, "—"))


def fee_tiers_text() -> str:
    """خطوط نرخ کارمزد برای متن قوانین/ثبت‌نام، مطابق تنظیمات فعلی."""
    s = cfg()
    out = []
    for key in ("low", "mid", "high"):
        pct = s.get(f"fee_pct_{key}")
        out.append(f"— {group_label(key)}: {_latin_digits(fmt_pct(pct)) if pct is not None else '—'}")
    return "\n".join(out)


def lot_range_for(balance):
    """(حداقل، حداکثر) لات مجاز برای یک موجودی، آماده‌ی نمایش."""
    lo, hi = lot_bounds_for_balance(balance, cfg())
    return _lotfmt(lo), _lotfmt(hi)


# ══════════════════════════════════════════════════════════════════════
# ثبت‌نام (بخش ۳، ۴، ۵)
# ══════════════════════════════════════════════════════════════════════
def reg_begin(uid: int):
    u = need_user(uid)
    if u["validation"] == "draft":
        patch_user(uid, reg_step="balance")

def reg_reset(uid: int) -> bool:
    """پاک‌کردن اطلاعات ثبت‌نام نیمه‌کاره تا کاربر از متن استارت دوباره شروع کند."""
    u = need_user(uid)
    if u["validation"] not in ("draft", "rejected"):
        return False
    patch_user(uid, validation="draft", reg_step=None, declared_balance=None, lot=None,
               consent_version=None, submitted_at=None)
    return True

def reg_balance(uid: int, text: str):
    """None اگر موفق؛ وگرنه (کلید_خطا, پارامترها)."""
    n = norm_number(text)
    if n is None or n <= 0:
        return "err_balance", {}
    patch_user(uid, declared_balance=float(n), reg_step="lot")
    return None

def reg_lot(uid: int, text: str):
    u = need_user(uid)
    n = norm_number(text)
    if n is None:
        return "err_lot_invalid", {}
    err = validate_lot(n, u["declared_balance"], cfg())
    if err:
        return err
    patch_user(uid, lot=float(n), reg_step="video")
    return None

def reg_video(uid: int, file_id: str, unique_id: str, duration: int) -> Optional[str]:
    """'initial' | 'recheck' | None (ویدئو در این وضعیت مورد انتظار نبود)."""
    u = need_user(uid)
    base = {"file_id": file_id, "file_unique_id": unique_id, "duration": duration,
            "submitted_at": now_iso(), "status": "submitted",
            "declared_balance": u.get("declared_balance"), "declared_lot": u.get("lot")}
    if u.get("reg_step") == "video":
        storage.validations.insert({"vid": new_id("V"), "uid": uid, "kind": "initial",
                                    "reason": "", "requested_at": base["submitted_at"],
                                    "deadline": None, **base})
        patch_user(uid, reg_step="consent")
        return "initial"
    if u["validation"] == "resubmit":
        req = storage.validations.get({"uid": uid, "kind": "recheck", "status": "requested"},
                                      sort=("requested_at", -1))
        if req:
            storage.validations.update({"vid": req["vid"]}, set=base)
            patch_user(uid, validation="pending", submitted_at=now_iso())
            return "recheck"
    return None

def reg_consent(uid: int) -> dict:
    """پذیرش یک‌باره‌ی تعهدات با شناسه کاربر، زمان و نسخه/اثر انگشت متن."""
    u = need_user(uid)
    if u.get("reg_step") != "consent":
        raise GoldError("err_bad_state", detail="مرحله پذیرش قوانین فعال نیست")
    text_hash = hashlib.sha256(TEXTS["rules"].encode("utf-8")).hexdigest()
    try:
        storage.consents.insert({"uid": uid, "version": CONSENT_VERSION, "text_hash": text_hash,
                                 "accepted_at": now_iso()})
    except DuplicateError:
        pass
    return patch_user(uid, reg_step="done", validation="pending",
                      consent_version=CONSENT_VERSION, submitted_at=now_iso())

def latest_validation(uid: int, status: str = None) -> Optional[dict]:
    flt = {"uid": uid}
    if status:
        flt["status"] = status
    return storage.validations.get(flt, sort=("requested_at", -1))


# ══════════════════════════════════════════════════════════════════════
# تصمیم‌های ادمین روی عضویت (همه با سابقه)
# ══════════════════════════════════════════════════════════════════════
def approve_user(uid: int, actor: int, balance=None, fee_pct=None) -> dict:
    u = need_user(uid)
    if u["validation"] != "pending":
        raise GoldError("err_bad_state", detail="فقط درخواست «در انتظار بررسی» قابل تأیید است")
    if not u.get("consent_version"):
        raise GoldError("err_no_consent")
    s = cfg()
    verified = D(balance) if balance is not None else D(u["declared_balance"])
    grp = fee_group(verified, s, u.get("lot"))
    pct = D(fee_pct) if fee_pct is not None else grp["pct"]
    if pct is None:
        raise GoldError("err_group_pct_unset", uid=uid)
    err = validate_lot(u["lot"], verified, s)
    if err:
        raise GoldError("err_bad_state", detail=t(err[0], **err[1]))
    upd = {"validation": "approved", "verified_balance": float(verified),
           "approved_at": u.get("approved_at") or now_iso(), "last_verified_at": now_iso()}
    if u.get("fee_pct") is None:                      # تأیید اولیه: نرخ فوراً در پروفایل ثبت می‌شود
        upd.update(fee_pct=float(pct), fee_group=grp["key"])
    elif float(pct) != u["fee_pct"]:                  # تأیید مجدد: تغییر نرخ فقط برای آینده
        _schedule_change(u, fee_pct=float(pct), fee_group=grp["key"])
    patch_user(uid, **upd)
    v = latest_validation(uid, "submitted")
    if v:
        storage.validations.update({"vid": v["vid"]}, set={"status": "approved", "reviewed_by": actor,
                                                           "reviewed_at": now_iso()})
    audit(actor, "member.approve", uid, {"balance": float(verified), "pct": float(pct), "group": grp["key"]})
    return get_user(uid)

def reject_user(uid: int, actor: int, reason: str) -> dict:
    u = need_user(uid)
    if u["validation"] != "pending":
        raise GoldError("err_bad_state", detail="فقط درخواست «در انتظار بررسی» قابل رد است")
    v = latest_validation(uid, "submitted")
    if v:
        storage.validations.update({"vid": v["vid"]}, set={"status": "rejected", "reviewed_by": actor,
                                                           "reviewed_at": now_iso(), "note": reason})
    patch_user(uid, validation="rejected")
    audit(actor, "member.reject", uid, {"reason": reason})
    return get_user(uid)

def request_revalidation(uid: int, actor: int, reason: str, hours: int = None) -> dict:
    """بررسی مجدد حساب: زمان درخواست، علت، مهلت و نتیجه ثبت می‌شود (بخش ۴)."""
    u = need_user(uid)
    if u["validation"] not in ("approved", "pending", "resubmit"):
        raise GoldError("err_bad_state", detail="این کاربر در وضعیت قابل بررسی مجدد نیست")
    hours = hours or cfg()["resubmit_hours"]
    now = utcnow()
    v = {"vid": new_id("V"), "uid": uid, "kind": "recheck", "reason": reason,
         "requested_at": iso(now), "deadline": iso(now + timedelta(hours=hours)),
         "status": "requested", "file_id": None}
    storage.validations.insert(v)
    patch_user(uid, validation="resubmit")
    audit(actor, "member.recheck", uid, {"reason": reason, "deadline": v["deadline"]})
    return v

def suspend_user(uid: int, actor: int, reason: str) -> dict:
    u = need_user(uid)
    if u["validation"] == "suspended":
        raise GoldError("err_bad_state", detail="کاربر از قبل تعلیق است")
    patch_user(uid, validation="suspended", prev_validation=u["validation"])
    audit(actor, "member.suspend", uid, {"reason": reason})
    return get_user(uid)

def unsuspend_user(uid: int, actor: int) -> dict:
    u = need_user(uid)
    if u["validation"] != "suspended":
        raise GoldError("err_bad_state", detail="کاربر تعلیق نیست")
    patch_user(uid, validation=u.get("prev_validation") or "approved", prev_validation=None)
    audit(actor, "member.unsuspend", uid)
    return get_user(uid)

def warn_user(uid: int, actor: int, reason: str) -> dict:
    need_user(uid)
    storage.users.update({"uid": uid}, inc={"warnings": 1})
    audit(actor, "member.warn", uid, {"reason": reason})
    return get_user(uid)

def restrict_user(uid: int, actor: int, flag: bool, reason: str = "") -> dict:
    need_user(uid)
    patch_user(uid, restricted=flag, restrict_reason=reason if flag else "")
    audit(actor, "member.restrict" if flag else "member.unrestrict", uid, {"reason": reason})
    return get_user(uid)


# ══════════════════════════════════════════════════════════════════════
# موجودی، لات و نرخ (همه فقط برای مشارکت‌های آینده)
# ══════════════════════════════════════════════════════════════════════
def set_verified_balance(uid: int, amount, actor: int) -> dict:
    u = need_user(uid)
    n = norm_number(str(amount))
    if n is None or n <= 0:
        raise GoldError("err_balance")
    lot_now = (u.get("pending_change") or {}).get("lot", u.get("lot"))
    grp = fee_group(n, cfg(), lot_now)
    patch_user(uid, verified_balance=float(n), last_verified_at=now_iso())
    if u["validation"] == "approved" and u.get("fee_pct") is not None:
        if grp["pct"] is None:
            raise GoldError("err_group_pct_unset", uid=uid)
        if float(grp["pct"]) != u["fee_pct"] or grp["key"] != u.get("fee_group"):
            _schedule_change(u, fee_pct=float(grp["pct"]), fee_group=grp["key"])
    audit(actor, "member.balance", uid, {"verified": float(n), "group": grp["key"]})
    return get_user(uid)

def set_lot(uid: int, lot, actor: int) -> dict:
    u = need_user(uid)
    n = norm_number(str(lot))
    if n is None:
        raise GoldError("err_lot_invalid")
    balance = u.get("verified_balance") or u.get("declared_balance") or 0
    s = cfg()
    err = validate_lot(n, balance, s)
    if err:
        raise GoldError(err[0], **err[1])
    changes = {"lot": float(n)}
    if u["validation"] == "approved" and s.get("fee_basis") == "lot" and u.get("fee_pct") is not None:
        # گروه کارمزدی تابع لات است؛ فقط اگر نرخ کاربر دستی تغییر نکرده باشد با لات جدید هماهنگ می‌شود
        old_grp = fee_group(balance, s, u.get("lot"))
        new_grp = fee_group(balance, s, n)
        follows_group = old_grp["pct"] is not None and float(old_grp["pct"]) == float(u["fee_pct"])
        if follows_group and new_grp["pct"] is not None and \
                (float(new_grp["pct"]) != float(u["fee_pct"]) or new_grp["key"] != u.get("fee_group")):
            changes.update(fee_pct=float(new_grp["pct"]), fee_group=new_grp["key"])
    eff = _schedule_change(u, **changes) if u["validation"] == "approved" else None
    if eff is None:
        patch_user(uid, lot=float(n))
    audit(actor, "member.lot", uid, {"lot": float(n), "effective_day": eff,
                                     "pct": changes.get("fee_pct")})
    return get_user(uid)

def set_fee_pct(uid: int, pct, actor: int) -> dict:
    u = need_user(uid)
    n = norm_number(str(pct))
    if n is None or n > 100:
        raise GoldError("err_setting_value", detail="درصد باید بین ۰ تا ۱۰۰ باشد")
    eff = _schedule_change(u, fee_pct=float(n)) if u["validation"] == "approved" else None
    if eff is None:
        patch_user(uid, fee_pct=float(n))
    audit(actor, "member.fee", uid, {"pct": float(n), "effective_day": eff})
    return get_user(uid)


# ══════════════════════════════════════════════════════════════════════
# درخواست بررسی/تغییر از سوی کاربر (بخش ۱۶)
# ══════════════════════════════════════════════════════════════════════
def create_request(uid: int, kind: str, text: str):
    """(درخواست, None) یا (None, (کلید_خطا, پارامترها))."""
    u = need_user(uid)
    n = norm_number(text)
    if n is None or n <= 0:
        return None, ("err_balance" if kind == "balance" else "err_lot_invalid", {})
    if kind == "lot":
        err = validate_lot(n, u.get("verified_balance") or u.get("declared_balance") or 0, cfg())
        if err:
            return None, err
    if storage.requests.count({"uid": uid, "type": kind, "status": "pending"}):
        return None, ("request_open_exists", {})
    current = u.get("lot") if kind == "lot" else u.get("verified_balance")
    r = {"rid": new_id("R"), "uid": uid, "type": kind, "value": float(n), "current": current,
         "status": "pending", "created_at": now_iso()}
    storage.requests.insert(r)
    return r, None

def decide_request(rid: str, actor: int, approve: bool, note: str = ""):
    """(درخواست, روز_مؤثر یا None)."""
    r = storage.requests.find_and_update(
        {"rid": rid, "status": "pending"},
        set={"status": "approved" if approve else "rejected", "decided_by": actor,
             "decided_at": now_iso(), "note": note})
    if not r:
        raise GoldError("err_request_unknown")
    eff = None
    if approve:
        try:
            u = set_lot(r["uid"], r["value"], actor) if r["type"] == "lot" \
                else set_verified_balance(r["uid"], r["value"], actor)
        except GoldError:
            storage.requests.update({"rid": rid}, set={"status": "pending"})   # بازگردانی؛ ادمین مشکل را اصلاح کند
            raise
        eff = (u.get("pending_change") or {}).get("effective_day")
    audit(actor, "request.approve" if approve else "request.reject", rid, {"type": r["type"], "value": r["value"]})
    return r, eff

def users_due_recheck() -> list:
    days = cfg()["recheck_days"]
    if not days:
        return []
    limit = iso(utcnow() - timedelta(days=days))
    return [u for u in storage.users.find({"validation": "approved"})
            if (u.get("last_verified_at") or "") < limit]
