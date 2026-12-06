# -*- coding: utf-8 -*-
"""
تست‌های سیگنال بیت‌کوین (BTCUSD) کنار طلا — بدون شبکه و بدون MongoDB.
اجرا:  python test_btc_signals.py
"""
import unittest
from decimal import Decimal as D

import test_azadi_vip as T

OWNER = T.OWNER
BTC = "btc\nbuy 97000\nsl 96500\ntp 97800 98500"


class BtcBase(T.Base):
    def btc_signal(self, entry=97000, sl=96500, tps=(97800,), direction="BUY", publish=True):
        gp = self.gp
        s = gp.create_signal(OWNER, {"symbol": "BTCUSD", "direction": direction, "entry_low": D(entry),
                                     "entry_high": D(entry), "sl": D(sl), "tps": [D(x) for x in tps]})
        return gp.publish_signal(s["sid"], OWNER) if publish else s


class Engine(unittest.TestCase):
    E = T.E
    KW = dict(gold_contract=100, gold_stop_usd=10, btc_contract=1, step="0.01", lot_min="0.01", lot_max="5")

    def test_same_dollar_risk_as_gold(self):
        # لات طلا 0.02 و حد ضرر 10$ ⇒ ریسک 20$ ؛ حد ضرر 500$ در بیت‌کوین ⇒ 0.04 لات
        self.assertEqual(self.E.btc_equivalent_lot(0.02, 97000, 96500, **self.KW), D("0.04"))
        self.assertEqual(self.E.btc_equivalent_lot(0.10, 97000, 96800, **self.KW), D("0.50"))

    def test_clamped_to_min_and_max(self):
        self.assertEqual(self.E.btc_equivalent_lot(0.01, 97000, 90000, **self.KW), D("0.01"))     # حد ضرر خیلی بزرگ
        self.assertEqual(self.E.btc_equivalent_lot(1.0, 97000, 96990, **self.KW), D("5"))         # حد ضرر خیلی کوچک

    def test_symbol_words(self):
        f = self.E.symbol_from_text
        self.assertEqual([f("BTC"), f("btcusd"), f("بیت‌کوین"), f("بیت کوین")], ["BTCUSD"] * 4)
        self.assertEqual([f("xau"), f("XAUUSD"), f("طلا")], ["XAUUSD"] * 3)
        self.assertIsNone(f("buy"))


class Parser(BtcBase):
    def test_first_line_selects_symbol(self):
        gp = self.gp
        d = gp.parse_signal_text(BTC)
        self.assertEqual((d["symbol"], d["direction"], d["sl"], d["tps"]), ("BTCUSD", "BUY", D(96500), [D(97800), D(98500)]))
        self.assertEqual(gp.parse_signal_text("xau\nbuy 2650\nsl 2640\ntp 2660")["symbol"], "XAUUSD")
        self.assertNotIn("symbol", gp.parse_signal_text("buy 2650\nsl 2640\ntp 2660"))     # بدون خط نماد = طلا
        self.assertEqual(gp.parse_signal_text("btc buy 97000\nsl 96500\ntp 97800")["symbol"], "BTCUSD")
        self.assertEqual(gp.parse_signal_text("symbol: btc\nbuy 97000\nsl 96500\ntp 97800")["symbol"], "BTCUSD")

    def test_create_uses_symbol_and_prefix(self):
        gp = self.gp
        b = gp.create_signal(OWNER, gp.parse_signal_text(BTC))
        g = gp.create_signal(OWNER, gp.parse_signal_text("buy 2650\nsl 2640\ntp 2660"))
        self.assertEqual((b["symbol"], g["symbol"]), ("BTCUSD", "XAUUSD"))
        self.assertTrue(b["sid"].startswith("B") and g["sid"].startswith("G"))
        self.assertNotEqual(b["sid"], g["sid"])

    def test_forgotten_symbol_line_is_caught(self):
        gp = self.gp
        with self.assertRaises(gp.GoldError):
            gp.create_signal(OWNER, gp.parse_signal_text("buy 97000\nsl 96500\ntp 97800"))    # قیمت بیت‌کوین بدون btc
        with self.assertRaises(gp.GoldError):
            gp.create_signal(OWNER, gp.parse_signal_text("btc\nbuy 2650\nsl 2640\ntp 2660"))  # قیمت طلا با btc

    def test_revise_cannot_change_symbol(self):
        gp = self.gp
        s = self.btc_signal()
        new, _ = gp.revise_signal(s["sid"], OWNER, "xau\nsl 96400")
        self.assertEqual((new["symbol"], new["sl"], new["version"]), ("BTCUSD", 96400.0, 2))


class Participation(BtcBase):
    def test_btc_lot_is_risk_matched_to_gold_and_gold_untouched(self):
        gp = self.gp
        self.member(1, lot="0.02")
        b, g = self.btc_signal(), self.signal()
        pb = gp.participate(1, b["sid"])["participation"]
        pg = gp.participate(1, g["sid"])["participation"]
        self.assertEqual((pb["lot"], pb["contract_size"], pb["base_lot"], pb["symbol"]), (0.04, 1.0, 0.02, "BTCUSD"))
        self.assertEqual((pg["lot"], pg["contract_size"]), (0.02, 100.0))                  # طلا مثل قبل
        self.assertAlmostEqual(500 * pb["contract_size"] * pb["lot"], 0.02 * 100 * 10)     # ریسک دلاری برابر (20$)
        self.assertTrue(gp.verify_ledger()["ok"])

    def test_results_use_btc_contract(self):
        gp = self.gp
        self.member(1, lot="0.02")
        s = self.btc_signal()
        gp.participate(1, s["sid"])
        res = gp.close_signal(s["sid"], 97800, "manual", OWNER)
        self.assertEqual(res["participations"][0]["result"]["net"], 32.0)                  # 800 × 1 × 0.04
        res = None
        s2 = self.btc_signal(entry=97000, sl=96500, tps=(97800,))
        gp.participate(1, s2["sid"])
        r2 = gp.close_signal(s2["sid"], 96500, "manual", OWNER)
        self.assertEqual(r2["participations"][0]["result"]["net"], -20.0)                  # حد ضرر = ضرر یک سیگنال طلای 10$

    def test_auto_lot_off_copies_gold_lot(self):
        gp = self.gp
        self.member(1, lot="0.02")
        gp.set_setting("btc_auto_lot", "0", OWNER)
        p = gp.participate(1, self.btc_signal()["sid"])["participation"]
        self.assertEqual(p["lot"], 0.02)

    def test_settings_change_applies(self):
        gp = self.gp
        self.member(1, lot="0.02")
        gp.set_setting("btc_ref_gold_stop", "20", OWNER)
        p = gp.participate(1, self.btc_signal()["sid"])["participation"]
        self.assertEqual(p["lot"], 0.08)
        with self.assertRaises(gp.GoldError):
            gp.set_setting("btc_lot_step", "0", OWNER)

    def test_invoice_shows_members_own_lot(self):
        gp = self.gp
        self.member(1, lot="0.02")
        s = self.btc_signal()
        gp.participate(1, s["sid"])
        gp.close_signal(s["sid"], 97800, "manual", OWNER)
        plist = gp.storage.participations.find({"uid": 1, "status": "active"})
        self.assertEqual(gp.user_day_result(plist)["lot"], 0.02)


class Texts(BtcBase):
    def test_pips_use_btc_pip_size(self):
        gp = self.gp
        s = self.btc_signal()
        m = gp.metrics_of(s)
        self.assertEqual((m["risk"], m["targets"][0]["pips"]), (D("500.0"), D("800.0")))
        self.assertEqual(gp.classify_outcome(s, 96500)["outcome"], "stop_loss")

    def test_member_message_names_btc_and_dollar_risk(self):
        gp = self.gp
        self.member(1, lot="0.02")
        s = self.btc_signal()
        r = gp.participate(1, s["sid"])
        txt = gp.signal_detail_text(r["snapshot"], r["participation"])
        self.assertIn("BTCUSD", txt)
        self.assertNotIn("XAUUSD", txt)
        self.assertIn("$20.00", txt)                                                       # ریسک تا حد ضرر
        self.assertIn("0.04", txt)
        g = gp.participate(1, self.signal()["sid"])
        self.assertIn("XAUUSD", gp.signal_detail_text(g["snapshot"], g["participation"]))

    def test_every_symbol_template_renders_for_both_symbols(self):
        gp = self.gp
        s = self.btc_signal()
        self.assertIn("BTCUSD", gp.channel_text(s))
        self.assertIn("BTCUSD", gp.channel_notice_text(s))
        for kind in ("activate", "risk_free", "cancel"):
            self.assertTrue(gp.member_event_text(kind, s))
        self.assertIn("BTCUSD", gp.member_event_text("activate", s))
        self.assertIn("BTCUSD", gp.member_event_text("cancel", s))
        self.assertIn("BTCUSD", str(gp.signal_body(s)))

    def test_card_renders_for_btc(self):
        gp = self.gp
        s = self.btc_signal()
        data = gp.card_data(s, with_prices=True)
        self.assertEqual(data["symbol"], "BTCUSD")
        if gp.CARD_AVAILABLE:
            for notice in (False, True):
                png = gp.render_card(gp.card_data(s, with_prices=not notice, notice=notice))
                self.assertTrue(png.startswith(b"\x89PNG"))

    def test_price_validation_per_symbol(self):
        gp = self.gp
        b, g = self.btc_signal(publish=False), self.signal(publish=False)
        self.assertEqual(gp.set_draft_price(b["sid"], OWNER, 97250.5)["pub_price"], 97250.5)
        with self.assertRaises(gp.GoldError):
            gp.set_draft_price(b["sid"], OWNER, 120)
        with self.assertRaises(gp.GoldError):
            gp.set_draft_price(g["sid"], OWNER, 97250)


class AdminFlow(T.BotBase):
    def test_newsignal_command_with_btc_line_and_wizard(self):
        gp = self.gp
        self.cmd(gp.cmd_newsignal, OWNER, "/newsignal\n" + BTC)
        sigs = gp.storage.signals.find({"status": "draft"})
        self.assertEqual([s["symbol"] for s in sigs], ["BTCUSD"])
        self.assertIn("BTCUSD", "\n".join(self.bot.texts(OWNER)))
        # ویزارد دکمه‌ای
        self.click(OWNER, "adm:wd:SELL:BTC")
        self.say(OWNER, "97000")
        self.say(OWNER, "97500")
        self.say(OWNER, "96500 96000")
        syms = sorted(s["symbol"] for s in gp.storage.signals.find({"status": "draft"}))
        self.assertEqual(syms, ["BTCUSD", "BTCUSD"])

    def test_signal_help_mentions_btc_line(self):
        self.assertIn("btc", self.gp.t("a_signal_help", default=60))


if __name__ == "__main__":
    unittest.main(verbosity=1)
