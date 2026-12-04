"""Homiylik: the monthly server cost (250 000 so'm by default) covered openly
by sponsors. Building a tree stays free; giving only brings honour.

* The bar starts from zero on the 1st of every month. Money over the goal
  goes to the next month and is shown as its own lighter part of the bar
  («o'tgan oydan»), so the bar never quietly starts half full.
* The first fifty sponsors whose total reaches the minimum get «Asoschi
  homiy #N» for ever; the number is given inside a transaction, once the
  payment is confirmed, so two people can never get the same one.
* Until Click is connected the donor transfers to a card and presses
  «To'ladim»; an admin checks the money arrived and confirms. Only
  confirmed (paid) donations appear anywhere. Nothing is ever made up.
"""
import logging
import re
from datetime import date, datetime, timedelta

from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import Count, F, Max, Q, Sum
from django.db.models.functions import Greatest
from django.utils import timezone

from . import config, telegram_bot
from .models import Donation, Sponsor, TelegramAccount

logger = logging.getLogger(__name__)

FOUNDER_SEATS = 50
PRESETS = [5_000, 10_000, 25_000]
MIN_AMOUNT, MAX_AMOUNT = 1_000, 10_000_000
FEED_SIZE = 8
CACHE_KEY = "homiylik:progress:v1"

MONTHS = ["yanvar", "fevral", "mart", "aprel", "may", "iyun", "iyul", "avgust", "sentabr", "oktabr",
          "noyabr", "dekabr"]


def is_open():
    return bool(config.get("donat_on"))


def visible_to(user):
    """The page and the bar: everyone once it is switched on, staff before."""
    return is_open() or bool(getattr(user, "is_staff", False))


def som(amount):
    """250000 → «250 000»."""
    return f"{int(amount or 0):,}".replace(",", " ")


def month_name(day):
    return MONTHS[day.month - 1]


def _month_start(day):
    return date(day.year, day.month, 1)


def _next_month(day):
    return date(day.year + (day.month == 12), day.month % 12 + 1, 1)


def _paid_in(start, end):
    """Paid donations with paid_at in [start, end) Tashkent days, oldest first."""
    tz = timezone.get_current_timezone()
    lo = timezone.make_aware(datetime(start.year, start.month, start.day), tz)
    hi = timezone.make_aware(datetime(end.year, end.month, end.day), tz)
    return Donation.objects.filter(status="paid", paid_at__gte=lo, paid_at__lt=hi).order_by("paid_at", "pk")


def carried_into(month, goal):
    """Money left over from earlier months, brought into `month`."""
    first = Donation.objects.filter(status="paid").order_by("paid_at").values_list("paid_at", flat=True).first()
    if not first:
        return 0
    cur, carry = _month_start(timezone.localtime(first).date()), 0
    while cur < month:
        nxt = _next_month(cur)
        got = _paid_in(cur, nxt).aggregate(s=Sum("amount"))["s"] or 0
        carry = max(0, carry + got - goal)
        cur = nxt
    return carry


def _stamp(goal):
    """A cheap fingerprint of every donation (one query). The site runs
    several worker processes, each with its own cache, so «forget» in one of
    them can't clear the others: instead the cache key carries this stamp,
    and any change to any donation makes every worker compute afresh."""
    agg = Donation.objects.aggregate(n=Count("id"), paid=Sum("amount", filter=Q(status="paid")),
                                     changed=Max("updated_at"))
    changed = agg["changed"].timestamp() if agg["changed"] else 0
    return f"{agg['n']}-{agg['paid'] or 0}-{changed:.6f}-{goal}"


def progress(today=None):
    """Everything the bar, the feed and the bot show. Cached per worker
    until any donation changes (see _stamp) or the month turns."""
    today = today or timezone.localdate()
    goal = int(config.get("donat_goal"))
    key = f"{CACHE_KEY}:{today:%Y-%m}:{_stamp(goal)}"
    data = cache.get(key) if today == timezone.localdate() else None
    if data is not None:
        return data
    month = _month_start(today)
    carried = carried_into(month, goal)
    donations = list(_paid_in(month, _next_month(month)).select_related("user", "tree"))
    collected = sum(d.amount for d in donations)
    total = carried + collected
    closer = None
    running = carried
    for d in donations:
        running += d.amount
        if running >= goal and closer is None:
            closer = d
    names = []
    for d in donations:
        if d.public_name not in names:
            names.append(d.public_name)
    feed = list(Donation.objects.filter(status="paid").select_related("user", "tree").order_by("-paid_at", "-pk")[:FEED_SIZE])
    data = {
        "goal": goal,
        "month": month,
        "month_name": month_name(month),
        "carried": carried,
        "collected": collected,
        "total": total,
        "remaining": max(0, goal - total),
        "overflow": max(0, total - goal),
        "percent": min(100, round(total * 100 / goal)) if goal else 0,
        "carried_percent": min(100, round(carried * 100 / goal)) if goal else 0,
        "completed": total >= goal,
        "donor_count": len(donations),
        "first": donations[0] if donations else None,
        "closer": closer,
        "names": names,
        "feed": feed,
        "families": family_ranking(donations, limit=5),
        "founders_taken": Sponsor.objects.exclude(founder_number=None).count(),
        "founder_seats": FOUNDER_SEATS,
    }
    data["founders_left"] = max(0, FOUNDER_SEATS - data["founders_taken"])
    if today == timezone.localdate():
        cache.set(key, data, 600)
    return data


def forget():
    """Kept for callers; the stamp in the cache key already makes every
    worker see a change at once."""


def bar_text(p, width=10):
    """«████████░░ 180 000 / 250 000» for Telegram."""
    filled = min(width, round(p["percent"] * width / 100))
    return f"{'█' * filled}{'░' * (width - filled)} {som(p['total'])} / {som(p['goal'])}"


# ------------------------------------------------------------ the donation --

PROMO_RE = re.compile(r"^(?:https?://)?(?:t\.me/|telegram\.me/)?@?([A-Za-z][A-Za-z0-9_]{3,31})/?$")


def clean_promo(raw):
    """«@kanal», «t.me/kanal», «https://t.me/kanal» → «kanal»; None if it
    is not a Telegram username; "" if empty."""
    raw = (raw or "").strip()
    if not raw:
        return ""
    m = PROMO_RE.match(raw)
    return m.group(1) if m else None


def start(user, amount, display_name="", region="", family_name="", is_anonymous=False, promo="", tree=None):
    """The donor filled the form: a pending donation, nothing counted yet.
    With a tree, the gift is on behalf of that family (its name is kept too)."""
    if tree is not None:
        family_name = tree.name
    return Donation.objects.create(
        user=user, amount=amount, display_name=display_name.strip()[:100], region=region,
        family_name=family_name.strip()[:100], tree=tree, is_anonymous=is_anonymous, provider="karta",
        promo=promo or "")


def family_choices(user):
    """The family trees the donor may give on behalf of: those they own or
    were let into (learning trees are not families)."""
    from .tree import trees_for_user
    return list(trees_for_user(user).filter(kind="oilaviy").order_by("name"))


def _family_key(d):
    if d.tree_id:
        return ("tree", d.tree_id)
    name = re.sub(r"\s+", " ", (d.family_name or "").strip().lower())
    name = re.sub(r"\s+oilasi$", "", name)
    return ("name", name) if name else None


def family_ranking(donations, limit=10):
    """«Oilalar bellashuvi»: paid donations summed by the family they were
    given on behalf of, biggest first. [{name, total, donors, count}].
    An anonymous donor's money counts for the family; their name is never shown."""
    families = {}
    for d in donations:
        key = _family_key(d)
        if key is None:
            continue
        f = families.setdefault(key, {"name": "", "total": 0, "donors": set(), "count": 0, "last": None})
        if d.tree_id and d.tree is not None:
            f["name"] = d.tree.name                    # the tree's current name
        elif not d.tree_id and len(d.family_name.strip()) > len(f["name"]):
            f["name"] = d.family_name.strip()          # «Karimovlar oilasi» over «karimovlar»
        f["total"] += d.amount
        f["count"] += 1
        f["donors"].add(d.user_id or f"d{d.pk}")
        if d.paid_at and (f["last"] is None or d.paid_at > f["last"]):
            f["last"] = d.paid_at
    rows = sorted(families.values(), key=lambda f: (-f["total"], -(f["last"].timestamp() if f["last"] else 0)))
    for f in rows:
        f["donors"] = len(f["donors"])
        f["name"] = f["name"][:1].upper() + f["name"][1:]
    return rows[:limit]


def remembered(user):
    """What to put in the form so the donor types nothing twice: their last
    donation's choices, else their profile."""
    from .models import UserProfile
    last = Donation.objects.filter(user=user).order_by("-created_at").first()
    profile = UserProfile.objects.filter(user=user).first()
    name = (last.display_name if last else "") or user.get_full_name() or user.first_name or user.username
    region = (last.region if last else "") or (profile.region if profile else "")
    family_tree = ""
    if last and last.tree_id:
        family_tree = str(last.tree_id)
    elif last and last.family_name:
        family_tree = "other"
    else:
        own = family_choices(user)
        if len(own) == 1:
            family_tree = str(own[0].pk)
    return {"display_name": name, "region": region, "family_name": last.family_name if last else "",
            "family_tree": family_tree,
            "is_anonymous": last.is_anonymous if last else False, "promo": last.promo if last else "",
            "region_short": region.replace(" viloyati", "").replace(" Respublikasi", "")}


RECEIPT_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "application/pdf": "pdf"}
RECEIPT_MAX = 8 * 1024 * 1024


def check_receipt(upload):
    """An error in Uzbek, or "" if the file will do as a receipt."""
    if upload is None:
        return "Chekni (o'tkazma skrinshotini) biriktiring."
    if upload.size > RECEIPT_MAX:
        return "Fayl juda katta: 8 MB gacha bo'lsin."
    head = upload.read(8)
    upload.seek(0)
    if not (head.startswith(bytes([0xFF, 0xD8, 0xFF])) or head.startswith(bytes([0x89]) + b"PNG") or head[:4] == b"RIFF"
            or head.startswith(b"%PDF")):
        return "Chek rasm (JPG, PNG) yoki PDF bo'lsin."
    return ""


def claim(donation, receipt=None):
    """«To'ladim» with the transfer receipt: the donor says they paid.
    Staff are told."""
    if donation.status != "pending":
        return False
    if receipt is not None:
        ext = (receipt.name.rsplit(".", 1)[-1] if "." in receipt.name else "jpg").lower()[:5]
        donation.receipt.save(f"chek-{donation.pk}.{ext}", receipt, save=False)
    donation.status = "claimed"
    donation.claimed_at = timezone.now()
    donation.save(update_fields=["status", "claimed_at", "receipt"])
    who = donation.user.username if donation.user else "—"
    _tell_staff(f"💚 Yangi donat: <b>{som(donation.amount)} so'm</b> — {_esc(donation.display_name or who)} "
                f"(@{_esc(who)}). Kartaga tushganini tekshirib, tasdiqlang:\n"
                f"{telegram_bot._site()}/boshqaruv/homiylik/?holat=claimed")
    return True


def confirm(donation_id, admin=None, notify=True):
    """Mark a donation paid and give the founder number if it is due.
    Returns the donation (with .founder_number_given, .closed_month set),
    or None if it was not waiting for confirmation."""
    before = progress()
    for attempt in range(2):
        try:
            with transaction.atomic():
                d = Donation.objects.select_for_update().select_related("user").get(pk=donation_id)
                if d.status not in ("pending", "claimed"):
                    return None
                d.status = "paid"
                d.paid_at = timezone.now()
                d.confirmed_by = admin
                d.save(update_fields=["status", "paid_at", "confirmed_by"])
                d.founder_number_given = _credit_sponsor(d)
            break
        except IntegrityError:
            # Two confirmations raced for the same founder number: try once more.
            if attempt:
                raise
    forget()
    after = progress()
    d.closed_month = after["completed"] and not before["completed"]
    if notify:
        _thank(d, after)
        if d.closed_month:
            _announce_closed(after)
    return d


def _credit_sponsor(d):
    """Add the donation to its donor's total; returns a new founder number
    if this donation earned one, else None."""
    if d.user_id is None:
        return None
    sponsor = Sponsor.objects.select_for_update().filter(user_id=d.user_id).first()
    if sponsor is None:
        sponsor = Sponsor(user_id=d.user_id, first_donation_at=d.paid_at)
    sponsor.total_amount += d.amount
    sponsor.name = d.display_name or d.user.first_name or d.user.username
    sponsor.is_anonymous = d.is_anonymous
    sponsor.promo = d.promo
    given = None
    if sponsor.founder_number is None and sponsor.total_amount >= int(config.get("donat_founder_min")):
        taken = Sponsor.objects.select_for_update().exclude(founder_number=None)
        if taken.count() < FOUNDER_SEATS:
            given = (taken.aggregate(m=Max("founder_number"))["m"] or 0) + 1
            sponsor.founder_number = given
    sponsor.save()
    return given


def reject(donation, admin=None, status="rejected", note=""):
    if status not in ("rejected", "refunded"):
        raise ValueError(status)
    was_paid = donation.status == "paid"
    if not was_paid and status == "refunded":
        return False
    with transaction.atomic():
        donation.status = status
        donation.confirmed_by = admin
        if note:
            donation.note = note[:300]
        donation.save(update_fields=["status", "confirmed_by", "note"])
        if was_paid and donation.user_id:
            # The founder number stays (it is never taken back); the total goes down.
            Sponsor.objects.filter(user_id=donation.user_id).update(
                total_amount=Greatest(F("total_amount") - donation.amount, 0))
    forget()
    return True


def update(d, admin, **fields):
    """The admin corrects a donation (amount, donor, name…). For a paid one
    the donors' totals move with it; a founder number already given stays."""
    allowed = {"amount", "display_name", "region", "family_name", "is_anonymous", "note", "user", "promo"}
    with transaction.atomic():
        d = Donation.objects.select_for_update().get(pk=d.pk)
        old_user, old_amount = d.user_id, d.amount
        for key, value in fields.items():
            if key in allowed:
                setattr(d, key, value)
        d.confirmed_by = d.confirmed_by or admin
        d.save()
        given = None
        if d.status == "paid" and (old_user != d.user_id or old_amount != d.amount):
            if old_user:
                Sponsor.objects.filter(user_id=old_user).update(
                    total_amount=Greatest(F("total_amount") - old_amount, 0))
            given = _credit_sponsor(Donation.objects.select_related("user").get(pk=d.pk))
        elif d.status == "paid" and d.user_id:
            Sponsor.objects.filter(user_id=d.user_id).update(
                name=d.display_name or d.user.first_name or d.user.username, is_anonymous=d.is_anonymous,
                promo=d.promo)
    forget()
    d.founder_number_given = given
    return d


def ledger():
    """The card: what came in, what went out, what is left."""
    from .models import CashEntry
    donations = Donation.objects.filter(status="paid").aggregate(s=Sum("amount"))["s"] or 0
    other_in = CashEntry.objects.filter(kind="in").aggregate(s=Sum("amount"))["s"] or 0
    out = CashEntry.objects.filter(kind="out").aggregate(s=Sum("amount"))["s"] or 0
    return {"donations": donations, "other_in": other_in, "out": out, "balance": donations + other_in - out}


NEW_USER_DAYS = 7


def may_nudge(user, p=None):
    """May we gently mention homiylik to this signed-in user? Not while the
    page is closed, not in their first week, not if they already gave this
    month, not once the month's cost is covered."""
    if not is_open() or not getattr(user, "is_authenticated", False):
        return False
    if timezone.now() - user.date_joined < timedelta(days=NEW_USER_DAYS):
        return False
    p = p or progress()
    if p["completed"]:
        return False
    return not gave_this_month(user, p)


def gave_this_month(user, p=None):
    if not getattr(user, "is_authenticated", False):
        return False
    month = (p or progress())["month"]
    return _paid_in(month, _next_month(month)).filter(user=user).exists()


def add_manual(admin, amount, display_name, region="", family_name="", is_anonymous=False, user=None, note="",
               promo=""):
    """A donation the admin saw arrive (cash, transfer without the form)."""
    d = Donation.objects.create(user=user, amount=amount, display_name=display_name.strip()[:100],
                                region=region, family_name=family_name.strip()[:100],
                                is_anonymous=is_anonymous, provider="admin", note=note[:300], promo=promo or "")
    return confirm(d.pk, admin)


# --------------------------------------------------------------- telegram --

def _esc(text):
    return telegram_bot._esc(text)


def _tell_staff(text):
    from .messaging import send_one
    for tg in TelegramAccount.objects.filter(user__is_staff=True, user__is_active=True, blocked_at__isnull=True):
        send_one(tg.telegram_id, text)


def _thank(d, p):
    tg = TelegramAccount.objects.filter(user_id=d.user_id).first() if d.user_id else None
    if tg is None:
        return
    from .messaging import send_one
    name = _esc(d.display_name or d.user.first_name or "do'stim")
    lines = [f"💚 Rahmat, {name}! <b>{som(d.amount)} so'm</b> qabul qilindi."]
    if d.founder_number_given:
        lines.append(f"\n🏅 Siz e-Shajara'ning <b>Asoschi homiysi #{d.founder_number_given}</b> bo'ldingiz. "
                     "Bu raqam doim sizniki bo'lib qoladi.")
    if p["first"] and p["first"].pk == d.pk:
        lines.append(f"\n🌅 Siz <b>{p['month_name'].capitalize()}ning ilk homiysisiz</b>!")
    lines.append(f"\n{bar_text(p)}")
    lines.append("Oilalar xotirasi saqlanib qolishiga hissa qo'shdingiz.")
    send_one(tg.telegram_id, "\n".join(lines))


def _announce_closed(p):
    """The month's cost is covered: thank everyone who gave this month."""
    from .messaging import send_one
    names = ", ".join(p["names"][:15]) + (" va boshqalar" if len(p["names"]) > 15 else "")
    text = (f"🎉 {p['month_name'].capitalize()} oyining server xarajati to'liq yopildi!\n\n"
            f"Rahmat: {_esc(names)}.")
    if p["closer"]:
        text += f"\nOxirgi qismni <b>{_esc(p['closer'].public_name)}</b> yopdi. 💚"
    if p["overflow"]:
        text += f"\n\nOrtgan {som(p['overflow'])} so'm keyingi oyga o'tadi."
    users = set(_paid_in(p["month"], _next_month(p["month"])).exclude(user=None).values_list("user_id", flat=True))
    for tg in TelegramAccount.objects.filter(user_id__in=users, blocked_at__isnull=True):
        send_one(tg.telegram_id, text)


def bot_progress_text():
    p = progress()
    site = telegram_bot._site()
    if p["completed"]:
        head = f"🎉 {p['month_name'].capitalize()} oyining xarajati to'liq yopildi! Rahmat, homiylar."
    else:
        head = f"Bu oy yana <b>{som(p['remaining'])} so'm</b> kerak."
    return (f"💚 <b>Server xarajati: {som(p['goal'])} so'm / oy</b>\n\n"
            f"{bar_text(p)}\n{head}\n\n"
            f"Shajara tuzish bepul va bepul qoladi. Homiylik faqat sharaf: "
            f"birinchi {FOUNDER_SEATS} kishi «Asoschi homiy» unvonini oladi "
            f"({p['founders_left']} ta joy qoldi).\n\n"
            f"<a href=\"{site}/homiylik/\">Homiy bo'lish</a> · <a href=\"{site}/homiylar/\">Homiylar</a>")


# ------------------------------------------------- receipt through the bot --
# On a phone the payment app shares its receipt straight to Telegram, so the
# pay page offers t.me/<bot>?start=chek_<id>: the donor sends the picture or
# PDF to the bot and the donation is marked «to'ladim» with it.

RECEIPT_WAIT = timedelta(days=3)


def receipt_link(donation):
    from django.conf import settings
    if not telegram_bot.enabled():
        return ""
    return f"https://t.me/{settings.TELEGRAM_BOT_USERNAME}?start=chek_{donation.pk}"


def _waiting_donation(user, pk=None):
    qs = Donation.objects.filter(user=user, status="pending", created_at__gte=timezone.now() - RECEIPT_WAIT)
    if pk:
        qs = qs.filter(pk=pk)
    return qs.order_by("-created_at").first()


def bot_receipt_start(chat_id, sender, arg):
    """/start chek_<id>: tell the donor to send the receipt here."""
    account = TelegramAccount.objects.filter(telegram_id=sender.get("id")).select_related("user").first()
    pk = arg.isdigit() and int(arg)
    d = _waiting_donation(account.user, pk) if account else None
    if d is None:
        telegram_bot.send(chat_id, "Kutilayotgan to'lov topilmadi. Avval saytda summani tanlang: "
                                   f"<a href=\"{telegram_bot._site()}/homiylik/\">Homiylik</a>")
        return
    telegram_bot.send(chat_id, f"🧾 <b>{som(d.amount)} so'm</b> uchun chekni shu yerga yuboring: to'lov ilovasidagi "
                               "skrinshot yoki PDF chek. Ilovadagi «Ulashish» → Telegram → shu bot.")


def bot_receipt(chat_id, sender, message):
    """A photo or a file sent to the bot. Returns True if it was taken as a
    receipt (or answered as one), False to let the bot handle it otherwise."""
    from django.core.files.base import ContentFile
    account = TelegramAccount.objects.filter(telegram_id=sender.get("id")).select_related("user").first()
    d = _waiting_donation(account.user) if account else None
    if d is None:
        return False
    if message.get("photo"):
        file_id, ext = message["photo"][-1]["file_id"], "jpg"
    else:
        doc = message.get("document") or {}
        kind = doc.get("mime_type") or ""
        if kind not in RECEIPT_TYPES or (doc.get("file_size") or 0) > RECEIPT_MAX:
            telegram_bot.send(chat_id, "Chek rasm (JPG, PNG) yoki PDF bo'lsin, 8 MB gacha.")
            return True
        file_id, ext = doc["file_id"], RECEIPT_TYPES[kind]
    data = _download_file(file_id)
    upload = ContentFile(data or b"", name=f"chek.{ext}")
    error = check_receipt(upload) if data else "Faylni yuklab bo'lmadi. Qayta yuboring."
    if error:
        telegram_bot.send(chat_id, error)
        return True
    claim(d, upload)
    telegram_bot.send(chat_id, f"✅ Chek qabul qilindi: <b>{som(d.amount)} so'm</b>. Rahmat!\n\n"
                               "Kartaga tushgani tekshirilgach, shu yerga xabar keladi va ismingiz homiylar "
                               "ro'yxatida chiqadi.")
    return True


def _download_file(file_id):
    import urllib.request
    from django.conf import settings
    info = telegram_bot.call("getFile", file_id=file_id)
    path = (info or {}).get("file_path")
    if not path or not settings.TELEGRAM_BOT_TOKEN:
        return None
    url = f"https://api.telegram.org/file/bot{settings.TELEGRAM_BOT_TOKEN}/{path}"
    try:
        with urllib.request.urlopen(url, timeout=15) as resp:
            return resp.read(RECEIPT_MAX + 1)
    except Exception as exc:
        logger.warning("Receipt download failed: %s", type(exc).__name__)
        return None
