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
from urllib.parse import quote

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Exists, OuterRef
from django.http import Http404, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .activity import log_activity
from .models import Album, AlbumMember, AlbumMemory, MemoryRemember, TeacherThanks
from .photos import _private_file, clean_image

MAX_CARDS = 120            # a class with its teachers, with room to spare
MAX_NAMES_AT_ONCE = 60


# ------------------------------------------------------------- access --

def my_card(album, user):
    if not user.is_authenticated:
        return None
    return album.cards.filter(user=user).first()


def can_view(album, user):
    return user.is_authenticated and (album.owner_id == user.id or album.cards.filter(user=user).exists())


def can_edit_card(card, user):
    """A joined card is its owner's; one nobody has joined yet anyone in the album may fill in."""
    return card.user_id == user.id or card.album.owner_id == user.id or card.user_id is None


def _album_for(request, key):
    album = get_object_or_404(Album.objects.select_related("owner"), key=key)
    if not can_view(album, request.user):
        raise Http404
    return album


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
    album = _album_for(request, key)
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
        if not c.user_id:
            url = base + reverse("album_invite", args=[c.invite_token])
            text = (f"{c.first_name}, sizni {album.class_name} sinfdoshlaringiz kutmoqda! "
                    f"{joined} kishi allaqachon shu yerda — {album.school}, {album.grad_year}-yil.")
            c.invite_url = url
            c.share_tg = f"https://t.me/share/url?url={quote(url, safe='')}&text={quote(text, safe='')}"
    class_url = base + reverse("album_join", args=[album.join_token])
    class_text = f"{album.title} — {album.subtitle}. Sinfdoshlar albomimizga qo'shiling!"

    return _private(render(request, "shajara/album.html", {
        "album": album, "me": me, "is_owner": album.owner_id == request.user.id,
        "teachers": teachers, "classmates": classmates, "joined": joined, "memories": memories,
        "class_url": class_url,
        "class_tg": f"https://t.me/share/url?url={quote(class_url, safe='')}&text={quote(class_text, safe='')}",
        "can_add": len(cards) < MAX_CARDS,
    }))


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
    album = _album_for(request, key)
    card = get_object_or_404(AlbumMember, pk=pk, album=album)
    editable = can_edit_card(card, request.user)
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
        name = (request.POST.get("name") or "").strip()
        if name:
            card.name = name[:120]
        card.about = (request.POST.get("about") or "").strip()[:160]
        if card.is_teacher:
            card.subject = (request.POST.get("subject") or "").strip()[:80]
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

    context = {"album": album, "card": card, "editable": editable,
               "is_owner": album.owner_id == request.user.id}
    if not card.user_id:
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
        if request.FILES.get("cover") and not _save_picture(album.cover, request.FILES["cover"]):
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
    if not text:
        messages.error(request, "Xotirani yozing.")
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
