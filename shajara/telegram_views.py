"""Site side of "sign up / sign in with Telegram" (see telegram_bot.py)."""
import hmac
import json
import logging

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponseForbidden, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from . import acquisition, telegram_bot
from .activity import log_activity
from .forms import RegionForm
from .models import USER_ROLE_CHOICES, TelegramAccount, TelegramAuthRequest, UserProfile
from .views import safe_next

logger = logging.getLogger(__name__)

SESSION_TOKEN = "tg_auth"
SESSION_NEXT = "tg_next"
_ROLES = {value for value, _ in USER_ROLE_CHOICES}


def start_view(request):
    """Make a sign-in attempt for this browser and show the "open Telegram" page."""
    if request.user.is_authenticated:
        return redirect("my_trees")
    purpose = "login" if request.GET.get("maqsad") == "kirish" else "register"
    if not (telegram_bot.enabled() if purpose == "login" else telegram_bot.signup_open()):
        return redirect("login" if purpose == "login" else "register")
    role = request.GET.get("rol", "")
    source, source_ref = acquisition.for_signup(request.session)
    from .models import TreeInvite
    invite = TreeInvite.objects.filter(token=request.GET.get("taklif") or "-").select_related("tree").first()
    if invite is not None and not invite.is_active:
        invite = None
    req = TelegramAuthRequest.issue(purpose, role=role if role in _ROLES else "",
                                    source=source, source_ref=source_ref, invite=invite,
                                    next_url=safe_next(request))
    request.session[SESSION_TOKEN] = req.token
    request.session[SESSION_NEXT] = safe_next(request)
    return render(request, "shajara/telegram_wait.html", {
        "link": telegram_bot.deep_link(req.token),
        "bot": settings.TELEGRAM_BOT_USERNAME,
        "purpose": purpose,
        "status_url": reverse("telegram_status"),
        "next": request.session[SESSION_NEXT],
    })


def status_view(request):
    """Polled by the waiting page. Signs this browser in once the person has
    confirmed in Telegram — only the browser holding the token, only once."""
    token = request.session.get(SESSION_TOKEN)
    req = TelegramAuthRequest.objects.filter(token=token).select_related("user").first() if token else None
    if req is None or req.status == TelegramAuthRequest.USED:
        return JsonResponse({"status": "none"})
    if req.status == TelegramAuthRequest.REJECTED:
        return JsonResponse({"status": "rejected"})
    if req.status != TelegramAuthRequest.CONFIRMED and req.is_expired:
        return JsonResponse({"status": "expired"})
    if req.purpose == "link":
        return _link_status(request, req)
    if req.status == TelegramAuthRequest.CONFIRMED and req.user and req.user.is_active:
        # Mark it used first, so a second poll racing this one can't reuse it.
        updated = (TelegramAuthRequest.objects
                   .filter(pk=req.pk, status=TelegramAuthRequest.CONFIRMED)
                   .update(status=TelegramAuthRequest.USED))
        if not updated:
            return JsonResponse({"status": "none"})
        next_url = request.session.get(SESSION_NEXT, "")
        login(request, req.user, backend="django.contrib.auth.backends.ModelBackend")
        request.session.pop(SESSION_TOKEN, None)
        tree = _joined_tree(req)
        if tree is not None:
            # Came by an invite: the bot already put them in the tree — straight
            # to its map and the welcome, no region questions.
            request.session["joined_welcome"] = tree.url_key
            return JsonResponse({"status": "ok", "redirect": reverse("index", args=[tree.url_key])})
        # login() starts a fresh session; carry where to go next across it.
        if req.is_new_user:
            request.session["tg_finish_next"] = next_url
            target = reverse("telegram_finish")
        else:
            log_activity(request, "telegram_login", detail=f"tg:{req.telegram_id}")
            target = next_url or reverse("my_trees")
        return JsonResponse({"status": "ok", "redirect": target})
    if req.status == TelegramAuthRequest.CONTACT:
        return JsonResponse({"status": "contact"})
    return JsonResponse({"status": "confirm" if req.telegram_id else "pending"})


def _joined_tree(req):
    """The tree this sign-in joined (see telegram_bot._after_auth), if any."""
    if not req.invite_id or not req.user_id:
        return None
    from .models import TreeInvite
    from .tree import tree_role
    invite = TreeInvite.objects.filter(pk=req.invite_id).select_related("tree").first()
    if invite is None or tree_role(req.user, invite.tree) is None:
        return None
    return invite.tree


def _link_status(request, req):
    """Linking an account the browser is already signed in to: nothing to
    sign in, just say it's done."""
    if req.status == TelegramAuthRequest.CONFIRMED:
        if not (request.user.is_authenticated and request.user.id == req.user_id):
            return JsonResponse({"status": "none"})
        TelegramAuthRequest.objects.filter(pk=req.pk).update(status=TelegramAuthRequest.USED)
        request.session.pop(SESSION_TOKEN, None)
        messages.success(request, "Hisobingiz Telegram'ga ulandi. Endi saytga parolsiz, bot orqali kirasiz.")
        return JsonResponse({"status": "ok", "redirect": request.session.pop(SESSION_NEXT, "") or reverse("profile")})
    if req.status == TelegramAuthRequest.CONTACT:
        return JsonResponse({"status": "contact"})
    return JsonResponse({"status": "pending"})


@login_required
def link_prompt_view(request):
    """Shown after a password sign-in to people whose account has no Telegram
    yet: one tap to tie it, or "later"."""
    next_url = safe_next(request) or reverse("my_trees")
    if not telegram_bot.enabled() or TelegramAccount.objects.filter(user=request.user).exists():
        return redirect(next_url)
    return render(request, "shajara/telegram_link_prompt.html", {"next": next_url})


@login_required
def link_start_view(request):
    """Start tying the signed-in account to a Telegram user."""
    next_url = safe_next(request)
    if not telegram_bot.enabled():
        return redirect(next_url or "profile")
    if TelegramAccount.objects.filter(user=request.user).exists():
        messages.info(request, "Hisobingiz allaqachon Telegram'ga ulangan.")
        return redirect(next_url or "profile")
    req = TelegramAuthRequest.issue("link", user=request.user)
    request.session[SESSION_TOKEN] = req.token
    request.session[SESSION_NEXT] = next_url
    return render(request, "shajara/telegram_wait.html", {
        "link": telegram_bot.deep_link(req.token),
        "bot": settings.TELEGRAM_BOT_USERNAME,
        "purpose": "link",
        "status_url": reverse("telegram_status"),
        "next": next_url,
    })


@login_required
def finish_view(request):
    """A new Telegram account answers the two questions the bot didn't ask."""
    next_url = request.session.get("tg_finish_next", "")
    profile, _ = UserProfile.objects.get_or_create(user=request.user)
    form = RegionForm(request.POST or None, initial={
        "region": profile.region, "district": profile.district, "phone": profile.phone, "role": profile.role})
    if request.method == "POST" and form.is_valid():
        cd = form.cleaned_data
        profile.region, profile.district = cd["region"], cd["district"]
        if cd["role"]:
            profile.role = cd["role"]
        profile.save(update_fields=["region", "district", "role"])
        request.session.pop("tg_finish_next", None)
        return redirect(next_url or "my_trees")
    return render(request, "shajara/telegram_finish.html", {
        "form": form, "profile": profile, "skip_url": next_url or reverse("my_trees"),
        "roles": USER_ROLE_CHOICES,
    })


@csrf_exempt
@require_POST
def webhook_view(request, secret):
    """Telegram posts every bot update here (set up by `manage.py telegram_setup`)."""
    expected = settings.TELEGRAM_WEBHOOK_SECRET
    header = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if not (telegram_bot.enabled() and hmac.compare_digest(secret, expected)
            and hmac.compare_digest(header, expected)):
        raise Http404
    try:
        update = json.loads(request.body.decode() or "{}")
    except ValueError:
        return HttpResponseForbidden()
    try:
        telegram_bot.handle_update(update)
    except Exception:
        # Answer 200 anyway: otherwise Telegram keeps re-sending the same update.
        logger.exception("Telegram update failed: %s", str(update)[:500])
    return JsonResponse({"ok": True})
