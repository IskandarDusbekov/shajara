"""The family news on the start page: what relatives did in the trees the
user builds or was let into, newest first, with runs of the same action
folded into one line («Aziz 3 kishi qo'shdi»)."""

from django.utils import timezone

from .models import ActivityLog

FEED_ACTIONS = {
    "person_add": "kishi qo'shdi",
    "person_edit": "ma'lumotlarni to'ldirdi",
    "story_add": "hikoya yozdi",
    "photo_add": "surat qo'shdi",
    "comment_add": "izoh qoldirdi",
    "member_join": "shajaraga qo'shildi",
    "tree_create": "shajara yaratdi",
}

ICONS = {
    "person_add": "plus", "person_edit": "edit", "story_add": "book", "photo_add": "star",
    "comment_add": "info", "member_join": "users", "tree_create": "leaf",
}


def family_feed(user, tree_ids, limit=12):
    """A list of dicts ready for the template; empty when nothing happened."""
    if not tree_ids:
        return []
    rows = (
        ActivityLog.objects.filter(tree_id__in=tree_ids, action__in=FEED_ACTIONS)
        .select_related("user", "tree", "person")
        .order_by("-created_at")[:limit * 6]
    )
    items = []
    for row in rows:
        if row.tree is None:
            continue
        day = timezone.localtime(row.created_at).date()
        last = items[-1] if items else None
        if (last and last["action"] == row.action and last["user_id"] == row.user_id
                and last["tree"].id == row.tree_id and last["day"] == day):
            last["count"] += 1
            if row.person and row.person.first_name not in last["names"]:
                last["names"].append(row.person.first_name)
            continue
        if len(items) >= limit:
            break
        who = "Siz" if row.user_id == user.id else (
            (row.user.get_full_name() or row.user.username) if row.user else "Kimdir")
        items.append({
            "action": row.action, "user_id": row.user_id, "tree": row.tree, "day": day,
            "who": who, "initial": who[:1].upper(), "at": row.created_at,
            "icon": ICONS[row.action], "count": 1,
            "names": [row.person.first_name] if row.person else [],
        })
    for item in items:
        verb = FEED_ACTIONS[item["action"]]
        if item["action"] == "person_add":
            verb = f"{item['count']} kishi qo'shdi" if item["count"] > 1 else "yangi kishi qo'shdi"
        elif item["count"] > 1 and item["action"] in ("story_add", "photo_add", "comment_add"):
            verb = f"{item['count']} ta {verb.split()[0]} {' '.join(verb.split()[1:])}"
        item["verb"] = verb
        item["names"].reverse()                     # in the order they were added
        names = item["names"][:4]
        extra = len(item["names"]) - len(names)
        item["names_text"] = ", ".join(names) + (f" va yana {extra} kishi" if extra > 0 else "")
    return items
