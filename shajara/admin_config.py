"""Admin panel → Sozlamalar: the values declared in shajara/config.py."""
from django.contrib import messages
from django.shortcuts import redirect, render

from . import config, telegram_bot
from .activity import log_activity
from .admin_views import staff_required


@staff_required
def settings_page(request):
    current = config.values()
    errors, submitted = {}, {}
    if request.method == "POST":
        reset = request.POST.get("reset")
        if reset in config.BY_KEY:
            config.save({reset: config.BY_KEY[reset].default})
            log_activity(request, "admin_config", detail=f"{reset}: standart qiymatga qaytarildi")
            messages.success(request, f"«{config.BY_KEY[reset].label}» standart qiymatga qaytarildi.")
            return redirect(f"{request.path}#{config.BY_KEY[reset].section}")
        section = request.POST.get("section")
        changes = {}
        for spec in config.SPECS:
            if spec.section != section:
                continue
            raw = request.POST.get(spec.key, "") if spec.kind != "bool" else (spec.key in request.POST)
            submitted[spec.key] = raw
            try:
                value = config.coerce(spec, raw)
            except (ValueError, TypeError) as exc:
                errors[spec.key] = str(exc) if str(exc) and not str(exc).startswith("invalid") else "Noto'g'ri qiymat."
                continue
            if value != current[spec.key]:
                changes[spec.key] = value
        if not errors:
            if changes:
                config.save(changes)
                log_activity(request, "admin_config",
                             detail=", ".join(f"{k}={v}" for k, v in changes.items())[:300])
                messages.success(request, "Saqlandi. Hamma sahifalarda 30 soniya ichida kuchga kiradi.")
            else:
                messages.success(request, "O'zgarish yo'q.")
            return redirect(f"{request.path}#{section}")
        messages.error(request, "Ba'zi qiymatlar noto'g'ri — quyida qizil bilan ko'rsatilgan.")

    stored = config.stored_keys()
    sections = []
    for key, title in config.SECTIONS:
        items = []
        for spec in config.SPECS:
            if spec.section != key:
                continue
            items.append({
                "spec": spec, "value": submitted.get(spec.key, current[spec.key]),
                "error": errors.get(spec.key), "changed": spec.key in stored,
                "default_text": _show(spec, spec.default),
            })
        sections.append({"key": key, "title": title, "items": items})
    return render(request, "shajara/boshqaruv/sozlamalar.html", {
        "section": "config", "sections": sections, "maintenance": current["maintenance_on"],
        "bot_on": telegram_bot.enabled(),
    })


def _show(spec, value):
    if spec.kind == "bool":
        return "yoqilgan" if value else "o'chiq"
    if spec.kind == "choice":
        return dict(spec.choices).get(value, value)
    if spec.kind == "text":
        return ((value[:60] + "…") if len(value) > 60 else value) or "bo'sh"
    return f"{value} {spec.unit}".strip()
