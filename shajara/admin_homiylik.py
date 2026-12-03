"""Admin panel: donations. Check the card, confirm what arrived, add money
that came another way. Every change goes to the activity log."""
from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from . import config, homiylik
from .activity import log_activity
from .admin_views import _page, staff_required
from .models import DONATION_STATUS_CHOICES, REGION_CHOICES, Donation, Sponsor

User = get_user_model()


class ManualDonationForm(forms.Form):
    amount = forms.IntegerField(label="Summa (so'm)", min_value=homiylik.MIN_AMOUNT, max_value=homiylik.MAX_AMOUNT)
    display_name = forms.CharField(label="Ism", max_length=100)
    username = forms.CharField(label="Sayt hisobi (username, ixtiyoriy)", max_length=150, required=False,
                               help_text="Kiritilsa, unga Telegram'dan rahmat boradi va «Asoschi homiy» raqami beriladi.")
    region = forms.ChoiceField(label="Viloyat", choices=REGION_CHOICES, required=False)
    family_name = forms.CharField(label="Oila", max_length=100, required=False)
    is_anonymous = forms.BooleanField(label="Ismi ko'rsatilmasin", required=False)
    note = forms.CharField(label="Izoh (faqat adminlar ko'radi)", max_length=300, required=False)

    def clean_username(self):
        name = (self.cleaned_data.get("username") or "").strip().lstrip("@")
        if not name:
            return None
        user = User.objects.filter(username__iexact=name).first()
        if user is None:
            raise forms.ValidationError("Bunday foydalanuvchi yo'q.")
        return user


@staff_required
def donation_list(request):
    status = request.GET.get("holat", "")
    qs = Donation.objects.select_related("user", "confirmed_by")
    if status in dict(DONATION_STATUS_CHOICES):
        qs = qs.filter(status=status)
    else:
        status = ""
        qs = qs.exclude(status="pending")   # unpaid forms are noise; see them with ?holat=pending
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(display_name__icontains=q) | Q(user__username__icontains=q) | Q(note__icontains=q))
    form = ManualDonationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        cd = form.cleaned_data
        d = homiylik.add_manual(request.user, cd["amount"], cd["display_name"], cd["region"], cd["family_name"],
                                cd["is_anonymous"], user=cd["username"], note=cd["note"])
        log_activity(request, "admin_donation", detail=f"qo'lda qo'shdi #{d.pk}: {d.amount} so'm — {d.display_name}")
        messages.success(request, _confirmed_text(d))
        return redirect("boshqaruv:donations")
    paid = Donation.objects.filter(status="paid")
    counts = dict(Donation.objects.values_list("status").annotate(n=Count("id")))
    return render(request, "shajara/boshqaruv/homiylik.html", {
        "section": "donations", "page": _page(request, qs, 30), "status": status, "q": q,
        "statuses": [(k, label, counts.get(k, 0)) for k, label in DONATION_STATUS_CHOICES], "form": form,
        "p": homiylik.progress(), "is_open": homiylik.is_open(), "card_set": bool(config.get("donat_card")),
        "kpi": {
            "all_time": paid.aggregate(s=Sum("amount"))["s"] or 0,
            "sponsors": Sponsor.objects.count(),
            "claimed": counts.get("claimed", 0),
        },
    })


def _confirmed_text(d):
    text = f"Tasdiqlandi: {homiylik.som(d.amount)} so'm — {d.public_name}."
    if getattr(d, "founder_number_given", None):
        text += f" Asoschi homiy #{d.founder_number_given}."
    if getattr(d, "closed_month", False):
        text += " Bu oyning xarajati to'liq yopildi!"
    return text


@staff_required
@require_POST
def donation_action(request, pk):
    d = get_object_or_404(Donation, pk=pk)
    action = request.POST.get("action")
    back = request.POST.get("next") or "boshqaruv:donations"
    if action == "confirm":
        done = homiylik.confirm(d.pk, request.user)
        if done is None:
            messages.error(request, "Bu donat tasdiqlashni kutmayapti.")
        else:
            log_activity(request, "admin_donation", detail=f"tasdiqladi #{d.pk}: {d.amount} so'm — {d.display_name}")
            messages.success(request, _confirmed_text(done))
    elif action in ("rejected", "refunded"):
        if homiylik.reject(d, request.user, action, request.POST.get("note", "")):
            log_activity(request, "admin_donation",
                         detail=f"{'rad etdi' if action == 'rejected' else 'qaytardi'} #{d.pk}: {d.amount} so'm")
            messages.success(request, "Saqlandi.")
        else:
            messages.error(request, "Faqat to'langan donatni qaytarish mumkin.")
    return redirect(back) if back.startswith("/") else redirect("boshqaruv:donations")
