"""Admin panel → Shajaralar: every tree with its size, growth and a
completeness score; one tree's settings, owner, members, a JSON backup,
and deleting it (a backup is always written first)."""
import json
import os
import re
from collections import Counter, defaultdict
from datetime import timedelta

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.text import slugify

from .activity import log_activity
from .admin_views import _components, _count_of, _page, _querystring, staff_required
from .models import (
    MEMBER_ROLE_CHOICES, ActivityLog, MatchCandidate, Person, PersonStory, Tree, TreeComment, TreeGratitude,
    TreeMember,
)
from .tree import compute_levels, export_tree_json

User = get_user_model()
ABANDONED_DAYS = 30
GROWING_MIN = 5          # new people in 30 days to count as "growing fast"


# ------------------------------------------------------------- the score --

def group_metrics():
    """Per family group: people, how many have a year / place / photo, new in
    the last 30 days, last change, stories. One pass over ids and a few
    columns; cached for a minute next to _components()."""
    cached = cache.get("adm-group-metrics")
    if cached is not None:
        return cached
    component, _ = _components()
    month_ago = timezone.now() - timedelta(days=30)
    groups = defaultdict(lambda: {"n": 0, "year": 0, "place": 0, "photo": 0, "new_30": 0, "stories": 0,
                                  "last": None})
    rows = Person.objects.values_list("id", "birth_year", "birth_date", "birth_region", "birth_district",
                                      "location", "photo", "created_at", "updated_at")
    for pid, year, bdate, region, district, location, photo, created, updated in rows.iterator(chunk_size=5000):
        g = groups[component.get(pid, pid)]
        g["n"] += 1
        g["year"] += bool(year or bdate)
        g["place"] += bool(region or district or location)
        g["photo"] += bool(photo)
        g["new_30"] += created >= month_ago
        if g["last"] is None or updated > g["last"]:
            g["last"] = updated
    for pid in PersonStory.objects.values_list("person_id", flat=True):
        if pid in component:
            groups[component[pid]]["stories"] += 1
    result = dict(groups)
    cache.set("adm-group-metrics", result, 60)
    return result


def score(g, members=0):
    """0–100: how complete a tree is. Size 35, birth years 20, photos 15,
    places 10, stories 10, relatives who joined 10."""
    if not g or not g["n"]:
        return {"total": 0, "parts": []}
    n = g["n"]
    parts = [
        ("Shaxslar soni", round(min(n / 30, 1) * 35), 35, f"{n} ta (30+ to'liq)"),
        ("Tug'ilgan yili", round(g["year"] / n * 20), 20, f"{g['year']} / {n}"),
        ("Surati", round(g["photo"] / n * 15), 15, f"{g['photo']} / {n}"),
        ("Tug'ilgan joyi", round(g["place"] / n * 10), 10, f"{g['place']} / {n}"),
        ("Hikoyalar", round(min(g["stories"] / 5, 1) * 10), 10, f"{g['stories']} ta (5+ to'liq)"),
        ("Qo'shilgan qarindoshlar", 10 if members else 0, 10, f"{members} a'zo"),
    ]
    return {"total": sum(p[1] for p in parts), "parts": parts}


# ----------------------------------------------------------------- list --

TREE_SORTS = {
    "created": (lambda t: t.created_at, True), "people": (lambda t: t.people_count, True),
    "score": (lambda t: t.score, True), "growth": (lambda t: t.new_30, True),
    "changed": (lambda t: t.last_change or t.created_at, True), "name": (lambda t: t.name.lower(), False),
    "owner": (lambda t: t.owner.username.lower(), False),
}


@staff_required
def tree_list(request):
    q = (request.GET.get("q") or "").strip()
    visibility = request.GET.get("visibility", "all")
    kind = request.GET.get("kind", "all")
    status = request.GET.get("status", "all")
    sort = request.GET.get("sort", "created")

    qs = Tree.objects.select_related("owner", "root_person").annotate(
        member_n=_count_of(TreeMember, "tree"),
        gratitude_n=_count_of(TreeGratitude, "tree"), comment_n=_count_of(TreeComment, "tree"),
    )
    if kind in ("oilaviy", "talimiy"):
        qs = qs.filter(kind=kind)
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(owner__username__icontains=q)
                       | Q(root_person__first_name__icontains=q) | Q(root_person__last_name__icontains=q))
    if visibility in ("public", "private"):
        qs = qs.filter(visibility=visibility)

    component, sizes = _components()
    metrics = group_metrics()
    per_group = Counter(component.get(r) for r in Tree.objects.values_list("root_person_id", flat=True))
    cut = timezone.now() - timedelta(days=ABANDONED_DAYS)
    trees = []
    for t in qs:
        comp = component.get(t.root_person_id)
        g = metrics.get(comp)
        t.people_count = sizes.get(comp, 0)
        t.linked_count = per_group.get(comp, 0) - 1
        t.new_30 = g["new_30"] if g else 0
        t.last_change = g["last"] if g else None
        t.score = score(g, t.member_n)["total"]
        t.abandoned = (t.last_change or t.created_at) < cut
        if status == "abandoned" and not t.abandoned:
            continue
        if status == "growing" and t.new_30 < GROWING_MIN:
            continue
        if status == "empty" and t.people_count > 1:
            continue
        trees.append(t)
    key, reverse = TREE_SORTS.get(sort, TREE_SORTS["created"])
    trees.sort(key=key, reverse=reverse)

    all_trees = Tree.objects.count()
    return render(request, "shajara/boshqaruv/trees.html", {
        "section": "trees", "page": _page(request, trees, 25), "q": q, "visibility": visibility, "kind": kind,
        "status": status, "sort": sort, "qs": _querystring(request), "total": len(trees),
        "summary": _summary(component, sizes, metrics, all_trees),
        "backups": deleted_backups()[:10],
    })


def _summary(component, sizes, metrics, all_trees):
    cut = timezone.now() - timedelta(days=ABANDONED_DAYS)
    roots = list(Tree.objects.values_list("root_person_id", "created_at"))
    abandoned = growing = empty = 0
    for root, created in roots:
        g = metrics.get(component.get(root))
        last = (g["last"] if g else None) or created
        abandoned += last < cut
        growing += bool(g and g["new_30"] >= GROWING_MIN)
        empty += sizes.get(component.get(root), 0) <= 1
    return {"all": all_trees, "abandoned": abandoned, "growing": growing, "empty": empty,
            "new_people_30": sum(g["new_30"] for g in metrics.values())}


# --------------------------------------------------------------- detail --

class TreeSettingsForm(forms.ModelForm):
    class Meta:
        model = Tree
        fields = ["name", "description", "kind", "visibility", "subject", "era"]
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}
        labels = {"visibility": "Ko'rinishi"}


@staff_required
def tree_detail(request, pk):
    tree = get_object_or_404(Tree.objects.select_related("owner", "root_person"), pk=pk)
    form = TreeSettingsForm(instance=tree)

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "settings":
            form = TreeSettingsForm(request.POST, instance=tree)
            if form.is_valid():
                changed = ", ".join(form.changed_data) or "o'zgarish yo'q"
                form.save()
                log_activity(request, "admin_tree_update", tree=tree, detail=f"{tree.name}: {changed}")
                messages.success(request, "Shajara sozlamalari saqlandi.")
                return redirect("boshqaruv:tree_detail", pk=tree.pk)
        elif action == "toggle_visibility":
            tree.visibility = "private" if tree.is_public else "public"
            tree.save(update_fields=["visibility", "slug", "is_featured", "featured_at"])
            log_activity(request, "admin_tree_update", tree=tree, detail=f"{tree.name}: {tree.get_visibility_display()}")
            messages.success(request, f"«{tree.name}» endi {tree.get_visibility_display().lower()}.")
            return redirect("boshqaruv:tree_detail", pk=tree.pk)
        elif action == "owner":
            return _change_owner(request, tree)
        elif action in ("member_add", "member_role", "member_remove"):
            return _members(request, tree, action)
        elif action == "delete":
            return _delete(request, tree)

    component, sizes = _components()
    comp = component.get(tree.root_person_id)
    member_ids = [pid for pid, c in component.items() if c == comp]
    people = list(Person.objects.filter(pk__in=member_ids).order_by("last_name", "first_name"))
    linked = list(Tree.objects.filter(root_person_id__in=member_ids).exclude(pk=tree.pk).select_related("owner"))
    genders = Counter(p.gender for p in people)
    members = list(tree.members.select_related("user"))
    g = group_metrics().get(comp)
    levels, _, _ = compute_levels(tree.root_person)
    generations = (max(levels.values()) - min(levels.values()) + 1) if levels else 0

    return render(request, "shajara/boshqaruv/tree_detail.html", {
        "section": "trees", "tree": tree, "form": form, "people": people[:300], "people_total": len(people),
        "members": members, "roles": MEMBER_ROLE_CHOICES,
        "quiz_total": tree.quiz_attempts.count(),
        "linked": linked, "men": genders.get("erkak", 0), "women": genders.get("ayol", 0),
        "with_years": sum(1 for p in people if p.display_year),
        "with_place": sum(1 for p in people if p.birth_region or p.birth_district or p.location),
        "generations": generations, "score": score(g, len(members)), "metrics": g,
        "growth": _weekly_growth(member_ids),
        "abandoned": bool(g and g["last"] and g["last"] < timezone.now() - timedelta(days=ABANDONED_DAYS)),
        "activity": ActivityLog.objects.filter(tree=tree).select_related("user")[:20],
        "matches": MatchCandidate.objects.filter(status="pending")
                   .filter(Q(person_a_id__in=member_ids) | Q(person_b_id__in=member_ids))
                   .select_related("person_a", "person_b")[:10],
    })


def _weekly_growth(member_ids, weeks=12):
    today = timezone.localdate()
    monday = today - timedelta(days=today.weekday())
    start = monday - timedelta(weeks=weeks - 1)
    counts = Counter()
    for created in Person.objects.filter(pk__in=member_ids, created_at__date__gte=start).values_list("created_at", flat=True):
        d = timezone.localdate(created)
        counts[(d - start).days // 7] += 1
    rows = [{"start": start + timedelta(weeks=i), "n": counts.get(i, 0)} for i in range(weeks)]
    peak = max((r["n"] for r in rows), default=0) or 1
    for r in rows:
        r["pct"] = round(r["n"] * 100 / peak)
    return rows


def _change_owner(request, tree):
    name = (request.POST.get("username") or "").strip().lstrip("@")
    new_owner = User.objects.filter(username__iexact=name, is_active=True).first()
    if new_owner is None:
        messages.error(request, f"«{name}» nomli faol foydalanuvchi topilmadi.")
    elif new_owner.pk == tree.owner_id:
        messages.error(request, "U allaqachon shu shajaraning egasi.")
    else:
        old = tree.owner
        tree.owner = new_owner
        tree.save(update_fields=["owner"])
        TreeMember.objects.filter(tree=tree, user=new_owner).delete()
        if request.POST.get("keep_old") == "1":
            TreeMember.objects.get_or_create(tree=tree, user=old, defaults={"role": "muharrir", "invited_by": new_owner})
        log_activity(request, "admin_tree_update", tree=tree, detail=f"{tree.name}: egasi {old.username} → {new_owner.username}")
        messages.success(request, f"Shajara egasi endi @{new_owner.username}."
                         + (f" @{old.username} muharrir bo'lib qoldi." if request.POST.get("keep_old") == "1" else ""))
    return redirect("boshqaruv:tree_detail", pk=tree.pk)


def _members(request, tree, action):
    roles = dict(MEMBER_ROLE_CHOICES)
    role = request.POST.get("role", "muharrir")
    if role not in roles:
        role = "muharrir"
    if action == "member_add":
        name = (request.POST.get("username") or "").strip().lstrip("@")
        user = User.objects.filter(username__iexact=name, is_active=True).first()
        if user is None:
            messages.error(request, f"«{name}» nomli faol foydalanuvchi topilmadi.")
        elif user.pk == tree.owner_id:
            messages.error(request, "Egasi a'zo qilib qo'shilmaydi.")
        else:
            m, created = TreeMember.objects.get_or_create(tree=tree, user=user,
                                                          defaults={"role": role, "invited_by": request.user})
            if not created:
                messages.error(request, f"@{user.username} allaqachon a'zo.")
            else:
                log_activity(request, "admin_tree_update", tree=tree, detail=f"{tree.name}: +{user.username} ({roles[role]})")
                messages.success(request, f"@{user.username} {roles[role].lower()} sifatida qo'shildi.")
    else:
        member = TreeMember.objects.filter(tree=tree, pk=request.POST.get("member")).select_related("user").first()
        if member is None:
            raise Http404
        if action == "member_role":
            member.role = role
            member.save(update_fields=["role"])
            log_activity(request, "admin_tree_update", tree=tree, detail=f"{tree.name}: {member.user.username} → {roles[role]}")
            messages.success(request, f"@{member.user.username} endi {roles[role].lower()}.")
        else:
            member.delete()
            log_activity(request, "admin_tree_update", tree=tree, detail=f"{tree.name}: −{member.user.username}")
            messages.success(request, f"@{member.user.username} shajaradan chiqarildi.")
    return redirect(f"{request.path}#azolar")


# --------------------------------------------------------------- backup --

def backup_dir():
    path = getattr(settings, "TREE_BACKUP_DIR", None) or os.path.join(settings.BASE_DIR, "backups", "trees")
    os.makedirs(path, exist_ok=True)
    return path


def tree_snapshot(tree):
    data = export_tree_json(tree.root_person)
    data.update({
        "tree_name": tree.name, "tree_description": tree.description, "tree_kind": tree.kind,
        "tree_visibility": tree.visibility, "owner": tree.owner.username,
        "members": [{"user": m.user.username, "role": m.role} for m in tree.members.select_related("user")],
        "archived_at": timezone.now().isoformat(),
    })
    return data


def write_backup(tree, reason="delete"):
    stamp = timezone.localtime().strftime("%Y%m%d-%H%M%S")
    name = f"{stamp}-{reason}-{tree.pk}-{slugify(tree.name)[:40] or 'shajara'}.json"
    path = os.path.join(backup_dir(), name)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(tree_snapshot(tree), fh, ensure_ascii=False, indent=1)
    return name


def deleted_backups():
    try:
        names = sorted((n for n in os.listdir(backup_dir()) if n.endswith(".json")), reverse=True)
    except OSError:
        return []
    out = []
    for n in names:
        m = re.match(r"(\d{8})-(\d{6})-(\w+)-(\d+)-(.*)\.json$", n)
        if m:
            out.append({"file": n, "date": f"{m[1][6:8]}.{m[1][4:6]}.{m[1][:4]} {m[2][:2]}:{m[2][2:4]}",
                        "reason": m[3], "name": m[5].replace("-", " "),
                        "size": os.path.getsize(os.path.join(backup_dir(), n))})
    return out


@staff_required
def tree_backup(request, pk):
    """Download the tree as JSON (the same format owners archive and import)."""
    tree = get_object_or_404(Tree.objects.select_related("owner", "root_person"), pk=pk)
    response = HttpResponse(json.dumps(tree_snapshot(tree), ensure_ascii=False, indent=1),
                            content_type="application/json")
    response["Content-Disposition"] = (f'attachment; filename="{slugify(tree.name) or "shajara"}-'
                                       f'{timezone.localdate():%Y-%m-%d}.json"')
    log_activity(request, "admin_tree_update", tree=tree, detail=f"{tree.name}: JSON zaxira yuklab olindi")
    return response


@staff_required
def backup_file(request, name):
    if not re.fullmatch(r"[\w.-]+\.json", name):
        raise Http404
    path = os.path.join(backup_dir(), name)
    if not os.path.isfile(path):
        raise Http404
    with open(path, "rb") as fh:
        response = HttpResponse(fh.read(), content_type="application/json")
    response["Content-Disposition"] = f'attachment; filename="{name}"'
    return response


def _delete(request, tree):
    if request.POST.get("confirm_name") != tree.name:
        messages.error(request, "O'chirilmadi — tasdiqlash uchun shajara nomini aynan yozing.")
        return redirect("boshqaruv:tree_detail", pk=tree.pk)
    try:
        backup = write_backup(tree)
    except OSError as exc:
        messages.error(request, f"Zaxira nusxa yozilmadi ({exc}) — shajara o'chirilmadi.")
        return redirect("boshqaruv:tree_detail", pk=tree.pk)
    name, owner = tree.name, tree.owner.username
    log_activity(request, "admin_tree_delete", detail=f"{name} (egasi: {owner}), zaxira: {backup}")
    tree.delete()
    messages.success(request, f"«{name}» o'chirildi. Zaxira nusxa saqlandi: {backup}. Shaxslar bazada qoldi.")
    return redirect("boshqaruv:trees")
