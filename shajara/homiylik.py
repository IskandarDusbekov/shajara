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
from datetime import date, datetime

from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import F, Max, Sum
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


def progress(today=None):
    """Everything the bar, the feed and the bot show. Cached until a
    donation changes (forget() is called then) or the month turns."""
    today = today or timezone.localdate()
    key = f"{CACHE_KEY}:{today:%Y-%m}"
    data = cache.get(key) if today == timezone.localdate() else None
    if data is not None:
        return data
    goal = int(config.get("donat_goal"))
    month = _month_start(today)
    carried = carried_into(month, goal)
    donations = list(_paid_in(month, _next_month(month)).select_related("user"))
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
    feed = list(Donation.objects.filter(status="paid").select_related("user").order_by("-paid_at", "-pk")[:FEED_SIZE])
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
        "founders_taken": Sponsor.objects.exclude(founder_number=None).count(),
        "founder_seats": FOUNDER_SEATS,
    }
    data["founders_left"] = max(0, FOUNDER_SEATS - data["founders_taken"])
    if today == timezone.localdate():
        cache.set(key, data, 600)
    return data


def forget():
    cache.delete(f"{CACHE_KEY}:{timezone.localdate():%Y-%m}")


def bar_text(p, width=10):
    """«████████░░ 180 000 / 250 000» for Telegram."""
    filled = min(width, round(p["percent"] * width / 100))
    return f"{'█' * filled}{'░' * (width - filled)} {som(p['total'])} / {som(p['goal'])}"


# ------------------------------------------------------------ the donation --

def start(user, amount, display_name="", region="", family_name="", is_anonymous=False):
    """The donor filled the form: a pending donation, nothing counted yet."""
    return Donation.objects.create(
        user=user, amount=amount, display_name=display_name.strip()[:100], region=region,
        family_name=family_name.strip()[:100], is_anonymous=is_anonymous, provider="karta")


def claim(donation):
    """«To'ladim»: the donor says they transferred. Staff are told."""
    if donation.status != "pending":
        return False
    donation.status = "claimed"
    donation.claimed_at = timezone.now()
    donation.save(update_fields=["status", "claimed_at"])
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


def add_manual(admin, amount, display_name, region="", family_name="", is_anonymous=False, user=None, note=""):
    """A donation the admin saw arrive (cash, transfer without the form)."""
    d = Donation.objects.create(user=user, amount=amount, display_name=display_name.strip()[:100],
                                region=region, family_name=family_name.strip()[:100],
                                is_anonymous=is_anonymous, provider="admin", note=note[:300])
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
