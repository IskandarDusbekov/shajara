"""Admin panel: «Avlodlar tarixi». Confirm payments, check the history
blocks against sources, and watch the first weeks' numbers."""
import json

from django import forms
from django.contrib import messages
from django.db.models import Count, Q, Sum
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import avlod_ai, avlod_views, config
from .activity import log_activity
from .admin_views import _page, staff_required
from .models import AVLOD_STATUS_CHOICES, AvlodAiLog, AvlodPaket, AvlodTarixi, TarixBlok, TarixRasm


@staff_required
def orders(request):
    status = request.GET.get("holat", "")
    qs = AvlodTarixi.objects.select_related("tree", "user", "confirmed_by")
    if status in dict(AVLOD_STATUS_CHOICES):
        qs = qs.filter(status=status)
    else:
        status = ""
        qs = qs.exclude(status="free")
    counts = dict(AvlodTarixi.objects.values_list("status").annotate(n=Count("id")))
    opened = AvlodTarixi.objects.exclude(preview_opened_at=None).count()
    clicked = AvlodTarixi.objects.exclude(pay_clicked_at=None).count()
    paid = counts.get("paid", 0)
    steps = funnel_steps()
    blocks = TarixBlok.objects.all()
    single_income = AvlodTarixi.objects.filter(status="paid", paket=None).aggregate(s=Sum("amount"))["s"] or 0
    packs = AvlodPaket.objects.filter(status="paid")
    pack_income = packs.aggregate(s=Sum("amount"))["s"] or 0
    income = single_income + pack_income
    ai = AvlodAiLog.objects.aggregate(usd=Sum("cost_usd"), n=Count("id"), pt=Sum("prompt_tokens"),
                                      ct=Sum("completion_tokens"))
    rate = config.get("avlod_usd_rate")
    ai_usd = float(ai["usd"] or 0)
    ai_som = round(ai_usd * rate)
    ai_calls = ai["n"] or 0
    month = timezone.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    ai_month_usd = float(AvlodAiLog.objects.filter(created_at__gte=month).aggregate(s=Sum("cost_usd"))["s"] or 0)
    return render(request, "shajara/boshqaruv/avlod.html", {
        "section": "avlod", "page": _page(request, qs, 30), "status": status,
        "statuses": [(k, label, counts.get(k, 0)) for k, label in AVLOD_STATUS_CHOICES],
        "funnel": {"opened": opened, "clicked": clicked, "paid": paid,
                   "rate": round(100 * paid / opened, 1) if opened else 0,
                   "income": income},
        "money": {"single": single_income, "packs": pack_income, "income": income,
                  "ai_usd": round(ai_usd, 4), "ai_som": ai_som, "ai_calls": ai_calls,
                  "ai_each": round(ai_som / ai_calls) if ai_calls else 0,
                  "ai_tokens": (ai["pt"] or 0) + (ai["ct"] or 0),
                  "ai_month_som": round(ai_month_usd * rate), "net": income - ai_som,
                  "ai_share": round(100 * ai_som / income, 1) if income else 0,
                  "packs_sold": packs.count(),
                  "pack_uses": AvlodTarixi.objects.exclude(paket=None).count(),
                  "pack_slots": packs.aggregate(s=Sum("size"))["s"] or 0},
        "pakets": AvlodPaket.objects.exclude(status="paid").select_related("user", "tree")[:30],
        "paid_pakets": AvlodPaket.objects.filter(status="paid").select_related("user")[:20],
        "blocks_total": blocks.count(), "blocks_ok": sum(1 for b in blocks if b.is_verified),
        "is_open": config.get("avlod_open"), "price": avlod_views.price(), "ai_status": avlod_ai.status(),
        "ai_ready": avlod_ai.ready(),
        "steps": steps, "journey": journey(request.GET.get("bosqich", "")),
        "bosqich": request.GET.get("bosqich", ""),
        "promo": promo_info(),
    })


# The road from the free part to the book, one row a step; each count is
# families (trees), and each step links to the list of who is on it.
STEPS = [
    ("ochdi", "Bepul qismni ochdi", ~Q(preview_opened_at=None)),
    ("tolov", "To'lov sahifasiga o'tdi", ~Q(pay_clicked_at=None)),
    ("karta", "Karta raqamini ko'rdi", ~Q(card_seen_at=None)),
    ("chek", "Chek yubordi («to'ladim»)", ~Q(claimed_at=None) | Q(status="paid")),
    ("tolandi", "To'lov tasdiqlandi", Q(status="paid")),
    ("kitob", "Tarix kitobini (PDF) yasadi", ~Q(pdf_at=None)),
]
SIDE = [
    ("ketdi", "Kartani ko'rib, to'lamay ketdi", ~Q(card_seen_at=None) & Q(claimed_at=None) & ~Q(status="paid")),
    ("bekor", "To'lovni bekor qildi", ~Q(cancelled_at=None) & ~Q(status="paid")),
    ("rad", "To'lovi rad etildi", Q(status="rejected")),
    ("telegram", "Telegram xabaridan keldi", ~Q(tg_came_at=None)),
]


def funnel_steps():
    rows, first = [], None
    for key, label, q in STEPS + SIDE:
        n = AvlodTarixi.objects.filter(q).count()
        if first is None:
            first = n
        rows.append({"key": key, "label": label, "n": n, "side": (key, label, q) in SIDE,
                     "pct": round(100 * n / first) if first else 0})
    return rows


def journey(step):
    """Who is where: the latest families, each with the time of every step."""
    q = dict((k, q) for k, _, q in STEPS + SIDE).get(step, ~Q(preview_opened_at=None))
    return (AvlodTarixi.objects.filter(q).select_related("tree", "tree__owner", "user")
            .order_by("-updated_at")[:60])


def promo_info():
    from . import avlod_telegram
    from .models import Broadcast
    last = Broadcast.objects.filter(kind="avlod").order_by("-created_at").first()
    return {"audience": avlod_telegram.audience().count(), "last": last,
            "came": AvlodTarixi.objects.exclude(tg_came_at=None).count(),
            "site_ok": bool(avlod_telegram._site())}


@staff_required
@require_POST
def telegram_promo(request):
    """One press: every person gets their own photo and story by Telegram
    («sinov» sends only to the admin)."""
    from . import avlod_telegram
    only_me = request.POST.get("kimga") != "hamma"
    if not avlod_telegram._site():
        messages.error(request, "SITE_URL sozlanmagan — havolalar ishlamaydi.")
        return redirect("boshqaruv:avlod")
    broadcast = avlod_telegram.start(request.user, only_me=only_me)
    if broadcast is None:
        messages.error(request, "Sizning hisobingizga Telegram ulanmagan.")
    elif only_me:
        messages.success(request, "Sinov xabari Telegram'ingizga yuborildi." if broadcast.sent
                         else "Sinov yuborilmadi — xabarlar tarixida sababini ko'ring.")
    else:
        log_activity(request, "admin_avlod", detail=f"Telegram taklifi: {broadcast.total} kishiga")
        messages.success(request, f"{broadcast.total} kishiga yuborilmoqda. Natijasi «Xabarlar»da.")
    return redirect("boshqaruv:avlod")


@staff_required
@require_POST
def order_action(request, pk):
    rec = get_object_or_404(AvlodTarixi.objects.select_related("tree"), pk=pk)
    action = request.POST.get("action")
    if action == "confirm":
        if avlod_views.confirm(rec.pk, request.user) is None:
            messages.error(request, "Bu to'lov tasdiqlashni kutmayapti.")
        else:
            log_activity(request, "admin_avlod", tree=rec.tree, detail=f"tasdiqladi: {rec.amount} so'm")
            messages.success(request, f"Tasdiqlandi: «{rec.tree.name}». Bob yozildi, xaridorga xabar ketdi.")
    elif action == "reject" and rec.status in ("pending", "claimed"):
        avlod_views.reject(rec, request.user, request.POST.get("note", ""))
        log_activity(request, "admin_avlod", tree=rec.tree, detail="rad etdi")
        messages.success(request, "Rad etildi.")
    elif action == "rebuild" and rec.is_paid:
        avlod_views.rebuild(rec, drafts=config.get("avlod_drafts"))
        log_activity(request, "admin_avlod", tree=rec.tree, detail="bobni qayta yozdi")
        messages.success(request, "Bob qayta yozildi.")
    return redirect(request.POST.get("next") or "boshqaruv:avlod")


@staff_required
@require_POST
def paket_action(request, pk):
    paket = get_object_or_404(AvlodPaket, pk=pk)
    action = request.POST.get("action")
    if action == "confirm":
        if avlod_views.confirm_paket(paket.pk, request.user) is None:
            messages.error(request, "Bu paket tasdiqlashni kutmayapti.")
        else:
            log_activity(request, "admin_avlod", tree=paket.tree, detail=f"paketni tasdiqladi: {paket.size} ta, "
                                                                          f"{paket.amount} so'm")
            messages.success(request, f"{paket.size} talik paket tasdiqlandi, xaridorga xabar ketdi.")
    elif action == "reject" and paket.status in ("pending", "claimed"):
        avlod_views.reject_paket(paket, request.user, request.POST.get("note", ""))
        log_activity(request, "admin_avlod", detail="paketni rad etdi")
        messages.success(request, "Rad etildi.")
    return redirect("boshqaruv:avlod")


@staff_required
def paket_receipt(request, pk):
    return _file(get_object_or_404(AvlodPaket, pk=pk).receipt)


@staff_required
@require_POST
def rebuild_all(request):
    """After a block was corrected: every paid chapter is written again
    (the families' own free rebuild is not used up)."""
    n = 0
    for rec in AvlodTarixi.objects.filter(status="paid").select_related("tree", "tree__root_person"):
        avlod_views.rebuild(rec, drafts=config.get("avlod_drafts"))
        n += 1
    log_activity(request, "admin_avlod", detail=f"hamma boblarni qayta yozdi ({n})")
    messages.success(request, f"{n} ta bob qayta yozildi.")
    return redirect("boshqaruv:avlod_blocks")


@staff_required
def receipt(request, pk):
    return _file(get_object_or_404(AvlodTarixi, pk=pk).receipt)


def _file(receipt):
    if not receipt:
        raise Http404
    try:
        handle = receipt.open("rb")
    except (FileNotFoundError, OSError, ValueError):
        raise Http404
    name = receipt.name.lower()
    kind = ("application/pdf" if name.endswith(".pdf") else "image/png" if name.endswith(".png")
            else "image/webp" if name.endswith(".webp") else "image/jpeg")
    response = FileResponse(handle, content_type=kind)
    response["Content-Disposition"] = "inline"
    response["X-Content-Type-Options"] = "nosniff"
    return response


# ------------------------------------------------------------- blocks --

AGE_HELP = ("JSON. Voqea uchun kalitlar: unborn, 0-6, 7-17, 18-45_m, 18-45_f, 18-45, 46-65, 66+, any — har biriga "
            "jumlalar ro'yxati. Hudud uchun: village, district, region, guess, generic. Slotlar: {ism}, {yosh}, "
            "{joyda}, {yil}, {joy}; qo'shimcha: {ism+ga}.")


class BlockForm(forms.ModelForm):
    variants_json = forms.CharField(label="Variantlar", widget=forms.Textarea(attrs={"rows": 16}), required=False,
                                    help_text=AGE_HELP)
    mark_verified = forms.BooleanField(label="Men buni 2 ta manbadan tekshirdim", required=False)

    class Meta:
        model = TarixBlok
        fields = ["key", "kind", "title", "year_from", "year_to", "region", "weight", "text", "sources",
                  "verified_by", "is_active"]
        widgets = {"text": forms.Textarea(attrs={"rows": 6}), "sources": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["variants_json"].initial = json.dumps(self.instance.variants or {}, ensure_ascii=False, indent=2)

    def clean_variants_json(self):
        raw = (self.cleaned_data.get("variants_json") or "").strip() or "{}"
        try:
            data = json.loads(raw)
        except ValueError as e:
            raise forms.ValidationError(f"JSON xato: {e}")
        if not isinstance(data, dict) or not all(isinstance(v, list) and all(isinstance(x, str) for x in v)
                                                 for v in data.values()):
            raise forms.ValidationError("Har bir kalitga jumlalar ro'yxati bo'lsin: {\"7-17\": [\"...\"]}.")
        return data

    def clean(self):
        data = super().clean()
        if data.get("mark_verified"):
            sources = [x for x in (data.get("sources") or "").splitlines() if x.strip()]
            if len(sources) < 2:
                self.add_error("sources", "Tekshirilgan deb belgilash uchun kamida 2 ta manba yozing.")
            if not (data.get("verified_by") or "").strip():
                self.add_error("verified_by", "Kim tekshirganini yozing.")
        return data


@staff_required
def blocks(request):
    all_blocks = list(TarixBlok.objects.all())
    ok = sum(1 for b in all_blocks if b.is_verified)
    show = request.GET.get("holat", "")
    items = all_blocks
    if show == "draft":
        items = [b for b in items if not b.is_verified]
    elif show == "ok":
        items = [b for b in items if b.is_verified]
    return render(request, "shajara/boshqaruv/avlod_bloklar.html", {
        "section": "avlod", "blocks": items, "show": show,
        "total": len(all_blocks), "ok": ok, "drafts": len(all_blocks) - ok,
    })


@staff_required
def block_edit(request, pk=None):
    block = get_object_or_404(TarixBlok, pk=pk) if pk else TarixBlok()
    form = BlockForm(request.POST or None, instance=block)
    if request.method == "POST" and form.is_valid():
        b = form.save(commit=False)
        b.variants = form.cleaned_data["variants_json"]
        if form.cleaned_data.get("mark_verified"):
            b.verified_at = timezone.now()
        elif not b.verified_by.strip():
            b.verified_at = None
        b.save()
        log_activity(request, "admin_avlod", detail=f"blok: {b.key}")
        messages.success(request, "Saqlandi." + ("" if b.is_verified else " Blok hali tekshirilmagan deb turibdi."))
        return redirect("boshqaruv:avlod_blocks")
    return render(request, "shajara/boshqaruv/avlod_blok.html", {"section": "avlod", "form": form, "block": block})


# ------------------------------------------------------------- pictures --

class PictureForm(forms.ModelForm):
    class Meta:
        model = TarixRasm
        fields = ["image", "title", "role", "block", "region", "year_from", "year_to", "weight", "source",
                  "source_url", "license", "is_active"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["block"].queryset = TarixBlok.objects.filter(kind="voqea").order_by("year_from", "key")
        self.fields["block"].label_from_instance = lambda b: f"{b.years_label} · {b.title}"
        self.fields["image"].help_text = ("JPG yoki PNG, eni kamida 1600 px bo'lsa kitobda tiniq chiqadi. "
                                          "Rang shart emas: kitobda hammasi eski surat tusiga keltiriladi.")

    def clean(self):
        data = super().clean()
        if not data.get("block") and not data.get("year_from"):
            self.add_error("year_from", "Voqea (blok) yoki yillarni ko'rsating — rasm qaysi davrga tegishli?")
        if data.get("license") in ("cc", "ruxsat") and not (data.get("source") or "").strip():
            self.add_error("source", "Muallif yoki manbani yozing — kitobda rasm ostida ko'rsatiladi.")
        return data


@staff_required
def pictures(request):
    items = TarixRasm.objects.select_related("block")
    return render(request, "shajara/boshqaruv/avlod_rasmlar.html", {
        "section": "avlod", "pictures": items,
        "covers": items.filter(role="fon", is_active=True).count(),
        "inline": items.filter(role="bob", is_active=True).count(),
        "events_without": TarixBlok.objects.filter(kind="voqea", is_active=True, rasmlar=None).count(),
    })


@staff_required
def picture_edit(request, pk=None):
    pic = get_object_or_404(TarixRasm, pk=pk) if pk else TarixRasm()
    if request.method == "POST" and request.POST.get("ochirish") and pk:
        pic.delete()
        log_activity(request, "admin_avlod", detail=f"rasmni o'chirdi: {pic.title}")
        messages.success(request, "Rasm o'chirildi.")
        return redirect("boshqaruv:avlod_pictures")
    form = PictureForm(request.POST or None, request.FILES or None, instance=pic)
    if request.method == "POST" and form.is_valid():
        pic = form.save()
        log_activity(request, "admin_avlod", detail=f"rasm: {pic.title}")
        messages.success(request, "Saqlandi. To'langan boblarda ko'rinishi uchun ularni qayta yozing "
                                  "(Tarixiy bloklar → «Hamma boblarni qayta yozish»).")
        return redirect("boshqaruv:avlod_pictures")
    return render(request, "shajara/boshqaruv/avlod_rasm.html", {"section": "avlod", "form": form, "pic": pic})
