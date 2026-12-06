# -*- coding: utf-8 -*-
# ═══ 06-gold-signals ═══
# موتور سیگنال: ساخت/انتشار/اصلاح نسخه‌دار، ثبت مشارکت با یک کلیک (idempotent)،
# دفترکل زنجیره‌ای (hash chain) و بستن سیگنال با نتیجه‌ی مرجع.

_ledger_lock = threading.RLock()

_DIRS = {"buy": "BUY", "long": "BUY", "خرید": "BUY", "sell": "SELL", "short": "SELL", "فروش": "SELL"}
_KEYS = {
    "entry": "entry", "ورود": "entry",
    "sl": "sl", "stop": "sl", "حدضرر": "sl", "حد ضرر": "sl",
    "tp": "tp", "tps": "tp", "target": "tp", "targets": "tp", "هدف": "tp", "اهداف": "tp",
    "valid": "valid", "اعتبار": "valid",
    "note": "note", "notes": "note", "توضیح": "note", "توضیحات": "note",
    "dir": "dir", "direction": "dir", "جهت": "dir",
    "symbol": "symbol", "sym": "symbol", "نماد": "symbol",
}


# ══════════════════════════════════════════════════════════════════════
# نماد (طلا / بیت‌کوین): همه‌چیز یکی است؛ فقط پیپ، قرارداد و حجم عضو فرق می‌کند
# ══════════════════════════════════════════════════════════════════════
def sym_of(x) -> str:
    """نماد یک سیگنال/اسنپ‌شات/متن؛ پیش‌فرض XAUUSD (سیگنال‌های قدیمی نماد ندارند)."""
    return (x.get("symbol") if isinstance(x, dict) else x) or "XAUUSD"

def is_btc(x) -> bool:
    return sym_of(x) == "BTCUSD"

def pip_for(x) -> Decimal:
    """اندازه‌ی پیپ نماد (تنظیمات pip_size برای طلا، btc_pip_size برای بیت‌کوین)."""
    key, default = ("btc_pip_size", "1") if is_btc(x) else ("pip_size", "0.1")
    pip = D(cfg().get(key) or default)
    return pip if pip > 0 else D(default)

def member_lot_for(sig: dict, base_lot) -> float:
    """
    حجم این عضو برای این سیگنال. طلا: همان لات ثابت عضو.
    بیت‌کوین (با btc_auto_lot روشن): طوری که ضرر رسیدن به حد ضرر ≈ ضرر یک سیگنال طلا با همان لات عضو
    و حد ضرر مبنا (btc_ref_gold_stop). مثال: لات طلا 0.02 و حد ضرر مبنا 10$ ⇒ ریسک 20$؛ حد ضرر 500$ در BTC ⇒ حجم 0.04.
    """
    if not is_btc(sig):
        return float(base_lot)
    s = cfg()
    if not s.get("btc_auto_lot", True):
        return float(base_lot)
    return float(btc_equivalent_lot(
        base_lot, sig["entry"], sig["sl"], gold_contract=s["contract_size"], gold_stop_usd=s["btc_ref_gold_stop"],
        btc_contract=s["btc_contract_size"], step=s["btc_lot_step"], lot_min=s["btc_lot_min"], lot_max=s["btc_lot_max"]))

def contract_for(sig: dict):
    s = cfg()
    return s["btc_contract_size"] if is_btc(sig) else s["contract_size"]

def cost_per_lot_for(sig: dict):
    s = cfg()
    return s["btc_ref_cost_per_lot"] if is_btc(sig) else s["ref_cost_per_lot"]


# ══════════════════════════════════════════════════════════════════════
# پارس سیگنال از متن ادمین
# ══════════════════════════════════════════════════════════════════════
def _nums_of(text: str) -> list:
    return [D(x) for x in re.findall(r"\d+(?:\.\d+)?", (text or "").translate(_FA_DIGITS))]


def parse_signal_text(text: str, partial: bool = False) -> dict:
    """
    قالب ساده (فقط سه خط اجباری):      قالب‌های دیگر هم پذیرفته می‌شود:
        buy 2650.5                        buy  /  entry: 2650-2652  /  tp1: 2655 + tp2: 2660
        sl 2645                           valid 90  یا  valid 1.5h   |   note توضیح
        tp 2655 2660
    خط اول اختیاری: btc (بیت‌کوین) یا xau (طلا؛ اگر ننویسید همین حساب می‌شود).
    """
    out = {}
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        w0 = line.split(None, 1)
        sym0 = symbol_from_text(w0[0]) if w0 and ":" not in w0[0] and "：" not in w0[0] else None
        if sym0:                                          # خط نماد: «btc» یا «xau» (یا «btc buy 97000» در یک خط)
            out["symbol"] = sym0
            if len(w0) == 1:
                continue
            line = w0[1].strip()
        if line.lower() in _DIRS:
            out["direction"] = _DIRS[line.lower()]
            continue
        head = line.split(None, 1)
        if head[0].lower() in _DIRS and ":" not in line and "：" not in line:      # «buy 2650.5» در یک خط
            out["direction"] = _DIRS[head[0].lower()]
            nums = _nums_of(head[1])
            if not 1 <= len(nums) <= 2:
                raise GoldError("err_signal_format", detail="ورود: یک قیمت یا یک محدوده")
            out["entry_low"], out["entry_high"] = min(nums), max(nums)
            continue
        m = re.match(r"^([^:：]+?)\s*[:：]\s*(.*)$", line) or re.match(r"^(\S+)\s+(.*)$", line)
        if not m:
            raise GoldError("err_signal_format", detail=f"خط نامفهوم: {line}")
        key_raw = m.group(1).strip().lower().translate(_FA_DIGITS)
        key = _KEYS.get(key_raw) or ("tp" if re.fullmatch(r"(tp|target|هدف)\s*\d+", key_raw) else None)   # tp1, tp2, ...
        if not key:
            raise GoldError("err_signal_format", detail=f"کلید ناشناخته: {m.group(1)}")
        val = m.group(2).strip()
        nums = _nums_of(val)
        if key == "symbol":
            sym = symbol_from_text(val)
            if not sym:
                raise GoldError("err_signal_format", detail="نماد باید btc یا xau باشد")
            out["symbol"] = sym
            continue
        if key == "dir":
            d = _DIRS.get(val.lower())
            if not d:
                raise GoldError("err_signal_format", detail="جهت باید buy یا sell باشد")
            out["direction"] = d
        elif key == "entry":
            if not 1 <= len(nums) <= 2:
                raise GoldError("err_signal_format", detail="ورود: یک قیمت یا یک محدوده")
            out["entry_low"], out["entry_high"] = min(nums), max(nums)
        elif key == "sl":
            if len(nums) != 1:
                raise GoldError("err_signal_format", detail="حد ضرر باید یک قیمت باشد")
            out["sl"] = nums[0]
        elif key == "tp":
            if not nums:
                raise GoldError("err_signal_format", detail="حداقل یک هدف لازم است")
            out["tps"] = out.get("tps", []) + nums
        elif key == "valid":
            if len(nums) != 1 or nums[0] <= 0:
                raise GoldError("err_signal_format", detail="مهلت دریافت را به‌صورت عدد مثبت بنویسید؛ مثلاً 90 (دقیقه) یا 2h")
            hours = bool(re.search(r"ساعت|h(?:ours?|rs?)?\b", val.lower()))
            out["valid_min"] = max(1, int(nums[0] * (60 if hours else 1)))
        elif key == "note":
            out["notes"] = val
    if not partial:
        for need, label in (("direction", "جهت"), ("entry_low", "ورود"), ("sl", "حد ضرر"), ("tps", "اهداف")):
            if need not in out:
                raise GoldError("err_signal_format", detail=f"«{label}» وارد نشده است")
    return out


def _check_levels(direction, entry_low, entry_high, sl, tps):
    bad = validate_levels(direction, entry_ref(entry_low, entry_high), sl, tps)
    if bad:
        raise GoldError("err_signal_levels", detail=bad)


# ══════════════════════════════════════════════════════════════════════
# چرخه‌ی عمر سیگنال
# ══════════════════════════════════════════════════════════════════════
def get_signal(sid: str) -> Optional[dict]:
    return storage.signals.get({"sid": sid})

def need_signal(sid: str) -> dict:
    s = get_signal(sid)
    if not s:
        raise GoldError("err_signal_not_found")
    return s

def _snapshot(sig: dict) -> dict:
    keys = ("sid", "version", "symbol", "direction", "entry_low", "entry_high", "entry",
            "sl", "tps", "notes", "valid_until", "published_at", "pub_price", "pub_price_at")
    return {k: sig.get(k) for k in keys}

def create_signal(actor: int, data: dict) -> dict:
    symbol = data.get("symbol") or "XAUUSD"
    if symbol not in SYMBOLS:
        raise GoldError("err_signal_format", detail="نماد باید btc یا xau باشد")
    _check_levels(data["direction"], data["entry_low"], data["entry_high"], data["sl"], data["tps"])
    ref = entry_ref(data["entry_low"], data["entry_high"])          # نگهبان اشتباه رایج: فراموشی خط نماد
    if symbol == "XAUUSD" and ref > GOLD_MAX_ENTRY:
        raise GoldError("err_signal_format", detail="قیمت ورود برای طلا خیلی بزرگ است؛ اگر سیگنال بیت‌کوین است خط اول را btc بنویسید")
    if symbol == "BTCUSD" and ref < BTC_MIN_ENTRY:
        raise GoldError("err_signal_format", detail="قیمت ورود برای بیت‌کوین خیلی کوچک است؛ اگر سیگنال طلاست خط اول را xau بنویسید")
    today = trading_day()
    prefix = SYMBOLS[symbol]["prefix"]
    with storage.lock:
        n = storage.signals.count({"created_day": today}) + 1
        while True:
            sid = f"{prefix}{today.replace('-', '')[2:]}-{n:02d}"
            doc = {
                "sid": sid, "symbol": symbol, "direction": data["direction"],
                "entry_low": float(data["entry_low"]), "entry_high": float(data["entry_high"]),
                "entry": float(entry_ref(data["entry_low"], data["entry_high"])),
                "sl": float(data["sl"]), "tps": [float(x) for x in data["tps"]],
                "valid_min": data.get("valid_min") or cfg()["signal_valid_min"],
                "notes": data.get("notes", ""), "version": 1, "status": "draft",
                "image_file_id": data.get("image_file_id") or None, "image_public": True,
                "created_day": today, "day": None, "created_at": now_iso(), "created_by": actor,
                "published_at": None, "valid_until": None, "closed_at": None,
                "exit_price": None, "close_reason": None, "channel_message_id": None,
            }
            try:
                storage.signals.insert(doc)
                break
            except DuplicateError:
                n += 1
    audit(actor, "signal.create", sid)
    return doc

def update_draft(sid: str, actor: int, *, valid_min: Optional[int] = None, notes: Optional[str] = None,
                 image_file_id: Optional[str] = None, clear_image: bool = False,
                 image_public: Optional[bool] = None) -> dict:
    """ویرایش پیش‌نویس پیش از انتشار: مهلت دریافت، توضیح، عکس (و اینکه عکس در کانال هم بیاید یا نه)."""
    s = need_signal(sid)
    if s["status"] != "draft":
        raise GoldError("err_bad_state", detail="فقط پیش‌نویس قابل ویرایش است")
    upd = {}
    if valid_min is not None:
        if not 1 <= int(valid_min) <= 1440:
            raise GoldError("err_signal_format", detail="مهلت دریافت باید بین 1 تا 1440 دقیقه باشد")
        upd["valid_min"] = int(valid_min)
    if notes is not None:
        upd["notes"] = notes.strip()
    if clear_image:
        upd.update(image_file_id=None, image_public=True)
    elif image_file_id:
        upd["image_file_id"] = image_file_id
    if image_public is not None:
        upd["image_public"] = bool(image_public)
    if upd:
        storage.signals.update({"sid": sid, "status": "draft"}, set=upd)
        audit(actor, "signal.draft_edit", sid, {"fields": sorted(upd)})
    return get_signal(sid)

def draft_signals() -> list:
    return storage.signals.find({"status": "draft"}, sort=("created_at", -1), limit=10)

def metrics_of(snap: dict) -> dict:
    """پیپ و ریوارد سیگنال (یا نسخه‌ی ثبت‌شده‌ی آن) با اندازه‌ی پیپِ تنظیمات."""
    return signal_metrics(snap["direction"], snap["entry"], snap["sl"], snap["tps"], pip_for(snap))

def discard_draft(sid: str, actor: int):
    s = need_signal(sid)
    if s["status"] != "draft":
        raise GoldError("err_bad_state", detail="فقط پیش‌نویس قابل حذف است")
    storage.signals.update({"sid": sid}, set={"status": "cancelled", "close_reason": "draft_discarded",
                                              "closed_at": now_iso()})
    audit(actor, "signal.discard", sid)

def publish_signal(sid: str, actor: int) -> dict:
    s = need_signal(sid)
    if s["status"] != "draft":
        raise GoldError("err_bad_state", detail="این سیگنال قبلاً منتشر یا بسته شده است")
    now = utcnow()
    day = trading_day(now)
    if _book_closed(day):                              # مشارکتِ بی‌تسویه در روز بسته‌شده ممکن نیست
        raise GoldError("err_publish_day_closed")
    valid_until = min(now + timedelta(minutes=s["valid_min"]), day_bounds(day)[1])
    sig = storage.signals.find_and_update(
        {"sid": sid, "status": "draft"},
        set={"status": "published", "day": day, "published_at": iso(now), "valid_until": iso(valid_until)})
    if not sig:
        raise GoldError("err_bad_state", detail="این سیگنال قبلاً منتشر شده است")
    storage.signal_versions.insert({"sid": sid, "version": sig["version"], "at": now_iso(), "by": actor,
                                    "snapshot": _snapshot(sig)})
    audit(actor, "signal.publish", sid, {"day": day, "valid_until": sig["valid_until"]})
    return sig

def set_channel_message(sid: str, message_id: int):
    storage.signals.update({"sid": sid}, set={"channel_message_id": message_id})

def snapshot_of(sid: str, version: int) -> Optional[dict]:
    v = storage.signal_versions.get({"sid": sid, "version": version})
    return v["snapshot"] if v else None

def revise_signal(sid: str, actor: int, text: str):
    """اصلاح = نسخه‌ی جدید؛ مشارکت‌های قبلی با نسخه‌ی خودشان باقی می‌مانند. (سیگنال, فهرست uid مشارکت‌کنندگان)"""
    sig = need_signal(sid)
    if sig["status"] != "published":
        raise GoldError("err_bad_state", detail="فقط سیگنال فعال قابل اصلاح است")
    ch = parse_signal_text(text, partial=True)
    ch.pop("direction", None)                         # تغییر جهت مجاز نیست
    ch.pop("symbol", None)                            # تغییر نماد هم مجاز نیست
    entry_low = float(ch.get("entry_low", sig["entry_low"]))
    entry_high = float(ch.get("entry_high", sig["entry_high"]))
    sl = float(ch.get("sl", sig["sl"]))
    tps = [float(x) for x in ch.get("tps", sig["tps"])]
    _check_levels(sig["direction"], entry_low, entry_high, sl, tps)
    upd = {"entry_low": entry_low, "entry_high": entry_high, "sl": sl, "tps": tps,
           "entry": float(entry_ref(entry_low, entry_high)), "notes": ch.get("notes", sig["notes"]),
           "version": sig["version"] + 1}
    if "valid_min" in ch:
        upd["valid_until"] = iso(min(utcnow() + timedelta(minutes=ch["valid_min"]), day_bounds(sig["day"])[1]))
    new = storage.signals.find_and_update({"sid": sid, "status": "published", "version": sig["version"]}, set=upd)
    if not new:
        raise GoldError("err_bad_state", detail="هم‌زمان اصلاح دیگری ثبت شد؛ دوباره تلاش کنید")
    storage.signal_versions.insert({"sid": sid, "version": new["version"], "at": now_iso(), "by": actor,
                                    "snapshot": _snapshot(new)})
    audit(actor, "signal.revise", sid, {"version": new["version"], "changes": list(ch)})
    uids = [p["uid"] for p in storage.participations.find({"signal_id": sid, "status": "active"})]
    return new, uids

def _book_closed(day: str) -> bool:
    b = storage.daily_books.get({"day": day})
    return bool(b and b.get("status") == "closed")

def _add_event(sid: str, kind: str, actor: int, **extra):
    """سابقه‌ی رخدادهای سیگنال (فعال شد، ریسک‌فری، لغو، خروج...) برای نمایش به ادمین."""
    with storage.lock:
        sig = get_signal(sid)
        ev = {"kind": kind, "at": now_iso(), "by": actor, **{k: v for k, v in extra.items() if v not in (None, "")}}
        storage.signals.update({"sid": sid}, set={"events": list(sig.get("events") or []) + [ev]})

def classify_outcome(sig: dict, px) -> dict:
    """نتیجه‌ی سیگنال از روی قیمت خروج: نوع نتیجه، پیپ و ریوارد (علامت‌دار؛ مثبت = به نفع جهت سیگنال)."""
    tol = D("0.005")
    entry, sl, px = D(sig["entry"]), D(sig["sl"]), D(str(px))
    sign = D(1) if sig["direction"] == "BUY" else D(-1)
    move = (px - entry) * sign
    pip = pip_for(sig)
    risk = abs(entry - sl)
    hit_tp = next((i for i, tp in enumerate(sig["tps"], 1) if abs(D(str(tp)) - px) <= tol), None)
    if abs(px - entry) <= tol:
        outcome = "risk_free_exit" if sig.get("risk_free_at") else "breakeven"
    elif move > 0:
        outcome = "target" if hit_tp else "profit"
    else:
        outcome = "stop_loss" if abs(px - sl) <= tol else "loss"
    return {"outcome": outcome, "hit_tp": hit_tp if outcome == "target" else None,
            "exit_pips": float(to_pips(move, pip)), "exit_rr": float((move / risk).quantize(D("0.1"))) if risk else None}

def outcome_label(sig: dict) -> str:
    """برچسب نتیجه‌ی سیگنال برای نمایش (خالی اگر هنوز نتیجه‌ای ثبت نشده)."""
    lab = OUTCOME_FA.get(sig.get("outcome") or "", "")
    if sig.get("outcome") == "target" and sig.get("hit_tp"):
        lab += f" {sig['hit_tp']}"
    return lab

def mark_activated(sid: str, actor: int, note: str = ""):
    """علامت‌گذاری «سیگنال فعال شد» (قیمت به نقطه‌ی ورود رسید). (سیگنال, فهرست uid مشارکت‌کنندگان)"""
    sig = need_signal(sid)
    if sig["status"] != "published":
        raise GoldError("err_bad_state", detail="فقط سیگنال منتشرشده قابل فعال‌سازی است")
    if sig.get("activated_at"):
        raise GoldError("err_bad_state", detail="این سیگنال قبلاً فعال علامت خورده است")
    storage.signals.update({"sid": sid}, set={"activated_at": now_iso()})
    _add_event(sid, "activated", actor, note=note)
    audit(actor, "signal.activate", sid, {"note": note})
    return get_signal(sid), [p["uid"] for p in storage.participations.find({"signal_id": sid, "status": "active"})]

def set_risk_free(sid: str, actor: int, note: str = ""):
    """اعلام ریسک‌فری روی نقطه‌ی ورود. (سیگنال, فهرست uid مشارکت‌کنندگان)"""
    sig = need_signal(sid)
    if sig["status"] != "published":
        raise GoldError("err_bad_state", detail="فقط سیگنال منتشرشده قابل ریسک‌فری است")
    if sig.get("risk_free_at"):
        raise GoldError("err_bad_state", detail="ریسک‌فری قبلاً اعلام شده است")
    upd = {"risk_free_at": now_iso()}
    if not sig.get("activated_at"):
        upd["activated_at"] = now_iso()
    storage.signals.update({"sid": sid}, set=upd)
    _add_event(sid, "risk_free", actor, price=float(sig["entry"]), note=note)
    audit(actor, "signal.risk_free", sid, {"price": float(sig["entry"]), "note": note})
    return get_signal(sid), [p["uid"] for p in storage.participations.find({"signal_id": sid, "status": "active"})]

def cancel_signal(sid: str, actor: int, reason: str):
    """(سیگنال, فهرست uid های حذف‌شده)."""
    sig = need_signal(sid)
    if sig["status"] not in ("published", "closed"):
        raise GoldError("err_bad_state", detail="این سیگنال قابل لغو نیست")
    if sig.get("day") and _book_closed(sig["day"]):
        raise GoldError("err_day_closed")
    outcome = "limit_cancelled" if (sig["status"] == "published" and not sig.get("activated_at")) else "cancelled"
    sig = storage.signals.find_and_update({"sid": sid}, set={"status": "cancelled", "close_reason": reason,
                                                            "closed_at": now_iso(), "outcome": outcome})
    _add_event(sid, outcome, actor, note=reason)
    parts = storage.participations.find({"signal_id": sid, "status": "active"})
    storage.participations.update({"signal_id": sid, "status": "active"},
                                  set={"status": "void", "settle_status": "void"}, many=True)
    audit(actor, "signal.cancel", sid, {"reason": reason, "voided": len(parts), "outcome": outcome})
    return get_signal(sid), [p["uid"] for p in parts]

def _compute(p: dict, exit_price) -> dict:
    r = trade_result(p["direction"], p["entry_ref"], exit_price, p["lot"], p["contract_size"], p["cost_per_lot"])
    return {"exit_price": float(exit_price), "price_move": float(r["price_move"]), "gross": float(r["gross"]),
            "cost": float(r["cost"]), "net": float(r["net"]), "computed_at": now_iso()}

def close_signal(sid: str, exit_price, reason: str, actor: int, correction: bool = False, note: str = "") -> dict:
    """
    بستن سیگنال با قیمت خروج مرجع و ثبت نتیجه‌ی هر مشارکت.
    correction=True: اصلاح نتیجه‌ی سیگنال بسته‌شده (فقط تا قبل از تسویه‌ی روز؛ در سابقه ثبت می‌شود).
    """
    sig = need_signal(sid)
    px = norm_number(str(exit_price))
    if px is None or px <= 0:
        raise GoldError("err_setting_value", detail="قیمت خروج معتبر نیست")
    if sig["status"] == "closed" and not correction:
        raise GoldError("err_bad_state", detail="این سیگنال قبلاً بسته شده است (برای اصلاح نتیجه از دستور /correctsignal استفاده کنید)")
    if sig["status"] not in ("published", "closed"):
        raise GoldError("err_bad_state", detail="این سیگنال فعال نیست")
    if _book_closed(sig["day"]):
        raise GoldError("err_day_closed")
    old_exit = sig.get("exit_price")
    res_info = classify_outcome(sig, px)
    storage.signals.update({"sid": sid}, set={
        "status": "closed", "exit_price": float(px), "close_reason": reason, "close_note": note or "",
        **res_info,
        "closed_at": sig.get("closed_at") or now_iso(),
        **({"corrected_at": now_iso()} if correction else {})})
    updated = []
    for p in storage.participations.find({"signal_id": sid, "status": "active"}):
        res = _compute(p, px)
        storage.participations.update({"pid": p["pid"]}, set={"result": res})
        updated.append({**p, "result": res})
    _add_event(sid, "corrected" if correction else "closed", actor, price=float(px), outcome=res_info["outcome"], note=note)
    audit(actor, "signal.correct" if correction else "signal.close", sid,
          {"exit": float(px), "old_exit": old_exit, "reason": reason, "participations": len(updated)})
    return {"signal": get_signal(sid), "participations": updated}

def close_open_signals(day: str, exit_price, actor: int) -> list:
    """پایان روز: همه‌ی موقعیت‌های مرجع باز همان روز با قیمت خروج مرجع بسته می‌شوند."""
    out = []
    for s in storage.signals.find({"day": day, "status": "published"}, sort=("published_at", 1)):
        out.append(close_signal(s["sid"], exit_price, "eod", actor))
    return out


# ══════════════════════════════════════════════════════════════════════
# مشارکت با یک کلیک (بخش ۸ و ۹)
# ══════════════════════════════════════════════════════════════════════
_LEDGER_FIELDS = ("seq", "prev_hash", "pid", "uid", "signal_id", "signal_version", "day", "clicked_at",
                  "entry_ref", "direction", "lot", "fee_pct", "contract_size", "cost_per_lot")

def _ledger_hash(row: dict) -> str:
    body = json.dumps([row[k] for k in _LEDGER_FIELDS], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(body.encode("utf-8")).hexdigest()

def participate(uid: int, sid: str) -> dict:
    """
    ثبت مشارکت. خروجی: {"status": ...} با یکی از:
      ok | duplicate | not_found | not_registered | pending | resubmit | rejected | suspended |
      restricted | overdue | expired | closed
    در ok/duplicate کلیدهای participation و snapshot هم هست.
    """
    sig = get_signal(sid)
    if not sig or sig["status"] == "draft":
        return {"status": "not_found"}
    u = get_user(uid)
    gate = access_state(u)
    if gate != "ok":
        return {"status": gate}

    dup = storage.participations.get({"uid": uid, "signal_id": sid})
    if dup:
        return {"status": "duplicate", "participation": dup, "snapshot": snapshot_of(sid, dup["signal_version"])}
    if sig["status"] != "published":
        return {"status": "closed"}
    if now_iso() > sig["valid_until"]:
        return {"status": "expired"}

    u = profile_for_day(u, sig["day"])
    s = cfg()
    lot = member_lot_for(sig, u["lot"])               # طلا: لات ثابت عضو | بیت‌کوین: حجم هم‌ریسک با طلا
    with _ledger_lock:
        for _attempt in range(6):
            dup = storage.participations.get({"uid": uid, "signal_id": sid})
            if dup:
                return {"status": "duplicate", "participation": dup, "snapshot": snapshot_of(sid, dup["signal_version"])}
            last = storage.participations.get({}, sort=("seq", -1))
            row = {
                "seq": (last["seq"] + 1) if last else 1,
                "prev_hash": last["hash"] if last else "GENESIS",
                "pid": new_id("P", 10), "uid": uid, "signal_id": sid, "signal_version": sig["version"],
                "day": sig["day"], "clicked_at": now_iso(), "entry_ref": sig["entry"], "direction": sig["direction"],
                "lot": lot, "fee_pct": u["fee_pct"],
                "contract_size": contract_for(sig), "cost_per_lot": cost_per_lot_for(sig),
            }
            row["hash"] = _ledger_hash(row)
            row.update(status="active", result=None, settle_status="open", invoice_id=None,
                       symbol=sym_of(sig), base_lot=u["lot"])      # base_lot: لات ثابت خود عضو (مبنای کارمزد؛ در هش نیست)
            try:
                storage.participations.insert(row)
                break
            except DuplicateError:
                # یا کلیک هم‌زمان همین عضو (حلقه در دور بعد آن را می‌بیند) یا برخورد شماره‌ی ردیف
                # با نمونه‌ی دیگری از برنامه؛ در حالت دوم با شماره‌ی تازه دوباره تلاش می‌شود.
                continue
        else:
            raise GoldError("err_generic")
    return {"status": "ok", "participation": row, "snapshot": snapshot_of(sid, sig["version"])}

def verify_ledger() -> dict:
    """زنجیره‌ی هش دفترکل را از ابتدا بازتولید و با مقدار ذخیره‌شده مقایسه می‌کند."""
    prev, n = "GENESIS", 0
    for p in storage.participations.find({}, sort=("seq", 1)):
        n += 1
        if p["prev_hash"] != prev or p["hash"] != _ledger_hash(p):
            return {"ok": False, "count": n, "broken_at": p["seq"]}
        prev = p["hash"]
    return {"ok": True, "count": n, "broken_at": None}


# ══════════════════════════════════════════════════════════════════════
# پرس‌وجوها
# ══════════════════════════════════════════════════════════════════════
def active_signals() -> list:
    return storage.signals.find({"status": "published", "valid_until": {"$gt": now_iso()}},
                                sort=("published_at", -1))

def signals_of_day(day: str) -> list:
    return storage.signals.find({"day": day, "status": {"$in": ["published", "closed", "cancelled"]}},
                                sort=("published_at", 1))

def participations_of_signal(sid: str, include_void: bool = False) -> list:
    """مشارکت‌های یک سیگنال. include_void=True → مشارکت‌های باطل‌شده (بعد از لغو سیگنال) هم می‌آیند."""
    flt = {"signal_id": sid} if include_void else {"signal_id": sid, "status": "active"}
    return storage.participations.find(flt, sort=("seq", 1))

def user_participations(uid: int, limit: int = 15) -> list:
    return storage.participations.find({"uid": uid, "status": "active"}, sort=("seq", -1), limit=limit)
