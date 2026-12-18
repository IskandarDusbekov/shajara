"""Short lines that make a family curious about «Avlodlar tarixi» while they
build the tree: a relative's birth year set against the state, the city and
the events of that time. Only the family's own people, only what the tree
already says; nothing leaves the server.
"""
from django.core.cache import cache

from . import avlod_zamon as Z


def _year(p):
    from .book import _year as year
    return year(p.display_year)


def _events():
    from .models import TarixBlok
    return [b for b in TarixBlok.objects.filter(is_active=True, kind="voqea") if b.is_verified and b.year_from]


def person_hook(p, events=None):
    """One line about the year `p` was born, or "" when it has no year."""
    y = _year(p)
    if not y or y < 1860 or y > 2020:
        return ""
    name = p.first_name.strip() or "U"
    events = _events() if events is None else events
    during = [e for e in events if e.year_from <= y <= (e.year_to or e.year_from) and e.region == "uz"]
    if during:
        e = max(during, key=lambda e: e.weight)
        return (f"{name} {y}-yilda — «{e.title}» yillarida tug'ilgan. O'sha zamon qanday bo'lgani «Avlodlar "
                f"tarixi»da hikoya qilinadi.")
    state = Z._at(Z.STATES, y)
    rule = Z.rulers(y)
    not_yet = [thing for yy, thing, _ in Z.ARRIVALS if yy > y + 12][:3]
    line = f"{name} tug'ilgan {y}-yilda bu yerlar — {state}"
    if rule:
        line += f", hokimiyatda — {rule[0]}"
    line += "."
    if not_yet:
        line += f" Hali {Z._and(not_yet)} yo'q edi."
    return line


def tree_hooks(tree, people, limit=4):
    """A few lines for the tree's map and its page, oldest people first;
    cached for a while so a busy map does not count them again and again."""
    stamp = max((int(p.updated_at.timestamp()) for p in people.values() if p.updated_at), default=0)
    key = f"avlod-hooks:{tree.pk}:{len(people)}:{stamp}"
    got = cache.get(key)
    if got is not None:
        return got
    dated = sorted(((y, p) for p in people.values() for y in [_year(p)] if y and 1860 <= y <= 2020),
                   key=lambda x: x[0])
    out = []
    if dated:
        events = _events()
        oldest_y, oldest = dated[0]
        youngest_y, youngest = dated[-1]
        out.append(person_hook(oldest, events))
        city, rows = Z.CITY["toshkent"]
        census = Z._census(rows[:-1], oldest_y)
        if census:
            out.append(f"{oldest.first_name} tug'ilgan paytda {city}da taxminan {Z._people(census[1])} kishi "
                       f"yashardi, bugun — {Z._people(rows[-1][1])}. Oilangiz shu o'zgarishlarning guvohi.")
        if youngest_y - oldest_y >= 25:
            states = len({Z._at(Z.STATES, y) for y in range(oldest_y, youngest_y + 1)})
            out.append(f"{oldest.first_name} bilan {youngest.first_name} orasida {youngest_y - oldest_y} yil bor"
                       + (f" — bir oila {states} xil davlat tuzumini ko'rdi." if states > 1 else "."))
        for _, p in dated[1:-1]:
            line = person_hook(p, events)
            if line and "«" in line:            # an event year: the strongest kind
                out.append(line)
                break
    out = [x for x in out if x][:limit]
    cache.set(key, out, 600)
    return out
