# -*- coding: utf-8 -*-
# ═══ 14-bot-reports ═══
# گزارش‌های پنل مدیریت داخل تلگرام: فهرست اعضا، عملکرد بازه، کارنامه سیگنال،
# سوابق عضو و خروجی CSV روز. مجوزها: فهرست اعضا = view | بقیه = owner.


MEMBERS_TEXT_PAGE = 25

def members_text(status: str = None, page: int = 1) -> str:
    page = max(1, page)
    res = members_list(status, MEMBERS_TEXT_PAGE, (page - 1) * MEMBERS_TEXT_PAGE)
    if not res["rows"]:
        return t("a_members_empty")
    lines = [t("a_members_line", uid=u["uid"], name=user_ref(u, full=True), status=VALIDATION_FA[u["validation"]],
               lot=fmt_lot(u["lot"]) if u.get("lot") else "—", pct=fmt_pct(u.get("fee_pct")))
             for u in res["rows"]]
    label = VALIDATION_FA[status] if status else t("a_members_all")
    text = t("a_members_title", label=label, count=res["total"], lines=Raw("\n".join(lines)))
    pages = -(-res["total"] // MEMBERS_TEXT_PAGE)
    if page < pages:
        text += t("a_members_foot", page=page, pages=pages, arg=status or "all", next=page + 1)
    return text

def report_text(start: str, end: str) -> str:
    r = period_report(start, end)
    if not r["days"]:
        return t("a_report_empty")
    lines = "\n".join(t("a_report_day_line", day=d["day"], net=fmt_pnl(d["net"]), fee=fmt_money(d["fees"]),
                        parts=d["parts"]) for d in r["days"])
    return t("a_report_card", start=start, end=end, days=len(r["days"]), parts=r["participations"],
             positive=fmt_pnl(r["positive"]), negative=fmt_pnl(r["negative"]), net=fmt_pnl(r["net"]),
             fees=fmt_money(r["fees"]), paid=fmt_money(r["paid"]), unpaid=fmt_money(r["unpaid"]),
             lines=Raw(lines))

def signal_report_text(sid: str) -> str:
    c = signal_scorecard(sid)
    s = c["signal"]
    return t("a_signalreport_card", sid=sid, direction=DIRECTION_FA[s["direction"]], status=SIGNAL_FA[s["status"]] + (" | " + outcome_label(s) if s.get("outcome") else ""),
             entry=fmt_price(s["entry"]), exit_price=fmt_price(s["exit_price"]) if s.get("exit_price") else "—",
             parts=c["participations"], wins=c["wins"], losses=c["losses"], flat=c["flat"],
             net=fmt_pnl(c["net"]), avg=fmt_pnl(c["avg"]))

def user_history_text(uid: int) -> str:
    h = user_history(uid)
    u = h["user"]
    return t("a_userhistory_card", uid=uid, name=user_ref(u, full=True), status=VALIDATION_FA[u["validation"]],
             parts=h["participations"], days=h["days"], net=fmt_pnl(h["net"]), invoices=h["invoices"],
             paid=fmt_money(h["paid"]), unpaid=fmt_money(h["unpaid"]), warnings=u.get("warnings", 0))


# ══════════════════════════════════════════════════════════════════════
# دکمه‌های پنل (از cb_admin صدا زده می‌شود)
# ══════════════════════════════════════════════════════════════════════
async def cb_admin_reports(update: Update, ctx: ContextTypes.DEFAULT_TYPE, uid: int, act: str):
    """گزارش‌ها و ابزارهای سیستم (فقط مالک؛ مجوز در cb_admin بررسی شده)."""
    if act == "reports":
        return await show(update, t("a_reports_hub"), kb(
            [(BTN["a_report7"], "adm:rep7"), (BTN["a_report30"], "adm:rep30")],
            [(BTN["a_export"], f"adm:csv:{trading_day()}"), (BTN["a_ledger"], "adm:ledger")],
            [(BTN["a_settings"], "adm:set"), (BTN["a_audit"], "adm:audit")],
            _nav()))
    days = 30 if act == "rep30" else 7
    start, end = recent_range(days)
    return await show(update, report_text(start, end), kb(_nav("adm:reports")))

async def send_day_csv(bot, uid: int, day: str):
    text, count = day_csv(day)
    if not count:
        return await safe_send(bot, uid, t("a_export_none", day=day))
    data = io.BytesIO(("\ufeff" + text).encode("utf-8"))      # BOM: نمایش درست فارسی در اکسل
    await bot.send_document(uid, document=data, filename=f"azadi-vip-{day}.csv",
                            caption=t("a_export_caption", day=day, count=count), parse_mode=ParseMode.HTML)


# ══════════════════════════════════════════════════════════════════════
# دستورها
# ══════════════════════════════════════════════════════════════════════
@admin_cmd("view")
async def cmd_members(update, ctx, uid):
    args = [a.lower() for a in (ctx.args or [])]
    page = int(args.pop()) if args and args[-1].isdigit() else 1
    status = args[0] if args and args[0] != "all" else None
    await safe_send(ctx.bot, uid, members_text(status, page))

@admin_cmd("*")
async def cmd_report(update, ctx, uid):
    args = ctx.args or []
    if len(args) == 1:
        raise GoldError("a_report_bad_range")
    start, end = (args[0], args[1]) if len(args) >= 2 else recent_range(7)
    await safe_send(ctx.bot, uid, report_text(start, end))

@admin_cmd("*", "/signalreport شناسه", 1)
async def cmd_signalreport(update, ctx, uid):
    await safe_send(ctx.bot, uid, signal_report_text(ctx.args[0].upper()))

@admin_cmd("*", "/userhistory شناسه", 1)
async def cmd_userhistory(update, ctx, uid):
    await safe_send(ctx.bot, uid, user_history_text(_int(ctx.args[0])))

@admin_cmd("*")
async def cmd_exportday(update, ctx, uid):
    await send_day_csv(ctx.bot, uid, ctx.args[0] if ctx.args else default_day())
