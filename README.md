# keenetic-swarm

Веб-интерфейс для управления роутерами Keenetic через
[gokeenapi](https://github.com/Noksa/gokeenapi).

Приложение — один Python-процесс без pip-зависимостей (только stdlib), упакованный
в Docker-образ. Бинарник `gokeenapi` копируется в образ из официального образа
`noksa/gokeenapi` (версия пинится аргументом сборки `GOKEENAPI_IMAGE`).

## Возможности

- **Роутеры**: добавление по IP (логин/пароль администратора Keenetic), удаление.
- **WireGuard-конфиги** (`.conf`): загрузка, список (без приватных ключей),
  удаление; файлы хранятся в `/data/wg/` (права 0600).
- **Генератор WireGuard-конфигов**: создаёт клиентский `.conf` (Address, DNS,
  PublicKey/PresharedKey сервера, Endpoint, AllowedIPs, PersistentKeepalive).
  Пара ключей Curve25519/X25519 генерируется случайно на LXC на чистом Python
  (stdlib); приватный ключ остаётся в файле, а публичный ключ клиента
  показывается в таблице для добавления в `[Peer]` на VPN-сервере.
- **Добавить WireGuard-подключение**: выбранный `.conf` и (необязательно) имя
  интерфейса → `gokeenapi add-awg` на одном роутере или на всех сразу.
- **Удалить WireGuard-подключение**: ID интерфейса (например `Wireguard0`) →
  `gokeenapi exec interface <id> down` и `gokeenapi exec no interface <id>`
  (отдельной команды удаления WG в gokeenapi нет).
- **Интерфейсы роутера**: `gokeenapi show-interfaces --type Wireguard`.
- **Цель применения**: конкретный роутер или «Все роутеры»; результат
  возвращается по каждому роутеру.

HTTP Basic Auth обязателен: `KEENETIC_UI_USER` / `KEENETIC_UI_PASSWORD`.
Эндпоинт `/healthz` доступен без авторизации (Docker HEALTHCHECK).

## Переменные окружения

| Переменная | По умолчанию | Описание |
|---|---|---|
| `KEENETIC_UI_BIND` | `0.0.0.0` | адрес прослушивания HTTP |
| `KEENETIC_UI_PORT` | `8080` | порт HTTP |
| `KEENETIC_UI_USER` | — | логин Basic Auth (обязателен) |
| `KEENETIC_UI_PASSWORD` | — | пароль Basic Auth (обязателен) |
| `KEENETIC_DATA_DIR` | `/data` | каталог состояния (`routers.json`, `wg/`, `tmp/`, `gokeenapi/`) |
| `GOKEENAPI_BIN` | `gokeenapi` | путь к бинарнику gokeenapi |

`routers.json` содержит логины/пароли роутеров (0600), `wg/*.conf` — приватные
ключи WireGuard (0600). В API/UI пароли и приватные ключи не возвращаются.

## HTTP API

Все `/api/*` требуют Basic Auth.

| Метод | Путь | Назначение |
|---|---|---|
| GET | `/` | веб-интерфейс |
| GET | `/healthz` | `200 ok` (без auth) |
| GET | `/api/state` | роутеры (без паролей) и WG-конфиги |
| POST | `/api/routers` | `{ip, name?, login, password}` |
| DELETE | `/api/routers/<id>` | удалить роутер |
| POST | `/api/configs` | `{name?, content}` — загрузить `.conf` |
| POST | `/api/configs/generate` | `{name?, address, dns?, peer_public_key, preshared_key?, endpoint, allowed_ips?, persistent_keepalive?}` — сгенерировать `.conf` |
| DELETE | `/api/configs/<name>` | удалить `.conf` |
| GET | `/api/routers/<id>/interfaces?type=Wireguard` | список интерфейсов |
| POST | `/api/actions/add-wg` | `{router: "all"\|<id>, config, interface_name?}` |
| POST | `/api/actions/delete-wg` | `{router: "all"\|<id>, interface_id}` |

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
- Доступен локальный API/веб-интерфейс по `http://<ip>` для администратора.
