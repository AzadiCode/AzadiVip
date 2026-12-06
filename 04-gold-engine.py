# -*- coding: utf-8 -*-
# ═══ 04-gold-engine ═══
# موتور محاسبه — توابع خالص (بدون دیتابیس/تلگرام)، قابل تست مستقل با test_gold_engine.py
#
# قواعد (مشخصات ۱.۱):
#   • نتیجه هر مشارکت = (حرکت قیمت × اندازه قرارداد × لات ثابت) − هزینه مرجع
#   • NET DAILY: همه نتایج یک روز با هم جمع می‌شوند؛ کارمزد فقط از خالص مثبت
#   • خالص صفر یا منفی ⇒ کارمزد صفر و زیان به روز بعد منتقل نمی‌شود
#   • همه‌ی محاسبات با Decimal و رُند ۲ رقم اعشار (ROUND_HALF_UP)

import re
from datetime import datetime, timedelta, timezone, date, time as _dtime
from decimal import Decimal, ROUND_HALF_UP, ROUND_FLOOR, ROUND_CEILING
from zoneinfo import ZoneInfo


def _D(x) -> Decimal:
    return x if isinstance(x, Decimal) else Decimal(str(x))


def _q2(x) -> Decimal:
    return _D(x).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


# ── نمادها (طلا / بیت‌کوین) ─────────────────────────────────────────────
SYMBOLS = {
    "XAUUSD": {"prefix": "G", "fa": "طلا", "en": "Gold"},
    "BTCUSD": {"prefix": "B", "fa": "بیت‌کوین", "en": "Bitcoin"},
}
_SYMBOL_ALIASES = {
    "xau": "XAUUSD", "xauusd": "XAUUSD", "gold": "XAUUSD", "طلا": "XAUUSD", "انس": "XAUUSD",
    "btc": "BTCUSD", "btcusd": "BTCUSD", "bitcoin": "BTCUSD", "بیت": "BTCUSD", "بیتکوین": "BTCUSD",
    "بیت‌کوین": "BTCUSD", "بیت_کوین": "BTCUSD",
}
# بازه‌ی منطقی قیمت ورود؛ فقط برای گرفتن اشتباه رایج «خط نماد را ننوشتن» (طلا ~ چند هزار، بیت‌کوین ~ ده‌ها هزار)
GOLD_MAX_ENTRY = Decimal("20000")
BTC_MIN_ENTRY = Decimal("3000")


def symbol_from_text(word):
    """«btc» / «xau» / «بیت‌کوین» / «طلا» ... ⇒ XAUUSD یا BTCUSD؛ ناشناخته ⇒ None."""
    w = str(word or "").strip().lower().replace("\u200c", "‌").replace("/", "").replace(" ", "")
    return _SYMBOL_ALIASES.get(w) or _SYMBOL_ALIASES.get(w.replace("‌", ""))


def btc_equivalent_lot(base_lot, entry, sl, *, gold_contract, gold_stop_usd, btc_contract,
                       step, lot_min, lot_max) -> Decimal:
    """
    حجم بیت‌کوین هم‌ریسک با طلا.
      ریسک هدف (دلار)  = لات طلای عضو × اندازه قرارداد طلا × حد ضرر مبنای طلا (دلار)
      حجم بیت‌کوین      = ریسک هدف ÷ (فاصله‌ی حد ضرر سیگنال بیت‌کوین × اندازه قرارداد بیت‌کوین)
    روی نزدیک‌ترین گام گرد می‌شود و بین کمترین و بیشترین حجم نگه داشته می‌شود.
    """
    stop = abs(_D(entry) - _D(sl))
    if stop <= 0 or _D(btc_contract) <= 0:
        return _D(lot_min)
    target_risk = _D(base_lot) * _D(gold_contract) * _D(gold_stop_usd)
    raw = target_risk / (stop * _D(btc_contract))
    step = _D(step)
    lot = (raw / step).to_integral_value(ROUND_HALF_UP) * step
    return min(max(lot, _D(lot_min)), _D(lot_max))


# ── گروه کارمزدی (بخش ۳.۳) ─────────────────────────────────────────────
def fee_group(balance, s: dict, lot=None) -> dict:
    """
    گروه کارمزدی. مبنا با تنظیم fee_basis تعیین می‌شود:
      • lot (پیش‌فرض، وقتی لات داده شده): لات ≤ tier1 ⇒ low | ≤ tier2 ⇒ mid | بالاتر ⇒ high
      • balance: موجودی < tier1 ⇒ low | ≤ tier2 ⇒ mid | بالاتر ⇒ high
    اگر fee_basis=lot ولی لات هنوز مشخص نیست (مثلاً پیش از انتخاب لات)، از موجودی استفاده می‌شود.
    """
    if s.get("fee_basis", "balance") == "lot" and lot is not None:
        v = _D(lot)
        if v <= _D(s.get("fee_lot_tier1_max", "0.05")):
            key, pct = "low", s["fee_pct_low"]
        elif v <= _D(s.get("fee_lot_tier2_max", "0.30")):
            key, pct = "mid", s["fee_pct_mid"]
        else:
            key, pct = "high", s.get("fee_pct_high")
        return {"key": key, "pct": None if pct is None else _D(pct)}
    b = _D(balance)
    if b < _D(s["fee_tier1_max"]):
        key, pct = "low", s["fee_pct_low"]
    elif b <= _D(s["fee_tier2_max"]):
        key, pct = "mid", s["fee_pct_mid"]
    else:
        key, pct = "high", s.get("fee_pct_high")
    return {"key": key, "pct": None if pct is None else _D(pct)}


# ── لات ثابت (بخش ۳.۲) ─────────────────────────────────────────────────
def lot_max_for_balance(balance, s: dict):
    """حداکثر لات مجاز (بدون گرد کردن)؛ اگر سقف نسبی تنظیم نشده باشد lot_max."""
    cap = _D(s["lot_max"])
    ratio = s.get("lot_max_per_1000")
    if ratio:
        cap = min(cap, _D(balance) / Decimal(1000) * _D(ratio))
    return cap


def lot_bounds_for_balance(balance, s: dict):
    """
    (حداقل، حداکثر) لات مجاز برای یک موجودی، گردشده روی گام لات:
    حداقل رو به بالا و حداکثر رو به پایین گرد می‌شود. حساب‌های خیلی کوچک همیشه حداقل lot_min را دارند
    (سقف هیچ‌وقت از lot_min پایین‌تر نمی‌رود) و حداقل هیچ‌وقت از حداکثر بیشتر نمی‌شود.
    """
    step, lot_min = _D(s["lot_step"]), _D(s["lot_min"])
    hi = lot_max_for_balance(balance, s)
    lo = lot_min
    r_min = s.get("lot_min_per_1000")
    if r_min:
        lo = max(lo, _D(balance) / Decimal(1000) * _D(r_min))
    hi = (hi / step).to_integral_value(ROUND_FLOOR) * step
    lo = (lo / step).to_integral_value(ROUND_CEILING) * step
    hi = max(hi, lot_min)
    lo = min(lo, hi)
    return lo, hi


def _lotfmt(x) -> str:
    """نمایش یکدست لات: حداقل دو رقم اعشار (0.10، 1.00)."""
    d = _D(x)
    q = d.quantize(Decimal("0.01"))
    return f"{q:f}" if q == d else f"{d.normalize():f}"


def validate_lot(lot, balance, s: dict):
    """None اگر معتبر؛ وگرنه (کلید_خطا, پارامترها)."""
    lot = _D(lot)
    if lot <= 0:
        return "err_lot_invalid", {}
    if lot < _D(s["lot_min"]) or lot > _D(s["lot_max"]):
        return "err_lot_range", {"lot_min": _lotfmt(s["lot_min"]), "lot_max": _lotfmt(s["lot_max"])}
    if lot % _D(s["lot_step"]) != 0:
        return "err_lot_step", {"lot_step": _lotfmt(s["lot_step"])}
    lo, hi = lot_bounds_for_balance(balance, s)
    if lot > hi:
        return "err_lot_ratio", {"max_lot": _lotfmt(hi), "min_lot": _lotfmt(lo)}
    if lot < lo:
        return "err_lot_ratio_min", {"max_lot": _lotfmt(hi), "min_lot": _lotfmt(lo)}
    return None


def nearest_valid_lot(lot, balance, s: dict):
    """نزدیک‌ترین لات مجاز به lot برای این موجودی (برای هماهنگ‌سازی خودکار)."""
    lo, hi = lot_bounds_for_balance(balance, s)
    return min(max(_D(lot), lo), hi)


# ── سطوح سیگنال ─────────────────────────────────────────────────────────
def entry_ref(entry_low, entry_high):
    """قیمت ورود مرجع: تک‌قیمت یا میانه‌ی محدوده."""
    lo, hi = _D(entry_low), _D(entry_high)
    return (lo + hi) / 2 if lo != hi else lo


def validate_levels(direction: str, entry, sl, tps):
    """None اگر معتبر؛ وگرنه توضیح خطا."""
    entry, sl = _D(entry), _D(sl)
    if direction == "BUY":
        if sl >= entry: return "برای خرید، حد ضرر باید پایین‌تر از ورود باشد"
        if any(_D(t) <= entry for t in tps): return "برای خرید، اهداف باید بالاتر از ورود باشند"
    elif direction == "SELL":
        if sl <= entry: return "برای فروش، حد ضرر باید بالاتر از ورود باشد"
        if any(_D(t) >= entry for t in tps): return "برای فروش، اهداف باید پایین‌تر از ورود باشند"
    else:
        return "جهت باید BUY یا SELL باشد"
    return None


# ── پیپ و ریوارد (نمایشی؛ در محاسبه‌ی مالی دخالتی ندارد) ───────────────
def _q1(x) -> Decimal:
    return _D(x).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def to_pips(price_move, pip_size) -> Decimal:
    """حرکت قیمت (قیمت) به پیپ، با یک رقم اعشار."""
    return _q1(_D(price_move) / _D(pip_size))


def signal_metrics(direction: str, entry, sl, tps, pip_size) -> dict:
    """
    فاصله‌ها به پیپ و نسبت ریسک به ریوارد برای هر هدف (نسبت به قیمت ورود مرجع).
    خروجی: {risk, targets: [{price, pips, rr}], rr_last}  — rr = ریوارد ÷ ریسک (None اگر ریسک صفر).
    """
    entry = _D(entry)
    risk_move = abs(entry - _D(sl))
    risk = to_pips(risk_move, pip_size)
    targets = []
    for tp in tps:
        move = abs(_D(tp) - entry)
        rr = (move / risk_move).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP) if risk_move else None
        targets.append({"price": _D(tp), "pips": to_pips(move, pip_size), "rr": rr})
    return {"risk": risk, "targets": targets, "rr_last": targets[-1]["rr"] if targets else None}


def signed_pips(direction: str, entry, price, pip_size) -> Decimal:
    """پیپ با علامت: مثبت یعنی به نفع جهت سیگنال."""
    sign = Decimal(1) if direction == "BUY" else Decimal(-1)
    return to_pips((_D(price) - _D(entry)) * sign, pip_size)


# ── نتیجه هر مشارکت (بخش ۱۰) ────────────────────────────────────────────
def trade_result(direction: str, entry, exit_price, lot, contract_size, cost_per_lot) -> dict:
    sign = Decimal(1) if direction == "BUY" else Decimal(-1)
    move = (_D(exit_price) - _D(entry)) * sign
    gross = _q2(move * _D(contract_size) * _D(lot))
    cost = _q2(_D(cost_per_lot) * _D(lot))
    return {"price_move": move, "gross": gross, "cost": cost, "net": gross - cost}


# ── NET DAILY (بخش ۱۲) ───────────────────────────────────────────────────
def net_daily(nets) -> dict:
    nets = [_D(n) for n in nets]
    pos = sum((n for n in nets if n > 0), Decimal(0))
    neg = sum((n for n in nets if n < 0), Decimal(0))
    return {"count": len(nets), "positive": _q2(pos), "negative": _q2(neg), "net": _q2(pos + neg)}


def fee_for(net, pct) -> Decimal:
    """کارمزد فقط از خالص مثبت؛ در غیر این صورت صفر."""
    net = _D(net)
    if net <= 0 or pct is None:
        return Decimal("0.00")
    return _q2(net * _D(pct) / Decimal(100))


# ── روز معاملاتی (منطقه زمانی و ساعت شروع قابل‌تنظیم) ─────────────────────
def trading_day_of(dt: datetime, tz_name: str, start_hour: int) -> str:
    local = dt.astimezone(ZoneInfo(tz_name)) - timedelta(hours=int(start_hour))
    return local.date().isoformat()


def day_bounds_utc(day: str, tz_name: str, start_hour: int):
    """(شروع, پایان) روز معاملاتی به UTC؛ پایان = شروع روز بعد."""
    tz = ZoneInfo(tz_name)
    d = date.fromisoformat(day)
    start = datetime.combine(d, _dtime(int(start_hour)), tzinfo=tz)
    end = datetime.combine(d + timedelta(days=1), _dtime(int(start_hour)), tzinfo=tz)
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc)


def next_day(day: str) -> str:
    return (date.fromisoformat(day) + timedelta(days=1)).isoformat()
