import json
import re
import math

from django.contrib import messages
from django.contrib.auth import get_user_model, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.http import Http404, HttpResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import resolve, reverse
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from . import acquisition, config, photos, share_cards
from .activity import log_activity
from .public_views import site_url, tree_stats
from .forms import (
    AcceptRequestForm, CommentForm, ConnectionRequestForm, LoginForm,
    PasswordResetRequestForm, PersonForm, RegionForm, RegisterForm, SetNewPasswordForm,
    StoryForm, TreeCreateForm, TreeImportForm, TreeSettingsForm,
)
from .models import (
    ConnectionRequest, Family, Person, PersonPhoto, PersonStory, QuizAttempt, Tree, TreeGratitude, TreeMember, UserProfile,
)
from .tree import (
    attach_existing, can_change_person, can_delete_in_tree, can_edit_in_tree, can_edit_tree, can_view_tree,
    compute_levels,
    tree_role,
    export_tree_json, get_or_create_child_family, get_or_create_spouse_family,
    group_people_by_level, import_tree_json, level_label, my_person_id, next_intro, next_steps, person_ids_in_tree,
    sibling_groups,
)

User = get_user_model()

def relation_intro(relation, anchor, root_id):
    """Warm, concrete heading and one-line promise for the add-a-relative form."""
    mine = anchor.id == root_id
    own = anchor.first_name + "ning"
    what = {
        "ota": ("Otangizni qo'shamiz" if mine else f"{own} otasini qo'shamiz",
                "Ismini yozing — shajarangiz ildizi shu yerdan o'sadi."),
        "ona": ("Onangizni qo'shamiz" if mine else f"{own} onasini qo'shamiz",
                "Ismini yozing — qolgan ma'lumotni keyin to'ldirsangiz ham bo'ladi."),
        "farzand": ("Farzandingizni qo'shamiz" if mine else f"{own} farzandini qo'shamiz",
                    "Ismini yozing va jinsini tanlang — o'zi to'g'ri joyga tushadi."),
        "akauka": ("Aka-uka yoki opa-singilingizni qo'shamiz" if mine else f"{own} aka-uka yoki opa-singilini qo'shamiz",
                   "Ismini yozing — bir oiladan bo'lgani uchun ota-onasi avtomatik bog'lanadi."),
        "turmush": ("Turmush o'rtog'ingizni qo'shamiz" if mine else f"{own} turmush o'rtog'ini qo'shamiz",
                    "Ismini yozing — er-xotin xaritada yonma-yon turadi."),
    }
    return what[relation]


RELATION_TITLES = {
    "ota": "Otasini qo'shish",
    "ona": "Onasini qo'shish",
    "farzand": "Farzand qo'shish",
    "akauka": "Aka/uka, opa/singil qo'shish",
    "turmush": "Turmush o'rtog'ini qo'shish",
}


# ---------------------------------------------------------------- helpers --

def get_viewable_tree(request, tree_key):
    tree = get_object_or_404(Tree, public_id=tree_key)
    if not can_view_tree(request.user, tree):
        return None
    return tree


def note_staff_view(request, tree):
    """Staff can open private trees to review data; each such look is logged."""
    if tree.owner_id != request.user.id and not tree.is_public and request.user.is_staff:
        log_activity(request, "admin_view_private", tree=tree, detail=request.path[:300])


def get_editable_tree(request, tree_key):
    """The tree, if the user may build it: the owner or an editor member."""
    tree = get_object_or_404(Tree, public_id=tree_key)
    if not can_edit_tree(request.user, tree):
        return None
    return tree


def get_owned_tree(request, tree_key):
    """The tree, if the user owns it — settings, deleting, sharing, backups."""
    tree = get_object_or_404(Tree, public_id=tree_key)
    if tree.owner_id != request.user.id:
        return None
    return tree


def safe_next(request):
    """A same-site address to return to after signing in or up (e.g. an invite)."""
    target = request.POST.get("next") or request.GET.get("next") or ""
    if target and url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()},
                                                   require_https=request.is_secure()):
        return target
    return ""


def private_response(response):
    """A tree page may hold family data, so keep it out of every shared cache
    (proxies, CDNs, the browser's back/forward store)."""
    response["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
    response["Pragma"] = "no-cache"
    return response


def families_json_for(families):
    return [
        {
            "id": f.id, "father_id": f.father_id, "mother_id": f.mother_id,
            "child_ids": [c.id for c in f.children.all()],
        }
        for f in families.values()
    ]


# ------------------------------------------------------------------- auth --

def register_view(request):
    if request.user.is_authenticated:
        return redirect("my_trees")
    from .config import get as config_get
    if request.method == "POST" and not config_get("signup_password_open"):
        messages.error(request, "Login va parol bilan ro'yxatdan o'tish hozir yopiq.")
        return redirect("register")
    initial_role = request.GET.get("rol", "")
    form = RegisterForm(request.POST or None, initial={"role": initial_role})
    next_url = safe_next(request)
    if request.method == "POST" and form.is_valid():
        cd = form.cleaned_data
        user = User(
            username=cd["username"], first_name=cd["first_name"],
            last_name=cd["last_name"],
        )
        user.set_password(cd["password1"])
        source, source_ref = acquisition.for_signup(request.session)
        try:
            with transaction.atomic():
                user.save()
                UserProfile.objects.create(user=user, region=cd.get("region", ""), district=cd.get("district", ""),
                                           phone=cd.get("phone", ""), role=cd.get("role", ""),
                                           source=source, source_ref=source_ref)
        except IntegrityError:
            # The same form sent twice (a second tap before the first answer
            # came back): the first one already made this account.
            # Same name + same password → it is this person's; just sign them in.
            existing = User.objects.filter(username__iexact=cd["username"]).first()
            if existing and existing.check_password(cd["password1"]):
                login(request, existing, backend="django.contrib.auth.backends.ModelBackend")
                return redirect(next_url or "my_trees")
            form.add_error("username", "Bu foydalanuvchi nomi hozirgina band qilindi. Boshqasini tanlang.")
            return render(request, "shajara/register.html", {"form": form, "next": next_url})
        log_activity(request, "register", user=user,
                     detail=f"{user.get_full_name()}{' · ' + cd['role'] if cd.get('role') else ''}")
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        return redirect(next_url or "my_trees")
    return render(request, "shajara/register.html", {"form": form, "next": next_url, **_telegram_choice(request)})


def _telegram_choice(request):
    """New people sign up through the Telegram bot first; the email + password
    form stays one tap away (?usul=parol) and opens by itself on a form error."""
    from . import telegram_bot

    from .config import get as config_get
    on = telegram_bot.signup_open()
    password_open = config_get("signup_password_open")
    show = on and (not password_open or request.method == "GET" and request.GET.get("usul") != "parol")
    return {"telegram_on": on, "telegram_first": show, "password_open": password_open,
            "signup_closed": not on and not password_open}


def username_suggest_view(request):
    """Used by the sign-up wizard: given a name, return a free username; given a
    typed username, say whether it is available. No account needed."""
    from .forms import slugify_username, unique_username

    typed = (request.GET.get("u") or "").strip().lower()
    if typed:
        valid = typed.replace("_", "").replace("-", "").isalnum()
        available = valid and not User.objects.filter(username__iexact=typed).exists()
        suggestion = typed if available else unique_username(typed)
        return JsonResponse({"username": typed, "valid": valid, "available": bool(available),
                             "suggestion": suggestion})
    first = (request.GET.get("first") or "").strip()
    last = (request.GET.get("last") or "").strip()
    if not first:
        return JsonResponse({"suggestion": ""})
    return JsonResponse({"suggestion": unique_username(first, last), "available": True, "valid": True})


def _get_profile(user):
    profile, _ = UserProfile.objects.get_or_create(user=user)
    return profile


@login_required
@require_POST
def tour_done_view(request):
    """The first-run guide was finished or dismissed — don't start it again."""
    UserProfile.objects.update_or_create(user=request.user, defaults={"tour_done": True})
    return JsonResponse({"ok": True})


class ShajaraLoginView(LoginView):
    template_name = "shajara/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True

    # Brute-force guard: after 5 wrong tries for the same IP + username, the
    # account is held for 15 minutes. Counters live in the cache, so a restart
    # or the window passing clears them on its own.
    MAX_TRIES = 5
    BLOCK_SECONDS = 15 * 60

    def get_context_data(self, **kwargs):
        from . import telegram_bot
        return {**super().get_context_data(**kwargs), "telegram_on": telegram_bot.enabled()}

    def get_success_url(self):
        """After a password sign-in, people without Telegram get one page
        asking them to link it (they can skip it)."""
        from urllib.parse import urlencode
        from . import telegram_bot
        from .models import TelegramAccount
        url = super().get_success_url()
        user = self.request.user
        if telegram_bot.enabled() and not TelegramAccount.objects.filter(user=user).exists():
            return reverse("telegram_link_prompt") + "?" + urlencode({"next": url})
        return url

    def _key(self):
        ip = self.request.META.get("REMOTE_ADDR", "")
        uname = (self.request.POST.get("username") or "").strip().lower()[:150]
        return f"login_fails:{ip}:{uname}"

    def post(self, request, *args, **kwargs):
        from django.core.cache import cache
        self._block_key = self._key()
        if (cache.get(self._block_key) or 0) >= self.MAX_TRIES:
            form = self.get_form()
            form.add_error(None, "Juda ko'p marta noto'g'ri urinish bo'ldi. Xavfsizlik uchun "
                                 "15 daqiqa kuting yoki parolingizni tiklang.")
            return self.render_to_response(self.get_context_data(form=form))
        return super().post(request, *args, **kwargs)

    def form_invalid(self, form):
        from django.core.cache import cache
        key = getattr(self, "_block_key", None) or self._key()
        cache.set(key, (cache.get(key) or 0) + 1, self.BLOCK_SECONDS)
        return super().form_invalid(form)

    def form_valid(self, form):
        from django.core.cache import cache
        cache.delete(getattr(self, "_block_key", None) or self._key())
        return super().form_valid(form)


@require_POST
def logout_view(request):
    logout(request)
    return redirect("login")


# ------------------------------------------------------- password reset --

def password_reset_request_view(request):
    """Forgot the password: the bot sends a one-time sign-in link to the
    account's Telegram (then a new password can be set in the profile).
    Accounts not linked to Telegram ask the admin, who can make the same
    link in the panel. The page answers the same way for every name typed,
    so it never tells which accounts exist."""
    from django.core.cache import cache
    from . import telegram_bot
    from .config import get as config_get
    from .models import LoginLink, TelegramAccount

    if request.user.is_authenticated:
        return redirect("my_trees")
    bot_on = telegram_bot.enabled()
    form = PasswordResetRequestForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = _find_account(form.cleaned_data["login"])
        acc = TelegramAccount.objects.filter(user=user, blocked_at__isnull=True).first() if user else None
        if acc and bot_on and user.is_active and cache.add(f"reset-link:{user.pk}", 1, 120):
            link = LoginLink.issue(user, None)
            url = telegram_bot._site() + reverse("login_link", args=[link.token])
            telegram_bot.send(acc.telegram_id,
                              "🔑 <b>e-Shajara: parolni tiklash</b>\n\nSaytga kirish uchun quyidagi tugmani bosing "
                              "(havola bir marta ishlaydi, 24 soat amal qiladi). Keyin profilingizda yangi parol "
                              "o'rnatishingiz mumkin.\n\nSiz so'ramagan bo'lsangiz — e'tibor bermang.",
                              reply_markup={"inline_keyboard": [[{"text": "Saytga kirish", "url": url}]]})
            log_activity(request, "password_reset", user=user, detail="Telegram'ga kirish havolasi yuborildi")
        request.session["reset_asked"] = True
        return redirect("password_reset")
    return render(request, "shajara/password_reset_request.html", {
        "form": form, "bot_on": bot_on, "asked": request.session.pop("reset_asked", False),
        "support": config_get("support_contact"),
    })


def _find_account(value):
    """A user by username, (old) email or phone number."""
    value = (value or "").strip()
    if not value:
        return None
    user = User.objects.filter(Q(username__iexact=value) | Q(email__iexact=value)).first()
    if user:
        return user
    digits = re.sub(r"\D", "", value)
    if len(digits) >= 9:
        profile = UserProfile.objects.filter(phone__endswith=digits[-9:]).select_related("user").first()
        if profile:
            return profile.user
    return None


# --------------------------------------------------------------- my trees --

@login_required
def my_trees_view(request):
    """Start page: the trees you own and the ones relatives, teachers or
    classmates let you into, with hints that fit who you said you are."""
    kind = request.GET.get("tur", "")
    owned = (
        Tree.objects.filter(owner=request.user).select_related("root_person")
        .annotate(num_members=Count("members", distinct=True)).order_by("-created_at")
    )
    shared = (
        Tree.objects.filter(members__user=request.user).select_related("root_person", "owner")
        .annotate(num_members=Count("members", distinct=True)).order_by("-created_at")
    )
    roles = dict(TreeMember.objects.filter(user=request.user).values_list("tree_id", "role"))
    # The kind tabs only help someone who has both kinds of tree.
    kinds = set(owned.values_list("kind", flat=True)) | set(shared.values_list("kind", flat=True))
    if kind in ("oilaviy", "talimiy"):
        owned, shared = owned.filter(kind=kind), shared.filter(kind=kind)
    owned, shared = list(owned), list(shared)
    for t in shared:
        t.my_role = roles.get(t.id)
    for t in (owned + shared)[:24]:
        stats = tree_stats(t)
        t.generations, t.people = stats["generations"], stats["people"]
    profile = _get_profile(request.user)
    from .feed import family_feed
    all_ids = list(Tree.objects.filter(Q(owner=request.user) | Q(members__user=request.user))
                   .values_list("id", flat=True).distinct())
    story_trees = list(Tree.objects.filter(id__in=all_ids).order_by("-created_at")[:20])
    from .models import Album
    my_albums = list((Album.objects.filter(cards__user=request.user) | Album.objects.filter(owner=request.user))
                     .distinct().order_by("-created_at")[:6])
    # The latest trees as cards: the one worked on last comes first.
    cards = sorted(owned + shared, key=lambda t: t.updated_at, reverse=True)[:6]
    for t in cards:
        if not hasattr(t, "people"):
            stats = tree_stats(t)
            t.generations, t.people = stats["generations"], stats["people"]
    feed = family_feed(request.user, all_ids)
    from .avlod_hooks import feed_posts
    try:
        posts = feed_posts(request.user, [t for t in cards if t.kind == "oilaviy"] or cards)
    except Exception:                            # a picture must never break the start page
        posts = []
    # Old photographs between the news, like posts in a feed: after the 1st, 4th, 7th...
    lenta = [{"kind": "act", "item": item} for item in feed]
    for i, post in enumerate(posts):
        lenta.insert(min(len(lenta), 1 + i * 4), {"kind": "tarix", "item": post})
    return render(request, "shajara/my_trees.html", {
        "story_trees": story_trees, "my_albums": my_albums, "cards": cards, "lenta": lenta,
        "feed": feed,
        "quick_start": profile.role not in ("oqituvchi", "talaba", "abituriyent", "ixlosmand"),
        "trees": owned, "shared_trees": shared, "kind": kind, "profile": profile,
        "show_kind_tabs": len(kinds) > 1 or bool(kind),
        "has_any": Tree.objects.filter(owner=request.user).exists() or bool(roles),
    })


@login_required
def tree_create_view(request):
    kind = request.GET.get("tur")
    if kind not in ("oilaviy", "talimiy"):
        kind = "talimiy" if _get_profile(request.user).is_learner else "oilaviy"
    form = TreeCreateForm(request.POST or None, initial={"kind": kind})
    if request.method == "POST" and form.is_valid():
        cd = form.cleaned_data
        learning = cd["kind"] == "talimiy"
        person = Person.objects.create(
            first_name=cd["first_name"], last_name=cd["last_name"],
            gender=cd["gender"], added_by=request.user,
        )
        tree = Tree.objects.create(
            owner=request.user, root_person=person, kind=cd["kind"],
            name=cd["tree_name"], description=cd["description"], visibility=cd["visibility"],
            subject=cd["subject"] if learning else "", era=cd["era"] if learning else "",
        )
        log_activity(request, "tree_create", tree=tree, person=person, detail=tree.name)
        return redirect("index", tree_key=tree.url_key)
    return render(request, "shajara/tree_create.html", {
        "form": form, "kind": form.data.get("kind", kind) if form.is_bound else kind,
    })


def _family_surname(last_name):
    """«Karimova» → «Karimov», so the tree is «Karimovlar oilasi» and the
    father gets the family name in its men's form."""
    name = (last_name or "").strip()
    if name.lower().endswith(("ova", "eva", "yeva", "ова", "ева")):
        return name[:-1]
    return name


@login_required
@require_POST
def tree_quick_start_view(request):
    """The first-visit form on «Shajaralarim»: you and (optionally) your
    parents in one go — the map opens with them already on it."""
    first = (request.POST.get("first_name") or "").strip()[:100]
    last = (request.POST.get("last_name") or "").strip()[:100]
    gender = "ayol" if request.POST.get("gender") == "ayol" else "erkak"
    father = (request.POST.get("father_name") or "").strip()[:100]
    mother = (request.POST.get("mother_name") or "").strip()[:100]
    if not first:
        messages.error(request, "Ismingizni yozing — shajara sizdan boshlanadi.")
        return redirect("my_trees")
    surname = _family_surname(last)
    with transaction.atomic():
        me = Person.objects.create(first_name=first, last_name=last, gender=gender, added_by=request.user)
        tree = Tree.objects.create(owner=request.user, root_person=me, kind="oilaviy",
                                   name=f"{surname}lar oilasi" if surname else f"{first}ning oilasi")
        added = []
        if father or mother:
            fam = get_or_create_child_family(me)
            if father:
                fam.father = Person.objects.create(first_name=father, last_name=surname, gender="erkak",
                                                   added_by=request.user)
                added.append((fam.father, "otasi"))
            if mother:
                fam.mother = Person.objects.create(first_name=mother, gender="ayol", added_by=request.user)
                added.append((fam.mother, "onasi"))
            fam.save()
    log_activity(request, "tree_create", tree=tree, person=me, detail=f"{tree.name} (tezkor boshlash)")
    for person, word in added:
        log_activity(request, "person_add", tree=tree, person=person,
                     detail=f"{person.full_name} — {me.full_name}ning {word} «{tree.name}»")
    if added:
        messages.success(request, "Shajarangiz tayyor! Endi bobo-buvilaringizni qo'shing — kartochkani bosing.")
    return redirect("index", tree_key=tree.url_key)


MAX_ARCHIVE_BYTES = 20 * 1024 * 1024     # pictures may ride along; nginx allows 25 MB


@login_required
def tree_import_create_view(request):
    form = TreeImportForm(request.POST or None, request.FILES or None)
    error = None
    if request.method == "POST" and form.is_valid():
        upload = form.cleaned_data["backup_file"]
        try:
            if upload.size > MAX_ARCHIVE_BYTES:
                raise ValueError("arxiv fayli juda katta (ko'pi bilan 20 MB).")
            data = json.loads(upload.read().decode("utf-8"))
            if not isinstance(data, dict) or "people" not in data or "root_key" not in data:
                raise ValueError("Fayl formati noto'g'ri.")
            with transaction.atomic():
                root_person = import_tree_json(request.user, data)
                if not root_person:
                    raise ValueError("Fayldagi bosh odam topilmadi.")
                tree = Tree.objects.create(
                    owner=request.user, root_person=root_person, kind=form.cleaned_data["kind"],
                    name=form.cleaned_data["tree_name"], visibility=form.cleaned_data["visibility"],
                )
            log_activity(request, "tree_import", tree=tree,
                         detail=f"{tree.name}: {len(data.get('people', []))} ta shaxs")
            return redirect("index", tree_key=tree.url_key)
        except (ValueError, KeyError, UnicodeDecodeError) as e:
            error = f"Fayl o'qib bo'lmadi: {e}"

    return render(request, "shajara/tree_import.html", {"form": form, "error": error})


@login_required
def tree_settings_view(request, tree_key):
    tree = get_owned_tree(request, tree_key)
    if not tree:
        return HttpResponseForbidden("Sizda bu shajara sozlamalarini o'zgartirish huquqi yo'q.")

    form = TreeSettingsForm(request.POST or None, instance=tree)
    if request.method == "POST" and form.is_valid():
        form.save()
        log_activity(request, "tree_update", tree=tree,
                     detail=f"{tree.name} ({tree.get_visibility_display()})")
        messages.success(request, "Shajara sozlamalari saqlandi.")
        return redirect("tree_overview", tree_key=tree.url_key)
    in_tree = person_ids_in_tree(tree.root_person)
    return render(request, "shajara/tree_settings.html", {
        "form": form, "tree": tree, "people_count": len(in_tree),
        "locked_count": Person.objects.filter(pk__in=in_tree, locked=True).count(),
    })


@require_POST
@login_required
def tree_delete_view(request, tree_key):
    tree = get_owned_tree(request, tree_key)
    if not tree:
        return HttpResponseForbidden("Sizda bu shajarani o'chirish huquqi yo'q.")
    name = tree.name
    log_activity(request, "tree_delete", detail=name)
    tree.delete()
    messages.success(request, f'"{name}" shajarasi o\'chirildi.')
    return redirect("my_trees")


@login_required
def tree_overview_view(request, tree_key):
    tree = get_viewable_tree(request, tree_key)
    if not tree:
        return HttpResponseForbidden("Bu shajara sizga ko'rinmaydi.")

    gave_gratitude = TreeGratitude.objects.filter(tree=tree, user=request.user).exists()
    comment_qs = tree.comments.select_related("author").order_by("-created_at")
    paginator = Paginator(comment_qs, 8)
    page_obj = paginator.get_page(request.GET.get("page"))
    role = tree_role(request.user, tree)
    levels, overview_people, _ = compute_levels(tree.root_person)
    generations = (max(levels.values()) - min(levels.values()) + 1) if levels else 0
    best = (
        QuizAttempt.objects.filter(tree=tree, user=request.user).order_by("-score", "-created_at").first()
    )
    token = share_cards.make_token("avlod", tree.pk)
    share_page = site_url(request) + reverse("share_avlod", args=[token])
    yetti = {
        "generations": generations, "filled": min(generations, 7),
        "share_url": share_page, "card_url": reverse("share_avlod_png", args=[token]),
        "text": (f"Men {generations} avlodimni bilaman! Yetti otangni bilasanmi? #YettiOtam" if generations >= 7
                 else f"Men 7 avloddan {generations} tasini bilaman. Yetti otangni bilasanmi? #YettiOtam"),
    }
    return private_response(render(request, "shajara/tree_overview.html", {
        "tree": tree, "is_owner": role == "owner", "role": role,
        "can_edit": role in ("owner", "muharrir"),
        "people_count": len(levels),
        "generations": generations, "yetti": yetti,
        "members": tree.members.select_related("user"),
        "best_attempt": best,
        "gave_gratitude": gave_gratitude,
        "comments": page_obj,
        "page_obj": page_obj,
        "comment_form": CommentForm(),
        "avlod_on": config.get("avlod_open") or request.user.is_staff,
        "avlod_hook": overview_hook(tree, overview_people, role, request.user),
    }))


def overview_hook(tree, people, role, user):
    if not role or tree.is_learning or not (config.get("avlod_open") or user.is_staff):
        return ""
    from .avlod_hooks import tree_hooks
    hooks = tree_hooks(tree, people)
    return hooks[0] if hooks else ""


@require_POST
@login_required
def toggle_gratitude_view(request, tree_key):
    tree = get_viewable_tree(request, tree_key)
    if not tree:
        return HttpResponseForbidden("Bu shajara sizga ko'rinmaydi.")
    obj, created = TreeGratitude.objects.get_or_create(tree=tree, user=request.user)
    if not created:
        obj.delete()
    else:
        log_activity(request, "gratitude", tree=tree, detail=tree.name)
    return redirect("tree_overview", tree_key=tree.url_key)


@require_POST
@login_required
def toggle_gratitude_public_view(request, tree_key):
    """Say 🙏 rahmat from the public "Eng katta shajaralar" leaderboard — works
    for any tree there (not only ones the visitor can open), then returns to the
    leaderboard. Family-tree details never load here; only the thank is toggled."""
    tree = get_object_or_404(Tree, public_id=tree_key)
    obj, created = TreeGratitude.objects.get_or_create(tree=tree, user=request.user)
    if not created:
        obj.delete()
    else:
        log_activity(request, "gratitude", tree=tree, detail=tree.name)
    nxt = request.POST.get("next", "")
    if nxt and url_has_allowed_host_and_scheme(nxt, {request.get_host()}, require_https=request.is_secure()):
        return redirect(nxt)
    return redirect("top_trees")


@require_POST
@login_required
def add_comment_view(request, tree_key):
    tree = get_viewable_tree(request, tree_key)
    if not tree:
        return HttpResponseForbidden("Bu shajara sizga ko'rinmaydi.")
    form = CommentForm(request.POST)
    if form.is_valid():
        tree.comments.create(author=request.user, text=form.cleaned_data["text"])
        log_activity(request, "comment_add", tree=tree, detail=form.cleaned_data["text"][:120])
    return redirect("tree_overview", tree_key=tree.url_key)


@login_required
def public_trees_view(request):
    """The library: public learning trees first, family trees on their own tab."""
    kind = request.GET.get("tur", "talimiy")
    if kind not in ("oilaviy", "talimiy"):
        kind = "talimiy"
    q = (request.GET.get("q") or "").strip()
    base = Tree.objects.filter(visibility="public")
    trees = base.filter(kind=kind).select_related("root_person", "owner")
    if q:
        trees = trees.filter(
            Q(name__icontains=q) | Q(subject__icontains=q) | Q(era__icontains=q)
            | Q(description__icontains=q) | Q(root_person__first_name__icontains=q)
        )
    trees = (
        trees.annotate(num_gratitude=Count("gratitudes", distinct=True), num_comments=Count("comments", distinct=True))
        .order_by("-num_gratitude", "-num_comments", "-created_at")
    )
    return render(request, "shajara/public_trees.html", {
        "trees": trees, "kind": kind, "q": q,
        "learning_total": base.filter(kind="talimiy").count(),
        "family_total": base.filter(kind="oilaviy").count(),
    })


@login_required
def profile_view(request):
    trees = Tree.objects.filter(owner=request.user)
    profile = _get_profile(request.user)
    region_form = RegionForm(request.POST or None, initial={
        "region": profile.region, "district": profile.district, "phone": profile.phone, "role": profile.role})
    if request.method == "POST" and region_form.is_valid():
        profile.region = region_form.cleaned_data["region"]
        profile.district = region_form.cleaned_data["district"]
        profile.phone = region_form.cleaned_data["phone"]
        profile.role = region_form.cleaned_data["role"]
        profile.save(update_fields=["region", "district", "phone", "role"])
        messages.success(request, "Profilingiz saqlandi.")
        return redirect("profile")
    from django.conf import settings
    from .models import TelegramAccount
    owned = list(trees.select_related("root_person").order_by("-created_at"))
    shared = list(Tree.objects.filter(members__user=request.user).select_related("owner").order_by("-created_at"))
    for t in owned + shared:
        st = tree_stats(t)
        t.people, t.generations = st["people"], st["generations"]
    return render(request, "shajara/profile.html", {
        "owned_trees": owned, "shared_trees": shared,
        "people_total": sum(t.people for t in owned),
        "generations_max": max((t.generations for t in owned + shared), default=0),
        "tg": TelegramAccount.objects.filter(user=request.user).first(),
        "sponsor": getattr(request.user, "sponsor", None),
        "tg_bot": settings.TELEGRAM_BOT_USERNAME,
        "password_form": SetNewPasswordForm(),
        "region_form": region_form, "profile_region": profile.get_region_display() if profile.region else "",
        "trees_count": trees.count(),
        "shared_count": request.user.tree_memberships.count(),
        "profile": profile,
        "public_count": trees.filter(visibility="public").count(),
        "stories_count": request.user.stories_written.count(),
        "sent_count": request.user.sent_requests.count(),
        "accepted_count": request.user.sent_requests.filter(status="accepted").count(),
    })


def login_link_view(request, token):
    """A one-time sign-in link made by an admin (boshqaruv → user page)."""
    from django.utils import timezone
    from .models import LoginLink

    link = LoginLink.objects.filter(token=token).select_related("user").first()
    if link is None or not link.is_valid or not link.user.is_active:
        messages.error(request, "Bu kirish havolasi eskirgan yoki allaqachon ishlatilgan. Admin bilan bog'laning.")
        return redirect("login")
    if not LoginLink.objects.filter(pk=link.pk, used_at__isnull=True).update(used_at=timezone.now()):
        return redirect("login")
    if request.user.is_authenticated:
        logout(request)
    login(request, link.user, backend="django.contrib.auth.backends.ModelBackend")
    log_activity(request, "login_link", detail=f"admin: {link.created_by.username}" if link.created_by
                 else ("bot tugmasi" if link.next_url else "parolni tiklash (Telegram)"))
    if link.next_url.startswith("/") and not link.next_url.startswith("//"):
        # The bot's «Shajarani ochish» / «Saytni ochish»: straight there.
        from urllib.parse import urlsplit
        parts = urlsplit(link.next_url)
        if "xush=1" in parts.query:
            try:
                match = resolve(parts.path)
            except Http404:
                match = None
            if match and match.url_name == "index":
                request.session["joined_welcome"] = str(match.kwargs["tree_key"])
            return redirect(parts.path)
        return redirect(link.next_url)
    from .models import TelegramAccount
    if TelegramAccount.objects.filter(user=link.user).exists():
        messages.success(request, "Xush kelibsiz! Xohlasangiz, quyida yangi parol o'rnating.")
        return redirect(f"{reverse('profile')}#xavfsizlik")
    messages.success(request, "Xush kelibsiz! Endi hisobingizni Telegram'ga ulang — keyin parolsiz kirasiz.")
    return redirect("telegram_link_prompt")


@login_required
@require_POST
def telegram_password_view(request):
    """Someone who signs in through Telegram may also set a password (to sign
    in with name + password too). Telegram already proved who they are, so no
    old password is asked."""
    from django.contrib.auth import update_session_auth_hash
    from .models import TelegramAccount

    if not TelegramAccount.objects.filter(user=request.user).exists():
        return redirect("profile")
    form = SetNewPasswordForm(request.POST)
    if form.is_valid():
        request.user.set_password(form.cleaned_data["password1"])
        request.user.save(update_fields=["password"])
        update_session_auth_hash(request, request.user)
        log_activity(request, "password_reset", detail="Telegram foydalanuvchisi parol o'rnatdi")
        messages.success(request, f"Parol saqlandi. Endi «{request.user.username}» nomi va parol bilan ham kira olasiz.")
    else:
        errors = [e for errs in form.errors.values() for e in errs]
        messages.error(request, " ".join(errors) or "Parolni saqlab bo'lmadi.")
    return redirect(f"{reverse('profile')}#xavfsizlik")


# ------------------------------------------------------------------- tree --

def memory_counts(people):
    """Mark each person with how many pictures and stories they have (n_photos,
    n_stories) and return the tree's totals: how many people have a picture
    and how many have a story."""
    ids = list(people)
    photo_n = dict(PersonPhoto.objects.filter(person_id__in=ids).values("person_id")
                   .annotate(n=Count("id")).values_list("person_id", "n"))
    story_n = dict(PersonStory.objects.filter(person_id__in=ids).values("person_id")
                   .annotate(n=Count("id")).values_list("person_id", "n"))
    with_photo = with_story = 0
    for pid, p in people.items():
        p.n_photos = photo_n.get(pid, 0) + (1 if p.photo else 0)
        p.n_stories = story_n.get(pid, 0)
        with_photo += bool(p.n_photos)
        with_story += bool(p.n_stories)
    return {"with_photo": with_photo, "with_story": with_story}


MEMORY_MIN_PEOPLE = 4


def memory_step(tree, people, levels, me_id):
    """Once a tree has a few people, one suggestion in the «next step» card is
    to write down a memory: about the eldest relative nobody has written about
    yet, those who have passed away first — theirs are the stories that get lost."""
    if len(people) < MEMORY_MIN_PEOPLE:
        return None
    candidates = [p for p in people.values() if not p.n_stories and p.id != me_id]
    if not candidates:
        return None
    p = min(candidates, key=lambda q: (not q.death_year, levels.get(q.id, 0), q.id))
    return {
        "anchor": p.id, "relation": "xotira", "kind": "memory",
        "title": f"{p.first_name} haqida bir xotira yozing",
        "hint": "Bir voqea, odati yoki aytgan gapi — oila kitobiga ham kiradi",
        "url": reverse("person_detail", args=[tree.url_key, p.id]) + "#yozish",
    }


@login_required
def index_view(request, tree_key):
    """The tree map. Everyone who may see the tree gets the same board; only
    the owner also gets the add-a-relative shortcuts."""
    tree = get_viewable_tree(request, tree_key)
    if not tree:
        return HttpResponseForbidden("Bu shajara sizga ko'rinmaydi.")
    note_staff_view(request, tree)

    root = tree.root_person
    levels, people, families = compute_levels(root)
    memories = memory_counts(people)
    rows = group_people_by_level(people, levels)
    rows_list = [
        {"level": lvl, "label": level_label(lvl, root.full_name), "groups": sibling_groups(rows[lvl], families)}
        for lvl in sorted(rows.keys())
    ]

    can_edit = can_edit_tree(request.user, tree)
    if can_edit and request.user.is_authenticated and request.session.get("last_tree") != tree.url_key:
        request.session["last_tree"] = tree.url_key     # written only when it changes
    role = tree_role(request.user, tree)
    me_id = my_person_id(request.user, tree, people)
    guide = {}
    if role in ("muharrir", "kuzatuvchi") and not me_id and not tree.is_learning:
        # A relative who came by an invite: before any advice, find out which
        # card is theirs — otherwise «Otangizni qo'shing» means the root's father.
        guide = {"whoami": True, "whoami_people": [
            {"id": p.id, "label": f"{p.full_name}{f' ({p.display_year})' if p.display_year else ''}"}
            for p in sorted(people.values(), key=lambda p: (levels[p.id], p.first_name.lower()))
        ]}
    elif can_edit:
        # a few spare suggestions: the card hides the ones a person marked «kerak emas»
        steps, progress = next_steps(tree, people, families, levels, limit=7, me_id=me_id,
                                     own_branch=bool(me_id) and me_id != root.id)
        memory = memory_step(tree, people, levels, me_id) if not tree.is_learning else None
        if memory:
            # second, so the next relative to add still leads the list
            steps.insert(1, memory)
        if steps:
            progress.update(memories)
            member_name = people[me_id].first_name if me_id and me_id != root.id else None
            guide = {"next_steps": steps, "next_progress": progress,
                     "next_intro": next_intro(progress["people"], member_name)}

    welcome = None
    if request.session.get("joined_welcome") == tree.url_key and me_id and me_id != root.id:
        del request.session["joined_welcome"]
        steps = guide.get("next_steps") or []
        welcome = {"person": people[me_id], "people": len(people),
                   "generations": (max(levels.values()) - min(levels.values()) + 1) if levels else 1,
                   "first_url": steps[0]["url"] if steps else ""}

    waiting = []
    if can_edit and not tree.is_learning and not guide.get("whoami"):
        from .collab_views import waiting_relatives
        waiting = [w for w in waiting_relatives(tree, people, families, me_id) if not w["invite"]]

    # Just added someone from the map: open their card, where the photo and
    # memory buttons are, so the new relative gets more than a name.
    just_added = request.session.pop("just_added", None) if can_edit else None
    if just_added not in people:
        just_added = None

    avlod_hooks = []
    if role and not tree.is_learning and (config.get("avlod_open") or request.user.is_staff):
        from .avlod_hooks import tree_hooks
        avlod_hooks = tree_hooks(tree, people)

    return private_response(render(request, "shajara/tree.html", {
        "tree": tree, "root": root, "rows": rows_list, "just_added": just_added,
        "avlod_hooks": avlod_hooks,
        "can_write": role is not None,
        "waiting": waiting[:3], "waiting_count": len(waiting), "welcome": welcome,
        "families_json": families_json_for(families),
        "can_edit": can_edit, "me_id": me_id if me_id != root.id else None, "is_owner": role == "owner",
        "saved_layout": tree.layout or {},
        **guide,
    }))


@login_required
@require_POST
def tree_whoami_view(request, tree_key):
    """A member says which card on the map is theirs — or, missing from the
    tree, whose child they are, and goes on to add themselves."""
    tree = get_object_or_404(Tree.objects.select_related("root_person"), public_id=tree_key)
    member = TreeMember.objects.filter(tree=tree, user=request.user).first()
    if not member:
        return HttpResponseForbidden("Bu faqat shajara a'zolari uchun.")
    try:
        pid = int(request.POST.get("person") or 0)
    except ValueError:
        pid = 0
    in_tree = person_ids_in_tree(tree.root_person)
    if pid not in in_tree:
        messages.error(request, "Ro'yxatdan bir kishini tanlang.")
        return redirect("index", tree_key=tree.url_key)

    if request.POST.get("action") == "child":
        # «Men hali yo'qman»: add yourself as the chosen person's child.
        if not member.can_edit:
            messages.error(request, "Sizda odam qo'shish huquqi yo'q — shajara egasidan so'rang.")
            return redirect("index", tree_key=tree.url_key)
        return redirect(f"{reverse('add_relative', args=[tree.url_key])}?anchor={pid}&relation=farzand&men=1")

    taken = TreeMember.objects.filter(tree=tree, person_id=pid).exclude(pk=member.pk).select_related("user").first()
    if pid == tree.root_person_id or taken:
        who = tree.owner.username if pid == tree.root_person_id else taken.user.username
        messages.error(request, f"Bu kartochka allaqachon @{who} ga tegishli. O'zingizni tanlang.")
        return redirect("index", tree_key=tree.url_key)
    member.person_id = pid
    member.save(update_fields=["person"])
    log_activity(request, "member_whoami", tree=tree, detail=f"@{request.user.username}")
    messages.success(request, "Tayyor! Endi maslahatlar sizga qarab beriladi.")
    return redirect("index", tree_key=tree.url_key)


MAX_LAYOUT_CARDS = 5000


@login_required
@require_POST
def tree_layout_view(request, tree_key):
    """Saves (or, with an empty set, clears) the card arrangement the owner
    made on the map. Only people who belong to the tree are kept."""
    tree = get_editable_tree(request, tree_key)
    if not tree:
        return JsonResponse({"ok": False, "error": "Faqat shajara egasi tartibni saqlay oladi."}, status=403)
    try:
        raw = json.loads(request.body.decode("utf-8") or "{}").get("positions")
    except (ValueError, AttributeError, UnicodeDecodeError):
        raw = None
    if not isinstance(raw, dict) or len(raw) > MAX_LAYOUT_CARDS:
        return JsonResponse({"ok": False, "error": "Noto'g'ri ma'lumot."}, status=400)

    def number(n):
        return isinstance(n, (int, float)) and not isinstance(n, bool) and math.isfinite(n) and abs(n) < 1e6

    members = person_ids_in_tree(tree.root_person) if raw else set()
    clean = {}
    for key, value in raw.items():
        if not (isinstance(key, str) and key.isdigit() and int(key) in members):
            continue
        if isinstance(value, list) and len(value) == 2 and all(number(n) for n in value):
            clean[key] = [round(value[0], 1), round(value[1], 1)]

    tree.layout = clean
    tree.save(update_fields=["layout"])
    log_activity(request, "tree_layout", tree=tree,
                 detail=f"{len(clean)} ta karta" if clean else "avtomatik tartibga qaytarildi")
    return JsonResponse({"ok": True, "saved": len(clean)})


def preview_redirect_view(request, tree_key):
    """The old "sof ko'rinish" address; that page is now the map itself."""
    return redirect("index", tree_key=tree_key, permanent=True)


def record_export(request, tree, kind, people_count=0, generations=0):
    """Write the check record a PDF or picture carries; returns it."""
    from .models import ExportRecord
    return ExportRecord.objects.create(
        tree=tree, tree_name=tree.name, tree_kind=tree.kind, root_name=tree.root_person.full_name,
        kind=kind, created_by=request.user, people_count=people_count, generations=generations,
        contributors=1 + tree.members.filter(role="muharrir").count(),
    )


def paid_history(tree, user=None):
    """The «Avlodlar tarixi» chapter for the book, if the family has paid for
    it; the admins get it free."""
    from .models import AvlodTarixi
    rec = AvlodTarixi.objects.filter(tree=tree).first()
    if rec and rec.status == "paid" and rec.content:
        return rec.content
    if getattr(user, "is_staff", False):
        from . import avlod
        return avlod.build(tree, rec.answers if rec else {}, drafts=True)
    return None


class pdf_slot:
    """One book at a time for a person: a second click while the first
    book is still being made gets «wait», not a second build in the queue."""

    def __init__(self, request, what):
        self.key = f"pdf-busy:{request.user.pk}:{what}"

    def __enter__(self):
        from django.core.cache import cache
        self.got = cache.add(self.key, 1, 180)
        return self.got

    def __exit__(self, *exc):
        if self.got:
            from django.core.cache import cache
            cache.delete(self.key)


def pdf_busy():
    response = HttpResponse("Kitob hali tayyorlanmoqda — bir oz kuting, u o'zi yuklanadi.", status=429,
                            content_type="text/plain; charset=utf-8")
    response["Retry-After"] = "10"
    return response


@login_required
def tree_pdf_view(request, tree_key):
    """The tree as a printable book (see book.py). Anyone who can see the
    tree may take it home; each copy gets its own check code."""
    from .book import BOOK_THEMES, build_book

    tree = get_viewable_tree(request, tree_key)
    if not tree:
        return HttpResponseForbidden("Bu shajara sizga ko'rinmaydi.")
    note_staff_view(request, tree)
    style = request.GET.get("uslub") if request.GET.get("uslub") in BOOK_THEMES else "classic"

    levels, _, _ = compute_levels(tree.root_person)
    record = record_export(request, tree, "pdf", len(levels), len(set(levels.values())))
    contributors = [
        (m.user.get_full_name() or f"@{m.user.username}", "Muharrir")
        for m in tree.members.filter(role="muharrir").select_related("user")
    ]
    with pdf_slot(request, f"tree-{tree.pk}") as free:
        if not free:
            return pdf_busy()
        # «Avlodlar tarixi» is a book of its own (avlod_pdf_view), not part of this one
        pdf, _ = build_book(
            tree, code=record.pretty_code,
            verify_url=request.build_absolute_uri(reverse("verify_export", args=[record.code])),
            tree_url=request.build_absolute_uri(reverse("tree_overview", args=[tree.url_key])),
            contributors=contributors, sources=tree.source_list, style=style,
        )
    response = HttpResponse(pdf, content_type="application/pdf")
    slug = slugify(tree.name) or "shajara"
    disposition = "inline" if request.GET.get("korish") else "attachment"
    response["Content-Disposition"] = f'{disposition}; filename="{slug}-kitob.pdf"'
    log_activity(request, "tree_export", tree=tree,
                 detail=f"PDF kitob ({BOOK_THEMES[style]['label']}): {tree.name} ({record.pretty_code})")
    return private_response(response)


def verify_export_view(request, code):
    """Public check page behind the QR code on every book and picture."""
    from .models import ExportRecord
    record = ExportRecord.objects.select_related("created_by", "tree").filter(code=code.upper().replace("-", "")[-10:]).first()
    return render(request, "shajara/verify.html", {"record": record, "code": code}, status=200 if record else 404)


@login_required
def tree_export_view(request, tree_key):
    tree = get_owned_tree(request, tree_key)
    if not tree:
        return HttpResponseForbidden("Shajarani faqat uning egasi arxivlay oladi.")

    data = export_tree_json(tree.root_person)
    data["tree_name"] = tree.name
    data["archived_at"] = timezone.now().isoformat()
    response = HttpResponse(json.dumps(data, ensure_ascii=False, indent=2), content_type="application/json")
    slug = slugify(tree.name) or "shajara"
    response["Content-Disposition"] = f'attachment; filename="{slug}-arxiv-{timezone.localdate():%Y-%m-%d}.json"'
    log_activity(request, "tree_export", tree=tree, detail=f"Arxiv: {tree.name}")
    return private_response(response)


@login_required
def person_detail_view(request, tree_key, pk):
    tree = get_viewable_tree(request, tree_key)
    if not tree:
        return HttpResponseForbidden("Bu shajara sizga ko'rinmaydi.")
    person = get_object_or_404(Person, pk=pk)
    if pk not in person_ids_in_tree(tree.root_person):
        return HttpResponseForbidden("Bu shaxs bu shajaraga tegishli emas.")
    note_staff_view(request, tree)

    levels, _, _ = compute_levels(tree.root_person)
    father, mother = None, None
    if person.child_family_id:
        fam = person.child_family
        father, mother = fam.father, fam.mother

    marriages = []
    for fam, spouse in person.spouses():
        marriages.append({"family": fam, "spouse": spouse, "children": list(fam.children.all())})

    can_edit = can_edit_in_tree(request.user, tree, person)
    role = tree_role(request.user, tree)
    stories = list(person.stories.select_related("author").order_by("created_at"))
    pictures = list(person.photos.select_related("uploaded_by"))
    for ph in pictures:
        ph.can_change = ph.uploaded_by_id == request.user.id or role == "owner"
    for s in stories:
        s.can_edit = s.author_id == request.user.id
        s.can_delete = s.can_edit or role == "owner"
        s.pictures = [ph for ph in pictures if ph.story_id == s.id]
    lvl = levels.get(pk, 0)
    from .collab_views import _card_holder
    holder = _card_holder(tree, person) if role is not None else None
    is_me = holder is not None and holder.pk == request.user.pk
    return private_response(render(request, "shajara/person_detail.html", {
        "card_holder": holder, "is_me": is_me,
        "can_invite": can_edit_tree(request.user, tree) and holder is None and not person.death_year,
        "tree": tree, "root": tree.root_person, "person": person,
        "person_level": "Bu siz" if is_me else (
            level_label(lvl, tree.root_person.full_name) if pk != tree.root_person_id else "Bosh shaxs"),
        "can_edit": can_edit,
        "can_change": can_change_person(request.user, tree, person),
        "can_lock": role == "owner",
        "can_delete": can_delete_in_tree(request.user, tree, person) and not person.rooted_trees.exists(),
        "can_write": role is not None,
        "father": father, "mother": mother,
        "marriages": marriages,
        "siblings": person.siblings(),
        "stories": stories,
        "gallery": [ph for ph in pictures if not ph.story_id],
        "photo_count": len(pictures), "photo_max": photos.per_person(),
        "photo_room": len(pictures) < photos.per_person(),
        "story_prompts": STORY_PROMPTS,
    }))


# Questions that help someone start writing about a relative.
STORY_PROMPTS = [
    ("Bolaligi", "Bolaligi qayerda, qanday o'tgan?"),
    ("Kasbi va mehnati", "Qanday ish qilgan, nima bilan faxrlangan?"),
    ("Esda qolgan so'zi", "Doim aytadigan gapi, nasihati nima edi?"),
    ("Oilaviy an'ana", "Oilada undan qolgan odat yoki taom bormi?"),
    ("Qiyin yillar", "Urush, ko'chish yoki boshqa sinovli kunlarda nima bo'lgan?"),
]


def _story_target(request, tree_key, pk):
    """(tree, person, error response) for the story views."""
    tree = get_viewable_tree(request, tree_key)
    if not tree or tree_role(request.user, tree) is None:
        return None, None, HttpResponseForbidden("Hikoyani faqat shajara a'zolari yoza oladi.")
    if pk not in person_ids_in_tree(tree.root_person):
        return None, None, HttpResponseForbidden("Bu shaxs bu shajaraga tegishli emas.")
    return tree, get_object_or_404(Person, pk=pk), None


def warn_ai_text(request, text):
    """A memory that reads like a chatbot's reply («aniq bilmaganim sababli…»)
    would go into the family book as it is: say so, so it can be fixed."""
    from .avlod import ai_leak
    phrase = ai_leak(text)
    if phrase:
        messages.warning(request, f"Diqqat: hikoyada «{phrase}» degan ibora bor — bu sun'iy intellekt javobidan "
                                  "ko'chirilgan matnga o'xshaydi. U oila kitobiga shu holicha tushadi; kerak bo'lsa, "
                                  "tahrirlab qo'ying.")


@require_POST
@login_required
def add_story_view(request, tree_key, pk):
    tree, person, denied = _story_target(request, tree_key, pk)
    if denied:
        return denied
    form = StoryForm(request.POST)
    if form.is_valid():
        d = form.cleaned_data
        story = person.stories.create(author=request.user, title=d["title"].strip(), when=d["when"].strip(),
                                      text=d["text"].strip())
        log_activity(request, "story_add", tree=tree, person=person, detail=person.full_name)
        messages.success(request, "Hikoya saqlandi — rahmat, oila xotirasi boyidi.")
        warn_ai_text(request, story.text)
        files = request.FILES.getlist("images")
        if files:
            saved, rejected = photos.attach_photos(request, person, files, when=story.when, story=story)
            photos.report(request, saved, rejected)
        return redirect(reverse("person_detail", args=[tree.url_key, pk]) + f"#hikoya-{story.pk}")
    messages.error(request, "Hikoya matnini yozing.")
    return redirect(reverse("person_detail", args=[tree.url_key, pk]) + "#hikoyalar")


@require_POST
@login_required
def story_edit_view(request, tree_key, pk, story_id):
    tree, person, denied = _story_target(request, tree_key, pk)
    if denied:
        return denied
    story = get_object_or_404(PersonStory, pk=story_id, person=person)
    if story.author_id != request.user.id:
        return HttpResponseForbidden("Hikoyani faqat uning muallifi tahrirlay oladi.")
    form = StoryForm(request.POST)
    if form.is_valid():
        d = form.cleaned_data
        story.title, story.when, story.text = d["title"].strip(), d["when"].strip(), d["text"].strip()
        story.save(update_fields=["title", "when", "text", "updated_at"])
        log_activity(request, "story_edit", tree=tree, person=person, detail=person.full_name)
        messages.success(request, "Hikoya yangilandi.")
        warn_ai_text(request, story.text)
        files = request.FILES.getlist("images")
        if files:
            saved, rejected = photos.attach_photos(request, person, files, when=story.when, story=story)
            photos.report(request, saved, rejected)
    else:
        messages.error(request, "Hikoya matni bo'sh bo'lmasin.")
    return redirect(reverse("person_detail", args=[tree.url_key, pk]) + f"#hikoya-{story.pk}")


@require_POST
@login_required
def story_delete_view(request, tree_key, pk, story_id):
    tree, person, denied = _story_target(request, tree_key, pk)
    if denied:
        return denied
    story = get_object_or_404(PersonStory, pk=story_id, person=person)
    if story.author_id != request.user.id and tree_role(request.user, tree) != "owner":
        return HttpResponseForbidden("Hikoyani faqat muallifi yoki shajara egasi o'chira oladi.")
    story.delete()
    log_activity(request, "story_delete", tree=tree, person=person, detail=person.full_name)
    messages.success(request, "Hikoya o'chirildi.")
    return redirect(reverse("person_detail", args=[tree.url_key, pk]) + "#hikoyalar")


LOCKED_TEXT = "Bu shaxs shajara egasi tomonidan qulflangan — uni faqat shajara egasi o'zgartira oladi."


@require_POST
@login_required
def person_lock_view(request, tree_key, pk):
    """The owner locks a person (or unlocks); «hammasi» locks or unlocks the whole tree at once."""
    tree = get_owned_tree(request, tree_key)
    if not tree:
        return HttpResponseForbidden("Faqat shajara egasi qulflay oladi.")
    lock = request.POST.get("lock") == "1"
    in_tree = person_ids_in_tree(tree.root_person)
    if request.POST.get("scope") == "hammasi":
        count = Person.objects.filter(pk__in=in_tree).update(locked=lock)
        log_activity(request, "person_lock", tree=tree, detail=f"{'Qulflandi' if lock else 'Ochildi'}: hammasi ({count})")
        messages.success(request, f"{count} kishi qulflandi — endi ularni faqat siz o'zgartira olasiz." if lock
                         else f"{count} kishining qulfi ochildi.")
        return redirect("tree_settings", tree_key=tree.url_key)
    if pk not in in_tree:
        return HttpResponseForbidden("Bu shaxs bu shajaraga tegishli emas.")
    person = get_object_or_404(Person, pk=pk)
    person.locked = lock
    person.save(update_fields=["locked"])
    log_activity(request, "person_lock", tree=tree, person=person,
                 detail=f"{'Qulflandi' if lock else 'Ochildi'}: {person.full_name}")
    messages.success(request, f"{person.first_name} qulflandi — endi uni faqat siz o'zgartira olasiz." if lock
                     else f"{person.first_name} qulfi ochildi.")
    return redirect("person_detail", tree_key=tree.url_key, pk=pk)


@login_required
def person_edit_view(request, tree_key, pk):
    tree = get_editable_tree(request, tree_key)
    if not tree:
        return HttpResponseForbidden("Sizda bu shaxsni tahrirlash huquqi yo'q.")
    person = get_object_or_404(Person, pk=pk)
    if not can_change_person(request.user, tree, person):
        return HttpResponseForbidden(LOCKED_TEXT if person.locked else "Sizda bu shaxsni tahrirlash huquqi yo'q.")

    form = PersonForm(request.POST or None, request.FILES or None, instance=person)
    if request.method == "POST" and form.is_valid():
        form.save()
        changed = ", ".join(form.changed_data) or "o'zgarishsiz"
        log_activity(request, "person_edit", tree=tree, person=person, detail=f"{person.full_name}: {changed}")
        return redirect("person_detail", tree_key=tree.url_key, pk=pk)

    return render(request, "shajara/person_form.html", {
        "form": form, "form_title": "Tahrirlash", "ask_gender": True,
        "cancel_tree_key": tree.url_key, "cancel_pk": pk, "tree": tree, "subject_person": person,
    })


@require_POST
@login_required
def person_delete_view(request, tree_key, pk):
    tree = get_editable_tree(request, tree_key)
    if not tree:
        return HttpResponseForbidden("Sizda bu shaxsni o'chirish huquqi yo'q.")
    person = get_object_or_404(Person, pk=pk)
    if not can_delete_in_tree(request.user, tree, person):
        return HttpResponseForbidden("Sizda bu shaxsni o'chirish huquqi yo'q.")
    rooted = person.rooted_trees.first()
    if rooted:
        messages.error(
            request,
            f"{person.full_name}ni o'chirib bo'lmaydi — bu shaxs \"{rooted.name}\" "
            "shajarasining bosh shaxsi.",
        )
        return redirect("person_detail", tree_key=tree.url_key, pk=pk)

    full_name = person.full_name
    related_family_ids = list(
        Family.objects.filter(Q(father=person) | Q(mother=person)).values_list("id", flat=True)
    )
    if person.child_family_id:
        related_family_ids.append(person.child_family_id)

    log_activity(request, "person_delete", tree=tree, detail=full_name)
    person.delete()

    for fid in related_family_ids:
        fam = Family.objects.filter(pk=fid).first()
        if fam and not fam.father_id and not fam.mother_id and not fam.children.exists():
            fam.delete()

    messages.success(request, f"{full_name} o'chirildi.")
    return redirect("index", tree_key=tree.url_key)


def follow_up(anchor, relation, family_id=None):
    """What «Saqlash va keyingisini qo'shish» adds next: more of the same
    around the same person, never a jump to somebody else in the tree.
    Returns (query string, button label) or None."""
    name = anchor.first_name
    fam = anchor.child_family
    if relation == "farzand":
        q = f"anchor={anchor.id}&relation=farzand" + (f"&family={family_id}" if family_id else "")
        return q, f"Saqlash va yana {name}ning farzandini qo'shish"
    if relation == "akauka":
        return f"anchor={anchor.id}&relation=akauka", f"Saqlash va yana {name}ning aka-uka, opa-singlini qo'shish"
    if relation == "ota" and not (fam and fam.mother_id):
        return f"anchor={anchor.id}&relation=ona", f"Saqlash va {name}ning onasini qo'shish"
    if relation == "ona" and not (fam and fam.father_id):
        return f"anchor={anchor.id}&relation=ota", f"Saqlash va {name}ning otasini qo'shish"
    if relation == "turmush":
        q = f"anchor={anchor.id}&relation=farzand" + (f"&family={family_id}" if family_id else "")
        return q, f"Saqlash va ularning farzandini qo'shish"
    return None


@login_required
def add_relative_view(request, tree_key):
    tree = get_editable_tree(request, tree_key)
    if not tree:
        return HttpResponseForbidden("Sizda bu shajaraga qarindosh qo'shish huquqi yo'q.")

    try:
        anchor_id = int(request.GET.get("anchor") or request.POST.get("anchor"))
    except (TypeError, ValueError):
        return HttpResponseForbidden("Noto'g'ri so'rov.")
    anchor = get_object_or_404(Person, pk=anchor_id)
    if not can_edit_in_tree(request.user, tree, anchor):
        return HttpResponseForbidden("Sizda bu joyga qarindosh qo'shish huquqi yo'q.")

    relation = request.GET.get("relation") or request.POST.get("relation")
    if relation not in RELATION_TITLES:
        return HttpResponseForbidden("Noto'g'ri so'rov.")
    # Parents and spouse are part of who a locked person is.
    if relation in ("ota", "ona", "turmush") and not can_change_person(request.user, tree, anchor):
        return HttpResponseForbidden(LOCKED_TEXT)

    family_raw = request.GET.get("family") or request.POST.get("family") or ""
    family_id = int(family_raw) if family_raw.isdigit() else None
    ask_gender = relation in ("farzand", "akauka", "turmush")
    # «Men hali yo'qman»: a member adds themselves as someone's child and the
    # new card becomes theirs.
    membership = None
    if relation == "farzand" and (request.GET.get("men") or request.POST.get("men")):
        membership = TreeMember.objects.filter(tree=tree, user=request.user, person__isnull=True).first()

    form = PersonForm(request.POST or None, request.FILES or None)
    if not ask_gender:
        form.fields.pop("gender", None)

    error = None
    if request.method == "POST" and form.is_valid():
        new_person = form.save(commit=False)
        new_person.added_by = request.user

        if relation in ("ota", "ona"):
            new_person.gender = "erkak" if relation == "ota" else "ayol"
            fam = get_or_create_child_family(anchor)
            slot_taken = fam.father_id if relation == "ota" else fam.mother_id
            if slot_taken:
                error = "Bu joy allaqachon band."
            else:
                new_person.save()
                if relation == "ota":
                    fam.father = new_person
                else:
                    fam.mother = new_person
                fam.save()

        elif relation == "farzand":
            if family_id:
                fam = get_object_or_404(Family, pk=family_id)
                if fam.father_id != anchor.id and fam.mother_id != anchor.id:
                    return HttpResponseForbidden("Noto'g'ri so'rov.")
            else:
                fam = anchor.parent_families().first()
                if not fam:
                    fam = Family.objects.create()
                    if anchor.gender == "erkak":
                        fam.father = anchor
                    else:
                        fam.mother = anchor
                    fam.save()
            new_person.child_family = fam
            new_person.save()

        elif relation == "akauka":
            fam = get_or_create_child_family(anchor)
            new_person.child_family = fam
            new_person.save()

        elif relation == "turmush":
            fam = get_or_create_spouse_family(anchor)
            slot_taken = fam.mother_id if anchor.gender == "erkak" else fam.father_id
            if slot_taken:
                error = "Bu joy allaqachon band."
            else:
                new_person.save()
                if anchor.gender == "erkak":
                    fam.mother = new_person
                else:
                    fam.father = new_person
                fam.save()

        if not error:
            log_activity(
                request, "person_add", tree=tree, person=new_person,
                detail=f"{new_person.full_name} — {anchor.full_name}ning {RELATION_TITLES[relation].split()[0].lower()}",
            )
            if membership and request.POST.get("who") == "parent":
                # a parent first; the member adds themselves under them next
                messages.success(request, f"{new_person.first_name} qo'shildi. Endi o'zingizni uning farzandi qilib qo'shing.")
                return redirect(f"{reverse('add_relative', args=[tree.url_key])}?anchor={new_person.id}&relation=farzand&men=1")
            if membership:
                membership.person = new_person
                membership.save(update_fields=["person"])
                messages.success(request, f"Xush kelibsiz, {new_person.first_name}! Endi o'z oilangizni qo'shing.")
            else:
                text = f"{new_person.first_name} shajaraga qo'shildi — zo'r, shajarangiz o'sib bormoqda!"
                if (config.get("avlod_open") or request.user.is_staff) and not tree.is_learning:
                    from .avlod_hooks import person_hook
                    hook = person_hook(new_person)
                    if hook:
                        text += " 📜 " + hook
                messages.success(request, text)
            if request.POST.get("save_next"):
                # carry on with the same person: another child, the other parent…
                anchor.refresh_from_db()
                nxt = follow_up(anchor, relation, fam.id if relation in ("farzand", "turmush") else None)
                if nxt:
                    return redirect(f"{reverse('add_relative', args=[tree.url_key])}?{nxt[0]}")
            request.session["just_added"] = new_person.id
            return redirect("index", tree_key=tree.url_key)

    intro_title, intro_lead = relation_intro(relation, anchor, my_person_id(request.user, tree))
    if membership:
        intro_title = f"{anchor.first_name}ning farzandini qo'shamiz"
        intro_lead = ("Bu o'zingiz bo'lsangiz — ismingizni yozing, shajarada «Siz» deb belgilanasiz. "
                      "Otangiz yoki onangiz bo'lsa — pastda shuni tanlang, keyin o'zingizni ularning ostiga qo'shasiz.")
    return render(request, "shajara/person_form.html", {
        "intro_lead": intro_lead,
        "form": form, "form_title": intro_title, "ask_gender": ask_gender,
        "cancel_tree_key": tree.url_key, "cancel_pk": anchor.id,
        "error": error, "is_add": True, "tree_key": tree.url_key,
        "anchor_id": anchor.id, "relation": relation, "family_id": family_id,
        "tree": tree, "anchor": anchor, "adding_self": bool(membership),
        "next_label": (follow_up(anchor, relation, family_id) or (None, None))[1],
        "relation_label": {"ota": "Otasi", "ona": "Onasi", "farzand": "Farzandi", "akauka": "Aka-uka / opa-singili",
                           "turmush": "Turmush o'rtog'i"}[relation],
    })


# --------------------------------------------------------------- linking --

@login_required
def quick_add_view(request):
    """The «＋» in the tab bar: back to the tree last built, with the person
    panel open on the user's own card (or the root), ready to add a relative.
    No tree yet: start one."""
    tree = None
    key = request.session.get("last_tree")
    if key:
        tree = Tree.objects.filter(public_id=key).first()
        if tree and not can_edit_tree(request.user, tree):
            tree = None
    if tree is None:
        tree = Tree.objects.filter(owner=request.user).order_by("-created_at").first()
    if tree is None:
        tree = (Tree.objects.filter(members__user=request.user, members__role="muharrir")
                .order_by("-created_at").first())
    if tree is None:
        return redirect("tree_create")
    return redirect(reverse("index", args=[tree.url_key]) + "?qosh=1")


@login_required
def search_users_view(request):
    q = (request.GET.get("q") or "").strip()
    results = []
    if q:
        results = list(
            User.objects.filter(username__icontains=q)
            .exclude(pk=request.user.pk)
            .order_by("username")[:20]
        )
    return render(request, "shajara/search.html", {"query": q, "results": results})


@login_required
def send_request_view(request, username):
    target = get_object_or_404(User, username=username)
    if target == request.user:
        return redirect("search_users")

    form = ConnectionRequestForm(request.POST or None, owner=request.user)
    if request.method == "POST" and form.is_valid():
        tree = form.cleaned_data["tree"]
        if ConnectionRequest.objects.filter(
            from_tree=tree, to_user=target, status="pending"
        ).exists():
            messages.error(request, "Bu foydalanuvchiga shu shajara orqali so'rov allaqachon yuborilgan.")
            return redirect("search_users")
        ConnectionRequest.objects.create(
            from_user=request.user, from_tree=tree, to_user=target,
            message=form.cleaned_data["message"],
        )
        log_activity(request, "request_send", tree=tree, detail=f"{target.username}ga «{tree.name}» orqali")
        messages.success(request, f"{target.username}ga so'rov yuborildi.")
        return redirect("search_users")

    return render(request, "shajara/send_request.html", {"form": form, "target": target})


@login_required
def requests_view(request):
    my_requests = ConnectionRequest.objects.filter(to_user=request.user).select_related("from_user", "from_tree")
    return render(request, "shajara/requests.html", {"my_requests": my_requests})


@require_POST
@login_required
def decline_request_view(request, pk):
    req = get_object_or_404(ConnectionRequest, pk=pk, to_user=request.user, status="pending")
    req.status = "declined"
    req.responded_at = timezone.now()
    req.save()
    log_activity(request, "request_decline", detail=f"{req.from_user.username} so'rovi")
    return redirect("requests")


@login_required
def accept_request_view(request, pk):
    req = get_object_or_404(ConnectionRequest, pk=pk, to_user=request.user, status="pending")
    my_trees = list(Tree.objects.filter(owner=request.user))
    tree_ids_by_person = {}
    all_person_ids = set()
    for t in my_trees:
        for pid in person_ids_in_tree(t.root_person):
            tree_ids_by_person[pid] = t
            all_person_ids.add(pid)

    form = AcceptRequestForm(request.POST or None, tree_person_ids=all_person_ids)
    error = None
    if request.method == "POST" and form.is_valid():
        anchor = form.cleaned_data["anchor"]
        relation = form.cleaned_data["relation"]
        requester_root = req.from_tree.root_person if req.from_tree else None
        if not requester_root:
            error = "So'rov yuborgan shajara topilmadi."
        elif requester_root.id in all_person_ids:
            error = "Bu odamlar allaqachon bir shajarada."
        else:
            ok, err = attach_existing(requester_root, anchor, relation)
            if ok:
                req.status = "accepted"
                req.responded_at = timezone.now()
                req.save()
                anchor_tree = tree_ids_by_person.get(anchor.id)
                log_activity(request, "request_accept", tree=anchor_tree, person=anchor,
                             detail=f"{req.from_user.username}: «{req.from_tree.name}» → {anchor.full_name}")
                return redirect("person_detail", tree_key=anchor_tree.url_key, pk=requester_root.id)
            error = err

    return render(request, "shajara/accept_flow.html", {"req": req, "form": form, "error": error})


@require_POST
def announcement_event_view(request, pk, event):
    """The page script reports that an announcement was seen, its button
    clicked or the announcement closed."""
    from .messaging import record
    from .models import Announcement

    if event not in ("seen", "click", "close"):
        return HttpResponse(status=404)
    announcement = Announcement.objects.filter(pk=pk).first()
    if announcement is not None:
        record(announcement, event, request.user)
    return HttpResponse(status=204)
