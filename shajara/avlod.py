"""«Avlodlar tarixi»: a family's history chapter, written from its tree.

Nothing here is made up and nothing leaves the server. The chapter is put
together from three things:

    the tree         names, years, places, trades, who is whose child
    history blocks   checked texts (TarixBlok) with a sentence for every age:
                     «1941-yilda Karimboy 17 yoshda edi…»
    code             estimates for missing years and places, and the
                     «family facts» found by comparing people

Gaps are filled carefully and said to be guesses: a missing year is taken
from the nearest relative who has one (27 years a generation) and written
as «taxminan 1920-yillarda»; a missing place falls back village → district
→ region → a relative's place («ehtimol») → the place named in the
questionnaire → «ona yurtida». Nobody is said to descend from anyone famous
and no religious figure is matched with a historical one.

build() returns the chapter as plain data (sections of paragraphs, lists,
tables, facts); the page and the PDF book draw it. preview() is the free
part: the introduction in full, every other section by its title and first
sentence.
"""
import datetime
import hashlib
import random
import json
import re
from collections import Counter, defaultdict, deque

from . import avlod_more as rich
from .matching import fold, surname_root

GEN_YEARS = 27        # a generation, when a year has to be guessed
LIFE_YEARS = 80       # with no death year, events after this age are not used
MAX_GENERATION_SECTIONS = 5
EVENTS_PER_SECTION = 4
VERSION = 1

# REGION_CHOICES value -> TarixBlok.region
REGION_KEYS = {
    "Samarqand viloyati": "samarqand",
    "Farg'ona viloyati": "fargona_vodiysi",
    "Andijon viloyati": "fargona_vodiysi",
    "Namangan viloyati": "fargona_vodiysi",
    "Toshkent viloyati": "toshkent",
    "Toshkent shahri": "toshkent",
    "Buxoro viloyati": "buxoro",
    "Navoiy viloyati": "navoiy",
    "Xorazm viloyati": "xorazm",
    "Qoraqalpog'iston Respublikasi": "qoraqalpogiston",
    "Qashqadaryo viloyati": "qashqadaryo",
    "Surxondaryo viloyati": "surxondaryo",
    "Jizzax viloyati": "jizzax_sirdaryo",
    "Sirdaryo viloyati": "jizzax_sirdaryo",
}

NOTE = ("Bu bob shajaraga kiritilgan ma'lumotlar va umumiy tarixiy kontekst asosida avtomatik tuzildi. "
        "Tarixiy voqealar har bir oilaga bir xil yoziladi va ularning o'sha oila hayotiga qanday ta'sir qilgani "
        "faqat ehtimol sifatida aytiladi. Yili kiritilmagan kishilar uchun yil eng yaqin qarindoshidan taxmin "
        "qilindi (har avlodga taxminan 27 yil) va matnda «taxminan» deb belgilandi. Hijriy sanalar jadval "
        "usulida hisoblangan, haqiqiy taqvimdan bir kunga farq qilishi mumkin. Xato ko'rsangiz, shajarani "
        "to'g'rilang — bob yangilanganda tuzatiladi.")


# ----------------------------------------------------------- the blocks --

def _block_rows():
    """(key, fields) for every starting block, checked fields included."""
    from datetime import datetime, timezone as tz
    from .tarix_bloklar import HUDUDLAR, MANBALAR, VERIFIED_BY, VERIFIED_ON, VOQEALAR

    NL, NL2 = "\n", "\n\n"
    checked = {"verified_by": VERIFIED_BY,
               "verified_at": datetime.fromisoformat(VERIFIED_ON).replace(hour=12, tzinfo=tz.utc)}
    for b in VOQEALAR:
        yield b["key"], dict(kind="voqea", title=b["title"], year_from=b["years"][0], year_to=b["years"][1],
                             region=b.get("region", "uz"), weight=b.get("weight", 2), text=b["text"],
                             variants=b["variants"], sources=NL.join(MANBALAR.get(b["key"], [])), **checked)
    for b in HUDUDLAR:
        yield b["key"], dict(kind="hudud", title=b["title"], region=b["region"], text=NL2.join(b["text"]),
                             variants=b["opening"], sources=NL.join(MANBALAR.get(b["key"], [])), **checked)


def seed_blocks(model):
    """Put the starting blocks (tarix_bloklar.py) into the database. A key
    that is already there is left alone: the admin may have corrected it."""
    have = set(model.objects.values_list("key", flat=True))
    added = 0
    for key, fields in _block_rows():
        if key not in have:
            model.objects.create(key=key, **fields)
            added += 1
    return added


def apply_checks(model):
    """Bring blocks that nobody has marked checked yet up to the checked
    text and sources of tarix_bloklar.py. A block an admin has already
    signed (verified_by set) is theirs and stays as it is."""
    updated = 0
    for key, fields in _block_rows():
        row = model.objects.filter(key=key).first()
        if row is None:
            model.objects.create(key=key, **fields)
            updated += 1
        elif not row.verified_by.strip():
            for name, value in fields.items():
                setattr(row, name, value)
            row.save()
            updated += 1
    return updated


def load_blocks(drafts=False):
    """Active blocks; unchecked ones only when `drafts` (staff, or the
    «tekshirilmaganlar ham» setting)."""
    from .models import TarixBlok
    blocks = [b for b in TarixBlok.objects.filter(is_active=True) if drafts or b.is_verified]
    return blocks


# ----------------------------------------------------------- language --

SLOT = re.compile(r"\{(\w+)(?:\+(\w+))?\}")


def add_suffix(word, suffix):
    """«Ishoq» + ga → «Ishoqqa», «Ko'chak» + ga → «Ko'chakka», «Lola» + ga → «Lolaga»."""
    word = (word or "").rstrip()
    if not word:
        return word
    if suffix == "ga":
        last = word[-1].lower()
        if last == "k":
            return word + "ka"
        if last == "q":
            return word + "qa"
    return word + suffix


def fill(template, ctx):
    def rep(m):
        value = str(ctx.get(m.group(1), ""))
        return add_suffix(value, m.group(2)) if m.group(2) else value
    return SLOT.sub(rep, template)


def pick(options, *seed):
    """The same family always gets the same wording; another family gets
    another one, so two books do not read alike."""
    options = [o for o in options if o]
    if not options:
        return ""
    h = hashlib.sha1(":".join(str(s) for s in seed).encode()).hexdigest()
    return random.Random(h).choice(options)


def locative(place):
    """«Urgut tumani» → «Urgut tumanida», «Qorasuv» → «Qorasuvda»."""
    return place.strip() + "da" if place.strip() else ""


def join_and(items):
    items = [i for i in items if i]
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " va " + items[-1]


def first_sentence(text):
    m = re.match(r"(.+?[.!?»])(\s|$)", text.strip())
    return m.group(1) if m else text.strip()


def span_words(years):
    if years < 90:
        return f"{years} yil"
    if years < 110:
        return "bir asr"
    if years < 140:
        return "bir asrdan ortiq"
    if years < 165:
        return "bir yarim asr"
    return "bir yarim asrdan ortiq"


def decade(y):
    return y // 10 * 10


# ------------------------------------------------------ hijri calendar --

HIJRI_MONTHS = ["Muharram", "Safar", "Rabiul avval", "Rabiul oxir", "Jumodul avval", "Jumodul oxir",
                "Rajab", "Sha'bon", "Ramazon", "Shavvol", "Zulqa'da", "Zulhijja"]


def to_hijri(d):
    """(year, month, day) of the tabular Islamic calendar. It can be a day
    off the observed calendar; the text says so."""
    jd = d.toordinal() + 1721425
    l = jd - 1948440 + 10632
    n = (l - 1) // 10631
    l = l - 10631 * n + 354
    j = ((10985 - l) // 5316) * ((50 * l) // 17719) + (l // 5670) * ((43 * l) // 15238)
    l = l - ((30 - j) // 15) * ((17719 * j) // 50) - (j // 16) * ((15238 * j) // 43) + 29
    month = (24 * l) // 709
    day = l - (709 * month) // 24
    year = 30 * n + j - 30
    return year, month, day


# a name that carries the month, and the folded spellings it comes in
MONTH_NAMES = {
    1: ("Muharram", ["muharam"]),
    2: ("Safar", ["safar"]),
    3: ("Rabiul avval", ["mavlon", "mavlud", "mavluda", "rabiya"]),
    7: ("Rajab", ["rajab"]),
    8: ("Sha'bon", ["shabon", "shaban"]),
    9: ("Ramazon", ["ramazon", "ramazan", "ramadan"]),
}

# (month, day): name roots for a child born on a holy day
HOLY_DAYS = {
    (10, 1): ("Ramazon hayiti", ["hayit", "iyd"]),
    (12, 10): ("Qurbon hayiti", ["qurbon", "hayit", "iyd"]),
}


def name_has(name, roots):
    f = fold(name)
    return any(r in f for r in roots)


# -------------------------------------------------- important dates --

KEY_DATES = [
    (datetime.date(1924, 10, 27), "O'zbekiston SSR tuzilgan kun"),
    (datetime.date(1941, 6, 22), "urush boshlangan kun"),
    (datetime.date(1945, 5, 9), "urush tugagan kun"),
    (datetime.date(1953, 3, 5), "Stalin vafot etgan kun"),
    (datetime.date(1961, 4, 12), "Gagarin koinotga uchgan kun"),
    (datetime.date(1966, 4, 26), "Toshkent zilzilasi"),
    (datetime.date(1977, 11, 6), "Toshkent metrosi ochilgan kun"),
    (datetime.date(1989, 10, 21), "o'zbek tiliga davlat tili maqomi berilgan kun"),
    (datetime.date(1991, 8, 31), "mustaqillik e'lon qilingan kun"),
]
KEY_DATE_WINDOW = 60

ERAS = [
    (None, 1917, "Rossiya imperiyasi davri"),
    (1917, 1991, "sovet davri"),
    (1991, None, "mustaqillik yillari"),
]

TWIN_PAIRS = [("hasan", "husan"), ("hasan", "husayn"), ("hasan", "husein"), ("fotima", "zuhra"),
              ("hasan", "husen")]

# Text that looks pasted from another AI's answer, not a family memory.
AI_LEAK = [
    "siz qaysi", "so'rayotganingiz", "so'rayotganingizni", "aniq bilmaganim", "men sun'iy intellekt",
    "sun'iy intellekt sifatida", "ma'lumotlarimga ko'ra", "ma'lumotlarim", "quyidagicha javob",
    "umid qilamanki, bu", "yana savollaringiz bo'lsa", "as an ai", "i'm sorry", "i am an ai",
    "language model", "chatgpt", "openai", "как ии", "я не могу", "языковая модель",
    "aniqlik kiritsangiz", "qo'shimcha ma'lumot bersangiz",
]


LATIN_FIX = str.maketrans({"Ş": "Sh", "ş": "sh", "İ": "I", "ı": "i", "Ç": "Ch", "ç": "ch", "Ğ": "G'",
                          "ğ": "g'", "Ö": "O'", "ö": "o'", "Ü": "U", "ü": "u", "Ñ": "Ng", "ñ": "ng"})


def tidy(text):
    """Names as a book prints them: Turkish letters typed for Uzbek ones
    («ŞAXZODA», «BİLOL») put right, and a name typed in capitals written
    «Shaxzoda» — a book does not shout."""
    text = (text or "").translate(LATIN_FIX).replace("I\u0307", "I").replace("i\u0307", "i").strip()
    letters = [c for c in text if c.isalpha()]
    if letters and sum(c.isupper() for c in letters) > len(letters) * 0.6 and len(letters) > 1:
        text = re.sub(r"[^\W\d_][^\s-]*", lambda m: m.group(0)[0].upper() + m.group(0)[1:].lower(), text)
    return text


def ai_leak(text):
    """The first phrase that gives away a chatbot's answer, or ''."""
    low = (text or "").lower().replace("‘", "'").replace("’", "'").replace("ʻ", "'").replace("ʼ", "'")
    for phrase in AI_LEAK:
        if phrase in low:
            return phrase
    return ""


# ------------------------------------------------------- the family --

class Who:
    """One person as the chapter sees them."""

    def __init__(self, p, level):
        from .book import _year
        self.p = p
        self.id = p.id
        self.name = tidy(p.first_name) or "Noma'lum"
        self.full = tidy(p.full_name) or self.name
        self.male = p.gender != "ayol"
        self.level = level
        y = _year(p.display_year)
        self.born = y
        self.approx = bool(y) and (p.display_year or "").strip().startswith("~")
        self.estimated = not y
        self.died = _year(p.death_year)
        self.date = p.birth_date
        self.place = None

    @property
    def guess(self):
        return self.estimated or self.approx

    def alive_in(self, year):
        if self.born is None or year < self.born:
            return False
        end = self.died if self.died else self.born + LIFE_YEARS
        return year <= end

    def age(self, year):
        return year - self.born

    def age_text(self, year):
        a = self.age(year)
        if self.guess:
            return f"taxminan {max(0, a - 5)}–{a + 5}"
        return str(a)

    def born_text(self):
        if self.born is None:
            return ""
        if self.guess:
            return f"taxminan {decade(self.born)}-yillarda"
        return f"{self.born}-yilda"

    def span(self):
        """«1878–1951», «~1920–1990», «t. 1985»; a guessed year with no death is left out."""
        if self.born is None:
            return ""
        born = f"~{self.born}" if self.guess else str(self.born)
        if self.died:
            return f"{born}–{self.died}"
        return "" if self.estimated else f"t. {born}"


class Place:
    def __init__(self, name, level, guess=False, region=""):
        self.name, self.level, self.guess, self.region = tidy(name), level, guess, region

    @property
    def loc(self):
        if self.level == "generic":
            return "ona yurtida"
        return locative(self.name)


def own_place(p):
    region = p.get_birth_region_display() if p.birth_region and p.birth_region != "Boshqa" else ""
    rkey = REGION_KEYS.get(p.birth_region, "")
    if p.birth_village.strip():
        return Place(p.birth_village.strip(), "village", region=rkey)
    if p.birth_district.strip():
        return Place(p.birth_district.strip(), "district", region=rkey)
    if region:
        return Place(region, "region", region=rkey)
    if (p.location or "").strip():
        return Place(p.location.strip(), "district", region=rkey)
    return None


class Family:
    """The tree once, with the guesses filled in."""

    def __init__(self, tree, answers=None, today=None):
        from .book import Lineage
        self.tree = tree
        self.answers = answers or {}
        self.today = today or datetime.date.today()
        self.lin = Lineage(tree.root_person)
        lin = self.lin
        self.people = {pid: Who(p, lin.levels[pid]) for pid, p in lin.people.items()}
        self.founder = self.people[next((pid for pid, _, d in lin.register if d == 0), tree.root_person.id)]
        self.no_years = False
        self._estimate_years()
        self._places()

    # -- relations
    def parents(self, pid):
        return [x for x in (self.lin.father.get(pid), self.lin.mother.get(pid)) if x]

    def children(self, pid):
        return self.lin.children.get(pid, [])

    def neighbours(self, pid):
        for x in self.parents(pid):
            yield x, -GEN_YEARS
        for x in self.children(pid):
            yield x, GEN_YEARS
        for x in self.lin.spouses.get(pid, []):
            yield x, 0

    def _estimate_years(self):
        """Every person without a year gets one from the nearest relative who
        has a year (a breadth-first walk from all of them at once)."""
        known = [w.id for w in self.people.values() if w.born]
        queue = deque(known)
        if not known:
            self.no_years = True
            anchor = self.answers.get("oldest_year")
            if anchor:
                start, year = self.founder.id, int(anchor)
            else:
                start, year = self.tree.root_person.id, self.today.year - 35
            self.people[start].born = year
            self.people[start].estimated = True
            queue.append(start)
        while queue:
            pid = queue.popleft()
            for other, delta in self.neighbours(pid):
                w = self.people.get(other)
                if w is not None and w.born is None:
                    w.born = min(self.people[pid].born + delta, self.today.year)
                    w.estimated = True
                    queue.append(other)

    def _places(self):
        """A place for everyone: their own, else a relative's («ehtimol»),
        else the questionnaire's, else none (written «ona yurtida»)."""
        own = {}
        for w in self.people.values():
            pl = own_place(w.p)
            if pl:
                own[w.id] = pl
        fallback = self.family_place()
        for w in self.people.values():
            if w.id in own:
                w.place = own[w.id]
                continue
            near = self._nearest(w.id, own)
            if near:
                pl = own[near]
                w.place = Place(pl.name, pl.level, guess=True, region=pl.region)
            else:
                w.place = fallback or Place("", "generic")

    def _nearest(self, pid, have):
        seen, queue = {pid}, deque([pid])
        while queue:
            x = queue.popleft()
            for y, _ in self.neighbours(x):
                if y in seen or y not in self.people:
                    continue
                if y in have:
                    return y
                seen.add(y)
                queue.append(y)
        return None

    def family_place(self):
        """Where the family is mainly from: the questionnaire, else where
        most of the oldest people were born."""
        a = self.answers
        region = a.get("region", "")
        rkey = REGION_KEYS.get(region, "")
        if a.get("village"):
            return Place(a["village"], "village", region=rkey)
        if a.get("district"):
            return Place(a["district"], "district", region=rkey)
        if region and region != "Boshqa":
            return Place(region, "region", region=rkey)
        return None

    def region_key(self):
        a = self.answers.get("region", "")
        if a in REGION_KEYS:
            return REGION_KEYS[a]
        votes = Counter()
        top = min(self.lin.levels.values())
        for w in self.people.values():
            if w.p.birth_region in REGION_KEYS:
                votes[REGION_KEYS[w.p.birth_region]] += 3 if w.level - top <= 1 else 1
        return votes.most_common(1)[0][0] if votes else ""

    def home(self):
        """The place the «Ona yurt» section names, with its level."""
        pl = self.family_place()
        if pl:
            return pl
        places = Counter()
        detail = {}
        top = min(self.lin.levels.values())
        for w in sorted(self.people.values(), key=lambda w: (w.level, w.id)):
            pl = own_place(w.p)
            if not pl:
                continue
            weight = 3 if w.level - top <= 1 else 1
            places[(pl.name, pl.level)] += weight
            detail.setdefault((pl.name, pl.level), pl)
        if places:
            return detail[places.most_common(1)[0][0]]
        return Place("", "generic")

    def couples(self):
        """Husband-and-wife pairs in the tree: the «oilalar»."""
        return len({frozenset((a, b)) for a, bs in self.lin.spouses.items() for b in bs if a in self.people
                    and b in self.people})

    def descendants(self, pid):
        out, stack = set(), list(self.children(pid))
        while stack:
            x = stack.pop()
            if x in out:
                continue
            out.add(x)
            stack.extend(self.children(x))
        return out

    def ancestors(self, pid, depth=5):
        """{ancestor_id: generations up}."""
        out, frontier = {}, [(pid, 0)]
        while frontier:
            x, d = frontier.pop()
            if d >= depth:
                continue
            for parent in self.parents(x):
                if parent not in out:
                    out[parent] = d + 1
                    frontier.append((parent, d + 1))
        return out

    def line_to_root(self):
        """Founder → … → the tree's main person, if the main person descends
        from the founder: the people each generation's story follows."""
        root = self.tree.root_person.id
        chain = [root]
        x = root
        while True:
            ps = self.parents(x)
            if not ps:
                break
            father = next((p for p in ps if self.people[p].male), ps[0])
            chain.append(father)
            x = father
        return list(reversed(chain))


TREE_WORDS = re.compile(r"\s+(shajarasi|shajara|sulolasi|oilasi|avlodi|avlodlari|xonadoni)$", re.I)


def family_title(fam):
    """«Karimovlar»: the name the family gave its tree when it reads as a
    family («Karimovlar shajarasi» → «Karimovlar»); else the surname carried
    down the father's line from the founder (sons-in-law and the children of
    daughters keep their own fathers' names, so they do not count); else the
    tree's name."""
    name = TREE_WORDS.sub("", (fam.tree.name or "").strip()).strip()
    if re.search(r"(lar|ler)$", name, re.I):
        return name
    surname, x = "", fam.founder.id
    seen = set()
    while x and x not in seen:
        seen.add(x)
        w = fam.people.get(x)
        if w is not None and (w.p.last_name or "").strip():
            surname = w.p.last_name.strip()
            break
        sons = [k for k in fam.children(x) if fam.people.get(k) and fam.people[k].male]
        x = sons[0] if sons else None
    if not surname:
        return name or fam.tree.name
    if re.search(r"(ov|ev|yev|in)a$", surname):
        surname = surname[:-1]
    return surname + "lar"


def age_key(w, year):
    a = w.age(year)
    if a < 0:
        return "unborn"
    if a <= 6:
        return "0-6"
    if a <= 17:
        return "7-17"
    if a <= 45:
        return "18-45_m" if w.male else "18-45_f"
    if a <= 65:
        return "46-65"
    return "66+"


FALLBACK = {
    "18-45_m": ["18-45_m", "18-45", "any"],
    "18-45_f": ["18-45_f", "18-45", "any"],
    "46-65": ["46-65", "18-45", "any"],
    "66+": ["66+", "46-65", "any"],
    "7-17": ["7-17", "any"],
    "0-6": ["0-6", "any"],
    "unborn": ["unborn"],
}


def personal_line(block, w, year, tree_id):
    key = age_key(w, year)
    for k in FALLBACK[key]:
        options = (block.variants or {}).get(k)
        if options:
            tmpl = pick(options, tree_id, block.key, w.id, k)
            return fill(tmpl, {"ism": w.name, "yosh": w.age_text(year), "joyda": w.place.loc if w.place else "",
                               "yil": year})
    return ""


# --------------------------------------------------------- family facts --

def kin_up(gens, male):
    return {1: "otasi" if male else "onasi", 2: "bobosi" if male else "buvisi",
            3: "katta bobosi" if male else "katta buvisi"}.get(gens, "ajdodi")


def find_facts(fam, tid):
    """[(level, kind, title, text)]: what the tree itself tells, no history
    needed. Only what the data supports; guesses are said to be guesses."""
    people = fam.people
    out = []

    def add(w, kind, title, options):
        out.append((w.level, kind, title, pick(options, tid, kind, w.id)))

    # 1. a name given again: a grandchild named after the grandfather
    used = set()
    for w in sorted(people.values(), key=lambda w: (w.level, w.id)):
        for anc, up in sorted(fam.ancestors(w.id).items(), key=lambda kv: kv[1]):
            a = people[anc]
            if up < 2 or anc in used or fold(a.name) != fold(w.name) or not fold(w.name):
                continue
            used.add(anc)
            after = a.died and not w.guess and not a.guess and w.born and w.born >= a.died
            text = [f"{w.full} {kin_up(up, a.male)} {a.full} bilan bir xil ism oldi."]
            if after:
                text.append(f"{w.name} {a.name} vafotidan keyin tug'ilgan — ism, ehtimol, uning xotirasiga qo'yilgan.")
            else:
                text.append("Ismni bobo-buvi sharafiga qo'yish ko'plab oilalarda an'ana bo'lgan.")
            add(w, "ism", "Avloddan-avlodga o'tgan ism", [" ".join(text)])
            break

    # 2. born near a day the country remembers
    for w in people.values():
        if not w.date:
            continue
        for day, what in KEY_DATES:
            diff = (w.date - day).days
            if abs(diff) <= KEY_DATE_WINDOW:
                when = ("aynan shu kuni" if diff == 0 else
                        f"{abs(diff)} kun {'keyin' if diff > 0 else 'oldin'}")
                add(w, "sana", "Tarixiy kunga yaqin", [
                    f"{w.name} {w.date.year}-yil {w.date.day}-{MONTHS[w.date.month - 1]}da tug'ilgan — "
                    f"{what} ({day.year}-yil {day.day}-{MONTHS[day.month - 1]})dan {when}." if diff else
                    f"{w.name} {w.date.year}-yil {w.date.day}-{MONTHS[w.date.month - 1]}da — {what} — dunyoga kelgan.",
                ])
                break

    # 3. the hijri date: a month in the name, a holy day
    for w in people.values():
        if not w.date or w.date.year < 1850:
            continue
        hy, hm, hd = to_hijri(w.date)
        holy = next(((name, roots) for (m, d), (name, roots) in HOLY_DAYS.items()
                     if m == hm and abs(hd - d) <= 1), None)
        if holy:
            matched = name_has(w.name, holy[1])
            add(w, "hijriy", "Hijriy taqvimda", [
                f"Hijriy taqvim bo'yicha {w.name} {holy[0]} kuni (yoki unga bir kun farq bilan) tug'ilgan."
                + (" Ismi ham, ehtimol, shu kun sharafiga qo'yilgan." if matched else "")])
            continue
        if hm in MONTH_NAMES and name_has(w.name, MONTH_NAMES[hm][1]):
            add(w, "hijriy", "Ism va oy", [
                f"{w.name} hijriy {hy}-yilning {MONTH_NAMES[hm][0]} oyida tug'ilgan. Ismi, ehtimol, "
                f"shu oy sharafiga qo'yilgan (hijriy sana bir kunga farq qilishi mumkin)."])
        elif hm == 9:
            add(w, "hijriy", "Hijriy taqvimda", [
                f"{w.name} hijriy taqvim bo'yicha {hy}-yilning Ramazon oyida tug'ilgan "
                f"(hijriy sana bir kunga farq qilishi mumkin)."])

    # 4. two names
    for w in people.values():
        m = re.match(r"^\s*(.+?)\s*\((.+?)\)\s*$", w.p.first_name or "")
        if m:
            add(w, "ikki_ism", "Ikki ism", [
                f"{w.p.first_name.strip()} oilada ikki ism bilan tilga olinadi. Qaysi biri qachon va nima uchun "
                f"qo'yilgani — keksalardan so'rab yozib qo'yishga arziydigan savol."])

    # 5. twins
    by_family = defaultdict(list)
    for w in people.values():
        if w.p.child_family_id:
            by_family[w.p.child_family_id].append(w)
    for kids in by_family.values():
        for i, a in enumerate(kids):
            for b in kids[i + 1:]:
                same_day = a.date and b.date and a.date == b.date
                pair = (fold(a.name), fold(b.name))
                named = any(set(pair) == {x, y} for x, y in TWIN_PAIRS)
                same_year = not a.guess and not b.guess and a.born == b.born
                if same_day or (named and same_year):
                    add(a, "egizak", "Egizaklar", [
                        f"{a.name} va {b.name} {'bir kunda' if same_day else 'bir yilda'} tug'ilgan — "
                        + ("egizaklar." if same_day else "egizak bo'lishlari mumkin.")])

    # 6. where the surname comes from
    seen_roots = set()
    for w in sorted(people.values(), key=lambda w: (-w.level, w.id)):
        last = (w.p.last_name or "").strip()
        root = surname_root(last) if last else ""
        if not root or root in seen_roots or root == fold(last):
            continue
        for anc, up in sorted(fam.ancestors(w.id, depth=6).items(), key=lambda kv: kv[1]):
            a = people[anc]
            given = fold(a.name)
            if a.male and (given == root or (given.startswith(root) and len(given) - len(root) <= 4)):
                seen_roots.add(root)
                add(a, "familiya", "Familiya qayerdan", [
                    f"«{last}» familiyasi, ehtimol, {a.full} ismidan olingan. Familiyani bobo ismidan olish "
                    f"XX asrda keng tarqalgan."])
                break

    # 7. the longest life and the eras it saw
    lives = [(w.died - w.born, w) for w in people.values()
             if w.died and w.born and not w.guess and 60 <= w.died - w.born < 115]
    if lives:
        years, w = max(lives, key=lambda t: (t[0], -t[1].id))
        eras = [name for start, end, name in ERAS
                if (start is None or w.died > start) and (end is None or w.born < end)]
        add(w, "umr", "Eng uzoq umr", [
            f"{w.full} {years} yil umr ko'rdi ({w.born}–{w.died})."
            + (f" U {join_and(eras)}ni ko'rgan." if len(eras) > 1 else "")])

    # 8. a parent who died while the children were small
    for w in people.values():
        if not w.died or w.guess:
            continue
        kids = [people[k] for k in fam.children(w.id) if people[k].born and not people[k].guess]
        if not kids:
            continue
        youngest = max(kids, key=lambda k: k.born)
        n = w.died - youngest.born
        if 0 <= n <= 14:
            add(w, "yetim", "Erta yo'qotish", [
                f"{w.name} {w.died}-yilda vafot etganida eng kichik farzandi {youngest.name} "
                + ("hali go'dak edi." if n <= 1 else f"atigi {n} yoshda edi.")])

    # 9. the biggest family, the most grandchildren
    if fam.lin.children:
        pid = max(fam.lin.children, key=lambda x: (len(fam.children(x)), -x))
        n = len(fam.children(pid))
        if n >= 5 and pid in people:
            w = people[pid]
            add(w, "katta_oila", "Eng katta oila", [
                f"{w.full} {n} nafar farzandning {'otasi' if w.male else 'onasi'} edi — shajaradagi eng katta oila."])
        grand = {x: sum(len(fam.children(c)) for c in fam.children(x)) for x in fam.lin.children}
        if grand:
            pid = max(grand, key=lambda x: (grand[x], -x))
            if grand[pid] >= 6 and pid in people:
                w = people[pid]
                add(w, "nevara", "Eng ko'p nevara", [f"{w.full} {grand[pid]} nafar nevara ko'rgan "
                                                      f"{'bobo' if w.male else 'buvi'}."])

    # 10. one village, many generations
    villages = defaultdict(list)
    for w in people.values():
        v = (w.p.birth_village or "").strip()
        if v and w.born and not w.guess:
            villages[fold(v)].append(w)
    for group in villages.values():
        group.sort(key=lambda w: w.born)
        a, b = group[0], group[-1]
        if b.born - a.born >= 20 and a.level != b.level:
            add(b, "qishloq", "Bir qishloq", [
                f"{a.name} {a.born}-yilda {locative(a.p.birth_village.strip())} tug'ilgan. "
                f"{b.born - a.born} yil o'tib shu joyda {b.name} dunyoga keldi."])
            break

    # 11. a trade handed down
    found = 0
    for w in sorted(people.values(), key=lambda w: (w.level, w.id)):
        if found >= 2 or not w.p.occupation.strip():
            continue
        words = {fold(x) for x in re.split(r"[,;/ ]+", w.p.occupation) if len(fold(x)) >= 4}
        for k in fam.children(w.id):
            c = people[k]
            cw = {fold(x) for x in re.split(r"[,;/ ]+", c.p.occupation) if len(fold(x)) >= 4}
            if words & cw:
                add(c, "kasb", "Avloddan-avlodga o'tgan kasb", [
                    f"{w.name}ning kasbi — {w.p.occupation.strip().lower()}. Bu yo'lni {c.name} ham davom ettirgan."])
                found += 1
                break
    return out


# The one fact the free part shows, to make the family want the rest.
TEASER_ORDER = ["yetim", "ism", "hijriy", "sana", "umr", "familiya", "qishloq", "katta_oila", "nevara", "kasb"]

MONTHS = ["yanvar", "fevral", "mart", "aprel", "may", "iyun", "iyul", "avgust", "sentabr", "oktabr", "noyabr",
          "dekabr"]


# ---------------------------------------------------------- the chapter --

def P(text):
    return {"t": "p", "text": text}


def H(text):
    return {"t": "h", "text": text}


# What the generations went through, for the prologue's last line.
LIVED = {
    "rossiya-bosqini": "bosqin yillari", "mardikorlik-1916": "mardikorlik farmoni", "inqilob-1917": "ocharchilik",
    "kolxozlashtirish": "kolxozlashtirish", "qatagon-1937": "qatag'on yillari", "fargona-kanali-1939": "kanal qurilishi",
    "ikkinchi-jahon": "urush", "toshkent-zilzila-1966": "zilzila", "afgon-1979": "Afg'on urushi",
    "mustaqillik-1991": "mustaqillik",
}

LIVED_ORDER = ["ikkinchi-jahon", "qatagon-1937", "inqilob-1917", "mustaqillik-1991", "kolxozlashtirish",
               "mardikorlik-1916", "rossiya-bosqini", "fargona-kanali-1939", "afgon-1979", "toshkent-zilzila-1966"]

SCENE = [
    (1865, ["Karvon yo'llari bo'yida qo'ng'iroq ovozi, bozor tongda ochilib kun botishi bilan tinardi.",
            "Tong saharda guzarlardan azon taralar, ariq bo'yida tut daraxtlari soya solib turardi."]),
    (1917, ["Ko'chalarda arava g'ildiragi g'ichirlar, guzar choyxonasida kattalar shahardan kelgan xabarlarni muhokama qilardi.",
            "Ariqlarda suv shildirar, bozorda endi temir yo'l olib kelgan mollar paydo bo'la boshlagan edi."]),
    (1941, ["Qishloqda yangi so'zlar — «kolxoz», «sovet», «savod» — eshitila boshlagan, ammo hayot hali "
            "tuproq va mehnat bilan o'lchanardi.",
            "Mahallada kim nima deyishini o'ylab gapirish kerak bo'lgan, notinch kunlar edi."]),
    (1960, ["Uylarda chiroq kam, nonga navbat ko'p, xonadonlarda frontdan xat kutilardi.",
            "Dalada ayollar va bolalar ishlar, kechqurunlari radio yangiliklarini butun mahalla tinglardi."]),
    (1991, ["Kuz kelsa butun qishloq paxtaga chiqar, kechqurunlari hovlida samovar qaynardi.",
            "Mahallada to'y-hashar birga qilinar, eshiklar kunduzi yopilmasdi."]),
    (9999, ["Mamlakat yangi bayroq ostida, yangi umidlar bilan yashay boshlagan edi."]),
]

AGE_OF = [
    (1865, ["Turkistonda hali xonliklar zamoni edi: hayot karvon yo'llari, bozorlar va mahalla tartibi bilan o'lchanardi."]),
    (1900, ["O'lka endigina Rossiya imperiyasi tarkibiga kirgan, eski va yangi zamon bir-biriga to'qnashayotgan yillar edi."]),
    (1917, ["Jadidlar yangi usuldagi maktablar ochayotgan, o'lka katta o'zgarishlar arafasida turgan yillar edi."]),
    (1941, ["Inqilob va yangi tuzum hayotni tubdan o'zgartirayotgan, notinch va qattiq yillar edi."]),
    (1960, ["Urush va undan keyingi og'ir tiklanish yillari edi."]),
    (1991, ["Sovet davrining osoyishta, ammo mehnat bilan o'tgan yillari edi."]),
    (9999, ["Mustaqil O'zbekistonning ilk yillari edi."]),
]


def prologue(fam, tid, lived_keys, people, levels):
    """The opening lines of the book: a time, a place, the first ancestor
    and what lay ahead of his children. Only what the tree and the checked
    blocks say; a guess is told as one."""
    f = fam.founder
    place = f.place
    where = place.name if place and place.level != "generic" else ""
    when = (f"Taxminan {decade(f.born)}-yillar" if f.guess else f"{f.born}-yil") if f.born else ""
    kicker = " · ".join(x for x in (when, where) if x)
    year = f.born or 1900
    age = next(lines for until, lines in AGE_OF if year < until)
    scene = next(lines for until, lines in SCENE if year < until)
    first = pick(scene, tid, "scene")       # the year and the place stand above it, in the kicker
    here = "Aynan shu yerda" if where else "Ana shunday zamonda"
    if f.born:
        born = (f"{here}, ehtimol, {f.full} dunyoga keldi." if (f.guess or (place and place.guess))
                else f"{here} {f.full} dunyoga keldi.")
    else:
        born = f"Shu zaminda oilaning eng qadimgi ma'lum ajdodi — {f.full} yashagan."
    # the four heaviest, told in the order they happened
    keep = sorted((k for k in lived_keys if k in LIVED), key=LIVED_ORDER.index)[:4]
    lived = [LIVED[k] for k in lived_keys if k in keep]
    ahead = [f"Hech kim bilmasdi: shu bir odamdan tarqalgan oila bir kun kelib {people} kishiga, "
             f"{levels} avlodga yetadi."]
    if lived:
        ahead.append(f"Uning farzandlari va nevaralari {join_and(lived)}ni boshdan kechiradi — "
                     "kimdir yo'qotadi, kimdir qaytadan quradi, kimdir yo'lni davom ettiradi.")
    return {"kicker": kicker, "text": [f"{first} {pick(age, tid, 'age')} {born}", " ".join(ahead),
                                       "Bu sahifalarda — ular qanday yashagani, nimalarni yo'qotib, nimalarni "
                                       "saqlab qolgani. Bu — sizning oilangizning hikoyasi."]}


def build(tree, answers=None, drafts=False, today=None, blocks=None, pictures=None):
    """The whole chapter as data; see the module docstring."""
    fam = Family(tree, answers, today)
    tid = tree.pk
    people = fam.people
    blocks = load_blocks(drafts) if blocks is None else blocks
    region = fam.region_key()
    events = sorted((b for b in blocks if b.kind == "voqea" and b.year_from and b.region in ("uz", region)),
                    key=lambda b: (b.year_from, b.key))
    levels = sorted({w.level for w in people.values()})
    years = [w.born for w in people.values() if w.born]
    first, last = min(years), max(years)
    span = max(fam.today.year - first, 1)

    family_name = family_title(fam)
    pics = rich.Pictures(rich.load_pictures() if pictures is None else pictures, region)
    home = fam.home()
    region_block = next((b for b in blocks if b.kind == "hudud" and b.region == region), None) or \
        next((b for b in blocks if b.kind == "hudud" and b.region == "uz"), None)

    where = home.name if home.level != "generic" else ""
    subtitle = (f"{(where + ' — ') if where else ''}{span_words(span)} va {len(levels)} avlod")
    sections = []

    # -- 0. introduction (free)
    gens_text = f"{len(levels)} avlod"
    facts_line, long_view = rich.opening(fam, people, levels, fam.today)
    intro = [P(" ".join(facts_line))]
    if long_view:
        intro.append(P("Ammo oilaning haqiqiy tarixi bundan ancha uzun. " + " ".join(long_view)))
    else:
        intro.append(P(f"Bu bob taxminan {span_words(span)}ni — {decade(first)}-yillardan bugungacha — qamrab "
                       f"oladi. Har bir avlod o'z zamoni bilan birga hikoya qilinadi."))
    if fam.no_years:
        intro.append(P("Shajarada hali birorta ham yil kiritilmagan, shuning uchun barcha yillar taxminiy. Yillarni "
                       "qo'shsangiz, bob ancha aniq bo'ladi."))
    facts = find_facts(fam, tid)
    teaser = next((f for kind in TEASER_ORDER for f in facts if f[1] == kind), None)
    if teaser:
        intro.append({"t": "fact", "title": teaser[2], "text": teaser[3]})
    men = sum(1 for w in people.values() if w.male)
    couples = fam.couples()
    stats = [[str(len(people)), "kishi"], [str(len(levels)), "avlod"], [f"~{span}", "yil"],
             [str(couples or "—"), "oila"]]
    sections.append({"key": "kirish", "title": f"{len(levels)} avlod, bir ildiz", "blocks": intro})

    # -- 1. the homeland
    blocks_out = []
    if region_block:
        level = home.level if home.level in (region_block.variants or {}) else "generic"
        opening = (region_block.variants or {}).get(level) or (region_block.variants or {}).get("region") or []
        if level == "generic" and home.level == "generic":
            opening = (region_block.variants or {}).get("generic") or opening
        if opening:
            blocks_out.append(P(fill(pick(opening, tid, region_block.key), {"joy": home.name})))
        blocks_out += [P(x.strip()) for x in region_block.text.split("\n\n") if x.strip()]
    elif home.level != "generic":
        blocks_out.append(P(f"Oilaning ildizi {home.name} bilan bog'liq."))
    if blocks_out:
        sections.append({"key": "ona-yurt", "title": "Ona yurt", "blocks": blocks_out,
                         "image": pics.cover(home=True),
                         "draft": bool(region_block and not region_block.is_verified)})

    # -- which events go with which generation
    gen_levels = [lv for lv in levels if lv >= fam.founder.level][:MAX_GENERATION_SECTIONS + 1]
    # A generation is the family's own people and the brides who came into it;
    # a son-in-law belongs to his own family's story.
    kuyov = {pid for pid, partner in fam.lin.married_to.items()
             if people[pid].male and not people[partner].male}
    members = {lv: sorted((w for w in people.values() if w.level == lv and w.id not in kuyov),
                          key=lambda w: (w.id not in fam.lin.number, w.id))
               for lv in gen_levels}
    line = fam.line_to_root()
    line_at = {people[x].level: people[x] for x in line if x in people}
    # The most important events are placed first, each with the generation
    # that lived it at the most telling age; a full section passes it on.
    load = defaultdict(list)
    for ev in sorted(events, key=lambda b: (-b.weight, b.year_from, b.key)):
        fits = []
        for lv in gen_levels:
            ages = [w.age(ev.year_from) for w in members[lv] if w.alive_in(ev.year_from)]
            ages = [a for a in ages if 7 <= a <= 70]
            if ages:
                fits.append((min(abs(a - 28) for a in ages), lv))
        for _, lv in sorted(fits):
            if len(load[lv]) < EVENTS_PER_SECTION:
                load[lv].append(ev)
                break
    lived_keys = [ev.key for ev in sorted((e for evs in load.values() for e in evs), key=lambda b: b.year_from)]
    opening = prologue(fam, tid, lived_keys, len(people), len(levels))
    facts_at = defaultdict(list)
    name_facts = []
    for lv, kind, title, text in facts:
        if teaser and (lv, kind, title, text) == teaser:
            continue
        if kind in ("ism", "sana", "hijriy", "ikki_ism", "familiya", "egizak"):
            name_facts.append((title, text))
            continue
        target = lv if lv in gen_levels else gen_levels[-1]
        facts_at[target].append((title, text))

    def event_blocks(lv):
        """The section's events in order of years, each told through one
        person of the generation: the direct line first, then the others in
        turn, so the section names more than one person."""
        out, told = [], Counter()
        for ev in sorted(load[lv], key=lambda b: (b.year_from, b.key)):
            alive = [w for w in members[lv] if w.alive_in(ev.year_from) and 7 <= w.age(ev.year_from) <= 75]
            if not alive:
                continue
            lead = line_at.get(lv)
            w = min(alive, key=lambda w: (told[w.id], 0 if w is lead else 1, abs(w.age(ev.year_from) - 30), w.id))
            told[w.id] += 1
            title = f"{ev.years_label} · {ev.title}"
            out.append(H(title))
            out.append(P(ev.text.strip()))
            pic = pics.for_event(ev)
            if pic:
                out.append(pic)
            sent = personal_line(ev, w, ev.year_from, tid)
            if sent:
                out.append({"t": "person", "text": sent})
            if ev.key == "ikkinchi-jahon" and fam.answers.get("urush") == "ha":
                out.append({"t": "person", "text": "Oilada urushda qatnashgan ajdod borligi eslanadi. Uning ismi, "
                            "qaysi yillarda frontda bo'lgani va qaytgan-qaytmagani shajaraga yozib qo'yilsa, bu "
                            "sahifa yanada to'liq bo'ladi."})
        return out

    # -- 2. the founder and his time
    f = fam.founder
    fb = []
    about = f"Shajaradagi eng qadimgi ajdod — {f.full}."
    if f.born:
        about += f" U {f.born_text()} {f.place.loc if f.place else 'ona yurtida'} tug'ilgan"
        about += (", ehtimol." if f.place and f.place.guess else ".")
    if f.p.occupation.strip():
        about += f" Kasbi — {f.p.occupation.strip().lower()}."
    elif fam.answers.get("kasb"):
        about += f" Oilada aytilishicha, ajdodlar {fam.answers['kasb'].strip().lower()} bilan shug'ullangan."
    if f.died:
        about += f" {f.died}-yilda vafot etgan."
    fb.append(P(about))
    guess = rich.year_guess(fam, f)
    if guess:
        fb.append(P(guess))
    if f.born:
        fb.append(P(f"U tug'ilgan {decade(f.born)}-yillarda o'lka hali boshqa zamonda yashardi: bugungi oilaning "
                    f"barcha shoxlari shu odamdan boshlanadi." if f.born < 1917 else
                    f"U {decade(f.born)}-yillarda tug'ilgan avlodga mansub."))
    f_meaning = rich.meaning(f.name)
    if f_meaning:
        fb.append(P(f"{f.name} ismi — {f_meaning}."))
    fb += event_blocks(f.level)
    for title, text in facts_at.get(f.level, []):
        fb.append({"t": "fact", "title": title, "text": text})
    f_title = (f"Nasl boshi: {rich.honorific(f, fam.today.year)} — {rich.era_title(f.born)}" if f.born else
               f"Nasl boshi: {f.full} va uning davri")
    young = (f.born + 5, f.born + 40) if f.born else (None, None)
    sections.append({"key": "nasl-boshi", "title": f_title, "blocks": fb,
                     "people": [f.id] + [x for x in fam.lin.spouses.get(f.id, []) if x in people],
                     "image": pics.cover(*young, blocks=load[f.level])})

    # -- 3…k. one section per generation
    used_eras = {rich.era_title(f.born)} if f.born else set()
    for n, lv in enumerate(gen_levels[1:], start=2):
        group = members[lv]
        if not group:
            continue
        born = [w.born for w in group if w.born]
        own = sum(1 for w in group if w.id in fam.lin.number)
        brides = len(group) - own
        gb = [P(f"Bu avlodda {len(group)} kishi bor"
                + (f" — {own} nafari oilada tug'ilgan, {brides} nafari kelin bo'lib kelgan" if own and brides else "")
                + "."
                + (f" Ular taxminan {decade(min(born))}–{decade(max(born))}-yillarda tug'ilgan." if born and
                   decade(min(born)) != decade(max(born)) else
                   f" Ular taxminan {decade(min(born))}-yillarda tug'ilgan." if born else ""))]
        lead = line_at.get(lv)
        if lead:
            guess = rich.year_guess(fam, lead)
            if guess:
                gb.append(P(guess))
        if lead and lead.p.occupation.strip():
            gb.append(P(f"{lead.name}ning kasbi — {lead.p.occupation.strip().lower()}."))
        if lead:
            kid_years = rich.childhood(lead)
            if kid_years:
                gb.append(P(f"{lead.name}ning bolaligi dunyo voqealari bilan:"))
                gb.append({"t": "list", "items": kid_years})
        gb += event_blocks(lv)
        for title, text in facts_at.get(lv, []):
            gb.append({"t": "fact", "title": title, "text": text})
        from .book import ordinal_generation
        # the era most of the generation was born in; two chapters with one
        # title read as a mistake, so a repeated one is left out
        mid = sorted(born)[len(born) // 2] if born else (lead.born if lead else None)
        era = rich.era_title(mid) if mid else ""
        if era in used_eras:
            era = ""
        used_eras.add(era)
        born_any = [w.born for w in group if w.born]
        young = (min(born_any) + 5, max(born_any) + 35) if born_any else (None, None)
        sections.append({"key": f"avlod-{n}", "people": [w.id for w in group],
                         "title": ordinal_generation(n) + (f": {era}" if era else ""), "blocks": gb,
                         "image": pics.cover(*young, blocks=load[lv])})

    # -- the founder's children: the branches
    kids = fam.children(f.id)
    if kids:
        desc_all = fam.descendants(f.id)
        bb = [P(f"{f.name} {len(kids)} nafar farzand ko'rgan. Bugun shajaradagi {len(people)} kishining "
                f"{len(desc_all)} nafari — uning bevosita avlodi.")]
        bb.append({"t": "list", "items": rich.branch_items(fam, people, f.id)})
        if len(kids) > 1:
            biggest = max(kids, key=lambda k: (len(fam.descendants(k)), -k))
            if fam.descendants(biggest):
                bb.append(P(f"Eng katta shox — {people[biggest].name}dan tarqalgan: "
                            f"{len(fam.descendants(biggest))} kishi."))
        sections.append({"key": "shoxlar", "title": f"{f.name}ning {len(kids)} farzandi", "blocks": bb})

    # -- the world at the same time
    world = rich.world_table(fam, people, fam.today)
    if len(world) >= 4:
        sections.append({"key": "dunyoda", "title": "O'sha paytda dunyoda...", "blocks": [
            P(f"Oilaning hayoti dunyo voqealari bilan yonma-yon kechdi. Yillar shajaradagi ma'lumotlardan "
              f"hisoblangan; «taxminan» deb yozilganlari — taxminiy."),
            {"t": "table", "head": ["Yil", "Dunyoda", f"{family_name} oilasida"], "rows": world}]})

    # -- the state, the rulers and the city: then and now
    from . import avlod_zamon
    zamon = avlod_zamon.section(fam, gen_levels, line_at, members, region, fam.today)
    if zamon:
        zamon["image"] = pics.cover(first, first + 40)
        sections.append(zamon)

    # -- everyday life of each era
    life = rich.daily_life(fam, people, fam.today)
    if life:
        lb = []
        for title, text in life:
            lb.append({"t": "fact", "title": title, "text": text})
        sections.append({"key": "kundalik", "title": "Har davrning kundalik hayoti", "blocks": lb,
                         "image": pics.cover(first, fam.today.year)})

    # -- names and dates
    name_facts += rich.meanings([people[x] for x in line if x in people and x != f.id], fam.today)
    name_facts += rich.repeated_names(fam, people)
    if name_facts:
        nb = [P("Ismlar va tug'ilgan kunlarda oilaning o'ziga xos izlari bor. Quyidagilar shajaradagi "
                "ma'lumotlardan hisoblab topildi.")]
        for title, text in name_facts[:10]:
            nb.append({"t": "fact", "title": title, "text": text})
        sections.append({"key": "ismlar", "title": "Ismlar va sanalar sirlari", "blocks": nb})

    # -- the family today
    rows = []
    for n, lv in enumerate(levels, start=1):
        group = [w for w in people.values() if w.level == lv]
        born = [w.born for w in group if w.born and not w.guess]
        guessed = [w.born for w in group if w.born and w.guess and not w.estimated]
        rows.append([f"{n}-avlod", str(len(group)),
                     f"{min(born)}–{max(born)}" if len(born) > 1 and min(born) != max(born) else
                     str(born[0]) if born else f"~{min(guessed)}" if guessed else "—"])
    tb = [{"t": "table", "head": ["Ko'rsatkich", "Qiymat"], "rows": rich.figures(fam, people, levels, fam.today)},
          {"t": "table", "head": ["Avlod", "Kishilar", "Tug'ilgan yillari"], "rows": rows}]
    trades = Counter(w.p.occupation.strip().lower() for w in people.values() if w.p.occupation.strip())
    if trades:
        tb.append(P(f"Oilada {len(trades)} xil kasb egalari bor: {join_and([t for t, _ in trades.most_common(5)])}."))
    seen = rich.lived_through(fam, people)
    if seen:
        tb.append(P(f"{family_name} oilasi {span_words(span)} ichida {seen}. Ammo bir narsa o'zgarmadi: "
                    f"mehnat, ona yurt va oila rishtasi."))
    sections.append({"key": "bugun", "title": "Bugungi oila", "blocks": tb})

    # -- a letter to the children
    letter = pick(LETTERS, tid, "maktub")
    sections.append({"key": "maktub", "title": "Kelajak avlodlarga maktub", "blocks": [
        P(fill(x, {"oila": family_name, "nasl_boshi": f.full, "avlod": len(levels), "yil": fam.today.year}))
        for x in letter]})

    # -- what is missing: questions to ask the elders
    qs = questions(fam)
    if qs:
        sections.append({"key": "savollar", "title": "Oila xotirasini to'ldiring", "blocks": [
            P("Bu savollarga javobni oilaning keksalari bilishi mumkin. Javoblarni shajaraga qo'shsangiz, "
              "keyingi safar bob yanada to'liq bo'ladi."),
            {"t": "list", "items": qs}]})

    return ensure_ids({
        "version": VERSION,
        "title": f"{family_name} — {len(levels)} avlod, bir ildiz",
        "subtitle": subtitle,
        "prologue": opening,
        "family": family_name,
        "tagline": f"{len(levels)} avlod, bir ildiz",
        "stats": stats,
        "sections": sections,
        "note": NOTE,
        "people": len(people),
        "built": fam.today.isoformat(),
        "drafts": any(not b.is_verified for b in blocks),
    })


LETTERS = [
    [
        "Aziz farzandlarimiz va nevaralarimiz!",
        "Siz bu satrlarni o'qiyotganingizda, ehtimol, dunyo biz bilgandan butunlay boshqacha bo'ladi. Ammo bir narsa "
        "o'zgarmaydi: siz {oila} oilasining davomisiz. Sizdan oldin {avlod} avlod yashab o'tdi — ular ochlikni ham, "
        "urushni ham, katta o'zgarishlarni ham ko'rdi, lekin oilani asradi.",
        "Ularning ismlarini unutmang. Nasl boshimiz {nasl_boshi}dan boshlangan bu yo'l endi sizning qo'lingizda. "
        "Shajarani davom ettiring: o'z farzandlaringizni, ularning hikoyalarini qo'shing.",
        "{yil}-yil. Oilangiz.",
    ],
    [
        "Bu maktub kelajakda shu kitobni ochadigan farzandlarimizga.",
        "Biz — {oila} — {avlod} avlodning xotirasini bir joyga yig'dik. Har bir ism ortida bir hayot, bir mehnat, "
        "bir sabr bor. Ular bizga nafaqat ism-familiya, balki halollik va mehnatsevarlikni ham meros qilib qoldirdi.",
        "Sizdan iltimos: bobolaringizni eslang, qarindoshlaringizni yo'qlang va shajarani to'xtatmang. "
        "{nasl_boshi} boshlagan bu ildiz siz bilan davom etadi.",
        "{yil}-yil.",
    ],
    [
        "Hurmatli kelajak avlod!",
        "Qachondir siz ham «bobom kim bo'lgan, qayerdan kelganmiz?» deb so'raysiz. Bu kitob — o'sha savolga javob. "
        "Unda {nasl_boshi}dan boshlab {avlod} avlodning ismlari, yillari va zamonlari yozilgan.",
        "Biz bilganimizni yozib qoldirdik. Endi navbat sizda: o'zingiz bilganlarni qo'shing, eskilardan so'rab "
        "qoling. Chunki xotira yozib qo'yilsagina avloddan-avlodga o'tadi.",
        "{oila} oilasi, {yil}-yil.",
    ],
]


def questions(fam, limit=10):
    """Questions made from the empty fields, oldest people first."""
    out = []
    order = sorted(fam.people.values(), key=lambda w: (w.level, w.id))
    f = fam.founder
    if not fam.parents(f.id):
        out.append(f"{f.full}ning ota-onasi kim bo'lgan? Ularning ismlarini kimdir eslaydimi?")
    for w in order:
        if len(out) >= limit:
            break
        if w.estimated:
            out.append(f"{w.full} qachon tug'ilgan? Hech bo'lmasa taxminiy yilini bilasizmi?")
        elif not own_place(w.p) and w.level <= f.level + 2:
            out.append(f"{w.full} qayerda tug'ilgan — qaysi qishloq yoki mahallada?")
        elif not w.p.occupation.strip() and w.born and w.born < 1970:
            out.append(f"{w.full} qanday kasb bilan shug'ullangan?")
        elif w.born and w.born < 1950 and not w.p.bio.strip() and w.level <= f.level + 1:
            out.append(f"{w.full} haqida qanday xotira bor? Uning bir odati yoki aytgan gapi esingizdami?")
    return out[:limit]


# ------------------------------------------------- the family's edits --

EDITABLE = ("p", "h", "person", "fact", "list")


def ensure_ids(content):
    """Give every block a «bid»: made from its section and its text as the
    template wrote it, so a correction finds the same block after the
    chapter is written again (the AI pass keeps the bid it was given)."""
    import hashlib
    for s in content.get("sections", []):
        seen = Counter()
        for b in s.get("blocks", []):
            if b.get("bid"):
                continue
            raw = json.dumps([s.get("key"), b.get("t"), b.get("title"), b.get("text"), b.get("items"),
                              b.get("id"), b.get("head")], ensure_ascii=False)
            bid = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]
            seen[bid] += 1
            b["bid"] = bid if seen[bid] == 1 else f"{bid}-{seen[bid]}"
    return content


def clean_edit(block, value):
    """The new value for one block as the page sent it; None if unusable."""
    def text(x, limit=4000):
        x = re.sub(r"[ 	]+", " ", str(x or "")).strip()
        return x[:limit]
    t = block.get("t")
    if t in ("p", "h", "person"):
        v = text(value)
        return v or None
    if t == "fact" and isinstance(value, dict):
        title, body = text(value.get("title"), 200), text(value.get("text"))
        return {"title": title, "text": body} if body else None
    if t == "list" and isinstance(value, list):
        items = [text(x, 600) for x in value if text(x, 600)]
        return items[:60] or None
    return None


def apply_edits(content, edits):
    """The chapter with the family's corrections: changed texts, removed
    blocks and renamed sections. Blocks they changed are marked «edited»
    and are never sent to the AI."""
    edits = edits or {}
    if not edits:
        return content
    for s in content.get("sections", []):
        title = edits.get("title:" + s.get("key", ""))
        if isinstance(title, str) and title.strip():
            s["title"] = title.strip()[:200]
        kept = []
        for b in s.get("blocks", []):
            if b.get("bid") not in edits:
                kept.append(b)
                continue
            value = edits[b["bid"]]
            if value is None:
                continue                    # removed by the family
            t = b.get("t")
            if t == "fact" and isinstance(value, dict):
                b["title"], b["text"] = value.get("title", b.get("title")), value.get("text", b.get("text"))
            elif t == "list" and isinstance(value, list):
                b["items"] = value
            elif isinstance(value, str):
                b["text"] = value
            b["edited"] = True
            kept.append(b)
        s["blocks"] = kept
    return content


# ----------------------------------------------------------- free part --

def preview(content):
    """The free part: the introduction whole, every other section as its
    title and first sentence; the rest is not sent to the page at all."""
    out = []
    for i, s in enumerate(content.get("sections", [])):
        if i == 0:
            out.append(dict(s, locked=False))
            continue
        first = next((b["text"] for b in s["blocks"] if b.get("t") in ("p", "person") and b.get("text")), "")
        heads = [b["text"] for b in s["blocks"] if b.get("t") == "h" and "·" in b.get("text", "")]
        facts = [b["title"] for b in s["blocks"] if b.get("t") == "fact"]
        table = next((b for b in s["blocks"] if b.get("t") == "table"), None)
        pics = sum(1 for b in s["blocks"] if b.get("t") == "img") + (1 if s.get("image") else 0)
        out.append({"key": s["key"], "title": s["title"], "locked": True, "image": s.get("image"),
                    "blocks": [P(first_sentence(first))] if first else [],
                    # a table shows its first rows: «1961 · Gagarin … · Do'stbek 8 yoshda»
                    "rows": dict(table, rows=table["rows"][:3]) if table and s["key"] == "dunyoda" else None,
                    "pics": pics, "peek": heads[:5] + facts[:2], "more": max(0, len(heads) - 5)})
    return out


def toc(content):
    return [s["title"] for s in content.get("sections", [])]
