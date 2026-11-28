"""Создание и отправка изображения QR-пропуска в Telegram."""
from io import BytesIO

import qrcode
import requests

import config


def send_qr_to_telegram(name, employee_code, token):
    if not config.TELEGRAM_BOT_TOKEN or not config.TELEGRAM_CHAT_ID:
        raise RuntimeError('Заполните TELEGRAM_BOT_TOKEN и TELEGRAM_CHAT_ID в .env')

    qr = qrcode.QRCode(box_size=8, border=4)
    qr.add_data(token)
    qr.make(fit=True)
    image = qr.make_image(fill_color='black', back_color='white')
    photo = BytesIO()
    image.save(photo, format='PNG')
    photo.seek(0)

    response = requests.post(
        f'https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/sendPhoto',
        data={
            'chat_id': config.TELEGRAM_CHAT_ID,
            'caption': f'QR-пропуск для сотрудника: {name}\nТабельный номер: {employee_code}',
        },
        files={'photo': ('qr_pass.png', photo, 'image/png')},
        timeout=20,
    )
    response.raise_for_status()
    result = response.json()
    if not result.get('ok'):
        raise RuntimeError(result.get('description', 'Telegram не принял QR-код'))
