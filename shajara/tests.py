import json
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from .matching import FamilyGraph, block_key, fold, jaro_winkler, patronymic_root, run_matching, score_pair, surname_root
from .merge import MergeConflict, execute_merge, preview_merge
from .models import ActivityLog, Family, MatchCandidate, MergeRecord, Person, PersonStory, Tree

User = get_user_model()


def person(first, last="", gender="erkak", **extra):
    return Person.objects.create(first_name=first, last_name=last, gender=gender, **extra)


def family(father=None, mother=None, children=()):
    fam = Family.objects.create(father=father, mother=mother)
    for child in children:
        child.child_family = fam
        child.save(update_fields=["child_family"])
    return fam


class NormalisationTests(TestCase):
    def test_spelling_variants_fold_together(self):
        self.assertEqual(fold("Xo'jayev"), fold("Khodjayev"))
        self.assertEqual(fold("Ahmad"), fold("Axmad"))
        self.assertEqual(fold("Абдулла"), fold("Abdulla"))
        self.assertEqual(fold("G‘ofur"), fold("G'ofur"))

    def test_surname_and_patronymic_roots(self):
        self.assertEqual(surname_root("Karimov"), surname_root("Karimova"))
        self.assertEqual(patronymic_root("Ahmadovich"), "ahmad")
        self.assertEqual(patronymic_root("Ahmad o'g'li"), "ahmad")
        self.assertEqual(patronymic_root("Ахмадовна"), "ahmad")

    def test_blocking_keeps_variants_in_one_block(self):
        self.assertEqual(block_key("erkak", "Muhammad"), block_key("erkak", "Mohammed"))
        self.assertNotEqual(block_key("erkak", "Botir"), block_key("ayol", "Botir"))

    def test_jaro_winkler_bounds(self):
        self.assertEqual(jaro_winkler("botir", "botir"), 1.0)
        self.assertGreater(jaro_winkler("muhammad", "mohammed"), 0.8)
        self.assertLess(jaro_winkler("botir", "zulfiya"), 0.6)


class ScoringTests(TestCase):
    def setUp(self):
        self.owner1 = User.objects.create_user("u1", password="x")
        self.owner2 = User.objects.create_user("u2", password="x")

    def _two_trees(self, a_kwargs, b_kwargs, fathers=("Ahmad", "Ahmad")):
        a = person(**a_kwargs)
        b = person(**b_kwargs)
        fa, fb = person(fathers[0]), person(fathers[1])
        family(father=fa, children=[a])
        family(father=fb, children=[b])
        Tree.objects.create(owner=self.owner1, root_person=a, name="T1")
        Tree.objects.create(owner=self.owner2, root_person=b, name="T2")
        return a, b

    def test_strong_match_scores_high(self):
        a, b = self._two_trees(
            dict(first="Botir", last="Karimov", birth_year="1950", birth_region="Samarqand viloyati",
                 birth_district="Urgut"),
            dict(first="Botir", last="Karimov", birth_year="1952",
                 birth_region="Samarqand viloyati", birth_district="Urgut tumani"),
        )
        score, parts = score_pair(FamilyGraph(), a.id, b.id)
        by_key = {p["key"]: p for p in parts}
        self.assertEqual(by_key["place"]["detail"], "viloyat mos, tuman mos")   # "tumani" ignored
        # Unknown evidence earns nothing, so agreeing on name, years, place and
        # father lands in the "high" band without reaching "very high".
        self.assertGreaterEqual(score, 70)
        self.assertLess(score, 85)

    def test_everything_agreeing_scores_very_high(self):
        a, b = self._two_trees(
            dict(first="Botir", last="Karimov", birth_year="1950", death_year="2010",
                 birth_region="Samarqand viloyati", birth_district="Urgut", birth_village="Kamangaron"),
            dict(first="Botir", last="Karimov", birth_year="1950", death_year="2011",
                 birth_region="Samarqand viloyati", birth_district="Urgut tumani", birth_village="Kamangaron"),
        )
        for p in (a, b):
            wife, kid = person("Nodira", gender="ayol"), person("Aziz")
            family(father=p, mother=wife, children=[kid])
            p.child_family.mother = person("Zuhra", gender="ayol")
            p.child_family.save()
        score, _ = score_pair(FamilyGraph(), a.id, b.id)
        self.assertGreaterEqual(score, 90)

    def test_name_only_stays_below_threshold(self):
        a = person("Botir", "Karimov")
        b = person("Botir", "Karimov")
        Tree.objects.create(owner=self.owner1, root_person=a, name="T1")
        Tree.objects.create(owner=self.owner2, root_person=b, name="T2")
        score, _ = score_pair(FamilyGraph(), a.id, b.id)
        self.assertLess(score, 45)

    def test_contradictions_rule_out(self):
        a, b = self._two_trees(dict(first="Botir", birth_year="1900"), dict(first="Botir", birth_year="1950"))
        self.assertIsNone(score_pair(FamilyGraph(), a.id, b.id))
        c = person("Botir", gender="erkak")
        d = person("Botir", gender="ayol")
        self.assertIsNone(score_pair(FamilyGraph(), c.id, d.id))

    def test_different_father_costs_points(self):
        a, b = self._two_trees(dict(first="Botir", last="Karimov", birth_year="1950"),
                               dict(first="Botir", last="Karimov", birth_year="1950"))
        same = score_pair(FamilyGraph(), a.id, b.id)[0]
        c, d = self._two_trees(dict(first="Botir", last="Karimov", birth_year="1950"),
                               dict(first="Botir", last="Karimov", birth_year="1950"), fathers=("Ahmad", "Sobir"))
        other = score_pair(FamilyGraph(), c.id, d.id)[0]
        self.assertGreater(same, other + 20)

    def test_family_matching_as_a_family_is_corroborated_and_twins_are_not_crossed(self):
        def build(owner):
            father = person("Ahmad", "Karimov", birth_year="1940")
            husan, hasan = person("Husan", birth_year="2017"), person("Hasan", birth_year="2017")
            family(father=father, children=[husan, hasan])
            Tree.objects.create(owner=owner, root_person=father, name=owner.username)
            return father, husan, hasan

        f1, husan1, hasan1 = build(self.owner1)
        f2, husan2, hasan2 = build(self.owner2)
        run_matching()
        pairs = {c.pair_key: c for c in MatchCandidate.objects.all()}
        self.assertIn(MatchCandidate.key_for(husan1.id, husan2.id), pairs)
        self.assertIn(MatchCandidate.key_for(hasan1.id, hasan2.id), pairs)
        self.assertNotIn(MatchCandidate.key_for(husan1.id, hasan2.id), pairs)   # twin crossed over
        father_pair = pairs[MatchCandidate.key_for(f1.id, f2.id)]
        self.assertIn("relatives", {p["key"] for p in father_pair.breakdown})

    def test_run_matching_skips_connected_people_and_respects_rejections(self):
        a, b = self._two_trees(dict(first="Botir", last="Karimov", birth_year="1950"),
                               dict(first="Botir", last="Karimov", birth_year="1951"))
        run = run_matching()
        self.assertEqual(run.candidates_found, 1)
        cand = MatchCandidate.objects.get()
        cand.status = "rejected"
        cand.save()
        run_matching()
        self.assertEqual(MatchCandidate.objects.get().status, "rejected")


class MergeTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user("boss", password="x", is_staff=True)
        u1 = User.objects.create_user("u1", password="x")
        u2 = User.objects.create_user("u2", password="x")

        # Tree 1: Ahmad + Zuhra -> Botir, Karim
        self.ahmad1, self.zuhra1 = person("Ahmad", "Karimov"), person("Zuhra", gender="ayol")
        self.botir1, self.karim1 = person("Botir", "Karimov", birth_year="1950"), person("Karim")
        family(self.ahmad1, self.zuhra1, [self.botir1, self.karim1])
        self.t1 = Tree.objects.create(owner=u1, root_person=self.botir1, name="Birinchi")

        # Tree 2: Axmad -> Botir (occupation known), Salim; Botir married Nodira -> Aziz
        self.ahmad2 = person("Axmad", "Karimov", death_year="1990")
        self.botir2 = person("Botir", "Karimov", occupation="O'qituvchi")
        self.salim2 = person("Salim")
        family(self.ahmad2, None, [self.botir2, self.salim2])
        self.nodira2, self.aziz2 = person("Nodira", gender="ayol"), person("Aziz")
        family(self.botir2, self.nodira2, [self.aziz2])
        PersonStory.objects.create(person=self.botir2, text="Hikoya")
        self.t2 = Tree.objects.create(owner=u2, root_person=self.botir2, name="Ikkinchi")

    def test_preview_changes_nothing(self):
        before = (Person.objects.count(), Family.objects.count())
        log, merged, trees, error = preview_merge(self.botir1.id, self.botir2.id)
        self.assertIsNone(error)
        self.assertEqual(merged, 2)          # Botir, and the father through the parent family
        self.assertEqual({t["name"] for t in trees}, {"Birinchi", "Ikkinchi"})
        self.assertEqual((Person.objects.count(), Family.objects.count()), before)

    def test_merge_joins_both_graphs_without_losing_anyone(self):
        record = execute_merge(self.botir1.id, self.botir2.id, actor=self.admin)
        self.assertIsInstance(record, MergeRecord)

        self.assertFalse(Person.objects.filter(pk=self.botir2.id).exists())
        self.assertFalse(Person.objects.filter(pk=self.ahmad2.id).exists())   # same father, folded in

        botir = Person.objects.get(pk=self.botir1.id)
        self.assertEqual(botir.occupation, "O'qituvchi")                     # blank field filled
        self.assertEqual(botir.stories.count(), 1)                            # story moved
        ahmad = Person.objects.get(pk=self.ahmad1.id)
        self.assertEqual(ahmad.death_year, "1990")

        siblings = set(botir.child_family.children.values_list("first_name", flat=True))
        self.assertEqual(siblings, {"Botir", "Karim", "Salim"})               # nobody lost
        self.assertEqual(botir.child_family.mother_id, self.zuhra1.id)
        self.assertEqual(botir.spouses()[0][1].first_name, "Nodira")          # marriage moved

        # Both trees now show one connected family, and tree 2 is re-rooted.
        self.t2.refresh_from_db()
        self.assertEqual(self.t2.root_person_id, botir.id)
        from .tree import person_ids_in_tree
        self.assertIn(self.aziz2.id, person_ids_in_tree(self.t1.root_person))

    def test_gender_conflict_is_refused_atomically(self):
        zuhra2 = person("Zuhra", gender="ayol")
        before = Person.objects.count()
        with self.assertRaises(MergeConflict):
            execute_merge(self.botir1.id, zuhra2.id, actor=self.admin)
        self.assertEqual(Person.objects.count(), before)


class AdminPanelAccessTests(TestCase):
    def test_only_staff_can_open_the_panel(self):
        user = User.objects.create_user("plain", password="x")
        self.client.force_login(user)
        self.assertEqual(self.client.get(reverse("boshqaruv:dashboard")).status_code, 404)
        staff = User.objects.create_user("staff", password="x", is_staff=True)
        self.client.force_login(staff)
        self.assertEqual(self.client.get(reverse("boshqaruv:dashboard")).status_code, 200)

    def test_login_is_logged(self):
        User.objects.create_user("someone", password="parol123")
        self.client.post(reverse("login"), {"username": "someone", "password": "parol123"})
        self.assertTrue(ActivityLog.objects.filter(action="login", user__username="someone").exists())


class AdminMergeFlowTests(MergeTests):
    """The whole review path through the panel, on the MergeTests family."""

    def test_panel_merge_needs_confirmation_then_merges_and_logs(self):
        run_matching()
        cand = MatchCandidate.objects.get(pair_key=MatchCandidate.key_for(self.botir1.id, self.botir2.id))
        self.client.force_login(self.admin)
        url = reverse("boshqaruv:match_detail", args=[cand.pk])

        page = self.client.get(url + "?keep=a")
        self.assertContains(page, "Birlashtirish rejasi")
        self.assertContains(page, "bitta oila grafiga ulanadi")       # two different owners

        # Without ticking "I understand" nothing happens.
        self.client.post(url, {"action": "merge", "keep": "a"})
        self.assertTrue(Person.objects.filter(pk=self.botir2.id).exists())

        response = self.client.post(url, {"action": "merge", "keep": "a", "understood": "1"})
        record = MergeRecord.objects.get()
        self.assertRedirects(response, reverse("boshqaruv:merge_detail", args=[record.pk]))
        self.assertFalse(Person.objects.filter(pk=self.botir2.id).exists())
        cand.refresh_from_db()
        self.assertEqual(cand.status, "merged")
        self.assertTrue(ActivityLog.objects.filter(action="admin_merge", user=self.admin).exists())

        # Both owners' maps still render the joined family.
        for tree in (self.t1, self.t2):
            self.client.force_login(tree.owner)
            self.assertEqual(self.client.get(reverse("index", args=[tree.url_key])).status_code, 200)

    def test_reject_is_remembered(self):
        run_matching()
        cand = MatchCandidate.objects.get(pair_key=MatchCandidate.key_for(self.botir1.id, self.botir2.id))
        self.client.force_login(self.admin)
        self.client.post(reverse("boshqaruv:match_detail", args=[cand.pk]), {"action": "reject", "note": "boshqa odam"})
        run_matching()
        cand.refresh_from_db()
        self.assertEqual((cand.status, cand.note), ("rejected", "boshqa odam"))


class MapAndActivityTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("egasi", password="x")
        self.guest = User.objects.create_user("mehmon", password="x")
        self.root = person("Botir", "Karimov")
        self.tree = Tree.objects.create(owner=self.owner, root_person=self.root, name="Oila", visibility="public")

    def test_one_map_page_owner_gets_add_shortcuts_guest_does_not(self):
        self.client.force_login(self.owner)
        page = self.client.get(reverse("index", args=[self.tree.url_key]))
        self.assertContains(page, "Qarindosh qo'shish")
        self.client.force_login(self.guest)
        page = self.client.get(reverse("index", args=[self.tree.url_key]))
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, "Qarindosh qo'shish")
        old = self.client.get(f"/shajara/{self.tree.url_key}/korish/")
        self.assertRedirects(old, reverse("index", args=[self.tree.url_key]), status_code=301)

    def test_plus_tab_returns_to_last_tree_and_news_shows_additions(self):
        self.client.force_login(self.owner)
        self.assertRedirects(self.client.get(reverse("quick_add")),
                             reverse("index", args=[self.tree.url_key]) + "?qosh=1", fetch_redirect_response=False)
        url = reverse("add_relative", args=[self.tree.url_key]) + f"?anchor={self.root.id}&relation=farzand"
        for name in ("Aziz", "Malika"):
            self.client.post(url, {"first_name": name, "gender": "erkak"})
        page = self.client.get(reverse("my_trees"))
        self.assertContains(page, "2 kishi qo&#x27;shdi")
        self.assertContains(page, "Aziz, Malika")
        self.assertContains(self.client.get(reverse("profile")), "pr-tile")
        # someone without a tree is sent to start one
        self.client.force_login(self.guest)
        self.assertRedirects(self.client.get(reverse("quick_add")), reverse("tree_create"), fetch_redirect_response=False)

    def test_identity_fields_are_saved_and_actions_logged(self):
        self.client.force_login(self.owner)
        url = reverse("add_relative", args=[self.tree.url_key]) + f"?anchor={self.root.id}&relation=ota"
        self.client.post(url, {
            "first_name": "Ahmad", "last_name": "Karimov", "patronymic": "Sobirovich",
            "birth_year": "1930", "birth_region": "Samarqand viloyati", "birth_district": "Urgut",
            "birth_village": "Kamangaron", "anchor": self.root.id, "relation": "ota",
        })
        father = Person.objects.get(first_name="Ahmad")
        self.assertEqual((father.patronymic, father.birth_region, father.birth_village),
                         ("Sobirovich", "Samarqand viloyati", "Kamangaron"))
        self.assertEqual(father.birth_place, "Kamangaron, Urgut, Samarqand viloyati")
        entry = ActivityLog.objects.get(action="person_add")
        self.assertEqual((entry.user, entry.tree, entry.person), (self.owner, self.tree, father))

    def test_staff_looking_into_a_private_tree_is_logged(self):
        self.tree.visibility = "private"
        self.tree.save()
        staff = User.objects.create_user("nazoratchi", password="x", is_staff=True)
        self.client.force_login(staff)
        self.assertEqual(self.client.get(reverse("index", args=[self.tree.url_key])).status_code, 200)
        self.assertTrue(ActivityLog.objects.filter(action="admin_view_private", user=staff, tree=self.tree).exists())
        self.client.force_login(self.guest)
        self.assertEqual(self.client.get(reverse("index", args=[self.tree.url_key])).status_code, 403)


class RegionTextTests(TestCase):
    def test_regions_are_recognised_in_free_text(self):
        from .regions import region_from_text
        self.assertEqual(region_from_text("Samarqand, Urgut tumani"), "Samarqand viloyati")
        self.assertEqual(region_from_text("Nukus"), "Qoraqalpog'iston Respublikasi")
        self.assertEqual(region_from_text("Qarshi shahri"), "Qashqadaryo viloyati")
        self.assertEqual(region_from_text("Toshkent"), "Toshkent shahri")
        self.assertEqual(region_from_text("Moskva"), "Boshqa")
        self.assertEqual(region_from_text("Shirinoy"), "")


class UnifiedTreeTests(MergeTests):
    """The virtual merge on the MergeTests family: two trees, one Botir."""

    def test_unified_graph_merges_virtually_and_touches_nothing(self):
        from .unified import UnifiedGraph
        run_matching()
        before = (Person.objects.count(), Family.objects.count())
        u = UnifiedGraph(min_score=45)
        self.assertEqual((Person.objects.count(), Family.objects.count()), before)   # nothing written

        botir = u.of[self.botir1.id]
        self.assertEqual(botir, u.of[self.botir2.id])                                # same individual
        self.assertEqual(u.of[self.ahmad1.id], u.of[self.ahmad2.id])                 # father follows by structure
        self.assertEqual(u.conflicts, [])
        network = u.family_networks()[0]
        self.assertEqual(len(network["trees"]), 2)
        self.assertEqual(network["duplicates"], 2)
        board = u.board(network["key"])
        names = {p.first_name for p in board["people"]}
        self.assertTrue({"Botir", "Karim", "Salim", "Nodira", "Aziz", "Zuhra"} <= names)

    def test_rejected_match_is_never_merged_virtually(self):
        from .unified import UnifiedGraph
        run_matching()
        MatchCandidate.objects.update(status="rejected")
        u = UnifiedGraph(min_score=45)
        self.assertNotEqual(u.of[self.botir1.id], u.of[self.botir2.id])

    def test_map_and_unified_pages_are_staff_only(self):
        from .unified import UnifiedGraph
        run_matching()
        self.botir1.birth_region = "Samarqand viloyati"
        self.botir1.save()
        key = UnifiedGraph(70).family_networks()[0]["key"]
        urls = [reverse("boshqaruv:map"), reverse("boshqaruv:unified"),
                reverse("boshqaruv:unified_board", args=[key]),
                reverse("boshqaruv:unified_person", args=[self.botir1.id])]
        self.client.force_login(self.t1.owner)
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 404, url)
        self.client.force_login(self.admin)
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 200, url)
        page = self.client.get(reverse("boshqaruv:map"))
        samarqand = page.context["map_data"]["rows"]["Samarqand viloyati"]
        self.assertEqual((samarqand["people"], samarqand["trees"]), (1, 1))   # Botir and the tree rooted in him
        live = self.client.get(reverse("boshqaruv:map_live")).json()
        self.assertEqual(live["total"], 2)                                      # the owner tried, the admin is here
        self.client.force_login(self.t1.owner)
        self.assertEqual(self.client.get(reverse("boshqaruv:map_live")).status_code, 404)

    def test_user_region_is_saved_from_registration(self):
        self.client.post(reverse("register"), {
            "first_name": "Ali", "username": "ali_uz", "region": "Andijon viloyati",
            "password1": "kuchli-parol9", "password2": "kuchli-parol9",
        })
        from .models import UserProfile
        self.assertEqual(UserProfile.objects.get(user__username="ali_uz").region, "Andijon viloyati")


class TreeLayoutTests(TestCase):
    """Saving the card arrangement from the map."""

    def setUp(self):
        from .models import Family, Person, Tree
        self.owner = User.objects.create_user("layout_owner", password="pw-12345678")
        self.other = User.objects.create_user("layout_other", password="pw-12345678")
        self.father = Person.objects.create(first_name="Ota", last_name="X", gender="erkak")
        fam = Family.objects.create(father=self.father)
        self.child = Person.objects.create(first_name="Bola", last_name="X", gender="erkak", child_family=fam)
        self.stranger = Person.objects.create(first_name="Begona", last_name="Y", gender="erkak")
        self.tree = Tree.objects.create(owner=self.owner, root_person=self.child, name="T")
        self.url = reverse("tree_layout", args=[self.tree.url_key])

    def post(self, payload):
        return self.client.post(self.url, data=json.dumps(payload), content_type="application/json")

    def test_owner_saves_only_people_of_the_tree(self):
        self.client.force_login(self.owner)
        r = self.post({"positions": {
            str(self.father.id): [10, 20.26], str(self.child.id): [30, 90],
            str(self.stranger.id): [1, 1], "abc": [1, 1], str(self.father.id) + "0": [1, 1],
        }})
        self.assertEqual(r.status_code, 200)
        self.tree.refresh_from_db()
        self.assertEqual(self.tree.layout, {str(self.father.id): [10, 20.3], str(self.child.id): [30, 90]})
        page = self.client.get(reverse("index", args=[self.tree.url_key]))
        self.assertContains(page, 'id="layout-data"')
        self.assertContains(page, "data-layout-url")

    def test_bad_values_are_dropped_and_empty_clears(self):
        self.client.force_login(self.owner)
        self.post({"positions": {str(self.child.id): ["1", 2], str(self.father.id): [True, 2]}})
        self.tree.refresh_from_db()
        self.assertEqual(self.tree.layout, {})
        self.assertEqual(self.post({"positions": []}).status_code, 400)
        self.assertEqual(self.client.post(self.url, data="nope", content_type="application/json").status_code, 400)

    def test_only_the_owner_may_save(self):
        self.client.force_login(self.other)
        self.assertEqual(self.post({"positions": {}}).status_code, 403)
        self.client.logout()
        self.assertEqual(self.post({"positions": {}}).status_code, 302)
        self.assertEqual(self.client.get(self.url).status_code, 302)


class SharedTreeTests(TestCase):
    """One person starts a tree, relatives join by link and build it together."""

    def setUp(self):
        from .models import Family, Person, Tree
        self.owner = User.objects.create_user("sh_owner", password="pw-12345678")
        self.relative = User.objects.create_user("sh_relative", password="pw-12345678")
        self.stranger = User.objects.create_user("sh_stranger", password="pw-12345678")
        self.grandpa = Person.objects.create(first_name="Karim", last_name="Aliyev", gender="erkak", added_by=self.owner)
        fam = Family.objects.create(father=self.grandpa)
        self.me = Person.objects.create(first_name="Siddiq", last_name="Aliyev", gender="erkak",
                                        child_family=fam, added_by=self.owner)
        self.tree = Tree.objects.create(owner=self.owner, root_person=self.me, name="Aliyevlar")
        self.key = self.tree.url_key

    def make_invite(self, role="muharrir"):
        self.client.force_login(self.owner)
        r = self.client.post(reverse("invite_create", args=[self.key]), {"role": role, "ttl": "7"})
        self.assertEqual(r.status_code, 302)
        self.client.logout()
        from .models import TreeInvite
        return TreeInvite.objects.filter(tree=self.tree).first()

    def test_private_tree_is_closed_until_joining(self):
        self.client.force_login(self.relative)
        self.assertEqual(self.client.get(reverse("index", args=[self.key])).status_code, 403)
        self.assertEqual(self.client.get(reverse("tree_members", args=[self.key])).status_code, 403)

    def test_invite_flow_signed_out_then_join(self):
        invite = self.make_invite("muharrir")
        url = reverse("invite_accept", args=[invite.token])
        page = self.client.get(url)
        self.assertContains(page, "Aliyevlar")
        self.assertContains(page, f"next={url}")
        self.client.force_login(self.relative)
        self.assertContains(self.client.get(url), "Qo'shilish")
        r = self.client.post(url)
        self.assertRedirects(r, reverse("index", args=[self.key]), fetch_redirect_response=False)
        from .models import TreeInvite, TreeMember
        member = TreeMember.objects.get(tree=self.tree, user=self.relative)
        self.assertEqual(member.role, "muharrir")
        self.assertEqual(TreeInvite.objects.get(pk=invite.pk).uses, 1)
        # joining twice changes nothing
        self.client.post(url)
        self.assertEqual(TreeMember.objects.filter(tree=self.tree).count(), 1)
        # the tree now shows up on the start page (stories row) and on the profile
        self.assertContains(self.client.get(reverse("my_trees")), reverse("index", args=[self.key]))
        self.assertContains(self.client.get(reverse("profile")), "Menga ulashilganlar")

    def test_personal_invite_from_a_card_binds_the_new_member_to_it(self):
        from unittest import mock
        from .models import Person, TelegramAccount, TreeInvite, TreeMember
        dad = Person.objects.create(first_name="Sobir", last_name="Aliyev", gender="erkak",
                                    child_family=self.me.child_family, added_by=self.owner)
        TelegramAccount.objects.create(user=self.owner, telegram_id=555)
        person_url = reverse("person_detail", args=[self.key, dad.id])
        invite_page = reverse("person_invite", args=[self.key, dad.id])

        # strangers and viewers can't invite; the button is on the card for the owner
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.post(invite_page).status_code, 403)
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(person_url), "Sobirni taklif qilish")
        self.assertNotContains(self.client.get(reverse("person_detail", args=[self.key, self.me.id])),
                               reverse("person_invite", args=[self.key, self.me.id]))   # the root person is the owner
        self.client.post(invite_page)
        self.client.post(invite_page)                                   # pressing again reuses the link
        invite = TreeInvite.objects.get(tree=self.tree)
        self.assertEqual(invite.person, dad)
        page = self.client.get(invite_page)
        self.assertContains(page, "Assalomu alaykum, Sobir!")
        self.assertContains(page, "https://t.me/share/url?url=")
        self.assertContains(page, invite.token)
        # personal links don't use up the owner's limit of general links
        self.assertContains(self.client.get(reverse("tree_members", args=[self.key])), "<b>Sobir</b> uchun")

        accept = reverse("invite_accept", args=[invite.token])
        self.client.force_login(self.relative)
        self.assertContains(self.client.get(accept), "Sobir Aliyev</b> sifatida qo'shilasiz")
        with mock.patch("shajara.messaging.send_one", return_value=("sent", "")) as sent:
            r = self.client.post(accept)
        self.assertRedirects(r, reverse("index", args=[self.key]), fetch_redirect_response=False)
        # one plain welcome on the map, only the first time; no «create your tree» guide
        tree_page = self.client.get(reverse("index", args=[self.key]))
        self.assertContains(tree_page, "Xush kelibsiz, Sobir!")
        self.assertContains(tree_page, "Turmush o'rtog'ingizni")
        self.assertNotContains(tree_page, "otasini qo'shing")             # the ancestors are the owner's part
        self.assertNotContains(self.client.get(reverse("index", args=[self.key])), "Xush kelibsiz, Sobir!")
        from .models import UserProfile
        self.assertTrue(UserProfile.objects.get(user=self.relative).tour_done)
        home = self.client.get(reverse("my_trees"))
        self.assertContains(home, "Siz shu oila shajarasidasiz")
        self.assertContains(self.client.get(person_url), "Bu sizning kartangiz")
        member = TreeMember.objects.get(tree=self.tree, user=self.relative)
        self.assertEqual(member.person, dad)
        self.assertEqual(member.role, "muharrir")
        self.assertEqual(sent.call_args.args[0], 555)
        self.assertIn("Sobir Aliyev", sent.call_args.args[1])
        # now the card is taken: no more invite button, it says who is there
        self.client.force_login(self.owner)
        page = self.client.get(person_url)
        self.assertNotContains(page, "Sobirni taklif qilish")
        self.assertContains(page, "@sh_relative")
        # a second person opening the same link joins, but the card stays the first one's
        self.client.force_login(self.stranger)
        self.client.post(accept)
        self.assertIsNone(TreeMember.objects.get(tree=self.tree, user=self.stranger).person)

    def test_who_has_not_come_yet_panel(self):
        from .models import Family, Person, TreeInvite, TreeMember
        uncle = Person.objects.create(first_name="Anvar", last_name="Aliyev", gender="erkak", birth_year="1960",
                                      child_family=self.me.child_family, added_by=self.owner)
        Person.objects.create(first_name="Marhum", gender="erkak", death_year="1999",
                              child_family=self.me.child_family, added_by=self.owner)
        kid_fam = Family.objects.create(father=self.me)
        Person.objects.create(first_name="Kichkina", gender="ayol", birth_year="2019",
                              child_family=kid_fam, added_by=self.owner)
        members_url = reverse("tree_members", args=[self.key])
        self.client.force_login(self.owner)
        page = self.client.get(members_url)
        self.assertContains(page, "Kim hali kelmadi")
        waiting = [w["person"].first_name for w in page.context["waiting"]]
        self.assertEqual(sorted(waiting), ["Anvar", "Karim"])        # no root, no deceased, no children
        self.assertContains(page, reverse("person_invite", args=[self.key, uncle.id]))
        self.assertContains(page, "Oilasi hali kiritilmagan")
        # the map card offers the same, with a button each
        tree_page = self.client.get(reverse("index", args=[self.key]))
        self.assertContains(tree_page, "Ular o'z shoxini o'zi to'ldira oladi")
        self.assertContains(tree_page, reverse("person_invite", args=[self.key, uncle.id]))
        # invited: still listed (to resend), but last, and gone from the map card
        self.client.post(reverse("person_invite", args=[self.key, uncle.id]))
        page = self.client.get(members_url)
        self.assertEqual(page.context["waiting"][-1]["person"], uncle)
        self.assertContains(page, "taklif yuborilgan")
        self.assertNotContains(self.client.get(reverse("index", args=[self.key])),
                               reverse("person_invite", args=[self.key, uncle.id]))
        # joined: off the list; a viewer sees the list without buttons
        TreeMember.objects.create(tree=self.tree, user=self.relative, role="kuzatuvchi", person=uncle)
        self.client.force_login(self.relative)
        page = self.client.get(members_url)
        self.assertEqual([w["person"].first_name for w in page.context["waiting"]], ["Karim"])
        self.assertNotContains(page, reverse("person_invite", args=[self.key, self.grandpa.id]))
        self.assertEqual(TreeInvite.objects.count(), 1)

    def test_editor_may_invite_but_not_for_the_dead(self):
        from .models import Person, TreeInvite, TreeMember
        TreeMember.objects.create(tree=self.tree, user=self.relative, role="muharrir")
        self.client.force_login(self.relative)
        self.client.post(reverse("person_invite", args=[self.key, self.grandpa.id]))
        self.assertEqual(TreeInvite.objects.get().created_by, self.relative)
        late = Person.objects.create(first_name="Marhum", gender="erkak", death_year="1990",
                                     child_family=self.me.child_family, added_by=self.owner)
        self.client.post(reverse("person_invite", args=[self.key, late.id]))
        self.assertEqual(TreeInvite.objects.count(), 1)
        self.assertNotContains(self.client.get(reverse("person_detail", args=[self.key, late.id])),
                               reverse("person_invite", args=[self.key, late.id]))

    def test_editor_builds_but_cannot_manage(self):
        from .models import Person, TreeMember
        TreeMember.objects.create(tree=self.tree, user=self.relative, role="muharrir")
        self.client.force_login(self.relative)
        page = self.client.get(reverse("index", args=[self.key]))
        self.assertContains(page, "data-add-url")
        r = self.client.post(
            reverse("add_relative", args=[self.key]) + f"?anchor={self.me.id}&relation=farzand",
            {"first_name": "Nevara", "last_name": "Aliyev", "gender": "erkak"},
        )
        self.assertEqual(r.status_code, 302)
        kid = Person.objects.get(first_name="Nevara")
        self.assertEqual(kid.added_by, self.relative)
        # may take back what they added, not what the owner added
        self.assertEqual(self.client.post(reverse("person_delete", args=[self.key, self.grandpa.id])).status_code, 403)
        self.assertEqual(self.client.post(reverse("person_delete", args=[self.key, kid.id])).status_code, 302)
        # owner-only pages
        self.assertEqual(self.client.get(reverse("tree_settings", args=[self.key])).status_code, 403)
        self.assertEqual(self.client.get(reverse("tree_export", args=[self.key])).status_code, 403)
        self.assertEqual(self.client.post(reverse("invite_create", args=[self.key]), {"role": "muharrir", "ttl": "7"}).status_code, 403)

    def test_viewer_only_looks(self):
        from .models import TreeMember
        TreeMember.objects.create(tree=self.tree, user=self.relative, role="kuzatuvchi")
        self.client.force_login(self.relative)
        page = self.client.get(reverse("index", args=[self.key]))
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, "data-add-url")
        r = self.client.get(reverse("add_relative", args=[self.key]) + f"?anchor={self.me.id}&relation=farzand")
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.client.get(reverse("person_edit", args=[self.key, self.me.id])).status_code, 403)

    def test_owner_changes_role_removes_and_member_leaves(self):
        from .models import TreeMember
        m = TreeMember.objects.create(tree=self.tree, user=self.relative, role="muharrir")
        other = TreeMember.objects.create(tree=self.tree, user=self.stranger, role="kuzatuvchi")
        update = reverse("member_update", args=[self.key, m.pk])

        self.client.force_login(self.stranger)       # a member can't manage others
        self.assertEqual(self.client.post(update, {"action": "remove"}).status_code, 403)

        self.client.force_login(self.owner)
        self.client.post(update, {"action": "role", "role": "kuzatuvchi"})
        m.refresh_from_db()
        self.assertEqual(m.role, "kuzatuvchi")
        self.client.post(update, {"action": "remove"})
        self.assertFalse(TreeMember.objects.filter(pk=m.pk).exists())

        self.client.force_login(self.stranger)
        r = self.client.post(reverse("member_update", args=[self.key, other.pk]), {"action": "leave"})
        self.assertRedirects(r, reverse("my_trees"))
        self.assertFalse(TreeMember.objects.filter(pk=other.pk).exists())

    def test_revoked_or_expired_invite_is_dead(self):
        from datetime import timedelta
        from django.utils import timezone
        invite = self.make_invite()
        invite.revoked = True
        invite.save()
        self.client.force_login(self.relative)
        url = reverse("invite_accept", args=[invite.token])
        self.assertEqual(self.client.get(url).status_code, 410)
        self.assertEqual(self.client.post(url).status_code, 410)
        invite.revoked = False
        invite.expires_at = timezone.now() - timedelta(minutes=1)
        invite.save()
        self.assertEqual(self.client.post(url).status_code, 410)
        from .models import TreeMember
        self.assertFalse(TreeMember.objects.filter(tree=self.tree).exists())

    def test_register_with_role_returns_to_invite(self):
        invite = self.make_invite("kuzatuvchi")
        url = reverse("invite_accept", args=[invite.token])
        r = self.client.post(reverse("register"), {
            "first_name": "Yangi", "username": "yangi_talaba", "role": "talaba",
            "password1": "pw-12345678", "password2": "pw-12345678", "next": url,
        })
        self.assertRedirects(r, url)
        self.assertEqual(User.objects.get(username="yangi_talaba").profile.role, "talaba")
        # an outside address is ignored
        self.client.logout()
        r = self.client.post(reverse("register"), {
            "first_name": "Boshqa", "username": "boshqa_user",
            "password1": "pw-12345678", "password2": "pw-12345678", "next": "https://evil.example/",
        })
        self.assertRedirects(r, reverse("my_trees"))

    def test_member_says_who_they_are_and_the_guide_follows(self):
        from .models import Family, Person, TreeMember
        member = TreeMember.objects.create(tree=self.tree, user=self.relative, role="muharrir")
        # a cousin: grandpa's other son's son
        uncle = Person.objects.create(first_name="Rahim", gender="erkak", child_family=self.me.child_family)
        ufam = Family.objects.create(father=uncle)
        cousin = Person.objects.create(first_name="Jasur", gender="erkak", child_family=ufam)
        self.client.force_login(self.relative)
        index = reverse("index", args=[self.key])
        page = self.client.get(index)
        self.assertContains(page, "Shajarada siz kimsiz?")
        self.assertNotContains(page, 'data-tour="start-next"')

        whoami = reverse("tree_whoami", args=[self.key])
        # the root belongs to the owner; outsiders' people are refused
        self.client.post(whoami, {"person": self.me.id})
        stranger = Person.objects.create(first_name="Begona", gender="erkak")
        self.client.post(whoami, {"person": stranger.id})
        member.refresh_from_db()
        self.assertIsNone(member.person_id)

        self.assertRedirects(self.client.post(whoami, {"person": cousin.id}), index, fetch_redirect_response=False)
        member.refresh_from_db()
        self.assertEqual(member.person_id, cousin.id)
        page = self.client.get(index)
        self.assertContains(page, "Jasur, o&#x27;z oilangizni qo&#x27;shing")
        self.assertContains(page, f"anchor={cousin.id}&amp;relation=akauka")
        self.assertContains(page, 'class="leaf-me"')
        # «Otangizni qo'shamiz» on the form now means the cousin's own father
        form = self.client.get(reverse("add_relative", args=[self.key]) + f"?anchor={cousin.id}&relation=turmush")
        self.assertContains(form, "Turmush o&#x27;rtog&#x27;ingizni qo&#x27;shamiz")

    def test_member_missing_from_tree_adds_themselves(self):
        from .models import Person, TreeMember
        member = TreeMember.objects.create(tree=self.tree, user=self.relative, role="muharrir")
        self.client.force_login(self.relative)
        r = self.client.post(reverse("tree_whoami", args=[self.key]), {"person": self.grandpa.id, "action": "child"})
        add = reverse("add_relative", args=[self.key])
        self.assertRedirects(r, f"{add}?anchor={self.grandpa.id}&relation=farzand&men=1", fetch_redirect_response=False)
        self.assertContains(self.client.get(r["Location"]), "Kimni qo'shyapsiz?")
        self.client.post(add, {"anchor": self.grandpa.id, "relation": "farzand", "men": "1",
                               "first_name": "Nodir", "gender": "erkak"})
        member.refresh_from_db()
        nodir = Person.objects.get(first_name="Nodir")
        self.assertEqual(member.person_id, nodir.id)
        self.assertEqual(nodir.child_family.father_id, self.grandpa.id)
        # a viewer may name their card but not add people
        viewer = User.objects.create_user("sh_viewer", password="pw-12345678")
        TreeMember.objects.create(tree=self.tree, user=viewer, role="kuzatuvchi")
        self.client.force_login(viewer)
        self.client.post(reverse("tree_whoami", args=[self.key]), {"person": self.grandpa.id, "action": "child"})
        self.assertFalse(Person.objects.filter(added_by=viewer).exists())

    def test_owner_locks_people_editors_cannot_change_them(self):
        from .models import Person, TreeMember
        TreeMember.objects.create(tree=self.tree, user=self.relative, role="muharrir")
        lock_url = reverse("person_lock", args=[self.key, self.grandpa.id])
        # only the owner locks
        self.client.force_login(self.relative)
        self.assertEqual(self.client.post(lock_url, {"lock": "1"}).status_code, 403)
        self.client.force_login(self.owner)
        self.client.post(lock_url, {"lock": "1"})
        self.grandpa.refresh_from_db()
        self.assertTrue(self.grandpa.locked)

        self.client.force_login(self.relative)
        edit = reverse("person_edit", args=[self.key, self.grandpa.id])
        self.assertEqual(self.client.get(edit).status_code, 403)
        self.assertEqual(self.client.post(edit, {"first_name": "Buzilgan", "gender": "erkak"}).status_code, 403)
        self.grandpa.refresh_from_db()
        self.assertEqual(self.grandpa.first_name, "Karim")
        add = reverse("add_relative", args=[self.key])
        self.assertEqual(self.client.get(f"{add}?anchor={self.grandpa.id}&relation=ota").status_code, 403)
        self.assertEqual(self.client.get(f"{add}?anchor={self.grandpa.id}&relation=turmush").status_code, 403)
        # children and memories are still welcome
        self.assertEqual(self.client.get(f"{add}?anchor={self.grandpa.id}&relation=farzand").status_code, 200)
        page = self.client.get(reverse("person_detail", args=[self.key, self.grandpa.id]))
        self.assertContains(page, "Qulflangan")
        self.assertContains(page, "qulflagan")
        self.assertNotContains(page, edit)
        # an editor's own addition, once locked, cannot be deleted by them either
        mine = Person.objects.create(first_name="Meniki", gender="erkak", added_by=self.relative,
                                     child_family=self.me.child_family, locked=True)
        self.client.post(reverse("person_delete", args=[self.key, mine.id]))
        self.assertTrue(Person.objects.filter(pk=mine.pk).exists())
        # the owner still edits freely
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(edit).status_code, 200)

    def test_member_adds_parent_first_then_themselves(self):
        from .models import Person, TreeMember
        member = TreeMember.objects.create(tree=self.tree, user=self.relative, role="muharrir")
        self.client.force_login(self.relative)
        add = reverse("add_relative", args=[self.key])
        r = self.client.post(add, {"anchor": self.grandpa.id, "relation": "farzand", "men": "1", "who": "parent",
                                   "first_name": "Rahim", "gender": "erkak"})
        rahim = Person.objects.get(first_name="Rahim")
        self.assertRedirects(r, f"{add}?anchor={rahim.id}&relation=farzand&men=1", fetch_redirect_response=False)
        member.refresh_from_db()
        self.assertIsNone(member.person_id)            # the parent is not «me»
        self.client.post(add, {"anchor": rahim.id, "relation": "farzand", "men": "1", "who": "me",
                               "first_name": "Jasur", "gender": "erkak"})
        member.refresh_from_db()
        self.assertEqual(member.person.first_name, "Jasur")
        self.assertEqual(member.person.child_family.father_id, rahim.id)

    def test_stories_written_edited_and_deleted(self):
        from .models import PersonStory, TreeMember
        TreeMember.objects.create(tree=self.tree, user=self.relative, role="kuzatuvchi")
        page_url = reverse("person_detail", args=[self.key, self.grandpa.id])
        add = reverse("add_story", args=[self.key, self.grandpa.id])
        # outsiders cannot write; a viewer member can
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.post(add, {"text": "Begona"}).status_code, 403)
        self.client.force_login(self.relative)
        self.client.post(add, {"title": "Bog'", "when": "1975", "text": "Bobom bog' ekkan.\nHar kuni sug'organ."})
        story = PersonStory.objects.get(person=self.grandpa)
        self.assertEqual((story.title, story.when, story.author), ("Bog'", "1975", self.relative))
        page = self.client.get(page_url)
        self.assertContains(page, "Bog&#x27;")
        self.assertContains(page, "<p>Bobom bog&#x27; ekkan.<br>Har kuni sug&#x27;organ.</p>", html=True)
        edit = reverse("story_edit", args=[self.key, self.grandpa.id, story.id])
        delete = reverse("story_delete", args=[self.key, self.grandpa.id, story.id])
        # only the author edits; the owner may delete
        self.client.force_login(self.owner)
        self.assertEqual(self.client.post(edit, {"text": "Buzildi"}).status_code, 403)
        self.client.force_login(self.relative)
        self.client.post(edit, {"title": "Bobomning bog'i", "when": "1975", "text": "Yangi matn"})
        story.refresh_from_db()
        self.assertEqual((story.title, story.text), ("Bobomning bog'i", "Yangi matn"))
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.post(delete).status_code, 403)
        self.client.force_login(self.owner)
        self.client.post(delete)
        self.assertFalse(PersonStory.objects.exists())

    def test_archive_import_trusts_nothing_in_the_file(self):
        from io import BytesIO
        from .models import Person, PersonStory
        self.client.force_login(self.relative)
        evil = {
            "root_key": "p1",
            "people": [
                {"key": "p1", "first_name": "A" * 500, "gender": "boshqa", "birth_date": "emas",
                 "birth_region": "Mars", "bio": {"x": 1},
                 "stories": [{"author": "sh_owner", "text": "Soxta"}, {"author": "sh_relative", "text": "Meniki"}]},
                "buzuq", {"key": 5},
            ],
            "families": [{"key": "f1", "father_key": "p1"}, "buzuq"],
        }
        upload = BytesIO(json.dumps(evil).encode())
        upload.name = "arxiv.json"
        r = self.client.post(reverse("tree_import_create"), {"tree_name": "Tiklangan", "kind": "oilaviy",
                                                             "visibility": "private", "backup_file": upload})
        self.assertEqual(r.status_code, 302)
        p = Person.objects.get(added_by=self.relative)
        self.assertEqual((len(p.first_name), p.gender, p.birth_date, p.birth_region, p.bio), (100, "erkak", None, "", ""))
        authors = dict(PersonStory.objects.filter(person=p).values_list("text", "author__username"))
        self.assertEqual(authors, {"Soxta": None, "Meniki": "sh_relative"})   # never credited to someone else
        # the archive download is the owner's only, and named as an archive
        self.client.force_login(self.owner)
        r = self.client.get(reverse("tree_export", args=[self.key]))
        self.assertIn("-arxiv-", r["Content-Disposition"])
        self.client.force_login(self.relative)
        self.assertEqual(self.client.get(reverse("tree_export", args=[self.key])).status_code, 403)

    def test_archive_import_brings_pictures_and_makes_a_vintage_book(self):
        import base64
        from io import BytesIO
        from PIL import Image
        from .models import Person, Tree
        buf = BytesIO()
        Image.new("RGB", (60, 80), "#b08a5a").save(buf, format="PNG")
        png = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
        archive = {
            "root_key": "nevara",
            "people": [
                {"key": "bobo", "first_name": "Karim", "gender": "erkak", "birth_year": "1900", "photo": png,
                 "bio": "Bog‘bon bo‘lgan. " * 20,
                 "stories": [{"title": "Bog‘", "when": "1925", "text": "Bobo bog‘ ekdi. " * 20,
                              "photos": [{"image": png, "caption": "Bog‘", "when": "1925"}, {"image": "data:image/png;base64,!!"}]}],
                 "photos": [{"image": png, "caption": "Hovli"}, {"image": "emas"}]},
                {"key": "ota", "first_name": "Ali", "gender": "erkak", "birth_year": "1930", "child_family_key": "f1"},
                {"key": "amaki", "first_name": "Vali", "gender": "erkak", "birth_year": "1934", "child_family_key": "f1",
                 "bio": "Usta bo‘lgan."},
                {"key": "nevara", "first_name": "Jasur", "gender": "erkak", "birth_year": "1960", "child_family_key": "f2"},
            ],
            "families": [{"key": "f1", "father_key": "bobo"}, {"key": "f2", "father_key": "ota"}],
        }
        upload = BytesIO(json.dumps(archive).encode())
        upload.name = "arxiv.json"
        self.client.force_login(self.relative)
        r = self.client.post(reverse("tree_import_create"), {"tree_name": "Rasmli", "kind": "oilaviy",
                                                             "visibility": "private", "backup_file": upload})
        self.assertEqual(r.status_code, 302)
        bobo = Person.objects.get(first_name="Karim", added_by=self.relative)
        self.assertTrue(bobo.photo)
        # the broken pictures are skipped, the good ones re-encoded as JPEG
        self.assertEqual(bobo.photos.count(), 2)
        self.assertEqual(bobo.photos.filter(story__isnull=False).count(), 1)
        self.assertTrue(all(ph.image.name.endswith(".jpg") for ph in bobo.photos.all()))

        from pypdf import PdfReader
        tree = Tree.objects.get(name="Rasmli")
        r = self.client.get(reverse("tree_pdf", args=[tree.url_key]) + "?uslub=vintage")
        self.assertEqual(r.status_code, 200)
        text = "".join(p.extract_text() or "" for p in PdfReader(BytesIO(r.content)).pages)
        # Each person is described by their own immediate family (self-contained,
        # not framed around one "main person"), plus the chronicle and index of names.
        for expected in ("Otasi — Karim", "Otasi — Ali", "Yilnoma", "ko‘rsatkichi", "Vali"):
            self.assertIn(expected, text.replace("ʻ", "‘"))
        # the book no longer ties everyone to a single root person
        for absent in ("Jasurning bobosi", "ga nisbatan", "bosh shaxs"):
            self.assertNotIn(absent, text.replace("ʻ", "‘"))
        # (the pictures are alike, and the PDF stores alike pictures once)
        self.assertGreaterEqual(r.content.count(b"/Subtype /Image"), 2)

    def test_owner_locks_whole_tree_at_once(self):
        from .models import Person
        self.client.force_login(self.owner)
        self.client.post(reverse("tree_lock", args=[self.key]), {"scope": "hammasi", "lock": "1"})
        self.assertEqual(Person.objects.filter(pk__in=[self.me.id, self.grandpa.id], locked=True).count(), 2)
        self.assertContains(self.client.get(reverse("tree_settings", args=[self.key])), "<b>2</b> / 2")
        self.client.post(reverse("tree_lock", args=[self.key]), {"scope": "hammasi", "lock": "0"})
        self.assertFalse(Person.objects.filter(locked=True).exists())
        self.client.force_login(self.relative)
        self.assertEqual(self.client.post(reverse("tree_lock", args=[self.key]),
                                         {"scope": "hammasi", "lock": "1"}).status_code, 403)

    def test_family_tree_has_book_instead_of_test(self):
        self.client.force_login(self.owner)
        page = self.client.get(reverse("index", args=[self.key]))
        self.assertNotContains(page, reverse("tree_quiz", args=[self.key]))
        self.assertContains(page, "Oila kitobi (PDF)")
        self.assertContains(page, f'href="{reverse("tree_pdf", args=[self.key])}"')


class LearningTreeTests(TestCase):
    """Learning trees: kind and subject, the library, and the self-test."""

    def setUp(self):
        from .models import Family, Person, Tree
        self.teacher = User.objects.create_user("ustoz", password="pw-12345678")
        self.student = User.objects.create_user("oquvchi", password="pw-12345678")
        temur = Person.objects.create(first_name="Amir", last_name="Temur", gender="erkak", birth_year="1336",
                                      occupation="Hukmdor")
        wife = Person.objects.create(first_name="Saroymulk", last_name="xonim", gender="ayol")
        fam = Family.objects.create(father=temur, mother=wife)
        shohruh = Person.objects.create(first_name="Shohruh", gender="erkak", birth_year="1377",
                                        occupation="Hukmdor", child_family=fam)
        Person.objects.create(first_name="Mironshoh", gender="erkak", birth_year="1366", child_family=fam)
        fam2 = Family.objects.create(father=shohruh)
        Person.objects.create(first_name="Ulug'bek", gender="erkak", birth_year="1394",
                              occupation="Astronom", child_family=fam2)
        self.root = temur
        self.tree = Tree.objects.create(owner=self.teacher, root_person=temur, name="Temuriylar",
                                        kind="talimiy", subject="Tarix", visibility="public")

    def test_create_learning_tree(self):
        from .models import Tree
        self.client.force_login(self.teacher)
        r = self.client.post(reverse("tree_create"), {
            "kind": "talimiy", "tree_name": "Shayboniylar", "subject": "O'zbekiston tarixi", "era": "XVI asr",
            "description": "", "visibility": "private", "first_name": "Muhammad", "last_name": "Shayboniy",
            "gender": "erkak",
        })
        tree = Tree.objects.get(name="Shayboniylar")
        self.assertRedirects(r, reverse("index", args=[tree.url_key]))
        self.assertEqual((tree.kind, tree.subject, tree.era), ("talimiy", "O'zbekiston tarixi", "XVI asr"))

    def test_library_tabs_and_search(self):
        self.client.force_login(self.student)
        page = self.client.get(reverse("public_trees"))
        self.assertContains(page, "Temuriylar")
        self.assertNotContains(self.client.get(reverse("public_trees") + "?tur=oilaviy"), "Temuriylar")
        self.assertContains(self.client.get(reverse("public_trees") + "?q=Amir"), "Temuriylar")
        self.assertNotContains(self.client.get(reverse("public_trees") + "?q=Bobur"), "pf-tree is-talimiy")

    def test_quiz_questions_come_from_the_tree(self):
        import random
        from .quiz import build_quiz
        questions = build_quiz(self.root, random.Random(4))
        self.assertGreaterEqual(len(questions), 6)
        for q in questions:
            self.assertTrue(2 <= len(q["options"]) <= 4)
            self.assertEqual(len(set(q["options"])), len(q["options"]))
            self.assertIn(q["answer"], range(len(q["options"])))
        by_text = {q["text"]: q for q in questions}
        father_q = by_text.get("Ulug'bekning otasi kim?")
        if father_q:
            self.assertEqual(father_q["options"][father_q["answer"]], "Shohruh")

    def test_quiz_grades_on_the_server_and_records_the_score(self):
        from .models import QuizAttempt
        self.client.force_login(self.student)
        page = self.client.get(reverse("tree_quiz", args=[self.tree.url_key]))
        self.assertEqual(page.status_code, 200)
        state = self.client.session[f"quiz:{self.tree.pk}"]
        self.assertNotIn('"answer"', page.content.decode())
        answer_url = reverse("tree_quiz_answer", args=[self.tree.url_key])
        total = len(state["answers"])
        for i, right in enumerate(state["answers"]):
            choice = right if i % 2 == 0 else (right + 1) % 2
            r = self.client.post(answer_url, data=json.dumps({"q": i, "choice": choice}), content_type="application/json")
            self.assertEqual(r.json()["correct"], right)
        # changing a locked-in answer doesn't help
        r = self.client.post(answer_url, data=json.dumps({"q": 1, "choice": state["answers"][1]}),
                             content_type="application/json")
        attempt = QuizAttempt.objects.get(tree=self.tree, user=self.student)
        self.assertEqual(attempt.total, total)
        self.assertEqual(attempt.score, (total + 1) // 2)
        self.assertEqual(r.json()["score"], attempt.score)

        # the teacher sees it once the student is in the class
        from .models import TreeMember
        TreeMember.objects.create(tree=self.tree, user=self.student, role="kuzatuvchi")
        self.client.force_login(self.teacher)
        self.assertContains(self.client.get(reverse("tree_members", args=[self.tree.url_key])), "Test:")

    def test_private_learning_tree_quiz_needs_access(self):
        self.tree.visibility = "private"
        self.tree.save()
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(reverse("tree_quiz", args=[self.tree.url_key])).status_code, 403)
        r = self.client.post(reverse("tree_quiz_answer", args=[self.tree.url_key]),
                             data=json.dumps({"q": 0, "choice": 0}), content_type="application/json")
        self.assertEqual(r.status_code, 403)

    def test_start_page_hint_follows_role(self):
        from .models import UserProfile
        UserProfile.objects.create(user=self.teacher, role="oqituvchi")
        self.client.force_login(self.teacher)
        self.assertContains(self.client.get(reverse("my_trees")), "O'qituvchilar uchun")
        self.client.logout()
        self.assertContains(self.client.get(reverse("landing")), "Oila uchun ham, sinf xonasi uchun ham")


class PersonYearAndPlaceTests(TestCase):
    """Typing years and birth places on the person form."""

    def setUp(self):
        from .models import Person, Tree
        self.owner = User.objects.create_user("yil_owner", password="pw-12345678")
        self.me = Person.objects.create(first_name="Aziz", gender="erkak")
        self.tree = Tree.objects.create(owner=self.owner, root_person=self.me, name="Yillar")
        self.client.force_login(self.owner)
        self.url = reverse("person_edit", args=[self.tree.url_key, self.me.id])

    def post(self, **extra):
        data = {"first_name": "Aziz", "gender": "erkak"}
        data.update(extra)
        return self.client.post(self.url, data)

    def test_normalise_year(self):
        from django import forms as djforms
        from .forms import normalise_year
        self.assertEqual(normalise_year("1956"), "1956")
        self.assertEqual(normalise_year("1956", approx=True), "~1956")
        self.assertEqual(normalise_year("taxminan 1956"), "~1956")
        self.assertEqual(normalise_year(""), "")
        for bad in ("abc", "3000", "19x6"):
            with self.assertRaises(djforms.ValidationError):
                normalise_year(bad)

    def test_approximate_year_and_place_are_saved(self):
        r = self.post(birth_year="1956", birth_year_approx="on", birth_region="Samarqand viloyati",
                      birth_district="Urgut", birth_village="")
        self.assertEqual(r.status_code, 302)
        self.me.refresh_from_db()
        self.assertEqual((self.me.birth_year, self.me.birth_region, self.me.birth_district),
                         ("~1956", "Samarqand viloyati", "Urgut"))
        page = self.client.get(self.url)
        self.assertContains(page, 'value="1956"')
        self.assertContains(page, 'name="birth_year_approx" checked')

    def test_place_unknown_is_fine(self):
        self.assertEqual(self.post(birth_year="", birth_region="").status_code, 302)
        self.me.refresh_from_db()
        self.assertEqual((self.me.birth_year, self.me.birth_region), ("", ""))

    def test_date_sets_year_and_bad_orders_are_refused(self):
        self.post(birth_date="1990-05-04", birth_year="1980")
        self.me.refresh_from_db()
        self.assertEqual(self.me.birth_year, "1990")
        r = self.post(birth_year="1990", death_year="1980")
        self.assertContains(r, "tug'ilgan yildan oldin")
        r = self.post(birth_year="2999")
        self.assertContains(r, "kelajakda")


class RegisterWithoutEmailTests(TestCase):
    def test_signup_asks_no_email_and_goes_straight_on(self):
        r = self.client.post(reverse("register"), {
            "first_name": "Aziz", "username": "aziz_karimov", "email": "aziz@example.com",
            "password1": "pw-12345678", "password2": "pw-12345678", "next": "/shajaralarim/?tur=talimiy",
        })
        self.assertRedirects(r, "/shajaralarim/?tur=talimiy", fetch_redirect_response=False)
        self.assertEqual(User.objects.get(username="aziz_karimov").email, "")
        self.client.logout()
        self.assertNotContains(self.client.get(reverse("register") + "?usul=parol"), 'name="email"')

    def test_signup_page_shows_username_example(self):
        self.assertContains(self.client.get(reverse("register")), "aziz_karimov")


class BookAndPictureExportTests(TestCase):
    """PDF book, picture check codes, the public check page and share previews."""

    def setUp(self):
        import tempfile
        from django.test import override_settings
        from .models import Family, Person, Tree, TreeMember
        self._media = tempfile.TemporaryDirectory()
        self._override = override_settings(MEDIA_ROOT=self._media.name)
        self._override.enable()
        self.owner = User.objects.create_user("kitob_owner", password="pw-12345678", first_name="Aziz")
        self.viewer = User.objects.create_user("kitob_viewer", password="pw-12345678")
        self.stranger = User.objects.create_user("kitob_stranger", password="pw-12345678")
        grandpa = Person.objects.create(first_name="Karim", gender="erkak", birth_year="~1920", occupation="Dehqon",
                                        birth_region="Samarqand viloyati", birth_district="Urgut", bio="Qishloqda tug'ilgan.")
        grandma = Person.objects.create(first_name="Ro'zigul", gender="ayol")
        fam = Family.objects.create(father=grandpa, mother=grandma)
        dad = Person.objects.create(first_name="Siddiq", gender="erkak", birth_year="1950", death_year="2010", child_family=fam)
        Person.objects.create(first_name="Sherqul", gender="erkak", child_family=fam)
        fam2 = Family.objects.create(father=dad)
        self.me = Person.objects.create(first_name="Aziz", gender="erkak", birth_year="1985", child_family=fam2)
        self.tree = Tree.objects.create(owner=self.owner, root_person=self.me, name="Karimovlar")
        TreeMember.objects.create(tree=self.tree, user=self.viewer, role="kuzatuvchi")
        self.key = self.tree.url_key

    def tearDown(self):
        self._override.disable()
        self._media.cleanup()

    def png_bytes(self, size=(1200, 630)):
        from io import BytesIO
        from PIL import Image
        buf = BytesIO()
        Image.new("RGB", size, "#fbf7ec").save(buf, format="PNG")
        return buf.getvalue()

    def test_lineage_numbers(self):
        from .book import Lineage
        lin = Lineage(self.me)
        numbers = {lin.people[pid].first_name: num for pid, num, _ in lin.register}
        self.assertEqual(numbers["Karim"], "1")
        self.assertEqual(numbers["Siddiq"], "1.1")
        self.assertEqual(numbers["Sherqul"], "1.2")
        self.assertEqual(numbers["Aziz"], "1.1.1")
        self.assertNotIn("Ro'zigul", numbers)       # she appears beside her husband
        self.assertIn("1 ning turmush", lin.label_for(next(p for p in lin.people if lin.people[p].first_name == "Ro'zigul")))

    def test_family_photos_added_to_gallery_and_stories_and_book(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image as PILImage
        from io import BytesIO
        from .models import PersonPhoto, PersonStory

        def picture(name="eski.png", size=(2400, 1600)):
            buf = BytesIO()
            PILImage.new("RGBA", size, (120, 90, 60, 255)).save(buf, format="PNG")
            return SimpleUploadedFile(name, buf.getvalue(), content_type="image/png")

        grandpa = Person.objects.get(first_name="Karim")
        add = reverse("photo_add", args=[self.key, grandpa.id])
        # outsiders cannot add; a viewer member can, and a fake image is refused
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.post(add, {"images": [picture()]}).status_code, 403)
        self.client.force_login(self.viewer)
        fake = SimpleUploadedFile("virus.png", b"not really an image", content_type="image/png")
        self.client.post(add, {"images": [picture(), fake], "caption": "To'yda", "when": "1968"})
        photo = PersonPhoto.objects.get(person=grandpa)
        self.assertEqual((photo.caption, photo.when, photo.uploaded_by), ("To'yda", "1968", self.viewer))
        self.assertTrue(photo.image.name.endswith(".jpg"))
        with photo.image.open("rb") as fh:
            stored = PILImage.open(fh)
            self.assertEqual(stored.format, "JPEG")
            self.assertLessEqual(max(stored.size), 2000)      # shrunk on the way in

        # a portrait is re-encoded, renamed and served only through the checked view
        self.client.force_login(self.owner)
        self.client.post(reverse("person_edit", args=[self.key, grandpa.id]),
                         {"first_name": "Karim", "gender": "erkak", "photo": picture("IMG_1234.png", (900, 900))})
        grandpa.refresh_from_db()
        self.assertRegex(grandpa.photo.name, r"^people/[0-9a-f]{32}\.jpg$")
        avatar = reverse("person_avatar", args=[self.key, grandpa.id])
        r = self.client.get(avatar)
        self.assertEqual(r.status_code, 200)
        r.close()
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.get(avatar).status_code, 404)
        self.client.force_login(self.viewer)

        # a picture inside a story
        self.client.post(reverse("add_story", args=[self.key, grandpa.id]),
                         {"title": "Bog'", "text": "Bobom bog' ekkan.", "images": [picture("bog.png", (800, 600))]})
        story = PersonStory.objects.get(person=grandpa)
        self.assertEqual(story.photos.count(), 1)
        page = self.client.get(reverse("person_detail", args=[self.key, grandpa.id]))
        self.assertContains(page, 'id="suratlar"')
        self.assertContains(page, "To&#x27;yda")
        # pictures are never linked straight from /media/; the file view checks access
        self.assertNotContains(page, "/media/")
        file_url = reverse("photo_file", args=[self.key, photo.id])
        self.assertContains(page, file_url)
        r = self.client.get(file_url)
        self.assertEqual((r.status_code, r["Cache-Control"]), (200, "private, max-age=3600"))
        r.close()
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.get(file_url).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(file_url).status_code, 404)
        # a picture of someone outside this tree can't be fetched through it
        stranger_person = Person.objects.create(first_name="Begona", gender="erkak")
        alien = PersonPhoto.objects.create(person=stranger_person, image=photo.image.name)
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(reverse("photo_file", args=[self.key, alien.id])).status_code, 404)
        alien.delete()

        # the owner may fix or delete anyone's picture; a third member may not
        other = User.objects.create_user("kitob_other", password="pw-12345678")
        from .models import TreeMember
        TreeMember.objects.create(tree=self.tree, user=other, role="muharrir")
        self.client.force_login(other)
        self.assertEqual(self.client.post(reverse("photo_delete", args=[self.key, grandpa.id, photo.id])).status_code, 403)
        self.client.force_login(self.owner)
        self.client.post(reverse("photo_edit", args=[self.key, grandpa.id, photo.id]), {"caption": "Bobom to'yida", "when": "1968"})
        photo.refresh_from_db()
        self.assertEqual(photo.caption, "Bobom to'yida")

        # anyone who may see the tree can download a picture, named after the person
        r = self.client.get(reverse("photo_file", args=[self.key, photo.id]) + "?yuklash=1")
        self.assertIn('attachment; filename="karim-1968.jpg"', r["Content-Disposition"])
        r.close()
        # the story's author (or the owner) adds a picture straight to the story
        self.client.post(reverse("photo_add", args=[self.key, grandpa.id]),
                         {"story": story.id, "images": [picture("ikkinchi.png", (500, 400))]})
        self.assertEqual(story.photos.count(), 2)
        self.client.force_login(other)
        self.assertEqual(self.client.post(reverse("photo_add", args=[self.key, grandpa.id]),
                                          {"story": story.id, "images": [picture()]}).status_code, 403)
        # a person holds at most MAX_PHOTOS_PER_PERSON pictures
        from . import photos as photo_mod
        self.client.force_login(self.owner)
        have = PersonPhoto.objects.filter(person=grandpa).count()
        for _ in range((photo_mod.MAX_PHOTOS_PER_PERSON - have) // 10 + 1):
            self.client.post(reverse("photo_add", args=[self.key, grandpa.id]),
                             {"images": [picture(f"p{i}.png", (60, 60)) for i in range(10)]})
        self.assertEqual(PersonPhoto.objects.filter(person=grandpa).count(), photo_mod.MAX_PHOTOS_PER_PERSON)
        page = self.client.get(reverse("person_detail", args=[self.key, grandpa.id]))
        self.assertContains(page, "chegaraga yetdi")
        PersonPhoto.objects.filter(person=grandpa).exclude(pk__in=[photo.pk]).exclude(story=story).delete()

        # both pictures go into the book
        r = self.client.get(reverse("tree_pdf", args=[self.key]))
        self.assertEqual(r.status_code, 200)
        self.assertGreaterEqual(r.content.count(b"/Subtype /Image"), 2)

        self.client.post(reverse("photo_delete", args=[self.key, grandpa.id, photo.id]))
        self.assertFalse(PersonPhoto.objects.filter(pk=photo.pk).exists())       # gone for the family…
        kept = PersonPhoto.all_objects.get(pk=photo.pk)                            # …but kept in the database
        self.assertIsNotNone(kept.deleted_at)
        self.assertEqual(kept.deleted_by, self.owner)
        self.assertTrue(kept.image.storage.exists(kept.image.name))
        self.assertNotContains(self.client.get(reverse("person_detail", args=[self.key, grandpa.id])),
                               reverse("photo_file", args=[self.key, photo.id]))

    def test_pdf_book_in_every_style_with_tree_drawing(self):
        from pypdf import PdfReader
        from io import BytesIO
        from . import book
        from .book import BOOK_STYLE_ORDER, BOOK_THEMES
        self.client.force_login(self.owner)
        for style in BOOK_STYLE_ORDER + ["nonsense"]:
            r = self.client.get(reverse("tree_pdf", args=[self.key]) + f"?uslub={style}")
            self.assertEqual(r.status_code, 200, style)
            reader = PdfReader(BytesIO(r.content))
            text = "".join(p.extract_text() or "" for p in reader.pages[:6])
            self.assertIn("Shajara chizmasi", text, style)
            # the overview sheet is landscape
            self.assertTrue(any(float(p.mediabox.width) > float(p.mediabox.height) for p in reader.pages), style)
        # the drawing colours go back to the default after each build
        self.assertIs(book.THEME, BOOK_THEMES["classic"])

    def test_pdf_book_for_members_with_check_record(self):
        from .models import ExportRecord
        self.client.force_login(self.viewer)
        r = self.client.get(reverse("tree_pdf", args=[self.key]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertTrue(r.content.startswith(b"%PDF"))
        self.assertIn("karimovlar-kitob.pdf", r["Content-Disposition"])
        record = ExportRecord.objects.get(tree=self.tree, kind="pdf")
        self.assertEqual((record.people_count, record.generations, record.created_by), (5, 3, self.viewer))

        from io import BytesIO
        from pypdf import PdfReader
        text = "".join(page.extract_text() for page in PdfReader(BytesIO(r.content)).pages)
        for expected in ("Karimovlar", "Mundarija", "Nasl ro", "Siddiq", "dehqon", record.pretty_code,
                         "oilasi", "Farzandlari", "Keyingi avlodda"):
            self.assertIn(expected, text)

        self.client.force_login(self.stranger)
        self.assertEqual(self.client.get(reverse("tree_pdf", args=[self.key])).status_code, 403)

    def test_public_check_page(self):
        from .models import ExportRecord
        record = ExportRecord.objects.create(tree=self.tree, tree_name="Karimovlar", kind="png", created_by=self.owner,
                                             people_count=5, generations=3)
        self.client.logout()
        page = self.client.get(reverse("verify_export", args=[record.code]))
        self.assertContains(page, "Hujjat haqiqiy")
        self.assertContains(page, record.pretty_code)
        self.assertContains(self.client.get(reverse("verify_export", args=[record.pretty_code])), "Hujjat haqiqiy")
        self.assertEqual(self.client.get(reverse("verify_export", args=["NOPE000000"])).status_code, 404)

    def test_picture_record_gives_code_and_qr(self):
        self.client.force_login(self.viewer)
        url = reverse("picture_record", args=[self.key])
        r = self.client.post(url, data=json.dumps({"kind": "png"}), content_type="application/json")
        data = r.json()
        self.assertTrue(data["code"].startswith("SH-"))
        self.assertIn("<svg", data["qr_svg"])
        self.assertEqual(data["people"], 5)
        self.assertEqual(self.client.post(url, data=json.dumps({"kind": "gif"}), content_type="application/json").status_code, 400)
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.post(url, data=json.dumps({"kind": "png"}), content_type="application/json").status_code, 403)

    def test_share_preview_upload_and_invite_link_preview(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from .models import TreeInvite
        upload = reverse("preview_upload", args=[self.key])

        self.client.force_login(self.viewer)        # viewers can't replace it
        r = self.client.post(upload, {"image": SimpleUploadedFile("p.png", self.png_bytes(), "image/png")})
        self.assertEqual(r.status_code, 403)

        self.client.force_login(self.owner)
        r = self.client.post(upload, {"image": SimpleUploadedFile("p.png", b"not an image", "image/png")})
        self.assertEqual(r.status_code, 400)
        r = self.client.post(upload, {"image": SimpleUploadedFile("p.png", self.png_bytes(), "image/png")})
        self.assertEqual(r.status_code, 200)
        self.tree.refresh_from_db()
        self.assertTrue(self.tree.preview_image)

        invite = TreeInvite.objects.create(tree=self.tree, created_by=self.owner)
        self.client.logout()
        page = self.client.get(reverse("invite_accept", args=[invite.token]))
        self.assertContains(page, 'property="og:image"')
        self.assertContains(page, "5 shaxs")
        img = self.client.get(reverse("invite_preview", args=[invite.token]))
        self.assertEqual(img.status_code, 200)
        self.assertEqual(img["Content-Type"], "image/png")
        img.close()
        invite.revoked = True
        invite.save()
        self.assertEqual(self.client.get(reverse("invite_preview", args=[invite.token])).status_code, 404)

    def test_person_form_has_searchable_place_pickers(self):
        self.client.force_login(self.owner)
        page = self.client.get(reverse("person_edit", args=[self.key, self.me.id]))
        self.assertContains(page, 'data-combo-source="birth_region"')
        self.assertContains(page, "uz-regions.js")


class HistoricalMapTests(TestCase):
    """Uploading a map, pinning places, drawing routes and who may do what."""

    def setUp(self):
        import tempfile
        from django.test import override_settings
        self._media = tempfile.TemporaryDirectory()
        self._override = override_settings(MEDIA_ROOT=self._media.name)
        self._override.enable()
        self.owner = User.objects.create_user("xarita_owner", password="pw-12345678")
        self.other = User.objects.create_user("xarita_other", password="pw-12345678")

    def tearDown(self):
        self._override.disable()
        self._media.cleanup()

    def image(self, size=(800, 600), fmt="JPEG", name="old.jpg"):
        from io import BytesIO
        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image
        buf = BytesIO()
        Image.new("RGB", size, "#e9dcbc").save(buf, format=fmt)
        return SimpleUploadedFile(name, buf.getvalue(), content_type="image/jpeg")

    def make_map(self, visibility="private"):
        self.client.force_login(self.owner)
        r = self.client.post(reverse("map_create"), {
            "title": "Temur yurishlari", "era": "XIV asr", "description": "", "sources": "", "visibility": visibility,
            "tree": "", "image": self.image(),
        })
        from .models import HistoricalMap
        hmap = HistoricalMap.objects.get(title="Temur yurishlari")
        self.assertRedirects(r, reverse("map_detail", args=[hmap.url_key]))
        self.assertEqual((hmap.image_width, hmap.image_height), (800, 600))
        return hmap

    def api(self, name, hmap, body):
        return self.client.post(reverse(name, args=[hmap.url_key]), data=json.dumps(body), content_type="application/json")

    def test_upload_rejects_non_images(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        self.client.force_login(self.owner)
        r = self.client.post(reverse("map_create"), {
            "title": "X", "visibility": "private", "image": SimpleUploadedFile("x.jpg", b"not an image"),
        })
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Formada xato")

    def test_places_routes_and_timeline_data(self):
        hmap = self.make_map()
        r = self.api("map_place_save", hmap, {"name": "Samarqand", "kind": "poytaxt", "x": 0.5, "y": 0.4, "year": 1370})
        samarqand = r.json()["place"]
        r = self.api("map_place_save", hmap, {"name": "Marakanda", "kind": "shahar", "x": 0.51, "y": 0.41, "year": -329})
        self.assertEqual(r.json()["place"]["year"], -329)
        dehli = self.api("map_place_save", hmap, {"name": "Dehli", "kind": "jang", "x": 0.8, "y": 0.8, "year": 1398}).json()["place"]

        bad = [
            {"name": "", "kind": "shahar", "x": 0.1, "y": 0.1},
            {"name": "A", "kind": "qasr", "x": 0.1, "y": 0.1},
            {"name": "A", "kind": "shahar", "x": 1.4, "y": 0.1},
            {"name": "A", "kind": "shahar", "x": 0.1, "y": 0.1, "year": "bir ming"},
            {"name": "A", "kind": "shahar", "x": 0.1, "y": 0.1, "year": 1400, "year_end": 1300},
        ]
        for body in bad:
            self.assertEqual(self.api("map_place_save", hmap, body).status_code, 400, body)

        r = self.api("map_route_save", hmap, {"name": "Hindiston yurishi", "kind": "harbiy", "color": "#b3261e",
                                              "stops": [{"place": samarqand["id"], "year": 1398}, {"place": dehli["id"]}]})
        route = r.json()["route"]
        self.assertEqual(route["stops"], [{"place": samarqand["id"], "year": 1398}, {"place": dehli["id"], "year": None}])
        self.assertEqual(self.api("map_route_save", hmap, {"name": "X", "color": "red"}).status_code, 400)
        self.assertEqual(self.api("map_route_save", hmap, {"name": "X", "stops": [{"place": 999999}]}).status_code, 400)

        # moving a place keeps its other fields
        self.api("map_place_save", hmap, {"id": dehli["id"], "x": 0.7, "y": 0.75})
        page = self.client.get(reverse("map_detail", args=[hmap.url_key]))
        self.assertContains(page, "Hindiston yurishi")
        data = page.context["map_data"]
        moved = next(p for p in data["places"] if p["id"] == dehli["id"])
        self.assertEqual((moved["x"], moved["year"], moved["name"]), (0.7, 1398, "Dehli"))

        # deleting a place takes it out of routes
        r = self.api("map_place_save", hmap, {"id": dehli["id"], "delete": True})
        self.assertEqual(r.json()["routes"][0]["stops"], [{"place": samarqand["id"], "year": 1398}])

    def test_private_map_is_closed_and_only_owner_edits(self):
        hmap = self.make_map("private")
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse("map_detail", args=[hmap.url_key])).status_code, 404)
        self.assertEqual(self.client.get(reverse("map_image", args=[hmap.url_key])).status_code, 404)
        hmap.visibility = "public"
        hmap.save()
        page = self.client.get(reverse("map_detail", args=[hmap.url_key]))
        self.assertEqual(page.status_code, 200)
        self.assertFalse(page.context["can_edit"])
        img = self.client.get(reverse("map_image", args=[hmap.url_key]))
        self.assertEqual(img.status_code, 200)
        img.close()
        self.assertEqual(self.api("map_place_save", hmap, {"name": "A", "kind": "shahar", "x": 0.1, "y": 0.1}).status_code, 403)
        self.assertEqual(self.client.get(reverse("map_settings", args=[hmap.url_key])).status_code, 403)
        self.assertContains(self.client.get(reverse("maps")), "Temur yurishlari")

    def test_sample_maps_command(self):
        from django.core.management import call_command
        from io import StringIO
        from .models import HistoricalMap, MapRoute
        call_command("seed_maps", stdout=StringIO())
        samples = HistoricalMap.objects.filter(is_sample=True)
        self.assertEqual(samples.count(), 3)
        temur = samples.get(title__startswith="Amir Temur")
        self.assertGreaterEqual(temur.places.count(), 15)
        for route in MapRoute.objects.filter(map__in=samples):
            ids = set(route.map.places.values_list("id", flat=True))
            self.assertTrue(all(s["place"] in ids for s in route.stops))
            self.assertGreaterEqual(len(route.stops), 2)
        self.assertTrue(samples.filter(places__year__lt=0).exists())      # BCE years survive
        call_command("seed_maps", "--clear", stdout=StringIO())
        self.assertFalse(HistoricalMap.objects.filter(is_sample=True).exists())


class SeedRegionsTests(TestCase):
    def test_seed_and_clear(self):
        from django.core.management import call_command
        from io import StringIO
        from .models import Person, Tree
        from .tree import compute_levels
        call_command("seed_regions", "--per-region", "3", stdout=StringIO())
        trees = Tree.objects.filter(owner__username__startswith="demo_")
        self.assertEqual(trees.count(), 14 * 3)
        regions = set(Person.objects.filter(added_by__username__startswith="demo_").values_list("birth_region", flat=True))
        self.assertGreaterEqual(len(regions), 14)
        joined = 0
        for i in range(1, 15):
            t1 = trees.get(owner__username__startswith=f"demo_r{i:02d}_", owner__username__endswith="_1")
            t2 = trees.get(owner__username__startswith=f"demo_r{i:02d}_", owner__username__endswith="_2")
            t3 = trees.get(owner__username__startswith=f"demo_r{i:02d}_", owner__username__endswith="_3")
            a, b, c = (set(compute_levels(t.root_person)[0]) for t in (t1, t2, t3))
            self.assertFalse(a & b)            # entered twice, not linked
            joined += bool(a & c)              # really joined
        self.assertGreaterEqual(joined, 12)
        call_command("seed_regions", "--clear", stdout=StringIO())
        self.assertFalse(Tree.objects.filter(owner__username__startswith="demo_").exists())
        self.assertFalse(Person.objects.filter(added_by__username__startswith="demo_").exists())


class PresenceAndTourTests(TestCase):
    def test_page_views_mark_people_online_and_logout_takes_them_off(self):
        from .models import UserProfile
        from .region_insights import live_counts
        user = User.objects.create_user("onlayn", password="parol123")
        UserProfile.objects.create(user=user, region="Xorazm viloyati", tour_done=True)
        self.client.post(reverse("login"), {"username": "onlayn", "password": "parol123"})
        self.client.get(reverse("my_trees"))
        self.assertTrue(UserProfile.objects.get(user=user).is_online)
        counts = live_counts({})
        self.assertEqual((counts["total"], counts["regions"]["Xorazm viloyati"]), (1, 1))
        self.client.post(reverse("logout"))
        self.assertFalse(UserProfile.objects.get(user=user).is_online)

    def test_guide_runs_for_new_accounts_until_finished(self):
        from .models import UserProfile
        self.client.post(reverse("register"), {
            "first_name": "Yangi", "username": "yangi_user", "password1": "kuchli-parol9", "password2": "kuchli-parol9",
        })
        user = User.objects.get(username="yangi_user")
        self.client.force_login(user)
        page = self.client.get(reverse("my_trees"))
        self.assertContains(page, "pending: true")
        self.assertContains(page, 'data-tour="nav-library"')
        self.assertEqual(self.client.get(reverse("tour_done")).status_code, 405)
        self.client.post(reverse("tour_done"))
        self.assertTrue(UserProfile.objects.get(user=user).tour_done)
        self.assertContains(self.client.get(reverse("my_trees")), "pending: false")


class OpenPagesAndSharingTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.owner = User.objects.create_user("tarix", password="x")
        self.temur = person("Amir", "Temur", birth_year="1336", death_year="1405", bio="Sarkarda.")
        self.shohrux = person("Shohrux", "Mirzo", birth_year="1377")
        family(self.temur, None, [self.shohrux])
        PersonStory.objects.create(person=self.shohrux, text="Hirot poytaxt bo'lgan.")
        self.tree = Tree.objects.create(owner=self.owner, root_person=self.temur, name="Temuriylar", kind="talimiy",
                                        visibility="public", is_featured=True, slug="temuriylar")
        self.family_root = person("Botir", "Karimov")
        self.family_tree = Tree.objects.create(owner=self.owner, root_person=self.family_root, name="Oilam",
                                               visibility="public", is_featured=True, slug="oilam")

    def test_open_pages_work_without_login_and_family_trees_never_open(self):
        self.assertEqual(self.client.get(reverse("landing")).status_code, 200)
        index = self.client.get(reverse("open_index"))
        self.assertContains(index, "Temuriylar")
        self.assertNotContains(index, "Oilam")
        page = self.client.get(reverse("open_tree", args=["temuriylar"]))
        self.assertContains(page, "Shohrux Mirzo")
        self.assertContains(page, 'application/ld+json')
        self.assertEqual(self.client.get(reverse("open_tree", args=["oilam"])).status_code, 404)
        self.tree.refresh_from_db()
        self.assertEqual(self.tree.public_views, 1)

        slug = f"{self.shohrux.pk}-shohrux-mirzo"
        person_page = self.client.get(reverse("open_person", args=["temuriylar", slug]))
        self.assertContains(person_page, "Hirot poytaxt")
        self.assertContains(person_page, "Amir Temur")                     # the father is linked
        wrong = self.client.get(reverse("open_person", args=["temuriylar", f"{self.shohrux.pk}-boshqa"]))
        self.assertRedirects(wrong, reverse("open_person", args=["temuriylar", slug]), status_code=301)
        stranger = self.client.get(reverse("open_person", args=["temuriylar", f"{self.family_root.pk}-botir-karimov"]))
        self.assertEqual(stranger.status_code, 404)                         # not in this tree

        sitemap = self.client.get(reverse("sitemap")).content.decode()
        self.assertIn("/shajaralar/temuriylar/", sitemap)
        self.assertIn(slug, sitemap)
        self.assertNotIn("oilam", sitemap)
        self.assertIn("Disallow: /boshqaruv/", self.client.get(reverse("robots")).content.decode())
        card = self.client.get(reverse("open_tree_card", args=["temuriylar"]))
        self.assertEqual((card.status_code, card["Content-Type"]), (200, "image/png"))

    def test_generation_share_card_hides_private_names(self):
        from . import share_cards
        private = Tree.objects.create(owner=self.owner, root_person=person("Maxfiy", "Oila"), name="Maxfiy oila nomi")
        token = share_cards.make_token("avlod", private.pk)
        page = self.client.get(reverse("share_avlod", args=[token]))
        self.assertContains(page, "7 avloddan 1 tasini")
        self.assertNotContains(page, "Maxfiy oila nomi")
        self.assertEqual(self.client.get(reverse("share_avlod_png", args=[token]))["Content-Type"], "image/png")
        self.assertEqual(self.client.get(reverse("share_avlod", args=["soxta-token"])).status_code, 404)
        self.assertEqual(self.client.get(reverse("share_avlod", args=[share_cards.make_token("test", private.pk)])).status_code, 404)

    def test_finished_quiz_returns_a_share_link(self):
        import json as _json
        for i in range(6):
            child = person(f"Farzand{i}", "Temur", birth_year=str(1360 + i))
            family(self.shohrux, None, [child])
        self.client.force_login(self.owner)
        self.client.get(reverse("tree_quiz", args=[self.tree.url_key]))
        state = self.client.session[f"quiz:{self.tree.pk}"]
        data = None
        for i, answer in enumerate(state["answers"]):
            data = self.client.post(reverse("tree_quiz_answer", args=[self.tree.url_key]),
                                    _json.dumps({"q": i, "choice": answer}), content_type="application/json").json()
        self.assertTrue(data["done"])
        self.assertIn("/u/test/", data["share"]["url"])
        share = self.client.get(data["share"]["url"].split("testserver")[-1])
        self.assertContains(share, f"{data['total']}/{data['total']}")

    def test_admin_can_feature_only_public_learning_trees(self):
        staff = User.objects.create_user("seo_admin", password="x", is_staff=True)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(reverse("boshqaruv:seo")).status_code, 404)
        self.client.force_login(staff)
        self.assertEqual(self.client.get(reverse("boshqaruv:seo")).status_code, 200)
        other = Tree.objects.create(owner=self.owner, root_person=person("Bobur"), name="Boburiylar",
                                    kind="talimiy", visibility="public")
        self.client.post(reverse("boshqaruv:seo"), {"tree": other.pk, "is_featured": "on", "slug": "",
                                                    "seo_description": "Bobur avlodlari"})
        other.refresh_from_db()
        self.assertEqual((other.is_featured, other.slug), (True, "boburiylar"))
        self.assertTrue(ActivityLog.objects.filter(action="admin_seo_update", tree=other).exists())
        self.family_tree.is_featured = False
        self.family_tree.save()
        self.client.post(reverse("boshqaruv:seo"), {"tree": self.family_tree.pk, "is_featured": "on", "slug": "oila2"})
        self.family_tree.refresh_from_db()
        self.assertFalse(self.family_tree.is_featured)


class SeoSettingsTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.staff = User.objects.create_user("seo_staff", password="pw-12345678", is_staff=True)
        self.boss = User.objects.create_user("seo_boss", password="pw-12345678", is_staff=True, is_superuser=True)
        self.plain = User.objects.create_user("seo_plain", password="pw-12345678")

    def _post(self, **extra):
        data = {
            "site_name": "e-Shajara", "default_description": "", "default_og_image": "",
            "google_verification": "", "bing_verification": "", "yandex_verification": "",
            "ga_measurement_id": "", "yandex_metrica_id": "", "extra_head_html": "",
            "robots_txt": "", "sitemap_extra": "",
            "landing-title": "", "landing-description": "", "landing-og_image": "",
            "open_index-title": "", "open_index-description": "", "open_index-og_image": "",
        }
        data.update(extra)
        return self.client.post(reverse("boshqaruv:seo_settings"), data)

    def test_verification_code_is_extracted_from_whole_meta_tag(self):
        from .seo import parse_verification
        tag = '<meta name="google-site-verification" content="AbC123_xyz-987654" />'
        self.assertEqual(parse_verification(tag), "AbC123_xyz-987654")
        self.assertEqual(parse_verification("  AbC123_xyz-987654 "), "AbC123_xyz-987654")

    def test_google_tag_appears_on_landing_after_saving(self):
        self.client.login(username="seo_staff", password="pw-12345678")
        r = self._post(google_verification='<meta name="google-site-verification" content="AbC123_xyz-987654">')
        self.assertRedirects(r, reverse("boshqaruv:seo_settings"))
        self.client.logout()
        html = self.client.get(reverse("landing")).content.decode()
        self.assertIn('<meta name="google-site-verification" content="AbC123_xyz-987654">', html)

    def test_bad_code_and_bad_head_html_are_rejected(self):
        self.client.login(username="seo_boss", password="pw-12345678")
        r = self._post(google_verification="bad code!<script>")
        self.assertEqual(r.status_code, 200)
        r = self._post(extra_head_html="<div>hi</div>")
        self.assertEqual(r.status_code, 200)
        r = self._post(extra_head_html='<meta name="x" content="y"><script>window.a=1</script>')
        self.assertEqual(r.status_code, 302)

    def test_only_superuser_can_change_extra_head_html(self):
        self.client.login(username="seo_staff", password="pw-12345678")
        self._post(extra_head_html='<meta name="x" content="staff">')
        from .models import SiteSetting
        self.assertEqual(SiteSetting.objects.get(pk=1).extra_head_html, "")

    def test_page_seo_overrides_landing_title_and_description(self):
        self.client.login(username="seo_staff", password="pw-12345678")
        self._post(**{"landing-title": "Mening sarlavham", "landing-description": "Mening tavsifim uchun matn"})
        self.client.logout()
        html = self.client.get(reverse("landing")).content.decode()
        self.assertIn('content="Mening tavsifim uchun matn"', html)
        self.assertIn("<title>Mening sarlavham</title>", html)

    def test_block_indexing_closes_robots_and_sitemap(self):
        self.client.login(username="seo_staff", password="pw-12345678")
        self._post(block_indexing="on")
        self.client.logout()
        self.assertIn("Disallow: /\n", self.client.get(reverse("robots")).content.decode())
        self.assertNotIn("<url>", self.client.get(reverse("sitemap")).content.decode())
        self.assertIn('content="noindex, nofollow"', self.client.get(reverse("landing")).content.decode())

    def test_custom_robots_gets_sitemap_line_and_sitemap_extras(self):
        self.client.login(username="seo_staff", password="pw-12345678")
        self._post(robots_txt="User-agent: *\nDisallow: /x/", sitemap_extra="/haqida/")
        self.client.logout()
        robots = self.client.get(reverse("robots")).content.decode()
        self.assertIn("Disallow: /x/", robots)
        self.assertIn("Sitemap:", robots)
        self.assertIn("/haqida/", self.client.get(reverse("sitemap")).content.decode())

    def test_settings_pages_are_staff_only(self):
        for name in ("boshqaruv:seo_settings", "boshqaruv:seo_files", "boshqaruv:system"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 302)
        self.client.login(username="seo_plain", password="pw-12345678")
        for name in ("boshqaruv:seo_settings", "boshqaruv:seo_files", "boshqaruv:system"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 404)
        self.client.login(username="seo_staff", password="pw-12345678")
        for name in ("boshqaruv:seo_settings", "boshqaruv:seo_files", "boshqaruv:system"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200)


class SeoFileTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.staff = User.objects.create_user("file_staff", password="pw-12345678", is_staff=True)

    def _save(self, **extra):
        data = {"path": "google1a2b3c.html", "content": "google-site-verification: google1a2b3c.html",
                "content_type": "text/html", "note": "", "is_active": "on"}
        data.update(extra)
        return self.client.post(reverse("boshqaruv:seo_files"), data)

    def test_file_is_served_from_site_root_and_can_be_switched_off(self):
        from .models import SeoFile
        self.client.login(username="file_staff", password="pw-12345678")
        self._save()
        self.client.logout()
        r = self.client.get("/google1a2b3c.html")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.content.decode(), "google-site-verification: google1a2b3c.html")
        self.assertTrue(r["Content-Type"].startswith("text/html"))
        row = SeoFile.objects.get(path="google1a2b3c.html")
        row.is_active = False
        row.save()
        self.assertEqual(self.client.get("/google1a2b3c.html").status_code, 404)

    def test_unknown_root_file_is_404(self):
        self.assertEqual(self.client.get("/nothing-here.txt").status_code, 404)

    def test_favicon_redirects_to_static_icon(self):
        r = self.client.get("/favicon.ico")
        self.assertEqual(r.status_code, 301)
        self.assertIn("favicon-32", r["Location"])

    def test_reserved_and_invalid_paths_are_refused(self):
        from .models import SeoFile
        self.client.login(username="file_staff", password="pw-12345678")
        self._save(path="robots.txt")
        self._save(path="../etc/passwd")
        self._save(path="a/b.txt")
        self.assertEqual(SeoFile.objects.count(), 0)

    def test_well_known_path_and_delete(self):
        from .models import SeoFile
        self.client.login(username="file_staff", password="pw-12345678")
        self._save(path=".well-known/security.txt", content="Contact: mailto:a@b.uz", content_type="text/plain")
        self.assertEqual(self.client.get("/.well-known/security.txt").status_code, 200)
        row = SeoFile.objects.get()
        self.client.post(reverse("boshqaruv:seo_files"), {"action": "delete", "id": row.pk})
        self.assertEqual(SeoFile.objects.count(), 0)
        self.assertEqual(self.client.get("/.well-known/security.txt").status_code, 404)


class WelcomePageTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()

    def test_new_user_without_trees_sees_welcome_page(self):
        User.objects.create_user("newbie", password="pw-12345678")
        self.client.login(username="newbie", password="pw-12345678")
        page = self.client.get(reverse("my_trees"))
        self.assertContains(page, "pf-welcome")
        self.assertContains(page, 'data-tour="start-fam"')

class AdminExtrasTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.staff = User.objects.create_user("extras_staff", password="pw-12345678", is_staff=True)
        self.client.login(username="extras_staff", password="pw-12345678")

    def test_users_csv_export_neutralises_formulas(self):
        User.objects.create_user("=cmd", first_name="+SUM(A1)", email="x@example.com", password="pw-12345678")
        r = self.client.get(reverse("boshqaruv:users"), {"eksport": "csv"})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r["Content-Type"].startswith("text/csv"))
        body = r.content.decode("utf-8")
        self.assertIn("'=cmd", body)
        self.assertIn("'+SUM(A1)", body)
        self.assertIn("Login", body)

    def test_dashboard_no_longer_talks_about_email(self):
        ActivityLog.objects.create(action="email_failed", detail="verify → a@b.uz: SMTPAuthenticationError")
        r = self.client.get(reverse("boshqaruv:dashboard"))
        self.assertNotContains(r, "action=email_failed")
        self.assertNotContains(self.client.get(reverse("boshqaruv:system")), "Test xat")

class NextStepGuideTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("guide_owner", password="pw-12345678")
        self.viewer = User.objects.create_user("guide_viewer", password="pw-12345678")
        self.me = person("Sardor", "Karimov")
        self.tree = Tree.objects.create(owner=self.owner, root_person=self.me, name="Karimovlar")
        self.key = self.tree.url_key

    def _add(self, relation, first, anchor=None, **extra):
        url = reverse("add_relative", args=[self.key]) + f"?anchor={(anchor or self.me).id}&relation={relation}"
        return self.client.post(url, {"first_name": first, "last_name": "Karimov", "gender": "erkak", **extra})

    def test_lone_root_is_asked_for_parents_first(self):
        from .tree import compute_levels, next_steps
        levels, people, families = compute_levels(self.me)
        steps, progress = next_steps(self.tree, people, families, levels)
        self.assertEqual([s["relation"] for s in steps][:2], ["ota", "ona"])
        self.assertEqual(progress["people"], 1)
        self.assertIn(f"anchor={self.me.id}&relation=ota", steps[0]["url"])

    def test_map_shows_guide_to_editor_only(self):
        self.client.force_login(self.owner)
        page = self.client.get(reverse("index", args=[self.key]))
        self.assertContains(page, "Otangizni qo&#x27;shing")
        self.assertContains(page, 'id="next-card"')
        self.client.force_login(self.viewer)
        self.tree.visibility = "public"
        self.tree.save()
        self.assertNotContains(self.client.get(reverse("index", args=[self.key])), 'id="next-card"')

    def test_after_saving_user_lands_on_map_with_a_warm_message(self):
        self.client.force_login(self.owner)
        r = self._add("ota", "Karim")
        self.assertRedirects(r, reverse("index", args=[self.key]), fetch_redirect_response=False)
        page = self.client.get(reverse("index", args=[self.key]))
        self.assertContains(page, "shajaraga qo&#x27;shildi")
        self.assertNotContains(page, "Otangizni qo&#x27;shing")
        self.assertContains(page, "Onangizni qo&#x27;shing")

    def test_save_and_add_next_goes_straight_to_the_next_form(self):
        self.client.force_login(self.owner)
        r = self._add("ota", "Karim", save_next="1")
        self.assertEqual(r.status_code, 302)
        self.assertIn("relation=ona", r["Location"])
        form = self.client.get(r["Location"])
        self.assertContains(form, "Onangizni qo&#x27;shamiz")
        self.assertNotContains(form, 'name="save_next"')     # both parents in: nothing more of the same
        # a grandfather's children: «save and add another» stays with him
        karim = Person.objects.get(first_name="Karim")
        add = reverse("add_relative", args=[self.key])
        form = self.client.get(f"{add}?anchor={karim.id}&relation=farzand")
        self.assertContains(form, "Saqlash va yana Karimning farzandini qo&#x27;shish")
        r = self.client.post(add, {"anchor": karim.id, "relation": "farzand", "first_name": "Rahim",
                                   "gender": "erkak", "save_next": "1"})
        self.assertIn(f"anchor={karim.id}&relation=farzand", r["Location"])
        rahim = Person.objects.get(first_name="Rahim")
        self.assertEqual(rahim.child_family.father_id, karim.id)

    def test_grandparents_are_suggested_after_parents(self):
        from .tree import compute_levels, next_steps
        self.client.force_login(self.owner)
        self._add("ota", "Karim")
        self._add("ona", "Zulfiya")
        levels, people, families = compute_levels(Person.objects.get(pk=self.me.pk))
        steps, _ = next_steps(self.tree, people, families, levels, limit=10)
        titles = " | ".join(s["title"] for s in steps)
        self.assertIn("Karimning otasini qo'shing", titles)
        self.assertIn("Zulfiyaning onasini qo'shing", titles)

class SignupDoubleSubmitTests(TestCase):
    """A second tap on «Ro'yxatdan o'tish»."""

    def setUp(self):
        from django.core.cache import cache
        cache.clear()

    def _post_register(self, password="kuchli-parol9"):
        from unittest import mock
        # The race: the form's "is this name free?" check ran before the first
        # request saved the account, so it passes here even though the name exists.
        with mock.patch("shajara.forms.RegisterForm.clean_username",
                        lambda form: form.cleaned_data["username"].strip().lower()):
            return self.client.post(reverse("register"), {
                "first_name": "Ikki", "username": "ikki_bosish",
                "password1": password, "password2": password,
            })

    def test_same_form_sent_twice_signs_in_instead_of_500(self):
        self._post_register()
        self.client.logout()
        r = self._post_register()
        self.assertEqual(r.status_code, 302)
        self.assertEqual(User.objects.filter(username="ikki_bosish").count(), 1)
        self.assertEqual(int(self.client.session["_auth_user_id"]), User.objects.get(username="ikki_bosish").pk)

    def test_name_taken_by_someone_else_shows_form_error(self):
        User.objects.create_user("ikki_bosish", password="boshqa-parol1")
        r = self._post_register()
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "band qilindi")
        self.assertNotIn("_auth_user_id", self.client.session)


@override_settings(TELEGRAM_BOT_TOKEN="123:abc", TELEGRAM_BOT_USERNAME="eshajara_test_bot",
                   TELEGRAM_WEBHOOK_SECRET="s3cret", SITE_URL="https://e-shajara.uz")
class TelegramSignupTests(TestCase):
    """Sign up and sign in through the bot: deep link → /start → contact or confirm → browser signed in."""

    def setUp(self):
        from unittest import mock
        from . import telegram_bot
        self.sent = []
        patcher = mock.patch.object(telegram_bot, "call", side_effect=lambda method, **p: self.sent.append((method, p)) or {})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.set_site(telegram_ok_bot="eshajara_test_bot", telegram_signup=True)

    def set_site(self, **fields):
        from django.core.cache import cache
        from .models import SiteSetting
        SiteSetting.objects.get_or_create(pk=1)
        SiteSetting.objects.filter(pk=1).update(**fields)
        cache.delete("site-setting")

    def hook(self, update, secret="s3cret", header="s3cret"):
        return self.client.post(reverse("telegram_webhook", args=[secret]), data=json.dumps(update),
                                content_type="application/json", HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN=header)

    def start(self, query=""):
        from .models import TelegramAuthRequest
        r = self.client.get(reverse("telegram_start") + query)
        self.assertContains(r, "https://t.me/eshajara_test_bot?start=")
        return TelegramAuthRequest.objects.latest("id")

    def tg_message(self, tg_id=777, **msg):
        return {"update_id": 1, "message": {"message_id": 5, "chat": {"id": tg_id, "type": "private"},
                                            "from": {"id": tg_id, "first_name": "Guli", "username": "guli_tg"}, **msg}}

    def poll(self):
        return self.client.get(reverse("telegram_status")).json()

    def test_register_page_offers_telegram_first(self):
        r = self.client.get(reverse("register") + "?rol=oila")
        self.assertContains(r, "Telegram orqali ro'yxatdan o'tish")
        self.assertContains(r, "rol=oila")
        r = self.client.get(reverse("register") + "?usul=parol")
        self.assertNotContains(r, 'id="tg-first"')
        self.assertContains(self.client.get(reverse("login")), "Telegram orqali kirish")

    def test_new_user_signs_up_with_contact(self):
        from .models import ActivityLog, TelegramAccount
        req = self.start("?rol=oila&next=/shajaralarim/")
        self.assertEqual(self.poll()["status"], "pending")
        self.hook(self.tg_message(text=f"/start {req.token}"))
        self.assertTrue(any(p.get("reply_markup", {}).get("keyboard") for m, p in self.sent if m == "sendMessage"))
        self.assertEqual(self.poll()["status"], "contact")
        self.hook(self.tg_message(contact={"user_id": 777, "phone_number": "998901234567",
                                           "first_name": "Guli", "last_name": "Rahimova"}))
        d = self.poll()
        self.assertEqual(d["status"], "ok")
        self.assertEqual(d["redirect"], reverse("telegram_finish"))
        acc = TelegramAccount.objects.get(telegram_id=777)
        self.assertEqual(acc.user.username, "guli_tg")
        self.assertEqual(acc.user.profile.phone, "+998901234567")
        self.assertEqual(acc.user.profile.role, "oila")
        self.assertFalse(acc.user.has_usable_password())
        self.assertTrue(ActivityLog.objects.filter(action="telegram_register", user=acc.user).exists())
        # signed in now; the finish step saves the region and goes on to `next`
        r = self.client.post(reverse("telegram_finish"), {"region": "Buxoro viloyati", "district": "G'ijduvon"})
        self.assertRedirects(r, "/shajaralarim/", fetch_redirect_response=False)
        acc.user.profile.refresh_from_db()
        self.assertEqual(acc.user.profile.region, "Buxoro viloyati")
        # the token can't sign anyone in twice
        self.assertEqual(self.poll()["status"], "none")

    def test_someone_elses_contact_is_refused(self):
        from .models import TelegramAccount
        req = self.start()
        self.hook(self.tg_message(text=f"/start {req.token}"))
        self.hook(self.tg_message(contact={"user_id": 999, "phone_number": "998900000000", "first_name": "X"}))
        self.assertFalse(TelegramAccount.objects.exists())
        self.assertEqual(self.poll()["status"], "contact")

    def test_linked_user_confirms_with_button(self):
        from .models import TelegramAccount, TelegramAuthRequest
        user = User.objects.create_user("eski", first_name="Eski")
        TelegramAccount.objects.create(user=user, telegram_id=555)
        req = self.start("?maqsad=kirish")
        self.hook(self.tg_message(tg_id=555, text=f"/start {req.token}"))
        self.assertEqual(self.poll()["status"], "confirm")
        # a different Telegram user can't press the button for them
        self.hook({"update_id": 2, "callback_query": {"id": "q", "data": f"ok:{req.token}", "from": {"id": 1},
                                                      "message": {"message_id": 9, "chat": {"id": 1}}}})
        self.assertEqual(self.poll()["status"], "confirm")
        self.hook({"update_id": 3, "callback_query": {"id": "q", "data": f"ok:{req.token}", "from": {"id": 555},
                                                      "message": {"message_id": 9, "chat": {"id": 555}}}})
        d = self.poll()
        self.assertEqual(d["status"], "ok")
        self.assertEqual(d["redirect"], reverse("my_trees"))
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.id)
        self.assertEqual(TelegramAuthRequest.objects.get(pk=req.pk).status, "used")

    def test_decline_and_other_browser_get_nothing(self):
        from .models import TelegramAccount
        user = User.objects.create_user("eski2")
        TelegramAccount.objects.create(user=user, telegram_id=556)
        req = self.start()
        self.hook(self.tg_message(tg_id=556, text=f"/start {req.token}"))
        # another browser (no token in its session) learns nothing
        other = self.client_class()
        self.assertEqual(other.get(reverse("telegram_status")).json()["status"], "none")
        self.hook({"update_id": 4, "callback_query": {"id": "q", "data": f"no:{req.token}", "from": {"id": 556},
                                                      "message": {"message_id": 9, "chat": {"id": 556}}}})
        self.assertEqual(self.poll()["status"], "rejected")
        self.assertNotIn("_auth_user_id", self.client.session)

    def _invite(self):
        from datetime import timedelta
        from django.utils import timezone
        from .models import Family, TreeInvite
        owner = User.objects.create_user("egasi", first_name="Ega")
        root = person("Ota", "Karimov", added_by=owner)
        son = person("Guli", "Karimova", gender="ayol", added_by=owner,
                     child_family=Family.objects.create(father=root))
        tree = Tree.objects.create(owner=owner, root_person=root, name="Karimovlar")
        invite = TreeInvite.objects.create(tree=tree, person=son, role="muharrir", created_by=owner,
                                           expires_at=timezone.now() + timedelta(days=30))
        return tree, son, invite

    def open_button_url(self):
        for method, p in reversed(self.sent):
            for row in (p.get("reply_markup") or {}).get("inline_keyboard", []):
                for button in row:
                    if "url" in button:
                        return button["url"].replace("https://e-shajara.uz", "")
        return None

    def test_invite_page_one_telegram_button_joins_new_person_at_once(self):
        from .models import TreeMember, UserProfile
        tree, card, invite = self._invite()
        page = self.client.get(reverse("invite_accept", args=[invite.token]))
        self.assertContains(page, "Telegram orqali qo'shilish")
        self.assertContains(page, f"taklif={invite.token}")
        req = self.start(f"?taklif={invite.token}&rol=oila&next=/taklif/{invite.token}/")
        self.assertEqual(req.invite, invite)
        self.hook(self.tg_message(text=f"/start {req.token}"))
        self.hook(self.tg_message(contact={"user_id": 777, "phone_number": "998901234567", "first_name": "Guli"}))
        member = TreeMember.objects.get(tree=tree)                       # joined in the bot, no second click
        self.assertEqual(member.person, card)
        self.assertTrue(UserProfile.objects.get(user=member.user).tour_done)
        self.assertTrue(any("Karimovlar" in p.get("text", "") for m, p in self.sent if m == "sendMessage"))
        # the browser that started goes straight to the map, with the welcome, no region questions
        d = self.poll()
        self.assertEqual(d, {"status": "ok", "redirect": reverse("index", args=[tree.url_key])})
        self.assertContains(self.client.get(d["redirect"]), "Xush kelibsiz, Guli!")

    def test_bot_button_opens_the_tree_when_the_browser_is_gone(self):
        from .models import TreeMember
        tree, card, invite = self._invite()
        req = self.start(f"?taklif={invite.token}")
        self.hook(self.tg_message(text=f"/start {req.token}"))
        self.hook(self.tg_message(contact={"user_id": 777, "phone_number": "998901234567", "first_name": "Guli"}))
        url = self.open_button_url()
        self.assertIn("/kirish/havola/", url)
        phone = self.client_class()                                       # Telegram closed the first browser
        r = phone.get(url)
        self.assertRedirects(r, reverse("index", args=[tree.url_key]), fetch_redirect_response=False)
        self.assertEqual(int(phone.session["_auth_user_id"]), TreeMember.objects.get(tree=tree).user_id)
        self.assertContains(phone.get(reverse("index", args=[tree.url_key])), "Xush kelibsiz, Guli!")
        self.assertRedirects(phone.get(url), reverse("login"), fetch_redirect_response=False)   # once only

    def test_existing_account_confirms_and_joins_too(self):
        from .models import TelegramAccount, TreeMember
        tree, card, invite = self._invite()
        user = User.objects.create_user("bor_hisob", first_name="Guli")
        TelegramAccount.objects.create(user=user, telegram_id=555)
        req = self.start(f"?taklif={invite.token}")
        self.hook(self.tg_message(tg_id=555, text=f"/start {req.token}"))
        self.assertFalse(TreeMember.objects.exists())                     # nothing before they confirm
        self.hook({"update_id": 3, "callback_query": {"id": "q", "data": f"ok:{req.token}", "from": {"id": 555},
                                                      "message": {"message_id": 9, "chat": {"id": 555}}}})
        self.assertEqual(TreeMember.objects.get(tree=tree).user, user)
        self.assertIn("/kirish/havola/", self.open_button_url())
        self.assertEqual(self.poll()["redirect"], reverse("index", args=[tree.url_key]))

    def test_webhook_needs_the_secret(self):
        self.assertEqual(self.hook({}, secret="wrong").status_code, 404)
        self.assertEqual(self.hook({}, header="wrong").status_code, 404)
        self.assertEqual(self.hook({}).status_code, 200)

    def test_expired_link(self):
        from datetime import timedelta
        from django.utils import timezone
        from .models import TelegramAuthRequest
        req = self.start()
        TelegramAuthRequest.objects.filter(pk=req.pk).update(created_at=timezone.now() - timedelta(minutes=11))
        self.hook(self.tg_message(text=f"/start {req.token}"))
        self.assertIn("muddati tugagan", self.sent[-1][1]["text"])
        self.assertEqual(self.poll()["status"], "expired")


class TelegramOffTests(TestCase):
    def test_without_bot_the_old_form_shows(self):
        r = self.client.get(reverse("register"))
        self.assertNotContains(r, 'id="tg-first"')
        self.assertRedirects(self.client.get(reverse("telegram_start")), reverse("register"))


@override_settings(TELEGRAM_BOT_TOKEN="123:abc", TELEGRAM_BOT_USERNAME="eshajara_test_bot",
                   TELEGRAM_WEBHOOK_SECRET="s3cret", SITE_URL="https://e-shajara.uz")
class TelegramSwitchTests(TestCase):
    """The Telegram buttons show only for a connected bot, and the admin can close sign-up."""

    def setUp(self):
        from django.core.cache import cache
        cache.delete("site-setting")
        self.admin = User.objects.create_user("bosh", password="pw-12345678", is_staff=True)

    def test_not_connected_bot_stays_hidden(self):
        self.assertNotContains(self.client.get(reverse("register")), 'id="tg-first"')
        self.assertNotContains(self.client.get(reverse("login")), "Telegram orqali kirish")
        self.assertRedirects(self.client.get(reverse("telegram_start")), reverse("register"))

    def test_admin_connects_then_switches_signup_off(self):
        from unittest import mock
        from . import telegram_bot
        self.client.force_login(self.admin)
        page = self.client.get(reverse("boshqaruv:system"))
        self.assertContains(page, "Telegram orqali ro'yxatdan o'tish")
        # a wrong token: refused, buttons stay hidden
        with mock.patch.object(telegram_bot, "call", return_value=None):
            r = self.client.post(reverse("boshqaruv:system_telegram"), {"action": "check"}, follow=True)
        self.assertContains(r, "Token noto")
        self.assertFalse(telegram_bot.enabled())
        # the right bot: connected
        def fake(method, **p):
            return {"username": "eshajara_test_bot"} if method == "getMe" else True
        with mock.patch.object(telegram_bot, "call", side_effect=fake):
            self.client.post(reverse("boshqaruv:system_telegram"), {"action": "check"})
        self.assertTrue(telegram_bot.signup_open())
        self.client.logout()
        self.assertContains(self.client.get(reverse("register")), 'id="tg-first"')
        # sign-up switched off: register shows the old form, login keeps the Telegram button
        self.client.force_login(self.admin)
        self.client.post(reverse("boshqaruv:system_telegram"), {"action": "off"})
        self.client.logout()
        self.assertNotContains(self.client.get(reverse("register")), 'id="tg-first"')
        self.assertContains(self.client.get(reverse("login")), "Telegram orqali kirish")
        self.assertRedirects(self.client.get(reverse("telegram_start")), reverse("register"))
        self.assertEqual(self.client.get(reverse("telegram_start") + "?maqsad=kirish").status_code, 200)


@override_settings(TELEGRAM_BOT_TOKEN="123:abc", TELEGRAM_BOT_USERNAME="eshajara_test_bot")
class TelegramAdminPageTests(TestCase):
    """Staff see the people who came through Telegram: picture, number, activity."""

    def setUp(self):
        import shutil
        import tempfile
        from django.core.cache import cache
        from .models import SiteSetting
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        media = self.settings(MEDIA_ROOT=self.media)
        media.enable()
        self.addCleanup(media.disable)
        SiteSetting.objects.get_or_create(pk=1)
        SiteSetting.objects.filter(pk=1).update(telegram_ok_bot="eshajara_test_bot")
        cache.delete("site-setting")
        self.admin = User.objects.create_user("bosh2", password="pw-12345678", is_staff=True)

    def account(self, **extra):
        from .models import TelegramAccount, UserProfile
        user = User.objects.create_user(extra.pop("username", "guli_tg"), first_name="Guli", last_name="Rahimova")
        UserProfile.objects.create(user=user, region="Buxoro viloyati")
        return TelegramAccount.objects.create(user=user, telegram_id=extra.pop("telegram_id", 777),
                                              tg_username="guli_tg", phone="+998901234567", **extra)

    def test_photo_is_fetched_and_only_staff_can_open_it(self):
        from unittest import mock
        from . import telegram_bot
        acc = self.account()
        jpeg = b"\xff\xd8\xff\xe0fake-jpeg"
        def fake(method, **p):
            if method == "getUserProfilePhotos":
                return {"photos": [[{"file_id": "small"}, {"file_id": "big"}]]}
            if method == "getFile":
                self.assertEqual(p["file_id"], "small")
                return {"file_path": "photos/file_1.jpg"}
        with mock.patch.object(telegram_bot, "call", side_effect=fake), \
                mock.patch.object(telegram_bot, "_download", return_value=jpeg):
            self.assertTrue(telegram_bot.fetch_photo(acc))
        acc.refresh_from_db()
        self.assertTrue(acc.photo.name.startswith("people/telegram/"))
        url = reverse("boshqaruv:telegram_photo", args=[acc.pk])
        self.assertEqual(self.client.get(url).status_code, 302)  # signed out → login
        self.client.force_login(acc.user)
        self.assertEqual(self.client.get(url).status_code, 404)  # not staff
        self.client.force_login(self.admin)
        r = self.client.get(url)
        self.assertEqual(b"".join(r.streaming_content), jpeg)

    def test_no_picture_on_telegram(self):
        from unittest import mock
        from . import telegram_bot
        acc = self.account()
        with mock.patch.object(telegram_bot, "call", return_value={"total_count": 0, "photos": []}):
            self.assertFalse(telegram_bot.fetch_photo(acc))
        acc.refresh_from_db()
        self.assertFalse(acc.photo)
        self.assertIsNotNone(acc.photo_checked_at)

    def test_list_shows_name_phone_and_activity(self):
        acc = self.account()
        Person.objects.create(first_name="Ota", gender="M", added_by=acc.user)
        self.client.force_login(self.admin)
        r = self.client.get(reverse("boshqaruv:telegram_users"))
        self.assertContains(r, "Guli Rahimova")
        self.assertContains(r, "+998901234567")
        self.assertContains(r, "@guli_tg")
        self.assertContains(r, "Buxoro viloyati")
        r = self.client.get(reverse("boshqaruv:telegram_users") + "?q=1234567")
        self.assertContains(r, "Guli Rahimova")
        r = self.client.get(reverse("boshqaruv:telegram_users") + "?q=yoq-odam")
        self.assertNotContains(r, "Guli Rahimova")
        for sort in ("seen", "persons", "trees", "activity"):
            self.assertEqual(self.client.get(reverse("boshqaruv:telegram_users") + f"?sort={sort}&status=built").status_code, 200)
        detail = self.client.get(reverse("boshqaruv:user_detail", args=[acc.user.pk]))
        self.assertContains(detail, "+998901234567")
        self.assertContains(detail, "t.me/guli_tg")

    def test_photo_is_fetched_after_signup(self):
        from unittest import mock
        from . import telegram_bot
        from .models import TelegramAuthRequest
        req = TelegramAuthRequest.issue("register")
        TelegramAuthRequest.objects.filter(pk=req.pk).update(telegram_id=888, status="contact")
        with mock.patch.object(telegram_bot, "call", return_value=None), \
                mock.patch.object(telegram_bot, "fetch_photo") as fetch:
            telegram_bot.handle_update({"message": {"chat": {"id": 888, "type": "private"}, "from": {"id": 888, "first_name": "Ali"},
                                                    "contact": {"user_id": 888, "phone_number": "998900000001", "first_name": "Ali"}}})
        self.assertEqual(fetch.call_count, 1)


class TelegramProfileTests(TestCase):
    """A Telegram account's profile talks about Telegram, not email recovery."""

    def setUp(self):
        from .models import TelegramAccount, UserProfile
        self.user = User.objects.create_user("tg_odam", first_name="Ali")
        self.user.set_unusable_password()
        self.user.save()
        UserProfile.objects.create(user=self.user)
        TelegramAccount.objects.create(user=self.user, telegram_id=4242, tg_username="ali_tg", phone="+998901112233")
        self.client.force_login(self.user)

    def test_profile_and_trees_page(self):
        r = self.client.get(reverse("profile"))
        self.assertContains(r, "Telegram orqali kirish")
        self.assertContains(r, "+998901112233")
        self.assertNotContains(r, "faqat tasdiqlangan email orqali tiklash")
        self.assertNotContains(self.client.get(reverse("my_trees")), "Emailingizni tasdiqlang")

    def test_can_set_a_password_without_the_old_one(self):
        r = self.client.post(reverse("telegram_password"), {"password1": "yangi-parol-12", "password2": "yangi-parol-12"})
        self.assertRedirects(r, reverse("profile") + "#xavfsizlik", fetch_redirect_response=False)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("yangi-parol-12"))
        # still signed in after the password change
        self.assertEqual(self.client.get(reverse("profile")).status_code, 200)
        r = self.client.post(reverse("telegram_password"), {"password1": "qisqa", "password2": "qisqa"}, follow=True)
        self.assertContains(r, "pf-alert-bad")

    def test_password_users_cannot_skip_the_old_password(self):
        other = User.objects.create_user("parolli", password="eski-parol-123")
        self.client.force_login(other)
        self.client.post(reverse("telegram_password"), {"password1": "yangi-parol-12", "password2": "yangi-parol-12"})
        other.refresh_from_db()
        self.assertTrue(other.check_password("eski-parol-123"))
        page = self.client.get(reverse("profile"))
        self.assertContains(page, "faqat admin orqali tiklash")
        self.assertNotContains(page, "email orqali tiklash")


@override_settings(TELEGRAM_BOT_TOKEN="123:abc", TELEGRAM_BOT_USERNAME="eshajara_test_bot",
                   TELEGRAM_WEBHOOK_SECRET="s3cret", SITE_URL="https://e-shajara.uz")
class TelegramLinkOldAccountTests(TestCase):
    """People who signed up with a password tie their account to Telegram — same account, same trees."""

    def setUp(self):
        from unittest import mock
        from django.core.cache import cache
        from . import telegram_bot
        from .models import SiteSetting
        self.sent = []
        patcher = mock.patch.object(telegram_bot, "call", side_effect=lambda method, **p: self.sent.append((method, p)) or {})
        patcher.start()
        self.addCleanup(patcher.stop)
        SiteSetting.objects.get_or_create(pk=1)
        SiteSetting.objects.filter(pk=1).update(telegram_ok_bot="eshajara_test_bot")
        cache.delete("site-setting")
        self.user = User.objects.create_user("eski_odam", first_name="Karim", password="eski-parol-123")
        root = Person.objects.create(first_name="Karim", gender="M", added_by=self.user)
        self.tree = Tree.objects.create(owner=self.user, root_person=root, name="Karimovlar")

    def hook(self, update):
        return self.client.post(reverse("telegram_webhook", args=["s3cret"]), data=json.dumps(update),
                                content_type="application/json", HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN="s3cret")

    def msg(self, tg_id=901, **m):
        return {"message": {"chat": {"id": tg_id, "type": "private"},
                            "from": {"id": tg_id, "first_name": "Karim", "username": "karim_tg"}, **m}}

    def test_password_login_offers_linking_then_links(self):
        from .models import ActivityLog, TelegramAccount, TelegramAuthRequest
        r = self.client.post(reverse("login"), {"username": "eski_odam", "password": "eski-parol-123"})
        self.assertTrue(r["Location"].startswith(reverse("telegram_link_prompt")))
        page = self.client.get(r["Location"])
        self.assertContains(page, "Telegram'ni ulash")
        self.assertContains(self.client.get(reverse("my_trees")), "Telegram'ga ulang")
        wait = self.client.get(reverse("telegram_link") + "?next=/shajaralarim/")
        self.assertContains(wait, "https://t.me/eshajara_test_bot?start=")
        req = TelegramAuthRequest.objects.latest("id")
        self.assertEqual((req.purpose, req.user_id), ("link", self.user.id))
        self.hook(self.msg(text=f"/start {req.token}"))
        self.assertIn("eski_odam", self.sent[-1][1]["text"])
        self.assertEqual(self.client.get(reverse("telegram_status")).json()["status"], "contact")
        self.hook(self.msg(contact={"user_id": 901, "phone_number": "998935554433", "first_name": "Karim"}))
        d = self.client.get(reverse("telegram_status")).json()
        self.assertEqual(d, {"status": "ok", "redirect": "/shajaralarim/"})
        acc = TelegramAccount.objects.get(telegram_id=901)
        self.assertEqual(acc.user, self.user)                    # the same account
        self.assertEqual(self.user.trees.get(), self.tree)       # with its tree
        self.assertEqual(self.user.profile.phone, "+998935554433")
        self.assertTrue(ActivityLog.objects.filter(action="telegram_link", user=self.user).exists())
        self.assertNotContains(self.client.get(reverse("my_trees")), "Telegram'ga ulang")
        # and from now on Telegram signs them in
        self.client.logout()
        self.client.get(reverse("telegram_start") + "?maqsad=kirish")
        login_req = TelegramAuthRequest.objects.latest("id")
        self.hook(self.msg(text=f"/start {login_req.token}"))
        self.hook({"callback_query": {"id": "q", "data": f"ok:{login_req.token}", "from": {"id": 901},
                                      "message": {"message_id": 1, "chat": {"id": 901}}}})
        self.assertEqual(self.client.get(reverse("telegram_status")).json()["status"], "ok")
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.user.id)

    def test_a_telegram_already_used_elsewhere_is_refused(self):
        from .models import TelegramAccount, TelegramAuthRequest
        other = User.objects.create_user("boshqa")
        TelegramAccount.objects.create(user=other, telegram_id=901)
        self.client.force_login(self.user)
        self.client.get(reverse("telegram_link"))
        req = TelegramAuthRequest.objects.latest("id")
        self.hook(self.msg(text=f"/start {req.token}"))
        self.assertIn("boshqa hisobga", self.sent[-1][1]["text"])
        self.assertEqual(self.client.get(reverse("telegram_status")).json()["status"], "rejected")
        self.assertFalse(TelegramAccount.objects.filter(user=self.user).exists())

    def test_linked_users_are_not_asked_again(self):
        from .models import TelegramAccount
        TelegramAccount.objects.create(user=self.user, telegram_id=901)
        r = self.client.post(reverse("login"), {"username": "eski_odam", "password": "eski-parol-123"})
        self.assertFalse(r["Location"].startswith(reverse("telegram_link_prompt")))

    def test_admin_one_time_login_link(self):
        from .models import LoginLink
        admin = User.objects.create_user("bosh3", is_staff=True)
        self.client.force_login(admin)
        r = self.client.post(reverse("boshqaruv:user_detail", args=[self.user.pk]), {"action": "login_link"}, follow=True)
        link = LoginLink.objects.get(user=self.user)
        self.assertContains(r, "/kirish/havola/" + link.token)
        self.client.logout()
        r = self.client.get(reverse("login_link", args=[link.token]))
        self.assertRedirects(r, reverse("telegram_link_prompt"), fetch_redirect_response=False)
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.user.id)
        self.client.logout()
        r = self.client.get(reverse("login_link", args=[link.token]), follow=True)  # only once
        self.assertContains(r, "eskirgan yoki allaqachon")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_admin_sees_progress_and_filter(self):
        from .models import TelegramAccount
        TelegramAccount.objects.create(user=User.objects.create_user("tgli"), telegram_id=5)
        admin = User.objects.create_user("bosh4", is_staff=True)
        self.client.force_login(admin)
        self.assertContains(self.client.get(reverse("boshqaruv:telegram_users")), "Telegram'ga o'tganlar")
        r = self.client.get(reverse("boshqaruv:users") + "?status=no_tg")
        self.assertContains(r, "eski_odam")
        self.assertNotContains(r, "@tgli")
        r = self.client.get(reverse("boshqaruv:users") + "?status=tg")
        self.assertContains(r, "@tgli")


@override_settings(TELEGRAM_BOT_TOKEN="123:abc", TELEGRAM_BOT_USERNAME="eshajara_test_bot",
                   TELEGRAM_WEBHOOK_SECRET="s3cret", SITE_URL="https://e-shajara.uz")
class MessagingTests(TestCase):
    """Admin panel → Telegram broadcasts, personal messages, reminders, site announcements."""

    def setUp(self):
        from unittest import mock
        from django.core.cache import cache
        from . import telegram_bot
        from .models import SiteSetting, TelegramAccount, UserProfile
        self.sent = []
        self.blocked_ids = set()

        def fake(method, **p):
            self.sent.append((method, p))
            if p.get("chat_id") in self.blocked_ids:
                return None, 403, "Forbidden: bot was blocked by the user", 0
            return {"message_id": 1}, 200, "", 0

        patcher = mock.patch.object(telegram_bot, "call_full", side_effect=fake)
        patcher.start()
        self.addCleanup(patcher.stop)
        SiteSetting.objects.get_or_create(pk=1)
        SiteSetting.objects.filter(pk=1).update(telegram_ok_bot="eshajara_test_bot")
        cache.clear()
        self.admin = User.objects.create_user("bosh_admin", password="x", is_staff=True)
        self.users = []
        for i, region in enumerate(["Andijon viloyati", "Andijon viloyati", "Buxoro viloyati"]):
            u = User.objects.create_user(f"odam{i}", first_name=f"Ism{i}")
            UserProfile.objects.create(user=u, region=region)
            TelegramAccount.objects.create(user=u, telegram_id=1000 + i)
            Person.objects.create(first_name=u.first_name, gender="M", added_by=u)
            self.users.append(u)
        User.objects.create_user("telegramsiz")  # no Telegram: never a recipient
        self.client.force_login(self.admin)

    def test_audience_filters(self):
        from . import messaging
        self.assertEqual(messaging.audience_users({}).count(), 3)
        self.assertEqual(messaging.audience_users(messaging.clean_audience({"region": "Andijon viloyati"})).count(), 2)
        Person.objects.create(first_name="Ota", gender="M", added_by=self.users[0])
        self.assertEqual(set(messaging.audience_users({"empty": True})), {self.users[1], self.users[2]})
        self.assertEqual(messaging.clean_audience({"region": "yo'q", "inactive_days": "abc", "joined_after": "x"}), {})

    def test_text_is_escaped_with_bold_and_name(self):
        from . import messaging
        out = messaging.render_text("Salom, {ism}! **Yangi** <script>", self.users[0])
        self.assertEqual(out, "Salom, Ism0! <b>Yangi</b> &lt;script&gt;")

    def test_broadcast_sends_records_results_and_marks_blocked(self):
        from .models import Broadcast, TelegramAccount
        self.blocked_ids = {1001}
        r = self.client.post(reverse("boshqaruv:broadcast_new"), {
            "text": "Assalomu alaykum, {ism}!", "button_text": "Kirish", "button_url": "https://e-shajara.uz/",
            "region": "Andijon viloyati", "action": "send"})
        b = Broadcast.objects.get()
        self.assertRedirects(r, reverse("boshqaruv:broadcast_detail", args=[b.pk]))
        self.assertEqual((b.status, b.total, b.sent, b.blocked, b.failed), ("done", 2, 1, 1, 0))
        self.assertEqual(self.sent[0][1]["text"], "Assalomu alaykum, Ism0!")
        self.assertEqual(self.sent[0][1]["reply_markup"]["inline_keyboard"][0][0]["url"], "https://e-shajara.uz/")
        self.assertIsNotNone(TelegramAccount.objects.get(telegram_id=1001).blocked_at)
        self.assertContains(self.client.get(reverse("boshqaruv:broadcast_detail", args=[b.pk])), "Botni bloklagan")

    def test_stopped_broadcast_sends_nothing_more_and_can_resume(self):
        from . import messaging
        from .models import Broadcast, BroadcastDelivery
        b = Broadcast.objects.create(text="Salom", created_by=self.admin, status="stopped", total=3)
        for u in self.users:
            BroadcastDelivery.objects.create(broadcast=b, user=u, telegram_id=u.telegram.telegram_id)
        messaging.run(b.pk)
        self.assertEqual(self.sent, [])
        self.client.post(reverse("boshqaruv:broadcast_detail", args=[b.pk]), {"action": "resume"})
        b.refresh_from_db()
        self.assertEqual((b.status, b.sent), ("done", 3))

    def test_test_message_goes_only_to_admin(self):
        from .models import Broadcast, TelegramAccount
        r = self.client.post(reverse("boshqaruv:broadcast_new"), {"text": "Sinov", "action": "test"}, follow=True)
        self.assertContains(r, "Telegram ulanmagan")
        TelegramAccount.objects.create(user=self.admin, telegram_id=5)
        self.client.post(reverse("boshqaruv:broadcast_new"), {"text": "Sinov", "action": "test"})
        self.assertEqual([p["chat_id"] for _, p in self.sent], [5])
        self.assertFalse(Broadcast.objects.exists())

    def test_personal_message_from_user_page(self):
        u = self.users[2]
        r = self.client.post(reverse("boshqaruv:user_message", args=[u.pk]), {"text": "Salom {ism}"}, follow=True)
        self.assertContains(r, "yetkazildi")
        self.assertEqual((self.sent[-1][1]["chat_id"], self.sent[-1][1]["text"]), (1002, "Salom Ism2"))
        self.assertContains(r, "Salom {ism}")  # the text, in the history on the page

    def test_staff_only(self):
        self.client.force_login(self.users[0])
        for name in ("boshqaruv:broadcasts", "boshqaruv:reminders", "boshqaruv:announcements"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 404)

    def test_reminders_go_once(self):
        import io
        from datetime import timedelta
        from django.core.cache import cache
        from django.core.management import call_command
        from django.utils import timezone
        from .models import SiteSetting, UserProfile
        User.objects.filter(pk=self.users[0].pk).update(date_joined=timezone.now() - timedelta(days=2))
        # users[1] built a tree and has been away for 20 days
        Person.objects.create(first_name="Ota", gender="M", added_by=self.users[1])
        UserProfile.objects.filter(user=self.users[1]).update(last_seen=timezone.now() - timedelta(days=20))
        SiteSetting.objects.filter(pk=1).update(remind_start_on=True, remind_idle_on=True, remind_idle_days=14)
        cache.delete("site-setting")
        call_command("telegram_eslatmalar", "--hozir", stdout=io.StringIO())
        self.assertEqual(sorted(p["chat_id"] for _, p in self.sent), [1000, 1001])
        self.sent.clear()
        call_command("telegram_eslatmalar", "--hozir", stdout=io.StringIO())
        self.assertEqual(self.sent, [])

    def test_announcement_audience_dismiss_and_counts(self):
        from .models import Announcement
        r = self.client.post(reverse("boshqaruv:announcement_new"), {
            "title": "Yangi bo'lim", "text": "Ko'ring", "link_text": "Ochish", "link_url": "/shajaralarim/",
            "style": "banner", "tone": "info", "audience": "tg", "dismissible": "on", "is_active": "on"})
        self.assertRedirects(r, reverse("boshqaruv:announcements"))
        a = Announcement.objects.get()
        self.client.force_login(self.users[0])
        self.assertContains(self.client.get(reverse("my_trees")), "Yangi bo&#x27;lim")
        url = reverse("announcement_event", args=[a.pk, "seen"])
        self.client.post(url)
        self.client.post(url)
        self.client.post(reverse("announcement_event", args=[a.pk, "close"]))
        a.refresh_from_db()
        self.assertEqual((a.views, a.dismissals), (1, 1))
        self.assertNotContains(self.client.get(reverse("my_trees")), "Yangi bo&#x27;lim")
        self.client.force_login(User.objects.get(username="telegramsiz"))  # audience: Telegram users only
        self.assertNotContains(self.client.get(reverse("my_trees")), "Yangi bo&#x27;lim")


class TrackingAndStatsTests(TestCase):
    """Daily UserDay records, the Statistika page, the user timeline and the faster users list."""

    def setUp(self):
        from .models import UserProfile
        self.admin = User.objects.create_user("stat_admin", password="x", is_staff=True)
        self.user = User.objects.create_user("kuzatuv", password="parol-123", first_name="Ali")
        UserProfile.objects.create(user=self.user, tour_done=True)

    def test_pages_and_time_are_recorded_once_a_minute(self):
        import time
        from unittest import mock
        from .models import UserDay
        self.client.force_login(self.user)
        self.client.get(reverse("my_trees"))
        day = UserDay.objects.get(user=self.user)
        self.assertEqual((day.visits, day.seconds), (1, 30))
        self.client.get(reverse("profile"))
        self.client.get(reverse("profile"))
        # within the minute: counted in the session only
        self.assertEqual(UserDay.objects.get(user=self.user).pages, day.pages)
        real = time.time()
        with mock.patch("shajara.presence.time.time", return_value=real + 120):
            self.client.get(reverse("my_trees"))
        day.refresh_from_db()
        self.assertEqual(day.visits, 1)
        self.assertGreaterEqual(day.seconds, 30 + 115)
        self.assertEqual(day.sections.get("profile"), 2)
        self.assertEqual(day.pages, 4)
        with mock.patch("shajara.presence.time.time", return_value=real + 3600):
            self.client.get(reverse("my_trees"))
        day.refresh_from_db()
        self.assertEqual(day.visits, 2)  # an hour of silence → a new visit

    def test_admin_panel_pages_are_not_counted_as_site_use(self):
        from .models import UserDay
        self.client.force_login(self.admin)
        self.client.get(reverse("boshqaruv:dashboard"))
        self.assertFalse(UserDay.objects.filter(user=self.admin).exists())

    def make_days(self, user, *days_ago, seconds=600):
        from datetime import timedelta
        from django.utils import timezone
        from .models import UserDay
        now = timezone.now()
        for n in days_ago:
            at = now - timedelta(days=n)
            UserDay.objects.create(user=user, date=timezone.localdate(at), first_seen=at, last_seen=at, seconds=seconds)

    def test_stats_page_retention_funnel_and_churn(self):
        from datetime import timedelta
        from django.utils import timezone
        User.objects.filter(pk=self.user.pk).update(date_joined=timezone.now() - timedelta(days=40))
        self.make_days(self.user, 40, 39, 32, 20)   # came back on day 1, and later; away 20 days
        for i in range(5):
            Person.objects.create(first_name=f"P{i}", gender="M", added_by=self.user)
        self.client.force_login(self.admin)
        r = self.client.get(reverse("boshqaruv:stats"))
        self.assertEqual(r.status_code, 200)
        self.assertIn(self.user, r.context["churn"])
        one_day = r.context["retention"][0]
        self.assertGreaterEqual(one_day["back"], 1)
        funnel = {s["label"]: s["n"] for s in r.context["funnel"]}
        self.assertEqual(funnel["5+ shaxs kiritdi"], 1)

    def test_churn_reminder_button_sends_to_selected(self):
        from unittest import mock
        from django.core.cache import cache
        from django.test import override_settings
        from . import telegram_bot
        from .models import Broadcast, SiteSetting, TelegramAccount
        TelegramAccount.objects.create(user=self.user, telegram_id=77)
        SiteSetting.objects.get_or_create(pk=1)
        SiteSetting.objects.filter(pk=1).update(telegram_ok_bot="eshajara_test_bot")
        cache.clear()
        self.client.force_login(self.admin)
        with override_settings(TELEGRAM_BOT_TOKEN="1:a", TELEGRAM_BOT_USERNAME="eshajara_test_bot"), \
                mock.patch.object(telegram_bot, "call_full", return_value=({"message_id": 1}, 200, "", 0)) as call:
            self.client.post(reverse("boshqaruv:stats"), {"action": "remind", "user": [self.user.pk]})
        self.assertEqual(call.call_args.kwargs["chat_id"], 77)
        self.assertEqual(Broadcast.objects.get().sent, 1)

    def test_user_page_shows_timeline(self):
        self.make_days(self.user, 3, 1)
        self.client.force_login(self.admin)
        r = self.client.get(reverse("boshqaruv:user_detail", args=[self.user.pk]))
        self.assertContains(r, "Saytdagi kunlari")
        self.assertEqual(r.context["timeline"]["summary"]["active_days"], 2)

    def test_users_list_counts_without_multiplying_joins(self):
        from .models import ActivityLog
        for i in range(3):
            Person.objects.create(first_name=f"P{i}", gender="M", added_by=self.user)
        for _ in range(4):
            ActivityLog.objects.create(user=self.user, action="login")
        self.client.force_login(self.admin)
        r = self.client.get(reverse("boshqaruv:users") + "?sort=persons")
        row = next(u for u in r.context["page"] if u.pk == self.user.pk)
        self.assertEqual((row.person_count, row.activity_count, row.tree_count), (3, 4, 0))
        self.assertEqual(r.context["page"][0].pk, self.user.pk)


class AdminTreeManagementTests(TestCase):
    """Admin panel → Shajaralar: score, growth filters, settings, owner, members, backup before delete."""

    def setUp(self):
        import tempfile
        from django.core.cache import cache
        from django.test import override_settings
        from .models import Family
        cache.clear()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.backups = tmp.name
        over = override_settings(TREE_BACKUP_DIR=tmp.name)
        over.enable()
        self.addCleanup(over.disable)
        self.admin = User.objects.create_user("tree_admin", password="x", is_staff=True)
        self.owner = User.objects.create_user("egasi")
        self.other = User.objects.create_user("qarindosh")
        father = Person.objects.create(first_name="Ota", gender="erkak", added_by=self.owner, birth_year="1950")
        mother = Person.objects.create(first_name="Ona", gender="ayol", added_by=self.owner)
        fam = Family.objects.create(father=father, mother=mother)
        self.root = Person.objects.create(first_name="Bola", gender="erkak", added_by=self.owner, child_family=fam,
                                          birth_region="Andijon viloyati")
        self.tree = Tree.objects.create(owner=self.owner, root_person=self.root, name="Sinov oilasi")
        lonely = Person.objects.create(first_name="Yolg'iz", gender="erkak", added_by=self.other)
        self.empty = Tree.objects.create(owner=self.other, root_person=lonely, name="Bo'sh shajara")
        self.client.force_login(self.admin)

    def test_list_shows_score_and_filters(self):
        r = self.client.get(reverse("boshqaruv:trees"))
        row = next(t for t in r.context["page"] if t.pk == self.tree.pk)
        self.assertEqual((row.people_count, row.new_30), (3, 3))
        self.assertGreater(row.score, 0)
        empty = self.client.get(reverse("boshqaruv:trees") + "?status=empty")
        self.assertEqual([t.pk for t in empty.context["page"]], [self.empty.pk])
        self.assertEqual(r.context["summary"]["empty"], 1)

    def test_score_parts_add_up(self):
        from .admin_trees import score
        s = score({"n": 30, "year": 30, "place": 30, "photo": 30, "stories": 5, "new_30": 0, "last": None}, members=1)
        self.assertEqual(s["total"], 100)
        self.assertEqual(score(None)["total"], 0)

    def test_settings_owner_and_members(self):
        from .models import TreeMember
        url = reverse("boshqaruv:tree_detail", args=[self.tree.pk])
        r = self.client.post(url, {"action": "settings", "name": "Yangi nom", "description": "", "kind": "oilaviy",
                                   "visibility": "private", "subject": "", "era": ""})
        self.assertRedirects(r, url)
        self.tree.refresh_from_db()
        self.assertEqual(self.tree.name, "Yangi nom")

        self.client.post(url, {"action": "member_add", "username": "qarindosh", "role": "kuzatuvchi"})
        m = TreeMember.objects.get(tree=self.tree, user=self.other)
        self.assertEqual(m.role, "kuzatuvchi")
        self.client.post(url, {"action": "member_role", "member": m.pk, "role": "muharrir"})
        m.refresh_from_db()
        self.assertEqual(m.role, "muharrir")

        self.client.post(url, {"action": "owner", "username": "qarindosh", "keep_old": "1"})
        self.tree.refresh_from_db()
        self.assertEqual(self.tree.owner, self.other)
        self.assertFalse(TreeMember.objects.filter(tree=self.tree, user=self.other).exists())
        self.assertEqual(TreeMember.objects.get(tree=self.tree, user=self.owner).role, "muharrir")

        old = TreeMember.objects.get(tree=self.tree, user=self.owner)
        self.client.post(url, {"action": "member_remove", "member": old.pk})
        self.assertFalse(TreeMember.objects.filter(tree=self.tree).exists())

    def test_delete_writes_backup_first(self):
        import json
        import os
        url = reverse("boshqaruv:tree_detail", args=[self.tree.pk])
        self.client.post(url, {"action": "delete", "confirm_name": "noto'g'ri"})
        self.assertTrue(Tree.objects.filter(pk=self.tree.pk).exists())
        r = self.client.post(url, {"action": "delete", "confirm_name": "Sinov oilasi"}, follow=True)
        self.assertFalse(Tree.objects.filter(pk=self.tree.pk).exists())
        self.assertTrue(Person.objects.filter(pk=self.root.pk).exists())
        files = os.listdir(self.backups)
        self.assertEqual(len(files), 1)
        data = json.load(open(os.path.join(self.backups, files[0]), encoding="utf-8"))
        self.assertEqual((data["tree_name"], data["owner"], len(data["people"])), ("Sinov oilasi", "egasi", 3))
        self.assertContains(r, "zaxirasi")
        dl = self.client.get(reverse("boshqaruv:tree_backup_file", args=[files[0]]))
        self.assertEqual(dl.status_code, 200)
        self.assertEqual(self.client.get(reverse("boshqaruv:tree_backup_file", args=["..%2Fx.json"])).status_code, 404)

    def test_backup_download_and_staff_only(self):
        r = self.client.get(reverse("boshqaruv:tree_backup", args=[self.tree.pk]))
        self.assertEqual(r.json()["tree_name"], "Sinov oilasi")
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(reverse("boshqaruv:tree_detail", args=[self.tree.pk])).status_code, 404)


class ConfigSettingsTests(TestCase):
    """Admin panel → Sozlamalar: values in the database, defaults in code, applied on the site."""

    def setUp(self):
        from . import config
        config.forget()
        self.addCleanup(config.forget)
        self.admin = User.objects.create_user("cfg_admin", password="x", is_staff=True)

    def test_defaults_coerce_and_save(self):
        from . import config
        from .models import ConfigValue
        self.assertEqual(config.get("max_active_invites"), 20)
        with self.assertRaises(ValueError):
            config.coerce(config.BY_KEY["photo_max_mb"], "99")
        with self.assertRaises(ValueError):
            config.coerce(config.BY_KEY["bot_welcome"], "   ")
        self.assertEqual(config.coerce(config.BY_KEY["match_name_gate"], "0,9"), 0.9)
        config.save({"max_active_invites": 3})
        self.assertEqual(config.get("max_active_invites"), 3)
        config.save({"max_active_invites": 20})          # back to default → row removed
        self.assertFalse(ConfigValue.objects.exists())
        ConfigValue.objects.create(key="online_minutes", value="buzuq")   # broken value → default
        config.forget()
        self.assertEqual(config.get("online_minutes"), 5)

    def test_settings_page_is_staff_only_and_saves(self):
        from . import config
        from .models import ActivityLog
        url = reverse("boshqaruv:config")
        plain = User.objects.create_user("oddiy", password="x")
        self.client.force_login(plain)
        self.assertNotEqual(self.client.get(url).status_code, 200)
        self.client.force_login(self.admin)
        r = self.client.get(url)
        self.assertContains(r, "Cheklovlar")
        self.assertContains(r, "Texnik ishlar rejimi")
        data = {"section": "limits", "max_active_invites": "30", "photo_max_mb": "15", "photos_per_upload": "10",
                "photos_per_person": "20", "photos_per_day": "60", "map_image_max_mb": "20",
                "online_minutes": "5"}
        r = self.client.post(url, {**data, "photo_max_mb": "99"})
        self.assertContains(r, "1 dan 24 gacha")
        self.assertEqual(config.get("max_active_invites"), 20)   # nothing saved while one field is wrong
        self.client.post(url, data)
        self.assertEqual(config.get("max_active_invites"), 30)
        self.assertTrue(ActivityLog.objects.filter(action="admin_config", user=self.admin).exists())
        self.assertContains(self.client.get(url), "o'zgartirilgan")
        self.client.post(url, {"reset": "max_active_invites"})
        self.assertEqual(config.get("max_active_invites"), 20)
        # an unticked checkbox means "off"
        self.client.post(url, {"section": "tech", "maintenance_text": "Tez qaytamiz", "error_alerts_on": "on"})
        self.assertFalse(config.get("maintenance_on"))
        self.assertTrue(config.get("error_alerts_on"))

    def test_maintenance_mode_closes_site_but_not_for_staff(self):
        from . import config
        config.save({"maintenance_on": True, "maintenance_text": "Ertaga ochamiz"})
        r = self.client.get(reverse("landing"))
        self.assertEqual(r.status_code, 503)
        self.assertContains(r, "Ertaga ochamiz", status_code=503)
        self.assertEqual(self.client.get(reverse("login")).status_code, 200)
        self.client.force_login(self.admin)
        self.assertNotEqual(self.client.get(reverse("landing")).status_code, 503)

    def test_password_signup_can_be_closed(self):
        from . import config
        config.save({"signup_password_open": False})
        r = self.client.get(reverse("register"))
        self.assertContains(r, "vaqtincha yopiq")
        r = self.client.post(reverse("register"), {"username": "yangi", "password1": "Qwerty!2345",
                                                   "password2": "Qwerty!2345"})
        self.assertRedirects(r, reverse("register"), fetch_redirect_response=False)
        self.assertFalse(User.objects.filter(username="yangi").exists())

    def test_bot_welcome_text_comes_from_settings(self):
        from unittest import mock
        from django.test import override_settings
        over = override_settings(TELEGRAM_BOT_TOKEN="123:abc", TELEGRAM_BOT_USERNAME="eshajara_test_bot",
                                 TELEGRAM_WEBHOOK_SECRET="s3cret", SITE_URL="https://e-shajara.uz")
        over.enable()
        self.addCleanup(over.disable)
        from django.core.cache import cache
        from . import config, telegram_bot
        from .models import SiteSetting
        SiteSetting.objects.get_or_create(pk=1)
        SiteSetting.objects.filter(pk=1).update(telegram_ok_bot="eshajara_test_bot", telegram_signup=True)
        cache.delete("site-setting")
        config.save({"bot_welcome": "Salom, **do'st**!"})
        sent = []
        with mock.patch.object(telegram_bot, "call", side_effect=lambda m, **p: sent.append(p) or {}):
            self.client.post(reverse("telegram_webhook", args=["s3cret"]), content_type="application/json",
                             data=json.dumps({"update_id": 1, "message": {
                                 "message_id": 1, "chat": {"id": 5, "type": "private"},
                                 "from": {"id": 5, "first_name": "A"}, "text": "/start"}}),
                             HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN="s3cret")
        self.assertTrue(any("Salom, <b>do'st</b>!" in p.get("text", "") for p in sent), sent)

    def test_error_alert_is_throttled(self):
        from unittest import mock
        from django.core.cache import cache
        from django.test import RequestFactory
        from . import config, maintenance
        cache.clear()
        request = RequestFactory().get("/xato/")
        with mock.patch.object(maintenance.threading, "Thread") as thread:
            try:
                raise RuntimeError("boom")
            except RuntimeError:
                maintenance.on_request_exception(None, request=request)
            self.assertFalse(thread.called)               # alerts off by default
            config.save({"error_alerts_on": True})
            for _ in range(3):
                try:
                    raise RuntimeError("boom")
                except RuntimeError:
                    maintenance.on_request_exception(None, request=request)
            self.assertEqual(thread.call_count, 1)


class PasswordResetTelegramTests(TestCase):
    """Forgot the password: the bot sends a one-time sign-in link; no email anywhere."""

    def setUp(self):
        from unittest import mock
        from django.core.cache import cache
        from django.test import override_settings
        from . import telegram_bot
        from .models import SiteSetting, TelegramAccount, UserProfile
        cache.clear()
        over = override_settings(TELEGRAM_BOT_TOKEN="123:abc", TELEGRAM_BOT_USERNAME="eshajara_test_bot",
                                 TELEGRAM_WEBHOOK_SECRET="s3cret", SITE_URL="https://e-shajara.uz")
        over.enable()
        self.addCleanup(over.disable)
        SiteSetting.objects.get_or_create(pk=1)
        SiteSetting.objects.filter(pk=1).update(telegram_ok_bot="eshajara_test_bot", telegram_signup=True)
        cache.delete("site-setting")
        self.sent = []
        patcher = mock.patch.object(telegram_bot, "call", side_effect=lambda m, **p: self.sent.append(p) or {})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.user = User.objects.create_user("unutgan", email="old@example.com", password="eski-parol-1")
        UserProfile.objects.create(user=self.user, phone="+998901112233")
        TelegramAccount.objects.create(user=self.user, telegram_id=4242)
        self.plain = User.objects.create_user("ulanmagan", password="eski-parol-2")

    def link_from_bot(self):
        import re as _re
        buttons = [p["reply_markup"]["inline_keyboard"][0][0]["url"] for p in self.sent if "reply_markup" in p]
        self.assertTrue(buttons, self.sent)
        return _re.sub(r"^https://e-shajara\.uz", "", buttons[-1])

    def test_bot_sends_one_time_link_then_new_password(self):
        page = self.client.get(reverse("password_reset"))
        self.assertContains(page, "Telegram orqali kirish")
        self.assertNotContains(page, "email")
        r = self.client.post(reverse("password_reset"), {"login": "unutgan"})
        self.assertRedirects(r, reverse("password_reset"), fetch_redirect_response=False)
        page = self.client.get(reverse("password_reset"))
        self.assertContains(page, "kirish havolasini yubordi")
        link = self.link_from_bot()
        r = self.client.get(link)
        self.assertRedirects(r, reverse("profile") + "#xavfsizlik", fetch_redirect_response=False)
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.user.pk)
        self.client.post(reverse("telegram_password"), {"password1": "Yangi-parol-77", "password2": "Yangi-parol-77"})
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("Yangi-parol-77"))
        self.client.logout()
        self.assertEqual(self.client.get(link).status_code, 302)       # used once
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_phone_finds_account_and_requests_are_throttled(self):
        for _ in range(3):
            self.client.post(reverse("password_reset"), {"login": "90 111 22 33"})
        self.assertEqual(sum(1 for p in self.sent if "reply_markup" in p), 1)

    def test_unlinked_or_unknown_account_gets_same_answer_and_support_contact(self):
        from . import config
        config.save({"support_contact": "@yordam_admin"})
        self.addCleanup(config.forget)
        for name in ("ulanmagan", "hech_kim_yoq"):
            self.client.post(reverse("password_reset"), {"login": name})
            page = self.client.get(reverse("password_reset"))
            self.assertContains(page, "kirish havolasini yubordi")
            self.assertContains(page, "@yordam_admin")
        self.assertFalse(any("reply_markup" in p for p in self.sent))

    def test_email_pages_are_gone_and_old_email_still_signs_in(self):
        from django.urls import NoReverseMatch
        for name in ("email_setup", "email_verify", "password_reset_verify"):
            with self.assertRaises(NoReverseMatch):
                reverse(name)
        self.assertEqual(self.client.get("/email/tasdiqlash/").status_code, 404)
        r = self.client.post(reverse("login"), {"username": "old@example.com", "password": "eski-parol-1"})
        self.assertEqual(r.status_code, 302)


class QuickStartTests(TestCase):
    """First visit: «Shajaralarim» starts the tree right there — you and your parents in one form."""

    def setUp(self):
        self.user = User.objects.create_user("yangi_kelgan", password="pw-12345678", first_name="Malika")
        self.client.force_login(self.user)

    def test_welcome_page_has_the_form_and_keeps_the_tour_quiet(self):
        page = self.client.get(reverse("my_trees"))
        self.assertContains(page, 'action="%s"' % reverse("tree_quick_start"))
        self.assertContains(page, "data-tour-quiet")
        self.assertContains(page, 'value="Malika"')

    def test_creates_tree_with_parents(self):
        r = self.client.post(reverse("tree_quick_start"), {
            "first_name": "Malika", "last_name": "Karimova", "gender": "ayol",
            "father_name": "Karim", "mother_name": "Zuhra"})
        tree = Tree.objects.get(owner=self.user)
        self.assertRedirects(r, reverse("index", args=[tree.url_key]), fetch_redirect_response=False)
        self.assertEqual(tree.name, "Karimovlar oilasi")
        me = tree.root_person
        self.assertEqual(me.gender, "ayol")
        self.assertEqual(me.child_family.father.full_name, "Karim Karimov")
        self.assertEqual(me.child_family.mother.first_name, "Zuhra")
        self.assertEqual(ActivityLog.objects.filter(user=self.user, action="person_add").count(), 2)

    def test_only_a_name_is_needed(self):
        self.client.post(reverse("tree_quick_start"), {"first_name": "Malika"})
        tree = Tree.objects.get(owner=self.user)
        self.assertEqual(tree.name, "Malikaning oilasi")
        self.assertIsNone(tree.root_person.child_family_id)
        r = self.client.post(reverse("tree_quick_start"), {"first_name": "  "})
        self.assertRedirects(r, reverse("my_trees"), fetch_redirect_response=False)
        self.assertEqual(Tree.objects.filter(owner=self.user).count(), 1)


class AdminStoriesAndPhotosTests(TestCase):
    """Admin panel → Hikoyalar / Suratlar: everything families wrote and uploaded, staff only, logged."""

    def setUp(self):
        import io
        import shutil
        import tempfile
        from PIL import Image
        from django.core.cache import cache
        from django.core.files.base import ContentFile
        from .models import PersonPhoto, PersonStory
        cache.clear()
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, True)
        over = override_settings(MEDIA_ROOT=media)
        over.enable()
        self.addCleanup(over.disable)
        self.admin = User.objects.create_user("kontent_admin", password="x", is_staff=True)
        self.family = User.objects.create_user("oila_egasi", password="x")
        self.person = person("Rahmonqul", "Yusupov", added_by=self.family)
        self.tree = Tree.objects.create(owner=self.family, root_person=self.person, name="Yusupovlar")
        self.story = PersonStory.objects.create(person=self.person, author=self.family, title="O'rik bog'i",
                                                when="1975", text="Bobom har bahor o'rik ekardi.")
        buf = io.BytesIO()
        Image.new("RGB", (40, 30), (120, 160, 120)).save(buf, "JPEG")
        self.photo = PersonPhoto(person=self.person, story=self.story, caption="Bog'da", uploaded_by=self.family)
        self.photo.image.save("x.jpg", ContentFile(buf.getvalue()), save=True)

    def test_staff_only(self):
        self.client.force_login(self.family)
        for name in ("stories", "photos"):
            self.assertNotEqual(self.client.get(reverse(f"boshqaruv:{name}")).status_code, 200)
        self.assertNotEqual(self.client.get(reverse("boshqaruv:photo_file", args=[self.photo.pk])).status_code, 200)

    def test_lists_show_content_with_tree_and_are_logged_once(self):
        self.client.force_login(self.admin)
        r = self.client.get(reverse("boshqaruv:stories"))
        self.assertContains(r, "O&#x27;rik bog&#x27;i")
        self.assertContains(r, "Yusupovlar")
        self.assertContains(r, reverse("boshqaruv:photo_file", args=[self.photo.pk]))
        self.client.get(reverse("boshqaruv:stories") + "?q=bahor")
        self.assertEqual(ActivityLog.objects.filter(user=self.admin, action="admin_view_private").count(), 1)
        r = self.client.get(reverse("boshqaruv:photos") + "?joyi=story")
        self.assertContains(r, "Bog&#x27;da")
        self.assertEqual(self.client.get(reverse("boshqaruv:photos") + "?joyi=gallery").context["page"].paginator.count, 0)
        f = self.client.get(reverse("boshqaruv:photo_file", args=[self.photo.pk]))
        self.assertEqual(f.status_code, 200)
        self.assertEqual(f["Content-Type"], "image/jpeg")

    def test_profile_pictures_are_listed_served_and_deletable(self):
        import io
        from PIL import Image
        from django.core.files.base import ContentFile
        buf = io.BytesIO()
        Image.new("RGB", (20, 20), (200, 100, 50)).save(buf, "JPEG")
        self.person.photo.save("avatar.jpg", ContentFile(buf.getvalue()), save=True)
        self.client.force_login(self.admin)
        url = reverse("boshqaruv:profile_photo_file", args=[self.person.pk])
        r = self.client.get(reverse("boshqaruv:photos"))
        self.assertEqual(r.context["page"].paginator.count, 2)
        self.assertContains(r, url)
        self.assertContains(r, reverse("boshqaruv:photo_file", args=[self.photo.pk]))
        only = self.client.get(reverse("boshqaruv:photos") + "?joyi=profile").context["page"]
        self.assertEqual([p.kind for p in only], ["profile"])
        f = self.client.get(url)
        self.assertEqual(f.status_code, 200)
        f.close()
        old_name = self.person.photo.name
        self.client.post(reverse("boshqaruv:profile_photo_delete", args=[self.person.pk]))
        self.person.refresh_from_db()
        self.assertFalse(self.person.photo)
        from .models import PersonPhoto
        kept = PersonPhoto.all_objects.get(image=old_name)                         # kept, deleted, same file
        self.assertTrue(kept.was_profile)
        self.assertEqual(kept.deleted_by, self.admin)
        self.assertEqual(PersonPhoto.all_objects.filter(image=old_name).count(), 1)
        deleted = self.client.get(reverse("boshqaruv:photos") + "?joyi=deleted")
        self.assertContains(deleted, "eski profil rasmi")
        self.assertContains(deleted, reverse("boshqaruv:photo_restore", args=[kept.pk]))
        self.client.logout()
        self.client.force_login(self.family)
        self.assertNotEqual(self.client.get(url).status_code, 200)

    def test_delete_story_keeps_its_photo_then_delete_photo(self):
        from .models import PersonPhoto, PersonStory
        self.client.force_login(self.admin)
        self.client.post(reverse("boshqaruv:story_delete", args=[self.story.pk]), {"next": "https://evil.example/"})
        self.assertFalse(PersonStory.objects.exists())
        self.assertIsNone(PersonPhoto.objects.get(pk=self.photo.pk).story_id)
        r = self.client.post(reverse("boshqaruv:photo_delete", args=[self.photo.pk]))
        self.assertRedirects(r, reverse("boshqaruv:photos"), fetch_redirect_response=False)
        self.assertFalse(PersonPhoto.objects.exists())
        self.assertTrue(PersonPhoto.all_objects.filter(pk=self.photo.pk, deleted_at__isnull=False).exists())
        self.assertEqual(ActivityLog.objects.filter(action="admin_content").count(), 2)
        self.client.post(reverse("boshqaruv:photo_restore", args=[self.photo.pk]))
        self.assertTrue(PersonPhoto.objects.filter(pk=self.photo.pk).exists())

    def test_replaced_profile_picture_is_kept(self):
        import io
        from PIL import Image
        from django.core.files.base import ContentFile
        from .models import PersonPhoto
        def jpg(color):
            buf = io.BytesIO()
            Image.new("RGB", (10, 10), color).save(buf, "JPEG")
            return ContentFile(buf.getvalue())
        self.person.photo.save("a.jpg", jpg((1, 2, 3)), save=True)
        first = self.person.photo.name
        self.person.photo.save("b.jpg", jpg((4, 5, 6)), save=True)
        kept = PersonPhoto.all_objects.get(image=first)
        self.assertTrue(kept.was_profile and kept.deleted_at)
        self.assertFalse(PersonPhoto.objects.filter(image=first).exists())
        self.person.save()                                    # an unrelated save keeps nothing more
        self.assertEqual(PersonPhoto.all_objects.filter(was_profile=True).count(), 1)


@override_settings(TELEGRAM_BOT_TOKEN="123:abc", TELEGRAM_BOT_USERNAME="eshajara_test_bot",
                   TELEGRAM_WEBHOOK_SECRET="s3cret", SITE_URL="https://e-shajara.uz")
class YaqinlarEslatmaTests(TestCase):
    """«Yaqinlarni eslash»: relatives from the tree, opt-in, ask before the
    first reminder, buttons, the hourly run, birthdays."""

    def setUp(self):
        import datetime
        from unittest import mock
        from django.core.cache import cache
        from . import telegram_bot
        from .models import SiteSetting, TelegramAccount

        self.calls = []

        def fake(method, **params):
            self.calls.append((method, params))
            return {"message_id": len(self.calls)}, 200, "", 0

        patcher = mock.patch.object(telegram_bot, "call_full", side_effect=fake)
        patcher.start()
        self.addCleanup(patcher.stop)
        SiteSetting.objects.get_or_create(pk=1)
        SiteSetting.objects.filter(pk=1).update(telegram_ok_bot="eshajara_test_bot")
        cache.delete("site-setting")

        # bobo Abdulla (vafot etgan), buvi Zebo → ota Karim, amaki Rustam, amma Lola
        # ona Malika, uning singlisi (xola) Nodira → xolavachcha Aziz
        # men Sardor (1995), akam Bobur (1990), singlim Dilnoza (2000), jigar Jasur (yili yo'q)
        self.bobo = person("Abdulla", death_year="2010")
        self.buvi = person("Zebo", gender="ayol")
        self.ota, self.amaki, self.amma = person("Karim"), person("Rustam"), person("Lola", gender="ayol")
        family(self.bobo, self.buvi, [self.ota, self.amaki, self.amma])
        self.ona, self.xola = person("Malika", gender="ayol"), person("Nodira", gender="ayol")
        family(None, None, [self.ona, self.xola])
        self.aziz = person("Aziz")
        family(None, self.xola, [self.aziz])
        self.me = person("Sardor", birth_date=datetime.date(1995, 5, 1))
        self.aka = person("Bobur", birth_year="1990")
        self.singil = person("Dilnoza", gender="ayol", birth_date=datetime.date(2000, 12, 4))
        self.jigar = person("Jasur")
        family(self.ota, self.ona, [self.me, self.aka, self.singil, self.jigar])
        self.user = User.objects.create_user("sardor", password="x", first_name="Sardor")
        Tree.objects.create(owner=self.user, root_person=self.me, name="Bizning oila")
        TelegramAccount.objects.create(user=self.user, telegram_id=555)

    def hook(self, update):
        return self.client.post(reverse("telegram_webhook", args=["s3cret"]), data=json.dumps(update),
                                content_type="application/json", HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN="s3cret")

    def press(self, data, message_id=1):
        return self.hook({"update_id": 2, "callback_query": {
            "id": "q", "data": data, "from": {"id": 555},
            "message": {"message_id": message_id, "chat": {"id": 555, "type": "private"}}}})

    def sent(self, method="sendMessage"):
        return [p for m, p in self.calls if m == method]

    def test_relatives_from_the_tree(self):
        from . import yaqinlar
        found = {p.first_name: rel for p, rel in yaqinlar.find_relatives(self.user).values()}
        self.assertEqual(found, {
            "Karim": "ota", "Malika": "ona", "Zebo": "buvi", "Rustam": "amaki", "Lola": "amma",
            "Nodira": "xola", "Aziz": "xolavachcha", "Bobur": "aka", "Dilnoza": "singil", "Jasur": "jigar",
        })  # Abdulla bobo has a death year: never offered

    def test_who_and_texts(self):
        from . import yaqinlar
        from .models import RelativeContact
        yaqinlar.sync_contacts(self.user)
        amaki = RelativeContact.objects.get(person=self.amaki)
        self.assertEqual(yaqinlar.who(amaki), "Rustam amakingiz")
        self.assertEqual(yaqinlar.who(RelativeContact.objects.get(person=self.ota)), "otangiz")
        self.assertEqual(yaqinlar.who(RelativeContact.objects.get(person=self.singil)), "Dilnoza singlingiz")
        self.assertIn("Amaki", yaqinlar.ready_text(amaki, "checkin", 0))
        self.assertIn("Jasur", yaqinlar.ready_text(RelativeContact.objects.get(person=self.jigar), "checkin", 0))

    def test_opt_in_asks_first_then_reminds(self):
        from .models import RelativeContact, ReminderLog, ReminderSettings
        self.hook({"update_id": 1, "message": {"message_id": 9, "chat": {"id": 555, "type": "private"},
                                               "from": {"id": 555}, "text": "/eslatma"}})
        self.assertIn("10</b> ta yaqin qarindosh", self.sent()[-1]["text"])
        self.assertFalse(ReminderSettings.objects.get(user=self.user).enabled)

        self.press("rs:on")
        self.assertTrue(ReminderSettings.objects.get(user=self.user).enabled)
        log = ReminderLog.objects.get()
        self.assertEqual(log.kind, "ask")                       # nobody confirmed yet
        self.assertEqual(log.contact.person, self.ota)          # closest relation first
        self.assertIn("eslatib turing", json.dumps(self.sent()[-1]["reply_markup"], ensure_ascii=False))

        self.press(f"rm:alive:{log.pk}", message_id=log.message_id)
        log.refresh_from_db()
        self.assertEqual((log.kind, log.contact.status), ("checkin", "alive"))
        edit = self.sent("editMessageText")[-1]
        self.assertIn("<blockquote>Otajon", edit["text"])
        self.assertIn("copy_text", json.dumps(edit["reply_markup"]))

        self.press(f"rm:sent:{log.pk}", message_id=log.message_id)
        self.assertIsNotNone(RelativeContact.objects.get(person=self.ota).last_sent_at)
        self.assertIn("Barakalla", self.sent("editMessageText")[-1]["text"])

    def test_deceased_and_muted_never_come_again(self):
        from . import yaqinlar
        from .models import RelativeContact, ReminderLog, ReminderSettings
        ReminderSettings.objects.create(user=self.user, enabled=True)
        log = yaqinlar.send_checkin(self.user, force=True)
        self.press(f"rm:dead:{log.pk}", message_id=log.message_id)
        self.assertEqual(RelativeContact.objects.get(person=self.ota).status, "deceased")
        self.assertIn("rahmatiga", self.sent("editMessageText")[-1]["text"])
        nxt = yaqinlar.send_checkin(self.user, force=True)
        self.press(f"rm:mute:{nxt.pk}", message_id=nxt.message_id)
        for _ in range(12):
            yaqinlar.send_checkin(self.user, force=True)
        chosen = set(ReminderLog.objects.exclude(pk__in=[log.pk, nxt.pk]).values_list("contact__person", flat=True))
        self.assertNotIn(self.ota.pk, chosen)
        self.assertNotIn(nxt.contact.person_id, chosen)

    def test_another_text_and_someone_elses_button(self):
        from . import yaqinlar
        from .models import RelativeContact
        yaqinlar.sync_contacts(self.user)
        RelativeContact.objects.filter(user=self.user).update(status="alive")
        log = yaqinlar.send_checkin(self.user, force=True)
        self.assertEqual(log.kind, "checkin")
        before = log.text_index
        self.press(f"rm:another:{log.pk}", message_id=log.message_id)
        log.refresh_from_db()
        self.assertNotEqual(log.text_index, before)
        # Another Telegram user can't press this user's buttons.
        self.hook({"update_id": 3, "callback_query": {"id": "q", "data": f"rm:sent:{log.pk}", "from": {"id": 999},
                                                      "message": {"message_id": 1, "chat": {"id": 999}}}})
        log.refresh_from_db()
        self.assertEqual(log.action, "another")

    def _at(self, y, m, d, hour):
        import datetime
        from django.utils import timezone
        return timezone.make_aware(datetime.datetime(y, m, d, hour, 0))

    def test_hourly_run_sends_on_the_day_and_hour_once(self):
        from . import yaqinlar
        from .models import ReminderLog, ReminderSettings
        ReminderSettings.objects.create(user=self.user, enabled=True, per_week=1, send_hour=19,
                                        birthdays_enabled=False)
        self.assertEqual(yaqinlar.run(self._at(2026, 12, 3, 19))["checkin"], 0)   # Thursday
        self.assertEqual(yaqinlar.run(self._at(2026, 12, 4, 18))["checkin"], 0)   # Friday, wrong hour
        self.assertEqual(yaqinlar.run(self._at(2026, 12, 4, 19))["checkin"], 1)
        self.assertEqual(yaqinlar.run(self._at(2026, 12, 4, 19))["checkin"], 0)   # not twice
        self.assertEqual(ReminderLog.objects.count(), 1)

    def test_three_ignored_means_fewer_a_week(self):
        from . import yaqinlar
        from .models import ReminderSettings
        s = ReminderSettings.objects.create(user=self.user, enabled=True, per_week=3)
        for _ in range(4):
            yaqinlar.send_checkin(self.user, force=True)
        s.refresh_from_db()
        self.assertEqual(s.per_week, 2)

    def test_birthdays_only_for_confirmed(self):
        import datetime
        from . import yaqinlar
        from .models import RelativeContact, ReminderLog, ReminderSettings
        ReminderSettings.objects.create(user=self.user, enabled=True, send_hour=19, per_week=1)
        yaqinlar.sync_contacts(self.user)
        # Dilnoza: 4 December. Not confirmed yet → nothing.
        self.assertEqual(yaqinlar.send_birthdays(self.user, "birthday_eve", datetime.date(2026, 12, 3)), 0)
        RelativeContact.objects.filter(person=self.singil).update(status="alive")
        self.assertEqual(yaqinlar.run(self._at(2026, 12, 3, 19))["birthday_eve"], 1)
        self.assertIn("Ertaga <b>Dilnoza singlingiz</b>ning", self.sent()[-1]["text"])
        self.assertEqual(yaqinlar.run(self._at(2026, 12, 4, 9))["birthday"], 1)
        text = self.sent()[-1]["text"]
        self.assertIn("(26 yosh)", text)
        self.assertIn("<blockquote>Singiljon", text)
        self.assertEqual(yaqinlar.run(self._at(2026, 12, 4, 9))["birthday"], 0)
        self.assertEqual(ReminderLog.objects.filter(kind__startswith="birthday").count(), 2)

    def test_blocked_bot_turns_it_off(self):
        from . import telegram_bot, yaqinlar
        from unittest import mock
        from .models import ReminderLog, ReminderSettings, TelegramAccount
        ReminderSettings.objects.create(user=self.user, enabled=True)
        with mock.patch.object(telegram_bot, "call_full", return_value=(None, 403, "blocked", 0)):
            self.assertIsNone(yaqinlar.send_checkin(self.user, force=True))
        self.assertFalse(ReminderSettings.objects.get(user=self.user).enabled)
        self.assertIsNotNone(TelegramAccount.objects.get(user=self.user).blocked_at)
        self.assertEqual(ReminderLog.objects.count(), 0)

    def test_three_step_setup_then_send_now(self):
        import datetime
        from .models import ReminderLog, ReminderSettings
        self.hook({"update_id": 1, "message": {"message_id": 9, "chat": {"id": 555, "type": "private"},
                                               "from": {"id": 555}, "text": "/eslatma"}})
        first = self.sent()[-1]
        self.assertIn("Qanday ishlaydi", first["text"])
        self.assertIn("rs:s:1", json.dumps(first["reply_markup"]))
        self.press("rs:s:1")
        self.assertIn("1/3", self.sent("editMessageText")[-1]["text"])
        self.press("rs:s:w:2")
        self.assertIn("Qaysi vaqtda", self.sent("editMessageText")[-1]["text"])
        self.press("rs:s:h:9")
        self.assertIn("Tug'ilgan kunlarni", self.sent("editMessageText")[-1]["text"])
        self.press("rs:s:bd:0")
        s = ReminderSettings.objects.get(user=self.user)
        self.assertEqual((s.enabled, s.per_week, s.send_hour, s.birthdays_enabled), (True, 2, 9, False))
        self.assertTrue(any("Tayyor! Eslatmalar yoqildi" in p["text"] for p in self.sent()))
        self.assertEqual(ReminderLog.objects.count(), 1)                 # the first one comes at once
        self.assertIn("Hozir yuborish", json.dumps(self.sent("editMessageText")[-1]["reply_markup"],
                                                   ensure_ascii=False))
        # «Hozir yuborish»: not twice within a minute, then again
        self.press("rs:now")
        self.assertEqual(ReminderLog.objects.count(), 1)
        ReminderLog.objects.update(sent_at=ReminderLog.objects.get().sent_at - datetime.timedelta(minutes=5))
        self.press("rs:now")
        self.assertEqual(ReminderLog.objects.count(), 2)
        self.assertEqual(ReminderSettings.objects.get(user=self.user).ignored_streak, 0)   # asked for, not ignored

    def test_help_birthday_list_and_home(self):
        import datetime as dt
        from unittest import mock
        from .models import RelativeContact, ReminderSettings
        ReminderSettings.objects.create(user=self.user, enabled=True, enabled_at=dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc))
        from . import yaqinlar
        yaqinlar.sync_contacts(self.user)
        RelativeContact.objects.filter(person=self.singil).update(status="alive")
        self.press("rs:help")
        self.assertIn("qanday ishlaydi", self.sent("editMessageText")[-1]["text"])
        with mock.patch("django.utils.timezone.localdate", return_value=dt.date(2026, 12, 3)):
            self.press("rs:list")
        text = self.sent("editMessageText")[-1]["text"]
        self.assertIn("4-dekabr", text)
        self.assertIn("Dilnoza singlingiz — 26 yosh", text)
        self.assertIn("ertaga", text)
        self.hook({"update_id": 5, "message": {"message_id": 9, "chat": {"id": 555, "type": "private"},
                                               "from": {"id": 555}, "text": "/start"}})
        home = self.sent()[-1]
        self.assertIn("Assalomu alaykum, Sardor", home["text"])
        self.assertIn("rs:menu", json.dumps(home["reply_markup"]))

    def test_no_card_in_tree_explains(self):
        other = User.objects.create_user("bosh", password="x")
        from .models import TelegramAccount
        TelegramAccount.objects.create(user=other, telegram_id=777)
        self.hook({"update_id": 1, "message": {"message_id": 9, "chat": {"id": 777, "type": "private"},
                                               "from": {"id": 777}, "text": "/eslatma"}})
        self.assertIn("hali yaqin qarindoshlaringiz topilmadi", self.sent()[-1]["text"])


@override_settings(TELEGRAM_BOT_TOKEN="123:abc", TELEGRAM_BOT_USERNAME="eshajara_test_bot",
                   TELEGRAM_WEBHOOK_SECRET="s3cret", SITE_URL="https://e-shajara.uz")
class HomiylikTests(TestCase):
    """Donations: hidden until switched on, card → «to'ladim» → admin confirms,
    founder numbers, the monthly bar with carry-over, thank-you messages."""

    def setUp(self):
        from unittest import mock
        from django.core.cache import cache
        from . import config, telegram_bot
        from .models import SiteSetting, TelegramAccount
        cache.clear()
        self.calls = []
        patcher = mock.patch.object(telegram_bot, "call_full",
                                    side_effect=lambda m, **p: self.calls.append((m, p)) or ({"message_id": 1}, 200, "", 0))
        patcher.start()
        self.addCleanup(patcher.stop)
        SiteSetting.objects.get_or_create(pk=1)
        SiteSetting.objects.filter(pk=1).update(telegram_ok_bot="eshajara_test_bot")
        config.save({"donat_on": True, "donat_card": "8600 1234 5678 9012", "donat_goal": 250_000,
                     "donat_founder_min": 10_000})
        self.user = User.objects.create_user("akmal", password="x", first_name="Akmal")
        TelegramAccount.objects.create(user=self.user, telegram_id=101)
        self.admin = User.objects.create_user("boss", password="x", is_staff=True)
        TelegramAccount.objects.create(user=self.admin, telegram_id=1)
        self.setUp_media()

    def png(self, name="chek.png"):
        from django.core.files.uploadedfile import SimpleUploadedFile
        return SimpleUploadedFile(name, bytes([0x89]) + b"PNG" + bytes([13, 10, 26, 10]) + b"0" * 64,
                                  content_type="image/png")

    def setUp_media(self):
        import tempfile
        from django.test import override_settings as ovr
        tmp = tempfile.mkdtemp()
        patcher = ovr(MEDIA_ROOT=tmp)
        patcher.enable()
        self.addCleanup(patcher.disable)

    def texts(self, chat_id):
        return [p["text"] for m, p in self.calls if m == "sendMessage" and p["chat_id"] == chat_id]

    def test_hidden_until_switched_on(self):
        from . import config
        config.save({"donat_on": False})
        self.assertEqual(self.client.get(reverse("homiylik")).status_code, 404)
        self.assertNotContains(self.client.get(reverse("landing")), "Server xarajati")
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("homiylik")), "faqat adminlar ko'rmoqda")

    def test_donate_claim_confirm_flow(self):
        from .models import Donation, Sponsor
        self.assertContains(self.client.get(reverse("homiylik")), "Kirish va homiy bo'lish")
        self.client.force_login(self.user)
        r = self.client.post(reverse("homiylik"), {"preset": "10000", "display_name": "Akmal",
                                                   "region": "Samarqand viloyati"})
        d = Donation.objects.get()
        self.assertRedirects(r, reverse("homiylik_pay", args=[d.pk]))
        self.assertContains(self.client.get(r.url), "8600 1234 5678 9012")
        self.assertEqual(d.status, "pending")
        self.assertNotContains(Client().get(reverse("homiylik")), "Akmal, Samarqand")   # not counted yet

        r = self.client.post(reverse("homiylik_pay", args=[d.pk]))          # no receipt
        self.assertContains(r, "Chekni")
        d.refresh_from_db()
        self.assertEqual(d.status, "pending")
        self.client.post(reverse("homiylik_pay", args=[d.pk]), {"chek": self.png()})
        d.refresh_from_db()
        self.assertEqual(d.status, "claimed")
        self.assertTrue(d.receipt.name.startswith("people/cheklar/"))
        self.assertIn("Yangi donat", self.texts(1)[-1])            # staff told

        self.client.force_login(self.admin)
        self.client.post(reverse("boshqaruv:donation_action", args=[d.pk]), {"action": "confirm"})
        d.refresh_from_db()
        self.assertEqual(d.status, "paid")
        self.assertEqual(Sponsor.objects.get(user=self.user).founder_number, 1)
        thanks = self.texts(101)[-1]
        self.assertIn("Asoschi homiysi #1", thanks)
        self.assertIn("ilk homiysisiz", thanks)
        page = self.client.get(reverse("homiylik"))
        self.assertContains(page, "Akmal, Samarqand")
        self.assertContains(page, "10 000")
        self.assertContains(self.client.get(reverse("homiylar")), "#1")

    def test_other_amount_validation_and_others_donation(self):
        from .models import Donation
        self.client.force_login(self.user)
        r = self.client.post(reverse("homiylik"), {"preset": "other", "other": "500"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Donation.objects.count(), 0)
        self.client.post(reverse("homiylik"), {"preset": "other", "other": "70000"})
        d = Donation.objects.get()
        self.assertEqual(d.amount, 70_000)
        other = User.objects.create_user("begona", password="x")
        self.client.force_login(other)
        self.assertEqual(self.client.get(reverse("homiylik_pay", args=[d.pk])).status_code, 404)

    def test_founder_numbers_need_minimum_and_stop_at_fifty(self):
        from . import homiylik
        from .models import Sponsor
        small = homiylik.add_manual(self.admin, 5_000, "Kichik", user=self.user)
        self.assertIsNone(small.founder_number_given)
        again = homiylik.add_manual(self.admin, 5_000, "Kichik", user=self.user)    # total reaches 10 000
        self.assertEqual(again.founder_number_given, 1)
        for i in range(60):
            u = User.objects.create_user(f"h{i}", password="x")
            homiylik.add_manual(self.admin, 10_000, f"H{i}", user=u, )
        self.assertEqual(Sponsor.objects.exclude(founder_number=None).count(), 50)
        self.assertEqual(Sponsor.objects.exclude(founder_number=None).order_by("-founder_number")[0].founder_number, 50)
        self.assertEqual(Sponsor.objects.filter(founder_number=None).count(), 11)

    def test_confirm_twice_counts_once(self):
        from . import homiylik
        from .models import Sponsor
        d = homiylik.start(self.user, 25_000, "Akmal")
        self.assertIsNotNone(homiylik.confirm(d.pk, self.admin))
        self.assertIsNone(homiylik.confirm(d.pk, self.admin))
        self.assertEqual(Sponsor.objects.get(user=self.user).total_amount, 25_000)

    def test_month_closes_and_overflow_carries(self):
        import datetime
        from django.utils import timezone
        from . import homiylik
        from .models import Donation
        homiylik.add_manual(self.admin, 200_000, "Birinchi", user=self.user)
        closing = homiylik.add_manual(self.admin, 100_000, "Oxirgi")
        self.assertTrue(closing.closed_month)
        p = homiylik.progress()
        self.assertTrue(p["completed"])
        self.assertEqual(p["overflow"], 50_000)
        self.assertEqual(p["closer"].pk, closing.pk)
        self.assertIn("to'liq yopildi", self.texts(101)[-1])           # this month's donors thanked
        # Next month starts with the 50 000 carried, shown apart.
        today = timezone.localdate()
        nxt = datetime.date(today.year + (today.month == 12), today.month % 12 + 1, 1)
        p2 = homiylik.progress(nxt)
        self.assertEqual((p2["carried"], p2["collected"], p2["total"]), (50_000, 0, 50_000))
        self.assertEqual(p2["percent"], 20)

    def test_refund_lowers_total_keeps_number(self):
        from . import homiylik
        from .models import Sponsor
        d = homiylik.add_manual(self.admin, 10_000, "Akmal", user=self.user)
        homiylik.reject(d, self.admin, "refunded")
        s = Sponsor.objects.get(user=self.user)
        self.assertEqual((s.total_amount, s.founder_number), (0, 1))
        self.assertEqual(homiylik.progress()["total"], 0)

    def test_anonymous_shows_as_bir_homiy(self):
        from . import homiylik
        homiylik.add_manual(self.admin, 10_000, "Yashirin Ism", region="Buxoro viloyati", is_anonymous=True)
        page = self.client.get(reverse("homiylik"))
        self.assertContains(page, "Bir homiy")
        self.assertNotContains(page, "Yashirin Ism")
        self.assertNotContains(page, "Buxoro")

    def test_admin_page_and_manual_add(self):
        from .models import Donation
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("boshqaruv:donations")).status_code, 200)
        r = self.client.post(reverse("boshqaruv:donations"), {"amount": "25000", "display_name": "Toshmatov",
                                                               "username": "akmal", "region": ""})
        self.assertRedirects(r, reverse("boshqaruv:donations"))
        d = Donation.objects.get()
        self.assertEqual((d.status, d.user, d.provider), ("paid", self.user, "admin"))
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse("boshqaruv:donations")).status_code, 404)

    def test_bot_command_and_bars(self):
        from . import homiylik
        homiylik.add_manual(self.admin, 180_000, "Akmal")
        self.client.post(reverse("telegram_webhook", args=["s3cret"]), content_type="application/json",
                         HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN="s3cret",
                         data=json.dumps({"update_id": 1, "message": {"message_id": 1, "chat": {"id": 55, "type": "private"},
                                                                      "from": {"id": 55}, "text": "/homiylik"}}))
        self.assertIn("███████░░░ 180 000 / 250 000", self.texts(55)[-1])
        self.assertContains(self.client.get(reverse("landing")), "180 000")
        self.client.force_login(self.user)
        self.assertNotContains(self.client.get(reverse("my_trees")), "Homiy bo'lish")     # no tree yet: start first
        Tree.objects.create(owner=self.user, root_person=person("Akmal"), name="Akmallar")
        page = self.client.get(reverse("my_trees"))
        self.assertContains(page, "Homiy bo'lish")                                       # always in sight
        self.assertNotContains(page, "hy-slim")
        homiylik.add_manual(self.admin, 5_000, "Akmal", user=self.user)
        page = self.client.get(reverse("my_trees"))
        self.assertContains(page, "Rahmat, siz bu oy homiysiz")                          # gave: slim line only
        self.assertNotContains(page, "Homiy bo'lish")

    def old_user(self):
        import datetime
        from django.utils import timezone
        User.objects.filter(pk=self.user.pk).update(date_joined=timezone.now() - datetime.timedelta(days=30))
        self.user.refresh_from_db()

    def test_nudge_rules(self):
        from . import homiylik
        self.old_user()
        self.assertTrue(homiylik.may_nudge(self.user))
        homiylik.add_manual(self.admin, 5_000, "Akmal", user=self.user)
        self.assertFalse(homiylik.may_nudge(self.user))                 # gave this month
        other = User.objects.create_user("vali", password="x")
        User.objects.filter(pk=other.pk).update(date_joined=self.user.date_joined)
        other.refresh_from_db()
        self.assertTrue(homiylik.may_nudge(other))
        homiylik.add_manual(self.admin, 250_000, "Katta")
        self.assertFalse(homiylik.may_nudge(other))                     # month covered

    def test_edit_moves_totals(self):
        from . import homiylik
        from .models import Sponsor
        d = homiylik.add_manual(self.admin, 5_000, "Akmal", user=self.user)
        self.client.force_login(self.admin)
        r = self.client.post(reverse("boshqaruv:donation_edit", args=[d.pk]),
                             {"amount": "20000", "display_name": "Akmal aka", "username": "akmal", "region": ""})
        self.assertRedirects(r, reverse("boshqaruv:donations"))
        s = Sponsor.objects.get(user=self.user)
        self.assertEqual((s.total_amount, s.founder_number, s.name), (20_000, 1, "Akmal aka"))
        self.assertEqual(homiylik.progress()["total"], 20_000)
        self.client.post(reverse("boshqaruv:donation_edit", args=[d.pk]),
                         {"amount": "20000", "display_name": "Boshqa", "username": "boss", "region": ""})
        self.assertEqual(Sponsor.objects.get(user=self.user).total_amount, 0)
        self.assertEqual(Sponsor.objects.get(user=self.admin).total_amount, 20_000)

    def test_cash_balance_and_card_settings(self):
        from . import config, homiylik
        homiylik.add_manual(self.admin, 100_000, "Akmal")
        self.client.force_login(self.admin)
        self.client.post(reverse("boshqaruv:donation_cash"), {"form": "entry", "kind": "out", "amount": "250000",
                                                               "title": "Server — dekabr", "happened_on": "2026-12-01"})
        self.client.post(reverse("boshqaruv:donation_cash"), {"form": "entry", "kind": "in", "amount": "200000",
                                                               "title": "O'zimdan", "happened_on": "2026-12-01"})
        self.assertEqual(homiylik.ledger(), {"donations": 100_000, "other_in": 200_000, "out": 250_000, "balance": 50_000})
        page = self.client.get(reverse("boshqaruv:donation_cash"))
        self.assertContains(page, "50 000")
        self.client.post(reverse("boshqaruv:donation_cash"), {"form": "card", "donat_card": "9860 0000 1111 2222",
                                                               "donat_card_owner": "Iskandar", "donat_goal": "300000",
                                                               "donat_on": "on"})
        self.assertEqual(config.get("donat_card"), "9860 0000 1111 2222")
        self.assertEqual(homiylik.progress()["goal"], 300_000)

    def test_receipt_only_for_staff(self):
        from . import homiylik
        d = homiylik.start(self.user, 10_000, "Akmal")
        homiylik.claim(d, self.png())
        url = reverse("boshqaruv:donation_receipt", args=[d.pk])
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.admin)
        r = self.client.get(url)
        self.assertEqual((r.status_code, r["Content-Type"]), (200, "image/png"))
        bad = homiylik.start(self.user, 10_000, "Akmal")
        from django.core.files.uploadedfile import SimpleUploadedFile
        self.assertIn("rasm", homiylik.check_receipt(SimpleUploadedFile("x.png", b"<html>", content_type="image/png")))

    def test_download_panel_line(self):
        from .models import Person, Tree
        self.old_user()
        root = Person.objects.create(first_name="Akmal", gender="erkak")
        tree = Tree.objects.create(owner=self.user, root_person=root, name="Oila")
        self.client.force_login(self.user)
        self.assertContains(self.client.get(reverse("index", args=[tree.url_key])), "Yuklab olish bepul")

    def test_bot_line_once_a_month(self):
        import datetime
        from django.utils import timezone
        from . import yaqinlar
        from .models import ReminderSettings
        self.old_user()
        ReminderSettings.objects.create(user=self.user, enabled=True)
        now = timezone.now()
        self.assertTrue(yaqinlar._homiylik_line_due(self.user, now))
        self.assertFalse(yaqinlar._homiylik_line_due(self.user, now + datetime.timedelta(days=10)))
        self.assertTrue(yaqinlar._homiylik_line_due(self.user, now + datetime.timedelta(days=31)))

    def test_bar_never_stale_across_workers(self):
        # Another worker confirms: this process's cache must not hide it.
        from . import homiylik
        from .models import Donation
        homiylik.add_manual(self.admin, 10_000, "Abdullajon")
        self.assertEqual(homiylik.progress()["total"], 10_000)
        d = homiylik.start(self.user, 22_222, "Elmurod")
        from django.utils import timezone
        Donation.objects.filter(pk=d.pk).update(status="paid", paid_at=timezone.now(), updated_at=timezone.now())
        self.assertEqual(homiylik.progress()["total"], 32_222)

    def test_form_remembers_donor(self):
        from . import homiylik
        from .models import UserProfile
        UserProfile.objects.create(user=self.user, region="Samarqand viloyati")
        self.client.force_login(self.user)
        page = self.client.get(reverse("homiylik"))
        self.assertContains(page, "Akmal, Samarqand")            # summary, fields folded
        self.assertNotContains(page, '<details class="hy-who" open')
        homiylik.start(self.user, 5_000, "Akmal aka", "Buxoro viloyati", "Toshmatovlar oilasi", promo="akmal_blog")
        page = self.client.get(reverse("homiylik"))
        self.assertContains(page, "Akmal aka, Buxoro")
        self.assertContains(page, 'value="akmal_blog"')

    def test_donate_on_behalf_of_a_family_and_family_ranking(self):
        from . import homiylik
        from .models import Donation
        own = Tree.objects.create(owner=self.user, root_person=person("Bobo", "Yusupov"), name="Yusupovlar")
        stranger = User.objects.create_user("begona", password="x")
        other = Tree.objects.create(owner=stranger, root_person=person("Ota", "Karimov"), name="Karimovlar")
        self.client.force_login(self.user)
        page = self.client.get(reverse("homiylik"))
        self.assertContains(page, "Qaysi oila nomidan?")
        self.assertContains(page, "Yusupovlar")
        self.assertNotContains(page, "Karimovlar")
        self.assertContains(page, f'value="{own.pk}"')
        # someone else's tree can't be picked
        self.client.post(reverse("homiylik"), {"preset": "10000", "display_name": "Akmal", "family_tree": str(other.pk)})
        self.assertFalse(Donation.objects.filter(tree=other).exists())
        # «other» needs a name
        r = self.client.post(reverse("homiylik"), {"preset": "10000", "display_name": "Akmal", "family_tree": "other"})
        self.assertContains(r, "Oila nomini yozing")
        self.client.post(reverse("homiylik"), {"preset": "10000", "display_name": "Akmal", "family_tree": str(own.pk)})
        d = Donation.objects.get(tree=own)
        self.assertEqual(d.family_name, "Yusupovlar")
        homiylik.confirm(d.pk, self.admin, notify=False)
        homiylik.confirm(homiylik.start(stranger, 25_000, "Begona", family_name="Karimovlar oilasi").pk,
                         self.admin, notify=False)
        homiylik.confirm(homiylik.start(stranger, 5_000, "Yana", family_name="karimovlar").pk, self.admin, notify=False)
        own.name = "Yusupovlar sulolasi"
        own.save()
        homiylik.confirm(homiylik.start(self.user, 2_000, "Akmal", tree=own).pk, self.admin, notify=False)
        rows = homiylik.family_ranking(Donation.objects.filter(status="paid").select_related("tree"))
        self.assertEqual([(r["name"], r["total"]) for r in rows],
                         [("Karimovlar oilasi", 30_000), ("Yusupovlar sulolasi", 12_000)])
        self.assertContains(self.client.get(reverse("homiylik")), "Oilalar bellashuvi")
        self.assertContains(self.client.get(reverse("homiylar")), "Karimovlar oilasi")

    def test_promo_username(self):
        from . import homiylik
        self.assertEqual(homiylik.clean_promo("@akmal_blog"), "akmal_blog")
        self.assertEqual(homiylik.clean_promo("https://t.me/akmal_blog"), "akmal_blog")
        self.assertIsNone(homiylik.clean_promo("javascript:alert(1)"))
        self.client.force_login(self.user)
        r = self.client.post(reverse("homiylik"), {"preset": "10000", "display_name": "Akmal", "promo": "bad link!"})
        self.assertContains(r, "Telegram username")
        homiylik.add_manual(self.admin, 10_000, "Akmal", user=self.user, promo="akmal_blog")
        self.assertContains(self.client.get(reverse("homiylar")), 'href="https://t.me/akmal_blog"')
        homiylik.add_manual(self.admin, 10_000, "Yashirin", is_anonymous=True, promo="hidden_one")
        self.assertNotContains(self.client.get(reverse("homiylik")), "hidden_one")

    def test_receipt_through_bot(self):
        from unittest import mock
        from . import homiylik
        from .models import Donation
        d = homiylik.start(self.user, 10_000, "Akmal")
        self.client.force_login(self.user)
        self.assertContains(self.client.get(reverse("homiylik_pay", args=[d.pk])), f"start=chek_{d.pk}")

        def hook(msg):
            self.client.post(reverse("telegram_webhook", args=["s3cret"]), content_type="application/json",
                             HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN="s3cret",
                             data=json.dumps({"update_id": 1, "message": {"message_id": 1, "from": {"id": 101},
                                                                          "chat": {"id": 101, "type": "private"}, **msg}}))
        hook({"text": f"/start chek_{d.pk}"})
        self.assertIn("chekni shu yerga yuboring", self.texts(101)[-1])
        with mock.patch.object(homiylik, "_download_file", return_value=self.png().read()):
            hook({"photo": [{"file_id": "small"}, {"file_id": "big"}]})
        d.refresh_from_db()
        self.assertEqual(d.status, "claimed")
        self.assertTrue(d.receipt)
        self.assertIn("Chek qabul qilindi", self.texts(101)[-1])
        self.assertEqual(self.client.get(reverse("homiylik_status", args=[d.pk])).json(), {"status": "claimed"})
        # Nothing waiting: a photo is not taken as a receipt.
        with mock.patch.object(homiylik, "_download_file") as dl:
            hook({"photo": [{"file_id": "x"}]})
            dl.assert_not_called()


class AppInstallTests(TestCase):
    """«Ilova»: the app reports installs and launches; the admin panel lists them."""

    def test_install_then_open_counts_one_device(self):
        from .models import AppInstall

        user = User.objects.create_user("ilovachi", password="x")
        self.client.force_login(user)
        url = reverse("app_event")
        self.assertEqual(self.client.post(url, {"event": "install", "device": "abc123def456", "platform": "android"}).status_code, 204)
        self.client.post(url, {"event": "open", "device": "abc123def456", "platform": "android"})
        self.client.post(url, {"event": "open", "device": "abc123def456", "platform": "android"})
        row = AppInstall.objects.get()
        self.assertEqual((row.user, row.platform, row.open_count), (user, "android", 2))
        self.assertIsNotNone(row.last_opened_at)
        # junk is refused and stores nothing
        self.assertEqual(self.client.post(url, {"event": "hack", "device": "abc123def456"}).status_code, 400)
        self.assertEqual(self.client.post(url, {"event": "open", "device": "../x"}).status_code, 400)
        self.assertEqual(AppInstall.objects.count(), 1)

    def test_admin_page_lists_installs(self):
        from .models import AppInstall

        user = User.objects.create_user("ilovachi", password="x")
        AppInstall.objects.create(device="d1d1d1d1d1", user=user, platform="ios", open_count=3)
        self.assertEqual(self.client.get(reverse("boshqaruv:app_installs")).status_code, 302)
        self.client.force_login(User.objects.create_user("boss2", password="x", is_staff=True))
        page = self.client.get(reverse("boshqaruv:app_installs"))
        self.assertContains(page, "ilovachi")
        self.assertContains(page, "iPhone / iPad")
        self.assertEqual(page.context["stats"]["ios"], 1)


class ClassAlbumTests(TestCase):
    """Sinfdoshlar albomi: making one, the wall, personal invites, memories, privacy."""

    def setUp(self):
        import tempfile
        self._media = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)   # Windows: a served file may still be open
        self._override = override_settings(MEDIA_ROOT=self._media.name)
        self._override.enable()
        self.owner = User.objects.create_user("albom_owner", password="pw-12345678", first_name="Jasur")
        self.friend = User.objects.create_user("albom_friend", password="pw-12345678", first_name="Dilnoza")
        self.stranger = User.objects.create_user("albom_stranger", password="pw-12345678")

    def tearDown(self):
        self._override.disable()
        self._media.cleanup()

    def picture(self):
        from io import BytesIO
        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image
        buf = BytesIO()
        Image.new("RGB", (300, 300), "#a08060").save(buf, format="PNG")
        return SimpleUploadedFile("p.png", buf.getvalue(), content_type="image/png")

    def make_album(self):
        from .models import Album
        self.client.force_login(self.owner)
        r = self.client.post(reverse("album_create"), {"school": "21-maktab", "class_name": "11-B", "grad_year": "2008",
                                                       "city": "Samarqand", "my_name": "Aliyev Jasur", "i_am": "sinfdosh",
                                                       "cover": self.picture()})
        album = Album.objects.get()
        self.assertRedirects(r, reverse("album", args=[album.key]) + "#sinfdoshlar", fetch_redirect_response=False)
        return album

    def test_create_add_names_and_teacher(self):
        album = self.make_album()
        self.assertTrue(album.cover)
        me = album.cards.get()
        self.assertEqual((me.user, me.name, me.is_teacher), (self.owner, "Aliyev Jasur", False))
        self.client.post(reverse("album_add", args=[album.key]),
                         {"names": "1. Karimova Dilnoza\n2) Rahimov Sardor\n\nkarimova dilnoza\n"})
        self.assertEqual(sorted(album.cards.values_list("name", flat=True)),
                         ["Aliyev Jasur", "Karimova Dilnoza", "Rahimov Sardor"])   # numbering and duplicates dropped
        self.client.post(reverse("album_add", args=[album.key]), {"kind": "ustoz", "name": "Xolida opa", "subject": "Sinf rahbari"})
        teacher = album.cards.get(is_teacher=True)
        self.assertEqual(teacher.subject, "Sinf rahbari")
        r = self.client.get(reverse("album", args=[album.key]))
        self.assertContains(r, "Karimova Dilnoza")
        self.assertContains(r, "Xolida opa")
        self.assertContains(r, "t.me/share/url")                    # each waiting card can be sent on Telegram
        self.assertContains(r, reverse("album_invite", args=[album.cards.get(name="Rahimov Sardor").invite_token]))
        self.assertEqual(r["Cache-Control"].split(",")[0], "no-store")

    def test_first_name_skips_surname(self):
        from .models import AlbumMember
        self.assertEqual(AlbumMember(name="Karimova Dilnoza").first_name, "Dilnoza")
        self.assertEqual(AlbumMember(name="Dilnoza Karimova").first_name, "Dilnoza")
        self.assertEqual(AlbumMember(name="Sardor").first_name, "Sardor")

    def test_album_is_private(self):
        album = self.make_album()
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.get(reverse("album", args=[album.key])).status_code, 404)
        self.assertEqual(self.client.get(reverse("album_picture", args=[album.key, "cover", 0])).status_code, 404)
        self.assertEqual(self.client.post(reverse("album_add", args=[album.key]), {"names": "Yot"}).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(reverse("album_picture", args=[album.key, "cover", 0])).status_code, 404)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(reverse("album_picture", args=[album.key, "cover", 0])).status_code, 200)

    def test_personal_invite_joins_that_card(self):
        album = self.make_album()
        self.client.post(reverse("album_add", args=[album.key]), {"names": "Karimova Dilnoza"})
        card = album.cards.get(name="Karimova Dilnoza")
        # a classmate puts up her old picture before she comes
        self.client.post(reverse("album_card", args=[album.key, card.pk]), {"name": card.name, "then_photo": self.picture()})
        card.refresh_from_db()
        self.assertTrue(card.then_photo)
        invite = reverse("album_invite", args=[card.invite_token])

        self.client.logout()
        r = self.client.get(invite)
        self.assertContains(r, "Dilnoza, sizni sinfdoshlaringiz kutmoqda")
        self.assertContains(r, 'property="og:image"')
        self.assertEqual(self.client.get(reverse("album_invite_picture", args=[card.invite_token, "then"])).status_code, 200)
        self.assertEqual(self.client.get(reverse("album_invite_picture", args=[card.invite_token, "now"])).status_code, 404)

        self.client.force_login(self.friend)
        r = self.client.post(invite)
        card.refresh_from_db()
        self.assertEqual(card.user, self.friend)
        self.assertRedirects(r, reverse("album_card", args=[album.key, card.pk]), fetch_redirect_response=False)
        self.assertEqual(self.client.get(reverse("album", args=[album.key])).status_code, 200)

        # now it is hers: another classmate cannot change it, and the link is spent
        self.client.force_login(self.stranger)
        self.assertContains(self.client.get(invite), "allaqachon ishlatilgan")
        self.client.post(reverse("album_join", args=[album.join_token]), {"name": "Rahimov Sardor"})
        r = self.client.post(reverse("album_card", args=[album.key, card.pk]), {"name": "Boshqa"})
        self.assertEqual(r.status_code, 403)

    def test_class_link_adds_new_card(self):
        album = self.make_album()
        self.client.force_login(self.friend)
        self.client.post(reverse("album_join", args=[album.join_token]), {"name": "Yusupova Malika"})
        self.assertTrue(album.cards.filter(name="Yusupova Malika", user=self.friend).exists())
        # joining again only opens the album
        r = self.client.get(reverse("album_join", args=[album.join_token]))
        self.assertRedirects(r, reverse("album", args=[album.key]), fetch_redirect_response=False)
        self.assertEqual(album.cards.count(), 2)

    def test_memory_remember_and_thanks(self):
        from .models import AlbumMemory
        album = self.make_album()
        self.client.post(reverse("album_add", args=[album.key]), {"names": "Rahimov Sardor"})
        sardor = album.cards.get(name="Rahimov Sardor")
        self.client.post(reverse("album_memory_add", args=[album.key]),
                         {"title": "Bitiruv", "text": "Esingizdami...", "tagged": [str(sardor.pk)], "photo": self.picture()})
        memory = AlbumMemory.objects.get()
        self.assertEqual(list(memory.tagged.all()), [sardor])
        self.assertTrue(memory.photo)
        url = reverse("album_remember", args=[album.key, memory.pk])
        self.assertEqual(self.client.post(url).json(), {"on": True, "count": 1})
        self.assertEqual(self.client.post(url).json(), {"on": False, "count": 0})

        self.client.post(reverse("album_add", args=[album.key]), {"kind": "ustoz", "name": "Xolida opa"})
        teacher = album.cards.get(is_teacher=True)
        self.client.post(reverse("album_thanks", args=[album.key, teacher.pk]), {"text": "Rahmat, ustoz!"})
        self.assertContains(self.client.get(reverse("album_card", args=[album.key, teacher.pk])), "Rahmat, ustoz!")

        # only the author (or the album's maker) deletes a memory
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.post(reverse("album_memory_delete", args=[album.key, memory.pk])).status_code, 404)
        self.client.force_login(self.owner)
        self.client.post(reverse("album_memory_delete", args=[album.key, memory.pk]))
        self.assertFalse(AlbumMemory.objects.exists())

    def test_delete_album_needs_class_name(self):
        from .models import Album
        album = self.make_album()
        url = reverse("album_settings", args=[album.key])
        self.client.post(url, {"action": "delete", "confirm": "xato"})
        self.assertTrue(Album.objects.exists())
        self.client.post(url, {"action": "delete", "confirm": "11-B"})
        self.assertFalse(Album.objects.exists())
        self.client.force_login(self.friend)
        self.assertEqual(self.client.get(reverse("albums")).status_code, 200)

    def test_face_tags_on_class_picture(self):
        from .models import FaceTag
        album = self.make_album()
        me = album.cards.get()
        url = reverse("album_face_tag", args=[album.key])
        r = self.client.post(url, {"card": me.pk, "x": "0.4", "y": "0.3"})
        self.assertEqual(r.json()["tags"], [{"id": me.pk, "name": "Aliyev Jasur", "short": "Jasur", "x": 0.4, "y": 0.3}])
        self.client.post(url, {"card": me.pk, "x": "0.5", "y": "0.6"})          # moved, not doubled
        self.assertEqual(FaceTag.objects.get().x, 0.5)
        self.assertEqual(self.client.post(url, {"card": me.pk, "x": "1.5", "y": "0.6"}).status_code, 400)
        self.assertContains(self.client.get(reverse("album", args=[album.key])), "al-face-data")
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.post(url, {"card": me.pk, "x": "0.1", "y": "0.1"}).status_code, 404)
        # a new class picture: the old points no longer mean anything
        self.client.force_login(self.owner)
        self.client.post(reverse("album_settings", args=[album.key]),
                         {"school": "21-maktab", "class_name": "11-B", "grad_year": "2008", "cover": self.picture()})
        self.assertFalse(FaceTag.objects.exists())
        self.client.post(url, {"card": me.pk, "remove": "1"})

    def test_reunion_vote_pick_and_countdown(self):
        import datetime
        from django.utils import timezone
        from .models import Reunion, ReunionVote
        album = self.make_album()
        d1 = (timezone.localtime() + datetime.timedelta(days=10)).strftime("%Y-%m-%dT18:00")
        d2 = (timezone.localtime() + datetime.timedelta(days=17)).strftime("%Y-%m-%dT18:00")
        past = (timezone.localtime() - datetime.timedelta(days=3)).strftime("%Y-%m-%dT18:00")
        self.client.post(reverse("album_reunion", args=[album.key]),
                         {"title": "18 yillik uchrashuv", "place": "Maktab", "dates": [d1, d2, past, "xato"]})
        reunion = Reunion.objects.get()
        self.assertEqual(reunion.options.count(), 2)                 # the past and the broken dates are dropped
        self.assertIsNone(reunion.chosen)
        first = reunion.options.first()

        self.client.force_login(self.friend)
        self.client.post(reverse("album_join", args=[album.join_token]), {"name": "Karimova Dilnoza"})
        self.client.post(reverse("album_reunion_vote", args=[album.key, first.pk]), {"answer": "ha"})
        self.client.post(reverse("album_reunion_vote", args=[album.key, first.pk]), {"answer": "balki"})
        self.assertEqual(ReunionVote.objects.get().answer, "balki")
        # only whoever announced it picks the day
        r = self.client.post(reverse("album_reunion_pick", args=[album.key, reunion.pk]), {"option": first.pk})
        self.assertEqual(r.status_code, 403)

        self.client.force_login(self.owner)
        self.client.post(reverse("album_reunion_pick", args=[album.key, reunion.pk]), {"option": first.pk})
        reunion.refresh_from_db()
        self.assertEqual(reunion.chosen, first)
        r = self.client.get(reverse("album", args=[album.key]))
        self.assertContains(r, "Uchrashuvgacha <b>10</b> kun")
        self.assertContains(r, "dekabr" if first.when.month == 12 else "-")
        self.client.post(reverse("album_reunion_pick", args=[album.key, reunion.pk]), {"action": "delete"})
        self.assertFalse(Reunion.objects.exists())

    def test_where_we_live_film_and_book(self):
        album = self.make_album()
        me = album.cards.get()
        self.client.post(reverse("album_card", args=[album.key, me.pk]),
                         {"name": me.name, "region": "Toshkent shahri", "place": "", "now_photo": self.picture()})
        self.client.post(reverse("album_add", args=[album.key]), {"names": "Rahimov Sardor"})
        sardor = album.cards.get(name="Rahimov Sardor")
        self.client.post(reverse("album_card", args=[album.key, sardor.pk]),
                         {"name": sardor.name, "region": "Boshqa", "place": "Seul, Koreya"})
        self.client.post(reverse("album_card", args=[album.key, sardor.pk]),
                         {"name": sardor.name, "region": "Marsda", "place": "Seul, Koreya"})   # not a region: ignored
        sardor.refresh_from_db()
        self.assertEqual(sardor.region, "")
        self.client.post(reverse("album_card", args=[album.key, sardor.pk]),
                         {"name": sardor.name, "region": "Boshqa", "place": "Seul, Koreya"})
        r = self.client.get(reverse("album", args=[album.key]))
        self.assertContains(r, "Seul, Koreya")
        self.assertEqual(r.context["map_data"]["regions"], {"Toshkent shahri": [{"name": "Aliyev Jasur", "place": ""}]})

        r = self.client.get(reverse("album_film", args=[album.key]))
        self.assertEqual([s["name"] for s in r.context["film"]["slides"]], ["Aliyev Jasur"])   # only cards with pictures

        r = self.client.get(reverse("album_pdf", args=[album.key]))
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertTrue(r.content.startswith(b"%PDF"))
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.get(reverse("album_pdf", args=[album.key])).status_code, 404)
        self.assertEqual(self.client.get(reverse("album_film", args=[album.key])).status_code, 404)

    def test_quick_photos_gallery_steps_and_film(self):
        from .models import AlbumMemory
        album = self.make_album()
        quick = reverse("album_memory_quick", args=[album.key])
        for i in range(3):
            r = self.client.post(quick, {"photo": self.picture(), "when": "2007, bahor", "last": "1" if i == 2 else ""})
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r.json()["ok"])
        self.assertEqual(AlbumMemory.objects.filter(album=album, text="").count(), 3)
        self.assertEqual(self.client.post(quick, {}).status_code, 400)
        from django.core.files.uploadedfile import SimpleUploadedFile
        bad = SimpleUploadedFile("x.jpg", b"not an image", content_type="image/jpeg")
        self.assertEqual(self.client.post(quick, {"photo": bad}).status_code, 400)
        # a picture alone is a memory through the normal form too; nothing at all is not
        self.client.post(reverse("album_memory_add", args=[album.key]), {"photo": self.picture()})
        self.client.post(reverse("album_memory_add", args=[album.key]), {"title": "", "text": ""})
        self.assertEqual(album.memories.count(), 4)

        page = self.client.get(reverse("album", args=[album.key]))
        self.assertEqual(len(page.context["gallery"]), 4)
        self.assertEqual(page.context["stories"], [])
        steps = page.context["steps"]
        keys = {s["key"]: s for s in steps["items"]}
        self.assertTrue(keys["cover"]["done"] and keys["photos"]["done"])
        self.assertFalse(keys["film"]["done"])
        self.assertEqual(sum(1 for s in steps["items"] if s.get("next")), 1)

        film = self.client.get(reverse("album_film", args=[album.key])).context["film"]
        self.assertEqual(len(film["memories"]), 4)
        self.assertIn(film["closing"], __import__("shajara.album_views", fromlist=["x"]).FILM_CLOSINGS)
        self.assertTrue(film["share_tg"].startswith("https://t.me/share/url"))

        # members only: a stranger can't add pictures
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.post(quick, {"photo": self.picture()}).status_code, 404)

    def test_photo_tap_upload_keeps_details(self):
        album = self.make_album()
        me = album.cards.get()
        url = reverse("album_card", args=[album.key, me.pk])
        self.client.post(url, {"name": me.name, "about": "Shifokor", "region": "Toshkent shahri"})
        r = self.client.post(url, {"action": "photo", "now_photo": self.picture()})
        self.assertRedirects(r, url, fetch_redirect_response=False)            # stays on the card
        me.refresh_from_db()
        self.assertTrue(me.now_photo)
        self.assertEqual((me.about, me.region), ("Shifokor", "Toshkent shahri"))  # nothing else wiped
        self.client.post(url, {"action": "photo", "remove_now_photo": "1"})
        me.refresh_from_db()
        self.assertFalse(me.now_photo)
        self.assertContains(self.client.get(url), 'name="then_photo"')

    def test_staff_see_albums_read_only(self):
        from .models import ActivityLog
        album = self.make_album()
        me = album.cards.get()
        self.client.post(reverse("album_card", args=[album.key, me.pk]), {"action": "photo", "then_photo": self.picture()})
        self.client.post(reverse("album_add", args=[album.key]), {"names": "Karimova Dilnoza"})
        dilnoza = album.cards.get(name="Karimova Dilnoza")
        admin = User.objects.create_user("albom_admin", password="pw-12345678", is_staff=True)

        # an ordinary user still sees nothing of the panel
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.get(reverse("boshqaruv:albums")).status_code, 404)

        self.client.force_login(admin)
        r = self.client.get(reverse("boshqaruv:albums"))
        self.assertContains(r, "21-maktab · 11-B")
        self.assertContains(r, reverse("album_picture", args=[album.key, "cover", 0]))
        r = self.client.get(reverse("boshqaruv:album_detail", args=[album.pk]))
        self.assertContains(r, "Aliyev Jasur — o&#x27;shanda")
        self.assertEqual(self.client.get(reverse("album_picture", args=[album.key, "then", me.pk])).status_code, 200)

        # the album itself, as its members see it — but read only, logged, and without invite links
        r = self.client.get(reverse("album", args=[album.key]))
        self.assertContains(r, "Admin sifatida ko")
        self.assertNotContains(r, dilnoza.invite_token)
        self.assertTrue(ActivityLog.objects.filter(action="admin_view_private", user=admin).exists())
        self.assertEqual(self.client.get(reverse("album_card", args=[album.key, dilnoza.pk])).status_code, 200)
        self.assertEqual(self.client.post(reverse("album_card", args=[album.key, dilnoza.pk]),
                                          {"name": "Boshqa"}).status_code, 404)
        self.assertEqual(self.client.post(reverse("album_add", args=[album.key]), {"names": "Yot"}).status_code, 404)
        self.assertEqual(self.client.post(reverse("album_memory_add", args=[album.key]), {"text": "x"}).status_code, 404)
        self.assertEqual(self.client.get(reverse("album_pdf", args=[album.key])).status_code, 200)
