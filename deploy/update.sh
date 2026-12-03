#!/usr/bin/env bash
# e-Shajara'ni GitHub'dagi oxirgi versiyaga yangilash.
# Ishlatish (serverda):  sudo yangila
#   (birinchi marta:      sudo /srv/e-shajara/deploy/update.sh)
set -euo pipefail

# Qisqa buyruq: keyingi safar shunchaki `sudo yangila`.
ln -sf /srv/e-shajara/deploy/update.sh /usr/local/bin/yangila

APP_DIR=/srv/e-shajara
APP_USER=eshajara
SERVICE=e-shajara

as_app() { sudo -u "$APP_USER" -H bash -c "cd $APP_DIR && $*"; }

echo "==> Yangilanishdan oldin zaxira nusxa"
as_app "deploy/backup.sh"

echo "==> Kodni tortish"
as_app "git pull --ff-only"

echo "==> Kutubxonalar"
as_app "venv/bin/pip install --quiet -r requirements.txt"

echo "==> Ma'lumotlar bazasi migratsiyalari"
as_app "DJANGO_DEBUG=0 venv/bin/python manage.py migrate --noinput"

echo "==> Statik fayllar"
# root bilan bir marta ishga tushirilgan collectstatic fayllarni root'niki qilib
# qo'yadi va keyingi yangilanishlar ularni almashtira olmaydi (eski CSS/JS qoladi).
mkdir -p "$APP_DIR/staticfiles"
chown -R "$APP_USER": "$APP_DIR/staticfiles"
as_app "DJANGO_DEBUG=0 venv/bin/python manage.py collectstatic --noinput --verbosity 1"

echo "==> Tekshiruv"
as_app "DJANGO_DEBUG=0 venv/bin/python manage.py check --deploy --fail-level ERROR"

echo "==> Qayta ishga tushirish"
systemctl restart "$SERVICE"
sleep 2
systemctl --no-pager --lines=0 status "$SERVICE"

echo "==> Telegram bot"
as_app "DJANGO_DEBUG=0 venv/bin/python manage.py telegram_setup" || true

# Avtomatik eslatmalar: har soatda tekshiradi, faqat Toshkent vaqti 11:00 da yuboradi
# (admin panel → Avtomatik eslatmalar'da yoqilgan bo'lsa).
# Yaqinlarni eslash: har soat boshida, kimga vaqti kelgan bo'lsa (shajara/yaqinlar.py).
cat > /etc/cron.d/e-shajara <<CRON
# e-Shajara (deploy/update.sh yozadi — qo'lda o'zgartirmang)
5 * * * * $APP_USER cd $APP_DIR && DJANGO_DEBUG=0 venv/bin/python manage.py telegram_eslatmalar 2>&1 | logger -t e-shajara-eslatma
1 * * * * $APP_USER cd $APP_DIR && DJANGO_DEBUG=0 venv/bin/python manage.py yaqinlar_eslatmasi 2>&1 | logger -t e-shajara-yaqinlar
CRON
chmod 644 /etc/cron.d/e-shajara

echo "==> Email (SMTP login) tekshiruvi"
as_app "DJANGO_DEBUG=0 venv/bin/python manage.py shell -c \"
import smtplib; from django.conf import settings as s
try:
    c=smtplib.SMTP(s.EMAIL_HOST,s.EMAIL_PORT,timeout=15); c.ehlo(); c.starttls(); c.ehlo()
    c.login(s.EMAIL_HOST_USER,s.EMAIL_HOST_PASSWORD); c.quit(); print('Email: OK — kodlar yuboriladi')
except Exception as e: print('Email: XATO —', type(e).__name__, e)
\"" || true
echo "Tayyor."
