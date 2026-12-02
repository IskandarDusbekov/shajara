"""Admin panel: Telegram messages, automatic reminders and on-site notices."""
from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from . import messaging, telegram_bot
from .activity import log_activity
from .admin_views import _page, staff_required
from .models import (
    REGION_CHOICES, USER_ROLE_CHOICES, Announcement, Broadcast, SiteSetting, TelegramAccount,
)

User = get_user_model()


# ------------------------------------------------------------ broadcasts --

@staff_required
def broadcast_list(request):
    kind = request.GET.get("tur", "")
    qs = Broadcast.objects.select_related("created_by")
    if kind in dict(Broadcast.KIND_CHOICES):
        qs = qs.filter(kind=kind)
    linked = TelegramAccount.objects.filter(user__is_active=True)
    return render(request, "shajara/boshqaruv/xabarlar.html", {
        "section": "broadcasts", "page": _page(request, qs, 25), "kind": kind,
        "bot_on": telegram_bot.enabled(),
        "stats": {
            "linked": linked.count(),
            "blocked": linked.filter(blocked_at__isnull=False).count(),
            "sent_total": Broadcast.objects.filter(kind="broadcast").count(),
            "sending": Broadcast.objects.filter(status="sending").count(),
        },
    })


class BroadcastForm(forms.Form):
    title = forms.CharField(label="Ichki nom (faqat sizga ko'rinadi)", max_length=120, required=False,
                            widget=forms.TextInput(attrs={"placeholder": "Masalan: Yangi imkoniyat — dekabr"}))
    text = forms.CharField(label="Xabar matni", max_length=messaging.MAX_TEXT,
                           widget=forms.Textarea(attrs={"rows": 8, "placeholder": "Assalomu alaykum, {ism}!\n\n…"}),
                           help_text="{ism} — odamning ismi bilan almashadi. **so'z** — qalin bo'lib chiqadi. "
                                     "Havolalar o'zi bosiladigan bo'ladi.")
    button_text = forms.CharField(label="Tugma matni (ixtiyoriy)", max_length=40, required=False,
                                  widget=forms.TextInput(attrs={"placeholder": "Saytga kirish"}))
    button_url = forms.URLField(label="Tugma havolasi", required=False,
                                widget=forms.URLInput(attrs={"placeholder": "https://e-shajara.uz/shajaralarim/"}))

    def clean(self):
        data = super().clean()
        if bool(data.get("button_text")) != bool(data.get("button_url")):
            raise forms.ValidationError("Tugma uchun matn ham, havola ham kerak (yoki ikkalasini bo'sh qoldiring).")
        return data


@staff_required
def broadcast_new(request):
    form = BroadcastForm(request.POST or None)
    audience = messaging.clean_audience(request.POST if request.method == "POST" else request.GET)
    count = messaging.audience_users(audience).count()
    if request.method == "POST" and form.is_valid():
        action = request.POST.get("action")
        data = form.cleaned_data
        if action == "test":
            ok, note = messaging.send_test(request.user, data["text"], data["button_text"], data["button_url"])
            (messages.success if ok else messages.error)(request, note)
        elif action == "send":
            if not telegram_bot.enabled():
                messages.error(request, "Bot ulanmagan — «Tizim holati»da Telegram'ni tekshiring.")
            elif not count:
                messages.error(request, "Tanlangan shartlarga mos, Telegram'i ulangan odam yo'q.")
            else:
                broadcast = Broadcast.objects.create(
                    kind="broadcast", title=data["title"], text=data["text"], audience=audience,
                    button_text=data["button_text"], button_url=data["button_url"], created_by=request.user,
                )
                messaging.start(broadcast, messaging.audience_users(audience))
                log_activity(request, "admin_broadcast", detail=f"#{broadcast.pk}: {broadcast.total} kishiga")
                messages.success(request, f"Yuborish boshlandi: {broadcast.total} kishi.")
                return redirect("boshqaruv:broadcast_detail", pk=broadcast.pk)
    return render(request, "shajara/boshqaruv/xabar_yangi.html", {
        "section": "broadcasts", "form": form, "audience": audience, "count": count,
        "regions": REGION_CHOICES, "roles": USER_ROLE_CHOICES, "bot_on": telegram_bot.enabled(),
        "has_tg": TelegramAccount.objects.filter(user=request.user).exists(),
    })


@staff_required
def broadcast_detail(request, pk):
    broadcast = get_object_or_404(Broadcast.objects.select_related("created_by"), pk=pk)
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "stop":
            messaging.stop(broadcast)
            messages.success(request, "Yuborish to'xtatildi.")
        elif action == "resume" and broadcast.deliveries.filter(status__in=["pending", "sending"]).exists():
            messaging.resume(broadcast)
            messages.success(request, "Yuborish davom ettirildi.")
        elif action == "retry_failed":
            n = broadcast.deliveries.filter(status="failed").update(status="pending", error="")
            if n:
                messaging.resume(broadcast)
                messages.success(request, f"Xato bo'lgan {n} ta xabar qayta yuborilmoqda.")
        return redirect("boshqaruv:broadcast_detail", pk=broadcast.pk)

    status = request.GET.get("holat", "")
    deliveries = broadcast.deliveries.select_related("user", "user__profile").order_by("-sent_at", "pk")
    if status in ("sent", "blocked", "failed", "pending"):
        deliveries = deliveries.filter(status=status)
    left = broadcast.deliveries.filter(status__in=["pending", "sending"]).count()
    return render(request, "shajara/boshqaruv/xabar.html", {
        "section": "broadcasts", "b": broadcast, "page": _page(request, deliveries, 50), "status": status,
        "left": left, "stuck": messaging.is_stuck(broadcast),
        "live": broadcast.status == "sending" and not messaging.is_stuck(broadcast),
    })


# ------------------------------------------------------------- reminders --

class ReminderForm(forms.ModelForm):
    class Meta:
        model = SiteSetting
        fields = ["remind_start_on", "remind_start_text", "remind_idle_on", "remind_idle_days", "remind_idle_text"]
        widgets = {"remind_start_text": forms.Textarea(attrs={"rows": 4}),
                   "remind_idle_text": forms.Textarea(attrs={"rows": 4})}
        help_texts = {
            "remind_start_on": "Ro'yxatdan o'tganiga 1–7 kun bo'lgan, o'zidan boshqa hech kimni qo'shmaganlarga — bir marta.",
            "remind_idle_on": "Avval shajara tuzgan (2+ shaxs), lekin shuncha kundan beri kirmaganlarga — oyiga ko'pi bilan bir marta.",
            "remind_idle_days": "Kamida 3.",
        }


@staff_required
def reminders(request):
    cfg, _ = SiteSetting.objects.get_or_create(pk=1)
    form = ReminderForm(request.POST or None, instance=cfg)
    if request.method == "POST":
        action = request.POST.get("action", "save")
        if action == "save" and form.is_valid():
            form.save()
            from django.core.cache import cache
            cache.delete("site-setting")
            log_activity(request, "admin_reminders", detail="Eslatma sozlamalari saqlandi")
            messages.success(request, "Saqlandi. Eslatmalar har kuni soat 11:00 da avtomatik yuboriladi.")
            return redirect("boshqaruv:reminders")
        if action in messaging.REMINDERS:
            done = messaging.run_reminders(only=action, created_by=request.user)
            if action not in done:
                messages.error(request, "Bu eslatma o'chiq yoki bot ulanmagan — avval yoqib, saqlang.")
            else:
                log_activity(request, "admin_broadcast", detail=f"Eslatma «{messaging.REMINDERS[action]}»: {done[action]} kishiga")
                messages.success(request, f"«{messaging.REMINDERS[action]}» eslatmasi {done[action]} kishiga yuborilmoqda.")
            return redirect("boshqaruv:reminders")
    return render(request, "shajara/boshqaruv/eslatmalar.html", {
        "section": "reminders", "form": form, "bot_on": telegram_bot.enabled(),
        "candidates": {k: messaging.reminder_candidates(k, cfg).count() for k in messaging.REMINDERS},
        "history": Broadcast.objects.filter(kind="reminder")[:20],
    })


# --------------------------------------------------------- announcements --

class AnnouncementForm(forms.ModelForm):
    class Meta:
        model = Announcement
        fields = ["title", "text", "link_text", "link_url", "style", "tone", "audience", "region", "role",
                  "starts_at", "ends_at", "dismissible", "is_active"]
        widgets = {
            "text": forms.Textarea(attrs={"rows": 4}),
            "starts_at": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
            "ends_at": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
        }
        help_texts = {"starts_at": "Bo'sh — darhol.", "ends_at": "Bo'sh — o'chirmaguningizcha.",
                      "dismissible": "O'chirilsa, odam yopa olmaydi (muhim ogohlantirishlar uchun)."}

    def clean_link_url(self):
        url = self.cleaned_data["link_url"].strip()
        if url and not (url.startswith("/") or url.startswith("https://") or url.startswith("http://")):
            raise forms.ValidationError("https:// bilan boshlanadigan havola yoki / bilan boshlanadigan sayt yo'li kiriting.")
        return url

    def clean(self):
        data = super().clean()
        if bool(data.get("link_text")) != bool(data.get("link_url")):
            self.add_error("link_url", "Tugma uchun matn ham, havola ham kerak.")
        if data.get("starts_at") and data.get("ends_at") and data["ends_at"] <= data["starts_at"]:
            self.add_error("ends_at", "Tugash vaqti boshlanishdan keyin bo'lsin.")
        return data


@staff_required
def announcement_list(request):
    if request.method == "POST":
        a = get_object_or_404(Announcement, pk=request.POST.get("pk"))
        action = request.POST.get("action")
        if action == "toggle":
            a.is_active = not a.is_active
            a.save(update_fields=["is_active"])
            messages.success(request, f"«{a.title}» {'yoqildi' if a.is_active else 'o‘chirildi'}.")
        elif action == "delete":
            a.delete()
            messages.success(request, "E'lon o'chirib tashlandi.")
        messaging.forget_live()
        log_activity(request, "admin_announcement", detail=f"{action}: {a.title}")
        return redirect("boshqaruv:announcements")
    items = Announcement.objects.select_related("created_by")
    return render(request, "shajara/boshqaruv/elonlar.html", {
        "section": "announcements", "items": items,
        "live": sum(1 for a in items if a.state == "live"),
    })


@staff_required
def announcement_edit(request, pk=None):
    item = get_object_or_404(Announcement, pk=pk) if pk else None
    form = AnnouncementForm(request.POST or None, instance=item)
    if request.method == "POST" and form.is_valid():
        a = form.save(commit=False)
        if item is None:
            a.created_by = request.user
        a.save()
        messaging.forget_live()
        log_activity(request, "admin_announcement", detail=f"{'Yangi' if item is None else 'Tahrir'}: {a.title}")
        messages.success(request, "E'lon saqlandi. Saytda 1 daqiqa ichida ko'rinadi." if a.state == "live"
                         else "E'lon saqlandi.")
        return redirect("boshqaruv:announcements")
    return render(request, "shajara/boshqaruv/elon_form.html", {
        "section": "announcements", "form": form, "item": item,
    })


# ------------------------------------------------- one person (user page) --

@staff_required
@require_POST
def user_message(request, pk):
    member = get_object_or_404(User, pk=pk)
    text = (request.POST.get("text") or "").strip()
    if not text:
        messages.error(request, "Xabar matni bo'sh.")
    elif not telegram_bot.enabled():
        messages.error(request, "Bot ulanmagan — «Tizim holati»da Telegram'ni tekshiring.")
    else:
        b = messaging.send_personal(request.user, member, text[:messaging.MAX_TEXT])
        if b is None:
            messages.error(request, "Bu foydalanuvchiga Telegram ulanmagan.")
        else:
            d = b.deliveries.first()
            log_activity(request, "admin_message", detail=f"{member.username}: {d.get_status_display()}")
            if d.status == "sent":
                messages.success(request, f"Xabar {member.username}ga Telegram orqali yetkazildi.")
            elif d.status == "blocked":
                messages.error(request, f"{member.username} botni bloklagan — xabar yetmadi.")
            else:
                messages.error(request, f"Xabar yuborilmadi: {d.error}")
    return redirect("boshqaruv:user_detail", pk=member.pk)
