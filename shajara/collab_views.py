"""Building one tree together.

The owner opens the tree's "A'zolar" page and makes an invite link, choosing
what the people who open it may do: an editor (muharrir) adds and edits
people, a viewer (kuzatuvchi) looks, writes stories and takes the self-test.
The link goes out by Telegram or any messenger; whoever opens it signs in (or
signs up) and joins. A family grows its tree this way — one relative starts,
the others fill in their branches — and a teacher gathers a class around a
learning tree.
"""

from datetime import timedelta
from urllib.parse import quote

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .activity import log_activity
from .forms import InviteForm, MemberRoleForm
from .models import MEMBER_ROLE_HELP, Person, QuizAttempt, Tree, TreeInvite, TreeMember
from .tree import can_edit_tree, person_ids_in_tree, tree_role

PERSON_INVITE_DAYS = 30

MAX_ACTIVE_INVITES = 20   # default; the admin panel may change it (config.py)


def _tree_or_404(tree_key):
    return get_object_or_404(Tree.objects.select_related("owner", "root_person"), public_id=tree_key)


@login_required
def members_view(request, tree_key):
    """Who builds this tree. Everyone in it sees the list; the owner also
    manages invites and roles here."""
    tree = _tree_or_404(tree_key)
    role = tree_role(request.user, tree)
    if role is None:
        return HttpResponseForbidden("Bu sahifa faqat shajara a'zolariga ko'rinadi.")
    is_owner = role == "owner"

    members = list(tree.members.select_related("user", "invited_by"))
    contributions = {}
    from .models import ActivityLog
    counted = ("person_add", "person_edit", "story_add")
    for user_id, action in ActivityLog.objects.filter(tree=tree, action__in=counted).values_list("user_id", "action"):
        contributions[user_id] = contributions.get(user_id, 0) + 1

    results = {}
    if tree.is_learning:
        for attempt in QuizAttempt.objects.filter(tree=tree).order_by("created_at"):
            row = results.setdefault(attempt.user_id, {"best": 0, "count": 0, "last": None})
            row["best"] = max(row["best"], attempt.percent)
            row["count"] += 1
            row["last"] = attempt.created_at
    for m in members:
        m.contributions = contributions.get(m.user_id, 0)
        m.quiz = results.get(m.user_id)

    invites = []
    if is_owner:
        for inv in tree.invites.filter(revoked=False).select_related("person"):
            if inv.is_expired:
                continue
            inv.url = request.build_absolute_uri(reverse("invite_accept", args=[inv.token]))
            text = (f"«{tree.name}» ta'limiy shajarasiga qo'shiling" if tree.is_learning
                    else f"Oilamiz shajarasini birga to'ldiraylik: «{tree.name}»")
            if inv.person_id:
                text = f"Oilamiz shajarasini birga to'ldiraylik, {inv.person.first_name}: «{tree.name}»"
            inv.telegram = f"https://t.me/share/url?url={quote(inv.url, safe='')}&text={quote(text, safe='')}"
            invites.append(inv)

    waiting, joined_count = [], 0
    if not tree.is_learning:
        from .tree import compute_levels, my_person_id
        levels, people, families = compute_levels(tree.root_person)
        waiting = waiting_relatives(tree, people, families, my_person_id(request.user, tree, people))
        joined_count = 1 + sum(1 for m in members if m.person_id)

    return render(request, "shajara/members.html", {
        "tree": tree, "role": role, "is_owner": is_owner,
        "waiting": waiting, "joined_count": joined_count, "can_invite": role in ("owner", "muharrir"),
        "owner_contributions": contributions.get(tree.owner_id, 0),
        "owner_quiz": results.get(tree.owner_id),
        "members": members, "invites": invites,
        "invite_form": InviteForm(), "role_help": MEMBER_ROLE_HELP,
        "just_created": request.GET.get("yangi", ""),
    })


@require_POST
@login_required
def invite_create_view(request, tree_key):
    tree = _tree_or_404(tree_key)
    if tree.owner_id != request.user.id:
        return HttpResponseForbidden("Faqat shajara egasi taklif havolasi yarata oladi.")
    form = InviteForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Huquq va muddatni tanlang.")
        return redirect("tree_members", tree_key=tree.url_key)
    active = [i for i in tree.invites.filter(revoked=False, person__isnull=True) if not i.is_expired]
    from .config import get as config_get
    if len(active) >= config_get("max_active_invites"):
        messages.error(request, "Faol havolalar juda ko'p. Keraksizlarini bekor qiling.")
        return redirect("tree_members", tree_key=tree.url_key)
    days = int(form.cleaned_data["ttl"])
    invite = TreeInvite.objects.create(
        tree=tree, role=form.cleaned_data["role"], created_by=request.user,
        expires_at=timezone.now() + timedelta(days=days) if days else None,
    )
    log_activity(request, "invite_create", tree=tree,
                 detail=f"{invite.get_role_display()}, {days or 'muddatsiz'} kun")
    return redirect(reverse("tree_members", args=[tree.url_key]) + f"?yangi={invite.pk}#taklif")


@require_POST
@login_required
def invite_revoke_view(request, tree_key, pk):
    tree = _tree_or_404(tree_key)
    if tree.owner_id != request.user.id:
        return HttpResponseForbidden("Faqat shajara egasi havolani bekor qila oladi.")
    invite = get_object_or_404(TreeInvite, pk=pk, tree=tree)
    invite.revoked = True
    invite.save(update_fields=["revoked"])
    log_activity(request, "invite_revoke", tree=tree, detail=invite.get_role_display())
    messages.success(request, "Havola bekor qilindi — endi u orqali hech kim qo'shila olmaydi.")
    return redirect("tree_members", tree_key=tree.url_key)


def invite_accept_view(request, token):
    """Opening an invite. Signed-out visitors see what they are invited to
    and sign in or up first; the address brings them back here."""
    invite = get_object_or_404(TreeInvite.objects.select_related("tree", "tree__owner", "created_by"), token=token)
    tree = invite.tree
    context = {"invite": invite, "tree": tree, "role_help": MEMBER_ROLE_HELP}
    if invite.is_active:
        # What the invited person (and a messenger's link preview) gets to see
        # before joining: the size of the tree and its picture.
        from .tree import compute_levels
        levels, _, _ = compute_levels(tree.root_person)
        context.update({
            "people_count": len(levels),
            "generations": len(set(levels.values())),
            "member_count": tree.members.count() + 1,
            "preview_url": request.build_absolute_uri(reverse("invite_preview", args=[invite.token])),
        })

    if invite.person_id and _card_holder(tree, invite.person) is None \
            and invite.person_id in person_ids_in_tree(tree.root_person):
        context["card"] = invite.person
    if not invite.is_active:
        context["dead"] = True
        return render(request, "shajara/invite.html", context, status=410)

    if not request.user.is_authenticated:
        from . import telegram_bot
        context["tg_join"] = telegram_bot.signup_open()
        return render(request, "shajara/invite.html", context)

    current = tree_role(request.user, tree)
    if current is not None:
        context["already"] = current
        return render(request, "shajara/invite.html", context)

    if request.method == "POST":
        joined, card = join_by_invite(invite, request.user, request=request)
        if joined:
            # One clear welcome on the map, once (see index_view).
            request.session["joined_welcome"] = tree.url_key
            if not card:
                messages.success(request, f"Siz «{tree.name}» shajarasiga qo'shildingiz.")
        return redirect("index", tree_key=tree.url_key)

    return render(request, "shajara/invite.html", context)


@require_POST
@login_required
def member_update_view(request, tree_key, pk):
    tree = _tree_or_404(tree_key)
    member = get_object_or_404(TreeMember.objects.select_related("user"), pk=pk, tree=tree)
    is_owner = tree.owner_id == request.user.id
    action = request.POST.get("action")

    if action == "leave" and member.user_id == request.user.id:
        member.delete()
        log_activity(request, "member_leave", tree=tree, detail=tree.name)
        messages.success(request, f"Siz «{tree.name}» shajarasidan chiqdingiz.")
        return redirect("my_trees")

    if not is_owner:
        return HttpResponseForbidden("Faqat shajara egasi a'zolarni boshqara oladi.")

    if action == "remove":
        name = member.user.username
        member.delete()
        log_activity(request, "member_remove", tree=tree, detail=name)
        messages.success(request, f"@{name} shajaradan chiqarildi.")
    elif action == "role":
        form = MemberRoleForm(request.POST)
        if form.is_valid() and form.cleaned_data["role"] != member.role:
            member.role = form.cleaned_data["role"]
            member.save(update_fields=["role"])
            log_activity(request, "member_role", tree=tree,
                         detail=f"@{member.user.username}: {member.get_role_display()}")
            messages.success(request, f"@{member.user.username} endi — {member.get_role_display().lower()}.")
    return redirect("tree_members", tree_key=tree.url_key)


# ------------------------------------------------- personal invites (card) --

def _card_holder(tree, person):
    """Who already is this card on the map: the owner for the root person,
    or the member who said «this is me»; None if nobody yet."""
    if person.pk == tree.root_person_id:
        return tree.owner
    m = TreeMember.objects.filter(tree=tree, person=person).select_related("user").first()
    return m.user if m else None


def _bind_to_card(tree, invite, user):
    """After joining through a personal invite: the new member is that card,
    unless someone took it meanwhile. Returns the person or None."""
    person = invite.person
    if person is None or _card_holder(tree, person) is not None \
            or person.pk not in person_ids_in_tree(tree.root_person):
        return None
    TreeMember.objects.filter(tree=tree, user=user, person__isnull=True).update(person=person)
    return person


def join_by_invite(invite, user, request=None):
    """`user` joins the invite's tree (from the invite page, or straight from
    the Telegram bot when they signed up through «Telegram orqali qo'shilish»).
    Returns (joined, card): card is the person they became, for a personal invite."""
    tree = invite.tree
    if not invite.is_active or tree_role(user, tree) is not None:
        return False, None
    try:
        with transaction.atomic():
            TreeMember.objects.create(tree=tree, user=user, role=invite.role, invited_by=invite.created_by)
    except IntegrityError:
        return False, None
    tree.__dict__.pop("_role_cache", None)      # tree_role() remembered «not a member» a moment ago
    TreeInvite.objects.filter(pk=invite.pk).update(uses=F("uses") + 1)
    log_activity(request, "member_join", user=user, tree=tree, detail=f"{tree.name} — {invite.get_role_display()}")
    card = _bind_to_card(tree, invite, user)
    if request is not None:
        site = request.build_absolute_uri("/").rstrip("/")
    else:
        from .telegram_bot import _site
        site = _site()
    _tell_inviter(invite, user, card, site)
    # Someone who came to a relative's tree is not starting their own:
    # the «create your first tree» guide would only lead them astray.
    from .models import UserProfile
    UserProfile.objects.update_or_create(user=user, defaults={"tour_done": True})
    return True, card


def _tell_inviter(invite, user, card, site):
    """A Telegram line to whoever made the invite: their relative came."""
    inviter = invite.created_by
    account = getattr(inviter, "telegram", None) if inviter else None
    if not account or account.blocked_at or inviter.pk == user.pk:
        return
    from django.utils.html import escape
    from .messaging import send_one
    who = escape(card.full_name if card else (user.first_name or user.username))
    url = site + (reverse("person_detail", args=[invite.tree.url_key, card.pk]) if card
                  else reverse("index", args=[invite.tree.url_key]))
    text = (f"🎉 <b>{who}</b> «{escape(invite.tree.name)}» shajarasiga qo'shildi — siz taklif qilgan edingiz.\n\n"
            f"Endi u o'z oilasi shoxini o'zi to'ldira oladi. Rahmat, oilani birlashtiryapsiz! 🌿\n{url}")
    try:
        send_one(account.telegram_id, text)
    except Exception:   # a Telegram hiccup must never spoil joining
        import logging
        logging.getLogger(__name__).exception("Taklif qilganga xabar yuborilmadi")


def person_invite_text(tree, person, inviter, people_count):
    """The ready message the relative gets (without the link, which goes on its own line)."""
    sign = inviter.first_name or inviter.username
    return (f"Assalomu alaykum, {person.first_name}! 🌿\n\n"
            f"Oilamiz shajarasini e-Shajara'da birga tuzyapmiz: «{tree.name}», hozir {people_count} kishi. "
            f"Siz ham shu yerdasiz.\n\n"
            f"Farzandlaringiz va nevaralaringizni o'zingiz qo'shib qo'ying — havola orqali kirsangiz, "
            f"darhol o'z kartangizdan boshlaysiz.\n\n— {sign}")


def _live_person_invite(tree, person):
    return (TreeInvite.objects.filter(tree=tree, person=person, revoked=False)
            .filter(Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now()))
            .order_by("-created_at").first())


@login_required
def person_invite_view(request, tree_key, pk):
    """«Sobirni taklif qilish» from a person's card: one personal link per
    person (made on the first press, reused after), with a ready message to
    send in Telegram or copy. The owner and editors may invite."""
    tree = _tree_or_404(tree_key)
    if not can_edit_tree(request.user, tree):
        return HttpResponseForbidden("Qarindoshlarni shajara egasi va muharrirlar taklif qila oladi.")
    in_tree = person_ids_in_tree(tree.root_person)
    if pk not in in_tree:
        return HttpResponseForbidden("Bu shaxs bu shajaraga tegishli emas.")
    person = get_object_or_404(Person, pk=pk)
    holder = _card_holder(tree, person)
    invite = _live_person_invite(tree, person)
    if request.method == "POST":
        if holder is None and not person.death_year and invite is None:
            invite = TreeInvite.objects.create(
                tree=tree, person=person, role="muharrir", created_by=request.user,
                expires_at=timezone.now() + timedelta(days=PERSON_INVITE_DAYS))
            log_activity(request, "invite_create", tree=tree, person=person,
                         detail=f"{person.full_name} uchun shaxsiy taklif")
        return redirect("person_invite", tree_key=tree.url_key, pk=person.pk)
    context = {"tree": tree, "person": person, "holder": holder, "invite": invite,
               "deceased": bool(person.death_year)}
    if invite and holder is None:
        url = request.build_absolute_uri(reverse("invite_accept", args=[invite.token]))
        text = person_invite_text(tree, person, request.user, len(in_tree))
        context.update({
            "url": url, "text": text,
            "telegram": f"https://t.me/share/url?url={quote(url, safe='')}&text={quote(text, safe='')}",
        })
    return render(request, "shajara/person_invite.html", context)


# ------------------------------------------------ «Kim hali kelmadi» panel --

ADULT_AGE = 16


def _birth_year(person):
    import re
    if person.birth_date:
        return person.birth_date.year
    m = re.search(r"\d{4}", person.birth_year or "")
    return int(m.group()) if m else None


def waiting_relatives(tree, people, families, me_id=None):
    """Living grown-up relatives who could carry on their own branch but are
    not in the tree as members yet, the emptiest branches and the closest
    to `me_id` first. [{person, reason, invite, distance}]. A whole family
    fills its tree this way: everyone invites the ones nearest to them."""
    from collections import deque
    taken = set(TreeMember.objects.filter(tree=tree, person__isnull=False).values_list("person_id", flat=True))
    taken.add(tree.root_person_id)
    invites = {}
    for inv in (TreeInvite.objects.filter(tree=tree, person__isnull=False, revoked=False)
                .filter(Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now())).order_by("created_at")):
        invites[inv.person_id] = inv

    kids_of_family = {}
    for p in people.values():
        if p.child_family_id:
            kids_of_family.setdefault(p.child_family_id, []).append(p.id)
    own_families = {}
    for f in families.values():
        for pid in (f.father_id, f.mother_id):
            if pid:
                own_families.setdefault(pid, []).append(f)

    def children(pid):
        return [k for f in own_families.get(pid, []) for k in kids_of_family.get(f.id, [])]

    # closeness: steps along parent / child / spouse links from the viewer
    start = me_id if me_id in people else tree.root_person_id
    dist, queue = {start: 0}, deque([start])
    while queue:
        pid = queue.popleft()
        p = people[pid]
        near = list(children(pid))
        fam = families.get(p.child_family_id) if p.child_family_id else None
        if fam:
            near += [x for x in (fam.father_id, fam.mother_id) if x]
        for f in own_families.get(pid, []):
            near += [x for x in (f.father_id, f.mother_id) if x and x != pid]
        for q in near:
            if q in people and q not in dist:
                dist[q] = dist[pid] + 1
                queue.append(q)

    this_year = timezone.localdate().year
    out = []
    for p in people.values():
        if p.id in taken or p.death_year:
            continue
        born = _birth_year(p)
        if born and this_year - born < ADULT_AGE:
            continue
        kids = children(p.id)
        grandkids = [g for k in kids for g in children(k)]
        has_spouse = any((f.mother_id if f.father_id == p.id else f.father_id) for f in own_families.get(p.id, []))
        if not kids and not has_spouse:
            reason, empty = "Oilasi hali kiritilmagan", 0
        elif not kids:
            reason, empty = "Farzandlari hali kiritilmagan", 0
        elif not grandkids and born and this_year - born >= 45:
            reason, empty = "Nevaralari hali kiritilmagan", 1
        else:
            reason, empty = f"{len(kids)} ta farzandi bor — shoxini o'zi to'ldiradi", 2
        out.append({"person": p, "reason": reason, "invite": invites.get(p.id),
                    "distance": dist.get(p.id, 99), "_empty": empty})
    out.sort(key=lambda w: (w["invite"] is not None, w["_empty"], w["distance"], w["person"].first_name.lower()))
    return out
