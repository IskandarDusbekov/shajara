"""«Zamon, siyosat va taraqqiyot»: each generation of the family set against
the state it was born into, who ruled, how big the city was and what was new
in everyday life, and the founder's time set against today. Rulers are named only up to 1991:
the chapter tells the politics of the past, never of today.

Every figure here is a well-known, rounded one (census counts, the years a
ruler held office, the year a thing first came to the country); the text
says «taxminan» where a number is rounded. Nothing is sent to any AI.
"""

# (from, to, the state these lands were part of)
STATES = [
    (1700, 1866, "Buxoro amirligi, Xiva va Qo'qon xonliklari — mustaqil xonliklar"),
    (1867, 1917, "Rossiya imperiyasining Turkiston general-gubernatorligi; Buxoro amirligi va Xiva xonligi "
                 "imperiya himoyasida"),
    (1918, 1924, "inqilobdan keyingi notinch yillar: Turkiston ASSR, 1920-yildan Buxoro va Xorazm xalq "
                 "respublikalari"),
    (1925, 1991, "O'zbekiston SSR (Sovet Ittifoqi tarkibida)"),
    (1992, 2100, "mustaqil O'zbekiston Respublikasi"),
]

# (from, to, who ruled from the centre, as the text names them)
CENTRE = [
    (1855, 1881, "Rossiya imperatori Aleksandr II"),
    (1881, 1894, "Rossiya imperatori Aleksandr III"),
    (1894, 1917, "Rossiya imperatori Nikolay II"),
    (1917, 1924, "Sovet Rossiyasi rahbari Vladimir Lenin"),
    (1924, 1953, "SSSR rahbari Iosif Stalin"),
    (1953, 1964, "SSSR rahbari Nikita Xrushchyov"),
    (1964, 1982, "SSSR rahbari Leonid Brejnev"),
    (1982, 1985, "SSSR rahbarlari Yuriy Andropov va Konstantin Chernenko"),
    (1985, 1991, "SSSR rahbari Mixail Gorbachyov"),
]

# (from, to, who led the republic or the emirate)
LOCAL = [
    (1885, 1910, "Buxoro amiri Abdulahadxon"),
    (1910, 1920, "Buxoro amiri Said Olimxon"),
    (1929, 1937, "respublika rahbari Akmal Ikromov"),
    (1937, 1950, "respublika rahbari Usmon Yusupov"),
    (1950, 1955, "respublika rahbari Amin Niyozov"),
    (1955, 1957, "respublika rahbari Nuriddin Muhitdinov"),
    (1957, 1959, "respublika rahbari Sobir Kamolov"),
    (1959, 1983, "respublika rahbari Sharof Rashidov"),
    (1983, 1988, "respublika rahbari Inomjon Usmonxo'jayev"),
    (1988, 1989, "respublika rahbari Rafiq Nishonov"),
]
# Only the past: the chapter names rulers up to the end of the Soviet Union
# and never the politics of today.
POLITICS_UNTIL = 1991

WRITING = [
    (1700, 1928, "arab yozuvi"),
    (1929, 1939, "lotin yozuvi"),
    (1940, 1993, "kirill yozuvi"),
    (1994, 2100, "lotin yozuvi (kirill bilan yonma-yon)"),
]

# census counts, rounded; the last row is «today»
CITY = {
    "toshkent": ("Toshkent", [(1897, 156_000), (1926, 324_000), (1939, 585_000), (1959, 927_000),
                              (1970, 1_385_000), (1989, 2_073_000), (2024, 3_000_000)]),
    "samarqand": ("Samarqand", [(1897, 55_000), (1926, 105_000), (1959, 196_000), (1989, 366_000),
                                (2024, 570_000)]),
}
COUNTRY = [(1939, 6_300_000), (1959, 8_100_000), (1970, 11_800_000), (1979, 15_400_000), (1989, 19_900_000),
           (2000, 24_500_000), (2010, 28_000_000), (2020, 34_000_000), (2025, 37_000_000)]

# (year, the thing, how it changed life) — when it first came to the country
ARRIVALS = [
    (1873, "telegraf", "Toshkentga telegraf yetib keldi"),
    (1888, "temir yo'l", "Samarqandga birinchi poyezd keldi"),
    (1913, "elektr tramvay", "Toshkentda elektr tramvay yurdi"),
    (1927, "radio", "O'zbek radiosi eshittirishni boshladi"),
    (1956, "televizor", "Toshkent televideniyesi ko'rsatuv berishni boshladi"),
    (1977, "metro", "Toshkent metrosi ochildi — Markaziy Osiyoda birinchi"),
    (1991, "uyali telefon", "birinchi uyali aloqa operatori ishlay boshladi"),
    (1995, "internet", ".uz domeni ochildi, internet kirib keldi"),
]


def _at(table, year):
    for start, end, text in table:
        if start <= year <= end:
            return text
    return ""


def _people(n):
    if n >= 1_000_000:
        v = f"{n / 1_000_000:.1f}".replace(".0", "").replace(".", ",")
        return f"{v} million"
    return f"{round(n / 1000):,}".replace(",", " ") + " ming"


def _census(rows, year):
    """The census nearest to `year` (within 15 years), as (year, count)."""
    best = min(rows, key=lambda r: abs(r[0] - year))
    return best if abs(best[0] - year) <= 12 else None


def rulers(year):
    if year > POLITICS_UNTIL:
        return []
    parts = [x for x in (_at(CENTRE, year), _at(LOCAL, year)) if x]
    return parts


def life_then(year, today):
    """What was there and what was not yet, in a person's childhood."""
    had = [thing for y, thing, _ in ARRIVALS if y <= year]
    not_yet = [thing for y, thing, _ in ARRIVALS if y > year + 12]
    new = [(y, line) for y, thing, line in ARRIVALS if year <= y <= year + 12]
    out = []
    if new:
        y, line = new[0]
        out.append(f"Bolaligida, {y}-yilda {line} — bu katta yangilik edi.")
    if not_yet:
        out.append("O'shanda hali " + _and(not_yet[:4]) + " yo'q edi.")
    elif had:
        out.append("Uyda va ko'chada " + _and(had[-3:]) + " odatiy narsaga aylangan edi.")
    return out


def _and(items):
    items = list(items)
    if len(items) < 2:
        return "".join(items)
    return ", ".join(items[:-1]) + " va " + items[-1]


def city_for(region):
    """The city whose size is compared: the family's own when we have its
    census counts, the capital otherwise."""
    if region in CITY:
        return CITY[region]
    return CITY["toshkent"]


def section(fam, gen_levels, line_at, members, region, today):
    """The section as {key, title, blocks}; None if no one has a year."""
    leads = []
    for lv in gen_levels:
        w = line_at.get(lv)
        if not (w and w.born):
            w = next((x for x in members.get(lv, []) if x.born), None)
        if w and w.born and 1860 <= w.born < today.year - 5:
            leads.append(w)
    if not leads:
        return None
    city, rows = city_for(region)
    now_city = rows[-1][1]
    blocks = [{"t": "p", "text": (
        "Oilaning har bir avlodi o'z davlatida, o'z tuzumida va o'z sharoitida tug'ildi — hatto bir joyda "
        "yashab ham. Quyida har avlodning bir vakili tug'ilgan yil bilan bugungi kun solishtiriladi.")}]
    for w in leads:
        y = w.born
        state = _at(STATES, y)
        blocks.append({"t": "h", "text": f"{y} · {w.name} tug'ilgan yil"})
        text = f"{w.name} tug'ilganda bu yerlar — {state}." if state else ""
        rule = rulers(y)
        if rule:
            text += f" Hokimiyat tepasida — {_and(rule)}."
        writing = _at(WRITING, y + 7)
        if writing:
            text += f" Maktabga borganida xat {writing}da yozilardi."
        blocks.append({"t": "p", "text": text.strip()})
        census = _census(rows[:-1], y)
        if census:
            times = now_city / census[1]
            line = f"{census[0]}-yilgi aholi ro'yxatida {city}da taxminan {_people(census[1])} kishi qayd etilgan"
            if times >= 2:
                line += f", bugun esa {_people(now_city)} — {times:.0f} baravar ko'p."
            elif times >= 1.3:
                line += f", bugun esa {_people(now_city)}."
            else:
                line += "."
            blocks.append({"t": "person", "text": line})
        life = life_then(y, today)
        if life:
            blocks.append({"t": "p", "text": " ".join(life)})

    # the founder's time against today
    first = leads[0]
    y = first.born
    country = _census(COUNTRY, y)
    table = [
        ["Davlat", _at(STATES, y) or "—", _at(STATES, today.year)],
        ["Yozuv", _at(WRITING, y + 7) or "—", _at(WRITING, today.year)],
    ]
    census = _census(rows[:-1], y)
    table.append([f"{city} aholisi", f"~{_people(census[1])}" if census else "—", f"~{_people(now_city)}"])
    if country and country[0] < today.year - 10:
        table.append(["O'zbekiston aholisi", f"~{_people(country[1])} ({country[0]})", f"~{_people(COUNTRY[-1][1])}"])
    had = [thing for yy, thing, _ in ARRIVALS if yy <= y]
    table.append(["Aloqa va yo'l", _and(had) if had else "ot-arava, xat va chopar", "metro, internet, uyali aloqa"])
    n_states = len({_at(STATES, yy) for yy in range(y, today.year + 1)})
    n_writing = len({_at(WRITING, yy).split()[0] for yy in range(y + 7, today.year + 1)})
    states = (f"{n_states} xil davlat tuzumi" if n_states > 1 else "bir davlat") +         (f", {n_writing} xil yozuv" if n_writing > 1 else "")
    blocks.append({"t": "h", "text": f"{first.name} zamoni va bugun"})
    blocks.append({"t": "table", "head": ["", f"{y}-yil", f"{today.year}-yil"], "rows": table})
    blocks.append({"t": "p", "text": (
        f"{first.name} tug'ilgan dunyo bilan bugungi dunyo orasida {states} va butun bir texnika asri bor. "
        f"Shajara — shu yo'lni bosib o'tgan oilaning xotirasi.")})
    return {"key": "zamon", "title": "Zamon, siyosat va taraqqiyot", "blocks": blocks}
