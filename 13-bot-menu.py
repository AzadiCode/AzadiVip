# -*- coding: utf-8 -*-
# ═══ 13-bot-menu ═══
# منوی کامل «شراکت در سود» داخل خود ربات (بدون نیاز به مینی‌اپ):
# معرفی و قوانین · عضویت مرحله‌به‌مرحله · حساب من · سیگنال‌ها و «گرفتم/نگرفتم» · صورتحساب و ثبت TXID ·
# تأیید روزانه (ویدیو) و امتیاز اعتبار · دعوت دوستان · سابقه‌ی تسویه‌ها · کارنامه‌ی شفاف · تنظیمات · خروج.
# همه‌ی منطق و ذخیره‌سازی همان سرویس‌های موجود (05/06) است؛ این فایل فقط رابط تلگرامی است.
#
# callback_data ها همه با «sh:» شروع می‌شوند (به‌جز mark:… که در ماژول ۱۲ است).

from telegram import BotCommand

_SEP = "━━━━━━━━━━━━━━"
_TIER_ICON = {}
_PERIOD_FA = {"daily": "روزانه", "weekly": "هفتگی"}
_VERIFY_FA = {"waiting": "منتظر ویدیوی تو ", "submitted": "در حال بررسی ", "approved": "تأیید شد ✓",
              "rejected": "رد شد ✗", "suspicious": "نیاز به بررسی"}


# ══════════════════════════════════════════════════════════════════════
# کمکی‌ها
# ══════════════════════════════════════════════════════════════════════
def _b(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text, callback_data=data)


def _e(x) -> str:
    return _html.escape(str(x if x is not None else ""))


def _pct(x) -> str:
    return _fmt_price(x) + "٪"


def _tier_pct(cfg: dict, tier: str, period: str = "daily") -> float:
    t = cfg["tiers"][tier]
    return round(float(t["pct"]) * float((cfg.get("period_mult") or {}).get(period, 1.0)), 2)


def _tier_label(cfg: dict, tier: str) -> str:
    t = (cfg.get("tiers") or {}).get(tier) or {}
    return f"{t.get('label', tier)} ({t.get('range', '')})".replace(" ()", "")


def _nav_rows(extra=None, menu=True):
    rows = list(extra or [])
    tail = [_b("منوی شراکت", "sh:menu")] if menu else []
    tail.append(_b("منوی اصلی", "home"))
    rows.append(tail)
    return rows


async def _show(update: Update, text: str, kb=None):
    """اگر از دکمه آمده، همان پیام را ویرایش می‌کند؛ وگرنه پیام تازه می‌فرستد."""
    markup = InlineKeyboardMarkup(kb) if isinstance(kb, list) else kb
    q = update.callback_query
    if q and q.message:
        try:
            await q.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=markup,
                                      disable_web_page_preview=True)
            return
        except BadRequest as ex:
            if "not modified" in str(ex).lower():
                return
        except Exception as ex:
            log.warning(f"_show edit: {ex}")
    chat_id = update.effective_chat.id if update.effective_chat else update.effective_user.id
    await ctx_bot(update).send_message(chat_id=chat_id, text=text, parse_mode=ParseMode.HTML,
                                       reply_markup=markup, disable_web_page_preview=True)


def ctx_bot(update: Update):
    q = update.callback_query
    if q:
        return q.get_bot()
    return update.get_bot()


async def _load(uid: int):
    """(config, حساب فعال/متوقف یا None)"""
    def _f():
        cfg = share_store.get_config()
        acc = share_store.get_account(uid)
        return cfg, (acc if acc and acc.get("status") in ("active", "suspended") else None)
    return await asyncio.to_thread(_f)


async def _need_member(update: Update) -> bool:
    """False برگرداند یعنی کاربر عضو نیست و پیام راهنما نشان داده شد."""
    cfg, acc = await _load(update.effective_user.id)
    if acc:
        return True
    await _show(update, "این بخش فقط برای اعضای «شراکت در سود» است.\nابتدا عضو شو؛ فقط چند ثانیه زمان می‌برد.",
                _nav_rows([[_b("شروع شراکت در سود", "sh:join")]], menu=False))
    return False


# ══════════════════════════════════════════════════════════════════════
# منوی اصلی ربات و منوی شراکت
# ══════════════════════════════════════════════════════════════════════
async def shb_home(update: Update, ctx: ContextTypes.DEFAULT_TYPE, edit: bool = False):
    user = update.effective_user
    cfg, acc = await _load(user.id)
    name = _e(user.first_name or "دوست من")
    text = (
        "<b>Azadi VIP Trading Terminal</b>\n\n"
        f"سلام {name}\n"
        "اینجا سیگنال‌های طلا را سریع، شفاف و بدون تأخیر دریافت می‌کنی.\n\n"
        "<b>شراکت در سود</b>\n"
        "بدون پرداخت اولیه شروع کن. فقط از سود واقعی معامله‌هایت سهم پرداخت می‌کنی و اگر سود نکنی، چیزی نمی‌پردازی.\n\n"
        "از دکمه‌های زیر شروع کن\n"
        "<i>(بار اول ممکن است لازم باشد VPN روشن باشد)</i>"
    )
    rows = []
    if WEBAPP_URL:
        rows.append([InlineKeyboardButton("داشبورد VIP", web_app=WebAppInfo(url=WEBAPP_URL))])
    rows.append([_b("❖ شراکت در سود", "sh:menu")])
    if acc:
        rows.append([_b("◆ سیگنال‌ها", "sh:sig"), _b("حساب من", "sh:acc")])
    if cfg.get("sub_enabled") and WEBAPP_URL:
        rows.append([InlineKeyboardButton("خرید اشتراک VIP", web_app=WebAppInfo(url=WEBAPP_URL))])
    rows.append([_b("★ کارنامه‌ی شفاف", "sh:rec"), _b("راهنما", "help")])
    if user.id in ADMIN_IDS and WEBAPP_URL:
        rows.append([InlineKeyboardButton("پنل ادمین", web_app=WebAppInfo(url=WEBAPP_URL))])
    if edit:
        await _show(update, text, rows)
    else:
        await update.effective_message.reply_text(text, parse_mode=ParseMode.HTML,
                                                   reply_markup=InlineKeyboardMarkup(rows))


async def shb_menu(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    cfg, acc = await _load(uid)
    if not cfg.get("share_enabled"):
        await _show(update, "<b>شراکت در سود فعلاً غیرفعال است.</b>\nبه‌زودی دوباره فعال می‌شود.", _nav_rows(menu=False))
        return
    if not acc:
        lines = []
        for k, t in cfg["tiers"].items():
            lines.append(f"<b>{_e(t['label'])}</b> ({_e(t['range'])}) · لات {t['lot']} · سهم {_pct(_tier_pct(cfg, k))}")
        text = (
            "❖ <b>شراکت در سود</b>\n"
            "سیگنال‌های VIP را رایگان دریافت کن و فقط از سود واقعی‌ات سهم پرداخت کن.\n\n"
            f"• {cfg.get('trial_days', 3)} روز اول کاملاً رایگان\n"
            "• سهم فقط از سود حساب می‌شود\n"
            "• دوره‌ای که با ضرر تمام شود، پرداختی ندارد\n"
            "• سیگنال‌ها بدون تأخیر داخل همین چت ارسال می‌شود\n\n"
            f"{_SEP}\n<b>سطح‌های حساب</b>\n" + "\n".join(lines) + "\n\n"
            "<i>سطح را بر اساس موجودی واقعی حساب معاملاتی‌ات انتخاب می‌کنی.</i>"
        )
        rows = [[_b("شروع شراکت در سود", "sh:join")],
                [_b("چطور کار می‌کند؟", "sh:about"), _b("★ کارنامه‌ی شفاف", "sh:rec")],
                [_b("منوی اصلی", "home")]]
        await _show(update, text, rows)
        return

    st = await asyncio.to_thread(share_state_for_user, uid)
    a, t = st["account"], st.get("totals") or {}
    unpaid = [i for i in st["invoices"] if i["status"] in ("unpaid", "submitted")]
    head = ("<b>دسترسی‌ات فعلاً قطع است.</b>" if a["status"] == "suspended" else "<b>حسابت فعال است.</b>")
    lines = [f"❖ <b>شراکت در سود</b>\n{head}", _SEP,
             f"سطح {_e(_tier_label(cfg, a['tier']))} · لات {a['lot']}",
             f"درصد سهم: <b>{_pct(a['pct'])}</b> ({_PERIOD_FA.get(a['period'], '')})"]
    if a.get("trial_days_left", 0) > 0:
        lines.append(f"<b>{a['trial_days_left']} روز</b> دوره‌ی رایگان باقی مانده")
    lines.append(f"سود/زیان امروز: <b>{_sgn(float(t.get('today_pnl') or 0))}</b>")
    if a.get("loss_carry", 0) > 0:
        lines.append(f"ضرر جبران‌نشده: <b>{_fmt_price(a['loss_carry'])}$</b>")
    if unpaid:
        lines.append(f"صورتحساب پرداخت‌نشده: <b>{len(unpaid)} مورد / {_fmt_price(sum(float(i['amount']) for i in unpaid))}$</b>")
    v = st.get("verify")
    if v:
        lines.append(f"امتیاز اعتبار: <b>{v['credit']}/100</b>")
    open_unmarked = [g for g in st["signals"] if g["status"] == "open" and g["markable"] and g["mark"] is None]
    if open_unmarked:
        lines.append(f"\n{len(open_unmarked)} سیگنال باز هنوز علامت‌گذاری نشده است.")
    rows = [[_b("حساب من", "sh:acc"), _b("◆ سیگنال‌ها", "sh:sig")],
            [_b("◷ صورتحساب‌ها" + (f" ({len(unpaid)})" if unpaid else ""), "sh:inv"), _b("سابقه‌ی تسویه‌ها", "sh:hist")],
            [_b("✓ تأیید روزانه", "sh:ver"), _b("دعوت دوستان", "sh:ref")],
            [_b("تنظیمات", "sh:set"), _b("★ کارنامه‌ی شفاف", "sh:rec")]]
    if WEBAPP_URL:
        rows.append([InlineKeyboardButton("باز کردن داشبورد", web_app=WebAppInfo(url=WEBAPP_URL))])
    rows.append([_b("منوی اصلی", "home")])
    await _show(update, "\n".join(lines), rows)


def _rules_text(cfg: dict) -> str:
    unmarked = ("معامله‌ای که علامت نزنی، وارد‌شده حساب می‌شود." if cfg.get("unmarked_counts_as_taken")
                else "معامله‌ای که علامت نزنی، در محاسبه نمی‌آید.")
    return (
        f"۱. {cfg.get('trial_days', 3)} روز اول کاملاً رایگان است و در این مدت هیچ سهمی پرداخت نمی‌کنی.\n\n"
        f"۲. فقط معامله‌هایی حساب می‌شوند که «گرفتم» زده‌ای. سود و زیان آن‌ها با لات سطح خودت محاسبه می‌شود. {unmarked}\n\n"
        "۳. اگر دوره‌ای با ضرر تمام شود، سهمی پرداخت نمی‌کنی و ضرر به‌عنوان «ضرر جبران‌نشده» ثبت می‌شود. "
        "در دوره‌ی بعد، اول این ضرر از سودت کم می‌شود و سهم فقط از مبلغ باقی‌مانده محاسبه می‌شود، "
        f"آن هم با {cfg.get('loss_pct_reduction', 10)} واحد درصد کمتر (حداقل {cfg.get('min_pct', 5)}٪).\n\n"
        f"۴. اگر ضرر جبران‌نشده تا {cfg.get('loss_expire_days', 14)} روز جبران نشود، از حسابت پاک می‌شود.\n\n"
        f"۵. صورتحسابِ کمتر از {cfg.get('min_invoice', 1)}$ به دوره‌ی بعد منتقل می‌شود. "
        f"برای پرداخت هر صورتحساب {cfg.get('due_hours', 48)} ساعت فرصت داری؛ اگر دیر شود، دسترسی‌ات موقتاً قطع می‌شود.\n\n"
        f"۶. تغییر سطح هر {cfg.get('tier_lock_days', 30)} روز، تغییر زمان تسویه هر {cfg.get('period_lock_days', 7)} روز "
        f"و تغییر مسیر هر {cfg.get('track_lock_days', 30)} روز فقط یک‌بار ممکن است."
    )


async def shb_about(update: Update, ctx):
    cfg, acc = await _load(update.effective_user.id)
    text = (
        "❖ <b>شراکت در سود چطور کار می‌کند؟</b>\n\n"
        "تو سیگنال‌های VIP را رایگان می‌گیری و فقط وقتی معامله‌هایت سود کرد، بخشی از همان سود را به ما می‌دهی. "
        "اگر سود نکنی، چیزی پرداخت نمی‌کنی.\n\n"
        "<b>مراحل کار</b>\n"
        "۱. سطح حساب و زمان تسویه را انتخاب می‌کنی و قوانین را می‌پذیری.\n"
        "۲. لینک کانال VIP را می‌گیری و سیگنال‌ها هم‌زمان داخل همین چت برایت ارسال می‌شود.\n"
        "۳. هر معامله‌ای را که وارد شدی، با دکمه‌ی «گرفتم» ثبت می‌کنی.\n"
        "۴. آخر هر دوره، سود و زیان معامله‌هایت محاسبه می‌شود و سهم ما فقط از سود کسر می‌شود.\n\n"
        f"{_SEP}\n<b>قوانین</b>\n\n{_rules_text(cfg)}"
    )
    rows = [] if acc else [[_b("شروع شراکت در سود", "sh:join")]]
    await _show(update, text, _nav_rows(rows))


# ══════════════════════════════════════════════════════════════════════
# عضویت مرحله‌به‌مرحله
# ══════════════════════════════════════════════════════════════════════
async def shb_join_start(update: Update, ctx):
    uid = update.effective_user.id
    cfg, acc = await _load(uid)
    if not cfg.get("share_enabled"):
        raise ShareError("شراکت در سود فعلاً غیرفعال است")
    if acc:
        await shb_menu(update, ctx)
        return
    ctx.user_data["sh_join"] = {}
    ctx.user_data.pop("sh_await", None)
    rows = []
    for k, t in cfg["tiers"].items():
        rows.append([_b(f"{t['label']} · {t['range']} · {_pct(_tier_pct(cfg, k))}", f"sh:t:{k}")])
    rows.append([_b("‹ بازگشت", "sh:menu")])
    await _show(update,
                "<b>مرحله‌ی ۱ از ۴ — سطح حساب</b>\n\n"
                "موجودی واقعی حساب معاملاتی‌ات کدام بازه است؟\n"
                "حجم معامله (لات) و درصد سهم از روی همین سطح تعیین می‌شود.\n\n"
                "<i>درصدهای نشان‌داده‌شده برای تسویه‌ی روزانه است.</i>", rows)


async def shb_join_tier(update: Update, ctx, tier: str):
    cfg = share_store.get_config()
    if tier not in cfg["tiers"]:
        raise ShareError("سطح نامعتبر است")
    ctx.user_data.setdefault("sh_join", {})["tier"] = tier
    rows = [[_b(f"روزانه · سهم {_pct(_tier_pct(cfg, tier, 'daily'))}", "sh:p:daily")],
            [_b(f"هفتگی · سهم {_pct(_tier_pct(cfg, tier, 'weekly'))}", "sh:p:weekly")],
            [_b("تغییر سطح", "sh:join")]]
    await _show(update,
                "<b>مرحله‌ی ۲ از ۴ — تسویه هر چند وقت یک‌بار باشد؟</b>\n\n"
                "روزانه: هر شب سود و زیان همان روز تسویه می‌شود.\n"
                "هفتگی: هر هفته (دوشنبه تا یکشنبه) یک‌بار تسویه می‌شود.", rows)


async def shb_join_period(update: Update, ctx, period: str):
    if period not in SHARE_PERIODS:
        raise ShareError("زمان تسویه نامعتبر است")
    j = ctx.user_data.setdefault("sh_join", {})
    if not j.get("tier"):
        await shb_join_start(update, ctx)
        return
    j["period"] = period
    ctx.user_data["sh_await"] = {"kind": "join_login"}
    await _show(update,
                "<b>مرحله‌ی ۳ از ۴ — شماره‌ی حساب معاملاتی</b>\n\n"
                "شماره‌ی حساب معاملاتی‌ات را همین‌جا بنویس و ارسال کن.\n"
                "اگر الان آماده نیست، «رد شدن» را بزن و بعداً ثبتش کن.\n\n"
                "<i>بعد از ثبت، تغییر شماره‌ی حساب فقط با تأیید ادمین انجام می‌شود.</i>",
                [[_b("رد شدن", "sh:skip")], [_b("✗ انصراف", "sh:cancel")]])


async def shb_join_confirm(update: Update, ctx):
    cfg = share_store.get_config()
    j = ctx.user_data.get("sh_join") or {}
    if not j.get("tier") or not j.get("period"):
        await shb_join_start(update, ctx)
        return
    ctx.user_data.pop("sh_await", None)
    t = cfg["tiers"][j["tier"]]
    text = (
        "✓ <b>مرحله‌ی ۴ از ۴ — تأیید نهایی</b>\n\n"
        f"سطح: <b>{_e(t['label'])}</b> ({_e(t['range'])})\n"
        f"حجم معامله: <b>{t['lot']} لات</b>\n"
        f"تسویه: <b>{_PERIOD_FA[j['period']]}</b>\n"
        f"درصد سهم: <b>{_pct(_tier_pct(cfg, j['tier'], j['period']))}</b>\n"
        f"شماره‌ی حساب: <b>{_e(j.get('login') or 'ثبت نشده')}</b>\n\n"
        f"{_SEP}\n<b>قوانین</b>\n\n{_rules_text(cfg)}\n\n{_SEP}\n"
        "با زدن دکمه‌ی زیر، قوانین را می‌پذیری: <b>استفاده رایگان است، از سود معامله‌هایت سهم می‌دهی و اگر سودی نکنی، چیزی نمی‌پردازی.</b>"
    )
    await _show(update, text, [[_b("✓ قوانین را می‌پذیرم؛ شروع کن", "sh:ok")],
                                [_b("تغییر انتخاب‌ها", "sh:join"), _b("✗ انصراف", "sh:cancel")]])


async def shb_join_do(update: Update, ctx):
    uid = update.effective_user.id
    j = ctx.user_data.get("sh_join") or {}
    if not j.get("tier") or not j.get("period"):
        await shb_join_start(update, ctx)
        return
    await asyncio.to_thread(share_join, uid, j["tier"], j["period"], j.get("login", ""))
    ctx.user_data.pop("sh_join", None)
    ctx.user_data.pop("sh_await", None)
    await share_send_vip_link(ctx_bot(update), uid)
    await shb_menu(update, ctx)


# ══════════════════════════════════════════════════════════════════════
# حساب من
# ══════════════════════════════════════════════════════════════════════
async def shb_account(update: Update, ctx):
    if not await _need_member(update):
        return
    uid = update.effective_user.id
    cfg = share_store.get_config()
    st = await asyncio.to_thread(share_state_for_user, uid)
    a, t, v = st["account"], st.get("totals") or {}, st.get("verify") or {}
    L = ["<b>حساب من</b>", _SEP,
         f"وضعیت: {'متوقف' if a['status'] == 'suspended' else 'فعال'}",
         f"سطح: <b>{_e(_tier_label(cfg, a['tier']))}</b>",
         f"حجم معامله: <b>{a['lot']} لات</b>",
         f"تسویه: <b>{_PERIOD_FA.get(a['period'], '')}</b>",
         f"درصد سهم: <b>{_pct(a['pct'])}</b>"]
    if a.get("discount_units"):
        L.append(f"   ↳ با {_fmt_price(a['discount_units'])} واحد تخفیف (اعتبار/دعوت)")
    if a.get("loss_carry", 0) > 0:
        L.append(f"   ↳ بعد از جبران ضرر: {_pct(a['pct_reduced'])}")
    L.append(f"شماره‌ی حساب: <code>{_e(a['login'] or '—')}</code>")
    if a.get("trial_days_left", 0) > 0:
        L.append(f"دوره‌ی رایگان: <b>{a['trial_days_left']} روز</b> دیگر")
    L += [_SEP,
          f"سود/زیان امروز: <b>{_sgn(float(t.get('today_pnl') or 0))}</b>",
          f"جمع سود/زیان دوره‌ها: <b>{_sgn(float(t.get('gross_total') or 0))}</b>",
          f"ضرر جبران‌نشده: <b>{_fmt_price(a.get('loss_carry', 0))}$</b>",
          f"✓ سهم‌های پرداخت‌شده: <b>{_fmt_price(t.get('paid_total', 0))}$</b>",
          f"مبلغ پرداخت‌نشده: <b>{_fmt_price(t.get('owed_total', 0))}$</b>"]
    if v:
        L.append(f"امتیاز اعتبار: <b>{v['credit']}/100</b>")
    locks = a.get("locks") or {}
    lk = []
    if locks.get("tier"):
        lk.append(f"تغییر سطح: {locks['tier']} روز دیگر")
    if locks.get("period"):
        lk.append(f"تغییر زمان تسویه: {locks['period']} روز دیگر")
    if lk:
        L.append(f"\n(قفل) {' · '.join(lk)}")
    await _show(update, "\n".join(L), _nav_rows([[_b("تنظیمات", "sh:set"), _b("◆ سیگنال‌ها", "sh:sig")]]))


# ══════════════════════════════════════════════════════════════════════
# سیگنال‌ها
# ══════════════════════════════════════════════════════════════════════
def _sig_status(g: dict) -> str:
    return _res_label(g.get("result")) if g["status"] == "closed" else "باز"


async def shb_signals(update: Update, ctx):
    if not await _need_member(update):
        return
    uid = update.effective_user.id
    rows_data = await asyncio.to_thread(share_user_signal_rows, uid, 8)
    if not rows_data:
        await _show(update, "<b>سیگنال‌ها</b>\n\nهنوز سیگنالی منتشر نشده است.\n"
                            "سیگنال جدید به‌محض انتشار همین‌جا برایت می‌آید.", _nav_rows())
        return
    kb = []
    unmarked = 0
    for g in rows_data:
        buy = g["direction"] == "buy"
        mark = "✓" if g.get("mark") is True else ("✗" if g.get("mark") is False else "")
        if g["status"] == "open" and g["markable"] and g.get("mark") is None:
            unmarked += 1
        label = f"#{g['no']} {g['symbol']} {'BUY' if buy else 'SELL'} · {_sig_status(g)} {mark}".strip()
        kb.append([_b(label, f"sh:sg:{g['id']}")])
    text = ("<b>سیگنال‌های اخیر</b>\n\nروی هر سیگنال بزن تا جزئیات را ببینی و «گرفتم / نگرفتم» را علامت بزنی.\n"
            "سیگنال‌های جدید به‌صورت خودکار همین‌جا برایت می‌آید.")
    if unmarked:
        text += f"\n\n<b>{unmarked}</b> سیگنال باز هنوز علامت‌گذاری نشده است."
    await _show(update, text, _nav_rows(kb))


async def shb_signal_detail(update: Update, ctx, sid: str):
    if not await _need_member(update):
        return
    uid = update.effective_user.id
    cfg, acc = await _load(uid)
    rows_data = await asyncio.to_thread(share_user_signal_rows, uid, 40)
    g = next((r for r in rows_data if r["id"] == sid), None)
    if not g:
        raise ShareError("این سیگنال پیدا نشد")
    buy = g["direction"] == "buy"
    lot = share_user_lot(acc, cfg)
    tps = "\n".join(f"★ TP{i + 1}: <code>{_fmt_price(tp)}</code>" for i, tp in enumerate(g["tps"]))
    L = [f"{'✦ ' if g.get('special') else ''}<b>سیگنال {'ویژه ' if g.get('special') else ''}#{g['no']} · {_e(g['symbol'])}</b>",
         "▲ خرید (BUY)" if buy else "▼ فروش (SELL)", "",
         f"◆ ورود: <code>{_fmt_price(g['entry'])}</code>",
         f"◇ حد ضرر: <code>{_fmt_price(g['sl'])}</code>", tps]
    if g.get("note"):
        L.append(f"{_e(g['note'])}")
    L.append(f"\nلات سطح تو: <b>{lot}</b>")
    if g["status"] == "closed":
        L.append(f"\nنتیجه: <b>{_sig_status(g)}</b>"
                 + (f" · خروج <code>{_fmt_price(g['exit_price'])}</code>" if g.get("exit_price") is not None else ""))
        L.append(f"{g.get('pips', 0)} پیپ · {g.get('r_multiple', 0)}R")
        L.append(f"سود/زیان تو: <b>{_sgn(float(g['my_pnl']))}</b>" if g["taken"] and g.get("my_pnl") is not None
                 else "این معامله را نگرفته بودی و در محاسبه نمی‌آید.")
    else:
        L.append("\nاین سیگنال هنوز باز است.")
    if g.get("mark") is True:
        L.append("\n✓ علامت زده‌ای: گرفتم")
    elif g.get("mark") is False:
        L.append("\n✗ علامت زده‌ای: نگرفتم")
    kb = []
    if g["markable"]:
        L.append("\nاگر وارد این معامله شدی، «گرفتم» را بزن. سهم فقط از معامله‌هایی حساب می‌شود که علامت زده‌ای.")
        kb.append([_b("✓ گرفتم" + (" ✓" if g.get("mark") is True else ""), f"mark:{sid}:1"),
                   _b("✗ نگرفتم" + (" ✓" if g.get("mark") is False else ""), f"mark:{sid}:0")])
    kb.append([_b("◆ سیگنال‌ها", "sh:sig")])
    await _show(update, "\n".join(L), kb)


# ══════════════════════════════════════════════════════════════════════
# صورتحساب‌ها
# ══════════════════════════════════════════════════════════════════════
async def shb_invoices(update: Update, ctx):
    if not await _need_member(update):
        return
    uid = update.effective_user.id
    cfg = share_store.get_config()
    invs = await asyncio.to_thread(lambda: share_store.list_invoices({"uid": uid}, limit=20))
    open_ = [i for i in invs if i["status"] in ("unpaid", "submitted")]
    paid = [i for i in invs if i["status"] == "paid"]
    L = ["<b>صورتحساب‌ها</b>"]
    kb = []
    if not open_:
        L.append("\n✓ صورتحساب بازی نداری.")
    for i in open_:
        due = _iso_dt(i.get("due_at"))
        L.append(f"\n{_SEP}\nمبلغ: <b>{_fmt_price(i['amount'])}$</b>\n"
                 f"◷ مهلت: <b>{due.strftime('%Y-%m-%d %H:%M') if due else '-'}</b>")
        if i["status"] == "submitted":
            L.append(f"پرداخت ثبت شد و منتظر تأیید ادمین است.\n<code>{_e(i.get('tx_id'))}</code>")
        else:
            if i.get("note"):
                L.append(f"⚑ {_e(i['note'])}")
            kb.append([_b(f"ثبت TXID برای {_fmt_price(i['amount'])}$", f"sh:tx:{i['id']}")])
    if any(i["status"] == "unpaid" for i in open_):
        L.append(f"\n⚑ مبلغ را دقیقاً با همین عدد واریز کن؛ این مبلغ یکتا و مخصوص خودت است.\n\n{cfg.get('pay_info') or ''}")
    if paid:
        L.append(f"\n{_SEP}\n✓ پرداخت‌شده‌ها: " + " · ".join(f"{_fmt_price(i['amount'])}$" for i in paid[:6]))
    await _show(update, "\n".join(L), _nav_rows(kb))


async def shb_tx_prompt(update: Update, ctx, iid: str):
    uid = update.effective_user.id
    inv = await asyncio.to_thread(share_store.get_invoice, iid)
    if not inv or inv["uid"] != uid or inv["status"] != "unpaid":
        raise ShareError("این صورتحساب قابل ثبت پرداخت نیست")
    ctx.user_data["sh_await"] = {"kind": "tx", "iid": iid}
    await _show(update,
                f"<b>ثبت پرداخت {_fmt_price(inv['amount'])}$</b>\n\n"
                "بعد از واریز، شناسه‌ی تراکنش (TXID) را همین‌جا ارسال کن.",
                [[_b("✗ انصراف", "sh:cancel")]])


# ══════════════════════════════════════════════════════════════════════
# تأیید روزانه (ویدیو) و امتیاز اعتبار
# ══════════════════════════════════════════════════════════════════════
async def shb_verify(update: Update, ctx):
    if not await _need_member(update):
        return
    uid = update.effective_user.id
    v = await asyncio.to_thread(trust_state_for_user, uid)
    td = v["today"]
    perks = []
    if v.get("discount"):
        perks.append(f"با امتیاز {v['threshold']} به بالا، {_fmt_price(v['discount'])} واحد از درصد سهمت کم می‌شود")
    perks.append(f"با امتیاز {v['special_min']} به بالا، سیگنال‌های ویژه هم برایت ارسال می‌شود")
    hist = " · ".join(f"{h['day'][5:]}: " + {"approved": "✓", "rejected": "✗", "suspicious": "!", "submitted": "…"}.get(h["status"], "—")
                      for h in v["history"][:5])
    L = ["<b>تأیید روزانه‌ی حساب</b>",
         f"امتیاز اعتبار تو: <b>{v['credit']}/100</b>", _SEP,
         f"کد امروز: <code>{td['code']}</code>",
         f"وضعیت امروز: <b>{_VERIFY_FA.get(td['status'], '')}</b>",
         f"حساب ثبت‌شده: <code>{_e(td['login'] or '—')}</code>", "",
         "<b>چطور تأیید بگیرم؟</b>",
         "۱. مستقیم از داخل تلگرام یک ویدیوی کوتاه ضبط کن (ویدیوی فوروارد‌شده قبول نیست).",
         "۲. در ویدیو، تاریخچه‌ی معامله‌های امروزت، شماره‌ی حسابت و کد بالا را نشان بده.",
         "۳. ویدیو را همین‌جا برای ربات ارسال کن."]
    if td["status"] == "waiting" and v.get("note"):
        L.append(f"\n {_e(v['note'])}")
    L.append("\n" + "؛ ".join(perks) + ". سیگنال‌های عادی همیشه بدون تأخیر ارسال می‌شود.")
    if hist:
        L.append(f"\nسوابق اخیر: {hist}")
    await _show(update, "\n".join(L), _nav_rows())


# ══════════════════════════════════════════════════════════════════════
# دعوت دوستان
# ══════════════════════════════════════════════════════════════════════
async def shb_referral(update: Update, ctx):
    if not await _need_member(update):
        return
    uid = update.effective_user.id
    r = await asyncio.to_thread(referral_state_for_user, uid)
    if not r or not r.get("code"):
        raise ShareError("کد دعوت هنوز ساخته نشده؛ چند لحظه‌ی دیگر دوباره تلاش کن")
    L = ["<b>دعوت از دوستان</b>", "",
         f"برای هر دوستِ فعال، هر دوی شما <b>{_fmt_price(r['discount_for_each'])} واحد</b> تخفیف روی درصد سهم می‌گیرید "
         f"(حداکثر {_fmt_price(r['cap'])} واحد).", _SEP,
         f"کد دعوت تو: <code>{r['code']}</code>",
         f"لینک دعوت:\n<code>{r['link']}</code>", "",
         f"دعوت‌شده‌ها: <b>{r['invited_count']}</b> · فعال: <b>{r['active_count']}</b>",
         f"تخفیف فعلی تو: <b>{_fmt_price(r.get('discount_for_me') or 0)} واحد</b>"]
    if r.get("i_was_invited"):
        L.append(f"چون با دعوت دوستت آمده‌ای، {_fmt_price(r.get('my_ref_discount') or 0)} واحد تخفیف هم داری.")
    await _show(update, "\n".join(L), _nav_rows([[_b("دریافت کارت دعوت", "sh:card")]]))


async def shb_partner_card(update: Update, ctx):
    await share_send_partner_card(ctx_bot(update), update.effective_user.id)


# ══════════════════════════════════════════════════════════════════════
# سابقه‌ی تسویه‌ها و کارنامه‌ی شفاف
# ══════════════════════════════════════════════════════════════════════
async def shb_history(update: Update, ctx):
    if not await _need_member(update):
        return
    uid = update.effective_user.id
    periods = await asyncio.to_thread(share_store.list_periods, uid, 8)
    if not periods:
        await _show(update, "<b>سابقه‌ی تسویه‌ها</b>\n\nهنوز تسویه‌ای انجام نشده است.", _nav_rows())
        return
    L = ["<b>سابقه‌ی تسویه‌ها</b>"]
    for p in periods:
        span = p["period_start"] if p["period_start"] == p["period_end"] else f"{p['period_start']} تا {p['period_end']}"
        gross = float(p.get("gross") or 0)
        if p.get("waived"):
            note = "دوره‌ی رایگان"
        elif float(p.get("fee") or 0) > 0:
            note = f"سهم: {_fmt_price(p['fee'])}$ ({_pct(p.get('pct'))})"
        else:
            note = "بدون سهم"
        L.append(f"\n{_SEP}\n {span}\n{p.get('trades', 0)} معامله · سود/زیان: <b>{_sgn(gross)}</b>\n{note}"
                 + (" · جبران ضرر" if p.get("reduced") else ""))
    await _show(update, "\n".join(L), _nav_rows())


async def shb_record(update: Update, ctx):
    rec = await asyncio.to_thread(public_record, 6)
    L = ["<b>کارنامه‌ی شفاف</b> (با ضررها)"]
    for m in rec["months"]:
        if not m["signals"]:
            continue
        L.append(f"\n{_SEP}\n<b>{m['month']}</b>\n"
                 f"{m['signals']} سیگنال · ✓ {m['wins']} · ✗ {m['losses']} · سربه‌سر {m['be']}\n"
                 f"نرخ برد: {m['win_rate']}٪ ·  {m['pips']} پیپ · {m['r_total']}R")
    if rec["recent"]:
        L.append(f"\n{_SEP}\n<b>آخرین نتیجه‌ها</b>")
        for s in rec["recent"][:6]:
            L.append(f"#{s['no']} {_e(s['symbol'])} {'BUY' if s['direction'] == 'buy' else 'SELL'} → "
                     f"{_res_label(s['result'])} · {s.get('pips', 0)} پیپ")
    if len(L) == 1:
        L.append("\nهنوز سیگنال بسته‌شده‌ای برای نمایش نیست.")
    L.append("\n⚑ معامله در بازارهای مالی همیشه ریسک دارد.")
    await _show(update, "\n".join(L), _nav_rows())


# ══════════════════════════════════════════════════════════════════════
# تنظیمات و خروج
# ══════════════════════════════════════════════════════════════════════
async def shb_settings(update: Update, ctx):
    if not await _need_member(update):
        return
    uid = update.effective_user.id
    cfg, acc = await _load(uid)
    a = share_account_view(acc, cfg)
    locks = a["locks"]
    L = ["<b>تنظیمات حساب</b>", "",
         f"سطح: <b>{_e(_tier_label(cfg, a['tier']))}</b>" + (f" (قفل) {locks['tier']} روز دیگر" if locks["tier"] else ""),
         f"زمان تسویه: <b>{_PERIOD_FA[a['period']]}</b>" + (f" (قفل) {locks['period']} روز دیگر" if locks["period"] else ""),
         f"شماره‌ی حساب: <code>{_e(a['login'] or '—')}</code>"]
    kb = [[_b("تغییر سطح" + (" (قفل)" if locks["tier"] else ""), "sh:chtier"),
           _b("تغییر زمان تسویه" + (" (قفل)" if locks["period"] else ""), "sh:chper")],
          [_b("درخواست تغییر شماره‌ی حساب", "sh:lg")],
          [_b("خروج از شراکت در سود" + (" (قفل)" if locks["track"] else ""), "sh:leave")]]
    await _show(update, "\n".join(L), _nav_rows(kb))


async def shb_change_tier_menu(update: Update, ctx):
    cfg, acc = await _load(update.effective_user.id)
    if not acc:
        raise ShareError("شراکت فعالی نداری")
    left = share_lock_left(acc, "tier_changed_at", int(cfg.get("tier_lock_days", 30)))
    if left:
        raise ShareError(f"تغییر سطح هر {cfg.get('tier_lock_days', 30)} روز یک‌بار ممکن است ({left} روز دیگر)")
    kb = [[_b(f"{t['label']} · {t['range']} · {_pct(_tier_pct(cfg, k, acc['period']))}", f"sh:st:{k}")]
          for k, t in cfg["tiers"].items()]
    kb.append([_b("‹ بازگشت", "sh:set")])
    await _show(update, "<b>سطح جدید حساب را انتخاب کن</b>\n\n"
                        f"<i>بعد از تغییر، تا {cfg.get('tier_lock_days', 30)} روز نمی‌توانی دوباره عوضش کنی.</i>", kb)


async def shb_change_period_menu(update: Update, ctx):
    cfg, acc = await _load(update.effective_user.id)
    if not acc:
        raise ShareError("شراکت فعالی نداری")
    left = share_lock_left(acc, "period_changed_at", int(cfg.get("period_lock_days", 7)))
    if left:
        raise ShareError(f"تغییر زمان تسویه هر {cfg.get('period_lock_days', 7)} روز یک‌بار ممکن است ({left} روز دیگر)")
    kb = [[_b(f"روزانه · {_pct(_tier_pct(cfg, acc['tier'], 'daily'))}", "sh:sp:daily")],
          [_b(f"هفتگی · {_pct(_tier_pct(cfg, acc['tier'], 'weekly'))}", "sh:sp:weekly")],
          [_b("‹ بازگشت", "sh:set")]]
    await _show(update, "<b>زمان جدید تسویه را انتخاب کن</b>", kb)


async def shb_apply_setting(update: Update, ctx, field: str, value: str):
    uid = update.effective_user.id
    await asyncio.to_thread(share_change_settings, uid, {field: value})
    await shb_settings(update, ctx)


async def shb_login_prompt(update: Update, ctx):
    uid = update.effective_user.id
    cfg, acc = await _load(uid)
    if not acc:
        raise ShareError("شراکت فعالی نداری")
    ctx.user_data["sh_await"] = {"kind": "login_req"}
    await _show(update, f"<b>درخواست تغییر شماره‌ی حساب</b>\n\nشماره‌ی فعلی: <code>{_e(acc.get('login') or '—')}</code>\n"
                        "شماره‌ی حساب جدید را بنویس و ارسال کن. بعد از تأیید ادمین اعمال می‌شود.",
                [[_b("✗ انصراف", "sh:cancel")]])


async def shb_leave_ask(update: Update, ctx):
    await _show(update, "<b>خروج از شراکت در سود</b>\n\n"
                        "با خروج، دسترسی VIP‌ات قطع می‌شود. اگر صورتحساب پرداخت‌نشده‌ای داشته باشی، ابتدا باید آن را پرداخت کنی.\n\nمطمئنی؟",
                [[_b("✓ بله، خارج شو", "sh:leave2")], [_b("نه، برگرد", "sh:set")]])


async def shb_leave_do(update: Update, ctx):
    await asyncio.to_thread(share_leave, update.effective_user.id)
    await _show(update, "از شراکت در سود خارج شدی. هر وقت خواستی می‌توانی دوباره عضو شوی.",
                [[_b("منوی اصلی", "home")]])


# ══════════════════════════════════════════════════════════════════════
# راهنما
# ══════════════════════════════════════════════════════════════════════
async def shb_help(update: Update, ctx):
    cfg = share_store.get_config()
    text = ("<b>راهنمای ربات</b>\n\n"
            "این ربات سیگنال‌های طلا را سریع و بدون تأخیر برایت ارسال می‌کند. برای شروع، از منوی «شراکت در سود» استفاده کن.\n\n"
            "<b>شراکت در سود (رایگان)</b>\n"
            "۱. سطح حساب و زمان تسویه را انتخاب کن.\n"
            "۲. سیگنال‌ها داخل همین چت می‌آید. هر معامله‌ای را که وارد شدی، با «گرفتم» ثبت کن.\n"
            "۳. آخر هر دوره فقط از سود معامله‌هایت سهم پرداخت می‌کنی. دوره‌ی زیان‌ده یعنی پرداخت صفر.\n\n"
            "<b>امتیاز اعتبار</b>\n"
            "هر روز یک ویدیوی کوتاه از حسابت بفرست تا امتیاز اعتبارت بالا برود. امتیاز بالا یعنی تخفیف روی درصد سهم و دسترسی به سیگنال‌های ویژه.\n\n"
            "<b>دعوت دوستان</b>\n"
            "با دعوت هر دوست فعال، هر دوی شما تخفیف می‌گیرید.\n")
    if cfg.get("sub_enabled"):
        text += ("\n<b>اشتراک ثابت</b>\n"
                 "از «داشبورد VIP» پلن را انتخاب کن، مبلغ را به آدرس USDT واریز کن و رسید را ثبت کن. بعد از تأیید، اشتراکت فعال می‌شود.\n")
    text += ("\n<b>دستورها</b>\n"
             "/menu — منوی شراکت در سود\n"
             "/account — وضعیت حساب\n"
             "/signals — سیگنال‌ها\n"
             "/invoices — صورتحساب‌ها\n"
             "/verify — تأیید روزانه\n"
             "/invite — دعوت دوستان")
    await _show(update, text, [[_b("منوی شراکت", "sh:menu")], [_b("منوی اصلی", "home")]])


# ══════════════════════════════════════════════════════════════════════
# مسیریاب دکمه‌ها (sh:*)
# ══════════════════════════════════════════════════════════════════════
async def on_share_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    u = q.from_user
    parts = (q.data or "").split(":")
    act = parts[1] if len(parts) > 1 else "menu"
    arg = parts[2] if len(parts) > 2 else ""
    answered = False
    try:
        await asyncio.to_thread(storage.ensure_user, u.id, u.username or "",
                                f"{u.first_name or ''} {u.last_name or ''}".strip())
        if act in ("menu", "cancel"):
            ctx.user_data.pop("sh_await", None)
            ctx.user_data.pop("sh_join", None)
            await shb_menu(update, ctx)
        elif act == "about":
            await shb_about(update, ctx)
        elif act == "join":
            ctx.user_data.pop("sh_await", None)
            await shb_join_start(update, ctx)
        elif act == "t":
            await shb_join_tier(update, ctx, arg)
        elif act == "p":
            await shb_join_period(update, ctx, arg)
        elif act == "skip":
            ctx.user_data.pop("sh_await", None)
            await shb_join_confirm(update, ctx)
        elif act == "ok":
            await shb_join_do(update, ctx)
            await q.answer("عضویت انجام شد")
            answered = True
        elif act == "acc":
            await shb_account(update, ctx)
        elif act == "sig":
            await shb_signals(update, ctx)
        elif act == "sg":
            await shb_signal_detail(update, ctx, arg)
        elif act == "inv":
            await shb_invoices(update, ctx)
        elif act == "tx":
            await shb_tx_prompt(update, ctx, arg)
        elif act == "ver":
            await shb_verify(update, ctx)
        elif act == "ref":
            await shb_referral(update, ctx)
        elif act == "card":
            await q.answer("کارت دعوت برایت فرستاده می‌شود")
            answered = True
            await shb_partner_card(update, ctx)
        elif act == "hist":
            await shb_history(update, ctx)
        elif act == "rec":
            await shb_record(update, ctx)
        elif act == "set":
            await shb_settings(update, ctx)
        elif act == "chtier":
            await shb_change_tier_menu(update, ctx)
        elif act == "chper":
            await shb_change_period_menu(update, ctx)
        elif act == "st":
            await shb_apply_setting(update, ctx, "tier", arg)
            await q.answer("✓ سطح تغییر کرد")
            answered = True
        elif act == "sp":
            await shb_apply_setting(update, ctx, "period", arg)
            await q.answer("✓ زمان تسویه تغییر کرد")
            answered = True
        elif act == "lg":
            await shb_login_prompt(update, ctx)
        elif act == "leave":
            await shb_leave_ask(update, ctx)
        elif act == "leave2":
            await shb_leave_do(update, ctx)
            await q.answer("خارج شدی")
            answered = True
        else:
            await shb_menu(update, ctx)
        if not answered:
            await q.answer()
    except ShareError as ex:
        try:
            if answered:
                # پاسخ دکمه قبلاً داده شده؛ خطا را داخل چت نشان بده
                await q.message.reply_text(f"✗ {_e(str(ex))}", parse_mode=ParseMode.HTML,
                                           reply_markup=InlineKeyboardMarkup(_nav_rows()))
            else:
                await q.answer(str(ex), show_alert=True)
        except Exception:
            pass
    except Exception as ex:
        log.error(f"on_share_callback {q.data}: {ex}", exc_info=True)
        try:
            if not answered:
                await q.answer("خطایی پیش آمد؛ دوباره تلاش کن", show_alert=True)
            else:
                await q.message.reply_text("خطایی پیش آمد؛ دوباره تلاش کن.")
        except Exception:
            pass


# ══════════════════════════════════════════════════════════════════════
# دریافت متن (شماره‌ی حساب، TXID …) و دستورها
# ══════════════════════════════════════════════════════════════════════
async def _notify_admins_text(bot, text: str):
    for admin in ADMIN_IDS:
        await _safe_send(bot, admin, text)


async def shb_handle_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> bool:
    """اگر متن جواب یکی از مرحله‌های ربات بود، پردازش می‌شود و True برمی‌گردد."""
    st = ctx.user_data.get("sh_await")
    msg = update.effective_message
    if not st or not msg or not msg.text:
        return False
    uid = update.effective_user.id
    text = msg.text.strip()
    kind = st.get("kind")
    cancel_kb = [[_b("✗ انصراف", "sh:cancel")]]
    try:
        if kind == "join_login":
            login = await asyncio.to_thread(lambda: _validate_login(text))
            if not login:
                await msg.reply_text("شماره‌ی حساب معتبر نیست؛ فقط حروف، عدد، خط تیره و نقطه مجاز است. دوباره ارسال کن یا «رد شدن» را بزن.",
                                     reply_markup=InlineKeyboardMarkup([[_b("رد شدن", "sh:skip")]]))
                return True
            ctx.user_data.setdefault("sh_join", {})["login"] = login
            await shb_join_confirm(update, ctx)
            return True
        if kind == "login_req":
            req = await asyncio.to_thread(share_request_login_change, uid, text)
            ctx.user_data.pop("sh_await", None)
            await msg.reply_text("✓ درخواستت ثبت شد و بعد از تأیید ادمین اعمال می‌شود.",
                                 reply_markup=InlineKeyboardMarkup(_nav_rows()))
            u = await asyncio.to_thread(storage.get_user, uid) or {}
            await _notify_admins_text(ctx.bot, f"درخواست تغییر شماره‌ی حساب\n {_e(_tg_name(u))} (<code>{uid}</code>)\n"
                                               f"از <code>{_e(req['current_login'] or '-')}</code> به <code>{_e(req['requested_login'])}</code>\n"
                                               "بررسی: پنل ادمین ← شراکت در سود.")
            return True
        if kind == "tx":
            inv = await asyncio.to_thread(share_invoice_submit, uid, st["iid"], text)
            ctx.user_data.pop("sh_await", None)
            await msg.reply_text("✓ پرداختت ثبت شد؛ منتظر تأیید ادمین باش.",
                                 reply_markup=InlineKeyboardMarkup(_nav_rows([[_b("◷ صورتحساب‌ها", "sh:inv")]])))
            u = await asyncio.to_thread(storage.get_user, uid) or {}
            await _notify_admins_text(ctx.bot, f"پرداخت سهم ثبت شد\n {_e(_tg_name(u))} (<code>{uid}</code>)\n"
                                               f"{inv['amount']}$\n<code>{_e(inv['tx_id'])}</code>")
            return True
    except ShareError as ex:
        await msg.reply_text(f"✗ {_e(str(ex))}", parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(cancel_kb))
        return True
    return False


def _cmd_factory(fn):
    async def _h(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        u = update.effective_user
        await asyncio.to_thread(storage.ensure_user, u.id, u.username or "",
                                f"{u.first_name or ''} {u.last_name or ''}".strip())
        if not await check_membership(ctx.bot, u.id):
            await cmd_start(update, ctx)
            return
        try:
            await fn(update, ctx)
        except ShareError as ex:
            await update.effective_message.reply_text(f"✗ {_e(str(ex))}", parse_mode=ParseMode.HTML)
    return _h


cmd_menu = _cmd_factory(shb_menu)
cmd_account = _cmd_factory(shb_account)
cmd_signals = _cmd_factory(shb_signals)
cmd_invoices = _cmd_factory(shb_invoices)
cmd_verify = _cmd_factory(shb_verify)
cmd_invite = _cmd_factory(shb_referral)
cmd_help = _cmd_factory(shb_help)

BOT_COMMANDS = [
    BotCommand("start", "شروع و منوی اصلی"),
    BotCommand("menu", "منوی شراکت در سود"),
    BotCommand("account", "حساب من"),
    BotCommand("signals", "سیگنال‌ها"),
    BotCommand("invoices", "صورتحساب‌ها"),
    BotCommand("verify", "تأیید روزانه و امتیاز اعتبار"),
    BotCommand("invite", "دعوت دوستان"),
    BotCommand("help", "راهنما"),
]
