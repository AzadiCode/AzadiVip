# -*- coding: utf-8 -*-
# ═══ 99-main ═══
# نقطه‌ی ورود: ثبت دستورها و هندلرها، منوی دستورهای تلگرام، کارهای پس‌زمینه
# (نگهبان + نگهداری دوره‌ای) و اجرای هم‌زمان ربات (polling) و API.

USER_COMMANDS = {
    "start": cmd_start, "menu": cmd_menu, "help": cmd_help, "cancel": cmd_cancel,
    "invite": cmd_invite, "support": cmd_support,
}

# فقط این سه فرمان در منوی کنار کادر گفت‌وگوی تلگرام نمایش داده می‌شوند.
# سایر فرمان‌های عمومی همچنان برای سازگاری و استفاده مستقیم فعال می‌مانند.
PUBLIC_COMMANDS = ("start", "menu", "support")

# فرمان → (تابع، مجوز لازم)
ADMIN_COMMANDS = {
    "admin": (cmd_admin, "view"), "ahelp": (cmd_ahelp, "view"), "user": (cmd_user, "view"),
    "members": (cmd_members, "view"),
    "approve": (cmd_approve, "validate"), "recheck": (cmd_recheck, "validate"),
    "warn": (cmd_warn, "exceptions"), "restrict": (cmd_restrict, "exceptions"),
    "unrestrict": (cmd_unrestrict, "exceptions"), "suspend": (cmd_suspend, "exceptions"),
    "unsuspend": (cmd_unsuspend, "exceptions"),
    "setbalance": (cmd_setbalance, "*"), "syncfees": (cmd_syncfees, "*"), "setlot": (cmd_setlot, "*"), "setfee": (cmd_setfee, "*"),
    "newsignal": (cmd_newsignal, "*"), "signalhelp": (cmd_signalhelp, "*"), "revise": (cmd_revise, "*"),
    "closesignal": (cmd_closesignal, "*"), "correctsignal": (cmd_correctsignal, "*"),
    "cancelsignal": (cmd_cancelsignal, "*"), "activatesignal": (cmd_activatesignal, "*"), "riskfree": (cmd_riskfree, "*"), "participants": (cmd_participants, "*"),
    "closeday": (cmd_closeday, "*"), "day": (cmd_day, "*"), "settle": (cmd_settle, "*"), "paid": (cmd_paid, "*"),
    "settings": (cmd_settings, "*"), "set": (cmd_set, "*"), "cardhelp": (cmd_cardhelp, "*"), "startphoto": (cmd_startphoto, "*"), "invitephoto": (cmd_invitephoto, "*"), "cardcheck": (cmd_cardcheck, "*"), "ledger": (cmd_ledger, "*"), "audit": (cmd_audit, "*"),
    "report": (cmd_report, "*"), "signalreport": (cmd_signalreport, "*"),
    "userhistory": (cmd_userhistory, "*"), "exportday": (cmd_exportday, "*"),
}

BOT_COMMANDS.extend(BotCommand(c, COMMAND_DESC[c]) for c in PUBLIC_COMMANDS)


async def register_commands(bot: Bot):
    """منوی دستورها: عمومی برای همه؛ برای هر ادمین بر پایه‌ی نقش او."""
    try:
        await bot.set_my_commands(BOT_COMMANDS, scope=BotCommandScopeDefault())
        for uid in sorted(OWNER_IDS | REVIEWER_IDS):
            names = list(PUBLIC_COMMANDS) + [c for c, (_, perm) in ADMIN_COMMANDS.items() if can(uid, perm)]
            await bot.set_my_commands([BotCommand(c, COMMAND_DESC[c]) for c in names],
                                      scope=BotCommandScopeChat(uid))
    except TelegramError as e:
        log.warning(f"ثبت منوی دستورها ناموفق بود: {e}")


async def maintenance(bot: Bot):
    """هر ۱۵ دقیقه: بررسی مجدد دوره‌ای موجودی و گزارش مهلت‌های گذشته‌ی ویدئوی مجدد."""
    while True:
        try:
            for u, v in run_periodic_recheck():
                await safe_send(bot, u["uid"], t("revalidation_request", reason=v["reason"],
                                                 deadline=fmt_dt(v["deadline"])),
                                kb([(BTN["send_video"], "m:vid")]))
            for v in expired_rechecks():
                u = get_user(v["uid"])
                await notify_staff(bot, t("a_recheck_expired", name=user_ref(u, full=True), uid=u["uid"]),
                                   kb([(BTN["a_video"], f"adm:vid:{u['uid']}")]), perm="validate")
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("خطا در نگهداری دوره‌ای")
        await asyncio.sleep(900)


async def _post_init(app: Application):
    global bot_app, bot_instance, bot_loop, BOT_USERNAME
    bot_app, bot_instance, bot_loop = app, app.bot, asyncio.get_running_loop()
    me = await app.bot.get_me()
    if not BOT_USERNAME:
        BOT_USERNAME = me.username
    await register_commands(app.bot)
    app.bot_data["tasks"] = [asyncio.create_task(watcher(app.bot), name="watcher"),
                             asyncio.create_task(maintenance(app.bot), name="maintenance"),
                             asyncio.create_task(warmup_generated_media(app.bot), name="signal-media-warmup"),
                             asyncio.create_task(warmup_referral_cards(app.bot), name="card-warmup")]
    bot_ready_event.set()
    log.info(f"ربات @{BOT_USERNAME} آماده است")


async def _post_shutdown(app: Application):
    bot_ready_event.clear()
    for task in app.bot_data.get("tasks", []):
        task.cancel()


async def _on_error(update, ctx: ContextTypes.DEFAULT_TYPE):
    log.error("خطای پردازش به‌روزرسانی", exc_info=ctx.error)


def build_application() -> Application:
    from telegram.request import HTTPXRequest
    req = HTTPXRequest(connect_timeout=20, read_timeout=40, write_timeout=60, pool_timeout=20)   # پیش‌فرض ۵ ثانیه کم است
    app = (Application.builder().token(BOT_TOKEN).request(req)
           .post_init(_post_init).post_shutdown(_post_shutdown).build())
    for name, fn in USER_COMMANDS.items():
        app.add_handler(CommandHandler(name, fn))
    for name, (fn, _perm) in ADMIN_COMMANDS.items():
        app.add_handler(CommandHandler(name, fn))
    app.add_handler(CallbackQueryHandler(on_callback))
    private = filters.ChatType.PRIVATE
    app.add_handler(MessageHandler(private & (filters.VIDEO | filters.VIDEO_NOTE), on_video))
    app.add_handler(MessageHandler(private & filters.PHOTO & filters.CaptionRegex(r"^/newsignal(?:@\w+)?(?:\s|$)"),
                                   on_newsignal_photo))                 # عکس + کپشن /newsignal ⇒ پیش‌نویس با عکس
    app.add_handler(MessageHandler(private & (filters.PHOTO | filters.Document.ALL), on_other_media))
    app.add_handler(MessageHandler(private & filters.TEXT & ~filters.COMMAND, on_message))
    app.add_error_handler(_on_error)
    return app


def startup_checks() -> bool:
    ok = True
    if not BOT_TOKEN:
        log.critical("BOT_TOKEN تنظیم نشده است."); ok = False
    if not OWNER_IDS:
        log.warning("ADMIN_IDS خالی است؛ هیچ مالکی برای پنل مدیریت تعریف نشده.")
    if not CHANNEL_ID:
        log.warning("AZADI_CHANNEL_ID خالی است؛ انتشار سیگنال در کانال کار نمی‌کند.")
    if not ADMIN_API_TOKEN:
        log.warning("ADMIN_API_TOKEN خالی است؛ API مدیریتی غیرفعال می‌ماند.")
    if storage.is_memory:
        log.warning("حالت حافظه فعال است؛ داده‌ها با ری‌استارت پاک می‌شوند. برای تولید MONGODB_URI را تنظیم کنید.")
    return ok


@api.post("/telegram/<secret>")
def telegram_webhook(secret):
    """دریافت به‌روزرسانی‌های تلگرام (حالت وب‌هوک) روی همان پورت API."""
    if not hmac.compare_digest(secret, WEBHOOK_SECRET) or \
            not hmac.compare_digest(request.headers.get("X-Telegram-Bot-Api-Secret-Token", ""), WEBHOOK_SECRET):
        return "", 403
    if bot_app is None or bot_loop is None or not bot_ready_event.is_set():
        return "", 503                       # ربات هنوز بالا نیامده؛ تلگرام دوباره می‌فرستد
    data = request.get_json(silent=True)
    if not data:
        return "", 400
    asyncio.run_coroutine_threadsafe(bot_app.update_queue.put(Update.de_json(data, bot_app.bot)), bot_loop)
    return "", 200


async def _run_webhook(app: Application):
    await app.initialize()
    await _post_init(app)
    await app.start()
    await app.bot.set_webhook(url=f"{WEBHOOK_URL}/telegram/{WEBHOOK_SECRET}", secret_token=WEBHOOK_SECRET,
                              allowed_updates=Update.ALL_TYPES)
    log.info("وب‌هوک تنظیم شد")
    try:
        await asyncio.Event().wait()
    finally:
        await app.stop()
        await _post_shutdown(app)
        await app.shutdown()


def main():
    if not startup_checks():
        sys.exit(1)
    migrate_database()                       # مهاجرت خودکار داده‌ی قدیمی (بی‌خطر و تکراری‌پذیر)
    migrate_fee_basis()                      # هماهنگ‌سازی حساب اعضا با کارمزد بر پایه‌ی لات (یک‌بار)
    threading.Thread(target=run_api, daemon=True, name="api").start()
    if WEBHOOK_URL:
        log.info("حالت وب‌هوک")
        asyncio.run(_run_webhook(build_application()))
    else:
        log.info("حالت پولینگ (WEBHOOK_URL / RENDER_EXTERNAL_URL تنظیم نشده)")
        build_application().run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
