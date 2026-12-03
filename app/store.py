"""Private durable archive. Never writes recording contents to logs."""
import contextlib
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import uuid

ROOT = Path(__file__).resolve().parents[1]
CATEGORIES = {'Мысли', 'Работа', 'Личное', 'Встречи'}
ACTIVE = {'queued', 'transcribing', 'awaiting_analysis', 'analyzing'}


def now():
    return datetime.now(timezone.utc).isoformat()


def private_directory(path):
    path = Path(path)
    if path.is_symlink():
        raise ValueError('Недопустимая ссылка вместо папки данных.')
    path.mkdir(parents=True, mode=0o700, exist_ok=True)
    path.chmod(0o700)
    return path


def atomic_json(path, value):
    path = Path(path)
    temporary = path.with_name('.' + uuid.uuid4().hex + '.tmp')
    fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(value, stream, ensure_ascii=False)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def safe_name(name):
    name = str(name).replace('\\', '/').split('/')[-1]
    name = re.sub(r'[\x00-\x1f\x7f]', '', name).strip(' .')[:160]
    return name or 'Аудиозапись'


def validate_analysis(value):
    if not isinstance(value, dict):
        raise ValueError('Результат должен быть объектом JSON.')
    required = {'title', 'category', 'summary', 'key_points', 'ideas', 'tasks', 'uncertainties'}
    if set(value) != required:
        raise ValueError('Некорректные поля результата.')
    for key in ['title', 'summary']:
        if not isinstance(value[key], str) or not value[key].strip() or len(value[key]) > (180 if key == 'title' else 12000):
            raise ValueError('Некорректный текст результата.')
    if not isinstance(value['category'], str) or value['category'] not in CATEGORIES:
        raise ValueError('Неизвестная категория.')
    for key in ['key_points', 'ideas', 'uncertainties']:
        if not isinstance(value[key], list) or len(value[key]) > 50 or any(not isinstance(x, str) or len(x) > 4000 for x in value[key]):
            raise ValueError('Некорректный список результата.')
    tasks = value['tasks']
    if not isinstance(tasks, list) or len(tasks) > 50:
        raise ValueError('Некорректные предложения задач.')
    clean_tasks = []
    for task in tasks:
        if not isinstance(task, dict) or set(task) != {'text', 'evidence', 'due_hint'}:
            raise ValueError('Неверные поля предложения задачи.')
        if any(not isinstance(task[k], str) or len(task[k]) > 4000 for k in task) or not task['text'].strip():
            raise ValueError('Некорректное предложение задачи.')
        clean_tasks.append(dict(task, id=uuid.uuid4().hex, confirmed=False))
    return dict(value, tasks=clean_tasks)


class Store:
    def __init__(self, data=None):
        self.data = private_directory(data or ROOT / 'data')
        self.media = private_directory(self.data / 'recordings')
        self.temp = private_directory(self.data / 'tmp')
        self.db = self.data / 'archive.sqlite'
        if self.db.is_symlink():
            raise ValueError('Недопустимая ссылка вместо базы.')
        with self.connect() as con:
            con.executescript('''
            CREATE TABLE IF NOT EXISTS recordings (
              id TEXT PRIMARY KEY, sha256 TEXT UNIQUE NOT NULL, filename TEXT NOT NULL,
              title TEXT NOT NULL, category TEXT NOT NULL DEFAULT 'Мысли',
              source TEXT NOT NULL, bytes INTEGER NOT NULL, created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'queued',
              duration REAL, favorite INTEGER NOT NULL DEFAULT 0, deleted_at TEXT,
              error TEXT, transcript TEXT, analysis TEXT, segments TEXT, peaks TEXT,
              version INTEGER NOT NULL DEFAULT 1, title_edited INTEGER NOT NULL DEFAULT 0,
              category_edited INTEGER NOT NULL DEFAULT 0, dispatch_id TEXT,
              dispatch_at TEXT, completed_at TEXT
            );
            CREATE INDEX IF NOT EXISTS recording_queue ON recordings(status,created_at);
            ''')
        self.db.chmod(0o600)

    @contextlib.contextmanager
    def connect(self):
        con = sqlite3.connect(self.db, timeout=20)
        con.row_factory = sqlite3.Row
        con.create_function('casefold', 1, lambda value: str(value or '').casefold(), deterministic=True)
        con.execute('PRAGMA busy_timeout=20000')
        try:
            yield con
            con.commit()
        except BaseException:
            con.rollback()
            raise
        finally:
            con.close()

    def folder(self, ident):
        if not re.fullmatch(r'[0-9a-f]{32}', ident):
            raise ValueError('Неверный идентификатор записи.')
        return self.media / ident

    def row(self, ident):
        self.folder(ident)
        with self.connect() as con:
            row = con.execute('SELECT * FROM recordings WHERE id=?', (ident,)).fetchone()
        if not row:
            raise KeyError(ident)
        return dict(row)

    def public(self, row, detail=False):
        fields = ['id', 'filename', 'title', 'category', 'source', 'bytes', 'created_at',
                  'updated_at', 'status', 'duration', 'favorite', 'deleted_at', 'error', 'version']
        result = {k: row[k] for k in fields}
        result['favorite'] = bool(result['favorite'])
        result['audio_ready'] = (self.folder(row['id']) / 'playback.wav').is_file()
        result['analysis'] = json.loads(row['analysis']) if row['analysis'] else None
        result['peaks'] = json.loads(row['peaks']) if row['peaks'] else []
        if detail:
            result['transcript'] = row['transcript'] or ''
            result['segments'] = json.loads(row['segments']) if row['segments'] else []
        return result

    def list(self, query='', category='', favorite=False, trash=False):
        clauses = ['deleted_at IS NOT NULL' if trash else 'deleted_at IS NULL']
        args = []
        if query:
            # Search is literal; wildcard characters cannot broaden results.
            q = '%' + query.casefold().replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'
            clauses.append("(casefold(title) LIKE ? ESCAPE '\\' OR casefold(transcript) LIKE ? ESCAPE '\\' OR casefold(analysis) LIKE ? ESCAPE '\\')")
            args += [q, q, q]
        if category:
            clauses.append('category=?')
            args.append(category)
        if favorite:
            clauses.append('favorite=1')
        with self.connect() as con:
            rows = con.execute('SELECT * FROM recordings WHERE ' + ' AND '.join(clauses) + ' ORDER BY created_at DESC LIMIT 500', args).fetchall()
        return [self.public(dict(row)) for row in rows]

    def ingest(self, path, filename, source='browser'):
        path = Path(path)
        if not path.is_file() or path.is_symlink():
            raise ValueError('Аудиофайл недоступен.')
        size = path.stat().st_size
        if not 0 < size <= 100 * 1024 * 1024:
            raise ValueError('Принимаются непустые файлы до 100 МБ.')
        with path.open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        with self.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            old = con.execute('SELECT * FROM recordings WHERE sha256=?', (digest,)).fetchone()
            if old:
                return self.public(dict(old)), True
            ident = uuid.uuid4().hex
            folder = private_directory(self.folder(ident))
            destination = folder / 'original'
            fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                with path.open('rb') as src, os.fdopen(fd, 'wb') as dst:
                    import shutil
                    shutil.copyfileobj(src, dst, 1024 * 1024)
                stamp = now()
                filename = safe_name(filename)
                title = Path(filename).stem or 'Новая запись'
                con.execute('INSERT INTO recordings(id,sha256,filename,title,source,bytes,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)',
                            (ident, digest, filename, title, source, size, stamp, stamp))
            except BaseException:
                destination.unlink(missing_ok=True)
                folder.rmdir()
                raise
        return self.public(self.row(ident)), False

    def patch(self, ident, changes):
        allowed = {'title', 'category', 'favorite'}
        if not changes or not set(changes) <= allowed:
            raise ValueError('Неверные поля изменения.')
        updates = dict(changes, updated_at=now())
        if 'title' in updates:
            if not isinstance(updates['title'], str) or not 1 <= len(updates['title'].strip()) <= 180:
                raise ValueError('Название должно содержать от 1 до 180 символов.')
            updates['title'] = updates['title'].strip()
            updates['title_edited'] = 1
        if 'category' in updates:
            if not isinstance(updates['category'], str) or updates['category'] not in CATEGORIES:
                raise ValueError('Неизвестная категория.')
            updates['category_edited'] = 1
        if 'favorite' in updates:
            if not isinstance(updates['favorite'], bool):
                raise ValueError('Неверное значение избранного.')
            updates['favorite'] = int(updates['favorite'])
        self.row(ident)
        with self.connect() as con:
            con.execute('UPDATE recordings SET ' + ','.join(k+'=?' for k in updates) + ' WHERE id=?', [*updates.values(), ident])
        return self.public(self.row(ident), True)

    def action(self, ident, action):
        row = self.row(ident)
        changes = {'updated_at': now()}
        if action == 'trash':
            changes.update(deleted_at=now(), version=row['version']+1)
            if row['status'] in ACTIVE:
                changes['status'] = 'canceled'
        elif action == 'restore':
            changes['deleted_at'] = None
        elif action == 'cancel':
            if row['status'] not in ACTIVE:
                raise ValueError('Эту обработку уже нельзя отменить.')
            changes.update(status='canceled', version=row['version']+1, error=None)
        elif action == 'retry':
            if row['deleted_at'] or row['status'] not in {'error', 'canceled'}:
                raise ValueError('Повтор доступен для отменённой или неудачной обработки.')
            changes.update(status='queued', version=row['version']+1, error=None, dispatch_id=None, dispatch_at=None)
        else:
            raise ValueError('Неизвестное действие.')
        with self.connect() as con:
            con.execute('UPDATE recordings SET '+','.join(k+'=?' for k in changes)+' WHERE id=? AND version=?', [*changes.values(), ident, row['version']])
        return self.public(self.row(ident), True)

    def claim(self):
        with self.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            row = con.execute("SELECT * FROM recordings WHERE status='queued' AND deleted_at IS NULL ORDER BY created_at LIMIT 1").fetchone()
            if not row:
                return None
            con.execute("UPDATE recordings SET status='transcribing',updated_at=? WHERE id=?", (now(), row['id']))
            return dict(row)

    def stage(self, ident, version, status, **changes):
        if not set(changes) <= {'error', 'transcript', 'segments', 'duration', 'peaks', 'dispatch_id', 'dispatch_at'}:
            raise ValueError('Недопустимые поля состояния.')
        updates = dict(changes, status=status, updated_at=now())
        with self.connect() as con:
            result = con.execute('UPDATE recordings SET '+','.join(k+'=?' for k in updates)+' WHERE id=? AND version=? AND deleted_at IS NULL AND status NOT IN (\'canceled\',\'ready\')',
                                 [*updates.values(), ident, version])
        return result.rowcount == 1

    def recover(self):
        # Never resubmit a dispatch of unknown outcome.
        with self.connect() as con:
            con.execute("UPDATE recordings SET status='queued' WHERE status IN ('transcribing','awaiting_analysis') AND dispatch_id IS NULL")
            con.execute("UPDATE recordings SET status='error',error=? WHERE status='awaiting_analysis' AND dispatch_id IS NOT NULL",
                        ('Отправка в Codex была прервана. Проверь чат перед ручным повтором.',))

    def complete(self, ident, version, value):
        analysis = validate_analysis(value)
        row = self.row(ident)
        if row['version'] != version or row['deleted_at'] or row['status'] not in {'analyzing', 'awaiting_analysis'}:
            raise ValueError('Результат устарел или обработка отменена.')
        with self.connect() as con:
            result = con.execute('UPDATE recordings SET analysis=?,title=CASE WHEN title_edited THEN title ELSE ? END,category=CASE WHEN category_edited THEN category ELSE ? END,status=\'ready\',error=NULL,updated_at=?,completed_at=? WHERE id=? AND version=? AND deleted_at IS NULL AND status IN (\'analyzing\',\'awaiting_analysis\')',
                (json.dumps(analysis, ensure_ascii=False), analysis['title'], analysis['category'], now(), now(), ident, version))
        if result.rowcount != 1:
            raise ValueError('Результат больше не ожидается.')
        return self.public(self.row(ident), True)

    def task_confirmation(self, ident, task_id, confirmed):
        return self.update_task(ident, task_id, {'confirmed': confirmed})

    def update_task(self, ident, task_id, changes):
        if not changes or not set(changes) <= {'confirmed', 'text', 'due_hint'}:
            raise ValueError('Неверные поля задачи.')
        if 'confirmed' in changes and not isinstance(changes['confirmed'], bool):
            raise ValueError('Некорректное подтверждение.')
        for key in ('text','due_hint'):
            if key in changes and (not isinstance(changes[key],str) or len(changes[key]) > 4000 or (key == 'text' and not changes[key].strip())):
                raise ValueError('Некорректный текст задачи.')
        with self.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            row = con.execute('SELECT analysis FROM recordings WHERE id=? AND deleted_at IS NULL', (ident,)).fetchone()
            if not row or not row['analysis']:
                raise ValueError('Предложения задач ещё не готовы.')
            analysis = json.loads(row['analysis'])
            task = next((t for t in analysis['tasks'] if t['id'] == task_id), None)
            if not task:
                raise ValueError('Задача не найдена.')
            task.update(changes)
            con.execute('UPDATE recordings SET analysis=?,updated_at=? WHERE id=?', (json.dumps(analysis, ensure_ascii=False), now(), ident))
        return self.public(self.row(ident), True)
