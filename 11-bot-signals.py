# -*- coding: utf-8 -*-
# ═══ 11-bot-signals ═══
# نگهبان انقضای اشتراک + فوروارد پست‌های کانال VIP به پیوی کاربران (هر دو مسیر، بدون تأخیر)
# + ساخت اعلان/پوش مرورگر برای سیگنال جدید

# ══════════════════════════════════════════════════════════════════════
# BACKGROUND TASKS
# ══════════════════════════════════════════════════════════════════════
async def expiration_watcher(bot: Bot):
    await asyncio.sleep(10)
    while True:
        try:
            now = now_ir()
            users = storage.get_all_users()
            for u in users:
                if u.get("warned_expired") or u.get("is_blocked") or u.get("track") == "free": continue
                if not u.get("vip_expiry"): continue
                try:
                    exp = datetime.fromisoformat(u["vip_expiry"])
                except: continue
                
                if exp <= now:
                    uid = u["uid"]
                    try:
                        kb = InlineKeyboardMarkup([
                            [InlineKeyboardButton("💎 تمدید اشتراک", web_app=WebAppInfo(url=WEBAPP_URL))]
                        ])
                        await bot.send_message(
                            chat_id=uid, 
                            parse_mode=ParseMode.HTML,
                            text="🔴 <b>اشتراک VIP شما به پایان رسید</b>\n\n"
                                 f"👤 {u.get('full_name', '')} عزیز\n"
                                 "متاسفانه اشتراک شما منقضی شده است.\n\n"
                                 "💎 برای تمدید:",
                            reply_markup=kb
                        )
                        if storage._is_memory:
                            storage._users[uid]["warned_expired"] = True
                        else:
                            storage._users.update_one({"uid": uid}, {"$set": {"warned_expired": True}})
                        log.info(f"✅ Expiry notification sent to {uid}")
                    except Exception as e:
                        log.error(f"Expiry notification error: {e}")
            await asyncio.sleep(600)
        except asyncio.CancelledError: break
        except Exception as e: log.error(f"Watcher error: {e}")


# ══════════════════════════════════════════════════════════════════════
# SIGNAL FORWARDING — فوروارد پست‌های کانال VIP برای همه اعضای فعال
# ══════════════════════════════════════════════════════════════════════
_RECENT_SIGNALS: dict = {}
_RECENT_SIGNALS_LOCK = threading.Lock()

def _is_duplicate_signal(keys: list) -> bool:
    """اگر هر کدام از کلیدها اخیراً دیده شده باشد True؛ در غیر این صورت همه را ثبت می‌کند"""
    now = time.time()
    with _RECENT_SIGNALS_LOCK:
        for k in [k for k, t in _RECENT_SIGNALS.items() if now - t > SIGNAL_DEDUP_TTL]:
            del _RECENT_SIGNALS[k]
        dup = any(k in _RECENT_SIGNALS for k in keys)
        for k in keys:
            _RECENT_SIGNALS.setdefault(k, now)
        return dup

async def on_channel_post(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    post = update.channel_post
    if not post:
        return

    log.info(f"📥 channel_post received from chat.id={post.chat.id} (title={post.chat.title!r})")

    vip_id_full = get_vip_channel_id_full()
    log.info(f"🔧 VIP_CHANNEL_ID env='{VIP_CHANNEL_ID}' → resolved vip_id_full={vip_id_full}")
    if vip_id_full is not None and post.chat.id != vip_id_full:
        log.warning(f"⛔️ Ignored: post.chat.id ({post.chat.id}) != VIP_CHANNEL_ID ({vip_id_full})")
        return  # پست از کانال دیگری است؛ نادیده بگیر

    vip_users = storage.get_vip_users()
    log.info(f"👥 Active VIP users right now: {len(vip_users)}")
    if not vip_users:
        log.warning("⛔️ No active VIP users found — nothing to forward. "
                    "(کاربر باید vip_expiry فعال داشته باشد؛ صرفاً عضو کانال بودن کافی نیست)")
        return

    sent_count = 0
    for u in vip_users:
        uid = u.get("uid")
        if not uid:
            continue
        try:
            await ctx.bot.copy_message(chat_id=uid, from_chat_id=post.chat.id, message_id=post.message_id)
            sent_count += 1
            await asyncio.sleep(0.05)
        except Forbidden:
            # کاربر ربات را بلاک کرده
            if storage._is_memory:
                with storage._lock:
                    if uid in storage._users:
                        storage._users[uid]["is_blocked"] = True
            else:
                storage._users.update_one({"uid": uid}, {"$set": {"is_blocked": True}})
        except Exception as e:
            log.warning(f"Signal forward failed for {uid}: {e}")

    log.info(f"📡 Signal forwarded to {sent_count}/{len(vip_users)} VIP users.")

    # ═══ اعلان داخل وب‌اپ (زنگوله / چک دوره‌ای در داشبورد) ═══
    signal_text = (getattr(post, "text", None) or getattr(post, "caption", None) or "یک سیگنال جدید منتشر شد").strip()
    notif_body = signal_text if len(signal_text) <= 150 else signal_text[:147] + "..."

    # اگر سیگنال/پست/متن جدیدی نیست (آلبوم چندعکسی، آپدیت تکراری، یا همان متنِ چند دقیقه‌ی پیش) اعلان و پوش نساز
    dup_keys = [f"post:{post.chat.id}:{post.message_id}"]
    if getattr(post, "media_group_id", None):
        dup_keys.append(f"mg:{post.media_group_id}")
    if (getattr(post, "text", None) or getattr(post, "caption", None) or "").strip():
        dup_keys.append("txt:" + hashlib.md5(signal_text.encode("utf-8")).hexdigest())
    if _is_duplicate_signal(dup_keys):
        log.info("🔁 اعلان/پوش تکراری نادیده گرفته شد (سیگنال جدیدی نبود)")
        return

    try:
        storage.create_notification(
            title="🔔 سیگنال جدید VIP",
            body=notif_body,
            icon="chart",
            target="vip",
        )
    except Exception as e:
        log.error(f"In-app notification create failed: {e}")

    # ═══ Push واقعی مرورگر برای کاربرانی که اعلان را فعال کرده‌اند ═══
    # (کار می‌کند حتی وقتی کاربر تلگرام را باز نکرده — چون از Service Worker مرورگر می‌آید)
    if VAPID_PRIVATE_KEY and VAPID_PUBLIC_KEY:
        subscriptions = []
        for u in vip_users:
            uid = u.get("uid")
            if not uid:
                continue
            try:
                subscriptions.extend(storage.get_user_push_subscriptions(uid))
            except Exception as e:
                log.error(f"get_user_push_subscriptions failed for {uid}: {e}")

        if subscriptions:
            push_payload = {
                "title": "🔔 سیگنال جدید VIP",
                "body": notif_body,
                "icon": "chart",
                "url": WEBAPP_URL,
                "timestamp": int(time.time() * 1000),
            }
            push_sent = 0
            for sub in subscriptions:
                sub_info = {"endpoint": sub.get("endpoint"), "keys": sub.get("keys", {})}
                # webpush یک فراخوانی شبکه‌ای بلاک‌کننده است؛ در ترد جدا اجرا می‌شود
                # تا event loop اصلی ربات هنگ نکند
                success, _ = await asyncio.to_thread(_send_push_to_subscription, sub_info, push_payload)
                if success:
                    push_sent += 1
                await asyncio.sleep(0.02)
            log.info(f"📱 Browser push sent for new signal: {push_sent}/{len(subscriptions)}")

