"""Site settings the admin panel can change without touching the code
(Boshqaruv → Sozlamalar).

Every setting is declared once below with its type, default and limits.
The value lives in the database (ConfigValue); a missing or broken value
falls back to the default, so a fresh install works with no rows at all.
Each worker re-reads the table at most every RELOAD seconds, so a change in
the panel reaches every worker within that time.
"""
import threading
import time
from dataclasses import dataclass, field

import sys

# Tests change settings and roll back; they must never see a stale copy.
RELOAD = 0 if sys.argv[1:2] == ["test"] else 30


@dataclass
class Spec:
    key: str
    section: str
    label: str
    kind: str              # int | float | bool | text | choice
    default: object
    help: str = ""
    min: float = None
    max: float = None
    choices: list = field(default_factory=list)
    unit: str = ""
    required: bool = True  # text: may it be left empty?


SECTIONS = [
    ("signup", "Ro'yxatdan o'tish"),
    ("limits", "Cheklovlar"),
    ("matching", "Moslik qidiruvi"),
    ("bot", "Bot matnlari"),
    ("yaqinlar", "Yaqinlarni eslash"),
    ("homiylik", "Homiylik (donat)"),
    ("avlod", "Avlodlar tarixi"),
    ("tech", "Texnik"),
]

SPECS = [
    # --- sign-up
    Spec("signup_password_open", "signup", "Login va parol bilan ro'yxatdan o'tish ochiq", "bool", True,
         "O'chirilsa, yangi odamlar faqat Telegram orqali ro'yxatdan o'tadi (Telegram ulangan bo'lsa). "
         "Eski foydalanuvchilar parol bilan kiraveradi."),
    Spec("support_contact", "signup", "Yordam uchun aloqa", "text", "",
         "Parolini unutgan, Telegram'i ulanmagan odamlarga ko'rsatiladi: masalan «@admin_username» yoki telefon. "
         "Bo'sh qolsa — «admin bilan bog'laning» deb yoziladi.", required=False),
    # --- limits
    Spec("max_active_invites", "limits", "Bir shajarada faol taklif havolalari", "int", 20, min=1, max=200, unit="ta"),
    Spec("photo_max_mb", "limits", "Bitta surat hajmi", "int", 15, min=1, max=24, unit="MB",
         help="nginx 25 MB dan kattasini qabul qilmaydi."),
    Spec("photos_per_upload", "limits", "Bir yuklashda suratlar", "int", 10, min=1, max=30, unit="ta"),
    Spec("photos_per_person", "limits", "Bir shaxsga suratlar", "int", 20, min=1, max=200, unit="ta"),
    Spec("photos_per_day", "limits", "Bir hisob bir kunda yuklaydigan suratlar", "int", 60, min=1, max=1000, unit="ta"),
    Spec("map_image_max_mb", "limits", "Tarixiy xarita rasmi hajmi", "int", 20, min=1, max=24, unit="MB"),
    Spec("online_minutes", "limits", "«Onlayn» hisoblanadigan vaqt", "int", 5, min=1, max=60, unit="daqiqa",
         help="Oxirgi shuncha daqiqada saytda bo'lganlar onlayn deb ko'rsatiladi."),
    # --- matching
    Spec("match_min_score", "matching", "Saqlanadigan eng past moslik bali", "int", 45, min=20, max=95,
         help="Bundan past juftliklar shovqin deb tashlanadi. Pasaytirsangiz — nomzod ko'payadi, xato ham."),
    Spec("match_name_gate", "matching", "Ism o'xshashligi chegarasi", "float", 0.84, min=0.6, max=0.99,
         help="Jaro-Winkler o'xshashligi shundan past bo'lsa — boshqa-boshqa ism deb hisoblanadi."),
    Spec("match_year_window", "matching", "Yil farqi (to'liq ball kamayadigan oyna)", "int", 5, min=0, max=30, unit="yil"),
    Spec("match_year_reject", "matching", "Yil farqi shundan oshsa — boshqa odam", "int", 10, min=1, max=60, unit="yil"),
    Spec("unified_score", "matching", "Umumiy shajarada birlashtirish chegarasi", "choice", 70,
         choices=[(55, "55 — ko'proq birlashtiradi"), (70, "70 — o'rtacha"), (85, "85 — faqat aniqlari")]),
    # --- bot texts
    Spec("bot_welcome", "bot", "Botga /start yozganda (havolasiz)", "text",
         "Assalomu alaykum! Bu **e-Shajara** — oila shajarasini tuzish platformasi boti.\n\n"
         "Ro'yxatdan o'tish yoki kirish uchun saytdagi «Telegram orqali» tugmasini bosing.",
         "**so'z** — qalin. Ostiga sayt havolasi qo'shiladi."),
    Spec("bot_registered", "bot", "Ro'yxatdan o'tgach", "text",
         "✅ Tayyor! Endi brauzerga — e-Shajara sahifasiga qayting, u o'zi ochiladi."),
    Spec("bot_signup_closed", "bot", "Telegram orqali ro'yxat yopiq bo'lsa", "text",
         "Telegram orqali yangi ro'yxatdan o'tish hozircha yopiq. Keyinroq urinib ko'ring."),
    # --- «Yaqinlarni eslash» (shajara/yaqinlar.py)
    Spec("yaqinlar_invite_on", "yaqinlar", "Bot foydalanuvchilarga eslatmani taklif qilsin", "bool", False,
         "Yoqilsa, Telegram'i ulangan va shajarasida kamida 2 ta yaqin qarindoshi bor har bir odamga bot "
         "bir marta (soat 19:00 da, bir kunda ko'pi bilan 300 kishiga) «qarindoshlaringizni eslatib turaymi?» "
         "deb yozadi. O'chiq bo'lsa, faqat botga /eslatma yozganlar yoqadi."),
    # --- Homiylik (shajara/homiylik.py)
    Spec("donat_on", "homiylik", "Homiylik sahifasi ochiq", "bool", False,
         "O'chiq bo'lsa, homiylik sahifasi va progress chizig'ini faqat adminlar ko'radi. Avval 3–5 ta "
         "haqiqiy donatni admin paneldan kiriting, keyin yoqing: bo'sh chiziq odamlarni qaytaradi."),
    Spec("donat_goal", "homiylik", "Oylik server xarajati", "int", 250_000, min=10_000, max=100_000_000, unit="so'm"),
    Spec("donat_founder_min", "homiylik", "«Asoschi homiy» uchun eng kam jami summa", "int", 10_000,
         min=1_000, max=10_000_000, unit="so'm",
         help="Birinchi 50 homiy shu summaga yetganda raqam oladi (#1, #2…). Kamroq berganlar «Homiy» bo'ladi."),
    Spec("donat_card", "homiylik", "Karta raqami", "text", "",
         "Click ulanguncha shu kartaga o'tkaziladi. Bo'sh bo'lsa, donat formasi ishlamaydi.", required=False),
    Spec("donat_card_owner", "homiylik", "Karta egasi", "text", "",
         "Masalan: «Iskandar D. (YaTT)». To'lov sahifasida karta raqami ostida chiqadi.", required=False),
    # --- Avlodlar tarixi (shajara/avlod.py)
    Spec("avlod_open", "avlod", "«Avlodlar tarixi» hamma uchun ochiq", "bool", False,
         "O'chiq bo'lsa, uni faqat adminlar ko'radi va sinaydi. Kamida asosiy bloklar tekshirilgach yoqing."),
    Spec("avlod_drafts", "avlod", "Tekshirilmagan bloklar ham ishlatilsin", "bool", False,
         "O'chiq bo'lsa, oddiy foydalanuvchilar bobida faqat 2 manba bilan tekshirilgan tarixiy bloklar chiqadi. "
         "Adminlar sinash uchun hammasini ko'radi."),
    Spec("avlod_price", "avlod", "Narx", "int", 49_000, min=1_000, max=10_000_000, unit="so'm",
         help="Bitta shajara uchun (bitta odam uchun emas)."),
    Spec("avlod_launch_price", "avlod", "Ishga tushirish narxi", "int", 39_000, min=1_000, max=10_000_000, unit="so'm"),
    Spec("avlod_launch_seats", "avlod", "Ishga tushirish narxi nechta xaridorga", "int", 50, min=0, max=10_000,
         unit="ta", help="Shuncha to'lov tasdiqlangach, oddiy narx amal qiladi. 0 — chegirma yo'q."),
    Spec("avlod_rebuilds", "avlod", "Bepul yangilashlar soni", "int", 3, min=0, max=50, unit="marta",
         help="Bob ochilgach (bittalab yoki paketdan), oila shajaraga ma'lumot qo'shib bobni shuncha marta "
              "tekin qayta yozdira oladi. Adminlar uchun cheklov yo'q."),
    Spec("avlod_pack2_price", "avlod", "2 talik paket narxi", "int", 69_000, min=1_000, max=10_000_000, unit="so'm",
         help="Paket — shuncha shajarada «Avlodlar tarixi»ni ochish huquqi. Har bir ochilgan bob «Bepul yangilashlar soni»cha tekin yangilanadi."),
    Spec("avlod_pack3_price", "avlod", "3 talik paket narxi", "int", 99_000, min=1_000, max=10_000_000, unit="so'm"),
    Spec("avlod_pack5_price", "avlod", "5 talik paket narxi", "int", 149_000, min=1_000, max=10_000_000, unit="so'm"),
    Spec("avlod_card", "avlod", "Karta raqami", "text", "",
         "Bo'sh bo'lsa, homiylikdagi karta ishlatiladi.", required=False),
    Spec("avlod_card_owner", "avlod", "Karta egasi", "text", "", required=False),
    Spec("avlod_ai_on", "avlod", "AI bilan silliqlash (OpenAI)", "bool", False,
         "Yoqilsa, to'langan bob yozilgach shablon gaplar AI bilan silliqlanadi va avlodlar orasiga o'tish gaplari "
         "qo'shiladi. AIga ism, joy va aniq yillar yuborilmaydi — ular [P1], [L1], [Y1] belgilariga almashtiriladi; "
         "tarixiy matnlar umuman yuborilmaydi. Kalit serverdagi .env faylida: OPENAI_API_KEY."),
    Spec("avlod_ai_model", "avlod", "OpenAI modeli", "text", "gpt-4o-mini",
         "Arzon va tez model yetarli: bitta bob ~5–10 ming token."),
    Spec("avlod_ai_price_in", "avlod", "AI narxi: kiruvchi token", "float", 0.10, min=0, max=100, unit="$ / 1M token",
         help="Modelning OpenAI narxi (platform.openai.com/docs/models). Panelda AI xarajatini hisoblash uchun."),
    Spec("avlod_ai_price_out", "avlod", "AI narxi: chiquvchi token", "float", 0.50, min=0, max=500, unit="$ / 1M token"),
    Spec("avlod_usd_rate", "avlod", "Dollar kursi", "int", 12_700, min=1_000, max=100_000, unit="so'm",
         help="AI xarajatini so'mda ko'rsatish uchun."),
    # --- tech
    Spec("maintenance_on", "tech", "Texnik ishlar rejimi (sayt yopiq)", "bool", False,
         "Yoqilsa, saytni faqat adminlar ko'radi; qolganlarga quyidagi matn chiqadi. Bot va kirish sahifasi ishlaydi."),
    Spec("maintenance_text", "tech", "Texnik ishlar matni", "text",
         "Saytda texnik ishlar olib borilmoqda. Tez orada qaytamiz — ma'lumotlaringiz xavfsiz."),
    Spec("error_alerts_on", "tech", "Sayt xatolari haqida Telegram'ga xabar", "bool", False,
         "Server xatosi (500) bo'lsa, Telegram'i ulangan adminlarga bot xabar yuboradi (bir xil xato — 10 daqiqada bir marta)."),
]

BY_KEY = {s.key: s for s in SPECS}
_lock = threading.Lock()
_memo = {"at": 0.0, "values": {}}


def _load():
    from .models import ConfigValue
    try:
        return dict(ConfigValue.objects.values_list("key", "value"))
    except Exception:  # table not created yet (first migrate)
        return {}


def coerce(spec, raw):
    """A stored or submitted value → the right type within limits, or raise ValueError."""
    if spec.kind == "bool":
        if isinstance(raw, bool):
            return raw
        return str(raw).lower() in ("1", "true", "on", "yes")
    if spec.kind == "text":
        value = str(raw).strip()
        if not value and spec.required:
            raise ValueError("Bo'sh bo'lmasin.")
        return value[:2000]
    if spec.kind == "choice":
        value = int(raw)
        if value not in [c[0] for c in spec.choices]:
            raise ValueError("Ro'yxatdagi qiymatlardan birini tanlang.")
        return value
    value = float(str(raw).replace(",", ".")) if spec.kind == "float" else int(raw)
    if spec.min is not None and value < spec.min or spec.max is not None and value > spec.max:
        raise ValueError(f"{spec.min} dan {spec.max} gacha bo'lsin.")
    return value


def values():
    """{key: value} for every setting (defaults filled in)."""
    now = time.monotonic()
    if now - _memo["at"] > RELOAD:
        with _lock:
            if now - _memo["at"] > RELOAD:
                stored = _load()
                out = {}
                for spec in SPECS:
                    try:
                        out[spec.key] = coerce(spec, stored[spec.key]) if spec.key in stored else spec.default
                    except (ValueError, TypeError):
                        out[spec.key] = spec.default
                _memo["values"], _memo["at"] = out, now
    return _memo["values"]


def get(key):
    return values()[key]


def forget():
    _memo["at"] = 0.0


def save(changes):
    """{key: value} (already coerced) → database. A value equal to the
    default removes the row, so later default changes in code still apply."""
    from .models import ConfigValue
    for key, value in changes.items():
        if value == BY_KEY[key].default:
            ConfigValue.objects.filter(key=key).delete()
        else:
            ConfigValue.objects.update_or_create(key=key, defaults={"value": value})
    forget()


def stored_keys():
    from .models import ConfigValue
    return set(ConfigValue.objects.values_list("key", flat=True))


# Small helpers so callers read like the constants they replace.

def mb(key):
    return get(key) * 1024 * 1024


def online_window():
    from datetime import timedelta
    return timedelta(minutes=get("online_minutes"))
