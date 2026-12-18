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


def feed_posts(user, trees, limit=3):
    """Old photographs for the «Oila yangiliklari» feed, each tied to a
    relative from the user's own family trees: «1910 — Bobojon tug'ilgan
    yil», what the land was then, and the photograph of that time. The same
    all day, so a refresh does not shuffle them."""
    import random

    from django.utils import timezone

    from .avlod import REGION_KEYS
    from .avlod_telegram import _city_line, picture
    from .models import TarixRasm
    from .tree import compute_levels
    today = timezone.localdate()
    key = f"feed-tarix:{user.pk}:{today}:{','.join(str(t.pk) for t in trees)}"
    got = cache.get(key)
    if got is None:
        rng = random.Random(f"{user.pk}-{today}")
        dated = []
        for tree in [t for t in trees if t.kind == "oilaviy" and t.root_person_id][:3]:
            try:
                _, people, _ = compute_levels(tree.root_person)
            except Exception:
                continue
            dated += [(y, p, tree) for p in people.values() for y in [_year(p)] if y and 1860 <= y <= 1990]
        dated.sort(key=lambda x: x[0])
        picked, years = [], set()
        for y, p, tree in dated:               # the oldest first, then a decade apart at least
            if all(abs(y - other) >= 10 for other in years):
                picked.append((y, p, tree))
                years.add(y)
            if len(picked) >= limit:
                break
        events = _events() if picked else []
        got, used = [], set()
        for y, p, tree in picked:
            region = REGION_KEYS.get(p.birth_region or "", "")
            pic = picture(y, region, rng=rng, avoid=used)
            if not pic:
                continue
            used.add(pic.pk)
            text = person_hook(p, events).replace(
                " O'sha zamon qanday bo'lgani «Avlodlar tarixi»da hikoya qilinadi.", "")
            got.append({"pic": pic.pk, "kicker": f"{y} · {p.first_name} tug'ilgan yil",
                        "text": " ".join(x for x in (text, _city_line(region, y)) if x),
                        "tree": tree.pk})
        while len(got) < min(2, limit):        # no years yet: the photographs still tell of the old days
            pic = picture(rng.choice([1897, 1910, 1926]), "", rng=rng, avoid=used)
            if not pic:
                break
            used.add(pic.pk)
            got.append({"pic": pic.pk, "kicker": "Bobolaringiz zamoni", "tree": trees[0].pk if trees else None,
                        "text": "Shajarangizga bobo-buvilaringizning tug'ilgan yilini yozing — ular qaysi zamonda, "
                                "qanday yurtda yashaganini shu yerda ko'rsatamiz.", "generic": True})
        cache.set(key, got, 60 * 30)
    pics = TarixRasm.objects.in_bulk([g["pic"] for g in got])
    by_tree = {t.pk: t for t in trees}
    out = []
    for g in got:
        if g["pic"] in pics:
            out.append(dict(g, pic=pics[g["pic"]], tree=by_tree.get(g["tree"])))
    return out
