import logging
import smtplib
import socket
import time
from datetime import timedelta

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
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
    left = (last.created_at + RESEND_COOLDOWN - timezone.now()).total_seconds()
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

    for attempt in (1, 2):
        try:
            message = EmailMultiAlternatives(subject, text_body, settings.DEFAULT_FROM_EMAIL, [otp.email])
            message.attach_alternative(html_body, "text/html")
            message.send(fail_silently=False)
            return True
        except Exception as exc:
            if attempt == 1 and isinstance(exc, _TRANSIENT):
                time.sleep(retry_delay)
                continue
            reason = f"{type(exc).__name__}: {exc}"
            if settings.EMAIL_HOST_PASSWORD:
                reason = reason.replace(settings.EMAIL_HOST_PASSWORD, "********")
            logger.error("OTP email (%s) to %s failed: %s", otp.purpose, otp.email, reason)
            log_activity(None, "email_failed", user=otp.user, detail=f"{otp.purpose} → {otp.email}: {reason}")
            return False
    return False
