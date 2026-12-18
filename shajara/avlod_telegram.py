"""«Avlodlar tarixi» invitations by Telegram: one old photograph and a short
story made for each person from their own tree (the oldest relative with a
year, the state and the city of that year); a plain invitation to start the
tree for people without one. The admin presses one button; sending goes
through the broadcast queue (kind "avlod"), so it can be stopped, resumed
and counted like any other broadcast.

Only the person's own tree is used, and only what the person already sees.
"""
import json
import logging
import random
import time
import uuid
import urllib.error
import urllib.request
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.db.models import Count, Q
from django.urls import reverse
from django.utils import timezone

from . import avlod_zamon as Z
from .models import AvlodTarixi, Broadcast, BroadcastDelivery, TarixRasm, TelegramAccount, Tree

logger = logging.getLogger(__name__)

REPEAT_AFTER = timedelta(days=14)     # one invitation a fortnight at most
CAPTION_MAX = 1000                    # Telegram allows 1024 for a photo caption


# ------------------------------------------------------------- the message --

def _site():
    return (getattr(settings, "SITE_URL", "") or "").rstrip("/")


def _region_key(user):
    from .avlod import REGION_KEYS
    profile = getattr(user, "profile", None)
    return REGION_KEYS.get(getattr(profile, "region", "") or "", "")


def picture(year=None, region="", rng=None, avoid=()):
    """An old public-domain photograph for that year, from the family's
    region when there is one; any old photograph otherwise."""
    qs = TarixRasm.objects.filter(is_active=True, license="pd").exclude(image="")
    items = [p for p in qs if p.pk not in avoid] or list(qs)
    rng = rng or random
    if not items:
        return None

    def fits(p):
        return year is None or ((p.year_from or 0) - 15 <= year <= (p.year_to or 3000) + 15)

    for pool in ([p for p in items if fits(p) and region and p.region == region],
                 [p for p in items if fits(p)], items):
        if pool:
            top = max(p.weight for p in pool)
            return rng.choice([p for p in pool if p.weight >= top - 1])
    return None


def _city_line(region, year):
    name, rows = Z.city_for(region)
    then = min(rows[:-1], key=lambda r: abs(r[0] - year))
    now = rows[-1]
    if abs(then[0] - year) > 20:
        return ""
    return (f"{then[0]}-yilgi ro'yxatga ko'ra {name}da {Z._people(then[1])} kishi yashagan — "
            f"bugun {Z._people(now[1])}.")


def _family_tree(user):
    """The user's own family tree that is not opened yet and has the most
    people: (tree, people) or (None, {})."""
    from .tree import compute_levels
    paid = set(AvlodTarixi.objects.filter(status="paid").values_list("tree_id", flat=True))
    best, best_people = None, {}
    for tree in Tree.objects.filter(owner=user, kind="oilaviy").exclude(root_person=None).select_related("root_person"):
        if tree.pk in paid:
            continue
        try:
            _, people, _ = compute_levels(tree.root_person)
        except Exception:
            continue
        if len(people) > len(best_people):
            best, best_people = tree, people
    return best, best_people


def message(user):
    """{"text", "picture", "button", "url"} for this person, or None when
    every one of their family trees already has the full chapter."""
    from .avlod_hooks import _year, person_hook
    site = _site()
    owns = Tree.objects.filter(owner=user, kind="oilaviy").exists()
    tree, people = _family_tree(user)
    if owns and tree is None:
        return None
    region = _region_key(user)
    name = (user.first_name or "").strip()
    dated = sorted(((y, p) for p in people.values() for y in [_year(p)] if y and 1860 <= y <= 1990),
                   key=lambda x: x[0])
    if tree and dated:
        year, oldest = dated[0]
        region = next((k for k in [_person_region(oldest)] if k), region)
        hook = person_hook(oldest).replace(" O'sha zamon qanday bo'lgani «Avlodlar tarixi»da hikoya qilinadi.", "")
        lines = [hook, _city_line(region, year)]
        head = f"📜 {name + ', ' if name else ''}{tree.name.strip() or 'shajarangiz'} tarixidan"
        tail = (f"«Avlodlar tarixi» shajarangizdagi {len(people)} kishini o'sha zamonlar bilan bog'lab, "
                f"eski suratlari bilan kitob qilib yozadi. Birinchi bobi — bepul.")
        url = site + reverse("avlod", args=[tree.url_key]) + "?tg=1"
        button = "📖 Oilam tarixini ochish"
    else:
        year = random.choice([1897, 1910, 1926])
        lines = [_city_line(region, year), "O'shanda hali radio ham, televizor ham yo'q edi. "
                 "Bobolaringiz shunday zamonda yashagan."]
        head = "📜 Bobongiz tug'ilganda bu yerlar qanday edi?"
        tail = ("Shajarangizga bobo-buvilaringizni tug'ilgan yillari bilan qo'shing — e-Shajara oilangiz "
                "tarixini o'sha zamon suratlari va voqealari bilan kitob qilib yozib beradi.")
        if tree:
            url, button = site + reverse("index", args=[tree.url_key]), "🌳 Shajaramga qo'shish"
        else:
            url, button = site + reverse("tree_create"), "🌳 Shajarani boshlash"
    pic = picture(year, region)
    text = _esc(head, bold=True) + "\n\n" + _esc(" ".join(x for x in lines if x))
    if pic:
        text += "\n\n<i>" + _esc(f"Suratda: {pic.title}" + (f". {pic.source}" if pic.source else "")) + "</i>"
    text += "\n\n" + _esc(tail)
    return {"text": text[:CAPTION_MAX], "picture": pic, "button": button, "url": url}


def _person_region(p):
    from .avlod import REGION_KEYS
    return REGION_KEYS.get(getattr(p, "birth_region", "") or "", "")


def _esc(text, bold=False):
    import html
    out = html.escape(text, quote=False)
    return f"<b>{out}</b>" if bold else out


# ---------------------------------------------------------------- sending --

def _send_photo(chat_id, pic, caption, markup):
    """sendPhoto: the file the first time, then Telegram's own file id."""
    token = settings.TELEGRAM_BOT_TOKEN
    if not token:
        return None, 0, "token yo'q", 0
    key = f"tg-photo:{pic.pk}:{pic.image.name}"
    file_id = cache.get(key)
    fields = {"chat_id": str(chat_id), "caption": caption, "parse_mode": "HTML",
              "reply_markup": json.dumps(markup)}
    if file_id:
        fields["photo"] = file_id
        body, ctype = _form(fields, None)
    else:
        with pic.image.open("rb") as fh:
            data = fh.read()
        body, ctype = _form(fields, ("photo", "surat.jpg", data))
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendPhoto", data=body,
                                 headers={"Content-Type": ctype})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            out = json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        try:
            out = json.loads(exc.read().decode()[:400])
        except Exception:
            out = {"ok": False, "error_code": exc.code, "description": f"HTTP {exc.code}"}
    except Exception as exc:
        return None, 0, f"{type(exc).__name__}: {exc}"[:150], 0
    if not out.get("ok"):
        return (None, int(out.get("error_code") or 0), str(out.get("description") or "")[:150],
                int((out.get("parameters") or {}).get("retry_after") or 0))
    photos = (out.get("result") or {}).get("photo") or []
    if photos and not file_id:
        cache.set(key, photos[-1]["file_id"], 60 * 60 * 24 * 30)
    return out["result"], 200, "", 0


def _form(fields, file):
    boundary = uuid.uuid4().hex
    parts = []
    for name, value in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    if file:
        name, filename, data = file
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
                     f'Content-Type: image/jpeg\r\n\r\n'.encode() + data + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def send(telegram_id, user):
    """Send this person their invitation. Returns (status, error) like
    messaging.send_one: sent / blocked / failed."""
    from . import messaging
    if not _site():
        return "failed", "SITE_URL bo'sh"
    msg = message(user) if user else None
    if msg is None:
        return "failed", "hamma shajarasi ochilgan"
    markup = {"inline_keyboard": [[{"text": msg["button"], "url": msg["url"]}]]}
    if msg["picture"]:
        result, code, description, retry = _send_photo(telegram_id, msg["picture"], msg["text"], markup)
        if result is None and code == 429:
            time.sleep(min(max(retry, 1), 30))
            result, code, description, retry = _send_photo(telegram_id, msg["picture"], msg["text"], markup)
        if result is not None:
            TelegramAccount.objects.filter(telegram_id=telegram_id, blocked_at__isnull=False).update(blocked_at=None)
            return "sent", ""
        if code == 403:
            TelegramAccount.objects.filter(telegram_id=telegram_id).update(blocked_at=timezone.now())
            return "blocked", description
        logger.warning("avlod photo failed (%s %s), sending text", code, description)
    return messaging.send_one(telegram_id, msg["text"], {"reply_markup": markup})


# --------------------------------------------------------------- audience --

def audience():
    """Active people with Telegram who have not blocked the bot, did not get
    an invitation in the last two weeks and have something left to open."""
    from django.contrib.auth import get_user_model
    User = get_user_model()
    recent = BroadcastDelivery.objects.filter(broadcast__kind="avlod", status="sent",
                                              sent_at__gte=timezone.now() - REPEAT_AFTER).values("user_id")
    family = Q(trees__kind="oilaviy")
    open_trees = Count("trees", filter=family & ~Q(trees__avlod_tarixi__status="paid"), distinct=True)
    all_trees = Count("trees", filter=family, distinct=True)
    qs = (User.objects.filter(is_active=True, telegram__isnull=False, telegram__blocked_at__isnull=True)
          .exclude(pk__in=recent).annotate(_open=open_trees, _all=all_trees)
          .filter(Q(_all=0) | Q(_open__gt=0)))
    return qs.distinct()


def start(admin, only_me=False):
    """Queue the invitations and start sending. Returns the Broadcast, or
    None when only_me and the admin has no Telegram linked."""
    from . import messaging
    if only_me:
        users = audience().model.objects.filter(pk=admin.pk, telegram__isnull=False)
        if not users.exists():
            return None
    else:
        users = audience()
    broadcast = Broadcast.objects.create(
        kind="avlod", title="Avlodlar tarixi taklifi" + (" (sinov)" if only_me else ""),
        text="Har kimga o'z shajarasidan eski surat va qisqa hikoya.", created_by=admin,
        audience={"users": [admin.pk]} if only_me else {},
    )
    messaging.start(broadcast, users, background=not only_me)
    broadcast.refresh_from_db()
    return broadcast
