# -*- coding: utf-8 -*-
# ═══ 23-api-share ═══
# API سیستم «سهم از سود»: کاربر (عضویت، تنظیمات، علامت‌زدن، صورتحساب، اعتبارسنجی، کارت شریک)
# و ادمین (سیگنال، حساب‌ها، صورتحساب‌ها، صف ویدیو، رفرال، گزارش ماهانه) + کارنامه‌ی عمومی

def _share_guard(fn):
    """ShareError → پاسخ ۴۰۰ با پیام فارسی"""
    @wraps(fn)
    def inner(*a, **kw):
        try:
            return fn(*a, **kw)
        except ShareError as e:
            return jsonify({"error": str(e)}), 400
        except Exception as e:
            log.exception(f"share api error: {e}")
            return jsonify({"error": "خطای داخلی سرور"}), 500
    return inner


# ── کاربر ──────────────────────────────────────────────────────────────
@flask_app.get("/api/share/state")
@auth_required
@_share_guard
def api_share_state():
    return jsonify(share_state_for_user(g.current_user["uid"]))


@flask_app.post("/api/share/join")
@auth_required
@_share_guard
def api_share_join():
    d = request.get_json(force=True) or {}
    uid = g.current_user["uid"]
    share_join(uid, d.get("tier"), d.get("period"), d.get("login", ""))
    bot_fire(lambda b: share_send_vip_link(b, uid))
    return jsonify(share_state_for_user(uid))


@flask_app.post("/api/share/settings")
@auth_required
@_share_guard
def api_share_settings():
    d = request.get_json(force=True) or {}
    uid = g.current_user["uid"]
    share_change_settings(uid, {k: d[k] for k in ("tier", "period", "login") if k in d})
    return jsonify(share_state_for_user(uid))


@flask_app.post("/api/share/leave")
@auth_required
@_share_guard
def api_share_leave():
    uid = g.current_user["uid"]
    share_leave(uid)
    return jsonify(share_state_for_user(uid))


@flask_app.post("/api/share/mark")
@auth_required
@_share_guard
def api_share_mark():
    d = request.get_json(force=True) or {}
    uid = g.current_user["uid"]
    share_set_mark(uid, str(d.get("signal_id") or ""), bool(d.get("taken")))
    return jsonify({"ok": True, "signals": share_user_signal_rows(uid)})


@flask_app.post("/api/share/invoice/<iid>/submit")
@auth_required
@_share_guard
def api_share_invoice_submit(iid):
    d = request.get_json(force=True) or {}
    uid = g.current_user["uid"]
    inv = share_invoice_submit(uid, iid, d.get("tx_id"))
    u = g.current_user
    for admin in ADMIN_IDS:
        bot_fire(lambda b, a=admin: _safe_send(
            b, a, f"💳 پرداخت سهم ثبت شد\n👤 {_html.escape(_tg_name(u))} (<code>{uid}</code>)\n"
                  f"💰 {inv['amount']}$\n<code>{_html.escape(inv['tx_id'])}</code>"))
    return jsonify(share_state_for_user(uid))


@flask_app.get("/api/share/vip-link")
@auth_required
@_share_guard
def api_share_vip_link():
    uid = g.current_user["uid"]
    acc = share_store.get_account(uid)
    if not acc or acc.get("status") != "active":
        raise ShareError("حساب سهم فعال ندارید")
    bot_fire(lambda b: share_send_vip_link(b, uid))
    return jsonify({"ok": True})


# ── ادمین: تنظیمات ─────────────────────────────────────────────────────
@flask_app.get("/api/admin/share/config")
@admin_required
@_share_guard
def api_admin_share_config_get():
    return jsonify(share_store.get_config())


@flask_app.post("/api/admin/share/config")
@admin_required
@_share_guard
def api_admin_share_config_set():
    d = request.get_json(force=True) or {}
    cfg = share_store.set_config(d)
    log.info(f"⚙️ share config updated by {g.current_user.get('uid')}: {list(d.keys())}")
    return jsonify(cfg)


@flask_app.get("/api/admin/share/overview")
@admin_required
@_share_guard
def api_admin_share_overview():
    return jsonify(share_admin_overview())


# ── ادمین: سیگنال‌ها ───────────────────────────────────────────────────
@flask_app.get("/api/admin/share/signals")
@admin_required
@_share_guard
def api_admin_share_signals():
    out = []
    for s in share_store.list_signals(limit=60):
        ms = share_store.list_marks_for_signal(s["id"])
        out.append({**s, "taken_count": len([m for m in ms if m.get("taken")]),
                    "skipped_count": len([m for m in ms if not m.get("taken")])})
    return jsonify({"signals": out})


@flask_app.post("/api/admin/share/signal")
@admin_required
@_share_guard
def api_admin_share_signal_create():
    d = request.get_json(force=True) or {}
    sig = share_signal_create(d)
    sent = bot_fire(lambda b: share_broadcast_signal(b, sig["id"]))
    return jsonify({"signal": sig, "broadcast": sent})


@flask_app.put("/api/admin/share/signal/<sid>")
@admin_required
@_share_guard
def api_admin_share_signal_update(sid):
    return jsonify({"signal": share_signal_update(sid, request.get_json(force=True) or {})})


@flask_app.post("/api/admin/share/signal/<sid>/close")
@admin_required
@_share_guard
def api_admin_share_signal_close(sid):
    d = request.get_json(force=True) or {}
    sig = share_signal_close(sid, d.get("result"), d.get("price"))
    # (ب) کارت نتیجه در کانال VIP + (ج) سود/زیان شخصی هر کاربر
    bot_fire(lambda b: share_close_notify(b, sid))
    return jsonify({"signal": sig})


@flask_app.post("/api/admin/share/signal/<sid>/void")
@admin_required
@_share_guard
def api_admin_share_signal_void(sid):
    sig = share_signal_void(sid)
    bot_fire(lambda b: share_broadcast_void(b, sid))
    return jsonify({"signal": sig})


# ── ادمین: صورتحساب‌ها و حساب‌ها ──────────────────────────────────────
@flask_app.get("/api/admin/share/invoices")
@admin_required
@_share_guard
def api_admin_share_invoices():
    return jsonify({"invoices": share_invoices_admin(request.args.get("status", ""))})


@flask_app.post("/api/admin/share/invoice/<iid>/<action>")
@admin_required
@_share_guard
def api_admin_share_invoice_action(iid, action):
    d = request.get_json(silent=True) or {}
    res = share_invoice_resolve(iid, action, str(d.get("note") or ""))
    uid = res["invoice"]["uid"]
    if res["restored"]:
        bot_fire(lambda b: share_dispatch_events(b, [{"kind": "restored", "uid": uid}]))
        bot_fire(lambda b: share_send_vip_link(b, uid))
    elif action == "reject":
        bot_fire(lambda b: share_dispatch_events(b, [{"kind": "invoice", "uid": uid, "invoice": res["invoice"]}]))
    return jsonify(res)


@flask_app.post("/api/admin/share/account/<int:uid>/<action>")
@admin_required
@_share_guard
def api_admin_share_account_action(uid, action):
    if action not in ("suspend", "resume"):
        raise ShareError("عملیات نامعتبر")
    acc = share_admin_set_suspend(uid, action == "suspend")
    if action == "suspend":
        bot_fire(lambda b: _kick_from_vip(b, uid))
    else:
        bot_fire(lambda b: share_dispatch_events(b, [{"kind": "restored", "uid": uid}]))
    return jsonify({"account": acc})


@flask_app.post("/api/admin/share/settle-now")
@admin_required
@_share_guard
def api_admin_share_settle_now():
    events = []
    settle_all(events)
    share_invoice_tick(events)
    bot_fire(lambda b: share_dispatch_events(b, events))
    return jsonify({"events": len(events)})


# ══════════════════════════════════════════════════════════════════════
# API فاز ۲ (اعتبارسنجی) و فاز ۳ (رفرال / کارنامه‌ی عمومی)
# ══════════════════════════════════════════════════════════════════════
@flask_app.get("/api/share/verify")
@auth_required
@_share_guard
def api_share_verify_state():
    """کد تصادفی امروز + وضعیت ویدیو + امتیاز اعتبار کاربر."""
    return jsonify(trust_state_for_user(g.current_user["uid"]))


@flask_app.post("/api/share/partner-card")
@auth_required
@_share_guard
def api_share_partner_card():
    """کارت شریک (رفرال) در پیوی ربات برای کاربر ارسال می‌شود."""
    uid = g.current_user["uid"]
    ok = bot_fire(lambda b: share_send_partner_card(b, uid))
    return jsonify({"ok": bool(ok)})


# ── ادمین: صف اعتبارسنجی ویدیوها ─────────────────────────────────────
@flask_app.get("/api/admin/share/verify")
@admin_required
@_share_guard
def api_admin_share_verify_queue():
    return jsonify({"queue": trust_admin_queue()})


@flask_app.post("/api/admin/share/verify/<vid>/send")
@admin_required
@_share_guard
def api_admin_share_verify_send(vid):
    """ویدیو برای بررسی بصری در پیوی همین ادمین ارسال می‌شود."""
    ok = trust_send_video_to_admin(vid, g.current_user["uid"])
    return jsonify({"ok": bool(ok)})


@flask_app.post("/api/admin/share/verify/<vid>/<decision>")
@admin_required
@_share_guard
def api_admin_share_verify_decide(vid, decision):
    if decision not in ("approve", "reject", "suspicious"):
        raise ShareError("تصمیم نامعتبر است")
    events = []
    v = trust_review(vid, decision, events)
    bot_fire(lambda b: share_dispatch_events(b, events))
    return jsonify({"verification": v})


# ── ادمین: درخواست‌های تغییر شماره‌ی حساب ─────────────────────────────
@flask_app.get("/api/admin/share/login-requests")
@admin_required
@_share_guard
def api_admin_share_login_requests():
    out = []
    for r in share_store.list_login_requests({"status": "pending"}, limit=50):
        u = storage.get_user(r["uid"]) or {}
        out.append({**r, "name": _tg_name(u), "username": u.get("username", "")})
    return jsonify({"requests": out})


@flask_app.post("/api/admin/share/login-request/<rid>/<action>")
@admin_required
@_share_guard
def api_admin_share_login_resolve(rid, action):
    if action not in ("approve", "reject"):
        raise ShareError("عملیات نامعتبر است")
    r = share_login_request_resolve(rid, action)
    events = [{"kind": "login_changed" if action == "approve" else "login_rejected",
               "uid": r["uid"], "login": r.get("requested_login") or ""}]
    bot_fire(lambda b: share_dispatch_events(b, events))
    return jsonify({"request": r})


# ── ادمین: رفرال‌ها و گزارش ماهانه ────────────────────────────────────
@flask_app.get("/api/admin/share/referrals")
@admin_required
@_share_guard
def api_admin_share_referrals():
    return jsonify({"referrals": referral_admin_list()})


@flask_app.post("/api/admin/share/report")
@admin_required
@_share_guard
def api_admin_share_report_now():
    """ارسال دستی گزارش ماهانه‌ی شفاف (ماه قبل) برای کانال عمومی + ادمین‌ها."""
    cfg = share_store.get_config()
    prev = month_key((_today_ir() - _td(days=1)).replace(day=1))
    rec = month_record(prev)
    text = monthly_report_text(rec)

    def _send(b):
        return _admin_send_report(b, text)
    ok = bot_fire(_send)
    mark_report_sent(prev)
    return jsonify({"sent": bool(ok), "month": prev, "record": {k: rec[k] for k in
                   ("signals", "wins", "losses", "be", "win_rate", "pips", "r_total", "pnl_per_lot")}})


async def _admin_send_report(bot, text: str):
    sent = False
    try:
        if FORCE_JOIN_CHANNEL:
            await bot.send_message(chat_id=FORCE_JOIN_CHANNEL, text=text,
                                   parse_mode=ParseMode.HTML, disable_web_page_preview=True)
            sent = True
    except Exception as e:
        log.warning(f"report to public channel: {e}")
    for admin in ADMIN_IDS:
        try:
            await bot.send_message(chat_id=admin, text=text, parse_mode=ParseMode.HTML)
            sent = True
        except Exception:
            pass
    return sent


# ── کارنامه‌ی عمومی با ضررها (بدون احراز هویت) ────────────────────────
@flask_app.get("/api/public/record")
def api_public_record():
    return jsonify(public_record(limit=30))
