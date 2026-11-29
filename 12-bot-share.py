# -*- coding: utf-8 -*-
# ═══ 12-bot-share ═══
# بخش تلگرامی سیستم سهم: ارسال شخصی سیگنال (معمول/ویژه)، دکمه‌ی «گرفتم/نگرفتم»، کارت نتیجه‌ی گرافیکی
# (Pillow، فارسی RTL) در کانال VIP، کارت شریک رفرال، اعلان تسویه، ردیاب قیمت (اختیاری)،
# گزارش ماهانه، پاک‌سازی ویدیوها و نگهبان دوره‌ای.

import urllib.request as _urlreq

_PT_LAST_RUN = 0.0   # آخرین اجرای ردیاب قیمت (برای رعایت فاصله‌ی تنظیم‌شده)


def bot_fire(make) -> bool:
    """از ترد Flask یک coroutine را روی event loop ربات (بدون انتظار) اجرا می‌کند."""
    bot, loop = get_bot(timeout=2)
    if not bot or not loop:
        return False
    asyncio.run_coroutine_threadsafe(make(bot), loop)
    return True


_RES_LABEL = {"sl": "SL ✗", "be": "سربه‌سر ●", "manual": "خروج دستی"}


def _res_label(res: str) -> str:
    if res and res.startswith("tp"):
        return f"TP{res[2:]} ✓"
    return _RES_LABEL.get(res or "", res or "-")


def _fmt_price(x) -> str:
    try:
        return f"{float(x):.2f}".rstrip("0").rstrip(".")
    except Exception:
        return str(x)


def _sgn(x: float) -> str:
    return f"+{x:.2f}$" if x > 0 else (f"{x:.2f}$" if x < 0 else "0$")


def _webapp_row(label="▸ باز کردن داشبورد"):
    return [InlineKeyboardButton(label, web_app=WebAppInfo(url=WEBAPP_URL))] if WEBAPP_URL else []


def _mark_kb(sid: str, mark=None):
    yes = ("✓ گرفتم ✓" if mark is True else "✓ گرفتم")
    no = ("✗ نگرفتم ✓" if mark is False else "✗ نگرفتم")
    rows = [[InlineKeyboardButton(yes, callback_data=f"mark:{sid}:1"),
             InlineKeyboardButton(no, callback_data=f"mark:{sid}:0")]]
    rows.append([InlineKeyboardButton("❖ منوی شراکت", callback_data="sh:menu")])
    w = _webapp_row()
    if w:
        rows.append(w)
    return InlineKeyboardMarkup(rows)


def signal_text(sig: dict, lot: float = None, mark=None, special: bool = None) -> str:
    buy = sig["direction"] == "buy"
    if special is None:
        special = bool(sig.get("special"))
    tps = "\n".join(f"▸ TP{i + 1}: <code>{_fmt_price(t)}</code>" for i, t in enumerate(sig.get("tps") or []))
    t = (f"{'✦' if special else ''} <b>سیگنال {'ویژه ' if special else ''}#{sig.get('no', '')} · {sig['symbol']}</b>\n"
         f"{'▲ BUY' if buy else '▼ SELL'}\n\n"
         f"▸ ورود: <code>{_fmt_price(sig['entry'])}</code>\n"
         f"▸ حد ضرر: <code>{_fmt_price(sig['sl'])}</code>\n{tps}")
    if lot:
        t += f"\n\n لات سطح تو: <b>{lot}</b>"
    if sig.get("note"):
        t += f"\n {_html.escape(sig['note'])}"
    t += "\n\n اگر وارد این معامله شدی «گرفتم» را بزن. سهم فقط روی معامله‌هایی حساب می‌شود که علامت زده‌ای."
    if mark is not None:
        t += f"\n\n{'✓ علامت زدی: گرفتم' if mark else '✗ علامت زدی: نگرفتم'}"
    return t


async def _safe_send(bot, uid: int, text: str, kb=None) -> bool:
    try:
        await bot.send_message(chat_id=uid, text=text, parse_mode=ParseMode.HTML, reply_markup=kb,
                               disable_web_page_preview=True)
        return True
    except Forbidden:
        return False
    except RetryAfter as e:
        await asyncio.sleep(min(float(getattr(e, "retry_after", 3)), 10))
        try:
            await bot.send_message(chat_id=uid, text=text, parse_mode=ParseMode.HTML, reply_markup=kb,
                                   disable_web_page_preview=True)
            return True
        except Exception:
            return False
    except Exception as e:
        log.warning(f"send to {uid} failed: {e}")
        return False


async def share_broadcast_signal(bot, sid: str):
    sig = share_store.get_signal(sid)
    if not sig:
        return 0
    cfg = share_store.get_config()
    special = bool(sig.get("special"))
    min_credit = int(cfg.get("special_signal_min_credit", 80))
    sent = 0
    for acc in share_store.list_accounts({"status": "active"}):
        # سیگنال ویژه فقط برای اعضای مورد اعتماد؛ سیگنال عادی برای همه و بدون هیچ تأخیری
        if special and int(acc.get("credit", 50) or 0) < min_credit:
            continue
        try:
            lot = share_user_lot(acc, cfg)
        except Exception:
            lot = None
        if await _safe_send(bot, acc["uid"], signal_text(sig, lot, special=special), _mark_kb(sid, None)):
            sent += 1
        await asyncio.sleep(0.05)   # فقط رعایت محدودیت نرخ تلگرام؛ تأخیر عمدی نیست
    log.info(f"▸ share signal #{sig.get('no')}{' (special)' if special else ''} sent to {sent} accounts")
    return sent


async def share_broadcast_result(bot, sid: str):
    sig = share_store.get_signal(sid)
    if not sig or sig.get("status") != "closed":
        return
    cfg = share_store.get_config()
    icon = "✓" if (sig.get("pnl_per_lot") or 0) > 0 else ("✗" if (sig.get("pnl_per_lot") or 0) < 0 else "●")
    for acc in share_store.list_accounts({"status": "active"}):
        marks = share_store.get_marks(acc["uid"])
        taken = share_is_taken(marks, sid, cfg)
        lot = share_user_lot(acc, cfg)
        pnl = user_trade_pnl(sig.get("pnl_per_lot") or 0.0, lot)
        text = (f"{icon} <b>نتیجه‌ی سیگنال #{sig.get('no')} · {sig['symbol']}</b>\n"
                f"▸ {_res_label(sig['result'])} · خروج <code>{_fmt_price(sig['exit_price'])}</code>\n"
                f"▸ {sig.get('pips', 0)} پیپ · {sig.get('r_multiple', 0)}R\n")
        if taken:
            text += f"\n سود/زیان شما با لات {lot}: <b>{_sgn(pnl)}</b>"
        else:
            text += "\n این معامله را نگرفته بودی؛ در محاسبه نیامد."
        await _safe_send(bot, acc["uid"], text, InlineKeyboardMarkup([_webapp_row()]) if WEBAPP_URL else None)
        await asyncio.sleep(0.05)


async def share_broadcast_void(bot, sid: str):
    sig = share_store.get_signal(sid)
    if not sig:
        return
    for acc in share_store.list_accounts({"status": "active"}):
        await _safe_send(bot, acc["uid"], f"● سیگنال #{sig.get('no')} ({sig['symbol']}) لغو شد؛ در محاسبه نمی‌آید.")
        await asyncio.sleep(0.05)


async def on_mark_callback(q):
    """callback_data = mark:<signal_id>:<1|0>"""
    try:
        _, sid, val = q.data.split(":")
        taken = val == "1"
    except Exception:
        await q.answer("درخواست نامعتبر", show_alert=True)
        return
    uid = q.from_user.id
    try:
        sig = await asyncio.to_thread(share_set_mark, uid, sid, taken)
    except ShareError as e:
        await q.answer(str(e), show_alert=True)
        return
    except Exception as e:
        log.error(f"mark error: {e}")
        await q.answer("خطا؛ دوباره تلاش کن", show_alert=True)
        return
    await q.answer("ثبت شد ✓" if taken else "ثبت شد: نگرفتم")
    try:
        cfg = share_store.get_config()
        acc = share_store.get_account(uid)
        lot = share_user_lot(acc, cfg) if acc else None
        if sig.get("status") == "open":
            await q.edit_message_text(signal_text(sig, lot, taken), parse_mode=ParseMode.HTML,
                                      reply_markup=_mark_kb(sid, taken), disable_web_page_preview=True)
        else:
            await q.edit_message_reply_markup(reply_markup=_mark_kb(sid, taken))
    except BadRequest:
        pass   # پیام تغییری نکرده
    except Exception as e:
        log.warning(f"mark edit: {e}")


def _invoice_text(inv: dict, head: str) -> str:
    due = _iso_dt(inv.get("due_at"))
    return (f"{head}\n\n❖ مبلغ: <b>{inv['amount']}$</b>\n"
            f"▸ مهلت پرداخت: <b>{due.strftime('%Y-%m-%d %H:%M') if due else '-'}</b>\n\n"
            "▲ مبلغ را دقیقاً و به همان عدد واریز کن؛ این مبلغ یکتا مخصوص توست.\n\n"
            f"{share_store.get_config().get('pay_info') or ''}\n\n"
            "بعد از پرداخت، شناسه‌ی تراکنش (TXID) را با دکمه‌ی «ثبت TXID» همین‌جا بفرست.")


async def share_dispatch_events(bot, events: list):
    for ev in events:
        try:
            uid, kind = ev["uid"], ev["kind"]
            _iid = (ev.get("invoice") or {}).get("id")
            _rows = []
            if _iid and kind in ("invoice", "invoice_reminder"):
                _rows.append([InlineKeyboardButton("ثبت TXID", callback_data=f"sh:tx:{_iid}")])
            _rows.append([InlineKeyboardButton("صورتحساب‌ها", callback_data="sh:inv"),
                          InlineKeyboardButton("❖ منوی شراکت", callback_data="sh:menu")])
            if WEBAPP_URL:
                _rows.append(_webapp_row("باز کردن داشبورد"))
            kb = InlineKeyboardMarkup(_rows)
            if kind == "period":
                r = ev["row"]
                if r.get("waived"):
                    txt = (f"✦ <b>دوره‌ی رایگان</b> ({r['period_start']})\nسود/زیان: <b>{_sgn(r['gross'])}</b>\n"
                           "در روزهای رایگان چیزی پرداخت نمی‌کنی.")
                elif r["gross"] < 0:
                    txt = (f"❖ <b>گزارش تسویه</b> ({r['period_start']} تا {r['period_end']})\n"
                           f"نتیجه: <b>{_sgn(r['gross'])}</b>\nسهمی پرداخت نمی‌شود؛ ضرر به «ضرر جبران‌نشده» اضافه می‌شود "
                           f"(مانده: {r['carry_after']}$) و از سود دوره‌ی بعد کسر می‌شود.")
                elif r["fee"] > 0:
                    txt = (f"❖ <b>گزارش تسویه</b> ({r['period_start']} تا {r['period_end']})\n"
                           f"سود ناخالص: <b>{_sgn(r['gross'])}</b>\n"
                           + (f"جبران ضرر قبلی: {_sgn(-(r['gross'] - r['taxable']))}\n" if r['reduced'] else "")
                           + f"مشمول سهم: {r['taxable']}$ × {r['pct']}%\n❖ سهم: <b>{r['fee']}$</b>")
                else:
                    continue
                await _safe_send(bot, uid, txt)
            elif kind == "invoice":
                await _safe_send(bot, uid, _invoice_text(ev["invoice"], "❖ <b>صورتحساب جدید شراکت در سود</b>"), kb)
            elif kind == "invoice_reminder":
                await _safe_send(bot, uid, _invoice_text(ev["invoice"], "❖ <b>یادآوری پرداخت سهم</b>"), kb)
            elif kind == "suspended":
                await _safe_send(bot, uid, "✗ <b>دسترسی‌ات متوقف شد، چون صورتحساب در مهلت مقرر پرداخت نشد.</b>\n"
                                           "بعد از پرداخت و تأیید ادمین، دسترسی‌ات دوباره فعال می‌شود.", kb)
                await _kick_from_vip(bot, uid)
                for admin in ADMIN_IDS:
                    u = storage.get_user(uid) or {}
                    await _safe_send(bot, admin, f"▲ تعلیق حساب سهم: {_html.escape(_tg_name(u))} (<code>{uid}</code>) — صورتحساب {ev['invoice']['amount']}$")
            elif kind == "restored":
                await _safe_send(bot, uid, "✓ دسترسی شما دوباره فعال شد.", kb)
            elif kind.startswith("verify_"):
                label = ev.get("label") or kind
                credit = ev.get("credit")
                await _safe_send(bot, uid,
                                 f"❖ <b>نتیجه‌ی اعتبارسنجی:</b> {label}\n"
                                 f"امتیاز اعتبار فعلی: <b>{credit}/100</b>\n"
                                 "امتیاز بالا یعنی تخفیف روی درصد سهم و دسترسی به سیگنال‌های ویژه. سیگنال‌های عادی همیشه بدون تأخیر ارسال می‌شود.", kb)
            elif kind == "auto_tx":
                inv = ev.get("invoice") or {}
                await _safe_send(bot, uid,
                                 f"▸ پرداخت صورتحساب {inv.get('amount')}$ روی زنجیره تأیید و ثبت شد. دسترسی شما برقرار است.", kb)
            elif kind == "login_changed":
                await _safe_send(bot, uid, f"▸ شماره‌ی حساب شما به <code>{_html.escape(str(ev.get('login') or ''))}</code> تغییر کرد.")
            elif kind == "login_rejected":
                await _safe_send(bot, uid, "▸ درخواست تغییر شماره‌ی حساب رد شد.")
            await asyncio.sleep(0.05)
        except Exception as e:
            log.warning(f"share event {ev.get('kind')} failed: {e}")


async def _kick_from_vip(bot, uid: int):
    vip_id = get_vip_channel_id_full()
    if not vip_id:
        return
    try:
        await bot.ban_chat_member(chat_id=vip_id, user_id=uid)
        await bot.unban_chat_member(chat_id=vip_id, user_id=uid, only_if_banned=True)
    except Exception as e:
        log.warning(f"kick {uid}: {e}")


async def share_send_vip_link(bot, uid: int):
    """لینک یک‌بارمصرف کانال VIP برای عضو تازه‌ی مسیر سهم + یادآوری ویدیوی اولیه."""
    u = storage.get_user(uid)
    exp = _iso_dt((u or {}).get("vip_expiry"))
    if not exp:
        return None
    link = await generate_vip_link(bot, uid, "share", exp)
    if link:
        await _safe_send(bot, uid, f"✦ <b>به شراکت در سود خوش آمدی!</b>\n\nلینک اختصاصی کانال VIP:\n<code>{link}</code>\n\n"
                                   "<i>این لینک یک‌بار مصرف است و فقط برای خودت کار می‌کند.</i>\n\n"
                                   "❖ قدم بعدی: از منوی «تأیید روزانه» کد امروز را بگیر و یک ویدیوی کوتاه از تاریخچه‌ی معامله‌های همان روز بفرست؛ شماره‌ی حسابت و کد امروز باید در ویدیو دیده شود.",
                         InlineKeyboardMarkup([_webapp_row()]) if WEBAPP_URL else None)
    return link


async def _mark_reminders(bot, cfg: dict):
    hour = int(cfg.get("mark_reminder_hour", -1))
    now = now_ir()
    if hour < 0 or now.hour < hour:
        return
    today = now.date().isoformat()
    sigs = [s for s in share_store.list_signals({"day": today}, reverse=False) if s.get("status") != "void"]
    if not sigs:
        return
    for acc in share_store.list_accounts({"status": "active"}):
        if acc.get("last_mark_reminder") == today:
            continue
        marks = share_store.get_marks(acc["uid"])
        unmarked = [s for s in sigs if s["id"] not in marks]
        share_store.save_account(acc["uid"], {"last_mark_reminder": today})
        if unmarked and not cfg.get("unmarked_counts_as_taken"):
            await _safe_send(bot, acc["uid"],
                             f"❖ <b>{len(unmarked)} سیگنال امروز هنوز علامت‌گذاری نشده است.</b>\n"
                             "هر معامله‌ای را که وارد شدی با «گرفتم» ثبت کن تا در محاسبه بیاید؛ معامله‌ی بدون علامت، نگرفته حساب می‌شود.",
                             InlineKeyboardMarkup([_webapp_row("✓ علامت‌زدن")]) if WEBAPP_URL else None)
            await asyncio.sleep(0.05)


def _share_tick_sync() -> list:
    events: list = []
    cfg = share_store.get_config()
    for acc in share_store.list_accounts({"status": "active"}):
        try:
            share_grant_access(acc["uid"], cfg)
        except Exception as e:
            log.warning(f"grant access {acc.get('uid')}: {e}")
    settle_all(events)
    share_invoice_tick(events)
    try:
        trust_cleanup()          # فاز ۲: پاک‌سازی ویدیوها بعد از زمان نگهداری
    except Exception as e:
        log.warning(f"trust_cleanup: {e}")
    try:
        auto_tx_tick(events)     # ماژول اختیاری (فلگ): تشخیص خودکار تراکنش
    except Exception as e:
        log.warning(f"auto_tx_tick: {e}")
    return events


async def share_watcher(bot: Bot):
    """نگهبان سیستم سهم: تمدید پنجره‌ی دسترسی، تسویه، یادآوری/تعلیق صورتحساب، علامت‌زدن،
    ردیاب قیمت (اختیاری) و گزارش ماهانه‌ی شفاف."""
    await asyncio.sleep(20)
    while True:
        try:
            events = await asyncio.to_thread(_share_tick_sync)
            if events:
                await share_dispatch_events(bot, events)
            await _mark_reminders(bot, share_store.get_config())
            await share_price_tracker_tick(bot)
            await share_monthly_report(bot)
        except asyncio.CancelledError:
            break
        except Exception as e:
            log.error(f"share_watcher error: {e}")
        await asyncio.sleep(300)


# ══════════════════════════════════════════════════════════════════════
# کارت نتیجه‌ی گرافیکی (Pillow · فارسی راست‌به‌چپ · تم طلایی)
# ══════════════════════════════════════════════════════════════════════
_FONT_CANDIDATES = [
    "font-fa.ttf", "font-fa-bold.ttf",                                # همراه پروژه
    "/usr/share/fonts/truetype/vazirmatn/Vazirmatn.ttf",
    "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]

try:
    from PIL import Image, ImageDraw, ImageFont     # Pillow — برای کارت نتیجه/کارت شریک
    _HAS_PIL = True
except Exception:                                   # pragma: no cover
    _HAS_PIL = False

_FA_CACHE: dict = {}


def _fa_font(size: int, bold: bool = False):
    """فونت فارسی: اول فونت همراه پروژه، بعد فونت‌های سیستم؛ None اگر هیچ‌کدام نبود."""
    if not _HAS_PIL:
        return None
    key = (size, bold)
    if key in _FA_CACHE:
        return _FA_CACHE[key]
    bolds = ["font-fa-bold.ttf"] if bold else ["font-fa.ttf"]
    for path in bolds + _FONT_CANDIDATES[2:]:
        try:
            f = ImageFont.truetype(path, size)
            _FA_CACHE[key] = f
            return f
        except Exception:
            continue
    _FA_CACHE[key] = None
    return None


try:
    import arabic_reshaper            # اختیاری: اگر Pillow بدون raqm ساخته شده باشد
    from bidi.algorithm import get_display
    _HAS_RESHAPER = True
except Exception:
    _HAS_RESHAPER = False


def _fa_text(draw, xy, text, font, fill, anchor="la", align="left", rtl=True):
    """متن فارسی درست راست‌به‌چپ: ۱) raqm خود Pillow ۲) reshaper+bidi ۳) خام."""
    if not _HAS_PIL or font is None:
        return
    text = str(text)
    try:
        draw.text(xy, text, font=font, fill=fill, anchor=anchor, align=align,
                  direction="rtl" if rtl else "ltr", language="fa")
        return
    except Exception:
        pass
    if _HAS_RESHAPER:
        try:
            shaped = get_display(arabic_reshaper.reshape(text))
            draw.text(xy, shaped, font=font, fill=fill, anchor=anchor, align=align)
            return
        except Exception:
            pass
    draw.text(xy, text, font=font, fill=fill, anchor=anchor, align=align)


def render_result_card(sig: dict):
    """کارت نتیجه‌ی سیگنال (۱۰۸۰×۷۰۰): نماد/جهت/سطوح (کاشی‌های اندازه‌گیری‌نشده و بدون همپوشانی)/نتیجه/آمار.
    در صورت نبود Pillow یا فونت فارسی، None برمی‌گرداند تا متن قالب‌بندی‌شده فرستاده شود."""
    if not _HAS_PIL:
        return None
    try:
        f_head = _fa_font(44, bold=True)
        f_big = _fa_font(86, bold=True)
        f_body = _fa_font(30)
        f_num = _fa_font(36, bold=True)
        f_lbl = _fa_font(22)
        if f_head is None:
            return None

        W, H = 1080, 700
        bg = (5, 7, 13)
        img = Image.new("RGB", (W, H), bg)
        d = ImageDraw.Draw(img)

        # پس‌زمینه‌ی گرادیانی طلایی
        for i in range(270):
            a = int(26 * (1 - i / 270))
            d.line([(0, i), (W, i)], fill=(5 + a, 7 + a, 13 + int(a * 1.6)))
        d.rectangle([0, 0, W, 6], fill=(212, 175, 55))
        d.rectangle([0, H - 6, W, H], fill=(26, 30, 46))

        pnl = float(sig.get("pnl_per_lot") or 0)
        res = str(sig.get("result") or "")
        res_fa = res.upper() if res.startswith("tp") else {"sl": "حد ضرر", "be": "سربه‌سر", "manual": "خروج دستی"}.get(res, res)
        color = (23, 201, 147) if pnl > 0 else ((246, 70, 93) if pnl < 0 else (167, 176, 194))
        gold = (212, 175, 55)
        gold_l = (240, 207, 106)
        dim = (167, 176, 194)
        txt_col = (244, 246, 250)

        # سربرگ (راست‌چین) + بج جهت (چپ)
        _fa_text(d, (W - 48, 40), "AZADI VIP · نتیجه‌ی سیگنال", f_head, gold_l, anchor="ra")
        badge = "BUY" if sig["direction"] == "buy" else "SELL"
        badge_col = (23, 201, 147) if badge == "BUY" else (246, 70, 93)
        d.rounded_rectangle([48, 34, 48 + 150, 96], 14, fill=badge_col)
        if f_body:
            d.text((48 + 75, 65), badge, font=f_body, fill=(5, 7, 13), anchor="mm")

        # نماد و شماره + نتیجه‌ی بزرگ (راست)
        sym = f"{sig.get('symbol', '')} · #{sig.get('no', '')}"
        _fa_text(d, (W - 48, 120), sym, f_head, txt_col, anchor="ra")
        _fa_text(d, (W - 48, 210), res_fa, f_big, color, anchor="ra")

        d.line([(48, 316), (W - 48, 316)], fill=(40, 46, 70), width=2)

        # ── کاشی‌های سطوح قیمت: شبکه‌ی ثابت، بدون همپوشانی ──
        levels = [("ورود", sig.get("entry")), ("SL", sig.get("sl"))] + \
                 [(f"TP{i+1}", t) for i, t in enumerate(sig.get("tps") or [])][:4] + \
                 [("خروج", sig.get("exit_price"))]
        levels = [(l, v) for l, v in levels if v is not None][:8]
        cols, gap, tx0, ty0 = 4, 14, 48, 344
        tw, th = (W - 96 - 3 * gap) / cols, 92
        for i, (label, val) in enumerate(levels):
            r, c = divmod(i, cols)
            x0 = W - 48 - (c + 1) * tw - c * gap      # راست‌به‌چپ
            y0 = ty0 + r * (th + gap)
            hot = label.startswith("TP")
            d.rounded_rectangle([x0, y0, x0 + tw, y0 + th], 12,
                                fill=(16, 22, 36), outline=(212, 175, 55) if hot else (52, 60, 88), width=2)
            _fa_text(d, (x0 + tw - 14, y0 + 12), label, f_lbl, gold_l if hot else dim, anchor="ra")
            d.text((x0 + 14, y0 + th - 14), _fmt_price(val), font=f_num, fill=txt_col, anchor="ls")

        # ── کاشی‌های آمار ──
        n_rows = -(-len(levels) // cols)
        stats = [("پیپ", sig.get("pips")), ("ریسک/ریوارد", f"{sig.get('r_multiple') or 0}R"),
                 ("سود/زیان هر لات", _sgn(pnl))]
        sy = ty0 + n_rows * (th + gap) + 10
        if len(levels) % cols == 0:
            sy -= 0
        for i, (label, val) in enumerate(stats):
            x0 = W - 48 - (i + 1) * tw - i * gap
            d.rounded_rectangle([x0, sy, x0 + tw, sy + 74], 12, fill=(10, 14, 24), outline=(52, 60, 88), width=2)
            _fa_text(d, (x0 + tw - 14, sy + 10), label, f_lbl, dim, anchor="ra")
            d.text((x0 + 14, sy + 62), str(val if val is not None else "—"), font=f_num, fill=gold_l, anchor="ls")

        if f_lbl:
            d.text((48, H - 44), "Azadi VIP — Transparent Trading", font=f_lbl, fill=(109, 118, 140))

        out = BytesIO()
        img.save(out, "PNG")
        out.seek(0)
        return out
    except Exception as e:
        log.warning(f"render_result_card failed: {e}")
        return None


def result_card_caption(sig: dict) -> str:
    """کپشن کارت نتیجه (وقتی تصویر ساخته شد)."""
    return (f"🏁 <b>نتیجه‌ی سیگنال #{sig.get('no', '')} · {sig['symbol']}</b>\n"
            f"{_res_label(str(sig.get('result') or ''))} · خروج <code>{_fmt_price(sig.get('exit_price'))}</code>\n"
            f"📐 {sig.get('pips', 0)} پیپ · {sig.get('r_multiple', 0)}R · لات: {_sgn(float(sig.get('pnl_per_lot') or 0))}\n"
            "محاسبه‌ی سهم هر عضو در پایان دوره‌ی تسویه انجام می‌شود.")


async def post_result_card_to_vip(bot, sig: dict) -> bool:
    """(ب) کارت نتیجه در کانال VIP پست می‌شود؛ در صورت خطا متن قالب‌بندی‌شده."""
    vip_id = get_vip_channel_id_full()
    if not vip_id:
        return False
    card = await asyncio.to_thread(render_result_card, sig)
    try:
        if card is not None:
            await bot.send_photo(chat_id=vip_id, photo=card, caption=result_card_caption(sig),
                                 parse_mode=ParseMode.HTML)
        else:
            await bot.send_message(chat_id=vip_id, text=result_card_caption(sig),
                                   parse_mode=ParseMode.HTML)
        return True
    except Exception as e:
        log.warning(f"post result card to VIP: {e}")
        try:
            await bot.send_message(chat_id=vip_id, text=result_card_caption(sig), parse_mode=ParseMode.HTML)
            return True
        except Exception as e2:
            log.error(f"post result text to VIP: {e2}")
            return False


async def share_close_notify(bot, sid: str):
    """پس از ثبت نتیجه توسط ادمین: کارت در کانال VIP + پیام شخصی هر عضو (سود/زیان خودش)."""
    sig = share_store.get_signal(sid)
    if not sig or sig.get("status") != "closed":
        return
    await post_result_card_to_vip(bot, sig)
    await share_broadcast_result(bot, sid)


def render_partner_card(ref: dict, tier_label: str = ""):
    """کارت شریک (قابل اشتراک/فوروارد): کد و لینک دعوت + مزیت هر دو طرف."""
    if not _HAS_PIL:
        return None
    try:
        f_head = _fa_font(44, bold=True)
        f_body = _fa_font(30)
        if f_head is None:
            return None
        W, H = 1080, 720
        img = Image.new("RGB", (W, H), (5, 7, 13))
        d = ImageDraw.Draw(img)
        for i in range(300):
            a = int(24 * (1 - i / 300))
            d.line([(0, i), (W, i)], fill=(5 + a, 7 + a, 13 + int(a * 1.8)))
        gold = (212, 175, 55)
        gold_l = (240, 207, 106)
        d.rectangle([0, 0, W, 6], fill=gold)
        d.rectangle([0, H - 6, W, H], fill=(26, 30, 46))
        _fa_text(d, (W / 2, 84), "AZADI VIP", f_head, gold_l, anchor="ma")
        _fa_text(d, (W / 2, 150), "دعوت شو، هر دو برنده", f_head, (244, 246, 250), anchor="ma")
        _fa_text(d, (W / 2, 236), "بدون پرداخت اولیه؛ فقط سهمی از سود واقعی", f_body, (167, 176, 194), anchor="ma")
        _fa_text(d, (W / 2, 300), f"تخفیف سهم برای شما و دعوت‌کننده: {ref.get('discount_for_each', 0)} درصد", f_body, gold_l, anchor="ma")
        # کد دعوت
        d.rounded_rectangle([W / 2 - 250, 380, W / 2 + 250, 470], 16,
                            outline=gold, width=3, fill=(10, 14, 24))
        code = str(ref.get("code") or "")
        if f_body:
            d.text((W / 2, 425), code, font=f_body, fill=gold_l, anchor="mm")
        # لینک
        link = str(ref.get("link") or "")
        if link.startswith("http") and f_body:
            d.text((W / 2, 520), link, font=f_body, fill=(167, 176, 194), anchor="mm")
        _fa_text(d, (W / 2, 580), "این کارت را برای دوستانت بفرست", f_body, (109, 118, 140), anchor="ma")
        out = BytesIO()
        img.save(out, "PNG")
        out.seek(0)
        return out
    except Exception as e:
        log.warning(f"render_partner_card failed: {e}")
        return None


async def share_send_partner_card(bot, uid: int):
    """کارت شریک را در پیوی کاربر می‌فرستد (با متن جایگزین در صورت خطا)."""
    try:
        ref = await asyncio.to_thread(referral_state_for_user, uid)
        if not ref or not ref.get("code"):
            await _safe_send(bot, uid, "کد دعوت مخصوص اعضای فعال شراکت در سود است.")
            return None
        card = await asyncio.to_thread(render_partner_card, ref)
        text = (f"🤝 <b>کارت شریک تو</b>\n\n"
                f"کد دعوت: <code>{ref['code']}</code>\n"
                f"لینک دعوت: <code>{ref['link']}</code>\n\n"
                f"هر دو طرف (تو و دعوت‌شده) به ازای هر معرفیِ فعال، {ref.get('discount_for_each', 0)} واحد "
                f"تخفیف روی درصد سهم می‌گیرید (تا سقف {ref.get('cap', 0)} واحد).\n"
                "این پیام/کارت را می‌توانی برای دوستانت بفرستی.")
        if card is not None:
            try:
                await bot.send_photo(chat_id=uid, photo=card, caption=text, parse_mode=ParseMode.HTML)
                return ref
            except Exception:
                pass
        await _safe_send(bot, uid, text)
        return ref
    except Exception as e:
        log.error(f"partner card {uid}: {e}")
        return None


# ══════════════════════════════════════════════════════════════════════
# ردیاب قیمت (اختیاری · پیش‌فرض خاموش · بدون وابستگی اضافه)
# ══════════════════════════════════════════════════════════════════════
def _yahoo_symbol(symbol: str) -> str:
    s = (symbol or "").upper()
    if s.startswith("XAU") or s.startswith("GOLD"):
        return "GC=F"
    if s.startswith("BTC"):
        return "BTC-USD"
    if s.startswith("ETH"):
        return "ETH-USD"
    if s.endswith("USD"):
        return s + "=X"
    return s + "=X"


def _fetch_price(symbol: str) -> Optional[float]:
    """آخرین قیمت نماد از API عمومی (بدون کلید). فقط وقتی ماژول ردیاب روشن است صدا زده می‌شود."""
    try:
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{_yahoo_symbol(symbol)}?interval=1m&range=1d"
        req = _urlreq.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; AzadiVIP/1.0)"})
        with _urlreq.urlopen(req, timeout=8) as r:
            data = json.loads(r.read().decode())
        return float(data["chart"]["result"][0]["meta"]["regularMarketPrice"])
    except Exception as e:
        log.warning(f"price fetch {symbol}: {e}")
        return None


async def share_price_tracker_tick(bot) -> int:
    """اگر قیمت به TP یا SL رسید، سیگنال خودکار بسته و نتیجه ارسال می‌شود (فلگ، پیش‌فرض خاموش)."""
    global _PT_LAST_RUN
    cfg = share_store.get_config()
    if not cfg.get("price_tracker_enabled"):
        return 0
    interval = max(1, int(cfg.get("price_tracker_interval_min", 5)))
    if time.time() - _PT_LAST_RUN < interval * 60:
        return 0
    _PT_LAST_RUN = time.time()
    closed = 0
    prices: dict = {}
    for sig in share_store.list_signals({"status": "open"}, limit=30):
        sym = sig["symbol"]
        if sym not in prices:
            prices[sym] = await asyncio.to_thread(_fetch_price, sym)
        price = prices[sym]
        if not price:
            continue
        buy = sig["direction"] == "buy"
        sl, entry = float(sig["sl"]), float(sig["entry"])
        hit = None
        if (buy and price <= sl) or (not buy and price >= sl):
            hit = "sl"
        else:
            for i, tp in enumerate(sig.get("tps") or []):
                if (buy and price >= float(tp)) or (not buy and price <= float(tp)):
                    hit = f"tp{i + 1}"
                    break
        if hit:
            try:
                s2 = await asyncio.to_thread(share_signal_close, sig["id"], hit, None)
                await share_close_notify(bot, s2["id"])
                closed += 1
                log.info(f"📡 price-tracker auto-closed #{s2.get('no')} at {hit} (price={price})")
            except Exception as e:
                log.warning(f"price-tracker close {sig['id']}: {e}")
    return closed


# ══════════════════════════════════════════════════════════════════════
# گزارش ماهانه‌ی شفاف برای کانال عمومی (فاز ۳)
# ══════════════════════════════════════════════════════════════════════
async def share_monthly_report(bot) -> bool:
    try:
        due = await asyncio.to_thread(monthly_report_due)
        if not due:
            return False
        month, text = due
        sent = False
        try:
            if FORCE_JOIN_CHANNEL:
                await bot.send_message(chat_id=FORCE_JOIN_CHANNEL, text=text, parse_mode=ParseMode.HTML,
                                       disable_web_page_preview=True)
                sent = True
        except Exception as e:
            log.warning(f"monthly report to public channel: {e}")
        for admin in ADMIN_IDS:
            try:
                await bot.send_message(chat_id=admin, text=text, parse_mode=ParseMode.HTML)
                sent = True
            except Exception:
                pass
        if sent:
            await asyncio.to_thread(mark_report_sent, month)
            log.info(f"📊 monthly transparent report sent for {month}")
        return sent
    except Exception as e:
        log.error(f"monthly report: {e}")
        return False
