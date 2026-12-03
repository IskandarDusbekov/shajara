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
    promo = forms.CharField(label="Telegram (reklama uchun, ixtiyoriy)", max_length=60, required=False,
                            help_text="Homiylar ro'yxatida ism yonida chiqadi. Nomaqbul bo'lsa, o'chirib qo'ying.")

    def clean_promo(self):
        value = homiylik.clean_promo(self.cleaned_data.get("promo"))
        if value is None:
            raise forms.ValidationError("Telegram username: @kanal_nomi (lotin harflari, 4–32 belgi).")
        return value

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
                                cd["is_anonymous"], user=cd["username"], note=cd["note"], promo=cd["promo"])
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


@staff_required
def donation_receipt(request, pk):
    """The receipt a donor attached — staff only, never cached by proxies."""
    from django.http import FileResponse, Http404
    d = get_object_or_404(Donation, pk=pk)
    if not d.receipt:
        raise Http404
    try:
        handle = d.receipt.open("rb")
    except (FileNotFoundError, OSError, ValueError):
        raise Http404
    name = d.receipt.name.lower()
    kind = ("application/pdf" if name.endswith(".pdf") else "image/png" if name.endswith(".png")
            else "image/webp" if name.endswith(".webp") else "image/jpeg")
    response = FileResponse(handle, content_type=kind)
    response["Content-Disposition"] = "inline"
    response["X-Content-Type-Options"] = "nosniff"
    return response


class EditDonationForm(ManualDonationForm):
    pass


@staff_required
def donation_edit(request, pk):
    d = get_object_or_404(Donation.objects.select_related("user"), pk=pk)
    initial = {"amount": d.amount, "display_name": d.display_name, "username": d.user.username if d.user else "",
               "region": d.region, "family_name": d.family_name, "is_anonymous": d.is_anonymous, "note": d.note,
               "promo": d.promo}
    form = EditDonationForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        cd = form.cleaned_data
        before = f"{d.amount} so'm, {d.display_name}, @{d.user.username if d.user else '-'}"
        d = homiylik.update(d, request.user, amount=cd["amount"], display_name=cd["display_name"],
                            user=cd["username"], region=cd["region"], family_name=cd["family_name"],
                            is_anonymous=cd["is_anonymous"], note=cd["note"], promo=cd["promo"])
        log_activity(request, "admin_donation",
                     detail=f"tahrirladi #{d.pk}: {before} → {d.amount} so'm, {d.display_name}")
        text = "Saqlandi."
        if d.founder_number_given:
            text += f" Asoschi homiy #{d.founder_number_given} berildi."
        messages.success(request, text)
        return redirect("boshqaruv:donations")
    return render(request, "shajara/boshqaruv/homiylik_edit.html", {"section": "donations", "d": d, "form": form})


class CashEntryForm(forms.Form):
    kind = forms.ChoiceField(label="Turi", choices=[("out", "Chiqim (xarajat)"), ("in", "Kirim (donatdan tashqari)")])
    amount = forms.IntegerField(label="Summa (so'm)", min_value=1, max_value=1_000_000_000)
    title = forms.CharField(label="Nima uchun", max_length=150,
                            widget=forms.TextInput(attrs={"placeholder": "Masalan: Server — dekabr"}))
    happened_on = forms.DateField(label="Sana", widget=forms.DateInput(attrs={"type": "date"}))


class CardForm(forms.Form):
    donat_card = forms.CharField(label="Karta raqami", max_length=40, required=False)
    donat_card_owner = forms.CharField(label="Karta egasi", max_length=100, required=False)
    donat_goal = forms.IntegerField(label="Oylik maqsad (so'm)", min_value=10_000, max_value=100_000_000)
    donat_on = forms.BooleanField(label="Homiylik sahifasi ochiq", required=False)


@staff_required
def cash(request):
    """The card: balance, card settings, entries that are not donations."""
    from django.utils import timezone
    from .models import CashEntry
    entry_form = CashEntryForm(request.POST if request.POST.get("form") == "entry" else None,
                               initial={"happened_on": timezone.localdate(), "kind": "out"})
    card_form = CardForm(request.POST if request.POST.get("form") == "card" else None, initial={
        k: config.get(k) for k in ("donat_card", "donat_card_owner", "donat_goal", "donat_on")})
    if request.method == "POST":
        if request.POST.get("form") == "entry" and entry_form.is_valid():
            cd = entry_form.cleaned_data
            e = CashEntry.objects.create(created_by=request.user, **cd)
            log_activity(request, "admin_donation", detail=f"kassa: {e}")
            messages.success(request, "Yozildi.")
            return redirect("boshqaruv:donation_cash")
        if request.POST.get("form") == "card" and card_form.is_valid():
            config.save(card_form.cleaned_data)
            homiylik.forget()
            log_activity(request, "admin_config", detail="homiylik: karta / maqsad")
            messages.success(request, "Saqlandi.")
            return redirect("boshqaruv:donation_cash")
        if request.POST.get("form") == "delete":
            e = CashEntry.objects.filter(pk=request.POST.get("pk")).first()
            if e:
                log_activity(request, "admin_donation", detail=f"kassadan o'chirdi: {e}")
                e.delete()
                messages.success(request, "O'chirildi.")
            return redirect("boshqaruv:donation_cash")
    return render(request, "shajara/boshqaruv/homiylik_kassa.html", {
        "section": "donations", "ledger": homiylik.ledger(), "entries": _page(request, CashEntry.objects.select_related("created_by"), 30),
        "entry_form": entry_form, "card_form": card_form, "p": homiylik.progress(),
    })
