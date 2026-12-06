# -*- coding: utf-8 -*-
# ذخیره‌سازی متمرکز فایل‌های تصویری تلگرام در دیتابیس؛ فایل محلی ساخته/نگهداری نمی‌شود.
_MEDIA_UPLOAD_LOCKS = {}
_MEDIA_UPLOAD_SEM = None

def signal_media_key(sig: dict, variant: str) -> str:
    payload = {k: sig.get(k) for k in ("sid", "version", "direction", "entry", "entry_low", "entry_high", "sl", "tps", "valid_until", "published_at", "notes")}
    payload["variant"] = variant
    payload["card_settings"] = {k: cfg().get(k) for k in ("card_lang", "card_logo", "card_watermark", "card_frame", "card_footer", "channel_post_mode", "channel_show_levels")}
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    return "signal:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]

async def media_file_id(bot, key: str, image_bytes, *, caption: str = "ذخیره خودکار رسانه"):
    """تصویر را فقط در صورت نبود نسخه‌ی معتبر به پیوی مالک می‌فرستد و file_id را ذخیره می‌کند."""
    key = str(key)
    row = storage.media_assets.get({"key": key})
    if row and row.get("file_id"):
        return row["file_id"]
    lock = _MEDIA_UPLOAD_LOCKS.setdefault(key, asyncio.Lock())
    async with lock:
        row = storage.media_assets.get({"key": key})
        if row and row.get("file_id"):
            return row["file_id"]
        if callable(image_bytes):                     # کارت فقط وقتی ساخته می‌شود که در کش نباشد
            image_bytes = await image_bytes()
        if not image_bytes:
            return None
        owners = sorted(OWNER_IDS)
        if not owners:
            raise RuntimeError("برای ذخیره file_id باید حداقل یک OWNER_ID تعریف شده باشد")
        msg = await bot.send_photo(chat_id=owners[0], photo=image_bytes, caption=caption)
        photos = getattr(msg, "photo", None) or []
        try:
            if not photos:
                raise RuntimeError("تلگرام برای تصویر file_id برنگرداند")
            fid = photos[-1].file_id
            try:
                storage.media_assets.upsert({"key": key}, {
                    "key": key, "file_id": fid, "owner_uid": int(owners[0]),
                    "updated_at": datetime.now(timezone.utc).isoformat()
                })
            except Exception:
                log.exception("ذخیره file_id در دیتابیس ناموفق بود؛ ادامه می‌دهیم")
        finally:
            for _try in range(3):                      # پاک‌کردن پیام آرشیو (حتی اگر ذخیره خطا داد)
                try:
                    await msg.delete()
                    break
                except Exception as e:
                    log.warning(f"پاک‌کردن پیام آرشیو تصویر ناموفق ({_try + 1}/3): {e}")
                    await asyncio.sleep(1.5)
        return fid

async def prebuild_signal_media(bot, sig: dict):
    """پیش‌ساخت نسخه کامل و نسخه اطلاعیه‌ی هر سیگنال."""
    sid = str(sig.get("sid") or "")
    if not sid:
        return
    try:
        await media_file_id(bot, signal_media_key(sig, "full"), lambda: card_for(sig, with_prices=True), caption=f"آرشیو کارت کامل سیگنال {sid}")
        await media_file_id(bot, signal_media_key(sig, "notice"), lambda: card_for(sig, with_prices=False, notice=True), caption=f"آرشیو کارت اطلاعیه سیگنال {sid}")
    except Exception:
        log.exception("پیش‌ساخت رسانه سیگنال %s ناموفق بود", sid)

async def warmup_generated_media(bot):
    """در شروع ربات، کارت‌های سیگنال موجود را در پس‌زمینه به آرشیو تلگرام منتقل می‌کند."""
    for sig in storage.signals.find({"status": "published", "valid_until": {"$gt": now_iso()}}):   # فقط سیگنال‌های فعال
        await prebuild_signal_media(bot, sig)
        await asyncio.sleep(0.1)
