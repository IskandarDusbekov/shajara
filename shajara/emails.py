import logging
import smtplib
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.core.mail import EmailMultiAlternatives
from django.db import close_old_connections
from django.template.loader import render_to_string
from django.utils import timezone

from .activity import log_activity
from .models import OTP_MAX_ATTEMPTS, OTP_TTL, EmailOTP

logger = logging.getLogger(__name__)

# A new code for the same purpose can be asked for this often. Each send is a
# fresh SMTP login, and a burst of them gets the mail account throttled.
RESEND_COOLDOWN = timedelta(seconds=60)

# Errors that usually clear up on their own a moment later.
_TRANSIENT = (smtplib.SMTPServerDisconnected, smtplib.SMTPConnectError, socket.timeout, ConnectionError)


def resend_wait(user, purpose):
    """Seconds left before another code may be sent to `user` for `purpose` (0 = now)."""
    last = EmailOTP.objects.filter(user=user, purpose=purpose).order_by("-created_at").first()
    if not last:
        return 0
    from .config import get as config_get
    left = (last.created_at + timedelta(seconds=config_get("resend_cooldown")) - timezone.now()).total_seconds()
    return max(0, int(left + 0.999))


def send_otp_email(otp, retry_delay=2):
    """Send a one-time code as a branded HTML email, with a plain-text
    fallback for clients that don't render HTML. A dropped connection is
    tried once more. Returns True on success, False on failure."""
    if otp.purpose == "verify":
        subject = "e-Shajara — emailni tasdiqlash kodi"
        action = "emailingizni tasdiqlash"
    else:
        subject = "e-Shajara — parolni tiklash kodi"
        action = "parolingizni tiklash"

    context = {
        "username": otp.user.username,
        "code": otp.code,
        "action": action,
        "ttl_minutes": int(OTP_TTL.total_seconds() // 60),
        "max_attempts": OTP_MAX_ATTEMPTS,
    }
    text_body = render_to_string("shajara/emails/otp.txt", context)
    html_body = render_to_string("shajara/emails/otp.html", {**context, "subject": subject})

    message = EmailMultiAlternatives(subject, text_body, settings.DEFAULT_FROM_EMAIL, [otp.email])
    message.attach_alternative(html_body, "text/html")
    if getattr(settings, "EMAIL_ASYNC", False):
        # Never let a slow or dead mail server hold a web worker: with a handful
        # of workers, a few people waiting on SMTP froze the whole site.
        _pool().submit(_deliver_in_background, message, otp.purpose, otp.email, otp.user_id, retry_delay)
        return True
    return _deliver(message, otp.purpose, otp.email, otp.user, retry_delay)


# ------------------------------------------------------------- delivery --

_executor = None
_executor_lock = threading.Lock()
_DOWN_KEY = "smtp-down"


def _pool():
    global _executor
    with _executor_lock:
        if _executor is None:
            _executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="email")
        return _executor


def _deliver_in_background(message, purpose, email, user_id, retry_delay):
    from django.contrib.auth import get_user_model
    try:
        user = get_user_model().objects.filter(pk=user_id).first()
        _deliver(message, purpose, email, user, retry_delay)
    except Exception:  # pragma: no cover - a background failure must only be logged
        logger.exception("Background OTP email to %s crashed", email)
    finally:
        close_old_connections()


def _deliver(message, purpose, email, user, retry_delay):
    """Send it, retrying a dropped connection once. While the mail server has
    just failed, skip straight to "failed" for a short while instead of
    making every request wait out another timeout."""
    pause = getattr(settings, "EMAIL_CIRCUIT_SECONDS", 0)
    if pause and cache.get(_DOWN_KEY):
        _record_failure(purpose, email, user, "SMTP vaqtincha ishlamayapti (oldingi urinish muvaffaqiyatsiz)")
        return False
    for attempt in (1, 2):
        try:
            message.send(fail_silently=False)
            return True
        except Exception as exc:
            if attempt == 1 and isinstance(exc, _TRANSIENT):
                time.sleep(retry_delay)
                continue
            if pause and isinstance(exc, _TRANSIENT + (smtplib.SMTPException, OSError)):
                cache.set(_DOWN_KEY, 1, pause)
            reason = f"{type(exc).__name__}: {exc}"
            if settings.EMAIL_HOST_PASSWORD:
                reason = reason.replace(settings.EMAIL_HOST_PASSWORD, "********")
            _record_failure(purpose, email, user, reason)
            return False
    return False


def _record_failure(purpose, email, user, reason):
    logger.error("OTP email (%s) to %s failed: %s", purpose, email, reason)
    log_activity(None, "email_failed", user=user, detail=f"{purpose} → {email}: {reason}")
