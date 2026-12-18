import secrets
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.dispatch import receiver
from django.utils import timezone

# Length of the random, URL-safe key that identifies a tree in its URLs.
# 16 random bytes -> 22 base64url characters -> far too large to enumerate.
TREE_KEY_BYTES = 16
TREE_KEY_LENGTH = 22


def make_tree_key():
    """An unguessable, URL-safe identifier used in place of the database id."""
    return secrets.token_urlsafe(TREE_KEY_BYTES)


GENDER_CHOICES = [
    ("erkak", "Erkak"),
    ("ayol", "Ayol"),
]

REQUEST_STATUS_CHOICES = [
    ("pending", "Kutilmoqda"),
    ("accepted", "Qabul qilingan"),
    ("declined", "Rad etilgan"),
]

REGION_CHOICES = [
    ("", "— tanlanmagan —"),
    ("Andijon viloyati", "Andijon viloyati"),
    ("Buxoro viloyati", "Buxoro viloyati"),
    ("Farg'ona viloyati", "Farg'ona viloyati"),
    ("Jizzax viloyati", "Jizzax viloyati"),
    ("Xorazm viloyati", "Xorazm viloyati"),
    ("Namangan viloyati", "Namangan viloyati"),
    ("Navoiy viloyati", "Navoiy viloyati"),
    ("Qashqadaryo viloyati", "Qashqadaryo viloyati"),
    ("Qoraqalpog'iston Respublikasi", "Qoraqalpog'iston Respublikasi"),
    ("Samarqand viloyati", "Samarqand viloyati"),
    ("Sirdaryo viloyati", "Sirdaryo viloyati"),
    ("Surxondaryo viloyati", "Surxondaryo viloyati"),
    ("Toshkent viloyati", "Toshkent viloyati"),
    ("Toshkent shahri", "Toshkent shahri"),
    ("Boshqa", "Boshqa (O'zbekistondan tashqari)"),
]

RELATION_CHOICES = [
    ("ota", "Otasi"),
    ("ona", "Onasi"),
    ("farzand", "Farzandi"),
    ("akauka", "Aka/uka, opa/singili"),
    ("turmush", "Turmush o'rtog'i"),
]


class Family(models.Model):
    """A parental unit: a father and/or mother and their children."""

    father = models.ForeignKey(
        "Person", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="families_as_father",
    )
    mother = models.ForeignKey(
        "Person", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="families_as_mother",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def has_slot(self, slot):
        return bool(getattr(self, "father" if slot == "ota" else "mother"))

    def __str__(self):
        return f"Oila #{self.pk}"


class Person(models.Model):
    first_name = models.CharField("Ismi", max_length=100)
    last_name = models.CharField("Familyasi", max_length=100, blank=True)
    patronymic = models.CharField(
        "Otasining ismi", max_length=100, blank=True,
        help_text="Masalan: Ahmadovich yoki Ahmad o'g'li",
    )
    gender = models.CharField("Jinsi", max_length=5, choices=GENDER_CHOICES)
    birth_date = models.DateField("Tug'ilgan sana", null=True, blank=True)
    birth_year = models.CharField("Tug'ilgan yili (taxminiy)", max_length=20, blank=True)
    death_year = models.CharField("Vafot etgan yili", max_length=20, blank=True)
    occupation = models.CharField("Kasbi", max_length=150, blank=True)
    location = models.CharField("Yashash joyi", max_length=150, blank=True)
    birth_region = models.CharField("Tug'ilgan viloyati", max_length=60, blank=True, choices=REGION_CHOICES)
    birth_district = models.CharField("Tug'ilgan tumani", max_length=100, blank=True)
    birth_village = models.CharField("Tug'ilgan qishloq/mahalla", max_length=150, blank=True)
    bio = models.TextField("Qisqacha ma'lumot", blank=True)
    photo = models.ImageField("Surati", upload_to="people/", blank=True, null=True)

    child_family = models.ForeignKey(
        Family, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="children",
        help_text="Bu odam farzand bo'lgan oila",
    )

    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL,
        related_name="added_people",
    )
    # Set by the tree's owner: relatives who joined later can still add
    # children and write memories, but can no longer edit or delete this
    # person or change their parents and spouse.
    locked = models.BooleanField("Qulflangan", default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Shaxs"
        verbose_name_plural = "Shaxslar"

    def __str__(self):
        return self.full_name

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}".strip()

    @property
    def full_name_with_patronymic(self):
        return " ".join(x for x in (self.last_name, self.first_name, self.patronymic) if x)

    @property
    def birth_place(self):
        region = self.get_birth_region_display() if self.birth_region else ""
        return ", ".join(x for x in (self.birth_village, self.birth_district, region) if x)

    @property
    def display_year(self):
        if self.birth_date:
            return str(self.birth_date.year)
        return self.birth_year

    def parent_families(self):
        """Every family (marriage) where this person is a father or mother."""
        return Family.objects.filter(Q(father=self) | Q(mother=self)).order_by("id")

    def spouses(self):
        """List of (family, spouse_person_or_None) for every marriage."""
        result = []
        for fam in self.parent_families():
            other = fam.mother if fam.father_id == self.pk else fam.father
            result.append((fam, other))
        return result

    def siblings(self):
        if not self.child_family_id:
            return Person.objects.none()
        return self.child_family.children.exclude(pk=self.pk)


class PersonStory(models.Model):
    """A memory/story about a person, contributed by anyone in their tree."""

    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name="stories")
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="stories_written"
    )
    title = models.CharField("Sarlavha", max_length=120, blank=True)
    # When it happened, as people remember it: «1975», «urush yillari», «bolaligida».
    when = models.CharField("Qachon bo'lgan", max_length=60, blank=True)
    text = models.TextField("Hikoya")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Hikoya"
        verbose_name_plural = "Hikoyalar"

    def __str__(self):
        return f"{self.person} haqida hikoya #{self.pk}"


def photo_upload_to(instance, filename):
    """Random names, as a second lock: the pictures are only ever handed out
    by a view that checks access (photos.photo_file_view)."""
    return f"photos/{secrets.token_hex(16)}.jpg"


class LivePhotoManager(models.Manager):
    """Pictures nobody has deleted: what every family page, the book and the
    limits see. A deleted picture stays in the database and on disk (see
    PersonPhoto.deleted_at); only the admin panel lists it, via all_objects."""

    def get_queryset(self):
        return super().get_queryset().filter(deleted_at__isnull=True)


class PersonPhoto(models.Model):
    """An old family picture of a person, with what relatives know about it.
    Attached to a story it is shown inside that story; otherwise it is in
    the person's gallery. Both end up in the PDF book.

    Deleting only hides it (deleted_at): the file and the row are kept. A
    profile picture that was replaced or removed is kept here too, deleted,
    with was_profile set."""

    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name="photos")
    story = models.ForeignKey(PersonStory, null=True, blank=True, on_delete=models.SET_NULL, related_name="photos")
    image = models.ImageField("Surat", upload_to=photo_upload_to)
    caption = models.CharField("Izoh", max_length=300, blank=True)
    when = models.CharField("Qachon olingan", max_length=60, blank=True)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="photos_uploaded"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    was_profile = models.BooleanField("Profil rasmi edi", default=False)
    deleted_at = models.DateTimeField("O'chirilgan", null=True, blank=True, db_index=True)
    deleted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")

    objects = LivePhotoManager()
    all_objects = models.Manager()

    class Meta:
        ordering = ["created_at"]
        base_manager_name = "all_objects"
        verbose_name = "Surat"
        verbose_name_plural = "Suratlar"

    def __str__(self):
        return f"{self.person} surati #{self.pk}"

    def soft_delete(self, user=None):
        self.deleted_at = timezone.now()
        self.deleted_by = user if getattr(user, "is_authenticated", False) else None
        self.save(update_fields=["deleted_at", "deleted_by"])

    @classmethod
    def keep_profile_file(cls, person, name, user=None):
        """Keep a profile picture file (being replaced or removed) as a deleted
        picture of the person: same file, no copy, once."""
        if not name or cls.all_objects.filter(image=name).exists():
            return None
        kept = cls(person=person, caption="Profil rasmi", was_profile=True, uploaded_by_id=person.added_by_id,
                   deleted_at=timezone.now(), deleted_by=user if getattr(user, "is_authenticated", False) else None)
        kept.image.name = name
        kept.save()
        return kept


@receiver(models.signals.pre_save, sender=Person, dispatch_uid="shajara-keep-replaced-profile")
def _keep_replaced_profile(sender, instance, raw=False, update_fields=None, **kwargs):
    """A profile picture that is being replaced or cleared is not lost: it is
    kept as a deleted PersonPhoto (the file stays where it was)."""
    if raw or not instance.pk or (update_fields is not None and "photo" not in update_fields):
        return
    old = Person.objects.filter(pk=instance.pk).values_list("photo", flat=True).first()
    new = instance.photo.name if instance.photo else ""
    if old and old != new:
        PersonPhoto.keep_profile_file(instance, old)


VISIBILITY_CHOICES = [
    ("private", "Shaxsiy"),
    ("public", "Ommaviy"),
]

# What a tree is for. A family tree is built together by relatives; a
# learning tree maps a dynasty or a historical figure for study and teaching.
TREE_KIND_CHOICES = [
    ("oilaviy", "Oilaviy shajara"),
    ("talimiy", "Ta'limiy shajara"),
]

# Who the person signing up is — used to tailor the start page and hints.
USER_ROLE_CHOICES = [
    ("oila", "Oilam shajarasini tuzmoqchiman"),
    ("abituriyent", "Abituriyentman"),
    ("talaba", "Talabaman"),
    ("oqituvchi", "O'qituvchiman"),
    ("ixlosmand", "Tarix ixlosmandiman"),
]

LEARNER_ROLES = ("abituriyent", "talaba", "oqituvchi", "ixlosmand")

# Where a new account first came from — worked out once, on the visitor's first
# page, from a ?manba=/utm_source= tag or the referring site (see acquisition.py).
SOURCE_CHOICES = [
    ("instagram", "Instagram"),
    ("telegram", "Telegram"),
    ("facebook", "Facebook"),
    ("youtube", "YouTube"),
    ("tiktok", "TikTok"),
    ("google", "Google"),
    ("yandex", "Yandex"),
    ("invite", "Taklif havolasi"),
    ("referral", "Boshqa sayt"),
    ("direct", "To'g'ridan-to'g'ri"),
]
SOURCE_LABELS = dict(SOURCE_CHOICES)


def preview_upload_to(instance, filename):
    """Random names: the file is only ever handed out through a view that
    checks access, and its name must not be guessable either."""
    return f"previews/{secrets.token_hex(16)}.png"


class Tree(models.Model):
    """A single family tree: one owner, one anchor (root) person, its own
    visibility. A user may own several — their own family, plus e.g. a
    historical figure's tree built for study."""

    public_id = models.CharField(
        "Havola kaliti", max_length=TREE_KEY_LENGTH, unique=True,
        default=make_tree_key, editable=False, db_index=True,
        help_text="Shajara URL manzilida ishlatiladigan tasodifiy kalit",
    )
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="trees"
    )
    root_person = models.ForeignKey(
        Person, on_delete=models.CASCADE, related_name="rooted_trees"
    )
    name = models.CharField("Nomi", max_length=150)
    description = models.TextField("Tavsif", blank=True)
    visibility = models.CharField(max_length=10, choices=VISIBILITY_CHOICES, default="private")
    kind = models.CharField("Turi", max_length=10, choices=TREE_KIND_CHOICES, default="oilaviy", db_index=True)
    subject = models.CharField(
        "Fan / mavzu", max_length=150, blank=True,
        help_text="Masalan: O'zbekiston tarixi — Temuriylar davri",
    )
    era = models.CharField("Davr", max_length=100, blank=True, help_text="Masalan: XIV–XVI asrlar")
    sources = models.TextField(
        "Manbalar", blank=True,
        help_text="Darslik, kitob yoki maqolalar — har birini yangi qatordan yozing",
    )
    # A picture of the tree, made on the map by the owner or an editor. It is
    # shown when an invite link is shared (messenger previews) and on the
    # invite page, so people see what they are being invited to.
    preview_image = models.ImageField("Ko'rinish rasmi", upload_to=preview_upload_to, blank=True, null=True)
    preview_updated_at = models.DateTimeField(null=True, blank=True)
    # Card positions the owner saved on the map: {"<person id>": [x, y]}.
    # Empty means the board arranges itself.
    layout = models.JSONField("Xarita tartibi", default=dict, blank=True)
    # Open (SEO) pages: an admin picks public learning trees to show at
    # /shajaralar/<slug>/ without signing in, for search engines and visitors.
    is_featured = models.BooleanField("Ochiq sahifada ko'rsatilsin", default=False, db_index=True)
    slug = models.SlugField("Ochiq sahifa manzili", max_length=160, unique=True, null=True, blank=True)
    seo_description = models.CharField(
        "Qidiruv tizimlari uchun tavsif", max_length=300, blank=True,
        help_text="Google natijasida sarlavha ostida chiqadigan 1–2 gap (70–160 belgi)",
    )
    public_views = models.PositiveIntegerField("Ochiq sahifa ko'rishlari", default=0)
    featured_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Shajara"
        verbose_name_plural = "Shajaralar"

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        # A learning tree that is made public is published to the open
        # (historical) pages at once, with its own address — no admin step
        # needed. Family trees are never published this way.
        if self.visibility == "public" and self.kind == "talimiy" and not self.slug:
            from django.utils.text import slugify
            base = slugify(self.name) or "shajara"
            slug, n = base, 2
            while Tree.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug, n = f"{base}-{n}", n + 1
            self.slug = slug
            self.is_featured = True
            if not self.featured_at:
                self.featured_at = timezone.now()
        super().save(*args, **kwargs)

    @property
    def url_key(self):
        """What every {% url %} tag and redirect passes instead of the pk."""
        return self.public_id

    @property
    def is_public(self):
        return self.visibility == "public"

    @property
    def is_learning(self):
        return self.kind == "talimiy"

    @property
    def can_be_featured(self):
        """Only public learning trees go on open pages: family trees hold
        living people, whose details must never reach search engines."""
        return self.is_public and self.is_learning

    @property
    def is_open_page(self):
        return self.is_featured and bool(self.slug) and self.can_be_featured

    @property
    def source_list(self):
        return [line.strip() for line in self.sources.splitlines() if line.strip()]

    @property
    def gratitude_count(self):
        return self.gratitudes.count()

    @property
    def comment_count(self):
        return self.comments.count()


class TreeComment(models.Model):
    tree = models.ForeignKey(Tree, on_delete=models.CASCADE, related_name="comments")
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="tree_comments"
    )
    text = models.TextField("Izoh", max_length=1000)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Izoh"
        verbose_name_plural = "Izohlar"

    def __str__(self):
        return f"{self.author}: {self.tree}"


class TreeGratitude(models.Model):
    """The 🙏 reaction — a quieter, single-toggle alternative to a 'like'."""

    tree = models.ForeignKey(Tree, on_delete=models.CASCADE, related_name="gratitudes")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="tree_gratitudes"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("tree", "user")

    def __str__(self):
        return f"{self.user} -> {self.tree}"


class ConnectionRequest(models.Model):
    from_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="sent_requests"
    )
    from_tree = models.ForeignKey(
        "Tree", null=True, blank=True, on_delete=models.CASCADE, related_name="sent_requests",
        help_text="Qaysi shajarangiz orqali bog'lanmoqchisiz",
    )
    to_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="received_requests"
    )
    message = models.CharField("Xabar", max_length=300, blank=True)
    status = models.CharField(max_length=10, choices=REQUEST_STATUS_CHOICES, default="pending")
    created_at = models.DateTimeField(auto_now_add=True)
    responded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.from_user} -> {self.to_user} ({self.status})"


# Someone counts as online if a page of theirs loaded within this window.
ONLINE_WINDOW = timedelta(minutes=5)


class UserProfile(models.Model):
    """Extra per-account data the built-in User model doesn't hold."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile"
    )
    email_verified = models.BooleanField("Email tasdiqlangan", default=False)
    region = models.CharField("Viloyati", max_length=60, blank=True, choices=REGION_CHOICES)
    district = models.CharField("Tumani", max_length=100, blank=True)
    phone = models.CharField("Telefon raqami", max_length=30, blank=True)
    role = models.CharField("Kimsiz", max_length=12, blank=True, choices=USER_ROLE_CHOICES)
    source = models.CharField("Kelgan manbasi", max_length=20, blank=True, choices=SOURCE_CHOICES, db_index=True)
    source_ref = models.CharField("Manba tafsiloti", max_length=120, blank=True,
                                  help_text="Yo'naltirgan sayt yoki ?manba= qiymati")
    last_seen = models.DateTimeField("Oxirgi faollik", null=True, blank=True, db_index=True)
    tour_done = models.BooleanField("Tanishuv qo'llanmasi ko'rilgan", default=False)

    @property
    def source_label(self):
        return SOURCE_LABELS.get(self.source, "Noma'lum")

    @property
    def is_online(self):
        from .config import online_window
        return bool(self.last_seen and timezone.now() - self.last_seen <= online_window())

    @property
    def is_learner(self):
        return self.role in LEARNER_ROLES

    def __str__(self):
        return f"{self.user.username} profili"


# ============================================================ collaboration --

MEMBER_ROLE_CHOICES = [
    ("muharrir", "Muharrir"),
    ("kuzatuvchi", "Kuzatuvchi"),
]

MEMBER_ROLE_HELP = {
    "muharrir": "Odam qo'shadi, ma'lumotlarni tahrirlaydi, hikoya yozadi",
    "kuzatuvchi": "Shajarani ko'radi, hikoya va izoh yozadi, test ishlaydi",
}


class TreeMember(models.Model):
    """Someone the owner let into a tree: a relative helping to fill in the
    family, or a student in a teacher's learning tree."""

    tree = models.ForeignKey(Tree, on_delete=models.CASCADE, related_name="members")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="tree_memberships")
    role = models.CharField("Huquqi", max_length=12, choices=MEMBER_ROLE_CHOICES, default="muharrir")
    invited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
    )
    # Who this member is on the map, so the «what to add next» guide speaks
    # to them («Otangizni qo'shing») rather than to the tree's root person.
    person = models.ForeignKey(
        Person, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
        verbose_name="Shajaradagi o'zi",
    )
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["joined_at"]
        unique_together = ("tree", "user")
        verbose_name = "Shajara a'zosi"
        verbose_name_plural = "Shajara a'zolari"

    def __str__(self):
        return f"{self.user} @ {self.tree} ({self.role})"

    @property
    def can_edit(self):
        return self.role == "muharrir"


def make_invite_token():
    return secrets.token_urlsafe(24)


INVITE_TTL_CHOICES = [
    ("1", "1 kun"),
    ("7", "7 kun"),
    ("30", "30 kun"),
    ("0", "Muddatsiz"),
]


class TreeInvite(models.Model):
    """A secret link that lets whoever opens it join a tree with a given
    role. The owner can share it anywhere (Telegram, SMS) and revoke it."""

    tree = models.ForeignKey(Tree, on_delete=models.CASCADE, related_name="invites")
    token = models.CharField(max_length=40, unique=True, default=make_invite_token, editable=False)
    role = models.CharField(max_length=12, choices=MEMBER_ROLE_CHOICES, default="muharrir")
    # A personal invite, made from a person's card («Sobirni taklif qilish»):
    # whoever joins through it becomes that card (TreeMember.person) at once.
    person = models.ForeignKey(Person, null=True, blank=True, on_delete=models.SET_NULL, related_name="invites",
                               verbose_name="Kim uchun")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    uses = models.PositiveIntegerField(default=0)
    revoked = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Taklif havolasi"
        verbose_name_plural = "Taklif havolalari"

    def __str__(self):
        return f"{self.tree} taklifi ({self.role})"

    @property
    def is_expired(self):
        return bool(self.expires_at and timezone.now() > self.expires_at)

    @property
    def is_active(self):
        return not self.revoked and not self.is_expired


EXPORT_KIND_CHOICES = [
    ("pdf", "PDF kitob"),
    ("png", "PNG rasm"),
    ("svg", "SVG rasm"),
]

# No 0/O, 1/I/L: the code is read off paper and typed by hand.
EXPORT_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def make_export_code():
    return "".join(secrets.choice(EXPORT_CODE_ALPHABET) for _ in range(10))


class ExportRecord(models.Model):
    """Every PDF book or tree picture carries a code and a QR link to a public
    check page. Anyone holding a printout can confirm it really came from
    the platform, when, from which tree and how complete it was then."""

    code = models.CharField(max_length=10, unique=True, default=make_export_code, editable=False)
    tree = models.ForeignKey(Tree, null=True, on_delete=models.SET_NULL, related_name="exports")
    tree_name = models.CharField(max_length=150)
    tree_kind = models.CharField(max_length=10, choices=TREE_KIND_CHOICES, default="oilaviy")
    root_name = models.CharField(max_length=210, blank=True)
    kind = models.CharField(max_length=5, choices=EXPORT_KIND_CHOICES)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    people_count = models.PositiveIntegerField(default=0)
    generations = models.PositiveIntegerField(default=0)
    contributors = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Eksport yozuvi"
        verbose_name_plural = "Eksport yozuvlari"

    def __str__(self):
        return f"{self.pretty_code} — {self.tree_name}"

    @property
    def pretty_code(self):
        return f"SH-{self.code[:5]}-{self.code[5:]}"


class QuizAttempt(models.Model):
    """One finished self-test on a tree — lets a teacher see how the class did."""

    tree = models.ForeignKey(Tree, on_delete=models.CASCADE, related_name="quiz_attempts")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="quiz_attempts")
    score = models.PositiveSmallIntegerField()
    total = models.PositiveSmallIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Test natijasi"
        verbose_name_plural = "Test natijalari"

    @property
    def percent(self):
        return round(100 * self.score / self.total) if self.total else 0


# ======================================================== historical maps --

def map_upload_to(instance, filename):
    ext = "png" if str(filename).lower().endswith(".png") else "jpg"
    return f"maps/{secrets.token_hex(16)}.{ext}"


PLACE_KIND_CHOICES = [
    ("shahar", "Shahar"),
    ("poytaxt", "Poytaxt"),
    ("jang", "Jang"),
    ("voqea", "Voqea"),
    ("qarorgoh", "Qarorgoh"),
    ("tugilgan", "Tug'ilgan joy"),
    ("vafot", "Vafot etgan joy"),
    ("yodgorlik", "Yodgorlik"),
]

ROUTE_KIND_CHOICES = [
    ("harbiy", "Harbiy yurish"),
    ("savdo", "Savdo yo'li"),
    ("kochish", "Ko'chish"),
    ("sayohat", "Sayohat"),
    ("elchilik", "Elchilik"),
]


def year_label(year):
    """-329 -> 'mil. av. 329', 1398 -> '1398'."""
    if year is None:
        return ""
    return f"mil. av. {-year}" if year < 0 else str(year)


class HistoricalMap(models.Model):
    """An old (or any) map image with dated places on it and the routes that
    join them — campaigns, caravans, migrations. Used to study a period, and
    optionally tied to a tree so places can point at people in it."""

    public_id = models.CharField(max_length=TREE_KEY_LENGTH, unique=True, default=make_tree_key,
                                 editable=False, db_index=True)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="historical_maps")
    title = models.CharField("Nomi", max_length=150)
    era = models.CharField("Davr", max_length=100, blank=True)
    description = models.TextField("Tavsif", blank=True)
    sources = models.TextField("Manbalar", blank=True)
    image = models.ImageField("Xarita rasmi", upload_to=map_upload_to)
    image_width = models.PositiveIntegerField(default=0)
    image_height = models.PositiveIntegerField(default=0)
    visibility = models.CharField(max_length=10, choices=VISIBILITY_CHOICES, default="private")
    tree = models.ForeignKey(Tree, null=True, blank=True, on_delete=models.SET_NULL, related_name="historical_maps",
                             verbose_name="Bog'langan shajara")
    is_sample = models.BooleanField("Namunaviy", default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        verbose_name = "Tarixiy xarita"
        verbose_name_plural = "Tarixiy xaritalar"

    def __str__(self):
        return self.title

    @property
    def url_key(self):
        return self.public_id

    @property
    def is_public(self):
        return self.visibility == "public"

    @property
    def source_list(self):
        return [line.strip() for line in self.sources.splitlines() if line.strip()]


class MapPlace(models.Model):
    """A point on the map. x and y are fractions of the image (0..1), so the
    marker stays put whatever size the picture is shown at."""

    map = models.ForeignKey(HistoricalMap, on_delete=models.CASCADE, related_name="places")
    name = models.CharField("Nomi", max_length=120)
    kind = models.CharField("Turi", max_length=12, choices=PLACE_KIND_CHOICES, default="shahar")
    x = models.FloatField()
    y = models.FloatField()
    year = models.IntegerField("Yil", null=True, blank=True, help_text="Miloddan avvalgi yillar manfiy: -329")
    year_end = models.IntegerField("Tugagan yil", null=True, blank=True)
    description = models.TextField("Tavsif", blank=True)
    person = models.ForeignKey(Person, null=True, blank=True, on_delete=models.SET_NULL, related_name="map_places")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["year", "id"]

    def __str__(self):
        return f"{self.name} ({year_label(self.year)})"


class MapRoute(models.Model):
    """A journey through places in order. `stops` is a list of
    {"place": <MapPlace id>, "year": <int or null>}."""

    map = models.ForeignKey(HistoricalMap, on_delete=models.CASCADE, related_name="routes")
    name = models.CharField("Nomi", max_length=150)
    kind = models.CharField("Turi", max_length=12, choices=ROUTE_KIND_CHOICES, default="harbiy")
    color = models.CharField("Rangi", max_length=7, default="#b3261e")
    year_start = models.IntegerField(null=True, blank=True)
    year_end = models.IntegerField(null=True, blank=True)
    description = models.TextField("Tavsif", blank=True)
    stops = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["year_start", "id"]

    def __str__(self):
        return self.name


ACTIVITY_CHOICES = [
    ("register", "Ro'yxatdan o'tdi"),
    ("login", "Tizimga kirdi"),
    ("login_failed", "Kirish muvaffaqiyatsiz"),
    ("logout", "Tizimdan chiqdi"),
    ("email_verified", "Emailni tasdiqladi"),
    ("password_reset", "Parolni tikladi"),
    ("tree_create", "Shajara yaratdi"),
    ("tree_import", "Shajarani JSON'dan tikladi"),
    ("tree_update", "Shajara sozlamalarini o'zgartirdi"),
    ("tree_delete", "Shajarani o'chirdi"),
    ("tree_export", "Shajarani yuklab oldi"),
    ("tree_layout", "Xarita tartibini saqladi"),
    ("invite_create", "Taklif havolasi yaratdi"),
    ("invite_revoke", "Taklif havolasini bekor qildi"),
    ("member_join", "Shajaraga qo'shildi"),
    ("member_whoami", "Shajarada o'zini belgiladi"),
    ("person_lock", "Shaxsni qulfladi yoki qulfini ochdi"),
    ("member_role", "A'zo huquqini o'zgartirdi"),
    ("member_remove", "A'zoni chiqarib yubordi"),
    ("member_leave", "Shajaradan chiqdi"),
    ("quiz_finish", "Test ishladi"),
    ("map_create", "Tarixiy xarita yaratdi"),
    ("map_update", "Tarixiy xaritani o'zgartirdi"),
    ("map_delete", "Tarixiy xaritani o'chirdi"),
    ("person_add", "Shaxs qo'shdi"),
    ("person_edit", "Shaxsni tahrirladi"),
    ("person_delete", "Shaxsni o'chirdi"),
    ("story_add", "Hikoya yozdi"),
    ("story_edit", "Hikoyani tahrirladi"),
    ("story_delete", "Hikoyani o'chirdi"),
    ("photo_add", "Surat qo'shdi"),
    ("album_create", "Sinfdoshlar albomini ochdi"),
    ("album_add", "Albomga sinfdosh qo'shdi"),
    ("album_join", "Sinfdoshlar albomiga qo'shildi"),
    ("album_memory", "Sinf xotirasini yozdi"),
    ("album_delete", "Sinfdoshlar albomini o'chirdi"),
    ("album_reunion", "Sinf uchrashuvini rejaladi"),
    ("album_pdf", "Sinf albomini PDF qilib oldi"),
    ("photo_edit", "Surat izohini o'zgartirdi"),
    ("photo_delete", "Suratni o'chirdi"),
    ("comment_add", "Izoh qoldirdi"),
    ("gratitude", "Minnatdorchilik bildirdi"),
    ("request_send", "Bog'lanish so'rovi yubordi"),
    ("request_accept", "So'rovni qabul qildi"),
    ("request_decline", "So'rovni rad etdi"),
    ("admin_view_private", "Admin: shaxsiy shajarani ko'rdi"),
    ("admin_content", "Admin: hikoya yoki suratni o'chirdi"),
    ("admin_user_update", "Admin: foydalanuvchini o'zgartirdi"),
    ("admin_tree_update", "Admin: shajarani o'zgartirdi"),
    ("admin_tree_delete", "Admin: shajarani o'chirdi"),
    ("admin_match_run", "Admin: moslik qidiruvini ishga tushirdi"),
    ("admin_match_reject", "Admin: moslikni rad etdi"),
    ("admin_merge", "Admin: shaxslarni birlashtirdi"),
    ("admin_seo_update", "Admin: ochiq (SEO) sahifani o'zgartirdi"),
    ("admin_seo_settings", "Admin: sayt SEO sozlamalarini o'zgartirdi"),
    ("admin_seo_file", "Admin: SEO faylini o'zgartirdi"),
    ("admin_email_test", "Admin: test xat yubordi"),
    ("email_failed", "Email yuborilmadi"),
    ("telegram_register", "Telegram orqali ro'yxatdan o'tdi"),
    ("telegram_login", "Telegram orqali kirdi"),
    ("telegram_link", "Hisobini Telegram'ga uladi"),
    ("login_link", "Bir martalik havola bilan kirdi"),
    ("admin_login_link", "Admin: bir martalik kirish havolasi yaratdi"),
    ("admin_broadcast", "Admin: Telegram orqali xabar yubordi"),
    ("admin_message", "Admin: foydalanuvchiga xabar yubordi"),
    ("admin_announcement", "Admin: saytdagi e'lonni o'zgartirdi"),
    ("admin_reminders", "Admin: eslatma sozlamalarini o'zgartirdi"),
    ("admin_config", "Admin: sayt sozlamalarini o'zgartirdi"),
    ("donation_claim", "Donat: «to'ladim» dedi"),
    ("admin_donation", "Admin: donatni tasdiqladi yoki o'zgartirdi"),
    ("avlod_view", "Avlodlar tarixi: ochdi"),
    ("avlod_pay", "Avlodlar tarixi: to'lov sahifasiga o'tdi"),
    ("avlod_card", "Avlodlar tarixi: karta raqamini ko'rdi"),
    ("avlod_claim", "Avlodlar tarixi: «to'ladim» dedi"),
    ("avlod_cancel", "Avlodlar tarixi: to'lovni bekor qildi"),
    ("avlod_pdf", "Avlodlar tarixi: tarix kitobini yasadi"),
    ("avlod_tg", "Avlodlar tarixi: Telegram xabaridan keldi"),
    ("avlod_edit", "Avlodlar tarixi: oila tuzatdi"),
    ("admin_avlod", "Admin: Avlodlar tarixi"),
]


class ActivityLog(models.Model):
    """What people did, for the admin panel's audit trail."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="activity",
    )
    action = models.CharField(max_length=30, choices=ACTIVITY_CHOICES, db_index=True)
    detail = models.CharField(max_length=300, blank=True)
    tree = models.ForeignKey("Tree", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    person = models.ForeignKey(Person, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Faollik"
        verbose_name_plural = "Faollik jurnali"

    def __str__(self):
        return f"{self.user or '-'}: {self.get_action_display()}"


MATCH_STATUS_CHOICES = [
    ("pending", "Ko'rib chiqilmagan"),
    ("merged", "Birlashtirilgan"),
    ("rejected", "Rad etilgan"),
]


class MatchCandidate(models.Model):
    """A hypothesis produced by cross-tree matching: two person records in
    unconnected family graphs that may describe the same human being.
    Only staff ever see these."""

    person_a = models.ForeignKey(Person, null=True, on_delete=models.SET_NULL, related_name="+")
    person_b = models.ForeignKey(Person, null=True, on_delete=models.SET_NULL, related_name="+")
    pair_key = models.CharField(max_length=40, unique=True)
    score = models.PositiveSmallIntegerField("Ishonch indeksi", db_index=True)
    breakdown = models.JSONField(default=list)
    snapshot = models.JSONField(default=dict)
    status = models.CharField(max_length=10, choices=MATCH_STATUS_CHOICES, default="pending", db_index=True)
    note = models.TextField(blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-score", "-updated_at"]
        verbose_name = "Moslik nomzodi"
        verbose_name_plural = "Moslik nomzodlari"

    def __str__(self):
        return f"{self.pair_key} ({self.score}%)"

    @staticmethod
    def key_for(a_id, b_id):
        lo, hi = sorted((int(a_id), int(b_id)))
        return f"{lo}-{hi}"


class MatchRun(models.Model):
    started_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    triggered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
    )
    persons_scanned = models.PositiveIntegerField(default=0)
    pairs_compared = models.PositiveIntegerField(default=0)
    candidates_found = models.PositiveIntegerField(default=0)
    candidates_new = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-started_at"]


class MergeRecord(models.Model):
    """An executed merge, kept for accountability. `snapshot` holds both
    family graphs as they were before, so a mistake can be traced and
    rebuilt by hand."""

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+",
    )
    candidate = models.ForeignKey(
        MatchCandidate, null=True, blank=True, on_delete=models.SET_NULL, related_name="merges",
    )
    kept_person = models.ForeignKey(Person, null=True, on_delete=models.SET_NULL, related_name="+")
    kept_name = models.CharField(max_length=250)
    dropped_name = models.CharField(max_length=250)
    persons_merged = models.PositiveIntegerField(default=1)
    log = models.JSONField(default=list)
    trees = models.JSONField(default=list)
    snapshot = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


# ================================================================ SEO & site --

class SiteSetting(models.Model):
    """One row (pk=1) of site-wide SEO settings, edited in /boshqaruv/seo/sozlamalar/.
    Search-engine verification codes, default meta tags, analytics, robots.txt."""

    site_name = models.CharField("Sayt nomi", max_length=80, default="e-Shajara")
    default_description = models.CharField(
        "Standart tavsif (meta description)", max_length=300, blank=True,
        help_text="Sahifada o'z tavsifi bo'lmasa shu chiqadi. 70–160 belgi tavsiya etiladi.",
    )
    default_og_image = models.CharField(
        "Standart ulashish rasmi (og:image)", max_length=300, blank=True,
        help_text="To'liq havola (https://...) yoki /static/img/... yo'li. 1200×630 tavsiya etiladi.",
    )
    google_verification = models.CharField("Google Search Console kodi", max_length=200, blank=True)
    bing_verification = models.CharField("Bing Webmaster kodi", max_length=200, blank=True)
    yandex_verification = models.CharField("Yandex Webmaster kodi", max_length=200, blank=True)
    ga_measurement_id = models.CharField("Google Analytics (G-XXXXXXX)", max_length=30, blank=True)
    yandex_metrica_id = models.CharField("Yandex Metrica raqami", max_length=20, blank=True)
    extra_head_html = models.TextField(
        "Qo'shimcha <head> teglar", blank=True,
        help_text="Faqat <meta>, <link> va <script> teglari. Ochiq sahifalarning <head> qismiga qo'yiladi.",
    )
    block_indexing = models.BooleanField(
        "Butun saytni qidiruvdan yopish", default=False,
        help_text="Sinov serveri uchun. Yoqilsa robots.txt hammasini taqiqlaydi va sahifalarga noindex qo'shiladi.",
    )
    robots_txt = models.TextField(
        "robots.txt (qo'lda)", blank=True,
        help_text="Bo'sh qoldirsangiz avtomatik robots.txt ishlatiladi.",
    )
    sitemap_extra = models.TextField(
        "Sitemap'ga qo'shimcha manzillar", blank=True,
        help_text="Har bir manzilni yangi qatordan yozing (masalan: /haqida/ yoki to'liq https://...).",
    )
    # Telegram sign-up (shajara/telegram_bot.py). The buttons show only once
    # the bot from .env has been checked and connected (telegram_ok_bot), and
    # sign-up through it can be switched off here without touching .env.
    telegram_signup = models.BooleanField("Telegram orqali ro'yxatdan o'tish yoqilgan", default=True)
    telegram_ok_bot = models.CharField("Ulangan bot", max_length=64, blank=True)
    telegram_checked_at = models.DateTimeField("Bot oxirgi tekshirilgan", null=True, blank=True)
    telegram_error = models.CharField("Bot xatosi", max_length=300, blank=True)

    # Automatic Telegram reminders (shajara/messaging.py, run daily by cron).
    remind_start_on = models.BooleanField("Shajara boshlamaganlarga eslatma", default=False)
    remind_start_text = models.TextField(
        "Eslatma matni (shajara boshlamaganlar)", blank=True,
        default="Assalomu alaykum, {ism}! Shajarangizni boshlashga atigi 2 daqiqa kerak: avval o'zingizni, "
                "keyin ota-onangizni qo'shing. Qarindoshlaringiz ham qo'shila oladi.")
    remind_idle_on = models.BooleanField("Uzoq kirmaganlarga eslatma", default=False)
    remind_idle_days = models.PositiveSmallIntegerField("Necha kun kirmasa", default=14)
    remind_idle_text = models.TextField(
        "Eslatma matni (uzoq kirmaganlar)", blank=True,
        default="{ism}, shajarangiz sizni kutyapti! Yangi qarindoshlarni qo'shib, oila tarixini davom ettiring.")
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
    )

    class Meta:
        verbose_name = "Sayt SEO sozlamasi"
        verbose_name_plural = "Sayt SEO sozlamalari"

    def __str__(self):
        return "Sayt SEO sozlamalari"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)
        from django.core.cache import cache
        cache.delete("site-setting")

    @classmethod
    def load(cls):
        from django.core.cache import cache
        obj = cache.get("site-setting")
        if obj is None:
            obj, _ = cls.objects.get_or_create(pk=1)
            cache.set("site-setting", obj, 60)
        return obj

    @property
    def extra_sitemap_urls(self):
        return [line.strip() for line in self.sitemap_extra.splitlines() if line.strip()]


PAGE_SEO_KEYS = [
    ("landing", "Bosh sahifa (/)"),
    ("open_index", "Tarixiy shajaralar ro'yxati (/shajaralar/)"),
]


class PageSeo(models.Model):
    """Hand-written title, description and preview image for a fixed public page."""

    key = models.CharField(max_length=20, unique=True, choices=PAGE_SEO_KEYS)
    title = models.CharField("Sarlavha (title)", max_length=70, blank=True)
    description = models.CharField("Tavsif (description)", max_length=300, blank=True)
    og_image = models.CharField("Ulashish rasmi", max_length=300, blank=True)
    noindex = models.BooleanField("Qidiruvdan yashirish (noindex)", default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Sahifa SEO'si"
        verbose_name_plural = "Sahifalar SEO'si"

    def __str__(self):
        return self.get_key_display()

    @classmethod
    def for_key(cls, key):
        from django.core.cache import cache
        ck = f"page-seo:{key}"
        obj = cache.get(ck)
        if obj is None:
            obj = cls.objects.filter(key=key).first() or cls(key=key)
            cache.set(ck, obj, 60)
        return obj

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        from django.core.cache import cache
        cache.delete(f"page-seo:{self.key}")


SEO_FILE_TYPES = [
    ("text/plain", "Matn (.txt)"),
    ("text/html", "HTML (Google/Yandex tasdiqlash)"),
    ("application/xml", "XML (Bing BingSiteAuth.xml)"),
    ("application/json", "JSON"),
]

SEO_FILE_RESERVED = {"robots.txt", "sitemap.xml"}


class SeoFile(models.Model):
    """A file served straight from the site root, e.g. google1234.html for
    Search Console, BingSiteAuth.xml, ads.txt or .well-known/security.txt."""

    path = models.CharField("Fayl yo'li", max_length=120, unique=True)
    content = models.TextField("Mazmuni", blank=True)
    content_type = models.CharField("Turi", max_length=30, choices=SEO_FILE_TYPES, default="text/plain")
    is_active = models.BooleanField("Yoqilgan", default=True)
    note = models.CharField("Izoh", max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["path"]
        verbose_name = "SEO fayli"
        verbose_name_plural = "SEO fayllari"

    def __str__(self):
        return f"/{self.path}"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        from django.core.cache import cache
        cache.delete(f"seo-file:{self.path}")

    def delete(self, *args, **kwargs):
        path = self.path
        super().delete(*args, **kwargs)
        from django.core.cache import cache
        cache.delete(f"seo-file:{path}")


# ============================================================== telegram --

TELEGRAM_AUTH_TTL = timedelta(minutes=10)


class TelegramAccount(models.Model):
    """The Telegram user an account signs in with (one each way)."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="telegram")
    telegram_id = models.BigIntegerField("Telegram ID", unique=True)
    tg_username = models.CharField("Telegram username", max_length=64, blank=True)
    phone = models.CharField("Telegramdagi raqam", max_length=30, blank=True)
    # The Telegram profile picture, for the admin panel only (people/ is not
    # served by nginx; boshqaruv hands it out to staff).
    photo = models.ImageField("Telegram rasmi", upload_to="people/telegram/", blank=True)
    photo_checked_at = models.DateTimeField(null=True, blank=True)
    linked_at = models.DateTimeField(auto_now_add=True)
    # Set when a message to them came back "bot was blocked by the user";
    # cleared when they write to the bot again or a message gets through.
    blocked_at = models.DateTimeField("Botni bloklagan", null=True, blank=True)

    class Meta:
        verbose_name = "Telegram hisobi"
        verbose_name_plural = "Telegram hisoblari"

    def __str__(self):
        return f"{self.user.username} ↔ tg:{self.telegram_id}"


class TelegramAuthRequest(models.Model):
    """One "sign in / sign up with Telegram" attempt.

    The site makes it and keeps its token in the browser session; the bot gets
    the same token from the t.me deep link (/start <token>). Once the person
    confirms in Telegram, the row says which user it is, and only the browser
    holding the token is signed in — once."""

    PENDING, CONTACT, CONFIRMED, USED, REJECTED = "pending", "contact", "confirmed", "used", "rejected"
    STATUS_CHOICES = [
        (PENDING, "Kutilmoqda"), (CONTACT, "Raqam kutilmoqda"), (CONFIRMED, "Tasdiqlandi"),
        (USED, "Ishlatildi"), (REJECTED, "Rad etildi"),
    ]

    token = models.CharField(max_length=64, unique=True)
    purpose = models.CharField(max_length=10, default="register")  # register | login
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=PENDING)
    telegram_id = models.BigIntegerField(null=True, blank=True, db_index=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE)
    is_new_user = models.BooleanField(default=False)
    # What the sign-up page knew, applied to the account the bot creates.
    role = models.CharField(max_length=12, blank=True)
    source = models.CharField(max_length=20, blank=True)
    source_ref = models.CharField(max_length=120, blank=True)
    # Started from an invite page («Telegram orqali qo'shilish»): once the
    # person confirms in the bot they join that tree at once, and the bot
    # gives them a button that opens it — in whatever browser.
    invite = models.ForeignKey("TreeInvite", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    next_url = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def is_expired(self):
        return timezone.now() - self.created_at > TELEGRAM_AUTH_TTL

    @classmethod
    def issue(cls, purpose="register", **extra):
        # Sweep old attempts now and then so the table stays small.
        cls.objects.filter(created_at__lt=timezone.now() - timedelta(days=1)).delete()
        return cls.objects.create(token=secrets.token_urlsafe(24), purpose=purpose, **extra)

    def __str__(self):
        return f"{self.purpose} {self.status} {self.created_at:%Y-%m-%d %H:%M}"


LOGIN_LINK_TTL = timedelta(hours=24)


class LoginLink(models.Model):
    """A one-time sign-in link an admin hands to someone who can't get in
    (forgot the password, no Telegram linked yet) — instead of an email."""

    token = models.CharField(max_length=64, unique=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="login_links")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    used_at = models.DateTimeField(null=True, blank=True)
    # Where the link opens after signing in (the bot's «Shajarani ochish»).
    next_url = models.CharField(max_length=300, blank=True)

    @property
    def is_valid(self):
        return self.used_at is None and timezone.now() - self.created_at <= LOGIN_LINK_TTL

    @classmethod
    def issue(cls, user, created_by, next_url=""):
        # One live link per person: a new one cancels the old.
        cls.objects.filter(user=user, used_at__isnull=True).update(used_at=timezone.now())
        return cls.objects.create(token=secrets.token_urlsafe(24), user=user, created_by=created_by,
                                  next_url=next_url[:300])


class Broadcast(models.Model):
    """A Telegram message the admin panel sent: to many people, to one person,
    or an automatic reminder. Each recipient gets a BroadcastDelivery row."""

    KIND_CHOICES = [("broadcast", "Ommaviy"), ("personal", "Shaxsiy"), ("reminder", "Eslatma"),
                    ("avlod", "Avlodlar tarixi taklifi")]
    STATUS_CHOICES = [
        ("draft", "Qoralama"), ("sending", "Yuborilmoqda"), ("done", "Yuborildi"), ("stopped", "To'xtatildi"),
    ]

    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default="broadcast", db_index=True)
    reminder_key = models.CharField(max_length=10, blank=True, db_index=True)
    title = models.CharField("Ichki nom", max_length=120, blank=True)
    text = models.TextField("Matn")
    button_text = models.CharField("Tugma matni", max_length=40, blank=True)
    button_url = models.URLField("Tugma havolasi", blank=True)
    audience = models.JSONField("Kimga", default=dict, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="draft", db_index=True)
    total = models.PositiveIntegerField(default=0)
    sent = models.PositiveIntegerField(default=0)
    blocked = models.PositiveIntegerField(default=0)
    failed = models.PositiveIntegerField(default=0)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                   on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Telegram xabari"
        verbose_name_plural = "Telegram xabarlari"

    @property
    def done_count(self):
        return self.sent + self.blocked + self.failed

    @property
    def progress(self):
        return round(self.done_count * 100 / self.total) if self.total else 0

    @property
    def audience_text(self):
        if not self.audience:
            return "Hamma"
        names = {**dict(REGION_CHOICES), **dict(USER_ROLE_CHOICES)}
        parts = []
        for key, value in self.audience.items():
            if key == "empty":
                parts.append("shajarasi bo'shlar")
            elif key == "inactive_days":
                parts.append(f"{value} kundan beri kirmaganlar")
            elif key == "joined_after":
                parts.append(f"{value} dan keyin kelganlar")
            elif key == "joined_before":
                parts.append(f"{value} gacha kelganlar")
            elif key == "users":
                parts.append(f"{len(value)} ta tanlangan")
            else:
                parts.append(str(names.get(value, value)))
        return ", ".join(parts)

    def __str__(self):
        return self.title or self.text[:50]


class BroadcastDelivery(models.Model):
    STATUS_CHOICES = [("pending", "Navbatda"), ("sending", "Yuborilmoqda"), ("sent", "Yetdi"),
                      ("blocked", "Botni bloklagan"), ("failed", "Xato")]

    broadcast = models.ForeignKey(Broadcast, on_delete=models.CASCADE, related_name="deliveries")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                             on_delete=models.SET_NULL, related_name="tg_messages")
    telegram_id = models.BigIntegerField()
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="pending", db_index=True)
    error = models.CharField(max_length=200, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["broadcast", "telegram_id"], name="uniq_broadcast_recipient")]


class Announcement(models.Model):
    """A notice shown on the site itself: a strip on top of the page or a
    pop-up window, to everyone or to a group, for a set period."""

    STYLE_CHOICES = [("banner", "Sahifa tepasida chiziq"), ("modal", "Oyna (ekran o'rtasida)")]
    TONE_CHOICES = [("info", "Ma'lumot"), ("success", "Yaxshi xabar"), ("warning", "Ogohlantirish")]
    AUDIENCE_CHOICES = [
        ("all", "Hamma (mehmonlar ham)"), ("auth", "Faqat kirganlar"), ("anon", "Faqat mehmonlar"),
        ("no_tg", "Telegram'i ulanmaganlar"), ("tg", "Telegram ulanganlar"),
    ]

    title = models.CharField("Sarlavha", max_length=120)
    text = models.TextField("Matn", blank=True)
    link_url = models.CharField("Tugma havolasi", max_length=300, blank=True,
                                help_text="https://... yoki /shajaralarim/ kabi sayt ichidagi yo'l")
    link_text = models.CharField("Tugma matni", max_length=40, blank=True)
    style = models.CharField("Ko'rinishi", max_length=10, choices=STYLE_CHOICES, default="banner")
    tone = models.CharField("Rangi", max_length=10, choices=TONE_CHOICES, default="info")
    audience = models.CharField("Kimga", max_length=10, choices=AUDIENCE_CHOICES, default="auth")
    region = models.CharField("Faqat shu viloyat", max_length=60, blank=True, choices=REGION_CHOICES)
    role = models.CharField("Faqat shu kimlik", max_length=12, blank=True, choices=USER_ROLE_CHOICES)
    starts_at = models.DateTimeField("Qachondan", null=True, blank=True)
    ends_at = models.DateTimeField("Qachongacha", null=True, blank=True)
    is_active = models.BooleanField("Yoqilgan", default=True)
    dismissible = models.BooleanField("Yopish mumkin", default=True)
    views = models.PositiveIntegerField(default=0)
    clicks = models.PositiveIntegerField(default=0)
    dismissals = models.PositiveIntegerField(default=0)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                   on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "E'lon"
        verbose_name_plural = "E'lonlar"

    @property
    def state(self):
        now = timezone.now()
        if not self.is_active:
            return "off"
        if self.starts_at and self.starts_at > now:
            return "scheduled"
        if self.ends_at and self.ends_at <= now:
            return "ended"
        return "live"

    def __str__(self):
        return self.title


class AnnouncementSeen(models.Model):
    """One signed-in person and one announcement: seen, clicked, closed."""

    announcement = models.ForeignKey(Announcement, on_delete=models.CASCADE, related_name="seen")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    seen_at = models.DateTimeField(auto_now_add=True)
    clicked_at = models.DateTimeField(null=True, blank=True)
    dismissed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["announcement", "user"], name="uniq_announcement_seen")]


class UserDay(models.Model):
    """One person's day on the site: when they first and last showed up, about
    how long they stayed, how many pages they opened and which ones. Written
    by the presence middleware at most once a minute (shajara/tracking.py)."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="days")
    date = models.DateField(db_index=True)
    first_seen = models.DateTimeField()
    last_seen = models.DateTimeField()
    seconds = models.PositiveIntegerField("Saytda (soniya, taxminan)", default=0)
    pages = models.PositiveIntegerField("Ochilgan sahifalar", default=0)
    visits = models.PositiveSmallIntegerField("Tashriflar", default=1)
    sections = models.JSONField("Bo'limlar", default=dict, blank=True)

    class Meta:
        ordering = ["-date"]
        constraints = [models.UniqueConstraint(fields=["user", "date"], name="uniq_user_day")]

    @property
    def minutes(self):
        return round(self.seconds / 60)

    def __str__(self):
        return f"{self.user_id} {self.date}"


class ConfigValue(models.Model):
    """One admin-panel setting that differs from its default (shajara/config.py)."""

    key = models.CharField(max_length=60, unique=True)
    value = models.JSONField()
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Sozlama"
        verbose_name_plural = "Sozlamalar"

    def __str__(self):
        return self.key


# ------------------------------------------------- «Yaqinlarni eslash» bot --
# shajara/yaqinlar.py: the bot now and then reminds the user of a living
# relative and gives a warm ready text for them to send themselves.

class ReminderSettings(models.Model):
    """One user's «Yaqinlarni eslash» choices. Off until they say yes."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reminder_settings")
    enabled = models.BooleanField("Yoqilgan", default=False)
    per_week = models.PositiveSmallIntegerField("Haftasiga necha marta", default=1)
    send_hour = models.PositiveSmallIntegerField("Soat (Toshkent)", default=19)
    birthdays_enabled = models.BooleanField("Tug'ilgan kunlar", default=True)
    # Reminders in a row the user pressed nothing on; three → fewer a week.
    ignored_streak = models.PositiveSmallIntegerField(default=0)
    # The last time a reminder carried the «bot works thanks to sponsors»
    # line: at most once a month.
    homiylik_noted_at = models.DateTimeField(null=True, blank=True)
    invited_at = models.DateTimeField("Bot taklif qilgan", null=True, blank=True)
    enabled_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Eslatma sozlamasi"
        verbose_name_plural = "Eslatma sozlamalari"

    def __str__(self):
        state = "yoqilgan" if self.enabled else "o'chiq"
        return f"{self.user} ({state})"


RELATIVE_STATUS_CHOICES = [
    ("", "So'ralmagan"),
    ("alive", "Eslatilsin"),
    ("deceased", "Vafot etgan"),
    ("muted", "Eslatilmasin"),
]


class RelativeContact(models.Model):
    """A relative from the user's tree the bot may remind them of. Nobody is
    reminded of before the user says so (status «alive»): the tree alone
    cannot tell a living person from one whose death was never written in."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="relative_contacts")
    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name="+")
    relation = models.CharField("Qarindoshligi", max_length=20)
    status = models.CharField(max_length=10, choices=RELATIVE_STATUS_CHOICES, default="", blank=True)
    last_sent_at = models.DateTimeField("Oxirgi «yubordim»", null=True, blank=True)
    last_reminded_at = models.DateTimeField("Oxirgi eslatma", null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("user", "person")
        verbose_name = "Eslatiladigan qarindosh"
        verbose_name_plural = "Eslatiladigan qarindoshlar"

    def __str__(self):
        return f"{self.user} → {self.person} ({self.relation})"


class ReminderLog(models.Model):
    """One message the bot sent about a relative, and what the user pressed."""

    KIND_CHOICES = [
        ("ask", "So'rov: eslatib turaymi?"),
        ("checkin", "Eslash"),
        ("birthday_eve", "Ertaga tug'ilgan kun"),
        ("birthday", "Tug'ilgan kun"),
    ]
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    contact = models.ForeignKey(RelativeContact, on_delete=models.CASCADE, related_name="logs")
    kind = models.CharField(max_length=12, choices=KIND_CHOICES)
    text_index = models.SmallIntegerField(null=True, blank=True)
    message_id = models.BigIntegerField(null=True, blank=True)
    action = models.CharField(max_length=10, blank=True)   # sent / later / muted / alive / deceased / another
    sent_at = models.DateTimeField(default=timezone.now, db_index=True)
    acted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-sent_at"]
        verbose_name = "Eslatma"
        verbose_name_plural = "Eslatmalar"


# ------------------------------------------------------------- Homiylik --
# shajara/homiylik.py: the monthly server cost covered openly by sponsors.

DONATION_STATUS_CHOICES = [
    ("pending", "To'lanmagan"),        # form filled, nothing paid yet
    ("claimed", "Tekshirilmoqda"),     # the donor says they paid; admin checks
    ("paid", "To'langan"),
    ("rejected", "Rad etilgan"),       # no money arrived
    ("refunded", "Qaytarilgan"),
]


class Donation(models.Model):
    """One donation. Only «paid» ones count anywhere on the site; a fake
    payment or a made-up name is never added."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                             related_name="donations")
    amount = models.PositiveIntegerField("Summa (so'm)")
    display_name = models.CharField("Ism", max_length=100, blank=True)
    region = models.CharField("Viloyat", max_length=60, blank=True, choices=REGION_CHOICES)
    family_name = models.CharField("Oila", max_length=100, blank=True, help_text="Masalan: Toshmatovlar oilasi")
    # The donor's own family tree they gave on behalf of: the family's total in
    # «Oilalar bellashuvi» follows the tree even if its name changes.
    tree = models.ForeignKey("Tree", null=True, blank=True, on_delete=models.SET_NULL, related_name="donations",
                             verbose_name="Qaysi oila nomidan")
    is_anonymous = models.BooleanField("Ismim ko'rsatilmasin", default=False)
    status = models.CharField(max_length=10, choices=DONATION_STATUS_CHOICES, default="pending", db_index=True)
    provider = models.CharField(max_length=20, default="karta")   # karta (manual) / click / admin
    provider_txn_id = models.CharField(max_length=100, null=True, blank=True, unique=True)
    note = models.CharField("Izoh (admin uchun)", max_length=300, blank=True)
    # The transfer screenshot the donor attaches with «To'ladim». Under
    # people/, which nginx never serves: staff open it through the panel.
    receipt = models.FileField("Chek", upload_to="people/cheklar/%Y/%m/", blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    claimed_at = models.DateTimeField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True, db_index=True)
    confirmed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+")
    # Telegram username or channel the donor asked to show next to their
    # name (without @), so people who see it can follow them.
    promo = models.CharField("Telegram (reklama uchun)", max_length=40, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Donat"
        verbose_name_plural = "Donatlar"

    def __str__(self):
        return f"{self.public_name} — {self.amount} so'm ({self.get_status_display()})"

    def save(self, *args, **kwargs):
        if not self.provider_txn_id:
            self.provider_txn_id = None    # unique: many empty ones must be NULL, not ""
        super().save(*args, **kwargs)

    @property
    def public_name(self):
        """How the donor appears on the site."""
        if self.is_anonymous:
            return "Bir homiy"
        return self.display_name or (self.user.first_name if self.user else "") or "Bir homiy"

    @property
    def region_short(self):
        return (self.region or "").replace(" viloyati", "").replace(" Respublikasi", "")

    @property
    def promo_url(self):
        return f"https://t.me/{self.promo}" if self.promo and not self.is_anonymous else ""


class Sponsor(models.Model):
    """Everyone who has given: their total and, for the first fifty, the
    founder number they keep for ever (it survives even the account being
    deleted: user becomes NULL, the name stays)."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="sponsor")
    name = models.CharField(max_length=100, blank=True)
    founder_number = models.PositiveSmallIntegerField("Asoschi homiy raqami", null=True, blank=True, unique=True)
    first_donation_at = models.DateTimeField()
    total_amount = models.PositiveIntegerField(default=0)
    is_anonymous = models.BooleanField(default=False)
    promo = models.CharField("Telegram (reklama uchun)", max_length=40, blank=True)

    class Meta:
        ordering = ["founder_number", "first_donation_at"]
        verbose_name = "Homiy"
        verbose_name_plural = "Homiylar"

    def __str__(self):
        return f"{self.public_name}{f' (Asoschi #{self.founder_number})' if self.founder_number else ''}"

    @property
    def public_name(self):
        return "Bir homiy" if self.is_anonymous else (self.name or "Bir homiy")

    @property
    def promo_url(self):
        return f"https://t.me/{self.promo}" if self.promo and not self.is_anonymous else ""

    @property
    def badge(self):
        return f"Asoschi homiy #{self.founder_number}" if self.founder_number else "Homiy"


class CashEntry(models.Model):
    """Money in or out of the sponsorship card that is not a donation:
    the server bill, a bank fee, the owner topping it up. Balance =
    paid donations + «kirim» − «chiqim» (admin panel → Homiylik)."""

    KIND_CHOICES = [("out", "Chiqim (xarajat)"), ("in", "Kirim (donatdan tashqari)")]
    kind = models.CharField("Turi", max_length=3, choices=KIND_CHOICES, default="out")
    amount = models.PositiveIntegerField("Summa (so'm)")
    title = models.CharField("Nima uchun", max_length=150)
    happened_on = models.DateField("Sana", default=timezone.localdate)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-happened_on", "-pk"]
        verbose_name = "Kassa yozuvi"
        verbose_name_plural = "Kassa"

    def __str__(self):
        sign = "−" if self.kind == "out" else "+"
        return f"{sign}{self.amount} — {self.title}"


class AppInstall(models.Model):
    """One phone or computer that has e-Shajara installed as an app. The page
    tells us when the browser installs it, and every time it is opened from
    the home screen (iPhone never reports the install itself, so its first
    opening counts as one). `device` is a random id the browser keeps."""

    PLATFORM_CHOICES = [("android", "Android"), ("ios", "iPhone / iPad"), ("desktop", "Kompyuter"), ("other", "Boshqa")]
    device = models.CharField(max_length=40, unique=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                             related_name="app_installs")
    platform = models.CharField("Platforma", max_length=10, choices=PLATFORM_CHOICES, default="other")
    user_agent = models.CharField(max_length=300, blank=True)
    installed_at = models.DateTimeField("O'rnatilgan", auto_now_add=True)
    last_opened_at = models.DateTimeField("Oxirgi ochilgan", null=True, blank=True)
    open_count = models.PositiveIntegerField("Necha marta ochilgan", default=0)

    class Meta:
        ordering = ["-installed_at"]
        verbose_name = "Ilova o'rnatilishi"
        verbose_name_plural = "Ilova o'rnatilishlari"

    def __str__(self):
        return f"{self.get_platform_display()} — {self.user or 'mehmon'}"


# ------------------------------------------------------ Sinfdoshlar albomi --

SURNAME_ENDINGS = ("ov", "ova", "ev", "eva", "iy", "zoda")


def album_key():
    return secrets.token_urlsafe(9)


def album_picture_to(instance, filename):
    """Random names under albums/, which nginx refuses: pictures go out only
    through album_views.picture_view, which checks the visitor's membership."""
    return f"albums/{secrets.token_hex(16)}.jpg"


class Album(models.Model):
    """A class of graduates keeping their school years together: teachers,
    everyone's «then and now» pictures and the memories they share."""

    key = models.CharField(max_length=20, unique=True, default=album_key, editable=False)
    school = models.CharField("Maktab", max_length=150)
    city = models.CharField("Shahar / tuman", max_length=100, blank=True)
    class_name = models.CharField("Sinf", max_length=20)
    grad_year = models.PositiveSmallIntegerField("Bitirgan yili")
    cover = models.ImageField("Sinf surati", upload_to=album_picture_to, blank=True)
    # One link for the whole class («Ro'yxatda yo'qman» — joins as a new card).
    join_token = models.CharField(max_length=40, unique=True, default=make_invite_token, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="albums")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Sinfdoshlar albomi"
        verbose_name_plural = "Sinfdoshlar albomlari"

    def __str__(self):
        return self.title

    @property
    def title(self):
        return f"{self.school} · {self.class_name}"

    @property
    def subtitle(self):
        return f"{self.grad_year}-yil bitiruvchilari"

    @property
    def years_since(self):
        return max(0, timezone.localdate().year - self.grad_year)


class AlbumMember(models.Model):
    """One card on the album: a classmate or a teacher. Made by whoever added
    the name; it becomes someone's own once they join through its invite."""

    album = models.ForeignKey(Album, on_delete=models.CASCADE, related_name="cards")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                             related_name="album_cards")
    name = models.CharField("Ism-familiya", max_length=120)
    is_teacher = models.BooleanField("Ustoz", default=False)
    subject = models.CharField("Fani", max_length=80, blank=True, help_text="Masalan: Sinf rahbari, Matematika")
    about = models.CharField("Hozir", max_length=160, blank=True, help_text="Masalan: Toshkentda, shifokor")
    # «Qayerda yashaymiz» — the album's map of where the class lives now.
    region = models.CharField("Yashash joyi", max_length=60, blank=True, choices=REGION_CHOICES)
    place = models.CharField("Shahar / davlat", max_length=80, blank=True, help_text="Masalan: Seul, Koreya")
    then_photo = models.ImageField("O'shanda", upload_to=album_picture_to, blank=True)
    now_photo = models.ImageField("Hozir", upload_to=album_picture_to, blank=True)
    invite_token = models.CharField(max_length=40, unique=True, default=make_invite_token, editable=False)
    added_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    joined_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "Albom kartochkasi"
        verbose_name_plural = "Albom kartochkalari"

    def __str__(self):
        return f"{self.name} ({self.album})"

    @property
    def first_name(self):
        """What to call them by. Class lists are written surname first
        («Karimova Dilnoza»), but people also type «Dilnoza Karimova»: skip
        a leading word that looks like a surname."""
        words = self.name.split()
        if not words:
            return self.name
        if len(words) > 1 and words[0].lower().rstrip(".").endswith(SURNAME_ENDINGS):
            return words[1]
        return words[0]


class AlbumMemory(models.Model):
    """«Esimda»: a moment from school one classmate remembers, with a picture
    and the classmates who were there."""

    album = models.ForeignKey(Album, on_delete=models.CASCADE, related_name="memories")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    title = models.CharField("Sarlavha", max_length=120, blank=True)
    when = models.CharField("Qachon", max_length=60, blank=True)
    text = models.TextField("Xotira", blank=True)      # a picture alone is a memory too (quick add)
    photo = models.ImageField("Surat", upload_to=album_picture_to, blank=True)
    tagged = models.ManyToManyField(AlbumMember, blank=True, related_name="memories_in")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Sinf xotirasi"
        verbose_name_plural = "Sinf xotiralari"

    def __str__(self):
        return self.title or self.text[:40] or "Surat"

    @property
    def caption(self):
        return self.title or (self.text[:80] + ("…" if len(self.text) > 80 else "")) or self.when


class MemoryRemember(models.Model):
    """«Esimda!» — one classmate saying they remember it too."""

    memory = models.ForeignKey(AlbumMemory, on_delete=models.CASCADE, related_name="remembers")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("memory", "user")


class TeacherThanks(models.Model):
    """«Ustozimga rahmat»: a word of thanks left on a teacher's card."""

    teacher = models.ForeignKey(AlbumMember, on_delete=models.CASCADE, related_name="thanks")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    text = models.CharField("Rahmat so'zi", max_length=500)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Ustozga rahmat"
        verbose_name_plural = "Ustozlarga rahmatlar"


class FaceTag(models.Model):
    """Where someone is on the class picture: a point, as a share of its width
    and height, so it holds at any size. One point per card."""

    card = models.OneToOneField(AlbumMember, on_delete=models.CASCADE, related_name="face_tag")
    x = models.FloatField()
    y = models.FloatField()
    added_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Sinf suratidagi belgi"
        verbose_name_plural = "Sinf suratidagi belgilar"


class Reunion(models.Model):
    """«Uchrashuv»: the class picks a day together. Someone offers a few
    dates, everyone answers each one; whoever made it (or the album's maker)
    settles on one, and the album counts the days down to it."""

    album = models.ForeignKey(Album, on_delete=models.CASCADE, related_name="reunions")
    title = models.CharField("Nomi", max_length=120, default="Sinf uchrashuvi")
    place = models.CharField("Joyi", max_length=160, blank=True)
    note = models.CharField("Izoh", max_length=500, blank=True)
    chosen = models.ForeignKey("ReunionOption", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Sinf uchrashuvi"
        verbose_name_plural = "Sinf uchrashuvlari"

    def __str__(self):
        return f"{self.title} ({self.album})"


class ReunionOption(models.Model):
    reunion = models.ForeignKey(Reunion, on_delete=models.CASCADE, related_name="options")
    when = models.DateTimeField("Sana va vaqt")

    class Meta:
        ordering = ["when"]


REUNION_ANSWERS = [("ha", "Boraman"), ("balki", "Balki"), ("yoq", "Bora olmayman")]


class ReunionVote(models.Model):
    option = models.ForeignKey(ReunionOption, on_delete=models.CASCADE, related_name="votes")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    answer = models.CharField(max_length=8, choices=REUNION_ANSWERS)

    class Meta:
        unique_together = [("option", "user")]


# ------------------------------------------------------- Avlodlar tarixi --
# shajara/avlod.py: a family's history chapter, put together from the tree
# and from checked history blocks. No AI, no made-up facts.

TARIX_KIND_CHOICES = [
    ("voqea", "Tarixiy voqea"),
    ("hudud", "Hudud (ona yurt)"),
    ("dunyo", "Dunyoda"),
    ("kundalik", "Kundalik hayot"),
]

TARIX_REGION_CHOICES = [
    ("uz", "Butun O'zbekiston"),
    ("samarqand", "Samarqand"),
    ("fargona_vodiysi", "Farg'ona vodiysi"),
    ("toshkent", "Toshkent"),
    ("buxoro", "Buxoro"),
    ("xorazm", "Xorazm"),
    ("qashqadaryo", "Qashqadaryo"),
    ("surxondaryo", "Surxondaryo"),
    ("jizzax_sirdaryo", "Jizzax va Sirdaryo"),
    ("navoiy", "Navoiy"),
    ("qoraqalpogiston", "Qoraqalpog'iston"),
]


class TarixBlok(models.Model):
    """One checked piece of history: an event with a sentence for every age
    («{ism} 16 yoshda edi…»), or a region's story. The text is the same for
    every family; only the slots are filled from the tree."""

    key = models.SlugField("Kalit", max_length=60, unique=True)
    kind = models.CharField("Turi", max_length=10, choices=TARIX_KIND_CHOICES, default="voqea", db_index=True)
    title = models.CharField("Sarlavha", max_length=150)
    year_from = models.IntegerField("Boshlangan yil", null=True, blank=True)
    year_to = models.IntegerField("Tugagan yil", null=True, blank=True)
    region = models.CharField("Hudud", max_length=20, choices=TARIX_REGION_CHOICES, default="uz")
    weight = models.PositiveSmallIntegerField("Muhimligi", default=2, choices=[(3, "Juda muhim"), (2, "Oddiy"),
                                                                              (1, "Joy bo'lsa")],
                                              help_text="Bobda joy kam bo'lsa, avval muhimlari olinadi.")
    text = models.TextField("Asosiy matn", help_text="Faktning o'zi, hamma oila uchun bir xil.")
    # {age_key: [sentence, ...]} for events; {place_level: [...]} for regions
    variants = models.JSONField("Variantlar", default=dict, blank=True)
    sources = models.TextField("Manbalar", blank=True, help_text="Har qatorda bitta manba.")
    verified_by = models.CharField("Kim tekshirgan", max_length=100, blank=True)
    verified_at = models.DateTimeField("Tekshirilgan sana", null=True, blank=True)
    is_active = models.BooleanField("Ishlatilsin", default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["kind", "year_from", "key"]
        verbose_name = "Tarixiy blok"
        verbose_name_plural = "Tarixiy bloklar"

    def __str__(self):
        return self.title

    @property
    def is_verified(self):
        return bool(self.verified_by.strip()) and len(self.source_list) >= 2

    @property
    def source_list(self):
        return [line.strip() for line in self.sources.splitlines() if line.strip()]

    @property
    def years_label(self):
        if self.year_from and self.year_to and self.year_to != self.year_from:
            return f"{self.year_from}–{self.year_to}"
        return str(self.year_from or "")


AVLOD_STATUS_CHOICES = [
    ("free", "Bepul ko'rinish"),
    ("pending", "To'lanmagan"),
    ("claimed", "Tekshirilmoqda"),
    ("paid", "To'langan"),
    ("rejected", "Rad etilgan"),
]


def tarix_rasm_to(instance, filename):
    ext = (filename.rsplit(".", 1)[-1] if "." in filename else "jpg").lower()[:5]
    return f"tarix-rasm/{secrets.token_hex(8)}.{ext}"


TARIX_RASM_ROLES = [
    ("fon", "Bob muqovasi (katta fon)"),
    ("bob", "Bob ichidagi rasm"),
]
TARIX_RASM_LICENSES = [
    ("pd", "Jamoat mulki (public domain)"),
    ("cc", "Creative Commons (muallif ko'rsatiladi)"),
    ("ruxsat", "Egasidan ruxsat olingan"),
    ("oz", "O'zimizniki"),
]


class TarixRasm(models.Model):
    """An old picture for «Avlodlar tarixi»: a cotton field in the 1960s, the
    Registan in 1910. Tied to a history block (shown next to that event), or
    to a region and years (a chapter whose generation was young then gets it
    as its full-page opener in the book and its header on the site)."""

    image = models.ImageField("Rasm", upload_to=tarix_rasm_to)
    title = models.CharField("Izoh (rasm ostida)", max_length=200)
    source = models.CharField("Manba / muallif", max_length=300, blank=True,
                              help_text="Masalan: Prokudin-Gorskiy, 1911. Library of Congress.")
    source_url = models.URLField("Manba havolasi", blank=True)
    license = models.CharField("Huquqi", max_length=10, choices=TARIX_RASM_LICENSES, default="pd")
    role = models.CharField("Qayerda", max_length=5, choices=TARIX_RASM_ROLES, default="fon")
    block = models.ForeignKey(TarixBlok, null=True, blank=True, on_delete=models.SET_NULL, related_name="rasmlar",
                              verbose_name="Voqea (blok)",
                              help_text="Tanlansa, rasm shu voqea yonida chiqadi.")
    region = models.CharField("Hudud", max_length=20, choices=TARIX_REGION_CHOICES, default="uz")
    year_from = models.PositiveSmallIntegerField("Yildan", null=True, blank=True)
    year_to = models.PositiveSmallIntegerField("Yilgacha", null=True, blank=True)
    weight = models.PositiveSmallIntegerField("Ustunligi", default=2, choices=[(3, "Birinchi navbatda"),
                                                                              (2, "Oddiy"), (1, "Zaxira")])
    is_active = models.BooleanField("Faol", default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["year_from", "-weight", "id"]
        verbose_name = "Tarixiy rasm"
        verbose_name_plural = "Tarixiy rasmlar"

    def __str__(self):
        return self.title

    @property
    def years_label(self):
        if self.year_from and self.year_to and self.year_to != self.year_from:
            return f"{self.year_from}–{self.year_to}"
        return str(self.year_from or self.year_to or "")


def avlod_receipt_to(instance, filename):
    ext = (filename.rsplit(".", 1)[-1] if "." in filename else "jpg").lower()[:5]
    return f"people/cheklar/avlod/{timezone.now():%Y/%m}/{secrets.token_hex(8)}.{ext}"


class AvlodTarixi(models.Model):
    """One tree's «Avlodlar tarixi»: the questionnaire, the payment and the
    chapter as it was built (so it reads the same every time it is opened)."""

    tree = models.OneToOneField(Tree, on_delete=models.CASCADE, related_name="avlod_tarixi")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+",
                             verbose_name="Kim ochgan / to'lagan")
    answers = models.JSONField("Savolnoma", default=dict, blank=True)
    status = models.CharField(max_length=10, choices=AVLOD_STATUS_CHOICES, default="free", db_index=True)
    amount = models.PositiveIntegerField("Narx (so'm)", default=0)
    receipt = models.FileField("Chek", upload_to=avlod_receipt_to, blank=True)
    claimed_at = models.DateTimeField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True, db_index=True)
    confirmed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+")
    note = models.CharField("Izoh (admin uchun)", max_length=300, blank=True)
    content = models.JSONField("Yaratilgan bob", default=dict, blank=True)
    # the family's own corrections: block id -> new text ({"title", "text"} for
    # a fact box), or None for a block they removed; kept across rebuilds
    edits = models.JSONField("Oila tuzatishlari", default=dict, blank=True)
    generated_at = models.DateTimeField(null=True, blank=True)
    free_rebuilds = models.PositiveSmallIntegerField("Bepul qayta yaratish", default=1)
    preview_opened_at = models.DateTimeField("Bepul qismni ochgan", null=True, blank=True)
    pay_clicked_at = models.DateTimeField("To'lov tugmasini bosgan", null=True, blank=True)
    card_seen_at = models.DateTimeField("Karta raqamini ko'rgan", null=True, blank=True)
    cancelled_at = models.DateTimeField("To'lovni bekor qilgan", null=True, blank=True)
    pdf_at = models.DateTimeField("Tarix kitobini birinchi yasagan", null=True, blank=True)
    pdf_count = models.PositiveIntegerField("Tarix kitobi necha marta yasalgan", default=0)
    tg_came_at = models.DateTimeField("Telegram xabaridan kelgan", null=True, blank=True)
    # opened with one use of a package instead of its own payment
    paket = models.ForeignKey("AvlodPaket", null=True, blank=True, on_delete=models.SET_NULL, related_name="uses",
                              verbose_name="Paket")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Avlodlar tarixi"
        verbose_name_plural = "Avlodlar tarixi"

    def __str__(self):
        return f"{self.tree} — {self.get_status_display()}"

    @property
    def is_paid(self):
        return self.status == "paid"


def avlod_paket_receipt_to(instance, filename):
    return avlod_receipt_to(instance, filename)


class AvlodPaket(models.Model):
    """A package of «Avlodlar tarixi» uses (2, 3 or 5): paid once by card and
    receipt, confirmed by staff, then each use opens the chapter of one tree
    the buyer belongs to. Updating a chapter is free and uses nothing."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="avlod_paketlar")
    size = models.PositiveSmallIntegerField("Nechta foydalanish")
    amount = models.PositiveIntegerField("Narx (so'm)", default=0)
    status = models.CharField(max_length=10, choices=AVLOD_STATUS_CHOICES, default="pending", db_index=True)
    receipt = models.FileField("Chek", upload_to=avlod_paket_receipt_to, blank=True)
    # the tree the package was bought from: it is opened as soon as staff confirm
    tree = models.ForeignKey(Tree, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    claimed_at = models.DateTimeField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True, db_index=True)
    confirmed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+")
    note = models.CharField("Izoh (admin uchun)", max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Avlodlar tarixi paketi"
        verbose_name_plural = "Avlodlar tarixi paketlari"

    def __str__(self):
        return f"{self.size} talik paket — {self.user}"

    @property
    def used(self):
        return self.uses.count()

    @property
    def left(self):
        return max(0, self.size - self.used) if self.status == "paid" else 0


class AvlodAiLog(models.Model):
    """One call to the AI for a chapter: tokens and what it cost, so the
    admin panel can show the AI's share of the income."""

    rec = models.ForeignKey(AvlodTarixi, null=True, blank=True, on_delete=models.SET_NULL, related_name="ai_logs")
    model = models.CharField(max_length=80)
    prompt_tokens = models.PositiveIntegerField(default=0)
    completion_tokens = models.PositiveIntegerField(default=0)
    cost_usd = models.DecimalField(max_digits=10, decimal_places=6, default=0)
    ok = models.BooleanField(default=True)
    error = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "AI so'rovi"
        verbose_name_plural = "AI so'rovlari"
