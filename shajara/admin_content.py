"""Admin panel → Hikoyalar and Suratlar: what families wrote and uploaded,
in one place, newest first, with the tree each belongs to.

These come from private family trees, so opening either page is written to
the activity log (once a day per admin, not on every page turn)."""
from datetime import timedelta

from django.contrib import messages
from django.core.cache import cache
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .activity import log_activity
from .admin_views import _components, _page, _querystring, staff_required
from .models import Person, PersonPhoto, PersonStory, Tree

PERIODS = {"7": 7, "30": 30, "90": 90}


def _tree_finder():
    """person id → the tree (largest first) whose family network holds them."""
    comp, _sizes = _components()
    by_group = {}
    for tree in Tree.objects.select_related("owner").order_by("pk"):
        group = comp.get(tree.root_person_id)
        if group is not None:
            by_group.setdefault(group, tree)
    return lambda person_id: by_group.get(comp.get(person_id))


def _note_view(request, what):
    if cache.add(f"adm-content-seen:{request.user.pk}:{what}:{timezone.localdate()}", 1, 86400):
        log_activity(request, "admin_view_private", detail=f"{what} bo'limini ko'rdi")


def _period(request, qs):
    period = request.GET.get("period", "all")
    if period in PERIODS:
        qs = qs.filter(created_at__gte=timezone.now() - timedelta(days=PERIODS[period]))
    return qs, period


@staff_required
def story_list(request):
    _note_view(request, "Hikoyalar")
    q = request.GET.get("q", "").strip()
    qs = (PersonStory.objects.select_related("person", "author")
          .annotate(photo_count=Count("photos", filter=Q(photos__deleted_at__isnull=True))).order_by("-created_at"))
    if q:
        qs = qs.filter(Q(title__icontains=q) | Q(text__icontains=q) | Q(person__first_name__icontains=q)
                       | Q(person__last_name__icontains=q) | Q(author__username__icontains=q))
    if request.GET.get("rasm") == "1":
        qs = qs.filter(photos__isnull=False, photos__deleted_at__isnull=True).distinct()
    qs, period = _period(request, qs)
    page = _page(request, qs, 20)
    find = _tree_finder()
    photos = {}
    for p in PersonPhoto.objects.filter(story_id__in=[s.pk for s in page]).order_by("pk"):
        photos.setdefault(p.story_id, []).append(p)
    for s in page:
        s.tree = find(s.person_id)
        s.pics = photos.get(s.pk, [])[:4]
    week = timezone.now() - timedelta(days=7)
    return render(request, "shajara/boshqaruv/hikoyalar.html", {
        "section": "stories", "page": page, "q": q, "period": period, "with_photos": request.GET.get("rasm") == "1",
        "qs": _querystring(request),
        "kpi": {
            "all": PersonStory.objects.count(),
            "week": PersonStory.objects.filter(created_at__gte=week).count(),
            "authors": PersonStory.objects.exclude(author=None).values("author").distinct().count(),
            "with_photos": PersonStory.objects.filter(photos__isnull=False, photos__deleted_at__isnull=True)
                                             .distinct().count(),
        },
    })


class _Picture:
    """One picture on the Suratlar page: a gallery/story photo (deleted ones
    too: they are kept) or a person's current profile picture (Person.photo)."""

    def __init__(self, *, kind, pk, person, created_at, caption="", when="", uploaded_by=None, story=None,
                 deleted_at=None, deleted_by=None, was_profile=False):
        self.kind, self.pk, self.person, self.created_at = kind, pk, person, created_at
        self.caption, self.when, self.uploaded_by, self.story = caption, when, uploaded_by, story
        self.deleted_at, self.deleted_by, self.was_profile = deleted_at, deleted_by, was_profile
        self.person_id = person.pk
        self.uploaded_by_id = uploaded_by.pk if uploaded_by else None
        self.is_profile = kind == "profile"


def _with_photo():
    return Person.objects.exclude(photo="").exclude(photo__isnull=True)


WHERE = ("all", "profile", "story", "gallery", "deleted")


@staff_required
def photo_list(request):
    _note_view(request, "Suratlar")
    q = request.GET.get("q", "").strip()
    where = request.GET.get("joyi", "all")
    where = where if where in WHERE else "all"
    period = request.GET.get("period", "all")
    since = timezone.now() - timedelta(days=PERIODS[period]) if period in PERIODS else None

    items = []
    if where != "profile":
        qs = PersonPhoto.all_objects.select_related("person", "uploaded_by", "story", "deleted_by")
        qs = qs.filter(deleted_at__isnull=where != "deleted")
        if q:
            qs = qs.filter(Q(caption__icontains=q) | Q(when__icontains=q) | Q(person__first_name__icontains=q)
                           | Q(person__last_name__icontains=q) | Q(uploaded_by__username__icontains=q))
        if where == "story":
            qs = qs.filter(story__isnull=False)
        elif where == "gallery":
            qs = qs.filter(story__isnull=True)
        if since:
            qs = qs.filter(created_at__gte=since)
        items += [_Picture(kind="photo", pk=p.pk, person=p.person, created_at=p.created_at, caption=p.caption,
                           when=p.when, uploaded_by=p.uploaded_by, story=p.story, deleted_at=p.deleted_at,
                           deleted_by=p.deleted_by, was_profile=p.was_profile) for p in qs]
    if where in ("all", "profile"):
        people = _with_photo().select_related("added_by")
        if q:
            people = people.filter(Q(first_name__icontains=q) | Q(last_name__icontains=q)
                                   | Q(added_by__username__icontains=q))
        if since:  # no upload time is kept for profile pictures: last change of the person
            people = people.filter(updated_at__gte=since)
        items += [_Picture(kind="profile", pk=p.pk, person=p, created_at=p.updated_at, uploaded_by=p.added_by)
                  for p in people]
    items.sort(key=lambda it: it.deleted_at or it.created_at, reverse=True)

    page = _page(request, items, 30)
    find = _tree_finder()
    for p in page:
        p.tree = find(p.person_id)
    week = timezone.now() - timedelta(days=7)
    profiles = _with_photo()
    live = PersonPhoto.objects
    return render(request, "shajara/boshqaruv/suratlar.html", {
        "section": "photos", "page": page, "q": q, "period": period, "where": where,
        "qs": _querystring(request),
        "kpi": {
            "all": live.count() + profiles.count(),
            "profiles": profiles.count(),
            "week": live.filter(created_at__gte=week).count(),
            "deleted": PersonPhoto.all_objects.filter(deleted_at__isnull=False).count(),
            "people": Person.objects.filter(Q(pk__in=live.values("person"))
                                            | Q(pk__in=profiles.values("pk"))).count(),
        },
    })


@staff_required
def photo_file(request, pk):
    from .photos import _private_file
    return _private_file(get_object_or_404(PersonPhoto.all_objects, pk=pk).image)


@staff_required
def profile_photo_file(request, pk):
    from .photos import _private_file
    person = get_object_or_404(Person, pk=pk)
    if not person.photo:
        raise Http404
    return _private_file(person.photo)


@staff_required
@require_POST
def profile_photo_delete(request, pk):
    person = get_object_or_404(Person, pk=pk)
    if person.photo:
        PersonPhoto.keep_profile_file(person, person.photo.name, request.user)   # the file and a row stay
        person.photo = None
        person.save(update_fields=["photo", "updated_at"])
        log_activity(request, "admin_content", detail=f"Profil surati o'chirildi: {person.full_name} #{person.pk}"[:300])
        messages.success(request, "Profil surati olib tashlandi. U bazada qoldi: «O'chirilganlar» bo'limida.")
    return redirect(_back(request, "boshqaruv:photos"))


@staff_required
@require_POST
def story_delete(request, pk):
    story = get_object_or_404(PersonStory.objects.select_related("person", "author"), pk=pk)
    detail = f"Hikoya o'chirildi: «{story.title or story.text[:40]}» — {story.person.full_name}" \
             f" (muallif: {story.author.username if story.author else '—'})"
    story.delete()   # its pictures stay in the person's gallery (story FK is SET_NULL)
    log_activity(request, "admin_content", person=None, detail=detail[:300])
    messages.success(request, "Hikoya o'chirildi. Unga biriktirilgan suratlar shaxs galereyasida qoldi.")
    return redirect(_back(request, "boshqaruv:stories"))


@staff_required
@require_POST
def photo_delete(request, pk):
    photo = get_object_or_404(PersonPhoto.all_objects.select_related("person", "uploaded_by"), pk=pk)
    detail = f"Surat o'chirildi: {photo.person.full_name} #{photo.pk}" \
             f" (yuklagan: {photo.uploaded_by.username if photo.uploaded_by else '—'})"
    if photo.deleted_at is None:
        photo.soft_delete(request.user)
        log_activity(request, "admin_content", detail=detail[:300])
        messages.success(request, "Surat o'chirildi. U bazada qoldi: «O'chirilganlar» bo'limida tiklash mumkin.")
    return redirect(_back(request, "boshqaruv:photos"))


@staff_required
@require_POST
def photo_restore(request, pk):
    photo = get_object_or_404(PersonPhoto.all_objects.select_related("person"), pk=pk)
    if photo.deleted_at is not None:
        photo.deleted_at, photo.deleted_by = None, None
        photo.save(update_fields=["deleted_at", "deleted_by"])
        log_activity(request, "admin_content", detail=f"Surat tiklandi: {photo.person.full_name} #{photo.pk}"[:300])
        messages.success(request, "Surat tiklandi: u yana shaxs galereyasida.")
    return redirect(_back(request, "boshqaruv:photos"))


def _back(request, fallback):
    nxt = request.POST.get("next", "")
    return nxt if nxt.startswith("/boshqaruv/") and "//" not in nxt else fallback
