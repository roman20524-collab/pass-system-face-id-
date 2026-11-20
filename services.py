"""Отправка SMS-кодов и необязательные уведомления Telegram."""
import os
import threading
import time

import requests


def send_otp(phone, code):
    account_sid = os.getenv('TWILIO_ACCOUNT_SID', '').strip()
    auth_token = os.getenv('TWILIO_AUTH_TOKEN', '').strip()
    sender = os.getenv('TWILIO_FROM', '').strip()
    if not account_sid or not auth_token or not sender:
        raise RuntimeError('Укажите TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN и TWILIO_FROM в .env')
    response = requests.post(
        f'https://api.twilio.com/2010-04-01/Accounts/{account_sid}/Messages.json',
        auth=(account_sid, auth_token),
        data={'To': phone, 'From': sender, 'Body': f'Код для входа: {code}. Действует 3 минуты.'},
        timeout=15,
    )
    response.raise_for_status()


_notify_lock = threading.Lock()
_last_sent = {}


def notify(raw, result):
    token, chat = os.getenv('TELEGRAM_TOKEN'), os.getenv('TELEGRAM_CHAT_ID')
    if not token or not chat:
        return
    key = (result['name'], result['allowed'])
    with _notify_lock:
        if time.monotonic() - _last_sent.get(key, -60) < 60:
            return
        _last_sent[key] = time.monotonic()
    caption = f"{result['name']}: {result['status']}\n{result['time']}"
    response = requests.post(f'https://api.telegram.org/bot{token}/sendPhoto',
                             data={'chat_id': chat, 'caption': caption},
                             files={'photo': ('camera.jpg', raw, 'image/jpeg')}, timeout=10)
    response.raise_for_status()
