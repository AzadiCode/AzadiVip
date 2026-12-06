# -*- coding: utf-8 -*-
"""
تست‌های GOLD PASS — بدون شبکه و بدون MongoDB (حالت حافظه).
اجرا:  python test_goldpass.py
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
                  ADMIN_API_TOKEN="test-token", BOT_USERNAME="GoldPassBot", GOLD_CHANNEL_ID="-100123")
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
    """ماژول کامل GOLD PASS (یک‌بار ساخته و بارگذاری می‌شود)."""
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
    gp.storage.settings.upsert({"key": "main"}, {"values": {          # قواعد قدیمی: مبنای موجودی و بدون محدودیت نسبی لات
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
S = dict(fee_tier1_max=100, fee_tier2_max=500, fee_pct_low=30, fee_pct_mid=20, fee_pct_high=None,
         lot_min=0.01, lot_max=1.0, lot_step=0.01, lot_max_per_1000=None)


class FeeGroups(unittest.TestCase):
    def test_boundaries(self):
        self.assertEqual(E.fee_group(99.99, S), {"key": "low", "pct": D(30)})
        self.assertEqual(E.fee_group(100, S)["key"], "mid")          # «از ۱۰۰ تا ۵۰۰»
        self.assertEqual(E.fee_group(500, S), {"key": "mid", "pct": D(20)})
        self.assertEqual(E.fee_group(500.01, S), {"key": "high", "pct": None})   # هنوز تعیین نشده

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


class Registration(Base):
    def test_full_registration_and_fee_group(self):
        u = self.member(1, balance=250, lot="0.10")
        self.assertEqual((u["validation"], u["fee_pct"], u["fee_group"], u["lot"]), ("approved", 20.0, "mid", 0.10))
        self.assertEqual(self.gp.access_state(u), "ok")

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

    def test_high_group_needs_rate_before_approval(self):
        gp = self.gp
        self.member(7, balance=900, lot="0.10", approve=False)
        with self.assertRaises(gp.GoldError) as cm:
            gp.approve_user(7, OWNER)
        self.assertEqual(cm.exception.key, "err_group_pct_unset")
        self.assertEqual(gp.approve_user(7, OWNER, fee_pct=15)["fee_pct"], 15.0)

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
        self.assertIsNone(gp.set_setting("fee_pct_high", "none", OWNER))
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
    """استاندارد نوشتار: فارسی روان، نشانه‌های متنی ظریف و بدون ایموجی رنگی."""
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
        for b in blobs:
            for ch in b:
                self.assertLess(ord(ch), 0x1F000, f"ایموجی در: {b[:40]}")
                self.assertNotIn(ch, "⭐🔥✅❌⚠", f"نماد تزئینی در: {b[:40]}")

    def test_button_lengths_fit_telegram(self):
        for k, v in self.gp.BTN.items():
            self.assertLessEqual(len(v), 40, k)

    def test_buttons_have_no_automatic_glyph_prefix(self):
        for key in ("main", "recheck", "signals_menu", "performance_menu", "help_menu", "get_signal"):
            self.assertFalse(self.gp.BTN[key].startswith(("✓", "✕", "◆", "◇")), key)

    def test_text_symbols_are_used_in_headings_and_highlights(self):
        self.assertIn("✦", self.gp.t("welcome"))
        self.assertIn("◆", self.gp.t("rules", version=self.gp.CONSENT_VERSION))
        self.assertIn("!", self.gp.t("channel_signal", sid="GP-001", valid_until="12:00"))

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

    async def get_chat_member(self, chat_id, user_id):      # عضویت اجباری: همه عضو کانال حساب می‌شوند
        return NS(status="member", is_member=True)

    async def get_chat(self, chat_id):
        return NS(username="azadi_channel", invite_link=None)

    async def send_message(self, chat_id, text, parse_mode=None, reply_markup=None, disable_web_page_preview=None):
        self.sent.append(("msg", chat_id, text)); self.markups.append(reply_markup)
        return NS(message_id=len(self.sent))

    async def send_photo(self, chat_id, photo, caption="", parse_mode=None, reply_markup=None):
        self.sent.append(("photo", chat_id, caption)); self.markups.append(reply_markup)
        return NS(message_id=len(self.sent))

    async def send_video(self, chat_id, fid, caption="", parse_mode=None, reply_markup=None):
        self.sent.append(("video", chat_id, caption)); return NS(message_id=1)

    async def send_document(self, chat_id, document=None, filename=None, caption="", parse_mode=None):
        self.docs.append((chat_id, filename, document.read().decode("utf-8"), caption)); return NS(message_id=1)

    def texts(self, chat_id=None):
        return [t for _, c, t in self.sent if chat_id is None or c == chat_id]


class Query:
    def __init__(self, data): self.data, self.message = data, None
    async def answer(self, *a, **k): pass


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
        self.assertTrue(any(gp.t("signal_result_dm", sid=sid, direction=gp.DIRECTION_FA["BUY"], entry="2650.00",
                                 exit_price="2654.00", lot="0.10", net=gp.fmt_pnl(40)) == m for m in self.bot.texts(7)))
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

    def test_main_menu_has_four_clear_sections(self):
        gp = self.gp
        markup = gp.main_menu_kb()
        rows = getattr(markup, "inline_keyboard", None)
        if rows is None:  # سازگار با شبیه‌ساز تلگرام در تست‌ها
            rows = markup if isinstance(markup, list) else markup.args[0]
        self.assertEqual(len(rows), 2)
        self.assertEqual([len(row) for row in rows], [2, 2])
        labels = [button.text if hasattr(button, "text") else button.args[0]
                  for row in rows for button in row]
        self.assertEqual(labels, [gp.BTN["signals_menu"], gp.BTN["performance_menu"],
                                  gp.BTN["recheck"], gp.BTN["help_menu"]])


class AdminCommands(BotBase):
    def test_settings_and_set_commands_work(self):
        gp = self.gp
        self.cmd(gp.cmd_settings, OWNER, "/settings")
        self.assertIn("fee_pct_low", self.bot.texts(OWNER)[-1])
        self.cmd(gp.cmd_set, OWNER, "/set fee_pct_high 15", ["fee_pct_high", "15"])
        self.assertIn(gp.t("a_set_ok", key="fee_pct_high", value=15.0), self.bot.texts(OWNER))
        self.assertEqual(gp.cfg()["fee_pct_high"], 15.0)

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
        self.assertTrue(fname.startswith("goldpass-") and fname.endswith(".csv"))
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

if __name__ == "__main__":
    unittest.main(verbosity=1)
