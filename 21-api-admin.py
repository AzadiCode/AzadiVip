# -*- coding: utf-8 -*-
# ═══ 21-api-admin ═══
# پنل ادمین: جشنواره، کد مخفی، آمار، پرداخت‌ها، اعلان‌ها، آرشیو معاملات

@flask_app.post("/api/admin/promo")
@admin_required
def api_admin_promo():
    data = request.get_json(force=True) or {}
    if "active" not in data:
        return jsonify({"error": "active لازم است"}), 400
    storage.set_promo(bool(data["active"]))
    log.info(f"🎁 جشنواره {'فعال' if data['active'] else 'غیرفعال'} شد (admin={g.current_user.get('uid')})")
    return jsonify(promo_state_for(g.current_user))

def _secret_code_admin_view() -> dict:
    cfg = storage.get_secret_code_cfg()
    return {
        "code": cfg["code"], "active": cfg["active"], "type": cfg["type"], "value": cfg["value"],
        "max_uses": cfg["max_uses"], "plans": cfg["plans"],
        "used": storage.count_code_uses(cfg["code"].upper()) if cfg["code"] else 0,
    }

@flask_app.get("/api/admin/secret-code")
@admin_required
def api_admin_secret_code_get():
    return jsonify(_secret_code_admin_view())

@flask_app.post("/api/admin/secret-code")
@admin_required
def api_admin_secret_code_set():
    """تنظیم کد تخفیف مخفی از پنل ادمین (هر فیلد اختیاری است)"""
    data = request.get_json(force=True) or {}
    fields = {}
    if "code" in data:
        c = str(data.get("code") or "").strip()
        if c and (len(c) < 4 or len(c) > 40 or re.search(r"\s", c)):
            return jsonify({"error": "کد باید ۴ تا ۴۰ کاراکتر و بدون فاصله باشد"}), 400
        fields["code"] = c
    if "type" in data:
        t = str(data.get("type")).lower()
        if t not in ("percent", "fixed"):
            return jsonify({"error": "نوع تخفیف نامعتبر"}), 400
        fields["type"] = t
    if "value" in data:
        try: fields["value"] = float(data.get("value"))
        except Exception: return jsonify({"error": "مقدار تخفیف نامعتبر"}), 400
    if "max_uses" in data:
        try: fields["max_uses"] = max(0, int(data.get("max_uses") or 0))
        except Exception: return jsonify({"error": "سقف استفاده نامعتبر"}), 400
    if "active" in data:
        fields["active"] = bool(data.get("active"))

    merged = {**storage.get_secret_code_cfg(), **fields}
    if merged["type"] == "percent" and not (0 < merged["value"] <= 100):
        return jsonify({"error": "درصد تخفیف باید بین ۱ تا ۱۰۰ باشد"}), 400
    if merged["type"] == "fixed" and merged["value"] <= 0:
        return jsonify({"error": "مبلغ تخفیف باید بیشتر از صفر باشد"}), 400
    if merged["active"] and not merged["code"]:
        return jsonify({"error": "برای فعال‌سازی ابتدا کد را وارد کنید"}), 400

    storage.set_secret_code_cfg(fields)
    log.info(f"🎟️ تنظیمات کد مخفی تغییر کرد (admin={g.current_user.get('uid')}, فیلدها={sorted(fields)})")
    return jsonify(_secret_code_admin_view())

@flask_app.get("/api/admin/stats")
@admin_required
def api_admin_stats():
    return jsonify(storage.get_stats())

@flask_app.get("/api/admin/users")
@admin_required
def api_admin_users():
    return jsonify({"users": storage.get_all_users()})

@flask_app.get("/api/admin/active-subscribers")
@admin_required
def api_admin_active_subscribers():
    """کاربران با اشتراک فعال + زمان باقی‌مانده (برای لیست ریز پنل ادمین)"""
    now = now_ir()
    rows = []
    for u in storage.get_all_users():
        if not u.get("vip_expiry") or u.get("track") == "free":
            continue
        try:
            exp = datetime.fromisoformat(u["vip_expiry"])
            if exp.tzinfo is None and now.tzinfo is not None:
                exp = exp.replace(tzinfo=now.tzinfo)
        except Exception:
            continue
        left = (exp - now).total_seconds()
        if left <= 0:
            continue
        rows.append({
            "uid": u.get("uid"),
            "full_name": u.get("full_name") or "",
            "username": u.get("username") or "",
            "plan": u.get("vip_plan"),
            "seconds_left": int(left),
        })
    rows.sort(key=lambda r: r["seconds_left"])  # نزدیک‌ترین انقضا بالاتر
    return jsonify({"users": rows})

@flask_app.get("/api/admin/payments")
@admin_required
def api_admin_payments():
    # ✅ فقط پرداخت‌هایی که کاربر رسید فرستاده؛ درخواست‌های بدون رسید (مثلاً فقط کد تخفیف زده) نمایش داده نمی‌شوند
    payments = [p for p in storage.get_all_pending_payments() if storage.is_receipt_submitted(p)]
    payments.sort(key=lambda p: p.get("submitted_at") or "")
    enriched = []
    for p in payments:
        user = storage.get_user(p["uid"])
        enriched.append({**p, "user_name": user.get("full_name", "—") if user else "—"})
    return jsonify({"payments": enriched})

@flask_app.post("/api/admin/payments/<payment_id>/approve")
@admin_required
def api_admin_approve(payment_id):
    _p = storage.get_payment(payment_id)
    if not _p or not storage.is_receipt_submitted(_p):
        return jsonify({"error": "کاربر هنوز رسید ارسال نکرده است"}), 400
    if storage.approve_payment(payment_id):
        payment = storage.get_payment(payment_id)
        
        # ✅ Send notification to user
        bot, loop = get_bot(timeout=10)
        if payment and bot and loop:
            plan_names = {"weekly": "هفتگی", "monthly": "ماهانه"}
            plan_name = plan_names.get(payment.get("plan"), "VIP")
            
            async def notify():
                try:
                    kb = InlineKeyboardMarkup([
                        [InlineKeyboardButton("🚀 فعال‌سازی اشتراک", callback_data="activate:subscription")],
                        [InlineKeyboardButton("🌐 پنل کاربری", web_app=WebAppInfo(url=WEBAPP_URL))]
                    ])
                    await bot.send_message(
                        chat_id=payment["uid"],
                        parse_mode=ParseMode.HTML,
                        text=f"🎉 <b>پرداخت شما تایید شد!</b>\n\n"
                             f"اشتراک <b>{plan_name}</b> شما آماده فعال‌سازی است.\n\n"
                             f"💰 مبلغ: <b>{payment['amount_usd']}$</b>\n\n"
                             f"👇 برای فعال‌سازی و دریافت لینک VIP:",
                        reply_markup=kb
                    )
                except Exception as e:
                    log.error(f"Notify user error: {e}")
            
            asyncio.run_coroutine_threadsafe(notify(), loop)
        
        return jsonify({"message": "پرداخت تایید شد"})
    return jsonify({"error": "خطا در تایید"}), 400

# ══════════════════════════════════════════════════════════════════════
# Internal Notifications (WebApp Push)
# ══════════════════════════════════════════════════════════════════════
@flask_app.get("/api/notifications/check")
@auth_required
def api_check_notifications():
    """چک اعلان‌های جدید (polling وب‌اپ و Service Worker).
    تصمیم‌گیری کاملاً سمت سرور است: هر اعلان برای هر کاربر حداکثر NOTIF_MAX_ALERTS بار برمی‌گردد
    و اگر اعلان تازه‌ای نباشد لیست خالی است (پارامتر last_check فقط برای سازگاری با کلاینت قدیمی است)."""
    uid = g.current_user["uid"]

    # بررسی VIP بودن
    is_vip = False
    if g.current_user.get("vip_expiry"):
        try:
            exp = datetime.fromisoformat(g.current_user["vip_expiry"])
            if exp > now_ir():
                is_vip = True
        except: pass

    recent = storage.get_recent_notifications(uid, is_vip, NOTIF_MAX_AGE_MIN)
    notifications = storage.claim_notification_alerts(uid, recent, NOTIF_MAX_ALERTS, NOTIF_MIN_GAP_SEC) if recent else []

    return jsonify({
        "notifications": notifications,
        "count": len(notifications),
        "server_time": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    })


@flask_app.post("/api/admin/notifications/create")
@admin_required
def api_admin_create_notification():
    """ساخت اعلان داخلی برای کاربران"""
    data = request.get_json(force=True) or {}
    title = (data.get("title") or "").strip()
    body = (data.get("body") or "").strip()
    icon = data.get("icon", "chart")
    target = data.get("target", "all")
    user_ids = data.get("user_ids", [])
    
    if not title or not body:
        return jsonify({"error": "عنوان و متن لازم است"}), 400
    
    if target not in ("all", "vip", "specific"):
        return jsonify({"error": "target نامعتبر"}), 400
    
    if target == "specific" and not user_ids:
        return jsonify({"error": "حداقل یک کاربر انتخاب کنید"}), 400
    
    # شمارش کاربران تحت تاثیر
    all_users = storage.get_all_users()
    affected = 0
    now = now_ir()
    
    if target == "all":
        affected = len(all_users)
    elif target == "vip":
        for u in all_users:
            if u.get("vip_expiry"):
                try:
                    exp = datetime.fromisoformat(u["vip_expiry"])
                    if exp > now:
                        affected += 1
                except: pass
    elif target == "specific":
        affected = len(user_ids)
    
    if affected == 0:
        return jsonify({"error": "هیچ کاربری برای دریافت اعلان یافت نشد"}), 404
    
    # ایجاد اعلان
    notif_id = storage.create_notification(
        title=title,
        body=body,
        icon=icon,
        target=target,
        user_ids=user_ids if target == "specific" else [],
    )
    
    log.info(f"🔔 Internal notification created: {notif_id} for {affected} users")
    
    return jsonify({
        "message": f"✅ اعلان برای {affected} کاربر ارسال شد",
        "notif_id": notif_id,
        "affected": affected,
        "total": affected,
    })

@flask_app.post("/api/admin/push")
@admin_required
def api_admin_push_notification():
    """ارسال Push Notification از طریق Telegram Bot"""
    data = request.get_json(force=True) or {}
    title = (data.get("title") or "").strip()
    body = (data.get("body") or "").strip()
    target = data.get("target", "all")
    user_ids = data.get("user_ids", [])
    with_link = data.get("with_link", False)
    
    if not title or not body:
        return jsonify({"error": "عنوان و متن لازم است"}), 400
    
    bot, loop = get_bot(timeout=10)
    if not bot or not loop:
        return jsonify({"error": "ربات آماده نیست. لطفاً چند ثانیه صبر کنید"}), 503
    
    # Get target users
    all_users = storage.get_all_users()
    target_users = []
    now = now_ir()
    
    if target == "all":
        target_users = all_users
    elif target == "vip":
        for u in all_users:
            if u.get("vip_expiry"):
                try:
                    exp = datetime.fromisoformat(u["vip_expiry"])
                    if exp > now:
                        target_users.append(u)
                except: pass
    elif target == "specific":
        if not user_ids:
            return jsonify({"error": "حداقل یک کاربر انتخاب کنید"}), 400
        for u in all_users:
            if u.get("uid") in user_ids:
                target_users.append(u)
    else:
        return jsonify({"error": "target نامعتبر"}), 400
    
    if not target_users:
        return jsonify({"error": "کاربری یافت نشد"}), 404
    
    message_text = (
        f"🔔 <b>{title}</b>\n\n"
        f"{body}"
    )
    
    kb = None
    if with_link and WEBAPP_URL:
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("🌐 باز کردن پنل", web_app=WebAppInfo(url=WEBAPP_URL))]
        ])
    
    sent = 0
    failed = 0
    failed_users = []
    
    async def send_all():
        nonlocal sent, failed
        for u in target_users:
            uid = u.get("uid")
            try:
                await bot.send_message(
                    chat_id=uid,
                    text=message_text,
                    parse_mode=ParseMode.HTML,
                    reply_markup=kb,
                    disable_web_page_preview=True,
                )
                sent += 1
                await asyncio.sleep(0.05)
            except Forbidden:
                failed += 1
                failed_users.append({"uid": uid, "reason": "blocked"})
                log.warning(f"User {uid} blocked the bot")
            except Exception as e:
                failed += 1
                failed_users.append({"uid": uid, "reason": str(e)[:50]})
                log.error(f"Push failed for {uid}: {e}")
    
    future = asyncio.run_coroutine_threadsafe(send_all(), loop)
    try:
        future.result(timeout=180)
    except Exception as e:
        log.error(f"Push timeout: {e}")
        return jsonify({"error": f"Timeout: {str(e)}"}), 500
    
    target_names = {
        "all": "همه کاربران",
        "vip": "کاربران VIP",
        "specific": "کاربران انتخاب شده"
    }
    
    log.info(f"🔔 Push: {sent} sent, {failed} failed, target={target_names[target]}")
    
    return jsonify({
        "message": f"📱 {sent} اعلان ارسال شد",
        "sent": sent,
        "failed": failed,
        "total": len(target_users),
        "failed_users": failed_users[:10],
    })


@flask_app.post("/api/admin/broadcast")
@admin_required
def api_admin_broadcast():
    """ارسال پیام همگانی"""
    data = request.get_json(force=True) or {}
    text = (data.get("text") or "").strip()
    target = data.get("target", "all")
    user_ids = data.get("user_ids", [])
    
    if not text:
        return jsonify({"error": "متن پیام لازم است"}), 400
    
    bot, loop = get_bot(timeout=10)
    if not bot or not loop:
        return jsonify({"error": "ربات آماده نیست. لطفاً چند ثانیه صبر کنید"}), 503
    
    all_users = storage.get_all_users()
    target_users = []
    
    if target == "all":
        target_users = all_users
    elif target == "vip":
        now = now_ir()
        for u in all_users:
            if u.get("vip_expiry"):
                try:
                    exp = datetime.fromisoformat(u["vip_expiry"])
                    if exp > now:
                        target_users.append(u)
                except: pass
    elif target == "specific":
        if not user_ids:
            return jsonify({"error": "حداقل یک کاربر انتخاب کنید"}), 400
        for u in all_users:
            if u.get("uid") in user_ids:
                target_users.append(u)
    else:
        return jsonify({"error": "target نامعتبر"}), 400
    
    if not target_users:
        return jsonify({"error": "هیچ کاربری برای ارسال یافت نشد"}), 404
    
    sent = 0
    failed = 0
    
    async def send_all():
        nonlocal sent, failed
        for u in target_users:
            uid = u.get("uid")
            try:
                await bot.send_message(
                    chat_id=uid,
                    text=text,
                    parse_mode=ParseMode.HTML
                )
                sent += 1
                await asyncio.sleep(0.05)
            except Exception as e:
                log.error(f"Broadcast failed for {uid}: {e}")
                failed += 1
    
    future = asyncio.run_coroutine_threadsafe(send_all(), loop)
    try:
        future.result(timeout=120)
    except Exception as e:
        log.error(f"Broadcast timeout: {e}")
        return jsonify({"error": f"Timeout: {str(e)}"}), 500
    
    log.info(f"📢 Broadcast: {sent} sent, {failed} failed, target={target}")
    
    return jsonify({
        "message": f"ارسال انجام شد: {sent} موفق، {failed} ناموفق",
        "sent": sent,
        "failed": failed,
        "total": len(target_users),
    })


@flask_app.post("/api/admin/users/<int:uid>/message")
@admin_required
def api_admin_send_to_user(uid):
    """ارسال پیام به کاربر خاص"""
    data = request.get_json(force=True) or {}
    text = (data.get("text") or "").strip()
    
    if not text:
        return jsonify({"error": "متن پیام لازم است"}), 400
    
    bot, loop = get_bot(timeout=10)
    if not bot or not loop:
        return jsonify({"error": "ربات آماده نیست. لطفاً چند ثانیه صبر کنید"}), 503
    
    async def send():
        await bot.send_message(
            chat_id=uid,
            text=text,
            parse_mode=ParseMode.HTML
        )
    
    try:
        future = asyncio.run_coroutine_threadsafe(send(), loop)
        future.result(timeout=10)
        log.info(f"📨 Message sent to user {uid}")
        return jsonify({"message": "پیام ارسال شد"})
    except Exception as e:
        log.error(f"Send message failed: {e}")
        return jsonify({"error": str(e)}), 500

@flask_app.post("/api/admin/payments/<payment_id>/reject")
@admin_required
def api_admin_reject(payment_id):
    _p = storage.get_payment(payment_id)
    if not _p or not storage.is_receipt_submitted(_p):
        return jsonify({"error": "کاربر هنوز رسید ارسال نکرده است"}), 400
    if storage.reject_payment(payment_id):
        return jsonify({"message": "پرداخت رد شد"})
    return jsonify({"error": "خطا"}), 400

def _validate_trade_images(data: dict):
    for img_key in ("before_image", "after_image"):
        img = data.get(img_key)
        if img and len(img) > 2_800_000:  # ~2 مگابایت هر تصویر (بعد از فشرده‌سازی سمت کلاینت)
            return f"حجم تصویر «{'قبل' if img_key == 'before_image' else 'بعد'}» بیش از حد مجاز است"
    return None

@flask_app.post("/api/admin/archive/trade")
@admin_required
def api_admin_create_trade():
    data = request.get_json(force=True) or {}
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", str(data.get("week_start") or "")):
        return jsonify({"error": "تاریخ هفته نامعتبر است"}), 400
    try:
        day = int(data.get("day"))
    except (TypeError, ValueError):
        return jsonify({"error": "روز نامعتبر است"}), 400
    if day not in range(5):
        return jsonify({"error": "روز باید یکی از روزهای معاملاتی (دوشنبه تا جمعه) باشد"}), 400
    img_err = _validate_trade_images(data)
    if img_err:
        return jsonify({"error": img_err}), 400
    trade_id = storage.create_trade(data)
    return jsonify({"message": "معامله ثبت شد", "id": trade_id})

@flask_app.put("/api/admin/archive/trade/<trade_id>")
@admin_required
def api_admin_update_trade(trade_id):
    data = request.get_json(force=True) or {}
    if "day" in data:
        try:
            if int(data["day"]) not in range(5):
                return jsonify({"error": "روز نامعتبر است"}), 400
        except (TypeError, ValueError):
            return jsonify({"error": "روز نامعتبر است"}), 400
    img_err = _validate_trade_images(data)
    if img_err:
        return jsonify({"error": img_err}), 400
    if storage.update_trade(trade_id, data):
        return jsonify({"message": "معامله ویرایش شد"})
    return jsonify({"error": "معامله یافت نشد"}), 404

@flask_app.delete("/api/admin/archive/trade/<trade_id>")
@admin_required
def api_admin_delete_trade(trade_id):
    if storage.delete_trade(trade_id):
        return jsonify({"message": "معامله حذف شد"})
    return jsonify({"error": "معامله یافت نشد"}), 404


