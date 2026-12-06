# -*- coding: utf-8 -*-
# ═══ 15-referral ═══
# سیستم «همکاری و درآمد» (معرف): لینک اختصاصی، ثبت دائمی معرف مستقیم، سهم معرف از کارمزدِ پرداخت‌شده،
# کیف درآمد با سه وضعیت (pending → payable → paid)، صفحه‌ی عضو و بخش معرف‌ها در پنل مدیریت.
#
# قواعد:
#   ۱) فقط معرفی مستقیم؛ از زیرمجموعه‌ی زیرمجموعه چیزی محاسبه نمی‌شود.
#   ۲) فقط کارمزد واقعی تریدر مبنا است؛ ثبت‌نام یا عضوگیری به‌تنهایی درآمد نمی‌سازد.
#   ۳) هر تریدر یک معرف دارد و بعد از ثبت‌نام قابل تغییر نیست.
# سهم معرف از همان کارمزد مجموعه پرداخت می‌شود؛ چیزی از سود یا هزینه‌ی تریدر کم نمی‌کند.
#
# جریان: تسویه روز ← (accrue_referral) سهم «در انتظار» ← ثبت پرداخت صورت‌حساب (release_referral)
#        سهم «قابل برداشت» ← تسویه با معرف توسط مالک (payout_referrer) سهم «پرداخت‌شده».

from urllib.parse import quote as _urlquote


# ══════════════════════════════════════════════════════════════════════
# سرویس
# ══════════════════════════════════════════════════════════════════════
def ref_link(uid: int) -> str:
    return f"https://t.me/{BOT_USERNAME}?start=ref_{uid}" if BOT_USERNAME else ""


def bind_referrer(uid: int, referrer_uid: int) -> bool:
    """معرف را برای کاربر جدید ثبت می‌کند. فقط یک‌بار و فقط پیش از شروع ثبت‌نام؛ بعد از آن تغییر نمی‌کند."""
    if not cfg()["referral_enabled"] or uid == referrer_uid:
        return False
    u, r = get_user(uid), get_user(referrer_uid)
    if not u or not r:
        return False
    if u.get("referrer") or u["validation"] != "draft" or u.get("reg_step"):
        return False
    if r.get("referrer") == uid:                                # معرفیِ دوطرفه ممنوع
        return False
    n = storage.users.update({"uid": uid, "referrer": None},
                             set={"referrer": referrer_uid, "referred_at": now_iso()})
    if n:
        audit(uid, "referral.bind", str(referrer_uid))
        _refresh_ref_card(referrer_uid)
    return bool(n)


def _refresh_ref_card(uid):
    """آمار پورسانت عوض شد ⇒ کارت جدید معرف در پس‌زمینه از قبل ساخته می‌شود."""
    fn = globals().get("schedule_referral_card_refresh")
    if fn and uid:
        try:
            fn(int(uid))
        except Exception:
            log.exception("به‌روزرسانی کارت معرف ناموفق بود")


def accrue_referral(inv: dict):
    """
    سهم معرف از یک صورت‌حساب دارای کارمزد. ایمن در برابر اجرای دوباره (برای هر صورت‌حساب فقط یک سهم).
    خطا هرگز تسویه را متوقف نمی‌کند.
    """
    try:
        s = cfg()
        if not s["referral_enabled"] or D(inv["amount"]) <= 0:
            return None
        u = get_user(inv["uid"])
        ref = (u or {}).get("referrer")
        if not ref:
            return None
        amount = q2(D(inv["amount"]) * D(s["referral_pct"]) / 100)
        if amount <= 0:
            return None
        stored = get_invoice(inv["invoice_id"]) or inv
        doc = {"eid": new_id("R"), "referrer": ref, "referred": inv["uid"], "invoice_id": inv["invoice_id"],
               "day": inv["day"], "fee": inv["amount"], "pct": s["referral_pct"], "amount": float(amount),
               "status": "payable" if stored.get("status") == "Paid" else "pending",
               "created_at": now_iso(), "payable_at": None, "paid_at": None, "paid_by": None}
        storage.referral_earnings.insert(doc)
        _refresh_ref_card(ref)
        return doc
    except DuplicateError:
        return None
    except Exception:
        log.exception("خطا در ثبت سهم معرف")
        return None


def release_referral(invoice_id: str):
    """کارمزد پرداخت شد ⇒ سهم معرف قابل برداشت می‌شود."""
    try:
        storage.referral_earnings.update({"invoice_id": invoice_id, "status": "pending"},
                                         set={"status": "payable", "payable_at": now_iso()})
        for e in storage.referral_earnings.find({"invoice_id": invoice_id}):
            _refresh_ref_card(e.get("referrer"))
    except Exception:
        log.exception("خطا در آزادسازی سهم معرف")


def referral_stats(uid: int) -> dict:
    invited = storage.users.find({"referrer": uid})
    ents = storage.referral_earnings.find({"referrer": uid})
    total = lambda st: q2(sum((D(e["amount"]) for e in ents if e["status"] == st), Decimal(0)))
    return {"invited": len(invited), "active": len([x for x in invited if x["validation"] == "approved"]),
            "pending": total("pending"), "payable": total("payable"), "paid": total("paid")}


def payout_referrer(referrer_uid: int, actor: int) -> Decimal:
    """همه‌ی سهم‌های قابل برداشت این معرف را «پرداخت‌شده» می‌کند و مبلغ کل را برمی‌گرداند."""
    total, count = Decimal(0), 0
    for e in storage.referral_earnings.find({"referrer": referrer_uid, "status": "payable"}):
        if storage.referral_earnings.update({"eid": e["eid"], "status": "payable"},
                                            set={"status": "paid", "paid_at": now_iso(), "paid_by": actor}):
            total += D(e["amount"])
            count += 1
    if not count:
        raise GoldError("ref_nothing_payable")
    audit(actor, "referral.payout", str(referrer_uid), {"amount": float(total), "count": count})
    _refresh_ref_card(referrer_uid)
    return q2(total)


# ══════════════════════════════════════════════════════════════════════
# ربات: صفحه‌ی عضو
# ══════════════════════════════════════════════════════════════════════
def referral_screen(u: dict):
    if not cfg()["referral_enabled"]:
        return t("ref_disabled"), kb(menu_button())
    st = referral_stats(u["uid"])
    text = t("ref_home", pct=fmt_pct(cfg()["referral_pct"]),
             invited=st["invited"], active=st["active"], pending=fmt_money(st["pending"]),
             payable=fmt_money(st["payable"]), paid=fmt_money(st["paid"]))
    rows = [[(BTN["ref_guide"], "ref:guide")]]
    if st["payable"] > 0:
        rows.append([(BTN["ref_withdraw"], "ref:withdraw")])
    rows.append(menu_button())
    return text, kb(*rows)


async def send_referral_home(update: Update, ctx: ContextTypes.DEFAULT_TYPE, u: dict):
    """سربرگ تصویری اختصاصی کاربر را بالای آمار و متن پورسانت نمایش می‌دهد."""
    text, markup = referral_screen(u)
    chat_id = update.effective_chat.id
    # پیام قبلی را تا آماده‌شدن کارت نگه می‌داریم تا کاربر صفحه‌ی خالی نبیند.
    q = update.callback_query
    if not cfg()["referral_enabled"]:
        return await safe_send(ctx.bot, chat_id, text, markup)
    try:
        card = await referral_profile_card(ctx.bot, u)
        # تصویر و متن در یک پیام ارسال می‌شوند؛ کپشن و دکمه‌ها به خود عکس متصل‌اند.
        sent = await ctx.bot.send_photo(
            chat_id=chat_id, photo=card, caption=text,
            parse_mode=ParseMode.HTML, reply_markup=markup,
            read_timeout=8, write_timeout=8, connect_timeout=5, pool_timeout=5,
        )
        # فقط پس از ارسال موفق کارت، پیام قبلی حذف می‌شود.
        if q and q.message:
            try:
                await q.message.delete()
            except TelegramError:
                pass
        return sent
    except Exception:
        log.exception("ارسال کارت یکپارچه پورسانت ناموفق بود؛ نسخه متنی ارسال می‌شود")
        return await safe_send(ctx.bot, chat_id, text, markup)


def referral_banner(uid: int) -> str:
    """متن بنر دعوت با لینک اختصاصی عضو (عکس بنر جدا و با /invitephoto تنظیم می‌شود)."""
    link = ref_link(uid)
    return t("ref_banner", link=Raw(link)) if link else t("ref_no_link")


def referral_guide_screen(u: dict):
    """راهنمای کسب درآمد: توضیح کامل، مثال، قوانین و دکمه‌ی دریافت بنر اختصاصی."""
    text = t("ref_guide_text", pct=fmt_pct(cfg()["referral_pct"]))
    rows = []
    if ref_link(u["uid"]):
        rows.append([(BTN["ref_share"], "ref:banner")])
    rows.append(menu_button())
    return text, kb(*rows)


async def cb_referral(update: Update, ctx: ContextTypes.DEFAULT_TYPE, u: dict, data: str):
    if data == "m:ref":
        return await send_referral_home(update, ctx, u)
    if data == "ref:guide":
        if not cfg()["referral_enabled"]:
            return await show(update, *referral_screen(u))
        return await show(update, *referral_guide_screen(u))
    if data == "ref:banner":
        back = kb([(BTN["ref_menu"], "m:ref")], menu_button())
        if not ref_link(u["uid"]):
            return await show(update, t("ref_no_link"), back)
        chat_id = update.effective_chat.id
        await send_card(ctx.bot, chat_id, referral_banner(u["uid"]), photo=cfg().get("referral_photo") or None)
        return await safe_send(ctx.bot, chat_id, t("ref_banner_hint"), back)
    if data == "ref:withdraw":
        st = referral_stats(u["uid"])
        back = kb([(BTN["ref_menu"], "m:ref")], menu_button())
        if st["payable"] <= 0:
            return await show(update, t("ref_withdraw_none"), back)
        await show(update, t("ref_withdraw_sent"), back)
        return await notify_staff(ctx.bot, t("a_ref_request", uid=u["uid"], name=user_ref(u, full=True),
                                             amount=fmt_money(st["payable"])),
                                  kb([(BTN["a_ref_payout"], f"adm:rfp:{u['uid']}")]), perm="*")
    await show(update, *referral_screen(u))


async def cmd_invite(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_private(update):
        return
    tu = update.effective_user
    u = ensure_user(tu.id, tu.username or "", tu.full_name or "")
    set_awaiting(tu.id, None)
    await send_referral_home(update, ctx, u)


async def handle_referral_start(bot: Bot, u: dict, code: str):
    """/start ref_<شناسه‌ی معرف> — ثبت معرف برای کاربر تازه و خبر دادن به معرف."""
    if not code.isdigit():
        return
    referrer = int(code)
    if bind_referrer(u["uid"], referrer):
        await safe_send(bot, referrer, t("ref_joined_dm"))


# ══════════════════════════════════════════════════════════════════════
# پنل مدیریت (فقط مالک)
# ══════════════════════════════════════════════════════════════════════
def panel_referrals():
    by = {}
    for e in storage.referral_earnings.find({}):
        d = by.setdefault(e["referrer"], {"pending": Decimal(0), "payable": Decimal(0), "paid": Decimal(0)})
        d[e["status"]] += D(e["amount"])
    tot = {k: q2(sum((d[k] for d in by.values()), Decimal(0))) for k in ("pending", "payable", "paid")}
    invited = storage.users.count({"referrer": {"$ne": None}})
    if not by:
        return t("a_ref_panel", invited=invited, pending=fmt_money(0), payable=fmt_money(0), paid=fmt_money(0),
                 lines=t("a_ref_empty")), _back()
    order = sorted(by.items(), key=lambda kv: (-kv[1]["payable"], -kv[1]["pending"]))[:15]
    lines = [t("a_ref_line", uid=user_ref(uid=r), invited=storage.users.count({"referrer": r}), payable=fmt_money(d["payable"]),
               pending=fmt_money(d["pending"]), paid=fmt_money(d["paid"])) for r, d in order]
    rows = [[(t("a_ref_pay_btn", uid=user_label(get_user(r) or {"uid": r}), amount=fmt_money(d["payable"])).replace("&amp;", "&"), f"adm:rfp:{r}")]
            for r, d in order if d["payable"] > 0][:10]
    return (t("a_ref_panel", invited=invited, pending=fmt_money(tot["pending"]), payable=fmt_money(tot["payable"]),
              paid=fmt_money(tot["paid"]), lines=Raw("\n".join(lines))), kb(*rows, _nav()))


async def cb_admin_referrals(update: Update, ctx: ContextTypes.DEFAULT_TYPE, uid: int, p: list):
    if p[0] == "ref":
        return await show(update, *panel_referrals())
    target = _int(p[1])
    amount = payout_referrer(target, uid)
    await safe_send(ctx.bot, target, t("ref_paid_dm", amount=fmt_money(amount)))
    return await safe_send(ctx.bot, uid, t("a_ref_paid_ok", uid=user_ref(uid=target), amount=fmt_money(amount)), kb(_nav("adm:ref")))
