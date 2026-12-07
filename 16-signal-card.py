# -*- coding: utf-8 -*-
# ═══ 16-signal-card ═══
# کارت گرافیکی سیگنال (PNG) با Pillow — فشرده و افقی (۱۰۸۰×۵۶۰)، بدون مدل و بدون دیتای قیمت.
#   • اطلاعیه (کانال، پیش‌فرض): فقط «سیگنال جدید ثبت شد» + نماد و مهلت؛ هیچ جهت، پیپ، ریسک به ریوارد
#                            یا قیمتی نمایش داده نمی‌شود (channel_post_mode = notice).
#   • teaser (کانال):        جهت، فاصله‌ها به پیپ، ریسک به ریوارد؛ قیمت‌ها فقط با channel_show_levels.
#   • نسخه‌ی کامل (ربات):    همراه قیمت‌های ورود، حد ضرر و اهداف برای عضوِ مشارکت‌کننده.
# عکس دستی ادمین همیشه اولویت دارد؛ کارت فقط جای خالی را پر می‌کند.
#
# تنظیمات: auto_card، card_lang (fa/en/mix)، card_logo، card_watermark، card_frame، card_footer.
# فایل‌ها: logo.png و فونت‌ها (Vazirmatn-Regular.ttf و Vazirmatn-Bold.ttf) همه کنار بقیه‌ی فایل‌های پروژه، بدون پوشه.
# متن فارسی به شکل‌دهی نیاز دارد: arabic-reshaper + python-bidi، یا Pillow با raqm؛ اگر هیچ‌کدام
# یا فونت فارسی نبود، کارت خودکار انگلیسی می‌شود و چیزی خراب نمی‌شود.

from functools import lru_cache

try:
    from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageChops, features as _pil_features
    CARD_AVAILABLE = True
except ImportError:                                  # Pillow نصب نیست ⇒ کارت خاموش، ربات عادی کار می‌کند
    Image = ImageDraw = ImageFont = ImageFilter = ImageChops = _pil_features = None
    CARD_AVAILABLE = False

_CARD_W, _CARD_H, _CARD_SS = 1080, 560, 2           # اندازه‌ی خروجی و ضریب نرم‌سازی لبه‌ها
_CARD_C = {
    "bg_top": (10, 17, 30), "bg_bot": (19, 31, 54), "panel": (22, 34, 58), "line": (46, 62, 92),
    "text": (234, 238, 246), "muted": (140, 153, 176), "gold": (214, 178, 70),
    "buy": (34, 197, 94), "sell": (239, 68, 68), "dark": (8, 14, 26),
}
_CARD_FONT_DIRS = ("", "fonts", "/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/dejavu",
                   "/usr/share/fonts/TTF", "/Library/Fonts", "C:/Windows/Fonts")
_CARD_FA_REG, _CARD_FA_BOLD = ("Vazirmatn-Regular.ttf",), ("Vazirmatn-Bold.ttf",)
_CARD_FONT_REG = _CARD_FA_REG + ("Inter-Regular.ttf", "DejaVuSans.ttf", "Arial.ttf", "arial.ttf")
_CARD_FONT_BOLD = _CARD_FA_BOLD + ("Inter-Bold.ttf", "DejaVuSans-Bold.ttf", "Arialbd.ttf", "arialbd.ttf")
_CARD_ARABIC = re.compile(r"[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]")

# برچسب‌ها به تفکیک زبان. mix = عنوان‌های انگلیسی + توضیح فارسی؛ fa = همه فارسی؛ en = همه انگلیسی.
_CARD_TXT = {
    "en": dict(buy="BUY", sell="SELL", cap_buy="Gold / US Dollar", cap_sell="Gold / US Dollar",
               risk="RISK", reward="REWARD", rr="RISK : REWARD", sl="SL", entry="ENTRY", tp="TP",
               members="Members only", inbot="full levels in the bot", maxloss="max loss",
               valid="Valid until", note="Reference signal · trading involves risk",
               sym="SYMBOL", valid_short="VALID UNTIL", pub="PUBLISHED"),
    "mix": dict(buy="BUY", sell="SELL", cap_buy="سیگنال خرید طلا", cap_sell="سیگنال فروش طلا",
                risk="ریسک", reward="ریوارد", rr="ریسک به ریوارد", sl="SL", entry="ENTRY", tp="TP",
                members="ویژه اعضا", inbot="قیمت‌ها داخل ربات", maxloss="حداکثر ضرر",
                valid="اعتبار تا", note="سیگنال مرجع · معامله ریسک دارد",
                sym="نماد", valid_short="اعتبار تا", pub="زمان انتشار"),
    "fa": dict(buy="خرید", sell="فروش", cap_buy="سیگنال خرید طلا", cap_sell="سیگنال فروش طلا",
               risk="ریسک", reward="ریوارد", rr="ریسک به ریوارد", sl="حد ضرر", entry="ورود", tp="هدف",
               members="ویژه اعضا", inbot="قیمت‌ها داخل ربات", maxloss="حداکثر ضرر",
               valid="اعتبار تا", note="سیگنال مرجع · معامله ریسک دارد",
               sym="نماد", valid_short="اعتبار تا", pub="زمان انتشار"),
}

# متن‌های پیش‌فرض کارت اطلاعیه؛ هر کدام با تنظیم card_notice_* قابل‌تغییر است.
_CARD_NOTICE = {
    "en": dict(title="NEW SIGNAL", cap="ANNOUNCEMENT", foot="Announcement · trading involves risk",
               note="Direction, entry, stop loss and targets are available only inside the bot, for active members.",
               cta="GET IT IN THE BOT",
               warn="This post is only an announcement, not a trade signal. Do not trade before checking the full signal in the bot."),
    "fa": dict(title="سیگنال جدید", cap="اطلاعیه", foot="اطلاعیه · معامله ریسک دارد",
               note="جهت، ورود، حد ضرر و اهداف فقط داخل ربات و برای اعضای فعال نمایش داده می‌شود.",
               cta="دریافت سیگنال از ربات",
               warn="این پست فقط یک اطلاعیه است، نه سیگنال. قبل از دیدن سیگنال کامل در ربات معامله نکن."),
}
_CARD_NOTICE["mix"] = {**_CARD_NOTICE["fa"], "title": "NEW SIGNAL"}


def _card_notice_texts(data: dict, lang: str) -> dict:
    base = dict(_CARD_NOTICE[lang])
    cu = data.get("custom") or {}
    for key, short in (("card_notice_title", "title"), ("card_notice_note", "note"),
                       ("card_notice_cta", "cta"), ("card_notice_warn", "warn"),
                       ("card_notice_foot", "foot"), ("card_notice_cap", "cap")):
        if cu.get(key):
            base[short] = cu[key]
    return base


def _card_find_file(names, dirs=_CARD_FONT_DIRS):
    here = os.path.dirname(os.path.abspath(globals().get("__file__") or "."))
    for d in dirs:
        for base in ((d,) if os.path.isabs(d) else (os.path.join(here, d), os.path.join(os.getcwd(), d))):
            for n in names:
                p = os.path.join(base, n)
                if os.path.isfile(p):
                    return p
    return None


@lru_cache(maxsize=1)
def _card_shaper():
    """راه شکل‌دهی متن فارسی: 'raqm' (Pillow با raqm)، 'reshaper' (arabic-reshaper + python-bidi) یا None."""
    try:
        if CARD_AVAILABLE and _pil_features.check("raqm"):
            return "raqm", None, None
    except Exception:
        pass
    try:
        import arabic_reshaper as _ar
        try:
            from bidi import get_display as _gd
        except ImportError:
            from bidi.algorithm import get_display as _gd
        return "reshaper", _ar.reshape, _gd
    except Exception:
        return None, None, None


def card_persian_ok() -> bool:
    """فونت فارسی کنار فایل‌های پروژه هست و راهی برای شکل‌دهی حروف وجود دارد؟"""
    return bool(CARD_AVAILABLE and _card_find_file(_CARD_FA_REG) and _card_shaper()[0])


def card_diag() -> dict:
    """وضعیت لازمه‌ی کارت فارسی روی همین سرور (برای /cardcheck): Pillow، فونت، و راه شکل‌دهی حروف."""
    def _has(mod):
        try:
            __import__(mod)
            return True
        except Exception:
            return False
    return {"pillow": bool(CARD_AVAILABLE), "font": _card_find_file(_CARD_FA_REG),
            "shaper": _card_shaper()[0] if CARD_AVAILABLE else None,
            "reshaper_pkg": _has("arabic_reshaper"), "bidi_pkg": _has("bidi")}


def card_lang_of(value) -> str:
    v = str(value or "mix").strip().lower()
    v = v if v in _CARD_TXT else "mix"
    return v if v == "en" or card_persian_ok() else "en"


@lru_cache(maxsize=32)
def _card_font(size: int, bold: bool):
    """(فونت, آیا بولد جعلی لازم است). بدون هیچ فونتی، فونت داخلی Pillow."""
    path = _card_find_file(_CARD_FONT_BOLD if bold else _CARD_FONT_REG) or _card_find_file(_CARD_FONT_REG)
    if path:
        try:
            eng = ImageFont.Layout.RAQM if _card_shaper()[0] == "raqm" else ImageFont.Layout.BASIC
            return ImageFont.truetype(path, size, layout_engine=eng), False
        except OSError:
            pass
    return ImageFont.load_default(size=size), bold


def _card_prep(s: str) -> str:
    """متن فارسی را برای رسم آماده می‌کند (در حالت reshaper ترتیب بصری می‌سازد)."""
    kind, reshape, get_display = _card_shaper()
    if kind == "reshaper" and _CARD_ARABIC.search(s):
        return get_display(reshape(s))
    return s


@lru_cache(maxsize=4)
def _card_logo_image(size_px: int):
    """لوگو (logo.png) برش‌خورده و هم‌اندازه با ارتفاع size_px؛ None اگر فایل نباشد."""
    path = _card_find_file(("logo.png",), ("", "."))
    if not path or not CARD_AVAILABLE:
        return None
    try:
        im = Image.open(path).convert("RGBA")
        box = im.getchannel("A").point(lambda a: 255 if a > 12 else 0).getbbox()
        im = im.crop(box) if box else im
        h = size_px
        return im.resize((max(1, int(im.width * h / im.height)), h), Image.LANCZOS)
    except Exception:
        log.warning("خواندن logo.png ناموفق بود؛ بدون لوگو ادامه می‌دهیم")
        return None


# ══════════════════════════════════════════════════════════════════════
# داده‌ی کارت (در رشته‌ی اصلی ساخته می‌شود؛ رندر فقط Pillow است و به تنظیمات/پایگاه داده دست نمی‌زند)
# ══════════════════════════════════════════════════════════════════════
def card_data(snap: dict, with_prices: bool, notice: bool = False) -> dict:
    c = cfg()
    m = metrics_of(snap)
    levels = [{"name": "SL", "kind": "sl", "price": D(snap["sl"]), "pips": f"-{fmt_pips(m['risk'])}", "rr": None}]
    low, high = D(snap["entry_low"]), D(snap["entry_high"])
    levels.append({"name": "ENTRY", "kind": "entry", "price": D(snap["entry"]), "pips": "",
                   "rr": None, "range": f"{fmt_price(low)}–{fmt_price(high)}" if low != high else ""})
    for i, tp in enumerate(m["targets"], 1):
        levels.append({"name": f"TP{i}", "kind": "tp", "n": i, "price": tp["price"],
                       "pips": f"+{fmt_pips(tp['pips'])}", "rr": fmt_rr(tp["rr"])})
    last = m["targets"][-1] if m["targets"] else {"pips": 0}
    return {
        "sid": snap["sid"], "symbol": snap.get("symbol") or "XAUUSD", "buy": snap["direction"] == "BUY",
        "with_prices": bool(with_prices) and not notice, "notice": bool(notice), "levels": levels,
        "pub_time": fmt_time(snap.get("published_at") or now_iso()),
        "custom": {k_: str(c.get(k_) or "").strip() for k_ in ("card_notice_title", "card_notice_note",
                                                              "card_notice_cta", "card_notice_warn",
                                                              "card_notice_foot", "card_notice_cap")},
        "risk_pips": fmt_pips(m["risk"]), "reward_pips": fmt_pips(last["pips"]), "rr": fmt_rr(m["rr_last"]),
        "valid_until": fmt_time(snap.get("valid_until")) if snap.get("valid_until") else "",
        "stamp": fmt_dt(snap.get("published_at") or now_iso()), "tz": c.get("timezone", ""),
        "lang": card_lang_of(c.get("card_lang")), "logo": bool(c.get("card_logo", True)),
        "watermark": bool(c.get("card_watermark", True)), "frame": bool(c.get("card_frame", True)),
        "footer": str(c.get("card_footer") or "").strip(),
        "valid_label": str(c.get("card_valid_label") or "").strip(),
        "sig_note": str(c.get("card_sig_note") or "").strip(),
        "notice_rr": bool(c.get("card_notice_rr")),
    }


def card_layout_ys(prices: list, top: int, bottom: int, gap: int) -> list:
    """
    جای هر سطح روی یک محور (قیمت بالاتر ⇒ مختصات کوچک‌تر)، متناسب با قیمت؛
    فاصله‌ی دو سطح هرگز کمتر از gap نمی‌شود تا برچسب‌ها روی هم نیفتند. خروجی به ترتیب ورودی.
    برای محور افقی با قیمت بالاتر در راست، قیمت‌ها را منفی بدهید.
    """
    n = len(prices)
    if n == 0:
        return []
    gap = max(1, min(gap, (bottom - top) // max(n - 1, 1)))
    hi, lo = max(prices), min(prices)
    span = (hi - lo) or D(1)
    ys = [top + float((hi - p) / span) * (bottom - top) for p in prices]
    order = sorted(range(n), key=lambda i: ys[i])
    for a, b in zip(order, order[1:]):                       # از ابتدا: فشرده‌ها را به جلو هل بده
        ys[b] = max(ys[b], ys[a] + gap)
    if ys[order[-1]] > bottom:                               # سرریز از انتها ⇒ برگردان
        ys[order[-1]] = bottom
        for a, b in zip(reversed(order[1:]), reversed(order[:-1])):
            ys[b] = min(ys[b], ys[a] - gap)
    return [int(round(y)) for y in ys]


# ══════════════════════════════════════════════════════════════════════
# رندر
# ══════════════════════════════════════════════════════════════════════
def render_card(data: dict) -> bytes:
    """PNG کارت از خروجی card_data. بدون دسترسی به پایگاه داده؛ امن برای اجرا در thread."""
    if not CARD_AVAILABLE:
        raise RuntimeError("Pillow نصب نیست")
    S, W, H, C = _CARD_SS, _CARD_W, _CARD_H, _CARD_C
    k = lambda v: int(round(v * S))
    lang = card_lang_of(data.get("lang"))
    L = _CARD_TXT[lang]
    btc = str(data.get("symbol") or "").upper().startswith("BTC")
    if btc:                                                      # عنوان‌های مخصوص بیت‌کوین (بقیه‌ی برچسب‌ها مشترک)
        L = {**L, "cap_buy": "Bitcoin / US Dollar" if lang == "en" else "سیگنال خرید بیت‌کوین",
             "cap_sell": "Bitcoin / US Dollar" if lang == "en" else "سیگنال فروش بیت‌کوین"}
    full, buy = data["with_prices"], data["buy"]
    notice = bool(data.get("notice"))
    accent = C["gold"] if notice else (C["buy"] if buy else C["sell"])
    N = _card_notice_texts(data, lang)
    size = (W * S, H * S)

    def font(sz, bold):
        return _card_font(k(sz), bold)

    def tw(s, sz, bold=False):                                   # عرض متن به واحد طراحی
        f, _ = font(sz, bold)
        return f.getlength(_card_prep(s)) / S

    def text(dr, xy, s, sz, fill, bold=False, anchor="lm"):
        f, fake = font(sz, bold)
        dr.text((k(xy[0]), k(xy[1])), _card_prep(s), font=f, fill=fill, anchor=anchor,
                stroke_width=1 if fake else 0, stroke_fill=fill)

    def rrect(dr, box, r, fill=None, outline=None, width=2):
        dr.rounded_rectangle([k(box[0]), k(box[1]), k(box[2]), k(box[3])], radius=k(r), fill=fill,
                             outline=outline, width=k(width) if outline else 0)

    def glow(layer, box, r, color, blur, alpha):                 # درخشش نرم پشت یک کادر
        g = Image.new("RGBA", size, (0, 0, 0, 0))
        ImageDraw.Draw(g).rounded_rectangle([k(b) for b in box], radius=k(r), fill=color + (alpha,))
        return Image.alpha_composite(layer, g.filter(ImageFilter.GaussianBlur(k(blur))))

    def lock(dr, cx_, cy_, col):                                 # آیکون قفل
        rrect(dr, (cx_ - 20, cy_ - 4, cx_ + 20, cy_ + 28), 7, fill=col)
        dr.arc([k(cx_ - 13), k(cy_ - 28), k(cx_ + 13), k(cy_ + 6)], 180, 360, fill=col, width=k(6))
        dr.ellipse([k(cx_ - 4), k(cy_ + 6), k(cx_ + 4), k(cy_ + 14)], fill=C["dark"])

    def wrap(s_, sz, bold, maxw):                                # شکستن متن به خط‌های هم‌عرض
        out_, cur = [], ""
        for w_ in s_.split():
            trial = (cur + " " + w_).strip()
            if cur and tw(trial, sz, bold) > maxw:
                out_.append(cur); cur = w_
            else:
                cur = trial
        return out_ + ([cur] if cur else [])

    def watermark(im):                                           # واترمارک کم‌رنگ لوگو، فقط داخل پنل
        wm_logo = _card_logo_image(k(250)) if data.get("watermark", True) and data.get("logo", True) else None
        if wm_logo is None:
            return im
        wm = Image.new("RGBA", size, (0, 0, 0, 0))
        wm.alpha_composite(wm_logo, (k(540) - wm_logo.width // 2, k(374) - wm_logo.height // 2))
        clip = Image.new("L", size, 0)
        ImageDraw.Draw(clip).rounded_rectangle([k(b_) for b_ in TRACK], radius=k(26), fill=255)
        wm.putalpha(ImageChops.multiply(wm.getchannel("A").point(lambda v_: int(v_ * 0.09)), clip))
        return Image.alpha_composite(im, wm)

    # پس‌زمینه
    grad = Image.linear_gradient("L").resize(size)
    img = Image.composite(Image.new("RGB", size, C["bg_bot"]), Image.new("RGB", size, C["bg_top"]), grad).convert("RGBA")
    DIR = (40, 112, 392, 252)                                    # بنر جهت
    TRACK = (40, 272, 1040, 476)                                 # پنل سطوح
    if data.get("frame", True):
        img = glow(img, DIR, 28, accent, 10, 70)
    d = ImageDraw.Draw(img)

    # ── سربرگ: لوگو + نام برند + نماد ──
    x = 44
    logo = _card_logo_image(k(64)) if data.get("logo", True) else None
    if logo is not None:
        halo = Image.new("RGBA", size, (0, 0, 0, 0))
        halo.paste((255, 226, 150, 120), (k(x) - k(6), k(16) - k(6)), logo.getchannel("A").resize(
            (logo.width + k(12), logo.height + k(12)), Image.LANCZOS))
        img = Image.alpha_composite(img, halo.filter(ImageFilter.GaussianBlur(k(6))))
        img.alpha_composite(logo, (k(x), k(16)))
        d = ImageDraw.Draw(img)
        x += logo.width / S + 14
    else:
        d.polygon([(k(54), k(48)), (k(70), k(32)), (k(86), k(48)), (k(70), k(64))], fill=C["gold"])
        x = 102
    text(d, (x, 40), "AZADI VIP", 40, C["gold"], True)
    if btc:
        tagline = "PRIVATE BTC SIGNALS" if lang != "fa" else "سیگنال اختصاصی بیت‌کوین"
    else:
        tagline = "PRIVATE GOLD SIGNALS" if lang != "fa" else "سیگنال اختصاصی طلا"
    text(d, (x + 2, 74), tagline, 18, C["muted"], lang == "en")
    text(d, (1036, 38), data["symbol"], 36, C["text"], True, "rm")
    text(d, (1036, 76), data["sid"], 22, C["muted"], False, "rm")

    # ── اطلاعیه (کانال): بدون جهت، پیپ، ریسک به ریوارد و قیمت ──
    if notice:
        rrect(d, DIR, 26, fill=C["panel"], outline=accent, width=3)
        lock(d, 86, 170, C["gold"])
        tfont = 46
        while tfont > 26 and tw(N["title"], tfont, True) > 238:
            tfont -= 2
        text(d, (126, 158), N["title"], tfont, C["gold"], True)
        text(d, (126, 214), N["cap"], 22, C["muted"], False)
        pub_t = data.get("pub_time", "")
        if data.get("notice_rr"):                                # فقط ریسک، ریوارد و ریسک به ریوارد؛ جهت و قیمت مخفی
            tiles = ((L["valid_short"], data["valid_until"] or "—", C["muted"]),
                     (L["risk"], f"{data['risk_pips']} pips", C["sell"]),
                     (L["reward"], f"{data['reward_pips']} pips", C["buy"]), (L["rr"], data["rr"], C["gold"]))
            x0, gap_t, tile_w = 420, 10, 148
        else:
            tiles = ((L["sym"], data["symbol"], C["gold"]), (L["valid_short"], data["valid_until"] or "—", C["buy"]),
                     (L["pub"], pub_t or "—", C["muted"]))
            x0, gap_t, tile_w = 420, 14, 198
        for i, (label, value, col) in enumerate(tiles):
            x1 = x0 + i * (tile_w + gap_t)
            rrect(d, (x1, 112, x1 + tile_w, 252), 22, fill=C["panel"])
            d.rectangle([k(x1 + 16), k(112), k(x1 + 16 + 44), k(116)], fill=col)
            lf, vf = 22 if lang != "en" else 20, 36
            while lf > 12 and tw(label, lf, True) > tile_w - 28:
                lf -= 1
            while vf > 18 and tw(value, vf, True) > tile_w - 28:
                vf -= 1
            text(d, (x1 + 16, 158), label, lf, C["muted"], True)
            text(d, (x1 + 16, 210), value, vf, C["text"], True)
        rrect(d, TRACK, 26, fill=C["panel"])
        img = watermark(img)
        d = ImageDraw.Draw(img)
        right = lang != "en"
        nx = 740 if right else 150
        for j, ln in enumerate(wrap(N["note"], 25, True, 570)[:2]):
            text(d, (nx, 312 + j * 36), ln, 25, C["text"], True, "rm" if right else "lm")
        rrect(d, (780, 300, 1008, 366), 33, fill=C["gold"])
        cf = 24
        while cf > 16 and tw(N["cta"], cf, True) > 200:
            cf -= 1
        text(d, (894, 333), N["cta"], cf, C["dark"], True, "mm")
        d.line([k(64), k(398), k(1016), k(398)], fill=C["line"], width=k(2))
        d.ellipse([k(66), k(414), k(98), k(446)], fill=C["sell"])
        text(d, (82, 430), "!", 24, C["text"], True, "mm")
        for j, ln in enumerate(wrap(N["warn"], 21, False, 880)[:2]):
            text(d, (112 if not right else 1012, 420 + j * 28), ln, 21, C["muted"], False, "lm" if not right else "rm")
    else:
        # ── بنر جهت ──
        rrect(d, DIR, 26, fill=C["panel"], outline=accent, width=3)
        cx, cy = 92, 164
        tri = [(cx - 28, cy + 20), (cx + 28, cy + 20), (cx, cy - 24)] if buy else \
              [(cx - 28, cy - 20), (cx + 28, cy - 20), (cx, cy + 24)]
        d.polygon([(k(px), k(py)) for px, py in tri], fill=accent)
        text(d, (136, 160 if lang != "fa" else 154), L["buy"] if buy else L["sell"], 76 if lang != "fa" else 58, accent, True)
        text(d, (136, 224), L["cap_buy"] if buy else L["cap_sell"], 22, C["muted"], False)

        # ── سه کاشی ──
        tiles = ((L["risk"], f"{data['risk_pips']} pips", C["sell"]), (L["reward"], f"{data['reward_pips']} pips", C["buy"]),
                 (L["rr"], data["rr"], C["gold"]))
        x0, gap_t, tile_w = 420, 14, 198
        for i, (label, value, col) in enumerate(tiles):
            x1 = x0 + i * (tile_w + gap_t)
            rrect(d, (x1, 112, x1 + tile_w, 252), 22, fill=C["panel"])
            d.rectangle([k(x1 + 20), k(112), k(x1 + 20 + 44), k(116)], fill=col)
            text(d, (x1 + 20, 158), label, 22 if lang != "en" else 20, C["muted"], True)
            text(d, (x1 + 20, 210), value, 36, C["text"], True)

        # ── پنل سطوح: محور افقی؛ قیمت بالاتر سمت راست ──
        rrect(d, TRACK, 26, fill=C["panel"])
        levels = data["levels"]
        L0, R0 = TRACK[0] + 96, TRACK[2] - 96
        xs = card_layout_ys([-lv["price"] for lv in levels], L0, R0, 150)
        xs_of = {id(lv): px for lv, px in zip(levels, xs)}
        x_sl = next(px for lv, px in zip(levels, xs) if lv["kind"] == "sl")
        x_en = next(px for lv, px in zip(levels, xs) if lv["kind"] == "entry")
        tp_x = [px for lv, px in zip(levels, xs) if lv["kind"] == "tp"]
        x_far = (max(tp_x) if buy else min(tp_x)) if tp_x else x_en
        LY = 372                                                      # y خط محور

        img = watermark(img)
        d = ImageDraw.Draw(img)

        text(d, (68, 296), "PRICE MAP" if lang == "en" else ("نقشه‌ی سطوح" if lang == "fa" else "LEVELS"), 18, C["muted"], True)
        zones = Image.new("RGBA", size, (0, 0, 0, 0))                 # ناحیه‌ی ریسک و سود روی محور
        zd = ImageDraw.Draw(zones)
        zd.rounded_rectangle([k(min(x_sl, x_en)), k(LY - 7), k(max(x_sl, x_en)), k(LY + 7)], radius=k(7), fill=C["sell"] + (150,))
        zd.rounded_rectangle([k(min(x_en, x_far)), k(LY - 7), k(max(x_en, x_far)), k(LY + 7)], radius=k(7), fill=C["buy"] + (150,))
        img = Image.alpha_composite(img, zones)
        d = ImageDraw.Draw(img)

        for lv in levels:
            px = xs_of[id(lv)]
            col = {"sl": C["sell"], "entry": C["gold"], "tp": C["buy"]}[lv["kind"]]
            name = L["sl"] if lv["kind"] == "sl" else L["entry"] if lv["kind"] == "entry" else \
                (L["tp"] + (f" {lv['n']}" if lang == "fa" else str(lv["n"])))
            cw = max(66, tw(name, 22, True) + 30)
            rrect(d, (px - cw / 2, 312, px + cw / 2, 346), 12, fill=col)
            text(d, (px, 329), name, 22, C["dark"], True, "mm")
            d.line([k(px), k(346), k(px), k(LY - 11)], fill=col, width=k(2))
            d.ellipse([k(px - 11), k(LY - 11), k(px + 11), k(LY + 11)], fill=col, outline=C["panel"], width=k(3))
            if lv["kind"] == "entry":
                main = fmt_price(lv["price"]) if full else L["members"]
                sub = lv["range"] if full else L["inbot"]
            elif full:
                main = fmt_price(lv["price"])
                sub = f"{lv['pips']} pips" + (f" · {lv['rr']}" if lv["rr"] else "")
            else:
                main = f"{lv['pips']} pips"
                sub = f"R:R {lv['rr']}" if lv["rr"] else L["maxloss"]
            text(d, (px, 408), main, 30 if (full or lv["kind"] != "entry") else 24, C["text"], True, "mm")
            text(d, (px, 442), sub, 18, C["muted"], False, "mm")


    # ── پاورقی ──
    def fit(s_, sz, bold, maxw, min_sz=12):                    # متن بلند را کوچک می‌کند تا از قاب بیرون نزند
        while sz > min_sz and tw(s_, sz, bold) > maxw:
            sz -= 1
        return sz
    if data["valid_until"]:
        vtxt = f"{data.get('valid_label') or L['valid']} {data['valid_until']}"
        text(d, (44, 504), vtxt, fit(vtxt, 28, True, 430), C["gold"], True)
    text(d, (44, 538), f"{data['stamp']}  {data['tz']}".strip(), 18, C["muted"])
    ftxt = data.get("footer") or "AZADI VIP"
    text(d, (1036, 504), ftxt, fit(ftxt, 24, True, 560), C["muted"], True, "rm")
    ntxt = N["foot"] if notice else (data.get("sig_note") or L["note"])
    text(d, (1036, 538), ntxt, fit(ntxt, 17, False, 560), C["muted"], False, "rm")

    # ── قاب طلایی ──
    if data.get("frame", True):
        rrect(d, (6, 6, W - 6, H - 6), 30, outline=C["gold"] + (200,), width=2)

    out = io.BytesIO()
    img.convert("RGB").resize((W, H), Image.LANCZOS).save(out, "PNG", optimize=True)
    return out.getvalue()


def make_card_png(snap: dict, with_prices: bool, notice: bool = False) -> Optional[bytes]:
    """بایت‌های PNG یا None (خطا هرگز مانع انتشار یا مشارکت نمی‌شود)."""
    try:
        return render_card(card_data(snap, with_prices, notice))
    except Exception:
        log.exception("ساخت کارت سیگنال ناموفق بود؛ بدون کارت ادامه می‌دهیم")
        return None


async def card_for(snap: dict, with_prices: bool, notice: bool = False) -> Optional[bytes]:
    """کارت را بدون بلوکه‌کردن حلقه‌ی ربات می‌سازد؛ خاموش یا ناموجود ⇒ None."""
    if not CARD_AVAILABLE or not cfg().get("auto_card", True):
        return None
    try:
        data = card_data(snap, with_prices, notice)              # خواندن تنظیمات در رشته‌ی اصلی
        return await asyncio.to_thread(render_card, data)        # رسم تصویر در thread
    except Exception:
        log.exception("ساخت کارت سیگنال ناموفق بود؛ بدون کارت ادامه می‌دهیم")
        return None
