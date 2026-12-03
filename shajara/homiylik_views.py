"""Homiylik pages: the bar and the form (/homiylik/), paying one donation
(/homiylik/<id>/) and the honour roll (/homiylar/). See homiylik.py."""
from collections import OrderedDict

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import config, homiylik
from .activity import log_activity
from .models import REGION_CHOICES, Donation, Sponsor


class DonateForm(forms.Form):
    preset = forms.ChoiceField(choices=[(str(a), homiylik.som(a)) for a in homiylik.PRESETS] + [("other", "Boshqa")],
                               initial=str(homiylik.PRESETS[1]), widget=forms.RadioSelect)
    other = forms.IntegerField(required=False, min_value=homiylik.MIN_AMOUNT, max_value=homiylik.MAX_AMOUNT,
                               widget=forms.NumberInput(attrs={"placeholder": "Summa, so'm", "inputmode": "numeric",
                                                               "step": "1000"}))
    display_name = forms.CharField(label="Ismingiz", max_length=100, required=False)
    region = forms.ChoiceField(label="Viloyat", choices=REGION_CHOICES, required=False)
    family_name = forms.CharField(label="Oila (ixtiyoriy)", max_length=100, required=False,
                                  widget=forms.TextInput(attrs={"placeholder": "Masalan: Toshmatovlar oilasi"}))
    is_anonymous = forms.BooleanField(label="Ismim ko'rsatilmasin («Bir homiy» deb chiqadi)", required=False)
    promo = forms.CharField(label="Telegram username yoki kanal (ixtiyoriy)", max_length=60, required=False,
                            widget=forms.TextInput(attrs={"placeholder": "@kanalingiz", "autocapitalize": "off"}))

    def clean_promo(self):
        value = homiylik.clean_promo(self.cleaned_data.get("promo"))
        if value is None:
            raise forms.ValidationError("Telegram username shunday bo'lsin: @kanal_nomi (lotin harflari, 4–32 belgi).")
        return value

    def clean(self):
        data = super().clean()
        if data.get("preset") == "other":
            if not data.get("other"):
                self.add_error("other", f"Summani yozing: {homiylik.som(homiylik.MIN_AMOUNT)} so'mdan "
                                        f"{homiylik.som(homiylik.MAX_AMOUNT)} so'mgacha.")
            data["amount"] = data.get("other")
        elif data.get("preset"):
            data["amount"] = int(data["preset"])
        return data


def _guard(request):
    if not homiylik.visible_to(request.user):
        raise Http404


def donate_view(request):
    _guard(request)
    form = known = None
    if request.user.is_authenticated:
        known = homiylik.remembered(request.user)
        form = DonateForm(request.POST or None, initial=known)
        if request.method == "POST" and form.is_valid():
            if not config.get("donat_card"):
                messages.error(request, "To'lov hozircha sozlanmagan. Birozdan keyin urinib ko'ring.")
                return redirect("homiylik")
            cd = form.cleaned_data
            d = homiylik.start(request.user, cd["amount"], cd["display_name"] or known["display_name"],
                               cd["region"], cd["family_name"], cd["is_anonymous"], cd["promo"])
            return redirect("homiylik_pay", pk=d.pk)
    sponsor = Sponsor.objects.filter(user=request.user).first() if request.user.is_authenticated else None
    return render(request, "shajara/site/homiylik.html", {
        "p": homiylik.progress(), "form": form, "sponsor": sponsor, "presets": homiylik.PRESETS,
        "known": known if request.user.is_authenticated else None,
        "is_preview": not homiylik.is_open(), "founder_min": config.get("donat_founder_min"),
    })


@login_required
def pay_view(request, pk):
    _guard(request)
    d = get_object_or_404(Donation, pk=pk, user=request.user)
    error = ""
    if request.method == "POST" and d.status == "pending":
        receipt = request.FILES.get("chek")
        error = homiylik.check_receipt(receipt)
        if not error:
            homiylik.claim(d, receipt)
            log_activity(request, "donation_claim", detail=f"#{d.pk} {d.amount} so'm")
            return redirect("homiylik_pay", pk=d.pk)
    from .models import TelegramAccount
    has_tg = TelegramAccount.objects.filter(user=request.user).exists()
    return render(request, "shajara/site/homiylik_pay.html", {
        "d": d, "error": error, "tg_link": homiylik.receipt_link(d) if has_tg else "", "card": config.get("donat_card"), "card_owner": config.get("donat_card_owner"),
        "sponsor": Sponsor.objects.filter(user=request.user).first(),
    })


@login_required
@require_POST
def cancel_view(request, pk):
    _guard(request)
    d = get_object_or_404(Donation, pk=pk, user=request.user, status="pending")
    d.delete()
    return redirect("homiylik")


def honor_view(request):
    _guard(request)
    founders = list(Sponsor.objects.exclude(founder_number=None).order_by("founder_number"))
    months = OrderedDict()
    for d in Donation.objects.filter(status="paid").select_related("user").order_by("-paid_at"):
        key = timezone.localtime(d.paid_at).date().replace(day=1) if d.paid_at else None
        months.setdefault(key, []).append(d)
    month_rows = [{"label": f"{homiylik.month_name(k).capitalize()} {k.year}", "donations": v,
                   "first": v[-1], "total": sum(x.amount for x in v)} for k, v in months.items() if k]
    return render(request, "shajara/site/homiylar.html", {
        "founders": founders, "empty_seats": range(max(0, homiylik.FOUNDER_SEATS - len(founders))),
        "months": month_rows, "p": homiylik.progress(),
    })


@login_required
def status_view(request, pk):
    """Polled by the pay page while the donor sends the receipt in Telegram."""
    from django.http import JsonResponse
    d = get_object_or_404(Donation, pk=pk, user=request.user)
    return JsonResponse({"status": d.status})
