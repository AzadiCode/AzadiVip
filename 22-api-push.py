# -*- coding: utf-8 -*-
# ═══ 22-api-push ═══
# پوش وب، ارسال همگانی ادمین، حضور آنلاین

# ══════════════════════════════════════════════════════════════════════
# Web Push Notifications
# ══════════════════════════════════════════════════════════════════════

@flask_app.get("/api/push/vapid-key")
@auth_required
def api_vapid_key():
    """برگرداندن VAPID public key برای کلاینت"""
    if not VAPID_PUBLIC_KEY:
        return jsonify({"error": "VAPID تنظیم نشده"}), 500
    return jsonify({"publicKey": VAPID_PUBLIC_KEY})


@flask_app.post("/api/push/subscribe")
@auth_required
def api_push_subscribe():
    """ذخیره اشتراک push کاربر"""
    data = request.get_json(force=True) or {}
    subscription = data.get("subscription")
    
    if not subscription or not subscription.get("endpoint"):
        return jsonify({"error": "subscription نامعتبر"}), 400
    
    uid = g.current_user["uid"]
    success = storage.save_push_subscription(uid, subscription)
    
    if success:
        log.info(f"✅ Push subscription saved for user {uid}")
        return jsonify({"message": "اشتراک push ذخیره شد"})
    else:
        return jsonify({"error": "خطا در ذخیره"}), 500


@flask_app.post("/api/push/unsubscribe")
@auth_required
def api_push_unsubscribe():
    data = request.get_json(force=True) or {}
    endpoint = data.get("endpoint")
    if endpoint:
        storage.remove_push_subscription(endpoint)
    return jsonify({"message": "لغو شد"})


def _send_push_to_subscription(sub, payload):
    """ارسال push به یک اشتراک"""
    try:
        response = webpush(
            subscription_info=sub,
            data=json.dumps(payload),
            vapid_private_key=VAPID_PRIVATE_KEY,
            vapid_claims={
                "sub": VAPID_EMAIL,
            },
            timeout=10,
        )
        return True, response.status_code
    except WebPushException as e:
        # اگر اشتراک نامعتبر بود، حذف کن
        if e.response and e.response.status_code in (404, 410):
            storage.remove_push_subscription(sub.get("endpoint"))
        log.warning(f"Push failed: {e}")
        return False, str(e)
    except Exception as e:
        log.error(f"Push error: {e}")
        return False, str(e)


# ══════════════════════════════════════════════════════════════════════
# ارسال اعلان یکپارچه ادمین: نوتیف مرورگر (Web Push) + پیام در ربات تلگرام
# ══════════════════════════════════════════════════════════════════════
# ارسال در پس‌زمینه انجام می‌شود (درخواست HTTP معطل نمی‌ماند) و پنل ادمین پیشرفت را زنده می‌بیند.
_push_jobs = {}
_push_jobs_lock = threading.Lock()


def _resolve_push_targets(target: str, user_ids) -> list:
    """کاربران هدف بر اساس گزینه انتخابی. کاربران بلاک‌شده در حالت all/vip حذف می‌شوند."""
    now = now_ir()
    ids = set()
    for x in (user_ids or []):
        try: ids.add(int(x))
        except Exception: pass
    out = []
    for u in storage.get_all_users():
        uid = u.get("uid")
        if uid is None:
            continue
        if target == "specific":
            if int(uid) in ids:
                out.append(u)
            continue
        if u.get("is_blocked"):
            continue
        if target == "vip":
            try:
                if u.get("vip_expiry") and datetime.fromisoformat(u["vip_expiry"]) > now:
                    out.append(u)
            except Exception:
                pass
        else:
            out.append(u)
    return out


def _push_job_new(target: str, channels: dict) -> dict:
    job_id = hashlib.md5(f"{time.time()}{target}".encode()).hexdigest()[:10]
    job = {
        "id": job_id, "created_at": now_ir().isoformat(), "target": target, "done": False,
        "web": {"enabled": channels["web"], "total": 0, "sent": 0, "failed": 0, "done": not channels["web"], "note": ""},
        "telegram": {"enabled": channels["telegram"], "total": 0, "sent": 0, "failed": 0, "blocked": 0,
                     "done": not channels["telegram"], "note": ""},
    }
    with _push_jobs_lock:
        _push_jobs[job_id] = job
        while len(_push_jobs) > 20:
            _push_jobs.pop(next(iter(_push_jobs)))
    return job


def _push_job_bump(job: dict, ch: str, key: str, n: int = 1):
    with _push_jobs_lock:
        job[ch][key] = job[ch].get(key, 0) + n


def _push_job_finish(job: dict, ch: str):
    with _push_jobs_lock:
        job[ch]["done"] = True
        job["done"] = job["web"]["done"] and job["telegram"]["done"]


def _push_job_snapshot(job: dict) -> dict:
    with _push_jobs_lock:
        return json.loads(json.dumps(job))


def _run_web_push(job: dict, subs: list, payload: dict):
    try:
        for sub in subs:
            ok, _ = _send_push_to_subscription(
                {"endpoint": sub.get("endpoint"), "keys": sub.get("keys", {})}, payload)
            _push_job_bump(job, "web", "sent" if ok else "failed")
            time.sleep(0.02)
    except Exception as e:
        log.error(f"Web push job error: {e}")
        with _push_jobs_lock:
            job["web"]["note"] = str(e)[:80]
    finally:
        _push_job_finish(job, "web")
        log.info(f"📱 Web push done: {job['web']['sent']} sent / {job['web']['failed']} failed")


def _strip_html_tags(text: str) -> str:
    """حذف تگ‌های HTML از متن، برای نمایش تمیز در نوتیف مرورگر (که HTML را رندر نمی‌کند)."""
    if not text:
        return ""
    return re.sub(r"<[^>]+>", "", text).strip()


async def _run_telegram_push(job: dict, bot, users: list, text: str, kb, media: Optional[dict] = None):
    """ارسال پیام تلگرام به لیست کاربران. اگر media داده شود (dict با type/bytes/filename)
    به‌جای متن ساده، عکس/ویدیو/فایل همراه با کپشن ارسال می‌شود. برای سرعت و پایداری،
    بعد از اولین ارسال موفق، file_id تلگرام کش می‌شود و برای بقیه کاربران دوباره آپلود نمی‌شود."""
    send_fn = None
    field_name = None
    file_id_cache = None
    caption = None
    if media:
        field_name = media["type"]  # 'photo' | 'video' | 'document'
        send_fn = getattr(bot, {"photo": "send_photo", "video": "send_video", "document": "send_document"}[field_name])
        caption = text[:1024] if text else None

    try:
        for u in users:
            try:
                chat_id = int(u.get("uid"))
            except Exception:
                _push_job_bump(job, "telegram", "failed")
                continue
            attempts = 0
            while True:
                try:
                    if media:
                        media_arg = file_id_cache if file_id_cache else BytesIO(media["bytes"])
                        kwargs = {field_name: media_arg, "caption": caption, "parse_mode": ParseMode.HTML,
                                  "reply_markup": kb}
                        if field_name == "document" and not file_id_cache:
                            kwargs["filename"] = media.get("filename") or "file"
                        msg = await send_fn(chat_id=chat_id, **kwargs)
                        if not file_id_cache:
                            if field_name == "photo" and msg.photo:
                                file_id_cache = msg.photo[-1].file_id
                            else:
                                media_obj = getattr(msg, field_name, None)
                                if media_obj is not None:
                                    file_id_cache = media_obj.file_id
                    else:
                        await bot.send_message(chat_id=chat_id, text=text, parse_mode=ParseMode.HTML,
                                               reply_markup=kb, disable_web_page_preview=True)
                    _push_job_bump(job, "telegram", "sent")
                    break
                except RetryAfter as e:          # محدودیت نرخ تلگرام: صبر و تلاش مجدد
                    attempts += 1
                    if attempts > 2:
                        _push_job_bump(job, "telegram", "failed")
                        break
                    ra = getattr(e, "retry_after", 1)
                    ra = ra.total_seconds() if hasattr(ra, "total_seconds") else float(ra)
                    await asyncio.sleep(ra + 1)
                except Forbidden:                 # کاربر ربات را بلاک کرده
                    _push_job_bump(job, "telegram", "failed")
                    _push_job_bump(job, "telegram", "blocked")
                    break
                except Exception as e:
                    log.warning(f"Telegram push failed for {chat_id}: {str(e)[:80]}")
                    _push_job_bump(job, "telegram", "failed")
                    break
            await asyncio.sleep(0.05)             # ~۲۰ پیام در ثانیه، زیر سقف تلگرام
    except Exception as e:
        log.error(f"Telegram push job error: {e}")
        with _push_jobs_lock:
            job["telegram"]["note"] = str(e)[:80]
    finally:
        _push_job_finish(job, "telegram")
        log.info(f"✈️ Telegram push done: {job['telegram']['sent']} sent / {job['telegram']['failed']} failed")


async def _send_to_vip_channel(bot, text: str, button_text: Optional[str], media: Optional[dict] = None) -> dict:
    """ارسال یک اطلاعیه/رسانه به کانال VIP. برای پست تکی در کانال، جدا از حلقه‌ی کاربران انجام می‌شود."""
    vip_id_full = get_vip_channel_id_full()
    if not vip_id_full:
        return {"sent": False, "error": "VIP_CHANNEL_ID تنظیم نشده"}
    # دکمه‌ی web_app در کانال‌ها مجاز نیست؛ به‌جایش دکمه‌ی لینک عمیق ربات: با زدن آن ربات استارت می‌شود
    # و پیام /start همراه دکمه‌ی «داشبورد VIP» (مینی‌اپ) نمایش داده می‌شود. یوزرنیم ربات خودکار خوانده می‌شود.
    kb = None
    if button_text:
        try:
            uname = os.environ.get("BOT_USERNAME", "").strip().lstrip("@") or (await bot.get_me()).username
            if uname:
                kb = InlineKeyboardMarkup([[InlineKeyboardButton(button_text, url=f"https://t.me/{uname}?start=dashboard")]])
        except Exception as e:
            log.warning(f"Could not build channel button: {e}")
    last_err = ""
    for markup in ((kb, None) if kb else (None,)):
        try:
            if media:
                field_name = media["type"]
                send_fn = getattr(bot, {"photo": "send_photo", "video": "send_video", "document": "send_document"}[field_name])
                kwargs = {field_name: BytesIO(media["bytes"]), "caption": text[:1024] if text else None,
                          "parse_mode": ParseMode.HTML, "reply_markup": markup}
                if field_name == "document":
                    kwargs["filename"] = media.get("filename") or "file"
                await send_fn(chat_id=vip_id_full, **kwargs)
            else:
                await bot.send_message(chat_id=vip_id_full, text=text, parse_mode=ParseMode.HTML,
                                        reply_markup=markup, disable_web_page_preview=True)
            if markup is None and kb:
                return {"sent": True, "error": "پست شد ولی بدون دکمه (دکمه توسط تلگرام رد شد: " + last_err[:80] + ")"}
            return {"sent": True, "error": None}
        except Exception as e:
            last_err = str(e)
            log.error(f"Send to VIP channel failed (button={'yes' if markup else 'no'}): {e}")
            if not (markup is not None and "button" in last_err.lower()):
                break                                  # خطای غیرمرتبط با دکمه → تلاش دوباره فایده ندارد
    return {"sent": False, "error": last_err[:200]}


@flask_app.post("/api/admin/push/send")
@admin_required
def api_admin_send_push():
    """ارسال اعلان به کاربران از هر مسیر انتخابی: نوتیف مرورگر + پیام/رسانه در ربات تلگرام + پست در کانال VIP.
    multipart/form-data: title, body, icon, target, user_ids(JSON), with_link('1'/'0'), button_text,
    channels_web('1'/'0'), channels_telegram('1'/'0'), also_channel('1'/'0'),
    media_type('photo'|'video'|'document', اختیاری), media(فایل، اختیاری)"""
    form = request.form
    title = (form.get("title") or "").strip()[:100]
    body = (form.get("body") or "").strip()[:1000]
    icon = form.get("icon", "chart")
    target = form.get("target", "all")
    try:
        user_ids = json.loads(form.get("user_ids") or "[]")
    except Exception:
        user_ids = []
    with_link = (form.get("with_link") or "0") == "1"
    button_text = (form.get("button_text") or "").strip()[:64] or "🏆 داشبورد VIP"
    also_channel = (form.get("also_channel") or "0") == "1"
    channels = {
        "web": (form.get("channels_web") or "0") == "1",
        "telegram": (form.get("channels_telegram") or "0") == "1",
    }

    media = None
    media_type = (form.get("media_type") or "").strip().lower()
    up_file = request.files.get("media")
    if up_file and up_file.filename:
        if media_type not in ("photo", "video", "document"):
            return jsonify({"error": "نوع رسانه نامعتبر است"}), 400
        file_bytes = up_file.read()
        if not file_bytes:
            return jsonify({"error": "فایل رسانه خالی است"}), 400
        media = {"type": media_type, "bytes": file_bytes, "filename": up_file.filename}

    if not body:
        return jsonify({"error": "متن اعلان لازم است"}), 400
    if not (channels["web"] or channels["telegram"] or also_channel):
        return jsonify({"error": "حداقل یک روش ارسال را انتخاب کنید"}), 400
    if target not in ("all", "vip", "specific"):
        return jsonify({"error": "target نامعتبر"}), 400
    if target == "specific" and not user_ids:
        return jsonify({"error": "حداقل یک کاربر انتخاب کنید"}), 400

    targets = _resolve_push_targets(target, user_ids) if (channels["web"] or channels["telegram"]) else []
    if (channels["web"] or channels["telegram"]) and not targets:
        return jsonify({"error": "کاربری برای دریافت اعلان یافت نشد"}), 404
    uid_set = {int(u["uid"]) for u in targets}

    # متن تلگرام: قالب‌بندی HTML تلگرام (مثل <b>، <i>، <u>، <a>، <code>) همون‌طور که تایپ شده حفظ می‌شود.
    # اگه عنوان خالی باشه، فقط خودِ متن اعلان (کامل) ارسال می‌شود؛ در غیر این صورت عنوان به‌صورت بولد بالای متن اضافه می‌شود.
    text = f"🔔 <b>{title}</b>\n\n{body}" if title else body
    # برای نوتیف مرورگر که HTML را رندر نمی‌کند، تگ‌ها حذف می‌شوند تا متن خام و تمیز نمایش داده شود.
    web_title = _strip_html_tags(title) or "AZADI VIP"
    web_body = _strip_html_tags(body)
    kb = None
    if with_link and WEBAPP_URL:
        kb = InlineKeyboardMarkup([[InlineKeyboardButton(button_text, web_app=WebAppInfo(url=WEBAPP_URL))]])

    bot, loop = get_bot(timeout=5) if (channels["telegram"] or also_channel) else (None, None)

    job = _push_job_new(target, channels)

    # ── مسیر ۱: نوتیف مرورگر (فقط متن؛ رسانه در نوتیف مرورگر پشتیبانی نمی‌شود) ──
    if channels["web"]:
        if not (VAPID_PRIVATE_KEY and VAPID_PUBLIC_KEY):
            job["web"]["note"] = "کلیدهای VAPID تنظیم نشده‌اند"
            _push_job_finish(job, "web")
        else:
            subs = [s for s in storage.get_all_push_subscriptions("all") if s.get("uid") in uid_set]
            job["web"]["total"] = len(subs)
            if not subs:
                job["web"]["note"] = "هیچ‌کدام از این کاربران نوتیف مرورگر را فعال نکرده‌اند"
                _push_job_finish(job, "web")
            else:
                payload = {"title": web_title, "body": web_body, "icon": icon, "url": WEBAPP_URL,
                           "timestamp": int(time.time() * 1000)}
                threading.Thread(target=_run_web_push, args=(job, subs, payload), daemon=True).start()

    # ── مسیر ۲: پیام/رسانه در ربات تلگرام ──
    if channels["telegram"]:
        if not bot or not loop:
            job["telegram"]["note"] = "ربات هنوز آماده نیست"
            _push_job_finish(job, "telegram")
        else:
            job["telegram"]["total"] = len(targets)
            asyncio.run_coroutine_threadsafe(_run_telegram_push(job, bot, targets, text, kb, media), loop)

    # ── مسیر ۳: پست در کانال VIP (تکی، همزمان با درخواست) ──
    channel_result = None
    if also_channel:
        if not bot or not loop:
            channel_result = {"sent": False, "error": "ربات هنوز آماده نیست"}
        else:
            fut = asyncio.run_coroutine_threadsafe(_send_to_vip_channel(bot, text, (button_text if (with_link and WEBAPP_URL) else None), media), loop)
            try:
                channel_result = fut.result(timeout=30)
            except Exception as e:
                channel_result = {"sent": False, "error": str(e)[:120]}

    snap = _push_job_snapshot(job)
    if snap["web"]["total"] == 0 and snap["telegram"]["total"] == 0 and not (also_channel and channel_result and channel_result.get("sent")):
        notes = " | ".join(n for n in (snap["web"]["note"], snap["telegram"]["note"]) if n) or "ارسالی انجام نشد"
        if not also_channel:
            return jsonify({"error": notes}), 404

    log.info(f"🔔 Admin push started: job={job['id']} target={target} web={snap['web']['total']} tg={snap['telegram']['total']} channel={channel_result}")
    return jsonify({"job_id": job["id"], "job": snap, "recipients": len(targets), "channel": channel_result})


@flask_app.get("/api/admin/push/job/<job_id>")
@admin_required
def api_admin_push_job(job_id):
    with _push_jobs_lock:
        job = _push_jobs.get(job_id)
    if not job:
        return jsonify({"error": "کار ارسال یافت نشد"}), 404
    return jsonify(_push_job_snapshot(job))


@flask_app.get("/api/admin/users/list")
@admin_required
def api_admin_users_list():
    """لیست سبک کاربران برای انتخاب گیرنده‌ها (بدون فیلدهای حساس مثل توکن‌ها)"""
    now = now_ir()
    rows = []
    for u in storage.get_all_users():
        uid = u.get("uid")
        if uid is None:
            continue
        is_vip = False
        if u.get("vip_expiry"):
            try: is_vip = datetime.fromisoformat(u["vip_expiry"]) > now
            except Exception: pass
        rows.append({"uid": uid, "full_name": u.get("full_name") or "",
                     "username": u.get("username") or "", "is_vip": is_vip})
    rows.sort(key=lambda r: (not r["is_vip"], (r["full_name"] or r["username"] or "").lower()))
    return jsonify({"users": rows})


@flask_app.get("/api/admin/archive/views")
@admin_required
def api_admin_archive_views():
    """کاربرانی که بخش برآیند را دیده‌اند، به‌همراه آخرین زمان بازدید (جدیدترین اول)"""
    now = now_ir()
    users_by_uid = {u.get("uid"): u for u in storage.get_all_users() if u.get("uid") is not None}
    rows = []
    for v in storage.get_archive_views():
        uid = v.get("uid")
        u = users_by_uid.get(uid, {})
        is_vip = False
        if u.get("vip_expiry"):
            try: is_vip = datetime.fromisoformat(u["vip_expiry"]) > now
            except Exception: pass
        rows.append({
            "uid": uid,
            "full_name": u.get("full_name") or "",
            "username": u.get("username") or "",
            "is_vip": is_vip,
            "last_seen": v.get("last_seen"),
        })
    return jsonify({"users": rows})


# ══════════════════════════════════════════════════════════════════════
# PRESENCE — کاربران آنلاین (مینی‌اپ + مرورگر)
# ══════════════════════════════════════════════════════════════════════
# کلاینت هر ~۱۵ ثانیه (فقط وقتی صفحه دیده می‌شود) ping می‌زند؛ سرور هر کسی را که در ۳۵ ثانیه‌ی اخیر
# ping داشته «آنلاین» می‌داند. با بستن/مخفی‌شدن صفحه، کلاینت بلافاصله offline می‌فرستد.
# (برنامه تک‌پروسه است، پس نگهداری در حافظه کافی و بدون بار روی دیتابیس است.)
PRESENCE_TTL = 35
_presence = {}
_presence_lock = threading.Lock()


def _presence_platform() -> str:
    if request.headers.get("X-Browser-Token") or request.headers.get("Authorization", "").startswith("Bearer "):
        return "web"
    return "tg"


@flask_app.post("/api/presence/ping")
@auth_required
def api_presence_ping():
    u = g.current_user
    try:
        uid = int(u["uid"])
    except Exception:
        return jsonify({"ok": False}), 400
    data = request.get_json(silent=True) or {}
    plat = _presence_platform()
    now = time.time()
    with _presence_lock:
        ent = _presence.get(uid)
        if data.get("offline"):
            if ent:
                ent[plat] = 0
                if not (ent.get("tg") or ent.get("web")):
                    _presence.pop(uid, None)
        else:
            if not ent:
                ent = _presence[uid] = {"tg": 0, "web": 0}
            ent[plat] = now
            ent["name"] = (u.get("full_name") or "").strip()
            ent["username"] = u.get("username") or ""
            try:
                ent["is_vip"] = bool(u.get("vip_expiry") and datetime.fromisoformat(u["vip_expiry"]) > now_ir())
            except Exception:
                ent["is_vip"] = False
    return jsonify({"ok": True})


@flask_app.get("/api/admin/online")
@admin_required
def api_admin_online():
    now = time.time()
    rows = []
    n_tg = n_web = 0
    with _presence_lock:
        for uid, ent in list(_presence.items()):
            plats = [p for p in ("tg", "web") if ent.get(p) and now - ent[p] <= PRESENCE_TTL]
            if not plats:
                _presence.pop(uid, None)
                continue
            n_tg += 1 if "tg" in plats else 0
            n_web += 1 if "web" in plats else 0
            rows.append({"uid": uid, "name": ent.get("name") or "", "username": ent.get("username") or "",
                         "is_vip": bool(ent.get("is_vip")), "platforms": plats})
    rows.sort(key=lambda r: (not r["is_vip"], (r["name"] or r["username"] or "").lower(), r["uid"]))
    return jsonify({"count": len(rows), "telegram": n_tg, "web": n_web, "users": rows[:200]})


@flask_app.get("/api/admin/push/stats")
@admin_required
def api_admin_push_stats():
    """آمار اشتراک‌های push"""
    col = storage._ensure_push_subs_collection()
    
    if storage._is_memory:
        total = len(col)
    else:
        total = col.count_documents({})
    
    return jsonify({
        "total_subscriptions": total,
        "vapid_configured": bool(VAPID_PUBLIC_KEY and VAPID_PRIVATE_KEY),
    })

