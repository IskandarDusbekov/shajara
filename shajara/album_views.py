"""Sinfdoshlar albomi — a class of graduates keeping their school years.

Who sees what: an album is open only to the people on it (a card joined to
their account) and to whoever made it. Anyone there may add classmates and
teachers, put up an old picture for a classmate who has not come yet, write
memories and thank a teacher. A card that someone has joined is theirs: only
they (and the album's maker) change it.

Each card has its own invite link, so the message a classmate gets is
personal: their name, their old picture, how many are already there. One more
link for the whole class lets in someone nobody put on the list.

Pictures are cleaned like the family photos (photos.clean_image) and never
served from /media/ (nginx refuses /media/albums/): picture_view checks
membership; an invite page may show only its own card's picture and the cover.
"""
import datetime
import json
from collections import Counter
from urllib.parse import quote

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Exists, OuterRef
from django.http import Http404, HttpResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .activity import log_activity
from .models import (REGION_CHOICES, Album, AlbumMember, AlbumMemory, FaceTag, MemoryRemember, Reunion,
                     ReunionOption, ReunionVote, TeacherThanks)
from .photos import _private_file, clean_image

MAX_CARDS = 120            # a class with its teachers, with room to spare
MAX_NAMES_AT_ONCE = 60
MAX_REUNION_DATES = 4
MAX_MEMORIES = 1500
REGIONS = {k for k, _ in REGION_CHOICES if k}


# ------------------------------------------------------------- access --

def my_card(album, user):
    if not user.is_authenticated:
        return None
    return album.cards.filter(user=user).first()


def is_member(album, user):
    return user.is_authenticated and (album.owner_id == user.id or album.cards.filter(user=user).exists())


def can_view(album, user):
    """Members, and staff (to look over what is on the site — read only, each look logged)."""
    return is_member(album, user) or (user.is_authenticated and user.is_staff)


def can_edit_card(card, user):
    """A joined card is its owner's; one nobody has joined yet anyone in the album may fill in."""
    return card.user_id == user.id or card.album.owner_id == user.id or card.user_id is None


def _album_for(request, key, read_only=False):
    """The album, if the visitor may be here: anything that changes it is for
    its members only; staff may look (read_only) and each look is logged."""
    album = get_object_or_404(Album.objects.select_related("owner"), key=key)
    if is_member(album, request.user):
        album.staff_view = False
        return album
    if read_only and request.method == "GET" and can_view(album, request.user):
        album.staff_view = True
        log_activity(request, "admin_view_private", detail=f"Albom: {album.title} — {request.path}"[:300])
        return album
    raise Http404


def _save_picture(field_file, upload):
    content = clean_image(upload)
    if not content:
        return False
    if field_file:
        field_file.delete(save=False)
    field_file.save("p.jpg", content, save=False)
    return True


def _private(response):
    response["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
    return response


# ------------------------------------------------------------ the list --

@login_required
def album_list_view(request):
    albums = (Album.objects.filter(cards__user=request.user) | Album.objects.filter(owner=request.user)).distinct()
    albums = albums.annotate(n_cards=Count("cards", distinct=True))
    return render(request, "shajara/album_list.html", {"albums": albums})


@login_required
def album_create_view(request):
    error = ""
    values = {"school": "", "city": "", "class_name": "", "grad_year": "", "my_name": request.user.get_full_name()}
    if request.method == "POST":
        values = {k: (request.POST.get(k) or "").strip() for k in values}
        try:
            year = int(values["grad_year"])
        except ValueError:
            year = 0
        this_year = timezone.localdate().year
        if not values["school"] or not values["class_name"]:
            error = "Maktab va sinfni yozing."
        elif not 1940 <= year <= this_year + 1:
            error = f"Bitirgan yilni to'g'ri yozing (1940–{this_year + 1})."
        elif not values["my_name"]:
            error = "O'z ismingizni yozing — sinfdoshlar sizni tanisin."
        else:
            album = Album(school=values["school"][:150], city=values["city"][:100],
                          class_name=values["class_name"][:20], grad_year=year, owner=request.user)
            if request.FILES.get("cover"):
                _save_picture(album.cover, request.FILES["cover"])
            album.save()
            AlbumMember.objects.create(album=album, user=request.user, name=values["my_name"][:120],
                                       is_teacher=request.POST.get("i_am") == "ustoz",
                                       added_by=request.user, joined_at=timezone.now())
            log_activity(request, "album_create", detail=album.title)
            messages.success(request, "Albom tayyor! Endi sinfdoshlaringiz ismlarini qo'shing va ularni taklif qiling.")
            return redirect(reverse("album", args=[album.key]) + "#sinfdoshlar")
    return render(request, "shajara/album_create.html", {"v": values, "error": error,
                                                         "this_year": timezone.localdate().year})


# ------------------------------------------------------------ the album --

@login_required
def album_view(request, key):
    album = _album_for(request, key, read_only=True)
    me = my_card(album, request.user)
    cards = list(album.cards.select_related("user").annotate(n_thanks=Count("thanks")))
    teachers = [c for c in cards if c.is_teacher]
    classmates = [c for c in cards if not c.is_teacher]
    # yourself first, then who has joined, then those still awaited
    classmates.sort(key=lambda c: (c.pk != (me.pk if me else None), c.user_id is None, c.name.lower()))
    joined = sum(1 for c in classmates if c.user_id)

    memories = list(album.memories.select_related("author").prefetch_related("tagged").annotate(
        n_remember=Count("remembers", distinct=True),
        mine=Exists(MemoryRemember.objects.filter(memory=OuterRef("pk"), user=request.user)),
    ))
    authors = {c.user_id: c for c in cards if c.user_id}
    for m in memories:
        m.author_card = authors.get(m.author_id)

    base = request.build_absolute_uri("/")[:-1]
    for c in cards:
        if not c.user_id and not album.staff_view:       # staff look, they don't get the way in
            url = base + reverse("album_invite", args=[c.invite_token])
            text = (f"{c.first_name}, sizni {album.class_name} sinfdoshlaringiz kutmoqda! "
                    f"{joined} kishi allaqachon shu yerda — {album.school}, {album.grad_year}-yil.")
            c.invite_url = url
            c.share_tg = f"https://t.me/share/url?url={quote(url, safe='')}&text={quote(text, safe='')}"
    class_url = base + reverse("album_join", args=[album.join_token])
    class_text = f"{album.title} — {album.subtitle}. Sinfdoshlar albomimizga qo'shiling!"

    tags = {t.card_id: t for t in FaceTag.objects.filter(card__album=album)}
    face_tags = [{"id": c.pk, "name": c.name, "short": c.first_name, "x": tags[c.pk].x, "y": tags[c.pk].y}
                 for c in cards if c.pk in tags]

    # «Sinf suratxonasi»: every picture of a memory, newest first; the feed keeps the written ones
    gallery = [m for m in memories if m.photo]
    gallery_data = [{
        "id": m.pk, "url": reverse("album_picture", args=[album.key, "memory", m.pk]) + f"?v={m.photo.name[-12:]}",
        "caption": m.caption, "when": m.when,
        "author": (m.author_card.name if m.author_card else (m.author.get_full_name() if m.author else "")),
        "n": m.n_remember, "mine": bool(m.mine),
        "remember": reverse("album_remember", args=[album.key, m.pk]),
        "delete": reverse("album_memory_delete", args=[album.key, m.pk])
        if not album.staff_view and (m.author_id == request.user.id or album.owner_id == request.user.id) else "",
    } for m in gallery]
    stories = [m for m in memories if m.text]
    face_cards = [{"id": c.pk, "name": c.name, "teacher": c.is_teacher} for c in cards]

    return _private(render(request, "shajara/album.html", {
        "album": album, "me": me, "is_owner": album.owner_id == request.user.id, "staff_view": album.staff_view,
        "face_data": {"tags": face_tags, "cards": face_cards,
                      "url": reverse("album_face_tag", args=[album.key])},
        "n_tagged": len(face_tags),
        "map_data": _map_data(cards),
        "reunion": _reunion_context(request, album, base),
        "regions": REGION_CHOICES[1:],
        "teachers": teachers, "classmates": classmates, "joined": joined, "memories": memories,
        "gallery": gallery, "gallery_data": gallery_data, "stories": stories,
        "steps": None if album.staff_view else _first_steps(album, me, classmates, memories, joined, request.user),
        "class_url": class_url,
        "class_tg": f"https://t.me/share/url?url={quote(class_url, safe='')}&text={quote(class_text, safe='')}",
        "can_add": len(cards) < MAX_CARDS,
    }))


def _first_steps(album, me, classmates, memories, joined, user):
    """What to do next, in order — shown on top of the album until it is all done."""
    steps = []
    if album.owner_id == user.id:
        steps.append({"key": "cover", "done": bool(album.cover), "icon": "🏫",
                      "title": "Sinf suratini qo'ying", "text": "Bitiruv yoki sinf surati — albomning muqovasi bo'ladi.",
                      "href": reverse("album_settings", args=[album.key]), "button": "Surat tanlash"})
    if me:
        steps.append({"key": "me", "done": bool(me.then_photo and me.now_photo), "icon": "🙋",
                      "title": "O'zingizning «o'shanda» va «hozir» suratingiz",
                      "text": "Ikkala surat bo'lsa, kartochkangiz aylanib almashadi — filmda ham chiqasiz.",
                      "href": reverse("album_card", args=[album.key, me.pk]), "button": "Suratlarimni qo'yish"})
    steps.append({"key": "photos", "done": any(m.author_id == user.id for m in memories), "icon": "📷",
                  "title": "Maktab suratlari va xotiralar",
                  "text": "Telefoningizdagi eski suratlarni birdaniga tanlang — hammasi sinf suratxonasiga tushadi.",
                  "href": "#xotiralar", "button": "Suratlarni qo'shish"})
    steps.append({"key": "names", "done": len(classmates) >= 5, "icon": "📝",
                  "title": "Sinfdoshlar ro'yxati", "text": "Jurnaldagidek, har qatorga bitta ism — keyin har biriga shaxsiy havola.",
                  "href": "#sinfdoshlar", "button": "Ismlarni yozish"})
    steps.append({"key": "invite", "done": joined >= 2, "icon": "💌",
                  "title": "Sinfdoshlarni chaqiring", "text": "Sinf guruhiga bitta havola tashlang — har kim o'zi qo'shiladi.",
                  "href": "#sinfdoshlar", "button": "Taklif qilish"})
    steps.append({"key": "film", "done": False, "icon": "🎬",
                  "title": "Filmni ko'ring va ulashing", "text": "«O'shanda → hozir» filmi musiqa bilan — ekrandan yozib, Instagram yoki Telegramga.",
                  "href": reverse("album_film", args=[album.key]), "button": "Filmni ochish"})
    nxt = next((st for st in steps if not st["done"]), None)
    if nxt:
        nxt["next"] = True
    return {"items": steps, "done": sum(st["done"] for st in steps), "total": len(steps)}


@login_required
@require_POST
def album_add_view(request, key):
    """Names, one per line — classmates, or (kind=ustoz) teachers with their subject."""
    album = _album_for(request, key)
    room = MAX_CARDS - album.cards.count()
    teacher = request.POST.get("kind") == "ustoz"
    if teacher:
        name = (request.POST.get("name") or "").strip()
        rows = [(name, (request.POST.get("subject") or "").strip())] if name else []
    else:
        rows = [(line.strip(" \t-•.0123456789)"), "") for line in (request.POST.get("names") or "").splitlines()]
        rows = [r for r in rows if r[0]][:MAX_NAMES_AT_ONCE]
    if not rows:
        messages.error(request, "Ism yozing.")
    elif len(rows) > room:
        messages.error(request, f"Albomda {MAX_CARDS} tagacha kartochka bo'ladi — yana {room} ta qo'shsa bo'ladi.")
    else:
        existing = {n.lower() for n in album.cards.values_list("name", flat=True)}
        added = 0
        for name, subject in rows:
            if name.lower() in existing:
                continue
            AlbumMember.objects.create(album=album, name=name[:120], is_teacher=teacher, subject=subject[:80],
                                       added_by=request.user)
            existing.add(name.lower())
            added += 1
        if added:
            log_activity(request, "album_add", detail=f"{album.title}: {added} ta")
            messages.success(request, f"{'Ustoz' if teacher else str(added) + ' ta sinfdosh'} qo'shildi. "
                             + ("" if teacher else "Endi har biriga «Taklif qilish» tugmasi bilan havola yuboring."))
        else:
            messages.error(request, "Bu ismlar albomda allaqachon bor.")
    return redirect(reverse("album", args=[album.key]) + ("#ustozlar" if teacher else "#sinfdoshlar"))


@login_required
def album_card_view(request, key, pk):
    """One card: its pictures and words, and (not joined yet) its invite."""
    album = _album_for(request, key, read_only=True)
    card = get_object_or_404(AlbumMember, pk=pk, album=album)
    editable = not album.staff_view and can_edit_card(card, request.user)
    if request.method == "POST":
        if not editable:
            return HttpResponseForbidden("Bu kartochkani faqat egasi o'zgartira oladi.")
        if request.POST.get("action") == "delete":
            if album.owner_id != request.user.id or card.user_id == request.user.id:
                return HttpResponseForbidden("Kartochkani faqat albom muallifi o'chira oladi.")
            for f in (card.then_photo, card.now_photo):
                if f:
                    f.delete(save=False)
            card.delete()
            messages.success(request, f"«{card.name}» albomdan olib tashlandi.")
            return redirect(reverse("album", args=[album.key]) + "#sinfdoshlar")
        if request.POST.get("action") == "photo":
            # one tap on the «then» or «now» picture: only that picture changes
            bad = False
            for field in ("then_photo", "now_photo"):
                if request.FILES.get(field):
                    bad |= not _save_picture(getattr(card, field), request.FILES[field])
                elif request.POST.get(f"remove_{field}") and getattr(card, field):
                    getattr(card, field).delete(save=False)
            card.save()
            if bad:
                messages.error(request, "Surat saqlanmadi: JPG yoki PNG rasm tanlang (iPhone'da «Eng mos» formatni yoqing).")
            else:
                messages.success(request, "Surat saqlandi.")
            return redirect(reverse("album_card", args=[album.key, card.pk]))
        name = (request.POST.get("name") or "").strip()
        if name:
            card.name = name[:120]
        card.about = (request.POST.get("about") or "").strip()[:160]
        if card.is_teacher:
            card.subject = (request.POST.get("subject") or "").strip()[:80]
        region = request.POST.get("region") or ""
        card.region = region if region in REGIONS else ""
        card.place = (request.POST.get("place") or "").strip()[:80]
        bad = False
        for field in ("then_photo", "now_photo"):
            if request.FILES.get(field):
                bad |= not _save_picture(getattr(card, field), request.FILES[field])
            elif request.POST.get(f"remove_{field}") and getattr(card, field):
                getattr(card, field).delete(save=False)
        card.save()
        if bad:
            messages.error(request, "Bir surat saqlanmadi: JPG yoki PNG rasm tanlang.")
        else:
            messages.success(request, "Saqlandi.")
        return redirect(reverse("album", args=[album.key]) + f"#karta-{card.pk}")

    context = {"album": album, "card": card, "editable": editable, "regions": REGION_CHOICES[1:],
               "staff_view": album.staff_view,
               "is_owner": album.owner_id == request.user.id}
    if not card.user_id and not album.staff_view:
        url = request.build_absolute_uri(reverse("album_invite", args=[card.invite_token]))
        joined = album.cards.filter(user__isnull=False, is_teacher=False).count()
        text = (f"{card.first_name}, sizni {album.class_name} sinfdoshlaringiz kutmoqda! "
                f"{joined} kishi allaqachon shu yerda — {album.school}, {album.grad_year}-yil.")
        context.update(invite_url=url, share_tg=f"https://t.me/share/url?url={quote(url, safe='')}&text={quote(text, safe='')}")
    return _private(render(request, "shajara/album_card.html", context))


@login_required
def album_settings_view(request, key):
    album = _album_for(request, key)
    if album.owner_id != request.user.id:
        return HttpResponseForbidden("Albomni faqat muallifi o'zgartira oladi.")
    if request.method == "POST":
        if request.POST.get("action") == "delete":
            if (request.POST.get("confirm") or "").strip() != album.class_name:
                messages.error(request, f"O'chirish uchun sinf nomini aynan «{album.class_name}» deb yozing.")
                return redirect("album_settings", key=album.key)
            title = album.title
            for c in album.cards.all():
                for f in (c.then_photo, c.now_photo):
                    if f:
                        f.delete(save=False)
            for m in album.memories.all():
                if m.photo:
                    m.photo.delete(save=False)
            if album.cover:
                album.cover.delete(save=False)
            album.delete()
            log_activity(request, "album_delete", detail=title)
            messages.success(request, f"«{title}» albomi o'chirildi.")
            return redirect("albums")
        for f in ("school", "city", "class_name"):
            value = (request.POST.get(f) or "").strip()
            if value or f == "city":
                setattr(album, f, value[:album._meta.get_field(f).max_length])
        try:
            year = int(request.POST.get("grad_year") or 0)
            if 1940 <= year <= timezone.localdate().year + 1:
                album.grad_year = year
        except ValueError:
            pass
        if request.FILES.get("cover"):
            if _save_picture(album.cover, request.FILES["cover"]):
                FaceTag.objects.filter(card__album=album).delete()     # the points belonged to the old picture
            else:
                messages.error(request, "Sinf surati saqlanmadi: JPG yoki PNG rasm tanlang.")
        album.save()
        messages.success(request, "Albom saqlandi.")
        return redirect("album", key=album.key)
    return _private(render(request, "shajara/album_settings.html", {"album": album}))


# ------------------------------------------------------- memories, thanks --

@login_required
@require_POST
def memory_add_view(request, key):
    album = _album_for(request, key)
    text = (request.POST.get("text") or "").strip()
    if not text and not request.FILES.get("photo"):
        messages.error(request, "Xotirani yozing yoki surat tanlang.")
        return redirect(reverse("album", args=[album.key]) + "#xotiralar")
    memory = AlbumMemory(album=album, author=request.user, text=text[:5000],
                         title=(request.POST.get("title") or "").strip()[:120],
                         when=(request.POST.get("when") or "").strip()[:60])
    if request.FILES.get("photo") and not _save_picture(memory.photo, request.FILES["photo"]):
        messages.error(request, "Surat saqlanmadi: JPG yoki PNG rasm tanlang. Xotira o'zi saqlandi.")
    memory.save()
    ids = [int(x) for x in request.POST.getlist("tagged") if x.isdigit()]
    memory.tagged.set(album.cards.filter(pk__in=ids))
    log_activity(request, "album_memory", detail=album.title)
    messages.success(request, "Xotira saqlandi — sinfdoshlaringiz ham «Esimda!» deyishi mumkin.")
    return redirect(reverse("album", args=[album.key]) + f"#xotira-{memory.pk}")


@login_required
@require_POST
def memory_quick_view(request, key):
    """«Tezkor qo'shish»: one picture per request (the page sends a whole
    batch one after another), each becomes a memory in the class gallery."""
    album = _album_for(request, key)
    if album.memories.count() >= MAX_MEMORIES:
        return JsonResponse({"error": f"Albomda {MAX_MEMORIES} tagacha xotira bo'ladi."}, status=400)
    upload = request.FILES.get("photo")
    if not upload:
        return JsonResponse({"error": "Surat tanlanmadi."}, status=400)
    memory = AlbumMemory(album=album, author=request.user, when=(request.POST.get("when") or "").strip()[:60])
    if not _save_picture(memory.photo, upload):
        return JsonResponse({"error": "Bu fayl rasm emas yoki ochilmadi."}, status=400)
    memory.save()
    if request.POST.get("last") == "1":
        log_activity(request, "album_memory", detail=f"{album.title}: suratlar")
    return JsonResponse({"ok": True, "id": memory.pk,
                         "url": reverse("album_picture", args=[album.key, "memory", memory.pk])})


@login_required
@require_POST
def memory_remember_view(request, key, pk):
    album = _album_for(request, key)
    memory = get_object_or_404(AlbumMemory, pk=pk, album=album)
    row, created = MemoryRemember.objects.get_or_create(memory=memory, user=request.user)
    if not created:
        row.delete()
    return JsonResponse({"on": created, "count": memory.remembers.count()})


@login_required
@require_POST
def memory_delete_view(request, key, pk):
    album = _album_for(request, key)
    memory = get_object_or_404(AlbumMemory, pk=pk, album=album)
    if memory.author_id != request.user.id and album.owner_id != request.user.id:
        return HttpResponseForbidden("Xotirani faqat muallifi o'chira oladi.")
    if memory.photo:
        memory.photo.delete(save=False)
    memory.delete()
    messages.success(request, "Xotira o'chirildi.")
    return redirect(reverse("album", args=[album.key]) + "#xotiralar")


@login_required
@require_POST
def thanks_add_view(request, key, pk):
    album = _album_for(request, key)
    teacher = get_object_or_404(AlbumMember, pk=pk, album=album, is_teacher=True)
    text = (request.POST.get("text") or "").strip()
    if text:
        TeacherThanks.objects.create(teacher=teacher, author=request.user, text=text[:500])
        messages.success(request, f"Rahmat so'zingiz {teacher.name}ning kartochkasida.")
    return redirect(reverse("album_card", args=[album.key, teacher.pk]))


# ----------------------------------------------------- the class picture --

@login_required
@require_POST
def face_tag_view(request, key):
    """Put a name on a face of the class picture (or take it off). Anyone in
    the album may: the class knows its own faces best."""
    album = _album_for(request, key)
    if not album.cover:
        return JsonResponse({"error": "Avval sinf suratini qo'ying."}, status=400)
    card = get_object_or_404(AlbumMember, pk=request.POST.get("card") or 0, album=album)
    if request.POST.get("remove"):
        FaceTag.objects.filter(card=card).delete()
    else:
        try:
            x, y = float(request.POST["x"]), float(request.POST["y"])
        except (KeyError, ValueError):
            return JsonResponse({"error": "Joy noto'g'ri."}, status=400)
        if not (0 <= x <= 1 and 0 <= y <= 1):
            return JsonResponse({"error": "Joy noto'g'ri."}, status=400)
        FaceTag.objects.update_or_create(card=card, defaults={"x": x, "y": y, "added_by": request.user})
    tags = [{"id": t.card_id, "name": t.card.name, "short": t.card.first_name, "x": t.x, "y": t.y}
            for t in FaceTag.objects.filter(card__album=album).select_related("card")]
    return JsonResponse({"tags": tags})


# --------------------------------------------------------- where we live --

def _map_data(cards):
    """Classmates by the region they live in now (teachers too), for the map."""
    by_region, abroad = {}, []
    for c in cards:
        if c.region == "Boshqa":
            abroad.append({"name": c.name, "place": c.place})
        elif c.region:
            by_region.setdefault(c.region, []).append({"name": c.name, "place": c.place})
    return {"regions": by_region, "abroad": abroad,
            "count": sum(len(v) for v in by_region.values()) + len(abroad)}


# --------------------------------------------------------------- reunion --

def _can_manage_reunion(reunion, user):
    return reunion.created_by_id == user.id or reunion.album.owner_id == user.id


def _reunion_context(request, album, base):
    reunion = album.reunions.select_related("chosen").first()
    if reunion is None:
        return None
    now = timezone.now()
    if reunion.chosen and reunion.chosen.when < now - datetime.timedelta(days=2):
        return {"obj": reunion, "past": True}
    names = {c.user_id: c.name for c in album.cards.filter(user__isnull=False)}
    options = list(reunion.options.all())
    votes = ReunionVote.objects.filter(option__reunion=reunion)
    for o in options:
        mine = [v for v in votes if v.option_id == o.pk]
        o.counts = Counter(v.answer for v in mine)
        o.going = [names.get(v.user_id, "") for v in mine if v.answer == "ha"]
        o.my = next((v.answer for v in mine if v.user_id == request.user.id), "")
    best = max(options, key=lambda o: (o.counts["ha"], o.counts["balki"]), default=None)
    chosen = next((o for o in options if reunion.chosen_id == o.pk), None)
    url = base + reverse("album", args=[album.key]) + "#uchrashuv"
    if chosen:
        text = (f"{reunion.title}: {timezone.localtime(chosen.when):%d.%m.%Y, %H:%M}"
                + (f", {reunion.place}" if reunion.place else "") + ". Kelasizmi? Albomda belgilang!")
    else:
        text = f"{reunion.title} — qaysi kun qulay? Albomda ovoz bering!"
    days = (timezone.localtime(chosen.when).date() - timezone.localdate()).days if chosen else None
    return {"obj": reunion, "options": options, "best": best, "chosen": chosen, "days_left": days,
            "can_manage": _can_manage_reunion(reunion, request.user),
            "share_tg": f"https://t.me/share/url?url={quote(url, safe='')}&text={quote(text, safe='')}"}


@login_required
@require_POST
def reunion_save_view(request, key):
    album = _album_for(request, key)
    dates = []
    for raw in request.POST.getlist("dates")[:MAX_REUNION_DATES]:
        try:
            when = datetime.datetime.strptime(raw.strip(), "%Y-%m-%dT%H:%M")
        except ValueError:
            continue
        when = timezone.make_aware(when)
        if when > timezone.now() and when not in dates:
            dates.append(when)
    if not dates:
        messages.error(request, "Kelajakdagi kamida bitta sanani tanlang.")
        return redirect(reverse("album", args=[album.key]) + "#uchrashuv")
    reunion = Reunion.objects.create(album=album, created_by=request.user,
                                     title=(request.POST.get("title") or "").strip()[:120] or "Sinf uchrashuvi",
                                     place=(request.POST.get("place") or "").strip()[:160],
                                     note=(request.POST.get("note") or "").strip()[:500])
    options = [ReunionOption.objects.create(reunion=reunion, when=d) for d in sorted(dates)]
    if len(options) == 1:
        reunion.chosen = options[0]
        reunion.save(update_fields=["chosen"])
    log_activity(request, "album_reunion", detail=album.title)
    messages.success(request, "Uchrashuv e'lon qilindi — endi sinf guruhiga yuboring, hamma belgilasin.")
    return redirect(reverse("album", args=[album.key]) + "#uchrashuv")


@login_required
@require_POST
def reunion_vote_view(request, key, pk):
    album = _album_for(request, key)
    option = get_object_or_404(ReunionOption, pk=pk, reunion__album=album)
    answer = request.POST.get("answer")
    if answer not in ("ha", "balki", "yoq"):
        ReunionVote.objects.filter(option=option, user=request.user).delete()
    else:
        ReunionVote.objects.update_or_create(option=option, user=request.user, defaults={"answer": answer})
    return redirect(reverse("album", args=[album.key]) + "#uchrashuv")


@login_required
@require_POST
def reunion_pick_view(request, key, pk):
    album = _album_for(request, key)
    reunion = get_object_or_404(Reunion, pk=pk, album=album)
    if not _can_manage_reunion(reunion, request.user):
        return HttpResponseForbidden("Sanani uchrashuvni e'lon qilgan kishi tanlaydi.")
    if request.POST.get("action") == "delete":
        reunion.delete()
        messages.success(request, "Uchrashuv bekor qilindi.")
    else:
        reunion.chosen = reunion.options.filter(pk=request.POST.get("option") or 0).first()
        reunion.save(update_fields=["chosen"])
        if reunion.chosen:
            messages.success(request, "Sana belgilandi! Albomda kunlar sanog'i boshlandi.")
    return redirect(reverse("album", args=[album.key]) + "#uchrashuv")


# ------------------------------------------------------ film and the book --

FILM_MEMORIES = 14
FILM_CLOSINGS = (
    "Yillar o'tdi — biz hamon o'sha sinfmiz.",
    "Qo'ng'iroq chalindi, lekin do'stligimiz tugamadi.",
    "Partalar qoldi, xotiralar biz bilan ketdi.",
    "Qayerda bo'lmaylik — bitta sinfning bolalarimiz.",
    "Eng yaxshi yillarimiz shu suratlarda.",
)


@login_required
def album_film_view(request, key):
    """Then and now, one classmate after another — to record off the screen."""
    album = _album_for(request, key, read_only=True)
    slides = []
    for c in album.cards.order_by("is_teacher", "name"):
        if not (c.then_photo or c.now_photo):
            continue
        slides.append({
            "name": c.name, "about": c.subject if c.is_teacher else c.about, "teacher": c.is_teacher,
            "then": reverse("album_picture", args=[album.key, "then", c.pk]) + f"?v={c.then_photo.name[-12:]}" if c.then_photo else "",
            "now": reverse("album_picture", args=[album.key, "now", c.pk]) + f"?v={c.now_photo.name[-12:]}" if c.now_photo else "",
        })
    teachers_first = [s for s in slides if s["teacher"]] + [s for s in slides if not s["teacher"]]
    # the class gallery: the most remembered first, then shown in time order
    photos = list(album.memories.exclude(photo="").annotate(n=Count("remembers")).order_by("-n", "-created_at")[:FILM_MEMORIES])
    photos.sort(key=lambda m: m.created_at)
    memories = [{"url": reverse("album_picture", args=[album.key, "memory", m.pk]) + f"?v={m.photo.name[-12:]}",
                 "caption": m.title or m.text[:70], "when": m.when} for m in photos]
    classmates = album.cards.filter(is_teacher=False).count()
    base = request.build_absolute_uri("/").rstrip("/")
    class_url = base + reverse("album_join", args=[album.join_token])
    share_text = f"{album.title} — {album.grad_year}. Filmimizni ko'ring va albomga qo'shiling!"
    data = {"school": album.school, "class_name": album.class_name, "year": album.grad_year,
            "years": album.years_since, "city": album.city, "slides": teachers_first, "memories": memories,
            "cover": reverse("album_picture", args=[album.key, "cover", 0]) + f"?v={album.cover.name[-12:]}" if album.cover else "",
            "joined": album.cards.filter(user__isnull=False, is_teacher=False).count(),
            "classmates": classmates, "memory_count": album.memories.count(),
            "closing": FILM_CLOSINGS[album.pk % len(FILM_CLOSINGS)],
            "made": request.get_host().split(":")[0].removeprefix("www."),
            "made_on": timezone.localdate().strftime("%d.%m.%Y"),
            "key": album.key, "back": reverse("album", args=[album.key]),
            "share_tg": "" if album.staff_view else
            f"https://t.me/share/url?url={quote(class_url, safe='')}&text={quote(share_text, safe='')}"}
    return _private(render(request, "shajara/album_film.html", {"album": album, "film": data}))


@login_required
def album_pdf_view(request, key):
    from django.utils.text import slugify
    from .album_book import build_album_book

    album = _album_for(request, key, read_only=True)
    pdf = build_album_book(album)
    response = HttpResponse(pdf, content_type="application/pdf")
    name = slugify(f"{album.school}-{album.class_name}-{album.grad_year}") or "albom"
    disposition = "inline" if request.GET.get("korish") else "attachment"
    response["Content-Disposition"] = f'{disposition}; filename="{name}.pdf"'
    log_activity(request, "album_pdf", detail=album.title)
    return _private(response)


# ------------------------------------------------------------- pictures --

def picture_view(request, key, kind, pk):
    """cover / then / now / memory — for the album's people only."""
    album = get_object_or_404(Album, key=key)
    if not can_view(album, request.user):
        raise Http404
    if kind == "cover":
        field = album.cover
    elif kind in ("then", "now"):
        field = getattr(get_object_or_404(AlbumMember, pk=pk, album=album), f"{kind}_photo")
    elif kind == "memory":
        field = get_object_or_404(AlbumMemory, pk=pk, album=album).photo
    else:
        raise Http404
    if not field:
        raise Http404
    return _private_file(field)


def invite_picture_view(request, token, kind):
    """What a personal invite (and a messenger's link preview) may show: the
    class picture and this card's own old picture — nothing else."""
    card = AlbumMember.objects.select_related("album").filter(invite_token=token).first()
    album = card.album if card else Album.objects.filter(join_token=token).first()
    if album is None:
        raise Http404
    field = card.then_photo if (card and kind == "then") else album.cover if kind == "cover" else None
    if not field:
        raise Http404
    return _private_file(field)


# --------------------------------------------------------------- joining --

def _join_page(request, album, card, token):
    joined = album.cards.filter(user__isnull=False, is_teacher=False).count()
    total = album.cards.filter(is_teacher=False).count()
    context = {"album": album, "card": card, "token": token, "joined": joined, "total": total,
               "picture": reverse("album_invite_picture", args=[token, "then"]) if card and card.then_photo
               else reverse("album_invite_picture", args=[token, "cover"]) if album.cover else ""}
    if not request.user.is_authenticated:
        from . import telegram_bot
        context["tg_join"] = telegram_bot.signup_open()
        return render(request, "shajara/album_invite.html", context)

    mine = my_card(album, request.user)
    if mine or album.owner_id == request.user.id:
        return redirect("album", key=album.key)
    if card and card.user_id:
        context["taken"] = True
        return render(request, "shajara/album_invite.html", context)

    if request.method == "POST":
        if card is None:
            name = (request.POST.get("name") or request.user.get_full_name() or request.user.username).strip()
            card = AlbumMember(album=album, name=name[:120], added_by=request.user)
            if album.cards.count() >= MAX_CARDS:
                messages.error(request, "Albom to'lgan — muallifiga yozing.")
                return redirect("my_trees")
        card.user = request.user
        card.joined_at = timezone.now()
        card.save()
        log_activity(request, "album_join", detail=album.title)
        messages.success(request, f"Xush kelibsiz, {card.first_name}! Endi «o'shanda» va «hozir» suratlaringizni qo'ying.")
        return redirect(reverse("album_card", args=[album.key, card.pk]))
    context["suggest_name"] = request.user.get_full_name()
    return render(request, "shajara/album_invite.html", context)


def album_invite_view(request, token):
    """A personal invite: whoever opens it becomes that card."""
    card = get_object_or_404(AlbumMember.objects.select_related("album"), invite_token=token)
    return _join_page(request, card.album, card, token)


def album_join_view(request, token):
    """The whole class's link: joins as a new card."""
    album = get_object_or_404(Album, join_token=token)
    return _join_page(request, album, None, token)
