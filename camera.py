"""Окно камеры: вход по лицу или ввод пятизначного бумажного кода."""
import argparse
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tkinter as tk
from tkinter import simpledialog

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


def check_qr(token):
    response = requests.post(
        config.API_URL + '/api/check-qr',
        headers={'X-API-Key': config.CAMERA_KEY},
        json={'token': token}, timeout=10,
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
    next_qr_check = 0
    qr_detector = cv2.QRCodeDetector()
    label, allowed = 'Лицо: авто | QR: покажите камере | Enter: код', False
    dialog_root = tk.Tk()
    dialog_root.withdraw()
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

            qr_token, _, _ = qr_detector.detectAndDecode(frame)
            current_time = time.monotonic()
            if qr_token and pending is None and current_time >= next_qr_check:
                next_qr_check = current_time + 5
                try:
                    result = check_qr(qr_token)
                    allowed = result['allowed']
                    label = f"{result['name']} — {result['status']}\n{result['reason']}"
                    print(result)
                except (requests.RequestException, ValueError, KeyError):
                    allowed = False
                    label = 'Ошибка сервера — QR не проверен'
                next_check = time.monotonic() + (30 if allowed else 3)

            if pending is None and time.monotonic() >= next_check:
                pending = pool.submit(check_face, frame.copy())
                next_check = time.monotonic() + 3
                allowed, label = False, 'Проверка лица... | QR: покажите камере | Enter: код'

            cv2.imshow('Пропуск | Enter — код, Q — выход', draw_label(frame, label, allowed))
            key = cv2.waitKey(1) & 0xFF

            if key in (ord('q'), ord('Q')):
                break
            if key in (10, 13):
                allowed = False
                code = simpledialog.askstring(
                    'Бумажный пропуск',
                    'Введите пятизначный код пропуска:',
                    parent=dialog_root,
                )
                if code is None:
                    label = 'Ввод кода отменён | Enter — поле кода'
                    next_check = time.monotonic() + 1
                    continue
                code = code.strip()
                if len(code) != 5 or not code.isascii() or not code.isdigit():
                    label = 'Нужно ввести ровно 5 цифр | Enter — поле кода'
                    next_check = time.monotonic() + 1
                    continue
                try:
                    result = check_code(code)
                    allowed = result['allowed']
                    label = f"{result['name']} — {result['status']}\n{result['reason']}"
                    print(result)
                except (requests.RequestException, ValueError, KeyError):
                    allowed = False
                    label = 'Ошибка сервера — доступ запрещён'
                next_check = time.monotonic() + (30 if allowed else 3)
    finally:
        cap.release()
        cv2.destroyAllWindows()
        dialog_root.destroy()
        pool.shutdown(wait=False, cancel_futures=True)


if __name__ == '__main__':
    main()
