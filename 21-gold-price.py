# -*- coding: utf-8 -*-
# ═══ 21-gold-price ═══
# ۱) تاریخ شمسی (جلالی) برای همه‌ی تاریخ‌هایی که به کاربر/ادمین نشان داده می‌شود.
# ۲) قیمت لحظه‌ای طلا (XAU/USD) برای خط اول پیام سیگنال اعضا؛ ادمین در پیش‌نمایش می‌بیند و می‌تواند اصلاحش کند.

import httpx

# ── تاریخ شمسی ─────────────────────────────────────────────────────────
def gregorian_to_jalali(gy: int, gm: int, gd: int):
    g_d_m = (0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334)
    gy2 = gy + 1 if gm > 2 else gy
    days = 355666 + (365 * gy) + ((gy2 + 3) // 4) - ((gy2 + 99) // 100) + ((gy2 + 399) // 400) + gd + g_d_m[gm - 1]
    jy = -1595 + 33 * (days // 12053)
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        jm, jd = 1 + days // 31, 1 + days % 31
    else:
        jm, jd = 7 + (days - 186) // 30, 1 + (days - 186) % 30
    return jy, jm, jd

_GREG_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}:\d{2}))?$")

def jalali_str(value):
    """«2026-12-05» یا «2026-12-05 14:30» ⇒ «1405/09/14» یا «1405/09/14 14:30»؛ غیر از این‌ها دست‌نخورده برمی‌گردد."""
    if isinstance(value, Raw) or not isinstance(value, str):
        return value
    m = _GREG_RE.match(value.strip())
    if not m:
        return value
    try:
        jy, jm, jd = gregorian_to_jalali(int(m[1]), int(m[2]), int(m[3]))
    except (ValueError, IndexError):
        return value
    out = f"{jy:04d}/{jm:02d}/{jd:02d}"
    return f"{out} {m[4]}" if m[4] else out


# ── قیمت لحظه‌ای طلا ───────────────────────────────────────────────────
_PRICE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
}
# (نام، آدرس، تابع استخراج) — به همان ترتیب ربات قبلی؛ اولین منبع سالم برنده است.
_PRICE_SOURCES = (
    ("GoldPrice", "https://data-asg.goldprice.org/dbXRates/USD", lambda d: d["items"][0]["xauPrice"]),
    ("Swissquote", "https://forex-data-feed.swissquote.com/public-quotes/bboquotes/instrument/XAU/USD",
     lambda d: (float(d[0]["spreadProfilePrices"][0]["ask"]) + float(d[0]["spreadProfilePrices"][0]["bid"])) / 2),
    ("Yahoo", "https://query1.finance.yahoo.com/v8/finance/chart/GC=F",
     lambda d: d["chart"]["result"][0]["meta"]["regularMarketPrice"]),
)
# منابع قیمت بیت‌کوین (BTC/USD)؛ اولین منبع سالم برنده است.
_BTC_PRICE_SOURCES = (
    ("Binance", "https://api.binance.com/api/v3/ticker/price?symbol=BTCUSDT", lambda d: d["price"]),
    ("Coinbase", "https://api.coinbase.com/v2/prices/BTC-USD/spot", lambda d: d["data"]["amount"]),
    ("Kraken", "https://api.kraken.com/0/public/Ticker?pair=XBTUSD", lambda d: next(iter(d["result"].values()))["c"][0]),
)
_PRICE_SETS = {                # نماد ← (منبع‌ها، حداقل و حداکثر قیمت منطقی)
    "XAUUSD": (_PRICE_SOURCES, 1000, 12000),
    "BTCUSD": (_BTC_PRICE_SOURCES, 3000, 2_000_000),
}
_price_cache = {}              # نماد ← (قیمت، نام منبع، زمان)
PRICE_CACHE_TTL = 10

async def get_price(symbol: str = "XAUUSD", force: bool = False):
    """(قیمت, منبع) یا (None, None). حداکثر چند ثانیه صبر می‌کند و ربات را معطل نمی‌کند."""
    sources, lo, hi = _PRICE_SETS.get(symbol, _PRICE_SETS["XAUUSD"])
    hit = _price_cache.get(symbol)
    if not force and hit and time.time() - hit[2] < PRICE_CACHE_TTL:
        return hit[0], hit[1]
    async with httpx.AsyncClient(timeout=4.0, headers=_PRICE_HEADERS, follow_redirects=True) as client:
        for name, url, parser in sources:
            try:
                r = await client.get(url)
                r.raise_for_status()
                p = float(parser(r.json()))
                if lo < p < hi:
                    p = round(p, 2)
                    _price_cache[symbol] = (p, name, time.time())
                    return p, name
            except Exception as e:
                log.warning(f"منبع قیمت {name} جواب نداد: {str(e)[:80]}")
    return None, None

async def get_gold_price(force: bool = False):
    """سازگاری با نام قدیمی: قیمت طلا."""
    return await get_price("XAUUSD", force)


async def refresh_price(sid: str):
    """قیمتِ پیش‌نویس را با قیمت لحظه‌ای تازه می‌کند (اگر ادمین دستی ثبت نکرده باشد). زمان ثبت = همین الان."""
    s = get_signal(sid)
    if not s or s["status"] != "draft":
        return s
    if s.get("pub_price_manual") and s.get("pub_price"):
        storage.signals.update({"sid": sid, "status": "draft"}, set={"pub_price_at": now_iso()})
    else:
        p, src = await get_price(sym_of(s), force=True)
        if p:
            storage.signals.update({"sid": sid, "status": "draft"},
                                   set={"pub_price": p, "pub_price_at": now_iso(), "pub_price_src": src,
                                        "pub_price_manual": False})
    return get_signal(sid)


def set_draft_price(sid: str, actor: int, price):
    """price=None ⇒ برگشت به قیمت خودکار؛ وگرنه قیمت دستی ادمین."""
    s = need_signal(sid)
    if s["status"] != "draft":
        raise GoldError("err_bad_state", detail="فقط پیش‌نویس قابل ویرایش است")
    if price is None:
        storage.signals.update({"sid": sid, "status": "draft"}, set={"pub_price_manual": False})
    else:
        p = float(price)
        _, _lo, _hi = _PRICE_SETS.get(sym_of(s), _PRICE_SETS["XAUUSD"])
        if not _lo < p < _hi:
            raise GoldError("err_signal_format", detail=f"قیمت {SYMBOLS[sym_of(s)]['fa']} معتبر نیست")
        storage.signals.update({"sid": sid, "status": "draft"},
                               set={"pub_price": round(p, 2), "pub_price_at": now_iso(),
                                    "pub_price_src": "manual", "pub_price_manual": True})
    audit(actor, "signal.draft_price", sid, {"manual": price is not None})
    return get_signal(sid)


def member_price_line(snap: dict) -> Raw:
    """خط اول پیام سیگنال اعضا (خالی اگر قیمتی ثبت نشده)."""
    if not snap.get("pub_price"):
        return Raw("")
    return Raw(t("sig_price_line", name=Raw(SYMBOLS[sym_of(snap)]["fa"]), price=fmt_price(snap["pub_price"]),
                 at=fmt_dt(snap.get("pub_price_at"))) + "\n\n")


def admin_price_line(s: dict) -> Raw:
    """خط قیمت در پیش‌نمایش ادمین؛ با راهنمای مقایسه با تردینگ‌ویو."""
    if not s.get("pub_price"):
        return Raw(t("a_price_none", name=Raw(SYMBOLS[sym_of(s)]["fa"])))
    src = t("a_price_src_manual") if s.get("pub_price_manual") else t("a_price_src_auto", src=s.get("pub_price_src") or "—")
    return Raw(t("a_price_line", price=fmt_price(s["pub_price"]), at=fmt_dt(s.get("pub_price_at")), src=src))
