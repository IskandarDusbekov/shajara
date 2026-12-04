"""What makes e-Shajara installable as a phone app: the web manifest and a
service worker, both served from the site root so the app covers every page.

The service worker keeps nothing: family pages are private (see
views.private_response), so it never caches a page. It is there because
browsers want one before they offer to install, and to show a friendly
«no internet» page instead of the browser's own error."""
import json

from django.http import HttpResponse
from django.templatetags.static import static
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import cache_control
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

THEME = "#1a7a46"


@cache_control(public=True, max_age=3600)
def manifest_view(request):
    data = {
        "name": "e-Shajara — oila shajarasi",
        "short_name": "e-Shajara",
        "description": "Oila shajarangizni qarindoshlar bilan birga tuzing va saqlang.",
        "lang": "uz",
        "id": "/",
        "start_url": reverse("my_trees"),
        "scope": "/",
        "display": "standalone",
        "orientation": "any",
        "background_color": "#f4faf6",
        "theme_color": THEME,
        "icons": [
            {"src": static("img/icon-192.png"), "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": static("img/icon-512.png"), "sizes": "512x512", "type": "image/png", "purpose": "any"},
        ],
        "shortcuts": [
            {"name": "Shajaralarim", "url": reverse("my_trees")},
            {"name": "Qarindosh qo'shish", "url": reverse("quick_add")},
        ],
    }
    return HttpResponse(json.dumps(data, ensure_ascii=False), content_type="application/manifest+json; charset=utf-8")


OFFLINE_PAGE = """<!DOCTYPE html><html lang="uz"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Internet yo'q — e-Shajara</title>
<style>body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;font-family:system-ui,sans-serif;
background:#f4faf6;color:#1f3a2b;text-align:center;padding:24px;box-sizing:border-box}
h1{font-size:20px;margin:16px 0 8px}p{color:#5f7f6d;margin:0 0 20px;line-height:1.5}
button{font:700 15px system-ui,sans-serif;background:#1a7a46;color:#fff;border:0;border-radius:12px;padding:12px 22px}</style>
</head><body><div><div style="font-size:44px">🌿</div><h1>Internet yo'q</h1>
<p>Shajarangiz xavfsiz saqlangan. Internet qaytgach, davom etasiz.</p>
<button onclick="location.reload()">Qayta urinish</button></div></body></html>"""

SERVICE_WORKER = """/* e-Shajara service worker: caches nothing (family pages are private). */
const OFFLINE = %s;
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", (e) => {
  if (e.request.mode !== "navigate") return;
  e.respondWith(fetch(e.request).catch(() =>
    new Response(OFFLINE, {headers: {"Content-Type": "text/html; charset=utf-8"}})));
});
""" % json.dumps(OFFLINE_PAGE)


PLATFORMS = {"android", "ios", "desktop", "other"}


# Only counters, and anyone could post them directly anyway: no CSRF token is
# needed, so the landing page (no form, no token) can report too.
@csrf_exempt
@require_POST
def app_event_view(request):
    """install.js reports «install» (the browser installed the app) and «open»
    (the app was opened from the home screen, once per launch). One row per
    device; the admin panel counts them (Boshqaruv → Ilova)."""
    from .models import AppInstall

    event = request.POST.get("event")
    device = (request.POST.get("device") or "").strip()
    if event not in ("install", "open") or not device.isalnum() or not 8 <= len(device) <= 40:
        return HttpResponse(status=400)
    platform = request.POST.get("platform")
    row, _ = AppInstall.objects.get_or_create(device=device, defaults={
        "platform": platform if platform in PLATFORMS else "other",
        "user_agent": request.META.get("HTTP_USER_AGENT", "")[:300],
    })
    fields = []
    if request.user.is_authenticated and row.user_id != request.user.id:
        row.user = request.user
        fields.append("user")
    if event == "open":
        row.open_count += 1
        row.last_opened_at = timezone.now()
        fields += ["open_count", "last_opened_at"]
    if fields:
        row.save(update_fields=fields)
    return HttpResponse(status=204)


def service_worker_view(request):
    response = HttpResponse(SERVICE_WORKER, content_type="text/javascript; charset=utf-8")
    response["Cache-Control"] = "no-cache"
    return response
