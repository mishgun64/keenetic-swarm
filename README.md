# keenetic-swarm

Веб-интерфейс для управления роутерами Keenetic через HTTP RCI API роутера
(challenge/response-аутентификация). Приложение — один Python-процесс без
pip-зависимостей (только stdlib), упакованный в Docker-образ.

## Возможности

- **Роутеры**: добавление по IP (логин/пароль администратора Keenetic),
  удаление. При удалении роутера связанные с ним локальные настройки,
  конфиги AmneziaWG и назначения в группах очищаются.
- **WireGuard-серверы роутеров**:
  - у каждого роутера может быть несколько WireGuard-серверов;
  - сначала в интерфейсе выбирается роутер, затем показывается список его
    серверов и открываются настройки выбранного сервера;
  - у каждого сервера есть отображаемое в веб-интерфейсе название (не
    техническое имя интерфейса); техническое имя интерфейса на роутере
    подбирается автоматически и в веб-интерфейсе не показывается;
  - генератор нового сервера (название, Address, ListenPort, Endpoint,
    DNS, AllowedIPs) с генерацией ключей Curve25519/X25519 локально на LXC;
  - управление пирами: добавление (авто-выделение IP из сети сервера,
    PresharedKey, PersistentKeepalive), удаление, таблица пиров;
  - скачивание `.conf` пира и сервера, QR-код клиентского подключения;
  - кнопка **«Применить на роутере»**: сервер (интерфейс, ключ, порт,
    адрес, пиры, NAT, up) отправляется на выбранный роутер. До нажатия
    «Применить» изменения хранятся только локально и помечаются как
    неприменённые;
  - существующие интерфейсы на роутере не удаляются: при первом
    применении сервера проверяется список интерфейсов и выбирается
    свободное имя (`WireguardN`), а при повторном применении обновляется
    созданный приложением интерфейс;
  - пересекающиеся подсети у серверов одного роутера запрещены, а если
    применение нового интерфейса всё же завершилось ошибкой, созданный
    интерфейс автоматически удаляется с роутера (без «осиротевших»
    интерфейсов).
- **Серверы AmneziaWG 3.1 (удалённые VPN-серверы)**:
  - отдельная вкладка; добавляются серверы с именами (например `public`,
    `private`, `reserve`);
  - для каждого сервера назначаются роутеры из числа добавленных;
  - для каждого роутера загружается отдельный файл конфигурации
    `*.conf` (поддерживаются параметры AmneziaWG 3.1 — конфиг
    импортируется на роутер целиком);
  - имя подключения (описание интерфейса) и имя пира (comment пира) на
    роутере задаются из названия сервера;
  - переключатель сервера включает/выключает подключение на всех
    назначенных роутерах (при включении конфиг импортируется, включается
    `ip global auto` и интерфейс поднимается; при выключении интерфейс
    удаляется). Если при включении часть роутеров не применилась,
    успешно применённые откатываются.
- **Группы роутеров**:
  - создание/редактирование групп, выбор роутеров;
  - общие настройки: отключить IPv6 для всех интерфейсов; игнорировать
    DNS интернет-провайдера; DoH-серверы (Google, Cloudflare, Quad9 —
    один или несколько);
  - кнопка **«Применить»** отправляет настройки на все роутеры группы.
    При применении DoH все ранее установленные DoH-серверы на роутере
    удаляются (`no dns-proxy https upstream`), затем добавляются только
    выбранные.
- **Результаты операций**: по каждому роутеру показывается статус и
  вывод/ошибка.

HTTP Basic Auth обязателен: `KEENETIC_UI_USER` / `KEENETIC_UI_PASSWORD`.
Эндпоинт `/healthz` доступен без авторизации (Docker HEALTHCHECK).

## Переменные окружения

| Переменная | По умолчанию | Описание |
|---|---|---|
| `KEENETIC_UI_BIND` | `0.0.0.0` | адрес прослушивания HTTP |
| `KEENETIC_UI_PORT` | `8080` | порт HTTP |
| `KEENETIC_UI_USER` | — | логин Basic Auth (обязателен) |
| `KEENETIC_UI_PASSWORD` | — | пароль Basic Auth (обязателен) |
| `KEENETIC_DATA_DIR` | `/data` | каталог состояния |

Файлы состояния (права 0600, каталоги 0700):

- `routers.json` — роутеры с логинами/паролями;
- `wg-servers/<router_id>.json` — список WireGuard-серверов конкретного
  роутера, их ключи и ключи пиров (старый формат с одним сервером
  автоматически мигрирует при чтении);
- `amnezia/servers.json` — серверы AmneziaWG 3.1, назначения роутеров,
  состояние переключателя;
- `amnezia/configs/<server_id>/<router_id>.conf` — загруженные конфиги
  AmneziaWG (с приватными ключами);
- `groups.json` — группы роутеров и их общие настройки.

Список `/api/state` не возвращает пароли роутеров и приватные ключи.
Приватные ключи входят только в явно скачиваемые `.conf` (под Basic Auth).

## HTTP API

Все `/api/*` требуют Basic Auth.

| Метод | Путь | Назначение |
|---|---|---|
| GET | `/` | веб-интерфейс |
| GET | `/healthz` | `200 ok` (без auth) |
| GET | `/api/state` | роутеры, WG-серверы, AmneziaWG-серверы, группы, список DoH |
| POST | `/api/routers` | `{ip, name?, login, password}` |
| DELETE | `/api/routers/<id>` | удалить роутер и связанные локальные данные |
| GET | `/api/routers/<id>/wg-servers` | список WireGuard-серверов роутера |
| POST | `/api/routers/<id>/wg-servers/generate` | создать сервер генератором `{display_name, address, listen_port, endpoint, dns?, allowed_ips?}` |
| GET | `/api/routers/<id>/wg-servers/<sid>` | получить сервер |
| POST | `/api/routers/<id>/wg-servers/<sid>/settings` | сохранить настройки сервера локально, включая `display_name` |
| DELETE | `/api/routers/<id>/wg-servers/<sid>` | удалить локальные настройки сервера |
| POST | `/api/routers/<id>/wg-servers/<sid>/peers` | добавить пира `{name, allowed_ip?, persistent_keepalive?, use_preshared_key?}` |
| DELETE | `/api/routers/<id>/wg-servers/<sid>/peers/<pid>` | удалить пира |
| GET | `/api/routers/<id>/wg-servers/<sid>/peers/<pid>/config` | скачать `.conf` пира |
| GET | `/api/routers/<id>/wg-servers/<sid>/config` | скачать `.conf` сервера |
| POST | `/api/routers/<id>/wg-servers/<sid>/apply` | применить сервер на роутере |
| POST | `/api/amnezia/servers` | добавить сервер `{name, router_ids?}` |
| DELETE | `/api/amnezia/servers/<sid>` | удалить сервер (при включённом — снять с роутеров) |
| POST | `/api/amnezia/servers/<sid>/routers` | назначить роутер `{router_id}` |
| DELETE | `/api/amnezia/servers/<sid>/routers/<rid>` | убрать роутер |
| POST | `/api/amnezia/servers/<sid>/routers/<rid>/config` | загрузить `.conf` `{content, filename?}` |
| POST | `/api/amnezia/servers/<sid>/toggle` | включить/выключить `{enabled: true|false}` |
| POST | `/api/groups` | создать группу `{name, router_ids, settings}` |
| POST | `/api/groups/<gid>` | обновить группу |
| DELETE | `/api/groups/<gid>` | удалить группу |
| POST | `/api/groups/<gid>/apply` | применить настройки группы к роутерам |

Формат `settings` группы:

```json
{
  "disable_ipv6": true,
  "ignore_isp_dns": true,
  "doh_servers": [
    "https://dns.google/dns-query",
    "https://mozilla.cloudflare-dns.com/dns-query",
    "https://dns.quad9.net/dns-query"
  ]
}
```

## Сборка и запуск

```bash
docker build -t keenetic-swarm:latest .
docker run --rm -p 127.0.0.1:30143:8080 \
  -e KEENETIC_UI_USER=admin \
  -e KEENETIC_UI_PASSWORD='длинный-пароль' \
  -v "$PWD/data:/data" \
  keenetic-swarm:latest
```

В домашней инфраструктуре образ и контейнер разворачивает Ansible-роль
`keenetic/config` из репозитория `mishgun64/pve`: роль клонирует этот репозиторий
на LXC, собирает образ локально и монтирует `/data` как volume.

CI — Woodpecker (`.woodpecker/keenetic_config.yml`): push в `main` с изменениями
приложения автоматически запускает деплой через роль `keenetic/config`. Ручной
запуск: `PIPELINE=keenetic/config`, `ROLE=keenetic/config`, `TARGET=keenetic_lxc`
(в репозитории `mishgun64/keenetic-swarm`).

## Требования к роутеру

- Установлен компонент **WireGuard VPN** в KeeneticOS.
- Для AmneziaWG 3.1 — прошивка KeeneticOS с поддержкой AmneziaWG
  (AWG-параметры конфига обрабатываются роутером при импорте).
- Для DoH — установленный компонент DNS-over-HTTPS (`dns-https`).
- Доступен локальный API/веб-интерфейс по `http://<ip>` для администратора.
