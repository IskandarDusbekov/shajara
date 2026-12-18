from django.urls import path

from . import admin_avlod as av
from . import admin_config as cf
from . import admin_content as ct
from . import admin_homiylik as hm
from . import admin_messaging as m
from . import admin_stats as st
from . import admin_trees as tr
from . import admin_views as v

app_name = "boshqaruv"

urlpatterns = [
    path("", v.dashboard, name="dashboard"),
    path("statistika/", st.stats, name="stats"),
    path("foydalanuvchilar/", v.user_list, name="users"),
    path("foydalanuvchilar/<int:pk>/", v.user_detail, name="user_detail"),
    path("foydalanuvchilar/<int:pk>/xabar/", m.user_message, name="user_message"),
    path("xabarlar/", m.broadcast_list, name="broadcasts"),
    path("xabarlar/yangi/", m.broadcast_new, name="broadcast_new"),
    path("xabarlar/<int:pk>/", m.broadcast_detail, name="broadcast_detail"),
    path("eslatmalar/", m.reminders, name="reminders"),
    path("elonlar/", m.announcement_list, name="announcements"),
    path("homiylik/", hm.donation_list, name="donations"),
    path("homiylik/<int:pk>/", hm.donation_action, name="donation_action"),
    path("homiylik/<int:pk>/tahrirlash/", hm.donation_edit, name="donation_edit"),
    path("homiylik/<int:pk>/chek/", hm.donation_receipt, name="donation_receipt"),
    path("homiylik/kassa/", hm.cash, name="donation_cash"),
    path("avlod/", av.orders, name="avlod"),
    path("avlod/<int:pk>/", av.order_action, name="avlod_action"),
    path("avlod/<int:pk>/chek/", av.receipt, name="avlod_receipt"),
    path("avlod/paket/<int:pk>/", av.paket_action, name="avlod_paket_action"),
    path("avlod/paket/<int:pk>/chek/", av.paket_receipt, name="avlod_paket_receipt"),
    path("avlod/bloklar/", av.blocks, name="avlod_blocks"),
    path("avlod/bloklar/yangi/", av.block_edit, name="avlod_block_new"),
    path("avlod/bloklar/<int:pk>/", av.block_edit, name="avlod_block"),
    path("avlod/bloklar/qayta-yozish/", av.rebuild_all, name="avlod_rebuild_all"),
    path("elonlar/yangi/", m.announcement_edit, name="announcement_new"),
    path("elonlar/<int:pk>/", m.announcement_edit, name="announcement_edit"),
    path("telegram/", v.telegram_users, name="telegram_users"),
    path("ilova/", v.app_installs, name="app_installs"),
    path("albomlar/", v.album_list, name="albums"),
    path("albomlar/<int:pk>/", v.album_detail, name="album_detail"),
    path("telegram/rasmlar/", v.telegram_photos_refresh, name="telegram_photos_refresh"),
    path("telegram/<int:pk>/rasm.jpg", v.telegram_photo, name="telegram_photo"),
    path("shajaralar/", tr.tree_list, name="trees"),
    path("shajaralar/<int:pk>/", tr.tree_detail, name="tree_detail"),
    path("shajaralar/<int:pk>/zaxira.json", tr.tree_backup, name="tree_backup"),
    path("shajaralar/zaxiralar/<str:name>", tr.backup_file, name="tree_backup_file"),
    path("moslik/", v.match_list, name="matches"),
    path("moslik/ishga-tushirish/", v.match_run, name="match_run"),
    path("moslik/<int:pk>/", v.match_detail, name="match_detail"),
    path("birlashtirishlar/", v.merge_list, name="merges"),
    path("birlashtirishlar/<int:pk>/", v.merge_detail, name="merge_detail"),
    path("birlashtirishlar/<int:pk>/snapshot.json", v.merge_snapshot, name="merge_snapshot"),
    path("faollik/", v.activity_list, name="activity"),
    path("xarita/", v.region_map, name="map"),
    path("xarita/jonli.json", v.region_map_live, name="map_live"),
    path("seo/", v.seo_pages, name="seo"),
    path("seo/sozlamalar/", v.seo_settings, name="seo_settings"),
    path("seo/fayllar/", v.seo_files, name="seo_files"),
    path("hikoyalar/", ct.story_list, name="stories"),
    path("hikoyalar/<int:pk>/ochirish/", ct.story_delete, name="story_delete"),
    path("suratlar/", ct.photo_list, name="photos"),
    path("suratlar/<int:pk>.jpg", ct.photo_file, name="photo_file"),
    path("suratlar/<int:pk>/ochirish/", ct.photo_delete, name="photo_delete"),
    path("suratlar/<int:pk>/tiklash/", ct.photo_restore, name="photo_restore"),
    path("suratlar/profil/<int:pk>.jpg", ct.profile_photo_file, name="profile_photo_file"),
    path("suratlar/profil/<int:pk>/ochirish/", ct.profile_photo_delete, name="profile_photo_delete"),
    path("sozlamalar/", cf.settings_page, name="config"),
    path("tizim/", v.system_health, name="system"),
    path("tizim/telegram/", v.system_telegram, name="system_telegram"),
    path("umumiy-shajara/", v.unified_overview, name="unified"),
    path("umumiy-shajara/<int:key>/", v.unified_board, name="unified_board"),
    path("umumiy-shajara/shaxs/<int:pid>/", v.unified_person, name="unified_person"),
]
