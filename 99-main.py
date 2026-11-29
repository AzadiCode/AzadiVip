# -*- coding: utf-8 -*-
# ═══ 99-main ═══
# نقطه‌ی شروع: ربات + API (با 00-run.py اجرا می‌شود)

# ══════════════════════════════════════════════════════════════════════
# MAIN
# ══════════════════════════════════════════════════════════════════════
def main():
    global bot_instance, bot_loop

    # انتقال داده‌ی ربات قدیمی (فقط بار اول؛ با  --migrate-legacy  می‌توان دستی و مجدد اجرا کرد)
    _res = migrate_legacy_data(force="--migrate-legacy" in sys.argv)
    if "--migrate-legacy" in sys.argv:
        print(_res)
        return
    
    def run_bot():
        global bot_instance, bot_loop
        
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        bot_loop = loop
        
        async def _run():
            global bot_instance, BOT_USERNAME
            
            app = Application.builder().token(BOT_TOKEN).build()
            app.add_handler(CommandHandler("start", cmd_start))
            app.add_handler(CommandHandler("menu", cmd_menu))
            app.add_handler(CommandHandler("account", cmd_account))
            app.add_handler(CommandHandler("signals", cmd_signals))
            app.add_handler(CommandHandler("invoices", cmd_invoices))
            app.add_handler(CommandHandler("verify", cmd_verify))
            app.add_handler(CommandHandler("invite", cmd_invite))
            app.add_handler(CommandHandler("help", cmd_help))
            app.add_handler(CallbackQueryHandler(on_callback))
            app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_message))
            app.add_handler(MessageHandler(filters.UpdateType.CHANNEL_POST, on_channel_post))
            app.add_handler(MessageHandler((filters.VIDEO | filters.VIDEO_NOTE) & ~filters.COMMAND, on_video))
            
            log.info("🤖 ربات تلگرام در حال آماده‌سازی...")
            await app.initialize()
            await app.start()
            bot_instance = app.bot
            try:
                me = await app.bot.get_me()
                BOT_USERNAME = me.username or ""
                log.info(f"✅ bot username: @{BOT_USERNAME}")
            except Exception as e:
                log.warning(f"get_me: {e}")
            try:
                await app.bot.set_my_commands(BOT_COMMANDS)
            except Exception as e:
                log.warning(f"set_my_commands: {e}")
            await app.updater.start_polling(
                drop_pending_updates=True,
                allowed_updates=["message", "callback_query", "channel_post"],
            )
            
            # ✅ علامت‌گذاری که bot آماده است
            bot_ready_event.set()
            log.info("✅ ربات تلگرام آماده شد")
            
            asyncio.create_task(expiration_watcher(app.bot))
            asyncio.create_task(share_watcher(app.bot))
            
            try:
                while True:
                    await asyncio.sleep(3600)
            except asyncio.CancelledError:
                pass
            finally:
                await app.updater.stop()
                await app.stop()
                await app.shutdown()
        
        loop.run_until_complete(_run())
    
    bot_thread = threading.Thread(target=run_bot, daemon=True)
    bot_thread.start()
    
    # ✅ صبر کن تا bot آماده شود (حداکثر 30 ثانیه)
    log.info("⏳ منتظر آماده شدن ربات...")
    if bot_ready_event.wait(timeout=30):
        log.info("✅ ربات آماده، Flask شروع می‌شود")
    else:
        log.warning("⚠️ Timeout در آماده‌سازی ربات - Flask بدون ربات شروع می‌شود")
    
    log.info(f"🌐 API روی http://{API_HOST}:{API_PORT}")
    flask_app.run(host=API_HOST, port=API_PORT, threaded=True)


