"""Catch email addresses that can't receive mail before a code is sent to them.

Every code sent to a mistyped or made-up address bounces back, and a mail
account with many bounces gets throttled or blocked by its provider — then
nobody gets their code. So the sign-up and email forms refuse:

* well-known typos of popular domains (gmial.com → gmail.com),
* Gmail names Gmail itself would never allow (guli@gmail.com — under 6 letters),
* placeholder names on free mail (test@, asdf@ …) and placeholder domains,
* domains that have no mail server at all (checked in DNS when possible).
"""
import difflib
import logging
import re

from django import forms
from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)

# Domains people here actually use. Their mail servers are known to exist, so
# they skip the DNS lookup; they are also what typos get matched against.
POPULAR_DOMAINS = [
    "gmail.com", "mail.ru", "yandex.ru", "yandex.com", "ya.ru", "inbox.ru", "list.ru", "bk.ru",
    "icloud.com", "me.com", "outlook.com", "hotmail.com", "live.com", "yahoo.com",
    "rambler.ru", "umail.uz", "proton.me", "protonmail.com", "googlemail.com",
]

# Mistakes seen often enough to name outright (and some a fuzzy match misses).
TYPOS = {
    "gmail.co": "gmail.com", "gmail.con": "gmail.com", "gmail.cm": "gmail.com", "gmail.om": "gmail.com",
    "gmail.comm": "gmail.com", "gmail.cmo": "gmail.com", "gmail.ocm": "gmail.com", "gmail.c": "gmail.com",
    "gmail.ru": "gmail.com", "gmail.uz": "gmail.com", "gmail.com.uz": "gmail.com", "gmail": "gmail.com",
    "gmial.com": "gmail.com", "gmal.com": "gmail.com", "gmai.com": "gmail.com", "gmil.com": "gmail.com",
    "gamil.com": "gmail.com", "gnail.com": "gmail.com", "gmaill.com": "gmail.com", "gmali.com": "gmail.com",
    "gmeil.com": "gmail.com", "jmail.com": "gmail.com", "gmail.cpm": "gmail.com", "gmsil.com": "gmail.com",
    "g.mail.com": "gmail.com", "gemail.com": "gmail.com", "gmaik.com": "gmail.com", "fmail.com": "gmail.com",
    "mail.ry": "mail.ru", "mail.rи": "mail.ru", "mial.ru": "mail.ru", "mail.ru.ru": "mail.ru",
    "yandex.rи": "yandex.ru", "yandeks.ru": "yandex.ru", "yandex.ry": "yandex.ru",
    "icloud.co": "icloud.com", "iclod.com": "icloud.com", "icoud.com": "icloud.com", "iclound.com": "icloud.com",
    "icloud.ru": "icloud.com", "ecloud.com": "icloud.com", "ecloudloud.com": "icloud.com", "icluod.com": "icloud.com",
    "hotmail.co": "hotmail.com", "hotmal.com": "hotmail.com", "outlok.com": "outlook.com",
    "yahoo.co": "yahoo.com", "yaho.com": "yahoo.com",
}

# (example.com and friends need no entry: their DNS says "no mail here", which
# the domain lookup catches — and the tests can keep using them.)
PLACEHOLDER_DOMAINS = {"test.com", "test.uz", "domain.com", "email.uz", "pochta.uz"}

# Names nobody really owns on a big free service.
PLACEHOLDER_NAMES = {
    "test", "test1", "test12", "test123", "testtest", "tester", "example", "sample", "asdf", "asdfgh",
    "qwerty", "qwerty123", "abc", "abcd", "abc123", "aaa", "aaaa", "aaaaaa", "123", "1234", "123456",
    "noemail", "nomail", "noreply", "email", "mail", "pochta", "user", "admin", "none", "null", "no", "yoq",
}

_LOCAL_OK = re.compile(r"^[a-z0-9.]+$")


def _did_you_mean(local, domain):
    return f"{local}@{domain}"


def suggest_domain(domain, fuzzy=False):
    """The popular domain this one is most likely a typo of, or None. Only the
    known typos count unless `fuzzy`: a look-alike may be a real mail service
    (mail.com is not a typo of gmail.com), so a fuzzy guess is only offered
    once DNS has said the domain takes no mail."""
    if domain in POPULAR_DOMAINS:
        return None
    if domain in TYPOS:
        return TYPOS[domain]
    if not fuzzy:
        return None
    close = difflib.get_close_matches(domain, POPULAR_DOMAINS, n=1, cutoff=0.8)
    return close[0] if close else None


def _domain_receives_mail(domain):
    """True / False from DNS, or None when it can't be told (no resolver, timeout)."""
    if not getattr(settings, "EMAIL_CHECK_DOMAIN", True):
        return None
    key = f"email-domain-mx:{domain}"
    known = cache.get(key)
    if known is not None:
        return known
    try:
        import dns.exception
        import dns.resolver
    except ImportError:
        return None
    resolver = dns.resolver.Resolver()
    resolver.lifetime = 3.0
    result = None
    try:
        answers = resolver.resolve(domain, "MX")
        # A "null MX" (a single record pointing at ".") says: no mail here.
        result = any(str(r.exchange).rstrip(".") for r in answers)
    except dns.resolver.NXDOMAIN:
        result = False
    except dns.resolver.NoAnswer:
        # No MX record: mail then goes to the domain's own address, if it has one.
        try:
            resolver.resolve(domain, "A")
            result = True
        except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
            result = False
        except dns.exception.DNSException:
            result = None
    except dns.exception.DNSException as exc:
        logger.info("Email domain check for %s inconclusive: %s", domain, exc)
        result = None
    if result is not None:
        cache.set(key, result, 60 * 60 * 24)
    return result


def check_email_address(email):
    """Raise a ValidationError (in Uzbek) if mail to `email` would surely bounce.
    Returns the address lower-cased and trimmed."""
    email = (email or "").strip().lower()
    if "@" not in email:
        return email
    local, domain = email.rsplit("@", 1)

    fixed = suggest_domain(domain)
    if fixed:
        raise forms.ValidationError(
            f"Manzilda xato borga o'xshaydi: «{domain}» emas, «{fixed}» bo'lsa kerak. "
            f"To'g'risi {_did_you_mean(local, fixed)} emasmi?"
        )

    if domain in PLACEHOLDER_DOMAINS:
        raise forms.ValidationError("Bu namuna manzil — o'zingizning haqiqiy emailingizni yozing.")

    base = local.split("+", 1)[0]
    if domain in POPULAR_DOMAINS and base.replace(".", "") in PLACEHOLDER_NAMES:
        raise forms.ValidationError(
            "Bunday email mavjud emas. O'zingizning haqiqiy emailingizni yozing yoki bu maydonni bo'sh qoldiring."
        )

    if domain in ("gmail.com", "googlemail.com"):
        letters = base.replace(".", "")
        if not _LOCAL_OK.match(base) or not 6 <= len(letters) <= 30:
            raise forms.ValidationError(
                "Bunday Gmail manzili bo'lishi mumkin emas: Gmail nomi 6–30 ta lotin harfi va raqamdan iborat. "
                "Emailingizni tekshirib qayta yozing yoki bu maydonni bo'sh qoldiring."
            )

    if domain not in POPULAR_DOMAINS and _domain_receives_mail(domain) is False:
        guess = suggest_domain(domain, fuzzy=True)
        hint = f" {_did_you_mean(local, guess)} demoqchimisiz?" if guess else " Manzilni tekshirib qayta yozing."
        raise forms.ValidationError(f"«{domain}» domeni xat qabul qilmaydi.{hint}")
    return email
