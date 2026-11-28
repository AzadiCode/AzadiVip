# -*- coding: utf-8 -*-
# ═══ 20-api-core ═══
# اپ فلاسک، احراز هویت، API کاربر (ورود، اشتراک، پرداخت، آرشیو)



flask_app = Flask(__name__)

def get_current_user():
    """احراز هویت کاربر (از initData یا browser token)"""
    
    # ✅ اولویت ۱: بررسی browser token (از X-Browser-Token)
    browser_token = request.headers.get("X-Browser-Token", "")
    if browser_token:
        # پیدا کردن کاربر با این token
        if storage._is_memory:
            user = None
            for u in storage._users.values():
                if u.get("browser_token") == browser_token:
                    user = u
                    break
        else:
            user = storage._users.find_one({"browser_token": browser_token})
            if user:
                user = dict(user)
                user.pop("_id", None)
        
        if user and not user.get("is_blocked"):
            return user, None
        return None, (jsonify({"error": "Token نامعتبر یا منقضی شده"}), 401)
    
    # ✅ اولویت ۲: بررسی initData (از تلگرام)
    init_data = request.headers.get("X-Init-Data", "")
    if init_data:
        user = verify_telegram_init_data(init_data, BOT_TOKEN)
        if user:
            uid = user.get("id")
            if uid:
                db_user = storage.get_user(int(uid))
                if not db_user:
                    db_user = storage.ensure_user(
                        int(uid), user.get("username", ""), user.get("first_name", "")
                    )
                if not db_user.get("is_blocked"):
                    return db_user, None
        return None, (jsonify({"error": "initData نامعتبر است"}), 401)
    
    # ✅ اولویت ۳: بررسی Authorization header (fallback)
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header.replace("Bearer ", "")
        
        if storage._is_memory:
            user = None
            for u in storage._users.values():
                if u.get("browser_token") == token:
                    user = u
                    break
        else:
            user = storage._users.find_one({"browser_token": token})
            if user:
                user = dict(user)
                user.pop("_id", None)
        
        if user and not user.get("is_blocked"):
            return user, None
        return None, (jsonify({"error": "Token نامعتبر"}), 401)
    
    return None, (jsonify({"error": "احراز هویت نشده"}), 401)

def auth_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        user, err = get_current_user()
        if err: return err
        g.current_user = user
        return f(*args, **kwargs)
    return decorated

def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        user, err = get_current_user()
        if err: return err
        if not is_admin(user["uid"]):
            return jsonify({"error": "دسترسی ادمین لازم است"}), 403
        g.current_user = user
        return f(*args, **kwargs)
    return decorated

@flask_app.after_request
def add_cors(response):
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Methods"] = "GET,POST,PUT,PATCH,DELETE,OPTIONS"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type,X-Init-Data,X-Browser-Token"  # ✅ اضافه شد
    return response

@flask_app.route("/", defaults={"path": ""}, methods=["OPTIONS"])
@flask_app.route("/<path:path>", methods=["OPTIONS"])
def options_handler(path):
    return "", 204

# ── صفحه‌ی مینی‌اپ (همان سرویس، بدون آدرس جدا) ──
_APP_DIR = os.path.dirname(os.path.abspath(__file__))

@flask_app.get("/")
@flask_app.get("/miniapp")
def miniapp_index():
    return send_from_directory(_APP_DIR, "index.html")

@flask_app.get("/logo.png")
def miniapp_logo():
    if os.path.exists(os.path.join(_APP_DIR, "logo.png")):
        return send_from_directory(_APP_DIR, "logo.png")
    return "", 404

# ── User Endpoints ──
@flask_app.get("/api/me")
@auth_required
def api_me():
    u = share_prepare_user(g.current_user)
    now = now_ir()
    
    status = "inactive"
    time_left = None
    expiry_str = None
    
    if u.get("grace_until"):
        try:
            grace = datetime.fromisoformat(u["grace_until"])
            if grace > now:
                status = "grace"
                time_left = (grace - now).total_seconds()
                expiry_str = grace.isoformat()
        except: pass
    
    if status == "inactive" and u.get("vip_expiry"):
        try:
            exp = datetime.fromisoformat(u["vip_expiry"])
            if exp > now:
                status = "active"
                time_left = (exp - now).total_seconds()
                expiry_str = exp.isoformat()
            else:
                status = "expired"
        except: pass
    
    return jsonify({
        "uid": u["uid"],
        "username": u.get("username", ""),
        "full_name": u.get("full_name", ""),
        "status": status,
        "plan": u.get("vip_plan"),
        "expiry": expiry_str,
        "time_left_seconds": int(time_left) if time_left else None,
        "time_left_text": fmt_timedelta(time_left) if time_left else None,
        "vip_link": u.get("last_link"),
        "is_admin": is_admin(u["uid"]),
        **share_me_fields(u),
    })

@flask_app.post("/api/auth/login-uid")
def api_login_by_uid():
    """ورود با UID (برای دسترسی از مرورگر)"""
    data = request.get_json(force=True) or {}
    uid_str = (data.get("uid") or "").strip()
    
    if not uid_str:
        return jsonify({"error": "UID لازم است"}), 400
    
    try:
        uid = int(uid_str)
    except ValueError:
        return jsonify({"error": "UID باید عدد باشد"}), 400
    
    user = storage.get_user(uid)
    if not user:
        return jsonify({"error": "کاربر یافت نشد. اول در ربات /start بزنید"}), 404
    
    # تولید token موقت
    import secrets
    token = secrets.token_urlsafe(32)
    
    # ✅ ذخیره token در user (کلید صحیح)
    if storage._is_memory:
        storage._users[uid]["browser_token"] = token  # ← اصلاح شد
    else:
        storage._users.update_one(
            {"uid": uid},
            {"$set": {"browser_token": token}}
        )
    
    return jsonify({
        "token": token,
        "uid": uid,
        "username": user.get("username", ""),
        "full_name": user.get("full_name", ""),
    })


@flask_app.get("/api/me-by-token")
def api_me_by_token():
    """گرفتن اطلاعات کاربر با browser token"""
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        return jsonify({"error": "Token لازم است"}), 401
    
    token = auth_header.replace("Bearer ", "")
    
    # پیدا کردن کاربر با این token
    if storage._is_memory:
        user = None
        for u in storage._users.values():
            if u.get("browser_token") == token:
                user = u
                break
    else:
        user = storage._users.find_one({"browser_token": token})
        if user:
            user = dict(user)
            user.pop("_id", None)
    
    if not user:
        return jsonify({"error": "Token نامعتبر"}), 401
    
    
    # ساخت response مشابه /api/me
    now = now_ir()
    status = "inactive"
    time_left = None
    expiry_str = None
    
    if user.get("vip_expiry"):
        try:
            exp = datetime.fromisoformat(user["vip_expiry"])
            if exp > now:
                status = "active"
                time_left = (exp - now).total_seconds()
                expiry_str = exp.isoformat()
            else:
                status = "expired"
        except: pass
    
    is_admin = user.get("uid") in ADMIN_IDS
    
    return jsonify({
        "uid": user.get("uid"),
        "username": user.get("username", ""),
        "full_name": user.get("full_name", ""),
        "status": status,
        "plan": user.get("vip_plan"),
        "expiry": expiry_str,
        "time_left_seconds": int(time_left) if time_left else None,
        "vip_link": user.get("last_link"),
        "is_admin": is_admin,
    })

@flask_app.get("/api/plans")
@auth_required
def api_plans():
    _promo = promo_state_for(g.current_user)
    _promo_live = bool(_promo["code"])
    return jsonify({
        "plans": [
            {
                "id": "weekly",
                "name": "هفتگی",
                "days": PLAN_WEEKLY_DAYS,
                "price": PLAN_WEEKLY_USD,
                "features": ["دسترسی 7 روز اشتراک پرمیوم هوشمند", "قابلیت فعالسازی در هر زمان ", "عضویت آنی و لینک اختصاصی"]
            },
            {
                "id": "monthly",
                "name": "ماهانه",
                "days": PLAN_MONTHLY_DAYS,
                "price": PLAN_MONTHLY_USD,
                "features": ["دسترسی 30 روز اشتراک پرمیوم هوشمند", "تمام امکانات پرمیوم", "پشتیبانی اختصاصی"]
            }
        ],
        # کد تخفیف فقط وقتی جشنواره فعال و در بازه‌ی زمانی باشد برمی‌گردد
        "discount_code": _promo["code"] if _promo_live else None,
        "discount_percent": DISCOUNT_PERCENT if _promo_live else 0,
        "payment_info": PAYMENT_INFO,
        "sub_enabled": bool(share_store.get_config().get("sub_enabled")),
    })

@flask_app.post("/api/subscribe")
@auth_required
def api_subscribe():
    data = request.get_json(force=True) or {}
    plan = data.get("plan")
    
    if not share_store.get_config().get("sub_enabled"):
        return jsonify({"error": "فروش اشتراک فعلاً غیرفعال است"}), 403
    if plan not in ("weekly", "monthly"):
        return jsonify({"error": "پلن نامعتبر"}), 400
    
    # ✅ Cancel کردن همه payment های pending قبلی این کاربر
    existing_payments = storage.get_user_payments(g.current_user["uid"])
    for p in existing_payments:
        if p.get("status") == "pending":
            storage.cancel_payment(p["payment_id"])
    
    price = PLAN_WEEKLY_USD if plan == "weekly" else PLAN_MONTHLY_USD
    payment_id = storage.create_payment(g.current_user["uid"], plan, price)
    
    return jsonify({
        "payment_id": payment_id,
        "plan": plan,
        "amount": price,
    })

@flask_app.post("/api/apply-discount")
@auth_required
def api_apply_discount():
    data = request.get_json(force=True) or {}
    code = (data.get("code") or "").strip()
    uid = g.current_user["uid"]

    # کد جشنواره‌ی عمومی، یا کد مخفی (فقط برای کسانی که ادمین کد را به آن‌ها گفته)
    is_festival = bool(DISCOUNT_CODE) and code == DISCOUNT_CODE
    secret = None
    if not is_festival:
        if _code_attempts_blocked(uid):
            return jsonify({"error": "تعداد تلاش‌های ناموفق زیاد است؛ چند دقیقه بعد دوباره امتحان کنید"}), 429
        secret = match_secret_code(code)
        if not secret:
            _code_attempt_failed(uid)
            return jsonify({"error": "کد تخفیف نامعتبر یا غیرفعال"}), 400

    # ✅ کد جشنواره در طول جشنواره‌ی فعال برای همه‌ی کاربران معتبر است
    if is_festival:
        promo = promo_state_for(g.current_user)
        if not promo["active"]:
            return jsonify({"error": "کد تخفیف نامعتبر یا غیرفعال"}), 400
        if promo["seconds_left"] <= 0:
            return jsonify({"error": "زمان جشنواره به پایان رسیده است"}), 400

    payment_id = data.get("payment_id")
    if not payment_id:
        return jsonify({"error": "payment_id لازم است"}), 400

    payment = storage.get_payment(payment_id)
    if not payment or payment.get("status") != "pending":
        return jsonify({"error": "پرداخت یافت نشد"}), 404

    if payment["uid"] != uid:
        return jsonify({"error": "دسترسی ندارید"}), 403

    if is_festival:
        # ✅ کد جشنواره فقط برای پلن ماهانه
        if payment.get("plan") != PROMO_PLAN:
            return jsonify({"error": "این تخفیف فقط برای پلن ماهانه است"}), 400
    elif payment.get("plan") not in secret["plans"]:
        return jsonify({"error": "این کد برای این پلن قابل استفاده نیست"}), 400

    # تخفیف قبلی روی همین پرداخت (مثلاً کد جشنواره که خودکار زده شده): تا قبل از ثبت رسید می‌شود آن را
    # با کد دیگری «عوض» کرد (جایگزین می‌شود، جمع نمی‌شود)؛ بعد از ثبت رسید قفل است
    source = "festival" if is_festival else secret["key"]
    had_discount = bool(payment.get("discount_applied"))
    cur_source = (payment.get("discount_source") or "festival") if had_discount else None
    plan_base = PLAN_WEEKLY_USD if payment.get("plan") == "weekly" else PLAN_MONTHLY_USD
    base_price = plan_base if had_discount else payment["amount_usd"]

    def _pct(new: float) -> float:
        v = round((1 - new / base_price) * 100, 1) if base_price > 0 else 0
        return int(v) if v == int(v) else v

    if had_discount:
        if storage.is_receipt_submitted(payment):
            return jsonify({"error": "تخفیف قبلاً روی این پرداخت اعمال شده"}), 400
        if cur_source == source:      # همان کد دوباره زده شد؛ بدون تغییر موفق برگردان
            return jsonify({"new_price": payment["amount_usd"], "discount_percent": _pct(payment["amount_usd"])})

    extra = {"discount_source": source}
    unset = {}
    if is_festival:
        new_price = get_discounted_price(base_price)
        unset = {"secret_code": ""}     # اگر قبلاً کد مخفی بود، مصرفِ آن آزاد می‌شود
    else:
        # یک‌بار مصرف برای هر کاربر + سقف کل اختیاری
        if storage.count_code_uses(secret["key"], uid=uid, exclude_payment_id=payment_id) > 0:
            return jsonify({"error": "این کد قبلاً استفاده شده است"}), 400
        if secret["max_uses"] > 0 and storage.count_code_uses(secret["key"], exclude_payment_id=payment_id) >= secret["max_uses"]:
            return jsonify({"error": "ظرفیت استفاده از این کد تکمیل شده است"}), 400
        new_price = secret_code_price(base_price, secret)
        extra["secret_code"] = secret["key"]
    percent = _pct(new_price)

    # اعمال تخفیف به پرداخت — با گارد اتمی تا دو درخواست هم‌زمان نتوانند هم‌زمان روی یک پرداخت بنشینند
    if storage._is_memory:
        with storage._lock:
            p = storage._payments.get(payment_id)
            if (not p or p.get("status") != "pending" or bool(p.get("discount_applied")) != had_discount
                    or p.get("discount_source") != payment.get("discount_source")
                    or (had_discount and storage.is_receipt_submitted(p))):
                return jsonify({"error": "تخفیف قبلاً روی این پرداخت اعمال شده"}), 400
            p["amount_usd"] = new_price
            p["discount_applied"] = True
            p.update(extra)
            for k in unset: p.pop(k, None)
    else:
        flt = {"payment_id": payment_id, "status": "pending"}
        if had_discount:
            flt["discount_applied"] = True
            flt["discount_source"] = payment.get("discount_source")    # None ⇒ فیلد وجود ندارد (پرداخت قدیمی)
            flt["tx_id"] = {"$in": [None, ""]}                          # رسید هنوز ثبت نشده
        else:
            flt["discount_applied"] = {"$ne": True}
        upd = {"$set": {"amount_usd": new_price, "discount_applied": True, **extra}}
        if unset: upd["$unset"] = unset
        result = storage._payments.update_one(flt, upd)
        if result.modified_count == 0:
            return jsonify({"error": "تخفیف قبلاً روی این پرداخت اعمال شده"}), 400

    if secret:
        log.info(f"🎟️ کد تخفیف مخفی اعمال شد (uid={uid}, payment={payment_id})")

    return jsonify({
        "new_price": new_price,
        "discount_percent": percent,
    })

@flask_app.post("/api/payment/submit")
@auth_required
def api_submit_payment():
    data = request.get_json(force=True) or {}
    payment_id = data.get("payment_id")
    tx_id = (data.get("tx_id") or "").strip()
    
    if not payment_id:
        return jsonify({"error": "payment_id لازم است"}), 400
    if not tx_id:
        return jsonify({"error": "شناسه تراکنش / رسید لازم است"}), 400
    
    payment = storage.get_payment(payment_id)
    if not payment or payment.get("status") != "pending":
        return jsonify({"error": "پرداخت یافت نشد"}), 404
    
    if payment["uid"] != g.current_user["uid"]:
        return jsonify({"error": "دسترسی ندارید"}), 403
    
    if storage._is_memory:
        storage._payments[payment_id]["tx_id"] = tx_id
        storage._payments[payment_id]["submitted_at"] = now_ir().isoformat()
    else:
        storage._payments.update_one(
            {"payment_id": payment_id},
            {"$set": {"tx_id": tx_id, "submitted_at": now_ir().isoformat()}}
        )
    
    return jsonify({"message": "رسید ثبت شد، منتظر تایید باشید"})

@flask_app.get("/api/payment/status")
@auth_required
def api_payment_status():
    payment_id = request.args.get("payment_id")
    if not payment_id:
        return jsonify({"error": "payment_id لازم است"}), 400
    
    payment = storage.get_payment(payment_id)
    if not payment:
        return jsonify({"error": "پرداخت یافت نشد"}), 404
    
    if payment["uid"] != g.current_user["uid"] and not is_admin(g.current_user["uid"]):
        return jsonify({"error": "دسترسی ندارید"}), 403
    
    return jsonify(payment)

@flask_app.post("/api/activate")
@auth_required
def api_activate():
    """فعال‌سازی اشتراک (بعد از تایید ادمین)"""
    payments = storage.get_user_payments(g.current_user["uid"])
    approved = [p for p in payments if p.get("status") == "approved" and not p.get("activated")]
    
    if not approved:
        return jsonify({"error": "اشتراک آماده‌ای وجود ندارد"}), 404
    
    payment = approved[0]
    
    # 🔒 claim اتمی — جلوگیری از فعال‌سازی دوبل (دابل‌کلیک، دو تب، یا هم‌زمانی با ربات)
    claimed = storage.claim_payment_activation(payment["payment_id"])
    if not claimed:
        return jsonify({"error": "این اشتراک قبلاً فعال شده است"}), 409
    
    plan = claimed["plan"]
    days = PLAN_WEEKLY_DAYS if plan == "weekly" else PLAN_MONTHLY_DAYS
    
    new_expiry = storage.activate_vip(g.current_user["uid"], plan, days)
    # مسیر رسمی: اشتراکی
    _user_set(g.current_user["uid"], {"track": "sub"})
    
    # ✅ Generate VIP link
    vip_link = None
    bot, loop = get_bot(timeout=10)
    if bot and loop and new_expiry:
        try:
            future = asyncio.run_coroutine_threadsafe(
                generate_vip_link(bot, g.current_user["uid"], plan, new_expiry),
                loop
            )
            vip_link = future.result(timeout=15)
        except Exception as e:
            log.error(f"VIP link generation error: {e}")
    
    return jsonify({
        "message": "اشتراک فعال شد!",
        "expiry": new_expiry.isoformat() if new_expiry else None,
        "plan": plan,
        "days": days,
        "vip_link": vip_link,
    })

@flask_app.post("/api/vip-link")
@auth_required
def api_regenerate_vip_link():
    """Generate یا regenerate لینک VIP"""
    u = g.current_user
    now = now_ir()
    
    # Check if user has active subscription
    is_active = False
    expiry_dt = None
    
    if u.get("vip_expiry"):
        try:
            exp = datetime.fromisoformat(u["vip_expiry"])
            if exp > now:
                is_active = True
                expiry_dt = exp
        except: pass
    
    if not is_active:
        return jsonify({"error": "اشتراک فعال ندارید"}), 400
    
    bot, loop = get_bot(timeout=10)
    if not bot or not loop:
        return jsonify({"error": "Bot not ready"}), 503
    
    try:
        future = asyncio.run_coroutine_threadsafe(
            generate_vip_link(bot, u["uid"], u.get("vip_plan", "VIP"), expiry_dt),
            loop
        )
        vip_link = future.result(timeout=15)
        return jsonify({"vip_link": vip_link})
    except Exception as e:
        log.error(f"VIP link error: {e}")
        return jsonify({"error": str(e)}), 500

@flask_app.get("/api/archive/weeks")
@auth_required
def api_archive_weeks():
    return jsonify({"weeks": storage.get_archive_weeks()})

@flask_app.get("/api/archive/week/<week_start>")
@auth_required
def api_archive_week(week_start):
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", week_start):
        return jsonify({"error": "تاریخ هفته نامعتبر است"}), 400
    trades = storage.get_week_trades(week_start)
    return jsonify({"week_start": week_start, "trades": trades})

@flask_app.post("/api/archive/seen")
@auth_required
def api_archive_seen():
    try:
        uid = int(g.current_user["uid"])
    except Exception:
        return jsonify({"ok": False}), 400
    storage.record_archive_view(uid)
    return jsonify({"ok": True})

@flask_app.get("/api/my-payments")
@auth_required
def api_my_payments():
    payments = storage.get_user_payments(g.current_user["uid"])
    return jsonify({"payments": payments})

# ── Admin Endpoints ──
@flask_app.get("/api/promo")
@auth_required
def api_promo():
    return jsonify(promo_state_for(g.current_user))

