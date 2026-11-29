# -*- coding: utf-8 -*-
"""
Azadi VIP — ماژول ۰۱ (تنظیمات)
════════════════════════════════════════════════════════════════════
مسئولیت: همه‌ی متغیرهای محیطی، تنظیمات اشتراکی فعلی و پیش‌فرض‌های سیستم
«سهم از سود» (سطح‌ها، کیف ضرر، اعتبارسنجی، رفرال، ردیاب قیمت).
"""

from __future__ import annotations
import os, sys, json, time, hmac, hashlib, uuid, asyncio, logging, threading, signal, atexit
import json
from io import BytesIO
from pywebpush import webpush, WebPushException
from datetime import datetime, timedelta, timezone
from typing import Optional
from functools import wraps
import urllib.parse
import re

from flask import Flask, request, jsonify, g, send_from_directory
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, Bot, WebAppInfo
from telegram.constants import ParseMode
from telegram.error import BadRequest, Forbidden, RetryAfter
import html as _html
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    ContextTypes, MessageHandler, filters,
)
from pymongo import MongoClient
from pymongo.errors import DuplicateKeyError

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
    level=logging.INFO, stream=sys.stdout,
)
log = logging.getLogger("AzadiVIP")



# ══════════════════════════════════════════════════════════════════════
# CONFIG
# ══════════════════════════════════════════════════════════════════════
BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
MONGODB_URI = os.environ.get("MONGODB_URI", "").strip()
# آدرس خودکار: اگر WEBAPP_URL ست نشده باشد، آدرس خود سرویس Render (RENDER_EXTERNAL_URL) استفاده می‌شود
WEBAPP_URL = (os.environ.get("WEBAPP_URL") or os.environ.get("RENDER_EXTERNAL_URL") or "https://vebapp.onrender.com").strip().rstrip("/")
API_HOST = os.environ.get("API_HOST", "0.0.0.0")
API_PORT = int(os.environ.get("PORT", os.environ.get("API_PORT", "8000")))

_admin_raw = os.environ.get("ADMIN_IDS", os.environ.get("ADMIN_ID", "605611554"))
ADMIN_IDS = {int(x) for x in _admin_raw.replace(" ", "").split(",") if x.strip().isdigit()}

FORCE_JOIN_CHANNEL = os.environ.get("FORCE_JOIN_CHANNEL", "@GoldLiveHunters")
VIP_CHANNEL_ID = os.environ.get("VIP_CHANNEL_ID", "-1003988077931")

def get_vip_channel_id_full() -> Optional[int]:
    """آیدی عددی کامل کانال VIP (با پیشوند -100) را برمی‌گرداند، یا None اگر نامعتبر باشد."""
    raw = str(VIP_CHANNEL_ID).strip()
    if not raw.lstrip("-").isdigit():
        return None
    vip_id = int(raw)
    if not raw.startswith("-100"):
        vip_id = int("-100" + str(abs(vip_id)))
    return vip_id

PLAN_WEEKLY_USD = float(os.environ.get("PLAN_WEEKLY_USD", "20"))
PLAN_MONTHLY_USD = float(os.environ.get("PLAN_MONTHLY_USD", "60"))
PLAN_WEEKLY_DAYS = 7
PLAN_MONTHLY_DAYS = 30

DISCOUNT_CODE = os.environ.get("DISCOUNT_CODE", "AZADI30")
DISCOUNT_PERCENT = float(os.environ.get("DISCOUNT_PERCENT", "30"))
# مدت جشنواره (ساعت) — از لحظه‌ای که ادمین آن را فعال می‌کند
PROMO_HOURS = float(os.environ.get("PROMO_HOURS", "24"))
# پلنی که کد جشنواره فقط روی آن کار می‌کند
PROMO_PLAN = "monthly"

# ══════════════════════════════════════════════════════════════════════
# اعلان‌ها — هر اعلان برای هر کاربر حداکثر NOTIF_MAX_ALERTS بار هشدار می‌دهد
# ══════════════════════════════════════════════════════════════════════
NOTIF_MAX_ALERTS  = max(1, int(os.environ.get("NOTIF_MAX_ALERTS", "3")))    # سقف تعداد هشدار برای هر سیگنال/پست
NOTIF_MIN_GAP_SEC = max(0, int(os.environ.get("NOTIF_MIN_GAP_SEC", "60")))  # حداقل فاصله‌ی دو هشدار پشت‌سرهم (ثانیه)
NOTIF_MAX_AGE_MIN = max(1, int(os.environ.get("NOTIF_MAX_AGE_MIN", "30")))  # اعلان قدیمی‌تر از این (دقیقه) دیگر هشدار نمی‌دهد
SIGNAL_DEDUP_TTL  = 600   # همان متن/آلبوم/آپدیت تکراری کانال در این بازه (ثانیه) اعلان و پوش جدید نمی‌سازد

# ══════════════════════════════════════════════════════════════════════
# کد تخفیف مخفی (بدون بنر) — فقط برای کسانی که ادمین کد را به آن‌ها داده
#   • کاربر آن را در همان کادر «کد تخفیف» صفحه‌ی پرداخت وارد می‌کند
#   • هر کاربر فقط یک‌بار می‌تواند استفاده کند (سقف کلِ اختیاری با max_uses)
#   • مقدار اولیه از همین‌جا (یا متغیرهای محیطی Render) خوانده می‌شود؛
#     هر مقداری که ادمین از پنل ذخیره کند روی مقدار داخل کد اولویت دارد
# ══════════════════════════════════════════════════════════════════════
def _env_flag(name: str, default: str = "0") -> bool:
    return os.environ.get(name, default).strip().lower() in ("1", "true", "yes", "on")

SECRET_CODE_DEFAULTS = {
    "code":     os.environ.get("SECRET_CODE", "").strip(),          # خودِ کد (بدون تفاوت حروف بزرگ/کوچک)
    "active":   _env_flag("SECRET_CODE_ACTIVE", "0"),               # فعال/غیرفعال
    "type":     os.environ.get("SECRET_CODE_TYPE", "percent").strip().lower(),   # percent = درصد | fixed = مبلغ ثابت (دلار)
    "value":    float(os.environ.get("SECRET_CODE_VALUE", "20")),   # مقدار تخفیف (درصد یا دلار)
    "max_uses": int(os.environ.get("SECRET_CODE_MAX_USES", "0")),   # سقف کل استفاده‌ها؛ ۰ = نامحدود
    "plans":    [x.strip() for x in os.environ.get("SECRET_CODE_PLANS", "weekly,monthly").split(",") if x.strip()],
}

VAPID_PRIVATE_KEY = os.environ.get("VAPID_PRIVATE_KEY", "-3445WNET5gQwfQt0upQ3r_PH9iGHIm6OyEB1J9Ue8g")
VAPID_PUBLIC_KEY = os.environ.get("VAPID_PUBLIC_KEY", "BF1laYA2pDxRak_LkTZnA7VgotZWEibqHueGwyl73zk0PBP8BjK_wIXGfjZ78I0_bussAAkVOKoq3tTUpSbdHDs")
VAPID_EMAIL = os.environ.get("VAPID_EMAIL", "mailto:azadimybusiness@gmail.com")

PAYMENT_INFO = os.environ.get("PAYMENT_INFO",
    "💳 <b>اطلاعات پرداخت:</b>\n"
    "USDT BEP20(BSC):\n"
    "<code>0x64a20067a62852b26556c87b5082aaa0c2359640</code>")

IRAN_TZ = timezone(timedelta(hours=3, minutes=30))

if not BOT_TOKEN:
    log.critical("❌ BOT_TOKEN تنظیم نشده!")
    sys.exit(1)


# ══════════════════════════════════════════════════════════════════════
# HELPERS
# ══════════════════════════════════════════════════════════════════════
def now_ir() -> datetime:
    return datetime.now(IRAN_TZ)

def is_admin(uid: int) -> bool:
    return uid in ADMIN_IDS

def fmt_timedelta(seconds: float) -> str:
    seconds = max(0, int(seconds))
    d, rem = divmod(seconds, 86400)
    h, rem = divmod(rem, 3600)
    m, _ = divmod(rem, 60)
    parts = []
    if d: parts.append(f"{d} روز")
    if h or d: parts.append(f"{h} ساعت")
    parts.append(f"{m} دقیقه")
    return " و ".join(parts) if parts else "کمتر از یک دقیقه"

def get_discounted_price(price: float) -> float:
    if DISCOUNT_PERCENT <= 0 or DISCOUNT_PERCENT > 100:
        return price
    return price * (100 - DISCOUNT_PERCENT) / 100

def verify_telegram_init_data(init_data: str, bot_token: str) -> Optional[dict]:
    try:
        parsed_pairs = urllib.parse.parse_qsl(init_data, keep_blank_values=True)
        parsed = {k: v for k, v in parsed_pairs}
        received_hash = parsed.pop("hash", None)
        if not received_hash:
            return None
        data_check = "\n".join(f"{k}={v}" for k, v in sorted(parsed.items()))
        secret_key = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
        expected_hash = hmac.new(secret_key, data_check.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected_hash, received_hash):
            return None
        user_str = parsed.get("user", "{}")
        return json.loads(user_str)
    except Exception as e:
        log.error(f"initData verify error: {e}")
        return None




# ══════════════════════════════════════════════════════════════════════
# SHARE SYSTEM — پیش‌فرض‌های سیستم «سهم از سود» (همه از پنل ادمین قابل تغییرند)
# ══════════════════════════════════════════════════════════════════════
SHARE_DEFAULTS = {
    # مسیر اشتراکی: پیش‌فرض خاموش (مشترکین فعلی تا پایان دوره کار می‌کنند)
    "sub_enabled": _env_flag("SUB_ENABLED", "0"),
    "share_enabled": True,
    "tiers": {
        "small":  {"label": "کوچک",  "range": "زیر ۵۰۰ دلار",       "lot": 0.01, "pct": 30.0},
        "medium": {"label": "متوسط", "range": "۵۰۰ تا ۵۰۰۰ دلار",   "lot": 0.10, "pct": 25.0},
        "large":  {"label": "بزرگ",  "range": "بالای ۵۰۰۰ دلار",    "lot": 0.50, "pct": 20.0},
    },
    "tier_lock_days": 30,            # تغییر سطح حساب: هر N روز یک‌بار
    "period_lock_days": 7,           # تغییر دوره‌ی تسویه: هر N روز یک‌بار
    "track_lock_days": 30,           # تغییر مسیر (رایگان/اشتراکی)
    "trial_days": 3,                 # روزهای اول بدون پرداخت
    "period_mult": {"daily": 1.0, "weekly": 1.1},   # ضریب درصد بر اساس دوره‌ی تسویه
    "loss_pct_reduction": 10.0,      # کاهش درصد (واحد) روزی که ضرر قبلی جبران می‌شود
    "min_pct": 5.0,                  # کف درصد بعد از کاهش
    "loss_expire_days": 14,          # انقضای کیف ضرر
    "min_invoice": 1.0,              # کمتر از این مبلغ به دوره‌ی بعد منتقل می‌شود (دلار)
    "due_hours": 48,                 # مهلت پرداخت صورتحساب
    "remind_hours": 24,              # یادآوری بعد از این ساعت (از صدور صورتحساب)
    "contract_size": {"XAUUSD": 100.0, "default": 100.0},   # اونس در هر لات
    "unmarked_counts_as_taken": False,   # سیگنال علامت‌نخورده = نگرفته
    "mark_reminder_hour": 22,        # ساعت یادآوری علامت‌زدن (به وقت ایران)؛ -1 = خاموش
    "open_signal_grace_hours": 48,   # سیگنال بازِ قدیمی‌تر از این از محاسبه حذف می‌شود
    "access_days": 45,               # طول پنجره‌ی دسترسی (تمدید خودکار توسط نگهبان)
    "pay_info": PAYMENT_INFO,

    # ── فاز ۲: تأیید راستگویی و امتیاز اعتبار ──
    "credit_start": 50,              # امتیاز شروع (۰ تا ۱۰۰)
    "credit_approve": 10,            # +امتیاز برای ویدیوی تأییدشده
    "credit_reject": -15,            # −امتیاز برای رد
    "credit_suspicious": -25,       # −امتیاز برای مشکوک/تناقض
    "credit_discount_threshold": 70, # امتیاز ≥ این ← تخفیف درصد سهم
    "credit_discount_pct": 5,        # مقدار تخفیف (واحد درصد)
    "special_signal_min_credit": 80, # سیگنال ویژه فقط برای امتیاز ≥ این
    "video_keep_days": 7,            # نگهداری رکورد ویدیوها (روز)
    "verify_note": "ویدیوی کوتاه از تاریخچه‌ی همان روز را — همراه کد تصادفی و شماره‌ی حساب — برای همین ربات بفرست (فوروارد نکن).",

    # ── فاز ۳: رفرال و گزارش ماهانه ──
    "ref_discount_pct": 5,           # تخفیف سهم (واحد درصد) برای هر یک از طرف رفرال
    "ref_discount_cap": 10,          # سقف کل تخفیف رفرالی داوران (واحد درصد)
    "report_day": 1,                 # روز ارسال گزارش ماهانه (۱ = اول ماه)
    "report_hour": 10,                # ساعت ارسال گزارش ماهانه (به وقت ایران)

    # ── ماژول‌های اختیاری (پیش‌فرض خاموش) ──
    "price_tracker_enabled": False,   # ردیابی خودکار قیمت برای TP/SL
    "price_tracker_interval_min": 5, # فاصله‌ی بررسی ردیاب (دقیقه)
    "auto_tx_verify": False,          # تشخیص خودکار تراکنش USDT روی زنجیره
    "wallet_address": "",            # آدرس کیف پول برای تطبیق خودکار (خالی = از pay_info استخراج می‌شود)
}
