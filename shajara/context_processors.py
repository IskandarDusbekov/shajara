from .models import ConnectionRequest


def pending_requests(request):
    if not request.user.is_authenticated:
        from . import config
        # the landing page shows «Avlodlar tarixi» once it is open to everyone
        return {"pending_count": 0, "tour_pending": False, "avlod_on": config.get("avlod_open")}
    count = ConnectionRequest.objects.filter(to_user=request.user, status="pending").count()
    profile = getattr(request.user, "profile", None)
    from .models import TelegramAccount
    tg_user = TelegramAccount.objects.filter(user=request.user).exists()
    from . import telegram_bot
    context = {"pending_count": count, "tg_user": tg_user,
               "tg_link_offer": not tg_user and telegram_bot.enabled(),
               "tour_pending": bool(profile and not profile.tour_done)}
    from . import config
    context["avlod_on"] = config.get("avlod_open") or request.user.is_staff
    if request.user.is_staff:
        from .models import MatchCandidate
        context["adm_pending_matches"] = MatchCandidate.objects.filter(status="pending").count()
        from .models import Donation
        context["adm_claimed_donations"] = Donation.objects.filter(status="claimed").count()
        from .models import AvlodTarixi
        context["adm_claimed_avlod"] = AvlodTarixi.objects.filter(status="claimed").count()
        match = getattr(request, "resolver_match", None)
        if match and match.namespace == "boshqaruv":
            from .models import UserProfile
            from .presence import online_since
            context["adm_online"] = UserProfile.objects.filter(last_seen__gte=online_since(), user__is_active=True).count()
    return context


def seo(request):
    """Site-wide SEO settings for every template (cached for a minute)."""
    from .models import SiteSetting
    from .public_views import site_url
    from .seo import absolute
    cfg = SiteSetting.load()
    return {"seo": cfg, "seo_og_default": absolute(site_url(request), cfg.default_og_image)}


def announcements(request):
    """Site notices for this visitor (not on the admin panel)."""
    match = getattr(request, "resolver_match", None)
    if match and match.namespace in ("boshqaruv", "admin"):
        return {}
    from .messaging import announcements_for
    try:
        return {"site_announcements": announcements_for(request)}
    except Exception:  # a notice must never take a page down
        import logging
        logging.getLogger(__name__).exception("announcements failed")
        return {}
