# Подключение нативного клиента

`POST /api/mobile/pair`, JSON `{ "code": "12345678" }`, заголовок `X-Tiho-Client: native`, без Origin и Sec-Fetch-Site. Код создаётся в браузере на самом компьютере (`GET /api/pairing`), действует10минут и используется один раз. После5неверных попыток адрес блокируется на5минут. Успех возвращает `token` и `expires_in:604800`.

Последующие запросы: `Authorization: Bearer <token>` и `X-Tiho-Client:native`. Это заголовки, не URL; токен не логируется. GET/Range аудио также требует их. При наличии браузерного Origin/Sec-Fetch исключение для нативных изменений не применяется; браузер продолжает использовать HttpOnly/SameSite=Strict cookie и точное совпадение Origin. Host допускается только localhost или адрес текущей локальной сети. CORS не включён.

Хранить токен только в SecureStore, удалить при выходе. Срок7дней; сервер пока не предоставляет индивидуальную немедленную ревокацию устройства. Смена приватного server session.key отзывает все сеансы; автоматически это не выполняется.

Основные маршруты:

- GET `/api/recordings?q=…&trash=0|1`, возвращает `recordings`.
- GET `/api/recordings/<id>`, включает transcript/analysis.
- POST `/api/recordings` — исходные байты, `Content-Length` до100МБ, `X-Filename` с encodeURIComponent, MIME в Content-Type. Multipart/chunked не поддерживается. Native использует foreground binary uploadAsync; реальная передача с устройства ещё проверяется.
- PATCH `/api/recordings/<id>` — title/category/favorite.
- POST `/api/recordings/<id>/tasks` — id/text/due_hint/confirmed. Не является выполнением задачи.
- POST `/api/recordings/<id>/trash|restore|cancel|retry`, JSON `{}`.
- GET `/api/recordings/<id>/audio` — WAV/Range; `/original` — исходник.
- GET `/api/recordings/<id>/export?section=summary|transcript|ideas|tasks|all&format=txt|md`.

Ошибки не содержат расшифровок. Никаких внешних отправок по содержимому записи.
