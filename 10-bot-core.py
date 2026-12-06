# -*- coding: utf-8 -*-
# ═══ 10-bot-core ═══
# هسته‌ی ربات: نمونه‌ی سراسری، ابزارهای ارسال، /start (با لینک اختصاصی سیگنال)،
# ثبت‌نام ۳ مرحله‌ای، دریافت ویدئو و مسیریاب دکمه‌ها/پیام‌ها.

bot_app = None
bot_instance = None
bot_loop = None
bot_ready_event = threading.Event()

BOT_COMMANDS = []   # در 99-main ساخته می‌شود


# ══════════════════════════════════════════════════════════════════════
# ابزارهای ارسال
# ══════════════════════════════════════════════════════════════════════
def kb(*rows) -> InlineKeyboardMarkup:
    """هر ردیف = فهرستی از (متن, callback_data) یا (متن, None, url)."""
    out = []
    for row in rows:
        line = []
        for b in row:
            extra = {"style": BTN_STYLE_BY_LABEL[b[0]]} if b[0] in BTN_STYLE_BY_LABEL else {}
            line.append(InlineKeyboardButton(b[0], callback_data=b[1], **extra) if len(b) == 2
                        else InlineKeyboardButton(b[0], url=b[2], **extra))
        out.append(line)
    return InlineKeyboardMarkup(out)

def is_private(update: Update) -> bool:
    return bool(update.effective_chat and update.effective_chat.type == "private")

async def safe_send(bot: Bot, chat_id, text: str, markup=None):
    """ارسال امن؛ خطای کاربرِ بلاک‌کرده یا محدودیت نرخ، برنامه را از کار نمی‌اندازد."""
    for attempt in range(2):
        try:
            return await bot.send_message(chat_id, text, parse_mode=ParseMode.HTML, reply_markup=markup,
                                          disable_web_page_preview=True)
        except RetryAfter as e:
            await asyncio.sleep(min(e.retry_after + 1, 30))
        except (Forbidden, BadRequest) as e:
            log.warning(f"ارسال به {chat_id} ناموفق: {e}")
            return None
        except TelegramError as e:
            log.error(f"خطای تلگرام برای {chat_id}: {e}")
            return None
    return None

async def send_card(bot: Bot, chat_id, text: str, markup=None, photo: Optional[str] = None):
    """
    پیام همراه با عکس اختیاری. کپشن تلگرام حداکثر ۱۰۲۴ نویسه است؛ متن بلندتر جدا از عکس می‌آید
    و اگر ارسال عکس خطا بدهد، متن بدون عکس فرستاده می‌شود (مشارکت یا انتشار هرگز گیر نمی‌کند).
    """
    if photo:
        try:
            if len(text) <= 1000:
                return await bot.send_photo(chat_id, photo, caption=text, parse_mode=ParseMode.HTML, reply_markup=markup)
            await bot.send_photo(chat_id, photo)
        except TelegramError as e:
            log.warning(f"ارسال عکس به {chat_id}: {e}")
    return await safe_send(bot, chat_id, text, markup)

async def show(update: Update, text: str, markup=None):
    """در پاسخ به دکمه، پیام فعلی را ویرایش می‌کند؛ در غیر این صورت پیام جدید می‌فرستد."""
    q = update.callback_query
    if q and q.message:
        try:
            await q.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=markup,
                                      disable_web_page_preview=True)
            return
        except BadRequest as e:
            if "not modified" in str(e).lower():
                return
            if q.message.photo:                                   # پیام عکس‌دار (پنل کاربری) را نمی‌شود ویرایش متنی کرد؛ جایگزین می‌شود
                try:
                    await q.message.delete()
                except TelegramError:
                    pass
        except TelegramError:
            pass
    chat = update.effective_chat
    await safe_send(update.get_bot(), chat.id, text, markup)

async def notify_staff(bot: Bot, text: str, markup=None, perm: str = "validate"):
    for uid in sorted(OWNER_IDS | REVIEWER_IDS):
        if can(uid, perm):
            await safe_send(bot, uid, text, markup)

def menu_button():
    return [(BTN["main"], "m:main")]


# ══════════════════════════════════════════════════════════════════════
# صفحه‌ی اصلی بر اساس وضعیت کاربر
# ══════════════════════════════════════════════════════════════════════
def main_menu_kb() -> InlineKeyboardMarkup:
    """منوی اصلی خلوت؛ جزئیات هر بخش در زیرمنوی همان بخش قرار دارد."""
    return kb(
        [(BTN["signals_menu"], "m:signals_menu"), (BTN["performance_menu"], "m:performance_menu")],
        [(BTN["recheck"], "m:req"), (BTN["help_menu"], "m:help_menu")],
        [(BTN["ref_menu"], "m:ref")],
    )

def reset_kb(support: bool = False) -> InlineKeyboardMarkup:
    rows = [[(BTN["reset_reg"], "reg:reset")]]
    if support:
        rows.append([(BTN["support"], "m:sup")])
    return kb(*rows)

def reg_start_kb() -> InlineKeyboardMarkup:
    return kb([(BTN["start_reg"], "reg:start")], [(BTN["ref_menu"], "m:ref")], [(BTN["decline"], "reg:decline")])

async def send_home(update: Update, u: dict):
    v, step = u["validation"], u.get("reg_step")
    if v == "draft":
        if step and step != "done":
            await show(update, t("reg_incomplete"), kb([(BTN["resume_reg"], "reg:resume")], [(BTN["ref_menu"], "m:ref")]))
        else:
            photo = cfg().get("welcome_photo")
            if photo:                                              # عکس اختیاری بالای پیام خوش‌آمد (/startphoto)
                await send_card(update.get_bot(), update.effective_chat.id, t("welcome"), reg_start_kb(), photo=photo)
            else:
                await show(update, t("welcome"), reg_start_kb())
    elif v == "approved":
        await show_panel(update, u)
    elif v == "pending":
        await show(update, t("status_pending"), kb([(BTN["support"], "m:sup")]))
    elif v == "resubmit":
        await show(update, t("revalidation_howto"), kb([(BTN["send_video"], "m:vid")], [(BTN["support"], "m:sup")]))
    elif v == "rejected":
        await show(update, t("status_rejected"), reset_kb(support=True))
    elif v == "suspended":
        await show(update, t("status_suspended"), kb([(BTN["support"], "m:sup")]))

async def send_reg_prompt(update: Update, u: dict):
    step, s = u.get("reg_step"), cfg()
    if step == "balance":
        await show(update, t("ask_balance"))
    elif step == "lot":
        lot_lo, lot_hi = lot_range_for(u.get("declared_balance") or 0)
        await show(update, t("ask_lot", lot_min=fmt_lot(s["lot_min"]), lot_max=fmt_lot(s["lot_max"]),
                             lot_step=fmt_lot(s["lot_step"]), lot_lo=lot_lo, lot_hi=lot_hi,
                             balance=fmt_money(u.get("declared_balance") or 0),
                             fee_tiers=Raw(fee_tiers_text())))
    elif step == "video":
        await show(update, t("ask_video"))
    elif step == "consent":
        await show(update, t("consent_prompt", balance=fmt_money(u["declared_balance"]), lot=fmt_lot(u["lot"])),
                   kb([(BTN["rules"], "reg:rules")], [(BTN["accept"], "reg:accept")], [(BTN["reset_reg"], "reg:reset")]))
    else:
        await send_home(update, u)


# ══════════════════════════════════════════════════════════════════════
# دستورهای عمومی
# ══════════════════════════════════════════════════════════════════════
async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_private(update):
        return
    tu = update.effective_user
    u = ensure_user(tu.id, tu.username or "", tu.full_name or "")
    set_awaiting(tu.id, None)
    payload = ctx.args[0] if ctx.args else ""
    if payload.startswith("sig_"):
        await handle_signal_click(update, ctx, payload[4:])
        return
    if payload.startswith("ref_"):
        await handle_referral_start(ctx.bot, u, payload[4:])
        u = get_user(tu.id) or u
    await send_home(update, u)

async def cmd_menu(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_private(update):
        return
    tu = update.effective_user
    set_awaiting(tu.id, None)
    await send_home(update, ensure_user(tu.id, tu.username or "", tu.full_name or ""))

async def cmd_help(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_private(update):
        return
    await show(update, t("rules", version=CONSENT_VERSION), kb([(BTN["support"], "m:sup")], menu_button()))

async def cmd_support(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """نمایش مستقیم راه ارتباط با پشتیبانی از منوی دستورهای تلگرام."""
    if not is_private(update):
        return
    contact = cfg()["support_contact"]
    await show(update, t("support", contact=contact) if contact else t("support_empty"),
               kb(menu_button()))

async def cmd_cancel(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_private(update):
        return
    set_awaiting(update.effective_user.id, None)
    await safe_send(ctx.bot, update.effective_chat.id, t("a_cancelled"))


# ══════════════════════════════════════════════════════════════════════
# عضویت اجباری در کانال
# ══════════════════════════════════════════════════════════════════════
_JOINED_STATUSES = {"member", "administrator", "creator"}
_chan_link_cache = {"url": None}


def force_join_enabled() -> bool:
    """عضویت اجباری فقط وقتی معنا دارد که کانال تنظیم شده باشد و ادمین آن را خاموش نکرده باشد."""
    return bool(CHANNEL_ID) and bool(cfg().get("force_join_enabled"))


async def channel_membership(bot: Bot, uid: int) -> Optional[bool]:
    """True = عضو است | False = عضو نیست | None = بررسی ممکن نشد (مثلاً ربات ادمین کانال نیست).
    در حالت None کاربر معطل نمی‌شود (خطای تنظیمات نباید ثبت‌نام همه را قفل کند)، ولی در لاگ هشدار می‌ماند."""
    if not CHANNEL_ID:
        return None
    try:
        cm = await bot.get_chat_member(CHANNEL_ID, uid)
    except TelegramError as e:
        log.warning(f"بررسی عضویت کانال برای {uid} ممکن نشد (ربات باید ادمین کانال باشد): {e}")
        return None
    status = str(getattr(cm, "status", "") or "")
    if status in _JOINED_STATUSES:
        return True
    if status == "restricted":                       # محدودشده‌ای که هنوز عضو کانال است
        return bool(getattr(cm, "is_member", False))
    return False                                     # left / kicked / ناشناخته


def _normalize_join_link(raw: str) -> str:
    raw = (raw or "").strip()
    if raw.startswith("@"):
        return "https://t.me/" + raw[1:]
    if raw.startswith("t.me/"):
        return "https://" + raw
    return raw


async def channel_join_url(bot: Bot) -> Optional[str]:
    """لینک دکمه‌ی عضویت: اول تنظیم channel_link؛ وگرنه از یوزرنیم یا لینک دعوت کانال (کش می‌شود)."""
    custom = _normalize_join_link(str(cfg().get("channel_link") or ""))
    if custom:
        return custom
    if _chan_link_cache["url"]:
        return _chan_link_cache["url"]
    if str(CHANNEL_ID).startswith("@"):
        _chan_link_cache["url"] = "https://t.me/" + str(CHANNEL_ID)[1:]
        return _chan_link_cache["url"]
    try:
        chat = await bot.get_chat(CHANNEL_ID)
    except TelegramError as e:
        log.warning(f"خواندن اطلاعات کانال ناموفق بود: {e}")
        return None
    uname = getattr(chat, "username", None)
    url = f"https://t.me/{uname}" if uname else (getattr(chat, "invite_link", None) or None)
    _chan_link_cache["url"] = url
    return url


def join_kb(url: Optional[str]) -> InlineKeyboardMarkup:
    rows = [[(BTN["join_channel"], None, url)]] if url else []
    rows.append([(BTN["join_check"], "reg:joined")])
    return kb(*rows)


async def require_channel(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> bool:
    """True = ادامه بده | False = کاربر عضو نیست و پیام «اول عضو کانال شو» نمایش داده شد."""
    if not force_join_enabled():
        return True
    if await channel_membership(ctx.bot, update.effective_user.id) is not False:
        return True
    await show(update, t("join_required"), join_kb(await channel_join_url(ctx.bot)))
    return False


# ══════════════════════════════════════════════════════════════════════
# ثبت‌نام
# ══════════════════════════════════════════════════════════════════════
async def cb_reg(update: Update, ctx: ContextTypes.DEFAULT_TYPE, action: str):
    uid = update.effective_user.id
    u = need_user(uid)
    if action == "decline":
        await show(update, t("declined"))
    elif action == "rules":
        rows = [[(BTN["start_reg"], "reg:start")]] if u["validation"] == "draft" and not u.get("reg_step") else \
               [[(BTN["accept"], "reg:accept")], [(BTN["reset_reg"], "reg:reset")]] if u.get("reg_step") == "consent" else []
        await show(update, t("rules", version=CONSENT_VERSION), kb(*rows, menu_button()) if rows else None)
    elif action == "start":
        if u["validation"] != "draft":
            return await send_home(update, u)
        if not await require_channel(update, ctx):          # عضویت اجباری: بدون عضویت در کانال ثبت‌نام شروع نمی‌شود
            return
        reg_begin(uid)
        await send_reg_prompt(update, get_user(uid))
    elif action == "joined":                                 # «عضو شدم، بررسی کن»
        q = update.callback_query
        ok = await channel_membership(ctx.bot, uid) if force_join_enabled() else True
        if ok is False:
            try:
                await q.answer(t("join_still_missing"), show_alert=True)
            except TelegramError:
                pass
            return
        try:
            await q.answer()
        except TelegramError:
            pass
        if u["validation"] != "draft":
            return await send_home(update, u)
        if not u.get("reg_step"):
            reg_begin(uid)
        await send_reg_prompt(update, get_user(uid))
    elif action == "resume":
        if u["validation"] == "draft" and not await require_channel(update, ctx):
            return
        await send_reg_prompt(update, u)
    elif action == "reset":
        reg_reset(uid)
        await send_home(update, get_user(uid))
    elif action == "accept":
        if u.get("reg_step") != "consent":
            return await send_home(update, u)
        if not await require_channel(update, ctx):
            return
        u = reg_consent(uid)
        await show(update, t("submitted"))
        await notify_submission(ctx.bot, u, kind="initial")

async def notify_submission(bot: Bot, u: dict, kind: str):
    """کارت بررسی همراه ویدئو برای ادمین‌ها/بازبین‌ها."""
    v = latest_validation(u["uid"], "submitted")
    grp = fee_group(u["declared_balance"], cfg(), u.get("lot")) if u.get("declared_balance") else None
    if kind == "initial":
        text = t("a_new_submission", name=user_label(u), uid=u["uid"], balance=fmt_money(u["declared_balance"]),
                 group=group_label(grp["key"]), pct=fmt_pct(grp["pct"]), lot=fmt_lot(u["lot"]),
                 consent=u["consent_version"])
    else:
        text = t("a_recheck_submission", name=user_label(u), uid=u["uid"],
                 reason=(storage.validations.get({"uid": u["uid"], "kind": "recheck"},
                                                 sort=("requested_at", -1)) or {}).get("reason", "—"))
    markup = review_kb(u["uid"])
    for sid in sorted(OWNER_IDS | REVIEWER_IDS):
        if can(sid, "validate"):
            await send_review_card(bot, sid, text, v, markup)

def review_kb(uid: int) -> InlineKeyboardMarkup:
    return kb([(BTN["a_approve"], f"adm:ap:{uid}"), (BTN["a_reject"], f"adm:rj:{uid}")],
              [(BTN["a_recheck"], f"adm:rc:{uid}")])

async def send_review_card(bot: Bot, chat_id: int, text: str, validation: Optional[dict], markup):
    """ویدئوی حساب + کارت بررسی؛ ویدئو فقط به ادمین/بازبین مجاز فرستاده می‌شود."""
    fid = (validation or {}).get("file_id")
    if fid:
        try:
            await bot.send_video(chat_id, fid, caption=text, parse_mode=ParseMode.HTML, reply_markup=markup)
            return
        except BadRequest:                                   # ممکن است ویدئوی دایره‌ای (video note) باشد
            try:
                await bot.send_video_note(chat_id, fid)
                await safe_send(bot, chat_id, text, markup)
                return
            except TelegramError as e:
                log.warning(f"ارسال ویدئو به {chat_id}: {e}")
        except TelegramError as e:
            log.warning(f"ارسال ویدئو به {chat_id}: {e}")
    await safe_send(bot, chat_id, text, markup)


# ══════════════════════════════════════════════════════════════════════
# پیام‌ها و رسانه‌ها
# ══════════════════════════════════════════════════════════════════════
async def on_message(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_private(update) or not update.message or not update.message.text:
        return
    tu = update.effective_user
    u = ensure_user(tu.id, tu.username or "", tu.full_name or "")
    text = update.message.text.strip()
    if u.get("awaiting"):
        return await handle_awaiting(update, ctx, u, text)
    step = u.get("reg_step") if u["validation"] == "draft" else None
    if step in ("balance", "lot", "video") and not await require_channel(update, ctx):
        return
    if step == "balance":
        err = reg_balance(tu.id, text)
        if err:
            return await safe_send(ctx.bot, tu.id, t(err[0], **err[1]))
        return await send_reg_prompt(update, get_user(tu.id))
    if step == "lot":
        err = reg_lot(tu.id, text)
        if err:
            return await safe_send(ctx.bot, tu.id, t(err[0], **err[1]))
        return await send_reg_prompt(update, get_user(tu.id))
    if step == "video":
        return await safe_send(ctx.bot, tu.id, t("err_video_expected"))
    await send_home(update, u)

async def on_video(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_private(update) or not update.message:
        return
    tu = update.effective_user
    u = ensure_user(tu.id, tu.username or "", tu.full_name or "")
    m = update.message
    media = m.video or m.video_note
    if u.get("awaiting") and u["awaiting"].get("type") == "exc_evidence":
        return await handle_evidence(update, ctx, u, media.file_id, "video")
    if u["validation"] == "draft" and u.get("reg_step") == "video" and not await require_channel(update, ctx):
        return
    kind = reg_video(tu.id, media.file_id, media.file_unique_id, int(media.duration or 0))
    u = get_user(tu.id)
    if kind == "initial":
        await send_reg_prompt(update, u)
    elif kind == "recheck":
        await safe_send(ctx.bot, tu.id, t("revalidation_received"))
        await notify_submission(ctx.bot, u, kind="recheck")
    else:
        await safe_send(ctx.bot, tu.id, t("hint_menu"), main_menu_kb() if u["validation"] == "approved" else None)

async def on_other_media(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """تصویر/فایل: مدرک گزارش مشکل (اعضا) یا عکس پیش‌نویس سیگنال (مالک)."""
    if not is_private(update) or not update.message:
        return
    u = ensure_user(update.effective_user.id)
    m = update.message
    if u.get("awaiting") and u["awaiting"].get("type") == "a_sig_photo":
        return await handle_signal_photo(update, ctx, u, u["awaiting"])
    if u.get("awaiting") and u["awaiting"].get("type") == "a_sig_confirm" and u["awaiting"].get("await_photo"):
        return await handle_confirm_photo(update, ctx, u, u["awaiting"])
    if u.get("awaiting") and u["awaiting"].get("type") == "a_bcast":
        return await handle_broadcast_photo(update, ctx, u, u["awaiting"])
    if u.get("awaiting") and u["awaiting"].get("type") == "a_start_photo":
        return await handle_start_photo(update, ctx, u)
    if u.get("awaiting") and u["awaiting"].get("type") == "a_invite_photo":
        return await handle_invite_photo(update, ctx, u)
    if u.get("awaiting") and u["awaiting"].get("type") == "exc_evidence":
        fid = m.photo[-1].file_id if m.photo else (m.document.file_id if m.document else None)
        if fid:
            return await handle_evidence(update, ctx, u, fid, "photo" if m.photo else "document")


# ══════════════════════════════════════════════════════════════════════
# مسیریاب دکمه‌ها
# ══════════════════════════════════════════════════════════════════════
async def on_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    data = q.data or ""
    if data != "reg:joined":                 # reg:joined خودش answer می‌کند (برای نمایش هشدار «هنوز عضو نشدی»)
        try:
            await q.answer()
        except TelegramError:
            pass
    tu = update.effective_user
    ensure_user(tu.id, tu.username or "", tu.full_name or "")
    try:
        if data.startswith("adm:"):
            await cb_admin(update, ctx, data[4:])
        elif data.startswith("reg:"):
            await cb_reg(update, ctx, data[4:])
        elif data.startswith("sig:"):
            await handle_signal_click(update, ctx, data[4:])
        else:
            await cb_account(update, ctx, data)
    except GoldError as e:
        await safe_send(ctx.bot, tu.id, e.text)
    except Exception:
        log.exception(f"خطا در callback {data}")
        await safe_send(ctx.bot, tu.id, t("err_generic"))
