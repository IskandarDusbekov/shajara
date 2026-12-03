"""«Yaqinlarni eslash»: the Telegram bot now and then reminds the user of a
relative from their tree and gives a warm ready text to send them.

* Off until the user says yes (/eslatma in the bot, or the bot's one-time
  offer if the admin switches it on).
* The bot never writes to relatives: the text comes to the user, who copies
  it and sends it themselves.
* Nobody is reminded of before the user confirms, once per relative, that
  the bot may («Ha, eslatib turing» / «Vafot etganlar» / «Kerak emas»):
  the tree alone can't tell a living person from one whose death year was
  never written in, and «send your grandfather a message» about someone who
  has died would hurt. A person with a death year is never offered at all.
* Relatives are worked out from the user's own card in their family trees:
  parents, grandparents, brothers and sisters, the parents' brothers and
  sisters and their children.

manage.py yaqinlar_eslatmasi runs every hour (cron) and sends what is due.
"""
import html
import logging
import random
import re
from datetime import date, datetime, timedelta

from django.contrib.auth import get_user_model
from django.db.models import Q
from django.utils import timezone

from . import config, telegram_bot
from .models import Family, Person, RelativeContact, ReminderLog, ReminderSettings, TelegramAccount
from .yaqinlar_matnlar import MEHR, SARLAVHA, TABRIK

logger = logging.getLogger(__name__)
User = get_user_model()

HOURS = [9, 13, 19, 21]
BIRTHDAY_HOUR = 9                       # the day's greeting comes in the morning
WEEKDAYS = {1: [4], 2: [1, 4], 3: [0, 2, 4]}   # Monday = 0; Friday (juma) always
DAY_NAMES = ["dushanba", "seshanba", "chorshanba", "payshanba", "juma", "shanba", "yakshanba"]
REMIND_GAP = timedelta(days=7)          # the same relative at most once a week
LATER_AFTER = timedelta(days=2)         # «Keyinroq» → may come again in two days
INVITE_BATCH = 300

# relation → (closeness, how the bot names them to the user, text group,
#             how the user addresses them, show the first name)
RELATIONS = {
    "ota":    (1, "otangiz", "ota-ona", "Otajon", False),
    "ona":    (1, "onangiz", "ota-ona", "Onajon", False),
    "bobo":   (2, "bobongiz", "bobo-buvi", "Bobojon", True),
    "buvi":   (2, "buvingiz", "bobo-buvi", "Buvijon", True),
    "aka":    (3, "akangiz", "aka-opa", "Akajon", True),
    "opa":    (3, "opangiz", "aka-opa", "Opajon", True),
    "uka":    (3, "ukangiz", "uka-singil", "Ukajon", True),
    "singil": (3, "singlingiz", "uka-singil", "Singiljon", True),
    "jigar":  (3, "jigaringiz", "jigar", "", True),          # brother or sister, age unknown
    "amaki":  (4, "amakingiz", "katta", "Amaki", True),
    "amma":   (4, "ammangiz", "katta", "Amma", True),
    "toga":   (4, "tog'angiz", "katta", "Tog'a", True),
    "xola":   (4, "xolangiz", "katta", "Xola", True),
    "amakivachcha": (5, "amakivachchangiz", "vachcha", "", True),
    "ammavachcha":  (5, "ammavachchangiz", "vachcha", "", True),
    "togavachcha":  (5, "tog'avachchangiz", "vachcha", "", True),
    "xolavachcha":  (5, "xolavachchangiz", "vachcha", "", True),
}


# ---------------------------------------------------------------- relatives --

def _year(person):
    if person.birth_date:
        return person.birth_date.year
    m = re.search(r"\d{4}", person.birth_year or "")
    return int(m.group()) if m else None


def _born_key(person):
    """Something to compare ages by: the full date, or 1 July of the year."""
    if person.birth_date:
        return person.birth_date
    y = _year(person)
    return date(y, 7, 1) if y else None


def _maybe_alive(person, today=None):
    """False when the tree says they have died (or would be over 100)."""
    if (person.death_year or "").strip():
        return False
    y = _year(person)
    return not (y and y < (today or timezone.localdate()).year - 100)


def _parents(person):
    fam = person.child_family
    return [p for p in ((fam.father, fam.mother) if fam else ()) if p]


def _children(person):
    fams = Family.objects.filter(Q(father=person) | Q(mother=person))
    return list(Person.objects.filter(child_family__in=fams).select_related("child_family"))


def _siblings(person):
    """Brothers and sisters, half ones too (any child of either parent)."""
    seen, out = {person.id}, []
    for parent in _parents(person):
        for child in _children(parent):
            if child.id not in seen:
                seen.add(child.id)
                out.append(child)
    if person.child_family_id:
        for child in person.child_family.children.select_related("child_family"):
            if child.id not in seen:
                seen.add(child.id)
                out.append(child)
    return out


def _sibling_relation(me, sib):
    mine, theirs = _born_key(me), _born_key(sib)
    male = sib.gender == "erkak"
    if not mine or not theirs or mine == theirs:
        return "jigar"
    if theirs < mine:
        return "aka" if male else "opa"
    return "uka" if male else "singil"


def relatives_of(me):
    """{person id: (person, relation)} for one person's close relatives."""
    me = Person.objects.select_related("child_family__father", "child_family__mother").get(pk=me.pk)
    found = {}

    def add(person, relation):
        if person.id != me.id and person.id not in found:
            found[person.id] = (person, relation)

    for parent in _parents(me):
        add(parent, "ota" if parent.gender == "erkak" else "ona")
    for sib in _siblings(me):
        add(sib, _sibling_relation(me, sib))
    for parent in _parents(me):
        parent = Person.objects.select_related("child_family__father", "child_family__mother").get(pk=parent.pk)
        fathers_side = parent.gender == "erkak"
        for grand in _parents(parent):
            add(grand, "bobo" if grand.gender == "erkak" else "buvi")
        for aunt in _siblings(parent):
            male = aunt.gender == "erkak"
            if fathers_side:
                rel, cousins = ("amaki", "amakivachcha") if male else ("amma", "ammavachcha")
            else:
                rel, cousins = ("toga", "togavachcha") if male else ("xola", "xolavachcha")
            add(aunt, rel)
            for cousin in _children(aunt):
                add(cousin, cousins)
    return found


def my_cards(user):
    """The user's own person in each family tree they own or were let into."""
    from .tree import my_person_id, trees_for_user
    out = []
    for tree in trees_for_user(user).filter(kind="oilaviy").select_related("root_person"):
        pid = my_person_id(user, tree)
        if pid and pid not in out:
            out.append(pid)
    return out


def find_relatives(user):
    """Close, possibly living relatives over all the user's family trees."""
    found = {}
    today = timezone.localdate()
    for pid in my_cards(user):
        for person_id, (person, relation) in relatives_of(Person(pk=pid)).items():
            if person_id not in found and _maybe_alive(person, today):
                found[person_id] = (person, relation)
    return found


def sync_contacts(user):
    """Bring the user's RelativeContact rows in line with their trees and
    return the ones that may be reminded about (or asked about)."""
    found = find_relatives(user)
    existing = {c.person_id: c for c in RelativeContact.objects.filter(user=user).select_related("person")}
    out = []
    for person_id, (person, relation) in found.items():
        contact = existing.get(person_id)
        if contact is None:
            contact = RelativeContact.objects.create(user=user, person=person, relation=relation)
        elif contact.relation != relation:
            contact.relation = relation
            contact.save(update_fields=["relation"])
        contact.person = person
        if contact.status in ("", "alive"):
            out.append(contact)
    return out


# --------------------------------------------------------------------- text --

def _esc(text):
    return html.escape(text or "", quote=False)


def who(contact):
    """«Rustam amakingiz», «otangiz»."""
    _, label, _, _, named = RELATIONS[contact.relation]
    name = contact.person.first_name.strip()
    return f"{name} {label}" if named and name else label


def _cap(text):
    return text[:1].upper() + text[1:]


def ready_text(contact, kind, index):
    _, _, group, address, _ = RELATIONS[contact.relation]
    texts = (TABRIK if kind == "birthday" else MEHR)[group]
    return texts[index % len(texts)].format(murojaat=address, ism=contact.person.first_name.strip())


def pick_index(contact, kind, avoid=None):
    """A text not used for this relative lately."""
    _, _, group, _, _ = RELATIONS[contact.relation]
    count = len((TABRIK if kind == "birthday" else MEHR)[group])
    recent = set(contact.logs.filter(kind=kind).exclude(text_index=None)
                 .values_list("text_index", flat=True)[:max(count - 1, 0)])
    if avoid is not None:
        recent.add(avoid)
    choices = [i for i in range(count) if i not in recent] or [i for i in range(count) if i != avoid] or [0]
    return random.choice(choices)


def _age(person, today):
    if not person.birth_date:
        return None
    return today.year - person.birth_date.year


def render(log):
    """(text, reply_markup) for a reminder message as it stands now."""
    contact = log.contact
    name = who(contact)
    if log.kind == "ask":
        text = (f"🌿 Shajarangizda <b>{_esc(name)}</b> bor.\n\n"
                "Vaqti-vaqti bilan u kishini eslatib, yuborish uchun iliq matn tayyorlab beraymi?")
        return text, {"inline_keyboard": [
            [{"text": "✅ Ha, eslatib turing", "callback_data": f"rm:alive:{log.pk}"}],
            [{"text": "🕊 Vafot etganlar", "callback_data": f"rm:dead:{log.pk}"},
             {"text": "🔕 Kerak emas", "callback_data": f"rm:mute:{log.pk}"}],
        ]}
    if log.kind == "birthday_eve":
        return (f"🎂 Ertaga <b>{_esc(name)}</b>ning tug'ilgan kuni.\n\n"
                f"Ertalab soat {BIRTHDAY_HOUR}:00 da tabrik matnini yuboraman."), None
    body = ready_text(contact, log.kind, log.text_index or 0)
    if log.kind == "birthday":
        age = _age(contact.person, timezone.localdate())
        age_note = f" ({age} yosh)" if age and age > 0 else ""
        head = f"🎂 Bugun <b>{_esc(name)}</b>ning tug'ilgan kuni{age_note}!\n\nTabrik matni:"
        done = "✅ Tabrikladim"
    else:
        tmpl = SARLAVHA[log.pk % len(SARLAVHA)]
        head = tmpl.format(who=_esc(name), Who=_esc(_cap(name))) + "\n\nYuborish uchun tayyor matn:"
        done = "✅ Yubordim"
    text = f"{head}\n<blockquote>{_esc(body)}</blockquote>\n<i>📋 Nusxalang va o'zingiz yuboring.</i>"
    if log.action == "sent":
        text += "\n\n✅ <b>Barakalla!</b> Yaqinlarni eslash savobli ish."
        if getattr(log, "homiylik_line", False):
            text += ("\n\n💚 Bu bot homiylar yordamida bepul ishlaydi. "
                     f"<a href=\"{telegram_bot._site()}/homiylik/\">Homiy bo'lish</a>")
        return text, {"inline_keyboard": [[{"text": "📋 Nusxalash", "copy_text": {"text": body[:256]}}]]}
    rows = [[{"text": "📋 Nusxalash", "copy_text": {"text": body[:256]}},
             {"text": "🔄 Boshqa matn", "callback_data": f"rm:another:{log.pk}"}]]
    if log.kind == "birthday":
        rows.append([{"text": done, "callback_data": f"rm:sent:{log.pk}"}])
    else:
        rows.append([{"text": done, "callback_data": f"rm:sent:{log.pk}"},
                     {"text": "⏭ Keyinroq", "callback_data": f"rm:later:{log.pk}"}])
        rows.append([{"text": "🔕 Bu kishini eslatmang", "callback_data": f"rm:mute:{log.pk}"}])
    return text, {"inline_keyboard": rows}


# ------------------------------------------------------------------ sending --

def _send(user, log):
    """Send the log's message to the user. Returns True if it went."""
    text, markup = render(log)
    tg = getattr(user, "telegram", None)
    if tg is None:
        return False
    params = {"reply_markup": markup} if markup else {}
    result, code, _, _ = telegram_bot.call_full(
        "sendMessage", chat_id=tg.telegram_id, text=text, parse_mode="HTML",
        disable_web_page_preview=True, **params)
    if result is not None:
        log.message_id = result.get("message_id") if isinstance(result, dict) else None
        log.save(update_fields=["message_id"])
        if tg.blocked_at:
            TelegramAccount.objects.filter(pk=tg.pk).update(blocked_at=None)
        return True
    if code == 403:
        TelegramAccount.objects.filter(pk=tg.pk).update(blocked_at=timezone.now())
        ReminderSettings.objects.filter(user=user).update(enabled=False)
    log.delete()
    return False


def _edit(chat_id, log):
    if not (chat_id and log.message_id):
        return
    text, markup = render(log)
    params = {"reply_markup": markup} if markup else {"reply_markup": {"inline_keyboard": []}}
    telegram_bot.call("editMessageText", chat_id=chat_id, message_id=log.message_id, text=text,
                      parse_mode="HTML", disable_web_page_preview=True, **params)


def next_contact(contacts, now, any_time=False):
    """Who to remind of next: never-thanked first, longest ago first, the
    closest relation first; nobody reminded of in the last week (unless
    any_time: the first one, sent the moment reminders are turned on)."""
    due = []
    for c in contacts:
        if not any_time and c.last_reminded_at and now - c.last_reminded_at < REMIND_GAP:
            continue
        due.append(c)
    if not due:
        return None
    epoch = timezone.make_aware(datetime(2000, 1, 1))
    due.sort(key=lambda c: (c.last_sent_at or epoch, c.status == "", RELATIONS[c.relation][0],
                            c.last_reminded_at or epoch, c.pk))
    return due[0]


def _note_ignored(settings_):
    """The last reminder got no press at all → count it; three in a row and
    the user hears from us less often."""
    last = (ReminderLog.objects.filter(user=settings_.user, kind__in=("ask", "checkin"))
            .order_by("-sent_at").first())
    if last is None or last.action:
        return
    settings_.ignored_streak += 1
    if settings_.ignored_streak >= 3 and settings_.per_week > 1:
        settings_.per_week -= 1
        settings_.ignored_streak = 0
    settings_.save(update_fields=["ignored_streak", "per_week"])


def send_checkin(user, now=None, force=False, manual=False):
    """One weekly reminder for this user. Returns the log, or None. manual:
    the user asked for it («Hozir yuborish»), so it says nothing about
    whether the last one was ignored."""
    now = now or timezone.now()
    contacts = sync_contacts(user)
    contact = next_contact(contacts, now, any_time=force)
    if contact is None:
        return None
    settings_ = ReminderSettings.objects.filter(user=user).first()
    if settings_ and not manual:
        _note_ignored(settings_)
    kind = "checkin" if contact.status == "alive" else "ask"
    log = ReminderLog.objects.create(user=user, contact=contact, kind=kind, sent_at=now,
                                     text_index=pick_index(contact, "checkin") if kind == "checkin" else None)
    if not _send(user, log):
        return None
    contact.last_reminded_at = now
    contact.save(update_fields=["last_reminded_at"])
    return log


def _birthday_on(person, day):
    b = person.birth_date
    if not b:
        return False
    if (b.month, b.day) == (day.month, day.day):
        return True
    # 29 February: in other years on the 28th.
    leap = day.year % 4 == 0 and (day.year % 100 != 0 or day.year % 400 == 0)
    return (b.month, b.day) == (2, 29) and not leap and (day.month, day.day) == (2, 28)


def send_birthdays(user, kind, today, now=None):
    """Birthday notes for confirmed relatives: «ertaga» the evening before
    (kind birthday_eve, for tomorrow) or the greeting in the morning."""
    day = today + timedelta(days=1) if kind == "birthday_eve" else today
    sent = 0
    for contact in sync_contacts(user):
        if contact.status != "alive" or not _birthday_on(contact.person, day):
            continue
        if ReminderLog.objects.filter(contact=contact, kind=kind, sent_at__date=today).exists():
            continue
        log = ReminderLog.objects.create(user=user, contact=contact, kind=kind, sent_at=now or timezone.now(),
                                         text_index=pick_index(contact, "birthday") if kind == "birthday" else None)
        if _send(user, log):
            sent += 1
    return sent


def _active_settings():
    return (ReminderSettings.objects.filter(enabled=True, user__is_active=True,
                                            user__telegram__isnull=False,
                                            user__telegram__blocked_at__isnull=True)
            .select_related("user__telegram"))


def run(now=None):
    """Everything due this hour. Safe to run more than once an hour."""
    now = now or timezone.now()
    local = timezone.localtime(now)
    today, hour = local.date(), local.hour
    done = {"checkin": 0, "birthday": 0, "birthday_eve": 0, "invite": 0}
    for s in _active_settings():
        user = s.user
        try:
            if s.birthdays_enabled and hour == BIRTHDAY_HOUR:
                done["birthday"] += send_birthdays(user, "birthday", today, now)
            if hour != s.send_hour:
                continue
            if s.birthdays_enabled:
                done["birthday_eve"] += send_birthdays(user, "birthday_eve", today, now)
            if today.weekday() in WEEKDAYS.get(s.per_week, WEEKDAYS[1]) and not ReminderLog.objects.filter(
                    user=user, kind__in=("ask", "checkin"), sent_at__date=today).exists():
                if send_checkin(user, now):
                    done["checkin"] += 1
        except Exception:
            logger.exception("Yaqinlar eslatmasi %s uchun yiqildi", user.pk)
    if config.get("yaqinlar_invite_on") and hour == 19:
        done["invite"] = send_invites()
    return done


# ------------------------------------------------------------------- invite --

def invite_text(user, count):
    name = _esc(user.first_name or user.username)
    return (f"🌿 <b>Assalomu alaykum, {name}!</b>\n\n"
            f"Shajarangizda <b>{count}</b> ta yaqin qarindoshingiz bor. Ba'zan ularni eslab, "
            "bir iliq so'z yuborish — silai rahm, katta savob.\n\n"
            "Haftasiga bir marta qarindoshlaringizdan birini eslatib, unga yuborish uchun "
            "<b>tayyor matn</b> berib turaymi?\n\n"
            "🔒 Matnni o'zingiz yuborasiz, bot hech kimga o'zi yozmaydi.")


INVITE_MARKUP = {"inline_keyboard": [
    [{"text": "▶️ Ha, sozlab yoqaman", "callback_data": "rs:s:1"}],
    [{"text": "⚡ Ha, juma kuni 19:00 da", "callback_data": "rs:on"}],
    [{"text": "❓ Qanday ishlaydi", "callback_data": "rs:help"}, {"text": "Yo'q, rahmat", "callback_data": "rs:no"}],
]}


def send_invites(limit=INVITE_BATCH):
    """The one-time offer to linked users who never answered it, have at
    least two relatives in their tree and haven't turned reminders on."""
    import time
    from .messaging import SEND_PAUSE, send_one
    asked = ReminderSettings.objects.filter(Q(invited_at__isnull=False) | Q(enabled=True)).values("user_id")
    users = (User.objects.filter(is_active=True, telegram__isnull=False, telegram__blocked_at__isnull=True)
             .exclude(pk__in=asked).select_related("telegram").order_by("pk"))
    sent = 0
    for user in users.iterator():
        if sent >= limit:
            break
        count = len(find_relatives(user))
        settings_, _ = ReminderSettings.objects.get_or_create(user=user)
        settings_.invited_at = timezone.now()
        settings_.save(update_fields=["invited_at"])
        if count < 2:
            continue
        status, _ = send_one(user.telegram.telegram_id, invite_text(user, count), {"reply_markup": INVITE_MARKUP})
        if status == "sent":
            sent += 1
        time.sleep(SEND_PAUSE)
    return sent


# ----------------------------------------------------------------- settings --

HOUR_ICONS = {9: "🌅", 13: "☀️", 19: "🌆", 21: "🌙"}
HOUR_WORDS = {9: "ertalab", 13: "tushlikda", 19: "kechqurun", 21: "kechasi"}
SHORT_DAYS = ["dush", "sesh", "chor", "pay", "juma", "shan", "yak"]
NOW_GAP = timedelta(seconds=60)         # «Hozir yuborish» at most once a minute


def _days(per_week, short=False):
    names = SHORT_DAYS if short else DAY_NAMES
    return ", ".join(names[d] for d in WEEKDAYS.get(per_week, WEEKDAYS[1]))


def _date_text(day):
    from .homiylik import MONTHS
    return f"{DAY_NAMES[day.weekday()]}, {day.day}-{MONTHS[day.month - 1]}"


def next_send(s, now=None):
    """When the next weekly reminder is due (local time), or None when off."""
    if not s.enabled:
        return None
    local = timezone.localtime(now or timezone.now())
    days = WEEKDAYS.get(s.per_week, WEEKDAYS[1])
    for ahead in range(8):
        day = local.date() + timedelta(days=ahead)
        if day.weekday() not in days:
            continue
        if ahead == 0 and (local.hour >= s.send_hour or ReminderLog.objects.filter(
                user=s.user, kind__in=("ask", "checkin"), sent_at__date=day).exists()):
            continue
        return day
    return None


HOW_IT_WORKS = (
    "1️⃣ Haftada 1–3 marta qarindoshlaringizdan birini eslataman\n"
    "2️⃣ Unga yuborish uchun <b>tayyor iliq matn</b> beraman\n"
    "3️⃣ Siz «📋 Nusxalash»ni bosib, o'zingiz yuborasiz\n"
    "🎂 Tug'ilgan kunlarni ham oldindan aytib turaman\n\n"
    "🔒 Bot hech kimga o'zi yozmaydi."
)


def _intro_text(count):
    return ("🌿 <b>Yaqinlarni eslash</b>\n\n"
            f"Shajarangizda <b>{count}</b> ta yaqin qarindosh bor. Ularni vaqti-vaqti bilan eslab, "
            "bir iliq so'z yuborish — silai rahm, katta savob.\n\n"
            "<b>Qanday ishlaydi?</b>\n" + HOW_IT_WORKS +
            "\n\nSozlash 3 qadam, 10 soniya 👇")


INTRO_MARKUP = {"inline_keyboard": [
    [{"text": "▶️ Sozlab yoqish", "callback_data": "rs:s:1"}],
    [{"text": "⚡ Tavsiya bilan yoqish (juma, 19:00)", "callback_data": "rs:on"}],
    [{"text": "Hozir emas", "callback_data": "rs:no"}],
]}


def _progress(step):
    return "●" * step + "○" * (3 - step) + f"  {step}/3-qadam"


def _step(s, step):
    """The setup wizard, one question per screen."""
    def mark(on, label):
        return f"✅ {label}" if on else label
    if step == 1:
        text = (f"🌿 <b>Yaqinlarni eslash</b>\n<code>{_progress(1)}</code>\n\n"
                "📅 <b>Haftasiga necha marta eslatay?</b>\n\n"
                "<i>Boshlash uchun 1 marta tavsiya qilamiz — juma kuni.</i>")
        rows = [[{"text": mark(s.per_week == n, f"{n} marta · {_days(n, short=True)}"),
                  "callback_data": f"rs:s:w:{n}"}] for n in (1, 2, 3)]
        rows.append([{"text": "⬅️ Orqaga", "callback_data": "rs:s:0"}])
    elif step == 2:
        text = (f"🌿 <b>Yaqinlarni eslash</b>\n<code>{_progress(2)}</code>\n\n"
                "🕖 <b>Qaysi vaqtda?</b>\n\n"
                "<i>Ko'pchilik kechqurun 19:00 ni tanlaydi: ish tugagan, qo'ng'iroq qilsa bo'ladi.</i>")
        rows = [[{"text": mark(s.send_hour == h, f"{HOUR_ICONS[h]} {h:02d}:00 {HOUR_WORDS[h]}"),
                  "callback_data": f"rs:s:h:{h}"} for h in HOURS[:2]],
                [{"text": mark(s.send_hour == h, f"{HOUR_ICONS[h]} {h:02d}:00 {HOUR_WORDS[h]}"),
                  "callback_data": f"rs:s:h:{h}"} for h in HOURS[2:]],
                [{"text": "⬅️ Orqaga", "callback_data": "rs:s:1"}]]
    else:
        text = (f"🌿 <b>Yaqinlarni eslash</b>\n<code>{_progress(3)}</code>\n\n"
                "🎂 <b>Tug'ilgan kunlarni ham eslataymi?</b>\n\n"
                f"Bir kun oldin kechqurun aytaman, o'sha kuni ertalab soat {BIRTHDAY_HOUR}:00 da "
                "tabrik matnini yuboraman.")
        rows = [[{"text": "🎂 Ha, eslating", "callback_data": "rs:s:bd:1"},
                 {"text": "Kerak emas", "callback_data": "rs:s:bd:0"}],
                [{"text": "⬅️ Orqaga", "callback_data": "rs:s:2"}]]
    return text, {"inline_keyboard": rows}


def _settings_text(s, count):
    if s.enabled:
        state = "✅ <b>Yoqilgan</b>"
        nxt = next_send(s)
        upcoming = f"\n⏭ Keyingisi: <b>{_date_text(nxt)}, {s.send_hour:02d}:00</b>" if nxt else ""
    else:
        state, upcoming = "⏸ <b>O'chiq</b>", ""
    return ("🌿 <b>Yaqinlarni eslash</b>\n"
            "━━━━━━━━━━━━━━━\n"
            f"Holati: {state}\n"
            f"📅 Haftasiga <b>{s.per_week} marta</b> · {_days(s.per_week)}\n"
            f"{HOUR_ICONS.get(s.send_hour, '🕖')} Soat <b>{s.send_hour:02d}:00</b> da\n"
            f"🎂 Tug'ilgan kunlar: <b>{'eslatiladi' if s.birthdays_enabled else 'eslatilmaydi'}</b>\n"
            f"👨‍👩‍👧 Shajarangizda <b>{count}</b> ta yaqin qarindosh"
            f"{upcoming}\n"
            "━━━━━━━━━━━━━━━\n"
            "<i>Pastdagi tugmalar bilan o'zgartiring.</i>")


def _settings_markup(s):
    def mark(on, label):
        return f"✅ {label}" if on else label
    birthdays = "yoqilgan" if s.birthdays_enabled else "o'chiq"
    return {"inline_keyboard": [
        [{"text": "⏸ O'chirish", "callback_data": "rs:off"} if s.enabled
         else {"text": "✅ Yoqish", "callback_data": "rs:on"},
         {"text": "📨 Hozir yuborish", "callback_data": "rs:now"}],
        [{"text": mark(s.per_week == n, f"{n}× haftada"), "callback_data": f"rs:w:{n}"} for n in (1, 2, 3)],
        [{"text": mark(s.send_hour == h, f"{HOUR_ICONS[h]} {h:02d}:00"), "callback_data": f"rs:h:{h}"}
         for h in HOURS],
        [{"text": f"🎂 Tug'ilgan kunlar: {birthdays}", "callback_data": "rs:bd"}],
        [{"text": "📅 Yaqin tug'ilgan kunlar", "callback_data": "rs:list"},
         {"text": "❓ Qanday ishlaydi", "callback_data": "rs:help"}],
    ]}


BACK_MARKUP = {"inline_keyboard": [[{"text": "⬅️ Sozlamalarga qaytish", "callback_data": "rs:menu"}]]}


def _help_text():
    return ("❓ <b>Yaqinlarni eslash qanday ishlaydi?</b>\n\n"
            "1️⃣ Qarindoshlaringizni shajaradagi <b>sizning kartangizdan</b> topaman: ota-ona, bobo-buvi, "
            "aka-uka, opa-singil, amaki, amma, tog'a, xola va ularning farzandlari.\n\n"
            "2️⃣ Har bir kishi haqida avval so'rayman: «eslatib turaymi?». Vafot etganlar haqida "
            "hech qachon eslatmayman.\n\n"
            "3️⃣ Siz tanlagan kunlari va soatda bittasini eslatib, tayyor iliq matn beraman.\n\n"
            "4️⃣ «📋 Nusxalash» → qarindoshingizga o'zingiz yuborasiz → «✅ Yubordim».\n\n"
            "⏭ <b>Keyinroq</b> — 2 kundan keyin yana eslataman.\n"
            "🔄 <b>Boshqa matn</b> — boshqa so'zlar bilan yozib beraman.\n"
            "🔕 <b>Bu kishini eslatmang</b> — u haqida boshqa yozmayman.\n"
            "📨 <b>Hozir yuborish</b> — navbatdagisini kutmasdan darhol beraman.\n\n"
            f"🎂 Tug'ilgan kun: bir kun oldin kechqurun aytaman, o'sha kuni soat {BIRTHDAY_HOUR}:00 da "
            "tabrik matni keladi.\n\n"
            "🔒 Bot hech kimga o'zi yozmaydi — matnni faqat siz yuborasiz.")


def _next_birthday(person, today):
    b = person.birth_date
    for year in (today.year, today.year + 1):
        try:
            day = b.replace(year=year)
        except ValueError:                       # 29 February in a common year
            day = date(year, 2, 28)
        if day >= today:
            return day
    return None


def _birthdays_text(user, days=60):
    today = timezone.localdate()
    rows = []
    for c in sync_contacts(user):
        if c.status != "alive" or not c.person.birth_date:
            continue
        day = _next_birthday(c.person, today)
        if day and (day - today).days <= days:
            age = day.year - c.person.birth_date.year
            rows.append((day, f"{_esc(_cap(who(c)))}" + (f" — {age} yosh" if age > 0 else "")))
    from .homiylik import MONTHS
    if not rows:
        return ("📅 <b>Yaqin tug'ilgan kunlar</b>\n\n"
                f"Keyingi {days} kunda tug'ilgan kun yo'q.\n\n"
                "<i>Ro'yxatda faqat «Ha, eslatib turing» degan va shajarada tug'ilgan sanasi "
                "yozilgan qarindoshlar ko'rinadi.</i>")
    rows.sort()
    lines = []
    for day, label in rows:
        left = (day - today).days
        when = "bugun 🎉" if left == 0 else "ertaga" if left == 1 else f"{left} kundan keyin"
        lines.append(f"🎂 <b>{day.day}-{MONTHS[day.month - 1]}</b> · {label} <i>({when})</i>")
    return f"📅 <b>Yaqin tug'ilgan kunlar</b> (keyingi {days} kun)\n\n" + "\n".join(lines)


def _no_relatives_text():
    site = telegram_bot._site()
    return ("🌿 <b>Yaqinlarni eslash</b>\n\n"
            "Shajarangizda hali yaqin qarindoshlaringiz topilmadi.\n\n"
            "Bot qarindoshlaringizni <b>sizning</b> kartangizdan hisoblaydi:\n"
            "• shajarada o'zingizni, ota-onangizni, aka-uka va opa-singillaringizni qo'shing;\n"
            "• boshqa odamning shajarasiga a'zo bo'lsangiz, «Shajarada siz kimsiz?» kartasidan "
            "o'zingizni belgilang.\n\n"
            f"👉 <a href=\"{site}/shajaralarim/\">Shajaralarimni ochish</a>")


def _account(sender_id):
    return TelegramAccount.objects.filter(telegram_id=sender_id).select_related("user").first()


def on_command(chat_id, sender):
    """/eslatma: the first time, what it is and a three-step setup; after
    that, the settings."""
    account = _account(sender.get("id"))
    if account is None:
        telegram_bot.send(chat_id, "🔗 Bu funksiya e-Shajara'dagi hisobingiz bilan ishlaydi.\n\n"
                                   "Avval saytda «Telegram orqali kirish» tugmasini bosib, hisobingizni ulang.",
                          reply_markup={"inline_keyboard": [[{"text": "🌐 Saytga kirish",
                                                              "url": f"{telegram_bot._site()}/kirish/"}]]})
        return
    count = len(sync_contacts(account.user))
    if not count:
        telegram_bot.send(chat_id, _no_relatives_text())
        return
    s, _ = ReminderSettings.objects.get_or_create(user=account.user)
    if s.enabled_at is None and not s.enabled:
        telegram_bot.send(chat_id, _intro_text(count), reply_markup=INTRO_MARKUP)
        return
    telegram_bot.send(chat_id, _settings_text(s, count), reply_markup=_settings_markup(s))


def _turn_on(s, chat_id):
    first = s.enabled_at is None
    s.enabled = True
    s.ignored_streak = 0
    if first:
        s.enabled_at = timezone.now()
    s.save()
    nxt = next_send(s)
    telegram_bot.send(chat_id, "✅ <b>Tayyor! Eslatmalar yoqildi.</b>\n\n"
                               f"📅 Har haftaning <b>{_days(s.per_week)}</b> kuni\n"
                               f"{HOUR_ICONS.get(s.send_hour, '🕖')} soat <b>{s.send_hour:02d}:00</b> da\n"
                               f"🎂 Tug'ilgan kunlar: {'eslatiladi' if s.birthdays_enabled else 'eslatilmaydi'}"
                               + (f"\n⏭ Keyingisi: <b>{_date_text(nxt)}</b>" if nxt else "")
                               + "\n\n⚙️ O'zgartirish: /eslatma")
    if first:
        telegram_bot.send(chat_id, "Kutib o'tirmaylik — mana, birinchisi 👇")
        send_checkin(s.user, force=True, manual=True)


def _edit_message(chat_id, message, text, markup):
    if chat_id and message.get("message_id"):
        extra = {"reply_markup": markup} if markup else {}
        telegram_bot.call("editMessageText", chat_id=chat_id, message_id=message["message_id"],
                          text=text, parse_mode="HTML", disable_web_page_preview=True, **extra)


def _answer(query, text=""):
    telegram_bot.call("answerCallbackQuery", callback_query_id=query.get("id"), **({"text": text} if text else {}))


def _send_now(query, chat_id, user):
    """«📨 Hozir yuborish»: the next reminder right away."""
    last = (ReminderLog.objects.filter(user=user, kind__in=("ask", "checkin"))
            .order_by("-sent_at").values_list("sent_at", flat=True).first())
    if last and timezone.now() - last < NOW_GAP:
        _answer(query, "Hozirgina yubordim — bir daqiqadan keyin yana bosing.")
        return
    _answer(query, "📨 Yuboryapman…")
    if send_checkin(user, force=True, manual=True) is None:
        telegram_bot.send(chat_id, "Hozircha eslatadigan qarindosh qolmadi: hammasi haqida "
                                   "«Kerak emas» yoki «Vafot etganlar» deyilgan.\n\n"
                                   "Shajaraga yangi qarindosh qo'shsangiz, ular ham shu yerda paydo bo'ladi.")


def _on_setup(query, chat_id, message, s, parts):
    """rs:s:… — the three-step setup."""
    if parts[1] == "0":
        _answer(query)
        _edit_message(chat_id, message, _intro_text(len(sync_contacts(s.user))), INTRO_MARKUP)
        return
    if parts[1] in ("1", "2", "3"):
        _answer(query)
        _edit_message(chat_id, message, *_step(s, int(parts[1])))
        return
    if parts[1] == "w" and len(parts) == 3 and parts[2] in ("1", "2", "3"):
        s.per_week = int(parts[2])
        s.save(update_fields=["per_week", "updated_at"])
        _answer(query)
        _edit_message(chat_id, message, *_step(s, 2))
        return
    if parts[1] == "h" and len(parts) == 3 and parts[2].isdigit() and int(parts[2]) in HOURS:
        s.send_hour = int(parts[2])
        s.save(update_fields=["send_hour", "updated_at"])
        _answer(query)
        _edit_message(chat_id, message, *_step(s, 3))
        return
    if parts[1] == "bd" and len(parts) == 3 and parts[2] in ("0", "1"):
        s.birthdays_enabled = parts[2] == "1"
        s.save(update_fields=["birthdays_enabled", "updated_at"])
        _answer(query, "✅ Tayyor!")
        _turn_on(s, chat_id)
        _refresh_settings(chat_id, message, s, s.user)
        return
    _answer(query)


def _on_settings(query, account, arg):
    message = query.get("message") or {}
    chat_id = message.get("chat", {}).get("id")
    s, _ = ReminderSettings.objects.get_or_create(user=account.user)
    note = ""
    parts = arg.split(":")
    if parts[0] == "no":
        _answer(query)
        _edit_message(chat_id, message, "Yaxshi 🙂 Keyinchalik xohlasangiz, /eslatma deb yozing.", None)
        return
    if parts[0] in ("s", "on", "now") and not sync_contacts(account.user):
        _answer(query)
        telegram_bot.send(chat_id, _no_relatives_text())
        return
    if parts[0] == "menu":
        _answer(query)
        count = len(sync_contacts(account.user))
        if not count:
            _edit_message(chat_id, message, _no_relatives_text(), None)
        elif s.enabled_at is None and not s.enabled:
            _edit_message(chat_id, message, _intro_text(count), INTRO_MARKUP)
        else:
            _edit_message(chat_id, message, _settings_text(s, count), _settings_markup(s))
        return
    if parts[0] == "s" and len(parts) >= 2:
        _on_setup(query, chat_id, message, s, parts)
        return
    if parts[0] == "now":
        _send_now(query, chat_id, account.user)
        return
    if parts[0] == "help":
        _answer(query)
        _edit_message(chat_id, message, _help_text(), BACK_MARKUP)
        return
    if parts[0] == "list":
        _answer(query)
        _edit_message(chat_id, message, _birthdays_text(account.user), BACK_MARKUP)
        return
    if parts[0] == "on" and not s.enabled:
        _answer(query, "✅ Yoqildi")
        _turn_on(s, chat_id)
        _refresh_settings(chat_id, message, s, account.user)
        return
    if parts[0] == "off":
        s.enabled = False
        s.save(update_fields=["enabled", "updated_at"])
        note = "⏸ O'chirildi"
    elif parts[0] == "w" and len(parts) == 2 and parts[1] in ("1", "2", "3"):
        s.per_week = int(parts[1])
        s.ignored_streak = 0
        s.save(update_fields=["per_week", "ignored_streak", "updated_at"])
        note = f"📅 Haftasiga {s.per_week} marta"
    elif parts[0] == "h" and len(parts) == 2 and parts[1].isdigit() and int(parts[1]) in HOURS:
        s.send_hour = int(parts[1])
        s.save(update_fields=["send_hour", "updated_at"])
        note = f"🕖 Soat {s.send_hour:02d}:00"
    elif parts[0] == "bd":
        s.birthdays_enabled = not s.birthdays_enabled
        s.save(update_fields=["birthdays_enabled", "updated_at"])
        note = "🎂 Yoqildi" if s.birthdays_enabled else "🎂 O'chirildi"
    _answer(query, note)
    _refresh_settings(chat_id, message, s, account.user)


def _refresh_settings(chat_id, message, s, user):
    count = len(sync_contacts(user))
    _edit_message(chat_id, message, _settings_text(s, count), _settings_markup(s))


# ------------------------------------------------------------------ buttons --

def on_callback(query):
    """A button under a reminder (rm:…) or the settings (rs:…)."""
    data = query.get("data") or ""
    sender = query.get("from") or {}
    account = _account(sender.get("id"))
    if account is None:
        telegram_bot.call("answerCallbackQuery", callback_query_id=query.get("id"),
                          text="Avval saytda hisobingizni Telegram'ga ulang.")
        return
    prefix, _, rest = data.partition(":")
    if prefix == "rs":
        _on_settings(query, account, rest)
        return
    action, _, pk = rest.partition(":")
    log = (ReminderLog.objects.filter(pk=pk if pk.isdigit() else 0, user=account.user)
           .select_related("contact__person").first())
    if log is None:
        telegram_bot.call("answerCallbackQuery", callback_query_id=query.get("id"), text="Bu eslatma eskirgan.")
        return
    chat_id = (query.get("message") or {}).get("chat", {}).get("id")
    contact, now = log.contact, timezone.now()
    note = ""
    ReminderSettings.objects.filter(user=account.user).update(ignored_streak=0)
    if action == "sent" and log.kind in ("checkin", "birthday"):
        log.action = "sent"
        contact.last_sent_at = now
        contact.save(update_fields=["last_sent_at"])
        note = "Barakalla! 💚"
        log.homiylik_line = _homiylik_line_due(account.user, now)
    elif action == "another" and log.kind in ("checkin", "birthday"):
        log.text_index = pick_index(contact, log.kind, avoid=log.text_index)
        log.action = log.action or "another"
    elif action == "later" and log.kind == "checkin":
        log.action = "later"
        # Eligible again after LATER_AFTER, not after the usual week.
        contact.last_reminded_at = now - REMIND_GAP + LATER_AFTER
        contact.save(update_fields=["last_reminded_at"])
        note = "Yaxshi, keyinroq yana eslataman."
    elif action == "mute":
        log.action = "muted"
        contact.status = "muted"
        contact.save(update_fields=["status"])
        _finish(chat_id, log, f"🔕 {_esc(_cap(who(contact)))} haqida boshqa eslatma kelmaydi. "
                              "Qaytadan yoqish uchun: /eslatma")
    elif action == "dead" and log.kind == "ask":
        log.action = "deceased"
        contact.status = "deceased"
        contact.save(update_fields=["status"])
        _finish(chat_id, log, "🕊 Alloh rahmatiga olgan bo'lsin. Bu kishi haqida eslatma kelmaydi.")
    elif action == "alive" and log.kind == "ask":
        contact.status = "alive"
        contact.save(update_fields=["status"])
        log.action = "alive"
        log.kind = "checkin"
        log.text_index = pick_index(contact, "checkin")
    else:
        telegram_bot.call("answerCallbackQuery", callback_query_id=query.get("id"))
        return
    log.acted_at = now
    log.save(update_fields=["action", "kind", "text_index", "acted_at"])
    telegram_bot.call("answerCallbackQuery", callback_query_id=query.get("id"), **({"text": note} if note else {}))
    if log.action not in ("muted", "deceased"):
        _edit(chat_id, log)


HOMIYLIK_LINE_EVERY = timedelta(days=30)


def _homiylik_line_due(user, now):
    """After «Yubordim» (a good moment), at most once a month, and only when
    homiylik.may_nudge allows it: not to this month's donors, not in the
    first week, not once the month's cost is covered."""
    from . import homiylik
    s = ReminderSettings.objects.filter(user=user).first()
    if s is None or (s.homiylik_noted_at and now - s.homiylik_noted_at < HOMIYLIK_LINE_EVERY):
        return False
    if not homiylik.may_nudge(user):
        return False
    s.homiylik_noted_at = now
    s.save(update_fields=["homiylik_noted_at"])
    return True


def _finish(chat_id, log, text):
    if chat_id and log.message_id:
        telegram_bot.call("editMessageText", chat_id=chat_id, message_id=log.message_id, text=text,
                          parse_mode="HTML", reply_markup={"inline_keyboard": []})
