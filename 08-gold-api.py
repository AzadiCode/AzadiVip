# -*- coding: utf-8 -*-
# ═══ 08-gold-api ═══
# API مدیریتی (بخش ۱۸ مشخصات: ارتباط اجزا از طریق API امن).
#   • احراز هویت با ADMIN_API_TOKEN (Bearer)؛ بدون توکن، فقط /health فعال است.
#   • خروجی همیشه JSON: {"ok": true, "data": ...} یا {"ok": false, "error": ..., "key": ...}
#   • ویدئوهای حساب هرگز از طریق API در دسترس نیستند (فقط داخل ربات و برای ادمین مجاز).
#   • عملیات مالی/سیگنال همان سرویس‌های ربات را صدا می‌زنند؛ پس سابقه (audit) و قواعد یکسان است.

api = Flask("azadi-vip-api")
api.json.ensure_ascii = False

API_ACTOR = "api"
_auth_fails: dict = {}


# ══════════════════════════════════════════════════════════════════════
# ابزارها
# ══════════════════════════════════════════════════════════════════════
def _jsonable(o):
    if isinstance(o, Decimal):
        return float(q2(o))
    if isinstance(o, datetime):
        return iso(o)
    if isinstance(o, (set, tuple)):
        return [_jsonable(x) for x in o]
    if isinstance(o, dict):
        return {str(k): _jsonable(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_jsonable(x) for x in o]
    return o

def api_ok(data=None, status: int = 200):
    return jsonify(_jsonable({"ok": True, "data": data})), status

def api_err(message: str, status: int = 400, key: str = None):
    return jsonify({"ok": False, "error": message, "key": key}), status

def _too_many_failures(ip: str) -> bool:
    now = time.time()
    recent = [x for x in _auth_fails.get(ip, []) if now - x < 60]
    _auth_fails[ip] = recent
    return len(recent) >= 10

def _token_from_request() -> str:
    h = request.headers.get("Authorization", "")
    return h[7:].strip() if h.lower().startswith("bearer ") else request.headers.get("X-Admin-Token", "").strip()

def api_route(fn):
    """احراز هویت + محدودیت تلاش ناموفق + تبدیل خطاها به JSON."""
    @wraps(fn)
    def wrapper(*a, **kw):
        if not ADMIN_API_TOKEN:
            return api_err("API مدیریتی غیرفعال است (ADMIN_API_TOKEN تنظیم نشده).", 503, "api_disabled")
        ip = request.remote_addr or "?"
        if _too_many_failures(ip):
            return api_err("تعداد تلاش‌های ناموفق زیاد است؛ کمی بعد دوباره امتحان کنید.", 429, "rate_limited")
        if not hmac.compare_digest(_token_from_request().encode(), ADMIN_API_TOKEN.encode()):
            _auth_fails.setdefault(ip, []).append(time.time())
            return api_err("توکن نامعتبر است.", 401, "unauthorized")
        try:
            return fn(*a, **kw)
        except GoldError as e:
            return api_err(e.text, 400, e.key)
        except Exception:
            log.exception(f"خطای API در {fn.__name__}")
            return api_err("خطای داخلی سرور.", 500, "internal_error")
    return wrapper

def run_on_bot(coro, timeout: int = 60):
    """اجرای کوروتین روی حلقه‌ی ربات (برای اعلان‌ها)؛ اگر ربات آماده نباشد None."""
    if bot_instance is None or bot_loop is None or not bot_ready_event.is_set():
        coro.close()
        return None
    return asyncio.run_coroutine_threadsafe(coro, bot_loop).result(timeout)

def _json_body() -> dict:
    return request.get_json(silent=True) or {}

def _day_arg(day: str) -> str:
    if not is_valid_day(day):
        raise GoldError("a_bad_day")
    return day

def _num(body: dict, key: str, label: str) -> Decimal:
    n = norm_number(str(body.get(key, "")))
    if n is None:
        raise GoldError("err_signal_format", detail=f"«{label}» معتبر نیست")
    return n

def _signal_from_json(b: dict) -> dict:
    direction = str(b.get("direction", "")).upper()
    if direction not in ("BUY", "SELL"):
        raise GoldError("err_signal_format", detail="جهت باید BUY یا SELL باشد")
    if b.get("entry") is not None:
        lo = hi = _num(b, "entry", "ورود")
    else:
        lo, hi = sorted((_num(b, "entry_low", "ورود"), _num(b, "entry_high", "ورود")))
    tps = [norm_number(str(x)) for x in (b.get("tps") or [])]
    if not tps or any(x is None for x in tps):
        raise GoldError("err_signal_format", detail="حداقل یک هدف معتبر لازم است")
    data = {"direction": direction, "entry_low": lo, "entry_high": hi, "sl": _num(b, "sl", "حد ضرر"), "tps": tps}
    if b.get("valid_min"):
        data["valid_min"] = int(_num(b, "valid_min", "اعتبار"))
    if b.get("notes"):
        data["notes"] = str(b["notes"])
    return data

def _limit(default: int = 50, cap: int = 200) -> int:
    try:
        return max(1, min(int(request.args.get("limit", default)), cap))
    except (TypeError, ValueError):
        return default


# ══════════════════════════════════════════════════════════════════════
# مسیرها
# ══════════════════════════════════════════════════════════════════════
@api.get("/")
@api.get("/health")
def api_health():
    return jsonify({"ok": True, "product": PRODUCT_NAME, "storage": "memory" if storage.is_memory else "mongodb",
                    "bot_ready": bot_ready_event.is_set()})

@api.errorhandler(404)
def _nf(e):
    return api_err("مسیر پیدا نشد.", 404, "not_found")

@api.errorhandler(405)
def _na(e):
    return api_err("روش درخواست مجاز نیست.", 405, "method_not_allowed")


# ── داشبورد و اعضا ─────────────────────────────────────────────────────
@api.get("/api/dashboard")
@api_route
def api_dashboard():
    return api_ok(dashboard())

@api.get("/api/users")
@api_route
def api_users():
    status = request.args.get("status") or None
    limit = _limit()
    res = members_list(status, limit)
    return api_ok({"total": res["total"], "users": [public_user(u) for u in res["rows"]]})

@api.get("/api/users/<int:uid>")
@api_route
def api_user(uid: int):
    return api_ok(user_history(uid))


# ── سیگنال‌ها ──────────────────────────────────────────────────────────
@api.get("/api/signals")
@api_route
def api_signals():
    day = _day_arg(request.args.get("day") or trading_day())
    return api_ok([{**s, "participants": storage.participations.count({"signal_id": s["sid"], "status": "active"})}
                   for s in signals_of_day(day)])

@api.post("/api/signals")
@api_route
def api_signal_create():
    b = _json_body()
    data = parse_signal_text(b["text"]) if b.get("text") else _signal_from_json(b)
    return api_ok(create_signal(API_ACTOR, data), 201)

@api.get("/api/signals/<sid>")
@api_route
def api_signal(sid: str):
    return api_ok(signal_scorecard(sid))

@api.post("/api/signals/<sid>/publish")
@api_route
def api_signal_publish(sid: str):
    run_on_bot(refresh_price(sid))                       # قیمت لحظه‌ی انتشار
    sig = publish_signal(sid, API_ACTOR)
    res = run_on_bot(publish_to_channel(bot_instance, sig))
    ok, detail = res if res is not None else (False, "ربات آماده نیست")
    return api_ok({"signal": sig, "channel_ok": ok, "detail": detail})

@api.post("/api/signals/<sid>/revise")
@api_route
def api_signal_revise(sid: str):
    text = _json_body().get("text", "")
    sig, uids = revise_signal(sid, API_ACTOR, text)
    run_on_bot(notify_revision(bot_instance, sig, uids))
    return api_ok({"signal": sig, "notified": len(uids)})

@api.post("/api/signals/<sid>/close")
@api_route
def api_signal_close(sid: str):
    b = _json_body()
    res = close_signal(sid, b.get("exit_price"), b.get("reason") or "manual", API_ACTOR,
                       correction=bool(b.get("correction")))
    run_on_bot(notify_results(bot_instance, res))
    return api_ok({"signal": res["signal"], "participations": len(res["participations"])})

@api.post("/api/signals/<sid>/cancel")
@api_route
def api_signal_cancel(sid: str):
    sig, uids = cancel_signal(sid, API_ACTOR, _json_body().get("reason") or "—")
    run_on_bot(notify_cancel(bot_instance, sig, uids))
    return api_ok({"signal": sig, "voided": len(uids)})


# ── روز، تسویه، صورت‌حساب ──────────────────────────────────────────────
@api.get("/api/days")
@api_route
def api_days():
    return api_ok({"today": trading_day(), "unsettled": pending_days()})

@api.get("/api/days/<day>")
@api_route
def api_day(day: str):
    return api_ok(day_summary(_day_arg(day)))

@api.post("/api/days/<day>/close")
@api_route
def api_day_close(day: str):
    closed = close_open_signals(_day_arg(day), _json_body().get("exit_price"), API_ACTOR)
    for c in closed:
        run_on_bot(notify_results(bot_instance, c))
    return api_ok({"closed": len(closed)})

@api.post("/api/days/<day>/settle")
@api_route
def api_day_settle(day: str):
    res = settle_day(_day_arg(day), API_ACTOR)
    run_on_bot(notify_settlement(bot_instance, res["invoices"]))
    return api_ok({"day": day, "invoices": len(res["invoices"]), "fees": res["fees"]})

@api.get("/api/invoices")
@api_route
def api_invoices():
    status = request.args.get("status")
    if status in ("Pending", "Paid", "Overdue", "Suspended"):
        return api_ok(storage.invoices.find({"status": status}, sort=("day", -1), limit=200))
    return api_ok(open_invoices())

@api.post("/api/invoices/<invoice_id>/paid")
@api_route
def api_invoice_paid(invoice_id: str):
    inv = mark_paid(invoice_id, API_ACTOR, _json_body().get("note", ""))
    run_on_bot(safe_send(bot_instance, inv["uid"], t("invoice_paid_dm", invoice_id=inv["invoice_id"])))
    return api_ok(inv)

@api.get("/api/report")
@api_route
def api_report():
    start, end = request.args.get("start"), request.args.get("end")
    if not (start and end):
        start, end = recent_range(7)
    return api_ok(period_report(start, end))

@api.get("/api/export/<day>.csv")
@api_route
def api_export(day: str):
    text, _ = day_csv(day)
    return Response("\ufeff" + text, mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename=azadi-vip-{day}.csv"})


# ── سیستم ──────────────────────────────────────────────────────────────
@api.get("/api/ledger/verify")
@api_route
def api_ledger():
    return api_ok(verify_ledger())

@api.get("/api/settings")
@api_route
def api_settings_get():
    return api_ok({"values": cfg(), "schema": {k: {"type": v[0], "default": v[1], "description": v[2]}
                                               for k, v in SETTINGS_SCHEMA.items()}})

@api.post("/api/settings")
@api_route
def api_settings_set():
    b = _json_body()
    if "key" not in b or "value" not in b:
        raise GoldError("err_setting_value", detail="key و value لازم است")
    return api_ok({b["key"]: set_setting(str(b["key"]), b["value"], API_ACTOR)})

@api.get("/api/audit")
@api_route
def api_audit():
    return api_ok(recent_audit(_limit()))


def run_api():
    """اجرای سرور API؛ waitress در صورت نصب، وگرنه سرور داخلی Flask."""
    log.info(f"API روی {API_HOST}:{API_PORT} فعال شد" + ("" if ADMIN_API_TOKEN else " (فقط /health؛ ADMIN_API_TOKEN تنظیم نشده)"))
    try:
        from waitress import serve
    except ImportError:
        api.run(host=API_HOST, port=API_PORT, threaded=True, use_reloader=False)
    else:
        serve(api, host=API_HOST, port=API_PORT, threads=4, ident="azadi-vip")
