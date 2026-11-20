"""Окно камеры: вход по лицу или ввод пятизначного бумажного кода."""
import argparse
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFont

import config


def draw_label(frame, text, allowed):
    image = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
    draw = ImageDraw.Draw(image)
    font_paths = ['C:/Windows/Fonts/arial.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf']
    font = next((ImageFont.truetype(path, 22) for path in font_paths if Path(path).exists()),
                ImageFont.load_default())
    draw.rectangle((0, 0, image.width, 105), fill=(15, 20, 30))
    draw.text((12, 10), text, font=font,
              fill=(95, 235, 140) if allowed else (255, 145, 145))
    return cv2.cvtColor(np.array(image), cv2.COLOR_RGB2BGR)


def check_face(frame):
    ok, encoded = cv2.imencode('.jpg', frame)
    if not ok:
        raise ValueError('Не удалось подготовить кадр')
    response = requests.post(
        config.API_URL + '/api/check',
        headers={'X-API-Key': config.CAMERA_KEY},
        files={'photo': ('frame.jpg', encoded.tobytes(), 'image/jpeg')},
        timeout=20,
    )
    response.raise_for_status()
    return response.json()


def check_code(code):
    response = requests.post(
        config.API_URL + '/api/check-code',
        headers={'X-API-Key': config.CAMERA_KEY},
        json={'code': code}, timeout=10,
    )
    response.raise_for_status()
    return response.json()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--input', default='0', help='Номер камеры или путь к фотографии')
    args = parser.parse_args()
    if not config.CAMERA_KEY:
        raise SystemExit('Заполните CAMERA_KEY в .env')

    if Path(args.input).suffix.lower() in ('.jpg', '.jpeg', '.png', '.webp', '.bmp'):
        frame = cv2.imdecode(np.fromfile(args.input, np.uint8), cv2.IMREAD_COLOR)
        if frame is None:
            raise SystemExit('Изображение не прочитано')
        print(check_face(frame))
        return

    source = int(args.input) if args.input.isdigit() else args.input
    cap = cv2.VideoCapture(source)
    if not cap.isOpened():
        raise SystemExit('Камера не открылась. Попробуйте --input 1')

    pool = ThreadPoolExecutor(max_workers=1)
    pending, next_check = None, 0
    entering_code, code_buffer = False, ''
    label, allowed = 'Лицо: автоматическая проверка | Enter — ввести код', False
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break

            if pending and pending.done():
                try:
                    result = pending.result()
                    allowed = result['allowed']
                    label = f"{result['name']} — {result['status']}\n{result['reason']}"
                    print(result)
                except (requests.RequestException, ValueError, KeyError):
                    allowed, label = False, 'Нет ответа сервера — вход запрещён'
                pending = None

            if not entering_code and pending is None and time.monotonic() >= next_check:
                pending = pool.submit(check_face, frame.copy())
                next_check = time.monotonic() + 3
                allowed, label = False, 'Проверка лица... | Enter — ввести код'

            shown_label = label
            if entering_code:
                shown_label = f"Введите 5 цифр: {'*' * len(code_buffer)}\nEnter — подтвердить, Esc — отмена"
            cv2.imshow('Access control | Q - exit', draw_label(frame, shown_label, allowed))
            key = cv2.waitKey(1) & 0xFF

            if key in (ord('q'), ord('Q')):
                break
            if key in (10, 13) and not entering_code:
                entering_code, code_buffer = True, ''
                allowed = False
            elif entering_code:
                if key == 27:
                    entering_code, code_buffer = False, ''
                    label = 'Ввод кода отменён | Enter — ввести код'
                    next_check = time.monotonic() + 1
                elif key in (8, 127):
                    code_buffer = code_buffer[:-1]
                elif key in (10, 13) and len(code_buffer) == 5:
                    try:
                        result = check_code(code_buffer)
                        allowed = result['allowed']
                        label = f"{result['name']} — {result['status']}\n{result['reason']}"
                        print(result)
                    except (requests.RequestException, ValueError):
                        allowed = False
                        label = 'Ошибка сервера — доступ запрещён'
                    entering_code, code_buffer = False, ''
                    next_check = time.monotonic() + (30 if allowed else 3)
                elif ord('0') <= key <= ord('9') and len(code_buffer) < 5:
                    code_buffer += chr(key)
    finally:
        cap.release()
        cv2.destroyAllWindows()
        pool.shutdown(wait=False, cancel_futures=True)


if __name__ == '__main__':
    main()
