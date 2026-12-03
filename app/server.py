"""Single-owner LAN server; no public hosting or external audio storage."""
import argparse
import base64
import contextlib
import fcntl
import hashlib
import hmac
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import mimetypes
import os
from pathlib import Path
import re
import secrets
import socket
import struct
import sys
import tempfile
import threading
import time
from urllib.parse import parse_qs, unquote, urlsplit, quote
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.store import ROOT, Store, private_directory
from app.worker import Worker, runtime_config
from app.exporting import export_recording

WEB = Path(__file__).resolve().parent / 'web'
LIMIT = 100 * 1024 * 1024


def lan_addresses():
    addresses = set()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            for _, name in socket.if_nameindex():
                try:
                    packed = struct.pack('256s', name[:15].encode())
                    address = socket.inet_ntoa(fcntl.ioctl(sock.fileno(), 0x8915, packed)[20:24])
                    if any(ipaddress.ip_address(address) in ipaddress.ip_network(net) for net in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')):
                        addresses.add(address)
                except OSError:
                    pass
    except OSError:
        pass
    return sorted(addresses)


class Service(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 16

    def __init__(self, address, store, worker, secret=None):
        self.store, self.worker = store, worker
        self.local_addresses = {'127.0.0.1', 'localhost', *lan_addresses()}
        self.pair_lock = threading.Lock()
        self.pairing = None
        self.attempts = {}
        self.secret = secret or self.load_secret()
        super().__init__(address, Handler)

    def load_secret(self):
        folder = private_directory(self.store.data / 'secrets')
        path = folder / 'session.key'
        if path.is_symlink():
            raise ValueError('Недопустимый ключ сеанса.')
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            path.chmod(0o600)
            return path.read_bytes()
        with os.fdopen(fd, 'wb') as stream:
            value = secrets.token_bytes(32)
            stream.write(value)
        return value

    def cookie(self):
        payload = f'{int(time.time())+7*86400}:{secrets.token_urlsafe(16)}'
        signature = hmac.new(self.secret, payload.encode(), hashlib.sha256).hexdigest()
        return base64.urlsafe_b64encode(f'{payload}:{signature}'.encode()).decode()

    def valid_cookie(self, value):
        try:
            expires, nonce, signature = base64.urlsafe_b64decode(value.encode()).decode().split(':')
            expected = hmac.new(self.secret, f'{expires}:{nonce}'.encode(), hashlib.sha256).hexdigest()
            return time.time() < int(expires) < time.time()+8*86400 and hmac.compare_digest(signature, expected)
        except (ValueError, UnicodeError, TypeError):
            return False

    def pairing_code(self):
        with self.pair_lock:
            if not self.pairing or self.pairing['expires'] < time.time():
                self.pairing = {'code': f'{secrets.randbelow(10**8):08d}', 'expires': int(time.time())+600}
            return dict(self.pairing)

    def authenticate_code(self, address, code):
        with self.pair_lock:
            attempts = [t for t in self.attempts.get(address, []) if t > time.time()-300]
            self.attempts[address] = attempts
            if len(attempts) >= 5:
                return False
            attempts.append(time.time())
            if self.pairing and self.pairing['expires'] > time.time() and isinstance(code, str) and hmac.compare_digest(code.replace(' ', ''), self.pairing['code']):
                self.pairing = None
                self.attempts.pop(address, None)
                return True
            return False


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    server_version = 'Tiho'
    sys_version = ''

    def setup(self):
        super().setup()
        self.connection.settimeout(45)

    def log_message(self, *args):
        pass

    @property
    def local(self):
        return ipaddress.ip_address(self.client_address[0]).is_loopback

    def host_allowed(self):
        host = self.headers.get('Host', '')
        try:
            parsed = urlsplit('http://'+host)
            return parsed.hostname in self.server.local_addresses and parsed.port in {None, self.server.server_port} and not parsed.username and not parsed.password
        except ValueError:
            return False

    def native_token(self):
        value = self.headers.get('Authorization', '')
        return value[7:] if value.startswith('Bearer ') else ''

    def native_request(self):
        return (self.headers.get('X-Tiho-Client') == 'native'
                and not self.headers.get('Origin') and not self.headers.get('Sec-Fetch-Site'))

    def authenticated(self):
        if self.native_request() and self.server.valid_cookie(self.native_token()):
            return True
        try:
            cookies = SimpleCookie(self.headers.get('Cookie', ''))
            value = cookies.get('tiho_session')
            return bool(value and self.server.valid_cookie(value.value))
        except Exception:
            return False

    def security_headers(self):
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; media-src 'self' blob:; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")

    def reply(self, status, value, cookie=None):
        data = json.dumps(value, ensure_ascii=False).encode()
        self.send_response(status)
        self.security_headers()
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        if cookie:
            self.send_header('Set-Cookie', f'tiho_session={cookie}; HttpOnly; SameSite=Strict; Path=/; Max-Age=604800')
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(data)

    def ensure_request(self, write=False, auth=True):
        if not self.host_allowed() or self.headers.get('Sec-Fetch-Site') == 'cross-site':
            self.reply(403, {'error': 'Доступ к этому адресу не разрешён.'})
            return False
        if write:
            expected = 'http://' + self.headers['Host']
            if self.headers.get('Origin') != expected and not (self.native_request() and self.server.valid_cookie(self.native_token())):
                self.reply(403, {'error': 'Запрос должен исходить из этого приложения.'})
                return False
        if auth and not self.authenticated():
            self.reply(401, {'error': 'Подключи устройство кодом с компьютера.'})
            return False
        return True

    def read_json(self):
        size = int(self.headers.get('Content-Length', '0'))
        if not 0 < size <= 32768 or self.headers.get('Transfer-Encoding'):
            raise ValueError('Неверный размер запроса.')
        value = json.loads(self.rfile.read(size))
        if not isinstance(value, dict):
            raise ValueError('Нужен JSON-объект.')
        return value

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        try:
            if not self.host_allowed() or self.headers.get('Sec-Fetch-Site') == 'cross-site':
                return self.reply(403, {'error': 'Адрес не разрешён.'})
            path = urlsplit(self.path).path
            static = {'/': 'index.html', '/app.js': 'app.js', '/style.css': 'style.css',
                      '/manifest.webmanifest': 'manifest.webmanifest', '/icon.svg': 'icon.svg'}
            if path.startswith('/native-preview/'):
                root = (ROOT / 'mobile' / 'dist').resolve()
                relative = unquote(path[len('/native-preview/'):]) or 'index.html'
                candidate = root / relative
                if '..' in Path(relative).parts or candidate.is_symlink() or not candidate.resolve().is_relative_to(root):
                    return self.reply(404, {'error': 'Не найдено.'})
                if not candidate.is_file():
                    return self.reply(404, {'error': 'Сначала собери мобильный веб-предпросмотр.'})
                data = candidate.read_bytes()
                self.send_response(200)
                self.security_headers()
                self.send_header('Content-Type', mimetypes.guess_type(candidate.name)[0] or 'application/octet-stream')
                self.send_header('Content-Length', str(len(data)))
                if relative == 'index.html' and self.local and not self.authenticated():
                    self.send_header('Set-Cookie', f'tiho_session={self.server.cookie()}; HttpOnly; SameSite=Strict; Path=/; Max-Age=604800')
                self.end_headers()
                if self.command != 'HEAD':
                    self.wfile.write(data)
                return
            if path in static:
                file = WEB / static[path]
                cookie = self.server.cookie() if path == '/' and self.local and not self.authenticated() else None
                data = file.read_bytes()
                self.send_response(200)
                self.security_headers()
                content_type = mimetypes.guess_type(file.name)[0] or 'application/octet-stream'
                self.send_header('Content-Type', content_type + ('; charset=utf-8' if content_type.startswith('text/') or content_type == 'application/javascript' else ''))
                self.send_header('Content-Length', str(len(data)))
                if cookie:
                    self.send_header('Set-Cookie', f'tiho_session={cookie}; HttpOnly; SameSite=Strict; Path=/; Max-Age=604800')
                self.end_headers()
                if self.command != 'HEAD':
                    self.wfile.write(data)
                return
            if not self.ensure_request():
                return
            query = parse_qs(urlsplit(self.path).query)
            if path == '/api/system':
                cfg = runtime_config()
                return self.reply(200, {'local': self.local, 'lan_urls': ['http://'+a+':'+str(self.server.server_port) for a in sorted(self.server.local_addresses) if a not in {'localhost','127.0.0.1'}],
                    'model_ready': (Path(cfg['speech_model'])/'model.bin').is_file(), 'queue_enabled': cfg['queue_enabled'],
                    'max_upload_mb': 100, 'max_minutes': 90})
            if path == '/api/pairing':
                if not self.local:
                    return self.reply(403, {'error': 'Код доступен только на самом компьютере.'})
                return self.reply(200, self.server.pairing_code())
            if path == '/api/recordings':
                return self.reply(200, {'recordings': self.server.store.list(query.get('q',[''])[0][:200],
                    query.get('category',[''])[0], query.get('favorite',['0'])[0]=='1', query.get('trash',['0'])[0]=='1')})
            match = re.fullmatch(r'/api/recordings/([0-9a-f]{32})(?:/(audio|original|export))?', path)
            if match:
                row = self.server.store.row(match[1])
                if row['deleted_at']:
                    return self.reply(404, {'error': 'Запись находится в корзине.'})
                if match[2] == 'export':
                    return self.export(row, query)
                if match[2]:
                    return self.media(row, match[2])
                return self.reply(200, self.server.store.public(row, True))
            self.reply(404, {'error': 'Не найдено.'})
        except (KeyError, FileNotFoundError):
            self.reply(404, {'error': 'Запись не найдена.'})
        except (ValueError, json.JSONDecodeError):
            self.reply(400, {'error': 'Некорректный запрос.'})
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass
        except Exception:
            self.reply(500, {'error': 'Не удалось прочитать данные. Попробуй ещё раз.'})

    def export(self, row, query):
        section = query.get('section',['summary'])[0]
        fmt = query.get('format',['md'])[0]
        value, filename = export_recording(self.server.store.public(row, True), section, fmt)
        data = value.encode('utf-8')
        self.send_response(200)
        self.security_headers()
        self.send_header('Content-Type', 'text/plain; charset=utf-8')
        self.send_header('Content-Disposition', "attachment; filename*=UTF-8''"+quote(filename))
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(data)

    def media(self, row, kind):
        file = self.server.store.folder(row['id']) / ('playback.wav' if kind == 'audio' else 'original')
        if not file.is_file() or file.is_symlink():
            return self.reply(404, {'error': 'Аудио ещё не подготовлено.'})
        size = file.stat().st_size
        start, end = 0, size-1
        byte_range = self.headers.get('Range')
        if byte_range:
            match = re.fullmatch(r'bytes=(\d*)-(\d*)', byte_range)
            if not match or not any(match.groups()):
                return self.range_error(size)
            if match[1]:
                start = int(match[1])
                end = min(end, int(match[2])) if match[2] else end
            else:
                start = max(0, size-int(match[2]))
            if start > end or start >= size:
                return self.range_error(size)
        self.send_response(206 if byte_range else 200)
        self.security_headers()
        self.send_header('Content-Type', 'audio/wav' if kind == 'audio' else 'application/octet-stream')
        self.send_header('Accept-Ranges', 'bytes')
        self.send_header('Content-Length', str(end-start+1))
        if byte_range:
            self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
        if kind == 'original':
            self.send_header('Content-Disposition', "attachment; filename*=UTF-8''"+quote(row['filename']))
        self.end_headers()
        if self.command == 'HEAD':
            return
        with file.open('rb') as stream:
            stream.seek(start)
            remaining = end-start+1
            while remaining:
                chunk = stream.read(min(remaining, 256*1024))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def range_error(self, size):
        self.send_response(416)
        self.security_headers()
        self.send_header('Content-Range', f'bytes */{size}')
        self.send_header('Content-Length', '0')
        self.end_headers()

    def do_POST(self):
        self.mutate()

    def do_PATCH(self):
        self.mutate()

    def do_DELETE(self):
        self.mutate()

    def mutate(self):
        path = urlsplit(self.path).path
        try:
            if path == '/api/mobile/pair' and self.command == 'POST':
                if not self.ensure_request(auth=False) or not self.native_request():
                    self.close_connection = True
                    if self.host_allowed() and self.headers.get('Sec-Fetch-Site') != 'cross-site':
                        self.reply(403, {'error': 'Подключение доступно из мобильного приложения.'})
                    return
                value = self.read_json()
                if self.server.authenticate_code(self.client_address[0], value.get('code')):
                    return self.reply(200, {'token': self.server.cookie(), 'expires_in': 604800})
                return self.reply(403, {'error': 'Неверный или просроченный код. После пяти попыток подожди пять минут.'})
            if not self.ensure_request(write=True, auth=path != '/api/login'):
                self.close_connection = True
                return
            if path == '/api/login' and self.command == 'POST':
                value = self.read_json()
                if self.server.authenticate_code(self.client_address[0], value.get('code')):
                    return self.reply(200, {'ok': True}, self.server.cookie())
                return self.reply(403, {'error': 'Неверный или просроченный код. После пяти попыток подожди пять минут.'})
            if path == '/api/logout' and self.command == 'POST':
                self.send_response(200)
                self.security_headers()
                self.send_header('Set-Cookie', 'tiho_session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0')
                self.send_header('Content-Length', '2')
                self.end_headers()
                self.wfile.write(b'{}')
                return
            if path == '/api/recordings' and self.command == 'POST':
                size = int(self.headers.get('Content-Length','0'))
                if not 0 < size <= LIMIT or self.headers.get('Transfer-Encoding'):
                    self.close_connection = True
                    return self.reply(413, {'error': 'Принимаются непустые аудиофайлы до 100 МБ.'})
                name = unquote(self.headers.get('X-Filename', 'Аудиозапись'))
                fd, temporary = tempfile.mkstemp(dir=self.server.store.temp, suffix='.upload')
                try:
                    with os.fdopen(fd,'wb') as stream:
                        remaining = size
                        while remaining:
                            chunk = self.rfile.read(min(remaining, 1024*1024))
                            if not chunk:
                                raise ValueError('Загрузка прервалась.')
                            stream.write(chunk)
                            remaining -= len(chunk)
                    row, duplicate = self.server.store.ingest(temporary, name)
                    self.server.worker.wakeup.set()
                    return self.reply(200 if duplicate else 201, {'recording': row, 'duplicate': duplicate})
                finally:
                    Path(temporary).unlink(missing_ok=True)
            match = re.fullmatch(r'/api/recordings/([0-9a-f]{32})(?:/(trash|restore|cancel|retry|tasks))?', path)
            if not match:
                self.close_connection = True
                return self.reply(404, {'error': 'Действие не найдено.'})
            ident, action = match.groups()
            if self.command == 'PATCH' and not action:
                return self.reply(200, self.server.store.patch(ident, self.read_json()))
            if self.command == 'POST' and action == 'tasks':
                value = self.read_json()
                return self.reply(200, self.server.store.update_task(ident, value.get('id'), {k:v for k,v in value.items() if k != 'id'}))
            if self.command == 'POST' and action in {'trash','restore','cancel','retry'}:
                value = self.read_json()
                row = self.server.store.action(ident, action)
                if action in {'trash','cancel'}:
                    self.server.worker.cancel(ident)
                if action == 'retry':
                    self.server.worker.wakeup.set()
                return self.reply(200, row)
            self.reply(405, {'error': 'Метод не поддерживается.'})
        except (ValueError, KeyError, json.JSONDecodeError):
            self.close_connection = True
            self.reply(400, {'error': 'Действие недоступно. Проверь состояние записи и введённые данные.'})
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass
        except Exception:
            self.reply(500, {'error': 'Операция не завершена. Обнови архив перед повтором.'})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8767)
    parser.add_argument('--data')
    parser.add_argument('--no-worker', action='store_true')
    args = parser.parse_args()
    os.umask(0o077)
    store = Store(args.data)
    lock = (store.data / 'server.lock').open('a')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit('Приложение уже запущено.')
    worker = Worker(store)
    server = Service((args.host,args.port),store,worker)
    if not args.no_worker:
        worker.start()
    print(f'Tiho ready at http://127.0.0.1:{server.server_port}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        worker.stop()


if __name__ == '__main__':
    main()
