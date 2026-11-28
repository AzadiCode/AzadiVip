#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
تست واحد موتور سهم (04-share-engine.py) — مستقل و بدون دیتابیس/تلگرام.
اجرا:  python test_share_engine.py
شامل تست الزامی پرامپت:
  سطح کوچک ۳۰٪، روز۱ ضرر ۳۰$ ← پرداخت ۰؛ روز۲ سود ۵۰$ ← (۵۰−۳۰)=۲۰ ← ۲۰٪ × ۲۰ = ۴$
"""
import os
import sys
import unittest
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))

# موتور را مستقل بارگذاری می‌کنیم (توابع خالص؛ بدون importهای دیگر)
NS = {"__name__": "share_engine_under_test"}
with open(os.path.join(HERE, "04-share-engine.py"), encoding="utf-8") as fh:
    exec(compile(fh.read(), "04-share-engine.py", "exec"), NS)

contract_size = NS["contract_size"]
pip_size = NS["pip_size"]
signal_exit_price = NS["signal_exit_price"]
signal_metrics = NS["signal_metrics"]
user_trade_pnl = NS["user_trade_pnl"]
tier_info = NS["tier_info"]
effective_pct = NS["effective_pct"]
apply_period = NS["apply_period"]
period_bounds = NS["period_bounds"]
credit_after = NS["credit_after"]
month_key = NS["month_key"]
month_bounds = NS["month_bounds"]

D1, D2, D20 = date(2026, 1, 2), date(2026, 1, 3), date(2026, 1, 22)

CFG = {
    "tiers": {"small": {"label": "کوچک", "range": "زیر ۵۰۰$", "lot": 0.01, "pct": 30.0},
              "medium": {"label": "متوسط", "range": "۵۰۰-۵۰۰۰$", "lot": 0.10, "pct": 25.0},
              "large": {"label": "بزرگ", "range": "بالای ۵۰۰۰$", "lot": 0.50, "pct": 20.0}},
    "period_mult": {"daily": 1.0, "weekly": 1.1},
    "loss_pct_reduction": 10.0,     # پیش‌فرض پرامپت
    "min_pct": 5.0,
    "loss_expire_days": 14,
    "min_invoice": 1.0,
    "contract_size": {"XAUUSD": 100.0, "default": 100.0},
}

SIG = {"symbol": "XAUUSD", "direction": "buy", "entry": 2600.0, "sl": 2590.0, "tps": [2610.0, 2620.0]}


class TestBasics(unittest.TestCase):
    def test_contract_size(self):
        self.assertEqual(contract_size(CFG, "XAUUSD"), 100.0)
        self.assertEqual(contract_size(CFG, "EURUSD"), 100.0)   # default

    def test_pip_size(self):
        self.assertEqual(pip_size("XAUUSD"), 0.1)
        self.assertEqual(pip_size("USDJPY"), 0.01)
        self.assertEqual(pip_size("EURUSD"), 0.0001)

    def test_exit_prices(self):
        self.assertEqual(signal_exit_price(SIG, "tp1"), 2610.0)
        self.assertEqual(signal_exit_price(SIG, "tp2"), 2620.0)
        self.assertEqual(signal_exit_price(SIG, "sl"), 2590.0)
        self.assertEqual(signal_exit_price(SIG, "be"), 2600.0)
        self.assertEqual(signal_exit_price(SIG, "manual", custom_price=2605.0), 2605.0)
        with self.assertRaises(ValueError):
            signal_exit_price(SIG, "tp9")

    def test_metrics_and_pnl(self):
        m = signal_metrics(SIG, 2610.0, CFG)      # +10 دلار حرکت × ۱۰۰ اونس = +۱۰۰۰$ به ازای هر لات
        self.assertEqual(m["pnl_per_lot"], 1000.0)
        self.assertEqual(m["r_multiple"], 1.0)    # ۱۰ پیپ سود / ۱۰ پیپ ریسک
        self.assertEqual(user_trade_pnl(1000.0, 0.01), 10.0)     # سطح کوچک: لات ۰.۰۱
        self.assertEqual(user_trade_pnl(-1000.0, 0.50), -500.0)  # سطح بزرگ: لات ۰.۵


class TestMandatoryExample(unittest.TestCase):
    """تست الزامی پرامپت: سطح کوچک ۳۰٪ · روز۱ ضرر ۳۰$ ← پرداخت ۰؛ روز۲ سود ۵۰$ ← ۲۰٪×۲۰ = ۴$"""

    def setUp(self):
        self.cfg = dict(CFG)

    def test_day1_loss_pays_zero_and_bucket_fills(self):
        row = apply_period(self.cfg, "small", "daily", loss_carry=0.0, loss_since=None,
                           gross=-30.0, period_end=D1)
        self.assertEqual(row["fee"], 0.0)                 # پرداخت صفر
        self.assertEqual(row["carry_after"], 30.0)        # ضرر به کیف می‌رود
        self.assertEqual(row["loss_since"], D1.isoformat())

    def test_day2_profit_offset_and_reduced_pct(self):
        row = apply_period(self.cfg, "small", "daily", loss_carry=30.0, loss_since=D1.isoformat(),
                           gross=50.0, period_end=D2)
        self.assertTrue(row["reduced"])
        self.assertEqual(row["taxable"], 20.0)            # (۵۰−۳۰)=۲۰
        self.assertEqual(row["pct"], 20.0)                # ۳۰−۱۰=۲۰٪
        self.assertEqual(row["fee"], 4.0)                 # ۲۰٪ × ۲۰ = ۴$
        self.assertEqual(row["carry_after"], 0.0)         # کیف خالی شد

    def test_full_two_day_sequence(self):
        r1 = apply_period(self.cfg, "small", "daily", 0.0, None, -30.0, D1)
        r2 = apply_period(self.cfg, "small", "daily", r1["carry_after"], r1["loss_since"], 50.0, D2)
        self.assertEqual((r1["fee"], r2["fee"]), (0.0, 4.0))


class TestLossBucket(unittest.TestCase):
    def setUp(self):
        self.cfg = dict(CFG)

    def test_loss_bucket_expires_after_14_days(self):
        # روز۱ ضرر؛ ۲۰ روز بعد (بیش از ۱۴ روز انقضا) سود ۵۰$ ← بدون جبران، ۳۰٪ کامل
        old = D20 - timedelta(days=0)
        row = apply_period(self.cfg, "small", "daily", loss_carry=30.0, loss_since=D1.isoformat(),
                           gross=50.0, period_end=old)
        self.assertEqual(row["expired_carry"], 30.0)
        self.assertEqual(row["taxable"], 50.0)
        self.assertEqual(row["pct"], 30.0)
        self.assertEqual(row["fee"], 15.0)

    def test_expiry_uses_14_day_default(self):
        # دقیقاً روز ۱۴: هنوز منقضی نشده (age=14 > 14 غلط است؛ ۱۴ <= ۱۴)
        row = apply_period(self.cfg, "small", "daily", loss_carry=30.0, loss_since=D1.isoformat(),
                           gross=50.0, period_end=D1 + timedelta(days=14))
        self.assertEqual(row["expired_carry"], 0.0)
        self.assertEqual(row["fee"], 4.0)

    def test_be_day_no_payment_no_bucket(self):
        row = apply_period(self.cfg, "small", "daily", 0.0, None, 0.0, D1)
        self.assertEqual(row["fee"], 0.0)
        self.assertEqual(row["carry_after"], 0.0)

    def test_consecutive_losses_accumulate(self):
        r1 = apply_period(self.cfg, "small", "daily", 0.0, None, -10.0, D1)
        r2 = apply_period(self.cfg, "small", "daily", r1["carry_after"], r1["loss_since"], -20.0, D2)
        self.assertEqual(r2["carry_after"], 30.0)
        self.assertEqual(r2["fee"], 0.0)

    def test_trial_days_waived(self):
        row = apply_period(self.cfg, "small", "daily", 0.0, None, 500.0, D1, waived=True)
        self.assertEqual(row["fee"], 0.0)
        self.assertEqual(row["carry_after"], 0.0)

    def test_min_pct_floor(self):
        # کاهش ۱۰ واحد روی ۳۰٪ = ۲۰٪ (باز بالای کف ۵٪)؛ کف برای حالت کاهشی مجاز نیست زیر‌تر از ۵٪ برود
        self.assertEqual(effective_pct(self.cfg, "small", "daily", True), 20.0)
        cfg2 = dict(self.cfg, loss_pct_reduction=90.0)
        self.assertEqual(effective_pct(cfg2, "small", "daily", True), 5.0)


class TestPeriodsAndDiscounts(unittest.TestCase):
    def test_period_bounds_daily_and_weekly(self):
        key, start, end = period_bounds(date(2026, 1, 7), "daily")     # چهارشنبه
        self.assertEqual((key, start, end), ("2026-01-07", date(2026, 1, 7), date(2026, 1, 7)))
        key, start, end = period_bounds(date(2026, 1, 7), "weekly")
        self.assertEqual((start, end), (date(2026, 1, 5), date(2026, 1, 11)))   # دوشنبه تا یکشنبه
        self.assertEqual(key, "W2026-01-05")

    def test_weekly_multiplier_applies(self):
        self.assertEqual(effective_pct(CFG, "small", "weekly", False), 33.0)   # ۳۰ × ۱.۱

    def test_discount_units_reduce_pct_with_floor(self):
        self.assertEqual(effective_pct(CFG, "small", "daily", False, discount_units=5.0), 25.0)
        self.assertEqual(effective_pct(CFG, "small", "daily", False, discount_units=40.0), 5.0)  # کف
        # تخفیف در حالت جبران ضرر هم اعمال می‌شود: ۳۰−۱۰(ضرر)−۵(تخفیف)=۱۵
        self.assertEqual(effective_pct(CFG, "small", "daily", True, discount_units=5.0), 15.0)

    def test_apply_period_with_referral_discount(self):
        # همان مثال الزامی، اما با ۵ واحد تخفیف رفرال: (۵۰−۳۰)=۲۰ × (۳۰−۱۰−۵=۱۵٪) = ۳$
        row = apply_period(CFG, "small", "daily", 30.0, D1.isoformat(), 50.0, D2, discount_units=5.0)
        self.assertEqual(row["pct"], 15.0)
        self.assertEqual(row["fee"], 3.0)


class TestCreditAndMonths(unittest.TestCase):
    def test_credit_clamp_and_bounds(self):
        cfg = dict(CFG)
        self.assertEqual(credit_after(50, 10, cfg), 60)
        self.assertEqual(credit_after(95, 10, cfg), 100)   # سقف
        self.assertEqual(credit_after(10, -15, cfg), 0)    # کف
        self.assertEqual(credit_after(50, 0, cfg), 50)

    def test_month_helpers(self):
        self.assertEqual(month_key(date(2026, 11, 29)), "2026-11")
        start, end = month_bounds("2026-02")
        self.assertEqual((start, end), (date(2026, 2, 1), date(2026, 3, 1)))
        start, end = month_bounds("2026-12")
        self.assertEqual(end, date(2027, 1, 1))


class TestSettlementEdges(unittest.TestCase):
    def setUp(self):
        self.cfg = dict(CFG)

    def test_small_profit_below_min_invoice_accumulates_in_pending(self):
        # مبلغ taxable×pct = ۰.۴$ < حداقل ۱$ → fee محاسبه می‌شود؛ انتقال به دوره بعد در لایه سرویس انجام می‌گیرد
        row = apply_period(self.cfg, "small", "daily", 0.0, None, 0.8, D1)
        self.assertEqual(row["fee"], 0.24)
        self.assertLess(row["fee"], self.cfg["min_invoice"])

    def test_loss_then_small_gain_no_leftover(self):
        r1 = apply_period(self.cfg, "small", "daily", 0.0, None, -20.0, D1)
        r2 = apply_period(self.cfg, "small", "daily", r1["carry_after"], r1["loss_since"], 20.0, D2)
        self.assertEqual(r2["taxable"], 0.0)     # کل سود صرف جبران شد
        self.assertEqual(r2["fee"], 0.0)
        self.assertEqual(r2["pct"], 20.0)        # reduced=True باقی می‌ماند (درصد کاهش‌یافته)
        self.assertEqual(r2["carry_after"], 0.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
