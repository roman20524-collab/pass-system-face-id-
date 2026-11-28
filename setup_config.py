"""Создаёт .env или дополняет пустые ключи, не меняя другие настройки."""
from pathlib import Path
import secrets

root = Path(__file__).resolve().parent
path = root / '.env'
lines = path.read_text(encoding='utf-8').splitlines() if path.exists() else []
old_settings = ('SMTP_', 'TWILIO_', 'TELEGRAM_TOKEN=')
lines = [line for line in lines if not line.lstrip().startswith(old_settings)]

settings = {}
for line in lines:
    stripped = line.strip()
    if stripped and not stripped.startswith('#') and '=' in stripped:
        key, value = stripped.split('=', 1)
        settings[key.strip()] = value.strip()

for key in ('ADMIN_KEY', 'CAMERA_KEY'):
    if not settings.get(key):
        settings[key] = secrets.token_urlsafe(32)

if settings['ADMIN_KEY'] == settings['CAMERA_KEY']:
    settings['CAMERA_KEY'] = secrets.token_urlsafe(32)

settings.setdefault('TELEGRAM_BOT_TOKEN', '')
settings.setdefault('TELEGRAM_CHAT_ID', '')

if not path.exists() or not lines:
    lines = [
        '# Секретные ключи для администратора и камеры',
        'API_URL=http://127.0.0.1:5000',
        'TIMEZONE=Asia/Qyzylorda',
        'ADMIN_KEY=',
        'CAMERA_KEY=',
        'TELEGRAM_BOT_TOKEN=',
        'TELEGRAM_CHAT_ID=',
    ]

written = []
seen = set()
for line in lines:
    stripped = line.strip()
    if stripped and not stripped.startswith('#') and '=' in stripped:
        key = stripped.split('=', 1)[0].strip()
        if key in settings:
            written.append(f'{key}={settings[key]}')
            seen.add(key)
            continue
    written.append(line)
for key in ('ADMIN_KEY', 'CAMERA_KEY', 'TELEGRAM_BOT_TOKEN', 'TELEGRAM_CHAT_ID'):
    if key not in seen:
        written.append(f'{key}={settings[key]}')

path.write_text('\n'.join(written).rstrip() + '\n', encoding='utf-8')
print('.env настроен: ADMIN_KEY и CAMERA_KEY заполнены и различаются.')
