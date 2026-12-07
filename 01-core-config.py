# -*- coding: utf-8 -*-
# ═══ 01-core-config ═══
# متغیرهای محیطی، تنظیمات قابل‌تغییر (با مقدار پیش‌فرض)، نقش‌ها و ابزارهای مشترک.

import os, sys, re, csv, io, json, time, hmac, hashlib, uuid, asyncio, logging, threading, copy
from functools import wraps
import html as _html
from datetime import datetime, timedelta, timezone, date, time as dtime
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation
from typing import Optional, Any
from zoneinfo import ZoneInfo

from flask import Flask, Response, request, jsonify
from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup, Bot,
    BotCommand, BotCommandScopeChat, BotCommandScopeDefault,
)
from telegram.constants import ParseMode
from telegram.error import BadRequest, Forbidden, RetryAfter, TelegramError
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    ContextTypes, MessageHandler, filters,
)

try:
    from pymongo import MongoClient, ASCENDING, DESCENDING
    from pymongo.errors import DuplicateKeyError
except ImportError:                      # حالت حافظه (توسعه/تست)
    MongoClient = None
    DuplicateKeyError = Exception
    ASCENDING, DESCENDING = 1, -1

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
    level=logging.INFO, stream=sys.stdout,
)
log = logging.getLogger("AzadiVip")

PRODUCT_NAME = "Azadi Vip"
CONSENT_VERSION = "1.2"          # نسخه جدید متن قوانین و تعهدات عضویت


# ══════════════════════════════════════════════════════════════════════
# ENV
# ══════════════════════════════════════════════════════════════════════
def _ids(raw: str) -> set:
    return {int(x) for x in (raw or "").replace(" ", "").split(",") if x.strip().lstrip("-").isdigit()}

BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
MONGODB_URI = os.environ.get("MONGODB_URI", "").strip()
API_HOST = os.environ.get("API_HOST", "0.0.0.0")
API_PORT = int(os.environ.get("PORT", os.environ.get("API_PORT", "8000")))
ADMIN_API_TOKEN = os.environ.get("ADMIN_API_TOKEN", "").strip()
# وب‌هوک: آدرس عمومی سرویس (در Render خودکار از RENDER_EXTERNAL_URL خوانده می‌شود).
# اگر هیچ‌کدام نبود (مثلاً اجرای محلی)، ربات خودکار روی پولینگ می‌ماند.
WEBHOOK_URL = (os.environ.get("WEBHOOK_URL") or os.environ.get("RENDER_EXTERNAL_URL") or "").strip().rstrip("/")
WEBHOOK_SECRET = hashlib.sha256(("gp-webhook:" + BOT_TOKEN).encode()).hexdigest()[:32]   # از توکن ساخته می‌شود؛ متغیر جدید لازم نیست

OWNER_IDS = _ids(os.environ.get("ADMIN_IDS", ""))        # دسترسی کامل
REVIEWER_IDS = _ids(os.environ.get("REVIEWER_IDS", ""))  # اعتبارسنجی، استثنا، درخواست‌ها
CHANNEL_ID = os.environ.get("AZADI_CHANNEL_ID", os.environ.get("GOLD_CHANNEL_ID", "")).strip()  # نام قدیمی برای سازگاری پذیرفته می‌شود
SUPPORT_CONTACT = os.environ.get("SUPPORT_CONTACT", "").strip()
CHANNEL_JOIN_LINK = os.environ.get("CHANNEL_JOIN_LINK", "").strip()   # لینک عضویت کانال (برای کانال خصوصی؛ کانال عمومی خودکار از یوزرنیم ساخته می‌شود)
BOT_USERNAME = os.environ.get("BOT_USERNAME", "").strip().lstrip("@")   # در استارت از get_me پر می‌شود

# نقش‌ها → مجوزها (سطح‌بندی دسترسی ادمین‌ها، بخش ۱۸ مشخصات)
ROLE_PERMS = {
    "owner": {"*"},
    "reviewer": {"view", "validate", "exceptions", "requests"},
}


# ══════════════════════════════════════════════════════════════════════
# SETTINGS — همه با /set از ربات یا از API قابل تغییرند (بدون دیپلوی)
# (نوع، پیش‌فرض، توضیح)  نوع‌ها: float int bool str float?  (float? = می‌تواند خالی باشد)
# ══════════════════════════════════════════════════════════════════════
SETTINGS_SCHEMA = {
    # گروه‌های کارمزدی (بخش ۳.۳) — مبنا: لات ثابت عضو (پیش‌فرض) یا موجودی تأییدشده
    "fee_basis":         ("str",    "lot", "مبنای گروه کارمزدی: lot = بر اساس لات ثابت عضو (پیش‌فرض) | balance = بر اساس موجودی تأییدشده. مثال: /set fee_basis lot"),
    "fee_lot_tier1_max": ("float",  0.05,  "[مبنای لات] سقف گروه اول؛ لات تا و شامل این عدد"),
    "fee_lot_tier2_max": ("float",  0.30,  "[مبنای لات] سقف گروه دوم؛ لات تا و شامل این عدد (بالاتر = گروه سوم)"),
    "fee_tier1_max":     ("float",  100.0, "[مبنای موجودی] سقف گروه اول؛ موجودی کمتر از این عدد"),
    "fee_tier2_max":     ("float",  500.0, "[مبنای موجودی] سقف گروه دوم؛ موجودی تا و شامل این عدد"),
    "fee_pct_low":       ("float",  30.0,  "درصد سهم مجموعه برای گروه اول (لات کم)"),
    "fee_pct_mid":       ("float",  20.0,  "درصد سهم مجموعه برای گروه دوم"),
    "fee_pct_high":      ("float",  10.0,  "درصد سهم مجموعه برای گروه سوم (لات بالا)"),
    # لات ثابت
    "lot_min":           ("float",  0.01,  "کمترین لات مجاز"),
    "lot_max":           ("float",  1.00,  "بیشترین لات مجاز"),
    "lot_step":          ("float",  0.01,  "گام لات"),
    "lot_min_per_1000":  ("float?", 0.02,  "کمترین لات به ازای هر ۱۰۰۰ دلار موجودی (خالی = بدون محدودیت). مثال: با ۰٫۰۲ و موجودی ۱۰۰۰ دلار، لات کمتر از ۰٫۰۲ مجاز نیست"),
    "lot_max_per_1000":  ("float?", 0.10,  "سقف لات به ازای هر ۱۰۰۰ دلار موجودی برای مدیریت سرمایه (خالی = بدون محدودیت). مثال: با ۰٫۱۰ و موجودی ۱۰۰۰ دلار، لات بیشتر از ۰٫۱۰ مجاز نیست"),
    # محاسبه مرجع
    "contract_size":     ("float",  100.0, "اونس در هر لات XAUUSD"),
    "ref_cost_per_lot":  ("float",  0.0,   "هزینه مرجع (اسپرد/کمیسیون) به دلار برای هر لات در هر معامله"),
    # بیت‌کوین (BTCUSD) — حجم هر عضو برای سیگنال بیت‌کوین خودکار از لات طلای خودش ساخته می‌شود
    "btc_auto_lot":      ("bool",   True,  "تنظیم خودکار حجم سیگنال بیت‌کوین برای هر عضو: ریسک دلاری سیگنال BTC ≈ ریسک دلاری یک سیگنال طلا با همان لات عضو و حد ضرر مبنا (btc_ref_gold_stop). خاموش = لات بیت‌کوین همان لات طلای عضو. مثال: /set btc_auto_lot 0"),
    "btc_ref_gold_stop": ("float",  10.0,  "حد ضرر مبنای طلا به دلار برای محاسبه‌ی حجم بیت‌کوین. مثال: با 10 و لات طلای 0.02 ⇒ ریسک مبنا = 0.02×100×10 = 20 دلار؛ حجم BTC طوری می‌شود که حد ضرر سیگنال بیت‌کوین هم حدود 20 دلار ضرر بزند"),
    "btc_contract_size": ("float",  1.0,   "واحد بیت‌کوین در هر لات BTCUSD (بسته به بروکر؛ در بیشتر بروکرها 1). حتماً با مشخصات نماد در بروکر خودتان چک کنید"),
    "btc_ref_cost_per_lot": ("float", 0.0, "هزینه مرجع (اسپرد/کمیسیون) به دلار برای هر لات بیت‌کوین در هر معامله"),
    "btc_pip_size":      ("float",  1.0,   "اندازه هر پیپ بیت‌کوین به قیمت (1 یعنی حرکت 1 دلاری = 1 پیپ)"),
    "btc_lot_min":       ("float",  0.01,  "کمترین حجم بیت‌کوین (مطابق کمترین لات نماد در بروکر)"),
    "btc_lot_step":      ("float",  0.01,  "گام حجم بیت‌کوین"),
    "btc_lot_max":       ("float",  5.0,   "سقف حجم بیت‌کوین برای هر عضو (محافظ در برابر حد ضرر خیلی کوچک)"),
    # زمان
    "timezone":          ("str",    "Asia/Tehran", "منطقه زمانی روز معاملاتی"),
    "day_start_hour":    ("int",    0,     "ساعت شروع روز معاملاتی در منطقه زمانی (۰ تا ۲۳)"),
    # سیگنال
    "signal_valid_min":  ("int",    60,    "مهلت پیش‌فرض دریافت سیگنال پس از انتشار (دقیقه)"),
    "pip_size":          ("float",  0.1,   "اندازه هر پیپ طلا به قیمت (۰.۱ یعنی حرکت ۱ دلاری = ۱۰ پیپ)"),
    "channel_show_levels": ("bool", False, "نمایش قیمت‌های ورود/حد ضرر/اهداف در پست کانال؛ فقط در حالت teaser اثر دارد (در حالت notice هیچ‌وقت قیمت نمی‌آید)"),
    "channel_post_mode": ("str",    "notice", "حالت پست کانال. notice (پیش‌فرض) = فقط اطلاعیه «سیگنال جدید ثبت شد»، بدون جهت و پیپ و قیمت | teaser = جهت و فاصله‌ها به پیپ هم نمایش داده می‌شود. مثال: /set channel_post_mode teaser"),
    "channel_notice_text": ("str",  "",    "متن دلخواه پست اطلاعیه کانال (حداکثر 700 نویسه). جایگزین‌ها: {sid} شناسه، {symbol} نماد، {valid_until} پایان مهلت، {minutes} مدت مهلت؛ \\n = خط جدید؛ «-» = برگشت به پیش‌فرض"),
    "auto_card":         ("bool",   True,  "ساخت خودکار کارت گرافیکی سیگنال (کانال و ربات) وقتی ادمین عکس نگذاشته باشد"),
    "card_lang":         ("str",    "mix", "زبان نوشته‌های کارت: fa = همه فارسی | en = همه انگلیسی | mix = عنوان‌ها انگلیسی (BUY، SL، TP) و توضیح‌ها فارسی. اگر فونت فارسی روی سرور نباشد کارت خودکار انگلیسی می‌شود. مثال: /set card_lang fa"),
    "card_logo":         ("bool",   True,  "نمایش لوگو (فایل logo.png) روی کارت سیگنال"),
    "card_watermark":    ("bool",   True,  "واترمارک کم‌رنگ لوگو پشت نمودار سطوح کارت"),
    "card_frame":        ("bool",   True,  "قاب طلایی و درخشش دور کارت"),
    "card_footer":       ("str",    "",    "متن پاورقی کارت (مثلاً آیدی کانال، حداکثر 60 نویسه)؛ خالی (none) = نام برند"),
    "card_valid_label":  ("str",    "",    "برچسب پایین-چپ کارت سیگنال به‌جای «اعتبار تا» (حداکثر 20 نویسه)؛ «-» = پیش‌فرض. مثال: /set card_valid_label مهلت ورود تا"),
    "card_sig_note":     ("str",    "",    "متن کوچک پایین-راست کارت سیگنال به‌جای «سیگنال مرجع · معامله ریسک دارد» (حداکثر 60 نویسه)؛ «-» = پیش‌فرض"),
    "card_notice_title": ("str",    "",    "عنوان بزرگ کارت اطلاعیه (حداکثر 28 نویسه)؛ «-» = پیش‌فرض. مثال: /set card_notice_title سیگنال تازه"),
    "card_notice_note":  ("str",    "",    "پیام وسط کارت اطلاعیه (حداکثر 170 نویسه)؛ «-» = پیش‌فرض"),
    "card_notice_cta":   ("str",    "",    "متن دکمه‌ی طلایی کارت اطلاعیه (حداکثر 34 نویسه، مثلاً: دریافت سیگنال از ربات)؛ «-» = پیش‌فرض"),
    "card_notice_warn":  ("str",    "",    "هشدار قرمز پایین کارت اطلاعیه (حداکثر 190 نویسه)؛ «-» = پیش‌فرض"),
    "card_notice_rr":    ("bool",   False, "نمایش ریسک، ریوارد (به پیپ) و ریسک به ریوارد روی کارت اطلاعیه؛ جهت و قیمت‌ها همچنان مخفی می‌مانند. مثال: /set card_notice_rr true"),
    "card_notice_foot":  ("str",    "",    "متن کوچک گوشه‌ی پایین کارت اطلاعیه، زیر نام برند (حداکثر 40 نویسه)؛ «-» = پیش‌فرض. مثال: /set card_notice_foot اطلاعیه · ریسک دارد"),
    "card_notice_cap":   ("str",    "",    "برچسب کوچک کنار لوگوی کارت اطلاعیه (حداکثر 24 نویسه)؛ «-» = پیش‌فرض"),
    # تسویه
    "due_hours":         ("int",    48,    "مهلت پرداخت صورت‌حساب (ساعت)"),
    "block_on_overdue":  ("bool",   True,  "محدودکردن مشارکت جدید در صورت سررسیدگذشته"),
    "pay_info":          ("str",    "",    "روش پرداخت (متن نمایشی در صورت‌حساب)"),
    # اعتبارسنجی
    "resubmit_hours":    ("int",    48,    "مهلت پیش‌فرض ارسال اسکرین رکورد مجدد (ساعت)"),
    "recheck_days":      ("int",    0,     "دوره بررسی مجدد موجودی (روز)؛ ۰ = خاموش"),
    "video_keep_days":   ("int",    90,    "نگهداری اسکرین رکوردها پس از بررسی (روز)"),
    # استثنا
    "exception_claim_hours":  ("int", 48,  "حداکثر فاصله ثبت ادعا از انتشار سیگنال (ساعت)"),
    "exception_review_hours": ("int", 72,  "مهلت رسیدگی ادمین به هر ادعا (ساعت)"),
    # پیام شروع
    "welcome_photo":     ("str",    "",    "شناسه‌ی فایل عکس پیام استارت. با دستور /startphoto تنظیم می‌شه؛ دستی عوضش نکن (حذف: /startphoto off)"),
    # دعوت و درآمد (معرف)
    "referral_photo":   ("str",    "",    "شناسه‌ی فایل عکس بنر دعوت. با دستور /invitephoto تنظیم می‌شه؛ دستی عوضش نکن (حذف: /invitephoto off)"),
    "referral_enabled":  ("bool",   True,  "فعال‌بودن بخش همکاری و درآمد (معرف)"),
    "referral_pct":      ("float",  20.0,  "درصد سهم معرف از کارمزد پرداخت‌شده‌ی تریدر معرفی‌شده"),
    # عضویت اجباری در کانال
    "force_join_enabled": ("bool", True, "عضویت اجباری: کاربر تا در کانال (AZADI_CHANNEL_ID) عضو نشده نمی‌تواند ثبت‌نام را شروع یا ادامه دهد. بدون AZADI_CHANNEL_ID اثری ندارد. مثال: /set force_join_enabled 0"),
    "channel_link":       ("str",   CHANNEL_JOIN_LINK, "لینک دکمه‌ی عضویت در کانال (مثلاً https://t.me/mychannel یا لینک دعوت کانال خصوصی)؛ خالی (-) = برای کانال عمومی خودکار از یوزرنیم ساخته می‌شود"),
    # پشتیبانی
    "support_contact":   ("str",    SUPPORT_CONTACT, "شناسه یا لینک پشتیبانی"),
}

# گروه‌بندی تنظیمات برای /settings و پنل: (شناسه برای /settings شناسه، عنوان، توضیح کوتاه، کلیدها)
SETTINGS_GROUPS = [
    ("fees", "کارمزد", "گروه‌های کارمزدی بر پایه‌ی لات ثابت (یا موجودی) عضو و سهم مجموعه از سود",
     ["fee_basis", "fee_lot_tier1_max", "fee_lot_tier2_max", "fee_pct_low", "fee_pct_mid", "fee_pct_high",
      "fee_tier1_max", "fee_tier2_max"]),
    ("lot", "لات", "محدوده‌ی لات ثابت عضو و حداقل/حداکثر نسبت به موجودی",
     ["lot_min", "lot_max", "lot_step", "lot_min_per_1000", "lot_max_per_1000"]),
    ("calc", "محاسبه مرجع", "عددهای پایه‌ی محاسبه‌ی پیپ و سود",
     ["contract_size", "ref_cost_per_lot", "pip_size"]),
    ("btc", "بیت‌کوین", "حجم خودکار سیگنال بیت‌کوین بر پایه‌ی لات طلای هر عضو",
     ["btc_auto_lot", "btc_ref_gold_stop", "btc_contract_size", "btc_ref_cost_per_lot", "btc_pip_size",
      "btc_lot_min", "btc_lot_step", "btc_lot_max"]),
    ("time", "زمان", "منطقه‌ی زمانی و شروع روز معاملاتی",
     ["timezone", "day_start_hour"]),
    ("signal", "سیگنال", "مهلت دریافت سیگنال",
     ["signal_valid_min"]),
    ("join", "عضویت اجباری", "شرط عضویت در کانال قبل از ثبت‌نام",
     ["force_join_enabled", "channel_link"]),
    ("channel", "پست کانال", "چی توی کانال منتشر می‌شه. راهنما: /cardhelp",
     ["channel_post_mode", "channel_show_levels", "channel_notice_text"]),
    ("card", "کارت گرافیکی", "ظاهر و زبان و متن کارت سیگنال. راهنما: /cardhelp",
     ["auto_card", "card_lang", "card_logo", "card_watermark", "card_frame", "card_footer", "card_valid_label", "card_sig_note",
      "card_notice_title", "card_notice_note", "card_notice_cta", "card_notice_warn", "card_notice_foot", "card_notice_cap", "card_notice_rr"]),
    ("settle", "تسویه و پرداخت", "مهلت صورت‌حساب و روش پرداخت",
     ["due_hours", "block_on_overdue", "pay_info"]),
    ("check", "اعتبارسنجی و استثنا", "بررسی موجودی، اسکرین رکورد و رسیدگی به ادعاها",
     ["resubmit_hours", "recheck_days", "video_keep_days", "exception_claim_hours", "exception_review_hours"]),
    ("start", "پیام شروع", "عکس بالای پیام خوش‌آمد /start. راهنما: /startphoto",
     ["welcome_photo"]),
    ("referral", "همکاری و درآمد", "سهم معرف و عکس بنر دعوت. راهنما: /invitephoto",
     ["referral_enabled", "referral_pct", "referral_photo"]),
    ("support", "پشتیبانی", "راه ارتباط عضو با پشتیبانی",
     ["support_contact"]),
]

def _settings_defaults() -> dict:
    return {k: v[1] for k, v in SETTINGS_SCHEMA.items()}


# ══════════════════════════════════════════════════════════════════════
# HELPERS
# ══════════════════════════════════════════════════════════════════════
_TS_FMT = "%Y-%m-%dT%H:%M:%S.%fZ"      # قالب ثابت ⇒ مقایسه‌ی رشته‌ای = مقایسه‌ی زمانی

def utcnow() -> datetime:
    return datetime.now(timezone.utc)

def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime(_TS_FMT)

def now_iso() -> str:
    return iso(utcnow())

def parse_iso(s: str) -> datetime:
    return datetime.strptime(s, _TS_FMT).replace(tzinfo=timezone.utc)

def D(x) -> Decimal:
    """تبدیل امن به Decimal (float از طریق str تا خطای دودویی وارد نشود)."""
    if isinstance(x, Decimal):
        return x
    return Decimal(str(x))

def q2(x) -> Decimal:
    return D(x).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

def f2(x) -> float:
    return float(q2(x))

def new_id(prefix: str, n: int = 8) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:n].upper()}"

_FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩٫٬،", "01234567890123456789.,,")

def norm_number(text: str) -> Optional[Decimal]:
    """عدد را از متن (ارقام فارسی/عربی هم) می‌خواند؛ نامعتبر ⇒ None."""
    s = (text or "").strip().translate(_FA_DIGITS).replace(",", "").replace(" ", "").replace("$", "")
    if not re.fullmatch(r"\d+(\.\d+)?", s):
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        return None
