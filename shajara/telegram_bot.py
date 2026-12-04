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


def configured():
    """The bot token and username are in .env."""
    return bool(settings.TELEGRAM_BOT_TOKEN and settings.TELEGRAM_BOT_USERNAME)


def enabled():
    """The bot works: configured, and this very bot was checked and connected
    (manage.py telegram_setup or the admin panel). Until then no Telegram
    button shows anywhere, so a missing or wrong token never reaches visitors."""
    if not configured():
        return False
    from .models import SiteSetting
    return SiteSetting.load().telegram_ok_bot.lower() == settings.TELEGRAM_BOT_USERNAME.lower()


def signup_open():
    """New people may sign up through the bot (the admin panel switch)."""
    if not enabled():
        return False
    from .models import SiteSetting
    return SiteSetting.load().telegram_signup


last_error = ""


def connect():
    """Point the bot's webhook at this site and check it. Records the result
    for enabled() and the admin panel. Returns (ok, message in Uzbek)."""
    from django.core.cache import cache
    from django.urls import reverse
    from django.utils import timezone
    from .models import SiteSetting

    global last_error
    last_error = ""
    if not configured():
        ok, text = False, ".env da TELEGRAM_BOT_TOKEN va TELEGRAM_BOT_USERNAME yo'q"
    elif not settings.SITE_URL.startswith("https://"):
        ok, text = False, ".env da SITE_URL https://... bo'lishi kerak, masalan SITE_URL=https://e-shajara.uz"
    else:
        me = call("getMe")
        if not me:
            ok, text = False, f"Token noto'g'ri yoki serverdan api.telegram.org ga ulanib bo'lmadi ({last_error})"
        elif (me.get("username") or "").lower() != settings.TELEGRAM_BOT_USERNAME.lower():
            ok, text = False, (f"Token @{me.get('username')} botiniki, .env da esa "
                               f"TELEGRAM_BOT_USERNAME={settings.TELEGRAM_BOT_USERNAME}")
        else:
            secret = settings.TELEGRAM_WEBHOOK_SECRET
            hooked = call("setWebhook", url=settings.SITE_URL + reverse("telegram_webhook", args=[secret]),
                          secret_token=secret, allowed_updates=["message", "callback_query"], max_connections=10)
            if hooked is None:
                ok, text = False, f"Webhook o'rnatilmadi ({last_error})"
            else:
                call("setMyDescription", description=(
                    "e-Shajara — oila shajarasini birga tuzing, yetti avlodni saqlang. "
                    "Saytga ro'yxatdan o'tish va kirish shu bot orqali."))
                call("setMyShortDescription", short_description="e-Shajara saytiga kirish va ro'yxatdan o'tish")
                call("setMyCommands", commands=[
                    {"command": "start", "description": "Bosh menyu"},
                    {"command": "eslatma", "description": "Yaqinlarni eslash: sozlamalar"},
                    {"command": "homiylik", "description": "Server xarajati va homiylar"},
                ])
                ok, text = True, f"@{me['username']} ulandi"
    SiteSetting.objects.get_or_create(pk=1)
    SiteSetting.objects.filter(pk=1).update(
        telegram_ok_bot=settings.TELEGRAM_BOT_USERNAME if ok else "",
        telegram_error="" if ok else text[:300], telegram_checked_at=timezone.now())
    cache.delete("site-setting")
    return ok, text


def deep_link(token):
    return f"https://t.me/{settings.TELEGRAM_BOT_USERNAME}?start={token}"


def call(method, **params):
    """Call a Bot API method. Returns its `result`, or None if it failed
    (failures are logged, never raised: a bot hiccup must not break a page)."""
    return call_full(method, **params)[0]


def call_full(method, **params):
    """Like call(), but also says why it failed: (result, error_code,
    description, retry_after). error_code is Telegram's (403 = the person
    blocked the bot, 429 = too fast) or 0 for a network problem."""
    if not settings.TELEGRAM_BOT_TOKEN:
        return None, 0, "token yo'q", 0
    url = f"https://api.telegram.org/bot{settings.TELEGRAM_BOT_TOKEN}/{method}"
    data = json.dumps(params).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            body = json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read().decode()[:300]
        except Exception:
            raw = ""
        try:
            body = json.loads(raw)
        except ValueError:
            body = {"ok": False, "error_code": exc.code, "description": raw or f"HTTP {exc.code}"}
    except Exception as exc:
        logger.warning("Telegram %s failed: %s: %s", method, type(exc).__name__, exc)
        _note_error(f"{type(exc).__name__}: {exc}")
        return None, 0, f"{type(exc).__name__}: {exc}"[:150], 0
    if not body.get("ok"):
        description = str(body.get("description") or "")
        code = int(body.get("error_code") or 0)
        retry = int((body.get("parameters") or {}).get("retry_after") or 0)
        logger.warning("Telegram %s refused: %s %s", method, code, description)
        _note_error(f"{code} {description}"[:150])
        return None, code, description[:150], retry
    return body.get("result"), 200, "", 0


def _note_error(text):
    global last_error
    token = settings.TELEGRAM_BOT_TOKEN
    last_error = text.replace(token, "***") if token else text


def send(chat_id, text, **extra):
    return call("sendMessage", chat_id=chat_id, text=text, parse_mode="HTML",
                disable_web_page_preview=True, **extra)


def admin_text(key):
    """A bot message the admin panel may reword (Sozlamalar → Bot matnlari):
    plain text, escaped, **bold** allowed."""
    from .config import get as config_get
    from .messaging import render_text
    return render_text(config_get(key), None)


def _site_host():
    return _site().split("://", 1)[-1]


def _site():
    return (settings.SITE_URL or "https://e-shajara.uz").rstrip("/")


# ------------------------------------------------------------------ updates --

def handle_update(update):
    """Entry point for one webhook update."""
    if "callback_query" in update:
        if (update["callback_query"].get("data") or "").startswith(("rm:", "rs:")):
            from . import yaqinlar
            yaqinlar.on_callback(update["callback_query"])
            return
        _on_callback(update["callback_query"])
        return
    message = update.get("message")
    if not message or message.get("chat", {}).get("type") != "private":
        return
    sender = message.get("from") or {}
    if sender.get("is_bot"):
        return
    chat_id = message["chat"]["id"]
    # They wrote to the bot, so they have not blocked it (any more).
    TelegramAccount.objects.filter(telegram_id=sender.get("id"), blocked_at__isnull=False).update(blocked_at=None)
    if "contact" in message:
        _on_contact(chat_id, sender, message["contact"])
        return
    if message.get("photo") or message.get("document"):
        from . import homiylik
        if homiylik.bot_receipt(chat_id, sender, message):
            return
    text = (message.get("text") or "").strip()
    if text.startswith("/start"):
        _on_start(chat_id, sender, text[len("/start"):].strip())
        return
    if text.split("@")[0] == "/homiylik":
        from . import homiylik
        if homiylik.is_open():
            send(chat_id, homiylik.bot_progress_text())
            return
    if text.split("@")[0] in ("/eslatma", "/yaqinlar"):
        from . import yaqinlar
        yaqinlar.on_command(chat_id, sender)
        return
    _send_home(chat_id, sender, unknown=True)


def _send_home(chat_id, sender, unknown=False):
    """/start without a link, or anything the bot does not understand: a
    short greeting and buttons for what it can do."""
    account = TelegramAccount.objects.filter(telegram_id=sender.get("id")).select_related("user").first()
    site = _site()
    if account:
        name = _esc(account.user.first_name or account.user.username)
        head = ("Buni tushunmadim 🙂 Mana nima qila olaman:" if unknown
                else f"👋 <b>Assalomu alaykum, {name}!</b>\n\nHisobingiz ulangan. Mana nima qila olaman:")
        text = (f"{head}\n\n"
                "🌳 <b>Shajara</b> — saytda oching, qarindosh qo'shing\n"
                "🌿 <b>Eslatmalar</b> — yaqinlarni eslatib, tayyor iliq matn beraman")
        from . import homiylik
        if homiylik.is_open():
            text += "\n💚 <b>/homiylik</b> — sayt serveri qanday ishlayotgani"
        rows = [[{"text": "🌳 Shajaralarimni ochish", "url": f"{site}/shajaralarim/"}],
                [{"text": "🌿 Eslatmalar", "callback_data": "rs:menu"},
                 {"text": "❓ Qanday ishlaydi", "callback_data": "rs:help"}]]
    else:
        text = ((admin_text("bot_welcome") if not unknown else
                 "Saytga kirish yoki ro'yxatdan o'tish uchun saytdagi «Telegram orqali» tugmasini bosing.")
                + f"\n\n👉 <a href=\"{site}/royxatdan-otish/\">{_site_host()}</a>")
        rows = [[{"text": "📝 Ro'yxatdan o'tish", "url": f"{site}/royxatdan-otish/"},
                 {"text": "🔑 Kirish", "url": f"{site}/kirish/"}]]
    send(chat_id, text, reply_markup={"inline_keyboard": rows})


def _open_request(token):
    req = TelegramAuthRequest.objects.filter(token=token).first()
    if req is None or req.is_expired or req.status in (TelegramAuthRequest.USED, TelegramAuthRequest.REJECTED,
                                                       TelegramAuthRequest.CONFIRMED):
        return None
    return req


def _on_start(chat_id, sender, token):
    if token.startswith("chek_"):
        from . import homiylik
        homiylik.bot_receipt_start(chat_id, sender, token[len("chek_"):])
        return
    if not token:
        _send_home(chat_id, sender)
        return
    req = _open_request(token)
    if req is None:
        send(chat_id, "Bu havolaning muddati tugagan yoki u allaqachon ishlatilgan. "
                      "Saytga qaytib, «Telegram orqali» tugmasini qayta bosing.")
        return
    tg_id = sender["id"]
    if req.purpose == "link":
        _start_link(chat_id, tg_id, req)
        return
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
    if not signup_open():
        send(chat_id, admin_text("bot_signup_closed"))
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
    if req.purpose == "link":
        _finish_link(chat_id, sender, contact, req)
        return
    user, created = create_or_get_user(sender, contact, req)
    req.user = user
    req.is_new_user = created
    tree = _join_invite(req)          # before CONFIRMED: the waiting page must see the tree
    req.status = TelegramAuthRequest.CONFIRMED
    req.save(update_fields=["user", "is_new_user", "status"])
    if created:
        fetch_photo_later(tg_id)
    send(chat_id, ("✅ Ro'yxatdan o'tdingiz!" if req.invite_id else admin_text("bot_registered"))
         + "\n\nKeyingi safar ham saytga shu bot orqali kirasiz.",
         reply_markup={"remove_keyboard": True})
    _send_open_button(chat_id, req, tree)


def _join_invite(req):
    """A sign-in started from an invite page («Telegram orqali qo'shilish»):
    the person joins that tree now. Returns the tree they are in, or None."""
    if not req.invite_id or not req.user_id:
        return None
    from .models import TreeInvite
    from .tree import tree_role
    invite = TreeInvite.objects.select_related("tree", "created_by", "person").filter(pk=req.invite_id).first()
    if invite is None:
        return None
    from .collab_views import join_by_invite
    try:
        join_by_invite(invite, req.user)
    except Exception:
        logger.exception("Taklif orqali qo'shib bo'lmadi (so'rov %s)", req.pk)
    return invite.tree if tree_role(req.user, invite.tree) is not None else None


def _send_open_button(chat_id, req, tree=None):
    """A button that opens the site already signed in. The browser they
    started in may be gone — Telegram's in-app browser often closes when the
    bot opens — and then the waiting page never finishes."""
    from django.urls import reverse
    from .models import LoginLink
    if tree is not None:
        target = reverse("index", args=[tree.url_key]) + "?xush=1"
        text = (f"🌳 Siz «{_esc(tree.name)}» shajarasiga qo'shildingiz!\n\n"
                "Pastdagi tugmani bosing — shajara ochiladi va nimadan boshlashni ko'rsatadi.")
        label = "🌳 Shajarani ochish"
    else:
        target = reverse("telegram_finish") if req.is_new_user else (req.next_url or reverse("my_trees"))
        text = "Brauzer o'zi ochilmasa, pastdagi tugmani bosing."
        label = "🌐 Saytni ochish"
    try:
        link = LoginLink.issue(req.user, None, next_url=target)
        send(chat_id, text, reply_markup={"inline_keyboard": [[
            {"text": label, "url": f"{_site()}{reverse('login_link', args=[link.token])}"}]]})
    except Exception:
        logger.exception("Kirish tugmasini yuborib bo'lmadi (so'rov %s)", req.pk)


def _on_callback(query):
    data = query.get("data") or ""
    sender = query.get("from") or {}
    action, _, token = data.partition(":")
    message = query.get("message") or {}
    chat_id = message.get("chat", {}).get("id")
    req = TelegramAuthRequest.objects.filter(token=token).first()
    note, confirmed, tree = "", None, None
    if req is None or req.is_expired or req.status != TelegramAuthRequest.PENDING or req.telegram_id != sender.get("id"):
        note = "Bu so'rovning muddati tugagan. Saytda tugmani qayta bosing."
    elif action == CONFIRM:
        account = TelegramAccount.objects.filter(telegram_id=sender["id"]).select_related("user").first()
        if account is None:
            note = "Hisob topilmadi. Saytda tugmani qayta bosing."
        else:
            req.user = account.user
            tree = _join_invite(req)
            req.status = TelegramAuthRequest.CONFIRMED
            req.save(update_fields=["user", "status"])
            if not account.photo:
                fetch_photo_later(account.telegram_id)
            note = "✅ Tasdiqlandi."
            confirmed = req
    else:
        req.status = TelegramAuthRequest.REJECTED
        req.save(update_fields=["status"])
        note = "❌ Bekor qilindi. Hech kim hisobingizga kirmadi."
    call("answerCallbackQuery", callback_query_id=query.get("id"))
    if chat_id and message.get("message_id"):
        call("editMessageText", chat_id=chat_id, message_id=message["message_id"], text=note)
    if confirmed is not None and chat_id:
        _send_open_button(chat_id, confirmed, tree)


# ------------------------------------------------------ linking old accounts --

def _start_link(chat_id, tg_id, req):
    """An existing site account (signed in with a password) asks to be tied
    to this Telegram user."""
    user = req.user
    mine = TelegramAccount.objects.filter(telegram_id=tg_id).select_related("user").first()
    if mine and mine.user_id == user.id:
        req.telegram_id = tg_id
        req.status = TelegramAuthRequest.CONFIRMED
        req.save(update_fields=["telegram_id", "status"])
        send(chat_id, "✅ Bu hisob allaqachon shu Telegram'ga ulangan. Brauzerga qayting.")
        return
    if mine:
        req.status = TelegramAuthRequest.REJECTED
        req.save(update_fields=["status"])
        send(chat_id, f"Bu Telegram e-Shajara'dagi boshqa hisobga (<b>@{_esc(mine.user.username)}</b>) ulangan. "
                      "Bitta Telegram faqat bitta hisobga ulanadi.\n\n"
                      "O'sha hisob bilan kirish uchun saytda «Telegram orqali kirish» tugmasini bosing.")
        return
    if TelegramAccount.objects.filter(user=user).exists():
        req.status = TelegramAuthRequest.REJECTED
        req.save(update_fields=["status"])
        send(chat_id, "Bu sayt hisobi boshqa Telegram'ga ulangan. Saytdan o'sha Telegram orqali kiring.")
        return
    req.telegram_id = tg_id
    req.status = TelegramAuthRequest.CONTACT
    req.save(update_fields=["telegram_id", "status"])
    name = user.get_full_name() or user.username
    send(chat_id,
         f"e-Shajara'dagi <b>{_esc(name)}</b> (@{_esc(user.username)}) hisobini Telegram'ingizga ulaymizmi?\n\n"
         "Hisobingiz, shajaralaringiz — hammasi joyida qoladi. Ulagandan keyin saytga parolsiz, "
         "shu bot orqali kirasiz.\n\nUlash uchun pastdagi <b>«📱 Raqamni yuborish»</b> tugmasini bosing.",
         reply_markup={"keyboard": [[{"text": "📱 Raqamni yuborish", "request_contact": True}]],
                       "resize_keyboard": True, "one_time_keyboard": True})


def _finish_link(chat_id, sender, contact, req):
    tg_id = sender["id"]
    phone = _phone(contact.get("phone_number"))
    try:
        with transaction.atomic():
            TelegramAccount.objects.create(user=req.user, telegram_id=tg_id, phone=phone,
                                           tg_username=(sender.get("username") or "")[:64])
    except IntegrityError:
        req.status = TelegramAuthRequest.REJECTED
        req.save(update_fields=["status"])
        send(chat_id, "Ulab bo'lmadi: bu Telegram yoki bu hisob allaqachon boshqasiga ulangan.",
             reply_markup={"remove_keyboard": True})
        return
    profile, _ = UserProfile.objects.get_or_create(user=req.user)
    if phone and not profile.phone:
        profile.phone = phone
        profile.save(update_fields=["phone"])
    req.status = TelegramAuthRequest.CONFIRMED
    req.save(update_fields=["status"])
    log_activity(None, "telegram_link", user=req.user, detail=f"tg:{tg_id} {phone}")
    fetch_photo_later(tg_id)
    send(chat_id, "✅ Hisobingiz Telegram'ga ulandi!\n\nEndi saytga parolsiz kirasiz: kirish sahifasida "
                  "«Telegram orqali kirish» tugmasini bosing. Brauzerga qayting — sahifa o'zi davom etadi.",
         reply_markup={"remove_keyboard": True})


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


# ------------------------------------------------------------ profile photo --

def fetch_photo(account):
    """Download the person's current Telegram profile picture (the small
    160px size) onto the account. Returns True if a picture was saved."""
    from django.core.files.base import ContentFile
    from django.utils import timezone

    saved = False
    photos = call("getUserProfilePhotos", user_id=account.telegram_id, limit=1)
    sizes = (photos or {}).get("photos") or []
    if sizes and sizes[0]:
        smallest = sizes[0][0]
        info = call("getFile", file_id=smallest["file_id"])
        data = _download(info.get("file_path")) if info else None
        if data:
            if account.photo:
                account.photo.delete(save=False)
            account.photo.save(f"{account.telegram_id}.jpg", ContentFile(data), save=False)
            saved = True
    account.photo_checked_at = timezone.now()
    account.save(update_fields=["photo", "photo_checked_at"])
    return saved


def _download(file_path):
    if not file_path or not settings.TELEGRAM_BOT_TOKEN:
        return None
    url = f"https://api.telegram.org/file/bot{settings.TELEGRAM_BOT_TOKEN}/{file_path}"
    try:
        with urllib.request.urlopen(url, timeout=10) as resp:
            data = resp.read(2_000_000)
    except Exception as exc:
        logger.warning("Telegram photo download failed: %s", type(exc).__name__)
        return None
    return data if data[:3] == b"\xff\xd8\xff" else None  # Telegram sends JPEG


def fetch_photo_later(telegram_id):
    """fetch_photo without making Telegram (or the visitor) wait for it."""
    def job():
        from django.db import close_old_connections
        try:
            account = TelegramAccount.objects.filter(telegram_id=telegram_id).first()
            if account:
                fetch_photo(account)
        except Exception:
            logger.exception("Telegram photo for %s failed", telegram_id)
        finally:
            close_old_connections()

    if getattr(settings, "BACKGROUND_TASKS", False):
        import threading
        threading.Thread(target=job, daemon=True, name="tg-photo").start()
    else:
        job()
