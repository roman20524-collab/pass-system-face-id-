"""Первоначальная настройка без перезаписи существующего .env."""
from pathlib import Path
import secrets

root = Path(__file__).resolve().parent
path = root / '.env'
if path.exists():
    lines = path.read_text(encoding='utf-8').splitlines()
    old_settings = ('SMTP_', 'TWILIO_', 'TELEGRAM_')
    cleaned = [line for line in lines
               if not line.lstrip().startswith(old_settings)]
    if cleaned != lines:
        path.write_text('\n'.join(cleaned) + '\n', encoding='utf-8')
        print('Настройки внешних SMS и Telegram-сервисов удалены из .env')
    else:
        print('.env уже существует; настройки сохранены')
else:
    text = (root / '.env.example').read_text(encoding='utf-8')
    text = text.replace('ADMIN_KEY=\n', 'ADMIN_KEY=' + secrets.token_urlsafe(32) + '\n')
    text = text.replace('CAMERA_KEY=\n', 'CAMERA_KEY=' + secrets.token_urlsafe(32) + '\n')
    path.write_text(text, encoding='utf-8')
    print('.env создан. Внешние сервисы для пропусков не нужны.')
