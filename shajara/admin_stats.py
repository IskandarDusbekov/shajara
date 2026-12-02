"""Admin panel → Statistika: active users, time on site, retention,
the sign-up funnel, people about to drift away, and sections used."""
from collections import Counter, defaultdict
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.db.models import Avg, Count, Max, Sum
from django.shortcuts import redirect, render
from django.utils import timezone

from . import messaging, telegram_bot
from .activity import log_activity
from .admin_views import _count_of, staff_required
from .models import (
    ACTIVITY_CHOICES, ActivityLog, Broadcast, Person, SiteSetting, TreeInvite, TreeMember, UserDay,
)
from .tracking import section_label

User = get_user_model()
ACTION_LABELS = dict(ACTIVITY_CHOICES)
PERIODS = {"30": 30, "90": 90, "365": 365, "all": None}
CHURN_MIN, CHURN_MAX = 14, 180


def _pct(part, whole):
    return round(part * 100 / whole) if whole else 0


def _daily(days):
    """Last `days` days: active people, new sign-ups, average minutes."""
    today = timezone.localdate()
    start = today - timedelta(days=days - 1)
    active = {r["date"]: r for r in UserDay.objects.filter(date__gte=start).values("date")
              .annotate(n=Count("user", distinct=True), sec=Sum("seconds"))}
    joined = Counter(timezone.localdate(d) for d in
                     User.objects.filter(date_joined__date__gte=start).values_list("date_joined", flat=True))
    rows = []
    for i in range(days):
        d = start + timedelta(days=i)
        a = active.get(d, {})
        n = a.get("n", 0)
        rows.append({"date": d, "active": n, "new": joined.get(d, 0),
                     "minutes": round((a.get("sec") or 0) / 60 / n) if n else 0})
    peak = max([r["active"] for r in rows] + [r["new"] for r in rows] + [1])
    for r in rows:
        r["active_pct"] = round(r["active"] * 100 / peak)
        r["new_pct"] = round(r["new"] * 100 / peak)
    return rows


def _retention():
    """Of the people who joined in the last 120 days (and are old enough to
    tell), how many came back on day 1, in week 2 (days 7–13), in month 2
    (days 30–59). Plus a weekly cohort table."""
    today = timezone.localdate()
    since = today - timedelta(days=120)
    joined = {u: timezone.localdate(d) for u, d in
              User.objects.filter(date_joined__date__gte=since).values_list("pk", "date_joined")}
    active = defaultdict(set)
    for u, d in UserDay.objects.filter(user_id__in=list(joined)).values_list("user_id", "date"):
        active[u].add(d)

    windows = [("1-kun", 1, 1), ("7-kun", 7, 13), ("30-kun", 30, 59)]
    summary = []
    for label, lo, hi in windows:
        eligible = [u for u, j in joined.items() if j + timedelta(days=lo) <= today]
        back = [u for u in eligible if any(lo <= (d - joined[u]).days <= hi for d in active[u])]
        summary.append({"label": label, "eligible": len(eligible), "back": len(back),
                        "pct": _pct(len(back), len(eligible))})

    monday = today - timedelta(days=today.weekday())
    cohorts = []
    for w in range(7, -1, -1):
        start = monday - timedelta(weeks=w)
        members = [u for u, j in joined.items() if start <= j < start + timedelta(days=7)]
        cells = []
        for k in range(w + 1):  # the oldest cohort has the most weeks behind it
            ws = start + timedelta(weeks=k)
            n = sum(1 for u in members if any(ws <= d < ws + timedelta(days=7) for d in active[u]))
            cells.append({"pct": _pct(n, len(members)), "n": n})
        cohorts.append({"start": start, "size": len(members), "cells": cells})
    return summary, cohorts


def _funnel(since):
    users = User.objects.filter(is_active=True)
    if since:
        users = users.filter(date_joined__gte=since)
    people = users.annotate(n=_count_of(Person, "added_by"))
    ids = users.values("pk")
    steps = [
        ("Ro'yxatdan o'tdi", users.count()),
        ("Kamida 1 qarindosh qo'shdi", people.filter(n__gte=2).count()),
        ("5+ shaxs kiritdi", people.filter(n__gte=5).count()),
        ("20+ shaxs kiritdi", people.filter(n__gte=20).count()),
        ("Qarindoshini taklif qildi", TreeInvite.objects.filter(created_by__in=ids)
         .values("created_by").distinct().count()),
        ("Qarindoshi qo'shildi", TreeMember.objects.filter(tree__owner__in=ids)
         .values("tree__owner").distinct().count()),
    ]
    top = steps[0][1] or 1
    out, prev = [], None
    for label, n in steps:
        out.append({"label": label, "n": n, "pct": _pct(n, top), "step_pct": _pct(n, prev) if prev else 100})
        prev = n or None
    return out


def churn_risk(limit=60):
    """Used to be active (3+ days on the site or 5+ people added), now away
    for CHURN_MIN–CHURN_MAX days. Most invested first."""
    today = timezone.localdate()
    rows = (UserDay.objects.values("user").annotate(days=Count("id"), last=Max("date"))
            .filter(last__lte=today - timedelta(days=CHURN_MIN), last__gte=today - timedelta(days=CHURN_MAX)))
    last = {r["user"]: r for r in rows}
    users = (User.objects.filter(pk__in=list(last), is_active=True)
             .select_related("profile", "telegram").annotate(people=_count_of(Person, "added_by")))
    picked = []
    for u in users:
        info = last[u.pk]
        if info["days"] >= 3 or u.people >= 5:
            u.active_days, u.last_day = info["days"], info["last"]
            u.away = (today - info["last"]).days
            picked.append(u)
    picked.sort(key=lambda u: (-u.people, -u.active_days))
    return picked[:limit]


@staff_required
def stats(request):
    if request.method == "POST" and request.POST.get("action") == "remind":
        return _remind_churned(request)

    period = request.GET.get("davr", "90")
    days = PERIODS.get(period, 90)
    since = timezone.now() - timedelta(days=days) if days else None
    today = timezone.localdate()

    def active_since(n):
        return UserDay.objects.filter(date__gt=today - timedelta(days=n)).values("user").distinct().count()

    dau, wau, mau = active_since(1), active_since(7), active_since(30)
    week = UserDay.objects.filter(date__gt=today - timedelta(days=7))
    week_avg = week.aggregate(sec=Avg("seconds"), pages=Avg("pages"))
    returning = (week.filter(user__date_joined__date__lt=today - timedelta(days=7))
                 .values("user").distinct().count())
    kpi = {
        "dau": dau, "wau": wau, "mau": mau, "stickiness": _pct(dau, mau),
        "minutes": round((week_avg["sec"] or 0) / 60, 1), "pages": round(week_avg["pages"] or 0, 1),
        "returning": returning, "returning_pct": _pct(returning, wau),
        "new_7": User.objects.filter(date_joined__date__gt=today - timedelta(days=7)).count(),
    }

    sections = Counter()
    for row in UserDay.objects.filter(date__gt=today - timedelta(days=30)).values_list("sections", flat=True):
        sections.update(row or {})
    top_sections = sections.most_common(10)
    peak = top_sections[0][1] if top_sections else 1
    sections_list = [{"label": section_label(k), "n": n, "pct": round(n * 100 / peak)} for k, n in top_sections]

    hours = Counter(timezone.localtime(t).hour for t in
                    UserDay.objects.filter(date__gt=today - timedelta(days=30)).values_list("first_seen", flat=True))
    hpeak = max(hours.values(), default=0) or 1
    hours_list = [{"h": h, "n": hours.get(h, 0), "pct": round(hours.get(h, 0) * 100 / hpeak)} for h in range(24)]

    retention, cohorts = _retention()
    return render(request, "shajara/boshqaruv/statistika.html", {
        "section": "stats", "kpi": kpi, "daily": _daily(30), "retention": retention, "cohorts": cohorts,
        "funnel": _funnel(since), "period": period, "churn": churn_risk(), "sections": sections_list,
        "hours": hours_list, "bot_on": telegram_bot.enabled(),
        "churn_min": CHURN_MIN, "churn_max": CHURN_MAX,
    })


def _remind_churned(request):
    ids = [int(x) for x in request.POST.getlist("user") if x.isdigit()]
    users = messaging.audience_users({"users": ids})
    if not telegram_bot.enabled():
        messages.error(request, "Bot ulanmagan — «Tizim holati»da Telegram'ni tekshiring.")
    elif not users.exists():
        messages.error(request, "Tanlanganlar orasida Telegram'i ulangan odam yo'q.")
    else:
        cfg = SiteSetting.load()
        broadcast = Broadcast.objects.create(
            kind="reminder", reminder_key="manual", title="Eslatma: ketish xavfidagilar",
            text=cfg.remind_idle_text or "{ism}, shajarangiz sizni kutyapti!", audience={"users": ids},
            button_text="Saytga kirish", button_url=f"{telegram_bot._site()}/shajaralarim/", created_by=request.user,
        )
        messaging.start(broadcast, users)
        log_activity(request, "admin_broadcast", detail=f"Ketish xavfidagilarga eslatma: {broadcast.total} kishi")
        messages.success(request, f"Eslatma {broadcast.total} kishiga yuborilmoqda.")
        return redirect("boshqaruv:broadcast_detail", pk=broadcast.pk)
    return redirect("boshqaruv:stats")


def user_timeline(member, days=30):
    """For the user page: their recent days and what they did each day."""
    rows = list(UserDay.objects.filter(user=member)[:days])
    if not rows:
        return {"days": [], "summary": None}
    actions = defaultdict(Counter)
    oldest = rows[-1].date
    for action, at in (ActivityLog.objects.filter(user=member, created_at__date__gte=oldest).exclude(action="email_failed")
                       .values_list("action", "created_at")):
        actions[timezone.localdate(at)][action] += 1
    for r in rows:
        r.actions = [(ACTION_LABELS.get(a, a), n) for a, n in actions[r.date].most_common(4)]
        r.top_sections = [section_label(k) for k, _ in Counter(r.sections or {}).most_common(3)]
    total = UserDay.objects.filter(user=member).aggregate(n=Count("id"), sec=Sum("seconds"), last=Max("date"))
    joined = timezone.localdate(member.date_joined)
    returned = UserDay.objects.filter(user=member, date__gt=joined).count()
    today = timezone.localdate()
    summary = {
        "active_days": total["n"], "minutes": round((total["sec"] or 0) / 60),
        "avg_minutes": round((total["sec"] or 0) / 60 / total["n"]) if total["n"] else 0,
        "last": total["last"], "away": (today - total["last"]).days if total["last"] else None,
        "returned": returned,
        "people": Person.objects.filter(added_by=member).count(),
        "people_30": Person.objects.filter(added_by=member, created_at__gte=timezone.now() - timedelta(days=30)).count(),
    }
    return {"days": rows, "summary": summary}
