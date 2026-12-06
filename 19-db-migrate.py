# -*- coding: utf-8 -*-
# ═══ 19-db-migrate ═══
# مهاجرت خودکار و بی‌خطر داده‌ی قدیمی به ساختار جدید؛ هر بار استارت اجرا می‌شود (idempotent).
# قانون: فقط «اضافه/تکمیل» می‌کند؛ هیچ رکوردی حذف یا مقدار موجودی بازنویسی نمی‌شود.
#   • کاربران: فیلدهای جدید با مقدار پیش‌فرض اضافه می‌شوند (uid رشته‌ای → عدد در لایه‌ی ذخیره‌سازی)
#   • دفترکل مشارکت‌ها: ردیف‌های قدیمیِ بدون hash/prev_hash به زنجیره‌ی هش اضافه می‌شوند
#   • ایندکس‌های یکتایی که به‌خاطر داده‌ی قدیمی «معمولی» ساخته شده بودند دوباره امتحان می‌شوند


def _migrate_users() -> int:
    c, n = storage.users._c, 0
    for d in c.find({}):
        if d.get("uid") is None:
            continue
        defaults = _new_user(d["uid"], d.get("username", ""), d.get("full_name", ""))
        add = {k: v for k, v in defaults.items() if k not in d}
        if add:
            c.update_one({"_id": d["_id"]}, {"$set": add})
            n += 1
    return n


def _migrate_participations() -> int:
    c = storage.participations._c
    legacy_defaults = {"status": "active", "result": None, "settle_status": "open", "invoice_id": None}
    for d in c.find({}):
        add = {k: v for k, v in legacy_defaults.items() if k not in d}
        if add:
            c.update_one({"_id": d["_id"]}, {"$set": add})
    rows = list(c.find({}).sort("seq", 1))
    if not any(r.get("hash") is None or r.get("prev_hash") is None for r in rows):
        return 0
    prev, n = "GENESIS", 0
    for r in rows:
        if r.get("hash") is not None and r.get("prev_hash") is not None:
            prev = r["hash"]                   # ردیف سالم؛ دست نمی‌زنیم
            continue
        row = {k: r.get(k) for k in _LEDGER_FIELDS}
        row["prev_hash"] = prev
        h = _ledger_hash(row)
        c.update_one({"_id": r["_id"]}, {"$set": {"prev_hash": prev, "hash": h}})
        prev, n = h, n + 1
    return n


def migrate_database():
    if storage.is_memory:
        return
    try:
        nu = _migrate_users()
        nl = _migrate_participations()
        if nu or nl:
            log.warning(f"[db-migrate] کاربران تکمیل‌شده: {nu} | ردیف‌های دفترکل اضافه‌شده به زنجیره: {nl}")
        storage.retry_degraded()
        if storage.degraded:
            log.error(f"[db-migrate] این ایندکس‌های یکتا هنوز به‌خاطر رکورد تکراری در داده‌ی قدیمی ساخته نشدند: "
                      f"{storage.degraded} — ربات کار می‌کند، ولی تکراری‌ها را دستی بررسی کنید.")
        else:
            log.info("[db-migrate] مهاجرت دیتابیس کامل شد")
    except Exception:
        log.exception("[db-migrate] خطا در مهاجرت (ربات بدون توقف ادامه می‌دهد)")
