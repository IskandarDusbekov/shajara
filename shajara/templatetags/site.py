from django import template

register = template.Library()


@register.simple_tag
def open_tree_links(limit=6):
    """Featured open trees for menus and the footer."""
    from ..public_views import open_trees
    return list(open_trees()[:limit])


@register.simple_tag
def seo_head():
    """Verification codes, analytics and custom tags an admin set for public pages."""
    from ..seo import head_snippets
    return head_snippets()


@register.filter
def som(amount):
    """250000 → «250 000» (with non-breaking spaces)."""
    from ..homiylik import som as fmt
    return fmt(amount)


@register.inclusion_tag("shajara/_homiylik_bar.html", takes_context=True)
def homiylik_bar(context, compact=False):
    """The monthly bar with the latest donations, for the landing page and
    «Shajaralarim». Shows nothing until homiylik is switched on (staff see a
    preview)."""
    from ..homiylik import FOUNDER_SEATS, progress, visible_to
    request = context.get("request")
    user = getattr(request, "user", None)
    if not visible_to(user):
        return {"show": False}
    return {"show": True, "p": progress(), "compact": compact, "seats": FOUNDER_SEATS}


@register.filter
def qachon(moment):
    """«12 daqiqa oldin», «3 soat oldin», «kecha», «5 kun oldin», «3-dekabr»."""
    from django.utils import timezone
    from ..homiylik import MONTHS
    if not moment:
        return ""
    seconds = (timezone.now() - moment).total_seconds()
    if seconds < 3600:
        return f"{max(1, int(seconds // 60))} daqiqa oldin"
    if seconds < 86400:
        return f"{int(seconds // 3600)} soat oldin"
    days = int(seconds // 86400)
    if days == 1:
        return "kecha"
    if days < 7:
        return f"{days} kun oldin"
    local = timezone.localtime(moment)
    return f"{local.day}-{MONTHS[local.month - 1]}"


@register.simple_tag(takes_context=True)
def homiylik_visible(context):
    from ..homiylik import visible_to
    request = context.get("request")
    return visible_to(getattr(request, "user", None))
