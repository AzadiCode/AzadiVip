# -*- coding: utf-8 -*-
# ═══ 10-bot-core ═══
# نمونه‌ی ربات، لینک VIP، هندلرهای /start (با پارامتر رفرال)، دکمه‌ها و دریافت ویدیوی اعتبارسنجی.

# ══════════════════════════════════════════════════════════════════════
# GLOBAL BOT INSTANCE (برای استفاده در Flask endpoints)
# ══════════════════════════════════════════════════════════════════════
bot_instance = None
bot_loop = None
bot_ready_event = threading.Event()

def get_bot(timeout=5):
    """گرفتن bot instance با صبر کردن تا آماده شود"""
    if bot_instance and bot_loop:
        return bot_instance, bot_loop
    
    if bot_ready_event.wait(timeout=timeout):
        return bot_instance, bot_loop
    
    return None, None

# ══════════════════════════════════════════════════════════════════════
# VIP LINK GENERATION
# ══════════════════════════════════════════════════════════════════════
async def generate_vip_link(bot: Bot, uid: int, plan: str, expiry: datetime) -> Optional[str]:
    try:
        vip_id_full = get_vip_channel_id_full()
        if not vip_id_full: return None
        
        user = storage.get_user(uid)
        if user and user.get("last_link"):
            try:
                await bot.revoke_chat_invite_link(chat_id=vip_id_full, invite_link=user["last_link"])
            except: pass
        
        link_expiry = int((expiry + timedelta(days=1)).timestamp())
        link = await bot.create_chat_invite_link(
            chat_id=vip_id_full,
            name=f"VIP_{uid}_{plan[:3]}",
            expire_date=link_expiry,
            member_limit=1,
        )
        storage.save_invite_link(uid, link.invite_link)
        return link.invite_link
    except Exception as e:
        log.error(f"VIP link error: {e}")
        return None


# ══════════════════════════════════════════════════════════════════════
# TELEGRAM BOT HANDLERS
# ══════════════════════════════════════════════════════════════════════
async def check_membership(bot: Bot, uid: int) -> bool:
    if not FORCE_JOIN_CHANNEL: return True
    try:
        member = await bot.get_chat_member(chat_id=FORCE_JOIN_CHANNEL, user_id=uid)
        return member.status not in ("left", "kicked", "banned")
    except: return True

async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    storage.ensure_user(user.id, user.username or "", 
                       f"{user.first_name or ''} {user.last_name or ''}".strip())
    # ── فاز ۳: ورود با لینک دعوت (?start=ref-CODE) ──
    if ctx.args:
        arg = str(ctx.args[0])
        if arg.lower().startswith("ref-"):
            code = arg[4:].upper()
            try:
                if referral_attach(user.id, code):
                    await update.effective_message.reply_text(
                        "🤝 <b>معرفی ثبت شد!</b> با فعال‌شدن عضویتِ هر دو، تخفیف سهم برای شما و دعوت‌کننده فعال می‌شود.",
                        parse_mode=ParseMode.HTML)
            except Exception as e:
                log.warning(f"referral_attach: {e}")
    
    if not await check_membership(ctx.bot, user.id):
        url = f"https://t.me/{FORCE_JOIN_CHANNEL.lstrip('@')}" if FORCE_JOIN_CHANNEL.startswith("@") else ""
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("📢 عضویت در کانال", url=url)],
            [InlineKeyboardButton("✅ عضو شدم", callback_data="check_join")]
        ])
        await update.effective_message.reply_text(
            "⛔️ <b>برای استفاده از ربات باید عضو کانال ما باشی!</b>",
            parse_mode=ParseMode.HTML, reply_markup=kb)
        return
    
    rows = [[InlineKeyboardButton(" VIP داشبورد 🕴️", web_app=WebAppInfo(url=WEBAPP_URL))]]

    text = (
        "🟢 <b>SYSTEM ONLINE</b>\n\n"
        "<b>Azadi VIP Trading Terminal</b>\n"
        "Server infrastructure, live signal engine and your private dashboard are fully operational.\n\n"

        "داشبورد اختصاصی  (vpn برای بار اول حتما روشن)👇🏻"
    )

    await update.effective_message.reply_text(
        text,
        parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(rows))

async def on_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if q.data and q.data.startswith("mark:"):
        await on_mark_callback(q)
        return
    await q.answer()
    
    if q.data == "check_join":
        if await check_membership(q.get_bot(), q.from_user.id):
            await cmd_start(update, ctx)
        else:
            await q.answer("⛔️ هنوز عضو نشدی!", show_alert=True)
    elif q.data == "activate:subscription":
        uid = q.from_user.id
        await q.answer("در حال فعال‌سازی...")
        
        # Find approved but not activated payment
        payments = storage.get_user_payments(uid)
        approved = [p for p in payments if p.get("status") == "approved" and not p.get("activated")]
        
        if not approved:
            await q.edit_message_text(
                "❌ اشتراک آماده‌ای وجود ندارد.",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🏠 بازگشت", callback_data="home")]])
            )
            return
        
        payment = approved[0]
        
        # 🔒 claim اتمی — اگر همزمان از وب‌اپ هم فعال شده باشد، اینجا None برمی‌گردد
        claimed = storage.claim_payment_activation(payment["payment_id"])
        if not claimed:
            await q.edit_message_text(
                "✅ این اشتراک قبلاً فعال شده است.",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🏠 بازگشت", callback_data="home")]])
            )
            return
        
        plan = claimed["plan"]
        days = PLAN_WEEKLY_DAYS if plan == "weekly" else PLAN_MONTHLY_DAYS
        
        new_expiry = storage.activate_vip(uid, plan, days)
        
        # Generate VIP link
        link = None
        if new_expiry:
            link = await generate_vip_link(ctx.bot, uid, plan, new_expiry)
        
        plan_names = {"weekly": "هفتگی", "monthly": "ماهانه"}
        plan_name = plan_names.get(plan, "VIP")
        
        text = (
            f"🎉 <b>اشتراک فعال شد!</b>\n\n"
            f"📦 پلن: <b>{plan_name}</b>\n"
            f"⏳ مدت: <b>{days} روز</b>\n"
            f"📅 انقضا: <b>{new_expiry.strftime('%Y-%m-%d')}</b>\n"
        )
        
        if link:
            text += f"\n🔐 <b>لینک اختصاصی VIP:</b>\n<code>{link}</code>\n"
            text += f"\n<i>⚠️ این لینک یکبار مصرف و اختصاصی توست</i>"
        else:
            text += "\n⚠️ تولید لینک VIP با خطا مواجه شد. از پنل وب دوباره تلاش کن."
        
        rows = []
        if WEBAPP_URL:
            rows.append([InlineKeyboardButton("🌐 باز کردن پنل کاربری", web_app=WebAppInfo(url=WEBAPP_URL))])
        rows.append([InlineKeyboardButton("🏠 منوی اصلی", callback_data="home")])
        
        await q.edit_message_text(text, parse_mode=ParseMode.HTML, 
                                  reply_markup=InlineKeyboardMarkup(rows))
    elif q.data == "help":
        await q.edit_message_text(
            "📖 <b>راهنما</b>\n\n"
            "۱. دکمه «پنل کاربری» را بزن\n"
            "۲. پلن مورد نظر را انتخاب کن\n"
            "۳. مبلغ را به آدرس USDT واریز کن\n"
            "۴. عکس رسید را آپلود کن\n"
            "۵. بعد از تایید، اشتراک فعال می‌شود\n\n"
            "🔐 لینک VIP یکبار مصرف و اختصاصی توست",
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🏠 بازگشت", callback_data="home")]])
        )
    elif q.data == "home":
        await cmd_start(update, ctx)

async def on_message(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    # Handle receipts sent to bot (optional - can be done in WebApp only)
    pass


async def on_video(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """فاز ۲: ویدیوی اعتبارسنجی — زنده از خود کاربر، نه فوروارد؛ کنار کد روز و شماره‌ی حساب."""
    msg = update.effective_message
    if not msg:
        return
    uid = update.effective_user.id
    media = getattr(msg, "video", None) or getattr(msg, "video_note", None)
    if not media:
        return
    forwarded = bool(getattr(msg, "forward_origin", None) or getattr(msg, "forward_from", None)
                      or getattr(msg, "forward_from_chat", None))
    try:
        v = await asyncio.to_thread(trust_submit_video, uid, media.file_id,
                                    (msg.caption or msg.text or "")[:300], forwarded)
        await msg.reply_text(
            "🎥 ویدیوی اعتبارسنجی امروز دریافت شد و در صف بررسی ادمین است. نتیجه و امتیاز اعتبار در داشبورد قابل مشاهده است.",
            parse_mode=ParseMode.HTML)
        log.info(f"verifications: video from {uid} (forwarded={forwarded})")
    except ShareError as e:
        await msg.reply_text(f"⛔️ {e}", parse_mode=ParseMode.HTML)
    except Exception as e:
        log.error(f"on_video: {e}")
        await msg.reply_text("خطا در ثبت ویدیو؛ دوباره تلاش کن یا از داشبورد راهنما را ببین.")


