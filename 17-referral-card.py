# -*- coding: utf-8 -*-
# ═══ 17-referral-card ═══
# دو کارت اختصاصی کاربر روی یک قالب مشترک (referral-card-bg.png):
#   ۱) کارت «حساب من»   ← مشخصات و تنظیمات حساب (موجودی، لات، کارمزد)
#   ۲) کارت «پورسانت»   ← آمار معرفی‌ها و درآمد دلاری
# کارت‌ها از قبل ساخته و فقط به‌صورت file_id تلگرام ذخیره می‌شوند؛ هنگام استفاده فقط file_id ارسال می‌شود.

from io import BytesIO as _RefBytesIO
from functools import lru_cache as _ref_lru
import hashlib as _ref_hashlib
import json as _ref_json
import asyncio as _ref_asyncio

_REF_CARD_VER = "v3"
_REF_W, _REF_H, _REF_S = 1080, 560, 2          # اندازه نهایی کارت؛ ساخت با کیفیت ۲ برابر و کوچک‌سازی با همان نسبت (بدون کشیدگی)
_REF_RING = (217, 266, 168)                    # مرکز و شعاع داخلی حلقه طلایی قالب در اندازه نهایی (x, y, r)

_REF_GOLD = (232, 192, 98)
_REF_GOLD_SOFT = (170, 130, 58)
_REF_WHITE = (247, 249, 252)
_REF_MUTED = (182, 196, 216)
_REF_LINE = (66, 86, 114)


@_ref_lru(maxsize=1)
def _ref_base_bg():
    """قالب مرجع را بدون کشیدگی به اندازه کارت درمی‌آورد: دایره‌ی چپ + نمودار/شبکه‌ی راست، با اتصال نرم در وسط."""
    S, W, H = _REF_S, _REF_W * _REF_S, _REF_H * _REF_S
    path = _card_find_file(("referral-card-bg.png",), ("", "."))
    if path:
        try:
            src = Image.open(path).convert("RGB")
            src = src.resize((int(round(src.width * H / src.height)), H), Image.LANCZOS)
            half, ov = W // 2, 80 * S // 2
            out = Image.new("RGB", (W, H))
            out.paste(src.crop((0, 0, half + ov, H)), (0, 0))
            right = src.crop((src.width - half - ov, 0, src.width, H))
            mask = Image.new("L", (right.width, H), 255)
            grad = Image.new("L", (2 * ov, 1))
            grad.putdata([int(255 * i / (2 * ov - 1)) for i in range(2 * ov)])
            mask.paste(grad.resize((2 * ov, H)), (0, 0))
            out.paste(right, (half - ov, 0), mask)
            return out
        except Exception:
            log.warning("خواندن referral-card-bg.png ناموفق بود؛ قالب ساده جایگزین می‌شود")
    out = Image.new("RGB", (W, H), (5, 13, 27))
    ImageDraw.Draw(out).rounded_rectangle((24 * S, 24 * S, W - 24 * S, H - 24 * S), radius=34 * S,
                                          outline=_REF_GOLD_SOFT, width=2 * S)
    return out


class _RefPen:
    def __init__(self, img):
        self.img, self.d, self.S = img, ImageDraw.Draw(img), _REF_S

    def k(self, x):
        return int(round(x * self.S))

    def font(self, sz, bold=False):
        return _card_font(self.k(sz), bold)[0]

    def txt(self, x, y, value, sz, color, bold=False, anchor="mm", maxw=None):
        s = _card_prep(str(value))
        while maxw and sz > 12 and self.d.textlength(s, font=self.font(sz, bold)) > self.k(maxw):
            sz -= 1
        self.d.text((self.k(x), self.k(y)), s, font=self.font(sz, bold), fill=color, anchor=anchor)

    def hline(self, x1, x2, y, color=_REF_LINE, w=1):
        self.d.line((self.k(x1), self.k(y), self.k(x2), self.k(y)), fill=color, width=self.k(w))

    def vline(self, x, y1, y2, color=_REF_LINE, w=1):
        self.d.line((self.k(x), self.k(y1), self.k(x), self.k(y2)), fill=color, width=self.k(w))


def _ref_new_card(avatar_bytes: bytes):
    """قالب + آواتار کاملاً گرد داخل حلقه‌ی طلایی + لوگوی رسمی."""
    S = _REF_S
    img = _ref_base_bg().copy()
    cx, cy, r = (v * S for v in _REF_RING)
    avatar = None
    if avatar_bytes:
        try:
            avatar = Image.open(_RefBytesIO(avatar_bytes)).convert("RGB")
        except Exception:
            avatar = None
    if avatar is None:
        avatar = Image.new("RGB", (600, 600), (19, 34, 54))
        ad = ImageDraw.Draw(avatar)
        ad.ellipse((224, 108, 376, 260), fill=(112, 132, 157))
        ad.rounded_rectangle((144, 290, 456, 570), radius=140, fill=(112, 132, 157))
    side = min(avatar.size)
    avatar = avatar.crop(((avatar.width - side) // 2, (avatar.height - side) // 2,
                          (avatar.width + side) // 2, (avatar.height + side) // 2)).resize((r * 2, r * 2), Image.LANCZOS)
    mask = Image.new("L", (r * 8, r * 8), 0)                       # ماسک با کیفیت ۴ برابر ⇒ لبه‌ی گرد و نرم
    ImageDraw.Draw(mask).ellipse((0, 0, r * 8 - 1, r * 8 - 1), fill=255)
    img.paste(avatar, (cx - r, cy - r), mask.resize((r * 2, r * 2), Image.LANCZOS))
    ImageDraw.Draw(img).ellipse((cx - r, cy - r, cx + r, cy + r), outline=(245, 214, 147), width=2 * S)
    logo = _card_logo_image(72 * S)
    if logo:
        img.paste(logo, (1030 * S - logo.width, 104 * S), logo)
    return img


def _ref_png(img) -> bytes:
    """JPEG نهایی با همان نسبت ساخت؛ کشیدگی/بیضی‌شدن ندارد."""
    out = _RefBytesIO()
    img.convert("RGB").resize((_REF_W, _REF_H), Image.LANCZOS).save(
        out, format="JPEG", quality=92, optimize=False, progressive=False, subsampling=0)
    return out.getvalue()


def _ref_identity(u: dict):
    name = (u.get("full_name") or "عضو Azadi VIP").strip()
    username = ("@" + u.get("username", "").strip()) if u.get("username") else "نام کاربری ثبت نشده"
    return name, username


def _ref_header(p: _RefPen, right_title: str, footer: str):
    p.txt(450, 62, "AZADI VIP", 24, _REF_GOLD, True, "lm")
    p.txt(1030, 62, right_title, 19, _REF_MUTED, True, "rm")
    p.hline(450, 1030, 92)
    p.txt(1030, 516, footer, 16, _REF_MUTED, True, "rm")


def _ref_cols():
    return (937, 742, 547)       # راست ← چپ؛ هر ستون ۱۹۵ پیکسل


def render_account_card(u: dict, avatar_bytes: bytes = b"") -> bytes:
    """کارت «حساب من»: هویت + موجودی اولیه، لات ثابت، درصد کارمزد + وضعیت."""
    if not CARD_AVAILABLE:
        raise RuntimeError("Pillow نصب نیست")
    p = _RefPen(_ref_new_card(avatar_bytes))
    _ref_header(p, "ACCOUNT PROFILE", "AZADI VIP  •  MEMBER ACCOUNT")
    name, username = _ref_identity(u)
    p.txt(450, 150, name[:34], 44, _REF_WHITE, True, "lm", maxw=500)
    p.txt(450, 206, username[:42], 28, _REF_MUTED, False, "lm", maxw=500)
    p.txt(450, 248, f"شناسه کاربری  |  {u.get('uid', '—')}", 24, _REF_MUTED, False, "lm", maxw=500)
    p.hline(450, 1030, 284)
    bal = u.get("verified_balance", u.get("declared_balance"))
    fields = [
        ("درصد کارمزد", fmt_pct(u.get("fee_pct")) if u.get("fee_pct") not in (None, "") else "ثبت نشده", _REF_WHITE),
        ("لات ثابت", fmt_lot(u.get("lot")) if u.get("lot") not in (None, "") else "ثبت نشده", _REF_GOLD),
        ("موجودی اولیه حساب", fmt_money(bal) if bal not in (None, "") else "ثبت نشده", _REF_WHITE),
    ]
    for x, (label, value, color) in zip(_ref_cols(), fields):
        p.txt(x, 330, label, 23, _REF_MUTED, True, maxw=185)
        p.txt(x, 384, value, 40, color, True, maxw=185)
    for x in (640, 838):
        p.vline(x, 308, 408)
    p.hline(450, 1030, 432)
    status = "همکار تأییدشده" if u.get("approved_at") or u.get("status") in ("approved", "active") \
        or u.get("validation") == "approved" else "پروفایل همکاری"
    _ref_pill(p, 450, 478, status)
    return _ref_png(p.img)


def _ref_pill(p: _RefPen, x, y, text, sz=24):
    s = _card_prep(text)
    w = p.d.textlength(s, font=p.font(sz, True)) / p.S + 62
    p.d.rounded_rectangle((p.k(x), p.k(y - 23), p.k(x + w), p.k(y + 23)), radius=p.k(23),
                          fill=(24, 33, 48), outline=_REF_GOLD_SOFT, width=p.k(1.5))
    p.d.ellipse((p.k(x + 16), p.k(y - 7), p.k(x + 30), p.k(y + 7)), fill=_REF_GOLD)
    p.txt(x + 44, y, text, sz, _REF_GOLD, True, "lm")


def render_income_card(u: dict, st: dict, pct, avatar_bytes: bytes = b"") -> bytes:
    """کارت «پورسانت و درآمد دلاری»: آمار معرفی‌ها و وضعیت پورسانت."""
    if not CARD_AVAILABLE:
        raise RuntimeError("Pillow نصب نیست")
    p = _RefPen(_ref_new_card(avatar_bytes))
    _ref_header(p, "PARTNER INCOME", "AZADI VIP  •  REFERRAL & EARNINGS")
    name, username = _ref_identity(u)
    p.txt(450, 134, name[:34], 42, _REF_WHITE, True, "lm", maxw=500)
    p.txt(450, 178, f"{username}  |  {u.get('uid', '—')}", 24, _REF_MUTED, False, "lm", maxw=500)
    p.hline(450, 1030, 210)
    rows = [
        (248, 296, [("کل معرفی‌شده‌ها", str(st["invited"]), _REF_WHITE),
                    ("تریدرهای فعال", str(st["active"]), _REF_WHITE),
                    ("درصد پورسانت", fmt_pct(pct), _REF_GOLD)]),
        (372, 420, [("در انتظار پرداخت", fmt_money(st["pending"]), _REF_WHITE),
                    ("آماده تسویه", fmt_money(st["payable"]), _REF_GOLD),
                    ("تسویه‌شده", fmt_money(st["paid"]), _REF_WHITE)]),
    ]
    for ly, vy, fields in rows:
        for x, (label, value, color) in zip(_ref_cols(), fields):
            p.txt(x, ly, label, 22, _REF_MUTED, True, maxw=185)
            p.txt(x, vy, value, 38, color, True, maxw=185)
        for x in (640, 838):
            p.vline(x, ly - 22, vy + 26)
    p.hline(450, 1030, 334)
    p.hline(450, 1030, 458)
    p.txt(450, 490, "محاسبه و تسویه روزانه", 21, _REF_GOLD, True, "lm")
    return _ref_png(p.img)


# ══════════════════════════════════════════════════════════════════════
# ساخت پیش‌اپیش، آرشیو در تلگرام (file_id) و کش
# ══════════════════════════════════════════════════════════════════════
_REF_AVATAR_CACHE = {}
_REF_BUILD_TASKS = {}
_REF_BACKGROUND_TASKS = set()


def _ref_cache_put(cache: dict, key, value, limit: int = 256):
    cache[key] = value
    while len(cache) > limit:
        cache.pop(next(iter(cache)))


def _ref_hash(payload: dict) -> str:
    raw = _ref_json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return _ref_hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _ref_account_key(u: dict) -> str:
    fp = _ref_hash({"v": _REF_CARD_VER, "uid": int(u["uid"]), "n": u.get("full_name") or "", "un": u.get("username") or "",
                    "vb": u.get("verified_balance"), "db": u.get("declared_balance"),
                    "lot": u.get("lot"), "fee": u.get("fee_pct")})
    return f"acct:{int(u['uid'])}:{fp}"


def _ref_income_key(u: dict, st: dict, pct) -> str:
    fp = _ref_hash({"v": _REF_CARD_VER, "uid": int(u["uid"]), "n": u.get("full_name") or "", "un": u.get("username") or "",
                    "st": {k: str(v) for k, v in st.items()}, "pct": str(pct)})
    return f"income:{int(u['uid'])}:{fp}"


async def _ref_get_avatar(bot, uid: int, force: bool = False) -> bytes:
    if not force:
        cached = _REF_AVATAR_CACHE.get(uid)
        if cached is not None:
            return cached
    avatar = b""
    try:
        async def _fetch_avatar():
            photos = await bot.get_user_profile_photos(uid, limit=1)
            if photos and photos.total_count and photos.photos:
                tg_file = await bot.get_file(photos.photos[0][-1].file_id)
                return bytes(await tg_file.download_as_bytearray())
            return b""
        avatar = await _ref_asyncio.wait_for(_fetch_avatar(), timeout=4.0)
    except Exception as e:
        log.info("دریافت آواتار انجام نشد؛ از تصویر جایگزین استفاده می‌شود: %s", e)
    _ref_cache_put(_REF_AVATAR_CACHE, uid, avatar)
    return avatar


async def _ref_card_file_id(bot, key: str, u: dict, render, caption: str):
    row = storage.media_assets.get({"key": key})
    if row and row.get("file_id"):
        return row["file_id"]
    task = _REF_BUILD_TASKS.get(key)
    if task is None or task.done():
        async def _build():
            avatar = await _ref_get_avatar(bot, int(u["uid"]))
            card = await _ref_asyncio.to_thread(render, avatar)
            return await media_file_id(bot, key, card, caption=caption)
        task = _ref_asyncio.create_task(_build())
        _REF_BUILD_TASKS[key] = task
    try:
        return await task
    finally:
        if _REF_BUILD_TASKS.get(key) is task and task.done():
            _REF_BUILD_TASKS.pop(key, None)


async def account_profile_card(bot, u: dict):
    """file_id کارت «حساب من»."""
    return await _ref_card_file_id(bot, _ref_account_key(u), u, lambda av: render_account_card(u, av),
                                   f"آرشیو کارت حساب کاربر {u['uid']}")


async def referral_profile_card(bot, u: dict):
    """file_id کارت «پورسانت و درآمد دلاری»."""
    st, pct = referral_stats(u["uid"]), cfg()["referral_pct"]
    return await _ref_card_file_id(bot, _ref_income_key(u, st, pct), u, lambda av: render_income_card(u, st, pct, av),
                                   f"آرشیو کارت پورسانت کاربر {u['uid']}")


async def prebuild_referral_card(bot, u: dict):
    """هر دو کارت کاربر را از قبل می‌سازد و در دیتابیس فقط file_id نگه می‌دارد."""
    if not (u.get("validation") == "approved" or u.get("approved_at")):
        return
    await account_profile_card(bot, u)
    await referral_profile_card(bot, u)


async def warmup_referral_cards(bot):
    """در شروع ربات، کارت اعضای تأییدشده‌ای که هنوز نسخه‌ی ذخیره‌شده ندارند آرام و پس‌زمینه ساخته می‌شود."""
    for u in storage.users.find({}):
        try:
            if u.get("validation") == "approved" or u.get("approved_at"):
                await prebuild_referral_card(bot, u)
                await _ref_asyncio.sleep(0.3)
        except Exception:
            log.exception("پیش‌ساخت کارت کاربر %s ناموفق بود", u.get("uid"))


def schedule_referral_card_refresh(uid: int):
    """بعد از تغییر مشخصات یا آمار پورسانت، ساخت نسخه‌ی جدید را بدون معطل‌کردن handler صف می‌کند."""
    loop = globals().get("bot_loop")
    bot = globals().get("bot_instance")
    if loop is None or bot is None or loop.is_closed():
        return
    def _schedule():
        try:
            user = get_user(int(uid))
            if user:
                task = _ref_asyncio.create_task(prebuild_referral_card(bot, user))
                _REF_BACKGROUND_TASKS.add(task)
                task.add_done_callback(_REF_BACKGROUND_TASKS.discard)
        except Exception:
            log.exception("صف‌کردن به‌روزرسانی کارت‌ها ناموفق بود")
    try:
        loop.call_soon_threadsafe(_schedule)
    except RuntimeError:
        pass
