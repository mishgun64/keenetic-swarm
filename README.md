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
    DNS, AllowedIPs) с генерацией ключей Curve25519/X25519 локально на control_node;
  - создание сервера из готовой конфигурации `.conf` (файлом или вставкой
    текста): разбираются `[Interface]` (PrivateKey, Address, ListenPort) и
    секции `[Peer]` (PublicKey, PresharedKey, AllowedIPs, комментарий как имя
    пира);
  - добавление конфигураций клиентов `.conf` (одной или нескольких, файлами
    или вставкой текста): конфигурации сопоставляются с пирами по публичному
    ключу (при совпадении обновляются приватный ключ, AllowedIP, PresharedKey
    и Keepalive), а для отсутствующего пира создаётся новый; после этого для
    пира доступны скачивание `.conf` и QR-код; сервер применяется на роутере;
  - управление пирами: добавление (авто-выделение IP из сети сервера,
    PresharedKey, PersistentKeepalive), редактирование (имя, AllowedIP,
    PersistentKeepalive, PresharedKey), удаление, таблица пиров;
  - скачивание `.conf` пира и сервера, QR-код клиентского подключения;
  - кнопка **«Применить на роутере»**: сервер (интерфейс, ключ, порт,
    адрес, пиры, NAT, up) отправляется на выбранный роутер. До нажатия
    «Применить» изменения хранятся только локально и помечаются как
    неприменённые;
  - при удалении сервера в приложении его интерфейс удаляется и с роутера
    (если роутер недоступен, локальный сервер не удаляется, чтобы не
    оставить «осиротевший» интерфейс);
  - существующие интерфейсы на роутере не удаляются: при первом
    применении сервера проверяется список интерфейсов и выбирается
    свободное имя (`WireguardN`), а при повторном применении обновляется
    созданный приложением интерфейс;
  - пересекающиеся подсети у серверов одного роутера запрещены, а если
    применение нового интерфейса всё же завершилось ошибкой, созданный
    интерфейс автоматически удаляется с роутера (без «осиротевших»
    интерфейсов).
- **Клиенты AmneziaWG 3.1 (подключения роутеров)**:
  - вкладка **«Клиенты AmneziaWG 3.1»** показывает только роутеры: роутер
    выбирается в выпадающем списке, на странице отображается карточка
    только выбранного роутера;
  - для каждого роутера можно задать два конфига пира с удалённых
    VPN-серверов из вкладки **«Серверы AmneziaWG 3.1»** — основной и
    резервный (список доступных пиров подтягивается из кэшированного
    состояния серверов и обновляется кнопкой **«Обновить список пиров»**);
  - конфиги сохраняются для роутера локально; при включённом подключении
    выбранный конфиг сразу импортируется на роутер (описание интерфейса
    и имя пира — `<сервер> / <клиент>`);
  - перед установкой конфига проверяется версия прошивки роутера (кнопка
    **«Запросить прошивку»** во вкладках «Роутеры» и «Клиенты AmneziaWG 3.1»):
    роутерам с прошивкой ниже 5.2 установка конфигурации AmneziaWG запрещена;
  - кнопка **«Переключить на резервный конфиг»** / **«Переключить обратно
    на основной конфиг»** применяет соответствующий конфиг на роутере и
    заново применяет выбранные списки доменов через новый интерфейс;
  - переключатель на карточке роутера включает/выключает подключение:
    при включении конфиг импортируется, включается `ip global auto` и
    интерфейс поднимается; при выключении интерфейс деактивируется
    (`up=false`), а не удаляется;
  - для каждого роутера можно отметить галочками списки доменов, DNS-маршруты
    которых нужно применить через интерфейс AmneziaWG этого роутера;
    выбор сохраняется локально, на роутер маршруты отправляются по кнопке
    **«Применить маршруты»**;
  - кнопка **«Убрать подключение»** удаляет интерфейс с роутера, очищает
    DNS-маршруты и локальный конфиг.
- **Серверы AmneziaWG 3.1 (удалённые VPN-серверы)**:
  - отдельная вкладка **«Серверы AmneziaWG 3.1»** для физических/облачных
    серверов, где AmneziaWG 3.1 установлен скриптом
    `bivlked/amneziawg-installer`;
  - добавление сервера по SSH (адрес, порт, пользователь, пароль или
    приватный ключ); при добавлении приложение устанавливает на сервер
    бэкенд `/usr/local/sbin/keenetic-awg-backend` и проверяет установку
    AmneziaWG;
  - получение текущего состояния: статус `awg-quick@awg0`, интерфейс,
    версия модуля и протокола, порт, список клиентов, статистика трафика,
    handshake, сроки действия;
  - управление через `/root/awg/manage_amneziawg.sh`: добавление и удаление
    клиентов (срок, индивидуальные AllowedIPs, PSK), regen, переименование,
    изменение срока и параметров, перезапуск сервиса, смена порта,
    `exit-ip`, `block-ru`, резервное копирование, скачивание `.conf` и QR;
  - дополнительно: редактирование `AllowedIPs` пиров напрямую в
    `/etc/amnezia/amneziawg/awg0.conf` с валидацией CIDR и применением к
    работающему интерфейсу через `awg syncconf` (с откатом файла при ошибке).
- **Списки доменов**:
  - общая вкладка со списками доменов; при первом запуске (и по кнопке
    **«Восстановить по умолчанию»**) списки скачиваются из
    `mishgun64/keenetic-entware-tools/domain-lists`;
  - списки можно редактировать, удалять и добавлять свои (домены,
    IPv4/IPv6-адреса и подсети, по одной записи на строку);
  - на роутере по спискам создаются группы объектов `object-group fqdn` и
    DNS-маршруты `dns-proxy route object-group ... <интерфейс> auto`
    («Маршруты DNS» в Keenetic), поэтому через AmneziaWG идёт только трафик
    доменов из выбранных списков.
- **Группы роутеров**:
  - создание/редактирование групп, выбор роутеров;
  - общие настройки: отключить IPv6 для всех интерфейсов; игнорировать
    DNS интернет-провайдера; DoH-серверы (Google, Cloudflare, Quad9 —
    один или несколько);
  - кнопка **«Применить»** отправляет настройки на все роутеры группы.
    При применении DoH все ранее установленные DoH-серверы на роутере
    удаляются (`no dns-proxy https upstream`), затем добавляются только
    выбранные.
- **Отложенное применение (расписание)**:
  - применение настроек и операций можно запланировать на указанные дату и
    время (в локальном часовом поясе браузера, на сервере хранится UTC);
  - поддерживаются: общие настройки группы, применение WireGuard-сервера на
    роутере, переключение основного/резервного конфига AmneziaWG, применение
    DNS-маршрутов AmneziaWG и включение/выключение подключения AmneziaWG;
  - для групп и WireGuard-серверов сохраняется снимок настроек на момент
    планирования, поэтому последующие правки не меняют запланированное
    применение;
  - задачи сохраняются в `scheduled-tasks.json` и выполняются фоновым
    планировщиком, в том числе после перезапуска приложения (просроченные
    задачи выполняются сразу); прерванные перезапуском задачи помечаются
    ошибкой;
  - во вкладке **«Расписание»** отображаются ожидающие и завершённые задачи,
    результат/ошибка по каждому роутеру, доступны отмена ожидающей задачи и
    удаление записи о завершённой.
- **Результаты операций**: по каждому роутеру показывается статус и
  вывод/ошибка; дополнительно всплывающие уведомления (тосты) сообщают об
  успехе или ошибке, не требуя прокрутки к блоку «Результат».
- **Интерфейс**: светлая и тёмная темы с переключателем в шапке (выбор
  сохраняется в браузере; без явного выбора тема следует за системной),
  закреплённая шапка с вкладками, индикатор выполнения операции и
  запоминание активной вкладки между перезагрузками страницы.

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
- `amnezia/router-clients.json` — профили клиентов AmneziaWG 3.1 по
  роутерам (выбранный сервер/пир, состояние подключения, списки доменов);
  при первом запуске автоматически мигрирует старые назначения из
  `amnezia/servers.json`;
- `amnezia/client-configs/<router_id>.conf` — выбранные конфиги пиров для
  роутеров (с приватными ключами);
- `amnezia/servers.json` и `amnezia/configs/` — устаревший формат серверов
  (оставлен для обратной совместимости и миграции);
- `awg-remote/servers.json` — добавленные удалённые VPN-серверы AmneziaWG 3.1
  (SSH-параметры и пароли/признак ключа);
- `awg-remote/keys/<server_id>.key` — приватные SSH-ключи (0600);
- `awg-remote/known_hosts` — известные SSH host-ключи;
- `groups.json` — группы роутеров и их общие настройки;
- `domain-lists.json` — общие списки доменов (загруженные по умолчанию и
  добавленные пользователем);
- `scheduled-tasks.json` — отложенные задачи, их снимки настроек и результаты
  выполнения.

Список `/api/state` не возвращает пароли роутеров и приватные ключи.
Приватные ключи входят только в явно скачиваемые `.conf` (под Basic Auth).

## HTTP API

Все `/api/*` требуют Basic Auth.

| Метод | Путь | Назначение |
|---|---|---|
| GET | `/` | веб-интерфейс |
| GET | `/healthz` | `200 ok` (без auth) |
| GET | `/api/state` | роутеры, WG-серверы, AmneziaWG-серверы, группы, списки доменов, список DoH |
| POST | `/api/routers` | `{ip, name?, login, password}` |
| DELETE | `/api/routers/<id>` | удалить роутер и связанные локальные данные |
| POST | `/api/routers/<id>/firmware` | запросить у роутера версию прошивки (RCI `show version`), версия кешируется в роутере |
| GET | `/api/routers/<id>/wg-servers` | список WireGuard-серверов роутера |
| POST | `/api/routers/<id>/wg-servers/generate` | создать сервер генератором `{display_name, address, listen_port, endpoint, dns?, allowed_ips?}` |
| POST | `/api/routers/<id>/wg-servers/import` | создать сервер из конфигурации `.conf` `{content, display_name?, filename?, endpoint, dns?, allowed_ips?}` |
| GET | `/api/routers/<id>/wg-servers/<sid>` | получить сервер |
| POST | `/api/routers/<id>/wg-servers/<sid>/settings` | сохранить настройки сервера локально, включая `display_name` |
| DELETE | `/api/routers/<id>/wg-servers/<sid>` | удалить сервер и его интерфейс на роутере |
| POST | `/api/routers/<id>/wg-servers/<sid>/peers` | добавить пира `{name, allowed_ip?, persistent_keepalive?, use_preshared_key?}` |
| POST | `/api/routers/<id>/wg-servers/<sid>/peers/<pid>/settings` | изменить пира `{name?, allowed_ip?, persistent_keepalive?, use_preshared_key?}` |
| POST | `/api/routers/<id>/wg-servers/<sid>/peer-configs` | добавить конфигурации клиентов `{configs: [{content, filename?}, ...]}` или `{content, filename?}` |
| DELETE | `/api/routers/<id>/wg-servers/<sid>/peers/<pid>` | удалить пира |
| GET | `/api/routers/<id>/wg-servers/<sid>/peers/<pid>/config` | скачать `.conf` пира |
| GET | `/api/routers/<id>/wg-servers/<sid>/config` | скачать `.conf` сервера |
| POST | `/api/routers/<id>/wg-servers/<sid>/apply` | применить сервер на роутере |
| GET | `/api/amnezia/clients` | профили клиентов AmneziaWG 3.1 по роутерам |
| GET | `/api/amnezia/peer-options` | кэшированный список доступных пиров с VPN-серверов |
| POST | `/api/amnezia/peer-options/refresh` | обновить список пиров с VPN-серверов |
| POST | `/api/amnezia/clients/<rid>/peer` | выбрать конфиг пира для роутера `{server_id, client_name, slot?}` (`primary`/`backup`) |
| POST | `/api/amnezia/clients/<rid>/switch` | переключить основной/резервный конфиг с применением списков доменов `{slot?}` |
| DELETE | `/api/amnezia/clients/<rid>` | убрать подключение и интерфейс с роутера |
| POST | `/api/amnezia/clients/<rid>/toggle` | включить/выключить подключение `{enabled: true|false}` |
| POST | `/api/amnezia/clients/<rid>/domain-lists` | сохранить выбор списков доменов `{list_ids: [...]}` |
| POST | `/api/amnezia/clients/<rid>/domain-routes` | применить DNS-маршруты через интерфейс роутера `{list_ids?: [...]}` |
| GET | `/api/awg-servers` | список удалённых VPN-серверов AmneziaWG 3.1 |
| POST | `/api/awg-servers` | добавить VPN-сервер `{name, host, port, username, password?, private_key?}` и установить бэкенд |
| GET | `/api/awg-servers/<id>` | метаданные VPN-сервера |
| DELETE | `/api/awg-servers/<id>` | удалить VPN-сервер из приложения (бэкенд на сервере остаётся) |
| POST | `/api/awg-servers/<id>/install` | установить/обновить бэкенд и проверить AmneziaWG |
| GET | `/api/awg-servers/<id>/status` | текущее состояние, клиенты, статистика, пиры и AllowedIPs |
| POST | `/api/awg-servers/<id>/clients` | добавить клиента `{name, expires?, allowed_ips?, psk?}` |
| DELETE | `/api/awg-servers/<id>/clients/<name>` | удалить клиента |
| POST | `/api/awg-servers/<id>/clients/<name>/regen` | перегенерировать файлы/QR клиента |
| POST | `/api/awg-servers/<id>/clients/<name>/expiry` | срок клиента `{action: show|set|extend|clear, duration?}` |
| POST | `/api/awg-servers/<id>/clients/<name>/rename` | переименовать клиента `{new_name}` |
| POST | `/api/awg-servers/<id>/clients/<name>/modify` | изменить параметр `{param, value}` |
| GET | `/api/awg-servers/<id>/clients/<name>/config` | скачать `.conf` клиента |
| GET | `/api/awg-servers/<id>/clients/<name>/vpnuri` | скачать `vpn://` URI клиента |
| POST | `/api/awg-servers/<id>/peers/allowed-ips` | изменить `AllowedIPs` пира в `awg0.conf` `{peer_name?, peer_public_key?, allowed_ips}` |
| POST | `/api/awg-servers/<id>/restart` | перезапустить `awg-quick@awg0` |
| POST | `/api/awg-servers/<id>/port` | сменить UDP-порт `{port}` |
| POST | `/api/awg-servers/<id>/exit-ip` | изменить адрес выхода `{value}` (`IPv4` или `off`) |
| POST | `/api/awg-servers/<id>/block-ru` | управление `block-ru` `{action: status|on|off|update}` |
| POST | `/api/awg-servers/<id>/backup` | создать резервную копию на VPN-сервере |
| GET | `/api/domain-lists` | список общих списков доменов |
| POST | `/api/domain-lists` | создать свой список `{name, description?, domains}` |
| POST | `/api/domain-lists/<id>` | изменить список `{name?, description?, domains?}` |
| DELETE | `/api/domain-lists/<id>` | удалить список |
| POST | `/api/domain-lists/restore-defaults` | восстановить списки по умолчанию из GitHub |
| POST | `/api/groups` | создать группу `{name, router_ids, settings}` |
| POST | `/api/groups/<gid>` | обновить группу |
| DELETE | `/api/groups/<gid>` | удалить группу |
| POST | `/api/groups/<gid>/apply` | применить настройки группы к роутерам |
| GET | `/api/scheduled-tasks` | список отложенных задач и их статусов |
| POST | `/api/scheduled-tasks` | запланировать операцию `{action, run_at, payload}` |
| DELETE | `/api/scheduled-tasks/<id>` | отменить ожидающую или удалить завершённую задачу |

Формат отложенной задачи:

```json
{
  "action": "group_apply",
  "run_at": "2026-12-31T21:00:00Z",
  "payload": {"group_id": "0123456789ab"}
}
```

Действия `action`: `group_apply` (`payload: {group_id}`), `wg_apply`
(`payload: {router_id, server_id}`), `amnezia_client_switch`
(`payload: {router_id, slot?}`), `amnezia_client_routes`
(`payload: {router_id, list_ids?}`), `amnezia_client_toggle`
(`payload: {router_id, enabled}`). `run_at` — дата и время в ISO 8601; если
часовой пояс не указан, время считается UTC. Дата и время должны быть в
будущем. Отменить можно только задачу в статусе `pending`; задача в статусе
`running` не отменяется.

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
на control_node (192.168.2.200), собирает образ локально и монтирует `/data`
как volume. Порт 30143 закрыт nftables (только Traefik), снаружи —
`https://swarm.mishgun.com` (TLS + CrowdSec + IP-allowlist + Basic Auth).

CI — Woodpecker (`.woodpecker/keenetic_config.yml`): push в `main` с изменениями
приложения автоматически запускает деплой через роль `keenetic/config`. Ручной
запуск: `PIPELINE=keenetic/config`, `ROLE=keenetic/config`, `TARGET=control_node`
(в репозитории `mishgun64/keenetic-swarm`; приложение перенесено с LXC 149 на control).

## Требования к роутеру

- Установлен компонент **WireGuard VPN** в KeeneticOS.
- Для AmneziaWG 3.1 — прошивка KeeneticOS 5.2 или новее
  (AWG-параметры конфига обрабатываются роутером при импорте; на более
  старых прошивках установка конфигурации AmneziaWG запрещена).
- Для управления удалёнными серверами AmneziaWG 3.1 — SSH-доступ к ним
  (по ключу или паролю), установленный `amneziawg-installer` (скрипт
  `/root/awg/manage_amneziawg.sh` и конфиг
  `/etc/amnezia/amneziawg/awg0.conf`); в контейнере установлен
  `openssh-client` и загружается модуль `awg_agent.py` (удалённый бэкенд).
- Для DoH — установленный компонент DNS-over-HTTPS (`dns-https`).
- Доступен локальный API/веб-интерфейс по `http://<ip>` для администратора.
