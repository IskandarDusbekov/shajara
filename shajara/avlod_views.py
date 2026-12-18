"""«Avlodlar tarixi» pages: the questionnaire and the free part, paying
(card + receipt, staff confirm, as in homiylik), and the whole chapter.
See avlod.py for how the chapter is written."""
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import F
from django.http import Http404, HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import avlod, avlod_ai, config, homiylik
from .activity import log_activity
from .models import REGION_CHOICES, AvlodPaket, AvlodTarixi, Tree
from .tree import tree_role
from .views import note_staff_view, private_response

WAR_CHOICES = [("", "— tanlanmagan —"), ("ha", "Ha, bor"), ("yoq", "Yo'q"), ("bilmayman", "Bilmayman")]


class QuestionsForm(forms.Form):
    region = forms.ChoiceField(label="Oila asosan qaysi viloyatdan?", choices=REGION_CHOICES, required=False)
    district = forms.CharField(label="Tumani", max_length=100, required=False,
                               widget=forms.TextInput(attrs={"placeholder": "Masalan: Urgut tumani"}))
    village = forms.CharField(label="Qishloq yoki mahalla", max_length=150, required=False,
                              widget=forms.TextInput(attrs={"placeholder": "Masalan: Qorasuv qishlog'i"}))
    urug = forms.CharField(label="Urug'ingizni bilasizmi?", max_length=100, required=False,
                           help_text="Hozircha bobga yozilmaydi: urug' bloklari tarixchi tekshirgach qo'shiladi.")
    kasb = forms.CharField(label="Bobolaringiz asosan qanday kasb qilgan?", max_length=100, required=False,
                           widget=forms.TextInput(attrs={"placeholder": "Masalan: dehqon, temirchi"}))
    urush = forms.ChoiceField(label="Urushda qatnashgan ajdod bormi?", choices=WAR_CHOICES, required=False)
    oldest_year = forms.IntegerField(label="Eng keksa ajdodingiz taxminan qaysi yilda tug'ilgan?", required=False,
                                     min_value=1700, max_value=2025,
                                     widget=forms.NumberInput(attrs={"placeholder": "Masalan: 1880"}))

    def clean(self):
        data = super().clean()
        return {k: (v.strip() if isinstance(v, str) else v) for k, v in data.items() if v not in ("", None)}


def is_open_to(user):
    return config.get("avlod_open") or bool(getattr(user, "is_staff", False))


def drafts_for(user):
    return config.get("avlod_drafts") or bool(getattr(user, "is_staff", False))


def price():
    """The launch price for the first buyers, then the full one."""
    seats = config.get("avlod_launch_seats")
    if seats and AvlodTarixi.objects.filter(status="paid").count() < seats:
        return config.get("avlod_launch_price")
    return config.get("avlod_price")


PACKS = (2, 3, 5)
REBUILD_PAUSE = 60          # seconds between two free updates of one chapter


def pack_price(size):
    return config.get(f"avlod_pack{size}_price")


def offers():
    """The choices on the payment page: this tree alone, or a package."""
    one = price()
    out = [{"size": 1, "price": one, "each": one, "save": 0}]
    for n in PACKS:
        total = pack_price(n)
        out.append({"size": n, "price": total, "each": total // n, "save": max(0, n * one - total)})
    return out


def open_paket(user):
    """The user's paid package with a use left (the oldest first), or None."""
    if not getattr(user, "is_authenticated", False):
        return None
    for paket in AvlodPaket.objects.filter(user=user, status="paid").order_by("paid_at", "pk"):
        if paket.left:
            return paket
    return None


def uses_left(user):
    if not getattr(user, "is_authenticated", False):
        return 0
    return sum(p.left for p in AvlodPaket.objects.filter(user=user, status="paid"))


def _tree(request, tree_key):
    """The family tree, for its members (and staff); None otherwise."""
    if not is_open_to(request.user):
        raise Http404
    tree = get_object_or_404(Tree.objects.select_related("root_person", "owner"), public_id=tree_key)
    if tree.is_learning:
        raise Http404
    if tree_role(request.user, tree) is None and not request.user.is_staff:
        return None
    note_staff_view(request, tree)
    return tree


def _record(tree, user):
    rec, _ = AvlodTarixi.objects.get_or_create(tree=tree, defaults={"user": user})
    return rec


def rebuild(rec, drafts=False):
    """Write the chapter from the template at once; the AI pass (which can
    take a minute or two) runs after, in the background, and replaces it
    only if nobody rebuilt the chapter in the meantime."""
    content = avlod.apply_edits(avlod.build(rec.tree, rec.answers, drafts=drafts), rec.edits)
    polish = rec.is_paid and avlod_ai.ready()      # the free part is never sent anywhere
    if polish:
        content["ai"] = {"pending": True, "model": config.get("avlod_ai_model")}
    rec.content = content
    rec.generated_at = timezone.now()
    rec.save(update_fields=["content", "generated_at", "updated_at"])
    if polish:
        _later(_polish, rec.pk, rec.generated_at)
    return rec.content


def _later(fn, *args):
    import threading
    from django.conf import settings
    if getattr(settings, "BACKGROUND_TASKS", False):
        threading.Thread(target=_in_thread, args=(fn, *args), daemon=True, name="avlod-ai").start()
    else:
        fn(*args)


def _in_thread(fn, *args):
    from django.db import close_old_connections
    try:
        fn(*args)
    except Exception:
        import logging
        logging.getLogger(__name__).exception("avlod AI pass failed")
    finally:
        close_old_connections()


def _polish(pk, stamp):
    rec = AvlodTarixi.objects.select_related("tree", "tree__root_person").filter(pk=pk).first()
    if rec is None or not rec.content:
        return
    content = dict(rec.content)
    content.pop("ai", None)
    content = avlod_ai.polish(content, rec.tree, rec.answers)
    avlod_ai.log_call(rec, content)
    # corrections made while the AI was thinking still win
    edits = AvlodTarixi.objects.filter(pk=pk).values_list("edits", flat=True).first() or {}
    content = avlod.apply_edits(avlod.ensure_ids(content), edits)
    # only if the chapter was not written again while the AI was thinking
    AvlodTarixi.objects.filter(pk=pk, generated_at=stamp).update(content=content, updated_at=timezone.now())


@login_required
def avlod_view(request, tree_key):
    tree = _tree(request, tree_key)
    if tree is None:
        return HttpResponseForbidden("Bu shajara sizga ko'rinmaydi.")
    rec = _record(tree, request.user)
    form = QuestionsForm(request.POST or None, initial=rec.answers)
    if request.method == "POST":
        if form.is_valid():
            rec.answers = form.cleaned_data
            rec.save(update_fields=["answers", "updated_at"])
            if rec.is_paid:
                messages.success(request, "Javoblar saqlandi. Bobga qo'shish uchun «Bobni yangilash»ni bosing.")
            return redirect("avlod", tree_key=tree.url_key)
    if not rec.preview_opened_at:
        rec.preview_opened_at = timezone.now()
        rec.save(update_fields=["preview_opened_at"])
        log_activity(request, "avlod_view", tree=tree, detail=tree.name)
    if request.GET.get("tg") and not rec.tg_came_at:
        rec.tg_came_at = timezone.now()
        rec.save(update_fields=["tg_came_at"])
        log_activity(request, "avlod_tg", tree=tree, detail=tree.name)

    if rec.is_paid:
        content = rec.content or rebuild(rec, drafts_for(request.user))
        sections = [dict(s, locked=False) for s in content["sections"]]
    elif request.user.is_staff:                    # free for the admins: the whole chapter, no payment
        content = avlod.build(tree, rec.answers, drafts=drafts_for(request.user))
        sections = [dict(s, locked=False) for s in content["sections"]]
    else:
        content = avlod.build(tree, rec.answers, drafts=drafts_for(request.user))
        sections = avlod.preview(content)
    return private_response(render(request, "shajara/avlod.html", {
        "tree": tree, "rec": rec, "form": form, "content": content, "sections": sections,
        "paid": rec.is_paid or request.user.is_staff, "staff_free": request.user.is_staff and not rec.is_paid,
        "price": price(), "full_price": config.get("avlod_price"),
        "uses_left": 0 if rec.is_paid else uses_left(request.user),
        "pending_paket": None if rec.is_paid else AvlodPaket.objects.filter(
            user=request.user, status__in=("pending", "claimed")).first(),
        "asked": bool(rec.answers), "role": tree_role(request.user, tree),
        "is_staff": request.user.is_staff, "page": "avlod",
        "can_edit": can_edit(request.user, tree, rec),
    }))


@login_required
def avlod_pay_view(request, tree_key):
    tree = _tree(request, tree_key)
    if tree is None:
        return HttpResponseForbidden("Bu shajara sizga ko'rinmaydi.")
    rec = _record(tree, request.user)
    if rec.is_paid:
        return redirect("avlod", tree_key=tree.url_key)
    card = config.get("avlod_card") or config.get("donat_card")
    owner = config.get("avlod_card_owner") or config.get("donat_card_owner")
    error = ""
    if request.method == "POST":
        size = request.POST.get("paket", "")
        if size.isdigit() and int(size) in PACKS and rec.status in ("free", "rejected"):
            paket = AvlodPaket.objects.create(user=request.user, size=int(size), amount=pack_price(int(size)), tree=tree)
            _clicked(request, rec, f"{size} talik paket")
            return redirect("avlod_paket", pk=paket.pk)
        if request.POST.get("boshlash") and rec.status in ("free", "rejected"):
            rec.status, rec.amount, rec.user = "pending", price(), request.user
            rec.save(update_fields=["status", "amount", "user", "updated_at"])
            _clicked(request, rec, f"{rec.amount} so'm")
            return redirect("avlod_pay", tree_key=tree.url_key)
        if rec.status == "pending":
            receipt = request.FILES.get("chek")
            error = homiylik.check_receipt(receipt)
            if not error:
                claim(rec, receipt, request.user)
                log_activity(request, "avlod_claim", tree=tree, detail=f"{rec.amount} so'm")
                return redirect("avlod_pay", tree_key=tree.url_key)
    if rec.status == "pending" and card:
        card_seen(request, rec)
    return private_response(render(request, "shajara/avlod_pay.html", {
        "tree": tree, "rec": rec, "card": card, "card_owner": owner, "error": error, "price": price(),
        "offers": offers(), "page": "avlod",
    }))


@login_required
@require_POST
def avlod_cancel_view(request, tree_key):
    tree = _tree(request, tree_key)
    if tree is None:
        return HttpResponseForbidden("Bu shajara sizga ko'rinmaydi.")
    rec = _record(tree, request.user)
    if rec.status == "pending":
        rec.status = "free"
        rec.cancelled_at = timezone.now()
        rec.save(update_fields=["status", "cancelled_at", "updated_at"])
        log_activity(request, "avlod_cancel", tree=tree, detail=tree.name)
    return redirect("avlod", tree_key=tree.url_key)


def _clicked(request, rec, detail):
    """The first press of a pay button: one line in the activity log."""
    if not rec.pay_clicked_at:
        rec.pay_clicked_at = timezone.now()
        rec.save(update_fields=["pay_clicked_at"])
        log_activity(request, "avlod_pay", tree=rec.tree, detail=detail)


def card_seen(request, rec):
    """The card number was on the screen: the step before paying."""
    if not rec.card_seen_at:
        rec.card_seen_at = timezone.now()
        rec.save(update_fields=["card_seen_at"])
        log_activity(request, "avlod_card", tree=rec.tree, detail=f"{rec.amount} so'm")


@login_required
@require_POST
def avlod_rebuild_view(request, tree_key):
    """After the tree has grown: the paid chapter is written again. Free, as
    often as wanted, with a short pause so a double click is not two runs."""
    tree = _tree(request, tree_key)
    if tree is None:
        return HttpResponseForbidden("Bu shajara sizga ko'rinmaydi.")
    rec = _record(tree, request.user)
    if not rec.is_paid:
        return redirect("avlod", tree_key=tree.url_key)
    staff = request.user.is_staff
    if (rec.generated_at and (timezone.now() - rec.generated_at).total_seconds() < REBUILD_PAUSE
            and not staff):
        messages.info(request, "Bob hozirgina yangilandi.")
        return redirect("avlod", tree_key=tree.url_key)
    if rec.free_rebuilds < 1 and not staff:
        messages.error(request, "Bepul yangilashlar tugagan. Admin bilan bog'laning.")
        return redirect("avlod", tree_key=tree.url_key)
    rebuild(rec, drafts_for(request.user))
    if not staff:
        AvlodTarixi.objects.filter(pk=rec.pk, free_rebuilds__gt=0).update(free_rebuilds=F("free_rebuilds") - 1)
        rec.refresh_from_db(fields=["free_rebuilds"])
    messages.success(request, "Bob shajaradagi eng so'nggi ma'lumotlar bilan qayta yozildi."
                     + ("" if staff else f" Yana {rec.free_rebuilds} marta tekin yangilash mumkin."))
    return redirect("avlod", tree_key=tree.url_key)


def can_edit(user, tree, rec):
    """The family's owner and editors correct their own paid chapter."""
    return rec.is_paid and (tree_role(user, tree) in ("owner", "muharrir") or user.is_staff)


@login_required
@require_POST
def avlod_edit_view(request, tree_key):
    """Corrections from the page: {"edits": {bid: text | {"title","text"} |
    [items] | null}, "title:<section>": text}. They are stored apart from the
    chapter so «Bobni yangilash» keeps them."""
    import json

    from django.http import JsonResponse
    tree = _tree(request, tree_key)
    if tree is None:
        return HttpResponseForbidden("Bu shajara sizga ko'rinmaydi.")
    rec = _record(tree, request.user)
    if not can_edit(request.user, tree, rec) or not rec.content:
        return JsonResponse({"ok": False, "error": "Tahrirlash faqat to'liq bob ochilgandan keyin mumkin."},
                            status=403)
    try:
        sent = json.loads(request.body or b"{}").get("edits") or {}
    except (ValueError, AttributeError):
        return JsonResponse({"ok": False, "error": "Noto'g'ri so'rov."}, status=400)
    if not isinstance(sent, dict) or len(sent) > 500:
        return JsonResponse({"ok": False, "error": "Noto'g'ri so'rov."}, status=400)
    blocks = {b.get("bid"): b for sec in rec.content.get("sections", []) for b in sec.get("blocks", [])}
    keys = {sec.get("key") for sec in rec.content.get("sections", [])}
    edits = dict(rec.edits or {})
    changed = 0
    for key, value in sent.items():
        key = str(key)[:80]
        if key.startswith("title:"):
            if key[6:] in keys and isinstance(value, str) and value.strip():
                edits[key] = value.strip()[:200]
                changed += 1
            continue
        block = blocks.get(key)
        if block is None:
            continue
        if value is None:
            edits[key] = None
        else:
            if block.get("t") not in avlod.EDITABLE:
                continue
            clean = avlod.clean_edit(block, value)
            if clean is None:
                continue
            edits[key] = clean
        changed += 1
    if changed:
        rec.edits = edits
        rec.content = avlod.apply_edits(rec.content, edits)
        rec.save(update_fields=["edits", "content", "updated_at"])
        log_activity(request, "avlod_edit", tree=tree, detail=f"{tree.name}: {changed} ta tuzatish")
    return JsonResponse({"ok": True, "changed": changed})


@login_required
def avlod_pdf_view(request, tree_key):
    """«Avlodlar tarixi» as a PDF book of its own, for a family that has paid
    (and the admins). The free family book is a separate download."""
    from django.urls import reverse
    from django.utils.text import slugify

    from . import book_tarix
    from .views import paid_history, pdf_busy, pdf_slot, record_export

    tree = _tree(request, tree_key)
    if tree is None:
        return HttpResponseForbidden("Bu shajara sizga ko'rinmaydi.")
    content = paid_history(tree, request.user)
    if not content or not content.get("sections"):
        return redirect("avlod", tree_key=tree.url_key)
    with pdf_slot(request, f"tarix-{tree.pk}") as free:
        if not free:
            return pdf_busy()
        gens = sum(1 for s in content["sections"] if s.get("key", "").startswith(book_tarix.GENERATION_KEYS))
        record = record_export(request, tree, "pdf", int(content.get("people") or 0), gens)
        pdf = book_tarix.build(
            tree, content, code=record.pretty_code,
            verify_url=request.build_absolute_uri(reverse("verify_export", args=[record.code])),
            tree_url=request.build_absolute_uri(reverse("avlod", args=[tree.url_key])),
        )
    response = HttpResponse(pdf, content_type="application/pdf")
    slug = slugify(tree.name) or "shajara"
    disposition = "inline" if request.GET.get("korish") else "attachment"
    response["Content-Disposition"] = f'{disposition}; filename="{slug}-avlodlar-tarixi.pdf"'
    log_activity(request, "avlod_pdf", tree=tree, detail=f"{tree.name} ({record.pretty_code})")
    AvlodTarixi.objects.filter(tree=tree).update(pdf_count=F("pdf_count") + 1)
    AvlodTarixi.objects.filter(tree=tree, pdf_at=None).update(pdf_at=timezone.now())
    return private_response(response)


@login_required
@require_POST
def avlod_use_view(request, tree_key):
    """Open this tree's chapter with one use of the user's package."""
    tree = _tree(request, tree_key)
    if tree is None:
        return HttpResponseForbidden("Bu shajara sizga ko'rinmaydi.")
    rec = _record(tree, request.user)
    if rec.is_paid:
        return redirect("avlod", tree_key=tree.url_key)
    if use_paket(rec, request.user) is None:
        messages.error(request, "Paketingizda foydalanish qolmagan.")
        return redirect("avlod", tree_key=tree.url_key)
    log_activity(request, "avlod_claim", tree=tree, detail="paketdan ochildi")
    messages.success(request, "📜 Bob ochildi! Paketingizdan 1 ta foydalanish ishlatildi.")
    return redirect("avlod", tree_key=tree.url_key)


def use_paket(rec, user):
    """One use of the user's package goes to this tree; the chapter is
    written. None if there is no use left."""
    with transaction.atomic():
        rec = AvlodTarixi.objects.select_for_update().get(pk=rec.pk)
        if rec.is_paid:
            return rec
        paket = None
        for p in AvlodPaket.objects.select_for_update().filter(user=user, status="paid").order_by("paid_at", "pk"):
            if p.left:
                paket = p
                break
        if paket is None:
            return None
        rec.status, rec.paket, rec.user, rec.amount = "paid", paket, user, 0
        rec.paid_at, rec.free_rebuilds = timezone.now(), config.get("avlod_rebuilds")
        rec.save(update_fields=["status", "paket", "user", "amount", "paid_at", "free_rebuilds", "updated_at"])
    rebuild(rec, drafts=config.get("avlod_drafts"))
    return rec


@login_required
def avlod_paket_view(request, pk):
    """Paying for a package: card number, then the receipt."""
    if not is_open_to(request.user):
        raise Http404
    paket = get_object_or_404(AvlodPaket.objects.select_related("tree"), pk=pk, user=request.user)
    card = config.get("avlod_card") or config.get("donat_card")
    owner = config.get("avlod_card_owner") or config.get("donat_card_owner")
    error = ""
    if request.method == "POST":
        if request.POST.get("bekor") and paket.status == "pending":
            back = paket.tree
            paket.delete()
            if back:
                AvlodTarixi.objects.filter(tree=back).update(cancelled_at=timezone.now())
            log_activity(request, "avlod_cancel", tree=back, detail=f"{paket.size} talik paket")
            return redirect("avlod", tree_key=back.url_key) if back else redirect("dashboard")
        if paket.status == "pending":
            receipt = request.FILES.get("chek")
            error = homiylik.check_receipt(receipt)
            if not error:
                claim_paket(paket, receipt, request.user)
                log_activity(request, "avlod_claim", tree=paket.tree, detail=f"{paket.size} talik paket, "
                                                                            f"{paket.amount} so'm")
                return redirect("avlod_paket", pk=paket.pk)
    rec = AvlodTarixi.objects.filter(tree=paket.tree).first() if paket.tree else None
    if paket.status == "pending" and card and rec:
        card_seen(request, rec)
    return private_response(render(request, "shajara/avlod_paket.html", {
        "paket": paket, "tree": paket.tree, "card": card, "card_owner": owner, "error": error, "page": "avlod",
    }))


def claim(rec, receipt, user):
    """«To'ladim» with the receipt: staff check the card and confirm."""
    ext = (receipt.name.rsplit(".", 1)[-1] if "." in receipt.name else "jpg").lower()[:5]
    rec.receipt.save(f"chek.{ext}", receipt, save=False)
    rec.status, rec.claimed_at = "claimed", timezone.now()
    rec.save(update_fields=["receipt", "status", "claimed_at", "updated_at"])
    homiylik._tell_staff(
        f"📜 «Avlodlar tarixi» to'lovi: <b>{homiylik.som(rec.amount)} so'm</b> — "
        f"{homiylik._esc(rec.tree.name)} (@{homiylik._esc(user.username)}). Kartani tekshirib, tasdiqlang:\n"
        f"{homiylik.telegram_bot._site()}/boshqaruv/avlod/?holat=claimed")


def confirm(rec_id, admin):
    """Staff saw the money: the chapter is written and the buyer is told."""
    with transaction.atomic():
        rec = AvlodTarixi.objects.select_for_update().select_related("tree", "user").get(pk=rec_id)
        if rec.status not in ("pending", "claimed", "rejected"):
            return None
        rec.status, rec.paid_at, rec.confirmed_by = "paid", timezone.now(), admin
        rec.free_rebuilds = config.get("avlod_rebuilds")
        rec.save(update_fields=["status", "paid_at", "confirmed_by", "free_rebuilds", "updated_at"])
    rebuild(rec, drafts=config.get("avlod_drafts"))
    _tell_buyer(rec, "📜 To'lovingiz tasdiqlandi! «{tree}» oilasining «Avlodlar tarixi» bobi tayyor — "
                     "uni saytda o'qishingiz va alohida PDF kitob qilib yuklab olishingiz mumkin.\n{url}")
    return rec


def reject(rec, admin, note=""):
    rec.status, rec.note, rec.confirmed_by = "rejected", note[:300], admin
    rec.save(update_fields=["status", "note", "confirmed_by", "updated_at"])
    _tell_buyer(rec, "«{tree}» uchun «Avlodlar tarixi» to'lovi topilmadi. Chekni tekshirib, qaytadan yuboring "
                     "yoki admin bilan bog'laning.\n{url}")


def claim_paket(paket, receipt, user):
    ext = (receipt.name.rsplit(".", 1)[-1] if "." in receipt.name else "jpg").lower()[:5]
    paket.receipt.save(f"paket.{ext}", receipt, save=False)
    paket.status, paket.claimed_at = "claimed", timezone.now()
    paket.save(update_fields=["receipt", "status", "claimed_at", "updated_at"])
    homiylik._tell_staff(
        f"📦 «Avlodlar tarixi» {paket.size} talik paket: <b>{homiylik.som(paket.amount)} so'm</b> — "
        f"@{homiylik._esc(user.username)}. Kartani tekshirib, tasdiqlang:\n"
        f"{homiylik.telegram_bot._site()}/boshqaruv/avlod/")


def confirm_paket(pk, admin):
    """Staff saw the money: the package is open, and the tree it was bought
    from gets its chapter at once."""
    with transaction.atomic():
        paket = AvlodPaket.objects.select_for_update().select_related("tree", "user").get(pk=pk)
        if paket.status not in ("pending", "claimed", "rejected"):
            return None
        paket.status, paket.paid_at, paket.confirmed_by = "paid", timezone.now(), admin
        paket.save(update_fields=["status", "paid_at", "confirmed_by", "updated_at"])
    opened = None
    tree = paket.tree
    if tree and (tree_role(paket.user, tree) is not None):
        rec = _record(tree, paket.user)
        if not rec.is_paid:
            opened = use_paket(rec, paket.user)
    _tell_user(paket.user_id,
               f"📦 {paket.size} talik «Avlodlar tarixi» paketingiz tasdiqlandi!"
               + (f" «{homiylik._esc(tree.name)}» bobi allaqachon ochildi." if opened else "")
               + " Qolganini istalgan shajarangizda «📜 Avlodlar tarixi» → «Paketdan ochish» bilan ishlating.",
               tree if opened else None)
    return paket


def reject_paket(paket, admin, note=""):
    paket.status, paket.note, paket.confirmed_by = "rejected", note[:300], admin
    paket.save(update_fields=["status", "note", "confirmed_by", "updated_at"])
    _tell_user(paket.user_id, "«Avlodlar tarixi» paketi uchun to'lov topilmadi. Chekni tekshirib, qaytadan "
                              "yuboring yoki admin bilan bog'laning.", None)


def _tell_user(user_id, text, tree):
    from django.urls import reverse
    from .messaging import send_one
    from .models import TelegramAccount
    tg = TelegramAccount.objects.filter(user_id=user_id).first() if user_id else None
    if tg is None:
        return
    if tree:
        text += "\n" + homiylik.telegram_bot._site() + reverse("avlod", args=[tree.url_key])
    send_one(tg.telegram_id, text)


def _tell_buyer(rec, text):
    from django.urls import reverse
    from .messaging import send_one
    from .models import TelegramAccount
    tg = TelegramAccount.objects.filter(user_id=rec.user_id).first() if rec.user_id else None
    if tg is None:
        return
    url = homiylik.telegram_bot._site() + reverse("avlod", args=[rec.tree.url_key])
    send_one(tg.telegram_id, text.format(tree=homiylik._esc(rec.tree.name), url=url))
