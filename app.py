#!/usr/bin/env python3
"""Keenetic Swarm — веб-интерфейс управления роутерами Keenetic.

Возможности:
  * добавление/удаление роутеров (IP, логин/пароль администратора);
  * несколько WireGuard-серверов для каждого роутера: генератор нового
    сервера, отображаемое название сервера в веб-интерфейсе, редактирование
    настроек, пиры (добавление/удаление), выгрузка .conf, QR-код клиентского
    конфига, применение конфигурации на выбранном роутере по кнопке
    «Применить»;
  * серверы AmneziaWG 3.1 (VPN-подключения к удалённым серверам):
    добавление серверов, назначение роутеров, отдельный .conf для каждого
    роутера, имя подключения и имя пира из названия сервера, переключатель
    включения/выключения подключения на назначенных роутерах;
  * удалённые серверы AmneziaWG 3.1 (вкладка «Серверы AmneziaWG 3.1»):
    добавление по SSH, установка на VPN-сервер бэкенда awg_agent.py,
    получение состояния и управление через manage_amneziawg.sh, а также
    редактирование AllowedIPs пиров в /etc/amnezia/amneziawg/awg0.conf;
  * группы роутеров с общими настройками: отключение IPv6 на всех
    интерфейсах, игнорирование DNS-серверов провайдера, замена всех DoH-
    серверов на выбранные (Google / Cloudflare / Quad9);
  * общие списки доменов (по умолчанию из GitHub) и DNS-маршруты через
    интерфейс AmneziaWG: для каждого роутера можно включить или отключить
    маршрут списка, применение выполняется по кнопке.

Все операции с роутерами выполняются через локальный HTTP RCI API Keenetic
(аутентификация challenge/response). Приложение слушает HTTP (за nftables/PVE
firewall, только LAN) и требует HTTP Basic Auth: KEENETIC_UI_USER /
KEENETIC_UI_PASSWORD.

Основные эндпоинты:
  GET    /                                   веб-интерфейс
  GET    /healthz                            200 OK (Docker HEALTHCHECK, без auth)
  GET    /api/state                          всё состояние (без секретов)
  POST   /api/routers                        добавить роутер {ip, name?, login, password}
  POST   /api/routers/<id>                   изменить роутер {ip, name?, login, password?}
  DELETE /api/routers/<id>                   удалить роутер
  POST   /api/routers/<id>/firmware          запросить и закешировать версию прошивки роутера
  GET    /api/routers/<id>/wg-servers        список серверов роутера
  POST   /api/routers/<id>/wg-servers/generate  создать сервер генератором
  POST   /api/routers/<id>/wg-servers/import    создать сервер из конфигурации (.conf)
  GET    /api/routers/<id>/wg-servers/<sid>  один сервер
  POST   /api/routers/<id>/wg-servers/<sid>/settings  сохранить настройки сервера (локально)
  DELETE /api/routers/<id>/wg-servers/<sid>  удалить сервер и его интерфейс на роутере
  POST   /api/routers/<id>/wg-servers/<sid>/peers   добавить пира
  POST   /api/routers/<id>/wg-servers/<sid>/peers/<pid>/settings  изменить пира
  POST   /api/routers/<id>/wg-servers/<sid>/peer-configs  добавить конфиги клиентов (.conf)
  DELETE /api/routers/<id>/wg-servers/<sid>/peers/<pid>
  GET    /api/routers/<id>/wg-servers/<sid>/peers/<pid>/config  скачать .conf пира
  GET    /api/routers/<id>/wg-servers/<sid>/config  скачать .conf сервера
  POST   /api/routers/<id>/wg-servers/<sid>/apply   применить сервер на роутере
  POST   /api/amnezia/servers                добавить сервер AmneziaWG {name, router_ids?}
  DELETE /api/amnezia/servers/<sid>          удалить сервер
  POST   /api/amnezia/servers/<sid>/routers  назначить роутер
  DELETE /api/amnezia/servers/<sid>/routers/<rid>
  POST   /api/amnezia/servers/<sid>/routers/<rid>/config  загрузить .conf (файл или текст)
  POST   /api/amnezia/servers/<sid>/toggle   включить/выключить на роутерах
  POST   /api/amnezia/servers/<sid>/routers/<rid>/domain-lists   выбор списков роутера
  POST   /api/amnezia/servers/<sid>/routers/<rid>/domain-lists/<lid>  изменить домены списка для роутера
  DELETE /api/amnezia/servers/<sid>/routers/<rid>/domain-lists/<lid>  сбросить изменения доменов роутера
  POST   /api/amnezia/servers/<sid>/routers/<rid>/domain-routes  применить DNS-маршруты
  POST   /api/amnezia/clients/<rid>/peer     выбрать основной/резервный конфиг пира
  POST   /api/amnezia/clients/<rid>/switch   переключить конфиг и применить списки доменов
  GET    /api/awg-servers                    удалённые серверы AmneziaWG 3.1
  POST   /api/awg-servers                    добавить VPN-сервер и установить бэкенд
  GET    /api/awg-servers/<id>/status        состояние VPN-сервера, клиенты, пиры
  POST   /api/awg-servers/<id>/clients       добавить клиента (manage add)
  DELETE /api/awg-servers/<id>/clients/<name>  удалить клиента (manage remove)
  POST   /api/awg-servers/<id>/peers/allowed-ips  изменить AllowedIPs пира в awg0.conf
  GET    /api/domain-lists                   общие списки доменов
  POST   /api/domain-lists                   добавить/изменить/удалить/восстановить списки
  POST   /api/groups                         создать группу
  POST   /api/groups/<gid>                   обновить группу
  DELETE /api/groups/<gid>                   удалить группу
  POST   /api/groups/<gid>/apply             применить общие настройки группы
  GET    /api/scheduled-tasks                отложенные операции и их статусы
  POST   /api/scheduled-tasks                запланировать применение {action, run_at, payload}
  DELETE /api/scheduled-tasks/<id>           отменить ожидающую или убрать завершённую задачу

Зависимостей Python нет — только stdlib.
"""

import base64
import copy
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

#------------------------------------Настройки------------------------------------

APP_VERSION = "2.6.1"
APP_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("KEENETIC_DATA_DIR", "/data"))
WG_SERVERS_DIR = DATA_DIR / "wg-servers"
AMNEZIA_DIR = DATA_DIR / "amnezia"
AMNEZIA_CONFIGS_DIR = AMNEZIA_DIR / "configs"
AMNEZIA_SERVERS_FILE = AMNEZIA_DIR / "servers.json"
AMNEZIA_CLIENTS_FILE = AMNEZIA_DIR / "router-clients.json"
AMNEZIA_CLIENT_CONFIGS_DIR = AMNEZIA_DIR / "client-configs"
AWG_REMOTE_DIR = DATA_DIR / "awg-remote"
AWG_REMOTE_SERVERS_FILE = AWG_REMOTE_DIR / "servers.json"
AWG_REMOTE_KEYS_DIR = AWG_REMOTE_DIR / "keys"
AWG_REMOTE_KNOWN_HOSTS = AWG_REMOTE_DIR / "known_hosts"
AWG_AGENT_SOURCE = APP_DIR / "awg_agent.py"
AWG_AGENT_REMOTE_PATH = "/usr/local/sbin/keenetic-awg-backend"
GROUPS_FILE = DATA_DIR / "groups.json"
ROUTERS_FILE = DATA_DIR / "routers.json"
DOMAIN_LISTS_FILE = DATA_DIR / "domain-lists.json"
SCHEDULED_TASKS_FILE = DATA_DIR / "scheduled-tasks.json"

UI_USER = os.environ.get("KEENETIC_UI_USER", "")
UI_PASSWORD = os.environ.get("KEENETIC_UI_PASSWORD", "")
BIND_ADDRESS = os.environ.get("KEENETIC_UI_BIND", "0.0.0.0")
BIND_PORT = int(os.environ.get("KEENETIC_UI_PORT", "8080"))

MAX_BODY_BYTES = 512 * 1024
MAX_CONF_BYTES = 256 * 1024
RCI_TIMEOUT = 15
RCI_SAVE_TIMEOUT = 35

# Минимальная версия прошивки KeeneticOS, на которой разрешено
# устанавливать конфиг AmneziaWG на роутер.
AMNEZIA_MIN_FIRMWARE = (5, 2)

CONF_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]{0,63}$")
ID_RE = re.compile(r"^[0-9a-f]{12}$")

DOH_SERVERS = [
    {"url": "https://dns.google/dns-query", "label": "Google"},
    {"url": "https://mozilla.cloudflare-dns.com/dns-query", "label": "Cloudflare"},
    {"url": "https://dns.quad9.net/dns-query", "label": "Quad9"},
]
DOH_URLS = [item["url"] for item in DOH_SERVERS]

DOMAIN_LISTS_SOURCE_URL = (
    "https://api.github.com/repos/mishgun64/keenetic-entware-tools/"
    "contents/domain-lists?ref=main"
)
DOMAIN_LISTS_PAGE_URL = (
    "https://github.com/mishgun64/keenetic-entware-tools/tree/main/domain-lists"
)
MAX_DOMAIN_LIST_ENTRIES = 50000

IPV4_ENTRY_RE = re.compile(r"^\d{1,3}(\.\d{1,3}){3}(/\d{1,2})?$")
IPV6_ENTRY_RE = re.compile(r"^[0-9a-f]*:[0-9a-f:\.]*(/\d{1,3})?$")
DOMAIN_ENTRY_RE = re.compile(r"^[a-z0-9]([a-z0-9\-\.]*[a-z0-9])?$")
DOMAIN_LIST_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")

# Операции с роутерами (сеть) — строго по одной.
OP_LOCK = threading.Lock()
STATE_LOCK = threading.Lock()
TASK_LOCK = threading.Lock()
COOKIE_LOCK = threading.Lock()
COOKIE_CACHE = {}
SCHEDULER_STOP = threading.Event()

logging.basicConfig(
    stream=sys.stderr,
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)

log = logging.getLogger("keenetic-swarm")


class ApiError(Exception):
    """Ошибка, которую можно безопасно показать пользователю."""

    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


class RciError(Exception):
    """Ошибка обращения к RCI API роутера."""


def now_iso():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_iso_mtime(path):
    try:
        return datetime.fromtimestamp(
            path.stat().st_mtime, timezone.utc
        ).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    except OSError:
        return ""


#------------------------------------Файловая система------------------------------------

def ensure_dirs():
    for path, mode in (
        (DATA_DIR, 0o750),
        (WG_SERVERS_DIR, 0o700),
        (AMNEZIA_DIR, 0o700),
        (AMNEZIA_CONFIGS_DIR, 0o700),
        (AMNEZIA_CLIENT_CONFIGS_DIR, 0o700),
        (AWG_REMOTE_DIR, 0o700),
        (AWG_REMOTE_KEYS_DIR, 0o700),
    ):
        path.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(path, mode)
        except OSError:
            pass
    if not ROUTERS_FILE.exists():
        save_routers([])
    if not AMNEZIA_SERVERS_FILE.exists():
        save_amnezia({"servers": []})
    migrate_legacy_amnezia_client_configs()
    if not AMNEZIA_CLIENTS_FILE.exists():
        save_amnezia_clients(migrate_amnezia_clients_store())
    if not AWG_REMOTE_SERVERS_FILE.exists():
        save_awg_remote_servers({"servers": []})
    if not GROUPS_FILE.exists():
        save_groups({"groups": []})
    if not DOMAIN_LISTS_FILE.exists():
        try:
            restore_default_domain_lists()
        except Exception as exc:  # noqa: BLE001
            log.warning(
                "Не удалось загрузить списки доменов по умолчанию из %s: %s",
                DOMAIN_LISTS_SOURCE_URL,
                exc,
            )
            save_domain_lists({"lists": [], "defaults_loaded_at": "", "source": DOMAIN_LISTS_PAGE_URL})
    if not SCHEDULED_TASKS_FILE.exists():
        save_scheduled_tasks({"tasks": []})


def atomic_write_text(path, text, mode=0o600):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=f".{path.name}-", suffix=".tmp", dir=str(path.parent))
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp_path, path)
        os.chmod(path, mode)
    finally:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)


def atomic_write_json(path, payload, mode=0o600):
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    atomic_write_text(path, text, mode=mode)


def load_json_file(path, default):
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        log.error("Повреждён %s — использую значение по умолчанию", path)
        return default


def safe_filename(value, fallback="file"):
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", str(value or "")).strip("._")
    return cleaned[:80] or fallback


def normalize_label(value, label, max_len=80, default=None):
    raw = str(value or "").strip()
    if not raw:
        if default is not None:
            return default
        raise ApiError(400, f"Укажите {label}")
    if any(ord(ch) < 32 or ch in "\r\n\t" for ch in raw):
        raise ApiError(400, f"Недопустимые символы в поле {label}")
    if len(raw) > max_len:
        raise ApiError(400, f"Поле {label} — не длиннее {max_len} символов")
    return raw


def normalize_interface_name(value, default="Wireguard0"):
    raw = str(value or "").strip() or default
    if not CONF_NAME_RE.match(raw):
        raise ApiError(
            400,
            "Недопустимое имя интерфейса: латиница, цифры, точка, дефис и "
            "подчёркивание (до 64 символов, начинается с буквы)",
        )
    return raw


#------------------------------------Роутеры------------------------------------

def load_routers():
    data = load_json_file(ROUTERS_FILE, {"routers": []})
    routers = data.get("routers") if isinstance(data, dict) else None
    if not isinstance(routers, list):
        return []
    result = []
    for item in routers:
        if not isinstance(item, dict):
            continue
        if not all(item.get(k) for k in ("id", "ip", "url", "login", "password")):
            continue
        result.append(item)
    return result


def save_routers(routers):
    atomic_write_json(ROUTERS_FILE, {"routers": routers}, mode=0o600)


def public_router(router):
    return {
        "id": router["id"],
        "name": router.get("name") or router["ip"],
        "ip": router["ip"],
        "login": router.get("login", ""),
        "created": router.get("created", ""),
        "firmware_version": router.get("firmware_version", ""),
        "firmware_checked_at": router.get("firmware_checked_at", ""),
        "firmware_supported": firmware_supports_amnezia(
            router.get("firmware_version", "")
        ),
    }


def find_router(router_id):
    for router in load_routers():
        if router["id"] == router_id:
            return router
    return None


def require_router(router_id):
    if not ID_RE.match(router_id or ""):
        raise ApiError(400, "Некорректный ID роутера")
    router = find_router(router_id)
    if router is None:
        raise ApiError(404, "Роутер не найден")
    return router


def parse_firmware_version(value):
    """Преобразует строку вида «5.2», «5.2.0», «4.1.4» в кортеж чисел.

    Возвращает None, если из строки не удалось извлечь ни одной версии.
    """
    raw = str(value or "").strip()
    if not raw:
        return None
    match = re.search(r"\d+(?:\.\d+){1,3}", raw)
    if not match:
        return None
    numbers = [int(part) for part in match.group(0).split(".")]
    while len(numbers) < 3:
        numbers.append(0)
    return tuple(numbers[:3])


def firmware_supports_amnezia(value):
    """True — прошивка не ниже минимальной для AmneziaWG.

    False — прошивка ниже минимальной, None — версию не удалось определить.
    """
    version = parse_firmware_version(value)
    if version is None:
        return None
    return version >= AMNEZIA_MIN_FIRMWARE


FIRMWARE_VERSION_KEYS = ("release", "version", "firmware", "sw_version", "title")


def _version_rank(value):
    """Ранг версии для сравнения: (кол-во компонентов, числа, строка)."""
    match = re.search(r"\d+(?:\.\d+){1,3}", str(value or ""))
    if not match:
        return None
    candidate = match.group(0)
    parts = tuple(int(part) for part in candidate.split("."))
    return (len(parts), parts, candidate)


def _collect_version_strings(value, results):
    """Рекурсивно собирает значения похожих на версию полей во всём ответе RCI."""
    if isinstance(value, dict):
        for key, item in value.items():
            if key in FIRMWARE_VERSION_KEYS and isinstance(item, (str, int, float)):
                text = str(item).strip()
                if text:
                    results.append(text)
            _collect_version_strings(item, results)
    elif isinstance(value, list):
        for item in value:
            _collect_version_strings(item, results)


def _collect_title_strings(value, results):
    """Рекурсивно собирает значения поля title из ответа RCI."""
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "title" and isinstance(item, (str, int, float)):
                text = str(item).strip()
                if text:
                    results.append(text)
            _collect_title_strings(item, results)
    elif isinstance(value, list):
        for item in value:
            _collect_title_strings(item, results)


def rci_get_firmware_version(client):
    """Возвращает строку версии прошивки роутера через RCI /rci/show/version.

    Приоритетно использует значение title из вывода show version. Если title
    отсутствует, ищет версию по остальным ключам release/version/firmware/
    sw_version в любой вложенности ответа и выбирает наиболее полную запись
    (например 5.2.2 предпочтительнее 5.02).
    """
    data = client.get_json("/rci/show/version", timeout=RCI_TIMEOUT)
    titles = []
    _collect_title_strings(data, titles)
    best = ""
    best_rank = None
    for text in titles:
        rank = _version_rank(text)
        if rank is not None and (best_rank is None or rank > best_rank):
            best_rank = rank
            best = rank[2]
    if best:
        return best
    candidates = []
    _collect_version_strings(data, candidates)
    for text in candidates:
        rank = _version_rank(text)
        if rank is not None and (best_rank is None or rank > best_rank):
            best_rank = rank
            best = rank[2]
    if best:
        return best
    # Последняя попытка — найти в ответе строку вида X.Y[.Z].
    match = re.search(r"(\d+(?:\.\d+){1,3})", json.dumps(data, ensure_ascii=False))
    return match.group(1) if match else ""


def save_router_firmware(router, version):
    """Кеширует версию прошивки в объект роутера и в routers.json."""
    timestamp = now_iso()
    router["firmware_version"] = version
    router["firmware_checked_at"] = timestamp
    with STATE_LOCK:
        routers = load_routers()
        changed = False
        for item in routers:
            if item.get("id") == router["id"]:
                item["firmware_version"] = version
                item["firmware_checked_at"] = timestamp
                changed = True
                break
        if changed:
            save_routers(routers)


def ensure_router_firmware_for_amnezia(router, client=None):
    """Проверяет версию прошивки перед установкой конфига AmneziaWG.

    Возвращает строку версии, если установка разрешена. Поднимает RciError,
    если прошивка ниже AMNEZIA_MIN_FIRMWARE или версию не удалось определить.
    """
    version = str(router.get("firmware_version") or "").strip()
    if not version:
        client = client or RciClient(router)
        try:
            version = rci_get_firmware_version(client)
        except RciError as exc:
            raise RciError(
                "Не удалось получить версию прошивки роутера: " + str(exc)
            )
        if version:
            save_router_firmware(router, version)
    supported = firmware_supports_amnezia(version)
    if supported is False:
        raise RciError(
            f"Прошивка роутера {version} ниже 5.2 — установка конфигурации "
            "AmneziaWG запрещена. Обновите прошивку роутера."
        )
    if supported is None:
        raise RciError(
            "Не удалось определить версию прошивки роутера — установка "
            "конфигурации AmneziaWG отменена."
        )
    return version


#------------------------------------WireGuard: ключи и конфиги------------------------------------

X25519_P = 2**255 - 19
X25519_A24 = 121665
X25519_BASEPOINT = bytes([9]) + bytes(31)
WG_KEY_B64_RE = re.compile(r"^[A-Za-z0-9+/]{43}=$")
HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$"
)


def encode_wg_key(raw):
    return base64.b64encode(raw).decode("ascii")


def decode_wg_key(value):
    raw = str(value or "").strip()
    if len(raw) == 43:
        raw += "="
    if not WG_KEY_B64_RE.match(raw):
        raise ValueError("not a base64 32-byte key")
    data = base64.b64decode(raw, validate=True)
    if len(data) != 32:
        raise ValueError("not a 32-byte key")
    return data, raw


def x25519(scalar_bytes, u_bytes):
    k = bytearray(scalar_bytes)
    k[0] &= 248
    k[31] &= 127
    k[31] |= 64
    scalar = int.from_bytes(k, "little")
    x1 = int.from_bytes(u_bytes, "little") & ((1 << 255) - 1)
    x2, z2 = 1, 0
    x3, z3 = x1, 1
    swap = 0
    p = X25519_P
    for bit in range(254, -1, -1):
        kt = (scalar >> bit) & 1
        swap ^= kt
        if swap:
            x2, x3 = x3, x2
            z2, z3 = z3, z2
        swap = kt
        a = (x2 + z2) % p
        aa = (a * a) % p
        b = (x2 - z2) % p
        bb = (b * b) % p
        e = (aa - bb) % p
        c = (x3 + z3) % p
        d = (x3 - z3) % p
        da = (d * a) % p
        cb = (c * b) % p
        x3 = pow(da + cb, 2, p)
        z3 = (x1 * pow(da - cb, 2, p)) % p
        x2 = (aa * bb) % p
        z2 = (e * (aa + X25519_A24 * e)) % p
    if swap:
        x2, x3 = x3, x2
        z2, z3 = z3, z2
    return ((x2 * pow(z2, p - 2, p)) % p).to_bytes(32, "little")


def generate_wg_keypair():
    private_raw = bytearray(os.urandom(32))
    private_raw[0] &= 248
    private_raw[31] = (private_raw[31] & 127) | 64
    private_raw = bytes(private_raw)
    return private_raw, x25519(private_raw, X25519_BASEPOINT)


def wg_public_key(private_raw):
    return x25519(private_raw, X25519_BASEPOINT)


def parse_wg_sections(text):
    sections = []
    current = None
    for raw_line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw_line.strip()
        if not line or line[0] in "#;":
            continue
        if line.startswith("[") and line.endswith("]"):
            current = {"type": line[1:-1].strip().lower(), "values": {}}
            sections.append(current)
            continue
        if current is None or "=" not in line:
            continue
        key, value = line.split("=", 1)
        current["values"][key.strip().lower()] = value.strip()
    return sections


def validate_wg_conf(text):
    sections = parse_wg_sections(text)
    iface = next((s for s in sections if s["type"] == "interface"), None)
    if iface is None:
        raise ApiError(400, "В конфиге нет секции [Interface]")
    for key, label in (("privatekey", "PrivateKey"), ("address", "Address")):
        if not iface["values"].get(key):
            raise ApiError(400, f"В секции [Interface] нет параметра {label}")
    peers = [s for s in sections if s["type"] == "peer"]
    if not peers:
        raise ApiError(400, "В конфиге нет секции [Peer]")
    first_peer = peers[0]["values"]
    for key, label in (("publickey", "PublicKey"), ("endpoint", "Endpoint")):
        if not first_peer.get(key):
            raise ApiError(400, f"В секции [Peer] нет параметра {label}")


def extract_peer_public_keys(text):
    sections = parse_wg_sections(text)
    keys = []
    for section in sections:
        if section["type"] != "peer":
            continue
        raw = section["values"].get("publickey", "")
        try:
            _, normalized = decode_wg_key(raw)
        except ValueError:
            raise ApiError(400, "PublicKey в секции [Peer] — некорректный base64-ключ (32 байта)")
        if normalized not in keys:
            keys.append(normalized)
    if not keys:
        raise ApiError(400, "В конфиге нет секции [Peer] с PublicKey")
    return keys


def normalize_endpoint(value):
    raw = str(value or "").strip()
    if not raw:
        raise ApiError(400, "Укажите Endpoint сервера, например vpn.example.com:51820")
    if any(ch in raw for ch in "\r\n\t "):
        raise ApiError(400, "Некорректный Endpoint")
    if raw.startswith("["):
        host, sep, rest = raw[1:].partition("]")
        if not sep or not rest.startswith(":"):
            raise ApiError(400, "Некорректный Endpoint: ожидается [IPv6]:порт")
        port_raw = rest[1:]
    else:
        host, sep, port_raw = raw.rpartition(":")
        if not sep or not host:
            raise ApiError(400, "Укажите Endpoint в формате хост:порт")
        if ":" in host:
            raise ApiError(400, "IPv6-адрес в Endpoint укажите в квадратных скобках")
    try:
        port = int(port_raw)
    except ValueError:
        raise ApiError(400, "Некорректный порт в Endpoint")
    if not 1 <= port <= 65535:
        raise ApiError(400, "Порт Endpoint должен быть от 1 до 65535")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
        if len(host) > 253 or not HOSTNAME_RE.match(host):
            raise ApiError(400, "Некорректный адрес хоста в Endpoint")
    if ip is not None and ip.version == 6:
        return f"[{ip}]:{port}"
    return f"{ip if ip is not None else host}:{port}"


def split_csv(value, label, max_items=16):
    text = str(value or "").strip()
    if any(ch in text for ch in "\r\n"):
        raise ApiError(400, f"Недопустимый перевод строки в поле {label}")
    items = [part.strip() for part in text.split(",")]
    items = [part for part in items if part]
    if len(items) > max_items:
        raise ApiError(400, f"Слишком много значений в поле {label} (максимум {max_items})")
    return items


def wg_server_dns_address(address):
    """DNS клиентов WireGuard — это IP-адрес самого WireGuard-сервера."""
    return str(ipaddress.ip_interface(address).ip)


def normalize_wg_address(value):
    items = split_csv(value, "Address")
    if not items:
        raise ApiError(400, "Укажите Address туннеля, например 10.8.0.2/32")
    result = []
    for item in items:
        try:
            result.append(str(ipaddress.ip_interface(item)))
        except ValueError:
            raise ApiError(400, f"Некорректный Address: {item}")
    return ", ".join(result)


def normalize_wg_allowed_ips(value):
    items = split_csv(value, "AllowedIPs", max_items=64)
    if not items:
        items = ["0.0.0.0/0"]
    result = []
    for item in items:
        try:
            result.append(str(ipaddress.ip_network(item, strict=False)))
        except ValueError:
            raise ApiError(400, f"Некорректный AllowedIPs: {item}")
    return ", ".join(result)


def parse_keepalive(value, default=25):
    if value in (None, ""):
        return default
    if isinstance(value, bool):
        raise ApiError(400, "PersistentKeepalive должен быть числом")
    try:
        keepalive = int(value)
    except (TypeError, ValueError):
        raise ApiError(400, "PersistentKeepalive должен быть числом")
    if not 0 <= keepalive <= 65535:
        raise ApiError(400, "PersistentKeepalive должен быть от 0 до 65535")
    return keepalive


def normalize_server_address(value):
    raw = str(value or "").strip()
    if not raw:
        raise ApiError(400, "Укажите Address сервера, например 10.8.0.1/24")
    if any(ch in raw for ch in "\r\n\t ,"):
        raise ApiError(400, "Address сервера должен быть одним адресом с префиксом")
    if "/" not in raw:
        raise ApiError(400, "Укажите Address сервера с префиксом сети, например 10.8.0.1/24")
    try:
        iface = ipaddress.ip_interface(raw)
    except ValueError:
        raise ApiError(400, f"Некорректный Address сервера: {raw}")
    if iface.version != 4:
        raise ApiError(400, "Поддерживается только IPv4-сеть сервера")
    prefix = iface.network.prefixlen
    if prefix < 8 or prefix > 30:
        raise ApiError(400, "Префикс сети сервера должен быть от /8 до /30")
    net = iface.network
    if iface.ip in (net.network_address, net.broadcast_address):
        raise ApiError(400, "Address сервера не может быть адресом сети или broadcast")
    return str(iface)


def normalize_listen_port(value):
    if value in (None, ""):
        return 51820
    if isinstance(value, bool):
        raise ApiError(400, "ListenPort должен быть числом")
    try:
        port = int(value)
    except (TypeError, ValueError):
        raise ApiError(400, "ListenPort должен быть числом")
    if not 1 <= port <= 65535:
        raise ApiError(400, "ListenPort должен быть от 1 до 65535")
    return port


#------------------------------------WireGuard-серверы (по роутерам)------------------------------------

def wg_server_path(router_id):
    return WG_SERVERS_DIR / f"{router_id}.json"


def normalize_loaded_wg_server(router_id, item):
    if not isinstance(item, dict):
        return None
    required = (
        "router_id",
        "name",
        "address",
        "listen_port",
        "endpoint",
        "dns",
        "allowed_ips",
        "private_key",
        "public_key",
        "peers",
    )
    if any(key not in item for key in required) or not isinstance(item.get("peers"), list):
        return None
    if item.get("router_id") != router_id:
        return None
    server = dict(item)
    if not ID_RE.match(str(server.get("id") or "")):
        server["id"] = uuid.uuid4().hex[:12]
    if not str(server.get("display_name") or "").strip():
        server["display_name"] = server.get("name") or "WireGuard"
    if not str(server.get("name") or "").strip():
        server["name"] = "Wireguard0"
    try:
        server["dns"] = wg_server_dns_address(server["address"])
    except (KeyError, TypeError, ValueError):
        pass
    return server


def load_wg_servers(router_id):
    if not ID_RE.match(router_id or ""):
        return []
    path = wg_server_path(router_id)
    data = load_json_file(path, None)
    if data is None:
        return []
    if isinstance(data, dict) and isinstance(data.get("servers"), list):
        raw_servers = data["servers"]
        migrated = False
    elif isinstance(data, dict) and data.get("router_id") == router_id:
        # Старый формат: один сервер на файл роутера.
        raw_servers = [data]
        migrated = True
    else:
        log.error("Некорректная структура %s", path)
        return []

    servers = []
    seen_ids = set()
    had_invalid = False
    for item in raw_servers:
        server = normalize_loaded_wg_server(router_id, item)
        if server is None:
            log.error("Пропущена некорректная запись WireGuard-сервера в %s", path)
            had_invalid = True
            continue
        if server["id"] in seen_ids:
            server["id"] = uuid.uuid4().hex[:12]
        seen_ids.add(server["id"])
        if server != item:
            migrated = True
        servers.append(server)

    if migrated and not had_invalid:
        try:
            save_wg_servers(router_id, servers)
        except OSError:
            log.exception("Не удалось сохранить мигрированные настройки %s", path)
    return servers


def save_wg_servers(router_id, servers):
    atomic_write_json(wg_server_path(router_id), {"servers": servers}, mode=0o600)


def find_wg_server(servers, server_id):
    for server in servers:
        if server.get("id") == server_id:
            return server
    return None


def public_peer(peer):
    return {
        "id": peer.get("id", ""),
        "name": peer.get("name", ""),
        "allowed_ip": peer.get("allowed_ip", ""),
        "public_key": peer.get("public_key", ""),
        "has_preshared_key": bool(peer.get("preshared_key")),
        "has_private_key": bool(peer.get("private_key")),
        "persistent_keepalive": peer.get("persistent_keepalive", 25),
        "created": peer.get("created", ""),
    }


def public_wg_server(server):
    display_name = server.get("display_name") or server.get("name") or "WireGuard"
    return {
        "id": server["id"],
        "router_id": server["router_id"],
        "display_name": display_name,
        "address": server["address"],
        "listen_port": server["listen_port"],
        "endpoint": server["endpoint"],
        "dns": server["dns"],
        "allowed_ips": server["allowed_ips"],
        "public_key": server["public_key"],
        "created": server.get("created", ""),
        "updated": server.get("updated", ""),
        "applied_at": server.get("applied_at", ""),
        "dirty": bool(server.get("dirty", True)),
        "config_filename": f"{safe_filename(display_name, 'wg-server')}.conf",
        "peers": [public_peer(peer) for peer in server["peers"]],
    }


def find_peer(server, peer_id):
    for peer in server["peers"]:
        if peer.get("id") == peer_id:
            return peer
    return None


def build_server_conf(server):
    lines = [
        "[Interface]",
        f"Address = {server['address']}",
        f"ListenPort = {server['listen_port']}",
        f"PrivateKey = {server['private_key']}",
    ]
    for peer in server["peers"]:
        lines += [
            "",
            "[Peer]",
            f"# {peer['name']}",
            f"PublicKey = {peer['public_key']}",
        ]
        if peer.get("preshared_key"):
            lines.append(f"PresharedKey = {peer['preshared_key']}")
        lines.append(f"AllowedIPs = {peer['allowed_ip']}")
    return "\n".join(lines) + "\n"


def build_peer_client_conf(server, peer):
    lines = [
        "[Interface]",
        f"PrivateKey = {peer['private_key']}",
        f"Address = {peer['allowed_ip']}",
    ]
    try:
        dns = wg_server_dns_address(server["address"])
    except (KeyError, TypeError, ValueError):
        dns = server.get("dns")
    if dns:
        lines.append(f"DNS = {dns}")
    lines += ["", "[Peer]", f"PublicKey = {server['public_key']}"]
    if peer.get("preshared_key"):
        lines.append(f"PresharedKey = {peer['preshared_key']}")
    lines += [
        f"AllowedIPs = {server['allowed_ips']}",
        f"Endpoint = {server['endpoint']}",
    ]
    if peer.get("persistent_keepalive"):
        lines.append(f"PersistentKeepalive = {peer['persistent_keepalive']}")
    return "\n".join(lines) + "\n"


def normalize_peer_allowed_ip(value, server, skip_peer_id=None):
    raw = str(value or "").strip()
    server_iface = ipaddress.ip_interface(server["address"])
    net = server_iface.network
    server_ip = server_iface.ip
    used = set()
    for peer in server.get("peers", []):
        if skip_peer_id and peer.get("id") == skip_peer_id:
            continue
        try:
            used.add(ipaddress.ip_interface(peer["allowed_ip"]).ip)
        except (KeyError, ValueError):
            continue

    if raw:
        if any(ch in raw for ch in "\r\n\t ,"):
            raise ApiError(400, "AllowedIP пира должен быть одним IPv4/32")
        try:
            iface = ipaddress.ip_interface(raw)
        except ValueError:
            raise ApiError(400, f"Некорректный AllowedIP пира: {raw}")
        if iface.version != 4 or iface.network.prefixlen != 32:
            raise ApiError(400, "AllowedIP пира должен быть IPv4-адресом с маской /32")
        ip = iface.ip
        if ip not in net:
            raise ApiError(400, f"AllowedIP {ip} не входит в сеть сервера {net}")
        if ip in (net.network_address, net.broadcast_address):
            raise ApiError(400, "AllowedIP пира не может быть адресом сети или broadcast")
        if ip == server_ip:
            raise ApiError(400, "AllowedIP пира совпадает с Address сервера")
        if ip in used:
            raise ApiError(409, f"AllowedIP {ip} уже занят другим пиром")
        return f"{ip}/32"

    for host in net.hosts():
        if host == server_ip or host in used:
            continue
        return f"{host}/32"
    raise ApiError(400, "В сети сервера не осталось свободных адресов для пиров")


def build_wg_server(router_id, data, existing=None):
    raw_display = data.get("display_name")
    if raw_display in (None, ""):
        raw_display = data.get("title")
    if existing is not None:
        name = existing["name"]
        if raw_display in (None, ""):
            raw_display = existing.get("display_name") or existing["name"]
        display_name = normalize_label(raw_display, "название сервера", max_len=80)
    else:
        name = normalize_interface_name(data.get("name"), "Wireguard0")
        if raw_display in (None, ""):
            raw_display = data.get("name") or "WireGuard"
        display_name = normalize_label(raw_display, "название сервера", max_len=80)
    address = normalize_server_address(data.get("address"))
    listen_port = normalize_listen_port(data.get("listen_port"))
    endpoint = normalize_endpoint(data.get("endpoint"))
    dns = wg_server_dns_address(address)
    allowed_ips = normalize_wg_allowed_ips(data.get("allowed_ips"))

    if existing is not None:
        server_iface = ipaddress.ip_interface(address)
        net = server_iface.network
        server_ip = server_iface.ip
        for peer in existing.get("peers", []):
            try:
                peer_ip = ipaddress.ip_interface(peer.get("allowed_ip", "")).ip
            except ValueError:
                peer_ip = None
            if (
                peer_ip is None
                or peer_ip not in net
                or peer_ip == server_ip
                or peer_ip in (net.network_address, net.broadcast_address)
            ):
                raise ApiError(
                    400,
                    f"Пир «{peer.get('name', '?')}» ({peer.get('allowed_ip', '?')}) "
                    f"не входит в новую сеть сервера {address}",
                )

    timestamp = now_iso()
    if existing is None:
        private_raw, public_raw = generate_wg_keypair()
        return {
            "id": uuid.uuid4().hex[:12],
            "router_id": router_id,
            "display_name": display_name,
            "name": name,
            "address": address,
            "listen_port": listen_port,
            "endpoint": endpoint,
            "dns": dns,
            "allowed_ips": allowed_ips,
            "private_key": encode_wg_key(private_raw),
            "public_key": encode_wg_key(public_raw),
            "peers": [],
            "created": timestamp,
            "updated": timestamp,
            "applied_at": "",
            "applied_interface_id": "",
            "applied_peer_keys": [],
            "dirty": True,
        }

    updated = dict(existing)
    updated.update(
        {
            "display_name": display_name,
            "name": name,
            "address": address,
            "listen_port": listen_port,
            "endpoint": endpoint,
            "dns": dns,
            "allowed_ips": allowed_ips,
            "updated": timestamp,
            "dirty": True,
        }
    )
    return updated


def parse_wg_server_config_sections(text):
    """Разбирает .conf WireGuard, сохраняя комментарии как имена пиров."""
    sections = []
    current = None
    pending_comments = []
    for raw_line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            section_type = line[1:-1].strip().lower()
            comments = []
            if section_type == "peer" and pending_comments:
                comments = pending_comments
            pending_comments = []
            current = {"type": section_type, "values": {}, "comments": comments}
            sections.append(current)
            continue
        if current is None:
            if line[0] in "#;" and line[1:].strip():
                pending_comments.append(line[1:].strip())
            continue
        if line[0] in "#;":
            comment = line[1:].strip()
            if not comment:
                continue
            if not current["values"]:
                current["comments"].append(comment)
            else:
                pending_comments.append(comment)
            continue
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip().lower()
        value = value.strip()
        if key in ("address", "allowedips", "dns") and current["values"].get(key):
            current["values"][key] = f"{current['values'][key]}, {value}"
        else:
            current["values"][key] = value
    return sections


def normalize_imported_peer_name(comment, fallback, used_names):
    base = re.sub(r"[\x00-\x1f\x7f]+", " ", str(comment or ""))
    base = re.sub(r"\s+", " ", base).strip()
    if not base:
        base = fallback
    base = base[:64].strip() or fallback
    if base.lower() not in used_names:
        used_names.add(base.lower())
        return base
    number = 2
    while True:
        suffix = f"-{number}"
        candidate = (base[: 64 - len(suffix)] + suffix).strip()
        if candidate.lower() not in used_names:
            used_names.add(candidate.lower())
            return candidate
        number += 1


def build_wg_server_from_config(router_id, data):
    content = data.get("content")
    if content is None:
        content = data.get("text")
    if not isinstance(content, str) or not content.strip():
        raise ApiError(400, "Конфигурация пуста")
    if len(content.encode("utf-8")) > MAX_CONF_BYTES:
        raise ApiError(413, "Конфигурация слишком большая (максимум 256 КБ)")

    sections = parse_wg_server_config_sections(content)
    interfaces = [s for s in sections if s["type"] == "interface"]
    if not interfaces:
        raise ApiError(400, "В конфиге нет секции [Interface]")
    if len(interfaces) > 1:
        raise ApiError(400, "В конфиге должна быть одна секция [Interface]")
    iface = interfaces[0]["values"]

    raw_private = iface.get("privatekey")
    if not raw_private:
        raise ApiError(400, "В секции [Interface] нет параметра PrivateKey")
    try:
        private_raw, private_key = decode_wg_key(raw_private)
    except ValueError:
        raise ApiError(
            400, "PrivateKey в секции [Interface] — некорректный base64-ключ (32 байта)"
        )
    public_key = encode_wg_key(wg_public_key(private_raw))

    raw_address = iface.get("address")
    if not raw_address:
        raise ApiError(400, "В секции [Interface] нет параметра Address")
    ipv4_addresses = []
    for item in split_csv(raw_address, "Address"):
        try:
            address_iface = ipaddress.ip_interface(item)
        except ValueError:
            raise ApiError(400, f"Некорректный Address в конфиге: {item}")
        if address_iface.version == 4:
            ipv4_addresses.append(str(address_iface))
    if not ipv4_addresses:
        raise ApiError(400, "В [Interface] Address нет IPv4-адреса")
    if len(ipv4_addresses) > 1:
        raise ApiError(400, "Поддерживается только один IPv4-адрес в [Interface] Address")
    address = normalize_server_address(ipv4_addresses[0])
    listen_port = normalize_listen_port(iface.get("listenport"))

    raw_display = data.get("display_name")
    if raw_display in (None, ""):
        filename = str(data.get("filename") or "").strip()
        stem = Path(filename).name
        if stem.lower().endswith(".conf"):
            stem = stem[:-5]
        raw_display = stem or "WireGuard"
    display_name = normalize_label(raw_display, "название сервера", max_len=80)
    endpoint = normalize_endpoint(data.get("endpoint"))
    dns = wg_server_dns_address(address)
    allowed_ips = normalize_wg_allowed_ips(data.get("allowed_ips"))

    timestamp = now_iso()
    server = {
        "id": uuid.uuid4().hex[:12],
        "router_id": router_id,
        "display_name": display_name,
        "name": normalize_interface_name(data.get("name"), "Wireguard0"),
        "address": address,
        "listen_port": listen_port,
        "endpoint": endpoint,
        "dns": dns,
        "allowed_ips": allowed_ips,
        "private_key": private_key,
        "public_key": public_key,
        "peers": [],
        "created": timestamp,
        "updated": timestamp,
        "applied_at": "",
        "applied_interface_id": "",
        "applied_peer_keys": [],
        "dirty": True,
    }

    used_names = set()
    peer_sections = [s for s in sections if s["type"] == "peer"]
    for index, section in enumerate(peer_sections, 1):
        values = section["values"]
        raw_public = values.get("publickey")
        if not raw_public:
            raise ApiError(400, f"В секции [Peer] №{index} нет параметра PublicKey")
        try:
            _, peer_public = decode_wg_key(raw_public)
        except ValueError:
            raise ApiError(
                400, f"Пир №{index}: PublicKey — некорректный base64-ключ (32 байта)"
            )
        if any(peer["public_key"] == peer_public for peer in server["peers"]):
            raise ApiError(
                400, f"Пир №{index}: PublicKey уже встречается в конфигурации"
            )
        raw_psk = values.get("presharedkey")
        if raw_psk:
            try:
                _, preshared_key = decode_wg_key(raw_psk)
            except ValueError:
                raise ApiError(
                    400, f"Пир №{index}: PresharedKey — некорректный base64-ключ (32 байта)"
                )
        else:
            preshared_key = ""

        raw_allowed = values.get("allowedips")
        allowed_items = split_csv(raw_allowed, "AllowedIPs") if raw_allowed else []
        if len(allowed_items) > 1:
            raise ApiError(
                400,
                f"Пир №{index}: поддерживается только один AllowedIP (IPv4 /32) в секции [Peer]",
            )
        allowed_ip = normalize_peer_allowed_ip(
            allowed_items[0] if allowed_items else "", server
        )
        keepalive = parse_keepalive(values.get("persistentkeepalive"), 25)
        comment = section["comments"][0] if section["comments"] else ""
        peer_name = normalize_imported_peer_name(
            comment, f"peer{index}", used_names
        )
        server["peers"].append(
            {
                "id": uuid.uuid4().hex[:12],
                "name": peer_name,
                "allowed_ip": allowed_ip,
                "private_key": "",
                "public_key": peer_public,
                "preshared_key": preshared_key,
                "persistent_keepalive": keepalive,
                "created": timestamp,
            }
        )
    return server


def split_wg_client_config_items(data):
    raw_items = data.get("configs")
    items = []
    if isinstance(raw_items, list):
        for index, entry in enumerate(raw_items, 1):
            if isinstance(entry, str):
                items.append({"content": entry, "filename": f"config-{index}.conf"})
            elif isinstance(entry, dict):
                items.append(
                    {
                        "content": entry.get("content", entry.get("text")),
                        "filename": entry.get("filename", ""),
                    }
                )
            else:
                raise ApiError(
                    400,
                    f"Элемент configs №{index} должен быть объектом с полем content",
                )
    else:
        content = data.get("content")
        if content is None:
            content = data.get("text")
        if content is not None:
            items.append({"content": content, "filename": data.get("filename", "")})
    if not items:
        raise ApiError(400, "Не переданы конфигурации клиентов")
    if len(items) > 100:
        raise ApiError(400, "Слишком много конфигураций клиентов (максимум 100)")
    normalized = []
    for index, item in enumerate(items, 1):
        content = item.get("content")
        filename = str(item.get("filename") or "").strip()
        label = filename or f"конфиг №{index}"
        if not isinstance(content, str) or not content.strip():
            raise ApiError(400, f"{label}: конфигурация пуста")
        if len(content.encode("utf-8")) > MAX_CONF_BYTES:
            raise ApiError(413, f"{label}: конфигурация слишком большая (максимум 256 КБ)")
        normalized.append(
            {"content": content, "filename": filename, "label": label}
        )
    return normalized


def apply_wg_client_config(server, item, used_names, timestamp):
    """Применяет клиентский .conf к серверу: обновляет пира или добавляет нового."""
    label = item["label"]
    sections = parse_wg_server_config_sections(item["content"])
    interfaces = [s for s in sections if s["type"] == "interface"]
    if not interfaces:
        raise ApiError(400, f"{label}: в конфиге нет секции [Interface]")
    if len(interfaces) > 1:
        raise ApiError(400, f"{label}: в конфиге должна быть одна секция [Interface]")
    peer_sections = [s for s in sections if s["type"] == "peer"]
    if not peer_sections:
        raise ApiError(400, f"{label}: в конфиге нет секции [Peer]")
    if len(peer_sections) > 1:
        raise ApiError(
            400, f"{label}: ожидается одна секция [Peer] (конфиг клиента)"
        )
    iface = interfaces[0]["values"]
    peer_values = peer_sections[0]["values"]

    raw_private = iface.get("privatekey")
    if not raw_private:
        raise ApiError(400, f"{label}: в секции [Interface] нет параметра PrivateKey")
    try:
        private_raw, private_key = decode_wg_key(raw_private)
    except ValueError:
        raise ApiError(
            400,
            f"{label}: PrivateKey в секции [Interface] — некорректный base64-ключ (32 байта)",
        )
    peer_public = encode_wg_key(wg_public_key(private_raw))

    raw_server_public = peer_values.get("publickey")
    if not raw_server_public:
        raise ApiError(400, f"{label}: в секции [Peer] нет параметра PublicKey")
    try:
        _, config_server_public = decode_wg_key(raw_server_public)
    except ValueError:
        raise ApiError(
            400,
            f"{label}: PublicKey в секции [Peer] — некорректный base64-ключ (32 байта)",
        )
    if config_server_public != server["public_key"]:
        server_name = server.get("display_name") or server.get("name") or "WireGuard"
        raise ApiError(
            400,
            f"{label}: PublicKey в [Peer] не совпадает с публичным ключом сервера «{server_name}»",
        )

    raw_address = iface.get("address")
    if not raw_address:
        raise ApiError(400, f"{label}: в секции [Interface] нет параметра Address")
    ipv4_addresses = []
    for address_item in split_csv(raw_address, "Address"):
        try:
            address_iface = ipaddress.ip_interface(address_item)
        except ValueError:
            raise ApiError(400, f"{label}: некорректный Address: {address_item}")
        if address_iface.version == 4:
            ipv4_addresses.append(address_iface.ip)
    if not ipv4_addresses:
        raise ApiError(400, f"{label}: в [Interface] Address нет IPv4-адреса")
    if len(ipv4_addresses) > 1:
        raise ApiError(
            400,
            f"{label}: поддерживается только один IPv4-адрес в [Interface] Address",
        )
    client_allowed_ip = f"{ipv4_addresses[0]}/32"

    raw_psk = peer_values.get("presharedkey")
    if raw_psk:
        try:
            _, preshared_key = decode_wg_key(raw_psk)
        except ValueError:
            raise ApiError(
                400,
                f"{label}: PresharedKey в секции [Peer] — некорректный base64-ключ (32 байта)",
            )
    else:
        preshared_key = None

    raw_keepalive = peer_values.get("persistentkeepalive")
    keepalive = (
        parse_keepalive(raw_keepalive, 25)
        if raw_keepalive not in (None, "")
        else None
    )

    existing = next(
        (peer for peer in server["peers"] if peer.get("public_key") == peer_public),
        None,
    )
    if existing is not None:
        allowed_ip = normalize_peer_allowed_ip(
            client_allowed_ip, server, skip_peer_id=existing.get("id")
        )
        existing["private_key"] = private_key
        existing["allowed_ip"] = allowed_ip
        if preshared_key is not None:
            existing["preshared_key"] = preshared_key
        if keepalive is not None:
            existing["persistent_keepalive"] = keepalive
        return existing, "updated"

    allowed_ip = normalize_peer_allowed_ip(client_allowed_ip, server)
    comment = ""
    for section in [peer_sections[0], interfaces[0]]:
        if section["comments"]:
            comment = section["comments"][0]
            break
    filename = item["filename"]
    stem = Path(filename).name
    if stem.lower().endswith(".conf"):
        stem = stem[:-5]
    fallback = f"peer{len(server['peers']) + 1}"
    base_name = comment or stem.strip() or fallback
    peer_name = normalize_imported_peer_name(base_name, fallback, used_names)
    peer = {
        "id": uuid.uuid4().hex[:12],
        "name": peer_name,
        "allowed_ip": allowed_ip,
        "private_key": private_key,
        "public_key": peer_public,
        "preshared_key": preshared_key or "",
        "persistent_keepalive": keepalive if keepalive is not None else 25,
        "created": timestamp,
    }
    server["peers"].append(peer)
    return peer, "added"


def update_peer_in_server(server, peer, data):
    name = peer["name"]
    if "name" in data:
        name = normalize_label(data.get("name"), "имя пира", max_len=64)
        if any(
            other.get("id") != peer.get("id")
            and other.get("name", "").lower() == name.lower()
            for other in server["peers"]
        ):
            raise ApiError(409, f"Пир с именем «{name}» уже существует")

    allowed_ip = peer["allowed_ip"]
    if "allowed_ip" in data:
        raw_allowed = str(data.get("allowed_ip") or "").strip()
        if raw_allowed:
            allowed_ip = normalize_peer_allowed_ip(
                raw_allowed, server, skip_peer_id=peer.get("id")
            )

    keepalive = peer.get("persistent_keepalive", 25)
    if "persistent_keepalive" in data:
        keepalive = parse_keepalive(data.get("persistent_keepalive"), keepalive)

    if "preshared_key" in data:
        raw_psk = data.get("preshared_key")
        if raw_psk in (None, ""):
            preshared_key = ""
        else:
            try:
                _, preshared_key = decode_wg_key(raw_psk)
            except ValueError:
                raise ApiError(
                    400, "PresharedKey — некорректный base64-ключ (32 байта)"
                )
    elif "use_preshared_key" in data:
        use_psk = data.get("use_preshared_key")
        if not isinstance(use_psk, bool):
            raise ApiError(400, "use_preshared_key должен быть true или false")
        if not use_psk:
            preshared_key = ""
        elif peer.get("preshared_key"):
            preshared_key = peer["preshared_key"]
        else:
            preshared_key = encode_wg_key(os.urandom(32))
    else:
        preshared_key = peer.get("preshared_key", "")

    peer["name"] = name
    peer["allowed_ip"] = allowed_ip
    peer["persistent_keepalive"] = keepalive
    peer["preshared_key"] = preshared_key
    server["updated"] = now_iso()
    server["dirty"] = True
    return peer


def add_peer_to_server(server, data):
    name = normalize_label(data.get("name"), "имя пира", max_len=64)
    if any(peer.get("name", "").lower() == name.lower() for peer in server["peers"]):
        raise ApiError(409, f"Пир с именем «{name}» уже существует")
    allowed_ip = normalize_peer_allowed_ip(data.get("allowed_ip"), server)
    keepalive = parse_keepalive(data.get("persistent_keepalive"), 25)

    raw_psk = data.get("preshared_key")
    if raw_psk not in (None, ""):
        try:
            _, preshared_key = decode_wg_key(raw_psk)
        except ValueError:
            raise ApiError(400, "PresharedKey — некорректный base64-ключ (32 байта)")
    else:
        use_psk = data.get("use_preshared_key", True)
        if not isinstance(use_psk, bool):
            raise ApiError(400, "use_preshared_key должен быть true или false")
        preshared_key = encode_wg_key(os.urandom(32)) if use_psk else ""

    private_raw, public_raw = generate_wg_keypair()
    peer = {
        "id": uuid.uuid4().hex[:12],
        "name": name,
        "allowed_ip": allowed_ip,
        "private_key": encode_wg_key(private_raw),
        "public_key": encode_wg_key(public_raw),
        "preshared_key": preshared_key,
        "persistent_keepalive": keepalive,
        "created": now_iso(),
    }
    server["peers"].append(peer)
    server["updated"] = now_iso()
    server["dirty"] = True
    return peer


#------------------------------------Списки доменов------------------------------------

def normalize_domain_entries(value):
    """Нормализует домены/адреса/подсети (по одной записи на строку или список)."""
    if isinstance(value, str):
        raw_lines = value.splitlines()
    elif isinstance(value, list):
        raw_lines = [str(item) for item in value]
    else:
        raise ApiError(400, "Список доменов должен быть строкой или массивом")
    entries = []
    seen = set()
    for raw_line in raw_lines:
        line = str(raw_line).split("#", 1)[0].strip().lower()
        if not line:
            continue
        token = line.split()[-1]
        token = re.sub(r"^\*\.", "", token).rstrip(".")
        if not (
            IPV4_ENTRY_RE.match(token)
            or IPV6_ENTRY_RE.match(token)
            or DOMAIN_ENTRY_RE.match(token)
        ):
            continue
        if token in seen:
            continue
        seen.add(token)
        entries.append(token)
        if len(entries) > MAX_DOMAIN_LIST_ENTRIES:
            raise ApiError(
                400,
                f"В одном списке не может быть больше {MAX_DOMAIN_LIST_ENTRIES} записей",
            )
    return entries


def domain_list_slug(value, fallback_prefix="list"):
    base = str(value or "").strip().lower()
    slug = re.sub(r"[^a-z0-9]+", "-", base).strip("-")[:48]
    if not slug:
        slug = f"{fallback_prefix}-{uuid.uuid4().hex[:8]}"
    return slug


def load_domain_lists():
    data = load_json_file(
        DOMAIN_LISTS_FILE,
        {"lists": [], "defaults_loaded_at": "", "source": DOMAIN_LISTS_PAGE_URL},
    )
    if not isinstance(data, dict):
        data = {}
    raw_lists = data.get("lists")
    lists = []
    if isinstance(raw_lists, list):
        for item in raw_lists:
            if not isinstance(item, dict):
                continue
            list_id = str(item.get("id") or "").strip()
            name = str(item.get("name") or "").strip()
            if not list_id or not name:
                continue
            try:
                domains = normalize_domain_entries(item.get("domains") or [])
            except ApiError:
                domains = []
            lists.append(
                {
                    "id": list_id,
                    "name": name,
                    "description": str(item.get("description") or name).strip(),
                    "domains": domains,
                    "is_default": bool(item.get("is_default", False)),
                    "source_file": str(item.get("source_file") or ""),
                    "updated": str(item.get("updated") or ""),
                }
            )
    return {
        "lists": lists,
        "defaults_loaded_at": str(data.get("defaults_loaded_at") or ""),
        "source": str(data.get("source") or DOMAIN_LISTS_PAGE_URL),
    }


def save_domain_lists(data):
    atomic_write_json(DOMAIN_LISTS_FILE, data, mode=0o600)


def public_domain_list(item):
    domains = list(item.get("domains") or [])
    return {
        "id": item["id"],
        "name": item["name"],
        "description": item.get("description") or item["name"],
        "domains": domains,
        "count": len(domains),
        "is_default": bool(item.get("is_default", False)),
        "source_file": item.get("source_file", ""),
        "updated": item.get("updated", ""),
    }


def find_domain_list(lists, list_id):
    for item in lists:
        if item.get("id") == list_id:
            return item
    return None


def normalize_selected_domain_list_ids(value, lists):
    if not isinstance(value, list):
        raise ApiError(400, "list_ids должен быть списком")
    valid_ids = {item["id"] for item in lists}
    selected = []
    for raw in value:
        if not isinstance(raw, str) or raw not in valid_ids:
            raise ApiError(400, f"Список доменов не найден: {raw}")
        if raw not in selected:
            selected.append(raw)
    return selected


def normalize_domain_list_override(raw):
    """Нормализует изменения доменов списка для конкретного роутера."""
    if not isinstance(raw, dict):
        return {"added": [], "removed": []}
    try:
        added = normalize_domain_entries(raw.get("added") or [])
        removed = normalize_domain_entries(raw.get("removed") or [])
    except ApiError:
        return {"added": [], "removed": []}
    added_set = set(added)
    removed = [entry for entry in removed if entry not in added_set]
    return {"added": added, "removed": removed}


def normalize_domain_list_overrides(value):
    """Нормализует словарь {list_id: {added, removed}} для роутера."""
    if not isinstance(value, dict):
        return {}
    overrides = {}
    for raw_list_id, raw in value.items():
        list_id = str(raw_list_id or "").strip()
        if not DOMAIN_LIST_ID_RE.match(list_id):
            continue
        normalized = normalize_domain_list_override(raw)
        if normalized["added"] or normalized["removed"]:
            overrides[list_id] = normalized
    return overrides


def merge_domain_list_domains(base_domains, override):
    """Возвращает итоговые домены списка: базовые - removed + added."""
    base = [str(item) for item in (base_domains or []) if str(item)]
    override = override if isinstance(override, dict) else {}
    removed = {
        str(item)
        for item in (override.get("removed") or [])
        if isinstance(item, str)
    }
    added = [str(item) for item in (override.get("added") or []) if isinstance(item, str)]
    result = []
    seen = set()
    for entry in base:
        if entry in removed or entry in seen:
            continue
        seen.add(entry)
        result.append(entry)
    for entry in added:
        if entry in removed or entry in seen:
            continue
        seen.add(entry)
        result.append(entry)
    return result


def _flatten_github_listing(value):
    if isinstance(value, list):
        for item in value:
            yield from _flatten_github_listing(item)
    else:
        yield value


def fetch_default_domain_lists():
    """Скачивает списки *.txt из папки domain-lists репозитория GitHub."""
    headers = {
        "User-Agent": "keenetic-swarm",
        "Accept": "application/vnd.github+json",
    }
    request = urllib.request.Request(DOMAIN_LISTS_SOURCE_URL, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            listing = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise ApiError(502, f"Не удалось получить список файлов из GitHub: {exc}")
    files = [
        item
        for item in _flatten_github_listing(listing)
        if isinstance(item, dict)
        and item.get("type") == "file"
        and str(item.get("name") or "").lower().endswith(".txt")
    ]
    if not files:
        raise ApiError(502, "В папке domain-lists на GitHub не найдено файлов .txt")
    files.sort(key=lambda item: str(item.get("name") or "").lower())
    result = []
    used_ids = set()
    for entry in files:
        filename = str(entry.get("name") or "")
        base_name = filename[:-4]
        description = re.sub(r"_ipv[46]$", "", base_name)
        download_url = entry.get("download_url")
        if not download_url:
            download_url = (
                "https://raw.githubusercontent.com/mishgun64/keenetic-entware-tools/"
                f"main/domain-lists/{quote(filename)}"
            )
        file_request = urllib.request.Request(download_url, headers=headers)
        try:
            with urllib.request.urlopen(file_request, timeout=20) as response:
                text = response.read().decode("utf-8-sig", errors="replace")
        except (urllib.error.URLError, TimeoutError) as exc:
            raise ApiError(502, f"Не удалось скачать {filename} из GitHub: {exc}")
        domains = normalize_domain_entries(text)
        if not domains:
            continue
        list_id = domain_list_slug(base_name, "default")
        candidate = list_id
        suffix = 2
        while candidate in used_ids:
            candidate = f"{list_id}-{suffix}"
            suffix += 1
        used_ids.add(candidate)
        result.append(
            {
                "id": candidate,
                "name": base_name,
                "description": description,
                "domains": domains,
                "is_default": True,
                "source_file": filename,
                "updated": now_iso(),
            }
        )
    if not result:
        raise ApiError(502, "Списки доменов на GitHub оказались пустыми")
    return result


def restore_default_domain_lists():
    lists = fetch_default_domain_lists()
    store = {
        "lists": lists,
        "defaults_loaded_at": now_iso(),
        "source": DOMAIN_LISTS_PAGE_URL,
    }
    save_domain_lists(store)
    return store


#------------------------------------AmneziaWG 3.1 (удалённые серверы)------------------------------------

def load_amnezia():
    data = load_json_file(AMNEZIA_SERVERS_FILE, {"servers": []})
    servers = data.get("servers") if isinstance(data, dict) else None
    if not isinstance(servers, list):
        return {"servers": []}
    cleaned = []
    for item in servers:
        if not isinstance(item, dict):
            continue
        if not item.get("id") or not item.get("name"):
            continue
        if not isinstance(item.get("routers"), dict):
            item["routers"] = {}
        for assignment in item["routers"].values():
            if not isinstance(assignment, dict):
                continue
            assignment["domain_list_overrides"] = normalize_domain_list_overrides(
                assignment.get("domain_list_overrides")
            )
        cleaned.append(item)
    return {"servers": cleaned}


def save_amnezia(data):
    atomic_write_json(AMNEZIA_SERVERS_FILE, data, mode=0o600)


def amnezia_conf_dir(server_id):
    return AMNEZIA_CONFIGS_DIR / server_id


def amnezia_conf_path(server_id, router_id):
    return amnezia_conf_dir(server_id) / f"{router_id}.conf"


def find_amnezia_server(data, server_id):
    for server in data.get("servers", []):
        if server.get("id") == server_id:
            return server
    return None


def new_amnezia_assignment():
    return {
        "interface_id": "",
        "config_filename": "",
        "uploaded_at": "",
        "applied_at": "",
        "excluded_domain_lists": [],
        "domain_list_overrides": {},
        "domain_routes_applied_at": "",
        "domain_routes_applied_signature": "",
    }


def amnezia_selected_domain_lists(all_lists, assignment):
    excluded = {
        str(item)
        for item in ((assignment or {}).get("excluded_domain_lists") or [])
        if isinstance(item, str)
    }
    overrides = normalize_domain_list_overrides(
        (assignment or {}).get("domain_list_overrides")
    )
    selected = []
    for item in all_lists:
        list_id = item.get("id")
        if list_id in excluded:
            continue
        domains = merge_domain_list_domains(
            item.get("domains") or [], overrides.get(list_id)
        )
        if not domains:
            continue
        merged = dict(item)
        merged["domains"] = domains
        selected.append(merged)
    return selected


def domain_routes_signature(interface_id, selected_lists):
    payload = {
        "interface": str(interface_id or ""),
        "lists": sorted(
            (
                {
                    "id": item.get("id", ""),
                    "description": item.get("description") or item.get("name") or "",
                    "domains": list(item.get("domains") or []),
                }
                for item in selected_lists
            ),
            key=lambda item: item["id"],
        ),
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def public_amnezia_server(server, domain_lists=None):
    if domain_lists is None:
        domain_lists = load_domain_lists()["lists"]
    routers = []
    for router_id, info in (server.get("routers") or {}).items():
        if not isinstance(info, dict):
            info = {}
        conf_path = amnezia_conf_path(server["id"], router_id)
        excluded = [
            str(item)
            for item in (info.get("excluded_domain_lists") or [])
            if isinstance(item, str)
        ]
        overrides = normalize_domain_list_overrides(
            info.get("domain_list_overrides")
        )
        interface_id = info.get("interface_id", "")
        selected = amnezia_selected_domain_lists(domain_lists, info)
        signature = domain_routes_signature(interface_id, selected)
        applied_signature = str(info.get("domain_routes_applied_signature") or "")
        routers.append(
            {
                "router_id": router_id,
                "config_uploaded": conf_path.is_file(),
                "config_filename": info.get("config_filename", ""),
                "uploaded_at": info.get("uploaded_at", ""),
                "interface_id": interface_id,
                "applied_at": info.get("applied_at", ""),
                "excluded_domain_lists": excluded,
                "domain_list_overrides": overrides,
                "domain_routes_applied_at": info.get("domain_routes_applied_at", ""),
                "domain_routes_dirty": applied_signature != signature,
            }
        )
    return {
        "id": server["id"],
        "name": server["name"],
        "enabled": bool(server.get("enabled")),
        "routers": routers,
        "created": server.get("created", ""),
        "updated": server.get("updated", ""),
    }


def validate_amnezia_conf(text):
    validate_wg_conf(text)
    return extract_peer_public_keys(text)


#------------------------------------Клиенты AmneziaWG 3.1 (подключения роутеров)------------------------------------

AMNEZIA_CLIENT_CONFIG_SLOTS = ("primary", "backup")


def normalize_amnezia_config_slot(value, default="primary"):
    slot = str(value or "").strip().lower()
    if slot in AMNEZIA_CLIENT_CONFIG_SLOTS:
        return slot
    return default


def new_amnezia_config_slot():
    return {
        "remote_server_id": "",
        "remote_server_name": "",
        "client_name": "",
        "config_filename": "",
        "uploaded_at": "",
        "applied_at": "",
        "applied_config_uploaded_at": "",
        "interface_id": "",
    }


def new_amnezia_client_profile():
    return {
        "enabled": False,
        "active_config": "primary",
        "configs": {
            slot: new_amnezia_config_slot()
            for slot in AMNEZIA_CLIENT_CONFIG_SLOTS
        },
        "excluded_domain_lists": [],
        "domain_list_overrides": {},
        "domain_routes_applied_at": "",
        "domain_routes_applied_signature": "",
        "updated": "",
    }


def normalize_amnezia_config_slot_data(raw):
    slot = new_amnezia_config_slot()
    if isinstance(raw, dict):
        for key in slot:
            slot[key] = str(raw.get(key) or "")
    return slot


def amnezia_profile_config(profile, slot=None):
    info = profile if isinstance(profile, dict) else {}
    slot_name = normalize_amnezia_config_slot(
        slot if slot is not None else info.get("active_config"), "primary"
    )
    configs = info.get("configs")
    if not isinstance(configs, dict):
        configs = {}
        info["configs"] = configs
    cfg = configs.get(slot_name)
    if not isinstance(cfg, dict):
        cfg = new_amnezia_config_slot()
        configs[slot_name] = cfg
    return cfg


def load_amnezia_clients():
    data = load_json_file(AMNEZIA_CLIENTS_FILE, {"routers": {}})
    routers = data.get("routers") if isinstance(data, dict) else None
    if not isinstance(routers, dict):
        return {"routers": {}}
    cleaned = {}
    for router_id, raw in routers.items():
        if not ID_RE.match(str(router_id or "")):
            continue
        if not isinstance(raw, dict):
            continue
        profile = new_amnezia_client_profile()
        profile["enabled"] = bool(raw.get("enabled"))
        has_configs = isinstance(raw.get("configs"), dict)
        for slot in AMNEZIA_CLIENT_CONFIG_SLOTS:
            if has_configs:
                source = raw["configs"].get(slot)
            elif slot == "primary":
                source = raw
            else:
                source = None
            profile["configs"][slot] = normalize_amnezia_config_slot_data(source)
        profile["active_config"] = normalize_amnezia_config_slot(
            raw.get("active_config"), "primary"
        )
        profile["excluded_domain_lists"] = [
            str(item)
            for item in (raw.get("excluded_domain_lists") or [])
            if isinstance(item, str)
        ]
        profile["domain_list_overrides"] = normalize_domain_list_overrides(
            raw.get("domain_list_overrides")
        )
        for key in (
            "domain_routes_applied_at",
            "domain_routes_applied_signature",
            "updated",
        ):
            profile[key] = str(raw.get(key) or "")
        cleaned[router_id] = profile
    return {"routers": cleaned}


def save_amnezia_clients(data):
    atomic_write_json(AMNEZIA_CLIENTS_FILE, data, mode=0o600)


def amnezia_client_conf_path(router_id, slot="primary"):
    slot_name = normalize_amnezia_config_slot(slot, "primary")
    return AMNEZIA_CLIENT_CONFIGS_DIR / f"{router_id}.{slot_name}.conf"


def amnezia_client_legacy_conf_path(router_id):
    return AMNEZIA_CLIENT_CONFIGS_DIR / f"{router_id}.conf"


def amnezia_client_all_conf_paths(router_id):
    paths = [amnezia_client_conf_path(router_id, slot) for slot in AMNEZIA_CLIENT_CONFIG_SLOTS]
    paths.append(amnezia_client_legacy_conf_path(router_id))
    return paths


def migrate_legacy_amnezia_client_configs():
    """Переносит старые <router_id>.conf в <router_id>.primary.conf."""
    for legacy in AMNEZIA_CLIENT_CONFIGS_DIR.glob("*.conf"):
        name = legacy.name
        parts = name[:-5].split(".")
        if len(parts) != 1:
            continue
        target = amnezia_client_conf_path(parts[0], "primary")
        if target.exists():
            continue
        try:
            os.replace(legacy, target)
        except OSError:
            log.warning("Не удалось перенести конфиг AmneziaWG %s", legacy)


def amnezia_client_connection_name(profile, slot=None):
    if isinstance(profile, dict) and isinstance(profile.get("configs"), dict):
        config = amnezia_profile_config(profile, slot)
    else:
        config = profile if isinstance(profile, dict) else {}
    server_name = str((config or {}).get("remote_server_name") or "").strip()
    client_name = str((config or {}).get("client_name") or "").strip()
    if server_name and client_name:
        return f"{server_name} / {client_name}"
    return server_name or client_name or "AmneziaWG"


def public_amnezia_client_config(router_id, config, slot):
    info = config if isinstance(config, dict) else new_amnezia_config_slot()
    conf_path = amnezia_client_conf_path(router_id, slot)
    uploaded_at = str(info.get("uploaded_at") or "")
    applied_uploaded_at = str(info.get("applied_config_uploaded_at") or "")
    return {
        "slot": slot,
        "remote_server_id": info.get("remote_server_id", ""),
        "remote_server_name": info.get("remote_server_name", ""),
        "client_name": info.get("client_name", ""),
        "connection_name": amnezia_client_connection_name(info),
        "config_uploaded": conf_path.is_file(),
        "config_filename": info.get("config_filename", ""),
        "uploaded_at": uploaded_at,
        "interface_id": info.get("interface_id", ""),
        "applied_at": info.get("applied_at", ""),
        "config_dirty": bool(uploaded_at) and applied_uploaded_at != uploaded_at,
    }


def public_amnezia_client(router, profile, domain_lists=None):
    if domain_lists is None:
        domain_lists = load_domain_lists()["lists"]
    info = profile if isinstance(profile, dict) else new_amnezia_client_profile()
    router_id = router["id"]
    active_slot = normalize_amnezia_config_slot(info.get("active_config"), "primary")
    configs_public = {
        slot: public_amnezia_client_config(
            router_id, amnezia_profile_config(info, slot), slot
        )
        for slot in AMNEZIA_CLIENT_CONFIG_SLOTS
    }
    active_config = configs_public[active_slot]
    excluded = [
        str(item)
        for item in (info.get("excluded_domain_lists") or [])
        if isinstance(item, str)
    ]
    overrides = normalize_domain_list_overrides(info.get("domain_list_overrides"))
    interface_id = active_config.get("interface_id", "")
    selected = amnezia_selected_domain_lists(domain_lists, info)
    signature = domain_routes_signature(interface_id, selected)
    applied_signature = str(info.get("domain_routes_applied_signature") or "")
    return {
        "router_id": router_id,
        "router_name": router.get("name") or router["ip"],
        "router_ip": router.get("ip") or "",
        "enabled": bool(info.get("enabled")),
        "active_config": active_slot,
        "configs": configs_public,
        "remote_server_id": active_config.get("remote_server_id", ""),
        "remote_server_name": active_config.get("remote_server_name", ""),
        "client_name": active_config.get("client_name", ""),
        "connection_name": active_config.get("connection_name", ""),
        "config_uploaded": active_config.get("config_uploaded", False),
        "config_filename": active_config.get("config_filename", ""),
        "uploaded_at": active_config.get("uploaded_at", ""),
        "interface_id": interface_id,
        "applied_at": active_config.get("applied_at", ""),
        "excluded_domain_lists": excluded,
        "domain_list_overrides": overrides,
        "domain_routes_applied_at": info.get("domain_routes_applied_at", ""),
        "domain_routes_dirty": applied_signature != signature,
        "config_dirty": active_config.get("config_dirty", False),
        "updated": info.get("updated", ""),
    }


def migrate_amnezia_clients_store():
    """Переносит старые сервер-центричные назначения в профили роутеров."""
    result = {"routers": {}}
    try:
        old_servers = load_amnezia().get("servers") or []
        remote_servers = load_awg_remote_servers().get("servers") or []
    except Exception:  # noqa: BLE001
        return result
    # Сначала включённые серверы, чтобы приоритет был у активного подключения.
    old_servers = sorted(
        old_servers, key=lambda item: 1 if item.get("enabled") else 0, reverse=True
    )
    for server in old_servers:
        if not isinstance(server, dict):
            continue
        server_name = str(server.get("name") or "").strip()
        if not server_name:
            continue
        remote_match = next(
            (
                item
                for item in remote_servers
                if str(item.get("name") or "").strip().lower() == server_name.lower()
            ),
            None,
        )
        for router_id, assignment in (server.get("routers") or {}).items():
            if router_id in result["routers"] or not ID_RE.match(str(router_id or "")):
                continue
            if not isinstance(assignment, dict):
                assignment = {}
            old_conf = amnezia_conf_path(server["id"], router_id)
            filename = str(assignment.get("config_filename") or old_conf.name or "peer.conf")
            client_name = filename[:-5] if filename.lower().endswith(".conf") else filename
            if old_conf.is_file():
                try:
                    content = old_conf.read_text(encoding="utf-8", errors="replace")
                    new_conf = amnezia_client_conf_path(router_id, "primary")
                    new_conf.parent.mkdir(parents=True, exist_ok=True)
                    try:
                        os.chmod(new_conf.parent, 0o700)
                    except OSError:
                        pass
                    atomic_write_text(new_conf, content, mode=0o600)
                except OSError:
                    pass
            profile = new_amnezia_client_profile()
            profile.update(
                {
                    "enabled": bool(server.get("enabled")),
                    "excluded_domain_lists": list(
                        assignment.get("excluded_domain_lists") or []
                    ),
                    "domain_list_overrides": normalize_domain_list_overrides(
                        assignment.get("domain_list_overrides")
                    ),
                    "domain_routes_applied_at": str(
                        assignment.get("domain_routes_applied_at") or ""
                    ),
                    "domain_routes_applied_signature": str(
                        assignment.get("domain_routes_applied_signature") or ""
                    ),
                    "updated": str(server.get("updated") or ""),
                }
            )
            primary = amnezia_profile_config(profile, "primary")
            primary.update(
                {
                    "remote_server_id": str(remote_match.get("id") or "")
                    if remote_match
                    else "",
                    "remote_server_name": server_name,
                    "client_name": client_name,
                    "config_filename": filename,
                    "uploaded_at": str(assignment.get("uploaded_at") or ""),
                    "applied_at": str(assignment.get("applied_at") or ""),
                    "applied_config_uploaded_at": str(
                        assignment.get("applied_config_uploaded_at") or ""
                    ),
                    "interface_id": str(assignment.get("interface_id") or ""),
                }
            )
            result["routers"][router_id] = profile
    return result


#------------------------------------Серверы AmneziaWG 3.1 (удалённые VPN-серверы)------------------------------------

SSH_HOST_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")
SSH_USER_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}$")


class RemoteError(Exception):
    """Ошибка SSH/удалённого бэкенда AmneziaWG."""


def load_awg_remote_servers():
    data = load_json_file(AWG_REMOTE_SERVERS_FILE, {"servers": []})
    servers = data.get("servers") if isinstance(data, dict) else None
    if not isinstance(servers, list):
        return {"servers": []}
    cleaned = []
    for item in servers:
        if not isinstance(item, dict):
            continue
        if not item.get("id") or not item.get("name") or not item.get("host"):
            continue
        if not item.get("username"):
            item["username"] = "root"
        try:
            item["port"] = int(item.get("port") or 22)
        except (TypeError, ValueError):
            item["port"] = 22
        if item.get("auth_type") not in ("key", "password"):
            item["auth_type"] = "key" if item.get("has_key") else "password"
        cleaned.append(item)
    return {"servers": cleaned}


def save_awg_remote_servers(data):
    atomic_write_json(AWG_REMOTE_SERVERS_FILE, data, mode=0o600)


def find_awg_remote_server(store, server_id):
    for server in store.get("servers", []):
        if server.get("id") == server_id:
            return server
    return None


def awg_remote_key_path(server_id):
    return AWG_REMOTE_KEYS_DIR / f"{server_id}.key"


def public_awg_remote_server(server):
    return {
        "id": server["id"],
        "name": server["name"],
        "host": server["host"],
        "port": int(server.get("port") or 22),
        "username": server.get("username") or "root",
        "auth_type": server.get("auth_type") or "password",
        "has_key": awg_remote_key_path(server["id"]).is_file(),
        "backend_version": server.get("backend_version", ""),
        "backend_installed_at": server.get("backend_installed_at", ""),
        "last_status_at": server.get("last_status_at", ""),
        "clients_cached_at": server.get("clients_cached_at", ""),
        "clients_count": len(server.get("clients_cache") or []),
        "created": server.get("created", ""),
        "updated": server.get("updated", ""),
    }


def extract_awg_clients_cache(status_result):
    clients = status_result.get("clients") if isinstance(status_result, dict) else None
    if not isinstance(clients, list):
        return []
    cleaned = []
    for item in clients:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        cleaned.append(
            {
                "name": name,
                "ip": str(item.get("ip") or ""),
                "client_ipv6": str(item.get("client_ipv6") or ""),
                "status": str(item.get("status") or ""),
                "status_code": str(item.get("status_code") or ""),
                "expires_at": item.get("expires_at"),
                "config_available": bool(item.get("config_available", True)),
                "vpnuri_available": bool(item.get("vpnuri_available", False)),
                "rx": item.get("rx", 0),
                "tx": item.get("tx", 0),
                "last_handshake": item.get("last_handshake", 0),
            }
        )
    return cleaned


def build_amnezia_peer_options(remote_servers):
    options = []
    servers_info = []
    for server in remote_servers:
        cache = server.get("clients_cache")
        if not isinstance(cache, list):
            cache = []
        server_clients = []
        for item in cache:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            if not name:
                continue
            option = {
                "server_id": server["id"],
                "server_name": server.get("name", ""),
                "client_name": name,
                "ip": str(item.get("ip") or ""),
                "status": str(item.get("status") or ""),
                "status_code": str(item.get("status_code") or ""),
                "config_available": bool(item.get("config_available", True)),
            }
            options.append(option)
            server_clients.append(option)
        servers_info.append(
            {
                "id": server["id"],
                "name": server.get("name", ""),
                "host": server.get("host", ""),
                "port": int(server.get("port") or 22),
                "clients_cached_at": server.get("clients_cached_at", ""),
                "clients": server_clients,
            }
        )
    return {"options": options, "servers": servers_info}


def normalize_ssh_host(value):
    raw = str(value or "").strip()
    if not raw:
        raise ApiError(400, "Укажите адрес или домен VPN-сервера")
    if len(raw) > 253 or any(ch in raw for ch in " \t\r\n/@"):
        raise ApiError(400, "Некорректный адрес VPN-сервера")
    try:
        parsed = ipaddress.ip_address(raw.strip("[]"))
        return str(parsed)
    except ValueError:
        pass
    if not SSH_HOST_RE.match(raw):
        raise ApiError(400, "Некорректный адрес или домен VPN-сервера")
    return raw


def normalize_ssh_port(value):
    try:
        port = int(str(value or "22").strip())
    except ValueError:
        raise ApiError(400, "Некорректный SSH-порт")
    if not 1 <= port <= 65535:
        raise ApiError(400, "SSH-порт должен быть в диапазоне 1–65535")
    return port


def normalize_ssh_user(value):
    raw = str(value or "root").strip()
    if not SSH_USER_RE.match(raw):
        raise ApiError(400, "Некорректное имя пользователя SSH")
    return raw


def normalize_private_key(value):
    raw = str(value or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not raw:
        return ""
    if len(raw.encode("utf-8")) > 32 * 1024:
        raise ApiError(413, "Слишком длинный приватный ключ SSH")
    if "PRIVATE KEY" not in raw or "-----BEGIN" not in raw:
        raise ApiError(400, "Некорректный приватный ключ SSH (ожидается PEM/OpenSSH)")
    return raw + "\n"


def _ssh_target(server):
    host = server["host"]
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"{server.get('username') or 'root'}@{host}"


def _ssh_env(server):
    env = dict(os.environ)
    # Контейнер работает от UID 1000 без домашнего каталога на read-only rootfs;
    # ssh не должен пытаться писать в /root или зависеть от HOME хоста.
    env["HOME"] = "/tmp"
    askpass_path = None
    if server.get("auth_type") == "password":
        fd, askpass_path = tempfile.mkstemp(
            prefix="keenetic-ssh-askpass-", suffix=".sh", dir="/tmp"
        )
        try:
            os.fchmod(fd, 0o700)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fd = None
                fh.write('#!/bin/sh\nprintf \'%s\\n\' "$KEENETIC_SSH_PASSWORD"\n')
        except Exception:
            if fd is not None:
                os.close(fd)
            try:
                os.unlink(askpass_path)
            except OSError:
                pass
            raise
        env["KEENETIC_SSH_PASSWORD"] = str(server.get("password") or "")
        env["SSH_ASKPASS"] = askpass_path
        env["SSH_ASKPASS_REQUIRE"] = "force"
        env["DISPLAY"] = ":0"
    return env, askpass_path


def ssh_exec(server, remote_command, input_data=None, timeout=30):
    if shutil.which("ssh") is None:
        raise RemoteError("В контейнере не установлен SSH-клиент (openssh-client)")
    env, askpass_path = _ssh_env(server)
    args = [
        "ssh",
        "-F",
        "/dev/null",
        "-o",
        "ConnectTimeout=10",
        "-o",
        "StrictHostKeyChecking=accept-new",
        "-o",
        f"UserKnownHostsFile={AWG_REMOTE_KNOWN_HOSTS}",
        "-o",
        "LogLevel=ERROR",
        "-o",
        "ServerAliveInterval=15",
        "-o",
        "ServerAliveCountMax=3",
        "-o",
        "IdentitiesOnly=yes",
        "-o",
        "NumberOfPasswordPrompts=1",
        "-p",
        str(int(server.get("port") or 22)),
    ]
    if server.get("auth_type") == "key":
        key_path = awg_remote_key_path(server["id"])
        if not key_path.is_file():
            raise RemoteError("Не найден сохранённый приватный ключ SSH для этого сервера")
        args += [
            "-i",
            str(key_path),
            "-o",
            "PreferredAuthentications=publickey",
            "-o",
            "PasswordAuthentication=no",
            "-o",
            "BatchMode=yes",
        ]
    else:
        args += [
            "-o",
            "PubkeyAuthentication=no",
            "-o",
            "PreferredAuthentications=password,keyboard-interactive",
            "-o",
            "BatchMode=no",
        ]
    args += [_ssh_target(server), remote_command]
    data = input_data.encode("utf-8") if isinstance(input_data, str) else input_data
    kwargs = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "timeout": timeout,
        "env": env,
    }
    if data is not None:
        kwargs["input"] = data
    else:
        kwargs["stdin"] = subprocess.DEVNULL
    try:
        proc = subprocess.run(args, **kwargs)
    except subprocess.TimeoutExpired:
        raise RemoteError(
            f"SSH-команда на {server.get('host')} не завершилась за {timeout} с"
        )
    except OSError as exc:
        raise RemoteError(f"Не удалось запустить ssh: {exc}")
    finally:
        if askpass_path:
            try:
                os.unlink(askpass_path)
            except OSError:
                pass
    return {
        "rc": proc.returncode,
        "stdout": proc.stdout.decode("utf-8", errors="replace"),
        "stderr": proc.stderr.decode("utf-8", errors="replace"),
    }


def parse_agent_response(text):
    raw = (text or "").strip()
    if not raw:
        return None
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        value = None
    if isinstance(value, dict):
        return value
    for line in reversed(raw.splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
    return None


def awg_agent_request(server, payload, timeout=90, allow_fail=False):
    proc = ssh_exec(
        server,
        f"python3 {AWG_AGENT_REMOTE_PATH}",
        input_data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        timeout=timeout,
    )
    parsed = parse_agent_response(proc.get("stdout", ""))
    if parsed is None:
        err = (proc.get("stderr") or proc.get("stdout") or "").strip()
        if proc.get("rc") == 255:
            raise RemoteError(
                f"SSH к {server.get('host')}:{server.get('port')}: {err or 'ошибка подключения'}"
            )
        raise RemoteError(
            f"Удалённый бэкенд вернул некорректный ответ (rc={proc.get('rc')}): "
            f"{err[-1000:] or 'пустой stdout'}"
        )
    if not parsed.get("ok") and not allow_fail:
        raise RemoteError(str(parsed.get("error") or "Ошибка удалённого бэкенда"))
    return parsed


def install_awg_agent(server):
    try:
        source = AWG_AGENT_SOURCE.read_text(encoding="utf-8")
    except OSError as exc:
        raise RemoteError(f"Не удалось прочитать исходник бэкенда {AWG_AGENT_SOURCE}: {exc}")
    remote_cmd = (
        "umask 077 && mkdir -p /usr/local/sbin && "
        f"cat > {AWG_AGENT_REMOTE_PATH}.new && "
        f"chmod 700 {AWG_AGENT_REMOTE_PATH}.new && "
        f"mv -f {AWG_AGENT_REMOTE_PATH}.new {AWG_AGENT_REMOTE_PATH}"
    )
    proc = ssh_exec(server, remote_cmd, input_data=source, timeout=45)
    if proc.get("rc") != 0:
        detail = (proc.get("stderr") or proc.get("stdout") or "").strip()
        raise RemoteError(
            f"Не удалось установить бэкенд на {server.get('host')}: "
            f"{detail[-1000:] or 'SSH вернул ошибку'}"
        )
    return awg_agent_request(server, {"command": "probe"}, timeout=45)


#------------------------------------Группы роутеров------------------------------------

def load_groups():
    data = load_json_file(GROUPS_FILE, {"groups": []})
    groups = data.get("groups") if isinstance(data, dict) else None
    if not isinstance(groups, list):
        return {"groups": []}
    cleaned = []
    for item in groups:
        if not isinstance(item, dict) or not item.get("id") or not item.get("name"):
            continue
        if not isinstance(item.get("router_ids"), list):
            item["router_ids"] = []
        if not isinstance(item.get("settings"), dict):
            item["settings"] = {}
        cleaned.append(item)
    return {"groups": cleaned}


def save_groups(data):
    atomic_write_json(GROUPS_FILE, data, mode=0o600)


def find_group(data, group_id):
    for group in data.get("groups", []):
        if group.get("id") == group_id:
            return group
    return None


def normalize_group_settings(data):
    if not isinstance(data, dict):
        raise ApiError(400, "Настройки группы должны быть объектом")
    disable_ipv6 = data.get("disable_ipv6", False)
    ignore_isp_dns = data.get("ignore_isp_dns", False)
    if not isinstance(disable_ipv6, bool) or not isinstance(ignore_isp_dns, bool):
        raise ApiError(400, "Флаги disable_ipv6 и ignore_isp_dns должны быть true или false")
    doh = data.get("doh_servers", [])
    if not isinstance(doh, list):
        raise ApiError(400, "doh_servers должен быть списком")
    selected = set()
    for url in doh:
        if not isinstance(url, str) or url not in DOH_URLS:
            raise ApiError(400, f"Недопустимый DoH-сервер: {url}")
        selected.add(url)
    return {
        "disable_ipv6": disable_ipv6,
        "ignore_isp_dns": ignore_isp_dns,
        "doh_servers": [url for url in DOH_URLS if url in selected],
    }


def normalize_group_router_ids(value, routers_by_id, require_nonempty=True):
    if not isinstance(value, list):
        raise ApiError(400, "router_ids должен быть списком")
    result = []
    for raw in value:
        if not isinstance(raw, str) or raw not in routers_by_id:
            raise ApiError(400, f"Роутер не найден: {raw}")
        if raw not in result:
            result.append(raw)
    if require_nonempty and not result:
        raise ApiError(400, "Выберите хотя бы один роутер")
    return result


def public_group(group):
    settings = group.get("settings") or {}
    return {
        "id": group["id"],
        "name": group["name"],
        "router_ids": group.get("router_ids", []),
        "settings": {
            "disable_ipv6": bool(settings.get("disable_ipv6", False)),
            "ignore_isp_dns": bool(settings.get("ignore_isp_dns", False)),
            "doh_servers": list(settings.get("doh_servers", [])),
        },
        "created": group.get("created", ""),
        "updated": group.get("updated", ""),
        "applied_at": group.get("applied_at", ""),
        "last_attempt": group.get("last_attempt", ""),
        "dirty": bool(group.get("dirty", True)),
    }


#------------------------------------Отложенное применение------------------------------------

TASK_ACTION_GROUP_APPLY = "group_apply"
TASK_ACTION_WG_APPLY = "wg_apply"
TASK_ACTION_AMNEZIA_CLIENT_SWITCH = "amnezia_client_switch"
TASK_ACTION_AMNEZIA_CLIENT_ROUTES = "amnezia_client_routes"
TASK_ACTION_AMNEZIA_CLIENT_TOGGLE = "amnezia_client_toggle"
TASK_ACTIONS = (
    TASK_ACTION_GROUP_APPLY,
    TASK_ACTION_WG_APPLY,
    TASK_ACTION_AMNEZIA_CLIENT_SWITCH,
    TASK_ACTION_AMNEZIA_CLIENT_ROUTES,
    TASK_ACTION_AMNEZIA_CLIENT_TOGGLE,
)
TASK_STATUS_LABELS = {
    "pending": "ожидает",
    "running": "выполняется",
    "done": "выполнено",
    "failed": "ошибка",
    "cancelled": "отменено",
}
MAX_STORED_FINISHED_TASKS = 100


def load_scheduled_tasks():
    data = load_json_file(SCHEDULED_TASKS_FILE, {"tasks": []})
    tasks = data.get("tasks") if isinstance(data, dict) else None
    if not isinstance(tasks, list):
        return {"tasks": []}
    cleaned = []
    for item in tasks:
        if not isinstance(item, dict):
            continue
        if not str(item.get("id") or "") or item.get("action") not in TASK_ACTIONS:
            continue
        if not str(item.get("run_at") or ""):
            continue
        status = str(item.get("status") or "pending")
        if status not in TASK_STATUS_LABELS:
            status = "pending"
        item["status"] = status
        if not isinstance(item.get("payload"), dict):
            item["payload"] = {}
        if not isinstance(item.get("results"), list):
            item["results"] = []
        cleaned.append(item)
    return {"tasks": cleaned}


def _prune_scheduled_tasks(tasks):
    pending = [t for t in tasks if t.get("status") in ("pending", "running")]
    finished = [t for t in tasks if t.get("status") not in ("pending", "running")]
    finished.sort(
        key=lambda t: str(t.get("finished_at") or t.get("created") or ""),
        reverse=True,
    )
    return pending + finished[:MAX_STORED_FINISHED_TASKS]


def save_scheduled_tasks(data):
    tasks = data.get("tasks") if isinstance(data, dict) else []
    if not isinstance(tasks, list):
        tasks = []
    atomic_write_json(SCHEDULED_TASKS_FILE, {"tasks": _prune_scheduled_tasks(tasks)}, mode=0o600)


def public_scheduled_task(task):
    return {
        "id": task.get("id", ""),
        "action": task.get("action", ""),
        "label": task.get("label", ""),
        "run_at": task.get("run_at", ""),
        "created": task.get("created", ""),
        "status": task.get("status", "pending"),
        "started_at": task.get("started_at", ""),
        "finished_at": task.get("finished_at", ""),
        "error": task.get("error", ""),
        "results": task.get("results") or [],
    }


def list_public_scheduled_tasks():
    with TASK_LOCK:
        tasks = load_scheduled_tasks()["tasks"]
    active = sorted(
        (t for t in tasks if t.get("status") in ("pending", "running")),
        key=lambda t: (0 if t.get("status") == "running" else 1, str(t.get("run_at") or "")),
    )
    finished = sorted(
        (t for t in tasks if t.get("status") not in ("pending", "running")),
        key=lambda t: str(t.get("finished_at") or t.get("created") or ""),
        reverse=True,
    )
    return [public_scheduled_task(t) for t in active + finished[:50]]


def parse_task_run_at(value):
    if not isinstance(value, str) or not value.strip():
        raise ApiError(400, "Укажите дату и время применения")
    raw = value.strip()
    if raw.endswith("Z") or raw.endswith("z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        raise ApiError(400, "Некорректная дата и время (ожидается ISO 8601)")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    parsed = parsed.astimezone(timezone.utc)
    if parsed <= datetime.now(timezone.utc):
        raise ApiError(400, "Дата и время применения должны быть в будущем")
    return parsed.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_task_time(value):
    raw = str(value or "").strip()
    if not raw:
        return None
    if raw.endswith("Z") or raw.endswith("z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def prepare_scheduled_task(data):
    if not isinstance(data, dict):
        raise ApiError(400, "Ожидался JSON-объект")
    action = str(data.get("action") or "").strip()
    if action not in TASK_ACTIONS:
        raise ApiError(400, "Неподдерживаемый тип отложенной операции")
    run_at = parse_task_run_at(data.get("run_at"))
    raw_payload = data.get("payload", {})
    if raw_payload is None:
        raw_payload = {}
    if not isinstance(raw_payload, dict):
        raise ApiError(400, "Поле payload должно быть объектом")

    with STATE_LOCK:
        routers = load_routers()
        routers_by_id = {r["id"]: r for r in routers}

        if action == TASK_ACTION_GROUP_APPLY:
            group_id = str(raw_payload.get("group_id") or "")
            if not ID_RE.match(group_id):
                raise ApiError(400, "Некорректный ID группы")
            group = find_group(load_groups(), group_id)
            if group is None:
                raise ApiError(404, "Группа не найдена")
            router_ids = [
                rid for rid in group.get("router_ids", []) if rid in routers_by_id
            ]
            if not router_ids:
                raise ApiError(400, "В группе нет добавленных роутеров")
            settings = normalize_group_settings(group.get("settings") or {})
            payload = {
                "group_id": group_id,
                "snapshot": {
                    "name": group["name"],
                    "settings": copy.deepcopy(settings),
                    "router_ids": list(router_ids),
                    "updated": group.get("updated", ""),
                },
            }
            label = f"Группа «{group['name']}»: применить настройки"

        elif action == TASK_ACTION_WG_APPLY:
            router_id = str(raw_payload.get("router_id") or "")
            server_id = str(raw_payload.get("server_id") or "")
            if not ID_RE.match(router_id):
                raise ApiError(400, "Некорректный ID роутера")
            if not ID_RE.match(server_id):
                raise ApiError(400, "Некорректный ID WireGuard-сервера")
            router = routers_by_id.get(router_id)
            if router is None:
                raise ApiError(404, "Роутер не найден")
            server = find_wg_server(load_wg_servers(router_id), server_id)
            if server is None:
                raise ApiError(404, "WireGuard-сервер не найден")
            display_name = server.get("display_name") or server.get("name") or "WireGuard"
            payload = {
                "router_id": router_id,
                "server_id": server_id,
                "snapshot": copy.deepcopy(server),
            }
            label = (
                f"WireGuard «{display_name}» → "
                f"{router.get('name') or router['ip']}"
            )

        elif action == TASK_ACTION_AMNEZIA_CLIENT_SWITCH:
            router_id = str(raw_payload.get("router_id") or "")
            if not ID_RE.match(router_id):
                raise ApiError(400, "Некорректный ID роутера")
            router = routers_by_id.get(router_id)
            if router is None:
                raise ApiError(404, "Роутер не найден")
            raw_slot = raw_payload.get("slot")
            if raw_slot is not None and str(raw_slot).strip().lower() not in AMNEZIA_CLIENT_CONFIG_SLOTS:
                raise ApiError(400, "Конфиг должен быть primary или backup")
            profile = load_amnezia_clients()["routers"].get(router_id)
            if profile is None:
                raise ApiError(404, "Для роутера ещё не выбран конфиг пира")
            if raw_slot is None:
                current_slot = normalize_amnezia_config_slot(
                    profile.get("active_config"), "primary"
                )
                slot = "backup" if current_slot == "primary" else "primary"
            else:
                slot = normalize_amnezia_config_slot(raw_slot, "primary")
            if not amnezia_client_conf_path(router_id, slot).is_file():
                slot_label = "резервный" if slot == "backup" else "основной"
                raise ApiError(400, f"Сначала выберите {slot_label} конфиг пира")
            slot_label = "резервный" if slot == "backup" else "основной"
            payload = {"router_id": router_id, "slot": slot}
            label = (
                f"AmneziaWG {router.get('name') or router['ip']}: "
                f"переключить на {slot_label} конфиг"
            )

        elif action == TASK_ACTION_AMNEZIA_CLIENT_ROUTES:
            router_id = str(raw_payload.get("router_id") or "")
            if not ID_RE.match(router_id):
                raise ApiError(400, "Некорректный ID роутера")
            router = routers_by_id.get(router_id)
            if router is None:
                raise ApiError(404, "Роутер не найден")
            payload = {"router_id": router_id}
            if "list_ids" in raw_payload:
                domain_lists = load_domain_lists()["lists"]
                payload["list_ids"] = normalize_selected_domain_list_ids(
                    raw_payload.get("list_ids"), domain_lists
                )
            label = (
                f"AmneziaWG {router.get('name') or router['ip']}: "
                "применить DNS-маршруты"
            )

        elif action == TASK_ACTION_AMNEZIA_CLIENT_TOGGLE:
            router_id = str(raw_payload.get("router_id") or "")
            if not ID_RE.match(router_id):
                raise ApiError(400, "Некорректный ID роутера")
            router = routers_by_id.get(router_id)
            if router is None:
                raise ApiError(404, "Роутер не найден")
            enabled = raw_payload.get("enabled")
            if not isinstance(enabled, bool):
                raise ApiError(400, "Поле enabled должно быть true или false")
            payload = {"router_id": router_id, "enabled": enabled}
            label = (
                f"AmneziaWG {router.get('name') or router['ip']}: "
                f"{'включить' if enabled else 'выключить'} подключение"
            )

        else:  # pragma: no cover - защита от рассинхронизации списка действий
            raise ApiError(400, "Неподдерживаемый тип отложенной операции")

    timestamp = now_iso()
    task = {
        "id": uuid.uuid4().hex[:12],
        "action": action,
        "label": label,
        "run_at": run_at,
        "created": timestamp,
        "status": "pending",
        "started_at": "",
        "finished_at": "",
        "payload": payload,
        "results": [],
        "error": "",
    }
    with TASK_LOCK:
        store = load_scheduled_tasks()
        store["tasks"].append(task)
        save_scheduled_tasks(store)
    log.info(
        "Запланировано применение %s (%s) на %s",
        action,
        task["id"],
        run_at,
    )
    return task


class TaskDispatchContext:
    """Минимальный контекст для вызова обработчиков операций вне HTTP-запроса."""

    def __init__(self, body=None):
        self._body = dict(body or {})
        self.status = None
        self.payload = None

    def _read_json(self, allow_empty=False):
        data = dict(self._body)
        if not data and not allow_empty:
            raise ApiError(400, "Пустое тело запроса")
        return data

    def _json(self, status, payload, extra_headers=None):
        self.status = status
        self.payload = payload


def execute_scheduled_task(task):
    action = task.get("action")
    payload = task.get("payload") or {}
    ctx = TaskDispatchContext()

    if action == TASK_ACTION_GROUP_APPLY:
        Handler._apply_group(
            ctx,
            str(payload.get("group_id") or ""),
            snapshot=payload.get("snapshot"),
        )
    elif action == TASK_ACTION_WG_APPLY:
        Handler._apply_wg_server(
            ctx,
            str(payload.get("router_id") or ""),
            str(payload.get("server_id") or ""),
            snapshot=payload.get("snapshot"),
        )
    elif action == TASK_ACTION_AMNEZIA_CLIENT_SWITCH:
        ctx._body = {"slot": payload.get("slot")}
        Handler._switch_amnezia_client_config(ctx, str(payload.get("router_id") or ""))
    elif action == TASK_ACTION_AMNEZIA_CLIENT_ROUTES:
        body = {}
        if "list_ids" in payload:
            body["list_ids"] = payload.get("list_ids")
        ctx._body = body
        Handler._apply_amnezia_client_domain_routes(
            ctx, str(payload.get("router_id") or "")
        )
    elif action == TASK_ACTION_AMNEZIA_CLIENT_TOGGLE:
        ctx._body = {"enabled": payload.get("enabled")}
        Handler._toggle_amnezia_client(ctx, str(payload.get("router_id") or ""))
    else:
        raise RuntimeError(f"Неизвестное действие задачи: {action}")

    if ctx.status is None:
        raise RuntimeError("Операция не вернула результат")
    if ctx.status >= 400:
        error = ""
        if isinstance(ctx.payload, dict):
            error = str(ctx.payload.get("error") or "")
        raise ApiError(ctx.status, error or f"HTTP {ctx.status}")

    data = ctx.payload if isinstance(ctx.payload, dict) else {}
    results = data.get("results") if isinstance(data.get("results"), list) else []
    ok = bool(data.get("ok", True))
    if ok:
        return "done", results, ""
    failed = [
        f"{item.get('router_name') or item.get('router_ip') or 'роутер'}: {item.get('output') or 'ошибка'}"
        for item in results
        if isinstance(item, dict) and not item.get("ok")
    ]
    error = "; ".join(failed) or "Операция завершилась с ошибкой"
    return "failed", results, error


def execute_and_finish_scheduled_task(task):
    try:
        status, results, error = execute_scheduled_task(task)
    except ApiError as exc:
        status, results, error = "failed", [], exc.message
    except Exception as exc:  # noqa: BLE001
        log.exception("Ошибка выполнения отложенной задачи %s", task.get("id"))
        status, results, error = "failed", [], str(exc)

    finished_at = now_iso()
    with TASK_LOCK:
        store = load_scheduled_tasks()
        target = next(
            (t for t in store["tasks"] if t.get("id") == task.get("id")), None
        )
        if target is not None:
            target["status"] = status
            target["finished_at"] = finished_at
            target["results"] = results
            target["error"] = error
            save_scheduled_tasks(store)
    log.info(
        "Отложенная задача %s (%s): %s%s",
        task.get("id"),
        task.get("action"),
        status,
        f" — {error}" if error else "",
    )


def claim_next_due_scheduled_task():
    now = datetime.now(timezone.utc)
    with TASK_LOCK:
        store = load_scheduled_tasks()
        due = []
        for task in store["tasks"]:
            if task.get("status") != "pending":
                continue
            run_at = parse_task_time(task.get("run_at"))
            if run_at is None or run_at <= now:
                due.append((run_at or now, task))
        if not due:
            return None
        due.sort(key=lambda item: item[0])
        task = due[0][1]
        task["status"] = "running"
        task["started_at"] = now_iso()
        save_scheduled_tasks(store)
        return copy.deepcopy(task)


def recover_interrupted_scheduled_tasks():
    with TASK_LOCK:
        store = load_scheduled_tasks()
        changed = False
        for task in store["tasks"]:
            if task.get("status") == "running":
                task["status"] = "failed"
                task["finished_at"] = now_iso()
                task["error"] = "Выполнение прервано перезапуском приложения"
                changed = True
        if changed:
            save_scheduled_tasks(store)


def scheduler_loop():
    recover_interrupted_scheduled_tasks()
    while not SCHEDULER_STOP.is_set():
        try:
            task = claim_next_due_scheduled_task()
            if task is not None:
                execute_and_finish_scheduled_task(task)
                continue
        except Exception:  # noqa: BLE001
            log.exception("Ошибка планировщика отложенных задач")
        SCHEDULER_STOP.wait(1.0)


def start_scheduler():
    thread = threading.Thread(
        target=scheduler_loop,
        name="keenetic-swarm-scheduler",
        daemon=True,
    )
    thread.start()
    return thread


#------------------------------------RCI API Keenetic------------------------------------

def _json_error_messages(obj):
    messages = []
    if isinstance(obj, dict):
        status = obj.get("status")
        if isinstance(status, str) and status.lower() == "error":
            messages.append(str(obj.get("message") or obj.get("code") or "ошибка роутера"))
        elif isinstance(status, list):
            for item in status:
                if isinstance(item, dict) and str(item.get("status", "")).lower() == "error":
                    messages.append(str(item.get("message") or item.get("code") or "ошибка роутера"))
        for key, value in obj.items():
            if key == "status":
                continue
            if isinstance(value, (dict, list)):
                messages.extend(_json_error_messages(value))
    elif isinstance(obj, list):
        for item in obj:
            messages.extend(_json_error_messages(item))
    return messages


def _find_key(obj, key):
    if isinstance(obj, dict):
        if key in obj and isinstance(obj[key], str) and obj[key]:
            return obj[key]
        for value in obj.values():
            found = _find_key(value, key)
            if found:
                return found
    elif isinstance(obj, list):
        for item in obj:
            found = _find_key(item, key)
            if found:
                return found
    return ""


def _is_missing_interface(message):
    text = (message or "").lower()
    return any(
        token in text
        for token in (
            "unable to find",
            "no such interface",
            "does not exist",
            "not found",
            "unknown interface",
            "no such command",
        )
    )


def _is_soft_interface_error(message):
    text = (message or "").lower()
    return _is_missing_interface(text) or any(
        token in text
        for token in (
            "invalid argument",
            "argument parse error",
            "invalid interface",
            "not supported",
            "unsupported",
        )
    )


def _is_soft_doh_error(message):
    text = (message or "").lower()
    return any(
        token in text
        for token in (
            "unable to find",
            "not found",
            "no such",
            "does not exist",
            "empty",
        )
    )


class RciClient:
    """Минимальный клиент RCI Keenetic с challenge/response-аутентификацией."""

    def __init__(self, router, timeout=RCI_TIMEOUT):
        self.router = router
        self.base = router["url"].rstrip("/")
        self.login = router["login"]
        self.password = router["password"]
        self.timeout = timeout
        self.cookie_key = (router["id"], hashlib.sha256(router["password"].encode()).hexdigest())
        with COOKIE_LOCK:
            self.cookie = COOKIE_CACHE.get(self.cookie_key, "")

    def _raw(self, method, path, body=None, include_cookie=True, extra_headers=None, timeout=None):
        headers = {"Accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if include_cookie and self.cookie:
            headers["Cookie"] = self.cookie
        if extra_headers:
            headers.update(extra_headers)
        request = urllib.request.Request(
            self.base + path, data=data, headers=headers, method=method
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout or self.timeout) as resp:
                return resp.status, resp.headers, resp.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.headers, exc.read()
        except urllib.error.URLError as exc:
            raise RciError(f"Роутер недоступен: {exc.reason}")
        except TimeoutError:
            raise RciError("Таймаут соединения с роутером")

    def _authenticate(self, force=False):
        if self.cookie and not force:
            return
        status, headers, _ = self._raw("GET", "/auth", include_cookie=False)
        if status in (200, 201, 202):
            return
        if status != 401:
            raise RciError(f"Ошибка авторизации на роутере: HTTP {status}")
        lower = {str(key).lower(): str(value) for key, value in headers.items()}
        realm = lower.get("x-ndm-realm", "")
        challenge = lower.get("x-ndm-challenge", "")
        cookie = lower.get("set-cookie", "").split(";", 1)[0].strip()
        if not cookie or not challenge:
            raise RciError("Роутер не вернул параметры авторизации")
        md5_hash = hashlib.md5(
            f"{self.login}:{realm}:{self.password}".encode("utf-8")
        ).hexdigest()
        sha_hash = hashlib.sha256((challenge + md5_hash).encode("utf-8")).hexdigest()
        status2, _, body2 = self._raw(
            "POST",
            "/auth",
            body={"login": self.login, "password": sha_hash},
            include_cookie=False,
            extra_headers={"Cookie": cookie},
        )
        if status2 >= 400:
            raise RciError("Не удалось авторизоваться на роутере (проверьте логин и пароль)")
        self.cookie = cookie
        with COOKIE_LOCK:
            COOKIE_CACHE[self.cookie_key] = cookie
        if not body2:
            log.debug("Аутентификация на %s успешна", self.router.get("ip"))

    def request(self, method, path, payload=None, timeout=None):
        self._authenticate()
        status, _, body = self._raw(method, path, body=payload, timeout=timeout)
        if status == 401:
            self._authenticate(force=True)
            status, _, body = self._raw(method, path, body=payload, timeout=timeout)
        text = body.decode("utf-8", errors="replace")
        if status >= 400:
            raise RciError(f"HTTP {status}: {text.strip()[:500] or 'ошибка роутера'}")
        return text

    def get_json(self, path, timeout=None):
        text = self.request("GET", path, timeout=timeout)
        if not text.strip():
            return {}
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            raise RciError(f"Роутер вернул некорректный JSON на GET {path}")

    def post_rci(self, payload, tolerate=None, timeout=None, path="/rci/"):
        text = self.request("POST", path, payload, timeout=timeout)
        data = {}
        if text.strip():
            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                raise RciError("Роутер вернул некорректный JSON в ответ на команду")
        messages = _json_error_messages(data)
        if tolerate:
            messages = [msg for msg in messages if not tolerate(msg)]
        if messages:
            raise RciError("; ".join(dict.fromkeys(messages)))
        return data

    def parse_detailed(self, commands, tolerate=None, timeout=None):
        results = []
        for start in range(0, len(commands), 100):
            chunk = commands[start:start + 100]
            payload = [{"parse": command} for command in chunk]
            text = self.request("POST", "/rci/", payload, timeout=timeout)
            try:
                data = json.loads(text) if text.strip() else []
            except json.JSONDecodeError:
                raise RciError("Роутер вернул некорректный JSON на пакет команд")
            if not isinstance(data, list) or len(data) != len(chunk):
                raise RciError("Роутер вернул неожиданный ответ на пакет команд")
            for command, item in zip(chunk, data):
                statuses = []
                if isinstance(item, dict):
                    parse_obj = item.get("parse")
                    if isinstance(parse_obj, dict):
                        statuses = parse_obj.get("status") or []
                    elif isinstance(item.get("status"), list):
                        statuses = item.get("status")
                if not isinstance(statuses, list):
                    statuses = []
                messages = []
                ok = True
                for entry in statuses:
                    if not isinstance(entry, dict):
                        continue
                    entry_status = str(entry.get("status", "")).lower()
                    message = str(entry.get("message") or entry.get("code") or "").strip()
                    if entry_status == "error":
                        if tolerate and tolerate(message):
                            continue
                        ok = False
                        messages.append(message or "ошибка роутера")
                    elif message:
                        messages.append(message)
                if ok and not messages:
                    extra = _json_error_messages(item)
                    if extra:
                        if not (tolerate and all(tolerate(msg) for msg in extra)):
                            ok = False
                            messages.extend(extra)
                results.append({"command": command, "ok": ok, "messages": messages})
        return results

    def parse(self, commands, tolerate=None, timeout=None):
        details = self.parse_detailed(commands, tolerate=tolerate, timeout=timeout)
        output_lines = []
        errors = []
        for item in details:
            if item["ok"]:
                if item["messages"]:
                    output_lines.append(f"{item['command']}: {'; '.join(item['messages'])}")
            else:
                errors.append(f"{item['command']}: {'; '.join(item['messages']) or 'ошибка'}")
        return "\n".join(output_lines), errors


def rci_get_interfaces(client):
    data = client.get_json("/rci/show/interface")
    if isinstance(data, dict) and isinstance(data.get("show"), dict):
        inner = data["show"]
        if isinstance(inner.get("interface"), dict):
            data = inner["interface"]
    result = {}
    if isinstance(data, dict):
        for interface_id, info in data.items():
            if isinstance(info, dict):
                result[str(interface_id)] = info
    return result


def rci_wait_interface(client, name, timeout=8.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if name in rci_get_interfaces(client):
                return True
        except RciError:
            pass
        time.sleep(0.35)
    return False


def rci_delete_interface(client, name):
    client.post_rci(
        {"interface": {name: {"no": True}}},
        tolerate=_is_missing_interface,
        timeout=RCI_TIMEOUT,
    )


def rci_save_config(client):
    try:
        _, errors = client.parse(["system configuration save"], timeout=RCI_SAVE_TIMEOUT)
        if errors:
            return "Сохранение конфигурации: " + "; ".join(errors)
        return "Конфигурация роутера сохранена."
    except RciError as exc:
        return f"Не удалось сохранить конфигурацию: {exc}"


def rci_create_interface(client, name):
    last_error = None
    for _ in range(4):
        try:
            client.post_rci({"interface": {name: {}}}, timeout=RCI_TIMEOUT)
            last_error = None
            break
        except RciError as exc:
            last_error = exc
            time.sleep(0.5)
    if last_error is not None:
        raise last_error
    if not rci_wait_interface(client, name):
        raise RciError(f"Интерфейс {name} не появился на роутере после создания")


def rci_import_wireguard_config(client, conf_text, filename):
    encoded = base64.b64encode(conf_text.encode("utf-8")).decode("ascii")
    payload = {
        "interface": {
            "wireguard": {
                "import": encoded,
                "name": "",
                "filename": filename,
            }
        }
    }
    response = None
    try:
        text = client.request("POST", "/rci/", payload, timeout=30)
        response = json.loads(text) if text.strip() else {}
    except (RciError, json.JSONDecodeError) as first_error:
        try:
            text = client.request(
                "POST",
                "/rci/interface/wireguard/import",
                {"import": encoded, "name": "", "filename": filename},
                timeout=30,
            )
            response = json.loads(text) if text.strip() else {}
        except (RciError, json.JSONDecodeError):
            raise first_error
    created = _find_key(response, "created")
    if not created:
        messages = _json_error_messages(response)
        detail = "; ".join(dict.fromkeys(messages)) or "роутер не создал интерфейс"
        raise RciError(f"Импорт конфигурации WireGuard: {detail}")
    return created


#------------------------------------Применение WireGuard-сервера------------------------------------

def choose_free_interface_name(requested, interfaces):
    """Возвращает свободное имя интерфейса, не пересекающееся с занятыми."""
    occupied = {str(name).lower() for name in interfaces}
    if requested.lower() not in occupied:
        return requested
    match = re.match(r"^(.*?)(\d+)$", requested)
    if match:
        prefix = match.group(1)
        number = int(match.group(2)) + 1
        while f"{prefix}{number}".lower() in occupied:
            number += 1
        return f"{prefix}{number}"
    number = 1
    while f"{requested}{number}".lower() in occupied:
        number += 1
    return f"{requested}{number}"


def extract_interface_ipv4_networks(info):
    """Извлекает IPv4-сети из записи /rci/show/interface."""
    if not isinstance(info, dict):
        return []
    raw_pairs = []
    default_mask = info.get("mask")

    def collect(value, mask):
        if isinstance(value, str):
            raw_pairs.append((value, mask))
        elif isinstance(value, list):
            for item in value:
                collect(item, mask)
        elif isinstance(value, dict):
            ip_value = value.get("address") or value.get("ip")
            item_mask = value.get("mask") or mask
            if ip_value:
                raw_pairs.append((ip_value, item_mask))

    for key in ("address", "ip", "addresses", "ip-address"):
        if key in info:
            collect(info.get(key), default_mask)

    networks = []
    seen = set()
    for raw_addr, raw_mask in raw_pairs:
        addr = str(raw_addr or "").strip()
        mask = str(raw_mask or "").strip()
        if not addr:
            continue
        try:
            if "/" in addr:
                iface = ipaddress.ip_interface(addr)
            elif mask:
                iface = ipaddress.ip_interface(f"{addr}/{mask}")
            else:
                iface = ipaddress.ip_interface(f"{addr}/32")
        except ValueError:
            continue
        if iface.version != 4:
            continue
        network = iface.network
        if network.is_unspecified:
            continue
        key = str(network)
        if key not in seen:
            seen.add(key)
            networks.append(network)
    return networks


def find_interface_network_conflict(interfaces, target_network, ignore_names=()):
    ignored = {str(name).lower() for name in ignore_names}
    for name, info in interfaces.items():
        if str(name).lower() in ignored:
            continue
        for network in extract_interface_ipv4_networks(info):
            if target_network.overlaps(network):
                return name, network
    return None


def find_wg_server_network_conflict(servers, address, skip_server_id=None):
    try:
        network = ipaddress.ip_interface(address).network
    except ValueError:
        return None
    for item in servers:
        if skip_server_id and item.get("id") == skip_server_id:
            continue
        try:
            other_network = ipaddress.ip_interface(str(item.get("address") or "")).network
        except ValueError:
            continue
        if network.overlaps(other_network):
            return item, network, other_network
    return None


def find_wg_server_interface(interfaces, server):
    stored_id = server.get("applied_interface_id", "")
    if stored_id and stored_id in interfaces:
        info = interfaces.get(stored_id) or {}
        if str(info.get("type", "")).lower() == "wireguard":
            return stored_id
    display_name = str(server.get("display_name") or server.get("name") or "").strip()
    if not display_name:
        return ""
    descriptions = {display_name, f"WireGuard server {display_name}"}
    for iface_id, info in interfaces.items():
        if not isinstance(info, dict):
            continue
        if str(info.get("type", "")).lower() != "wireguard":
            continue
        if str(info.get("description", "")).strip() in descriptions:
            return iface_id
    return ""


def delete_wg_server_from_router(router, server):
    client = RciClient(router)
    interfaces = rci_get_interfaces(client)
    name = find_wg_server_interface(interfaces, server)
    if not name:
        return False, "Интерфейс сервера на роутере не найден — удалены только локальные настройки."
    rci_delete_interface(client, name)
    output = [f"Интерфейс {name} удалён с роутера"]
    output.append(rci_save_config(client))
    return True, "\n".join(output)


def apply_wg_server_to_router(router, server):
    client = RciClient(router)
    output = []

    interfaces = rci_get_interfaces(client)
    stored_id = server.get("applied_interface_id", "")
    display_name = server.get("display_name") or server["name"]
    expected_description = display_name
    legacy_description = f"WireGuard server {display_name}"
    existing_id = ""
    if stored_id and stored_id in interfaces:
        info = interfaces.get(stored_id) or {}
        if str(info.get("type", "")).lower() == "wireguard":
            existing_id = stored_id

    if not existing_id:
        # Если прошлая попытка успела создать интерфейс, но не сохранила его ID
        # в приложении, находим его по описанию и переиспользуем.
        for iface_id, info in interfaces.items():
            if not isinstance(info, dict):
                continue
            if str(info.get("type", "")).lower() != "wireguard":
                continue
            if str(info.get("description", "")).strip() in (expected_description, legacy_description):
                existing_id = iface_id
                output.append(
                    f"Найден существующий интерфейс этого сервера — обновляется без создания нового"
                )
                break

    iface = ipaddress.ip_interface(server["address"])
    target_network = iface.network
    ignore_names = [existing_id] if existing_id else []
    conflict = find_interface_network_conflict(interfaces, target_network, ignore_names)
    if conflict is not None:
        conflict_name, conflict_network = conflict
        raise RciError(
            f"Сеть {target_network} сервера «{display_name}» пересекается с сетью "
            f"{conflict_network} интерфейса {conflict_name}. "
            "Укажите другой Address сервера (другую подсеть) и примените снова."
        )

    created_new = False
    if existing_id:
        name = existing_id
        output.append(f"Обновляется существующий интерфейс {name} (без удаления)")
    else:
        name = choose_free_interface_name(server["name"], interfaces)
        if name != server["name"]:
            output.append(
                f"Интерфейс {server['name']} занят — выбран свободный {name}"
            )
        else:
            output.append(f"Интерфейс {name} свободен")
        rci_create_interface(client, name)
        created_new = True
        output.append(f"Создан новый интерфейс {name}")

    current_keys = [peer["public_key"] for peer in server.get("peers", [])]
    try:
        payload = {
            "interface": {
                name: {
                    "description": expected_description,
                    "security-level": {"private": True},
                    "wireguard": {
                        "listen-port": {"port": server["listen_port"]},
                    },
                    "ip": {
                        "address": {"address": str(iface.ip), "mask": str(iface.netmask)},
                        "mtu": 1420,
                        "tcp": {"adjust-mss": {"pmtu": True}},
                    },
                }
            }
        }
        client.post_rci(payload, timeout=RCI_TIMEOUT)
        client.post_rci(
            {"interface": {name: {"wireguard": {"private-key": server["private_key"]}}}},
            timeout=RCI_TIMEOUT,
        )
        output.append(
            f"Настроен сервер: {iface.ip}/{iface.network.prefixlen}, порт {server['listen_port']}"
        )

        previous_keys = server.get("applied_peer_keys") or []
        for old_key in previous_keys:
            if old_key in current_keys:
                continue
            client.post_rci(
                {"interface": {name: {"wireguard": {"peer": [{"no": True, "key": old_key}]}}}},
                tolerate=_is_missing_interface,
                timeout=RCI_TIMEOUT,
            )
            output.append("Удалён пир, исключённый из настроек сервера")

        for peer in server.get("peers", []):
            peer_iface = ipaddress.ip_interface(peer["allowed_ip"])
            peer_payload = {
                "key": peer["public_key"],
                "allow-ips": [
                    {"address": str(peer_iface.ip), "mask": "255.255.255.255"}
                ],
                "comment": peer["name"],
                "connect": True,
            }
            keepalive_raw = peer.get("persistent_keepalive")
            if keepalive_raw not in (None, ""):
                peer_payload["keepalive-interval"] = {
                    "interval": parse_keepalive(keepalive_raw, 25)
                }
            if peer.get("preshared_key"):
                peer_payload["preshared-key"] = peer["preshared_key"]
            client.post_rci(
                {"interface": {name: {"wireguard": {"peer": [peer_payload]}}}},
                timeout=RCI_TIMEOUT,
            )
            output.append(f"Добавлен пир {peer['name']} ({peer['allowed_ip']})")

        try:
            client.post_rci({"ip": {"nat": {"interface": name}}}, timeout=RCI_TIMEOUT)
            output.append("Включён NAT для интерфейса сервера")
        except RciError as exc:
            output.append(f"Предупреждение: NAT не включён ({exc})")

        client.post_rci({"interface": {name: {"up": True}}}, timeout=RCI_TIMEOUT)
        output.append("Интерфейс поднят")

        output.append(rci_save_config(client))
    except Exception as exc:
        if created_new:
            try:
                rci_delete_interface(client, name)
                output.append(
                    f"Из-за ошибки созданный интерфейс {name} удалён с роутера"
                )
            except RciError as cleanup_exc:
                output.append(
                    f"Не удалось удалить созданный интерфейс {name}: {cleanup_exc}"
                )
        if isinstance(exc, RciError):
            output.append(f"Ошибка применения: {exc}")
            raise RciError("\n".join(output))
        raise
    return name, current_keys, "\n".join(output)


#------------------------------------Применение AmneziaWG 3.1------------------------------------

def strip_dns_from_amnezia_conf(text):
    """Удаляет строки DNS из [Interface] клиентского конфига AmneziaWG."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.splitlines(keepends=True)
    cleaned = [
        line
        for line in lines
        if not re.match(r"^\s*DNS\s*=", line, re.IGNORECASE)
    ]
    return "".join(cleaned)


def apply_amnezia_to_router(
    router,
    server,
    assignment,
    conf_path=None,
    connection_name=None,
    extra_interface_ids=None,
):
    server_id = server["id"]
    router_id = router["id"]
    if conf_path is None:
        conf_path = amnezia_conf_path(server_id, router_id)
    conn_name = connection_name or server["name"]
    if not conf_path.is_file():
        raise RciError("Для этого роутера не загружен файл конфигурации AmneziaWG")
    raw_conf_text = conf_path.read_text(encoding="utf-8", errors="replace")
    peer_keys = extract_peer_public_keys(raw_conf_text)
    conf_text = strip_dns_from_amnezia_conf(raw_conf_text)
    dns_removed = conf_text != raw_conf_text
    if dns_removed:
        try:
            atomic_write_text(conf_path, conf_text, mode=0o600)
        except OSError as exc:
            log.warning(
                "Не удалось сохранить конфиг без DNS %s: %s", conf_path, exc
            )

    client = RciClient(router)
    output = []
    if dns_removed:
        output.append("Параметр DNS удалён из конфига перед применением на роутер")
    interfaces = rci_get_interfaces(client)
    matching = set()
    stored_iface = assignment.get("interface_id", "")
    if stored_iface and stored_iface in interfaces:
        info = interfaces.get(stored_iface) or {}
        if str(info.get("type", "")).lower() == "wireguard":
            matching.add(stored_iface)
    for interface_id, info in interfaces.items():
        info_type = str(info.get("type", "")).lower()
        if info_type != "wireguard":
            continue
        if info.get("description") == conn_name or interface_id == conn_name:
            matching.add(interface_id)

    same_config = (
        not dns_removed
        and bool(stored_iface)
        and stored_iface in matching
        and bool(assignment.get("uploaded_at"))
        and assignment.get("applied_config_uploaded_at") == assignment.get("uploaded_at")
    )
    if same_config:
        client.post_rci(
            {"interface": {stored_iface: {"ip": {"global": {"auto": True}}}}},
            timeout=RCI_TIMEOUT,
        )
        client.post_rci(
            {"interface": {stored_iface: {"up": True}}},
            timeout=RCI_TIMEOUT,
        )
        output.append(f"Существующий интерфейс {stored_iface} активирован без пересоздания")
        output.append(rci_save_config(client))
        return stored_iface, "\n".join(output)

    ensure_router_firmware_for_amnezia(router, client=client)

    to_delete = set(matching)
    if stored_iface:
        to_delete.add(stored_iface)
    for extra_interface_id in extra_interface_ids or []:
        if extra_interface_id:
            to_delete.add(str(extra_interface_id))
    for interface_id in sorted(to_delete):
        rci_delete_interface(client, interface_id)
        output.append(f"Удалён прежний интерфейс {interface_id}")

    filename = f"{safe_filename(server['name'], 'amnezia')}.conf"
    created = rci_import_wireguard_config(client, conf_text, filename)
    if not rci_wait_interface(client, created):
        raise RciError(f"Интерфейс {created} не появился после импорта конфигурации")
    output.append(f"Импортирована конфигурация AmneziaWG в интерфейс {created}")

    client.post_rci(
        {"interface": {created: {"description": conn_name}}},
        timeout=RCI_TIMEOUT,
    )
    output.append(f"Имя подключения: {server['name']}")

    for pubkey in peer_keys:
        client.post_rci(
            {
                "interface": {
                    created: {
                        "wireguard": {
                            "peer": [{"key": pubkey, "comment": conn_name}]
                        }
                    }
                }
            },
            timeout=RCI_TIMEOUT,
        )
    if peer_keys:
        output.append(f"Имя пира: {server['name']}")

    client.post_rci(
        {"interface": {created: {"ip": {"global": {"auto": True}}}}},
        timeout=RCI_TIMEOUT,
    )
    output.append("Включена маршрутизация через подключение (ip global auto)")

    client.post_rci(
        {"interface": {created: {"up": True}}},
        timeout=RCI_TIMEOUT,
    )
    output.append("Интерфейс поднят")
    output.append(rci_save_config(client))
    return created, "\n".join(output)


def deactivate_amnezia_on_router(router, server, assignment, connection_name=None):
    conn_name = connection_name or server["name"]
    client = RciClient(router)
    interfaces = rci_get_interfaces(client)
    to_deactivate = set()
    stored_iface = assignment.get("interface_id", "")
    if stored_iface and stored_iface in interfaces:
        info = interfaces.get(stored_iface) or {}
        if str(info.get("type", "")).lower() == "wireguard":
            to_deactivate.add(stored_iface)
    for interface_id, info in interfaces.items():
        info_type = str(info.get("type", "")).lower()
        if info_type == "wireguard" and (
            info.get("description") == conn_name or interface_id == conn_name
        ):
            to_deactivate.add(interface_id)
    if not to_deactivate:
        return "Интерфейс подключения на роутере не найден — деактивировать нечего."
    output = []
    for interface_id in sorted(to_deactivate):
        client.post_rci(
            {"interface": {interface_id: {"up": False}}},
            timeout=RCI_TIMEOUT,
        )
        output.append(
            f"Интерфейс {interface_id} деактивирован (up=false), подключение сохранено на роутере"
        )
    output.append(rci_save_config(client))
    return "\n".join(output)


def disable_amnezia_on_router(router, server, assignment, connection_name=None):
    conn_name = connection_name or server["name"]
    client = RciClient(router)
    interfaces = rci_get_interfaces(client)
    to_delete = set()
    stored_iface = assignment.get("interface_id", "")
    if stored_iface:
        to_delete.add(stored_iface)
    for interface_id, info in interfaces.items():
        info_type = str(info.get("type", "")).lower()
        if info_type == "wireguard" and (
            info.get("description") == conn_name or interface_id == conn_name
        ):
            to_delete.add(interface_id)
    if not to_delete:
        return ""
    output = []
    deleted = []
    for interface_id in sorted(to_delete):
        rci_delete_interface(client, interface_id)
        deleted.append(interface_id)
        output.append(f"Удалён интерфейс {interface_id}")
    try:
        cleanup_output = cleanup_domain_routes_for_interfaces(client, deleted)
        if cleanup_output:
            output.append(cleanup_output)
    except Exception as exc:  # noqa: BLE001
        output.append(f"Предупреждение: не удалось очистить маршруты DNS списков ({exc})")
    output.append(rci_save_config(client))
    return "\n".join(output)


#------------------------------------Маршруты DNS по спискам доменов------------------------------------

DOMAIN_GROUP_NAME_RE = re.compile(r"^domain-list\d+$")


def get_running_config_lines(client):
    cfg = client.get_json("/rci/show/running-config")
    message = cfg.get("message") if isinstance(cfg, dict) else None
    if isinstance(message, list):
        return [str(line) for line in message]
    if isinstance(message, str):
        return message.splitlines()
    return []


def parse_dns_proxy_routes(lines):
    routes = []
    in_block = False
    last = None
    for raw_line in lines:
        line = str(raw_line)
        if not line:
            continue
        if not line[0].isspace():
            in_block = line.strip() == "dns-proxy"
            last = None
            continue
        if not in_block:
            continue
        text = line.strip()
        if text == "!":
            continue
        match = re.match(r"^route\s+object-group\s+(\S+)", text)
        if match:
            iface_match = re.match(
                r"^route\s+object-group\s+\S+\s+(\S+)", text
            )
            last = {
                "group": match.group(1),
                "cmd": text,
                "iface": iface_match.group(1) if iface_match else "",
                "disabled": False,
            }
            routes.append(last)
        elif text == "route disable" and last is not None:
            last["disabled"] = True
            last = None
        else:
            last = None
    return routes


def get_group_routes(client):
    return parse_dns_proxy_routes(get_running_config_lines(client))


def get_domain_list_groups(client):
    names = []
    for raw_line in get_running_config_lines(client):
        match = re.match(r"^\s*object-group\s+fqdn\s+(\S+)", str(raw_line))
        if match and DOMAIN_GROUP_NAME_RE.match(match.group(1)):
            names.append(match.group(1))
    return sorted(set(names))


def rci_send_quiet(client, commands):
    try:
        _, errors = client.parse(commands)
        return errors
    except RciError as exc:
        return [str(exc)]


def remove_group_routes(client, group):
    current = [r for r in get_group_routes(client) if r["group"] == group]
    if not current:
        return True
    forms = []
    for route in current:
        forms.append(f"no {route['cmd']}")
        if route.get("iface"):
            forms.append(f"no route object-group {group} {route['iface']}")
            forms.append(f"no route object-group {group} {route['iface']} auto")
    forms.append(f"no route object-group {group}")
    forms = list(dict.fromkeys(forms))
    variants = []
    for form in forms:
        variants.append(["dns-proxy", form, "exit"])
        variants.append([f"dns-proxy {form}"])
        variants.append([form])
    for variant in variants:
        rci_send_quiet(client, variant)
        if not any(r["group"] == group for r in get_group_routes(client)):
            return True
    return False


def rebuild_dns_proxy_without(client, drop_groups):
    keep = []
    in_block = False
    drop_next = False
    for raw_line in get_running_config_lines(client):
        line = str(raw_line)
        if not line:
            continue
        if not line[0].isspace():
            in_block = line.strip() == "dns-proxy"
            drop_next = False
            continue
        if not in_block:
            continue
        text = line.strip()
        if text == "!":
            continue
        match = re.match(r"^route\s+object-group\s+(\S+)", text)
        if match and match.group(1) in drop_groups:
            drop_next = True
            continue
        if drop_next and text == "route disable":
            drop_next = False
            continue
        drop_next = False
        keep.append(text)
    rci_send_quiet(client, ["no dns-proxy"])
    if keep:
        rci_send_quiet(client, ["dns-proxy"] + keep + ["exit"])


def reset_domain_list_groups(client):
    """Удаляет все старые списки-domain-listN и их DNS-маршруты перед установкой новых."""
    groups = get_domain_list_groups(client)
    routes = [
        r for r in get_group_routes(client) if DOMAIN_GROUP_NAME_RE.match(r["group"])
    ]
    if not groups and not routes:
        return ""
    output = []

    # 1) Сначала убираем все старые маршруты DNS.
    for group_name in sorted({route["group"] for route in routes}):
        if remove_group_routes(client, group_name):
            output.append(f"Удалён старый маршрут DNS {group_name}")
    routes = [
        r for r in get_group_routes(client) if DOMAIN_GROUP_NAME_RE.match(r["group"])
    ]
    if routes:
        drop_groups = sorted({route["group"] for route in routes})
        output.append(
            "Пересобрана секция dns-proxy без старых маршрутов: "
            + ", ".join(drop_groups)
        )
        rebuild_dns_proxy_without(client, set(drop_groups))
        routes = [
            r
            for r in get_group_routes(client)
            if DOMAIN_GROUP_NAME_RE.match(r["group"])
        ]
        if routes:
            raise RciError(
                "Не удалось удалить маршруты DNS старых списков: "
                + ", ".join(sorted({route["group"] for route in routes}))
            )

    # 2) Затем удаляем все старые группы объектов списков.
    groups = get_domain_list_groups(client)
    if groups:
        output.append("Удалены старые группы доменов: " + ", ".join(groups))
        rci_send_quiet(client, [f"no object-group fqdn {name}" for name in groups])
    left = get_domain_list_groups(client)
    if left:
        rci_send_quiet(client, [f"no object-group fqdn {name}" for name in left])
        left = get_domain_list_groups(client)
    if left:
        raise RciError(
            "Не удалось удалить старые группы доменов: " + ", ".join(left)
        )

    # 3) Проверяем, что на роутере не осталось старых списков и маршрутов.
    left_routes = [
        r for r in get_group_routes(client) if DOMAIN_GROUP_NAME_RE.match(r["group"])
    ]
    if left_routes:
        raise RciError(
            "На роутере остались старые маршруты DNS списков: "
            + ", ".join(sorted({route["group"] for route in left_routes}))
        )
    left_groups = get_domain_list_groups(client)
    if left_groups:
        raise RciError(
            "На роутере остались старые группы доменов: " + ", ".join(left_groups)
        )
    return "\n".join(output)


def create_domain_object_group(client, group_name, description, domains):
    clean_description = re.sub(r"\s+", " ", str(description or "")).strip()[:120]
    for start in range(0, len(domains), 80):
        chunk = domains[start:start + 80]
        commands = [f"object-group fqdn {group_name}"]
        if start == 0 and clean_description:
            commands.append(f"description {clean_description}")
        commands.extend(f"include {entry}" for entry in chunk)
        commands.append("exit")
        _, errors = client.parse(commands)
        if errors:
            raise RciError(
                f"Не удалось создать группу {group_name}: " + "; ".join(errors)
            )


def set_domain_group_route(client, group_name, interface_id):
    want = f"route object-group {group_name} {interface_id} auto"
    current = [r for r in get_group_routes(client) if r["group"] == group_name]
    if len(current) == 1 and current[0]["cmd"] == want and not current[0]["disabled"]:
        return
    if current:
        remove_group_routes(client, group_name)
    variants = [
        ["dns-proxy", want, "exit"],
        [f"dns-proxy {want}"],
        [want],
    ]
    last_current = []
    for variant in variants:
        rci_send_quiet(client, variant)
        last_current = [
            r for r in get_group_routes(client) if r["group"] == group_name
        ]
        if (
            len(last_current) == 1
            and last_current[0]["cmd"] == want
            and not last_current[0]["disabled"]
        ):
            return
    raise RciError(
        f"Не удалось создать маршрут DNS {group_name} через {interface_id}"
    )


def find_amnezia_interface(client, server, assignment, connection_name=None):
    conn_name = connection_name or server["name"]
    interfaces = rci_get_interfaces(client)
    stored = str((assignment or {}).get("interface_id") or "")

    def is_wireguard(info):
        return str((info or {}).get("type", "")).lower() == "wireguard"

    if stored and stored in interfaces and is_wireguard(interfaces.get(stored)):
        return stored
    for interface_id, info in interfaces.items():
        if not is_wireguard(info):
            continue
        if info.get("description") == conn_name or interface_id == conn_name:
            return interface_id
    if stored and stored in interfaces:
        return stored
    return ""


def apply_domain_routes_to_router(router, server, assignment, selected_lists, connection_name=None):
    conn_name = connection_name or server["name"]
    client = RciClient(router)
    interface_id = find_amnezia_interface(
        client, server, assignment, connection_name=conn_name
    )
    if not interface_id:
        raise RciError(
            "Интерфейс AmneziaWG для сервера "
            f"«{conn_name}» не найден на роутере. "
            "Сначала включите подключение и примените конфигурацию сервера."
        )
    output = []
    removed = reset_domain_list_groups(client)
    if removed:
        output.append(removed)
    lists = [item for item in selected_lists if item.get("domains")]
    for index, item in enumerate(lists):
        group_name = f"domain-list{index}"
        description = item.get("description") or item.get("name") or item["id"]
        domains = list(item.get("domains") or [])
        create_domain_object_group(client, group_name, description, domains)
        output.append(
            f"Создана группа {group_name} ({description}), записей: {len(domains)}"
        )
    for index, item in enumerate(lists):
        group_name = f"domain-list{index}"
        description = item.get("description") or item.get("name") or item["id"]
        set_domain_group_route(client, group_name, interface_id)
        output.append(
            f"Маршрут DNS {group_name} ({description}) → {interface_id}"
        )
    if not lists:
        output.append("Списки доменов не выбраны — маршруты DNS не созданы")
    output.append(rci_save_config(client))
    return interface_id, "\n".join(output)


def cleanup_domain_routes_for_interfaces(client, interface_ids):
    if not interface_ids:
        return ""
    targets = sorted(
        {
            route["group"]
            for route in get_group_routes(client)
            if DOMAIN_GROUP_NAME_RE.match(route["group"])
            and route.get("iface") in interface_ids
        }
    )
    if not targets:
        return ""
    lines = []
    for group_name in targets:
        if remove_group_routes(client, group_name):
            rci_send_quiet(client, [f"no object-group fqdn {group_name}"])
            lines.append(f"Удалён маршрут DNS {group_name}")
        else:
            lines.append(
                f"Предупреждение: не удалось удалить маршрут DNS {group_name}"
            )
    return "\n".join(lines)


#------------------------------------Общие настройки групп------------------------------------

def apply_group_settings_to_router(router, settings):
    client = RciClient(router)
    output = []

    if settings.get("disable_ipv6"):
        global_ok = False
        try:
            text = client.request("POST", "/rci/ipv6", {"enabled": False})
            response = json.loads(text) if text.strip() else {}
            errors = _json_error_messages(response)
            if errors:
                raise RciError("; ".join(errors))
            global_ok = True
            output.append("IPv6 отключён глобально (RCI ipv6 enabled=false)")
        except (RciError, json.JSONDecodeError):
            pass
        try:
            parsed_output, errors = client.parse(
                ["no ipv6 subnet Default"], tolerate=_is_soft_interface_error
            )
            if not errors:
                global_ok = True
                output.append("IPv6: удалена подсеть Default")
            elif parsed_output:
                output.append(parsed_output)
        except RciError as exc:
            if not global_ok:
                raise RciError(f"Не удалось отключить IPv6: {exc}")
        interfaces = rci_get_interfaces(client)
        commands = [f"interface {interface_id} no ipv6cp" for interface_id in sorted(interfaces)]
        if commands:
            _, errors = client.parse(commands, tolerate=_is_soft_interface_error)
            ok_count = len(commands) - len(errors)
            output.append(f"IPv6CP отключён на интерфейсах: {ok_count} из {len(commands)}")
            if not global_ok and ok_count == 0:
                raise RciError(
                    "Не удалось отключить IPv6 ни глобально, ни на интерфейсах"
                    + (": " + "; ".join(errors) if errors else "")
                )

    if settings.get("ignore_isp_dns"):
        interfaces = rci_get_interfaces(client)
        interface_ids = sorted(interfaces)
        if interface_ids:
            commands = [f"interface {interface_id} ip no name-servers" for interface_id in interface_ids]
            details = client.parse_detailed(commands, tolerate=_is_soft_interface_error)
            failed = [item for item in details if not item["ok"]]
            if failed:
                fallback_commands = []
                for item in failed:
                    interface_id = item["command"].split()[1]
                    fallback_commands.append(f"interface {interface_id} no ip name-servers")
                fallback_details = client.parse_detailed(
                    fallback_commands, tolerate=_is_soft_interface_error
                )
                still_failed = [item for item in fallback_details if not item["ok"]]
                ok_count = len(interface_ids) - len(still_failed)
            else:
                ok_count = len(interface_ids)
            output.append(
                f"DNS-серверы провайдера отключены на интерфейсах: {ok_count} из {len(interface_ids)}"
            )
        else:
            output.append("Интерфейсы не найдены — DNS провайдера не изменён")

    if "doh_servers" in settings:
        urls = settings.get("doh_servers") or []
        _, clear_errors = client.parse(
            ["no dns-proxy https upstream"], tolerate=_is_soft_doh_error
        )
        if clear_errors:
            raise RciError(
                "Не удалось удалить старые DoH-серверы: " + "; ".join(clear_errors)
            )
        output.append("Старые DoH-серверы удалены")
        if urls:
            commands = [f"dns-proxy https upstream {url}" for url in urls]
            _, add_errors = client.parse(commands)
            if add_errors:
                raise RciError("Не удалось добавить DoH-серверы: " + "; ".join(add_errors))
            output.append("Добавлены DoH-серверы: " + ", ".join(urls))
        else:
            output.append("DoH-серверы не выбраны — список оставлен пустым")

    output.append(rci_save_config(client))
    return "\n".join(output)


#------------------------------------HTTP-сервер------------------------------------

STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
    "/theme.js": ("theme.js", "application/javascript; charset=utf-8"),
    "/qrcode.js": ("qrcode.js", "application/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}

HTML_CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self'; "
    "script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'"
)


class Handler(BaseHTTPRequestHandler):
    server_version = "KeeneticSwarm/2.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        client = self.client_address[0] if self.client_address else "-"
        log.info("%s %s", client, fmt % args)

    def _send(self, status, body, content_type, extra_headers=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for key, value in SECURITY_HEADERS.items():
            self.send_header(key, value)
        if extra_headers:
            for key, value in extra_headers.items():
                self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status, payload, extra_headers=None):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {"Cache-Control": "no-store"}
        if extra_headers:
            headers.update(extra_headers)
        self._send(status, body, "application/json; charset=utf-8", headers)

    def _error(self, status, message):
        self._json(status, {"error": message})

    def _read_json(self, allow_empty=False):
        length_raw = self.headers.get("Content-Length")
        try:
            length = int(length_raw or "0")
        except ValueError:
            raise ApiError(400, "Некорректный Content-Length")
        if length <= 0:
            if allow_empty:
                return {}
            raise ApiError(400, "Пустое тело запроса")
        if length > MAX_BODY_BYTES:
            raise ApiError(413, "Слишком большой запрос")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ApiError(400, "Некорректный JSON")
        if not isinstance(data, dict):
            raise ApiError(400, "Ожидался JSON-объект")
        return data

    def _check_auth(self):
        if not UI_PASSWORD:
            return True
        header = self.headers.get("Authorization", "")
        if not header.startswith("Basic "):
            return False
        try:
            decoded = base64.b64decode(header[6:].strip()).decode("utf-8")
        except Exception:  # noqa: BLE001
            return False
        if ":" not in decoded:
            return False
        user, password = decoded.split(":", 1)
        return hmac.compare_digest(user, UI_USER) and hmac.compare_digest(password, UI_PASSWORD)

    def do_GET(self):
        self._dispatch("GET")

    def do_HEAD(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_DELETE(self):
        self._dispatch("DELETE")

    def _dispatch(self, method):
        parsed = urlparse(self.path)
        path = parsed.path

        if method == "GET" and path == "/healthz":
            self._send(200, "ok\n", "text/plain; charset=utf-8", {"Cache-Control": "no-store"})
            return

        if not self._check_auth():
            self._send(
                401,
                "Требуется авторизация\n",
                "text/plain; charset=utf-8",
                {
                    "WWW-Authenticate": 'Basic realm="Keenetic Swarm", charset="UTF-8"',
                    "Cache-Control": "no-store",
                },
            )
            return

        try:
            self._route(method, path, parse_qs(parsed.query))
        except ApiError as exc:
            self._error(exc.status, exc.message)
        except BrokenPipeError:
            pass
        except Exception:  # noqa: BLE001
            log.exception("Необработанная ошибка %s %s", method, path)
            self._error(500, "Внутренняя ошибка сервера")

    def _route(self, method, path, query):
        if method == "GET" and path in STATIC_FILES:
            self._serve_static(path)
            return

        if method == "GET" and path == "/api/state":
            self._get_state()
            return

        if method == "GET" and path == "/api/scheduled-tasks":
            self._list_scheduled_tasks()
            return

        if method == "POST" and path == "/api/scheduled-tasks":
            self._create_scheduled_task()
            return

        if method == "POST" and path == "/api/routers":
            self._add_router()
            return

        parts = [unquote(part) for part in path.strip("/").split("/") if part]

        # /api/scheduled-tasks/<id> — отложенные операции
        if (
            len(parts) == 3
            and parts[0] == "api"
            and parts[1] == "scheduled-tasks"
            and method == "DELETE"
        ):
            self._delete_scheduled_task(parts[2])
            return

        # /api/routers/<rid>/...
        if len(parts) >= 3 and parts[0] == "api" and parts[1] == "routers":
            router_id = parts[2]
            if len(parts) == 3 and method == "POST":
                self._update_router(router_id)
                return
            if len(parts) == 3 and method == "DELETE":
                self._delete_router(router_id)
                return
            if len(parts) == 4 and parts[3] == "firmware" and method == "POST":
                self._get_router_firmware(router_id)
                return
            if len(parts) >= 4 and parts[3] == "wg-servers":
                self._route_wg_servers(method, router_id, parts[4:])
                return

        # /api/amnezia/servers/...
        if len(parts) >= 3 and parts[0] == "api" and parts[1] == "amnezia" and parts[2] == "servers":
            self._route_amnezia(method, parts[3:])
            return

        # /api/amnezia/clients/... — подключения роутеров (Клиенты AmneziaWG 3.1)
        if len(parts) >= 3 and parts[0] == "api" and parts[1] == "amnezia" and parts[2] == "clients":
            self._route_amnezia_clients(method, parts[3:])
            return

        # /api/amnezia/peer-options — доступные конфиги пиров с VPN-серверов
        if len(parts) >= 3 and parts[0] == "api" and parts[1] == "amnezia" and parts[2] == "peer-options":
            self._route_amnezia_peer_options(method, parts[3:])
            return

        # /api/awg-servers/... — удалённые серверы AmneziaWG 3.1
        if len(parts) >= 2 and parts[0] == "api" and parts[1] == "awg-servers":
            self._route_awg_servers(method, parts[2:])
            return

        # /api/groups/...
        if len(parts) >= 2 and parts[0] == "api" and parts[1] == "groups":
            self._route_groups(method, parts[2:])
            return

        # /api/domain-lists/...
        if len(parts) >= 2 and parts[0] == "api" and parts[1] == "domain-lists":
            self._route_domain_lists(method, parts[2:])
            return

        raise ApiError(404, "Не найдено")

    def _route_wg_servers(self, method, router_id, rest):
        if not rest:
            if method == "GET":
                self._list_wg_servers(router_id)
                return
            raise ApiError(404, "Не найдено")
        if rest[0] == "generate" and len(rest) == 1 and method == "POST":
            self._generate_wg_server(router_id)
            return
        if rest[0] == "import" and len(rest) == 1 and method == "POST":
            self._import_wg_server(router_id)
            return
        server_id = rest[0]
        if not ID_RE.match(server_id or ""):
            raise ApiError(400, "Некорректный ID WireGuard-сервера")
        tail = rest[1:]
        if not tail:
            if method == "GET":
                self._get_wg_server(router_id, server_id)
                return
            if method == "DELETE":
                self._delete_wg_server(router_id, server_id)
                return
        action = tail[0]
        if action == "settings" and len(tail) == 1 and method == "POST":
            self._update_wg_server(router_id, server_id)
            return
        if action == "apply" and len(tail) == 1 and method == "POST":
            self._apply_wg_server(router_id, server_id)
            return
        if action == "config" and len(tail) == 1 and method == "GET":
            self._download_wg_server_config(router_id, server_id)
            return
        if action == "peer-configs" and len(tail) == 1 and method == "POST":
            self._import_wg_peer_configs(router_id, server_id)
            return
        if action == "peers":
            if len(tail) == 1 and method == "POST":
                self._add_wg_peer(router_id, server_id)
                return
            if len(tail) == 2 and method == "DELETE":
                self._delete_wg_peer(router_id, server_id, tail[1])
                return
            if len(tail) == 3 and tail[2] == "settings" and method == "POST":
                self._update_wg_peer(router_id, server_id, tail[1])
                return
            if len(tail) == 3 and tail[2] == "config" and method == "GET":
                self._download_wg_peer_config(router_id, server_id, tail[1])
                return
        raise ApiError(404, "Не найдено")

    def _route_amnezia(self, method, rest):
        if not rest:
            if method == "GET":
                with STATE_LOCK:
                    servers = [public_amnezia_server(s) for s in load_amnezia()["servers"]]
                self._json(200, {"servers": servers})
                return
            if method == "POST":
                self._create_amnezia_server()
                return
        server_id = rest[0]
        if not ID_RE.match(server_id or ""):
            raise ApiError(400, "Некорректный ID сервера AmneziaWG")
        if len(rest) == 1 and method == "DELETE":
            self._delete_amnezia_server(server_id)
            return
        if len(rest) == 2 and rest[1] == "toggle" and method == "POST":
            self._toggle_amnezia_server(server_id)
            return
        if len(rest) >= 2 and rest[1] == "routers":
            if len(rest) == 2 and method == "POST":
                self._add_amnezia_router(server_id)
                return
            if len(rest) == 3 and method == "DELETE":
                self._remove_amnezia_router(server_id, rest[2])
                return
            if len(rest) == 4 and rest[3] == "config" and method == "POST":
                self._upload_amnezia_config(server_id, rest[2])
                return
            if len(rest) == 4 and rest[3] == "domain-lists" and method == "POST":
                self._set_amnezia_router_domain_lists(server_id, rest[2])
                return
            if len(rest) == 5 and rest[3] == "domain-lists":
                if method == "POST":
                    self._set_amnezia_router_domain_list_domains(
                        server_id, rest[2], rest[4]
                    )
                    return
                if method == "DELETE":
                    self._delete_amnezia_router_domain_list_override(
                        server_id, rest[2], rest[4]
                    )
                    return
            if len(rest) == 4 and rest[3] == "domain-routes" and method == "POST":
                self._apply_amnezia_domain_routes(server_id, rest[2])
                return
        raise ApiError(404, "Не найдено")

    def _route_amnezia_clients(self, method, rest):
        if not rest:
            if method == "GET":
                self._list_amnezia_clients()
                return
            raise ApiError(404, "Не найдено")
        router_id = rest[0]
        if not ID_RE.match(router_id or ""):
            raise ApiError(400, "Некорректный ID роутера")
        if len(rest) == 1 and method == "DELETE":
            self._delete_amnezia_client_connection(router_id)
            return
        if len(rest) == 2:
            action = rest[1]
            if action == "peer" and method == "POST":
                self._select_amnezia_client_peer(router_id)
                return
            if action == "switch" and method == "POST":
                self._switch_amnezia_client_config(router_id)
                return
            if action == "toggle" and method == "POST":
                self._toggle_amnezia_client(router_id)
                return
            if action == "domain-lists" and method == "POST":
                self._set_amnezia_client_domain_lists(router_id)
                return
            if action == "domain-routes" and method == "POST":
                self._apply_amnezia_client_domain_routes(router_id)
                return
        raise ApiError(404, "Не найдено")

    def _route_amnezia_peer_options(self, method, rest):
        if not rest:
            if method == "GET":
                self._get_amnezia_peer_options()
                return
            raise ApiError(404, "Не найдено")
        if len(rest) == 1 and rest[0] == "refresh" and method == "POST":
            self._refresh_amnezia_peer_options()
            return
        raise ApiError(404, "Не найдено")

    def _route_awg_servers(self, method, rest):
        if not rest:
            if method == "GET":
                self._list_awg_remote_servers()
                return
            if method == "POST":
                self._create_awg_remote_server()
                return
            raise ApiError(404, "Не найдено")
        server_id = rest[0]
        if not ID_RE.match(server_id or ""):
            raise ApiError(400, "Некорректный ID VPN-сервера")
        if len(rest) == 1:
            if method == "GET":
                self._get_awg_remote_server(server_id)
                return
            if method == "DELETE":
                self._delete_awg_remote_server(server_id)
                return
        if len(rest) == 2:
            action = rest[1]
            if action == "install" and method == "POST":
                self._install_awg_remote_backend(server_id)
                return
            if action == "status" and method == "GET":
                self._awg_remote_status(server_id)
                return
            if action == "restart" and method == "POST":
                self._awg_remote_restart(server_id)
                return
            if action == "port" and method == "POST":
                self._awg_remote_port(server_id)
                return
            if action == "exit-ip" and method == "POST":
                self._awg_remote_exit_ip(server_id)
                return
            if action == "block-ru" and method == "POST":
                self._awg_remote_block_ru(server_id)
                return
            if action == "backup" and method == "POST":
                self._awg_remote_backup(server_id)
                return
            if action == "clients" and method == "POST":
                self._awg_remote_add_client(server_id)
                return
        if len(rest) == 3 and rest[1] == "peers" and rest[2] == "allowed-ips" and method == "POST":
            self._awg_remote_peer_allowed_ips(server_id)
            return
        if rest[1] == "clients" and len(rest) >= 3:
            client_name = rest[2]
            if len(rest) == 3 and method == "DELETE":
                self._awg_remote_remove_client(server_id, client_name)
                return
            if len(rest) == 4:
                action = rest[3]
                if action == "regen" and method == "POST":
                    self._awg_remote_client_action(server_id, client_name, "client_regen")
                    return
                if action == "expiry" and method == "POST":
                    self._awg_remote_client_expiry(server_id, client_name)
                    return
                if action == "rename" and method == "POST":
                    self._awg_remote_client_rename(server_id, client_name)
                    return
                if action == "modify" and method == "POST":
                    self._awg_remote_client_modify(server_id, client_name)
                    return
                if action == "dns-remove" and method == "POST":
                    self._awg_remote_client_dns_remove(server_id, client_name)
                    return
                if action == "config" and method == "GET":
                    self._awg_remote_client_file(server_id, client_name, "conf")
                    return
                if action == "vpnuri" and method == "GET":
                    self._awg_remote_client_file(server_id, client_name, "vpnuri")
                    return
        raise ApiError(404, "Не найдено")

    def _route_domain_lists(self, method, rest):
        if not rest:
            if method == "GET":
                self._list_domain_lists()
                return
            if method == "POST":
                self._create_domain_list()
                return
            raise ApiError(404, "Не найдено")
        if len(rest) == 1 and rest[0] == "restore-defaults" and method == "POST":
            self._restore_default_domain_lists()
            return
        list_id = rest[0]
        if not DOMAIN_LIST_ID_RE.match(list_id or ""):
            raise ApiError(400, "Некорректный ID списка доменов")
        if len(rest) == 1 and method == "POST":
            self._update_domain_list(list_id)
            return
        if len(rest) == 1 and method == "DELETE":
            self._delete_domain_list(list_id)
            return
        raise ApiError(404, "Не найдено")

    def _route_groups(self, method, rest):
        if not rest:
            if method == "GET":
                with STATE_LOCK:
                    groups = [public_group(g) for g in load_groups()["groups"]]
                self._json(200, {"groups": groups})
                return
            if method == "POST":
                self._create_group()
                return
        group_id = rest[0]
        if not ID_RE.match(group_id or ""):
            raise ApiError(400, "Некорректный ID группы")
        if len(rest) == 1 and method == "POST":
            self._update_group(group_id)
            return
        if len(rest) == 1 and method == "DELETE":
            self._delete_group(group_id)
            return
        if len(rest) == 2 and rest[1] == "apply" and method == "POST":
            self._apply_group(group_id)
            return
        raise ApiError(404, "Не найдено")

    #------------------------------------Статика------------------------------------

    def _serve_static(self, path):
        filename, content_type = STATIC_FILES[path]
        file_path = APP_DIR / filename
        try:
            body = file_path.read_bytes()
        except OSError:
            raise ApiError(404, "Файл не найден")
        headers = {"Cache-Control": "no-cache"}
        if content_type.startswith("text/html"):
            headers["Content-Security-Policy"] = HTML_CSP
            body = body.replace(b"{{VERSION}}", APP_VERSION.encode("ascii"))
        self._send(200, body, content_type, headers)

    #------------------------------------Состояние------------------------------------

    def _get_state(self):
        with STATE_LOCK:
            routers = load_routers()
            wg_servers = {}
            for router in routers:
                wg_servers[router["id"]] = [
                    public_wg_server(server) for server in load_wg_servers(router["id"])
                ]
            domain_lists_store = load_domain_lists()
            domain_lists = domain_lists_store["lists"]
            amnezia = [
                public_amnezia_server(s, domain_lists)
                for s in load_amnezia()["servers"]
            ]
            amnezia_clients_store = load_amnezia_clients()
            amnezia_clients = [
                public_amnezia_client(
                    r, amnezia_clients_store["routers"].get(r["id"]), domain_lists
                )
                for r in routers
            ]
            awg_servers = [
                public_awg_remote_server(s)
                for s in load_awg_remote_servers()["servers"]
            ]
            groups = [public_group(g) for g in load_groups()["groups"]]
        self._json(
            200,
            {
                "version": APP_VERSION,
                "routers": [public_router(r) for r in routers],
                "configs": [],
                "wg_servers": wg_servers,
                "amnezia_servers": amnezia,
                "amnezia_clients": amnezia_clients,
                "awg_servers": awg_servers,
                "groups": groups,
                "scheduled_tasks": list_public_scheduled_tasks(),
                "domain_lists": [public_domain_list(item) for item in domain_lists],
                "domain_lists_defaults_loaded_at": domain_lists_store.get(
                    "defaults_loaded_at", ""
                ),
                "domain_lists_source": domain_lists_store.get(
                    "source", DOMAIN_LISTS_PAGE_URL
                ),
                "doh_options": DOH_SERVERS,
            },
        )

    #------------------------------------Роутеры------------------------------------

    def _add_router(self):
        data = self._read_json()
        raw_ip = str(data.get("ip") or "").strip()
        try:
            parsed_ip = ipaddress.ip_address(raw_ip)
        except ValueError:
            raise ApiError(400, "Укажите корректный IP-адрес роутера, например 192.168.2.1")
        if parsed_ip.version != 4:
            raise ApiError(400, "Поддерживается только IPv4-адрес роутера")
        ip = str(parsed_ip)

        login = str(data.get("login") or "").strip()
        password = data.get("password")
        if not login:
            raise ApiError(400, "Укажите логин администратора роутера")
        if not isinstance(password, str) or password == "":
            raise ApiError(400, "Укажите пароль администратора роутера")
        if len(login) > 128 or len(password) > 256:
            raise ApiError(400, "Слишком длинный логин или пароль")

        name = normalize_label(data.get("name"), "имя роутера", max_len=80, default=ip)

        with STATE_LOCK:
            routers = load_routers()
            if any(r["ip"] == ip for r in routers):
                raise ApiError(409, f"Роутер с IP {ip} уже добавлен")
            router = {
                "id": uuid.uuid4().hex[:12],
                "name": name,
                "ip": ip,
                "url": f"http://{ip}",
                "login": login,
                "password": password,
                "created": now_iso(),
            }
            routers.append(router)
            save_routers(routers)
        log.info("Добавлен роутер %s (%s)", name, ip)
        self._json(201, {"router": public_router(router)})

    def _update_router(self, router_id):
        if not ID_RE.match(router_id or ""):
            raise ApiError(400, "Некорректный ID роутера")
        data = self._read_json()
        raw_ip = str(data.get("ip") or "").strip()
        try:
            parsed_ip = ipaddress.ip_address(raw_ip)
        except ValueError:
            raise ApiError(400, "Укажите корректный IP-адрес роутера, например 192.168.2.1")
        if parsed_ip.version != 4:
            raise ApiError(400, "Поддерживается только IPv4-адрес роутера")
        ip = str(parsed_ip)

        login = str(data.get("login") or "").strip()
        if not login:
            raise ApiError(400, "Укажите логин администратора роутера")
        password = data.get("password")
        if password is not None and not isinstance(password, str):
            raise ApiError(400, "Некорректный пароль администратора роутера")
        if len(login) > 128 or (isinstance(password, str) and len(password) > 256):
            raise ApiError(400, "Слишком длинный логин или пароль")

        name = normalize_label(data.get("name"), "имя роутера", max_len=80, default=ip)

        with STATE_LOCK:
            routers = load_routers()
            target = next((r for r in routers if r["id"] == router_id), None)
            if target is None:
                raise ApiError(404, "Роутер не найден")
            if any(r["ip"] == ip and r["id"] != router_id for r in routers):
                raise ApiError(409, f"Роутер с IP {ip} уже добавлен")
            target["name"] = name
            target["ip"] = ip
            target["url"] = f"http://{ip}"
            target["login"] = login
            if isinstance(password, str) and password != "":
                target["password"] = password
            save_routers(routers)
        log.info("Изменён роутер %s (%s)", name, ip)
        self._json(200, {"router": public_router(target)})

    def _delete_router(self, router_id):
        if not ID_RE.match(router_id or ""):
            raise ApiError(400, "Некорректный ID роутера")
        with STATE_LOCK:
            routers = load_routers()
            target = next((r for r in routers if r["id"] == router_id), None)
            if target is None:
                raise ApiError(404, "Роутер не найден")
            routers = [r for r in routers if r["id"] != router_id]
            save_routers(routers)

            wg_path = wg_server_path(router_id)
            if wg_path.exists():
                wg_path.unlink()

            amnezia = load_amnezia()
            changed_amnezia = False
            for server in amnezia["servers"]:
                if router_id in server.get("routers", {}):
                    server["routers"].pop(router_id, None)
                    server["updated"] = now_iso()
                    changed_amnezia = True
                    conf_path = amnezia_conf_path(server["id"], router_id)
                    if conf_path.exists():
                        conf_path.unlink()
            if changed_amnezia:
                save_amnezia(amnezia)

            clients_store = load_amnezia_clients()
            if router_id in clients_store["routers"]:
                clients_store["routers"].pop(router_id, None)
                save_amnezia_clients(clients_store)
            for client_conf in amnezia_client_all_conf_paths(router_id):
                if client_conf.exists():
                    client_conf.unlink()

            groups_data = load_groups()
            changed_groups = False
            for group in groups_data["groups"]:
                if router_id in group.get("router_ids", []):
                    group["router_ids"] = [rid for rid in group["router_ids"] if rid != router_id]
                    group["updated"] = now_iso()
                    group["dirty"] = True
                    changed_groups = True
            if changed_groups:
                save_groups(groups_data)

        log.info("Удалён роутер %s (%s)", target.get("name") or target["ip"], target["ip"])
        self._json(200, {"ok": True})

    def _get_router_firmware(self, router_id):
        if not ID_RE.match(router_id or ""):
            raise ApiError(400, "Некорректный ID роутера")
        router = require_router(router_id)
        with OP_LOCK:
            try:
                version = rci_get_firmware_version(RciClient(router))
            except RciError as exc:
                raise ApiError(502, f"Не удалось получить версию прошивки: {exc}")
        save_router_firmware(router, version)
        log.info(
            "Роутер %s: версия прошивки %s",
            router.get("name") or router["ip"],
            version or "не определена",
        )
        self._json(
            200,
            {
                "router": public_router(router),
                "firmware_version": version,
                "firmware_supported": firmware_supports_amnezia(version),
            },
        )

    #------------------------------------WireGuard-серверы------------------------------------

    def _list_wg_servers(self, router_id):
        require_router(router_id)
        with STATE_LOCK:
            servers = load_wg_servers(router_id)
        self._json(200, {"servers": [public_wg_server(server) for server in servers]})

    def _get_wg_server(self, router_id, server_id):
        require_router(router_id)
        with STATE_LOCK:
            server = find_wg_server(load_wg_servers(router_id), server_id)
        if server is None:
            raise ApiError(404, "WireGuard-сервер не найден")
        self._json(200, {"server": public_wg_server(server)})

    def _generate_wg_server(self, router_id):
        require_router(router_id)
        data = self._read_json()
        with STATE_LOCK:
            servers = load_wg_servers(router_id)
            server = build_wg_server(router_id, data, existing=None)
            display_name = server["display_name"]
            if any(
                (item.get("display_name") or "").lower() == display_name.lower()
                for item in servers
            ):
                raise ApiError(
                    409,
                    f"WireGuard-сервер с названием «{display_name}» уже существует у этого роутера",
                )
            conflict = find_wg_server_network_conflict(servers, server["address"])
            if conflict is not None:
                other, network, other_network = conflict
                other_name = other.get("display_name") or other.get("name") or "?"
                raise ApiError(
                    409,
                    f"Сеть {network} пересекается с сетью {other_network} "
                    f"сервера «{other_name}» этого роутера. Укажите другой Address сервера.",
                )
            servers.append(server)
            save_wg_servers(router_id, servers)
        log.info(
            "Сгенерирован WireGuard-сервер «%s» для роутера %s",
            server["display_name"],
            router_id,
        )
        self._json(201, {"server": public_wg_server(server)})

    def _import_wg_server(self, router_id):
        require_router(router_id)
        data = self._read_json()
        with STATE_LOCK:
            servers = load_wg_servers(router_id)
            server = build_wg_server_from_config(router_id, data)
            display_name = server["display_name"]
            if any(
                (item.get("display_name") or "").lower() == display_name.lower()
                for item in servers
            ):
                raise ApiError(
                    409,
                    f"WireGuard-сервер с названием «{display_name}» уже существует у этого роутера",
                )
            conflict = find_wg_server_network_conflict(servers, server["address"])
            if conflict is not None:
                other, network, other_network = conflict
                other_name = other.get("display_name") or other.get("name") or "?"
                raise ApiError(
                    409,
                    f"Сеть {network} пересекается с сетью {other_network} "
                    f"сервера «{other_name}» этого роутера. Укажите другой Address сервера.",
                )
            servers.append(server)
            save_wg_servers(router_id, servers)
        log.info(
            "Импортирован WireGuard-сервер «%s» из конфигурации для роутера %s",
            server["display_name"],
            router_id,
        )
        self._json(201, {"server": public_wg_server(server)})

    def _update_wg_server(self, router_id, server_id):
        require_router(router_id)
        data = self._read_json()
        with STATE_LOCK:
            servers = load_wg_servers(router_id)
            existing = find_wg_server(servers, server_id)
            if existing is None:
                raise ApiError(404, "WireGuard-сервер не найден")
            server = build_wg_server(router_id, data, existing=existing)
            display_name = server["display_name"]
            if any(
                item.get("id") != server_id
                and (item.get("display_name") or "").lower() == display_name.lower()
                for item in servers
            ):
                raise ApiError(
                    409,
                    f"WireGuard-сервер с названием «{display_name}» уже существует у этого роутера",
                )
            conflict = find_wg_server_network_conflict(
                servers, server["address"], skip_server_id=server_id
            )
            if conflict is not None:
                other, network, other_network = conflict
                other_name = other.get("display_name") or other.get("name") or "?"
                raise ApiError(
                    409,
                    f"Сеть {network} пересекается с сетью {other_network} "
                    f"сервера «{other_name}» этого роутера. Укажите другой Address сервера.",
                )
            servers = [
                server if item.get("id") == server_id else item for item in servers
            ]
            save_wg_servers(router_id, servers)
        log.info(
            "Сохранены настройки WireGuard-сервера «%s» для роутера %s",
            server["display_name"],
            router_id,
        )
        self._json(200, {"server": public_wg_server(server)})

    def _delete_wg_server(self, router_id, server_id):
        router = require_router(router_id)
        with STATE_LOCK:
            servers = load_wg_servers(router_id)
            target = find_wg_server(servers, server_id)
        if target is None:
            raise ApiError(404, "WireGuard-сервер не найден")

        with OP_LOCK:
            try:
                router_deleted, output = delete_wg_server_from_router(router, target)
            except RciError as exc:
                raise ApiError(
                    502,
                    f"Не удалось удалить интерфейс сервера на роутере: {exc}. "
                    "Локальные настройки сервера сохранены.",
                )
            except Exception as exc:  # noqa: BLE001
                log.exception("Ошибка удаления WireGuard-интерфейса на %s", router["ip"])
                raise ApiError(
                    502,
                    f"Не удалось удалить интерфейс сервера на роутере: {exc}. "
                    "Локальные настройки сервера сохранены.",
                )

        with STATE_LOCK:
            servers = load_wg_servers(router_id)
            remaining = [item for item in servers if item.get("id") != server_id]
            if len(remaining) == len(servers):
                raise ApiError(404, "WireGuard-сервер не найден")
            save_wg_servers(router_id, remaining)
        log.info(
            "Удалён WireGuard-сервер %s (интерфейс на роутере удалён: %s) роутера %s",
            server_id,
            router_deleted,
            router_id,
        )
        self._json(200, {
            "ok": True,
            "router_deleted": router_deleted,
            "output": output,
        })

    def _add_wg_peer(self, router_id, server_id):
        require_router(router_id)
        data = self._read_json()
        with STATE_LOCK:
            servers = load_wg_servers(router_id)
            server = find_wg_server(servers, server_id)
            if server is None:
                raise ApiError(404, "WireGuard-сервер не найден")
            peer = add_peer_to_server(server, data)
            save_wg_servers(router_id, servers)
        log.info(
            "Добавлен пир %s (%s) на сервер «%s»",
            peer["name"],
            peer["allowed_ip"],
            server.get("display_name") or server["name"],
        )
        self._json(201, {"peer": public_peer(peer), "server": public_wg_server(server)})

    def _validate_peer_id(self, peer_id):
        if not ID_RE.match(peer_id or ""):
            raise ApiError(400, "Некорректный ID пира")

    def _import_wg_peer_configs(self, router_id, server_id):
        require_router(router_id)
        data = self._read_json()
        items = split_wg_client_config_items(data)
        with STATE_LOCK:
            servers = load_wg_servers(router_id)
            server = find_wg_server(servers, server_id)
            if server is None:
                raise ApiError(404, "WireGuard-сервер не найден")
            used_names = {
                str(peer.get("name", "")).lower()
                for peer in server.get("peers", [])
                if peer.get("name")
            }
            timestamp = now_iso()
            results = []
            for item in items:
                peer, action = apply_wg_client_config(
                    server, item, used_names, timestamp
                )
                results.append(
                    {
                        "filename": item["filename"] or f"{peer['name']}.conf",
                        "action": action,
                        "peer_id": peer["id"],
                        "peer_name": peer["name"],
                        "allowed_ip": peer["allowed_ip"],
                        "has_preshared_key": bool(peer.get("preshared_key")),
                    }
                )
            server["updated"] = timestamp
            server["dirty"] = True
            save_wg_servers(router_id, servers)
        log.info(
            "Импортированы конфиги клиентов WireGuard (%d) для сервера «%s»",
            len(results),
            server.get("display_name") or server["name"],
        )
        self._json(
            200,
            {
                "ok": True,
                "server": public_wg_server(server),
                "results": results,
            },
        )

    def _update_wg_peer(self, router_id, server_id, peer_id):
        require_router(router_id)
        self._validate_peer_id(peer_id)
        data = self._read_json()
        with STATE_LOCK:
            servers = load_wg_servers(router_id)
            server = find_wg_server(servers, server_id)
            if server is None:
                raise ApiError(404, "WireGuard-сервер не найден")
            peer = find_peer(server, peer_id)
            if peer is None:
                raise ApiError(404, "Пир не найден")
            peer = update_peer_in_server(server, peer, data)
            save_wg_servers(router_id, servers)
        log.info(
            "Сохранены настройки пира %s (%s) сервера «%s»",
            peer["name"],
            peer["allowed_ip"],
            server.get("display_name") or server["name"],
        )
        self._json(200, {"peer": public_peer(peer), "server": public_wg_server(server)})

    def _delete_wg_peer(self, router_id, server_id, peer_id):
        require_router(router_id)
        self._validate_peer_id(peer_id)
        with STATE_LOCK:
            servers = load_wg_servers(router_id)
            server = find_wg_server(servers, server_id)
            if server is None:
                raise ApiError(404, "WireGuard-сервер не найден")
            peer = find_peer(server, peer_id)
            if peer is None:
                raise ApiError(404, "Пир не найден")
            server["peers"] = [p for p in server["peers"] if p.get("id") != peer_id]
            server["updated"] = now_iso()
            server["dirty"] = True
            save_wg_servers(router_id, servers)
        log.info(
            "Удалён пир %s с сервера «%s»",
            peer["name"],
            server.get("display_name") or server["name"],
        )
        self._json(200, {"ok": True, "server": public_wg_server(server)})

    def _download_wg_peer_config(self, router_id, server_id, peer_id):
        require_router(router_id)
        self._validate_peer_id(peer_id)
        with STATE_LOCK:
            server = find_wg_server(load_wg_servers(router_id), server_id)
            if server is None:
                raise ApiError(404, "WireGuard-сервер не найден")
            peer = find_peer(server, peer_id)
            if peer is None:
                raise ApiError(404, "Пир не найден")
            if not peer.get("private_key"):
                raise ApiError(
                    400,
                    "Приватный ключ пира неизвестен: пир импортирован из "
                    "конфигурации сервера. Добавьте нового пира, чтобы скачать его .conf.",
                )
            content = build_peer_client_conf(server, peer)
        filename = f"{safe_filename(peer['name'], 'peer')}.conf"
        self._send(
            200,
            content,
            "text/plain; charset=utf-8",
            {
                "Cache-Control": "no-store",
                "Content-Disposition": f'attachment; filename="{filename}"',
            },
        )

    def _download_wg_server_config(self, router_id, server_id):
        require_router(router_id)
        with STATE_LOCK:
            server = find_wg_server(load_wg_servers(router_id), server_id)
            if server is None:
                raise ApiError(404, "WireGuard-сервер не найден")
            content = build_server_conf(server)
        display_name = server.get("display_name") or server["name"]
        filename = f"{safe_filename(display_name, 'wg-server')}.conf"
        self._send(
            200,
            content,
            "text/plain; charset=utf-8",
            {
                "Cache-Control": "no-store",
                "Content-Disposition": f'attachment; filename="{filename}"',
            },
        )

    def _apply_wg_server(self, router_id, server_id, snapshot=None):
        router = require_router(router_id)
        with STATE_LOCK:
            current_server = find_wg_server(load_wg_servers(router_id), server_id)
            if current_server is None:
                raise ApiError(404, "WireGuard-сервер не найден")
            if snapshot is not None:
                if not isinstance(snapshot, dict):
                    raise ApiError(400, "Некорректный снимок WireGuard-сервера")
                server = copy.deepcopy(snapshot)
                server["id"] = server_id
                server["router_id"] = router_id
            else:
                server = copy.deepcopy(current_server)
            snapshot_updated = (
                str(snapshot.get("updated") or "") if isinstance(snapshot, dict) else ""
            )

        server_label = server.get("display_name") or server["name"]
        result = {"router_id": router["id"], "router_name": router.get("name") or router["ip"],
                  "router_ip": router["ip"], "ok": False, "output": ""}
        applied_interface_id = ""
        applied_peer_keys = []
        with OP_LOCK:
            try:
                applied_interface_id, applied_peer_keys, output = apply_wg_server_to_router(router, server)
                result["ok"] = True
                result["output"] = output
            except RciError as exc:
                result["output"] = str(exc)
            except Exception as exc:  # noqa: BLE001
                log.exception("Ошибка применения WireGuard-сервера на %s", router["ip"])
                result["output"] = str(exc)
        if result["ok"]:
            with STATE_LOCK:
                servers = load_wg_servers(router_id)
                current = find_wg_server(servers, server_id)
                if current is not None:
                    unchanged = (
                        snapshot is None
                        or str(current.get("updated") or "") == snapshot_updated
                    )
                    current["applied_at"] = now_iso()
                    current["applied_interface_id"] = applied_interface_id
                    current["applied_peer_keys"] = applied_peer_keys
                    if unchanged:
                        current["dirty"] = False
                    save_wg_servers(router_id, servers)
        self._json(200, {
            "ok": result["ok"],
            "server_id": server_id,
            "server_name": server_label,
            "results": [result],
        })

    #------------------------------------Списки доменов------------------------------------

    def _list_domain_lists(self):
        with STATE_LOCK:
            store = load_domain_lists()
        self._json(
            200,
            {
                "lists": [public_domain_list(item) for item in store["lists"]],
                "defaults_loaded_at": store.get("defaults_loaded_at", ""),
                "source": store.get("source", DOMAIN_LISTS_PAGE_URL),
            },
        )

    def _create_domain_list(self):
        data = self._read_json()
        name = normalize_label(
            data.get("name"), "название списка доменов", max_len=80
        )
        description = normalize_label(
            data.get("description"), "описание списка доменов", max_len=160, default=name
        )
        domains = normalize_domain_entries(data.get("domains"))
        if not domains:
            raise ApiError(
                400, "Список доменов пуст или не содержит корректных доменов/адресов"
            )
        with STATE_LOCK:
            store = load_domain_lists()
            if any(
                item.get("name", "").lower() == name.lower()
                for item in store["lists"]
            ):
                raise ApiError(
                    409, f"Список доменов с названием «{name}» уже существует"
                )
            base_id = domain_list_slug(name, "custom")
            list_id = base_id
            suffix = 2
            while find_domain_list(store["lists"], list_id) is not None:
                list_id = f"{base_id[:56]}-{suffix}"
                suffix += 1
            item = {
                "id": list_id,
                "name": name,
                "description": description,
                "domains": domains,
                "is_default": False,
                "source_file": "",
                "updated": now_iso(),
            }
            store["lists"].append(item)
            save_domain_lists(store)
        log.info("Добавлен список доменов %s (%s)", name, list_id)
        self._json(201, {"list": public_domain_list(item)})

    def _update_domain_list(self, list_id):
        data = self._read_json()
        with STATE_LOCK:
            store = load_domain_lists()
            item = find_domain_list(store["lists"], list_id)
            if item is None:
                raise ApiError(404, "Список доменов не найден")
            if "name" in data:
                name = normalize_label(
                    data.get("name"), "название списка доменов", max_len=80
                )
                if any(
                    other.get("id") != list_id
                    and other.get("name", "").lower() == name.lower()
                    for other in store["lists"]
                ):
                    raise ApiError(
                        409, f"Список доменов с названием «{name}» уже существует"
                    )
                item["name"] = name
            if "description" in data:
                item["description"] = normalize_label(
                    data.get("description"),
                    "описание списка доменов",
                    max_len=160,
                    default=item["name"],
                )
            if "domains" in data:
                item["domains"] = normalize_domain_entries(data.get("domains"))
            item["updated"] = now_iso()
            save_domain_lists(store)
        log.info("Сохранён список доменов %s (%s)", item["name"], list_id)
        self._json(200, {"list": public_domain_list(item)})

    def _delete_domain_list(self, list_id):
        with STATE_LOCK:
            store = load_domain_lists()
            item = find_domain_list(store["lists"], list_id)
            if item is None:
                raise ApiError(404, "Список доменов не найден")
            store["lists"] = [
                entry for entry in store["lists"] if entry.get("id") != list_id
            ]
            save_domain_lists(store)
            amnezia = load_amnezia()
            changed_amnezia = False
            for server in amnezia.get("servers", []):
                for assignment in (server.get("routers") or {}).values():
                    if not isinstance(assignment, dict):
                        continue
                    excluded = assignment.get("excluded_domain_lists") or []
                    if list_id in excluded:
                        assignment["excluded_domain_lists"] = [
                            value for value in excluded if value != list_id
                        ]
                        changed_amnezia = True
                    overrides = assignment.get("domain_list_overrides")
                    if isinstance(overrides, dict) and list_id in overrides:
                        overrides = dict(overrides)
                        overrides.pop(list_id, None)
                        assignment["domain_list_overrides"] = overrides
                        changed_amnezia = True
            if changed_amnezia:
                save_amnezia(amnezia)
        log.info("Удалён список доменов %s (%s)", item["name"], list_id)
        self._json(200, {"ok": True})

    def _restore_default_domain_lists(self):
        lists = fetch_default_domain_lists()
        with STATE_LOCK:
            store = {
                "lists": lists,
                "defaults_loaded_at": now_iso(),
                "source": DOMAIN_LISTS_PAGE_URL,
            }
            save_domain_lists(store)
            valid_ids = {item["id"] for item in lists}
            amnezia = load_amnezia()
            changed_amnezia = False
            for server in amnezia.get("servers", []):
                for assignment in (server.get("routers") or {}).values():
                    if not isinstance(assignment, dict):
                        continue
                    overrides = normalize_domain_list_overrides(
                        assignment.get("domain_list_overrides")
                    )
                    filtered = {
                        key: value
                        for key, value in overrides.items()
                        if key in valid_ids
                    }
                    if filtered != assignment.get("domain_list_overrides"):
                        assignment["domain_list_overrides"] = filtered
                        changed_amnezia = True
            if changed_amnezia:
                save_amnezia(amnezia)
            clients_store = load_amnezia_clients()
            changed_clients = False
            for profile in clients_store.get("routers", {}).values():
                if not isinstance(profile, dict):
                    continue
                overrides = normalize_domain_list_overrides(
                    profile.get("domain_list_overrides")
                )
                filtered = {
                    key: value for key, value in overrides.items() if key in valid_ids
                }
                if filtered != profile.get("domain_list_overrides"):
                    profile["domain_list_overrides"] = filtered
                    changed_clients = True
            if changed_clients:
                save_amnezia_clients(clients_store)
        log.info("Списки доменов восстановлены по умолчанию (%d шт.)", len(lists))
        self._json(
            200,
            {
                "ok": True,
                "lists": [public_domain_list(item) for item in lists],
                "defaults_loaded_at": store["defaults_loaded_at"],
            },
        )

    #------------------------------------Клиенты AmneziaWG 3.1 (подключения роутеров)------------------------------------

    def _list_amnezia_clients(self):
        with STATE_LOCK:
            routers = load_routers()
            store = load_amnezia_clients()
            domain_lists = load_domain_lists()["lists"]
            profiles = [
                public_amnezia_client(
                    router, store["routers"].get(router["id"]), domain_lists
                )
                for router in routers
            ]
        self._json(200, {"profiles": profiles})

    def _get_amnezia_peer_options(self):
        with STATE_LOCK:
            payload = build_amnezia_peer_options(
                load_awg_remote_servers()["servers"]
            )
        self._json(200, payload)

    def _refresh_amnezia_peer_options(self):
        with STATE_LOCK:
            servers = [dict(item) for item in load_awg_remote_servers()["servers"]]
        updates = {}
        errors = []

        def fetch(server):
            try:
                result = awg_agent_request(
                    server, {"command": "status"}, timeout=120
                )
                return server, result, None
            except Exception as exc:  # noqa: BLE001
                return server, None, str(exc)

        if servers:
            with ThreadPoolExecutor(max_workers=min(4, len(servers))) as pool:
                for server, result, error in pool.map(fetch, servers):
                    if error is not None:
                        errors.append(
                            {
                                "server_id": server["id"],
                                "server_name": server.get("name", ""),
                                "error": error,
                            }
                        )
                        continue
                    timestamp = now_iso()
                    updates[server["id"]] = {
                        "clients_cache": extract_awg_clients_cache(result),
                        "clients_cached_at": timestamp,
                        "last_status_at": timestamp,
                        "backend_version": result.get("agent_version")
                        or server.get("backend_version")
                        or "",
                    }
        with STATE_LOCK:
            store = load_awg_remote_servers()
            changed = False
            for item in store.get("servers", []):
                update = updates.get(item.get("id"))
                if update:
                    item.update(update)
                    changed = True
            if changed:
                save_awg_remote_servers(store)
            payload = build_amnezia_peer_options(store["servers"])
        payload["ok"] = True
        payload["errors"] = errors
        self._json(200, payload)

    def _select_amnezia_client_peer(self, router_id):
        if not ID_RE.match(router_id or ""):
            raise ApiError(400, "Некорректный ID роутера")
        data = self._read_json()
        raw_slot = data.get("slot")
        if raw_slot is not None and str(raw_slot).strip().lower() not in AMNEZIA_CLIENT_CONFIG_SLOTS:
            raise ApiError(400, "Конфиг должен быть primary или backup")
        slot = normalize_amnezia_config_slot(raw_slot, "primary")
        server_id = str(data.get("server_id") or "")
        client_name = str(data.get("client_name") or "").strip()
        if not ID_RE.match(server_id):
            raise ApiError(400, "Выберите VPN-сервер из вкладки «Серверы AmneziaWG 3.1»")
        if not client_name:
            raise ApiError(400, "Выберите клиента (конфиг пира)")
        router = require_router(router_id)
        with STATE_LOCK:
            remote = find_awg_remote_server(load_awg_remote_servers(), server_id)
            if remote is None:
                raise ApiError(404, "VPN-сервер AmneziaWG 3.1 не найден")
            remote_snapshot = dict(remote)
        try:
            result = awg_agent_request(
                remote_snapshot,
                {"command": "client_config", "name": client_name, "kind": "conf"},
                timeout=60,
            )
        except RemoteError as exc:
            raise ApiError(502, str(exc))
        content = result.get("content")
        if not isinstance(content, str) or not content.strip():
            raise ApiError(502, "Удалённый бэкенд не вернул конфиг пира")
        normalized = content.replace("\r\n", "\n").replace("\r", "\n")
        if not normalized.endswith("\n"):
            normalized += "\n"
        if len(normalized.encode("utf-8")) > MAX_CONF_BYTES:
            raise ApiError(413, "Конфигурация пира слишком большая")
        validate_amnezia_conf(normalized)
        server_name = str(remote_snapshot.get("name") or "").strip()
        filename = f"{safe_filename(f'{server_name}-{client_name}', 'amnezia')}.conf"
        conf_path = amnezia_client_conf_path(router_id, slot)
        conf_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(conf_path.parent, 0o700)
        except OSError:
            pass
        atomic_write_text(conf_path, normalized, mode=0o600)

        timestamp = now_iso()
        with STATE_LOCK:
            store = load_amnezia_clients()
            profile = store["routers"].get(router_id) or new_amnezia_client_profile()
            active_slot = normalize_amnezia_config_slot(
                profile.get("active_config"), "primary"
            )
            was_enabled = bool(profile.get("enabled")) and active_slot == slot
            config = amnezia_profile_config(profile, slot)
            config["remote_server_id"] = server_id
            config["remote_server_name"] = server_name
            config["client_name"] = client_name
            config["config_filename"] = filename
            config["uploaded_at"] = timestamp
            config["applied_config_uploaded_at"] = ""
            profile["updated"] = timestamp
            store["routers"][router_id] = profile
            save_amnezia_clients(store)
            profile_snapshot = copy.deepcopy(profile)
            domain_lists = load_domain_lists()["lists"]

        results = []
        if was_enabled:
            conn_name = amnezia_client_connection_name(profile_snapshot, slot)
            config_snapshot = amnezia_profile_config(profile_snapshot, slot)
            result_item = {
                "router_id": router["id"],
                "router_name": router.get("name") or router["ip"],
                "router_ip": router["ip"],
                "ok": False,
                "output": "",
            }
            with OP_LOCK:
                try:
                    interface_id, output = apply_amnezia_to_router(
                        router,
                        {"id": server_id, "name": conn_name},
                        config_snapshot,
                        conf_path=conf_path,
                        connection_name=conn_name,
                    )
                    result_item["ok"] = True
                    result_item["output"] = output
                    with STATE_LOCK:
                        store2 = load_amnezia_clients()
                        profile2 = store2["routers"].get(router_id)
                        if profile2 is not None:
                            config2 = amnezia_profile_config(profile2, slot)
                            config2["interface_id"] = interface_id
                            config2["applied_at"] = now_iso()
                            config2["applied_config_uploaded_at"] = config2.get(
                                "uploaded_at", ""
                            )
                            profile2["enabled"] = True
                            profile2["updated"] = now_iso()
                            save_amnezia_clients(store2)
                except Exception as exc:  # noqa: BLE001
                    result_item["output"] = str(exc)
                    with STATE_LOCK:
                        store2 = load_amnezia_clients()
                        profile2 = store2["routers"].get(router_id)
                        if profile2 is not None:
                            profile2["enabled"] = False
                            profile2["updated"] = now_iso()
                            save_amnezia_clients(store2)
            results.append(result_item)

        with STATE_LOCK:
            store = load_amnezia_clients()
            profile = store["routers"].get(router_id)
            public = public_amnezia_client(
                router, profile or profile_snapshot, domain_lists
            )
        log.info(
            "Роутер %s: выбран конфиг пира %s (%s) с VPN-сервера «%s»",
            router_id,
            slot,
            client_name,
            server_name,
        )
        self._json(
            200,
            {
                "ok": all(item["ok"] for item in results) if results else True,
                "results": results,
                "profile": public,
            },
        )

    def _switch_amnezia_client_config(self, router_id):
        if not ID_RE.match(router_id or ""):
            raise ApiError(400, "Некорректный ID роутера")
        data = self._read_json(allow_empty=True)
        raw_slot = data.get("slot")
        if raw_slot is not None and str(raw_slot).strip().lower() not in AMNEZIA_CLIENT_CONFIG_SLOTS:
            raise ApiError(400, "Конфиг должен быть primary или backup")
        router = require_router(router_id)
        with STATE_LOCK:
            store = load_amnezia_clients()
            profile = store["routers"].get(router_id)
            if profile is None:
                raise ApiError(
                    404,
                    "Для роутера ещё не выбран конфиг пира из вкладки «Серверы AmneziaWG 3.1»",
                )
            profile_snapshot = copy.deepcopy(profile)
            domain_lists = load_domain_lists()["lists"]
        current_slot = normalize_amnezia_config_slot(
            profile_snapshot.get("active_config"), "primary"
        )
        target_slot = normalize_amnezia_config_slot(
            raw_slot,
            "backup" if current_slot == "primary" else "primary",
        )
        if raw_slot is None and target_slot == current_slot:
            target_slot = "backup" if current_slot == "primary" else "primary"
        target_config = amnezia_profile_config(profile_snapshot, target_slot)
        conf_path = amnezia_client_conf_path(router_id, target_slot)
        if not conf_path.is_file():
            slot_label = "резервный" if target_slot == "backup" else "основной"
            raise ApiError(400, f"Сначала выберите {slot_label} конфиг пира")
        current_config = amnezia_profile_config(profile_snapshot, current_slot)
        old_interface_id = str(current_config.get("interface_id") or "")
        conn_name = amnezia_client_connection_name(profile_snapshot, target_slot)
        apply_assignment = dict(target_config)
        apply_assignment["interface_id"] = ""
        selected_lists = amnezia_selected_domain_lists(domain_lists, profile_snapshot)
        result_item = {
            "router_id": router["id"],
            "router_name": router.get("name") or router["ip"],
            "router_ip": router["ip"],
            "ok": False,
            "output": "",
        }
        config_ok = False
        routes_ok = False
        applied_interface_id = ""
        output_parts = []
        with OP_LOCK:
            try:
                applied_interface_id, config_output = apply_amnezia_to_router(
                    router,
                    {"id": target_config.get("remote_server_id") or router_id, "name": conn_name},
                    apply_assignment,
                    conf_path=conf_path,
                    connection_name=conn_name,
                    extra_interface_ids=[old_interface_id] if old_interface_id else None,
                )
                config_ok = True
                output_parts.append(config_output)
            except Exception as exc:  # noqa: BLE001
                output_parts.append(str(exc))

            if config_ok:
                with STATE_LOCK:
                    store2 = load_amnezia_clients()
                    profile2 = store2["routers"].get(router_id)
                    if profile2 is not None:
                        target2 = amnezia_profile_config(profile2, target_slot)
                        target2["interface_id"] = applied_interface_id
                        target2["applied_at"] = now_iso()
                        target2["applied_config_uploaded_at"] = target2.get(
                            "uploaded_at", ""
                        )
                        if current_slot != target_slot:
                            current2 = amnezia_profile_config(profile2, current_slot)
                            current2["interface_id"] = ""
                        profile2["active_config"] = target_slot
                        profile2["enabled"] = True
                        profile2["updated"] = now_iso()
                        save_amnezia_clients(store2)

                route_assignment = dict(target_config)
                route_assignment["interface_id"] = applied_interface_id
                try:
                    applied_route_iface, route_output = apply_domain_routes_to_router(
                        router,
                        {
                            "id": target_config.get("remote_server_id") or router_id,
                            "name": conn_name,
                        },
                        route_assignment,
                        selected_lists,
                        connection_name=conn_name,
                    )
                    applied_interface_id = applied_route_iface
                    routes_ok = True
                    output_parts.append(route_output)
                except Exception as exc:  # noqa: BLE001
                    output_parts.append(
                        "Не удалось применить DNS-маршруты списков доменов: " + str(exc)
                    )
            else:
                with STATE_LOCK:
                    store2 = load_amnezia_clients()
                    profile2 = store2["routers"].get(router_id)
                    if profile2 is not None:
                        current2 = amnezia_profile_config(profile2, current_slot)
                        current2["interface_id"] = ""
                        profile2["enabled"] = False
                        profile2["updated"] = now_iso()
                        save_amnezia_clients(store2)

        result_item["ok"] = config_ok and routes_ok
        result_item["output"] = "\n".join(part for part in output_parts if part)
        with STATE_LOCK:
            store = load_amnezia_clients()
            profile = store["routers"].get(router_id)
            if profile is not None and config_ok:
                active_slot = normalize_amnezia_config_slot(
                    profile.get("active_config"), "primary"
                )
                active_config2 = amnezia_profile_config(profile, active_slot)
                active_config2["interface_id"] = applied_interface_id
                if routes_ok:
                    profile["domain_routes_applied_at"] = now_iso()
                    profile["domain_routes_applied_signature"] = domain_routes_signature(
                        applied_interface_id, selected_lists
                    )
                profile["updated"] = now_iso()
                save_amnezia_clients(store)
            public = public_amnezia_client(
                router,
                profile or profile_snapshot,
                domain_lists,
            )
        log.info(
            "Клиент AmneziaWG роутера %s: переключение %s → %s, конфиг=%s, маршруты=%s",
            router_id,
            current_slot,
            target_slot,
            config_ok,
            routes_ok,
        )
        self._json(
            200,
            {
                "ok": result_item["ok"],
                "results": [result_item],
                "profile": public,
                "active_config": normalize_amnezia_config_slot(
                    profile.get("active_config") if profile else target_slot,
                    target_slot,
                ),
            },
        )

    def _toggle_amnezia_client(self, router_id):
        if not ID_RE.match(router_id or ""):
            raise ApiError(400, "Некорректный ID роутера")
        data = self._read_json()
        enabled = data.get("enabled")
        if not isinstance(enabled, bool):
            raise ApiError(400, "Поле enabled должно быть true или false")
        router = require_router(router_id)
        with STATE_LOCK:
            store = load_amnezia_clients()
            profile = store["routers"].get(router_id)
            if profile is None:
                profile = new_amnezia_client_profile()
            profile_snapshot = copy.deepcopy(profile)
            active_slot = normalize_amnezia_config_slot(
                profile_snapshot.get("active_config"), "primary"
            )
            config_snapshot = amnezia_profile_config(profile_snapshot, active_slot)
            conf_path = amnezia_client_conf_path(router_id, active_slot)
            if enabled and not conf_path.is_file():
                slot_label = "резервный" if active_slot == "backup" else "основной"
                raise ApiError(
                    400,
                    f"Сначала выберите {slot_label} конфиг пира из вкладки «Серверы AmneziaWG 3.1»",
                )
            domain_lists = load_domain_lists()["lists"]
        conn_name = amnezia_client_connection_name(profile_snapshot, active_slot)
        result_item = {
            "router_id": router["id"],
            "router_name": router.get("name") or router["ip"],
            "router_ip": router["ip"],
            "ok": False,
            "output": "",
        }
        with OP_LOCK:
            try:
                if enabled:
                    interface_id, output = apply_amnezia_to_router(
                        router,
                        {
                            "id": config_snapshot.get("remote_server_id") or router_id,
                            "name": conn_name,
                        },
                        config_snapshot,
                        conf_path=conf_path,
                        connection_name=conn_name,
                    )
                    result_item["ok"] = True
                    result_item["output"] = output
                    with STATE_LOCK:
                        store2 = load_amnezia_clients()
                        profile2 = store2["routers"].get(router_id)
                        if profile2 is None:
                            profile2 = profile_snapshot
                            store2["routers"][router_id] = profile2
                        config2 = amnezia_profile_config(profile2, active_slot)
                        config2["interface_id"] = interface_id
                        config2["applied_at"] = now_iso()
                        config2["applied_config_uploaded_at"] = config2.get(
                            "uploaded_at", ""
                        )
                        profile2["enabled"] = True
                        profile2["updated"] = now_iso()
                        save_amnezia_clients(store2)
                else:
                    output = deactivate_amnezia_on_router(
                        router,
                        {"name": conn_name},
                        config_snapshot,
                        connection_name=conn_name,
                    )
                    result_item["ok"] = True
                    result_item["output"] = output
                    with STATE_LOCK:
                        store2 = load_amnezia_clients()
                        profile2 = store2["routers"].get(router_id)
                        if profile2 is not None:
                            profile2["enabled"] = False
                            profile2["updated"] = now_iso()
                            save_amnezia_clients(store2)
            except Exception as exc:  # noqa: BLE001
                result_item["output"] = str(exc)
        with STATE_LOCK:
            store = load_amnezia_clients()
            profile = store["routers"].get(router_id)
            public = public_amnezia_client(
                router, profile or profile_snapshot, domain_lists
            )
        log.info(
            "Клиент AmneziaWG роутера %s: enabled=%s (%s), успешно=%s",
            router_id,
            enabled,
            active_slot,
            result_item["ok"],
        )
        self._json(
            200,
            {
                "ok": result_item["ok"],
                "results": [result_item],
                "profile": public,
            },
        )

    def _delete_amnezia_client_connection(self, router_id):
        if not ID_RE.match(router_id or ""):
            raise ApiError(400, "Некорректный ID роутера")
        router = require_router(router_id)
        with STATE_LOCK:
            store = load_amnezia_clients()
            profile = store["routers"].get(router_id)
            conf_paths = amnezia_client_all_conf_paths(router_id)
            profile_snapshot = copy.deepcopy(profile) if profile else None
        results = []
        if profile_snapshot is not None:
            active_slot = normalize_amnezia_config_slot(
                profile_snapshot.get("active_config"), "primary"
            )
            config_snapshot = amnezia_profile_config(profile_snapshot, active_slot)
            conn_name = amnezia_client_connection_name(profile_snapshot, active_slot)
            result_item = {
                "router_id": router["id"],
                "router_name": router.get("name") or router["ip"],
                "router_ip": router["ip"],
                "ok": False,
                "output": "",
            }
            with OP_LOCK:
                try:
                    result_item["output"] = disable_amnezia_on_router(
                        router,
                        {"name": conn_name},
                        config_snapshot,
                        connection_name=conn_name,
                    )
                    result_item["ok"] = True
                except Exception as exc:  # noqa: BLE001
                    result_item["output"] = str(exc)
            results.append(result_item)
            if not result_item["ok"]:
                self._json(
                    200,
                    {
                        "ok": False,
                        "results": results,
                        "profile": None,
                    },
                )
                return
        with STATE_LOCK:
            store = load_amnezia_clients()
            store["routers"].pop(router_id, None)
            save_amnezia_clients(store)
        for conf_path in conf_paths:
            if conf_path.exists():
                conf_path.unlink()
        log.info("Удалено подключение AmneziaWG роутера %s", router_id)
        self._json(
            200,
            {
                "ok": True,
                "results": results,
                "profile": public_amnezia_client(
                    router, new_amnezia_client_profile()
                ),
            },
        )

    def _set_amnezia_client_domain_lists(self, router_id):
        if not ID_RE.match(router_id or ""):
            raise ApiError(400, "Некорректный ID роутера")
        data = self._read_json()
        with STATE_LOCK:
            router = find_router(router_id)
            if router is None:
                raise ApiError(404, "Роутер не найден")
            domain_lists = load_domain_lists()["lists"]
            selected_ids = normalize_selected_domain_list_ids(
                data.get("list_ids", []), domain_lists
            )
            store = load_amnezia_clients()
            profile = store["routers"].get(router_id) or new_amnezia_client_profile()
            selected_set = set(selected_ids)
            profile["excluded_domain_lists"] = [
                item["id"] for item in domain_lists if item["id"] not in selected_set
            ]
            profile["updated"] = now_iso()
            store["routers"][router_id] = profile
            save_amnezia_clients(store)
            public = public_amnezia_client(router, profile, domain_lists)
        self._json(200, {"ok": True, "profile": public})

    def _apply_amnezia_client_domain_routes(self, router_id):
        if not ID_RE.match(router_id or ""):
            raise ApiError(400, "Некорректный ID роутера")
        data = self._read_json(allow_empty=True)
        raw_list_ids = data.get("list_ids") if "list_ids" in data else None
        with STATE_LOCK:
            router = find_router(router_id)
            if router is None:
                raise ApiError(404, "Роутер не найден")
            domain_lists = load_domain_lists()["lists"]
            store = load_amnezia_clients()
            profile = store["routers"].get(router_id)
            if profile is None:
                raise ApiError(
                    404,
                    "Для роутера ещё не выбран конфиг пира из вкладки «Серверы AmneziaWG 3.1»",
                )
            if raw_list_ids is not None:
                selected_ids = normalize_selected_domain_list_ids(
                    raw_list_ids, domain_lists
                )
                selected_set = set(selected_ids)
                profile["excluded_domain_lists"] = [
                    item["id"]
                    for item in domain_lists
                    if item["id"] not in selected_set
                ]
                profile["updated"] = now_iso()
                save_amnezia_clients(store)
            selected_lists = amnezia_selected_domain_lists(domain_lists, profile)
            profile_snapshot = copy.deepcopy(profile)
        active_slot = normalize_amnezia_config_slot(
            profile_snapshot.get("active_config"), "primary"
        )
        config_snapshot = amnezia_profile_config(profile_snapshot, active_slot)
        conn_name = amnezia_client_connection_name(profile_snapshot, active_slot)
        server_snapshot = {
            "id": config_snapshot.get("remote_server_id") or router_id,
            "name": conn_name,
        }
        result_item = {
            "router_id": router["id"],
            "router_name": router.get("name") or router["ip"],
            "router_ip": router["ip"],
            "ok": False,
            "output": "",
        }
        applied_interface_id = ""
        with OP_LOCK:
            try:
                applied_interface_id, output = apply_domain_routes_to_router(
                    router,
                    server_snapshot,
                    config_snapshot,
                    selected_lists,
                    connection_name=conn_name,
                )
                result_item["ok"] = True
                result_item["output"] = output
            except RciError as exc:
                result_item["output"] = str(exc)
            except Exception as exc:  # noqa: BLE001
                log.exception(
                    "Ошибка применения DNS-маршрутов на %s", router["ip"]
                )
                result_item["output"] = str(exc)
        with STATE_LOCK:
            store = load_amnezia_clients()
            profile = store["routers"].get(router_id)
            if profile is not None and result_item["ok"]:
                config = amnezia_profile_config(profile, active_slot)
                config["interface_id"] = applied_interface_id
                profile["domain_routes_applied_at"] = now_iso()
                profile["domain_routes_applied_signature"] = domain_routes_signature(
                    applied_interface_id, selected_lists
                )
                profile["updated"] = now_iso()
                save_amnezia_clients(store)
            public = public_amnezia_client(
                router, profile or profile_snapshot, domain_lists
            )
        log.info(
            "Клиент AmneziaWG роутера %s: маршруты DNS по спискам %s",
            router_id,
            "применены" if result_item["ok"] else "не применены",
        )
        self._json(
            200,
            {
                "ok": result_item["ok"],
                "results": [result_item],
                "profile": public,
            },
        )

    #------------------------------------Серверы AmneziaWG 3.1 (удалённые VPN-серверы)------------------------------------

    def _require_awg_remote_server(self, server_id):
        with STATE_LOCK:
            server = find_awg_remote_server(load_awg_remote_servers(), server_id)
            if server is None:
                raise ApiError(404, "VPN-сервер AmneziaWG 3.1 не найден")
            return dict(server)

    def _awg_remote_call(self, server_id, payload, timeout=120):
        server = self._require_awg_remote_server(server_id)
        try:
            return awg_agent_request(server, payload, timeout=timeout)
        except RemoteError as exc:
            raise ApiError(502, str(exc))

    def _list_awg_remote_servers(self):
        with STATE_LOCK:
            servers = [
                public_awg_remote_server(s)
                for s in load_awg_remote_servers()["servers"]
            ]
        self._json(200, {"servers": servers})

    def _get_awg_remote_server(self, server_id):
        server = self._require_awg_remote_server(server_id)
        self._json(200, {"server": public_awg_remote_server(server)})

    def _create_awg_remote_server(self):
        data = self._read_json()
        name = normalize_label(data.get("name"), "название VPN-сервера", max_len=80)
        host = normalize_ssh_host(data.get("host"))
        port = normalize_ssh_port(data.get("port", 22))
        username = normalize_ssh_user(data.get("username", "root"))
        private_key = normalize_private_key(data.get("private_key"))
        raw_password = data.get("password")
        if private_key:
            auth_type = "key"
            password = ""
        else:
            auth_type = "password"
            if not isinstance(raw_password, str) or raw_password == "":
                raise ApiError(400, "Укажите пароль SSH или приватный ключ для подключения")
            if len(raw_password) > 256:
                raise ApiError(400, "Слишком длинный пароль SSH")
            password = raw_password

        with STATE_LOCK:
            store = load_awg_remote_servers()
            if any(s.get("name", "").lower() == name.lower() for s in store["servers"]):
                raise ApiError(409, f"VPN-сервер с именем «{name}» уже существует")
            if any(
                s.get("host") == host
                and int(s.get("port") or 22) == port
                and (s.get("username") or "root") == username
                for s in store["servers"]
            ):
                raise ApiError(409, f"VPN-сервер {username}@{host}:{port} уже добавлен")
            server_id = uuid.uuid4().hex[:12]
            timestamp = now_iso()
            server = {
                "id": server_id,
                "name": name,
                "host": host,
                "port": port,
                "username": username,
                "auth_type": auth_type,
                "password": password,
                "created": timestamp,
                "updated": timestamp,
                "backend_version": "",
                "backend_installed_at": "",
                "last_status_at": "",
            }

        key_path = awg_remote_key_path(server_id)
        try:
            if private_key:
                atomic_write_text(key_path, private_key, mode=0o600)
            probe = install_awg_agent(server)
        except RemoteError as exc:
            if key_path.exists():
                key_path.unlink()
            raise ApiError(502, str(exc))
        server["backend_version"] = probe.get("agent_version", "")
        server["backend_installed_at"] = now_iso()
        server["updated"] = now_iso()
        try:
            status_result = awg_agent_request(server, {"command": "status"}, timeout=120)
            cached_at = now_iso()
            server["clients_cache"] = extract_awg_clients_cache(status_result)
            server["clients_cached_at"] = cached_at
            server["last_status_at"] = cached_at
        except RemoteError as exc:
            log.warning(
                "VPN-сервер «%s» добавлен, но начальное состояние не получено: %s",
                name,
                exc,
            )
        with STATE_LOCK:
            store = load_awg_remote_servers()
            store["servers"].append(server)
            save_awg_remote_servers(store)
        log.info(
            "Добавлен VPN-сервер AmneziaWG 3.1 «%s» (%s@%s:%s)",
            name,
            username,
            host,
            port,
        )
        self._json(
            201,
            {"server": public_awg_remote_server(server), "probe": probe},
        )

    def _delete_awg_remote_server(self, server_id):
        with STATE_LOCK:
            store = load_awg_remote_servers()
            server = find_awg_remote_server(store, server_id)
            if server is None:
                raise ApiError(404, "VPN-сервер AmneziaWG 3.1 не найден")
            name = server.get("name") or server_id
            store["servers"] = [
                item for item in store["servers"] if item.get("id") != server_id
            ]
            save_awg_remote_servers(store)
        key_path = awg_remote_key_path(server_id)
        if key_path.exists():
            key_path.unlink()
        log.info("Удалён VPN-сервер AmneziaWG 3.1 «%s» (%s)", name, server_id)
        self._json(200, {"ok": True})

    def _install_awg_remote_backend(self, server_id):
        server = self._require_awg_remote_server(server_id)
        try:
            probe = install_awg_agent(server)
        except RemoteError as exc:
            raise ApiError(502, str(exc))
        with STATE_LOCK:
            store = load_awg_remote_servers()
            target = find_awg_remote_server(store, server_id)
            if target is None:
                raise ApiError(404, "VPN-сервер AmneziaWG 3.1 не найден")
            target["backend_version"] = probe.get("agent_version", "")
            target["backend_installed_at"] = now_iso()
            target["updated"] = now_iso()
            save_awg_remote_servers(store)
            public = public_awg_remote_server(target)
        log.info(
            "Установлен/обновлён бэкенд на VPN-сервере «%s» (%s)",
            public["name"],
            public["host"],
        )
        self._json(200, {"ok": True, "server": public, "probe": probe})

    def _awg_remote_status(self, server_id):
        server = self._require_awg_remote_server(server_id)
        try:
            result = awg_agent_request(server, {"command": "status"}, timeout=180)
        except RemoteError as exc:
            raise ApiError(502, str(exc))
        with STATE_LOCK:
            store = load_awg_remote_servers()
            target = find_awg_remote_server(store, server_id)
            if target is not None:
                cached_at = now_iso()
                target["last_status_at"] = cached_at
                target["clients_cache"] = extract_awg_clients_cache(result)
                target["clients_cached_at"] = cached_at
                target["backend_version"] = (
                    result.get("agent_version") or target.get("backend_version") or ""
                )
                save_awg_remote_servers(store)
                public = public_awg_remote_server(target)
            else:
                public = public_awg_remote_server(server)
        self._json(200, {"ok": True, "server": public, "state": result})

    def _awg_remote_add_client(self, server_id):
        data = self._read_json()
        payload = {
            "command": "client_add",
            "name": str(data.get("name") or ""),
            "expires": str(data.get("expires") or ""),
            "allowed_ips": str(data.get("allowed_ips") or ""),
        }
        if isinstance(data.get("psk"), bool):
            payload["psk"] = data["psk"]
        result = self._awg_remote_call(server_id, payload, timeout=180)
        client_name = str(payload.get("name") or "").strip()
        if client_name:
            with STATE_LOCK:
                store = load_awg_remote_servers()
                target = find_awg_remote_server(store, server_id)
                if target is not None:
                    cache = [
                        dict(item)
                        for item in (target.get("clients_cache") or [])
                        if isinstance(item, dict)
                    ]
                    if not any(item.get("name") == client_name for item in cache):
                        cache.append(
                            {
                                "name": client_name,
                                "ip": "",
                                "client_ipv6": "",
                                "status": "",
                                "status_code": "",
                                "expires_at": None,
                                "config_available": True,
                                "vpnuri_available": True,
                            }
                        )
                        target["clients_cache"] = cache
                        target["clients_cached_at"] = now_iso()
                        save_awg_remote_servers(store)
        self._json(200, {"ok": True, "result": result})

    def _awg_remote_remove_client(self, server_id, client_name):
        payload = {"command": "client_remove", "name": client_name}
        result = self._awg_remote_call(server_id, payload, timeout=180)
        with STATE_LOCK:
            store = load_awg_remote_servers()
            target = find_awg_remote_server(store, server_id)
            if target is not None:
                cache = [
                    dict(item)
                    for item in (target.get("clients_cache") or [])
                    if isinstance(item, dict) and item.get("name") != client_name
                ]
                target["clients_cache"] = cache
                target["clients_cached_at"] = now_iso()
                save_awg_remote_servers(store)
        self._json(200, {"ok": True, "result": result})

    def _awg_remote_client_action(self, server_id, client_name, command):
        payload = {"command": command, "name": client_name}
        result = self._awg_remote_call(server_id, payload, timeout=120)
        self._json(200, {"ok": True, "result": result})

    def _awg_remote_client_expiry(self, server_id, client_name):
        data = self._read_json()
        payload = {
            "command": "client_expiry",
            "name": client_name,
            "action": str(data.get("action") or "show"),
            "duration": str(data.get("duration") or ""),
        }
        result = self._awg_remote_call(server_id, payload, timeout=60)
        self._json(200, {"ok": True, "result": result})

    def _awg_remote_client_rename(self, server_id, client_name):
        data = self._read_json()
        new_name = str(data.get("new_name") or "")
        payload = {
            "command": "client_rename",
            "old_name": client_name,
            "new_name": new_name,
        }
        result = self._awg_remote_call(server_id, payload, timeout=120)
        with STATE_LOCK:
            store = load_awg_remote_servers()
            target = find_awg_remote_server(store, server_id)
            if target is not None:
                cache = [
                    dict(item)
                    for item in (target.get("clients_cache") or [])
                    if isinstance(item, dict)
                ]
                for item in cache:
                    if item.get("name") == client_name:
                        item["name"] = new_name
                target["clients_cache"] = cache
                target["clients_cached_at"] = now_iso()
                save_awg_remote_servers(store)
        self._json(200, {"ok": True, "result": result})

    def _awg_remote_client_modify(self, server_id, client_name):
        data = self._read_json()
        payload = {
            "command": "client_modify",
            "name": client_name,
            "param": str(data.get("param") or ""),
            "value": str(data.get("value") or ""),
        }
        result = self._awg_remote_call(server_id, payload, timeout=120)
        self._json(200, {"ok": True, "result": result})

    def _awg_remote_client_dns_remove(self, server_id, client_name):
        payload = {"command": "client_dns_remove", "name": client_name}
        try:
            result = self._awg_remote_call(server_id, payload, timeout=120)
        except ApiError as exc:
            if "Неизвестная команда" not in str(exc):
                raise
            server = self._require_awg_remote_server(server_id)
            try:
                probe = install_awg_agent(server)
            except RemoteError as install_exc:
                raise ApiError(502, str(install_exc))
            with STATE_LOCK:
                store = load_awg_remote_servers()
                target = find_awg_remote_server(store, server_id)
                if target is not None:
                    target["backend_version"] = (
                        probe.get("agent_version") or target.get("backend_version") or ""
                    )
                    target["updated"] = now_iso()
                    save_awg_remote_servers(store)
            result = self._awg_remote_call(server_id, payload, timeout=120)
        self._json(
            200,
            {
                "ok": True,
                "result": result,
                "message": f"DNS удалён из конфига клиента {client_name}",
            },
        )

    def _awg_remote_client_file(self, server_id, client_name, kind):
        payload = {"command": "client_config", "name": client_name, "kind": kind}
        result = self._awg_remote_call(server_id, payload, timeout=60)
        content = result.get("content")
        if not isinstance(content, str):
            raise ApiError(502, "Удалённый бэкенд не вернул содержимое файла клиента")
        suffix = "vpnuri" if kind == "vpnuri" else "conf"
        filename = safe_filename(
            result.get("filename") or f"{client_name}.{suffix}", f"{client_name}.{suffix}"
        )
        self._send(
            200,
            content,
            "text/plain; charset=utf-8",
            {
                "Cache-Control": "no-store",
                "Content-Disposition": f'attachment; filename="{filename}"',
            },
        )

    def _awg_remote_peer_allowed_ips(self, server_id):
        data = self._read_json()
        payload = {
            "command": "peer_allowed_ips",
            "peer_name": str(data.get("peer_name") or ""),
            "peer_public_key": str(data.get("peer_public_key") or ""),
            "allowed_ips": str(data.get("allowed_ips") or ""),
        }
        result = self._awg_remote_call(server_id, payload, timeout=90)
        self._json(
            200,
            {
                "ok": True,
                "result": result,
                "message": result.get("message") or "AllowedIPs обновлён",
            },
        )

    def _awg_remote_restart(self, server_id):
        result = self._awg_remote_call(server_id, {"command": "restart"}, timeout=120)
        self._json(200, {"ok": True, "result": result})

    def _awg_remote_port(self, server_id):
        data = self._read_json()
        payload = {"command": "port", "port": data.get("port")}
        result = self._awg_remote_call(server_id, payload, timeout=240)
        self._json(200, {"ok": True, "result": result})

    def _awg_remote_exit_ip(self, server_id):
        data = self._read_json()
        payload = {"command": "exit_ip", "value": str(data.get("value") or "")}
        result = self._awg_remote_call(server_id, payload, timeout=180)
        self._json(200, {"ok": True, "result": result})

    def _awg_remote_block_ru(self, server_id):
        data = self._read_json()
        payload = {"command": "block_ru", "action": str(data.get("action") or "status")}
        result = self._awg_remote_call(server_id, payload, timeout=360)
        self._json(200, {"ok": True, "result": result})

    def _awg_remote_backup(self, server_id):
        result = self._awg_remote_call(server_id, {"command": "backup"}, timeout=240)
        self._json(200, {"ok": True, "result": result})

    #------------------------------------AmneziaWG 3.1------------------------------------

    def _create_amnezia_server(self):
        data = self._read_json()
        name = normalize_label(data.get("name"), "название сервера AmneziaWG", max_len=64)
        with STATE_LOCK:
            store = load_amnezia()
            if any(s.get("name", "").lower() == name.lower() for s in store["servers"]):
                raise ApiError(409, f"Сервер AmneziaWG с именем «{name}» уже существует")
            routers_by_id = {r["id"]: r for r in load_routers()}
            raw_ids = data.get("router_ids", [])
            router_ids = normalize_group_router_ids(
                raw_ids, routers_by_id, require_nonempty=False
            )
            timestamp = now_iso()
            server = {
                "id": uuid.uuid4().hex[:12],
                "name": name,
                "enabled": False,
                "routers": {rid: new_amnezia_assignment() for rid in router_ids},
                "created": timestamp,
                "updated": timestamp,
            }
            store["servers"].append(server)
            save_amnezia(store)
        log.info("Добавлен сервер AmneziaWG %s (%s)", name, server["id"])
        self._json(201, {"server": public_amnezia_server(server)})

    def _delete_amnezia_server(self, server_id):
        with STATE_LOCK:
            store = load_amnezia()
            server = find_amnezia_server(store, server_id)
            if server is None:
                raise ApiError(404, "Сервер AmneziaWG не найден")
            routers_by_id = {r["id"]: r for r in load_routers()}
            assignments = dict(server.get("routers") or {})
            was_enabled = bool(server.get("enabled"))
            name = server["name"]

        results = []
        if was_enabled or any(
            isinstance(a, dict) and a.get("interface_id") for a in assignments.values()
        ):
            with OP_LOCK:
                for router_id, assignment in assignments.items():
                    router = routers_by_id.get(router_id)
                    if not router:
                        continue
                    result = {
                        "router_id": router["id"],
                        "router_name": router.get("name") or router["ip"],
                        "router_ip": router["ip"],
                        "ok": False,
                        "output": "",
                    }
                    try:
                        result["output"] = disable_amnezia_on_router(router, {"name": name}, assignment)
                        result["ok"] = True
                    except Exception as exc:  # noqa: BLE001
                        result["output"] = str(exc)
                    results.append(result)

        with STATE_LOCK:
            store = load_amnezia()
            store["servers"] = [s for s in store["servers"] if s.get("id") != server_id]
            save_amnezia(store)
        shutil.rmtree(amnezia_conf_dir(server_id), ignore_errors=True)
        log.info("Удалён сервер AmneziaWG %s", name)
        self._json(200, {"ok": all(r["ok"] for r in results), "results": results})

    def _add_amnezia_router(self, server_id):
        data = self._read_json()
        router_id = str(data.get("router_id") or "")
        if not ID_RE.match(router_id):
            raise ApiError(400, "Некорректный ID роутера")
        with STATE_LOCK:
            if find_router(router_id) is None:
                raise ApiError(404, "Роутер не найден")
            store = load_amnezia()
            server = find_amnezia_server(store, server_id)
            if server is None:
                raise ApiError(404, "Сервер AmneziaWG не найден")
            if router_id in server.setdefault("routers", {}):
                raise ApiError(409, "Роутер уже назначен этому серверу")
            server["routers"][router_id] = new_amnezia_assignment()
            server["updated"] = now_iso()
            save_amnezia(store)
        self._json(201, {"server": public_amnezia_server(server)})

    def _remove_amnezia_router(self, server_id, router_id):
        if not ID_RE.match(router_id):
            raise ApiError(400, "Некорректный ID роутера")
        with STATE_LOCK:
            store = load_amnezia()
            server = find_amnezia_server(store, server_id)
            if server is None:
                raise ApiError(404, "Сервер AmneziaWG не найден")
            assignment = (server.get("routers") or {}).get(router_id)
            if assignment is None:
                raise ApiError(404, "Роутер не назначен этому серверу")
            router = find_router(router_id)
            enabled = bool(server.get("enabled"))
            name = server["name"]

        results = []
        has_interface = bool((assignment or {}).get("interface_id"))
        if (enabled or has_interface) and router is not None:
            with OP_LOCK:
                result = {
                    "router_id": router["id"],
                    "router_name": router.get("name") or router["ip"],
                    "router_ip": router["ip"],
                    "ok": False,
                    "output": "",
                }
                try:
                    result["output"] = disable_amnezia_on_router(
                        router, {"name": name}, assignment
                    )
                    result["ok"] = True
                except Exception as exc:  # noqa: BLE001
                    result["output"] = str(exc)
                results.append(result)
            if not result["ok"]:
                self._json(200, {"ok": False, "results": results, "server": public_amnezia_server(server)})
                return

        with STATE_LOCK:
            store = load_amnezia()
            server = find_amnezia_server(store, server_id)
            if server is not None:
                (server.get("routers") or {}).pop(router_id, None)
                server["updated"] = now_iso()
                save_amnezia(store)
        conf_path = amnezia_conf_path(server_id, router_id)
        if conf_path.exists():
            conf_path.unlink()
        self._json(200, {"ok": True, "results": results, "server": public_amnezia_server(server)})

    def _upload_amnezia_config(self, server_id, router_id):
        if not ID_RE.match(router_id):
            raise ApiError(400, "Некорректный ID роутера")
        data = self._read_json()
        content = data.get("content")
        if not isinstance(content, str) or not content.strip():
            raise ApiError(400, "Конфигурация пуста")
        if len(content.encode("utf-8")) > MAX_CONF_BYTES:
            raise ApiError(413, "Конфигурация слишком большая (максимум 256 КБ)")
        normalized = content.replace("\r\n", "\n").replace("\r", "\n")
        if not normalized.endswith("\n"):
            normalized += "\n"
        validate_amnezia_conf(normalized)
        filename = normalize_label(
            data.get("filename"), "имя файла", max_len=128, default=f"{safe_filename(router_id)}.conf"
        )

        with STATE_LOCK:
            store = load_amnezia()
            server = find_amnezia_server(store, server_id)
            if server is None:
                raise ApiError(404, "Сервер AmneziaWG не найден")
            if router_id not in (server.get("routers") or {}):
                raise ApiError(404, "Роутер не назначен этому серверу")
            if find_router(router_id) is None:
                raise ApiError(404, "Роутер не найден")
            assignment = server["routers"][router_id]
            assignment["config_filename"] = filename
            assignment["uploaded_at"] = now_iso()
            server["updated"] = now_iso()
            server["enabled"] = bool(server.get("enabled"))
            save_amnezia(store)

        conf_dir = amnezia_conf_dir(server_id)
        conf_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(conf_dir, 0o700)
        except OSError:
            pass
        atomic_write_text(amnezia_conf_path(server_id, router_id), normalized, mode=0o600)
        log.info("Загружен конфиг AmneziaWG %s для сервера %s, роутер %s", filename, server["name"], router_id)

        results = []
        if server.get("enabled"):
            router = require_router(router_id)
            with OP_LOCK:
                result = {
                    "router_id": router["id"],
                    "router_name": router.get("name") or router["ip"],
                    "router_ip": router["ip"],
                    "ok": False,
                    "output": "",
                }
                try:
                    interface_id, output = apply_amnezia_to_router(router, server, assignment)
                    result["ok"] = True
                    result["output"] = output
                    with STATE_LOCK:
                        store2 = load_amnezia()
                        server2 = find_amnezia_server(store2, server_id)
                        if server2 is not None:
                            assignment2 = (server2.get("routers") or {}).get(router_id)
                            if assignment2 is not None:
                                assignment2["interface_id"] = interface_id
                                assignment2["applied_at"] = now_iso()
                                assignment2["applied_config_uploaded_at"] = assignment2.get("uploaded_at", "")
                                save_amnezia(store2)
                except Exception as exc:  # noqa: BLE001
                    result["output"] = str(exc)
            results.append(result)

        with STATE_LOCK:
            store = load_amnezia()
            server = find_amnezia_server(store, server_id)
        self._json(
            200,
            {
                "ok": all(r["ok"] for r in results) if results else True,
                "server": public_amnezia_server(server) if server else None,
                "results": results,
            },
        )

    def _toggle_amnezia_server(self, server_id):
        data = self._read_json()
        enabled = data.get("enabled")
        if not isinstance(enabled, bool):
            raise ApiError(400, "Поле enabled должно быть true или false")

        with STATE_LOCK:
            store = load_amnezia()
            server = find_amnezia_server(store, server_id)
            if server is None:
                raise ApiError(404, "Сервер AmneziaWG не найден")
            assignments = dict(server.get("routers") or {})
            routers_by_id = {r["id"]: r for r in load_routers()}
        if not assignments:
            raise ApiError(400, "К серверу AmneziaWG не добавлено ни одного роутера")

        results = []
        applied_ids = []
        with OP_LOCK:
            for router_id, assignment in assignments.items():
                router = routers_by_id.get(router_id)
                if router is None:
                    results.append(
                        {
                            "router_id": router_id,
                            "router_name": router_id,
                            "router_ip": "",
                            "ok": False,
                            "output": "Роутер не найден среди добавленных",
                        }
                    )
                    continue
                result = {
                    "router_id": router["id"],
                    "router_name": router.get("name") or router["ip"],
                    "router_ip": router["ip"],
                    "ok": False,
                    "output": "",
                }
                if enabled:
                    try:
                        interface_id, output = apply_amnezia_to_router(router, server, assignment)
                        result["ok"] = True
                        result["output"] = output
                        applied_ids.append((router_id, interface_id))
                    except Exception as exc:  # noqa: BLE001
                        result["output"] = str(exc)
                else:
                    try:
                        result["output"] = deactivate_amnezia_on_router(router, server, assignment)
                        result["ok"] = True
                    except Exception as exc:  # noqa: BLE001
                        result["output"] = str(exc)
                results.append(result)

        all_ok = bool(results) and all(r["ok"] for r in results)

        # Если при включении часть роутеров не применилась — откатываем успешные,
        # чтобы состояние переключателя соответствовало реальности.
        if enabled and not all_ok and applied_ids:
            with OP_LOCK:
                for router_id, interface_id in applied_ids:
                    router = routers_by_id.get(router_id)
                    if router is None:
                        continue
                    try:
                        client = RciClient(router)
                        previous_iface = str((assignments.get(router_id) or {}).get("interface_id") or "")
                        if interface_id and interface_id == previous_iface:
                            client.post_rci(
                                {"interface": {interface_id: {"up": False}}},
                                timeout=RCI_TIMEOUT,
                            )
                        else:
                            rci_delete_interface(client, interface_id)
                        rci_save_config(client)
                    except Exception:  # noqa: BLE001
                        log.exception("Не удалось откатить интерфейс %s на %s", interface_id, router["ip"])

        with STATE_LOCK:
            store = load_amnezia()
            server = find_amnezia_server(store, server_id)
            if server is not None:
                for router_id, interface_id in applied_ids:
                    assignment = (server.get("routers") or {}).get(router_id)
                    if assignment is not None and enabled and all_ok:
                        assignment["interface_id"] = interface_id
                        assignment["applied_at"] = now_iso()
                        assignment["applied_config_uploaded_at"] = assignment.get("uploaded_at", "")
                if enabled:
                    server["enabled"] = all_ok
                else:
                    server["enabled"] = not all_ok
                server["updated"] = now_iso()
                save_amnezia(store)
            public_server = public_amnezia_server(server) if server else None
        log.info(
            "AmneziaWG %s: enabled=%s, роутеров=%d, успешно=%d",
            server_id,
            enabled,
            len(results),
            sum(1 for r in results if r["ok"]),
        )
        self._json(
            200,
            {
                "ok": all_ok,
                "results": results,
                "server": public_server,
            },
        )

    #------------------------------------AmneziaWG: маршруты DNS по спискам------------------------------------

    def _set_amnezia_router_domain_lists(self, server_id, router_id):
        if not ID_RE.match(router_id or ""):
            raise ApiError(400, "Некорректный ID роутера")
        data = self._read_json()
        with STATE_LOCK:
            domain_lists = load_domain_lists()["lists"]
            selected_ids = normalize_selected_domain_list_ids(
                data.get("list_ids", []), domain_lists
            )
            store = load_amnezia()
            server = find_amnezia_server(store, server_id)
            if server is None:
                raise ApiError(404, "Сервер AmneziaWG не найден")
            assignment = (server.get("routers") or {}).get(router_id)
            if assignment is None:
                raise ApiError(404, "Роутер не назначен этому серверу")
            if not isinstance(assignment, dict):
                assignment = new_amnezia_assignment()
                server["routers"][router_id] = assignment
            selected_set = set(selected_ids)
            assignment["excluded_domain_lists"] = [
                item["id"] for item in domain_lists if item["id"] not in selected_set
            ]
            server["updated"] = now_iso()
            save_amnezia(store)
            public = public_amnezia_server(server, domain_lists)
        self._json(200, {"ok": True, "server": public})

    def _set_amnezia_router_domain_list_domains(
        self, server_id, router_id, list_id
    ):
        if not ID_RE.match(router_id or ""):
            raise ApiError(400, "Некорректный ID роутера")
        if not DOMAIN_LIST_ID_RE.match(list_id or ""):
            raise ApiError(400, "Некорректный ID списка доменов")
        data = self._read_json()
        with STATE_LOCK:
            domain_lists = load_domain_lists()["lists"]
            item = find_domain_list(domain_lists, list_id)
            if item is None:
                raise ApiError(404, "Список доменов не найден")
            base_domains = list(item.get("domains") or [])
            if "domains" in data:
                effective = normalize_domain_entries(data.get("domains"))
            elif "added" in data or "removed" in data:
                added_input = normalize_domain_entries(data.get("added") or [])
                removed_input = normalize_domain_entries(data.get("removed") or [])
                effective = merge_domain_list_domains(
                    base_domains,
                    {"added": added_input, "removed": removed_input},
                )
            else:
                raise ApiError(
                    400, "Укажите итоговый список доменов в поле domains"
                )
            effective_set = set(effective)
            base_set = set(base_domains)
            added = [entry for entry in effective if entry not in base_set]
            removed = [entry for entry in base_domains if entry not in effective_set]
            store = load_amnezia()
            server = find_amnezia_server(store, server_id)
            if server is None:
                raise ApiError(404, "Сервер AmneziaWG не найден")
            assignment = (server.get("routers") or {}).get(router_id)
            if assignment is None:
                raise ApiError(404, "Роутер не назначен этому серверу")
            if not isinstance(assignment, dict):
                assignment = new_amnezia_assignment()
                server["routers"][router_id] = assignment
            overrides = normalize_domain_list_overrides(
                assignment.get("domain_list_overrides")
            )
            if added or removed:
                overrides[list_id] = {"added": added, "removed": removed}
            else:
                overrides.pop(list_id, None)
            assignment["domain_list_overrides"] = overrides
            server["updated"] = now_iso()
            save_amnezia(store)
            public = public_amnezia_server(server, domain_lists)
        self._json(200, {"ok": True, "server": public})

    def _delete_amnezia_router_domain_list_override(
        self, server_id, router_id, list_id
    ):
        if not ID_RE.match(router_id or ""):
            raise ApiError(400, "Некорректный ID роутера")
        if not DOMAIN_LIST_ID_RE.match(list_id or ""):
            raise ApiError(400, "Некорректный ID списка доменов")
        with STATE_LOCK:
            domain_lists = load_domain_lists()["lists"]
            store = load_amnezia()
            server = find_amnezia_server(store, server_id)
            if server is None:
                raise ApiError(404, "Сервер AmneziaWG не найден")
            assignment = (server.get("routers") or {}).get(router_id)
            if assignment is None:
                raise ApiError(404, "Роутер не назначен этому серверу")
            if not isinstance(assignment, dict):
                assignment = new_amnezia_assignment()
                server["routers"][router_id] = assignment
            overrides = normalize_domain_list_overrides(
                assignment.get("domain_list_overrides")
            )
            if list_id in overrides:
                overrides.pop(list_id, None)
                assignment["domain_list_overrides"] = overrides
                server["updated"] = now_iso()
                save_amnezia(store)
            public = public_amnezia_server(server, domain_lists)
        self._json(200, {"ok": True, "server": public})

    def _apply_amnezia_domain_routes(self, server_id, router_id):
        if not ID_RE.match(router_id or ""):
            raise ApiError(400, "Некорректный ID роутера")
        data = self._read_json(allow_empty=True)
        raw_list_ids = data.get("list_ids") if "list_ids" in data else None
        with STATE_LOCK:
            domain_lists = load_domain_lists()["lists"]
            store = load_amnezia()
            server = find_amnezia_server(store, server_id)
            if server is None:
                raise ApiError(404, "Сервер AmneziaWG не найден")
            assignment = (server.get("routers") or {}).get(router_id)
            if assignment is None:
                raise ApiError(404, "Роутер не назначен этому серверу")
            if not isinstance(assignment, dict):
                assignment = new_amnezia_assignment()
                server["routers"][router_id] = assignment
            if raw_list_ids is not None:
                selected_ids = normalize_selected_domain_list_ids(
                    raw_list_ids, domain_lists
                )
                selected_set = set(selected_ids)
                assignment["excluded_domain_lists"] = [
                    item["id"]
                    for item in domain_lists
                    if item["id"] not in selected_set
                ]
                server["updated"] = now_iso()
                save_amnezia(store)
            router = find_router(router_id)
            if router is None:
                raise ApiError(404, "Роутер не найден")
            selected_lists = amnezia_selected_domain_lists(
                domain_lists, assignment
            )
            assignment_snapshot = dict(assignment)
            server_snapshot = {
                "id": server["id"],
                "name": server["name"],
            }

        result = {
            "router_id": router["id"],
            "router_name": router.get("name") or router["ip"],
            "router_ip": router["ip"],
            "ok": False,
            "output": "",
        }
        applied_interface_id = ""
        with OP_LOCK:
            try:
                applied_interface_id, output = apply_domain_routes_to_router(
                    router, server_snapshot, assignment_snapshot, selected_lists
                )
                result["ok"] = True
                result["output"] = output
            except RciError as exc:
                result["output"] = str(exc)
            except Exception as exc:  # noqa: BLE001
                log.exception(
                    "Ошибка применения DNS-маршрутов на %s", router["ip"]
                )
                result["output"] = str(exc)

        with STATE_LOCK:
            store = load_amnezia()
            server = find_amnezia_server(store, server_id)
            if server is not None and result["ok"]:
                assignment = (server.get("routers") or {}).get(router_id)
                if assignment is not None:
                    assignment["interface_id"] = applied_interface_id
                    assignment["domain_routes_applied_at"] = now_iso()
                    assignment["domain_routes_applied_signature"] = (
                        domain_routes_signature(applied_interface_id, selected_lists)
                    )
                    server["updated"] = now_iso()
                    save_amnezia(store)
            public = (
                public_amnezia_server(server, domain_lists) if server else None
            )
        log.info(
            "AmneziaWG %s, роутер %s: маршруты DNS по спискам %s",
            server_snapshot["name"],
            router_id,
            "применены" if result["ok"] else "не применены",
        )
        self._json(
            200,
            {
                "ok": result["ok"],
                "results": [result],
                "server": public,
            },
        )

    #------------------------------------Группы роутеров------------------------------------

    #------------------------------------Отложенные операции------------------------------------

    def _list_scheduled_tasks(self):
        self._json(200, {"tasks": list_public_scheduled_tasks()})

    def _create_scheduled_task(self):
        data = self._read_json()
        task = prepare_scheduled_task(data)
        self._json(201, {"task": public_scheduled_task(task)})

    def _delete_scheduled_task(self, task_id):
        if not ID_RE.match(task_id or ""):
            raise ApiError(400, "Некорректный ID отложенной задачи")
        with TASK_LOCK:
            store = load_scheduled_tasks()
            task = next(
                (t for t in store["tasks"] if t.get("id") == task_id), None
            )
            if task is None:
                raise ApiError(404, "Отложенная задача не найдена")
            if task.get("status") == "running":
                raise ApiError(409, "Нельзя отменить выполняющуюся задачу")
            if task.get("status") == "pending":
                task["status"] = "cancelled"
                task["finished_at"] = now_iso()
                task["error"] = "Отменено пользователем"
                save_scheduled_tasks(store)
                public = public_scheduled_task(task)
            else:
                store["tasks"] = [
                    t for t in store["tasks"] if t.get("id") != task_id
                ]
                save_scheduled_tasks(store)
                public = None
        log.info("Отложенная задача %s: %s", task_id, public["status"] if public else "удалена")
        self._json(200, {"ok": True, "task": public})

    def _create_group(self):
        data = self._read_json()
        name = normalize_label(data.get("name"), "название группы", max_len=80)
        settings = normalize_group_settings(data.get("settings") or {})
        with STATE_LOCK:
            store = load_groups()
            if any(g.get("name", "").lower() == name.lower() for g in store["groups"]):
                raise ApiError(409, f"Группа с именем «{name}» уже существует")
            routers_by_id = {r["id"]: r for r in load_routers()}
            router_ids = normalize_group_router_ids(data.get("router_ids", []), routers_by_id)
            timestamp = now_iso()
            group = {
                "id": uuid.uuid4().hex[:12],
                "name": name,
                "router_ids": router_ids,
                "settings": settings,
                "created": timestamp,
                "updated": timestamp,
                "applied_at": "",
                "last_attempt": "",
                "dirty": True,
            }
            store["groups"].append(group)
            save_groups(store)
        log.info("Создана группа роутеров %s (%s)", name, group["id"])
        self._json(201, {"group": public_group(group)})

    def _update_group(self, group_id):
        data = self._read_json()
        with STATE_LOCK:
            store = load_groups()
            group = find_group(store, group_id)
            if group is None:
                raise ApiError(404, "Группа не найдена")
            name = normalize_label(
                data.get("name"), "название группы", max_len=80, default=group["name"]
            )
            if any(
                g.get("id") != group_id and g.get("name", "").lower() == name.lower()
                for g in store["groups"]
            ):
                raise ApiError(409, f"Группа с именем «{name}» уже существует")
            settings_data = data.get("settings")
            if settings_data is None:
                settings = normalize_group_settings(group.get("settings") or {})
            else:
                settings = normalize_group_settings(settings_data)
            routers_by_id = {r["id"]: r for r in load_routers()}
            if "router_ids" in data:
                router_ids = normalize_group_router_ids(data.get("router_ids"), routers_by_id)
            else:
                router_ids = [rid for rid in group.get("router_ids", []) if rid in routers_by_id]
                if not router_ids:
                    raise ApiError(400, "Выберите хотя бы один роутер")
            group.update(
                {
                    "name": name,
                    "router_ids": router_ids,
                    "settings": settings,
                    "updated": now_iso(),
                    "dirty": True,
                }
            )
            save_groups(store)
        log.info("Обновлена группа роутеров %s", name)
        self._json(200, {"group": public_group(group)})

    def _delete_group(self, group_id):
        with STATE_LOCK:
            store = load_groups()
            group = find_group(store, group_id)
            if group is None:
                raise ApiError(404, "Группа не найдена")
            store["groups"] = [g for g in store["groups"] if g.get("id") != group_id]
            save_groups(store)
        log.info("Удалена группа роутеров %s", group.get("name"))
        self._json(200, {"ok": True})

    def _apply_group(self, group_id, snapshot=None):
        with STATE_LOCK:
            store = load_groups()
            group = find_group(store, group_id)
            if group is None:
                raise ApiError(404, "Группа не найдена")
            routers_by_id = {r["id"]: r for r in load_routers()}
            if snapshot is not None:
                if not isinstance(snapshot, dict):
                    raise ApiError(400, "Некорректный снимок настроек группы")
                name = str(snapshot.get("name") or group["name"])
                settings = normalize_group_settings(snapshot.get("settings") or {})
                requested_ids = snapshot.get("router_ids")
                if not isinstance(requested_ids, list):
                    requested_ids = group.get("router_ids", [])
                router_ids = [rid for rid in requested_ids if rid in routers_by_id]
            else:
                name = group["name"]
                settings = dict(group.get("settings") or {})
                router_ids = [
                    rid for rid in group.get("router_ids", []) if rid in routers_by_id
                ]
                requested_ids = None
            if not router_ids:
                raise ApiError(400, "В группе нет добавленных роутеров")

        results = []
        with OP_LOCK:
            for router_id in router_ids:
                router = routers_by_id[router_id]
                result = {
                    "router_id": router["id"],
                    "router_name": router.get("name") or router["ip"],
                    "router_ip": router["ip"],
                    "ok": False,
                    "output": "",
                }
                try:
                    result["output"] = apply_group_settings_to_router(router, settings)
                    result["ok"] = True
                except RciError as exc:
                    result["output"] = str(exc)
                except Exception as exc:  # noqa: BLE001
                    log.exception("Ошибка применения группы %s на %s", name, router["ip"])
                    result["output"] = str(exc)
                results.append(result)

        all_ok = all(r["ok"] for r in results)
        with STATE_LOCK:
            store = load_groups()
            group = find_group(store, group_id)
            if group is not None:
                group["last_attempt"] = now_iso()
                if all_ok:
                    if snapshot is None:
                        matches_current = True
                    else:
                        current_router_ids = [
                            rid for rid in group.get("router_ids", []) if rid in routers_by_id
                        ]
                        matches_current = (
                            settings == normalize_group_settings(group.get("settings") or {})
                            and router_ids == current_router_ids
                        )
                    if matches_current:
                        group["applied_at"] = now_iso()
                        group["dirty"] = False
                save_groups(store)
            public = public_group(group) if group else None
        log.info(
            "Применена группа %s: роутеров=%d, успешно=%d",
            name,
            len(results),
            sum(1 for r in results if r["ok"]),
        )
        self._json(200, {"ok": all_ok, "results": results, "group": public})


def main():
    if not UI_USER or not UI_PASSWORD:
        log.error("Не заданы KEENETIC_UI_USER / KEENETIC_UI_PASSWORD — запуск невозможен")
        return 1
    ensure_dirs()
    httpd = ThreadingHTTPServer((BIND_ADDRESS, BIND_PORT), Handler)
    httpd.daemon_threads = True
    start_scheduler()
    log.info("Keenetic Swarm слушает %s:%s (data=%s)", BIND_ADDRESS, BIND_PORT, DATA_DIR)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        SCHEDULER_STOP.set()
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
