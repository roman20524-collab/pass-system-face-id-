"""API сотрудников, распознавания лица, бумажных кодовых пропусков и журнала."""
import hashlib
import hmac
import secrets
import sqlite3
from datetime import datetime
from functools import wraps

from flask import Flask, jsonify, request
from werkzeug.exceptions import HTTPException

import config
from recognition import FaceEngine
from services import send_qr_to_telegram


def connect():
    db = sqlite3.connect(config.DB, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    return db


def now():
    return datetime.now(config.TZ)


def hash_pass_code(code):
    """Секретный ключ камеры защищает короткий 5-значный код в базе."""
    pepper = config.CAMERA_KEY.encode('utf-8')
    return hmac.new(pepper, ('paper-pass:' + code).encode('utf-8'), hashlib.sha256).hexdigest()


def issue_paper_code(db, person_id):
    db.execute('UPDATE paper_passes SET active=0 WHERE person_id=? AND active=1', (person_id,))
    for _ in range(1000):
        code = f'{secrets.randbelow(100_000):05d}'
        digest = hash_pass_code(code)
        try:
            db.execute('INSERT INTO paper_passes(code_hash,person_id,active,created_at) VALUES(?,?,1,?)',
                       (digest, person_id, now().isoformat()))
            return code
        except sqlite3.IntegrityError:
            continue
    raise RuntimeError('Не удалось создать уникальный код. Повторите попытку.')


def hash_qr_token(token):
    pepper = config.CAMERA_KEY.encode('utf-8')
    return hmac.new(pepper, ('qr-pass:' + token).encode('utf-8'), hashlib.sha256).hexdigest()


def issue_qr_pass(person_id, name, employee_code):
    """Выдаёт новый QR, отправляет его в Telegram и отзывает предыдущий."""
    token = secrets.token_urlsafe(32)
    digest = hash_qr_token(token)
    with connect() as db:
        db.execute('INSERT INTO qr_passes(qr_hash,person_id,active,created_at) VALUES(?,?,0,?)',
                   (digest, person_id, now().isoformat()))
    try:
        send_qr_to_telegram(name, employee_code, token)
    except Exception as error:
        with connect() as db:
            db.execute('DELETE FROM qr_passes WHERE qr_hash=? AND active=0', (digest,))
        if isinstance(error, RuntimeError):
            raise
        raise RuntimeError('Не удалось отправить QR в Telegram. Проверьте токен, chat ID и интернет.') from None
    with connect() as db:
        db.execute('UPDATE qr_passes SET active=0 WHERE person_id=? AND active=1', (person_id,))
        db.execute('UPDATE qr_passes SET active=1 WHERE qr_hash=?', (digest,))


def create_app(engine=None):
    app = Flask(__name__)
    app.config['MAX_CONTENT_LENGTH'] = 8 * 1024 * 1024
    engine = engine or FaceEngine()

    with connect() as db:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS people (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, employee_code TEXT,
            feature BLOB, access_mode TEXT NOT NULL DEFAULT 'face');
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY, person_id TEXT, name TEXT NOT NULL,
            allowed INTEGER NOT NULL, time TEXT NOT NULL, reason TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS blocked_codes (
            employee_code TEXT PRIMARY KEY, blocked_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS supervisor_key (
            singleton INTEGER PRIMARY KEY CHECK(singleton=1), digest TEXT NOT NULL, updated_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS paper_passes (
            code_hash TEXT PRIMARY KEY, person_id TEXT NOT NULL REFERENCES people(id) ON DELETE CASCADE,
            active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS qr_passes (
            qr_hash TEXT PRIMARY KEY, person_id TEXT NOT NULL REFERENCES people(id) ON DELETE CASCADE,
            active INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
        ''')
        # Поддержка базы из старой версии без удаления сотрудников и журнала.
        columns = {row['name'] for row in db.execute('PRAGMA table_info(people)')}
        if 'employee_code' not in columns:
            db.execute('ALTER TABLE people ADD COLUMN employee_code TEXT')
        if 'feature' not in columns:
            db.execute('ALTER TABLE people ADD COLUMN feature BLOB')
        if 'access_mode' not in columns:
            db.execute("ALTER TABLE people ADD COLUMN access_mode TEXT NOT NULL DEFAULT 'face'")
    def auth(role):
        def decorator(fn):
            @wraps(fn)
            def wrapped(*args, **kwargs):
                expected = config.ADMIN_KEY if role == 'admin' else config.CAMERA_KEY
                supplied = request.headers.get('X-API-Key', '')
                if not expected or not hmac.compare_digest(supplied, expected):
                    return jsonify(error='Нет доступа'), 401
                return fn(*args, **kwargs)
            return wrapped
        return decorator

    @app.errorhandler(ValueError)
    def invalid(error):
        return jsonify(error=str(error)), 400

    @app.errorhandler(RuntimeError)
    def operation_failed(error):
        return jsonify(error=str(error)), 502

    @app.errorhandler(HTTPException)
    def http_error(error):
        return jsonify(error=error.description), error.code

    @app.get('/health')
    def health():
        return jsonify(status='ok')

    @app.get('/api/people')
    @auth('admin')
    def people():
        with connect() as db:
            rows = db.execute('SELECT id,name,employee_code,access_mode FROM people ORDER BY name').fetchall()
        return jsonify([dict(row) for row in rows])

    @app.post('/api/people')
    @auth('admin')
    def add_person():
        name = request.form.get('name', '').strip()
        employee_code = request.form.get('employee_code', '').strip().upper()
        mode = request.form.get('access_mode', 'face').strip().lower()
        if not name or len(name) > 150:
            raise ValueError('Введите имя длиной до 150 символов')
        if not employee_code or len(employee_code) > 64:
            raise ValueError('Введите табельный номер длиной до 64 символов')
        if mode not in ('face', 'code', 'qr'):
            raise ValueError('Выберите пропуск по лицу, коду или QR')

        with connect() as db:
            blocked = db.execute('SELECT 1 FROM blocked_codes WHERE employee_code=?', (employee_code,)).fetchone()
            duplicate = db.execute('SELECT 1 FROM people WHERE employee_code=?', (employee_code,)).fetchone()
            key_row = db.execute('SELECT digest FROM supervisor_key WHERE singleton=1').fetchone()
        supervisor_key = ''
        key_file = request.files.get('supervisor_key_file')
        if key_file:
            try:
                supervisor_key = key_file.read().decode('utf-8-sig').strip()
            except UnicodeDecodeError:
                raise ValueError('Файл ключа должен быть текстовым файлом UTF-8')
        if duplicate:
            raise ValueError('Табельный номер уже зарегистрирован')
        if blocked and (not key_row or not hmac.compare_digest(
                hashlib.sha256(supervisor_key.encode()).hexdigest(), key_row['digest'])):
            raise ValueError('Повторная регистрация удалённого сотрудника требует ключ начальства')

        feature = None
        if mode == 'face':
            photo = request.files.get('photo')
            if photo is None:
                raise ValueError('Для пропуска по лицу выберите фотографию')
            feature = engine.extract(photo.read()).tobytes()

        person_id = secrets.token_hex(16)
        paper_code = None
        with connect() as db:
            columns = {row['name'] for row in db.execute('PRAGMA table_info(people)')}
            values = {'id': person_id, 'name': name, 'employee_code': employee_code,
                      'feature': feature if feature is not None else b'', 'access_mode': mode}
            # Старые версии базы требовали эти поля; они больше не используются программой.
            if 'email' in columns:
                values['email'] = ''
            if 'require_qr' in columns:
                values['require_qr'] = 0
            if 'phone' in columns:
                values['phone'] = ''
            fields = ','.join(values)
            placeholders = ','.join('?' for _ in values)
            db.execute(f'INSERT INTO people({fields}) VALUES({placeholders})', tuple(values.values()))
            if mode == 'code':
                paper_code = issue_paper_code(db, person_id)
            if blocked:
                db.execute('DELETE FROM blocked_codes WHERE employee_code=?', (employee_code,))
        qr_sent = False
        if mode == 'qr':
            issue_qr_pass(person_id, name, employee_code)
            qr_sent = True
        return jsonify(id=person_id, name=name, access_mode=mode,
                       paper_code=paper_code, qr_sent=qr_sent), 201

    @app.post('/api/people/<person_id>/qr')
    @auth('admin')
    def rotate_qr_pass(person_id):
        with connect() as db:
            person = db.execute('SELECT id,name,employee_code,access_mode FROM people WHERE id=?',
                                (person_id,)).fetchone()
        if not person:
            return jsonify(error='Сотрудник не найден'), 404
        if person['access_mode'] != 'qr':
            raise ValueError('QR можно выдать только сотруднику с пропуском «По QR»')
        issue_qr_pass(person['id'], person['name'], person['employee_code'])
        return jsonify(qr_sent=True, message='Новый QR отправлен в Telegram. Старый QR отозван.')

    @app.post('/api/people/<person_id>/paper-code')
    @auth('admin')
    def rotate_paper_code(person_id):
        with connect() as db:
            person = db.execute('SELECT id,access_mode FROM people WHERE id=?', (person_id,)).fetchone()
            if not person:
                return jsonify(error='Сотрудник не найден'), 404
            if person['access_mode'] != 'code':
                raise ValueError('Перевыпустить код можно только для пропуска «По коду»')
            code = issue_paper_code(db, person_id)
        return jsonify(paper_code=code, message='Старый код сразу отозван. Распечатайте новый пропуск.')

    @app.delete('/api/people/<person_id>')
    @auth('admin')
    def delete_person(person_id):
        with connect() as db:
            person = db.execute('SELECT employee_code FROM people WHERE id=?', (person_id,)).fetchone()
            if person and person['employee_code']:
                db.execute('INSERT OR REPLACE INTO blocked_codes(employee_code,blocked_at) VALUES(?,?)',
                           (person['employee_code'], now().isoformat()))
            result = db.execute('DELETE FROM people WHERE id=?', (person_id,))
        return (jsonify(deleted=True), 200) if result.rowcount else (jsonify(error='Сотрудник не найден'), 404)

    @app.post('/api/supervisor-key/rotate')
    @auth('admin')
    def rotate_supervisor_key():
        key = secrets.token_urlsafe(32)
        digest = hashlib.sha256(key.encode()).hexdigest()
        with connect() as db:
            db.execute('''INSERT INTO supervisor_key(singleton,digest,updated_at) VALUES(1,?,?)
                          ON CONFLICT(singleton) DO UPDATE SET digest=excluded.digest,updated_at=excluded.updated_at''',
                       (digest, now().isoformat()))
        return jsonify(key=key, message='Сохраните ключ сейчас: повторно он не показывается.')

    @app.get('/api/events')
    @auth('admin')
    def events():
        with connect() as db:
            rows = db.execute('SELECT * FROM events ORDER BY id DESC LIMIT 200').fetchall()
        return jsonify([dict(row) for row in rows])

    @app.post('/api/check')
    @auth('camera')
    def check_face():
        photo = request.files.get('photo')
        raw = photo.read() if photo else b''
        person, score = None, 0.0
        reason = 'Лицо не распознано — доступ запрещён'
        with connect() as db:
            registered = db.execute("SELECT * FROM people WHERE access_mode='face' AND feature IS NOT NULL "
                                    "AND length(feature)>0").fetchall()
            if raw and registered:
                try:
                    person, score = engine.identify(raw, registered)
                    reason = 'Лицо распознано'
                except ValueError as exc:
                    reason = str(exc)
            allowed = person is not None
            if allowed:
                reason = 'Пропуск по лицу подтверждён'
            instant = now().isoformat()
            result = dict(name=person['name'] if person else 'Unknown', allowed=allowed,
                          status='Вход разрешён' if allowed else 'Вход запрещён', time=instant,
                          reason=reason, score=round(score, 4))
            db.execute('INSERT INTO events(person_id,name,allowed,time,reason) VALUES(?,?,?,?,?)',
                       (person['id'] if person else None, result['name'], int(allowed), instant, reason))
        return jsonify(result)

    @app.post('/api/check-code')
    @auth('camera')
    def check_code():
        payload = request.get_json(silent=True) or {}
        code = (payload.get('code') or '').strip()
        if len(code) != 5 or not code.isdigit():
            raise ValueError('Введите ровно пять цифр бумажного пропуска')
        instant = now().isoformat()
        with connect() as db:
            row = db.execute('''SELECT p.id,p.name FROM paper_passes c
                                JOIN people p ON p.id=c.person_id
                                WHERE c.code_hash=? AND c.active=1 AND p.access_mode='code' ''',
                             (hash_pass_code(code),)).fetchone()
            allowed = row is not None
            name = row['name'] if row else 'Unknown'
            reason = 'Действующий бумажный код принят' if allowed else 'Код неверен или отозван'
            db.execute('INSERT INTO events(person_id,name,allowed,time,reason) VALUES(?,?,?,?,?)',
                       (row['id'] if row else None, name, int(allowed), instant, reason))
        return jsonify(name=name, allowed=allowed,
                       status='Вход разрешён' if allowed else 'Вход запрещён',
                       time=instant, reason=reason)

    @app.post('/api/check-qr')
    @auth('camera')
    def check_qr():
        payload = request.get_json(silent=True) or {}
        token = (payload.get('token') or '').strip()
        if not token or len(token) > 200:
            raise ValueError('QR-код пуст или имеет неверный формат')
        instant = now().isoformat()
        with connect() as db:
            row = db.execute('''SELECT p.id,p.name FROM qr_passes q
                                JOIN people p ON p.id=q.person_id
                                WHERE q.qr_hash=? AND q.active=1 AND p.access_mode='qr' ''',
                             (hash_qr_token(token),)).fetchone()
            allowed = row is not None
            name = row['name'] if row else 'Unknown'
            reason = 'Действующий QR-пропуск принят' if allowed else 'QR неверен или отозван'
            db.execute('INSERT INTO events(person_id,name,allowed,time,reason) VALUES(?,?,?,?,?)',
                       (row['id'] if row else None, name, int(allowed), instant, reason))
        return jsonify(name=name, allowed=allowed,
                       status='Вход разрешён' if allowed else 'Вход запрещён',
                       time=instant, reason=reason)

    return app


if __name__ == '__main__':
    if not config.ADMIN_KEY or not config.CAMERA_KEY or config.ADMIN_KEY == config.CAMERA_KEY:
        raise SystemExit('Заполните .env: ADMIN_KEY и CAMERA_KEY должны быть разными')
    create_app().run(host='127.0.0.1', port=5000, threaded=True, debug=False)
