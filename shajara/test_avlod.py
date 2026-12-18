import datetime
import json
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from datetime import timedelta

from django.utils import timezone

from . import avlod, avlod_ai, config
from .models import AvlodPaket, AvlodTarixi, ConfigValue, Family, Person, TarixBlok, Tree
from .tree import import_tree_json

User = get_user_model()
SAMPLE = Path(settings.BASE_DIR) / "namuna" / "karimovlar-shajarasi.json"


def person(first, last="", gender="erkak", **extra):
    return Person.objects.create(first_name=first, last_name=last, gender=gender, **extra)


def family(father=None, mother=None, children=()):
    fam = Family.objects.create(father=father, mother=mother)
    for child in children:
        child.child_family = fam
        child.save(update_fields=["child_family"])
    return fam


def texts(content):
    out = []
    for s in content["sections"]:
        out.append(s["title"])
        for b in s["blocks"]:
            out += [b.get("text", ""), b.get("title", "")] + b.get("items", [])
    return "\n".join(out)


class LanguageTests(TestCase):
    def test_dative_suffix_follows_the_last_letter(self):
        self.assertEqual(avlod.fill("{ism+ga}", {"ism": "Ishoq"}), "Ishoqqa")
        self.assertEqual(avlod.fill("{ism+ga}", {"ism": "Ko'chak"}), "Ko'chakka")
        self.assertEqual(avlod.fill("{ism+ga}", {"ism": "Lola"}), "Lolaga")
        self.assertEqual(avlod.fill("{ism} {yosh} yoshda edi", {"ism": "Ali", "yosh": 7}), "Ali 7 yoshda edi")

    def test_same_family_same_words_other_family_may_differ(self):
        opts = [f"v{i}" for i in range(20)]
        self.assertEqual(avlod.pick(opts, 1, "a"), avlod.pick(opts, 1, "a"))
        self.assertTrue(len({avlod.pick(opts, n, "a") for n in range(30)}) > 1)

    def test_hijri_dates(self):
        # 1 Ramazon 1444 = 23 March 2023; 1 Shavvol 1445 ≈ 10 April 2024 (tabular: ±1 day)
        y, m, d = avlod.to_hijri(datetime.date(2023, 3, 23))
        self.assertEqual((y, m), (1444, 9))
        self.assertLessEqual(abs(d - 1), 1)
        y, m, d = avlod.to_hijri(datetime.date(2024, 4, 10))
        self.assertEqual((y, m), (1445, 10))

    def test_ai_text_is_caught(self):
        self.assertTrue(avlod.ai_leak("Kechirasiz, siz qaysi Karimboy haqida so'rayotganingizni bilmayman"))
        self.assertTrue(avlod.ai_leak("Aniq bilmaganim sababli taxmin qilaman"))
        self.assertEqual(avlod.ai_leak("Bobom bog'bon edi, o'rik ko'chatlarini tarqatgan."), "")


class EstimateTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("ota", password="x")
        self.grandpa = person("Siddiq", "Karimov", birth_year="1900", death_year="1960", birth_region="Samarqand viloyati",
                              birth_district="Payariq tumani")
        self.dad = person("Vali", "Karimov")           # no year, no place
        self.me = person("Ali", "Karimov", birth_year="1960")
        family(father=self.grandpa, children=[self.dad])
        family(father=self.dad, children=[self.me])
        self.tree = Tree.objects.create(owner=self.user, root_person=self.me, name="Karimovlar")

    def test_missing_year_comes_from_the_nearest_relative_and_is_marked(self):
        fam = avlod.Family(self.tree)
        w = fam.people[self.dad.id]
        self.assertTrue(w.estimated)
        self.assertIn(w.born, (1927, 1933))           # 1900 + 27 or 1960 − 27
        self.assertTrue(w.age_text(1941).startswith("taxminan"))
        self.assertEqual(fam.people[self.me.id].age_text(1991), "31")

    def test_missing_place_is_a_relatives_with_ehtimol(self):
        fam = avlod.Family(self.tree)
        pl = fam.people[self.dad.id].place
        self.assertTrue(pl.guess)
        self.assertEqual(pl.loc, "Payariq tumanida")

    def test_no_events_after_eighty_without_a_death_year(self):
        old = person("Bobo", birth_year="1880")
        w = avlod.Who(old, 0)
        self.assertTrue(w.alive_in(1950))
        self.assertFalse(w.alive_in(1991))

    def test_questionnaire_place_when_nobody_has_one(self):
        Person.objects.filter(pk=self.grandpa.pk).update(birth_region="", birth_district="")
        self.tree.root_person.refresh_from_db()
        fam = avlod.Family(Tree.objects.get(pk=self.tree.pk), {"region": "Xorazm viloyati", "village": "Gurlan"})
        self.assertEqual(fam.people[self.me.id].place.loc, "Gurlanda")
        self.assertEqual(fam.region_key(), "xorazm")

    def test_no_years_at_all(self):
        Person.objects.update(birth_year="", death_year="")
        c = avlod.build(Tree.objects.get(pk=self.tree.pk), {}, drafts=True)
        self.assertIn("taxminiy", texts(c))


class FactsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("u", password="x")

    def test_name_of_a_grandfather_given_again(self):
        gp = person("Karim", "X", birth_year="1890", death_year="1950")
        f = person("Sobir", "X", birth_year="1920")
        kid = person("Karim", "X", birth_year="1952")
        family(father=gp, children=[f])
        family(father=f, children=[kid])
        tree = Tree.objects.create(owner=self.user, root_person=kid, name="X")
        facts = avlod.find_facts(avlod.Family(tree), tree.pk)
        text = " ".join(t for _, k, _, t in facts if k == "ism")
        self.assertIn("bobosi", text)
        self.assertIn("vafotidan keyin", text)

    def test_ramazon_name_in_ramazon(self):
        p = person("Ramazon", birth_date=datetime.date(2023, 3, 30))
        tree = Tree.objects.create(owner=self.user, root_person=p, name="R")
        facts = avlod.find_facts(avlod.Family(tree), tree.pk)
        self.assertTrue(any(k == "hijriy" and "Ramazon" in t for _, k, _, t in facts))

    def test_born_near_independence(self):
        p = person("Mustaqil", birth_date=datetime.date(1991, 9, 1))
        tree = Tree.objects.create(owner=self.user, root_person=p, name="M")
        facts = avlod.find_facts(avlod.Family(tree), tree.pk)
        self.assertTrue(any(k == "sana" and "mustaqillik" in t for _, k, _, t in facts))

    def test_young_orphan(self):
        dad = person("Ota", birth_year="1910", death_year="1943")
        a = person("Kichik", birth_year="1940")
        family(father=dad, children=[a])
        tree = Tree.objects.create(owner=self.user, root_person=a, name="O")
        facts = avlod.find_facts(avlod.Family(tree), tree.pk)
        self.assertTrue(any(k == "yetim" and "3 yoshda" in t for _, k, _, t in facts))


class BuildTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("karim", password="x")
        root = import_tree_json(cls.user, json.loads(SAMPLE.read_text(encoding="utf-8")))
        cls.tree = Tree.objects.create(owner=cls.user, root_person=root, name="Karimovlar shajarasi")

    def test_the_sample_family_gets_a_full_chapter(self):
        c = avlod.build(self.tree, {}, drafts=True)
        self.assertTrue(c["title"].startswith("Karimovlar"))
        keys = [s["key"] for s in c["sections"]]
        for key in ("kirish", "ona-yurt", "nasl-boshi", "shoxlar", "bugun", "maktub"):
            self.assertIn(key, keys)
        body = texts(c)
        self.assertIn("Ikkinchi jahon urushi", body)
        self.assertIn("Samarqand", body)
        self.assertNotIn("{", body)                  # every slot filled

    def test_only_checked_blocks_without_drafts(self):
        # the starting blocks come checked, with two sources at least
        self.assertTrue(all(b.is_verified for b in TarixBlok.objects.all()))
        c = avlod.build(self.tree, {}, drafts=False)
        self.assertIn("· Ikkinchi jahon urushi", texts(c))
        # one source only: the block is a draft again and stays out
        b = TarixBlok.objects.get(key="ikkinchi-jahon")
        b.sources = "Manba 1"
        b.save()
        c = avlod.build(self.tree, {}, drafts=False)
        self.assertNotIn("· Ikkinchi jahon urushi", texts(c))
        self.assertIn("· Ikkinchi jahon urushi", texts(avlod.build(self.tree, {}, drafts=True)))
        self.assertFalse(any(not x.is_verified for x in avlod.load_blocks(False)))

    def test_admin_signed_block_is_not_overwritten(self):
        b = TarixBlok.objects.get(key="metro-1977")
        b.text, b.verified_by = "Admin tuzatgan matn.", "Admin"
        b.save()
        avlod.apply_checks(TarixBlok)
        self.assertEqual(TarixBlok.objects.get(key="metro-1977").text, "Admin tuzatgan matn.")

    def test_preview_sends_only_the_intro_and_first_sentences(self):
        c = avlod.build(self.tree, {}, drafts=True)
        pv = avlod.preview(c)
        self.assertFalse(pv[0]["locked"])
        self.assertTrue(all(s["locked"] for s in pv[1:]))
        self.assertTrue(all(len(s["blocks"]) <= 1 for s in pv[1:]))
        self.assertNotIn("front orti", json.dumps(pv, ensure_ascii=False))

    def test_generations_without_sons_in_law_and_name_lists(self):
        c = avlod.build(self.tree, {}, drafts=True)
        fam = avlod.Family(self.tree)
        kuyov = {pid for pid, partner in fam.lin.married_to.items()
                 if fam.people[pid].male and not fam.people[partner].male}
        names = {w.name for w in fam.people.values()}
        for sec in c["sections"]:
            if sec["key"].startswith("avlod-"):
                self.assertFalse(kuyov & set(sec["people"]), sec["title"])
                self.assertFalse(any(n in sec["title"] for n in names), sec["title"])
                self.assertNotIn("tug'ildi.", json.dumps(sec["blocks"], ensure_ascii=False))

    def test_names_are_tidied(self):
        self.assertEqual(avlod.tidy("ŞAXZODA"), "Shaxzoda")
        self.assertEqual(avlod.tidy("BİLOL"), "Bilol")
        self.assertEqual(avlod.tidy("MUZAFFAR HAMROYEV"), "Muzaffar Hamroyev")
        self.assertEqual(avlod.tidy("Ustolar qişloği"), "Ustolar qishlog'i")
        self.assertEqual(avlod.tidy("Ali"), "Ali")

    def test_prologue_opens_the_book(self):
        c = avlod.build(self.tree, {}, drafts=True)
        pro = c["prologue"]
        self.assertIn("Qorasuv", pro["kicker"])
        self.assertTrue(pro["kicker"].startswith("Taxminan 1870"))
        self.assertIn("Karimboy Rahimov", pro["text"][0])
        self.assertIn("ehtimol", pro["text"][0])                 # his year is a guess
        self.assertIn("44 kishiga, 6 avlodga", pro["text"][1])
        self.assertIn("urush", pro["text"][1])
        self.assertEqual(c["family"], "Karimovlar")

    def test_locked_sections_show_what_they_hold(self):
        pv = avlod.preview(avlod.build(self.tree, {}, drafts=True))
        founder = next(s for s in pv if s["key"] == "nasl-boshi")
        self.assertTrue(any("Mardikorlik" in x for x in founder["peek"]))
        # titles only: the event texts and the personal lines stay out
        self.assertNotIn("19 yoshdan 43 yoshgacha", json.dumps(pv, ensure_ascii=False))
        self.assertNotIn("yoshda edi", json.dumps([s["peek"] for s in pv if s.get("peek")], ensure_ascii=False))

    def test_richer_chapter(self):
        c = avlod.build(self.tree, {}, drafts=True)
        keys = [s["key"] for s in c["sections"]]
        self.assertIn("dunyoda", keys)
        self.assertIn("kundalik", keys)
        self.assertNotIn("Oila a'zolari tug'ilgan joylar", texts(c))        # birthplaces list is gone
        intro = texts({"sections": c["sections"][:1]})
        self.assertIn("22 erkak va 22 ayol", intro)
        self.assertIn("ikki jahon urushini, uch xil yozuvni", intro)
        self.assertIn("Karimboy ismi — arabcha", texts(c))
        world = next(s for s in c["sections"] if s["key"] == "dunyoda")["blocks"][1]["rows"]
        self.assertIn(["1966", "Toshkent zilzilasi poytaxtning katta qismini vayron qildi", "Botir tug'ildi"], world)
        branches = texts({"sections": [s for s in c["sections"] if s["key"] == "shoxlar"]})
        self.assertIn("Abdulla Karimov (1905–1978) va Mehri", branches)
        self.assertIn("4 farzand: Sobir, Nodira, Komil va Zamira", branches)

    def test_family_name_follows_the_tree_and_the_fathers(self):
        self.assertEqual(avlod.build(self.tree, {}, drafts=True)["family"], "Karimovlar")
        self.tree.name = "Bizning oila"
        # a daughter's line with another surname is not counted: the father's line wins
        self.assertEqual(avlod.build(self.tree, {}, drafts=True)["family"], "Rahimovlar")
        self.tree.name = "Karimovlar"
        self.assertEqual(avlod.build(self.tree, {}, drafts=True)["family"], "Karimovlar")

    def test_then_and_now(self):
        c = avlod.build(self.tree, {}, drafts=True)
        zamon = next(s for s in c["sections"] if s["key"] == "zamon")
        body = json.dumps(zamon, ensure_ascii=False)
        self.assertIn("Hokimiyat tepasida", body)
        self.assertIn("aholi ro'yxatida", body)
        self.assertTrue(any(b["t"] == "table" for b in zamon["blocks"]))

    def test_corrections_survive_a_rebuild(self):
        c = avlod.build(self.tree, {}, drafts=True)
        blocks = [b for s in c["sections"] for b in s["blocks"]]
        self.assertTrue(all(b.get("bid") for b in blocks))
        p = next(b for b in blocks if b["t"] == "p")
        gone = next(b for b in blocks if b["t"] == "person")
        edits = {p["bid"]: "Bizning tuzatishimiz.", gone["bid"]: None}
        again = avlod.apply_edits(avlod.build(self.tree, {}, drafts=True), edits)
        body = texts(again)
        self.assertIn("Bizning tuzatishimiz.", body)
        self.assertNotIn(gone["text"], body)
        edited = next(b for s in again["sections"] for b in s["blocks"] if b.get("bid") == p["bid"])
        self.assertTrue(edited["edited"])
        # the family's words are never sent to the AI
        from . import avlod_ai
        self.assertNotIn("Bizning tuzatishimiz.", json.dumps(avlod_ai._items(again, avlod_ai.Mask(
            avlod.Family(self.tree, {})))))

    def test_hooks_while_building(self):
        from .avlod_hooks import person_hook, tree_hooks
        from .tree import compute_levels
        _, people, _ = compute_levels(self.tree.root_person)
        hooks = tree_hooks(self.tree, people)
        self.assertTrue(hooks)
        dated = [p for p in people.values() if p.display_year]
        self.assertTrue(person_hook(dated[0]))

    @override_settings(SITE_URL="https://e-shajara.uz")
    def test_telegram_invitation(self):
        from . import avlod_telegram
        msg = avlod_telegram.message(self.user)
        self.assertIn("tarixidan", msg["text"])
        self.assertIn("/tarix/?tg=1", msg["url"])
        self.assertLessEqual(len(msg["text"]), 1024)
        self.assertNotIn("Mirziyoyev", msg["text"])
        stranger = User.objects.create_user("yangi", password="x")
        msg = avlod_telegram.message(stranger)
        self.assertIn("Bobongiz tug'ilganda", msg["text"])
        self.assertTrue(msg["url"].endswith(reverse("tree_create")))
        AvlodTarixi.objects.create(tree=self.tree, status="paid")
        self.assertIsNone(avlod_telegram.message(self.user))

    def test_start_page_cards_and_old_photos(self):
        self.client.force_login(self.user)        # the old photographs come with the migrations
        r = self.client.get(reverse("my_trees"))
        self.assertContains(r, "Oxirgi shajaralar")
        self.assertContains(r, "tc-card is-oilaviy")
        self.assertContains(r, "bs-tarix-link")
        self.assertContains(r, "tug&#x27;ilgan yil")

    def test_history_book_alone(self):
        from io import BytesIO

        from pypdf import PdfReader

        from . import book_tarix
        c = avlod.build(self.tree, {}, drafts=True)
        pdf = book_tarix.build(self.tree, c, code="T-1", verify_url="http://x/t", tree_url="http://x")
        text = "".join(p.extract_text() or "" for p in PdfReader(BytesIO(pdf)).pages)
        self.assertIn("MUNDARIJA", text)
        self.assertIn("BU AVLOD VAKILLARI", text)
        self.assertIn("KITOB HAQIDA", text)

    def test_book_takes_the_paid_chapter(self):
        from .book import build_book
        c = avlod.build(self.tree, {}, drafts=True)
        pdf, _ = build_book(self.tree, code="T-1", verify_url="http://x/t", tree_url="http://x", contributors=[],
                            history=c)
        self.assertTrue(pdf.startswith(b"%PDF"))


@override_settings(MEDIA_ROOT=Path(settings.BASE_DIR) / "media" / "test-avlod")
class PagesTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("egasi", password="x")
        self.staff = User.objects.create_user("admin", password="x", is_staff=True)
        self.stranger = User.objects.create_user("begona", password="x")
        root = import_tree_json(self.owner, json.loads(SAMPLE.read_text(encoding="utf-8")))
        self.tree = Tree.objects.create(owner=self.owner, root_person=root, name="Karimovlar shajarasi")
        self.url = reverse("avlod", args=[self.tree.url_key])
        config.save({"avlod_card": "8600 0000 0000 0000"})

    def tearDown(self):
        import shutil
        shutil.rmtree(Path(settings.BASE_DIR) / "media" / "test-avlod", ignore_errors=True)

    def test_closed_until_the_admin_opens_it(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_admins_read_it_free(self):
        self.client.force_login(self.staff)
        r = self.client.get(self.url)
        self.assertContains(r, "Admin ko'rinishi")
        self.assertContains(r, "Kelajak avlodlarga maktub")
        self.assertNotContains(r, "To'liq bobni ochish")
        self.assertFalse(AvlodTarixi.objects.get(tree=self.tree).is_paid)   # nothing was bought

    def test_confirm_does_not_wait_for_the_ai(self):
        from unittest import mock
        from . import avlod_views
        rec = AvlodTarixi.objects.create(tree=self.tree, user=self.owner, status="claimed", amount=39_000)
        queued = []
        with mock.patch.object(avlod_views.avlod_ai, "ready", return_value=True),                 mock.patch.object(avlod_views, "_later", lambda fn, *a: queued.append((fn, a))):
            avlod_views.confirm(rec.pk, self.staff)
        rec.refresh_from_db()
        self.assertEqual(rec.status, "paid")
        self.assertTrue(rec.content["sections"])                  # the template chapter is there at once
        self.assertTrue(rec.content["ai"]["pending"])
        self.assertEqual(len(queued), 1)                          # the AI pass waits for the background
        fn, args = queued[0]
        with mock.patch.object(avlod_views.avlod_ai, "polish", lambda c, t, a: dict(c, ai={"ok": True})),                 mock.patch.object(avlod_views.avlod_ai, "log_call", lambda r, c: None):
            fn(*args)
        rec.refresh_from_db()
        self.assertTrue(rec.content["ai"]["ok"])
        # a rebuild in the meantime wins over a late AI answer
        AvlodTarixi.objects.filter(pk=rec.pk).update(generated_at=timezone.now())
        with mock.patch.object(avlod_views.avlod_ai, "polish", lambda c, t, a: dict(c, ai={"ok": "late"})),                 mock.patch.object(avlod_views.avlod_ai, "log_call", lambda r, c: None):
            fn(*args)
        rec.refresh_from_db()
        self.assertNotEqual(rec.content["ai"]["ok"], "late")

    def test_only_family_members(self):
        config.save({"avlod_open": True})
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_free_part_then_pay_then_full(self):
        config.save({"avlod_open": True, "avlod_drafts": True})
        self.client.force_login(self.owner)
        r = self.client.get(self.url)
        self.assertContains(r, "To'liq bobni ochish")
        self.assertContains(r, "39")                   # launch price
        self.assertNotContains(r, "front orti")      # locked text is not on the page
        rec = AvlodTarixi.objects.get(tree=self.tree)
        self.assertIsNotNone(rec.preview_opened_at)

        self.client.post(self.url, {"region": "Samarqand viloyati", "urush": "ha", "kasb": "bog'bon"})
        rec.refresh_from_db()
        self.assertEqual(rec.answers["urush"], "ha")

        pay = reverse("avlod_pay", args=[self.tree.url_key])
        self.client.post(pay, {"boshlash": "1"})
        rec.refresh_from_db()
        self.assertEqual((rec.status, rec.amount), ("pending", 39_000))
        self.assertIsNotNone(rec.pay_clicked_at)
        self.client.get(pay)
        rec.refresh_from_db()
        self.assertIsNotNone(rec.card_seen_at)
        chek = SimpleUploadedFile("chek.png", b"\x89PNG\r\n\x1a\n" + b"0" * 100, content_type="image/png")
        self.client.post(pay, {"chek": chek})
        rec.refresh_from_db()
        self.assertEqual(rec.status, "claimed")

        self.client.force_login(self.staff)
        r = self.client.get(reverse("boshqaruv:avlod"))
        self.assertContains(r, "Karimovlar shajarasi")
        self.client.post(reverse("boshqaruv:avlod_action", args=[rec.pk]), {"action": "confirm"})
        rec.refresh_from_db()
        self.assertEqual(rec.status, "paid")
        self.assertTrue(rec.content["sections"])

        self.client.force_login(self.owner)
        r = self.client.get(self.url)
        self.assertContains(r, "Ikkinchi jahon urushi")
        self.assertContains(r, "urushda qatnashgan ajdod")
        self.assertNotContains(r, "To'liq bobni ochish")
        r = self.client.get(reverse("tree_pdf", args=[self.tree.url_key]))
        self.assertEqual(r.status_code, 200)
        self.assertNotIn(b"Avlodlar tarixi", b"".join(r) if r.streaming else r.content)
        # the history is a book of its own, with nothing of the free book in it
        r = self.client.get(reverse("avlod_pdf", args=[self.tree.url_key]))
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.content.startswith(b"%PDF"))
        self.assertIn("avlodlar-tarixi.pdf", r["Content-Disposition"])
        rec.refresh_from_db()
        self.assertEqual(rec.pdf_count, 1)
        from .models import ActivityLog
        kinds = set(ActivityLog.objects.filter(tree=self.tree).values_list("action", flat=True))
        self.assertTrue({"avlod_view", "avlod_pay", "avlod_card", "avlod_claim", "avlod_pdf"} <= kinds)
        self.client.force_login(self.staff)
        r = self.client.get(reverse("boshqaruv:avlod") + "?bosqich=kitob")
        self.assertContains(r, "Tarix kitobini (PDF) yasadi")
        self.assertContains(r, "📕 1")
        self.client.force_login(self.owner)
        # a second click while the first book is still being made waits
        from django.core.cache import cache
        cache.add(f"pdf-busy:{self.owner.pk}:tarix-{self.tree.pk}", 1, 60)
        self.assertEqual(self.client.get(reverse("avlod_pdf", args=[self.tree.url_key])).status_code, 429)
        cache.delete(f"pdf-busy:{self.owner.pk}:tarix-{self.tree.pk}")

        # the family corrects a sentence and removes a block; the page and the stored chapter follow
        rec.refresh_from_db()
        blocks = [b for sec in rec.content["sections"] for b in sec["blocks"]]
        p = next(b for b in blocks if b["t"] == "p")
        gone = next(b for b in blocks if b["t"] == "person")
        r = self.client.post(reverse("avlod_edit", args=[self.tree.url_key]),
                             json.dumps({"edits": {p["bid"]: "Oilamiz bu yerga 1920-yilda ko'chib kelgan.",
                                                   gone["bid"]: None, "title:kirish": "Bizning ildizimiz"}}),
                             content_type="application/json")
        self.assertEqual(r.json(), {"ok": True, "changed": 3})
        r = self.client.get(self.url)
        self.assertContains(r, "Oilamiz bu yerga 1920-yilda ko")
        self.assertContains(r, "Bizning ildizimiz")
        self.assertNotContains(r, gone["text"][:40])
        self.assertContains(r, "av-edit-start")
        # a stranger cannot
        self.client.force_login(self.stranger)
        r = self.client.post(reverse("avlod_edit", args=[self.tree.url_key]), "{}", content_type="application/json")
        self.assertIn(r.status_code, (403, 404))
        self.client.force_login(self.owner)

        # updating is free and not counted; a double click is one run
        rb = reverse("avlod_rebuild", args=[self.tree.url_key])
        AvlodTarixi.objects.filter(pk=rec.pk).update(generated_at=timezone.now() - timedelta(minutes=5))
        r = self.client.post(rb, follow=True)
        self.assertContains(r, "qayta yozildi")
        r = self.client.post(rb, follow=True)
        self.assertContains(r, "hozirgina yangilandi")
        AvlodTarixi.objects.filter(pk=rec.pk).update(generated_at=timezone.now() - timedelta(minutes=5))
        r = self.client.post(rb, follow=True)
        self.assertContains(r, "qayta yozildi")
        rec.refresh_from_db()
        self.assertEqual(rec.free_rebuilds, 1)                    # 3 from the settings, 2 used
        AvlodTarixi.objects.filter(pk=rec.pk).update(generated_at=timezone.now() - timedelta(minutes=5))
        self.client.post(rb)
        AvlodTarixi.objects.filter(pk=rec.pk).update(generated_at=timezone.now() - timedelta(minutes=5))
        r = self.client.post(rb, follow=True)
        self.assertContains(r, "yangilashlar tugagan")
        rec.refresh_from_db()
        self.assertEqual(rec.free_rebuilds, 0)

    def test_package_opens_several_trees(self):
        config.save({"avlod_open": True, "avlod_drafts": True})
        other = Tree.objects.create(owner=self.owner, root_person=self.tree.root_person, name="Ona tomoni")
        self.client.force_login(self.owner)
        pay = reverse("avlod_pay", args=[self.tree.url_key])
        r = self.client.get(pay)
        self.assertContains(r, "3 talik paket")
        self.assertContains(r, "99 000")
        r = self.client.post(pay, {"paket": "3"})
        paket = AvlodPaket.objects.get(user=self.owner)
        self.assertEqual((paket.size, paket.amount, paket.status, paket.tree), (3, 99_000, "pending", self.tree))
        self.assertRedirects(r, reverse("avlod_paket", args=[paket.pk]))
        self.assertEqual(self.client.post(reverse("avlod_use", args=[other.url_key])).status_code, 302)
        self.assertFalse(AvlodTarixi.objects.get(tree=other).is_paid)      # not confirmed yet: nothing to use

        chek = SimpleUploadedFile("chek.png", b"\x89PNG\r\n\x1a\n" + b"0" * 100, content_type="image/png")
        self.client.post(reverse("avlod_paket", args=[paket.pk]), {"chek": chek})
        paket.refresh_from_db()
        self.assertEqual(paket.status, "claimed")
        self.client.force_login(self.stranger)                              # someone else's package
        self.assertEqual(self.client.get(reverse("avlod_paket", args=[paket.pk])).status_code, 404)

        self.client.force_login(self.staff)
        r = self.client.get(reverse("boshqaruv:avlod"))
        self.assertContains(r, "Paket to'lovlari")
        self.client.post(reverse("boshqaruv:avlod_paket_action", args=[paket.pk]), {"action": "confirm"})
        paket.refresh_from_db()
        self.assertEqual(paket.status, "paid")
        first = AvlodTarixi.objects.get(tree=self.tree)
        self.assertTrue(first.is_paid)                                      # the tree it was bought from
        self.assertEqual((first.paket, first.amount), (paket, 0))
        self.assertEqual(paket.left, 2)
        self.assertEqual(first.free_rebuilds, 3)                            # each opened chapter gets its updates

        self.client.force_login(self.owner)
        r = self.client.get(reverse("avlod", args=[other.url_key]))
        self.assertContains(r, "Paketdan ochish")
        self.assertContains(r, "2 ta foydalanish")
        self.client.post(reverse("avlod_use", args=[other.url_key]))
        self.assertTrue(AvlodTarixi.objects.get(tree=other).is_paid)
        self.assertEqual(paket.left, 1)
        self.client.post(reverse("avlod_use", args=[other.url_key]))        # already open: nothing used
        self.assertEqual(paket.left, 1)

        self.client.force_login(self.staff)
        r = self.client.get(reverse("boshqaruv:avlod"))
        self.assertContains(r, "99 000")                               # the package's money, once
        self.assertContains(r, "2/3 ishlatilgan")

    def test_admin_edits_and_verifies_a_block(self):
        self.client.force_login(self.staff)
        b = TarixBlok.objects.get(key="metro-1977")
        r = self.client.post(reverse("boshqaruv:avlod_block", args=[b.pk]), {
            "key": b.key, "kind": "voqea", "title": b.title, "year_from": 1977, "year_to": 1977, "region": "uz",
            "weight": 1, "text": b.text, "sources": "Bir manba", "verified_by": "Men", "is_active": "on",
            "variants_json": '{"any": ["{ism} {yosh} yoshda edi."]}', "mark_verified": "on"})
        self.assertEqual(r.status_code, 200)               # one source is not enough
        self.client.post(reverse("boshqaruv:avlod_block", args=[b.pk]), {
            "key": b.key, "kind": "voqea", "title": b.title, "year_from": 1977, "year_to": 1977, "region": "uz",
            "weight": 1, "text": b.text, "sources": "Bir manba\nIkkinchi manba", "verified_by": "Men",
            "is_active": "on", "variants_json": '{"any": ["{ism} {yosh} yoshda edi."]}', "mark_verified": "on"})
        b.refresh_from_db()
        self.assertTrue(b.is_verified)
        self.assertEqual(b.variants, {"any": ["{ism} {yosh} yoshda edi."]})

    def test_story_that_looks_like_an_ai_answer_gets_a_warning(self):
        self.client.force_login(self.owner)
        pk = self.tree.root_person.pk
        r = self.client.post(reverse("add_story", args=[self.tree.url_key, pk]),
                             {"text": "Aniq bilmaganim sababli, bu haqda taxmin qila olaman.", "title": "", "when": ""},
                             follow=True)
        self.assertContains(r, "sun&#x27;iy intellekt")


@override_settings(MEDIA_ROOT=Path(settings.BASE_DIR) / "media" / "test-avlod-rasm")
class PictureTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("egasi", password="x")
        self.staff = User.objects.create_user("admin", password="x", is_staff=True)
        root = import_tree_json(self.owner, json.loads(SAMPLE.read_text(encoding="utf-8")))
        self.tree = Tree.objects.create(owner=self.owner, root_person=root, name="Karimovlar shajarasi")
        from .models import TarixRasm
        self.seeded = TarixRasm.objects.count()
        TarixRasm.objects.all().delete()          # the starting set: these tests bring their own pictures

    def test_starting_set_is_there(self):
        self.assertEqual(self.seeded, 33)

    def tearDown(self):
        import shutil
        shutil.rmtree(Path(settings.BASE_DIR) / "media" / "test-avlod-rasm", ignore_errors=True)

    def picture(self, **kw):
        import io as _io
        from PIL import Image
        from django.core.files.base import ContentFile
        from .models import TarixRasm
        buf = _io.BytesIO()
        Image.new("RGB", (300, 200), (180, 160, 120)).save(buf, "JPEG")
        p = TarixRasm(**kw)
        p.image.save("r.jpg", ContentFile(buf.getvalue()), save=True)
        return p

    def test_pictures_go_to_their_event_and_era(self):
        war = TarixBlok.objects.get(key="ikkinchi-jahon")
        inline = self.picture(title="Frontga kuzatish", role="bob", block=war)
        cover = self.picture(title="Paxta terimi", role="fon", year_from=1960, year_to=1985)
        c = avlod.build(self.tree, {}, drafts=True)
        imgs = [b for s in c["sections"] for b in s["blocks"] if b.get("t") == "img"]
        self.assertEqual([b["id"] for b in imgs], [inline.id])
        covers = [s["key"] for s in c["sections"] if (s.get("image") or {}).get("id") == cover.id]
        self.assertEqual(len(covers), 1)                              # one chapter, not every one
        # the free part shows the plates: they are what makes people want the rest
        pv = avlod.preview(c)
        self.assertTrue(any(s.get("image") for s in pv if s["locked"]))
        self.assertNotIn("Frontga kuzatish", json.dumps(pv, ensure_ascii=False))   # inside pictures stay locked

    def test_book_with_pictures(self):
        from .book import build_book
        war = TarixBlok.objects.get(key="ikkinchi-jahon")
        self.picture(title="Frontga kuzatish", role="bob", block=war)
        self.picture(title="Paxta terimi", role="fon", year_from=1900, year_to=2000)
        c = avlod.build(self.tree, {}, drafts=True)
        pdf, _ = build_book(self.tree, code="T-1", verify_url="http://x/t", tree_url="http://x", contributors=[],
                            history=c)
        self.assertTrue(pdf.startswith(b"%PDF"))

    def test_admin_adds_a_picture(self):
        import io as _io
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile as Up
        from .models import TarixRasm
        self.client.force_login(self.staff)
        buf = _io.BytesIO()
        Image.new("RGB", (300, 200)).save(buf, "JPEG")
        r = self.client.post(reverse("boshqaruv:avlod_picture_new"), {
            "image": Up("a.jpg", buf.getvalue(), content_type="image/jpeg"), "title": "Registon, 1911",
            "role": "fon", "region": "uz", "year_from": 1905, "year_to": 1915, "weight": 2, "license": "pd",
            "source": "Prokudin-Gorskiy", "is_active": "on"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(TarixRasm.objects.get().title, "Registon, 1911")
        self.assertContains(self.client.get(reverse("boshqaruv:avlod_pictures")), "Registon, 1911")


class AiCostTests(TestCase):
    def test_each_call_is_kept_with_its_cost(self):
        from .models import AvlodAiLog
        config.save({"avlod_ai_price_in": 1.0, "avlod_ai_price_out": 4.0})
        row = avlod_ai.log_call(None, {"ai": {"model": "m", "ok": True, "prompt_tokens": 2000,
                                              "completion_tokens": 1000, "tokens": 3000}})
        self.assertAlmostEqual(float(row.cost_usd), 0.006)
        self.assertEqual(AvlodAiLog.objects.count(), 1)
        self.assertIsNone(avlod_ai.log_call(None, {}))                      # no AI pass: nothing to keep


class AiTests(TestCase):
    """The OpenAI pass, with the HTTP call replaced: what goes out, what is
    kept, and that a bad answer changes nothing."""

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("karim", password="x")
        root = import_tree_json(cls.user, json.loads(SAMPLE.read_text(encoding="utf-8")))
        cls.tree = Tree.objects.create(owner=cls.user, root_person=root, name="Karimovlar shajarasi")

    def setUp(self):
        from . import avlod_ai
        self.ai = avlod_ai
        self.content = avlod.build(self.tree, {})
        self.sent = None

    def run_ai(self, rewrite=lambda t: t, bridge=None):
        def ask(payload):
            self.sent = payload
            return ({"items": {k: rewrite(v) for k, v in payload["items"].items()},
                     "bridges": {k: bridge for k in payload["bridges"]} if bridge else {}},
                    {"total_tokens": 1234})
        return self.ai.polish(self.content, self.tree, {}, ask=ask)

    def test_no_name_place_or_exact_year_goes_out(self):
        self.run_ai()
        out = json.dumps(self.sent, ensure_ascii=False)
        fam = avlod.Family(self.tree)
        for w in fam.people.values():
            if w.name != "Noma'lum":
                self.assertNotIn(w.full, out)
        for secret in ("Karimboy", "Karimov", "Qorasuv", "Urgut", "1905", "1909"):
            self.assertNotIn(secret, out)
        self.assertIn("[P", out)
        # the checked history texts are not sent either
        self.assertNotIn("Shomahmudov", out)
        self.assertNotIn("Registon", out)

    def test_good_answer_is_used_and_names_come_back(self):
        c = self.run_ai(rewrite=lambda t: t.replace("Bu bob — shu", "Ushbu bob — shu"),
                        bridge="Endi hikoya keyingi avlodga o'tadi.")
        body = "\n".join(b.get("text", "") for s in c["sections"] for b in s["blocks"])
        self.assertIn("Ushbu bob — shu yo'lning hikoyasi", body)
        self.assertIn("Karimboy Rahimov", body)
        self.assertNotIn("[P", body)
        self.assertTrue(c["ai"]["ok"])
        self.assertGreater(c["ai"]["changed"], 0)
        self.assertGreater(c["ai"]["bridges"], 0)

    def test_answer_with_new_numbers_or_lost_tokens_is_dropped(self):
        before = json.dumps(self.content, ensure_ascii=False)
        c = self.run_ai(rewrite=lambda t: "U 1999-yilda 7 ta farzand ko'rgan.", bridge="[P99] 1850-yilda keldi.")
        self.assertEqual(c["ai"]["changed"], 0)
        self.assertEqual(c["ai"]["bridges"], 0)
        c.pop("ai")
        self.assertEqual(json.dumps(c, ensure_ascii=False), before)

    def test_service_down_keeps_the_template(self):
        import urllib.error

        def down(payload):
            raise urllib.error.URLError("timeout")
        before = json.dumps(self.content, ensure_ascii=False)
        c = self.ai.polish(self.content, self.tree, {}, ask=down)
        self.assertFalse(c["ai"]["ok"])
        c.pop("ai")
        self.assertEqual(json.dumps(c, ensure_ascii=False), before)

    def test_suffix_is_fixed_when_name_comes_back(self):
        fam = avlod.Family(self.tree)
        mask = self.ai.Mask(fam, extra_names=["Ishoq"])
        hidden = mask.hide("Ishoq keldi")
        self.assertNotIn("Ishoq", hidden)
        self.assertEqual(mask.show(hidden.replace(" keldi", "ga xat keldi")), "Ishoqqa xat keldi")

    def test_free_preview_never_uses_ai(self):
        from . import avlod_views
        ConfigValue.objects.update_or_create(key="avlod_ai_on", defaults={"value": True})
        rec = AvlodTarixi.objects.create(tree=self.tree, user=self.user, status="free")
        called = []
        orig = self.ai.polish
        self.ai.polish = lambda *a, **k: called.append(1) or a[0]
        import os
        from unittest import mock
        try:
            with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test"}):
                self.assertTrue(self.ai.ready())
                avlod_views.rebuild(rec)                 # free: no AI
                self.assertEqual(called, [])
                rec.status = "paid"
                avlod_views.rebuild(rec)                 # paid: AI pass
                self.assertEqual(called, [1])
        finally:
            self.ai.polish = orig


class AiRequestTests(TestCase):
    def test_params_follow_the_model(self):
        from . import avlod_ai
        self.assertEqual(avlod_ai._params("gpt-4o-mini"), {"temperature": 0.6})
        self.assertEqual(avlod_ai._params("gpt-6-luna"), {"reasoning_effort": "low"})

    def test_refused_parameter_is_dropped_on_retry(self):
        import io as _io
        import urllib.error
        from unittest import mock
        from . import avlod_ai
        sent = []
        ok = {"choices": [{"message": {"content": '{"items": {}, "bridges": {}}'}}], "usage": {}}

        def post(body):
            sent.append(body)
            if len(sent) == 1:
                raise urllib.error.HTTPError("u", 400, "bad param", {}, _io.BytesIO(b""))
            return ok
        with mock.patch.object(avlod_ai, "_post", post):
            avlod_ai._ask({"items": {}, "bridges": {}})
        self.assertIn("temperature", sent[0])      # the default model is gpt-4o-mini
        self.assertNotIn("temperature", sent[1])
        self.assertNotIn("reasoning_effort", sent[1])
