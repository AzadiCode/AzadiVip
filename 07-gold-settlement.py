# -*- coding: utf-8 -*-
# ═══ 07-gold-settlement ═══
# عملکرد روزانه (NET DAILY)، تسویه و صورت‌حساب، کنترل استثنا، داشبورد و نگهداری.

_settle_lock = threading.RLock()


# ══════════════════════════════════════════════════════════════════════
# عملکرد روزانه
# ══════════════════════════════════════════════════════════════════════
def pending_days() -> list:
    """روزهایی که مشارکت فعالِ تسویه‌نشده دارند، از قدیم به جدید."""
    rows = storage.participations.find({"status": "active", "settle_status": "open"})
    return sorted({p["day"] for p in rows})

def default_day() -> str:
    """روز هدف پیش‌فرض دستورهای پایان روز: قدیمی‌ترین روز تسویه‌نشده، وگرنه امروز."""
    days = pending_days()
    return days[0] if days else trading_day()

def _group_by_user(parts: list) -> dict:
    out = {}
    for p in sorted(parts, key=lambda x: x["seq"]):
        out.setdefault(p["uid"], []).append(p)
    return out

def user_day_result(plist: list) -> dict:
    """نتیجه‌ی خالص یک کاربر در یک روز؛ نرخ = نرخ ثبت‌شده در مشارکت‌ها (در یک روز یکسان است)."""
    done = [D(p["result"]["net"]) for p in plist if p.get("result")]
    nd = net_daily(done)
    pct = plist[-1]["fee_pct"]
    return {**nd, "pending": len(plist) - len(done), "lot": plist[-1].get("base_lot", plist[-1]["lot"]), "pct": pct,
            "fee": fee_for(nd["net"], pct)}

def day_summary(day: str) -> dict:
    sigs = signals_of_day(day)
    parts = storage.participations.find({"day": day, "status": "active"})
    users = []
    for uid, plist in _group_by_user(parts).items():
        users.append({"uid": uid, **user_day_result(plist)})
    book = storage.daily_books.get({"day": day})
    return {
        "day": day, "signals": len([s for s in sigs if s["status"] != "cancelled"]),
        "open_signals": len([s for s in sigs if s["status"] == "published"]),
        "participations": len(parts), "users": users,
        "positive": q2(sum((u["positive"] for u in users), Decimal(0))),
        "negative": q2(sum((u["negative"] for u in users), Decimal(0))),
        "net": q2(sum((u["net"] for u in users), Decimal(0))),
        "fees": q2(sum((u["fee"] for u in users), Decimal(0))),
        "book": "closed" if book and book.get("status") == "closed" else "open",
    }

def user_day_report(uid: int, day: str) -> Optional[dict]:
    parts = storage.participations.find({"uid": uid, "day": day, "status": "active"}, sort=("seq", 1))
    if not parts:
        return None
    r = user_day_result(parts)
    inv = storage.invoices.get({"uid": uid, "day": day})
    return {**r, "day": day, "invoice": inv, "settled": bool(inv)}


# ══════════════════════════════════════════════════════════════════════
# تسویه و صورت‌حساب (بخش ۱۳)
# ══════════════════════════════════════════════════════════════════════
def settle_day(day: str, actor: int) -> dict:
    """
    تسویه‌ی روزانه: همه‌ی نتایج هر کاربر خالص می‌شود، کارمزد از خالص مثبت محاسبه و صورت‌حساب صادر می‌شود.
    ایمن در برابر اجرای دوباره (صورت‌حساب هر (کاربر، روز) یکتاست) و دفتر روز در پایان بسته می‌شود.
    """
    with _settle_lock:
        if _book_closed(day):
            raise GoldError("err_bad_state", detail="دفتر این روز قبلاً بسته شده است")
        open_n = storage.signals.count({"day": day, "status": "published"})
        if open_n:
            raise GoldError("err_open_signals", count=open_n)
        parts = storage.participations.find({"day": day, "status": "active"})
        if not parts:
            raise GoldError("err_nothing_to_settle")
        s = cfg()
        created, total_fees = [], Decimal(0)
        for uid, plist in _group_by_user(parts).items():
            r = user_day_result(plist)
            if r["pending"]:
                raise GoldError("err_bad_state", detail=f"نتیجه {r['pending']} مشارکت کاربر {uid} ثبت نشده")
            fee = r["fee"]
            total_fees += fee
            inv_id = f"INV-{day.replace('-', '')}-{uid}"
            inv = {
                "invoice_id": inv_id, "uid": uid, "day": day, "count": r["count"],
                "positive": float(r["positive"]), "negative": float(r["negative"]), "net": float(r["net"]),
                "lot": r["lot"], "fee_pct": r["pct"], "amount": float(fee),
                "status": "Pending" if fee > 0 else "Paid", "no_fee": fee <= 0,
                "created_at": now_iso(),
                "due_at": iso(utcnow() + timedelta(hours=s["due_hours"])) if fee > 0 else None,
                "paid_at": None if fee > 0 else now_iso(), "paid_by": None, "paid_note": "",
                "claimed_at": None, "overdue_notified": False,
            }
            try:
                storage.invoices.insert(inv)
                created.append(inv)
            except DuplicateError:
                pass                                   # اجرای مجدد پس از وقفه؛ قبلاً صادر شده
            accrue_referral(inv)                       # سهم معرف (اگر عضو معرف دارد)؛ تکراری‌بودن بی‌اثر است
            for p in plist:
                storage.participations.update({"pid": p["pid"]}, set={"settle_status": "settled", "invoice_id": inv_id})
        storage.daily_books.upsert({"day": day}, {"status": "closed", "closed_at": now_iso(), "closed_by": actor,
                                                  "fees": float(total_fees), "invoices": len(created)})
        audit(actor, "day.settle", day, {"invoices": len(created), "fees": float(total_fees)})
        return {"day": day, "invoices": created, "fees": q2(total_fees)}

def get_invoice(invoice_id: str) -> Optional[dict]:
    return storage.invoices.get({"invoice_id": invoice_id})

def user_invoices(uid: int, limit: int = 10) -> list:
    return storage.invoices.find({"uid": uid}, sort=("day", -1), limit=limit)

def open_invoices() -> list:
    return storage.invoices.find({"status": {"$in": ["Pending", "Overdue"]}}, sort=("day", 1))

def mark_paid(invoice_id: str, actor: int, note: str = "") -> dict:
    inv = storage.invoices.find_and_update(
        {"invoice_id": invoice_id, "status": {"$in": ["Pending", "Overdue"]}},
        set={"status": "Paid", "paid_at": now_iso(), "paid_by": actor, "paid_note": note})
    if not inv:
        raise GoldError("err_invoice_unknown")
    audit(actor, "invoice.paid", invoice_id, {"amount": inv["amount"], "note": note})
    release_referral(invoice_id)                       # سهم معرف از «در انتظار» به «قابل برداشت»
    return inv

def claim_payment(invoice_id: str, uid: int) -> str:
    """'ok' | 'duplicate' | 'unknown' — کاربر پرداخت را اعلام می‌کند؛ تأیید نهایی با ادمین است."""
    inv = storage.invoices.get({"invoice_id": invoice_id, "uid": uid})
    if not inv or inv["status"] not in ("Pending", "Overdue"):
        return "unknown"
    if inv.get("claimed_at"):
        return "duplicate"
    storage.invoices.update({"invoice_id": invoice_id}, set={"claimed_at": now_iso()})
    return "ok"

def refresh_overdue() -> list:
    """Pending های سررسیدگذشته را Overdue می‌کند (سوابق حذف نمی‌شوند)."""
    changed = []
    for inv in storage.invoices.find({"status": "Pending", "due_at": {"$lt": now_iso()}}):
        row = storage.invoices.find_and_update({"invoice_id": inv["invoice_id"], "status": "Pending"},
                                               set={"status": "Overdue"})
        if row:
            changed.append(row)
            audit("system", "invoice.overdue", row["invoice_id"])
    return changed


# ══════════════════════════════════════════════════════════════════════
# کنترل استثنا و تخلفات (بخش ۱۴)
# ══════════════════════════════════════════════════════════════════════
EXC_ACTIONS = ("approve", "reject", "need_evidence", "warn", "restrict", "suspend")

def open_exception(uid: int, kind: str, text: str, signal_id: str = None, evidence: list = None) -> dict:
    if kind not in EXC_KIND_FA:
        raise GoldError("err_generic")
    s = cfg()
    if signal_id:
        sig = get_signal(signal_id)
        if not sig or not sig.get("published_at"):
            raise GoldError("exc_signal_unknown")
        if now_iso() > iso(parse_iso(sig["published_at"]) + timedelta(hours=s["exception_claim_hours"])):
            raise GoldError("exc_too_late", hours=s["exception_claim_hours"])
    now = utcnow()
    doc = {"eid": new_id("E"), "uid": uid, "kind": kind, "text": text, "signal_id": signal_id,
           "evidence": evidence or [], "status": "open", "created_at": iso(now),
           "deadline": iso(now + timedelta(hours=s["exception_review_hours"])),
           "decision": None, "history": [{"at": iso(now), "by": uid, "action": "opened"}]}
    storage.exceptions.insert(doc)
    audit(uid, "exception.open", doc["eid"], {"kind": kind, "signal": signal_id})
    return doc

def add_evidence(eid: str, file_id: str, media: str):
    storage.exceptions.update({"eid": eid}, push={"evidence": {"file_id": file_id, "type": media, "at": now_iso()}})

def decide_exception(eid: str, actor: int, action: str, note: str = "") -> dict:
    if action not in EXC_ACTIONS:
        raise GoldError("err_generic")
    ex = storage.exceptions.get({"eid": eid})
    if not ex:
        raise GoldError("err_exception_unknown")
    uid = ex["uid"]
    status = {"approve": "approved", "need_evidence": "evidence_requested"}.get(action, "rejected")
    voided = False
    if action == "approve" and ex.get("signal_id"):
        p = storage.participations.get({"uid": uid, "signal_id": ex["signal_id"]})
        sig = get_signal(ex["signal_id"])
        if p and p["settle_status"] == "open" and sig and not _book_closed(sig["day"]):
            storage.participations.update({"pid": p["pid"]}, set={"status": "void", "settle_status": "void"})
            voided = True
    if action == "warn":
        warn_user(uid, actor, note or ex["text"][:80])
    elif action == "restrict":
        restrict_user(uid, actor, True, note or "—")
    elif action == "suspend":
        suspend_user(uid, actor, note or "—")
    storage.exceptions.update({"eid": eid}, set={"status": status, "decision": {"action": action, "note": note,
                                                 "by": actor, "at": now_iso(), "voided": voided}},
                              push={"history": {"at": now_iso(), "by": actor, "action": action, "note": note}})
    audit(actor, f"exception.{action}", eid, {"uid": uid, "voided_participation": voided})
    return storage.exceptions.get({"eid": eid})

def open_exceptions() -> list:
    return storage.exceptions.find({"status": {"$in": ["open", "evidence_requested"]}}, sort=("created_at", 1))

def pending_validations() -> list:
    return storage.validations.find({"status": "submitted"}, sort=("submitted_at", 1))

def pending_requests() -> list:
    return storage.requests.find({"status": "pending"}, sort=("created_at", 1))


# ══════════════════════════════════════════════════════════════════════
# داشبورد و نگهداری
# ══════════════════════════════════════════════════════════════════════
def dashboard() -> dict:
    day = trading_day()
    inv_p = storage.invoices.find({"status": "Pending"})
    inv_o = storage.invoices.find({"status": "Overdue"})
    count = lambda v: storage.users.count({"validation": v})
    return {
        "day": day, "active": count("approved"), "pending": count("pending"), "resubmit": count("resubmit"),
        "suspended": count("suspended"), "rejected": count("rejected"),
        "open_signals": len(active_signals()),
        "today_parts": storage.participations.count({"day": day, "status": "active"}),
        "unsettled_days": len(pending_days()),
        "inv_pending": len(inv_p), "inv_pending_sum": q2(sum((D(i["amount"]) for i in inv_p), Decimal(0))),
        "inv_overdue": len(inv_o), "inv_overdue_sum": q2(sum((D(i["amount"]) for i in inv_o), Decimal(0))),
        "requests": storage.requests.count({"status": "pending"}),
        "exceptions": len(open_exceptions()),
    }

def purge_old_videos() -> int:
    """سیاست نگهداری ویدئو: شناسه فایل پس از video_keep_days از بررسی حذف می‌شود (رکورد و نتیجه می‌ماند)."""
    limit = iso(utcnow() - timedelta(days=cfg()["video_keep_days"]))
    n = 0
    for v in storage.validations.find({"status": {"$in": ["approved", "rejected"]}, "file_id": {"$ne": None}}):
        if (v.get("reviewed_at") or "9") < limit:
            storage.validations.update({"vid": v["vid"]}, set={"file_id": None, "purged_at": now_iso()})
            n += 1
    if n:
        audit("system", "video.purge", "validations", {"count": n})
    return n

def recent_audit(limit: int = 15) -> list:
    return storage.audit.find({}, sort=("at", -1), limit=limit)
