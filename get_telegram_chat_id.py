"""Получает chat ID чата, где пользователь отправил боту команду /start."""
import json

import requests

import config


def main():
    if not config.TELEGRAM_BOT_TOKEN:
        raise SystemExit('Сначала укажите TELEGRAM_BOT_TOKEN в .env и запустите setup_config.py')

    try:
        response = requests.get(
            f'https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/getUpdates',
            params={'limit': 100, 'allowed_updates': json.dumps(['message'])}, timeout=20)
        response.raise_for_status()
        payload = response.json()
    except requests.RequestException:
        raise SystemExit('Не удалось связаться с Telegram. Проверьте интернет и токен бота.') from None

    if not payload.get('ok'):
        raise SystemExit('Telegram отклонил запрос. Проверьте токен бота.')

    chats = []
    for update in payload.get('result', []):
        message = update.get('message', {})
        chat = message.get('chat', {})
        if chat.get('type') == 'private' and chat.get('id') is not None:
            chats.append(str(chat['id']))
    if not chats:
        raise SystemExit('Чат не найден. Откройте бота, нажмите Start и отправьте ему /start, затем повторите.')

    chat_id = chats[-1]
    env_path = config.ROOT / '.env'
    lines = env_path.read_text(encoding='utf-8').splitlines() if env_path.exists() else []
    result, replaced = [], False
    for line in lines:
        if line.strip().startswith('TELEGRAM_CHAT_ID='):
            result.append('TELEGRAM_CHAT_ID=' + chat_id)
            replaced = True
        else:
            result.append(line)
    if not replaced:
        result.append('TELEGRAM_CHAT_ID=' + chat_id)
    env_path.write_text('\n'.join(result).rstrip() + '\n', encoding='utf-8')
    print('TELEGRAM_CHAT_ID записан в .env. Теперь перезапустите server.py.')


if __name__ == '__main__':
    main()
