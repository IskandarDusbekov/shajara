"""Texnik ishlar rejimi and server-error alerts (Boshqaruv → Sozlamalar → Texnik)."""
import logging
import threading

from django.core.cache import cache
from django.shortcuts import render

logger = logging.getLogger(__name__)

# Always reachable while the site is closed: staff need to sign in and turn
# it back off, the bot must keep answering, files must load.
OPEN_PREFIXES = ("/boshqaruv/", "/admin/", "/static/", "/media/", "/kirish/", "/telegram/",
                 "/robots.txt", "/favicon")


class MaintenanceMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from .config import get as config_get
        if config_get("maintenance_on") and not request.path.startswith(OPEN_PREFIXES):
            user = getattr(request, "user", None)
            if not (user is not None and user.is_authenticated and user.is_staff):
                response = render(request, "shajara/maintenance.html",
                                  {"text": config_get("maintenance_text")}, status=503)
                response["Retry-After"] = "1800"
                return response
        return self.get_response(request)


ALERT_EVERY = 600   # seconds between alerts about the same error


def on_request_exception(sender, request=None, **kwargs):
    """Signal handler (got_request_exception): tell the admins on Telegram."""
    import sys
    from .config import get as config_get
    try:
        if not config_get("error_alerts_on"):
            return
        exc_type, exc, _ = sys.exc_info()
        name = exc_type.__name__ if exc_type else "Xato"
        path = getattr(request, "path", "?")
        key = f"err-alert:{name}:{path}"[:200]
        if not cache.add(key, 1, ALERT_EVERY):
            return
        text = (f"⚠️ <b>e-Shajara: server xatosi</b>\n{_esc(name)}: {_esc(str(exc))[:300]}\n"
                f"Sahifa: <code>{_esc(path)[:200]}</code>")
        threading.Thread(target=_send_to_admins, args=(text,), daemon=True, name="error-alert").start()
    except Exception:
        logger.exception("error alert failed")


def _esc(text):
    import html
    return html.escape(text, quote=False)


def _send_to_admins(text):
    from django.db import close_old_connections
    from . import telegram_bot
    from .models import TelegramAccount
    try:
        if not telegram_bot.enabled():
            return
        for tg_id in TelegramAccount.objects.filter(user__is_staff=True, user__is_active=True,
                                                    blocked_at__isnull=True).values_list("telegram_id", flat=True):
            telegram_bot.send(tg_id, text)
    finally:
        close_old_connections()
