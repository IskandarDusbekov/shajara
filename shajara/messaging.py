"""Talking to users: Telegram messages from the admin panel (to everyone, to
a group or to one person), automatic reminders, and the notices shown on
the site itself.

Sending a broadcast: every recipient gets a BroadcastDelivery row up front
("pending"); a background thread then works through them at ~20 messages a
second, records each result (sent / blocked the bot / error) and stops as
soon as the admin presses "stop". If the server restarts mid-way, the admin
presses "continue" and only the ones still pending are sent.
"""
import html
import logging
import re
import threading
import time
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import close_old_connections
from django.db.models import Count, F, Q
from django.utils import timezone

from . import telegram_bot
from .models import (
    Announcement, AnnouncementSeen, Broadcast, BroadcastDelivery, REGION_CHOICES, SiteSetting,
    TelegramAccount, USER_ROLE_CHOICES,
)

logger = logging.getLogger(__name__)
User = get_user_model()

SEND_PAUSE = 0.05          # ~20 messages a second, under Telegram's 30/s limit
STUCK_AFTER = timedelta(minutes=2)
MAX_TEXT = 3500            # Telegram allows 4096; leave room for the name


# ---------------------------------------------------------------- audience --

def clean_audience(data):
    """The audience filters from a form (a QueryDict or dict) → a small dict
    with only what was actually chosen. Unknown values are dropped."""
    out = {}
    region = (data.get("region") or "").strip()
    if region and region in dict(REGION_CHOICES):
        out["region"] = region
    role = (data.get("role") or "").strip()
    if role and role in dict(USER_ROLE_CHOICES):
        out["role"] = role
    try:
        days = int(data.get("inactive_days") or 0)
    except (TypeError, ValueError):
        days = 0
    if 0 < days <= 3650:
        out["inactive_days"] = days
    if data.get("empty") in ("1", "on", True):
        out["empty"] = True
    for key in ("joined_after", "joined_before"):
        value = (data.get(key) or "").strip()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            out[key] = value
    return out


def audience_users(audience):
    """Active accounts with Telegram linked that match the filters."""
    qs = User.objects.filter(is_active=True, telegram__isnull=False)
    if audience.get("users"):
        qs = qs.filter(pk__in=audience["users"])
    if audience.get("region"):
        qs = qs.filter(profile__region=audience["region"])
    if audience.get("role"):
        qs = qs.filter(profile__role=audience["role"])
    if audience.get("inactive_days"):
        cut = timezone.now() - timedelta(days=audience["inactive_days"])
        qs = qs.filter(Q(profile__last_seen__lt=cut) | Q(profile__last_seen__isnull=True))
    if audience.get("joined_after"):
        qs = qs.filter(date_joined__date__gte=audience["joined_after"])
    if audience.get("joined_before"):
        qs = qs.filter(date_joined__date__lte=audience["joined_before"])
    if audience.get("empty"):
        # Nobody but themselves in the tree (the sign-up adds the person).
        qs = qs.annotate(_people=Count("added_people", distinct=True)).filter(_people__lte=1)
    return qs.distinct()


# -------------------------------------------------------------------- text --

def render_text(text, user):
    """The admin's plain text → Telegram HTML. Everything is escaped; **this**
    becomes bold and {ism} the person's first name."""
    name = (user.first_name or user.username) if user else "do'stim"
    out = html.escape(text.strip()[:MAX_TEXT], quote=False)
    out = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", out, flags=re.S)
    return out.replace("{ism}", html.escape(name, quote=False))


def _markup(broadcast):
    if broadcast.button_text and broadcast.button_url:
        return {"reply_markup": {"inline_keyboard": [[{"text": broadcast.button_text, "url": broadcast.button_url}]]}}
    return {}


def send_one(telegram_id, text, markup=None):
    """Send one message. Returns (status, error) with status one of
    sent / blocked / failed, and keeps TelegramAccount.blocked_at current."""
    params = {"chat_id": telegram_id, "text": text, "parse_mode": "HTML",
              "disable_web_page_preview": True, **(markup or {})}
    result, code, description, retry = telegram_bot.call_full("sendMessage", **params)
    if result is None and code == 429:
        time.sleep(min(max(retry, 1), 30))
        result, code, description, retry = telegram_bot.call_full("sendMessage", **params)
    if result is not None:
        TelegramAccount.objects.filter(telegram_id=telegram_id, blocked_at__isnull=False).update(blocked_at=None)
        return "sent", ""
    if code == 403:
        TelegramAccount.objects.filter(telegram_id=telegram_id).update(blocked_at=timezone.now())
        return "blocked", description
    return "failed", description or "noma'lum xato"


# --------------------------------------------------------------- broadcasts --

def start(broadcast, users, background=True):
    """Queue the broadcast for these users and begin sending (in a background
    thread, or right here with background=False, e.g. from a cron command)."""
    ids = list(users.values_list("pk", "telegram__telegram_id"))
    BroadcastDelivery.objects.bulk_create(
        [BroadcastDelivery(broadcast=broadcast, user_id=uid, telegram_id=tg) for uid, tg in ids if tg],
        ignore_conflicts=True, batch_size=500,
    )
    broadcast.total = broadcast.deliveries.count()
    broadcast.status = "sending"
    broadcast.started_at = broadcast.started_at or timezone.now()
    broadcast.save(update_fields=["total", "status", "started_at"])
    if background:
        run_later(broadcast.pk)
    else:
        run(broadcast.pk)


def resume(broadcast):
    """Carry on after a restart: deliveries caught mid-send go back in the queue."""
    BroadcastDelivery.objects.filter(broadcast=broadcast, status="sending",
                                     sent_at__lt=timezone.now() - STUCK_AFTER).update(status="pending")
    Broadcast.objects.filter(pk=broadcast.pk).update(status="sending", finished_at=None)
    run_later(broadcast.pk)


def stop(broadcast):
    Broadcast.objects.filter(pk=broadcast.pk, status="sending").update(status="stopped", finished_at=timezone.now())


def is_stuck(broadcast):
    """Says "sending" but nothing has moved for a while (the server restarted)."""
    if broadcast.status != "sending":
        return False
    last = (broadcast.deliveries.exclude(sent_at=None).order_by("-sent_at")
            .values_list("sent_at", flat=True).first()) or broadcast.started_at
    return bool(last and timezone.now() - last > STUCK_AFTER)


def run_later(pk):
    if getattr(settings, "BACKGROUND_TASKS", False):
        threading.Thread(target=_run_in_thread, args=(pk,), daemon=True, name=f"broadcast-{pk}").start()
    else:
        run(pk)


def _run_in_thread(pk):
    try:
        run(pk)
    except Exception:
        logger.exception("Broadcast %s failed", pk)
    finally:
        close_old_connections()


def run(pk):
    """Send every pending delivery of broadcast `pk`."""
    broadcast = Broadcast.objects.filter(pk=pk).first()
    if broadcast is None:
        return
    markup = _markup(broadcast)
    while True:
        if Broadcast.objects.filter(pk=pk).values_list("status", flat=True).first() != "sending":
            break
        batch = list(BroadcastDelivery.objects.filter(broadcast_id=pk, status="pending")
                     .select_related("user").order_by("pk")[:25])
        if not batch:
            break
        for delivery in batch:
            # Claim it, so a second runner (double "continue") never sends twice.
            if not BroadcastDelivery.objects.filter(pk=delivery.pk, status="pending").update(
                    status="sending", sent_at=timezone.now()):
                continue
            if broadcast.kind == "avlod":      # each person's own photo and story
                from . import avlod_telegram
                status, error = avlod_telegram.send(delivery.telegram_id, delivery.user)
            else:
                status, error = send_one(delivery.telegram_id, render_text(broadcast.text, delivery.user), markup)
            BroadcastDelivery.objects.filter(pk=delivery.pk).update(status=status, error=error[:200],
                                                                    sent_at=timezone.now())
            time.sleep(SEND_PAUSE)
        _recount(pk)
    _recount(pk)
    Broadcast.objects.filter(pk=pk, status="sending").exclude(
        deliveries__status__in=["pending", "sending"]).update(status="done", finished_at=timezone.now())


def _recount(pk):
    counts = dict(BroadcastDelivery.objects.filter(broadcast_id=pk).values_list("status")
                  .annotate(n=Count("id")).values_list("status", "n"))
    Broadcast.objects.filter(pk=pk).update(sent=counts.get("sent", 0), blocked=counts.get("blocked", 0),
                                           failed=counts.get("failed", 0))


def send_test(admin, text, button_text="", button_url=""):
    """Send the draft to the admin's own Telegram. Returns (ok, message)."""
    account = TelegramAccount.objects.filter(user=admin).first()
    if account is None:
        return False, "Sizning hisobingizga Telegram ulanmagan — avval profilingizdan Telegram'ni ulang."
    draft = Broadcast(text=text, button_text=button_text, button_url=button_url)
    status, error = send_one(account.telegram_id, "🧪 <i>Sinov</i>\n\n" + render_text(text, admin), _markup(draft))
    if status == "sent":
        return True, "Sinov xabari Telegram'ingizga yuborildi."
    return False, f"Yuborilmadi: {error}"


def send_personal(admin, user, text):
    """One message to one person, kept in the history like a broadcast."""
    account = TelegramAccount.objects.filter(user=user).first()
    if account is None:
        return None
    broadcast = Broadcast.objects.create(
        kind="personal", title=f"{user.username} uchun", text=text, audience={"users": [user.pk]},
        created_by=admin, status="sending", started_at=timezone.now(), total=1,
    )
    BroadcastDelivery.objects.create(broadcast=broadcast, user=user, telegram_id=account.telegram_id)
    run(broadcast.pk)
    broadcast.refresh_from_db()
    return broadcast


# ---------------------------------------------------------------- reminders --

REMINDERS = {
    "start": "Shajara boshlamaganlar",
    "idle": "Uzoq kirmaganlar",
}
IDLE_REPEAT = timedelta(days=30)


def reminder_candidates(key, cfg=None):
    cfg = cfg or SiteSetting.load()
    now = timezone.now()
    qs = User.objects.filter(is_active=True, telegram__isnull=False, telegram__blocked_at__isnull=True)
    if key == "start":
        # Joined 1–7 days ago, still nobody but themselves, never reminded.
        already = BroadcastDelivery.objects.filter(broadcast__kind="reminder", broadcast__reminder_key="start")
        qs = (qs.filter(date_joined__lte=now - timedelta(days=1), date_joined__gte=now - timedelta(days=7))
              .annotate(_people=Count("added_people", distinct=True)).filter(_people__lte=1)
              .exclude(pk__in=already.values("user_id")))
    elif key == "idle":
        # Used to build (2+ people), away for N days (but not for half a year),
        # not reminded in the last month.
        days = max(int(cfg.remind_idle_days or 14), 3)
        recent = BroadcastDelivery.objects.filter(broadcast__kind="reminder", broadcast__reminder_key="idle",
                                                  broadcast__created_at__gte=now - IDLE_REPEAT)
        qs = (qs.filter(profile__last_seen__lt=now - timedelta(days=days),
                        profile__last_seen__gte=now - timedelta(days=180))
              .annotate(_people=Count("added_people", distinct=True)).filter(_people__gte=2)
              .exclude(pk__in=recent.values("user_id")))
    else:
        return User.objects.none()
    return qs.distinct()


def run_reminders(only=None, created_by=None, background=True):
    """Send the reminders that are switched on. Returns {key: count}."""
    if not telegram_bot.enabled():
        return {}
    cfg = SiteSetting.load()
    switches = {"start": (cfg.remind_start_on, cfg.remind_start_text),
                "idle": (cfg.remind_idle_on, cfg.remind_idle_text)}
    done = {}
    for key, (on, text) in switches.items():
        if (only and key != only) or not on or not text.strip():
            continue
        users = reminder_candidates(key, cfg)
        if not users.exists():
            done[key] = 0
            continue
        broadcast = Broadcast.objects.create(
            kind="reminder", reminder_key=key, title=f"Eslatma: {REMINDERS[key]}", text=text,
            button_text="Saytga kirish", button_url=f"{telegram_bot._site()}/shajaralarim/",
            created_by=created_by,
        )
        start(broadcast, users, background=background)
        done[key] = broadcast.total
    return done


# ------------------------------------------------------------ announcements --

LIVE_KEY = "announcements-live"


def live_announcements():
    """The announcements running right now (cached for a minute)."""
    items = cache.get(LIVE_KEY)
    if items is None:
        now = timezone.now()
        items = list(Announcement.objects.filter(is_active=True)
                     .filter(Q(starts_at__isnull=True) | Q(starts_at__lte=now))
                     .filter(Q(ends_at__isnull=True) | Q(ends_at__gt=now)))
        cache.set(LIVE_KEY, items, 60)
    return items


def forget_live():
    cache.delete(LIVE_KEY)


def announcements_for(request, tg_user=None):
    items = live_announcements()
    if not items:
        return []
    user = request.user
    signed_in = user.is_authenticated
    profile = getattr(user, "profile", None) if signed_in else None
    if signed_in and tg_user is None:
        tg_user = TelegramAccount.objects.filter(user=user).exists()
    picked = []
    for a in items:
        if a.audience == "auth" and not signed_in:
            continue
        if a.audience == "anon" and signed_in:
            continue
        if a.audience in ("tg", "no_tg") and (not signed_in or tg_user != (a.audience == "tg")):
            continue
        if a.region and (not profile or profile.region != a.region):
            continue
        if a.role and (not profile or profile.role != a.role):
            continue
        picked.append(a)
    if picked and signed_in:
        closed = set(AnnouncementSeen.objects.filter(user=user, announcement__in=picked, dismissed_at__isnull=False)
                     .values_list("announcement_id", flat=True))
        picked = [a for a in picked if a.pk not in closed]
    return picked


def record(announcement, event, user):
    """seen / click / close, counted once per signed-in person (guests are
    counted once per browser by the page script)."""
    field = {"seen": "views", "click": "clicks", "close": "dismissals"}[event]
    if user.is_authenticated:
        row, created = AnnouncementSeen.objects.get_or_create(announcement=announcement, user=user)
        if event == "seen" and not created:
            return
        if created and event != "seen":
            Announcement.objects.filter(pk=announcement.pk).update(views=F("views") + 1)
        stamp = {"click": "clicked_at", "close": "dismissed_at"}.get(event)
        if stamp:
            if not AnnouncementSeen.objects.filter(pk=row.pk, **{f"{stamp}__isnull": True}).update(
                    **{stamp: timezone.now()}):
                return
    Announcement.objects.filter(pk=announcement.pk).update(**{field: F(field) + 1})
