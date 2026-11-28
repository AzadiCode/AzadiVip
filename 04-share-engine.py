# -*- coding: utf-8 -*-
# ═══ 04-share-engine ═══
# موتور محاسبه‌ی سهم: توابع خالص (بدون دیتابیس/تلگرام)، قابل تست مستقل.
# قوانین:
#   • فقط معاملات «سیگنال‌های ما» که کاربر «گرفتم» زده حساب می‌شود، با لات سطح کاربر
#   • روز/هفته‌ی منفی: پرداخت صفر، ضرر به «کیف ضرر» می‌رود
#   • دوره‌ی مثبت بعدی: اول ضرر کم می‌شود، روی باقی‌مانده درصدِ کاهش‌یافته اعمال می‌شود
#   • کیف ضرر بعد از N روز منقضی می‌شود

from datetime import date as _date


def contract_size(cfg: dict, symbol: str) -> float:
    cs = cfg.get("contract_size") or {}
    return float(cs.get((symbol or "").upper(), cs.get("default", 100.0)))


def pip_size(symbol: str) -> float:
    s = (symbol or "").upper()
    if s.startswith("XAU") or s.startswith("GOLD"):
        return 0.1
    if s.endswith("JPY"):
        return 0.01
    return 0.0001


def signal_exit_price(sig: dict, result: str, custom_price=None):
    """قیمت خروج بر اساس نتیجه: tp1..tpN / sl / be / manual(custom_price)."""
    entry = float(sig["entry"])
    if result == "sl":
        return float(sig["sl"])
    if result == "be":
        return entry
    if result == "manual":
        return float(custom_price)
    if result.startswith("tp"):
        idx = int(result[2:]) - 1
        tps = sig.get("tps") or []
        if 0 <= idx < len(tps):
            return float(tps[idx])
    raise ValueError("نتیجه یا قیمت نامعتبر")


def signal_metrics(sig: dict, exit_price: float, cfg: dict) -> dict:
    """سود/زیان به ازای ۱ لات (دلار)، پیپ، و ضریب ریوارد (R)."""
    entry, sl = float(sig["entry"]), float(sig["sl"])
    sign = 1.0 if sig["direction"] == "buy" else -1.0
    diff = (exit_price - entry) * sign
    cs = contract_size(cfg, sig["symbol"])
    risk = abs(entry - sl)
    return {
        "price_move": round(diff, 5),
        "pnl_per_lot": round(diff * cs, 2),
        "pips": round(diff / pip_size(sig["symbol"]), 1),
        "r_multiple": round(diff / risk, 2) if risk > 0 else 0.0,
    }


def user_trade_pnl(pnl_per_lot: float, lot: float) -> float:
    return round(float(pnl_per_lot) * float(lot), 2)


def tier_info(cfg: dict, tier: str) -> dict:
    t = (cfg.get("tiers") or {}).get(tier)
    if not t:
        raise ValueError("سطح نامعتبر")
    return t


def effective_pct(cfg: dict, tier: str, period: str, reduced: bool, discount_units: float = 0.0) -> float:
    """درصد سهم = (درصد پایه‌ی سطح × ضریب دوره) و در صورت جبران ضرر، با کاهش و کف؛
    سپس تخفیف‌های رفرال/اعتبار (واحد درصد) کم می‌شود و از کف پایین‌تر نمی‌رود."""
    base = float(tier_info(cfg, tier)["pct"]) * float((cfg.get("period_mult") or {}).get(period, 1.0))
    if reduced:
        base = base - float(cfg.get("loss_pct_reduction", 0.0))
    base = base - max(0.0, float(discount_units or 0.0))
    floor = max(0.0, float(cfg.get("min_pct", 0.0)))
    return round(max(base, floor), 2)


def credit_after(cur: float, delta: float, cfg: dict) -> int:
    """امتیاز اعتبار ۰ تا ۱۰۰؛ دلتا می‌تواند منفی باشد."""
    lo, hi = 0, 100
    return int(max(lo, min(hi, round(float(cur or 0) + float(delta)))))


def month_key(d: _date) -> str:
    """کلید ماه (YYYY-MM) برای گزارش‌های ماهانه."""
    return f"{d.year:04d}-{d.month:02d}"


def month_bounds(key: str):
    """(اول ماه، روز بعدِ آخر ماه) برای کلید YYYY-MM."""
    from datetime import timedelta
    y, m = int(key[:4]), int(key[5:7])
    start = _date(y, m, 1)
    ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
    return start, _date(ny, nm, 1)


def apply_period(cfg: dict, tier: str, period: str, loss_carry: float, loss_since,
                 gross: float, period_end: _date, waived: bool = False,
                 discount_units: float = 0.0) -> dict:
    """یک دوره (روز/هفته) را پردازش می‌کند و حالت جدید کیف ضرر را برمی‌گرداند."""
    carry = round(float(loss_carry or 0.0), 2)
    since = loss_since
    expired = 0.0

    # انقضای کیف ضرر
    if carry > 0 and since:
        try:
            age = (period_end - _date.fromisoformat(since)).days
        except Exception:
            age = 0
        if age > int(cfg.get("loss_expire_days", 14)):
            expired, carry, since = carry, 0.0, None

    row = {"gross": round(gross, 2), "carry_before": carry, "expired_carry": expired,
           "taxable": 0.0, "pct": 0.0, "reduced": False, "fee": 0.0, "waived": bool(waived)}

    if waived:
        # روزهای امتحانی: نه پرداخت، نه ثبت در کیف ضرر
        row.update(carry_after=carry, loss_since=since)
        return row

    if gross <= 0:
        if gross < 0:
            carry = round(carry + (-gross), 2)
            since = since or period_end.isoformat()
        row.update(pct=effective_pct(cfg, tier, period, False, discount_units), carry_after=carry, loss_since=since)
        return row

    reduced = False
    taxable = gross
    if carry > 0:
        offset = min(carry, gross)
        taxable = round(gross - offset, 2)
        carry = round(carry - offset, 2)
        reduced = True
        if carry <= 0:
            carry, since = 0.0, None
    pct = effective_pct(cfg, tier, period, reduced, discount_units)
    fee = round(taxable * pct / 100.0, 2)
    row.update(taxable=round(taxable, 2), pct=pct, reduced=reduced, fee=fee,
               carry_after=carry, loss_since=since)
    return row


def period_bounds(d: _date, period: str):
    """(کلید، شروع، پایان) دوره‌ای که روز d در آن است. هفته: دوشنبه تا یکشنبه (مثل آرشیو)."""
    if period == "weekly":
        from datetime import timedelta
        start = d - timedelta(days=d.weekday())
        end = start + timedelta(days=6)
        return "W" + start.isoformat(), start, end
    return d.isoformat(), d, d
