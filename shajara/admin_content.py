"""Admin panel → Hikoyalar and Suratlar: what families wrote and uploaded,
in one place, newest first, with the tree each belongs to.

These come from private family trees, so opening either page is written to
the activity log (once a day per admin, not on every page turn)."""
from datetime import timedelta

from django.contrib import messages
from django.core.cache import cache
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .activity import log_activity
from .admin_views import _components, _page, _querystring, staff_required
from .models import PersonPhoto, PersonStory, Tree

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
          .annotate(photo_count=Count("photos")).order_by("-created_at"))
    if q:
        qs = qs.filter(Q(title__icontains=q) | Q(text__icontains=q) | Q(person__first_name__icontains=q)
                       | Q(person__last_name__icontains=q) | Q(author__username__icontains=q))
    if request.GET.get("rasm") == "1":
        qs = qs.filter(photos__isnull=False).distinct()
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
            "with_photos": PersonStory.objects.filter(photos__isnull=False).distinct().count(),
        },
    })


@staff_required
def photo_list(request):
    _note_view(request, "Suratlar")
    q = request.GET.get("q", "").strip()
    where = request.GET.get("joyi", "all")
    qs = PersonPhoto.objects.select_related("person", "uploaded_by", "story").order_by("-created_at")
    if q:
        qs = qs.filter(Q(caption__icontains=q) | Q(when__icontains=q) | Q(person__first_name__icontains=q)
                       | Q(person__last_name__icontains=q) | Q(uploaded_by__username__icontains=q))
    if where == "story":
        qs = qs.filter(story__isnull=False)
    elif where == "gallery":
        qs = qs.filter(story__isnull=True)
    qs, period = _period(request, qs)
    page = _page(request, qs, 30)
    find = _tree_finder()
    for p in page:
        p.tree = find(p.person_id)
    week = timezone.now() - timedelta(days=7)
    return render(request, "shajara/boshqaruv/suratlar.html", {
        "section": "photos", "page": page, "q": q, "period": period, "where": where,
        "qs": _querystring(request),
        "kpi": {
            "all": PersonPhoto.objects.count(),
            "week": PersonPhoto.objects.filter(created_at__gte=week).count(),
            "uploaders": PersonPhoto.objects.exclude(uploaded_by=None).values("uploaded_by").distinct().count(),
            "people": PersonPhoto.objects.values("person").distinct().count(),
        },
    })


@staff_required
def photo_file(request, pk):
    from .photos import _private_file
    return _private_file(get_object_or_404(PersonPhoto, pk=pk).image)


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
    photo = get_object_or_404(PersonPhoto.objects.select_related("person", "uploaded_by"), pk=pk)
    detail = f"Surat o'chirildi: {photo.person.full_name} #{photo.pk}" \
             f" (yuklagan: {photo.uploaded_by.username if photo.uploaded_by else '—'})"
    photo.image.delete(save=False)
    photo.delete()
    log_activity(request, "admin_content", detail=detail[:300])
    messages.success(request, "Surat o'chirildi.")
    return redirect(_back(request, "boshqaruv:photos"))


def _back(request, fallback):
    nxt = request.POST.get("next", "")
    return nxt if nxt.startswith("/boshqaruv/") and "//" not in nxt else fallback
