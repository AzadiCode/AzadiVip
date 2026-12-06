# -*- coding: utf-8 -*-
# ═══ 13-bot-admin ═══
# پنل مدیریت داخل تلگرام (بخش ۱۵): صفحه‌ی اصلی (داشبورد + نشان کارهای معوق) و ۶ بخش:
# صف عضویت، درخواست‌ها و گزارش‌ها، سیگنال‌ها، روز و تسویه، اعضا، صورت‌حساب‌ها (+ گزارش‌ها و سیستم).
# هر عملیات حساس در سابقه (audit) ثبت می‌شود.
# مجوزها: owner = همه | reviewer = اعتبارسنجی، استثنا، درخواست‌ها

def admin_cmd(perm: str, usage: str = None, min_args: int = 0):
    """دکوراتور دستور ادمین: مجوز، حداقل آرگومان و تبدیل GoldError به پیام."""
    def deco(fn):
        async def wrapper(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
            if not is_private(update):
                return
            uid = update.effective_user.id
            if not can(uid, perm):
                return await safe_send(ctx.bot, uid, t("no_permission"))
            if len(ctx.args or []) < min_args:
                return await safe_send(ctx.bot, uid, t("a_usage", usage=usage))
            try:
                await fn(update, ctx, uid)
            except GoldError as e:
                await safe_send(ctx.bot, uid, e.text)
            except Exception:
                log.exception(f"خطا در دستور {fn.__name__}")
                await safe_send(ctx.bot, uid, t("err_generic"))
        wrapper.__name__ = fn.__name__
        return wrapper
    return deco

def _int(s: str) -> int:
    try:
        return int(s)
    except (TypeError, ValueError):
        raise GoldError("err_user_not_found")

def _body(update: Update) -> str:
    parts = (update.message.text or "").split(None, 1)
    return parts[1] if len(parts) > 1 else ""


def _badge(label: str, n: int) -> str:
    return f"{label} ({n})" if n else label

def _nav(parent: str = None) -> list:
    """ردیف ناوبری پایین هر صفحه: بازگشت به صفحه‌ی بالاتر + پنل اصلی."""
    row = [(BTN["a_back"], parent)] if parent else []
    row.append((BTN["a_home"], "adm:menu"))
    return row

def _back() -> InlineKeyboardMarkup:
    return kb(_nav())

def _cancel_kb() -> InlineKeyboardMarkup:
    return kb([(BTN["a_cancel"], "adm:cancel")])

def _pairs(buttons: list) -> list:
    """دکمه‌ها را دوتا‌دوتا در ردیف می‌چیند."""
    return [buttons[i:i + 2] for i in range(0, len(buttons), 2)]


# ══════════════════════════════════════════════════════════════════════
# صفحه‌ها (هر کدام متن + دکمه برمی‌گرداند)
# ══════════════════════════════════════════════════════════════════════
def panel_home(uid: int):
    """صفحه‌ی اصلی = داشبورد + دکمه‌های بخش‌ها با نشان تعداد کارهای معوق."""
    d = dashboard()
    owner = can(uid, "*")
    queue_n = len(pending_validations()) if can(uid, "validate") else 0
    cases_n = d["requests"] + d["exceptions"]
    todo = []
    if queue_n:
        todo.append(t("a_todo_queue", n=queue_n))
    if cases_n:
        todo.append(t("a_todo_cases", n=cases_n))
    inv_n = d["inv_pending"] + d["inv_overdue"]
    if owner and inv_n:
        todo.append(t("a_todo_invoices", n=inv_n, sum=fmt_money(d["inv_pending_sum"] + d["inv_overdue_sum"])))
        if d["inv_overdue"]:
            todo.append(t("a_todo_overdue", n=d["inv_overdue"], sum=fmt_money(d["inv_overdue_sum"])))
    if owner and d["unsettled_days"]:
        todo.append(t("a_todo_days", n=d["unsettled_days"]))
    text = t("a_menu", role=t("a_role_owner") if owner else t("a_role_reviewer"), day=d["day"],
             open_signals=d["open_signals"], today_parts=d["today_parts"], active=d["active"],
             todo=Raw("\n".join(todo) if todo else t("a_todo_none")))
    rows = []
    first = []
    if can(uid, "validate"):
        first.append((_badge(BTN["a_queue"], queue_n), "adm:queue"))
    if can(uid, "requests") or can(uid, "exceptions"):
        first.append((_badge(BTN["a_cases"], cases_n), "adm:cases"))
    if first:
        rows.append(first)
    if owner:
        rows.append([(BTN["a_signals"], "adm:sigs"), (BTN["a_day"], "adm:day")])
    third = [(BTN["a_members"], "adm:mem")]
    if owner:
        third.append((_badge(BTN["a_invoices"], inv_n), "adm:inv"))
    rows.append(third)
    if owner:
        rows.append([(BTN["a_referrals"], "adm:ref"), (BTN["a_broadcast"], "adm:bc")])
    last = [(BTN["a_reports"], "adm:reports")] if owner else []
    last.append((BTN["a_help"], "adm:help"))
    rows.append(last)
    return text, kb(*rows)

def day_text(day: str, with_users: bool = True) -> str:
    d = day_summary(day)
    txt = t("a_day_card", day=day, signals=d["signals"], open_signals=d["open_signals"], parts=d["participations"],
            users=len(d["users"]), positive=fmt_pnl(d["positive"]), negative=fmt_pnl(d["negative"]),
            net=fmt_pnl(d["net"]), fees=fmt_money(d["fees"]),
            book=t("a_book_closed") if d["book"] == "closed" else t("a_book_open"))
    if with_users and d["users"]:
        lines = [t("a_day_user_line", uid=user_ref(uid=u["uid"]), net=fmt_pnl(u["net"]), fee=fmt_money(u["fee"]))
                 for u in sorted(d["users"], key=lambda x: -x["net"])[:30]]
        txt += "\n\n" + "\n".join(lines)
    return txt

def user_card(u: dict) -> str:
    pc = u.get("pending_change")
    return t("a_user_card", uid=u["uid"], name=user_ref(u, full=True), status=VALIDATION_FA[u["validation"]],
             declared=fmt_money(u["declared_balance"]) if u.get("declared_balance") else "—",
             verified=fmt_money(u["verified_balance"]) if u.get("verified_balance") else "—",
             lot=fmt_lot(u["lot"]) if u.get("lot") else "—", group=group_label(u.get("fee_group")),
             pct=fmt_pct(u.get("fee_pct")), warnings=u.get("warnings", 0),
             restricted=Raw(t("a_restricted_yes", reason=u.get("restrict_reason", "")) if u.get("restricted") else t("a_word_no")),
             verified_at=fmt_dt(u.get("last_verified_at")),
             pending=Raw(t("a_pending_change_line", day=pc["effective_day"],
                          changes="، ".join(f"{k}={v}" for k, v in pc.items() if k != "effective_day"))) if pc else "—")

def panel_user(viewer: int, u: dict):
    """پرونده‌ی عضو + اقدام‌های مجاز برای نقش بیننده."""
    uid, rows = u["uid"], []
    if can(viewer, "exceptions"):
        rows.append([(BTN["a_warn"], f"adm:ua:warn:{uid}"),
                     (BTN["a_unrestrict"], f"adm:ua:unrestrict:{uid}") if u.get("restricted")
                     else (BTN["a_restrict"], f"adm:ua:restrict:{uid}")])
        rows.append([(BTN["a_unsuspend"], f"adm:ua:unsuspend:{uid}") if u["validation"] == "suspended"
                     else (BTN["a_suspend"], f"adm:ua:suspend:{uid}")])
    extra = []
    if can(viewer, "validate") and u["validation"] in ("pending", "resubmit"):
        extra.append((BTN["a_video"], f"adm:vid:{uid}"))
    if can(viewer, "*"):
        extra.append((BTN["a_history"], f"adm:uh:{uid}"))
        extra.append((BTN["a_user_parts"], f"adm:up:{uid}"))
    if extra:
        rows.append(extra)
    rows.append(_nav("adm:mem"))
    return user_card(u), kb(*rows)

def signal_body(s: dict) -> Raw:
    """بدنه‌ی کارت سیگنال برای ادمین: سطوح با پیپ، ریسک به ریوارد، مهلت دریافت و وضعیت عکس."""
    if s["status"] == "draft":
        valid = t("a_valid_draft", minutes=s["valid_min"])
    else:
        valid = t("a_valid_live", until=fmt_dt(s["valid_until"]))
    image = t("a_image_none") if not s.get("image_file_id") else \
        t("a_image_public" if s.get("image_public", True) else "a_image_private")
    return Raw(t("a_signal_body", symbol=sym_of(s), direction=DIRECTION_FA[s["direction"]], levels=levels_block(s),
                 rr=fmt_rr(metrics_of(s)["rr_last"]), valid=valid, image=image, notes=_notes_block(s)))

def draft_rows(s: dict) -> list:
    """دکمه‌های پیش‌نویس: عکس، مهلت، توضیح، انتشار. فقط همین‌جا لازم است؛ بقیه‌ی کارها خودکار است."""
    sid = s["sid"]
    rows = []
    if s.get("image_file_id"):
        rows.append([(BTN["a_img_change"], f"adm:sgi:{sid}"), (BTN["a_img_remove"], f"adm:sgir:{sid}")])
        rows.append([(BTN["a_img_pub_on"] if s.get("image_public", True) else BTN["a_img_pub_off"], f"adm:sgt:{sid}"),
                     (BTN["a_preview"], f"adm:pv:{sid}")])
    else:
        rows.append([(BTN["a_img_add"], f"adm:sgi:{sid}")])
    rows.append([(BTN["a_set_valid"].format(minutes=s["valid_min"]), f"adm:sgv:{sid}"), (BTN["a_set_note"], f"adm:sgn:{sid}")])
    rows.append([(BTN["a_price_edit"], f"adm:sgpr:{sid}"), (BTN["a_price_refresh"], f"adm:sgpf:{sid}")])
    rows.append([(BTN["a_publish"], f"adm:pub:{sid}"), (BTN["a_discard"], f"adm:drop:{sid}")])
    return rows

def draft_card(s: dict):
    return t("a_signal_draft", sid=s["sid"], body=Raw(str(signal_body(s)) + str(admin_price_line(s)))), kb(*draft_rows(s), _nav("adm:sigs"))

async def send_draft_card(bot: Bot, uid: int, s: dict):
    """پیش‌نمایش پیش‌نویس (با عکس، اگر دارد) همراه دکمه‌های ویرایش و انتشار."""
    await refresh_price(s["sid"])                                  # قیمت لحظه‌ای را همین الان می‌گیرد و نشان می‌دهد
    text, markup = draft_card(need_signal(s["sid"]))
    await send_card(bot, uid, text, markup, photo=s.get("image_file_id"))

async def refresh_draft(update: Update, bot: Bot, uid: int, s: dict):
    """کارت پیش‌نویس را سر جایش به‌روز می‌کند؛ اگر نوع پیام (عکس‌دار/بی‌عکس) فرق کرد کارت تازه می‌فرستد."""
    s = need_signal(s["sid"])
    text, markup = draft_card(s)
    q, msg = update.callback_query, getattr(update.callback_query, "message", None)
    if msg is not None:
        has_photo = bool(getattr(msg, "photo", None))
        try:
            if has_photo and s.get("image_file_id"):
                await q.edit_message_caption(caption=text, parse_mode=ParseMode.HTML, reply_markup=markup)
                return
            if not has_photo and not s.get("image_file_id"):
                await q.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=markup)
                return
        except BadRequest as e:
            if "not modified" in str(e).lower():
                return
        except TelegramError:
            pass
        try:
            await msg.delete()
        except TelegramError:
            pass
    await send_card(bot, uid, text, markup, photo=s.get("image_file_id"))

def participants_text(sid: str) -> str:
    """مشارکت‌کنندگان سیگنال؛ مشارکت‌های باطل‌شده (سیگنال لغوشده) هم با برچسب «باطل» نشان داده می‌شوند."""
    parts = participations_of_signal(sid, include_void=True)
    def res(x):
        if x["status"] != "active":
            return t("a_uday_void")
        return fmt_pnl(x["result"]["net"]) if x.get("result") else t("archive_open")
    lines = [t("a_participants_line", uid=user_ref(uid=x["uid"]), lot=fmt_lot(x["lot"]), pct=fmt_pct(x["fee_pct"]),
               result=res(x)) for x in parts[:60]]
    return t("a_participants_title", sid=sid, count=len(parts), lines=Raw("\n".join(lines) or "—"))

def panel_signal(sid: str):
    s = need_signal(sid)
    if s["status"] == "draft":
        return draft_card(s)
    count = storage.participations.count({"signal_id": sid, "status": "active"})
    voided = storage.participations.count({"signal_id": sid, "status": "void"})
    book_closed = bool(s.get("day")) and _book_closed(s["day"])
    extra = t("a_signal_void_line", void=voided) if voided else ""
    extra += t("a_signal_exit_line", price=fmt_price(s["exit_price"])) if s.get("exit_price") else ""
    if s.get("outcome"):
        extra += t("a_signal_outcome_line", outcome=outcome_label(s))
        if s.get("exit_pips") is not None:
            extra += f"  |  {fmt_pips(s['exit_pips'], signed=True)} پیپ  |  {_fmt_r(s.get('exit_rr'))}"
    if s.get("events"):
        lines = [t("a_signal_event_line", at=fmt_dt(e["at"]), label=EVENT_FA.get(e["kind"], e["kind"]),
                   price=Raw(t("a_ev_price", price=fmt_price(e["price"])) if e.get("price") else ""),
                   note=Raw(t("a_ev_note", note=e["note"]) if e.get("note") else "")) for e in s["events"][-8:]]
        extra += t("a_signal_events_title", lines=Raw("\n".join(lines)))
    if s["status"] in ("published", "closed") and book_closed:
        extra += t("a_signal_day_closed_line")
    text = t("a_signal_detail", sid=sid, version=_version_tag(s), status=SIGNAL_FA[s["status"]],
             body=signal_body(s), count=count, extra=Raw(extra))
    rows = []
    if s["status"] == "published":
        step = []
        if not s.get("activated_at"):
            step.append((BTN["a_activate"], f"adm:sga:{sid}"))
        if not s.get("risk_free_at"):
            step.append((BTN["a_riskfree"], f"adm:sgf:{sid}"))
        if step:
            rows.append(step)
        rows.append([(BTN["a_close_sig"], f"adm:sgc:{sid}")])
        rows.append([(BTN["a_parts"], f"adm:sgp:{sid}"),
                     (BTN["a_cancel_sig"] if s.get("activated_at") else BTN["a_cancel_limit"], f"adm:sgx:{sid}")])
    elif s["status"] == "closed":
        rows.append([(BTN["a_sig_report"], f"adm:sgr:{sid}"), (BTN["a_parts"], f"adm:sgp:{sid}")])
        if not book_closed:
            rows.append([(BTN["a_correct_sig"], f"adm:sgk:{sid}"), (BTN["a_cancel_sig"], f"adm:sgx:{sid}")])
    elif s["status"] == "cancelled" and voided:
        rows.append([(BTN["a_parts"], f"adm:sgp:{sid}")])
    rows.append(_nav("adm:sigs"))
    return text, kb(*rows)

def panel_day(day: str):
    d = day_summary(day)
    open_n = storage.signals.count({"day": day, "status": "published"})
    book_closed = d["book"] == "closed"
    text = day_text(day)
    rows = []
    if book_closed:
        text += t("a_day_hint_closed")
    elif open_n:
        text += t("a_day_hint_open", count=open_n)
        rows.append([(BTN["a_close_day"], f"adm:dc:{day}")])
    elif d["participations"]:
        text += t("a_day_hint_ready")
        rows.append([(BTN["a_settle"], f"adm:ds:{day}")])
    if d["participations"]:
        rows.append([(BTN["a_export"], f"adm:csv:{day}"), (BTN["a_day_users"], f"adm:du:{day}")])
    for s_ in signals_of_day(day)[:10]:                          # مدیریت تک‌تک سیگنال‌های همین روز
        rows.append([(t("a_signal_btn", sid=s_["sid"], direction=DIRECTION_FA[s_["direction"]],
                        status=SIGNAL_FA[s_["status"]]).replace("&amp;", "&"), f"adm:sg:{s_['sid']}")])
    others = [x for x in pending_days() if x != day][:3]
    if others:
        rows.append([(x, f"adm:day:{x}") for x in others])
    rows.append(_nav())
    return text, kb(*rows)

def _request_card_text(r: dict, u: dict) -> str:
    is_lot = r["type"] == "lot"
    return t("a_request_card", kind=REQ_FA[r["type"]], name=user_ref(u, full=True), uid=u["uid"],
             value=fmt_lot(r["value"]) if is_lot else fmt_money(r["value"]),
             current=(fmt_lot(r["current"]) if is_lot else fmt_money(r["current"])) if r["current"] else "—")

def panel_cases(uid: int):
    reqs = pending_requests() if can(uid, "requests") else []
    excs = open_exceptions() if can(uid, "exceptions") else []
    if not reqs and not excs:
        return t("a_cases_empty"), _back()
    buttons = []
    for r in reqs[:10]:
        u = get_user(r["uid"])
        buttons.append([(t("a_case_req_btn", kind=REQ_FA[r["type"]], name=user_label(u)).replace("&amp;", "&"),
                         f"adm:cs:rq:{r['rid']}")])
    for e in excs[:10]:
        u = get_user(e["uid"])
        buttons.append([(t("a_case_exc_btn", kind=EXC_KIND_FA[e["kind"]], name=user_label(u)).replace("&amp;", "&"),
                         f"adm:cs:ex:{e['eid']}")])
    return t("a_cases_pick", count=len(reqs) + len(excs)), kb(*buttons, _nav())

MEMBERS_PAGE_SIZE = 10

def find_user_by_text(text: str) -> dict:
    """جستجوی عضو با شناسه‌ی عددی، @یوزرنیم یا لینک t.me/یوزرنیم."""
    q = (text or "").strip()
    if q.lstrip("-").isdigit():
        return need_user(int(q))
    q = re.sub(r"^(?:https?://)?(?:t\.me/|telegram\.me/)", "", q).lstrip("@").strip().lower()
    if not q:
        raise GoldError("err_user_not_found")
    for u in storage.users.find({}):
        if (u.get("username") or "").lower() == q:
            return u
    raise GoldError("err_user_not_found")

def panel_members(status: str = None, page: int = 1, newest_first: bool = True):
    """status=None → صفحه‌ی انتخاب وضعیت؛ وگرنه فهرست صفحه‌بندی‌شده‌ی اعضای همان وضعیت (all = همه).
    همه‌ی اعضا با دکمه‌های صفحه قبل/بعد در دسترس‌اند و ترتیب (جدید/قدیم) قابل تغییر است."""
    if status is None:
        d = dashboard()
        text = t("a_members_menu", active=d["active"], pending=d["pending"], resubmit=d["resubmit"],
                 suspended=d["suspended"], rejected=d["rejected"])
        chips = [(BTN[f"a_m_{k}"], f"adm:mem:{k}") for k in ("approved", "pending", "resubmit", "suspended", "rejected")]
        return text, kb(*_pairs(chips), [(BTN["a_m_all"], "adm:mem:all"), (BTN["a_find"], "adm:find")], _nav())
    flt = None if status == "all" else status
    size, page = MEMBERS_PAGE_SIZE, max(1, page)
    res = members_list(flt, size, (page - 1) * size, newest_first)
    pages = max(1, -(-res["total"] // size))
    if page > pages:
        page = pages
        res = members_list(flt, size, (page - 1) * size, newest_first)
    if not res["rows"]:
        return t("a_members_empty"), kb(_nav("adm:mem"))
    label = VALIDATION_FA[flt] if flt else t("a_members_all")
    first = (page - 1) * size + 1
    lines = "\n".join(t("a_members_row", n=first + i, who=user_ref(u, full=True), status=VALIDATION_FA[u["validation"]], uid=u["uid"])
                      for i, u in enumerate(res["rows"]))
    more = t("a_members_page", page=page, pages=pages, first=first, last=first + len(res["rows"]) - 1,
             total=res["total"], order=t("a_order_new" if newest_first else "a_order_old"), rows=Raw(lines))
    o = "n" if newest_first else "o"
    rows = [[(t("a_member_btn", name=user_label(u), status=VALIDATION_FA[u["validation"]]).replace("&amp;", "&"),
              f"adm:u:{u['uid']}")] for u in res["rows"]]
    nav = []
    if page > 1:
        nav.append((BTN["a_page_prev"], f"adm:mem:{status}:{page - 1}:{o}"))
    if page < pages:
        nav.append((BTN["a_page_next"], f"adm:mem:{status}:{page + 1}:{o}"))
    if nav:
        rows.append(nav)
    rows.append([(BTN["a_sort_old"] if newest_first else BTN["a_sort_new"],
                  f"adm:mem:{status}:1:{'o' if newest_first else 'n'}")])
    return t("a_members_pick", label=label, count=res["total"], more=Raw(more)), kb(*rows, _nav("adm:mem"))

USER_DAYS_PAGE = 8
DAY_USERS_PAGE = 10

def _pager(prefix: str, page: int, pages: int) -> list:
    nav = []
    if page > 1:
        nav.append((BTN["a_page_prev"], f"{prefix}:{page - 1}"))
    if page < pages:
        nav.append((BTN["a_page_next"], f"{prefix}:{page + 1}"))
    return nav

def panel_user_parts(uid: int, page: int = 1):
    """روزهای مشارکت یک عضو؛ هر روز → سیگنال‌ها و نتیجه‌ی همان روز."""
    u = need_user(uid)
    size, page = USER_DAYS_PAGE, max(1, page)
    res = user_days(uid, (page - 1) * size, size)
    pages = max(1, -(-res["total"] // size))
    if page > pages:
        page = pages
        res = user_days(uid, (page - 1) * size, size)
    if not res["rows"]:
        return t("a_uparts_empty"), kb(_nav(f"adm:u:{uid}"))
    more = t("a_uparts_page", page=page, pages=pages) if pages > 1 else ""
    rows = [[(t("a_uparts_btn", day=r["day"], count=r["count"], net=fmt_pnl(r["net"]), fee=fmt_money(r["fee"])).replace("&amp;", "&"),
              f"adm:ud:{uid}:{r['day']}")] for r in res["rows"]]
    nav = _pager(f"adm:up:{uid}", page, pages)
    if nav:
        rows.append(nav)
    rows.append(_nav(f"adm:u:{uid}"))
    return t("a_uparts_title", who=user_ref(u, full=True), total=res["total"], more=Raw(more)), kb(*rows)

def _part_result_text(p: dict, sig) -> str:
    if p["status"] != "active":
        return t("a_uday_void")
    if not p.get("result"):
        return t("a_uday_open")
    label = outcome_label(sig) if sig and sig.get("outcome") else ""
    return fmt_pnl(p["result"]["net"]) + (f"  ({label})" if label else "")

def panel_user_day(uid: int, day: str):
    """سیگنال‌های یک روز برای یک عضو: جهت، لات، نتیجه‌ی هرکدام + جمع‌بندی روز و وضعیت صورت‌حساب."""
    if not is_valid_day(day):
        raise GoldError("a_bad_day")
    u = need_user(uid)
    d = user_day_detail(uid, day)
    back = kb([(BTN["a_day_users"], f"adm:du:{day}")], _nav(f"adm:up:{uid}"))
    if not d["items"]:
        return t("a_uparts_empty"), back
    lines = []
    for i, it in enumerate(d["items"], 1):
        p, sig = it["p"], it["signal"]
        lines.append(t("a_uday_line", n=i, sid=p["signal_id"], direction=DIRECTION_FA.get(p.get("direction"), "—"),
                       lot=fmt_lot(p["lot"]), result=Raw(_part_result_text(p, sig))))
    sm = d["summary"]
    if sm:
        inv = d["invoice"]
        inv_txt = f"{inv['invoice_id']}  |  {INVOICE_FA[inv['status']]}  |  {fmt_money(inv['amount'])}" if inv else t("a_uday_no_invoice")
        summary = t("a_uday_summary", count=sm["count"], positive=fmt_pnl(sm["positive"]), negative=fmt_pnl(sm["negative"]),
                    net=fmt_pnl(sm["net"]), pct=fmt_pct(sm["pct"]), fee=fmt_money(sm["fee"]), invoice=Raw(inv_txt))
        if sm["pending"]:
            summary += t("a_uday_pending", count=sm["pending"])
    else:
        summary = t("a_uday_no_active")
    return t("a_uday_card", who=user_ref(u, full=True), day=day, lines=Raw("\n".join(lines)), summary=Raw(summary)), back

def panel_day_users(day: str, page: int = 1):
    """همه‌ی کاربران یک روز با لینک/یوزرنیم؛ هر کدام → سیگنال‌ها و نتیجه‌شان در همان روز."""
    if not is_valid_day(day):
        raise GoldError("a_bad_day")
    size, page = DAY_USERS_PAGE, max(1, page)
    res = day_users(day, (page - 1) * size, size)
    pages = max(1, -(-res["total"] // size))
    if page > pages:
        page = pages
        res = day_users(day, (page - 1) * size, size)
    if not res["rows"]:
        return t("a_uparts_empty"), kb(_nav(f"adm:day:{day}"))
    first = (page - 1) * size + 1
    lines, rows = [], []
    for i, r in enumerate(res["rows"]):
        u = get_user(r["uid"])
        lines.append(t("a_dayusers_row", n=first + i, who=user_ref(u, uid=r["uid"], full=True), count=r["count"],
                       net=fmt_pnl(r["net"]), fee=fmt_money(r["fee"])))
        rows.append([(user_label(u or {"uid": r["uid"]}).replace("&amp;", "&"), f"adm:ud:{r['uid']}:{day}")])
    more = "\n\n" + "\n".join(lines) + (t("a_uparts_page", page=page, pages=pages) if pages > 1 else "")
    nav = _pager(f"adm:du:{day}", page, pages)
    if nav:
        rows.append(nav)
    rows.append(_nav(f"adm:day:{day}"))
    return t("a_dayusers_title", day=day, total=res["total"], more=Raw(more)), kb(*rows)

def panel_invoices():
    invs = open_invoices()
    if not invs:
        return t("a_invoices_empty"), _back()
    lines = [t("a_invoice_line", invoice_id=i["invoice_id"], uid=user_ref(uid=i["uid"]), amount=fmt_money(i["amount"]),
               status=INVOICE_FA[i["status"]], claim=t("a_claim_mark") if i.get("claimed_at") else "")
             for i in invs[:30]]
    rows = [[(t("a_paid_btn", invoice_id=i["invoice_id"], amount=fmt_money(i["amount"])).replace("&amp;", "&"),
              f"adm:paid:{i['invoice_id']}")] for i in invs[:10]]
    return t("a_invoices_pick", count=len(invs), lines=Raw("\n".join(lines))), kb(*rows, _nav())

def _setting_groups() -> list:
    """گروه‌های تنظیمات؛ کلیدی که در گروهی نیامده باشد در «سایر» می‌آید تا هیچ تنظیمی گم نشود."""
    groups = [(gid, title, hint, [k for k in keys if k in SETTINGS_SCHEMA]) for gid, title, hint, keys in SETTINGS_GROUPS]
    used = {k for g in groups for k in g[3]}
    rest = [k for k in SETTINGS_SCHEMA if k not in used]
    if rest:
        groups.append(("other", "سایر", "", rest))
    return groups

def _setting_value(v) -> str:
    if v is None or v == "":
        return t("a_empty_value")
    if isinstance(v, bool):
        return t("a_word_yes") if v else t("a_word_no")
    return str(v)

def settings_chunks(only: str = None, limit: int = 3000) -> list:
    """متن تنظیمات به چند پیام (هر کدام زیر سقف تلگرام)، گروه‌بندی‌شده؛ only = شناسه‌ی یک گروه."""
    s = cfg()
    blocks = []
    for gid, title, hint, keys in _setting_groups():
        if only and gid != only:
            continue
        lines = "\n\n".join(t("a_settings_line", key=k, value=_setting_value(t("a_start_photo_set") if k in ("welcome_photo", "referral_photo") and s[k] else s[k]), desc=SETTINGS_SCHEMA[k][2]) for k in keys)
        blocks.append(t("a_settings_group", title=title, hint=hint, lines=Raw(lines)))
    chunks, cur = [], ""
    for b in blocks:
        if cur and len(cur) + len(b) + 2 > limit:
            chunks.append(cur)
            cur = b
        else:
            cur = f"{cur}\n\n{b}" if cur else b
    if cur:
        chunks.append(cur)
    return [t("a_settings_title" if i == 0 else "a_settings_more", lines=Raw(c)) for i, c in enumerate(chunks)]

def settings_text() -> str:
    return "\n\n".join(settings_chunks())

def settings_overview() -> str:
    rows = "\n".join(t("a_settings_group_line", gid=gid, title=title, count=len(keys)) for gid, title, _h, keys in _setting_groups())
    return t("a_settings_overview", groups=Raw(rows))

def ledger_text() -> str:
    r = verify_ledger()
    return t("a_ledger_ok", count=r["count"]) if r["ok"] else t("a_ledger_broken", seq=r["broken_at"], count=r["count"])

def audit_text(n: int = 15) -> str:
    rows = [t("a_audit_line", at=fmt_dt(a["at"]), actor=a["actor"], action=a["action"], target=a["target"])
            for a in recent_audit(n)]
    return "\n".join(rows) or "—"


# ══════════════════════════════════════════════════════════════════════
# ارسال همگانی (فقط مالک): همه‌ی کاربران ربات یا فقط اعضای فعال (عضویت تأییدشده)
# ══════════════════════════════════════════════════════════════════════
BROADCAST_MAX_CHARS = 3500          # سقف تلگرام ۴۰۹۶ است؛ باقی برای تگ‌های قالب‌بندی
BROADCAST_DELAY = 0.05              # فاصله‌ی بین ارسال‌ها (≈۲۰ پیام در ثانیه، زیر سقف تلگرام)
BROADCAST_INLINE = False            # فقط برای تست: ارسال در همان لحظه، نه پس‌زمینه
_BROADCAST = {"running": False}
_BG_TASKS = set()

def broadcast_audience(aud: str) -> list:
    """شناسه‌ی گیرنده‌ها. all = همه‌ی کاربران ربات | active = عضویت تأییدشده (همان «اعضای فعال» داشبورد)."""
    flt = {"validation": "approved"} if aud == "active" else {}
    return sorted({u["uid"] for u in storage.users.find(flt) if isinstance(u.get("uid"), int)})

def _bc_label(aud: str) -> str:
    return t("a_bc_aud_active" if aud == "active" else "a_bc_aud_all")

def panel_broadcast():
    text = t("a_bc_menu", all=len(broadcast_audience("all")), active=len(broadcast_audience("active")))
    return text, kb([(BTN["a_bc_all"], "adm:bc:all"), (BTN["a_bc_active"], "adm:bc:active")], _nav())

def _bc_html(msg, plain: str, caption: bool = False) -> str:
    """متن پیام با قالب‌بندی اصلی تلگرام (بولد، لینک و ...)؛ اگر نبود، متن ساده‌ی ایمن‌شده."""
    rich = getattr(msg, "caption_html" if caption else "text_html", None)
    return rich if isinstance(rich, str) and rich else _html.escape(plain or "")

async def _bc_preview(bot: Bot, uid: int, aud: str, body: str, photo: Optional[str] = None):
    """پیش‌نمایش عینِ پیام + دکمه‌ی تأیید؛ تا تأیید، چیزی برای کسی ارسال نمی‌شود."""
    uids = broadcast_audience(aud)
    if not uids:
        return await safe_send(bot, uid, t("a_bc_empty"), kb(_nav("adm:bc")))
    set_awaiting(uid, {"type": "a_bcast_confirm", "aud": aud, "text": body, "photo": photo})
    await safe_send(bot, uid, t("a_bc_preview_head", audience=_bc_label(aud), count=len(uids)))
    await send_card(bot, uid, body, kb([(BTN["a_bc_run"].format(n=len(uids)), "adm:bcs")], [(BTN["a_cancel"], "adm:cancel")]), photo)

async def handle_broadcast_photo(update: Update, ctx: ContextTypes.DEFAULT_TYPE, u: dict, aw: dict):
    """عکسِ ارسال همگانی (کپشن = متن پیام)."""
    uid, m = u["uid"], update.message
    if not can(uid, "*"):
        return
    if not getattr(m, "photo", None):
        set_awaiting(uid, aw)
        return await safe_send(ctx.bot, uid, t("a_bc_need_content"), _cancel_kb())
    body = _bc_html(m, getattr(m, "caption", "") or "", caption=True)
    if len(body) > BROADCAST_MAX_CHARS:
        set_awaiting(uid, aw)
        return await safe_send(ctx.bot, uid, t("a_bc_too_long", limit=BROADCAST_MAX_CHARS), _cancel_kb())
    await _bc_preview(ctx.bot, uid, aw["aud"], body, m.photo[-1].file_id)

async def run_broadcast(bot: Bot, admin_uid: int, aud: str, uids: list, body: str, photo: Optional[str]):
    """ارسال به همه‌ی گیرنده‌ها؛ خطای یک نفر (بلاک‌کرده و ...) بقیه را متوقف نمی‌کند."""
    ok = bad = 0
    try:
        for uid in uids:
            try:
                m = await send_card(bot, uid, body, None, photo)
            except Exception:
                log.exception(f"ارسال همگانی به {uid}")
                m = None
            ok, bad = (ok + 1, bad) if m else (ok, bad + 1)
            if BROADCAST_DELAY:
                await asyncio.sleep(BROADCAST_DELAY)
    finally:
        _BROADCAST["running"] = False
        audit(admin_uid, "broadcast.send", aud, {"total": len(uids), "ok": ok, "bad": bad})
    await safe_send(bot, admin_uid, t("a_bc_done", audience=_bc_label(aud), ok=ok, bad=bad, total=len(uids)), kb(_nav()))

async def _start_broadcast(bot: Bot, admin_uid: int, aud: str, body: str, photo: Optional[str]) -> int:
    uids = broadcast_audience(aud)
    _BROADCAST["running"] = True
    coro = run_broadcast(bot, admin_uid, aud, uids, body, photo)
    if BROADCAST_INLINE:
        await coro
    else:                                   # در پس‌زمینه تا ربات برای بقیه‌ی کاربرها بی‌پاسخ نماند
        task = asyncio.create_task(coro, name="broadcast")
        _BG_TASKS.add(task)
        task.add_done_callback(_BG_TASKS.discard)
    return len(uids)


# ══════════════════════════════════════════════════════════════════════
# دکمه‌های پنل
# ══════════════════════════════════════════════════════════════════════
# مجوز لازم هر عمل؛ هر چیزی که اینجا نباشد فقط برای مالک است. None = بدون شرط (فقط عضو کادر بودن).
_ADM_PERM = {
    "menu": None, "dash": None, "cancel": None, "help": None, "cmds": None,
    "queue": "validate", "rev": "validate", "vid": "validate", "ap": "validate", "rj": "validate", "rc": "validate",
    "rq": "requests", "ex": "exceptions",
    "mem": "view", "u": "view", "find": "view",
    "ua": "exceptions",
}

async def cb_admin(update: Update, ctx: ContextTypes.DEFAULT_TYPE, data: str):
    uid = update.effective_user.id
    if not role_of(uid):
        return await safe_send(ctx.bot, uid, t("no_permission"))
    bot = ctx.bot
    p = data.split(":")
    act = p[0]

    if act == "cases":
        allowed = can(uid, "requests") or can(uid, "exceptions")
    else:
        need = _ADM_PERM.get(act, "*")
        allowed = need is None or can(uid, need)
    if act == "cs":
        allowed = can(uid, "requests" if p[1] == "rq" else "exceptions")
    if not allowed:
        return await safe_send(bot, uid, t("no_permission"))

    # ── صفحه‌ی اصلی و راهنما ──
    if act in ("menu", "dash"):
        return await show(update, *panel_home(uid))
    if act == "cancel":
        set_awaiting(uid, None)
        return await show(update, *panel_home(uid))
    if act == "help":
        rows = [[(BTN["a_cmds"], "adm:cmds")], [(BTN["a_cardhelp"], "adm:cardhelp")]] if can(uid, "*") else []
        return await show(update, t("a_help"), kb(*rows, _nav()))
    if act == "cmds":
        return await show(update, t("a_commands"), kb(_nav("adm:help")))
    if act == "cardhelp":
        return await show(update, t("a_card_help"), kb(_nav("adm:help")))

    # ── صف اعتبارسنجی ──
    if act == "queue":
        q = pending_validations()
        if not q:
            return await show(update, t("a_queue_empty"), _back())
        rows = []
        for v in q[:15]:
            u = get_user(v["uid"])
            kind = t("a_kind_recheck") if v["kind"] == "recheck" else t("a_kind_initial")
            rows.append([(t("a_queue_item", name=user_label(u), kind=kind).replace("&amp;", "&"), f"adm:rev:{u['uid']}")])
        return await show(update, t("a_queue_title", count=len(q)), kb(*rows, _nav()))
    if act == "rev":
        u = need_user(_int(p[1]))
        v = latest_validation(u["uid"], "submitted")
        grp = fee_group(u["declared_balance"], cfg(), u.get("lot")) if u.get("declared_balance") else {"key": "low", "pct": None}
        text = t("a_new_submission", name=user_ref(u, full=True), uid=u["uid"], balance=fmt_money(u["declared_balance"] or 0),
                 group=group_label(grp["key"]), pct=fmt_pct(grp["pct"]), lot=fmt_lot(u["lot"] or 0),
                 consent=u.get("consent_version") or "—")
        return await send_review_card(bot, uid, text, v, review_kb(u["uid"]))
    if act == "vid":
        u = need_user(_int(p[1]))
        return await send_review_card(bot, uid, user_card(u), latest_validation(u["uid"], "submitted"), review_kb(u["uid"]))

    # ── تصمیم‌های اعتبارسنجی ──
    if act in ("ap", "rj", "rc"):
        target = _int(p[1])
        if act == "ap":
            u = approve_user(target, uid)
            await send_panel(bot, target, get_user(target), intro=t("approved"))
            return await safe_send(bot, uid, t("a_approved_ok", uid=user_ref(uid=target), group=group_label(u["fee_group"]),
                                               pct=fmt_pct(u["fee_pct"]), lot=fmt_lot(u["lot"])), kb(_nav("adm:queue")))
        if act == "rj":
            set_awaiting(uid, {"type": "a_reject", "uid": target})
            return await safe_send(bot, uid, t("a_ask_reason_reject", uid=user_ref(uid=target)), _cancel_kb())
        set_awaiting(uid, {"type": "a_recheck", "uid": target})
        return await safe_send(bot, uid, t("a_ask_reason_recheck", uid=user_ref(uid=target), hours=cfg()["resubmit_hours"]), _cancel_kb())

    # ── درخواست‌ها و گزارش‌های مشکل ──
    if act == "cases":
        return await show(update, *panel_cases(uid))
    if act == "cs":
        if p[1] == "rq":
            r = storage.requests.get({"rid": p[2]})
            if not r or r.get("status") != "pending":
                raise GoldError("err_request_unknown")
            return await safe_send(bot, uid, _request_card_text(r, get_user(r["uid"])),
                                   kb([(BTN["a_yes"], f"adm:rq:y:{r['rid']}"), (BTN["a_no"], f"adm:rq:n:{r['rid']}")]))
        e = storage.exceptions.get({"eid": p[2]})
        if not e or e.get("status") not in ("open", "evidence_requested"):
            raise GoldError("err_exception_unknown")
        return await safe_send(bot, uid, exception_card(e, get_user(e["uid"])), exception_kb(e["eid"]))
    if act == "rq":
        ok = p[1] == "y"
        r, eff = decide_request(p[2], uid, ok, "" if ok else "—")
        key = "request_approved_dm" if ok else "request_rejected_dm"
        await safe_send(bot, r["uid"], t(key, kind=REQ_FA[r["type"]], day=eff or "—", note=t("request_note_default")))
        return await safe_send(bot, uid, t("a_request_done", rid=r["rid"], result=t("a_request_result_ok") if ok else t("a_request_result_no")),
                               kb(_nav("adm:cases")))
    if act == "ex":
        set_awaiting(uid, {"type": "a_exc", "eid": p[2], "action": p[1]})
        return await safe_send(bot, uid, t("a_ask_note_exc", eid=p[2]), _cancel_kb())

    # ── اعضا ──
    if act == "mem":
        page = _int(p[2]) if len(p) > 2 and p[2].isdigit() else 1
        return await show(update, *panel_members(p[1] if len(p) > 1 else None, page, not (len(p) > 3 and p[3] == "o")))
    if act == "u":
        return await show(update, *panel_user(uid, need_user(_int(p[1]))))
    if act == "find":
        set_awaiting(uid, {"type": "a_find"})
        return await safe_send(bot, uid, t("a_ask_find"), _cancel_kb())
    if act == "uh":
        return await show(update, user_history_text(_int(p[1])), kb(_nav(f"adm:u:{p[1]}")))
    if act == "up":
        return await show(update, *panel_user_parts(_int(p[1]), _int(p[2]) if len(p) > 2 else 1))
    if act == "ud":
        return await show(update, *panel_user_day(_int(p[1]), p[2]))
    if act == "du":
        return await show(update, *panel_day_users(p[1], _int(p[2]) if len(p) > 2 else 1))
    if act == "ua":
        action, target = p[1], _int(p[2])
        if action in ("warn", "restrict", "suspend"):
            set_awaiting(uid, {"type": "a_user_act", "uid": target, "action": action})
            return await safe_send(bot, uid, t("a_ask_user_reason", uid=user_ref(uid=target), action=BTN[f"a_{action}"]), _cancel_kb())
        if action == "unrestrict":
            restrict_user(target, uid, False)
            await safe_send(bot, target, t("unrestrict_notice"))
        elif action == "unsuspend":
            unsuspend_user(target, uid)
            await safe_send(bot, target, t("unsuspended_notice"))
        return await show(update, *panel_user(uid, need_user(target)))

    # ── عملیات مالک: سیگنال‌ها ──
    if act == "sigs":
        today = trading_day()
        # پیش‌نویس‌ها، سیگنال‌های باز روزهای قبل (هنوز بسته‌نشده)، و سیگنال‌های امروز
        old_open = storage.signals.find({"status": "published", "day": {"$ne": today}}, sort=("published_at", 1))
        sigs = draft_signals() + old_open + signals_of_day(today)
        rows = [[(t("a_signal_btn", sid=s["sid"], direction=DIRECTION_FA[s["direction"]],
                    status=SIGNAL_FA[s["status"]]).replace("&amp;", "&"), f"adm:sg:{s['sid']}")] for s in sigs[:15]]
        rows.insert(0, [(BTN["a_new_signal"], "adm:newsig")])
        text = t("a_signals_title", day=trading_day(), count=len(sigs)) if sigs else t("a_signals_none")
        return await show(update, text, kb(*rows, _nav()))
    if act == "newsig":                                              # ساخت مرحله‌ای با دکمه
        set_awaiting(uid, None)
        return await show(update, t("a_wiz_dir"), kb([(BTN["a_buy"], "adm:wd:BUY"), (BTN["a_sell"], "adm:wd:SELL")],
                                                     [(BTN["a_buy_btc"], "adm:wd:BUY:BTC"), (BTN["a_sell_btc"], "adm:wd:SELL:BTC")],
                                                     [(BTN["a_quick"], "adm:quick")], _nav("adm:sigs")))
    if act == "quick":
        return await show(update, t("a_signal_help", default=cfg()["signal_valid_min"]), kb(_nav("adm:newsig")))
    if act == "wd" and p[1] in ("BUY", "SELL"):
        wsym = "BTCUSD" if len(p) > 2 and p[2] == "BTC" else "XAUUSD"
        set_awaiting(uid, {"type": "a_wiz", "step": "entry", "dir": p[1], "sym": wsym})
        return await show(update, t("a_wiz_entry", direction=DIRECTION_FA[p[1]], symbol=wsym,
                                    example="97000 یا 97000-97050" if wsym == "BTCUSD" else "2650.5 یا 2650-2652"), _cancel_kb())
    if act in ("sgi", "sgv", "sgn"):                                 # ویرایش پیش‌نویس: عکس / مهلت / توضیح
        s = need_signal(p[1])
        if s["status"] != "draft":
            raise GoldError("err_bad_state", detail="فقط پیش‌نویس قابل ویرایش است")
        typ, ask = {"sgi": ("a_sig_photo", "a_ask_sig_photo"), "sgv": ("a_sig_valid", "a_ask_sig_valid"),
                    "sgn": ("a_sig_note", "a_ask_sig_note")}[act]
        set_awaiting(uid, {"type": typ, "sid": p[1]})
        return await safe_send(bot, uid, t(ask), _cancel_kb())
    if act == "sgpr":                                                # ویرایش دستی قیمت
        _sg = need_signal(p[1])
        set_awaiting(uid, {"type": "a_sig_price", "sid": p[1]})
        return await safe_send(bot, uid, t("a_ask_sig_price", name=Raw(SYMBOLS[sym_of(_sg)]["fa"]),
                                           example="97250.00" if is_btc(_sg) else "4205.30"), _cancel_kb())
    if act == "sgpf":                                                # برگشت به قیمت خودکار تازه
        set_draft_price(p[1], uid, None)
        await refresh_price(p[1])
        return await refresh_draft(update, bot, uid, need_signal(p[1]))
    if act == "sgir":
        return await refresh_draft(update, bot, uid, update_draft(p[1], uid, clear_image=True))
    if act == "sgt":
        s = need_signal(p[1])
        return await refresh_draft(update, bot, uid, update_draft(p[1], uid, image_public=not s.get("image_public", True)))
    if act == "pv":
        return await send_draft_card(bot, uid, need_signal(p[1]))
    if act == "sg":
        return await show(update, *panel_signal(p[1]))
    if act == "sgp":
        sid = p[1]
        return await show(update, participants_text(sid), kb(_nav(f"adm:sg:{sid}")))
    if act == "sgr":
        return await show(update, signal_report_text(p[1]), kb(_nav(f"adm:sg:{p[1]}")))
    if act in ("sgc", "sgk"):
        need_signal(p[1])
        set_awaiting(uid, {"type": "a_close", "sid": p[1], "correction": act == "sgk"})
        return await safe_send(bot, uid, t("a_ask_correct_price" if act == "sgk" else "a_ask_close_price", sid=p[1]), _cancel_kb())
    if act in ("sga", "sgf"):                                         # فعال شد / ریسک‌فری ⇒ توضیح اختیاری
        need_signal(p[1])
        set_awaiting(uid, {"type": "a_sig_event", "sid": p[1], "kind": "activate" if act == "sga" else "risk_free"})
        return await safe_send(bot, uid, t("a_ask_event_note"), _cancel_kb())
    if act == "sgx":
        need_signal(p[1])
        set_awaiting(uid, {"type": "a_cancel_sig", "sid": p[1]})
        return await safe_send(bot, uid, t("a_ask_cancel_reason", sid=p[1]), _cancel_kb())
    if act in ("sct", "scm", "sco"):                                         # تأیید نهایی: روشن/خاموش پست کانال، اجرا
        aw = (get_user(uid) or {}).get("awaiting") or {}
        if aw.get("type") != "a_sig_confirm":
            return await show(update, t("a_confirm_expired"), _back())
        if act in ("sct", "scm"):
            k = "to_channel" if act == "sct" else "to_members"
            aw = {**aw, k: not aw.get(k, True)}
            set_awaiting(uid, aw)
            return await show(update, *_confirm_card(aw))
        return await _run_confirmed(update, bot, uid, aw)
    if act in ("scp", "scb"):                                         # عکس اختیاری برای کانال یا اعضا؛ scb = برگشت
        aw = (get_user(uid) or {}).get("awaiting") or {}
        if aw.get("type") != "a_sig_confirm":
            return await show(update, t("a_confirm_expired"), _back())
        if act == "scb":
            aw = {**aw, "await_photo": None}
        else:
            key = "photo_ch" if p[1] == "ch" else "photo_mem"
            if aw.get(key):                                           # عکس هست ⇒ حذفش می‌کند
                aw = {**aw, key: None, "await_photo": None}
            else:                                                     # عکس نیست ⇒ منتظر ارسال عکس
                set_awaiting(uid, {**aw, "await_photo": p[1]})
                return await show(update, t("a_photo_prompt"), kb([(BTN["a_photo_back"], "adm:scb")]))
        set_awaiting(uid, aw)
        return await show(update, *_confirm_card(aw))
    if act == "pub":
        await refresh_price(p[1])                                    # قیمت لحظه‌ی انتشار (مگر دستی باشد)
        sig = publish_signal(p[1], uid)
        ok, detail = await publish_to_channel(bot, sig)
        txt = t("a_signal_published", sid=sig["sid"], valid_until=fmt_dt(sig["valid_until"])) if ok else \
              t("a_signal_publish_failed", sid=sig["sid"], detail=detail)
        rows = [] if ok else [[("🔁 تلاش دوباره برای پست کانال", f"adm:rpost:{sig['sid']}")]]
        return await show(update, txt, kb(*rows, _nav(f"adm:sg:{sig['sid']}")))
    if act == "rpost":                                                # پست دوباره‌ی سیگنالِ منتشرشده‌ای که در کانال نرفته
        sig = need_signal(p[1])
        if sig["status"] != "published":
            raise GoldError("err_bad_state", detail="فقط سیگنال فعال قابل پست دوباره است")
        if sig.get("channel_message_id"):
            raise GoldError("err_bad_state", detail="این سیگنال قبلاً در کانال پست شده است")
        ok, detail = await publish_to_channel(bot, sig)
        txt = t("a_signal_published", sid=sig["sid"], valid_until=fmt_dt(sig["valid_until"])) if ok else \
              t("a_signal_publish_failed", sid=sig["sid"], detail=detail)
        rows = [] if ok else [[("🔁 تلاش دوباره برای پست کانال", f"adm:rpost:{sig['sid']}")]]
        return await show(update, txt, kb(*rows, _nav(f"adm:sg:{sig['sid']}")))
    if act == "drop":
        discard_draft(p[1], uid)
        return await show(update, t("a_signal_discarded", sid=p[1]), kb(_nav("adm:sigs")))

    # ── روز و تسویه ──
    if act == "day":
        day = p[1] if len(p) > 1 else default_day()
        return await show(update, *panel_day(day))
    if act == "dc":
        day = p[1]
        n = storage.signals.count({"day": day, "status": "published"})
        if not n:
            return await show(update, t("a_closeday_none", day=day), kb(_nav(f"adm:day:{day}")))
        set_awaiting(uid, {"type": "a_closeday", "day": day})
        return await safe_send(bot, uid, t("a_ask_closeday_price", count=n, day=day), _cancel_kb())
    if act == "ds":
        day = p[1]
        d = day_summary(day)
        return await show(update, t("a_settle_confirm", day=day, users=len(d["users"]), fees=fmt_money(d["fees"])),
                          kb([(BTN["a_settle_yes"], f"adm:dy:{day}"), (BTN["a_cancel"], f"adm:day:{day}")]))
    if act == "dy":
        day = p[1]
        res = settle_day(day, uid)
        await notify_settlement(bot, res["invoices"])
        return await show(update, t("a_settle_ok", day=day, count=len(res["invoices"]), fees=fmt_money(res["fees"])),
                          kb(_nav(f"adm:day:{day}")))
    if act == "csv":
        return await send_day_csv(bot, uid, p[1])

    # ── مالی ──
    if act == "inv":
        return await show(update, *panel_invoices())
    if act == "paid":
        inv = mark_paid(p[1], uid, "via button")
        await safe_send(bot, inv["uid"], t("invoice_paid_dm", invoice_id=inv["invoice_id"]))
        return await safe_send(bot, uid, t("a_paid_ok", invoice_id=inv["invoice_id"]), kb(_nav("adm:inv")))

    # ── ارسال همگانی (فقط مالک) ──
    if act == "bc":
        if len(p) > 1 and p[1] in ("all", "active"):
            if not broadcast_audience(p[1]):
                return await show(update, t("a_bc_empty"), kb(_nav("adm:bc")))
            set_awaiting(uid, {"type": "a_bcast", "aud": p[1]})
            return await safe_send(bot, uid, t("a_bc_ask", audience=_bc_label(p[1]), count=len(broadcast_audience(p[1]))),
                                   _cancel_kb())
        set_awaiting(uid, None)
        return await show(update, *panel_broadcast())
    if act == "bcs":
        aw = (get_user(uid) or {}).get("awaiting") or {}
        if aw.get("type") != "a_bcast_confirm":
            return await show(update, t("a_bc_expired"), _back())
        if _BROADCAST["running"]:
            return await safe_send(bot, uid, t("a_bc_busy"), _back())
        set_awaiting(uid, None)
        n = len(broadcast_audience(aw["aud"]))
        await show(update, t("a_bc_started", audience=_bc_label(aw["aud"]), count=n), _back())
        return await _start_broadcast(bot, uid, aw["aud"], aw.get("text") or "", aw.get("photo"))

    # ── معرف‌ها و تسویه‌ی سهم معرف (فایل 15) ──
    if act in ("ref", "rfp"):
        return await cb_admin_referrals(update, ctx, uid, p)

    # ── گزارش‌ها و سیستم (فایل 14) ──
    if act in ("reports", "rep7", "rep30"):
        return await cb_admin_reports(update, ctx, uid, act)
    if act == "set":
        return await show(update, settings_overview(), kb([(BTN["a_cardhelp"], "adm:cardhelp")], _nav("adm:reports")))
    if act == "ledger":
        return await show(update, ledger_text(), kb(_nav("adm:reports")))
    if act == "audit":
        return await show(update, audit_text(), kb(_nav("adm:reports")))


# ══════════════════════════════════════════════════════════════════════
# ورودی‌های منتظر ادمین (علت/توضیح/قیمت/شناسه)
# ══════════════════════════════════════════════════════════════════════
async def handle_admin_awaiting(update: Update, ctx: ContextTypes.DEFAULT_TYPE, u: dict, aw: dict, text: str):
    uid, bot, typ = u["uid"], ctx.bot, aw["type"]
    if typ == "a_sig_confirm":                    # منتظر دکمه‌ی تأیید (یا عکس)؛ متن آزاد نادیده گرفته می‌شود
        return await safe_send(bot, uid, t("err_photo_expected" if aw.get("await_photo") else "a_confirm_use_buttons"))
    if typ == "a_bcast_confirm":                  # منتظر دکمه‌ی تأیید ارسال همگانی
        return await safe_send(bot, uid, t("a_bc_use_buttons"))
    try:
        await _run_admin_awaiting(update, ctx, uid, bot, typ, aw, text)
    except GoldError as e:                       # ورودی نامعتبر: پیام خطا و ماندن در همان مرحله تا اصلاح یا انصراف
        set_awaiting(uid, aw)
        await safe_send(bot, uid, e.text, _cancel_kb())

async def _wizard_step(bot: Bot, uid: int, aw: dict, text: str):
    """ساخت مرحله‌ای: ورود ← حد ضرر ← اهداف. هر مرحله بلافاصله اعتبارسنجی می‌شود و در صورت خطا همان‌جا می‌ماند."""
    direction, step, nums = aw["dir"], aw["step"], _nums_of(text)
    wsym = aw.get("sym") or "XAUUSD"
    gap = 500 if wsym == "BTCUSD" else 5                       # فقط برای مثال‌های راهنما
    dfa = DIRECTION_FA[direction]
    if step == "entry":
        if not 1 <= len(nums) <= 2:
            raise GoldError("err_signal_format", detail="ورود: یک قیمت یا یک محدوده؛ مثلاً 2650.5 یا 2650-2652")
        lo, hi = min(nums), max(nums)
        ref = entry_ref(lo, hi)
        example = ref - gap if direction == "BUY" else ref + gap
        set_awaiting(uid, {"type": "a_wiz", "step": "sl", "dir": direction, "sym": wsym, "lo": float(lo), "hi": float(hi)})
        return await safe_send(bot, uid, t("a_wiz_sl", direction=dfa, entry=_entry_text(
            {"entry_low": lo, "entry_high": hi, "entry": ref}), example=fmt_price(example)), _cancel_kb())
    lo, hi = D(aw["lo"]), D(aw["hi"])
    ref = entry_ref(lo, hi)
    entry_txt = _entry_text({"entry_low": lo, "entry_high": hi, "entry": ref})
    if step == "sl":
        if len(nums) != 1:
            raise GoldError("err_signal_format", detail="حد ضرر باید یک قیمت باشد")
        bad = validate_levels(direction, ref, nums[0], [])
        if bad:
            raise GoldError("err_signal_levels", detail=bad)
        example = ref + gap if direction == "BUY" else ref - gap
        set_awaiting(uid, {**aw, "step": "tp", "sl": float(nums[0])})
        return await safe_send(bot, uid, t("a_wiz_tp", direction=dfa, entry=entry_txt, sl=fmt_price(nums[0]),
                                           example=f"{fmt_price(example)} {fmt_price(example + (gap if direction == 'BUY' else -gap))}"),
                               _cancel_kb())
    if not nums:
        raise GoldError("err_signal_format", detail="حداقل یک هدف لازم است")
    sig = create_signal(uid, {"direction": direction, "symbol": wsym, "entry_low": lo, "entry_high": hi, "sl": D(aw["sl"]), "tps": nums})
    await send_draft_card(bot, uid, sig)

async def handle_signal_photo(update: Update, ctx: ContextTypes.DEFAULT_TYPE, u: dict, aw: dict):
    """عکس ارسالی ادمین برای پیش‌نویس (دکمه‌ی «افزودن عکس»)."""
    uid, m = u["uid"], update.message
    if not can(uid, "*"):
        return
    if not getattr(m, "photo", None):
        return await safe_send(ctx.bot, uid, t("err_photo_expected"), _cancel_kb())
    try:
        sig = update_draft(aw["sid"], uid, image_file_id=m.photo[-1].file_id)
    except GoldError as e:
        set_awaiting(uid, None)
        return await safe_send(ctx.bot, uid, e.text)
    set_awaiting(uid, None)
    await send_draft_card(ctx.bot, uid, sig)

async def on_newsignal_photo(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """عکس با کپشن /newsignal …  ⇒ ساخت پیش‌نویس همراه عکس در یک پیام."""
    if not is_private(update) or not update.message or not getattr(update.message, "photo", None):
        return
    uid = update.effective_user.id
    if not can(uid, "*"):
        return await safe_send(ctx.bot, uid, t("no_permission"))
    parts = (update.message.caption or "").split(None, 1)
    try:
        data = parse_signal_text(parts[1] if len(parts) > 1 else "")
        data["image_file_id"] = update.message.photo[-1].file_id
        sig = create_signal(uid, data)
    except GoldError as e:
        return await safe_send(ctx.bot, uid, e.text)
    except Exception:
        log.exception("خطا در ساخت سیگنال با عکس")
        return await safe_send(ctx.bot, uid, t("err_generic"))
    await send_draft_card(ctx.bot, uid, sig)

# ── تأیید نهایی عملیات سیگنال: پیش‌نمایش پست کانال + دکمه‌ی روشن/خاموش ──
_CONFIRM_ACTION_FA = {"activate": "فعال شد", "risk_free": "اعلام ریسک‌فری", "close": "بستن با قیمت خروج",
                      "correct": "اصلاح نتیجه", "cancel": "لغو سیگنال"}
_CHANNEL_DEFAULT = {"activate": False, "risk_free": False, "close": True, "correct": True, "cancel": True}

def _precheck_sig_action(kind: str, sid: str, price=None):
    """همان بررسی‌های اولیه‌ی عملیات، بدون تغییر در سیگنال؛ خطا ⇒ GoldError در همان مرحله."""
    sig = need_signal(sid)
    if kind in ("close", "correct"):
        px = norm_number(str(price))
        if px is None or px <= 0:
            raise GoldError("err_setting_value", detail="قیمت خروج معتبر نیست")
        if sig["status"] != ("closed" if kind == "correct" else "published"):
            raise GoldError("err_bad_state", detail="این سیگنال برای این کار آماده نیست")
    elif kind == "cancel":
        if sig["status"] not in ("published", "closed"):
            raise GoldError("err_bad_state", detail="این سیگنال قابل لغو نیست")
    elif sig["status"] != "published":
        raise GoldError("err_bad_state", detail="فقط سیگنال منتشرشده قابل این کار است")
    elif kind == "activate" and sig.get("activated_at"):
        raise GoldError("err_bad_state", detail="این سیگنال قبلاً فعال علامت خورده است")
    elif kind == "risk_free" and sig.get("risk_free_at"):
        raise GoldError("err_bad_state", detail="ریسک‌فری قبلاً اعلام شده است")
    if kind in ("close", "correct", "cancel") and sig.get("day") and _book_closed(sig["day"]):
        raise GoldError("err_day_closed")
    return sig

def _confirm_card(aw: dict):
    sig = need_signal(aw["sid"])
    kind, note = aw["kind"], aw.get("note") or ""
    count = storage.participations.count({"signal_id": sig["sid"], "status": "active"})
    if kind in ("close", "correct"):
        info = classify_outcome(sig, norm_number(str(aw["price"])))
        detail = t("a_cd_close", price=fmt_price(norm_number(str(aw["price"]))),
                   outcome=OUTCOME_FA.get(info["outcome"], info["outcome"]) + (f" {info['hit_tp']}" if info["hit_tp"] else ""),
                   pips=fmt_pips(info["exit_pips"], signed=True), rr=_fmt_r(info["exit_rr"]), count=count, note=_admin_note(note))
    elif kind == "cancel":
        detail = t("a_cd_cancel", reason=aw.get("reason") or "—", count=count)
    else:
        detail = t("a_cd_event", count=count, note=_admin_note(note))
    on = bool(aw.get("to_channel"))
    ph_ch, ph_mem = aw.get("photo_ch"), aw.get("photo_mem")
    if (on and ph_ch) or ph_mem:
        detail += t("a_cd_photos", ch="دارد" if (on and ph_ch) else "ندارد", mem="دارد" if ph_mem else "ندارد")
    channel = (t("a_confirm_channel_on", text=Raw(channel_event_text(kind, sig, aw.get("price"), note, aw.get("reason") or "")))
               if on else t("a_confirm_channel_off"))
    mem_on = aw.get("to_members", True)
    if not mem_on:
        channel += "\n\n" + t("a_confirm_members_off")
    elif kind in ("activate", "risk_free", "cancel"):
        channel += "\n\n" + t("a_confirm_members_on", text=Raw(member_event_text(kind, sig, note, aw.get("reason") or "")))
    else:
        channel += "\n\n" + t("a_confirm_members_on_result")
    text = t("a_sig_confirm", action=_CONFIRM_ACTION_FA[kind], sid=sig["sid"], detail=Raw(detail), channel=Raw(channel))
    rows = [[(BTN["a_chan_on"] if on else BTN["a_chan_off"], "adm:sct")],
            [(BTN["a_mem_on"] if mem_on else BTN["a_mem_off"], "adm:scm")]]
    if on:
        rows.append([(BTN["a_photo_ch_del"] if ph_ch else BTN["a_photo_ch_add"], "adm:scp:ch")])
    rows.append([(BTN["a_photo_mem_del"] if ph_mem else BTN["a_photo_mem_add"], "adm:scp:mem")])
    rows.append([(BTN["a_confirm_run"], "adm:sco"), (BTN["a_cancel"], "adm:cancel")])
    return text, kb(*rows)

async def handle_confirm_photo(update: Update, ctx: ContextTypes.DEFAULT_TYPE, u: dict, aw: dict):
    """عکسی که مدیر در مرحله‌ی تأیید می‌فرستد؛ برای کانال یا اعضا (بسته به دکمه‌ای که زده)."""
    uid, m = u["uid"], update.message
    if not getattr(m, "photo", None):
        return await safe_send(ctx.bot, uid, t("err_photo_expected"))
    fid = m.photo[-1].file_id
    aw = {**aw, "photo_ch" if aw.get("await_photo") == "ch" else "photo_mem": fid, "await_photo": None}
    set_awaiting(uid, aw)
    text, markup = _confirm_card(aw)
    await send_card(ctx.bot, uid, text, markup, fid)

async def _ask_confirm(bot: Bot, uid: int, kind: str, sid: str, price=None, note: str = "", reason: str = ""):
    _precheck_sig_action(kind, sid, price)
    aw = {"type": "a_sig_confirm", "sid": sid, "kind": kind, "price": str(price) if price is not None else None,
          "note": note, "reason": reason, "to_channel": _CHANNEL_DEFAULT[kind], "to_members": True}
    set_awaiting(uid, aw)
    await safe_send(bot, uid, *_confirm_card(aw))

async def _run_confirmed(update: Update, bot: Bot, uid: int, aw: dict):
    set_awaiting(uid, None)
    sid, kind, note, ch = aw["sid"], aw["kind"], aw.get("note") or "", bool(aw.get("to_channel"))
    mem = bool(aw.get("to_members", True))
    ph = dict(channel_photo=aw.get("photo_ch") if ch else None, member_photo=aw.get("photo_mem"), to_members=mem)
    stat = None
    back = kb(_nav(f"adm:sg:{sid}"))
    if kind == "activate":
        sig, uids = mark_activated(sid, uid, note)
        stat = await notify_activated(bot, sig, uids, note, to_channel=ch, **ph)
        done = t("a_signal_activated_ok", sid=sid, count=len(uids))
    elif kind == "risk_free":
        sig, uids = set_risk_free(sid, uid, note)
        stat = await notify_risk_free(bot, sig, uids, note, to_channel=ch, **ph)
        done = t("a_signal_riskfree_ok", sid=sid, count=len(uids))
    elif kind in ("close", "correct"):
        res = close_signal(sid, aw["price"], "اصلاح نتیجه" if kind == "correct" else "manual", uid,
                           correction=(kind == "correct"), note=note)
        stat = await notify_results(bot, res, to_channel=ch, **ph)
        done = t("a_signal_closed", sid=sid, count=len(res["participations"]))
    else:
        sig, uids = cancel_signal(sid, uid, aw.get("reason") or "")
        stat = await notify_cancel(bot, sig, uids, to_channel=ch, **ph)
        done = t("a_signal_cancelled", sid=sid, count=len(uids))
        back = kb(_nav("adm:sigs"))
    mline = t("a_mem_skipped") if not mem else t("a_mem_sent", ok=stat[0], bad=stat[1])
    await show(update, done + "\n" + t("a_chan_sent" if ch else "a_chan_skipped") + "\n" + mline, back)


async def _run_admin_awaiting(update, ctx, uid, bot, typ, aw, text):
    set_awaiting(uid, None)
    if typ == "a_reject":
        reject_user(aw["uid"], uid, text)
        await safe_send(bot, aw["uid"], t("rejected", reason=text), reset_kb(support=True))
        return await safe_send(bot, uid, t("a_rejected_ok", uid=user_ref(uid=aw["uid"])), kb(_nav("adm:queue")))
    if typ == "a_recheck":
        v = request_revalidation(aw["uid"], uid, text)
        await safe_send(bot, aw["uid"], t("revalidation_request", reason=text, deadline=fmt_dt(v["deadline"])),
                        kb([(BTN["send_video"], "m:vid")]))
        return await safe_send(bot, uid, t("a_recheck_ok", uid=user_ref(uid=aw["uid"]), deadline=fmt_dt(v["deadline"])), kb(_nav("adm:queue")))
    if typ == "a_exc":
        ex = decide_exception(aw["eid"], uid, aw["action"], text)
        await safe_send(bot, ex["uid"], t("exc_decision_dm", eid=ex["eid"], status=EXC_STATUS_FA[ex["status"]], note=text))
        extra = {"warn": "warn_notice", "restrict": "restrict_notice", "suspend": "suspended_notice"}.get(aw["action"])
        if extra:
            await safe_send(bot, ex["uid"], t(extra, reason=text))
        return await safe_send(bot, uid, t("a_exception_done", eid=ex["eid"], status=EXC_STATUS_FA[ex["status"]]),
                               kb(_nav("adm:cases")))
    if not can(uid, "*") and typ not in ("a_find", "a_user_act"):
        return await safe_send(bot, uid, t("no_permission"))
    if typ == "a_wiz":
        return await _wizard_step(bot, uid, aw, text)
    if typ == "a_sig_valid":
        ch = parse_signal_text(f"valid {text}", partial=True)
        return await send_draft_card(bot, uid, update_draft(aw["sid"], uid, valid_min=ch["valid_min"]))
    if typ == "a_sig_price":
        price = norm_number(text)
        if price is None:
            raise GoldError("err_signal_format", detail="قیمت معتبر نیست؛ فقط عدد بفرست")
        return await send_draft_card(bot, uid, set_draft_price(aw["sid"], uid, price))
    if typ == "a_sig_note":
        note = "" if text.strip() == "0" else text.strip()
        if len(note) > 400:
            raise GoldError("err_signal_format", detail="توضیح حداکثر 400 نویسه باشد")
        return await send_draft_card(bot, uid, update_draft(aw["sid"], uid, notes=note))
    if typ == "a_bcast":
        body = _bc_html(update.message, text)
        if not body.strip():
            raise GoldError("a_bc_need_content")
        if len(body) > BROADCAST_MAX_CHARS:
            raise GoldError("a_bc_too_long", limit=BROADCAST_MAX_CHARS)
        return await _bc_preview(bot, uid, aw["aud"], body)
    if typ in ("a_sig_photo", "a_start_photo", "a_invite_photo"):
        raise GoldError("err_photo_expected")
    if typ == "a_sig_event":
        note = "" if text.strip() == "0" else text.strip()
        if len(note) > 400:
            raise GoldError("err_signal_format", detail="توضیح حداکثر 400 نویسه باشد")
        return await _ask_confirm(bot, uid, aw["kind"], aw["sid"], note=note)
    if typ == "a_close":
        price, _, note = text.strip().partition(" ")
        return await _ask_confirm(bot, uid, "correct" if aw.get("correction") else "close", aw["sid"],
                                  price=price, note=note.strip()[:400])
    if typ == "a_cancel_sig":
        return await _ask_confirm(bot, uid, "cancel", aw["sid"], reason=text.strip())
    if typ == "a_closeday":
        closed = close_open_signals(aw["day"], text, uid)
        if not closed:
            return await safe_send(bot, uid, t("a_closeday_none", day=aw["day"]), kb(_nav(f"adm:day:{aw['day']}")))
        for c in closed:
            await notify_results(bot, c)
        return await safe_send(bot, uid, t("a_closeday_ok", count=len(closed), day=aw["day"], price=fmt_price(norm_number(text))),
                               kb(_nav(f"adm:day:{aw['day']}")))
    if typ == "a_find":
        if not can(uid, "view"):
            return await safe_send(bot, uid, t("no_permission"))
        card, markup = panel_user(uid, find_user_by_text(text))
        return await safe_send(bot, uid, card, markup)
    if typ == "a_user_act":
        if not can(uid, "exceptions"):
            return await safe_send(bot, uid, t("no_permission"))
        target, action = aw["uid"], aw["action"]
        if action == "warn":
            warn_user(target, uid, text)
            await safe_send(bot, target, t("warn_notice", reason=text))
        elif action == "restrict":
            restrict_user(target, uid, True, text)
            await safe_send(bot, target, t("restrict_notice", reason=text))
        elif action == "suspend":
            suspend_user(target, uid, text)
            await safe_send(bot, target, t("suspended_notice", reason=text))
        card, markup = panel_user(uid, need_user(target))
        return await safe_send(bot, uid, card, markup)


# ══════════════════════════════════════════════════════════════════════
# دستورها — منو و مشاهده
# ══════════════════════════════════════════════════════════════════════
@admin_cmd("view")
async def cmd_admin(update, ctx, uid):
    set_awaiting(uid, None)
    await safe_send(ctx.bot, uid, *panel_home(uid))

@admin_cmd("view")
async def cmd_ahelp(update, ctx, uid):
    await safe_send(ctx.bot, uid, t("a_commands"))

@admin_cmd("view", "/user شناسه", 1)
async def cmd_user(update, ctx, uid):
    await safe_send(ctx.bot, uid, user_card(need_user(_int(ctx.args[0]))))

@admin_cmd("*")
async def cmd_signalhelp(update, ctx, uid):
    await safe_send(ctx.bot, uid, t("a_signal_help", default=cfg()["signal_valid_min"]))

@admin_cmd("*")
async def cmd_settings(update, ctx, uid):
    arg = (ctx.args[0].strip().lower() if ctx.args else "")
    if arg and arg not in {g[0] for g in _setting_groups()}:
        return await safe_send(ctx.bot, uid, settings_overview())
    for chunk in settings_chunks(arg or None):
        await safe_send(ctx.bot, uid, chunk)

@admin_cmd("*")
async def cmd_cardhelp(update, ctx, uid):
    await safe_send(ctx.bot, uid, t("a_card_help"))

async def _save_start_photo(bot, uid, file_id: str):
    """عکس را همان لحظه برای ادمین می‌فرستد؛ اگر تلگرام قبول نکرد، ذخیره نمی‌شود و علتش گفته می‌شود."""
    try:
        await bot.send_photo(uid, file_id, caption=t("welcome"), parse_mode=ParseMode.HTML)
    except TelegramError as e:
        log.warning(f"عکس پیام استارت پذیرفته نشد: {e}")
        return await safe_send(bot, uid, t("a_start_photo_fail", detail=str(e)[:150]))
    set_setting("welcome_photo", file_id, uid)
    set_awaiting(uid, None)
    await safe_send(bot, uid, t("a_start_photo_ok"))

@admin_cmd("*")
async def cmd_startphoto(update, ctx, uid):
    """/startphoto  →  بعدش عکس را بفرست  |  /startphoto off  →  حذف عکس."""
    if ctx.args and ctx.args[0].lower() in ("off", "none", "-", "حذف"):
        set_setting("welcome_photo", "", uid)
        set_awaiting(uid, None)
        return await safe_send(ctx.bot, uid, t("a_start_photo_removed"))
    tu = update.effective_user
    ensure_user(uid, tu.username or "", tu.full_name or "")          # رکورد ادمین لازم است تا حالت «منتظر عکس» ذخیره شود
    set_awaiting(uid, {"type": "a_start_photo"})
    cur = cfg().get("welcome_photo")
    await safe_send(ctx.bot, uid, t("a_start_photo_ask", state=t("a_start_photo_set") if cur else t("a_image_none")))

async def handle_start_photo(update: Update, ctx: ContextTypes.DEFAULT_TYPE, u: dict):
    """عکس ارسالی ادمین بعد از زدن /startphoto."""
    uid, m = u["uid"], update.message
    if not can(uid, "*"):
        return
    if not getattr(m, "photo", None):
        return await safe_send(ctx.bot, uid, t("err_photo_expected"), _cancel_kb())
    try:
        await _save_start_photo(ctx.bot, uid, m.photo[-1].file_id)
    except Exception:
        log.exception("خطا در ثبت عکس پیام استارت")
        await safe_send(ctx.bot, uid, t("err_generic"))

async def _save_invite_photo(bot, uid, file_id: str):
    """عکس بنر را همان لحظه (با متن بنر و لینک خود ادمین) نشان می‌دهد؛ اگر تلگرام قبول نکرد، ذخیره نمی‌شود."""
    try:
        await bot.send_photo(uid, file_id, caption=referral_banner(uid), parse_mode=ParseMode.HTML)
    except TelegramError as e:
        log.warning(f"عکس بنر دعوت پذیرفته نشد: {e}")
        return await safe_send(bot, uid, t("a_invite_photo_fail", detail=str(e)[:150]))
    set_setting("referral_photo", file_id, uid)
    set_awaiting(uid, None)
    await safe_send(bot, uid, t("a_invite_photo_ok"))

@admin_cmd("*")
async def cmd_invitephoto(update, ctx, uid):
    """/invitephoto  →  بعدش عکس را بفرست  |  /invitephoto off  →  حذف عکس بنر دعوت."""
    if ctx.args and ctx.args[0].lower() in ("off", "none", "-", "حذف"):
        set_setting("referral_photo", "", uid)
        set_awaiting(uid, None)
        return await safe_send(ctx.bot, uid, t("a_invite_photo_removed"))
    tu = update.effective_user
    ensure_user(uid, tu.username or "", tu.full_name or "")
    set_awaiting(uid, {"type": "a_invite_photo"})
    cur = cfg().get("referral_photo")
    await safe_send(ctx.bot, uid, t("a_invite_photo_ask", state=t("a_start_photo_set") if cur else t("a_image_none")))

async def handle_invite_photo(update: Update, ctx: ContextTypes.DEFAULT_TYPE, u: dict):
    """عکس ارسالی ادمین بعد از زدن /invitephoto."""
    uid, m = u["uid"], update.message
    if not can(uid, "*"):
        return
    if not getattr(m, "photo", None):
        return await safe_send(ctx.bot, uid, t("err_photo_expected"), _cancel_kb())
    try:
        await _save_invite_photo(ctx.bot, uid, m.photo[-1].file_id)
    except Exception:
        log.exception("خطا در ثبت عکس بنر دعوت")
        await safe_send(ctx.bot, uid, t("err_generic"))

@admin_cmd("*")
async def cmd_cardcheck(update, ctx, uid):
    d = card_diag()
    ok_mark, bad_mark = "✓", "✕"
    shaper = {"raqm": "raqm (داخل Pillow)", "reshaper": "arabic-reshaper + python-bidi"}.get(d["shaper"])
    rows = [
        f"{ok_mark if d['pillow'] else bad_mark} Pillow: {'نصب است' if d['pillow'] else 'نصب نیست'}",
        f"{ok_mark if d['font'] else bad_mark} فونت فارسی (Vazirmatn-Regular.ttf): {'پیدا شد' if d['font'] else 'پیدا نشد'}",
        f"{ok_mark if shaper else bad_mark} شکل‌دهی حروف: {shaper or 'هیچ راهی نیست'}",
        f"{ok_mark if d['reshaper_pkg'] else bad_mark} پکیج arabic-reshaper: {'نصب است' if d['reshaper_pkg'] else 'نصب نیست'}",
        f"{ok_mark if d['bidi_pkg'] else bad_mark} پکیج python-bidi: {'نصب است' if d['bidi_pkg'] else 'نصب نیست'}",
    ]
    fixes = []
    if not d["pillow"]:
        fixes.append("Pillow نصب نیست؛ توی requirements.txt باید Pillow باشه.")
    if not d["font"]:
        fixes.append("دو فایل Vazirmatn-Regular.ttf و Vazirmatn-Bold.ttf کنار بقیه‌ی فایل‌های پروژه دیپلوی نشدن؛ مطمئن شو توی گیت/زیپ هستن و .gitignore حذفشون نکرده.")
    if d["pillow"] and not d["shaper"]:
        fixes.append("توی requirements.txt این دو خط رو بذار و دوباره دیپلوی کن:\narabic-reshaper>=3.0\npython-bidi>=0.4.2")
    real = card_lang_of(cfg().get("card_lang"))
    verdict = t("a_cardcheck_ok", lang=cfg().get("card_lang"), real=real) if card_persian_ok() else \
        t("a_cardcheck_bad", fix="\n".join(fixes) or "علت مشخص نشد؛ لاگ سرور رو ببین.")
    await safe_send(ctx.bot, uid, t("a_cardcheck", lines=Raw("\n".join(rows)), verdict=Raw(verdict)))

@admin_cmd("*", "/set کلید مقدار\nمثال: /set card_lang fa\nلیست کلیدها: /settings  |  راهنمای کارت و کانال: /cardhelp", 2)
async def cmd_set(update, ctx, uid):
    key, raw = ctx.args[0], " ".join(ctx.args[1:])
    val = set_setting(key, raw, uid)
    await safe_send(ctx.bot, uid, t("a_set_ok", key=key, value=t("a_empty_value") if val is None else val))
    if key == "card_lang" and val in ("fa", "mix") and not card_persian_ok():
        await safe_send(ctx.bot, uid, t("a_card_lang_warn"))

@admin_cmd("*")
async def cmd_ledger(update, ctx, uid):
    await safe_send(ctx.bot, uid, ledger_text())

@admin_cmd("*")
async def cmd_audit(update, ctx, uid):
    n = min(int(ctx.args[0]), 40) if ctx.args and ctx.args[0].isdigit() else 15
    await safe_send(ctx.bot, uid, audit_text(n))


# ══════════════════════════════════════════════════════════════════════
# دستورها — اعضا
# ══════════════════════════════════════════════════════════════════════
@admin_cmd("validate", "/approve شناسه [درصد]", 1)
async def cmd_approve(update, ctx, uid):
    target = _int(ctx.args[0])
    u = approve_user(target, uid, fee_pct=ctx.args[1] if len(ctx.args) > 1 else None)
    await send_panel(ctx.bot, target, get_user(target), intro=t("approved"))
    await safe_send(ctx.bot, uid, t("a_approved_ok", uid=user_ref(uid=target), group=group_label(u["fee_group"]),
                                    pct=fmt_pct(u["fee_pct"]), lot=fmt_lot(u["lot"])))
    # کارت فقط پس از تأیید نهایی ساخته و در پیوی مالک آرشیو می‌شود.
    try:
        await prebuild_referral_card(ctx.bot, u)
    except Exception:
        log.exception("ساخت کارت معرف پس از تأیید کاربر %s ناموفق بود", target)
    if u.get("referrer"):
        schedule_referral_card_refresh(u["referrer"])

@admin_cmd("*", "/setbalance شناسه مبلغ", 2)
async def cmd_setbalance(update, ctx, uid):
    u = set_verified_balance(_int(ctx.args[0]), ctx.args[1], uid)
    await safe_send(ctx.bot, uid, user_card(u))

@admin_cmd("*", "/setlot شناسه لات", 2)
async def cmd_setlot(update, ctx, uid):
    u = set_lot(_int(ctx.args[0]), ctx.args[1], uid)
    await safe_send(ctx.bot, uid, user_card(u))

@admin_cmd("*", "/setfee شناسه درصد", 2)
async def cmd_setfee(update, ctx, uid):
    u = set_fee_pct(_int(ctx.args[0]), ctx.args[1], uid)
    await safe_send(ctx.bot, uid, user_card(u))

@admin_cmd("*", "/syncfees")
async def cmd_syncfees(update, ctx, uid):
    """بعد از تغییر پله‌های کارمزد یا محدوده‌ی لات، حساب اعضا را دوباره هماهنگ می‌کند."""
    rep = sync_fees(actor=uid)
    if rep.get("skipped"):
        return await safe_send(ctx.bot, uid, t("a_syncfees_skipped"))
    await safe_send(ctx.bot, uid, t("a_syncfees_done", checked=rep["checked"], lot_adjusted=rep["lot_adjusted"],
                                   fee_now=rep["fee_now"], fee_scheduled=rep["fee_scheduled"],
                                   custom=len(rep["custom"]), out_of_range=len(rep["out_of_range"])))
    if rep["lot_changes"]:
        lines = [f"• {u_}: {fmt_lot(a)} / {fmt_lot(b)}" for u_, a, b in rep["lot_changes"][:40]]
        extra = len(rep["lot_changes"]) - 40
        await safe_send(ctx.bot, uid, t("a_syncfees_lots", n=len(rep["lot_changes"]), rows=Raw("\n".join(lines)),
                                       more=Raw(f"\n… و {extra} مورد دیگر" if extra > 0 else "")))

@admin_cmd("validate", "/recheck شناسه [ساعت] علت", 2)
async def cmd_recheck(update, ctx, uid):
    target, rest = _int(ctx.args[0]), ctx.args[1:]
    hours = int(rest.pop(0)) if rest and rest[0].isdigit() and len(rest) > 1 else None
    v = request_revalidation(target, uid, " ".join(rest), hours)
    await safe_send(ctx.bot, target, t("revalidation_request", reason=" ".join(rest), deadline=fmt_dt(v["deadline"])),
                    kb([(BTN["send_video"], "m:vid")]))
    await safe_send(ctx.bot, uid, t("a_recheck_ok", uid=user_ref(uid=target), deadline=fmt_dt(v["deadline"])))

@admin_cmd("exceptions", "/warn شناسه علت", 2)
async def cmd_warn(update, ctx, uid):
    target, reason = _int(ctx.args[0]), " ".join(ctx.args[1:])
    warn_user(target, uid, reason)
    await safe_send(ctx.bot, target, t("warn_notice", reason=reason))
    await safe_send(ctx.bot, uid, t("a_done"))

@admin_cmd("exceptions", "/restrict شناسه علت", 2)
async def cmd_restrict(update, ctx, uid):
    target, reason = _int(ctx.args[0]), " ".join(ctx.args[1:])
    restrict_user(target, uid, True, reason)
    await safe_send(ctx.bot, target, t("restrict_notice", reason=reason))
    await safe_send(ctx.bot, uid, t("a_done"))

@admin_cmd("exceptions", "/unrestrict شناسه", 1)
async def cmd_unrestrict(update, ctx, uid):
    target = _int(ctx.args[0])
    restrict_user(target, uid, False)
    await safe_send(ctx.bot, target, t("unrestrict_notice"))
    await safe_send(ctx.bot, uid, t("a_done"))

@admin_cmd("exceptions", "/suspend شناسه علت", 2)
async def cmd_suspend(update, ctx, uid):
    target, reason = _int(ctx.args[0]), " ".join(ctx.args[1:])
    suspend_user(target, uid, reason)
    await safe_send(ctx.bot, target, t("suspended_notice", reason=reason))
    await safe_send(ctx.bot, uid, t("a_done"))

@admin_cmd("exceptions", "/unsuspend شناسه", 1)
async def cmd_unsuspend(update, ctx, uid):
    target = _int(ctx.args[0])
    unsuspend_user(target, uid)
    await safe_send(ctx.bot, target, t("unsuspended_notice"))
    await safe_send(ctx.bot, uid, t("a_done"))


# ══════════════════════════════════════════════════════════════════════
# دستورها — سیگنال
# ══════════════════════════════════════════════════════════════════════
@admin_cmd("*")
async def cmd_newsignal(update, ctx, uid):
    if not _body(update).strip():
        set_awaiting(uid, None)
        return await safe_send(ctx.bot, uid, t("a_wiz_dir"), kb(
            [(BTN["a_buy"], "adm:wd:BUY"), (BTN["a_sell"], "adm:wd:SELL")],
            [(BTN["a_buy_btc"], "adm:wd:BUY:BTC"), (BTN["a_sell_btc"], "adm:wd:SELL:BTC")], [(BTN["a_quick"], "adm:quick")]))
    data = parse_signal_text(_body(update))
    sig = create_signal(uid, data)
    await send_draft_card(ctx.bot, uid, sig)

@admin_cmd("*", "/revise شناسه ‏و خطوط تغییرات", 1)
async def cmd_revise(update, ctx, uid):
    sid = ctx.args[0]
    body = (update.message.text or "").split(None, 2)
    if len(body) < 3:
        return await safe_send(ctx.bot, uid, t("a_revise_help"))
    sig, uids = revise_signal(sid, uid, body[2])
    await notify_revision(ctx.bot, sig, uids)
    await safe_send(ctx.bot, uid, t("a_signal_revised", sid=sid, version=sig["version"], count=len(uids)))

@admin_cmd("*", "/closesignal شناسه قیمت‌خروج [توضیح]", 2)
async def cmd_closesignal(update, ctx, uid):
    res = close_signal(ctx.args[0], ctx.args[1], "manual", uid, note=" ".join(ctx.args[2:])[:400])
    await notify_results(ctx.bot, res)
    await safe_send(ctx.bot, uid, t("a_signal_closed", sid=ctx.args[0], count=len(res["participations"])))

@admin_cmd("*", "/correctsignal شناسه قیمت‌خروج [توضیح]", 2)
async def cmd_correctsignal(update, ctx, uid):
    res = close_signal(ctx.args[0], ctx.args[1], "اصلاح نتیجه", uid, correction=True, note=" ".join(ctx.args[2:])[:400])
    await notify_results(ctx.bot, res)
    await safe_send(ctx.bot, uid, t("a_signal_closed", sid=ctx.args[0], count=len(res["participations"])))

@admin_cmd("*", "/activatesignal شناسه [توضیح]", 1)
async def cmd_activatesignal(update, ctx, uid):
    sig, uids = mark_activated(ctx.args[0], uid, " ".join(ctx.args[1:])[:400])
    await notify_activated(ctx.bot, sig, uids, " ".join(ctx.args[1:])[:400])
    await safe_send(ctx.bot, uid, t("a_signal_activated_ok", sid=sig["sid"], count=len(uids)))

@admin_cmd("*", "/riskfree شناسه [توضیح]", 1)
async def cmd_riskfree(update, ctx, uid):
    sig, uids = set_risk_free(ctx.args[0], uid, " ".join(ctx.args[1:])[:400])
    await notify_risk_free(ctx.bot, sig, uids, " ".join(ctx.args[1:])[:400])
    await safe_send(ctx.bot, uid, t("a_signal_riskfree_ok", sid=sig["sid"], count=len(uids)))

@admin_cmd("*", "/cancelsignal شناسه علت", 2)
async def cmd_cancelsignal(update, ctx, uid):
    sig, uids = cancel_signal(ctx.args[0], uid, " ".join(ctx.args[1:]))
    await notify_cancel(ctx.bot, sig, uids)
    await safe_send(ctx.bot, uid, t("a_signal_cancelled", sid=sig["sid"], count=len(uids)))

@admin_cmd("*", "/participants شناسه", 1)
async def cmd_participants(update, ctx, uid):
    sid = ctx.args[0]
    need_signal(sid)
    await safe_send(ctx.bot, uid, participants_text(sid))


# ══════════════════════════════════════════════════════════════════════
# دستورها — پایان روز و تسویه
# ══════════════════════════════════════════════════════════════════════
@admin_cmd("*", "/closeday قیمت‌خروج", 1)
async def cmd_closeday(update, ctx, uid):
    day = default_day()
    closed = close_open_signals(day, ctx.args[0], uid)
    if not closed:
        return await safe_send(ctx.bot, uid, t("a_closeday_none", day=day))
    for c in closed:
        await notify_results(ctx.bot, c)
    await safe_send(ctx.bot, uid, t("a_closeday_ok", count=len(closed), day=day, price=fmt_price(norm_number(ctx.args[0]))))

@admin_cmd("*")
async def cmd_day(update, ctx, uid):
    await safe_send(ctx.bot, uid, day_text(ctx.args[0] if ctx.args else default_day()))

@admin_cmd("*")
async def cmd_settle(update, ctx, uid):
    day = ctx.args[0] if ctx.args else default_day()
    res = settle_day(day, uid)
    await notify_settlement(ctx.bot, res["invoices"])
    await safe_send(ctx.bot, uid, t("a_settle_ok", day=day, count=len(res["invoices"]), fees=fmt_money(res["fees"])))

@admin_cmd("*", "/paid شماره‌صورت‌حساب [توضیح]", 1)
async def cmd_paid(update, ctx, uid):
    inv = mark_paid(ctx.args[0], uid, " ".join(ctx.args[1:]))
    await safe_send(ctx.bot, inv["uid"], t("invoice_paid_dm", invoice_id=inv["invoice_id"]))
    await safe_send(ctx.bot, uid, t("a_paid_ok", invoice_id=inv["invoice_id"]))
