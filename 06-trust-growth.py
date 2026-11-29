# -*- coding: utf-8 -*-
# ═══ 06-trust-growth ═══
# فاز ۲: تأیید راستگویی (ویدیوی زنده‌ی روزانه + کد تصادفی + شماره‌ی حساب) و امتیاز اعتبار ۰-۱۰۰.
# فاز ۳: رفرال (کد/لینک دعوت، تخفیف سهم برای هر دو، کارت شریک)، گزارش ماهانه‌ی شفاف برای کانال عمومی،
# کارنامه‌ی عمومی با ضررها. ماژول‌های اختیاری: تشخیص خودکار تراکنش USDT (پشت فلگ، پیش‌فرض خاموش).

import secrets as _secrets

_TRUST_LOCK = threading.RLock()


# ── فاز ۲: امتیاز اعتبار ───────────────────────────────────────────────
def credit_discount_units(credit: int, cfg: dict) -> float:
    """امتیاز ≥ آستانه ← تخفیف درصد سهم (واحد)."""
    if int(credit or 0) >= int(cfg.get("credit_discount_threshold", 70)):
        return float(cfg.get("credit_discount_pct", 5))
    return 0.0


def _account_credit(uid: int, cfg: dict) -> int:
    acc = share_store.get_account(uid)
    if not acc:
        return 0
    return int(acc.get("credit", cfg.get("credit_start", 50)) or 0)


def _apply_credit_delta(uid: int, delta: float, cfg: dict) -> int:
    cur = _account_credit(uid, cfg)
    newc = credit_after(cur, delta, cfg)
    share_store.save_account(uid, {"credit": newc})
    log.info(f"🎯 credit {uid}: {cur} → {newc} (Δ{delta:+})")
    return newc


# ── فاز ۲: کد و ویدیوی تأیید روزانه ───────────────────────────────────
def ensure_verification_day(uid: int) -> dict:
    """کد تصادفی هر کاربر برای هر روز یک‌بار ساخته می‌شود (idempotent)."""
    cfg = share_store.get_config()
    day = _today_ir().isoformat()
    with _TRUST_LOCK:
        doc = share_store.get_verification(uid, day)
        if doc:
            return doc
        doc = {"id": uuid.uuid4().hex[:10], "uid": int(uid), "day": day,
               "code": f"{_secrets.randbelow(90000) + 10000}",
               "status": "waiting",            # waiting → submitted → approved / rejected / suspicious
               "file_id": "", "caption": "", "credit_before": None, "credit_after": None,
               "created_at": now_ir().isoformat(), "decided_at": None}
        share_store.upsert_verification(doc)
        return share_store.get_verification(uid, day)


def trust_submit_video(uid: int, file_id: str, caption: str = "", forwarded: bool = False) -> dict:
    """دریافت ویدیوی زنده از خود کاربر (فوروارد ممنوع). تحلیل خودکار وجود ندارد؛ ادمین تصمیم می‌گیرد."""
    cfg = share_store.get_config()
    acc = share_store.get_account(uid)
    if not acc or acc.get("status") not in ("active", "suspended"):
        raise ShareError("حساب سهم فعال ندارید؛ ابتدا عضو شوید")
    if forwarded:
        raise ShareError("فوروارد قبول نیست؛ ویدیو را همین‌جا ضبط کن و بفرست (از داخل تلگرام)")
    v = ensure_verification_day(uid)
    if v.get("status") == "submitted":
        raise ShareError("ویدیوی امروز قبلاً ارسال شده و منتظر بررسی ادمین است")
    if v.get("status") in ("approved", "rejected", "suspicious"):
        raise ShareError("بررسی امروز انجام شده است؛ فردا دوباره")
    share_store.update_verification(v["id"], {
        "status": "submitted", "file_id": str(file_id or "")[:200], "caption": (caption or "")[:300],
        "submitted_at": now_ir().isoformat()})
    for admin in ADMIN_IDS:
        try:
            bot_fire(lambda b, a=admin, vv=share_store.get_verification(v["id"]): _notify_admin_new_video(b, a, uid, vv))
        except Exception as e:
            log.warning(f"notify admin video: {e}")
    return share_store.get_verification_by_id(v["id"])


def _notify_admin_new_video(bot, admin_uid: int, uid: int, v: dict):
    """به‌جای تحلیل خودکار، ادمین با ویدیو کنار سیگنال‌های همان روز خودش قضاوت می‌کند."""
    u = storage.get_user(uid) or {}
    acc = share_store.get_account(uid) or {}
    text = (f"🎥 <b>ویدیوی اعتبارسنجی جدید</b>\n"
            f"👤 {_html.escape(_tg_name(u))} (<code>{uid}</code>) · روز {v.get('day')}\n"
            f"🔢 کد امروز کاربر: <code>{v.get('code')}</code>\n"
            f"🏦 شماره‌ی حساب ثبت‌شده: <code>{_html.escape(acc.get('login') or '-')}</code>\n\n"
            "صف بررسی: پنل ادمین ← شراکت در سود ← اعتبارسنجی.")
    return bot.send_message(chat_id=admin_uid, text=text, parse_mode=ParseMode.HTML)


def trust_state_for_user(uid: int) -> dict:
    cfg = share_store.get_config()
    v = ensure_verification_day(uid)
    acc = share_store.get_account(uid)
    credit = int((acc or {}).get("credit", cfg.get("credit_start", 50)) or 0)
    history = [h for h in share_store.list_verifications({"uid": int(uid)}, limit=15)
               if h.get("day") != v.get("day")]
    return {
        "today": {"day": v.get("day"), "code": v.get("code"), "status": v.get("status"),
                  "login": (acc or {}).get("login") or ""},
        "credit": credit,
        "credit_start": int(cfg.get("credit_start", 50)),
        "threshold": int(cfg.get("credit_discount_threshold", 70)),
        "special_min": int(cfg.get("special_signal_min_credit", 80)),
        "discount": credit_discount_units(credit, cfg),
        "has_discount": credit >= int(cfg.get("credit_discount_threshold", 70)),
        "has_special": credit >= int(cfg.get("special_signal_min_credit", 80)),
        "note": cfg.get("verify_note") or "",
        "history": [{k: h.get(k) for k in ("day", "status", "decided_at")}
                    for h in sorted(history, key=lambda x: x.get("day") or "", reverse=True)[:10]],
    }


def trust_admin_queue() -> list:
    """صف بررسی ادمین: هر ویدیو کنار سیگنال‌های همان روز + وضعیت فعلی اعتبار."""
    cfg = share_store.get_config()
    out = []
    for v in share_store.list_verifications({"status": "submitted"}, limit=50):
        u = storage.get_user(v["uid"]) or {}
        acc = share_store.get_account(v["uid"]) or {}
        day_sigs = [{k: s.get(k) for k in ("no", "symbol", "direction", "entry", "sl", "result", "pips", "status")}
                    for s in share_store.list_signals({"day": v.get("day")}, limit=12)]
        out.append({"id": v["id"], "uid": v["uid"], "name": _tg_name(u), "username": u.get("username", ""),
                    "day": v.get("day"), "code": v.get("code"), "login": acc.get("login") or "",
                    "credit": int((acc or {}).get("credit", 50) or 0),
                    "caption": v.get("caption") or "", "submitted_at": v.get("submitted_at"),
                    "signals": day_sigs})
    return out


def trust_review(vid: str, decision: str, events: list = None) -> dict:
    """تأیید / رد / مشکوک: امتیاز اعتبار تغییر می‌کند (تخفیف و سیگنال ویژه تابع امتیازاند)."""
    if decision not in ("approve", "reject", "suspicious"):
        raise ShareError("تصمیم نامعتبر است")
    cfg = share_store.get_config()
    v = share_store.get_verification_by_id(vid)
    if not v or v.get("status") != "submitted":
        raise ShareError("این ویدیو در صف بررسی نیست")
    delta = {"approve": float(cfg.get("credit_approve", 10)),
             "reject": float(cfg.get("credit_reject", -15)),
             "suspicious": float(cfg.get("credit_suspicious", -25))}[decision]
    credit_before = _account_credit(v["uid"], cfg)
    newc = _apply_credit_delta(v["uid"], delta, cfg)
    status = {"approve": "approved", "reject": "rejected"}.get(decision, decision)
    share_store.update_verification(vid, {"status": status, "decided_at": now_ir().isoformat(),
                                          "credit_before": credit_before,
                                          "credit_after": newc})
    label = {"approve": "✅ تأیید شد", "reject": "❌ رد شد", "suspicious": "⚠️ مشکوک"}[decision]
    if events is not None:
        events.append({"kind": f"verify_{decision}", "uid": v["uid"],
                       "credit": newc, "delta": delta, "label": label})
    return share_store.get_verification_by_id(vid)


def trust_cleanup() -> int:
    """ویدیوها/رکوردهای اعتبارسنجی بعد از «زمان نگهداری» خودکار پاک می‌شوند."""
    cfg = share_store.get_config()
    keep = int(cfg.get("video_keep_days", 7))
    cutoff = (now_ir() - _td(days=keep)).isoformat()
    before = len(share_store.list_verifications(limit=100000))
    share_store.delete_verifications({"created_at": {"$lt": cutoff}})
    removed = before - len(share_store.list_verifications(limit=100000))
    if removed:
        log.info(f"🧹 trust cleanup: {removed} verification record(s) older than {keep}d purged")
    return removed


def trust_send_video_to_admin(vid: str, admin_uid: int) -> bool:
    """بررسی بصری: ویدیوی ارسالی کاربر در پیوی ادمین دوباره ارسال می‌شود."""
    v = share_store.get_verification_by_id(vid)
    if not v or not v.get("file_id"):
        return False
    return bot_fire(lambda b: _send_video_pm(b, admin_uid, v))


async def _send_video_pm(bot, admin_uid: int, v: dict):
    u = storage.get_user(v["uid"]) or {}
    cap = (f"🎥 ویدیوی اعتبارسنجی — {_html.escape(_tg_name(u))} (<code>{v['uid']}</code>)\n"
           f"روز {v.get('day')} · کد <code>{v.get('code')}</code>")
    try:
        await bot.send_video(chat_id=admin_uid, video=v["file_id"], caption=cap, parse_mode=ParseMode.HTML)
    except Exception:
        try:
            await bot.copy_message(chat_id=admin_uid, from_chat_id=v["uid"],
                                   message_id=v.get("message_id") or 0)
        except Exception as e:
            log.warning(f"send verify video: {e}")


# ── فاز ۳: رفرال ───────────────────────────────────────────────────────
BOT_USERNAME = ""       # در 99-main بعد از get_me() پر می‌شود


def referral_ensure_code(uid: int) -> str:
    """کد دعوت پایدار برای هر عضو مسیر سهم (حرف + عدد)."""
    acc = share_store.get_account(uid)
    if not acc:
        raise ShareError("کد دعوت مخصوص اعضای شراکت در سود است")
    code = acc.get("ref_code")
    if code:
        return code
    with _TRUST_LOCK:
        for _ in range(8):
            code = f"AZ{(_secrets.randbelow(9000) + 1000)}"
            if not share_store.find_referral({"code": code}):
                share_store.insert_referral({"code": code, "referrer_uid": int(uid), "invitee_uid": None,
                                             "status": "code", "created_at": now_ir().isoformat()})
                share_store.save_account(uid, {"ref_code": code})
                return code
    raise ShareError("ساخت کد دعوت ناموفق بود؛ دوباره تلاش کن")


def referral_link(code: str) -> str:
    if BOT_USERNAME:
        return f"https://t.me/{BOT_USERNAME}?start=ref-{code}"
    return f"ref-{code}"       # تا قبل از آماده‌شدن ربات


def referral_attach(new_uid: int, code: str) -> bool:
    """لینک دعوت /start?appCommand=ref-CODE — ثبت رابطه‌ی دعوت (فعال‌شدنش هنگام عضویت دعوت‌شده)."""
    code = str(code or "").strip().upper()
    row = share_store.find_referral({"code": code})
    if not row or row.get("invitee_uid") is not None:
        return False            # کد معتبر نیست یا قبلاً استفاده شده
    if int(row["referrer_uid"]) == int(new_uid):
        return False
    u = storage.get_user(new_uid) or {}
    if u.get("referred_by"):
        return False            # قبلاً معرفی شده
    share_store.insert_referral({"code": code, "referrer_uid": int(row["referrer_uid"]),
                                 "invitee_uid": int(new_uid), "status": "pending",
                                 "created_at": now_ir().isoformat(), "activated_at": None})
    _user_set(new_uid, {"referred_by": int(row["referrer_uid"])})
    log.info(f"🤝 referral attached: {new_uid} ← code {code} (by {row['referrer_uid']})")
    return True


def referral_on_active(uid: int) -> dict:
    """وقتی کاربر دعوت‌شده در مسیر سهم فعال می‌شود، تخفیف برای هر دو فعال می‌شود."""
    u = storage.get_user(uid) or {}
    ref = u.get("referred_by")
    row = share_store.find_referral({"invitee_uid": int(uid), "status": "pending"}) if ref else None
    if row:
        share_store.update_referral({"invitee_uid": int(uid), "status": "pending"},
                                    {"status": "active", "activated_at": now_ir().isoformat()})
        log.info(f"🤝 referral ACTIVE: invitee={uid} referrer={row['referrer_uid']}")
    return {"referral": row}


def ref_discount_units_for(uid: int = None, invitee_uid: int = None) -> float:
    """تخفیف رفرال (واحد درصد): دعوت‌شده‌ی فعال ← یک سهم؛ داعی ← به ازای هر دعوت‌شده‌ی فعال، با سقف."""
    cfg = share_store.get_config()
    unit = float(cfg.get("ref_discount_pct", 5))
    cap = float(cfg.get("ref_discount_cap", 10))
    if invitee_uid is not None:
        row = share_store.find_referral({"invitee_uid": int(invitee_uid), "status": "active"})
        return min(unit, cap) if row else 0.0
    if uid is not None:
        rows = [r for r in share_store.list_referrals({"referrer_uid": int(uid), "status": "active"}, limit=100)]
        return min(cap, unit * len(rows))
    return 0.0


def referral_state_for_user(uid: int) -> dict:
    cfg = share_store.get_config()
    acc = share_store.get_account(uid)
    if not acc:
        return {}
    try:
        code = referral_ensure_code(uid)
    except ShareError:
        return {}
    link = referral_link(code)
    inv_all = [r for r in share_store.list_referrals({"referrer_uid": int(uid)}, limit=200)
               if r.get("invitee_uid") is not None]
    inv_active = [r for r in inv_all if r.get("status") == "active"]
    my_invitee_row = share_store.find_referral({"invitee_uid": int(uid)}) or {}
    invited_by_active = my_invitee_row.get("status") == "active"
    return {"code": code, "link": link,
            "invited_count": len(inv_all), "active_count": len(inv_active),
            "discount_for_me": ref_discount_units_for(uid=uid),
            "discount_for_each": float(cfg.get("ref_discount_pct", 5)),
            "cap": float(cfg.get("ref_discount_cap", 10)),
            "i_was_invited": bool(invited_by_active),
            "my_ref_discount": min(float(cfg.get("ref_discount_pct", 5)), float(cfg.get("ref_discount_cap", 10))) if invited_by_active else 0.0}


def referral_admin_list() -> list:
    out = []
    for r in share_store.list_referrals(limit=200):
        if r.get("invitee_uid") is None:
            continue
        ru = storage.get_user(r.get("referrer_uid")) or {}
        iu = storage.get_user(r.get("invitee_uid")) or {}
        out.append({"code": r.get("code"), "status": r.get("status"),
                    "referrer": _tg_name(ru), "referrer_uid": r.get("referrer_uid"),
                    "invitee": _tg_name(iu), "invitee_uid": r.get("invitee_uid"),
                    "activated_at": r.get("activated_at")})
    return out


def share_discount_units(acc: dict, cfg: dict) -> float:
    """کل تخفیف درصد سهم کاربر = تخفیف اعتبار + تخفیف رفرال (دعوت‌شده یا داعی)."""
    total = credit_discount_units(int(acc.get("credit", 50) or 0), cfg)
    total += ref_discount_units_for(invitee_uid=acc["uid"]) or 0.0
    total += ref_discount_units_for(uid=acc["uid"]) or 0.0
    return round(min(total, 30.0), 2)      # سقف ایمنی ۳۰ واحد


# ── فاز ۳: گزارش ماهانه‌ی شفاف + کارنامه‌ی عمومی ────────────────────────
def month_record(month: str = None) -> dict:
    """کارنامه‌ی یک ماه (با ضررها) — مبنای گزارش ماهانه‌ی شفاف و کارنامه‌ی عمومی."""
    cfg = share_store.get_config()
    if not month:
        month = month_key((_today_ir() - _td(days=1)).replace(day=1))
    start, end = month_bounds(month)
    sigs = [s for s in share_store.list_signals({"day": {"$gte": start.isoformat(), "$lt": end.isoformat()}}, limit=1000)
            if s.get("status") == "closed"]
    wins = [s for s in sigs if (s.get("pnl_per_lot") or 0) > 0]
    losses = [s for s in sigs if (s.get("pnl_per_lot") or 0) < 0]
    bes = [s for s in sigs if (s.get("pnl_per_lot") or 0) == 0]
    return {
        "month": month,
        "signals": len(sigs), "wins": len(wins), "losses": len(losses), "be": len(bes),
        "win_rate": round(100.0 * len(wins) / len(sigs), 1) if sigs else 0.0,
        "pips": round(sum(float(s.get("pips") or 0) for s in sigs), 1),
        "r_total": round(sum(float(s.get("r_multiple") or 0) for s in sigs), 2),
        "pnl_per_lot": _money(sum(float(s.get("pnl_per_lot") or 0) for s in sigs)),
        "rows": [{k: s.get(k) for k in ("no", "symbol", "direction", "result", "pips", "r_multiple",
                                        "pnl_per_lot", "day")}
                 for s in sigs],
    }


def public_record(limit: int = 30) -> dict:
    """کارنامه‌ی عمومی با ضررها — بدون احراز هویت (شفافیت)."""
    cfg = share_store.get_config()
    months = [month_key((_today_ir() - _td(days=1)).replace(day=1))]
    prev = month_bounds(months[0])[0] - _td(days=1)
    months.append(month_key(prev))
    out = []
    for m in months:
        rec = month_record(m)
        out.append({k: rec[k] for k in ("month", "signals", "wins", "losses", "be", "win_rate", "pips", "r_total", "pnl_per_lot")})
    closed = [s for s in share_store.list_signals({"status": "closed"}, limit=limit)]
    return {"months": out,
            "recent": [{k: s.get(k) for k in ("no", "symbol", "direction", "result", "pips",
                                              "r_multiple", "day")} for s in closed[:limit]]}


def monthly_report_text(rec: dict) -> str:
    """متن گزارش ماهانه‌ی شفاف برای کانال عمومی — با ضررها."""
    return (f"📊 <b>کارنامه‌ی شفاف Azadi VIP — {rec['month']}</b>\n\n"
            f"🔍 سیگنال‌های بسته‌شده: <b>{rec['signals']}</b>\n"
            f"✅ سود: <b>{rec['wins']}</b> · ❌ ضرر: <b>{rec['losses']}</b> · ⚪️ سربه‌سر: <b>{rec['be']}</b>\n"
            f"🎯 نرخ برد: <b>{rec['win_rate']}%</b>\n"
            f"📐 جمع پیپ: <b>{rec['pips']}</b> · مجموع R: <b>{rec['r_total']}R</b>\n"
            f"💵 سود/زیان به‌ازای هر لات: <b>{rec['pnl_per_lot']}$</b>\n\n"
            "⚠️ این گزارش شامل ضررها هم هست؛ شفافیت حق شماست. "
            "معاملات بازارهای مالی همیشه با ریسک همراه است.")


def monthly_report_due() -> Optional[tuple]:
    """اگر گزارش ماه قبل هنوز نفرستاده شده و زمانش رسیده باشد، (کلیدماه، متن) را بدهد."""
    cfg = share_store.get_config()
    now = now_ir()
    prev_day = _today_ir() - _td(days=1)
    month = month_key(prev_day.replace(day=1))
    if share_store.meta_get(f"share_report:{month}") is not None:
        return None
    if now.day < int(cfg.get("report_day", 1)) or now.day > int(cfg.get("report_day", 1)) + 2:
        return None
    if now.hour < int(cfg.get("report_hour", 10)):
        return None
    rec = month_record(month)
    if rec["signals"] <= 0:
        share_store.meta_set(f"share_report:{month}", "empty")
        return None
    return month, monthly_report_text(rec)


def mark_report_sent(month: str):
    share_store.meta_set(f"share_report:{month}", now_ir().isoformat())


# ── ماژول اختیاری: تشخیص خودکار تراکنش USDT (BEP20/BSC) ─────────────────
def _wallet_address(cfg: dict) -> str:
    w = str(cfg.get("wallet_address") or "").strip().lower()
    if w:
        return w
    m = re.search(r"0x[0-9a-fA-F]{40}", str(cfg.get("pay_info") or ""))
    return m.group(0).lower() if m else ""


def _rpc_get_receipt(tx_hash: str) -> Optional[dict]:
    """JSON-RPC عمومی BSC بدون کلید و بدون وابستگی اضافه (urllib)."""
    import urllib.request
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "eth_getTransactionReceipt",
                       "params": [tx_hash]}).encode()
    req = urllib.request.Request("https://bsc-dataseed.binance.org/", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        data = json.loads(r.read().decode())
    return data.get("result")


_TRANSFER_TOPIC = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df532b77f"


def auto_tx_match(tx_hash: str, wallet: str) -> Optional[float]:
    """اگر تراکنشِ USDT به کیف پول ما رسیدِ مطلق برسد، مبلغ دلاری آن را برمی‌گرداند."""
    tx_hash = str(tx_hash or "").strip().lower()
    if not re.fullmatch(r"0x[0-9a-f]{64}", tx_hash):
        return None
    rcpt = _rpc_get_receipt(tx_hash)
    if not rcpt or rcpt.get("status") != "0x1":
        return None
    for lg in rcpt.get("logs") or []:
        if lg.get("topics", [None])[0] and lg["topics"][0].lower() == _TRANSFER_TOPIC:
            to = "0x" + lg["topics"][2][-40:]
            if to.lower() == wallet:
                try:
                    return round(int(lg.get("data"), 16) / 10 ** 18, 2)   # USDT(BSC): 18 رقم اعشار
                except Exception:
                    return None
    return None


def auto_tx_tick(events: list = None) -> list:
    """صورتحساب‌های submitted را روی زنجیره تطبیق می‌کند (ماژول اختیاری؛ فلگ auto_tx_verify)."""
    cfg = share_store.get_config()
    if not cfg.get("auto_tx_verify"):
        return []
    events = events if events is not None else []
    wallet = _wallet_address(cfg)
    if not wallet:
        return []
    for inv in share_store.list_invoices({"status": "submitted"}, limit=50):
        try:
            got = auto_tx_match(inv.get("tx_id"), wallet)
            if got is not None and got + 0.02 >= float(inv.get("amount") or 0) >= got - 0.02:
                share_invoice_resolve(inv["id"], "approve", "تأیید خودکار: تراکنش روی زنجیره یافت شد")
                events.append({"kind": "auto_tx", "uid": inv["uid"], "invoice": share_store.get_invoice(inv["id"])})
                log.info(f"⚡ auto-verified invoice {inv['id']} ({got}$)")
        except Exception as e:
            log.warning(f"auto_tx {inv.get('id')}: {e}")
    return events
