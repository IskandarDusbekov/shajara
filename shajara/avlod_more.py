"""The richer parts of the «Avlodlar tarixi» chapter: the wide opening, how a
missing year was guessed, what a name means, a childhood told through the
world's news, «O'sha paytda dunyoda», everyday life of each era, the
branches with their wives, husbands and children, and the family in
figures.

Everything here is either computed from the tree or a well-known, fixed
fact (a world event with its year, a name's usual meaning). Nothing is made
up about a person: a guess is always said to be one.
"""
from .matching import fold

MONTHS = ["yanvar", "fevral", "mart", "aprel", "may", "iyun", "iyul", "avgust", "sentabr", "oktabr", "noyabr",
          "dekabr"]

# ------------------------------------------------------------ the world --
# (year, what the world saw, how a child of the family would remember it)
WORLD = [
    (1903, "aka-uka Raytlar birinchi boshqariladigan samolyotni uchirdi", None),
    (1912, "«Titanik» kemasi cho'kdi", None),
    (1914, "Birinchi jahon urushi boshlandi", None),
    (1924, "O'zbekiston SSR tuzildi", None),
    (1928, "penitsillin kashf etildi", None),
    (1941, "Germaniya Sovet Ittifoqiga hujum qildi — urush O'zbekiston oilalariga ham yetib keldi", None),
    (1945, "Ikkinchi jahon urushi tugadi, Birlashgan Millatlar Tashkiloti tuzildi", None),
    (1953, "olimlar DNKning tuzilishini aniqladi", None),
    (1957, "birinchi sun'iy yo'ldosh koinotga uchirildi", None),
    (1961, "Yuriy Gagarin koinotga uchgan birinchi inson bo'ldi", None),
    (1966, "Toshkent zilzilasi poytaxtning katta qismini vayron qildi", None),
    (1969, "inson birinchi marta Oyga qadam qo'ydi", None),
    (1977, "Toshkentda O'rta Osiyodagi birinchi metro ochildi", None),
    (1986, "Chernobil AESida halokat yuz berdi", None),
    (1989, "Berlin devori quladi", None),
    (1991, "O'zbekiston mustaqilligi e'lon qilindi, internet (WWW) hammaga ochildi", None),
    (1994, "yangi pul — so'm muomalaga kiritildi", None),
    (2001, "Samarqand YUNESKO Butunjahon merosi ro'yxatiga kiritildi", None),
    (2007, "birinchi zamonaviy smartfonlar paydo bo'ldi", None),
    (2020, "dunyoni koronavirus pandemiyasi qamrab oldi", None),
]

# ------------------------------------------------------------ the names --
# the usual meaning; only names whose meaning is well established
NAME_MEANINGS = {
    "karim": "arabcha «saxiy, oliyjanob»", "rahim": "arabcha «mehribon, rahmdil»",
    "siddiq": "arabcha «rostgo'y, sodiq»", "abdulla": "arabcha «Allohning bandasi»",
    "muhammad": "arabcha «maqtalgan»", "ahmad": "arabcha «eng maqtovga loyiq»", "mahmud": "arabcha «maqtalgan»",
    "ali": "arabcha «oliy, yuksak»", "hasan": "arabcha «go'zal, yaxshi»",
    "husan": "arabcha «go'zalcha» — Hasan ismining kichraytirilgan shakli",
    "husayn": "arabcha «go'zalcha» — Hasan ismining kichraytirilgan shakli",
    "umar": "arabcha «hayot, umr»", "jamoliddin": "arabcha «dinning go'zalligi»",
    "kamol": "arabcha «kamolot, yetuklik»", "kamoliddin": "arabcha «dinning kamoloti»",
    "nuriddin": "arabcha «dinning nuri»", "shamsiddin": "arabcha «dinning quyoshi»",
    "anvar": "arabcha «eng nurli»", "akmal": "arabcha «eng mukammal»", "akbar": "arabcha «eng ulug'»",
    "asad": "arabcha «arslon»", "nodir": "arabcha «noyob»", "nodira": "arabcha «noyob»",
    "sobir": "arabcha «sabrli»", "shuhrat": "«shon-shuhrat, mashhurlik»", "shuxrat": "«shon-shuhrat, mashhurlik»",
    "murod": "«orzu, maqsad»", "murot": "«orzu, maqsad»", "bahodir": "«botir, qahramon»",
    "botir": "«jasur, qahramon»", "rustam": "fors dostonlari qahramoni nomi",
    "farhod": "«Farhod va Shirin» dostoni qahramoni nomi", "shirin": "«Farhod va Shirin» dostoni qahramoni nomi",
    "iskandar": "Aleksandr ismining Sharqdagi shakli", "temur": "turkiycha «temir»",
    "ulugbek": "«ulug' bek»; Mirzo Ulug'bek sharafiga ham qo'yiladi", "bobur": "«yo'lbars»",
    "dilshod": "«dili shod, xursand»", "dilshoda": "«dili shod, xursand»", "dilnoza": "«nozik qalbli»",
    "dilorom": "«dili orom topgan, osuda»", "nilufar": "suv guli — nilufar nomi", "lola": "lola guli nomi",
    "gavhar": "«javohir, qimmatbaho tosh»", "feruza": "firuza toshi nomi", "jamila": "arabcha «go'zal»",
    "aziza": "arabcha «aziz, qadrli»", "fotima": "Payg'ambarimizning qizlari ismi",
    "zuhra": "«Zuhra yulduzi» — Venera sayyorasi", "hulkar": "Hulkar yulduzlar turkumi nomi",
    "rayhona": "rayhon o'simligi nomidan", "saodat": "arabcha «baxt»", "malika": "«malika, podsho qizi»",
    "fazilat": "«yaxshi xislat»", "maqsuda": "«orzu qilingan»", "jasur": "«jasur, botir»",
    "sardor": "«yo'lboshchi»", "sherzod": "«sherning farzandi»", "bekzod": "«bekning farzandi»",
    "abubakr": "birinchi xalifa Abu Bakr Siddiq ismi", "xayitgul": "«hayit guli»", "hayitgul": "«hayit guli»",
    "tursun": "«tursin, yashasin» — ko'pincha farzandlari turmagan oilalarda qo'yilgan",
    "turgun": "«tursin, yashasin» — ko'pincha farzandlari turmagan oilalarda qo'yilgan",
    "ogiloy": "«o'g'il» va «oy»: ko'pincha o'g'il kutilgan oilada qizga qo'yilgan",
    "ozod": "«ozod, erkin»", "ozodbek": "«ozod, erkin» va «bek»", "dostbek": "«do'st» va «bek»",
    "hojiakbar": "«hoji» va arabcha «eng ulug'»", "rahmonali": "«Rahmon» (mehribon) va «Ali» (oliy)",
}
NAME_ENDS = ("bek", "boy", "jon", "xon", "ali")


def meaning(name):
    f = fold(name).replace("'", "")
    if f in NAME_MEANINGS:
        return NAME_MEANINGS[f]
    for end in NAME_ENDS:
        if f.endswith(end) and f[:-len(end)] in NAME_MEANINGS:
            return NAME_MEANINGS[f[:-len(end)]] + f" va «{end}» qo'shimchasi"
    return ""


# ------------------------------------------------------ everyday life --
# (from, until, text): the life of a person whose youth fell in these years
LIFE = [
    (1850, 1920, "Uylar paxsa va xom g'ishtdan qurilib, tomi loy bilan suvalardi. Qishda butun oila sandal atrofida "
                 "isinardi. Hovlida tandir, ariq bo'yida tut va o'rik. Bozorga eshak yoki aravada borilardi. Savodni "
                 "ko'pincha masjid qoshidagi eski maktabda chiqarishardi; ko'pchilik esa umuman o'qimagan."),
    (1920, 1950, "Qishloq hayoti kolxoz atrofida aylanardi: mehnat «trudoden» — ish kunlari bilan hisoblanardi. "
                 "Ko'chalardagi radio-karnaylar yangiliklarni e'lon qilardi. Urush yillarida non kartochka bilan "
                 "berilgan, ko'p oilalar tomorqa hisobiga kun ko'rgan."),
    (1950, 1975, "Uylarga elektr, radio, keyinroq qora-oq televizor kirdi. To'ylar hovlida, butun mahalla bilan "
                 "o'tkazilardi. Kuzda maktab o'quvchilari va talabalar oylab paxta terimiga chiqardi. Mashina, "
                 "ayniqsa 1970-yildan chiqa boshlagan «Jiguli», katta orzu edi."),
    (1975, 1995, "Rangli televizor, uydagi telefon, magnitofon — bu yillarning yangiliklari. 1980-yillar oxirida "
                 "«qayta qurish» boshlandi, 1990-yillar boshida esa do'konlardagi navbatlar, talonlar va yangi pul "
                 "oilalar hayotining bir qismiga aylandi."),
    (1995, 2012, "Mustaqillik, yangi so'm, yangi lotin alifbosi. Uyali telefonlar paydo bo'ldi. Ko'p yigitlar ish "
                 "izlab boshqa shaharlar va davlatlarga ketdi, oilalar esa ularni bayramlarda kutib olardi."),
    (2012, 3000, "Oila a'zolari bir-birini videoqo'ng'iroq orqali ko'radi, xabarlar telefonda almashinadi, "
                 "shajarani esa internetda birga to'ldiradi."),
]

# the scripts Uzbek was written in, and from when
SCRIPTS = [(0, "arab"), (1929, "lotin"), (1940, "kirill"), (1993, "lotin")]

KIN_DOWN = {1: ("o'g'li", "qizi"), 2: ("nevarasi", "nevarasi"), 3: ("chevarasi", "chevarasi"),
            4: ("evarasi", "evarasi")}


def honorific(w, today_year):
    """«Karim bobo», «Zulfiya buvi» for the old; the name alone for the rest."""
    old = (w.died is not None) or (w.born and today_year - w.born >= 60)
    if not old:
        return w.name
    return f"{w.name} {'bobo' if w.male else 'buvi'}"


def century(year, guess):
    c = (year - 1) // 100 + 1
    roman = {18: "XVIII", 19: "XIX", 20: "XX", 21: "XXI"}.get(c, str(c))
    part = year % 100
    when = ("boshlarida" if part < 20 else "o'rtalarida" if 40 <= part < 60 else
            "so'nggi yillarida" if part >= 80 else f"{year // 10 * 10}-yillarida")
    if when.endswith("yillarida") and not when.startswith(("so'nggi",)):
        return f"{'taxminan ' if guess else ''}{year // 10 * 10}-yillarda"
    return f"{'taxminan ' if guess else ''}{roman} asrning {when}"


def era_of_life(born):
    """What one person's life ran through, in a few words."""
    if born < 1900:
        return "imperiya va inqilob davrini ko'rdi"
    if born < 1920:
        return "inqilobni, urushni va sovet tuzumining eng og'ir yillarini ko'rdi"
    if born < 1945:
        return "bolaligi urush yillariga to'g'ri keldi, butun sovet davrini ko'rdi"
    if born < 1975:
        return "sovet davrida voyaga yetdi va mustaqillikni ko'rdi"
    return "mustaqil O'zbekistonda ulg'aydi"


def era_title(born):
    if born < 1700:
        return "sulolalar va karvon yo'llari zamoni"
    if born < 1850:
        return "xonliklar zamoni"
    if born < 1900:
        return "imperiya va inqilob davri"
    if born < 1935:
        return "yangi tuzum va urush avlodi"
    if born < 1960:
        return "tinch davr va paxta yillari"
    if born < 1985:
        return "sovetdan mustaqillikka"
    if born < 2005:
        return "mustaqillik farzandlari"
    return "yangi asr bolalari"


# ------------------------------------------------------------ the parts --

def opening(fam, people, levels, today):
    """The introduction's facts and the long view."""
    men = sum(1 for w in people.values() if w.male)
    out = []
    couples = fam.couples()
    out.append(f"{fam.tree.name}da bugun {len(people)} kishi bor — {men} erkak va {len(people) - men} ayol"
               + (f", {couples} oila" if couples else "") + f", {len(levels)} avlod.")
    dated = sorted((w for w in people.values() if w.date), key=lambda w: w.date)
    if len(dated) >= 2:
        a, b = dated[0], dated[-1]
        out.append(f"Shajaradagi eng qadimgi aniq sana — {a.date.year}-yil, {a.name} tug'ilgan kun; "
                   f"eng yangisi — {b.date.year}-yil, {b.name} dunyoga kelgan yil.")
    chain = [people[x] for x in fam.line_to_root() if x in people]
    f = fam.founder
    long_view = []
    if f.born:
        long_view.append(f"Nasl boshi {honorific(f, today.year)} {century(f.born, f.guess)} dunyoga kelgan.")
    kin = ["Uning farzandi", "Nevarasi", "Chevarasi"]
    for n, w in enumerate(chain[1:4]):
        if not w.born:
            continue
        who = ("Uning o'g'li" if w.male else "Uning qizi") if n == 0 else kin[n]
        long_view.append(f"{who} {honorific(w, today.year)} {era_of_life(w.born)}.")
    youngest = max((w for w in people.values() if w.born and not w.guess), key=lambda w: (w.born, w.id),
                   default=None)
    if f.born and youngest and youngest.born - f.born >= 50:
        seen = lived_through(fam, people)
        long_view.append(f"{f.name}dan eng yosh {youngest.name}gacha — {'taxminan ' if f.guess else ''}"
                         f"{youngest.born - f.born} yil." + (f" Bu davrda oila {seen}." if seen else "")
                         + " Bu bob — shu yo'lning hikoyasi.")
    return out, long_view


def lived_through(fam, people):
    """«Rossiya imperiyasini, ikki jahon urushini, uch xil yozuvni va mustaqillikni ko'rdi»."""
    def anyone_alive(y):
        return any(w.alive_in(y) for w in people.values() if w.born)
    parts = []
    states = []
    if anyone_alive(1916):
        states.append("Rossiya imperiyasini")
    if anyone_alive(1930):
        states.append("Sovet Ittifoqini")
    wars = sum(1 for y in (1915, 1942) if anyone_alive(y))
    scripts = []
    for i, (start, name) in enumerate(SCRIPTS):
        end = SCRIPTS[i + 1][0] if i + 1 < len(SCRIPTS) else 3000
        if any(anyone_alive(y) for y in range(max(start, 1850), min(end, fam.today.year + 1), 3)):
            scripts.append(name)
    parts += states
    if wars == 2:
        parts.append("ikki jahon urushini")
    elif wars == 1:
        parts.append("Ikkinchi jahon urushini")
    kinds = len(set(scripts))
    if kinds >= 2:
        parts.append(f"{['', '', 'ikki', 'uch'][kinds]} xil yozuvni")
    if anyone_alive(1991):
        parts.append("mustaqillikni")
    if not parts:
        return ""
    head = ", ".join(parts[:-1])
    return (head + " va " + parts[-1] if head else parts[-1]) + " ko'rdi"


def year_guess(fam, w):
    """How the year of someone with none was worked out, from the nearest
    descendant whose year is known."""
    if not w.estimated:
        return ""
    best, frontier, seen = None, [(w.id, 0)], {w.id}
    while frontier and best is None:
        nxt = []
        for pid, d in frontier:
            for k in fam.children(pid):
                if k in seen or k not in fam.people:
                    continue
                seen.add(k)
                kw = fam.people[k]
                if kw.born and not kw.guess:
                    best = (kw, d + 1)
                    break
                nxt.append((k, d + 1))
            if best:
                break
        frontier = nxt
    if best is None:
        return ""
    kw, gens = best
    kin = KIN_DOWN.get(gens, (f"{gens}-avlod vakili",) * 2)[0 if kw.male else 1]
    return (f"Shajarada {w.name}ning yillari yozilmagan. Ammo uning {kin} {kw.name} {kw.born}-yilda tug'ilgan. "
            f"Avlodlar orasida odatda 25–30 yil farq bo'ladi: demak, {w.name} taxminan {w.born // 10 * 10}-yillarda "
            f"tug'ilgan bo'lishi mumkin.")


def childhood(w):
    """The world's news through a child's years: «1961 — 8 yoshda: …»."""
    if not w.born or w.guess:
        return []
    out = []
    for year, what, _ in WORLD:
        age = year - w.born
        if 1 <= age <= 17 and w.alive_in(year):
            out.append(f"{year} — {age} yoshda edi. {what[0].upper() + what[1:]}.")
    return out[:5]


def birth_lines(group, limit=6):
    """«Kamol 1977-yil 16-sentabrda Madaniyat qishlog'ida tug'ildi. Shu yili …»."""
    out = []
    for w in sorted((w for w in group if w.date), key=lambda w: w.date)[:limit]:
        d = w.date
        place = w.place.loc if w.place and w.place.level != "generic" and not w.place.guess else ""
        line = f"{w.name} {d.year}-yil {d.day}-{MONTHS[d.month - 1]}da{(' ' + place) if place else ''} tug'ildi."
        same = next((what for year, what, _ in WORLD if year == d.year), "")
        if same:
            line += f" Shu yili {same}."
        out.append(line)
    return out


def world_table(fam, people, today):
    """[year, world, family] rows: who was born then, or how old the line was."""
    chain = [people[x] for x in fam.line_to_root() if x in people]
    rows = []
    for year, what, _ in WORLD:
        if year > today.year:
            continue
        born = [w for w in people.values() if w.born == year and not w.guess]
        if born:
            fam_text = join([w.name for w in born[:2]]) + " tug'ildi"
        else:
            alive = [w for w in chain if w.alive_in(year) and w.age(year) >= 0]
            if not alive:
                continue
            w = alive[-1]
            age = w.age(year)
            fam_text = (f"{w.name} {'taxminan ' if w.guess else ''}{age} yoshda" if age >= 2 else
                        f"{w.name} {'taxminan ' if w.guess else ''}go'dak edi")
        rows.append([str(year), what[0].upper() + what[1:], fam_text])
    born_years = {r[0] for r in rows}
    youngest = max((w for w in people.values() if w.born and not w.guess), key=lambda w: (w.born, w.id), default=None)
    if youngest and str(youngest.born) not in born_years and youngest.born > 2020:
        rows.append([str(youngest.born), "—", f"{youngest.name} tug'ildi"])
    return rows


def daily_life(fam, people, today):
    """[(title, text)]: each era once, named after the person of the line
    who was young then."""
    chain = [people[x] for x in fam.line_to_root() if x in people and people[x].born]
    out, used = [], set()
    for start, end, text in LIFE:
        who = next((w for w in chain if start <= w.born + 15 < end), None)
        if who is None:
            if not any(w.born and start <= w.born + 15 < end for w in people.values()):
                continue
        key = (start, end)
        if key in used:
            continue
        used.add(key)
        last = min(end, today.year)
        if end >= 3000:
            title = "Bugun"
        elif who:
            title = f"{honorific(who, today.year)} davri ({start}–{last}-yillar)"
        else:
            title = f"{start}–{last}-yillar"
        out.append((title, text))
    return out


def branch_items(fam, people, pid):
    """«Qo'chqor va Maqsuda (Ishtixonda tug'ilgan) — 5 farzand: Anvar, …»."""
    items = []
    for k in fam.children(pid):
        w = people[k]
        spouses = [people[s] for s in fam.lin.spouses.get(k, []) if s in people]
        kids = [people[c].name for c in fam.children(k) if c in people]
        line = w.full + (f" ({w.span()})" if w.span() else "")
        if spouses:
            s = spouses[0]
            own = s.place if s.place and not s.place.guess and s.place.level != "generic" else None
            mine = w.place if w.place and not w.place.guess else None
            line += f" va {s.name}"
            if own and (not mine or fold(own.name) != fold(mine.name)):
                line += f" ({own.loc} tug'ilgan)"
        if kids:
            line += f" — {len(kids)} farzand: {join(kids[:6])}" + (" va boshqalar" if len(kids) > 6 else "")
        else:
            line += " — farzandlari shajaraga hali kiritilmagan"
        m = meaning(w.name)
        if m:
            line += f". {w.name} — {m}"
        items.append(line + ".")
    return items


def repeated_names(fam, people):
    """A name met twice in two branches (not grandparent and grandchild)."""
    groups = {}
    for w in people.values():
        key = fold(w.name)
        if key and len(key) >= 3 and w.name != "Noma'lum":
            groups.setdefault(key, []).append(w)
    out = []
    for ws in groups.values():
        if len(ws) < 2:
            continue
        a, b = sorted(ws, key=lambda w: (w.level, w.id))[:2]
        if a.id in fam.ancestors(b.id) or b.id in fam.ancestors(a.id):
            continue
        def whose(w):
            ps = [people[p] for p in fam.parents(w.id) if p in people]
            if not ps:
                return ""
            p = next((x for x in ps if x.id in fam.lin.number), ps[0])
            child = "o'g'li" if w.male else "qizi"
            return f"{p.name}ning {child}"
        wa, wb = whose(a), whose(b)
        if not wa or not wb or wa == wb:
            continue
        out.append((f"{a.name} — ikki marta", f"{a.name} ismi oilada ikki marta uchraydi: {wa} va {wb}. "
                    f"Takrorlangan ism ikki shox o'rtasidagi yaqinlikni ko'rsatadi."))
    return out[:3]


def meanings(chain, today):
    """The meaning of the line's names: «Siddiq — arabcha «rostgo'y, sodiq»»."""
    out = []
    for w in chain:
        m = meaning(w.name)
        if m:
            out.append((f"{w.name} ismi", f"{w.name} — {m}."))
    return out[:4]


def figures(fam, people, levels, today):
    """«Bugungi oila» as a table of figures."""
    men = sum(1 for w in people.values() if w.male)
    rows = [["Jami kishilar", f"{len(people)} ({men} erkak, {len(people) - men} ayol)"],
            ["Avlodlar", str(len(levels))]]
    couples = fam.couples()
    if couples:
        rows.append(["Oilalar", str(couples)])
    if fam.lin.children:
        pid = max(fam.lin.children, key=lambda x: (len(fam.children(x)), -x))
        if pid in people and len(fam.children(pid)) >= 3:
            rows.append(["Eng katta oila", f"{honorific(people[pid], today.year)} — {len(fam.children(pid))} farzand"])
    dated = sorted((w for w in people.values() if w.date), key=lambda w: w.date)
    if dated:
        w = dated[0]
        rows.append(["Eng qadimgi aniq sana", f"{w.name}, {w.date.year}-yil {w.date.day}-{MONTHS[w.date.month - 1]}"])
    youngest = max((w for w in people.values() if w.born and not w.guess), key=lambda w: (w.born, w.id), default=None)
    if youngest:
        rows.append(["Eng yosh a'zo", f"{youngest.name}, {youngest.born}"])
    f = fam.founder
    if f.born and youngest and youngest.born > f.born:
        rows.append([f"{f.name}dan {youngest.name}gacha", f"{'taxminan ' if f.guess else ''}"
                                                          f"{youngest.born - f.born} yil"])
    home = fam.home()
    if home.level != "generic":
        n = sum(1 for w in people.values() if w.p.birth_village.strip() and fold(w.p.birth_village) == fold(home.name)
                or w.p.birth_district.strip() and fold(w.p.birth_district) == fold(home.name))
        rows.append(["Ona yurt", home.name + (f" ({n} kishi shu yerda tug'ilgan)" if n >= 2 else "")])
    return rows


def join(items):
    items = [i for i in items if i]
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " va " + items[-1]


# ------------------------------------------------------------ pictures --

def seed_pictures(model, blocks):
    """The starting set of old public-domain photographs (shajara/seed/tarix_rasm),
    added once; a picture already there (by its source link) is left alone. The
    files keep fixed names, so running it again writes nothing new."""
    import json
    from pathlib import Path
    from django.core.files import File
    from django.core.files.storage import default_storage
    folder = Path(__file__).resolve().parent / "seed" / "tarix_rasm"
    rows = json.loads((folder / "rasmlar.json").read_text(encoding="utf-8"))
    added = 0
    for row in rows:
        if model.objects.filter(source_url=row["source_url"]).exists():
            continue
        name = f"tarix-rasm/seed-{row['file']}"
        if not default_storage.exists(name):
            with open(folder / row["file"], "rb") as fh:
                name = default_storage.save(name, File(fh))
        obj = model(title=row["title"], source=row["source"], source_url=row["source_url"], license=row["license"],
                    role=row["role"], region=row["region"], year_from=row["year_from"], year_to=row["year_to"],
                    weight=row["weight"], is_active=True,
                    block=blocks.objects.filter(key=row["block"]).first() if row["block"] else None)
        obj.image.name = name
        obj.save()
        added += 1
    return added


def load_pictures():
    from .models import TarixRasm
    return list(TarixRasm.objects.filter(is_active=True).select_related("block"))


def picture(p):
    """What the page and the book need of a picture (stored in the chapter)."""
    return {"t": "img", "id": p.id, "url": p.image.url if p.image else "", "title": p.title,
            "source": p.source, "license": p.license}


class Pictures:
    """Hands out pictures without repeating one in the same chapter."""

    def __init__(self, items, region):
        self.items = [p for p in items if p.region in ("uz", region)]
        self.region = region
        self.used = set()

    def _take(self, candidates):
        candidates = [p for p in candidates if p.id not in self.used]
        if not candidates:
            return None
        best = max(candidates, key=lambda p: (p.region == self.region, p.weight, -p.id))
        self.used.add(best.id)
        return picture(best)

    def for_event(self, block):
        return self._take([p for p in self.items if p.block_id == block.id and p.role == "bob"]) or             self._take([p for p in self.items if p.block_id == block.id])

    def cover(self, start=None, end=None, blocks=(), home=False):
        """A full-page picture for a chapter: one tied to its events first,
        then one whose years overlap the chapter's, then (for the homeland)
        any picture of the region."""
        fon = [p for p in self.items if p.role == "fon"]
        ids = {b.id for b in blocks}
        got = self._take([p for p in fon if p.block_id in ids])
        if got or start is None:
            pass
        else:
            got = self._take([p for p in fon if not p.block_id and p.year_from and
                              p.year_from <= end and (p.year_to or p.year_from) >= start])
        if not got and home:
            got = self._take([p for p in fon if not p.block_id and p.region == self.region]) or                 self._take([p for p in fon if not p.block_id])
        return got
