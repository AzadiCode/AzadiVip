# -*- coding: utf-8 -*-
"""
تست‌های Azadi Vip — بدون شبکه و بدون MongoDB (حالت حافظه).
اجرا:  python test_azadi_vip.py
(اگر python-telegram-bot نصب نباشد، شبیه‌ساز سبک جایگزین می‌شود.)
"""
import asyncio
import importlib.util
import os
import string
import sys
import types
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from pathlib import Path
from types import SimpleNamespace as NS

HERE = Path(__file__).resolve().parent
os.environ.pop("MONGODB_URI", None)
os.environ.update(BOT_TOKEN="123:TEST", ADMIN_IDS="1001", REVIEWER_IDS="1002",
                  ADMIN_API_TOKEN="test-token", BOT_USERNAME="AzadiVipBot", GOLD_CHANNEL_ID="-100123")
_cache = {}


def _install_telegram_stub():
    try:
        import telegram, telegram.ext  # noqa: F401
        return
    except ImportError:
        pass

    class _Any:
        def __init__(self, *a, **k): pass
        def __or__(self, o): return self
        def __and__(self, o): return self
        def __invert__(self): return self
        def __getattr__(self, n): return _Any()

    def dummy(name):
        return type(name, (), {"__init__": lambda self, *a, **k: setattr(self, "args", a)})

    class TelegramError(Exception): pass
    class BadRequest(TelegramError): pass
    class Forbidden(TelegramError): pass
    class RetryAfter(TelegramError): retry_after = 1

    def mod(name, getattr_default=True, **attrs):
        m = types.ModuleType(name)
        m.__dict__.update(attrs)
        if getattr_default:
            m.__getattr__ = dummy
        sys.modules[name] = m
        return m

    mod("telegram")
    mod("telegram.constants", ParseMode=type("ParseMode", (), {"HTML": "HTML"}))
    mod("telegram.error", False, TelegramError=TelegramError, BadRequest=BadRequest,
        Forbidden=Forbidden, RetryAfter=RetryAfter)
    mod("telegram.ext", ContextTypes=type("ContextTypes", (), {"DEFAULT_TYPE": object}), filters=_Any())


def _run_loader():
    spec = importlib.util.spec_from_file_location("run00", HERE / "00-run.py")
    r = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(r)
    return r


def load():
    """ماژول کامل Azadi Vip (یک‌بار ساخته و بارگذاری می‌شود)."""
    if "gp" not in _cache:
        _install_telegram_stub()
        m = types.ModuleType("goldpass_bot")
        sys.modules["goldpass_bot"] = m
        _run_loader().load_all(m.__dict__)
        _cache["gp"] = m
    return _cache["gp"]


def fresh():
    """ماژول با پایگاه داده‌ی حافظه‌ی تازه و تنظیمات پیش‌فرض."""
    gp = load()
    gp.storage = gp.Storage()
    # تست‌های قدیمی با مبنای موجودی و بدون محدودیت نسبی لات نوشته شده‌اند؛ قواعد جدید در کلاس‌های خودشان
    # (FeeByLot / LotBoundsAndMigration) با تنظیم صریح آزموده می‌شوند.
    gp.storage.settings.upsert({"key": "main"}, {"values": {
        "fee_basis": "balance", "lot_min_per_1000": None, "lot_max_per_1000": None}})
    gp._settings_cache.update(at=0.0, v=None)
    return gp


def load_engine():
    """موتور محاسبه به‌تنهایی (فقط stdlib)."""
    if "engine" not in _cache:
        spec = importlib.util.spec_from_file_location("engine", HERE / "04-gold-engine.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        _cache["engine"] = m
    return _cache["engine"]

# ══════════════════════════════════════════════════════════════════
# موتور محاسبه (04-gold-engine): قواعد مالی مشخصات ۱.۱ — توابع خالص، بدون پایگاه داده.
# ══════════════════════════════════════════════════════════════════

E = load_engine()
S = dict(fee_tier1_max=100, fee_tier2_max=500, fee_pct_low=30, fee_pct_mid=20, fee_pct_high=10,
         lot_min=0.01, lot_max=1.0, lot_step=0.01, lot_max_per_1000=None)


class FeeGroups(unittest.TestCase):
    def test_boundaries(self):
        self.assertEqual(E.fee_group(99.99, S), {"key": "low", "pct": D(30)})
        self.assertEqual(E.fee_group(100, S)["key"], "mid")          # «از ۱۰۰ تا ۵۰۰»
        self.assertEqual(E.fee_group(500, S), {"key": "mid", "pct": D(20)})
        self.assertEqual(E.fee_group(500.01, S), {"key": "high", "pct": D(10)})   # گروه بالاتر از ۵۰۰ دلار: ۱۰٪

    def test_high_group_when_configured(self):
        self.assertEqual(E.fee_group(900, {**S, "fee_pct_high": 15})["pct"], D(15))


class TradeResult(unittest.TestCase):
    def test_buy_profit_and_sell_profit(self):
        self.assertEqual(E.trade_result("BUY", 2650, 2654, "0.10", 100, 0)["net"], D("40.00"))
        self.assertEqual(E.trade_result("SELL", 2650, 2645, "0.50", 100, 0)["net"], D("250.00"))

    def test_loss_and_reference_cost(self):
        r = E.trade_result("BUY", 2650, 2647.5, "0.10", 100, "0.70")
        self.assertEqual((r["gross"], r["cost"], r["net"]), (D("-25.00"), D("0.07"), D("-25.07")))

    def test_no_float_drift(self):
        self.assertEqual(E.trade_result("BUY", "2650.10", "2650.30", "0.03", 100, 0)["net"], D("0.60"))


class NetDaily(unittest.TestCase):
    def test_spec_example(self):
        nd = E.net_daily([40, -25, 10])
        self.assertEqual((nd["positive"], nd["negative"], nd["net"], nd["count"]), (D(50), D(-25), D(25), 3))
        self.assertEqual(E.fee_for(nd["net"], 20), D("5.00"))

    def test_no_fee_on_zero_or_negative_or_unset_rate(self):
        self.assertEqual(E.fee_for(0, 20), D("0.00"))
        self.assertEqual(E.fee_for(-80, 20), D("0.00"))
        self.assertEqual(E.fee_for(100, None), D("0.00"))

    def test_fee_rounding_half_up(self):
        self.assertEqual(E.fee_for("0.05", 30), D("0.02"))     # 0.015 → 0.02


class LotRules(unittest.TestCase):
    def test_valid_and_invalid(self):
        self.assertIsNone(E.validate_lot("0.10", 250, S))
        self.assertEqual(E.validate_lot(0, 250, S)[0], "err_lot_invalid")
        self.assertEqual(E.validate_lot("2.00", 250, S)[0], "err_lot_range")
        self.assertEqual(E.validate_lot("0.015", 250, S)[0], "err_lot_step")

    def test_ratio_cap(self):
        s = {**S, "lot_max_per_1000": 0.5}
        self.assertEqual(E.validate_lot("0.20", 250, s)[0], "err_lot_ratio")   # سقف 0.125
        self.assertIsNone(E.validate_lot("0.12", 250, s))


SL = {**S, "fee_basis": "lot", "fee_lot_tier1_max": 0.05, "fee_lot_tier2_max": 0.30,
      "lot_min_per_1000": 0.02, "lot_max_per_1000": 0.10}


class FeeByLotEngine(unittest.TestCase):
    def test_lot_tiers_ignore_balance(self):
        for balance in (50, 1000, 100000):                      # موجودی هیچ اثری ندارد
            self.assertEqual(E.fee_group(balance, SL, "0.05"), {"key": "low", "pct": D(30)})
            self.assertEqual(E.fee_group(balance, SL, "0.06")["pct"], D(20))
            self.assertEqual(E.fee_group(balance, SL, "0.30")["pct"], D(20))
            self.assertEqual(E.fee_group(balance, SL, "0.31")["pct"], D(10))

    def test_balance_basis_is_still_available(self):
        self.assertEqual(E.fee_group(5000, {**SL, "fee_basis": "balance"}, "0.01")["pct"], D(10))

    def test_lot_basis_without_lot_falls_back_to_balance(self):
        self.assertEqual(E.fee_group(80, SL, None)["key"], "low")

    def test_lot_bounds_per_balance(self):
        self.assertEqual(E.lot_bounds_for_balance(1000, SL), (D("0.02"), D("0.10")))
        self.assertEqual(E.lot_bounds_for_balance(5000, SL), (D("0.10"), D("0.50")))
        self.assertEqual(E.lot_bounds_for_balance(250, SL), (D("0.01"), D("0.02")))
        self.assertEqual(E.lot_bounds_for_balance(50, SL), (D("0.01"), D("0.01")))     # حساب خیلی کوچک همیشه lot_min دارد
        self.assertEqual(E.lot_bounds_for_balance(50000, SL), (D("1.00"), D("1.0")))   # سقف مطلق lot_max

    def test_validate_min_and_max_per_balance(self):
        self.assertIsNone(E.validate_lot("0.02", 1000, SL))
        self.assertIsNone(E.validate_lot("0.10", 1000, SL))
        too_low, too_high = E.validate_lot("0.01", 1000, SL), E.validate_lot("0.11", 1000, SL)
        self.assertEqual(too_low[0], "err_lot_ratio_min")
        self.assertEqual(too_high[0], "err_lot_ratio")
        self.assertEqual((too_low[1]["min_lot"], too_low[1]["max_lot"]), ("0.02", "0.10"))

    def test_nearest_valid_lot(self):
        self.assertEqual(E.nearest_valid_lot("0.50", 1000, SL), D("0.10"))
        self.assertEqual(E.nearest_valid_lot("0.01", 1000, SL), D("0.02"))
        self.assertEqual(E.nearest_valid_lot("0.05", 1000, SL), D("0.05"))


class Levels(unittest.TestCase):
    def test_directions(self):
        self.assertIsNone(E.validate_levels("BUY", 2650, 2640, [2660]))
        self.assertIsNotNone(E.validate_levels("BUY", 2650, 2655, [2660]))
        self.assertIsNone(E.validate_levels("SELL", 2650, 2660, [2640]))
        self.assertIsNotNone(E.validate_levels("SELL", 2650, 2660, [2655, 2652, 2660]))
        self.assertIsNotNone(E.validate_levels("HOLD", 1, 1, []))

    def test_entry_ref_is_range_midpoint(self):
        self.assertEqual(E.entry_ref(2650, 2652), D(2651))
        self.assertEqual(E.entry_ref(2650, 2650), D(2650))


class TradingDay(unittest.TestCase):
    def test_start_hour_and_timezone(self):
        dt = datetime(2026, 11, 29, 22, 0, tzinfo=timezone.utc)          # تهران: ۳۰ نوامبر ۰۱:۳۰
        self.assertEqual(E.trading_day_of(dt, "Asia/Tehran", 0), "2026-11-30")
        self.assertEqual(E.trading_day_of(dt, "Asia/Tehran", 2), "2026-11-29")

    def test_bounds_are_24h_apart(self):
        a, b = E.day_bounds_utc("2026-11-29", "Asia/Tehran", 0)
        self.assertEqual((b - a).total_seconds(), 86400)



# ══════════════════════════════════════════════════════════════════
# جریان کامل کسب‌وکار روی پایگاه حافظه: ثبت‌نام، اعتبارسنجی، مشارکت، دفترکل، تسویه، استثنا، گزارش‌ها.
# ══════════════════════════════════════════════════════════════════

OWNER = 1001


class Base(unittest.TestCase):
    def setUp(self):
        self.gp = fresh()

    # ── کمکی‌ها ──
    def member(self, uid=1, balance=250, lot="0.10", approve=True):
        gp = self.gp
        gp.ensure_user(uid, f"user{uid}", f"عضو {uid}")
        gp.reg_begin(uid)
        self.assertIsNone(gp.reg_balance(uid, str(balance)))
        self.assertIsNone(gp.reg_lot(uid, str(lot)))
        self.assertEqual(gp.reg_video(uid, "fid", "uq", 12), "initial")
        gp.reg_consent(uid)
        return gp.approve_user(uid, OWNER) if approve else gp.get_user(uid)

    def signal(self, direction="BUY", entry=2650, sl=2640, tps=(2660,), publish=True):
        gp = self.gp
        s = gp.create_signal(OWNER, {"direction": direction, "entry_low": D(entry), "entry_high": D(entry),
                                     "sl": D(sl), "tps": [D(x) for x in tps]})
        return gp.publish_signal(s["sid"], OWNER) if publish else s


class LotBoundsAndMigration(Base):
    """کارمزد بر پایه‌ی لات + حداقل/حداکثر لات نسبت به موجودی + هماهنگ‌سازی حساب اعضای فعلی."""

    def lot_mode(self):
        gp = self.gp
        gp.set_setting("fee_basis", "lot", OWNER)
        gp.set_setting("lot_min_per_1000", "0.02", OWNER)
        gp.set_setting("lot_max_per_1000", "0.10", OWNER)

    # ── ثبت‌نام و تأیید ──
    def test_registration_rejects_lot_outside_balance_range(self):
        gp = self.gp
        self.lot_mode()
        gp.ensure_user(5); gp.reg_begin(5)
        self.assertIsNone(gp.reg_balance(5, "1000"))
        self.assertEqual(gp.reg_lot(5, "0.01")[0], "err_lot_ratio_min")     # برای ۱۰۰۰ دلار خیلی کم
        self.assertEqual(gp.reg_lot(5, "0.50")[0], "err_lot_ratio")         # برای مدیریت سرمایه خیلی زیاد
        self.assertIsNone(gp.reg_lot(5, "0.05"))
        text = gp.t("err_lot_ratio_min", min_lot="0.02", max_lot="0.10")
        self.assertIn("0.02", text); self.assertIn("0.10", text)

    def test_fee_group_follows_lot_not_balance(self):
        self.lot_mode()
        mid = self.member(6, balance=5000, lot="0.10")                       # موجودی بالا ولی لات ۰٫۱۰ ⇒ گروه دوم
        self.assertEqual((mid["fee_pct"], mid["fee_group"]), (20.0, "mid"))
        low = self.member(8, balance=1000, lot="0.05")                       # موجودی ۱۰۰۰ قبلاً ۱۰٪ می‌شد
        self.assertEqual((low["fee_pct"], low["fee_group"]), (30.0, "low"))
        high = self.member(7, balance=5000, lot="0.40")
        self.assertEqual((high["fee_pct"], high["fee_group"]), (10.0, "high"))

    # ── تغییر لات ──
    def test_set_lot_moves_fee_group_from_next_trading_day(self):
        gp = self.gp
        self.lot_mode()
        self.member(9, balance=5000, lot="0.10")                              # mid / 20٪
        u = gp.set_lot(9, "0.40", OWNER)                                      # گروه سوم
        pc = u["pending_change"]
        self.assertEqual((pc["lot"], pc["fee_pct"], pc["fee_group"]), (0.40, 10.0, "high"))
        self.assertEqual((u["lot"], u["fee_pct"]), (0.10, 20.0))              # امروز همه‌چیز مثل قبل

    def test_set_lot_rejects_out_of_range_lot(self):
        self.lot_mode()
        self.member(11, balance=1000, lot="0.05")
        with self.assertRaises(self.gp.GoldError):
            self.gp.set_lot(11, "0.50", OWNER)

    def test_manual_fee_is_kept_when_lot_changes(self):
        gp = self.gp
        self.lot_mode()
        self.member(10, balance=5000, lot="0.10")
        gp.patch_user(10, fee_pct=12.0)                                       # نرخ دستی ادمین
        u = gp.set_lot(10, "0.40", OWNER)
        self.assertEqual(u["pending_change"]["lot"], 0.40)
        self.assertNotIn("fee_pct", u["pending_change"])                      # نرخ دستی بازنویسی نمی‌شود

    # ── هماهنگ‌سازی اعضای فعلی ──
    def test_sync_applies_now_when_no_participation_today(self):
        gp = self.gp
        self.member(21, balance=5000, lot="0.10")                             # قدیمی: ۱۰٪
        self.assertEqual(gp.get_user(21)["fee_pct"], 10.0)
        self.lot_mode()
        rep = gp.sync_fees(actor=OWNER)
        u = gp.get_user(21)
        self.assertEqual((u["fee_pct"], u["fee_group"]), (20.0, "mid"))       # هنوز مشارکتی نبوده ⇒ همین الان
        self.assertIsNone(u.get("pending_change"))
        self.assertEqual(rep["fee_now"], 1)
        self.assertFalse(u.get("notices"))                                    # هیچ پیامی برای عضو صف نمی‌شود

    def test_sync_schedules_for_tomorrow_when_member_already_participated_today(self):
        gp = self.gp
        self.member(23, balance=5000, lot="0.10")
        sig = self.signal()
        self.assertEqual(gp.participate(23, sig["sid"])["status"], "ok")
        self.lot_mode()
        rep = gp.sync_fees(actor=OWNER)
        u = gp.get_user(23)
        self.assertEqual(u["fee_pct"], 10.0)                                  # مشارکت امروز با نرخ قبلی می‌ماند
        self.assertEqual(u["pending_change"]["fee_pct"], 20.0)
        self.assertEqual(rep["fee_scheduled"], 1)

    def test_sync_keeps_manual_fee(self):
        gp = self.gp
        self.member(24, balance=5000, lot="0.10")
        gp.patch_user(24, fee_pct=12.0)
        self.lot_mode()
        rep = gp.sync_fees(actor=OWNER)
        self.assertIn(24, rep["custom"])
        self.assertEqual(gp.get_user(24)["fee_pct"], 12.0)

    def test_sync_clamps_lot_for_member_without_history(self):
        gp = self.gp
        self.member(30, balance=1000, lot="0.50")                             # با قوانین قدیمی مجاز بود
        self.lot_mode()
        rep = gp.sync_fees(actor=OWNER)
        u = gp.get_user(30)
        self.assertEqual(u["lot"], 0.10)                                      # به سقف مجاز برای ۱۰۰۰ دلار رسید
        self.assertEqual((u["fee_pct"], u["fee_group"]), (20.0, "mid"))       # و نرخ با لات جدید حساب شد
        self.assertEqual(rep["lot_adjusted"], 1)
        self.assertEqual(rep["lot_changes"], [(30, 0.50, 0.10)])             # فقط در گزارش ادمین می‌آید
        self.assertFalse(u.get("notices"))

    def test_sync_raises_too_low_lot_to_minimum(self):
        gp = self.gp
        self.member(34, balance=5000, lot="0.01")                             # برای ۵۰۰۰ دلار خیلی کم
        self.lot_mode()
        gp.sync_fees(actor=OWNER)
        self.assertEqual(gp.get_user(34)["lot"], 0.10)

    def test_sync_never_changes_lot_of_member_with_history(self):
        gp = self.gp
        self.member(22, balance=1000, lot="0.50")
        sig = self.signal()
        self.assertEqual(gp.participate(22, sig["sid"])["status"], "ok")
        self.lot_mode()
        rep = gp.sync_fees(actor=OWNER)
        self.assertEqual(gp.get_user(22)["lot"], 0.50)                        # سابقه دارد: بدون اجازه‌ی خودش دست نمی‌زنیم
        self.assertIn(22, rep["out_of_range"])
        self.assertEqual(rep["lot_adjusted"], 0)

    def test_sync_does_not_touch_pending_members_fee_but_fixes_their_lot(self):
        gp = self.gp
        u = self.member(35, balance=1000, lot="0.50", approve=False)          # در انتظار بررسی
        self.lot_mode()
        gp.sync_fees(actor=OWNER)
        u = gp.get_user(35)
        self.assertEqual(u["lot"], 0.10)
        self.assertIsNone(u["fee_pct"])                                       # نرخ هنگام تأیید محاسبه می‌شود
        self.assertEqual(gp.approve_user(35, OWNER)["fee_pct"], 20.0)

    def test_sync_is_idempotent_and_skipped_in_balance_mode(self):
        gp = self.gp
        self.member(31, balance=1000, lot="0.50")
        self.assertTrue(gp.sync_fees(actor=OWNER).get("skipped"))             # fee_basis=balance
        self.lot_mode()
        gp.sync_fees(actor=OWNER)
        again = gp.sync_fees(actor=OWNER)
        self.assertEqual((again["lot_adjusted"], again["fee_now"], again["fee_scheduled"]), (0, 0, 0))

    def test_startup_migration_runs_once(self):
        gp = self.gp
        self.member(32, balance=5000, lot="0.10")
        self.lot_mode()
        gp.migrate_fee_basis()
        self.assertEqual(gp.get_user(32)["fee_pct"], 20.0)
        gp.patch_user(32, fee_pct=15.0)                                       # تغییر دستی بعد از مهاجرت
        gp.migrate_fee_basis()                                                # بار دوم خودکار اجرا نمی‌شود
        self.assertEqual(gp.get_user(32)["fee_pct"], 15.0)

    def test_sync_never_sends_anything_to_members(self):
        gp = self.gp
        self.member(33, balance=5000, lot="0.10")
        self.lot_mode()
        gp.sync_fees(actor=OWNER)
        self.assertFalse(hasattr(gp, "flush_user_notices"))
        self.assertFalse(gp.get_user(33).get("notices"))

    def test_new_texts_render(self):
        gp = self.gp
        self.lot_mode()
        txt = gp.t("ask_lot", lot_min="0.01", lot_max="1", lot_step="0.01", lot_lo="0.02",
                   lot_hi="0.10", balance="$1000", fee_tiers=gp.Raw(gp.fee_tiers_text()))
        self.assertIn("0.02 تا 0.10", txt)
        tiers = gp.fee_tiers_text()
        self.assertIn("لات تا 0.05: 30٪", tiers)
        self.assertIn("لات بیشتر از 0.30: 10٪", tiers)
        self.assertIn("لات تا 0.05", gp.t("rules"))
        self.assertNotIn("100 دلار", gp.t("rules"))
        self.assertIn("syncfees", gp.ADMIN_COMMANDS)
        self.assertIn("syncfees", gp.COMMAND_DESC)
        self.assertIn("/syncfees", "\n".join(gp.TEXTS.values()))


class Registration(Base):
    def test_full_registration_and_fee_group(self):
        u = self.member(1, balance=250, lot="0.10")
        self.assertEqual((u["validation"], u["fee_pct"], u["fee_group"], u["lot"]), ("approved", 20.0, "mid", 0.10))
        self.assertEqual(self.gp.access_state(u), "ok")

    def test_reset_registration_returns_to_start(self):
        gp = self.gp
        gp.ensure_user(31); gp.reg_begin(31)
        gp.reg_balance(31, "60"); gp.reg_lot(31, "0.01"); gp.reg_video(31, "f", "u", 5)
        self.assertEqual(gp.get_user(31)["reg_step"], "consent")
        self.assertTrue(gp.reg_reset(31))
        u = gp.get_user(31)
        self.assertEqual((u["validation"], u["reg_step"], u["declared_balance"], u["lot"]), ("draft", None, None, None))
        self.assertIn("بالانس حساب", gp.t("consent_prompt", balance="$60.00", lot="0.01"))

    def test_low_group_30_percent(self):
        self.assertEqual(self.member(2, balance=80, lot="0.05")["fee_pct"], 30.0)

    def test_persian_digits_accepted(self):
        gp = self.gp
        gp.ensure_user(5); gp.reg_begin(5)
        self.assertIsNone(gp.reg_balance(5, "۲۵۰"))
        self.assertEqual(gp.get_user(5)["declared_balance"], 250.0)

    def test_invalid_inputs(self):
        gp = self.gp
        gp.ensure_user(6); gp.reg_begin(6)
        self.assertEqual(gp.reg_balance(6, "abc")[0], "err_balance")
        gp.reg_balance(6, "250")
        self.assertEqual(gp.reg_lot(6, "5")[0], "err_lot_range")
        self.assertEqual(gp.reg_lot(6, "0.015")[0], "err_lot_step")

    def test_high_group_uses_default_rate_and_allows_override(self):
        gp = self.gp
        self.member(7, balance=900, lot="0.10", approve=False)
        self.assertEqual(gp.approve_user(7, OWNER)["fee_pct"], 10.0)      # نرخ پیش‌فرض گروه بالا (۱۰٪)
        self.member(8, balance=900, lot="0.10", approve=False)
        self.assertEqual(gp.approve_user(8, OWNER, fee_pct=15)["fee_pct"], 15.0)

    def test_cannot_approve_without_consent_or_twice(self):
        gp = self.gp
        gp.ensure_user(8)
        with self.assertRaises(gp.GoldError):
            gp.approve_user(8, OWNER)
        self.member(9)
        with self.assertRaises(gp.GoldError):
            gp.approve_user(9, OWNER)

    def test_consent_is_stored_with_version_and_hash(self):
        self.member(10, approve=False)
        c = self.gp.storage.consents.get({"uid": 10})
        self.assertEqual(c["version"], self.gp.CONSENT_VERSION)
        self.assertEqual(len(c["text_hash"]), 64)

    def test_reject_suspend_unsuspend(self):
        gp = self.gp
        self.member(11, approve=False)
        self.assertEqual(gp.reject_user(11, OWNER, "مغایرت")["validation"], "rejected")
        self.member(12)
        gp.suspend_user(12, OWNER, "تخلف")
        self.assertEqual(gp.access_state(gp.get_user(12)), "suspended")
        self.assertEqual(gp.unsuspend_user(12, OWNER)["validation"], "approved")

    def test_revalidation_cycle(self):
        gp = self.gp
        self.member(13)
        v = gp.request_revalidation(13, OWNER, "مغایرت موجودی", 24)
        self.assertEqual(gp.get_user(13)["validation"], "resubmit")
        self.assertTrue(v["deadline"] > v["requested_at"])
        self.assertEqual(gp.reg_video(13, "f2", "u2", 9), "recheck")
        self.assertEqual(gp.get_user(13)["validation"], "pending")
        self.assertEqual(gp.approve_user(13, OWNER)["validation"], "approved")


class Participation(Base):
    def test_one_click_registers_with_locked_lot_and_rate(self):
        gp = self.gp
        self.member(1)
        s = self.signal()
        r = gp.participate(1, s["sid"])
        self.assertEqual(r["status"], "ok")
        p = r["participation"]
        self.assertEqual((p["lot"], p["fee_pct"], p["signal_version"], p["entry_ref"]), (0.10, 20.0, 1, 2650.0))
        self.assertEqual(r["snapshot"]["sid"], s["sid"])

    def test_duplicate_click_is_idempotent(self):
        gp = self.gp
        self.member(1)
        s = self.signal()
        first = gp.participate(1, s["sid"])
        again = gp.participate(1, s["sid"])
        self.assertEqual(again["status"], "duplicate")
        self.assertEqual(again["participation"]["pid"], first["participation"]["pid"])
        self.assertEqual(gp.storage.participations.count({"uid": 1}), 1)

    def test_gate_for_every_state(self):
        gp = self.gp
        s = self.signal()
        self.assertEqual(gp.participate(99, s["sid"])["status"], "not_registered")
        self.member(2, approve=False)
        self.assertEqual(gp.participate(2, s["sid"])["status"], "pending")
        self.member(3)
        gp.restrict_user(3, OWNER, True, "x")
        self.assertEqual(gp.participate(3, s["sid"])["status"], "restricted")
        self.member(4)
        gp.suspend_user(4, OWNER, "x")
        self.assertEqual(gp.participate(4, s["sid"])["status"], "suspended")
        self.assertEqual(gp.participate(1, "G000000-99")["status"], "not_found")

    def test_draft_is_invisible_and_expired_rejected(self):
        gp = self.gp
        self.member(1)
        d = self.signal(publish=False)
        self.assertEqual(gp.participate(1, d["sid"])["status"], "not_found")
        s = self.signal()
        gp.storage.signals.update({"sid": s["sid"]}, set={"valid_until": gp.iso(gp.utcnow() - timedelta(minutes=1))})
        self.assertEqual(gp.participate(1, s["sid"])["status"], "expired")

    def test_closed_signal_rejects_new_participation(self):
        gp = self.gp
        self.member(1)
        s = self.signal()
        gp.close_signal(s["sid"], 2655, "manual", OWNER)
        self.assertEqual(gp.participate(1, s["sid"])["status"], "closed")

    def test_revision_keeps_old_version_for_existing_participants(self):
        gp = self.gp
        self.member(1)
        s = self.signal()
        gp.participate(1, s["sid"])
        new, uids = gp.revise_signal(s["sid"], OWNER, "sl: 2638\ntp: 2662")
        self.assertEqual((new["version"], uids), (2, [1]))
        self.member(2)
        self.assertEqual(gp.participate(2, s["sid"])["participation"]["signal_version"], 2)
        self.assertEqual(gp.storage.participations.get({"uid": 1})["signal_version"], 1)
        self.assertEqual(gp.snapshot_of(s["sid"], 1)["sl"], 2640.0)

    def test_revision_cannot_flip_direction_or_break_levels(self):
        gp = self.gp
        s = self.signal()
        with self.assertRaises(gp.GoldError):
            gp.revise_signal(s["sid"], OWNER, "sl: 2700")      # حد ضرر خرید بالاتر از ورود

    def test_lot_change_applies_only_to_future_days(self):
        gp = self.gp
        self.member(1)
        gp.set_lot(1, "0.20", OWNER)
        u = gp.get_user(1)
        self.assertEqual(u["lot"], 0.10)
        self.assertEqual(u["pending_change"]["effective_day"], gp.next_day(gp.trading_day()))
        s = self.signal()
        self.assertEqual(gp.participate(1, s["sid"])["participation"]["lot"], 0.10)
        gp.storage.users.update({"uid": 1}, set={"pending_change": {"lot": 0.20, "effective_day": gp.trading_day()}})
        s2 = self.signal()
        self.assertEqual(gp.participate(1, s2["sid"])["participation"]["lot"], 0.20)

    def test_fee_rate_change_never_rewrites_old_rows(self):
        gp = self.gp
        self.member(1)
        s = self.signal()
        gp.participate(1, s["sid"])
        gp.set_fee_pct(1, 35, OWNER)
        self.assertEqual(gp.storage.participations.get({"uid": 1})["fee_pct"], 20.0)


class Concurrency(Base):
    def test_simultaneous_double_clicks_register_exactly_once_each(self):
        import threading
        gp = self.gp
        s = self.signal()
        for uid in range(1, 11):
            self.member(uid)
        out = []
        def click(uid): out.append(gp.participate(uid, s["sid"])["status"])
        threads = [threading.Thread(target=click, args=(uid,)) for uid in range(1, 11) for _ in range(3)]
        [t.start() for t in threads]; [t.join() for t in threads]
        self.assertEqual(out.count("ok"), 10)
        self.assertEqual(out.count("duplicate"), 20)
        rows = gp.storage.participations.find({}, sort=("seq", 1))
        self.assertEqual([r["seq"] for r in rows], list(range(1, 11)))
        self.assertTrue(gp.verify_ledger()["ok"])


class Ledger(Base):
    def test_hash_chain_ok_then_detects_tampering(self):
        gp = self.gp
        s = self.signal()
        for uid in (1, 2, 3):
            self.member(uid)
            gp.participate(uid, s["sid"])
        self.assertEqual(gp.verify_ledger(), {"ok": True, "count": 3, "broken_at": None})
        gp.storage.participations._rows[1]["lot"] = 0.99
        r = gp.verify_ledger()
        self.assertFalse(r["ok"])
        self.assertEqual(r["broken_at"], 2)

    def test_sequence_is_gapless(self):
        gp = self.gp
        s = self.signal()
        for uid in range(1, 6):
            self.member(uid)
            gp.participate(uid, s["sid"])
        self.assertEqual([p["seq"] for p in gp.storage.participations.find({}, sort=("seq", 1))], [1, 2, 3, 4, 5])


class Settlement(Base):
    def run_signals(self, exits, uid=1):
        gp = self.gp
        sids = []
        for ex in exits:
            s = self.signal()
            gp.participate(uid, s["sid"])
            gp.close_signal(s["sid"], ex, "manual", OWNER)
            sids.append(s)
        return sids[0]["day"]

    def test_net_daily_spec_example(self):
        gp = self.gp
        self.member(1)                                       # لات 0.10 — نرخ ۲۰٪
        day = self.run_signals([2654, 2647.5, 2651])         # +40  −25  +10
        res = gp.settle_day(day, OWNER)
        inv = res["invoices"][0]
        self.assertEqual((inv["positive"], inv["negative"], inv["net"], inv["amount"]), (50.0, -25.0, 25.0, 5.0))
        self.assertEqual((inv["status"], inv["count"], inv["fee_pct"], inv["lot"]), ("Pending", 3, 20.0, 0.10))
        self.assertEqual(res["fees"], D("5.00"))

    def test_losing_day_has_no_fee_and_no_carry_over(self):
        gp = self.gp
        self.member(1)
        day = self.run_signals([2645])                       # −50
        inv = gp.settle_day(day, OWNER)["invoices"][0]
        self.assertEqual((inv["amount"], inv["status"], inv["no_fee"]), (0.0, "Paid", True))
        self.assertEqual(inv["net"], -50.0)
        # زیان به روز بعد منتقل نمی‌شود: روز بسته‌شده سیگنال تازه نمی‌پذیرد و مبلغ بدهی صفر است
        with self.assertRaises(gp.GoldError) as cm:
            self.signal()
        self.assertEqual(cm.exception.key, "err_publish_day_closed")
        self.assertEqual(gp.storage.invoices.count({"status": {"$in": ["Pending", "Overdue"]}}), 0)

    def test_fee_is_net_not_per_signal(self):
        gp = self.gp
        self.member(1)
        day = self.run_signals([2654, 2647.5])               # +40 −25 ⇒ ۱۵ × ۲۰٪ = ۳ (نه ۸)
        self.assertEqual(gp.settle_day(day, OWNER)["invoices"][0]["amount"], 3.0)

    def test_settle_guards(self):
        gp = self.gp
        self.member(1)
        s = self.signal()
        gp.participate(1, s["sid"])
        with self.assertRaises(gp.GoldError) as cm:
            gp.settle_day(s["day"], OWNER)
        self.assertEqual(cm.exception.key, "err_open_signals")
        gp.close_open_signals(s["day"], 2655, OWNER)
        gp.settle_day(s["day"], OWNER)
        with self.assertRaises(gp.GoldError):
            gp.settle_day(s["day"], OWNER)                    # دفتر بسته است
        with self.assertRaises(gp.GoldError) as cm:
            gp.close_signal(s["sid"], 2660, "x", OWNER, correction=True)
        self.assertEqual(cm.exception.key, "err_day_closed")

    def test_correction_before_settlement_recomputes(self):
        gp = self.gp
        self.member(1)
        s = self.signal()
        gp.participate(1, s["sid"])
        gp.close_signal(s["sid"], 2654, "manual", OWNER)
        gp.close_signal(s["sid"], 2652, "fix", OWNER, correction=True)
        self.assertEqual(gp.storage.participations.get({"uid": 1})["result"]["net"], 20.0)

    def test_cancel_voids_participations(self):
        gp = self.gp
        self.member(1)
        s = self.signal()
        gp.participate(1, s["sid"])
        _, uids = gp.cancel_signal(s["sid"], OWNER, "خطای انتشار")
        self.assertEqual(uids, [1])
        self.assertEqual(gp.day_summary(s["day"])["participations"], 0)

    def test_payment_flow_and_overdue_blocks_new_participation(self):
        gp = self.gp
        self.member(1)
        day = self.run_signals([2654])
        late = self.signal()                                 # سیگنال دیگری که عضو هنوز در آن مشارکت نکرده
        gp.close_signal(late["sid"], 2655, "m", OWNER)
        inv = gp.settle_day(day, OWNER)["invoices"][0]
        self.assertEqual(gp.claim_payment(inv["invoice_id"], 1), "ok")
        self.assertEqual(gp.claim_payment(inv["invoice_id"], 1), "duplicate")
        self.assertEqual(gp.claim_payment(inv["invoice_id"], 2), "unknown")
        gp.storage.invoices.update({"invoice_id": inv["invoice_id"]}, set={"due_at": gp.iso(gp.utcnow() - timedelta(hours=1))})
        self.assertEqual(len(gp.refresh_overdue()), 1)
        self.assertEqual(gp.access_state(gp.get_user(1)), "overdue")
        self.assertEqual(gp.participate(1, late["sid"])["status"], "overdue")
        gp.mark_paid(inv["invoice_id"], OWNER, "ok")
        self.assertEqual(gp.access_state(gp.get_user(1)), "ok")
        self.assertEqual(gp.participate(1, late["sid"])["status"], "closed")     # دسترسی برگشت؛ سیگنال بسته است
        self.assertEqual(gp.storage.invoices.count({"invoice_id": inv["invoice_id"]}), 1)   # سابقه حذف نمی‌شود

    def test_two_members_independent_net(self):
        gp = self.gp
        self.member(1, balance=250, lot="0.10")              # ۲۰٪
        self.member(2, balance=60, lot="0.05")               # ۳۰٪
        for ex in (2654, 2647.5):
            s = self.signal()
            gp.participate(1, s["sid"]); gp.participate(2, s["sid"])
            gp.close_signal(s["sid"], ex, "m", OWNER)
        inv = {i["uid"]: i for i in gp.settle_day(s["day"], OWNER)["invoices"]}
        self.assertEqual(inv[1]["amount"], 3.0)              # (40−25)×۲۰٪
        self.assertEqual(inv[2]["amount"], 2.25)             # (20−12.5)×۳۰٪


class SignalOutcomes(Base):
    """لغو پیش از فعال‌شدن، ریسک‌فری و نوع نتیجه‌ی سیگنال (ثبت در سوابق، بدون اثر منفی روی کارمزد)."""

    def test_cancel_before_activation_is_limit_cancel_and_voids_without_fee(self):
        gp = self.gp
        self.member(1)
        s = self.signal()
        gp.participate(1, s["sid"])
        sig, uids = gp.cancel_signal(s["sid"], OWNER, "قیمت به ورود نرسید")
        self.assertEqual((sig["outcome"], uids), ("limit_cancelled", [1]))
        self.assertEqual(sig["close_reason"], "قیمت به ورود نرسید")
        self.assertEqual(gp.storage.participations.get({"uid": 1})["status"], "void")
        self.assertEqual(sig["events"][-1]["kind"], "limit_cancelled")

    def test_cancel_after_activation_is_plain_cancel(self):
        gp = self.gp
        self.member(1)
        s = self.signal()
        gp.participate(1, s["sid"])
        gp.mark_activated(s["sid"], OWNER, "فعال شد")
        sig, _ = gp.cancel_signal(s["sid"], OWNER, "خبر مهم")
        self.assertEqual(sig["outcome"], "cancelled")
        self.assertEqual([e["kind"] for e in sig["events"]], ["activated", "cancelled"])

    def test_risk_free_then_exit_at_entry_has_no_profit_and_no_fee(self):
        gp = self.gp
        self.member(1)
        s = self.signal()
        gp.participate(1, s["sid"])
        sig, uids = gp.set_risk_free(s["sid"], OWNER, "ریسک‌فری")
        self.assertEqual(uids, [1])
        self.assertTrue(sig["risk_free_at"] and sig["activated_at"])          # ریسک‌فری یعنی سیگنال فعال هم بوده
        with self.assertRaises(gp.GoldError):
            gp.set_risk_free(s["sid"], OWNER)                                  # دوباره ممکن نیست
        res = gp.close_signal(s["sid"], 2650, "manual", OWNER)
        closed = res["signal"]
        self.assertEqual((closed["outcome"], closed["exit_pips"], closed["exit_rr"]), ("risk_free_exit", 0.0, 0.0))
        self.assertEqual(gp.fee_for(res["participations"][0]["result"]["net"], 20), 0)

    def test_close_outcomes_and_derived_pips_rr(self):
        gp = self.gp
        cases = [(2660, "target", 100.0, 1.0), (2655, "profit", 50.0, 0.5),
                 (2640, "stop_loss", -100.0, -1.0), (2645, "loss", -50.0, -0.5), (2650, "breakeven", 0.0, 0.0)]
        for px, outcome, pips, rr in cases:
            s = self.signal()
            c = gp.close_signal(s["sid"], px, "manual", OWNER, note="تست")["signal"]
            self.assertEqual((c["outcome"], c["exit_pips"], c["exit_rr"]), (outcome, pips, rr), px)
            self.assertEqual(c["close_note"], "تست")
        self.assertEqual(c["events"][-1]["kind"], "closed")

    def test_participate_flow_unchanged_after_activation_mark(self):
        gp = self.gp
        self.member(1)
        s = self.signal()
        with self.assertRaises(gp.GoldError):
            gp.mark_activated(self.signal(publish=False)["sid"], OWNER)       # پیش‌نویس قابل علامت‌گذاری نیست
        gp.mark_activated(s["sid"], OWNER)
        with self.assertRaises(gp.GoldError):
            gp.mark_activated(s["sid"], OWNER)                                 # تکراری
        self.assertEqual(gp.participate(1, s["sid"])["status"], "ok")


class Exceptions(Base):
    def test_open_decide_and_void(self):
        gp = self.gp
        self.member(1)
        s = self.signal()
        gp.participate(1, s["sid"])
        ex = gp.open_exception(1, "technical", f"اختلال در {s['sid']}", signal_id=s["sid"])
        self.assertTrue(ex["deadline"] > ex["created_at"])
        done = gp.decide_exception(ex["eid"], OWNER, "approve", "تأیید شد")
        self.assertEqual((done["status"], done["decision"]["voided"]), ("approved", True))
        self.assertEqual(gp.day_summary(s["day"])["participations"], 0)
        self.assertGreaterEqual(len(done["history"]), 2)

    def test_unknown_signal_and_late_claim(self):
        gp = self.gp
        self.member(1)
        with self.assertRaises(gp.GoldError) as cm:
            gp.open_exception(1, "technical", "x", signal_id="G000000-01")
        self.assertEqual(cm.exception.key, "exc_signal_unknown")
        s = self.signal()
        gp.storage.signals.update({"sid": s["sid"]}, set={"published_at": gp.iso(gp.utcnow() - timedelta(hours=200))})
        with self.assertRaises(gp.GoldError) as cm:
            gp.open_exception(1, "market", "x", signal_id=s["sid"])
        self.assertEqual(cm.exception.key, "exc_too_late")

    def test_warn_restrict_suspend_actions(self):
        gp = self.gp
        self.member(1)
        ex = gp.open_exception(1, "lot_mismatch", "x")
        gp.decide_exception(ex["eid"], OWNER, "warn", "اخطار")
        self.assertEqual(gp.get_user(1)["warnings"], 1)
        gp.decide_exception(ex["eid"], OWNER, "restrict", "محدود")
        self.assertTrue(gp.get_user(1)["restricted"])
        gp.decide_exception(ex["eid"], OWNER, "suspend", "تعلیق")
        self.assertEqual(gp.get_user(1)["validation"], "suspended")


class Permissions(Base):
    def test_roles(self):
        gp = self.gp
        self.assertTrue(gp.can(1001, "*") and gp.can(1001, "validate"))
        self.assertTrue(gp.can(1002, "validate") and gp.can(1002, "exceptions"))
        self.assertFalse(gp.can(1002, "*"))
        self.assertFalse(gp.can(555, "view"))

    def test_audit_trail_written_for_sensitive_actions(self):
        gp = self.gp
        self.member(1)
        s = self.signal()
        gp.participate(1, s["sid"])
        gp.close_signal(s["sid"], 2655, "m", OWNER)
        gp.settle_day(s["day"], OWNER)
        actions = {a["action"] for a in gp.storage.audit.find({})}
        self.assertTrue({"member.approve", "signal.create", "signal.publish", "signal.close", "day.settle"} <= actions)

    def test_setting_changes_are_validated_and_audited(self):
        gp = self.gp
        self.assertEqual(gp.set_setting("fee_pct_high", "15", OWNER), 15.0)
        self.assertEqual(gp.cfg()["fee_pct_high"], 15.0)
        with self.assertRaises(gp.GoldError):
            gp.set_setting("fee_pct_high", "none", OWNER)
        for k, v in (("timezone", "Mars/Base"), ("day_start_hour", "25"), ("fee_pct_low", "150"), ("nope", "1")):
            with self.assertRaises(gp.GoldError):
                gp.set_setting(k, v, OWNER)


class Reports(Base):
    def setUp(self):
        super().setUp()
        gp = self.gp
        self.member(1, balance=250, lot="0.10")
        gp.storage.users.update({"uid": 1}, set={"full_name": "=HYPERLINK(\"x\")"})
        for ex in (2654, 2647.5):
            s = self.signal()
            gp.participate(1, s["sid"])
            gp.close_signal(s["sid"], ex, "m", OWNER)
        self.day = s["day"]
        self.sid = s["sid"]

    def test_period_report_totals(self):
        gp = self.gp
        gp.settle_day(self.day, OWNER)
        r = gp.period_report(self.day, self.day)
        self.assertEqual((r["positive"], r["negative"], r["net"], r["fees"], r["unpaid"]),
                         (D("40.00"), D("-25.00"), D("15.00"), D("3.00"), D("3.00")))
        self.assertEqual(r["participations"], 2)

    def test_period_report_validates_range(self):
        gp = self.gp
        for a, b in (("2026-13-01", "2026-12-01"), ("2026-12-02", "2026-12-01"), ("x", "y")):
            with self.assertRaises(gp.GoldError):
                gp.period_report(a, b)

    def test_signal_scorecard(self):
        c = self.gp.signal_scorecard(self.sid)
        self.assertEqual((c["participations"], c["wins"], c["losses"], c["net"]), (1, 0, 1, D("-25.00")))

    def test_user_history_hides_internal_state(self):
        h = self.gp.user_history(1)
        self.assertNotIn("awaiting", h["user"])
        self.assertEqual((h["participations"], h["days"]), (2, 1))

    def test_csv_export_is_formula_safe(self):
        gp = self.gp
        gp.settle_day(self.day, OWNER)
        text, n = gp.day_csv(self.day)
        self.assertEqual(n, 1)
        rows = text.strip().splitlines()
        self.assertEqual(rows[0].split(",")[0:3], ["day", "uid", "name"])
        self.assertIn("'=HYPERLINK", rows[1])
        with self.assertRaises(gp.GoldError):
            gp.day_csv("not-a-day")

    def test_members_list_filters(self):
        gp = self.gp
        self.member(2, approve=False)
        self.assertEqual(gp.members_list("approved")["total"], 1)
        self.assertEqual(gp.members_list("pending")["total"], 1)
        self.assertEqual(gp.members_list()["total"], 2)
        with self.assertRaises(gp.GoldError):
            gp.members_list("bogus")


class Maintenance(Base):
    def test_periodic_recheck_runs_once_per_cycle(self):
        gp = self.gp
        self.member(1)
        self.assertEqual(gp.run_periodic_recheck(), [])                  # خاموش (recheck_days=0)
        gp.set_setting("recheck_days", "30", OWNER)
        gp.storage.users.update({"uid": 1}, set={"last_verified_at": gp.iso(gp.utcnow() - timedelta(days=45))})
        done = gp.run_periodic_recheck()
        self.assertEqual([u["uid"] for u, _ in done], [1])
        self.assertEqual(gp.get_user(1)["validation"], "resubmit")
        self.assertEqual(gp.run_periodic_recheck(), [])                  # دوباره صادر نمی‌شود

    def test_expired_recheck_reported_once(self):
        gp = self.gp
        self.member(1)
        v = gp.request_revalidation(1, OWNER, "x", 1)
        gp.storage.validations.update({"vid": v["vid"]}, set={"deadline": gp.iso(gp.utcnow() - timedelta(minutes=5))})
        self.assertEqual(len(gp.expired_rechecks()), 1)
        self.assertEqual(gp.expired_rechecks(), [])

    def test_video_purge_keeps_record(self):
        gp = self.gp
        self.member(1)
        gp.set_setting("video_keep_days", "1", OWNER)
        gp.storage.validations.update({"uid": 1}, set={"reviewed_at": gp.iso(gp.utcnow() - timedelta(days=5))})
        self.assertEqual(gp.purge_old_videos(), 1)
        v = gp.storage.validations.get({"uid": 1})
        self.assertIsNone(v["file_id"])
        self.assertEqual(v["status"], "approved")


class TextStandards(unittest.TestCase):
    """استاندارد نوشتار: فارسی روان، نشانه‌های متنی ظریف و ایموجی بسیار محدود."""
    def setUp(self):
        self.gp = fresh()

    def test_every_template_formats(self):
        gp = self.gp
        for key, tpl in gp.TEXTS.items():
            fields = {f.split(".")[0].split("[")[0] for _, f, _, _ in string.Formatter().parse(tpl) if f}
            out = gp.t(key, **{f: "x" for f in fields})
            if key != "err_generic":
                self.assertNotEqual(out, gp.TEXTS["err_generic"], f"قالب خراب: {key}")

    def test_no_decorative_emoji(self):
        gp = self.gp
        blobs = list(gp.TEXTS.values()) + list(gp.BTN.values()) + list(gp.COMMAND_DESC.values())
        allowed = set("✨📌")
        emoji_count = 0
        for b in blobs:
            for ch in b:
                if ord(ch) >= 0x1F000:
                    self.assertIn(ch, allowed, f"ایموجی نامناسب در: {b[:40]}")
                    emoji_count += 1
        self.assertLessEqual(emoji_count, 2, "ایموجی‌ها باید بسیار محدود باشند")


    def test_visible_digits_are_latin(self):
        gp = self.gp
        persian_digits = set("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩")
        for value in list(gp.TEXTS.values()) + list(gp.BTN.values()) + list(gp.COMMAND_DESC.values()):
            self.assertFalse(persian_digits.intersection(value))
        self.assertIn("0.01", gp.t("err_lot_range", lot_min="۰.۰۱", lot_max="۰.۱۰"))

    def test_first_registration_screen_has_no_rules_button(self):
        markup = self.gp.reg_start_kb()
        if not hasattr(markup, "inline_keyboard"):
            self.skipTest("python-telegram-bot نصب نیست (شبیه‌ساز سبک دکمه‌ها را نگه نمی‌دارد)")
        callbacks = [button.callback_data for row in markup.inline_keyboard for button in row]
        self.assertEqual(callbacks, ["reg:start", "reg:decline"])

    def test_brand_and_rules_copy(self):
        gp = self.gp
        self.assertIn("Azadi Vip", gp.t("welcome"))
        self.assertIn("تعهدات و قوانین", gp.BTN["rules"])
        self.assertIn("{fee_tiers}", gp.TEXTS["rules"])               # نرخ‌ها پویا و از تنظیمات پر می‌شوند
        self.assertIn("10٪", gp.t("rules"))
        self.assertNotIn("GOLD PASS", "\n".join(gp.TEXTS.values()))
        self.assertNotIn("نسخه {version}", gp.TEXTS["rules"])

    def test_button_lengths_fit_telegram(self):
        for k, v in self.gp.BTN.items():
            self.assertLessEqual(len(v), 40, k)

    def test_buttons_have_no_automatic_glyph_prefix(self):
        for key in ("main", "recheck", "signals_menu", "performance_menu", "help_menu", "get_signal"):
            self.assertFalse(self.gp.BTN[key].startswith(("✓", "✕", "◆", "◇")), key)

    def test_text_symbols_are_used_in_headings_and_highlights(self):
        self.assertIn("✦", self.gp.t("rules"))
        self.assertIn("◆", self.gp.t("rules", version=self.gp.CONSENT_VERSION))
        self.assertIn("!", self.gp.t("channel_signal", sid="GP-001", direction="x", levels="x", rr="1:2",
                                     valid_until="12:00", valid_min=60, notes=""))

    def test_html_escaping_of_user_values(self):
        self.assertIn("&lt;b&gt;", self.gp.t("a_done") + self.gp.t("a_ask_note_exc", eid="<b>"))



# ══════════════════════════════════════════════════════════════════
# لایه‌ی ربات با bot شبیه‌سازی‌شده: ثبت‌نام → تأیید → انتشار → کلیک → تسویه، و دستورهای مدیریت.
# ══════════════════════════════════════════════════════════════════

OWNER, REVIEWER = 1001, 1002


class FakeBot:
    def __init__(self):
        self.sent = []          # (kind, chat_id, text)
        self.markups = []
        self.docs = []
        self.photos = []        # (chat_id, file_id)
        self.non_members = set()    # کاربرهایی که عضو کانال نیستند (پیش‌فرض: همه عضو)
        self.member_error = False   # شبیه‌سازی «ربات ادمین کانال نیست»
        self.chat_calls = 0

    async def get_chat_member(self, chat_id, user_id):
        if self.member_error:
            raise self_telegram_error("Forbidden: bot is not a member of the channel chat")
        return NS(status="left" if user_id in self.non_members else "member", is_member=False)

    async def get_chat(self, chat_id):
        self.chat_calls += 1
        return NS(username="azadi_channel", invite_link=None)

    async def send_message(self, chat_id, text, parse_mode=None, reply_markup=None, disable_web_page_preview=None):
        self.sent.append(("msg", chat_id, text)); self.markups.append(reply_markup)
        return NS(message_id=len(self.sent))

    async def send_photo(self, chat_id, photo, caption="", parse_mode=None, reply_markup=None):
        self.sent.append(("photo", chat_id, caption)); self.markups.append(reply_markup)
        self.photos.append((chat_id, photo))
        return NS(message_id=len(self.sent))

    async def send_video(self, chat_id, fid, caption="", parse_mode=None, reply_markup=None):
        self.sent.append(("video", chat_id, caption)); return NS(message_id=1)

    async def send_document(self, chat_id, document=None, filename=None, caption="", parse_mode=None):
        self.docs.append((chat_id, filename, document.read().decode("utf-8"), caption)); return NS(message_id=1)

    def texts(self, chat_id=None):
        return [t for _, c, t in self.sent if chat_id is None or c == chat_id]


class Query:
    def __init__(self, data):
        self.data, self.message, self.answers = data, None, []
    async def answer(self, *a, **k): self.answers.append((a, k))


def self_telegram_error(msg):
    return load().TelegramError(msg)


def run(coro):
    return asyncio.run(coro)


class BotBase(unittest.TestCase):
    def setUp(self):
        self.gp = fresh()
        self.bot = FakeBot()

    def update(self, uid, text=None, data=None, video=False):
        msg = NS(text=text, video=NS(file_id="F", file_unique_id="U", duration=9) if video else None, video_note=None,
                 photo=None, document=None)
        return NS(effective_user=NS(id=uid, username=f"u{uid}", full_name=f"عضو {uid}"),
                  effective_chat=NS(id=uid, type="private"), message=msg,
                  callback_query=Query(data) if data else None, get_bot=lambda: self.bot)

    def ctx(self, args=None):
        return NS(bot=self.bot, args=args or [])

    def cmd(self, fn, uid, text, args=None):
        run(fn(self.update(uid, text), self.ctx(args)))

    def click(self, uid, data):
        run(self.gp.on_callback(self.update(uid, data=data), self.ctx()))

    def say(self, uid, text):
        run(self.gp.on_message(self.update(uid, text), self.ctx()))

    def register_member(self, uid=7, balance="250", lot="0.10"):
        gp = self.gp
        self.cmd(gp.cmd_start, uid, "/start")
        self.click(uid, "reg:start")
        self.say(uid, balance); self.say(uid, lot)
        run(gp.on_video(self.update(uid, video=True), self.ctx()))
        self.click(uid, "reg:accept")


class BotForcedJoin(BotBase):
    """عضویت اجباری: بدون عضویت در کانال، ثبت‌نام شروع نمی‌شود."""

    def setUp(self):
        super().setUp()
        self.buttons = []                       # (متن, callback_data, url) همه‌ی دکمه‌های ساخته‌شده
        outer, real = self, self.gp.InlineKeyboardButton

        class Rec:
            def __init__(self, text, callback_data=None, url=None, **kw):
                outer.buttons.append((text, callback_data, url))
        self.gp.InlineKeyboardButton = Rec
        self.addCleanup(setattr, self.gp, "InlineKeyboardButton", real)

    def _url_buttons(self):
        return [u for _t, _c, u in self.buttons if u]

    def test_non_member_cannot_start_registration(self):
        gp = self.gp
        self.bot.non_members.add(30)
        self.cmd(gp.cmd_start, 30, "/start"); self.click(30, "reg:start")
        self.assertIn(gp.t("join_required"), self.bot.texts(30))
        self.assertNotIn(gp.t("ask_balance"), self.bot.texts(30))
        self.assertIsNone(gp.get_user(30).get("reg_step"))          # مرحله‌ای شروع نشده
        self.assertIn("https://t.me/azadi_channel", self._url_buttons())

    def test_after_joining_check_button_starts_registration(self):
        gp = self.gp
        self.bot.non_members.add(31)
        self.cmd(gp.cmd_start, 31, "/start"); self.click(31, "reg:start")
        self.bot.non_members.discard(31)                             # کاربر عضو کانال شد
        self.click(31, "reg:joined")
        self.assertEqual(gp.get_user(31)["reg_step"], "balance")
        self.assertIn(gp.t("ask_balance"), self.bot.texts(31))

    def test_check_button_still_not_member_shows_alert_and_blocks(self):
        gp = self.gp
        self.bot.non_members.add(32)
        self.cmd(gp.cmd_start, 32, "/start")
        upd = self.update(32, data="reg:joined")
        run(gp.on_callback(upd, self.ctx()))
        self.assertEqual(upd.callback_query.answers, [((gp.t("join_still_missing"),), {"show_alert": True})])
        self.assertIsNone(gp.get_user(32).get("reg_step"))

    def test_typed_steps_blocked_for_user_who_left_midway(self):
        gp = self.gp
        self.cmd(gp.cmd_start, 33, "/start"); self.click(33, "reg:start")
        self.bot.non_members.add(33)                                 # وسط ثبت‌نام از کانال خارج شد
        self.say(33, "250")
        self.assertIsNone(gp.get_user(33)["declared_balance"])
        self.assertIn(gp.t("join_required"), self.bot.texts(33))
        self.bot.non_members.discard(33)
        self.say(33, "250")
        self.assertEqual(gp.get_user(33)["declared_balance"], 250.0)

    def test_resume_and_final_accept_are_gated(self):
        gp = self.gp
        self.cmd(gp.cmd_start, 34, "/start"); self.click(34, "reg:start"); self.say(34, "250")
        self.bot.non_members.add(34)
        self.bot.sent.clear()
        self.click(34, "reg:resume")
        self.assertEqual(self.bot.texts(34), [gp.t("join_required")])      # فقط پیام عضویت؛ پرسش لات نیامد

    def test_member_registers_normally(self):
        gp = self.gp
        self.register_member(35)
        self.assertEqual(gp.get_user(35)["validation"], "pending")

    def test_switch_off_or_no_channel_disables_gate(self):
        gp = self.gp
        self.bot.non_members.add(36)
        gp.set_setting("force_join_enabled", "0", OWNER)
        self.cmd(gp.cmd_start, 36, "/start"); self.click(36, "reg:start")
        self.assertEqual(gp.get_user(36)["reg_step"], "balance")

    def test_membership_check_failure_does_not_lock_everyone(self):
        gp = self.gp
        self.bot.member_error = True                                 # ربات ادمین کانال نیست
        self.cmd(gp.cmd_start, 37, "/start"); self.click(37, "reg:start")
        self.assertEqual(gp.get_user(37)["reg_step"], "balance")

    def test_custom_channel_link_setting_validated_and_used(self):
        gp = self.gp
        with self.assertRaises(gp.GoldError):
            gp.set_setting("channel_link", "not a link", OWNER)
        gp.set_setting("channel_link", "@mychannel", OWNER)
        self.bot.non_members.add(38)
        self.cmd(gp.cmd_start, 38, "/start"); self.click(38, "reg:start")
        self.assertIn("https://t.me/mychannel", self._url_buttons())
        self.assertEqual(self.bot.chat_calls, 0)


class BotRegistration(BotBase):
    def test_new_user_sees_welcome_with_start_button(self):
        gp = self.gp
        self.cmd(gp.cmd_start, 7, "/start")
        self.assertIn(gp.t("welcome"), self.bot.texts(7))

    def test_three_step_registration_notifies_staff_with_video(self):
        gp = self.gp
        self.register_member(7)
        u = gp.get_user(7)
        self.assertEqual((u["validation"], u["reg_step"], u["lot"], u["declared_balance"]), ("pending", "done", 0.10, 250.0))
        kinds = {(k, c) for k, c, _ in self.bot.sent}
        self.assertIn(("video", OWNER), kinds)
        self.assertIn(("video", REVIEWER), kinds)                  # ویدئو فقط به ادمین/بازبین می‌رسد
        self.assertNotIn(("video", 7), kinds)
        self.assertIn(gp.t("submitted"), self.bot.texts(7))

    def test_wrong_input_gets_clear_error_not_raw_exception(self):
        gp = self.gp
        self.cmd(gp.cmd_start, 8, "/start"); self.click(8, "reg:start")
        self.say(8, "abc")
        self.assertIn(gp.t("err_balance"), self.bot.texts(8))
        self.say(8, "250"); self.say(8, "9")
        self.assertIn(gp.t("err_lot_range", lot_min=gp.fmt_lot(0.01), lot_max=gp.fmt_lot(1)), self.bot.texts(8))

    def test_pending_user_clicking_signal_is_told_to_wait(self):
        gp = self.gp
        self.register_member(7)
        s = self._published()
        self.cmd(gp.cmd_start, 7, "/start", [f"sig_{s['sid']}"])
        self.assertIn(gp.t("status_pending"), self.bot.texts(7))

    def test_unregistered_click_shows_access_message(self):
        gp = self.gp
        s = self._published()
        self.cmd(gp.cmd_start, 55, "/start", [f"sig_{s['sid']}"])
        self.assertIn(gp.t("no_access"), self.bot.texts(55))

    def _published(self):
        gp = self.gp
        s = gp.create_signal(OWNER, {"direction": "BUY", "entry_low": gp.D(2650), "entry_high": gp.D(2650),
                                     "sl": gp.D(2640), "tps": [gp.D(2660)]})
        return gp.publish_signal(s["sid"], OWNER)


class EndToEnd(BotBase):
    def test_admin_approves_publishes_member_clicks(self):
        gp = self.gp
        self.register_member(7)
        self.click(OWNER, "adm:ap:7")
        self.assertIn(gp.t("approved"), self.bot.texts(7))
        self.assertEqual(gp.get_user(7)["validation"], "approved")

        self.cmd(gp.cmd_newsignal, OWNER, "/newsignal\nbuy\nentry: 2650\nsl: 2640\ntp: 2660, 2670\nvalid: 90\nnote: تست")
        sid = gp.storage.signals.get({})["sid"]
        self.click(OWNER, f"adm:pub:{sid}")
        channel = self.bot.texts("-100123")
        self.assertEqual(len(channel), 1)
        self.assertNotIn("2650", channel[0])                       # مشخصات اصلی در کانال منتشر نمی‌شود
        self.assertNotIn("2640", channel[0])

        before = len(self.bot.texts(7))
        self.cmd(gp.cmd_start, 7, "/start", [f"sig_{sid}"])
        msgs = self.bot.texts(7)[before:]
        self.assertIn(gp.t("participation_ok"), msgs)
        self.assertTrue(any("2650.00" in m and "2640.00" in m and "0.10" in m for m in msgs))   # مشخصات کامل فقط در ربات

        self.cmd(gp.cmd_start, 7, "/start", [f"sig_{sid}"])        # کلیک تکراری
        self.assertIn(gp.t("participation_duplicate"), self.bot.texts(7))
        self.assertEqual(gp.storage.participations.count({"uid": 7}), 1)

        self.cmd(gp.cmd_closeday, OWNER, "/closeday 2654", ["2654"])
        self.assertTrue(any(f"نتیجه سیگنال {sid}" in m and "2654.00" in m and gp.fmt_pnl(40) in m
                            for m in self.bot.texts(7)))
        self.cmd(gp.cmd_settle, OWNER, "/settle")
        inv = gp.storage.invoices.get({"uid": 7})
        self.assertEqual(inv["amount"], 8.0)                       # ۴۰ × ۲۰٪
        self.assertIn(gp.t("settlement_ready"), self.bot.texts(7))

    def test_member_menu_sections_render(self):
        gp = self.gp
        self.register_member(7)
        self.click(OWNER, "adm:ap:7")
        for data in ("m:signals_menu", "m:performance_menu", "m:help_menu", "m:rules",
                     "m:acct", "m:sigs", "m:arch", "m:rep", "m:inv", "m:req", "m:exc", "m:sup", "m:main"):
            self.click(7, data)
        self.assertNotIn(gp.t("err_generic"), self.bot.texts(7))

    def test_home_is_user_panel_with_account_info_and_menu(self):
        gp = self.gp
        self.register_member(7)
        self.click(OWNER, "adm:ap:7")
        self.click(7, "m:main")
        txt = "\n".join(self.bot.texts(7))
        self.assertIn("پنل کاربری", txt)
        self.assertIn("لات ثابت", txt)
        self.assertIn("سهم کارمزد", txt)
        self.assertNotIn("حساب من", txt)

    def test_main_menu_has_four_clear_sections_plus_referral(self):
        gp = self.gp
        markup = gp.main_menu_kb()
        rows = getattr(markup, "inline_keyboard", None)
        if rows is None:  # سازگار با شبیه‌ساز تلگرام در تست‌ها
            rows = markup if isinstance(markup, list) else markup.args[0]
        self.assertEqual(len(rows), 3)
        self.assertEqual([len(row) for row in rows], [2, 2, 1])
        labels = [button.text if hasattr(button, "text") else button.args[0]
                  for row in rows for button in row]
        self.assertEqual(labels, [gp.BTN["signals_menu"], gp.BTN["performance_menu"],
                                  gp.BTN["recheck"], gp.BTN["help_menu"], gp.BTN["ref_menu"]])


class AdminCommands(BotBase):
    def test_settings_and_set_commands_work(self):
        gp = self.gp
        self.cmd(gp.cmd_settings, OWNER, "/settings")
        self.assertIn("fee_pct_low", "\n".join(self.bot.texts(OWNER)))
        self.cmd(gp.cmd_set, OWNER, "/set fee_pct_high 15", ["fee_pct_high", "15"])
        self.assertIn(gp.t("a_set_ok", key="fee_pct_high", value=15.0), self.bot.texts(OWNER))
        self.assertEqual(gp.cfg()["fee_pct_high"], 15.0)

    def test_settings_are_grouped_and_fit_telegram_limit(self):
        gp = self.gp
        self.cmd(gp.cmd_settings, OWNER, "/settings")
        texts = self.bot.texts(OWNER)
        self.assertTrue(all(len(x) < 4096 for x in texts))
        joined = "\n".join(texts)
        for key in gp.SETTINGS_SCHEMA:
            self.assertIn(f"<code>{key}</code>", joined, key)
        self.assertIn("کارت گرافیکی", joined)

    def test_every_setting_belongs_to_a_group(self):
        gp = self.gp
        grouped = [k for _g, _t, _h, keys in gp.SETTINGS_GROUPS for k in keys]
        self.assertEqual(sorted(grouped), sorted(gp.SETTINGS_SCHEMA))

    def test_settings_single_group_and_unknown_group(self):
        gp = self.gp
        self.cmd(gp.cmd_settings, OWNER, "/settings card", ["card"])
        out = "\n".join(self.bot.texts(OWNER))
        self.assertIn("card_lang", out)
        self.assertNotIn("fee_pct_low", out)
        self.cmd(gp.cmd_settings, OWNER, "/settings zzz", ["zzz"])
        self.assertIn("/settings card", self.bot.texts(OWNER)[-1])

    def test_cardhelp_command_and_panel_button(self):
        gp = self.gp
        self.cmd(gp.cmd_cardhelp, OWNER, "/cardhelp")
        text = self.bot.texts(OWNER)[-1]
        for needle in ("card_lang fa", "channel_post_mode", "card_notice_title", "{sid}", "channel_notice_text"):
            self.assertIn(needle, text)
        self.assertLess(len(text), 4096)
        self.assertIn("cardhelp", gp.ADMIN_COMMANDS)
        self.click(OWNER, "adm:cardhelp")
        self.assertIn("card_lang", self.bot.texts(OWNER)[-1])
        self.click(OWNER, "adm:set")
        self.assertIn("/settings card", self.bot.texts(OWNER)[-1])

    def test_cardcheck_reports_and_set_warns_when_persian_unavailable(self):
        gp = self.gp
        orig = gp.card_persian_ok
        gp.card_persian_ok = lambda: False
        try:
            self.cmd(gp.cmd_cardcheck, OWNER, "/cardcheck")
            self.assertIn("انگلیسی", self.bot.texts(OWNER)[-1])
            self.cmd(gp.cmd_set, OWNER, "/set card_lang fa", ["card_lang", "fa"])
            self.assertIn("/cardcheck", self.bot.texts(OWNER)[-1])
        finally:
            gp.card_persian_ok = orig

    def test_reviewer_cannot_use_owner_commands(self):
        gp = self.gp
        for fn in (gp.cmd_settings, gp.cmd_settle, gp.cmd_report, gp.cmd_exportday, gp.cmd_newsignal):
            self.cmd(fn, REVIEWER, "/x")
        self.assertEqual(self.bot.texts(REVIEWER), [gp.t("no_permission")] * 5)

    def test_stranger_gets_no_permission(self):
        gp = self.gp
        self.cmd(gp.cmd_admin, 999, "/admin")
        self.assertEqual(self.bot.texts(999), [gp.t("no_permission")])

    def test_reviewer_can_view_members(self):
        gp = self.gp
        self.register_member(7)
        self.cmd(gp.cmd_members, REVIEWER, "/members pending", ["pending"])
        self.assertIn("عضو 7", self.bot.texts(REVIEWER)[-1])
        self.cmd(gp.cmd_members, REVIEWER, "/members zzz", ["zzz"])
        self.assertIn("وضعیت‌های مجاز", self.bot.texts(REVIEWER)[-1])

    def test_report_export_and_history_commands(self):
        gp = self.gp
        self.register_member(7); self.click(OWNER, "adm:ap:7")
        self.cmd(gp.cmd_newsignal, OWNER, "/newsignal\nbuy\nentry: 2650\nsl: 2640\ntp: 2660")
        sid = gp.storage.signals.get({})["sid"]
        self.click(OWNER, f"adm:pub:{sid}")
        self.cmd(gp.cmd_start, 7, "/start", [f"sig_{sid}"])
        self.cmd(gp.cmd_closesignal, OWNER, "/closesignal", [sid, "2654"])
        self.cmd(gp.cmd_report, OWNER, "/report")
        self.assertIn("+$40.00", self.bot.texts(OWNER)[-1])
        self.cmd(gp.cmd_report, OWNER, "/report 2026-01-01", ["2026-01-01"])
        self.assertIn(gp.t("a_report_bad_range"), self.bot.texts(OWNER))
        self.cmd(gp.cmd_signalreport, OWNER, "/signalreport", [sid])
        self.assertIn("مجموع نتیجه مرجع", self.bot.texts(OWNER)[-1])
        self.cmd(gp.cmd_userhistory, OWNER, "/userhistory", ["7"])
        self.assertIn("سوابق عضو 7", self.bot.texts(OWNER)[-1])
        self.cmd(gp.cmd_exportday, OWNER, "/exportday")
        chat, fname, body, cap = self.bot.docs[-1]
        self.assertTrue(fname.startswith("azadi-vip-") and fname.endswith(".csv"))
        self.assertTrue(body.startswith("\ufeffday,uid"))
        self.cmd(gp.cmd_ledger, OWNER, "/ledger")
        self.assertIn(gp.t("a_ledger_ok", count=1), self.bot.texts(OWNER))

    def test_every_registered_command_is_callable_and_described(self):
        gp = self.gp
        self.assertTrue(all(c in gp.COMMAND_DESC for c in list(gp.USER_COMMANDS) + list(gp.ADMIN_COMMANDS)))
        self.assertTrue(all(asyncio.iscoroutinefunction(f) for f in gp.USER_COMMANDS.values()))
        self.assertTrue(all(asyncio.iscoroutinefunction(f) for f, _ in gp.ADMIN_COMMANDS.values()))

    def test_admin_command_menu_depends_on_role(self):
        gp = self.gp
        calls = []

        class B(FakeBot):
            async def set_my_commands(self, cmds, scope=None):
                calls.append((getattr(scope, "args", None), [c.args[0] for c in cmds]))

        run(gp.register_commands(B()))
        reviewer = [c for scope, c in calls if scope == (REVIEWER,)]
        owner = [c for scope, c in calls if scope == (OWNER,)]
        if reviewer and owner:        # با شبیه‌ساز؛ در حالت واقعی scope شیء تلگرام است
            self.assertNotIn("settle", reviewer[0]); self.assertIn("settle", owner[0])
            self.assertIn("members", reviewer[0])



# ══════════════════════════════════════════════════════════════════
# پنل مدیریت دکمه‌محور: صفحه‌ی اصلی، سیگنال‌ها، روز و تسویه، اعضا، مجوزها.
# ══════════════════════════════════════════════════════════════════

class AdminPanel(BotBase):
    def _member_with_open_signal(self):
        gp = self.gp
        self.register_member(7); self.click(OWNER, "adm:ap:7")
        self.cmd(gp.cmd_newsignal, OWNER, "/newsignal\nbuy\nentry: 2650\nsl: 2640\ntp: 2660")
        sid = gp.storage.signals.get({})["sid"]
        self.click(OWNER, f"adm:pub:{sid}")
        self.cmd(gp.cmd_start, 7, "/start", [f"sig_{sid}"])
        return sid

    def test_home_shows_dashboard_and_todo_counts(self):
        gp = self.gp
        self.click(OWNER, "adm:menu")
        self.assertIn(gp.t("a_todo_none"), self.bot.texts(OWNER)[-1])
        self.register_member(7)
        self.click(OWNER, "adm:menu")
        last = self.bot.texts(OWNER)[-1]
        self.assertIn("پنل مدیریت", last)
        self.assertIn(gp.t("a_todo_queue", n=1), last)
        self.cmd(gp.cmd_admin, OWNER, "/admin")
        self.assertIn(gp.t("a_todo_queue", n=1), self.bot.texts(OWNER)[-1])

    def test_reviewer_home_has_no_finance_or_owner_pages(self):
        gp = self.gp
        self.click(REVIEWER, "adm:menu")
        self.assertIn(gp.t("a_role_reviewer"), self.bot.texts(REVIEWER)[-1])
        n = len(self.bot.texts(REVIEWER))
        for act in ("adm:sigs", "adm:day", "adm:inv", "adm:reports", "adm:sgc:X", "adm:dy:2026-01-01", "adm:set"):
            self.click(REVIEWER, act)
        self.assertEqual(self.bot.texts(REVIEWER)[n:], [gp.t("no_permission")] * 7)
        self.click(REVIEWER, "adm:mem")                          # مشاهده‌ی اعضا مجاز است
        self.assertIn(gp.t("a_members_menu", active=0, pending=0, resubmit=0, suspended=0, rejected=0),
                      self.bot.texts(REVIEWER)[-1])

    def test_close_signal_by_button_then_settle_by_buttons(self):
        gp = self.gp
        sid = self._member_with_open_signal()
        self.click(OWNER, "adm:sigs")
        self.assertIn(gp.t("a_signals_title", day=gp.trading_day(), count=1), self.bot.texts(OWNER))
        self.click(OWNER, f"adm:sg:{sid}")
        self.assertIn(f"سیگنال {sid}", self.bot.texts(OWNER)[-1])
        self.click(OWNER, f"adm:sgc:{sid}")
        self.assertEqual(gp.get_user(OWNER)["awaiting"]["type"], "a_close")
        self.say(OWNER, "abc")                                    # قیمت نامعتبر: خطا و ماندن در همان مرحله
        self.assertTrue(gp.get_user(OWNER)["awaiting"])
        self.say(OWNER, "2654")
        self.assertEqual(gp.get_signal(sid)["status"], "published")   # تا تأیید نهایی چیزی عوض نشده
        self.click(OWNER, "adm:sco")
        self.assertFalse(gp.get_user(OWNER).get("awaiting"))
        self.assertEqual(gp.get_signal(sid)["status"], "closed")
        self.assertTrue(any("+$40.00" in m for m in self.bot.texts(7)))   # نتیجه برای عضو هم رفت

        day = gp.default_day()
        self.click(OWNER, f"adm:day:{day}")
        self.assertIn(gp.t("a_day_hint_ready").strip(), self.bot.texts(OWNER)[-1])
        self.click(OWNER, f"adm:ds:{day}")                        # مرحله‌ی تأیید پیش از تسویه
        self.assertEqual(gp.storage.invoices.count({}), 0)
        self.click(OWNER, f"adm:dy:{day}")
        self.assertEqual(gp.storage.invoices.count({}), 1)
        self.assertTrue(gp._book_closed(day))
        self.click(OWNER, f"adm:day:{day}")
        self.assertIn(gp.t("a_day_hint_closed").strip(), self.bot.texts(OWNER)[-1])

        inv = gp.storage.invoices.get({})
        self.click(OWNER, "adm:inv")
        self.assertIn(inv["invoice_id"], self.bot.texts(OWNER)[-1])
        self.click(OWNER, f"adm:paid:{inv['invoice_id']}")
        self.assertEqual(gp.storage.invoices.get({})["status"], "Paid")
        self.click(OWNER, f"adm:csv:{day}")
        self.assertTrue(self.bot.docs and self.bot.docs[-1][1].endswith(".csv"))

    def test_day_hint_blocks_settle_until_open_signals_closed_and_closeday_flow(self):
        gp = self.gp
        sid = self._member_with_open_signal()
        day = gp.default_day()
        self.click(OWNER, f"adm:day:{day}")
        self.assertIn("1 سیگنال هنوز بازه", self.bot.texts(OWNER)[-1])
        self.click(OWNER, f"adm:dc:{day}")
        self.say(OWNER, "2645")
        self.assertEqual(gp.get_signal(sid)["status"], "closed")
        self.assertTrue(any("-$50.00" in m for m in self.bot.texts(7)))

    def test_cancel_signal_flow_and_adm_cancel_button(self):
        gp = self.gp
        sid = self._member_with_open_signal()
        self.click(OWNER, f"adm:sgx:{sid}")
        self.click(OWNER, "adm:cancel")                           # انصراف: بدون هیچ تغییری
        self.assertFalse(gp.get_user(OWNER).get("awaiting"))
        self.assertEqual(gp.get_signal(sid)["status"], "published")
        self.click(OWNER, f"adm:sgx:{sid}")
        self.say(OWNER, "اشتباه بود")
        self.click(OWNER, "adm:sco")
        self.assertEqual(gp.get_signal(sid)["status"], "cancelled")

    def _open_signal_without_images(self):
        """مثل _member_with_open_signal ولی بدون مسیر کارت تصویری (مستقل از Pillow)."""
        gp = self.gp
        self.register_member(7); self.click(OWNER, "adm:ap:7")
        self.cmd(gp.cmd_newsignal, OWNER, "/newsignal\nbuy\nentry: 2650\nsl: 2640\ntp: 2660")
        sid = gp.storage.signals.get({})["sid"]
        gp.publish_signal(sid, OWNER)
        self.assertEqual(gp.participate(7, sid)["status"], "ok")
        return sid

    def test_activate_riskfree_close_and_cancel_messages_reach_participants(self):
        gp = self.gp
        sid = self._open_signal_without_images()
        self.click(OWNER, f"adm:sga:{sid}"); self.say(OWNER, "0"); self.click(OWNER, "adm:sco")
        self.assertTrue(any("فعال شد" in m and sid in m for m in self.bot.texts(7)))
        self.click(OWNER, f"adm:sgf:{sid}"); self.say(OWNER, "حد ضرر رو ببر روی ورود"); self.click(OWNER, "adm:sco")
        rf = [m for m in self.bot.texts(7) if "ریسک‌فری سیگنال" in m][-1]
        self.assertIn("2650.00", rf)
        self.assertIn("حد ضرر رو ببر روی ورود", rf)
        self.click(OWNER, f"adm:sgc:{sid}"); self.say(OWNER, "2650 بستیم روی ورود"); self.click(OWNER, "adm:sco")
        res = [m for m in self.bot.texts(7) if f"نتیجه سیگنال {sid}" in m][-1]
        self.assertIn("خروج ریسک‌فری", res)
        self.assertIn("بستیم روی ورود", res)
        self.assertEqual(gp.get_signal(sid)["outcome"], "risk_free_exit")
        self.assertIn("ریسک‌فری", gp.panel_signal(sid)[0])                      # سوابق در پنل ادمین

    def test_limit_cancel_message_has_levels_reason_and_no_fee_note(self):
        gp = self.gp
        sid = self._open_signal_without_images()
        self.click(OWNER, f"adm:sgx:{sid}"); self.say(OWNER, "قیمت به ورود نرسید"); self.click(OWNER, "adm:sco")
        m = [x for x in self.bot.texts(7) if "قبل از فعال شدن لغو شد" in x][-1]
        self.assertIn("2640.00", m)                                            # مشخصات سیگنال
        self.assertIn("قیمت به ورود نرسید", m)                                 # دلیل
        self.assertIn("کارمزدی", m)
        self.assertEqual(gp.get_signal(sid)["outcome"], "limit_cancelled")

    def test_channel_toggle_preview_and_send_for_each_event(self):
        gp = self.gp
        sid = self._open_signal_without_images()
        ch = lambda: self.bot.texts("-100123")

        # فعال شد: پیش‌فرض خاموش؛ پیش‌نمایش نشان می‌دهد ارسال نمی‌شود
        self.click(OWNER, f"adm:sga:{sid}"); self.say(OWNER, "0")
        self.assertIn("ارسال نمی‌شه", self.bot.texts(OWNER)[-1])
        self.assertFalse(gp.get_signal(sid).get("activated_at"))
        n = len(ch())
        self.click(OWNER, "adm:sct")                                     # روشن کردن: متن پست کانال در پیش‌نمایش
        self.assertIn(f"سیگنال {sid} فعال شد", self.bot.texts(OWNER)[-1])
        self.assertEqual(len(ch()), n)                                   # پیش‌نمایش چیزی به کانال نمی‌فرستد
        self.click(OWNER, "adm:sco")
        self.assertTrue(any(f"سیگنال {sid} فعال شد" in m for m in ch()[n:]))
        self.assertTrue(any("فعال شد" in m for m in self.bot.texts(7)))

        # ریسک‌فری با پست کانال خاموش: فقط اعضا پیام می‌گیرند
        n = len(ch())
        self.click(OWNER, f"adm:sgf:{sid}"); self.say(OWNER, "0"); self.click(OWNER, "adm:sco")
        self.assertEqual(len(ch()), n)
        self.assertTrue(any("ریسک‌فری سیگنال" in m for m in self.bot.texts(7)))

        # بستن: پیش‌فرض روشن؛ خاموش‌کردن یعنی کانال چیزی نمی‌گیرد ولی نتیجه‌ی اعضا ثبت می‌شود
        self.click(OWNER, f"adm:sgc:{sid}"); self.say(OWNER, "2660")
        self.assertIn("هدف", self.bot.texts(OWNER)[-1])
        self.click(OWNER, "adm:sct")
        self.assertIn("ارسال نمی‌شه", self.bot.texts(OWNER)[-1])
        self.click(OWNER, "adm:sco")
        self.assertEqual(len(ch()), n)
        self.assertEqual(gp.get_signal(sid)["status"], "closed")
        self.assertTrue(any(f"نتیجه سیگنال {sid}" in m for m in self.bot.texts(7)))

    def _photo_msg(self, uid, file_id="IMG1"):
        msg = NS(text=None, caption=None, video=None, video_note=None, document=None,
                 photo=[NS(file_id="small"), NS(file_id=file_id)])
        return NS(effective_user=NS(id=uid, username=f"u{uid}", full_name=f"عضو {uid}"),
                  effective_chat=NS(id=uid, type="private"), message=msg, callback_query=None)

    def test_channel_post_includes_reason_note_and_optional_photos(self):
        gp = self.gp
        sid = self._open_signal_without_images()
        ch = lambda: self.bot.texts("-100123")
        # دلیل لغو در پست کانال هم می‌آید و در پیش‌نمایش دیده می‌شود
        self.click(OWNER, f"adm:sgx:{sid}"); self.say(OWNER, "خبر مهم اقتصادی")
        self.assertIn("خبر مهم اقتصادی", self.bot.texts(OWNER)[-1])
        n = len(ch())
        # افزودن عکس برای کانال و اعضا؛ تا ارسال عکس، متن آزاد پذیرفته نمی‌شود
        self.click(OWNER, "adm:scp:ch")
        self.assertEqual(gp.get_user(OWNER)["awaiting"]["await_photo"], "ch")
        self.say(OWNER, "متن")
        run(gp.on_other_media(self._photo_msg(OWNER, "CH_IMG"), self.ctx()))
        self.assertEqual(gp.get_user(OWNER)["awaiting"]["photo_ch"], "CH_IMG")
        self.click(OWNER, "adm:scp:mem")
        run(gp.on_other_media(self._photo_msg(OWNER, "MEM_IMG"), self.ctx()))
        self.click(OWNER, "adm:scp:mem")                                   # بار دوم = حذف
        self.assertIsNone(gp.get_user(OWNER)["awaiting"]["photo_mem"])
        self.click(OWNER, "adm:scp:mem")
        run(gp.on_other_media(self._photo_msg(OWNER, "MEM_IMG"), self.ctx()))
        self.assertEqual(len(ch()), n)                                     # تا تأیید چیزی نرفته
        self.click(OWNER, "adm:sco")
        self.assertIn(("-100123", "CH_IMG"), self.bot.photos)
        self.assertNotIn(("-100123", "MEM_IMG"), self.bot.photos)
        self.assertTrue(any("خبر مهم اقتصادی" in x[2] for x in self.bot.sent if x[0] == "photo" and x[1] == "-100123"))
        self.assertIn((7, "MEM_IMG"), self.bot.photos)                    # مشارکت‌کننده هم عکس را گرفت

    def test_activate_note_goes_to_channel_when_enabled(self):
        sid = self._open_signal_without_images()
        self.click(OWNER, f"adm:sga:{sid}"); self.say(OWNER, "قیمت رسید")
        self.click(OWNER, "adm:sct"); self.click(OWNER, "adm:sco")
        self.assertTrue(any("قیمت رسید" in m for m in self.bot.texts("-100123")[-1:]))

    def test_cancel_posts_to_channel_by_default_and_confirm_cancel_changes_nothing(self):
        gp = self.gp
        sid = self._open_signal_without_images()
        n = len(self.bot.texts("-100123"))
        self.click(OWNER, f"adm:sgx:{sid}"); self.say(OWNER, "اشتباه")
        self.say(OWNER, "متن آزاد")                                       # در مرحله‌ی تأیید نادیده گرفته می‌شود
        self.assertEqual(gp.get_user(OWNER)["awaiting"]["type"], "a_sig_confirm")
        self.click(OWNER, "adm:cancel")                                   # انصراف: هیچ تغییری
        self.assertEqual(gp.get_signal(sid)["status"], "published")
        self.assertEqual(len(self.bot.texts("-100123")), n)
        self.click(OWNER, "adm:sco")                                      # مرحله دیگر فعال نیست
        self.assertEqual(gp.get_signal(sid)["status"], "published")
        self.click(OWNER, f"adm:sgx:{sid}"); self.say(OWNER, "اشتباه"); self.click(OWNER, "adm:sco")
        self.assertEqual(gp.get_signal(sid)["status"], "cancelled")
        self.assertTrue(any("لغو شد" in m for m in self.bot.texts("-100123")[n:]))

    def test_member_actions_by_buttons_and_find(self):
        gp = self.gp
        self.register_member(7); self.click(OWNER, "adm:ap:7")
        self.click(OWNER, "adm:mem:approved")
        self.assertIn(gp.t("a_members_pick", label=gp.VALIDATION_FA["approved"], count=1, more=""), self.bot.texts(OWNER)[-1])
        self.click(REVIEWER, "adm:ua:warn:7")                     # بازبین مجوز استثنا دارد
        self.say(REVIEWER, "رعایت قوانین")
        self.assertEqual(gp.get_user(7)["warnings"], 1)
        self.assertIn(gp.t("warn_notice", reason="رعایت قوانین"), self.bot.texts(7))
        self.click(OWNER, "adm:ua:suspend:7"); self.say(OWNER, "تست")
        self.assertEqual(gp.get_user(7)["validation"], "suspended")
        self.click(OWNER, "adm:ua:unsuspend:7")
        self.assertEqual(gp.get_user(7)["validation"], "approved")
        self.click(OWNER, "adm:ua:restrict:7"); self.say(OWNER, "مشکوک")
        self.assertTrue(gp.get_user(7)["restricted"])
        self.click(OWNER, "adm:ua:unrestrict:7")
        self.assertFalse(gp.get_user(7)["restricted"])
        self.click(OWNER, "adm:find")
        self.say(OWNER, "999")                                    # عضو ناموجود: خطا و ماندن
        self.assertIn(gp.t("err_user_not_found"), self.bot.texts(OWNER))
        self.say(OWNER, "7")
        self.assertIn("پروفایل کاربر 7", self.bot.texts(OWNER)[-1])
        self.click(OWNER, "adm:uh:7")
        self.assertIn("سوابق عضو 7", self.bot.texts(OWNER)[-1])

    def test_cases_list_and_request_card(self):
        gp = self.gp
        self.register_member(7); self.click(OWNER, "adm:ap:7")
        r, err = gp.create_request(7, "lot", "0.2")
        self.assertIsNone(err)
        self.click(OWNER, "adm:cases")
        self.assertIn(gp.t("a_cases_pick", count=1), self.bot.texts(OWNER)[-1])
        self.click(OWNER, f"adm:cs:rq:{r['rid']}")
        self.assertIn("تغییر لات ثابت", self.bot.texts(OWNER)[-1])
        self.click(OWNER, f"adm:rq:y:{r['rid']}")
        self.click(OWNER, f"adm:cs:rq:{r['rid']}")                # دوباره: دیگه در انتظار نیست
        self.assertIn(gp.t("err_request_unknown"), self.bot.texts(OWNER))

    def test_every_panel_callback_has_a_handler(self):
        import re
        src = "".join((HERE / f).read_text(encoding="utf-8") for f in sorted(os.listdir(HERE))
                      if re.match(r"^\d\d-.+\.py$", f))
        used = set(re.findall(r"adm:([a-z0-9]+)", src))
        handler = (HERE / "13-bot-admin.py").read_text(encoding="utf-8")
        handled = set(re.findall(r'act (?:==|in) \(?"([a-z0-9]+)"', handler)) | \
                  set(re.findall(r'"([a-z0-9]+)"', " ".join(re.findall(r'act in \(([^)]*)\)', handler))))
        self.assertFalse(used - handled, f"callback بدون هندلر: {used - handled}")



# ══════════════════════════════════════════════════════════════════
# API مدیریتی: احراز هویت، قالب پاسخ، چرخه‌ی سیگنال تا تسویه، خروجی CSV، تنظیمات.
# ══════════════════════════════════════════════════════════════════

H = {"Authorization": "Bearer test-token"}


class Api(unittest.TestCase):
    def setUp(self):
        self.gp = fresh()
        self.gp._auth_fails.clear()
        self.c = self.gp.api.test_client()

    def member(self, uid=1, balance=250, lot="0.10"):
        gp = self.gp
        gp.ensure_user(uid, "u", f"عضو {uid}"); gp.reg_begin(uid)
        gp.reg_balance(uid, str(balance)); gp.reg_lot(uid, lot)
        gp.reg_video(uid, "f", "u", 5); gp.reg_consent(uid)
        gp.approve_user(uid, 1001)

    def test_health_is_public_and_minimal(self):
        r = self.c.get("/health")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(set(r.get_json()), {"ok", "product", "storage", "bot_ready"})

    def test_auth_required_and_wrong_token_rejected(self):
        self.assertEqual(self.c.get("/api/dashboard").status_code, 401)
        self.assertEqual(self.c.get("/api/dashboard", headers={"Authorization": "Bearer nope"}).status_code, 401)
        self.assertEqual(self.c.get("/api/dashboard", headers={"X-Admin-Token": "test-token"}).status_code, 200)

    def test_brute_force_is_rate_limited(self):
        for _ in range(10):
            self.c.get("/api/dashboard", headers={"Authorization": "Bearer bad"})
        r = self.c.get("/api/dashboard", headers=H)
        self.assertEqual(r.status_code, 429)

    def test_api_disabled_without_token(self):
        gp = self.gp
        old, gp.ADMIN_API_TOKEN = gp.ADMIN_API_TOKEN, ""
        try:
            self.assertEqual(self.c.get("/api/dashboard", headers=H).status_code, 503)
        finally:
            gp.ADMIN_API_TOKEN = old

    def test_unknown_route_is_json(self):
        r = self.c.get("/nope")
        self.assertEqual((r.status_code, r.get_json()["ok"]), (404, False))

    def test_full_cycle_over_api(self):
        self.member(1)
        r = self.c.post("/api/signals", headers=H, json={"direction": "buy", "entry": 2650, "sl": 2640,
                                                          "tps": [2660], "valid_min": 90, "notes": "تست"})
        self.assertEqual(r.status_code, 201)
        sid = r.get_json()["data"]["sid"]
        r = self.c.post(f"/api/signals/{sid}/publish", headers=H)
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.get_json()["data"]["channel_ok"])        # ربات در تست بالا نیست؛ خطا نمی‌دهد
        self.assertEqual(self.gp.participate(1, sid)["status"], "ok")
        r = self.c.post(f"/api/signals/{sid}/close", headers=H, json={"exit_price": 2654})
        self.assertEqual(r.get_json()["data"]["participations"], 1)
        day = self.gp.trading_day()
        d = self.c.get(f"/api/days/{day}", headers=H).get_json()["data"]
        self.assertEqual((d["net"], d["fees"]), (40.0, 8.0))
        r = self.c.post(f"/api/days/{day}/settle", headers=H)
        self.assertEqual(r.get_json()["data"], {"day": day, "invoices": 1, "fees": 8.0})
        inv_id = self.c.get("/api/invoices", headers=H).get_json()["data"][0]["invoice_id"]
        self.assertEqual(self.c.post(f"/api/invoices/{inv_id}/paid", headers=H, json={"note": "x"}).status_code, 200)
        self.assertEqual(self.c.post(f"/api/invoices/{inv_id}/paid", headers=H).status_code, 400)   # دوباره پرداخت نمی‌شود
        self.assertTrue(self.c.get("/api/ledger/verify", headers=H).get_json()["data"]["ok"])
        self.assertGreater(len(self.c.get("/api/audit", headers=H).get_json()["data"]), 3)

    def test_text_signal_and_validation_errors(self):
        r = self.c.post("/api/signals", headers=H, json={"text": "buy\nentry: 2650\nsl: 2640\ntp: 2660"})
        self.assertEqual(r.status_code, 201)
        bad = self.c.post("/api/signals", headers=H, json={"direction": "buy", "entry": 2650, "sl": 2660, "tps": [2670]})
        self.assertEqual((bad.status_code, bad.get_json()["key"]), (400, "err_signal_levels"))
        self.assertEqual(self.c.post("/api/signals", headers=H, json={"direction": "x"}).status_code, 400)
        self.assertEqual(self.c.get("/api/days/not-a-day", headers=H).status_code, 400)

    def test_users_endpoints_never_expose_conversation_state_or_video(self):
        self.member(1)
        users = self.c.get("/api/users?status=approved", headers=H).get_json()["data"]
        self.assertEqual(users["total"], 1)
        self.assertNotIn("awaiting", users["users"][0])
        body = self.c.get("/api/users/1", headers=H).get_json()["data"]
        self.assertNotIn("file_id", str(body))
        self.assertEqual(self.c.get("/api/users/999", headers=H).status_code, 400)
        self.assertEqual(self.c.get("/api/users?status=bogus", headers=H).status_code, 400)

    def test_settings_roundtrip_and_validation(self):
        r = self.c.post("/api/settings", headers=H, json={"key": "fee_pct_high", "value": "12"})
        self.assertEqual(r.get_json()["data"], {"fee_pct_high": 12.0})
        got = self.c.get("/api/settings", headers=H).get_json()["data"]
        self.assertEqual(got["values"]["fee_pct_high"], 12.0)
        self.assertIn("fee_pct_low", got["schema"])
        self.assertEqual(self.c.post("/api/settings", headers=H, json={"key": "timezone", "value": "X/Y"}).status_code, 400)
        self.assertEqual(self.c.post("/api/settings", headers=H, json={"key": "timezone"}).status_code, 400)

    def test_csv_export_and_report(self):
        self.member(1)
        sid = self.c.post("/api/signals", headers=H, json={"direction": "sell", "entry": 2650, "sl": 2660,
                                                            "tps": [2640]}).get_json()["data"]["sid"]
        self.c.post(f"/api/signals/{sid}/publish", headers=H)
        self.gp.participate(1, sid)
        self.c.post(f"/api/signals/{sid}/close", headers=H, json={"exit_price": 2645})
        day = self.gp.trading_day()
        r = self.c.get(f"/api/export/{day}.csv", headers=H)
        self.assertTrue(r.mimetype.startswith("text/csv"))
        self.assertIn("attachment", r.headers["Content-Disposition"])
        self.assertIn(",1,", r.get_data(as_text=True))
        rep = self.c.get("/api/report", headers=H).get_json()["data"]
        self.assertEqual(rep["net"], 50.0)
        self.assertEqual(self.c.get("/api/report?start=2026-12-05&end=2026-12-01", headers=H).status_code, 400)


# ══════════════════════════════════════════════════════════════════
# وب‌هوک تلگرام: احراز هویت مسیر، آماده‌نبودن ربات، تحویل به صف
# ══════════════════════════════════════════════════════════════════

class Webhook(unittest.TestCase):
    def setUp(self):
        self.gp = fresh()
        self.c = self.gp.api.test_client()
        self.h = {"X-Telegram-Bot-Api-Secret-Token": self.gp.WEBHOOK_SECRET}
        self.path = f"/telegram/{self.gp.WEBHOOK_SECRET}"
        self._update = self.gp.Update

    def tearDown(self):
        self.gp.Update = self._update
        self.gp.bot_ready_event.clear()
        self.gp.bot_app = self.gp.bot_loop = None

    def test_wrong_secret_in_path_or_header_is_403(self):
        self.assertEqual(self.c.post("/telegram/wrong", json={"update_id": 1}, headers=self.h).status_code, 403)
        self.assertEqual(self.c.post(self.path, json={"update_id": 1}).status_code, 403)

    def test_not_ready_is_503_so_telegram_retries(self):
        self.assertEqual(self.c.post(self.path, json={"update_id": 1}, headers=self.h).status_code, 503)

    def test_update_is_queued(self):
        queued = []

        class Q:
            async def put(self, u): queued.append(u)

        async def serve():
            loop = asyncio.get_running_loop()
            self.gp.bot_app = NS(update_queue=Q(), bot="BOT")
            self.gp.bot_loop = loop
            self.gp.bot_ready_event.set()
            self.gp.Update = NS(de_json=lambda d, b: ("upd", d["update_id"], b))
            r = await loop.run_in_executor(None, lambda: self.c.post(self.path, json={"update_id": 7}, headers=self.h))
            await asyncio.sleep(0.05)
            return r.status_code

        self.assertEqual(asyncio.run(serve()), 200)
        self.assertEqual(queued, [("upd", 7, "BOT")])

    def test_secret_comes_from_token_only(self):
        self.assertEqual(len(self.gp.WEBHOOK_SECRET), 32)
        self.assertNotIn(self.gp.BOT_TOKEN, self.gp.WEBHOOK_SECRET)


# ══════════════════════════════════════════════════════════════════
# رنگ دکمه‌ها و استاندارد نمادها در متن‌ها
# ══════════════════════════════════════════════════════════════════

class ButtonColors(unittest.TestCase):
    def setUp(self):
        self.gp = fresh()
        self._btn = self.gp.InlineKeyboardButton
        self.made = []
        self.gp.InlineKeyboardButton = lambda text, **kw: self.made.append((text, kw)) or (text, kw)
        self.gp.InlineKeyboardMarkup = lambda rows: rows

    def tearDown(self):
        self.gp.InlineKeyboardButton = self._btn

    def test_styles_are_valid_and_keys_exist(self):
        for k, v in self.gp.BTN_STYLE.items():
            self.assertIn(k, self.gp.BTN, k)
            self.assertIn(v, ("primary", "success", "danger"), k)

    def test_kb_applies_color_by_label(self):
        B = self.gp.BTN
        self.gp.kb([(B["get_signal"], "x"), (B["a_reject"], "y"), (B["main"], "z")])
        self.assertEqual(self.made[0][1].get("style"), "success")
        self.assertEqual(self.made[1][1].get("style"), "danger")
        self.assertNotIn("style", self.made[2][1])          # بازگشت = بدون رنگ

    def test_reject_and_approve_never_share_color(self):
        S = self.gp.BTN_STYLE
        self.assertNotEqual(S["a_approve"], S["a_reject"])


class TextSymbols(unittest.TestCase):
    def test_only_simple_symbols_in_texts(self):
        gp = fresh()
        bad = set("→←⇒🔔✅❌⚠️📊💰📈📉🔥✔✖⭐❗▶◀▪▫◼◻◾◽")
        for k, v in list(gp.TEXTS.items()) + list(gp.BTN.items()):
            self.assertFalse(bad & set(v), k)


# ══════════════════════════════════════════════════════════════════
# قالب حرفه‌ای سیگنال: پیپ و ریوارد، ساخت مرحله‌ای، عکس
# ══════════════════════════════════════════════════════════════════

class PipsAndRewards(unittest.TestCase):
    def test_metrics_for_buy(self):
        m = E.signal_metrics("BUY", "2650.5", "2645", ["2655", "2660"], "0.1")
        self.assertEqual(m["risk"], D("55.0"))
        self.assertEqual([x["pips"] for x in m["targets"]], [D("45.0"), D("95.0")])
        self.assertEqual([x["rr"] for x in m["targets"]], [D("0.8"), D("1.7")])
        self.assertEqual(m["rr_last"], D("1.7"))

    def test_metrics_for_sell_and_signed_pips(self):
        m = E.signal_metrics("SELL", 2650, 2655, [2645, 2640], 0.1)
        self.assertEqual((m["risk"], m["targets"][0]["pips"], m["targets"][1]["rr"]), (D("50.0"), D("50.0"), D("2.0")))
        self.assertEqual(E.signed_pips("SELL", 2650, 2645, 0.1), D("50.0"))
        self.assertEqual(E.signed_pips("BUY", 2650, 2649, 0.1), D("-10.0"))

    def test_formatting(self):
        gp = fresh()
        self.assertEqual(gp.fmt_pips(D("45.0")), "45")
        self.assertEqual(gp.fmt_pips(D("45.5")), "45.5")
        self.assertEqual(gp.fmt_pips(D("45"), signed=True), "+45")
        self.assertEqual(gp.fmt_pips(D("-10"), signed=True), "-10")
        self.assertEqual((gp.fmt_rr(None), gp.fmt_rr(D("2.0")), gp.fmt_rr(D("1.7"))), ("—", "1:2", "1:1.7"))


class SignalParserFriendly(unittest.TestCase):
    def setUp(self):
        self.gp = fresh()

    def test_short_format(self):
        d = self.gp.parse_signal_text("buy 2650.5\nsl 2645\ntp 2655 2660")
        self.assertEqual((d["direction"], d["entry_low"], d["sl"], d["tps"]),
                         ("BUY", D("2650.5"), D("2645"), [D("2655"), D("2660")]))

    def test_old_format_still_works(self):
        d = self.gp.parse_signal_text("/newsignal\nbuy\nentry: 2650.5\nsl: 2645\ntp: 2655, 2660\nvalid: 90\nnote: توضیح".split("\n", 1)[1])
        self.assertEqual((d["valid_min"], d["notes"], len(d["tps"])), (90, "توضیح", 2))

    def test_range_numbered_targets_and_hours(self):
        d = self.gp.parse_signal_text("sell 2652-2650\nsl 2657\ntp1: 2645\ntp2: 2640\nvalid 2h")
        self.assertEqual((d["entry_low"], d["entry_high"], d["tps"], d["valid_min"]),
                         (D("2650"), D("2652"), [D("2645"), D("2640")], 120))

    def test_persian_digits_and_bad_valid(self):
        d = self.gp.parse_signal_text("خرید ۲۶۵۰\nsl ۲۶۴۰\ntp ۲۶۶۰\nvalid ۹۰")
        self.assertEqual((d["entry_low"], d["valid_min"]), (D("2650"), 90))
        with self.assertRaises(self.gp.GoldError):
            self.gp.parse_signal_text("buy 2650\nsl 2640\ntp 2660\nvalid 0")


class SignalCardsAndPhotos(BotBase):
    def setUp(self):
        super().setUp()
        gp = self.gp
        self.register_member(7)
        self.click(OWNER, "adm:ap:7")
        self.bot.sent.clear(); self.bot.markups.clear()

    def photo_update(self, uid, caption=None, file_id="IMG"):
        msg = NS(text=None, caption=caption, video=None, video_note=None, document=None,
                 photo=[NS(file_id="small"), NS(file_id=file_id)])
        return NS(effective_user=NS(id=uid, username=f"u{uid}", full_name=f"عضو {uid}"),
                  effective_chat=NS(id=uid, type="private"), message=msg, callback_query=None,
                  get_bot=lambda: self.bot)

    def labels(self, markup):
        rows = getattr(markup, "inline_keyboard", None)
        if rows is None:  # سازگار با شبیه‌ساز تلگرام در تست‌ها
            rows = markup if isinstance(markup, list) else markup.args[0]
        return [b.text if hasattr(b, "text") else b.args[0] for row in rows for b in row]

    def draft(self, text="/newsignal\nbuy 2650.5\nsl 2645\ntp 2655 2660"):
        self.cmd(self.gp.cmd_newsignal, OWNER, text)
        return self.gp.storage.signals.get({})

    def test_channel_post_has_pips_and_reward_but_hides_prices(self):
        gp = self.gp
        gp.set_setting("channel_post_mode", "teaser", OWNER)                   # حالت قدیمی: جهت و پیپ در پست
        sig = self.draft()
        self.click(OWNER, f"adm:pub:{sig['sid']}")
        post = self.bot.texts("-100123")[0]
        for needle in ("55", "45", "95", "1:0.8", "1:1.7", "XAUUSD"):
            self.assertIn(needle, post)
        for hidden in ("2650", "2645", "2655", "2660"):
            self.assertNotIn(hidden, post)

    def test_channel_can_show_levels_when_enabled(self):
        gp = self.gp
        gp.set_setting("channel_post_mode", "teaser", OWNER)
        gp.set_setting("channel_show_levels", "true", OWNER)
        gp._settings_cache.update(at=0.0, v=None)
        sig = self.draft()
        self.click(OWNER, f"adm:pub:{sig['sid']}")
        post = self.bot.texts("-100123")[0]
        self.assertIn("2650.50", post)
        self.assertIn("2645.00", post)

    def test_member_card_has_pips_rr_and_money_estimate(self):
        gp = self.gp
        sig = self.draft()
        self.click(OWNER, f"adm:pub:{sig['sid']}")
        self.cmd(gp.cmd_start, 7, "/start", [f"sig_{sig['sid']}"])
        card = [m for m in self.bot.texts(7) if "2650.50" in m][0]
        for needle in ("55 پیپ", "45 پیپ", "95 پیپ", "1:1.7", "0.10", "$55.00", "$95.00"):
            self.assertIn(needle, card)
        self.assertNotIn("نسخه", card)                       # نسخه‌ی ۱ نمایش داده نمی‌شود

    def test_wizard_builds_draft_step_by_step(self):
        gp = self.gp
        self.click(OWNER, "adm:newsig")
        self.click(OWNER, "adm:wd:BUY")
        self.say(OWNER, "2650.5")
        self.say(OWNER, "2655")                                # حد ضرر بالاتر از ورود برای خرید ⇒ خطا و ماندن در مرحله
        self.assertTrue(any("حد ضرر" in m and "پایین‌تر" in m for m in self.bot.texts(OWNER)))
        self.say(OWNER, "2645")
        self.say(OWNER, "۲۶۵۵ 2660")
        sig = gp.storage.signals.get({})
        self.assertEqual((sig["status"], sig["direction"], sig["sl"], sig["tps"]), ("draft", "BUY", 2645.0, [2655.0, 2660.0]))
        self.assertIsNone(gp.get_user(OWNER).get("awaiting"))
        self.assertIn("1:1.7", self.bot.texts(OWNER)[-1])

    def test_newsignal_without_text_opens_wizard(self):
        self.cmd(self.gp.cmd_newsignal, OWNER, "/newsignal")
        self.assertIn(self.gp.t("a_wiz_dir"), self.bot.texts(OWNER))

    def test_photo_with_caption_creates_draft_with_image(self):
        gp = self.gp
        run(gp.on_newsignal_photo(self.photo_update(OWNER, "/newsignal\nbuy 2650.5\nsl 2645\ntp 2655"), self.ctx()))
        sig = gp.storage.signals.get({})
        self.assertEqual(sig["image_file_id"], "IMG")
        self.assertEqual(self.bot.photos[-1], (OWNER, "IMG"))     # پیش‌نمایش با عکس برای ادمین

    def test_photo_button_flow_and_text_while_waiting(self):
        gp = self.gp
        sig = self.draft()
        self.click(OWNER, f"adm:sgi:{sig['sid']}")
        self.say(OWNER, "متن به‌جای عکس")
        self.assertIn(gp.t("err_photo_expected"), self.bot.texts(OWNER))
        run(gp.on_other_media(self.photo_update(OWNER), self.ctx()))
        self.assertEqual(gp.get_signal(sig["sid"])["image_file_id"], "IMG")
        self.assertIsNone(gp.get_user(OWNER).get("awaiting"))

    def test_non_owner_cannot_attach_photo(self):
        gp = self.gp
        run(gp.on_newsignal_photo(self.photo_update(7, "/newsignal\nbuy 2650\nsl 2640\ntp 2660"), self.ctx()))
        self.assertEqual(gp.storage.signals.count({}), 0)

    def test_image_goes_to_channel_and_member_unless_private(self):
        gp = self.gp
        run(gp.on_newsignal_photo(self.photo_update(OWNER, "/newsignal\nbuy 2650.5\nsl 2645\ntp 2655 2660"), self.ctx()))
        sid = gp.storage.signals.get({})["sid"]
        self.click(OWNER, f"adm:sgt:{sid}")                       # عکس فقط برای مشارکت‌کنندگان
        self.assertFalse(gp.get_signal(sid)["image_public"])
        self.click(OWNER, f"adm:pub:{sid}")
        self.assertNotIn(("-100123", "IMG"), self.bot.photos)
        self.cmd(gp.cmd_start, 7, "/start", [f"sig_{sid}"])
        self.assertIn((7, "IMG"), self.bot.photos)                # عضو عکس را کنار کارت می‌گیرد

    def test_public_image_is_posted_in_channel(self):
        gp = self.gp
        run(gp.on_newsignal_photo(self.photo_update(OWNER, "/newsignal\nbuy 2650.5\nsl 2645\ntp 2655"), self.ctx()))
        self.click(OWNER, f"adm:pub:{gp.storage.signals.get({})['sid']}")
        self.assertIn(("-100123", "IMG"), self.bot.photos)

    def test_edit_valid_note_and_remove_image(self):
        gp = self.gp
        run(gp.on_newsignal_photo(self.photo_update(OWNER, "/newsignal\nbuy 2650.5\nsl 2645\ntp 2655"), self.ctx()))
        sid = gp.storage.signals.get({})["sid"]
        self.click(OWNER, f"adm:sgv:{sid}"); self.say(OWNER, "2h")
        self.click(OWNER, f"adm:sgn:{sid}"); self.say(OWNER, "حد ضرر رو جابه‌جا نکنید")
        s = gp.get_signal(sid)
        self.assertEqual((s["valid_min"], s["notes"]), (120, "حد ضرر رو جابه‌جا نکنید"))
        self.click(OWNER, f"adm:sgn:{sid}"); self.say(OWNER, "0")
        self.click(OWNER, f"adm:sgir:{sid}")
        s = gp.get_signal(sid)
        self.assertEqual((s["notes"], s["image_file_id"]), ("", None))

    def test_published_signal_is_not_editable(self):
        gp = self.gp
        sig = self.draft()
        self.click(OWNER, f"adm:pub:{sig['sid']}")
        with self.assertRaises(gp.GoldError):
            gp.update_draft(sig["sid"], OWNER, valid_min=30)

    def test_drafts_are_listed_in_signals_panel(self):
        sig = self.draft()
        self.click(OWNER, "adm:sigs")
        self.assertTrue(any(sig["sid"] in lb for lb in self.labels(self.bot.markups[-1])))

    def test_result_dm_and_closing_post_show_pips(self):
        gp = self.gp
        sig = self.draft()
        self.click(OWNER, f"adm:pub:{sig['sid']}")
        self.cmd(gp.cmd_start, 7, "/start", [f"sig_{sig['sid']}"])
        self.cmd(gp.cmd_closesignal, OWNER, f"/closesignal {sig['sid']} 2655", [sig["sid"], "2655"])
        self.assertTrue(any("+45 پیپ" in m for m in self.bot.texts(7)))
        self.assertTrue(any("+45 پیپ" in m and "بسته شد" in m for m in self.bot.texts("-100123")))

    def test_revision_dm_carries_pips(self):
        gp = self.gp
        sig = self.draft()
        self.click(OWNER, f"adm:pub:{sig['sid']}")
        self.cmd(gp.cmd_start, 7, "/start", [f"sig_{sig['sid']}"])
        self.cmd(gp.cmd_revise, OWNER, f"/revise {sig['sid']}\nsl 2646\ntp 2660 2670", [sig["sid"]])
        dm = [m for m in self.bot.texts(7) if "نسخه 2" in m][-1]
        self.assertIn("45 پیپ", dm)                           # حد ضرر تازه: 2650.5 − 2646 = 4.5 دلار = 45 پیپ
        self.assertIn("1:", dm)


# ══════════════════════════════════════════════════════════════════
# دعوت و درآمد (معرف): ثبت دائمی معرف، سهم از کارمزد پرداخت‌شده، کیف درآمد و تسویه.
# ══════════════════════════════════════════════════════════════════

class Referral(Base):
    def setUp(self):
        super().setUp()
        self.gp.ensure_user(50, "ref50", "معرف")            # معرف: فقط وارد ربات شده، بدون سرمایه

    def settle_member(self, uid=1, exits=(2654, 2647.5, 2651)):
        gp = self.gp
        day = None
        for ex in exits:
            s = self.signal()
            gp.participate(uid, s["sid"])
            gp.close_signal(s["sid"], ex, "manual", OWNER)
            day = s["day"]
        return gp.settle_day(day, OWNER)["invoices"][0]

    def new_referred(self, uid=1, referrer=50):
        gp = self.gp
        gp.ensure_user(uid, f"user{uid}", f"عضو {uid}")
        self.assertTrue(gp.bind_referrer(uid, referrer))
        gp.reg_begin(uid)
        gp.reg_balance(uid, "250"); gp.reg_lot(uid, "0.10")
        gp.reg_video(uid, "fid", "uq", 12); gp.reg_consent(uid)
        return gp.approve_user(uid, OWNER)

    def test_referrer_is_permanent_and_single(self):
        gp = self.gp
        gp.ensure_user(51, "r51", "معرف دوم")
        gp.ensure_user(1, "u1", "عضو")
        self.assertTrue(gp.bind_referrer(1, 50))
        self.assertFalse(gp.bind_referrer(1, 51))             # تغییر معرف ممنوع
        self.assertEqual(gp.get_user(1)["referrer"], 50)

    def test_no_self_unknown_late_or_mutual_referral(self):
        gp = self.gp
        gp.ensure_user(1, "u1", "عضو")
        self.assertFalse(gp.bind_referrer(1, 1))               # خودمعرفی
        self.assertFalse(gp.bind_referrer(1, 999))             # معرف ناشناس
        gp.reg_begin(1)
        self.assertFalse(gp.bind_referrer(1, 50))              # بعد از شروع ثبت‌نام دیر است
        gp.ensure_user(2, "u2", "عضو ۲")
        self.assertTrue(gp.bind_referrer(2, 50))
        self.assertFalse(gp.bind_referrer(50, 2))              # دوطرفه نمی‌شود

    def test_registered_member_cannot_get_referrer(self):
        gp = self.gp
        self.member(3)
        self.assertFalse(gp.bind_referrer(3, 50))

    def test_share_is_pending_until_fee_paid_then_payable_then_paid(self):
        gp = self.gp
        self.new_referred(1)
        inv = self.settle_member(1)                            # کارمزد ۵ دلار (۲۰٪ از ۲۵)
        self.assertEqual(inv["amount"], 5.0)
        st = gp.referral_stats(50)
        self.assertEqual((st["invited"], st["active"], st["pending"], st["payable"], st["paid"]),
                         (1, 1, D("1.00"), D("0.00"), D("0.00")))        # ۲۰٪ از ۵ = ۱
        gp.mark_paid(inv["invoice_id"], OWNER, "ok")
        st = gp.referral_stats(50)
        self.assertEqual((st["pending"], st["payable"]), (D("0.00"), D("1.00")))
        self.assertEqual(gp.payout_referrer(50, OWNER), D("1.00"))
        st = gp.referral_stats(50)
        self.assertEqual((st["payable"], st["paid"]), (D("0.00"), D("1.00")))
        with self.assertRaises(gp.GoldError) as cm:
            gp.payout_referrer(50, OWNER)
        self.assertEqual(cm.exception.key, "ref_nothing_payable")

    def test_no_share_without_fee_or_without_referrer(self):
        gp = self.gp
        self.new_referred(1)
        self.member(2)                                         # بدون معرف
        day = None
        for uid, ex in ((1, 2645), (2, 2654)):                 # عضو ۱ ضرر می‌کند ⇒ کارمزد صفر
            s = self.signal()
            gp.participate(uid, s["sid"]); gp.close_signal(s["sid"], ex, "manual", OWNER)
            day = s["day"]
        gp.settle_day(day, OWNER)
        self.assertEqual(gp.storage.referral_earnings.count({}), 0)

    def test_share_percent_is_setting_and_frozen_on_entry(self):
        gp = self.gp
        self.new_referred(1)
        gp.set_setting("referral_pct", "50", OWNER)
        self.settle_member(1)
        self.assertEqual(gp.storage.referral_earnings.get({})["amount"], 2.5)
        gp.set_setting("referral_pct", "10", OWNER)
        self.assertEqual(gp.storage.referral_earnings.get({})["pct"], 50.0)
        with self.assertRaises(gp.GoldError):
            gp.set_setting("referral_pct", "101", OWNER)

    def test_disabled_switch_stops_new_links_and_shares(self):
        gp = self.gp
        gp.set_setting("referral_enabled", "0", OWNER)
        gp.ensure_user(1, "u1", "عضو")
        self.assertFalse(gp.bind_referrer(1, 50))

    def test_one_share_per_invoice(self):
        gp = self.gp
        self.new_referred(1)
        inv = self.settle_member(1)
        gp.accrue_referral(inv)                                # اجرای دوباره بی‌اثر است
        self.assertEqual(gp.storage.referral_earnings.count({}), 1)


class ReferralBot(BotBase):
    def test_start_link_binds_and_notifies_referrer(self):
        gp = self.gp
        self.cmd(gp.cmd_start, 50, "/start")
        self.cmd(gp.cmd_start, 7, "/start ref_50", ["ref_50"])
        self.assertEqual(gp.get_user(7)["referrer"], 50)
        self.assertIn(gp.t("ref_joined_dm"), self.bot.texts(50))

    def test_referral_screen_for_user_without_trader_membership(self):
        gp = self.gp
        self.cmd(gp.cmd_start, 50, "/start")
        self.click(50, "m:ref")
        text = self.bot.texts(50)[-1]
        self.assertNotIn("start=ref_50", text)
        self.assertIn("تریدرهای معرفی‌شده", text)
        self.click(50, "ref:banner")
        self.assertTrue(any("start=ref_50" in m for m in self.bot.texts(50)))

    def test_invite_command_and_withdraw_request(self):
        gp = self.gp
        self.cmd(gp.cmd_start, 50, "/start")
        self.cmd(gp.cmd_invite, 50, "/invite")
        self.assertIn(gp.t("ref_home", pct="20٪", invited=0, active=0, pending="$0.00", payable="$0.00", paid="$0.00"), self.bot.texts(50)[-1])
        self.click(50, "ref:withdraw")                         # هنوز مبلغی نیست
        self.assertIn(gp.t("ref_withdraw_none"), self.bot.texts(50))
        gp.storage.referral_earnings.insert({"eid": "R-1", "referrer": 50, "referred": 7, "invoice_id": "INV-X",
                                             "day": "2026-11-30", "fee": 5.0, "pct": 20.0, "amount": 1.0,
                                             "status": "payable", "created_at": gp.now_iso()})
        self.click(50, "ref:withdraw")
        self.assertIn(gp.t("ref_withdraw_sent"), self.bot.texts(50))
        self.assertTrue(any("درخواست برداشت" in m for m in self.bot.texts(OWNER)))

    def test_admin_panel_lists_referrers_and_pays_out(self):
        gp = self.gp
        gp.ensure_user(50, "r50", "معرف")
        gp.storage.referral_earnings.insert({"eid": "R-1", "referrer": 50, "referred": 7, "invoice_id": "INV-X",
                                             "day": "2026-11-30", "fee": 5.0, "pct": 20.0, "amount": 1.0,
                                             "status": "payable", "created_at": gp.now_iso()})
        self.click(OWNER, "adm:ref")
        self.assertIn("50", self.bot.texts(OWNER)[-1])
        self.click(OWNER, "adm:rfp:50")
        self.assertEqual(gp.referral_stats(50)["paid"], D("1.00"))
        self.assertTrue(any("تسویه شد" in m for m in self.bot.texts(50)))

    def test_reviewer_cannot_open_referral_admin(self):
        self.click(REVIEWER, "adm:ref")
        self.assertIn(self.gp.t("no_permission"), self.bot.texts(REVIEWER))

# ══════════════════════════════════════════════════════════════════
# ارسال همگانی (پنل مدیریت): همه‌ی کاربران یا فقط اعضای فعال
# ══════════════════════════════════════════════════════════════════
class Broadcast(BotBase):
    def setUp(self):
        super().setUp()
        gp = self.gp
        gp.BROADCAST_DELAY, gp.BROADCAST_INLINE = 0, True                  # بدون تأخیر و بدون پس‌زمینه
        self.addCleanup(lambda: (setattr(gp, "BROADCAST_DELAY", 0.05), setattr(gp, "BROADCAST_INLINE", False)))
        gp._BROADCAST["running"] = False
        self.register_member(7); self.click(OWNER, "adm:ap:7")           # عضو فعال
        self.cmd(gp.cmd_start, 8, "/start")                                # فقط استارت‌زده (فعال نیست)
        self.register_member(9)                                            # در انتظار تأیید (فعال نیست)
        self.bot.sent.clear(); self.bot.markups.clear(); self.bot.photos.clear()

    def callbacks(self, markup):
        rows = getattr(markup, "inline_keyboard", None)
        if rows is None:
            self.skipTest("python-telegram-bot نصب نیست")
        return [b.callback_data for row in rows for b in row]

    def photo_update(self, uid, file_id="PH", caption="کپشن"):
        msg = NS(text=None, caption=caption, photo=[NS(file_id="small"), NS(file_id=file_id)], document=None,
                 video=None, video_note=None)
        return NS(effective_user=NS(id=uid, username=f"u{uid}", full_name=f"عضو {uid}"),
                  effective_chat=NS(id=uid, type="private"), message=msg, callback_query=None, get_bot=lambda: self.bot)

    def start_flow(self, aud, text="سلام به همه"):
        self.click(OWNER, f"adm:bc:{aud}")
        self.say(OWNER, text)

    def test_audience_active_is_approved_only_all_is_everyone(self):
        gp = self.gp
        active, everyone = gp.broadcast_audience("active"), gp.broadcast_audience("all")
        self.assertEqual(active, [7])
        self.assertTrue({7, 8, 9, OWNER} <= set(everyone))

    def test_owner_sees_button_reviewer_does_not(self):
        self.click(OWNER, "adm:menu")
        self.assertIn("adm:bc", self.callbacks(self.bot.markups[-1]))
        self.click(REVIEWER, "adm:menu")
        self.assertNotIn("adm:bc", self.callbacks(self.bot.markups[-1]))
        self.click(REVIEWER, "adm:bc")
        self.assertIn(self.gp.t("no_permission"), self.bot.texts(REVIEWER))

    def test_menu_has_two_options_with_counts(self):
        gp = self.gp
        self.click(OWNER, "adm:bc")
        self.assertEqual(self.callbacks(self.bot.markups[-1])[:2], ["adm:bc:all", "adm:bc:active"])
        self.assertEqual(self.bot.texts(OWNER)[-1], gp.t("a_bc_menu", all=len(gp.broadcast_audience("all")), active=1))

    def test_active_only_reaches_active_members_after_confirm(self):
        gp = self.gp
        self.start_flow("active")
        self.assertIn("سلام به همه", self.bot.texts(OWNER))                 # پیش‌نمایش
        self.assertIn("adm:bcs", self.callbacks(self.bot.markups[-1]))
        self.assertEqual(self.bot.texts(7), [])                               # تا تأیید، چیزی ارسال نمی‌شود
        self.click(OWNER, "adm:bcs")
        self.assertEqual(self.bot.texts(7), ["سلام به همه"])
        self.assertEqual(self.bot.texts(8), []); self.assertEqual(self.bot.texts(9), [])
        self.assertIn(gp.t("a_bc_done", audience=gp.t("a_bc_aud_active"), ok=1, bad=0, total=1), self.bot.texts(OWNER))
        self.assertEqual(gp.storage.audit.find({"action": "broadcast.send"})[0]["data"]["ok"], 1)

    def test_all_reaches_everyone(self):
        gp = self.gp
        self.start_flow("all", "اطلاعیه مهم")
        self.click(OWNER, "adm:bcs")
        for uid in (7, 8, 9):
            self.assertEqual(self.bot.texts(uid), ["اطلاعیه مهم"])
        self.assertFalse(gp._BROADCAST["running"])

    def test_photo_with_caption(self):
        self.click(OWNER, "adm:bc:active")
        run(self.gp.on_other_media(self.photo_update(OWNER), self.ctx()))
        self.click(OWNER, "adm:bcs")
        self.assertIn((7, "PH"), self.bot.photos)
        self.assertIn(("photo", 7, "کپشن"), self.bot.sent)

    def test_admin_text_is_escaped_when_no_rich_entities(self):
        self.start_flow("active", "<b>x</b> & y")
        self.click(OWNER, "adm:bcs")
        self.assertEqual(self.bot.texts(7), ["&lt;b&gt;x&lt;/b&gt; &amp; y"])

    def test_cancel_before_confirm_sends_nothing(self):
        gp = self.gp
        self.start_flow("all")
        self.click(OWNER, "adm:cancel")
        self.click(OWNER, "adm:bcs")
        self.assertIn(gp.t("a_bc_expired"), self.bot.texts(OWNER))
        for uid in (7, 8, 9):
            self.assertEqual(self.bot.texts(uid), [])

    def test_too_long_message_is_rejected_and_waits_for_a_new_one(self):
        gp = self.gp
        self.click(OWNER, "adm:bc:active")
        self.say(OWNER, "ا" * (gp.BROADCAST_MAX_CHARS + 1))
        self.assertIn(gp.t("a_bc_too_long", limit=gp.BROADCAST_MAX_CHARS), self.bot.texts(OWNER))
        self.assertEqual(gp.get_user(OWNER)["awaiting"]["type"], "a_bcast")
        self.say(OWNER, "کوتاه")
        self.assertEqual(gp.get_user(OWNER)["awaiting"]["type"], "a_bcast_confirm")

    def test_blocked_user_does_not_stop_the_rest(self):
        gp = self.gp
        orig = self.bot.send_message

        async def flaky(chat_id, *a, **k):
            if chat_id == 8:
                raise gp.Forbidden("bot was blocked by the user")
            return await orig(chat_id, *a, **k)
        self.bot.send_message = flaky
        self.start_flow("all")
        self.click(OWNER, "adm:bcs")
        self.assertEqual(self.bot.texts(7), ["سلام به همه"]); self.assertEqual(self.bot.texts(9), ["سلام به همه"])
        done = [m for m in self.bot.texts(OWNER) if m.startswith(gp.t("a_bc_done", audience="", ok=0, bad=0, total=0)[:20])]
        self.assertTrue(done and "ناموفق: 1" in done[-1])

    def test_second_broadcast_waits_while_one_is_running(self):
        gp = self.gp
        self.start_flow("active")
        gp._BROADCAST["running"] = True
        self.click(OWNER, "adm:bcs")
        self.assertIn(gp.t("a_bc_busy"), self.bot.texts(OWNER))
        self.assertEqual(self.bot.texts(7), [])

    def test_text_while_waiting_for_confirm_asks_to_use_buttons(self):
        self.start_flow("active")
        self.say(OWNER, "یه چیز دیگه")
        self.assertIn(self.gp.t("a_bc_use_buttons"), self.bot.texts(OWNER))
        self.assertEqual(self.bot.texts(7), [])


# ══════════════════════════════════════════════════════════════════
# کارت گرافیکی سیگنال (16-signal-card)
# ══════════════════════════════════════════════════════════════════
class SignalCard(BotBase):
    PNG = b"\x89PNG\r\n\x1a\n"
    photo_update = SignalCardsAndPhotos.photo_update

    def setUp(self):
        super().setUp()
        self.register_member(7)
        self.click(OWNER, "adm:ap:7")                                                 # عضو تأییدشده
        self.bot.sent.clear(); self.bot.markups.clear(); self.bot.photos.clear()

    def draft(self, text="/newsignal\nbuy 2650.5\nsl 2645\ntp 2655 2660"):
        self.cmd(self.gp.cmd_newsignal, OWNER, text)
        return self.gp.storage.signals.get({})

    def snap(self, **kw):
        base = dict(sid="G261130-01", symbol="XAUUSD", direction="BUY", entry_low=2650.0, entry_high=2652.0,
                    entry=2651.0, sl=2645.0, tps=[2655.0, 2660.0], notes="", version=1,
                    valid_until="2026-11-30T10:30:00.000000Z", published_at="2026-11-30T09:30:00.000000Z")
        return {**base, **kw}

    def test_layout_keeps_gap_order_and_bounds(self):
        gp = self.gp
        prices = [D("2645"), D("2650.5"), D("2650.6"), D("2650.7"), D("2660")]       # سه سطح نزدیک هم
        ys = gp.card_layout_ys(prices, 100, 700, 80)
        order = sorted(range(5), key=lambda i: -prices[i])
        for a, b in zip(order, order[1:]):
            self.assertGreaterEqual(ys[b] - ys[a], 80)                                # برچسب‌ها روی هم نمی‌افتند
        self.assertTrue(all(100 <= y <= 700 for y in ys))
        self.assertEqual(gp.card_layout_ys([], 0, 10, 5), [])

    def test_card_data_pips_rr_and_levels(self):
        gp = self.gp
        d = gp.card_data(self.snap(), with_prices=False)
        self.assertEqual((d["risk_pips"], d["reward_pips"], d["rr"], d["buy"]), ("60", "90", "1:1.5", True))
        self.assertEqual([lv["name"] for lv in d["levels"]], ["SL", "ENTRY", "TP1", "TP2"])
        self.assertEqual(d["levels"][0]["pips"], "-60")
        self.assertEqual(d["levels"][2]["rr"], "1:0.7")

    def test_render_public_and_full_are_valid_png_and_differ(self):
        gp = self.gp
        pub, full = gp.make_card_png(self.snap(), False), gp.make_card_png(self.snap(), True)
        for png in (pub, full):
            self.assertTrue(png.startswith(self.PNG))
        self.assertNotEqual(pub, full)
        sell = gp.make_card_png(self.snap(direction="SELL", entry_low=2650.5, entry_high=2650.5, entry=2650.5,
                                          sl=2656.0, tps=[2646.0, 2641.0]), True)
        self.assertTrue(sell.startswith(self.PNG))

    def test_card_is_compact_landscape(self):
        from io import BytesIO
        from PIL import Image
        w, h = Image.open(BytesIO(self.gp.make_card_png(self.snap(), False))).size
        self.assertEqual((w, h), (1080, 560))
        self.assertLess(h, w / 1.8)                                                   # کوتاه و افقی

    def test_language_options_and_safe_fallback(self):
        gp = self.gp
        self.assertEqual(gp.card_lang_of("xx"), "mix" if gp.card_persian_ok() else "en")   # مقدار نامعتبر ⇒ پیش‌فرض
        d = gp.card_data(self.snap(), False)
        fa, en = gp.render_card({**d, "lang": "fa"}), gp.render_card({**d, "lang": "en"})
        self.assertNotEqual(fa, en)
        orig = gp.card_persian_ok
        gp.card_persian_ok = lambda: False                                            # فونت یا شکل‌دهی نیست
        try:
            self.assertEqual(gp.card_lang_of("fa"), "en")                             # خودکار انگلیسی، بدون خطا
            self.assertTrue(gp.render_card({**d, "lang": "fa"}).startswith(self.PNG))
        finally:
            gp.card_persian_ok = orig

    def test_options_logo_watermark_frame_footer_render(self):
        gp = self.gp
        d = gp.card_data(self.snap(), True)
        self.assertTrue(d["logo"] and d["watermark"] and d["frame"])
        plain = gp.render_card({**d, "logo": False, "watermark": False, "frame": False})
        fancy = gp.render_card({**d, "footer": "@AzadiVip"})
        self.assertTrue(plain.startswith(self.PNG) and fancy.startswith(self.PNG))
        self.assertNotEqual(plain, fancy)

    def test_card_settings_are_validated(self):
        gp = self.gp
        self.assertEqual(gp.set_setting("card_lang", "fa", OWNER), "fa")
        with self.assertRaises(gp.GoldError):
            gp.set_setting("card_lang", "de", OWNER)
        with self.assertRaises(gp.GoldError):
            gp.set_setting("card_footer", "x" * 61, OWNER)
        gp.set_setting("card_logo", "0", OWNER)
        self.assertFalse(gp.card_data(self.snap(), False)["logo"])

    def test_missing_logo_file_is_fine(self):
        gp = self.gp
        orig = gp._card_find_file
        gp._card_logo_image.cache_clear()
        gp._card_find_file = lambda names, dirs=None: None if names == ("logo.png",) else orig(names) if dirs is None else orig(names, dirs)
        try:
            self.assertTrue(gp.render_card(gp.card_data(self.snap(), False)).startswith(self.PNG))
        finally:
            gp._card_find_file = orig
            gp._card_logo_image.cache_clear()

    # ── حالت اطلاعیه (پیش‌فرض کانال): جهت و پیپ و قیمت اصلاً بیرون نمی‌آید ──
    LEAKS = ("خرید", "فروش", "BUY", "SELL", "پیپ", "pips", "1:", "2650", "2645", "2655", "2660", "ریسک")

    def test_default_channel_post_is_announcement_without_any_signal_detail(self):
        for text in ("/newsignal\nbuy 2650.5\nsl 2645\ntp 2655 2660", "/newsignal\nsell 2650.5\nsl 2656\ntp 2646"):
            self.bot.sent.clear(); self.bot.photos.clear()
            self.cmd(self.gp.cmd_newsignal, OWNER, text)
            sig = self.gp.draft_signals()[0]                                          # جدیدترین پیش‌نویس
            self.click(OWNER, f"adm:pub:{sig['sid']}")
            post = self.bot.texts("-100123")[0]
            self.assertIn(sig["sid"], post)
            self.assertIn("فقط اطلاعیه", post)
            for leak in self.LEAKS:
                self.assertNotIn(leak, post)
            self.gp.storage.signals.update({"sid": sig["sid"]}, set={"status": "cancelled"})

    def test_notice_ignores_channel_show_levels(self):
        gp = self.gp
        gp.set_setting("channel_show_levels", "true", OWNER)
        sig = self.draft()
        self.click(OWNER, f"adm:pub:{sig['sid']}")
        post = self.bot.texts("-100123")[0]
        self.assertNotIn("2650", post); self.assertNotIn("2645", post)

    def test_teaser_mode_keeps_old_behaviour(self):
        gp = self.gp
        gp.set_setting("channel_post_mode", "teaser", OWNER)
        sig = self.draft()
        self.click(OWNER, f"adm:pub:{sig['sid']}")
        post = self.bot.texts("-100123")[0]
        self.assertIn("1:0.8", post); self.assertIn("پیپ", post)

    def test_custom_notice_text_is_escaped_and_resettable(self):
        gp = self.gp
        gp.set_setting("channel_notice_text", "سیگنال {sid} آماده شد <b>x</b>\\nبرو ربات تا {valid_until}", OWNER)
        sig = self.draft()
        self.click(OWNER, f"adm:pub:{sig['sid']}")
        post = self.bot.texts("-100123")[0]
        self.assertIn(f"سیگنال {sig['sid']} آماده شد", post)
        self.assertIn("&lt;b&gt;x&lt;/b&gt;", post)                                   # HTML ادمین بی‌خطر می‌شود
        self.assertIn("\nبرو ربات", post)
        self.assertEqual(gp.set_setting("channel_notice_text", "-", OWNER), "")       # «-» ⇒ پیش‌فرض

    def test_notice_settings_validation(self):
        gp = self.gp
        with self.assertRaises(gp.GoldError):
            gp.set_setting("channel_post_mode", "loud", OWNER)
        with self.assertRaises(gp.GoldError):
            gp.set_setting("card_notice_title", "x" * 29, OWNER)
        self.assertEqual(gp.set_setting("card_notice_cta", "ورود به ربات", OWNER), "ورود به ربات")

    def test_notice_card_can_show_only_risk_reward(self):
        gp = self.gp
        self.assertFalse(gp.card_data(self.snap(), False, notice=True)["notice_rr"])             # پیش‌فرض: خاموش
        plain = gp.render_card(gp.card_data(self.snap(), False, notice=True))
        gp.set_setting("card_notice_rr", "true", OWNER)
        gp._settings_cache.update(at=0.0, v=None)
        data = gp.card_data(self.snap(), False, notice=True)
        self.assertTrue(data["notice_rr"] and data["notice"] and not data["with_prices"])       # قیمت‌ها همچنان مخفی
        for lang in ("en", "fa", "mix"):
            self.assertTrue(gp.render_card({**data, "lang": lang}).startswith(self.PNG))
        self.assertNotEqual(gp.render_card(data), plain)

    def test_notice_foot_and_cap_are_editable(self):
        gp = self.gp
        with self.assertRaises(gp.GoldError):
            gp.set_setting("card_notice_foot", "x" * 41, OWNER)
        gp.set_setting("card_notice_foot", "اطلاعیه · ریسک دارد", OWNER)
        gp.set_setting("card_notice_cap", "خبر ویژه", OWNER)
        gp._settings_cache.update(at=0.0, v=None)
        data = gp.card_data(self.snap(), False, notice=True)
        self.assertEqual((data["custom"]["card_notice_foot"], data["custom"]["card_notice_cap"]), ("اطلاعیه · ریسک دارد", "خبر ویژه"))
        N = gp._card_notice_texts(data, "fa")
        self.assertEqual((N["foot"], N["cap"]), ("اطلاعیه · ریسک دارد", "خبر ویژه"))
        self.assertEqual(gp.set_setting("card_notice_foot", "-", OWNER), "")           # «-» ⇒ پیش‌فرض

    def test_notice_card_renders_and_texts_are_editable(self):
        gp = self.gp
        base = gp.card_data(self.snap(), False, notice=True)
        self.assertTrue(base["notice"] and not base["with_prices"])
        default = gp.render_card(base)
        self.assertTrue(default.startswith(self.PNG))
        self.assertNotEqual(default, gp.make_card_png(self.snap(), False))            # با کارت سیگنال فرق دارد
        gp.set_setting("card_notice_title", "سیگنال تازه", OWNER)
        gp.set_setting("card_notice_cta", "برو داخل ربات", OWNER)
        gp._settings_cache.update(at=0.0, v=None)
        edited = gp.card_data(self.snap(), False, notice=True)
        self.assertEqual((edited["custom"]["card_notice_title"], edited["custom"]["card_notice_cta"]),
                         ("سیگنال تازه", "برو داخل ربات"))
        self.assertNotEqual(gp.render_card(edited), default)
        for lang in ("en", "fa", "mix"):
            self.assertTrue(gp.render_card({**edited, "lang": lang}).startswith(self.PNG))

    def test_broken_render_never_blocks(self):
        gp = self.gp
        self.assertIsNone(gp.make_card_png({"sid": "x"}, True))                       # داده‌ی ناقص ⇒ None، نه استثنا

    def test_channel_gets_card_when_no_manual_image(self):
        sig = self.draft()
        self.click(OWNER, f"adm:pub:{sig['sid']}")
        photo = [p for c, p in self.bot.photos if c == "-100123"]
        self.assertEqual(len(photo), 1)
        self.assertTrue(photo[0].startswith(self.PNG))
        self.assertIn("اطلاعیه", self.bot.texts("-100123")[0])                        # پیش‌فرض: اطلاعیه، نه سیگنال

    def test_manual_image_has_priority_over_card(self):
        gp = self.gp
        run(gp.on_newsignal_photo(self.photo_update(OWNER, "/newsignal\nbuy 2650.5\nsl 2645\ntp 2655"), self.ctx()))
        sig = gp.storage.signals.get({})
        self.click(OWNER, f"adm:pub:{sig['sid']}")
        self.assertIn(("-100123", "IMG"), self.bot.photos)
        self.assertFalse(any(isinstance(p, bytes) for c, p in self.bot.photos if c == "-100123"))

    def test_switch_off_means_text_only(self):
        gp = self.gp
        gp.storage.settings.upsert({"key": "main"}, {"values": {"auto_card": False}})
        gp._settings_cache.update(at=0.0, v=None)
        sig = self.draft()
        self.click(OWNER, f"adm:pub:{sig['sid']}")
        self.assertEqual([p for c, p in self.bot.photos if c == "-100123"], [])
        self.assertEqual(self.bot.sent[-1][0] if self.bot.sent else None, "msg")

    def test_member_gets_full_card_on_participation(self):
        gp = self.gp
        sig = self.draft()
        self.click(OWNER, f"adm:pub:{sig['sid']}")
        self.cmd(gp.cmd_start, 7, "/start", [f"sig_{sig['sid']}"])
        mine = [p for c, p in self.bot.photos if c == 7]
        self.assertTrue(mine and mine[-1].startswith(self.PNG))
        self.assertTrue(any("2650.50" in m for m in self.bot.texts(7)))               # کارت متنی کامل هم می‌آید


class StartPhoto(BotBase):
    """عکس پیام استارت: /startphoto ← ارسال عکس ← نمایش در /start؛ /startphoto off ← حذف."""
    def photo_update(self, uid, file_id="WELCOME_IMG"):
        msg = NS(text=None, caption=None, video=None, video_note=None, document=None,
                 photo=[NS(file_id="small"), NS(file_id=file_id)])
        return NS(effective_user=NS(id=uid, username=f"u{uid}", full_name=f"عضو {uid}"),
                  effective_chat=NS(id=uid, type="private"), message=msg, callback_query=None,
                  get_bot=lambda: self.bot)

    def test_default_start_is_text_only(self):
        self.cmd(self.gp.cmd_start, 7, "/start")
        self.assertEqual(self.bot.photos, [])
        self.assertIn(self.gp.t("welcome"), self.bot.texts(7))

    def test_command_then_photo_sets_and_start_shows_photo(self):
        gp = self.gp
        self.cmd(gp.cmd_startphoto, OWNER, "/startphoto")
        self.assertIn(gp.t("a_start_photo_ask", state=gp.t("a_image_none")), self.bot.texts(OWNER))
        run(gp.on_other_media(self.photo_update(OWNER), self.ctx()))
        self.assertEqual(gp.cfg()["welcome_photo"], "WELCOME_IMG")
        self.assertIsNone(gp.get_user(OWNER).get("awaiting"))
        self.assertEqual(self.bot.photos[-1], (OWNER, "WELCOME_IMG"))          # ادمین همان لحظه نتیجه را می‌بیند
        self.assertIn(gp.t("a_start_photo_ok"), self.bot.texts(OWNER))
        self.bot.sent.clear(); self.bot.photos.clear()
        self.cmd(gp.cmd_start, 7, "/start")
        self.assertEqual(self.bot.photos, [(7, "WELCOME_IMG")])
        self.assertIn(gp.t("welcome"), self.bot.texts(7))                      # متن خوش‌آمد کپشن عکس است

    def test_off_removes_photo(self):
        gp = self.gp
        gp.set_setting("welcome_photo", "X", OWNER)
        self.cmd(gp.cmd_startphoto, OWNER, "/startphoto off", ["off"])
        self.assertEqual(gp.cfg()["welcome_photo"], "")
        self.cmd(gp.cmd_start, 7, "/start")
        self.assertEqual(self.bot.photos, [])

    def test_rejected_photo_is_not_saved_and_admin_is_told(self):
        gp = self.gp
        async def boom(*a, **k): raise gp.TelegramError("wrong file identifier")
        self.bot.send_photo = boom
        self.cmd(gp.cmd_startphoto, OWNER, "/startphoto")
        run(gp.on_other_media(self.photo_update(OWNER, "BAD"), self.ctx()))
        self.assertEqual(gp.cfg()["welcome_photo"], "")
        self.assertIn("wrong file identifier", self.bot.texts(OWNER)[-1])

    def test_text_while_waiting_asks_for_photo_and_non_admin_blocked(self):
        gp = self.gp
        self.cmd(gp.cmd_startphoto, OWNER, "/startphoto")
        self.say(OWNER, "سلام")
        self.assertIn(gp.t("err_photo_expected"), self.bot.texts(OWNER)[-1])
        self.bot.sent.clear()
        self.cmd(gp.cmd_startphoto, 7, "/startphoto")
        self.assertEqual(self.bot.texts(7), [gp.t("no_permission")])
        self.assertEqual(gp.cfg()["welcome_photo"], "")

    def test_command_registered_and_described(self):
        self.assertIn("startphoto", self.gp.ADMIN_COMMANDS)
        self.assertIn("startphoto", self.gp.COMMAND_DESC)


if __name__ == "__main__":
    unittest.main(verbosity=1)
