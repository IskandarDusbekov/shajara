"""Sign up and sign in through the e-Shajara Telegram bot.

How it goes:

1. The site makes a TelegramAuthRequest, keeps its token in the browser
   session and shows a link to t.me/<bot>?start=<token>.
2. In Telegram the person presses Start; the bot gets "/start <token>".
   * Telegram account already linked to a site account → the bot asks
     "is it you signing in?" with a button (so nobody can sign in as you by
     sending you their link).
   * Not linked yet → the bot asks for the phone number with Telegram's
     "share contact" button; the contact Telegram sends is the person's own,
     verified number. The account is made from it.
3. The waiting page in the browser polls; once confirmed it signs that
   browser in (telegram_views.status_view).

Everything the bot says is in Uzbek. Talking to the Bot API needs no library:
plain JSON over HTTPS.
"""
import json
import logging
import re
import urllib.error
import urllib.request

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction

from .activity import log_activity
from .models import TelegramAccount, TelegramAuthRequest, UserProfile

logger = logging.getLogger(__name__)
User = get_user_model()

CONFIRM, DECLINE = "ok", "no"


def enabled():
    return bool(settings.TELEGRAM_BOT_TOKEN and settings.TELEGRAM_BOT_USERNAME)


def deep_link(token):
    return f"https://t.me/{settings.TELEGRAM_BOT_USERNAME}?start={token}"


def call(method, **params):
    """Call a Bot API method. Returns its `result`, or None if it failed
    (failures are logged, never raised: a bot hiccup must not break a page)."""
    if not settings.TELEGRAM_BOT_TOKEN:
        return None
    url = f"https://api.telegram.org/bot{settings.TELEGRAM_BOT_TOKEN}/{method}"
    data = json.dumps(params).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            body = json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read().decode()[:300]
        except Exception:
            detail = ""
        logger.warning("Telegram %s failed: HTTP %s %s", method, exc.code, detail)
        return None
    except Exception as exc:
        logger.warning("Telegram %s failed: %s: %s", method, type(exc).__name__, exc)
        return None
    if not body.get("ok"):
        logger.warning("Telegram %s refused: %s", method, body.get("description"))
        return None
    return body.get("result")


def send(chat_id, text, **extra):
    return call("sendMessage", chat_id=chat_id, text=text, parse_mode="HTML",
                disable_web_page_preview=True, **extra)


def _site():
    return (settings.SITE_URL or "https://e-shajara.uz").rstrip("/")


# ------------------------------------------------------------------ updates --

def handle_update(update):
    """Entry point for one webhook update."""
    if "callback_query" in update:
        _on_callback(update["callback_query"])
        return
    message = update.get("message")
    if not message or message.get("chat", {}).get("type") != "private":
        return
    sender = message.get("from") or {}
    if sender.get("is_bot"):
        return
    chat_id = message["chat"]["id"]
    if "contact" in message:
        _on_contact(chat_id, sender, message["contact"])
        return
    text = (message.get("text") or "").strip()
    if text.startswith("/start"):
        _on_start(chat_id, sender, text[len("/start"):].strip())
        return
    send(chat_id, "Saytga kirish yoki ro'yxatdan o'tish uchun "
                  f"<a href=\"{_site()}/royxatdan-otish/\">e-shajara.uz</a> sahifasidagi "
                  "«Telegram orqali» tugmasini bosing.")


def _open_request(token):
    req = TelegramAuthRequest.objects.filter(token=token).first()
    if req is None or req.is_expired or req.status in (TelegramAuthRequest.USED, TelegramAuthRequest.REJECTED,
                                                       TelegramAuthRequest.CONFIRMED):
        return None
    return req


def _on_start(chat_id, sender, token):
    if not token:
        send(chat_id, "Assalomu alaykum! Bu <b>e-Shajara</b> — oila shajarasini tuzish platformasi boti.\n\n"
                      f"Ro'yxatdan o'tish uchun <a href=\"{_site()}/royxatdan-otish/\">saytga kiring</a> "
                      "va «Telegram orqali» tugmasini bosing.")
        return
    req = _open_request(token)
    if req is None:
        send(chat_id, "Bu havolaning muddati tugagan yoki u allaqachon ishlatilgan. "
                      "Saytga qaytib, «Telegram orqali» tugmasini qayta bosing.")
        return
    tg_id = sender["id"]
    req.telegram_id = tg_id
    account = TelegramAccount.objects.filter(telegram_id=tg_id).select_related("user").first()
    if account:
        req.status = TelegramAuthRequest.PENDING
        req.save(update_fields=["telegram_id", "status"])
        name = account.user.get_full_name() or account.user.username
        send(chat_id,
             f"Saytga <b>{_esc(name)}</b> (@{_esc(account.user.username)}) hisobi bilan kiryapsizmi?\n\n"
             "Agar hozir saytda tugmani o'zingiz bosmagan bo'lsangiz, «Yo'q»ni bosing.",
             reply_markup={"inline_keyboard": [[
                 {"text": "✅ Ha, men kiryapman", "callback_data": f"{CONFIRM}:{req.token}"},
                 {"text": "❌ Yo'q", "callback_data": f"{DECLINE}:{req.token}"},
             ]]})
        return
    req.status = TelegramAuthRequest.CONTACT
    req.save(update_fields=["telegram_id", "status"])
    send(chat_id,
         "e-Shajara'da ro'yxatdan o'tish uchun pastdagi <b>«📱 Raqamni yuborish»</b> tugmasini bosing.\n\n"
         "Raqamingiz faqat hisobingizni tasdiqlash uchun kerak va boshqalarga ko'rsatilmaydi.",
         reply_markup={"keyboard": [[{"text": "📱 Raqamni yuborish", "request_contact": True}]],
                       "resize_keyboard": True, "one_time_keyboard": True})


def _on_contact(chat_id, sender, contact):
    tg_id = sender["id"]
    if contact.get("user_id") != tg_id:
        send(chat_id, "Iltimos, boshqa odamning emas, <b>o'zingizning</b> raqamingizni "
                      "«📱 Raqamni yuborish» tugmasi orqali yuboring.")
        return
    req = (TelegramAuthRequest.objects
           .filter(telegram_id=tg_id, status=TelegramAuthRequest.CONTACT).order_by("-created_at").first())
    if req is None or req.is_expired:
        send(chat_id, "Avval saytda «Telegram orqali» tugmasini bosing, so'ng shu yerga qayting.",
             reply_markup={"remove_keyboard": True})
        return
    user, created = create_or_get_user(sender, contact, req)
    req.user = user
    req.is_new_user = created
    req.status = TelegramAuthRequest.CONFIRMED
    req.save(update_fields=["user", "is_new_user", "status"])
    send(chat_id, "✅ Tayyor! Endi brauzerga — e-Shajara sahifasiga qayting, u o'zi ochiladi.\n\n"
                  "Keyingi safar ham saytga shu bot orqali kirasiz.",
         reply_markup={"remove_keyboard": True})


def _on_callback(query):
    data = query.get("data") or ""
    sender = query.get("from") or {}
    action, _, token = data.partition(":")
    message = query.get("message") or {}
    chat_id = message.get("chat", {}).get("id")
    req = TelegramAuthRequest.objects.filter(token=token).first()
    note = ""
    if req is None or req.is_expired or req.status != TelegramAuthRequest.PENDING or req.telegram_id != sender.get("id"):
        note = "Bu so'rovning muddati tugagan. Saytda tugmani qayta bosing."
    elif action == CONFIRM:
        account = TelegramAccount.objects.filter(telegram_id=sender["id"]).select_related("user").first()
        if account is None:
            note = "Hisob topilmadi. Saytda tugmani qayta bosing."
        else:
            req.user = account.user
            req.status = TelegramAuthRequest.CONFIRMED
            req.save(update_fields=["user", "status"])
            note = "✅ Tasdiqlandi. Brauzerga qayting — sahifa o'zi ochiladi."
    else:
        req.status = TelegramAuthRequest.REJECTED
        req.save(update_fields=["status"])
        note = "❌ Bekor qilindi. Hech kim hisobingizga kirmadi."
    call("answerCallbackQuery", callback_query_id=query.get("id"))
    if chat_id and message.get("message_id"):
        call("editMessageText", chat_id=chat_id, message_id=message["message_id"], text=note)


# ----------------------------------------------------------------- accounts --

def _esc(text):
    return (text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _phone(raw):
    digits = re.sub(r"\D", "", raw or "")
    return f"+{digits}" if digits else ""


def _pick_username(sender, first, last):
    from .forms import slugify_username, unique_username

    tg = (sender.get("username") or "").lower()
    if tg and re.fullmatch(r"[a-z0-9_]{3,64}", tg) and not User.objects.filter(username__iexact=tg).exists():
        return tg
    if slugify_username(first, last) != "foydalanuvchi":
        return unique_username(first, last)
    return unique_username(tg or f"user{str(sender['id'])[-6:]}")


def create_or_get_user(sender, contact, req):
    """The site account for this Telegram user: the linked one, or a new one
    made from the name and verified number Telegram gave. Returns (user, created)."""
    tg_id = sender["id"]
    account = TelegramAccount.objects.filter(telegram_id=tg_id).select_related("user").first()
    if account:
        return account.user, False
    first = (contact.get("first_name") or sender.get("first_name") or "").strip()[:100] or "Foydalanuvchi"
    last = (contact.get("last_name") or sender.get("last_name") or "").strip()[:100]
    phone = _phone(contact.get("phone_number"))
    try:
        with transaction.atomic():
            user = User(username=_pick_username(sender, first, last), first_name=first, last_name=last)
            user.set_unusable_password()
            user.save()
            UserProfile.objects.create(user=user, phone=phone, role=req.role,
                                       source=req.source, source_ref=req.source_ref)
            TelegramAccount.objects.create(user=user, telegram_id=tg_id, phone=phone,
                                           tg_username=(sender.get("username") or "")[:64])
    except IntegrityError:
        # The same contact sent twice at once: the other one made it.
        account = TelegramAccount.objects.filter(telegram_id=tg_id).select_related("user").first()
        if account:
            return account.user, False
        raise
    log_activity(None, "telegram_register", user=user,
                 detail=f"{user.get_full_name()} ({phone or 'raqamsiz'}){' · ' + req.role if req.role else ''}")
    return user, True
