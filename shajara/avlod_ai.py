"""«Avlodlar tarixi»: the optional AI pass (OpenAI).

The chapter is written by avlod.build() from templates and checked history
blocks. After payment, if the admin has switched it on, this pass smooths
the template sentences and adds a short bridge between generations. It
never writes history and never sees who the family is:

* names (people, the tree, the family) become [P1], [P2]…, places [L1]…,
  and exact years [Y1]…; only these tokens, ages and counts go out;
* the checked history texts, the homeland section, facts and lists are not
  sent at all;
* every answer is checked: the same tokens, no new numbers, no AI
  boilerplate, no wild change in length. A sentence that fails keeps its
  template text, and if the service is down the whole chapter does.

The key lives in the environment (OPENAI_API_KEY in .env), not in the
database. Model and the on/off switch are in Sozlamalar → Avlodlar tarixi.
"""

import json
import logging
import os
import re
import urllib.error
import urllib.request

from django.utils import timezone

from . import avlod, config

log = logging.getLogger(__name__)

API_URL = "https://api.openai.com/v1/chat/completions"
TIMEOUT = 60
# sections whose template sentences may be reworded
POLISH = ("kirish", "nasl-boshi", "shoxlar", "bugun", "maktub")
TOKEN = re.compile(r"\[(?:P|L|Y)\d+\]")
NUMBER = re.compile(r"\d+")
LETTER = r"A-Za-zÀ-ÿʻʼ‘’'ЁёА-яҚқҒғЎўҲҳ"

SYSTEM = """Sen o'zbek tilida oilaviy tarix kitobining muharririsan. Senga kitobning shablon bilan yozilgan
gaplari yuboriladi. Vazifang — ularni tabiiy, iliq va ravon adabiy o'zbek tilida (lotin yozuvida) qayta yozish.

Qat'iy qoidalar:
1. [P1], [L2], [Y3] kabi belgilar — kishi ismlari, joylar va yillar. Ularni aynan o'zgartirmasdan saqla,
   har birini ko'chir, yangisini qo'shma. Belgidan keyingi qo'shimchani (-ning, -ga, -da, -dan) saqlasang bo'ladi.
2. Hech qanday yangi fakt qo'shma: yangi ism, joy, yil, raqam, kasb, voqea, his-tuyg'u yoki taxmin yo'q.
   Raqamlarni o'zgartirma. «taxminan», «ehtimol» so'zlari bo'lsa, ularni saqla.
3. Nasab, din, ism ma'nosi haqida hech narsa yozma.
4. Har bir gapni o'zi turgan joyda qoldir: ma'nosi bir xil, uzunligi taxminan bir xil bo'lsin.
5. Bir xil qolipdagi gaplar ketma-ket kelsa («... N yoshda edi»), ularni turlicha ifodala.

Ko'prik (bridge) — avlodlar orasidagi bitta qisqa o'tish gapi. Unda faqat berilgan belgilar va berilgan
o'n yilliklar ishlatiladi; raqam va fakt qo'shilmaydi.

Javob faqat JSON: {"items": {"<id>": "<matn>", ...}, "bridges": {"<id>": "<gap>", ...}}"""


def api_key():
    return os.environ.get("OPENAI_API_KEY", "").strip()


def ready():
    """On in settings and a key in the environment."""
    return bool(config.get("avlod_ai_on")) and bool(api_key())


def status():
    """A line for the admin pages."""
    if not api_key():
        return "AI ulanmagan: serverdagi .env faylida OPENAI_API_KEY yo'q."
    if not config.get("avlod_ai_on"):
        return "AI kaliti bor, lekin sozlamalarda o'chiq."
    return f"AI ulangan: {config.get('avlod_ai_model')}."


def cost_usd(prompt_tokens, completion_tokens):
    """What a call cost, by the prices set in the panel ($ per 1M tokens)."""
    return (prompt_tokens * config.get("avlod_ai_price_in") + completion_tokens * config.get("avlod_ai_price_out")) / 1e6


def log_call(rec, content):
    """Keep one row per AI call for the panel's cost figures."""
    from decimal import Decimal
    from .models import AvlodAiLog
    info = content.get("ai") or {}
    if not info:
        return None
    pt, ct = int(info.get("prompt_tokens") or 0), int(info.get("completion_tokens") or 0)
    if not pt and not ct and info.get("tokens"):
        pt = int(info["tokens"])                 # only the total was reported
    return AvlodAiLog.objects.create(rec=rec, model=str(info.get("model", ""))[:80], prompt_tokens=pt,
                                     completion_tokens=ct, cost_usd=Decimal(str(round(cost_usd(pt, ct), 6))),
                                     ok=bool(info.get("ok")), error=str(info.get("error", ""))[:200])


# ------------------------------------------------------------- masking --

class Mask:
    """Real names, places and years ↔ tokens, for one tree."""

    def __init__(self, fam, extra_names=(), extra_places=()):
        self.real = {}            # token -> real text
        self._find = []           # (real, token), longest first
        names, places = set(), set()
        for w in fam.people.values():
            p = w.p
            for part in (w.full, w.name, getattr(p, "last_name", ""), getattr(p, "patronymic", "")):
                if part and len(part.strip()) > 1 and part.strip() != "Noma'lum":
                    names.add(part.strip())
            for pl in (w.place, avlod.own_place(p)):
                if pl and pl.level != "generic":
                    places.add(pl.name)
        names |= {x.strip() for x in extra_names if x and x.strip()}
        places |= {x.strip() for x in extra_places if x and x.strip()}
        places -= names
        for prefix, group in (("P", names), ("L", places)):
            for n, value in enumerate(sorted(group, key=lambda x: (-len(x), x)), start=1):
                token = f"[{prefix}{n}]"
                self.real[token] = value
                self._find.append((value, token))
        self._find.sort(key=lambda x: -len(x[0]))
        self._years = {}

    def hide(self, text):
        for value, token in self._find:
            text = re.sub(rf"(?<![{LETTER}]){re.escape(value)}", token, text)

        def year(m):
            y = m.group(0)
            if y not in self._years:
                token = f"[Y{len(self._years) + 1}]"
                self._years[y] = token
                self.real[token] = y
            return self._years[y]
        return re.sub(r"(?<!\d)(1[6-9]\d\d|20\d\d)(?!\d)", year, text)

    def show(self, text):
        def put(m):
            token, suffix = m.group(1), m.group(2) or ""
            value = self.real.get(token)
            if value is None:
                return m.group(0)
            if suffix.lower() in ("ga", "ka", "qa"):
                return avlod.add_suffix(value, "ga")
            return value + suffix
        return re.sub(r"(\[(?:P|L|Y)\d+\])(ga|ka|qa)?", put, text)


# ------------------------------------------------------------ checking --

def acceptable(before, after):
    """The answer keeps every token and number, adds none, and reads like
    the same sentence."""
    if not isinstance(after, str) or not after.strip():
        return False
    after = after.strip()
    if sorted(TOKEN.findall(before)) != sorted(TOKEN.findall(after)):
        return False
    nums = lambda s: sorted(NUMBER.findall(TOKEN.sub("", s)))  # noqa: E731
    if nums(before) != nums(after):
        return False
    if re.search(r"\[[A-Z]+\d*\]", TOKEN.sub("", after)):     # a made-up token
        return False
    if avlod.ai_leak(after):
        return False
    if not (0.5 * len(before) - 20 <= len(after) <= 1.8 * len(before) + 40):
        return False
    for word in ("taxminan", "ehtimol"):
        if word in before.lower() and word not in after.lower():
            return False
    return True


def bridge_ok(context, text):
    if not isinstance(text, str) or not text.strip() or len(text) > 260:
        return False
    if not set(TOKEN.findall(text)) <= set(TOKEN.findall(context)):
        return False
    if not set(NUMBER.findall(TOKEN.sub("", text))) <= set(NUMBER.findall(TOKEN.sub("", context))):
        return False
    return not avlod.ai_leak(text)


# ------------------------------------------------------------- the pass --

def _items(content, mask):
    """{id: masked text} of the sentences that may be reworded."""
    items = {}
    for si, s in enumerate(content["sections"]):
        key = s["key"]
        if not (key in POLISH or key.startswith("avlod-")):
            continue
        after_heading = False
        for bi, b in enumerate(s["blocks"]):
            t = b.get("t")
            if t == "h":
                after_heading = True
                continue
            if t == "p" and after_heading:          # a checked history text: never sent
                after_heading = False
                continue
            after_heading = False
            if b.get("edited"):                    # the family's own words: never sent
                continue
            if t in ("p", "person") and b.get("text"):
                items[f"{si}.{bi}"] = mask.hide(b["text"])
    return items


def _bridges(content, mask):
    """{section index: masked context} for each generation after the first."""
    out = {}
    secs = content["sections"]
    gens = [i for i, s in enumerate(secs) if s["key"] == "nasl-boshi" or s["key"].startswith("avlod-")]
    for prev, cur in zip(gens, gens[1:]):
        events = [b["text"] for b in secs[cur]["blocks"] if b.get("t") == "h"]
        ctx = (f"Oldingi bo'lim: {secs[prev]['title']}. Keyingi bo'lim: {secs[cur]['title']}. "
               f"Keyingi bo'limdagi voqealar: {'; '.join(events) or 'yoq'}.")
        out[str(cur)] = mask.hide(ctx)
    return out


def _params(model):
    """Older chat models take a temperature; the newer reasoning ones
    (gpt-5…, gpt-6-luna…) refuse it and take a reasoning effort instead."""
    if model.startswith(("gpt-4", "gpt-3")):
        return {"temperature": 0.6}
    return {"reasoning_effort": "low"}


def _post(body):
    req = urllib.request.Request(API_URL, data=json.dumps(body).encode("utf-8"), headers={
        "Content-Type": "application/json", "Authorization": f"Bearer {api_key()}"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _ask(payload):
    model = config.get("avlod_ai_model")
    body = {
        "model": model,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "system", "content": SYSTEM},
                     {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
    }
    try:
        data = _post(dict(body, **_params(model)))
    except urllib.error.HTTPError as exc:
        if exc.code != 400:
            raise
        data = _post(body)          # a parameter the model does not take: once more without it
    usage = data.get("usage") or {}
    return json.loads(data["choices"][0]["message"]["content"]), usage


def polish(content, tree, answers=None, ask=None):
    """Return the chapter with the AI's wording where it passed the checks.
    `ask` replaces the HTTP call in tests. Never raises: on any failure the
    template chapter comes back as it was, with the reason in content["ai"]."""
    ask = ask or _ask
    fam = avlod.Family(tree, answers)
    ans = answers or {}
    mask = Mask(fam, extra_names=[tree.name, avlod.family_title(fam), ans.get("urug", "")],
                extra_places=[ans.get("village", ""), ans.get("district", "")])
    items = _items(content, mask)
    bridges = _bridges(content, mask)
    info = {"model": config.get("avlod_ai_model"), "at": timezone.now().isoformat(timespec="seconds")}
    if not items and not bridges:
        content["ai"] = dict(info, ok=False, error="yuboriladigan gap yo'q")
        return content
    try:
        answer, usage = ask({"items": items, "bridges": bridges})
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError, IndexError, OSError) as exc:
        log.warning("avlod AI: %s", exc)
        content["ai"] = dict(info, ok=False, error=str(exc)[:200])
        return content

    changed = rejected = 0
    new_items = answer.get("items") if isinstance(answer, dict) else None
    for bid, before in items.items():
        after = (new_items or {}).get(bid)
        if after is None:
            continue
        if acceptable(before, after):
            si, bi = (int(x) for x in bid.split("."))
            block = content["sections"][si]["blocks"][bi]
            new = mask.show(after.strip())
            if new != block["text"]:
                block["text"] = new
                changed += 1
        else:
            rejected += 1
    added = 0
    new_bridges = answer.get("bridges") if isinstance(answer, dict) else None
    for sid in sorted(bridges, key=int, reverse=True):
        text = (new_bridges or {}).get(sid)
        if text and bridge_ok(bridges[sid], text):
            content["sections"][int(sid)]["blocks"].insert(0, {"t": "p", "text": mask.show(text.strip()),
                                                               "ai": True})
            added += 1
        elif text:
            rejected += 1
    content["ai"] = dict(info, ok=True, changed=changed, bridges=added, rejected=rejected,
                         tokens=usage.get("total_tokens", 0), prompt_tokens=usage.get("prompt_tokens", 0),
                         completion_tokens=usage.get("completion_tokens", 0))
    return content
