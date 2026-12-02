"""Who came, when, for how long and what they looked at (UserDay).

Every page a signed-in person opens is counted in their session (no database
write). Once a minute, together with the presence stamp, the counts go into
that day's UserDay row. Time on site is estimated from the gaps between
those minute stamps: a gap under VISIT_GAP is time spent on the site; a
longer gap starts a new visit (counted as MIN_VISIT seconds).
"""
import logging

from django.db import IntegrityError
from django.db.models import F
from django.utils import timezone

logger = logging.getLogger(__name__)

VISIT_GAP = 10 * 60   # seconds of silence that end a visit
MIN_VISIT = 30        # a visit with a single page still took some reading
_PAGES = "_trk_pages"
_SECTIONS = "_trk_sections"
SKIP_NAMESPACES = ("boshqaruv", "admin")

# url_name → section shown in the admin panel
SECTION_LABELS = {
    "my_trees": "Shajaralarim", "index": "Shajara xaritasi", "tree_overview": "Shajara haqida",
    "tree_settings": "Shajara sozlamalari", "tree_create": "Shajara yaratish", "tree_import_create": "Import",
    "person_detail": "Shaxs sahifasi", "person_edit": "Shaxsni tahrirlash", "tree_members": "A'zolar",
    "profile": "Profil", "search_users": "Qidiruv", "requests": "So'rovlar", "send_request": "So'rov yuborish",
    "invite_accept": "Taklifni ochdi", "invite_preview": "Taklifni ochdi", "maps": "Tarixiy xaritalar",
    "map_detail": "Xarita", "map_create": "Xarita yaratish", "tree_quiz": "Viktorina",
    "public_trees": "Ochiq shajaralar", "top_trees": "Eng katta shajaralar", "landing": "Bosh sahifa",
    "open_tree": "Ochiq shajara", "open_person": "Ochiq shaxs sahifasi", "open_index": "Ochiq shajaralar ro'yxati",
    "telegram_link_prompt": "Telegram ulash", "email_setup": "Email sozlash",
}


def section_label(name):
    return SECTION_LABELS.get(name, name.replace("_", " "))


def _section(request):
    match = getattr(request, "resolver_match", None)
    if match is None or match.namespace in SKIP_NAMESPACES:
        return None
    return match.url_name or None


def count_page(request, response):
    """Remember one opened page in the session (no database write)."""
    if request.method != "GET" or response.status_code != 200:
        return
    if not response.get("Content-Type", "").startswith("text/html"):
        return
    name = _section(request)
    if name is None:
        return
    session = request.session
    session[_PAGES] = session.get(_PAGES, 0) + 1
    sections = session.get(_SECTIONS) or {}
    sections[name] = sections.get(name, 0) + 1
    session[_SECTIONS] = sections


def flush(request, last_touch, now_ts):
    """Write the counts kept in the session into today's UserDay."""
    session = request.session
    pages = session.pop(_PAGES, 0)
    sections = session.pop(_SECTIONS, None) or {}
    match = getattr(request, "resolver_match", None)
    if match is not None and match.namespace in SKIP_NAMESPACES and not pages:
        return  # admins working in the panel are not "using the site"
    gap = now_ts - last_touch if last_touch else None
    try:
        record(request.user, pages, sections, gap)
    except Exception:  # tracking must never break a page
        logger.exception("UserDay write failed")


def record(user, pages, sections, gap, now=None):
    from .models import UserDay

    now = now or timezone.now()
    day = timezone.localdate(now)
    new_visit = gap is None or gap > VISIT_GAP
    add = MIN_VISIT if new_visit else int(gap)
    row = UserDay.objects.filter(user=user, date=day).first()
    if row is None:
        try:
            UserDay.objects.create(user=user, date=day, first_seen=now, last_seen=now, seconds=MIN_VISIT,
                                   pages=pages, visits=1, sections=sections)
            return
        except IntegrityError:  # another request of theirs made it a moment ago
            row = UserDay.objects.get(user=user, date=day)
    fields = {"last_seen": now, "seconds": F("seconds") + add, "pages": F("pages") + pages}
    if new_visit:
        fields["visits"] = F("visits") + 1
    if sections:
        merged = dict(row.sections or {})
        for name, n in sections.items():
            merged[name] = merged.get(name, 0) + n
        fields["sections"] = merged
    UserDay.objects.filter(pk=row.pk).update(**fields)
