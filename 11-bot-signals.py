# -*- coding: utf-8 -*-
# ═══ 11-bot-signals ═══
# کلیک روی دکمه‌ی کانال ⇒ ثبت مشارکت با یک کلیک؛ انتشار در کانال؛ اعلان اصلاح/نتیجه/لغو؛
# و نگهبان دوره‌ای (سررسید صورت‌حساب، هشدار پایان روز، پاک‌سازی ویدئو).


def _tps_text(tps) -> str:
    return " — ".join(fmt_price(x) for x in tps)

def _entry_text(snap: dict) -> str:
    if snap["entry_low"] == snap["entry_high"]:
        return fmt_price(snap["entry"])
    return f"{fmt_price(snap['entry_low'])} تا {fmt_price(snap['entry_high'])} (مرجع {fmt_price(snap['entry'])})"

def levels_block(snap: dict, with_prices: bool = True) -> Raw:
    """
    سطوح سیگنال همراه با پیپ و ریوارد هر هدف.
    with_prices=False ⇒ نسخه‌ی عمومی کانال: فقط فاصله‌ها به پیپ، بدون قیمت‌ها.
    """
    m = metrics_of(snap)
    lines = []
    if with_prices:
        if snap["entry_low"] == snap["entry_high"]:
            lines.append(t("lv_entry", price=fmt_price(snap["entry"])))
        else:
            lines.append(t("lv_entry_range", low=fmt_price(snap["entry_low"]), high=fmt_price(snap["entry_high"]),
                           price=fmt_price(snap["entry"])))
        lines.append(t("lv_sl", price=fmt_price(snap["sl"]), pips=fmt_pips(m["risk"])))
        for i, tp in enumerate(m["targets"], 1):
            lines.append(t("lv_tp", n=i, price=fmt_price(tp["price"]), pips=fmt_pips(tp["pips"]), rr=fmt_rr(tp["rr"])))
    else:
        lines.append(t("lv_pub_sl", pips=fmt_pips(m["risk"])))
        for i, tp in enumerate(m["targets"], 1):
            lines.append(t("lv_pub_tp", n=i, pips=fmt_pips(tp["pips"]), rr=fmt_rr(tp["rr"])))
    return Raw("\n".join(lines))

def _notes_block(snap: dict) -> Raw:
    return Raw(t("signal_notes", notes=snap["notes"]) if snap.get("notes") else "")

def _version_tag(snap: dict) -> Raw:
    return Raw(t("sig_version_tag", version=snap["version"]) if int(snap.get("version") or 1) > 1 else "")

def signal_detail_text(snap: dict, p: dict) -> str:
    """کارت کامل سیگنال برای عضوِ مشارکت‌کننده (با برآورد ریسک/سود به لات ثابت خودش)."""
    m = metrics_of(snap)
    unit = D(p["contract_size"]) * D(p["lot"])
    risk_usd = abs(D(snap["entry"]) - D(snap["sl"])) * unit
    reward_usd = abs(D(snap["tps"][-1]) - D(snap["entry"])) * unit
    lot_label = "حجم بیت‌کوین تو (هم‌ریسک با لات طلایت)" if is_btc(snap) else "لات ثابت تو"
    return t("signal_detail", price_line=member_price_line(snap), sid=snap["sid"], version=_version_tag(snap), badge=t("badge_participated"),
             symbol=sym_of(snap), direction=DIRECTION_FA[snap["direction"]], levels=levels_block(snap), rr=fmt_rr(m["rr_last"]),
             lot_label=Raw(lot_label), lot=fmt_lot(p["lot"]), risk_usd=fmt_money(risk_usd), reward_usd=fmt_money(reward_usd),
             notes=_notes_block(snap), pid=p["pid"])

def channel_text(sig: dict) -> str:
    """پست کانال: پیپ و ریوارد همیشه؛ قیمت‌ها و توضیح فقط اگر تنظیم channel_show_levels روشن باشد."""
    show_levels = bool(cfg().get("channel_show_levels"))
    minutes = int((parse_iso(sig["valid_until"]) - parse_iso(sig["published_at"])).total_seconds() // 60)
    return t("channel_signal", sid=sig["sid"], symbol=sym_of(sig), direction=DIRECTION_FA[sig["direction"]],
             levels=levels_block(sig, with_prices=show_levels), rr=fmt_rr(metrics_of(sig)["rr_last"]),
             valid_until=fmt_time(sig["valid_until"]), valid_min=minutes,
             notes=_notes_block(sig) if show_levels else Raw(""), )


# ══════════════════════════════════════════════════════════════════════
# کلیک کاربر (بخش ۸)
# ══════════════════════════════════════════════════════════════════════
async def handle_signal_click(update: Update, ctx: ContextTypes.DEFAULT_TYPE, sid: str):
    tu = update.effective_user
    chat = tu.id
    ensure_user(tu.id, tu.username or "", tu.full_name or "")
    res = participate(tu.id, sid)
    st = res["status"]
    bot = ctx.bot

    if st in ("ok", "duplicate"):
        head = t("participation_ok") if st == "ok" else t("participation_duplicate")
        await safe_send(bot, chat, head)
        sig = get_signal(sid) or {}
        await send_card(bot, chat, signal_detail_text(res["snapshot"], res["participation"]),
                        kb([(BTN["invoice"], "m:inv"), (BTN["archive"], "m:arch")], menu_button()),
                        photo=(sig.get("image_file_id") or await media_file_id(bot, signal_media_key(res["snapshot"], "full"), lambda: card_for(res["snapshot"], with_prices=True), caption=f"آرشیو کارت کامل سیگنال {sid}")))
        return

    simple = {
        "not_found": ("signal_not_found", None),
        "expired": ("signal_expired", None),
        "closed": ("signal_closed", None),
        "pending": ("status_pending", None),
        "rejected": ("status_rejected", kb([(BTN["support"], "m:sup")])),
        "suspended": ("status_suspended", kb([(BTN["support"], "m:sup")])),
        "restricted": ("restricted_access", kb([(BTN["support"], "m:sup")])),
        "overdue": ("overdue_access", kb([(BTN["invoice"], "m:inv")])),
        "resubmit": ("revalidation_howto", kb([(BTN["send_video"], "m:vid")])),
    }
    if st == "not_registered":
        u = get_user(tu.id)
        started = u and u.get("reg_step") and u["validation"] == "draft"
        await safe_send(bot, chat, t("no_access"),
                        kb([(BTN["resume_reg"] if started else BTN["start_reg"],
                             "reg:resume" if started else "reg:start")], [(BTN["decline"], "reg:decline")]))
    elif st in simple:
        key, markup = simple[st]
        await safe_send(bot, chat, t(key), markup)
    else:
        await safe_send(bot, chat, t("access_denied"))


# ══════════════════════════════════════════════════════════════════════
# انتشار و اعلان‌ها
# ══════════════════════════════════════════════════════════════════════
def signal_link(sid: str) -> str:
    return f"https://t.me/{BOT_USERNAME}?start=sig_{sid}"

def channel_is_notice() -> bool:
    """پیش‌فرض: پست کانال فقط اطلاعیه است (بدون جهت، پیپ، ریوارد و قیمت). teaser = رفتار قدیمی."""
    return str(cfg().get("channel_post_mode") or "notice") != "teaser"

def channel_notice_text(sig: dict) -> str:
    """متن اطلاعیه‌ی کانال؛ متن دلخواه ادمین (channel_notice_text) با جایگزین‌های امن، وگرنه متن پیش‌فرض."""
    minutes = int((parse_iso(sig["valid_until"]) - parse_iso(sig["published_at"])).total_seconds() // 60)
    until, symbol = fmt_time(sig["valid_until"]), sig.get("symbol") or "XAUUSD"
    custom = str(cfg().get("channel_notice_text") or "").strip()
    if custom:
        body = custom.replace("\\n", "\n")
        for key, val in (("{sid}", sig["sid"]), ("{symbol}", symbol), ("{valid_until}", until), ("{minutes}", str(minutes))):
            body = body.replace(key, val)
        return t("channel_notice_custom", body=body, sid=sig["sid"])
    return t("channel_notice", symbol=symbol, valid_until=until, valid_min=minutes, sid=sig["sid"])

async def publish_to_channel(bot: Bot, sig: dict):
    """
    (موفق؟, توضیح). پست کانال: جهت، فاصله‌ها به پیپ، ریسک به ریوارد و مهلت (قیمت‌ها فقط با channel_show_levels).
    اگر سیگنال عکس دارد و «عکس در کانال» روشن است، همراه پست می‌رود؛ خطای عکس به ارسال بدون عکس برمی‌گردد.
    """
    if not CHANNEL_ID:
        return False, "AZADI_CHANNEL_ID تنظیم نشده است"
    notice = channel_is_notice()
    text = channel_notice_text(sig) if notice else channel_text(sig)
    markup = kb([(BTN["get_signal"], None, signal_link(sig["sid"]))])
    photo = sig.get("image_file_id") if sig.get("image_public", True) else None
    if not sig.get("image_file_id"):                   # عکس دستی ندارد ⇒ file_id کارت از آرشیو تلگرام
        variant = "notice" if notice else "full"
        try:
            photo = await media_file_id(
                bot, signal_media_key(sig, variant),
                lambda: card_for(sig, with_prices=bool(cfg().get("channel_show_levels")) and not notice, notice=notice),
                caption=f"آرشیو کارت {variant} سیگنال {sig.get('sid')}"
            )
        except Exception:
            log.exception("آماده‌سازی کارت سیگنال ناموفق بود؛ پست بدون عکس ارسال می‌شود")
            photo = None
    last_err = ""
    for attempt in range(3):                           # تا ۳ تلاش (قطعی/کندی لحظه‌ای تلگرام)
        try:
            msg = None
            if photo:
                try:
                    if len(text) <= 1000:
                        msg = await bot.send_photo(CHANNEL_ID, photo, caption=text, parse_mode=ParseMode.HTML,
                                                   reply_markup=markup)
                    else:
                        await bot.send_photo(CHANNEL_ID, photo)
                except TelegramError as e:
                    log.warning(f"عکس سیگنال در کانال ارسال نشد؛ فقط متن می‌رود: {e}")
            if msg is None:
                msg = await bot.send_message(CHANNEL_ID, text, parse_mode=ParseMode.HTML, reply_markup=markup)
            set_channel_message(sig["sid"], msg.message_id)
            asyncio.create_task(prebuild_signal_media(bot, sig))   # کارت کامل از قبل آماده می‌شود تا کلیک اعضا سریع باشد
            return True, ""
        except TelegramError as e:
            last_err = str(e)
            log.error(f"انتشار در کانال (تلاش {attempt + 1}/3): {e}")
            await asyncio.sleep(2)
        except Exception as e:
            log.exception("خطای غیرمنتظره در انتشار کانال")
            return False, f"{type(e).__name__}: {e}"
    return False, last_err

async def channel_send(bot: Bot, text: str, photo: Optional[str] = None):
    if CHANNEL_ID:
        try:
            if photo:
                await send_card(bot, CHANNEL_ID, text, None, photo)
            else:
                await bot.send_message(CHANNEL_ID, text, parse_mode=ParseMode.HTML)
        except TelegramError as e:
            log.warning(f"پست کانال: {e}")

async def channel_post(bot: Bot, key: str, photo: Optional[str] = None, **kw):
    await channel_send(bot, t(key, **kw), photo)

def channel_closed_text(sig: dict, note: str = "") -> str:
    """متن پست کانال برای بسته‌شدن سیگنال (sig باید نتیجه و قیمت خروج را داشته باشد؛ توضیح مدیر اگر بود می‌آید)."""
    pip = pip_for(sig)
    ref_pips = signed_pips(sig["direction"], sig["entry"], sig["exit_price"], pip)
    return t("channel_closed", sid=sig["sid"], direction=DIRECTION_FA[sig["direction"]],
             outcome=outcome_label(sig), pips=fmt_pips(ref_pips, signed=True)) + str(_admin_note(note))

def channel_event_text(kind: str, sig: dict, price=None, note: str = "", reason: str = "") -> str:
    """متن دقیق پست کانال برای هر رخداد (برای پیش‌نمایش و ارسال)، همراه توضیح یا دلیل مدیر اگر وجود داشته باشد.
    kind: activate | risk_free | close | correct | cancel."""
    if kind in ("close", "correct"):
        px = norm_number(str(price))
        return channel_closed_text({**sig, **classify_outcome(sig, px), "exit_price": float(px)}, note)
    if kind == "activate":
        return t("channel_activated", sid=sig["sid"], direction=DIRECTION_FA[sig["direction"]]) + str(_admin_note(note))
    if kind == "risk_free":
        return t("channel_risk_free", sid=sig["sid"]) + str(_admin_note(note))
    extra = t("channel_reason", reason=reason) if reason and reason.strip() not in ("", "—") else ""
    return t("channel_cancelled", sid=sig["sid"]) + extra

def _admin_note(note: str) -> Raw:
    return Raw(t("signal_admin_note", note=note) if note else "")

def _fmt_r(x) -> str:
    return "—" if x is None else f"{float(x):+.1f}R"

def member_event_text(kind: str, sig: dict, note: str = "", reason: str = "") -> str:
    """متن پیام اعضای مشارکت‌کننده برای لغو/ریسک‌فری/فعال‌شدن (برای پیش‌نمایش و ارسال)."""
    if kind == "activate":
        return t("signal_activated_dm", sid=sig["sid"], symbol=sym_of(sig), direction=DIRECTION_FA[sig["direction"]],
                 entry=fmt_price(sig["entry"]), sl=fmt_price(sig["sl"]), note=_admin_note(note))
    if kind == "risk_free":
        return t("signal_riskfree_dm", sid=sig["sid"], entry=fmt_price(sig["entry"]), note=_admin_note(note))
    key = "signal_limit_cancelled_dm" if sig.get("outcome") == "limit_cancelled" else "signal_cancelled_dm"
    return t(key, sid=sig["sid"], symbol=sym_of(sig), direction=DIRECTION_FA[sig["direction"]], levels=levels_block(sig),
             reason=reason or sig.get("close_reason") or "—")

async def _send_members(bot: Bot, uids: list, text: str, photo: Optional[str] = None) -> tuple:
    """ارسال یک متن به همه‌ی اعضا؛ هیچ خطایی بقیه را متوقف نمی‌کند. خروجی: (موفق, ناموفق)."""
    ok = bad = 0
    for uid in uids:
        try:
            m = await send_card(bot, uid, text, None, photo)
        except Exception:
            log.exception(f"ارسال اعلان به {uid}")
            m = None
        if m:
            ok += 1
        else:
            bad += 1
    if bad:
        log.warning(f"اعلان سیگنال: {ok} موفق، {bad} ناموفق")
    return ok, bad

async def notify_results(bot: Bot, closed: dict, to_channel: bool = True,
                         channel_photo: Optional[str] = None, member_photo: Optional[str] = None,
                         to_members: bool = True):
    sig = closed["signal"]
    pip = pip_for(sig)
    if to_channel:
        await channel_send(bot, channel_closed_text(sig, sig.get("close_note") or ""), channel_photo)
    if not to_members:
        return (0, 0)
    note = _admin_note(sig.get("close_note") or "")
    ok = bad = 0
    for p in closed["participations"]:
        r = p["result"]
        try:
            m = await send_card(bot, p["uid"], t("signal_result_dm", sid=sig["sid"], symbol=sym_of(sig), direction=DIRECTION_FA[p["direction"]],
                                                 outcome=outcome_label(sig), entry=fmt_price(p["entry_ref"]),
                                                 exit_price=fmt_price(r["exit_price"]),
                                                 pips=fmt_pips(to_pips(r["price_move"], pip), signed=True),
                                                 rr=_fmt_r(sig.get("exit_rr")), lot=fmt_lot(p["lot"]),
                                                 lot_label=Raw("حجم بیت‌کوین" if is_btc(sig) else "لات ثابت"),
                                                 net=fmt_pnl(r["net"]), note=note), None, member_photo)
        except Exception:
            log.exception(f"ارسال نتیجه به {p['uid']}")
            m = None
        ok, bad = (ok + 1, bad) if m else (ok, bad + 1)
    return (ok, bad)

async def notify_cancel(bot: Bot, sig: dict, uids: list, to_channel: bool = True,
                        channel_photo: Optional[str] = None, member_photo: Optional[str] = None,
                        to_members: bool = True):
    if to_channel:
        await channel_send(bot, channel_event_text("cancel", sig, reason=sig.get("close_reason") or ""), channel_photo)
    if not to_members:
        return (0, 0)
    return await _send_members(bot, uids, member_event_text("cancel", sig), member_photo)

async def notify_activated(bot: Bot, sig: dict, uids: list, note: str = "", to_channel: bool = False,
                           channel_photo: Optional[str] = None, member_photo: Optional[str] = None,
                           to_members: bool = True):
    if to_channel:
        await channel_send(bot, channel_event_text("activate", sig, note=note), channel_photo)
    if not to_members:
        return (0, 0)
    return await _send_members(bot, uids, member_event_text("activate", sig, note=note), member_photo)

async def notify_risk_free(bot: Bot, sig: dict, uids: list, note: str = "", to_channel: bool = False,
                           channel_photo: Optional[str] = None, member_photo: Optional[str] = None,
                           to_members: bool = True):
    if to_channel:
        await channel_send(bot, channel_event_text("risk_free", sig, note=note), channel_photo)
    if not to_members:
        return (0, 0)
    return await _send_members(bot, uids, member_event_text("risk_free", sig, note=note), member_photo)

async def notify_settlement(bot: Bot, invoices: list):
    for inv in invoices:
        await safe_send(bot, inv["uid"], t("settlement_ready"), kb([(BTN["invoice"], f"inv:{inv['invoice_id']}")]))


# ══════════════════════════════════════════════════════════════════════
# نگهبان دوره‌ای (هر ۶۰ ثانیه)
# ══════════════════════════════════════════════════════════════════════
async def watcher(bot: Bot):
    last_purge = 0.0
    while True:
        try:
            for inv in refresh_overdue():
                await safe_send(bot, inv["uid"], t("invoice_overdue_dm", invoice_id=inv["invoice_id"]),
                                kb([(BTN["invoice"], f"inv:{inv['invoice_id']}")]))
            await day_end_alerts(bot)
            if time.time() - last_purge > 86400:
                purge_old_videos()
                last_purge = time.time()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("خطا در نگهبان")
        await asyncio.sleep(60)

async def day_end_alerts(bot: Bot):
    """روز پایان‌یافته با سیگنال باز یا آماده‌ی تسویه ⇒ یک‌بار به مالک‌ها اطلاع می‌دهد."""
    today = trading_day()
    for day in pending_days():
        if day >= today:
            continue
        book = storage.daily_books.get({"day": day}) or {}
        open_n = storage.signals.count({"day": day, "status": "published"})
        if open_n and not book.get("alerted_open"):
            storage.daily_books.upsert({"day": day}, {"status": book.get("status", "open"), "alerted_open": True})
            for uid in OWNER_IDS:
                await safe_send(bot, uid, t("a_day_alert", day=day, count=open_n))
        elif not open_n and not book.get("alerted_settle"):
            storage.daily_books.upsert({"day": day}, {"status": book.get("status", "open"), "alerted_settle": True})
            for uid in OWNER_IDS:
                await safe_send(bot, uid, t("a_settle_alert", day=day))
