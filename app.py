#!/usr/bin/env python3
"""Keenetic Swarm — веб-интерфейс управления роутерами Keenetic через gokeenapi.

Возможности:
  * добавление роутеров по IP (логин/пароль администратора Keenetic);
  * хранилище WireGuard-конфигов (.conf) в data-каталоге LXC;
  * генератор WireGuard-конфигов (ключи Curve25519/X25519 генерируются
    локально, без внешних зависимостей);
  * настройка WireGuard-сервера, генерация его ключей и управление пирами
    (список, добавление, удаление, выгрузка .conf сервера и пиров,
    публикация клиентского конфига пира в хранилище конфигов роутеров);
  * добавление WireGuard-подключения на одном роутере или на всех сразу
    (gokeenapi add-awg);
  * удаление WireGuard-подключения (gokeenapi exec no interface <id>);
  * просмотр WireGuard-интерфейсов роутера (gokeenapi show-interfaces).

Все операции с роутерами выполняются бинарником gokeenapi: конфиг с URL
роутера кладётся во временный файл с правами 0600, а логин/пароль передаются
через переменные окружения GOKEENAPI_KEENETIC_LOGIN / GOKEENAPI_KEENETIC_PASSWORD
(в командной строке и файлах на диске пароль не светится).

Приложение слушает HTTP (за nftables/PVE firewall, только LAN) и требует
HTTP Basic Auth: KEENETIC_UI_USER / KEENETIC_UI_PASSWORD (из sops-секрета роли).

Эндпоинты:
  GET    /                                   веб-интерфейс
  GET    /healthz                            200 OK (Docker HEALTHCHECK, без auth)
  GET    /api/state                          роутеры и WG-конфиги (без секретов)
  POST   /api/routers                        добавить роутер {ip, name?, login, password}
  DELETE /api/routers/<id>                   удалить роутер
  POST   /api/configs                        загрузить .conf {name?, content}
  POST   /api/configs/generate               сгенерировать .conf {name?, address, dns?,
                                             peer_public_key, preshared_key?, endpoint,
                                             allowed_ips?, persistent_keepalive?}
  DELETE /api/configs/<name>                 удалить .conf
  GET    /api/server                         состояние WireGuard-сервера и пиров
  POST   /api/server                         создать/обновить настройки сервера
  GET    /api/server/config                  скачать .conf сервера (с ключами)
  POST   /api/server/peers                   добавить пира {name, allowed_ip?,
                                             preshared_key?, use_preshared_key?,
                                             persistent_keepalive?}
  DELETE /api/server/peers/<id>              удалить пира
  GET    /api/server/peers/<id>/config       скачать .conf пира (с ключами)
  POST   /api/server/peers/<id>/publish      сохранить .conf пира в конфиги роутеров
  GET    /api/routers/<id>/interfaces[?type=] интерфейсы роутера
  POST   /api/actions/add-wg                 {router: "all"|<id>, config, interface_name?}
  POST   /api/actions/delete-wg              {router: "all"|<id>, interface_id}

Зависимостей Python нет — только stdlib (как у status_page).
"""

import base64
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
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

#------------------------------------Настройки------------------------------------

APP_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("KEENETIC_DATA_DIR", "/data"))
WG_DIR = DATA_DIR / "wg"
WG_SERVER_DIR = DATA_DIR / "wg-server"
WG_SERVER_FILE = WG_SERVER_DIR / "server.json"
TMP_DIR = DATA_DIR / "tmp"
CACHE_DIR = DATA_DIR / "gokeenapi"
ROUTERS_FILE = DATA_DIR / "routers.json"

GOKEENAPI_BIN = os.environ.get("GOKEENAPI_BIN", "gokeenapi")
UI_USER = os.environ.get("KEENETIC_UI_USER", "")
UI_PASSWORD = os.environ.get("KEENETIC_UI_PASSWORD", "")
BIND_ADDRESS = os.environ.get("KEENETIC_UI_BIND", "0.0.0.0")
BIND_PORT = int(os.environ.get("KEENETIC_UI_PORT", "8080"))

MAX_BODY_BYTES = 256 * 1024
MAX_CONF_BYTES = 128 * 1024
# Таймауты gokeenapi: add-awg ждёт поднятия интерфейса до 60 с.
TIMEOUT_SHORT = 45
TIMEOUT_ADD_WG = 120

CONF_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
INTERFACE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_./-]{0,63}$")
INTERFACE_TYPE_RE = re.compile(r"^[A-Za-z0-9]{1,32}$")
PEER_ID_RE = re.compile(r"^[0-9a-f]{12}$")
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
IFACE_LINE_RE = re.compile(r"Interface '([^']+)':")

# Все операции с роутерами (и cookie-кэш gokeenapi) — строго по одной.
OP_LOCK = threading.Lock()
STATE_LOCK = threading.Lock()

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
        (WG_DIR, 0o700),
        (WG_SERVER_DIR, 0o700),
        (TMP_DIR, 0o700),
        (CACHE_DIR, 0o700),
    ):
        path.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(path, mode)
        except OSError:
            pass
    if not ROUTERS_FILE.exists():
        save_routers([])


def load_routers():
    try:
        raw = ROUTERS_FILE.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        log.error("Повреждён %s — считаю список роутеров пустым", ROUTERS_FILE)
        return []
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
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({"routers": routers}, ensure_ascii=False, indent=2) + "\n"
    fd, tmp_path = tempfile.mkstemp(prefix=".routers-", suffix=".json", dir=str(DATA_DIR))
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
        os.replace(tmp_path, ROUTERS_FILE)
        os.chmod(ROUTERS_FILE, 0o600)
    finally:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)


def public_router(router):
    return {
        "id": router["id"],
        "name": router.get("name") or router["ip"],
        "ip": router["ip"],
        "login": router.get("login", ""),
        "created": router.get("created", ""),
    }


#------------------------------------WireGuard-конфиги------------------------------------

def normalize_conf_name(name):
    value = (name or "").strip()
    if value.lower().endswith(".conf"):
        value = value[:-5]
    if not value:
        raise ApiError(400, "Укажите имя WireGuard-конфига")
    if not CONF_NAME_RE.match(value):
        raise ApiError(
            400,
            "Недопустимое имя конфига: разрешены латиница, цифры, точка, дефис "
            "и подчёркивание (до 64 символов)",
        )
    return value


def parse_wg_sections(text):
    """Разбирает .conf на секции: [{'type': 'interface', 'values': {...}}, ...]."""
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


def summarize_wg_conf(text):
    """Краткая сводка для UI: без PrivateKey/PresharedKey и прочих секретов.

    Публичный ключ клиента (производный от PrivateKey) показывается, чтобы
    администратор мог добавить его в [Peer] на VPN-сервере.
    """
    sections = parse_wg_sections(text)
    iface = next((s for s in sections if s["type"] == "interface"), {"values": {}})
    peers = [s["values"] for s in sections if s["type"] == "peer"]
    public_key = ""
    try:
        private_raw, _ = decode_wg_key(iface["values"].get("privatekey", ""))
        public_key = encode_wg_key(wg_public_key(private_raw))
    except ValueError:
        pass
    summary = {
        "address": iface["values"].get("address", ""),
        "dns": iface["values"].get("dns", ""),
        "public_key": public_key,
        "endpoints": [p.get("endpoint", "") for p in peers if p.get("endpoint")],
        "allowed_ips": [p.get("allowedips", "") for p in peers if p.get("allowedips")],
        "peers": len(peers),
    }
    return summary


#------------------------------------Генерация ключей WireGuard------------------------------------
# Curve25519/X25519 на чистом Python: WireGuard-ключи — это 32-байтовые скаляры
# и точки Curve25519, публичный ключ = X25519(private, basepoint).

X25519_P = 2**255 - 19
X25519_A24 = 121665
X25519_BASEPOINT = bytes([9]) + bytes(31)
WG_KEY_B64_RE = re.compile(r"^[A-Za-z0-9+/]{43}=$")


def encode_wg_key(raw):
    return base64.b64encode(raw).decode("ascii")


def decode_wg_key(value):
    """Проверяет base64-ключ WireGuard (32 байта). Возвращает (bytes, base64)."""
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
    """Скалярное умножение X25519 (RFC 7748) на чистом Python."""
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
    """Возвращает (private_raw, public_raw) — private уже с зажимом (clamp)."""
    private_raw = bytearray(os.urandom(32))
    private_raw[0] &= 248
    private_raw[31] = (private_raw[31] & 127) | 64
    private_raw = bytes(private_raw)
    return private_raw, x25519(private_raw, X25519_BASEPOINT)


def wg_public_key(private_raw):
    return x25519(private_raw, X25519_BASEPOINT)


def list_configs():
    configs = []
    if not WG_DIR.is_dir():
        return configs
    for path in sorted(WG_DIR.glob("*.conf")):
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
            summary = summarize_wg_conf(text)
            stat = path.stat()
        except OSError:
            continue
        configs.append(
            {
                "name": path.stem,
                "filename": path.name,
                "size": stat.st_size,
                "modified": parse_iso_mtime(path),
                **summary,
            }
        )
    return configs


def save_conf_file(name, text):
    """Атомарно сохраняет конфиг с правами 0600. Вызывать под STATE_LOCK."""
    path = WG_DIR / f"{name}.conf"
    if path.exists():
        raise ApiError(409, f"Конфиг «{name}» уже существует")
    fd, tmp_path = tempfile.mkstemp(prefix=".conf-", suffix=".conf", dir=str(WG_DIR))
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp_path, path)
        os.chmod(path, 0o600)
    finally:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
    return path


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


HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$"
)


def split_csv(value, label, max_items=16):
    text = str(value or "").strip()
    if any(ch in text for ch in "\r\n"):
        raise ApiError(400, f"Недопустимый перевод строки в поле {label}")
    items = [part.strip() for part in text.split(",")]
    items = [part for part in items if part]
    if len(items) > max_items:
        raise ApiError(400, f"Слишком много значений в поле {label} (максимум {max_items})")
    return items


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


def normalize_wg_dns(value):
    items = split_csv(value, "DNS", max_items=8)
    result = []
    for item in items:
        try:
            result.append(str(ipaddress.ip_address(item)))
        except ValueError:
            raise ApiError(400, f"Некорректный DNS-адрес: {item}")
    return ", ".join(result)


def normalize_wg_allowed_ips(value):
    items = split_csv(value, "AllowedIPs", max_items=64)
    if not items:
        items = ["0.0.0.0/0", "::/0"]
    result = []
    for item in items:
        try:
            result.append(str(ipaddress.ip_network(item, strict=False)))
        except ValueError:
            raise ApiError(400, f"Некорректный AllowedIPs: {item}")
    return ", ".join(result)


def build_generated_conf(data):
    """Валидирует параметры и собирает текст нового WireGuard-конфига."""
    for field in ("peer_public_key", "preshared_key", "endpoint", "address", "dns", "allowed_ips"):
        value = data.get(field)
        if value is not None and not isinstance(value, str):
            raise ApiError(400, f"Поле {field} должно быть строкой")

    address = normalize_wg_address(data.get("address"))
    dns = normalize_wg_dns(data.get("dns"))
    allowed_ips = normalize_wg_allowed_ips(data.get("allowed_ips"))
    endpoint = normalize_endpoint(data.get("endpoint"))

    try:
        _, peer_public_key = decode_wg_key(data.get("peer_public_key"))
    except ValueError:
        raise ApiError(400, "PublicKey сервера — некорректный base64-ключ (32 байта)")

    preshared_key = ""
    raw_psk = data.get("preshared_key")
    if raw_psk:
        try:
            _, preshared_key = decode_wg_key(raw_psk)
        except ValueError:
            raise ApiError(400, "PresharedKey — некорректный base64-ключ (32 байта)")

    keepalive = parse_keepalive(data.get("persistent_keepalive"), 25)

    private_raw, public_raw = generate_wg_keypair()
    lines = [
        "[Interface]",
        f"PrivateKey = {encode_wg_key(private_raw)}",
        f"Address = {address}",
    ]
    if dns:
        lines.append(f"DNS = {dns}")
    lines += ["", "[Peer]", f"PublicKey = {peer_public_key}"]
    if preshared_key:
        lines.append(f"PresharedKey = {preshared_key}")
    lines += [
        f"AllowedIPs = {allowed_ips}",
        f"Endpoint = {endpoint}",
    ]
    if keepalive:
        lines.append(f"PersistentKeepalive = {keepalive}")
    return "\n".join(lines) + "\n"


def conf_path(name):
    normalized = normalize_conf_name(name)
    path = WG_DIR / f"{normalized}.conf"
    if not path.is_file():
        raise ApiError(404, f"WireGuard-конфиг «{normalized}» не найден")
    return path


#------------------------------------WireGuard-сервер------------------------------------

def normalize_name_field(value, label, default=None):
    raw = str(value or "").strip()
    if not raw:
        if default is not None:
            return default
        raise ApiError(400, f"Укажите имя {label}")
    if not CONF_NAME_RE.match(raw):
        raise ApiError(
            400,
            f"Недопустимое имя {label}: разрешены латиница, цифры, точка, дефис "
            "и подчёркивание (до 64 символов)",
        )
    return raw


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


def normalize_peer_allowed_ip(value, server, skip_peer_id=None):
    """Возвращает IPv4/32 пира; при пустом значении выделяет следующий адрес."""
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


def load_server():
    try:
        raw = WG_SERVER_FILE.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        log.error("Повреждён %s — считаю сервер не настроенным", WG_SERVER_FILE)
        return None
    required = (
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
    if not isinstance(data, dict) or any(key not in data for key in required):
        log.error("Некорректная структура %s", WG_SERVER_FILE)
        return None
    if not isinstance(data.get("peers"), list):
        return None
    return data


def save_server(server):
    WG_SERVER_DIR.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(WG_SERVER_DIR, 0o700)
    except OSError:
        pass
    payload = json.dumps(server, ensure_ascii=False, indent=2) + "\n"
    fd, tmp_path = tempfile.mkstemp(prefix=".server-", suffix=".json", dir=str(WG_SERVER_DIR))
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
        os.replace(tmp_path, WG_SERVER_FILE)
        os.chmod(WG_SERVER_FILE, 0o600)
    finally:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)


def public_peer(peer):
    return {
        "id": peer.get("id", ""),
        "name": peer.get("name", ""),
        "allowed_ip": peer.get("allowed_ip", ""),
        "public_key": peer.get("public_key", ""),
        "has_preshared_key": bool(peer.get("preshared_key")),
        "persistent_keepalive": peer.get("persistent_keepalive", 25),
        "created": peer.get("created", ""),
    }


def public_server(server):
    return {
        "name": server["name"],
        "address": server["address"],
        "listen_port": server["listen_port"],
        "endpoint": server["endpoint"],
        "dns": server["dns"],
        "allowed_ips": server["allowed_ips"],
        "public_key": server["public_key"],
        "created": server.get("created", ""),
        "updated": server.get("updated", ""),
        "config_filename": f"{server['name']}.conf",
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
    if server.get("dns"):
        lines.append(f"DNS = {server['dns']}")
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


def apply_server_settings(data, existing=None):
    default_name = existing["name"] if existing is not None else "wg0"
    name = normalize_name_field(data.get("name"), "сервера", default_name)
    address = normalize_server_address(data.get("address"))
    listen_port = normalize_listen_port(data.get("listen_port"))
    endpoint = normalize_endpoint(data.get("endpoint"))
    dns = normalize_wg_dns(data.get("dns"))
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
        }

    updated = dict(existing)
    updated.update(
        {
            "name": name,
            "address": address,
            "listen_port": listen_port,
            "endpoint": endpoint,
            "dns": dns,
            "allowed_ips": allowed_ips,
            "updated": timestamp,
        }
    )
    return updated


def add_peer_to_server(server, data):
    name = normalize_name_field(data.get("name"), "пира")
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
    return peer


#------------------------------------gokeenapi------------------------------------

def sanitize_output(text, password=None):
    """Убирает ANSI-последовательности/спиннер и пароль из вывода gokeenapi."""
    value = ANSI_RE.sub("", text or "")
    value = value.replace("\r", "\n")
    value = "".join(ch for ch in value if ch in "\n\t" or ord(ch) >= 32)
    if password:
        value = value.replace(password, "***")
    lines = []
    for line in value.splitlines():
        stripped = line.rstrip()
        if stripped == "" and (not lines or lines[-1] == ""):
            continue
        lines.append(stripped)
    result = "\n".join(lines).strip()
    if len(result) > 6000:
        result = result[:6000] + "\n… (вывод сокращён)"
    return result


def invoke_gokeenapi(router, args, timeout=TIMEOUT_SHORT):
    """Запускает gokeenapi для роутера. Возвращает (returncode, очищенный вывод)."""
    ensure_dirs()
    workdir = Path(tempfile.mkdtemp(prefix="gokeenapi-", dir=str(TMP_DIR)))
    try:
        cfg_path = workdir / "config.yaml"
        # URL в JSON-строке — валидная YAML-строка; логин/пароль идут через env.
        cfg_path.write_text(
            "keenetic:\n"
            f"  url: {json.dumps(router['url'])}\n"
            f"  timeout: {TIMEOUT_SHORT}s\n"
            f"dataDir: {json.dumps(str(CACHE_DIR))}\n",
            encoding="utf-8",
        )
        os.chmod(cfg_path, 0o600)
        env = os.environ.copy()
        env["GOKEENAPI_KEENETIC_LOGIN"] = router["login"]
        env["GOKEENAPI_KEENETIC_PASSWORD"] = router["password"]
        env["NO_COLOR"] = "1"
        env["TERM"] = "dumb"
        cmd = [GOKEENAPI_BIN, "--config", str(cfg_path), *args]
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
            cwd=str(workdir),
        )
        output = sanitize_output(
            (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else ""),
            router["password"],
        )
        return proc.returncode, output
    except subprocess.TimeoutExpired:
        return 124, f"Таймаут операции gokeenapi ({timeout} с)"
    except FileNotFoundError:
        return 127, f"Бинарник gokeenapi не найден ({GOKEENAPI_BIN})"
    except OSError as exc:
        return 1, f"Не удалось запустить gokeenapi: {exc}"
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def resolve_targets(target):
    if not isinstance(target, str) or not target.strip():
        raise ApiError(400, "Не выбран роутер (укажите id роутера или 'all')")
    target = target.strip()
    routers = load_routers()
    if target == "all":
        if not routers:
            raise ApiError(400, "Нет добавленных роутеров")
        return routers
    router = next((r for r in routers if r["id"] == target), None)
    if router is None:
        raise ApiError(404, "Роутер не найден")
    return [router]


def apply_to_routers(targets, action):
    """Выполняет action(router) для каждого роутера. Возвращает список результатов."""
    results = []
    with OP_LOCK:
        for router in targets:
            try:
                result = action(router)
            except Exception as exc:  # noqa: BLE001 — изоляция ошибок по роутерам
                log.exception("Ошибка операции на роутере %s", router["ip"])
                result = {"ok": False, "exit_code": 1, "output": str(exc)}
            results.append(
                {
                    "router_id": router["id"],
                    "router_name": router.get("name") or router["ip"],
                    "router_ip": router["ip"],
                    **result,
                }
            )
    return results


#------------------------------------HTTP-сервер------------------------------------

STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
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
    server_version = "KeeneticManager/1.0"
    protocol_version = "HTTP/1.1"

    #------------------------------------Служебные методы------------------------------------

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

    def _read_json(self):
        length_raw = self.headers.get("Content-Length")
        try:
            length = int(length_raw or "0")
        except ValueError:
            raise ApiError(400, "Некорректный Content-Length")
        if length <= 0:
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

    #------------------------------------Маршрутизация------------------------------------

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

        # Docker HEALTHCHECK — без аутентификации и без обращения к роутерам.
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
            with STATE_LOCK:
                routers = [public_router(r) for r in load_routers()]
                configs = list_configs()
            self._json(200, {"routers": routers, "configs": configs})
            return

        if method == "GET" and path == "/api/server":
            self._get_server()
            return

        if method == "POST" and path == "/api/server":
            self._save_server()
            return

        if method == "GET" and path == "/api/server/config":
            self._download_server_config()
            return

        if method == "POST" and path == "/api/server/peers":
            self._add_peer()
            return

        if path.startswith("/api/server/peers/"):
            rest = path[len("/api/server/peers/"):]
            parts = rest.split("/")
            peer_id = unquote(parts[0]) if parts and parts[0] else ""
            if len(parts) == 1 and method == "DELETE":
                self._delete_peer(peer_id)
                return
            if len(parts) == 2 and parts[1] == "config" and method == "GET":
                self._download_peer_config(peer_id)
                return
            if len(parts) == 2 and parts[1] == "publish" and method == "POST":
                self._publish_peer_config(peer_id)
                return

        if method == "POST" and path == "/api/routers":
            self._add_router()
            return

        if method == "DELETE" and path.startswith("/api/routers/"):
            rest = path[len("/api/routers/"):]
            router_id = unquote(rest)
            if router_id and "/" not in router_id:
                self._delete_router(router_id)
                return

        if method == "POST" and path == "/api/configs":
            self._upload_config()
            return

        if method == "POST" and path == "/api/configs/generate":
            self._generate_config()
            return

        if method == "DELETE" and path.startswith("/api/configs/"):
            rest = path[len("/api/configs/"):]
            if rest and "/" not in rest:
                self._delete_config(unquote(rest))
                return

        if method == "GET" and path.startswith("/api/routers/") and path.endswith("/interfaces"):
            router_id = unquote(path[len("/api/routers/"):-len("/interfaces")])
            if router_id and "/" not in router_id:
                self._router_interfaces(router_id, query)
                return

        if method == "POST" and path == "/api/actions/add-wg":
            self._action_add_wg()
            return

        if method == "POST" and path == "/api/actions/delete-wg":
            self._action_delete_wg()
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
        self._send(200, body, content_type, headers)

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

        name = str(data.get("name") or "").strip() or ip
        if len(name) > 80:
            raise ApiError(400, "Имя роутера — не длиннее 80 символов")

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

    def _delete_router(self, router_id):
        with STATE_LOCK:
            routers = load_routers()
            target = next((r for r in routers if r["id"] == router_id), None)
            if target is None:
                raise ApiError(404, "Роутер не найден")
            routers = [r for r in routers if r["id"] != router_id]
            save_routers(routers)
        log.info("Удалён роутер %s (%s)", target.get("name") or target["ip"], target["ip"])
        self._json(200, {"ok": True})

    def _router_interfaces(self, router_id, query):
        with STATE_LOCK:
            router = next((r for r in load_routers() if r["id"] == router_id), None)
        if router is None:
            raise ApiError(404, "Роутер не найден")
        iface_type = (query.get("type") or ["Wireguard"])[0]
        if not INTERFACE_TYPE_RE.match(iface_type):
            raise ApiError(400, "Некорректный тип интерфейса")
        with OP_LOCK:
            rc, output = invoke_gokeenapi(
                router, ["show-interfaces", "--type", iface_type], timeout=TIMEOUT_SHORT
            )
        interfaces = list(dict.fromkeys(IFACE_LINE_RE.findall(output)))
        self._json(
            200,
            {
                "ok": rc == 0,
                "exit_code": rc,
                "type": iface_type,
                "interfaces": interfaces,
                "output": output,
            },
        )

    #------------------------------------WireGuard-сервер------------------------------------

    def _get_server(self):
        with STATE_LOCK:
            server = load_server()
        self._json(
            200,
            {
                "configured": server is not None,
                "server": public_server(server) if server is not None else None,
            },
        )

    def _save_server(self):
        data = self._read_json()
        with STATE_LOCK:
            existing = load_server()
            server = apply_server_settings(data, existing)
            save_server(server)
        log.info("%s WireGuard-сервер %s", "Обновлён" if existing else "Создан", server["name"])
        self._json(201 if existing is None else 200, {"server": public_server(server)})

    def _download_server_config(self):
        with STATE_LOCK:
            server = load_server()
        if server is None:
            raise ApiError(404, "WireGuard-сервер не настроен")
        filename = f"{server['name']}.conf"
        self._send(
            200,
            build_server_conf(server),
            "text/plain; charset=utf-8",
            {
                "Cache-Control": "no-store",
                "Content-Disposition": f'attachment; filename="{filename}"',
            },
        )

    def _add_peer(self):
        data = self._read_json()
        with STATE_LOCK:
            server = load_server()
            if server is None:
                raise ApiError(400, "Сначала создайте WireGuard-сервер")
            peer = add_peer_to_server(server, data)
            save_server(server)
        log.info("Добавлен пир %s (%s) на сервер %s", peer["name"], peer["allowed_ip"], server["name"])
        self._json(201, {"peer": public_peer(peer), "server": public_server(server)})

    def _validate_peer_id(self, peer_id):
        if not PEER_ID_RE.match(peer_id or ""):
            raise ApiError(400, "Некорректный ID пира")

    def _delete_peer(self, peer_id):
        self._validate_peer_id(peer_id)
        with STATE_LOCK:
            server = load_server()
            if server is None:
                raise ApiError(404, "WireGuard-сервер не настроен")
            peer = find_peer(server, peer_id)
            if peer is None:
                raise ApiError(404, "Пир не найден")
            server["peers"] = [p for p in server["peers"] if p.get("id") != peer_id]
            server["updated"] = now_iso()
            save_server(server)
        log.info("Удалён пир %s (%s) с сервера %s", peer["name"], peer["allowed_ip"], server["name"])
        self._json(200, {"ok": True, "server": public_server(server)})

    def _download_peer_config(self, peer_id):
        self._validate_peer_id(peer_id)
        with STATE_LOCK:
            server = load_server()
            if server is None:
                raise ApiError(404, "WireGuard-сервер не настроен")
            peer = find_peer(server, peer_id)
            if peer is None:
                raise ApiError(404, "Пир не найден")
            content = build_peer_client_conf(server, peer)
        filename = f"{peer['name']}.conf"
        self._send(
            200,
            content,
            "text/plain; charset=utf-8",
            {
                "Cache-Control": "no-store",
                "Content-Disposition": f'attachment; filename="{filename}"',
            },
        )

    def _publish_peer_config(self, peer_id):
        self._validate_peer_id(peer_id)
        data = self._read_json()
        with STATE_LOCK:
            server = load_server()
            if server is None:
                raise ApiError(404, "WireGuard-сервер не настроен")
            peer = find_peer(server, peer_id)
            if peer is None:
                raise ApiError(404, "Пир не найден")
            raw_name = data.get("name") or peer["name"]
            name = normalize_conf_name(str(raw_name))
            content = build_peer_client_conf(server, peer)
            validate_wg_conf(content)
            path = save_conf_file(name, content)
            summary = summarize_wg_conf(content)
        log.info("Конфиг пира %s сохранён в конфиги роутеров как %s", peer["name"], name)
        self._json(
            201,
            {
                "config": {
                    "name": name,
                    "filename": f"{name}.conf",
                    "size": len(content.encode("utf-8")),
                    "modified": parse_iso_mtime(path),
                    **summary,
                }
            },
        )

    #------------------------------------WireGuard-конфиги------------------------------------

    def _upload_config(self):
        data = self._read_json()
        content = data.get("content")
        if not isinstance(content, str) or not content.strip():
            raise ApiError(400, "Файл конфигурации пуст")
        raw_bytes = content.encode("utf-8")
        if len(raw_bytes) > MAX_CONF_BYTES:
            raise ApiError(413, "Конфигурация слишком большая (максимум 128 КБ)")
        normalized = content.replace("\r\n", "\n").replace("\r", "\n")
        if not normalized.endswith("\n"):
            normalized += "\n"
        validate_wg_conf(normalized)

        raw_name = data.get("name")
        if not raw_name:
            raw_name = "wg-config"
        name = normalize_conf_name(str(raw_name))

        with STATE_LOCK:
            path = save_conf_file(name, normalized)
            summary = summarize_wg_conf(normalized)
        log.info("Загружен WireGuard-конфиг %s", name)
        self._json(
            201,
            {
                "config": {
                    "name": name,
                    "filename": f"{name}.conf",
                    "size": len(raw_bytes),
                    "modified": parse_iso_mtime(path),
                    **summary,
                }
            },
        )

    def _generate_config(self):
        data = self._read_json()
        content = build_generated_conf(data)
        if len(content.encode("utf-8")) > MAX_CONF_BYTES:
            raise ApiError(413, "Сгенерированная конфигурация слишком большая")
        validate_wg_conf(content)

        raw_name = str(data.get("name") or "").strip()
        if raw_name:
            name = normalize_conf_name(raw_name)
        else:
            name = ""
        with STATE_LOCK:
            if name:
                path = save_conf_file(name, content)
            else:
                for _ in range(16):
                    candidate = f"wg-{uuid.uuid4().hex[:8]}"
                    if not (WG_DIR / f"{candidate}.conf").exists():
                        name = candidate
                        break
                if not name:
                    raise ApiError(500, "Не удалось подобрать свободное имя конфига")
                path = save_conf_file(name, content)
            summary = summarize_wg_conf(content)
        log.info("Сгенерирован WireGuard-конфиг %s", name)
        self._json(
            201,
            {
                "config": {
                    "name": name,
                    "filename": f"{name}.conf",
                    "size": len(content.encode("utf-8")),
                    "modified": parse_iso_mtime(path),
                    **summary,
                }
            },
        )

    def _delete_config(self, raw_name):
        try:
            name = normalize_conf_name(raw_name)
        except ApiError:
            raise ApiError(400, "Некорректное имя конфига")
        with STATE_LOCK:
            path = WG_DIR / f"{name}.conf"
            if not path.is_file():
                raise ApiError(404, f"WireGuard-конфиг «{name}» не найден")
            path.unlink()
        log.info("Удалён WireGuard-конфиг %s", name)
        self._json(200, {"ok": True})

    #------------------------------------Действия------------------------------------

    def _action_add_wg(self):
        data = self._read_json()
        config_name = normalize_conf_name(str(data.get("config") or ""))
        interface_name = str(data.get("interface_name") or "").strip()
        if interface_name and not CONF_NAME_RE.match(interface_name):
            raise ApiError(
                400,
                "Недопустимое имя интерфейса: латиница, цифры, точка, дефис, "
                "подчёркивание (до 64 символов)",
            )
        targets = resolve_targets(data.get("router"))
        path = conf_path(config_name)

        def action(router):
            args = ["add-awg", "--conf-file", str(path)]
            if interface_name:
                args += ["--name", interface_name]
            rc, output = invoke_gokeenapi(router, args, timeout=TIMEOUT_ADD_WG)
            return {"ok": rc == 0, "exit_code": rc, "output": output}

        results = apply_to_routers(targets, action)
        log.info(
            "add-awg config=%s интерфейс=%s роутеров=%d успешно=%d",
            config_name,
            interface_name or "(авто)",
            len(results),
            sum(1 for r in results if r["ok"]),
        )
        self._json(200, {"ok": all(r["ok"] for r in results), "results": results})

    def _action_delete_wg(self):
        data = self._read_json()
        interface_id = str(data.get("interface_id") or "").strip()
        if not interface_id:
            raise ApiError(400, "Укажите ID интерфейса, например Wireguard0")
        if not INTERFACE_ID_RE.match(interface_id):
            raise ApiError(400, "Недопустимый ID интерфейса")
        targets = resolve_targets(data.get("router"))

        def action(router):
            rc_down, out_down = invoke_gokeenapi(
                router, ["exec", "interface", interface_id, "down"], timeout=TIMEOUT_SHORT
            )
            rc_del, out_del = invoke_gokeenapi(
                router, ["exec", "no", "interface", interface_id], timeout=TIMEOUT_SHORT
            )
            parts = []
            if out_down:
                parts.append(out_down)
            if out_del and out_del != out_down:
                parts.append(out_del)
            output = "\n".join(parts)
            return {
                "ok": rc_del == 0,
                "exit_code": rc_del,
                "output": output,
            }

        results = apply_to_routers(targets, action)
        log.info(
            "delete-wg interface=%s роутеров=%d успешно=%d",
            interface_id,
            len(results),
            sum(1 for r in results if r["ok"]),
        )
        self._json(200, {"ok": all(r["ok"] for r in results), "results": results})


def main():
    if not UI_USER or not UI_PASSWORD:
        log.error("Не заданы KEENETIC_UI_USER / KEENETIC_UI_PASSWORD — запуск невозможен")
        return 1
    ensure_dirs()
    httpd = ThreadingHTTPServer((BIND_ADDRESS, BIND_PORT), Handler)
    httpd.daemon_threads = True
    log.info("Keenetic Swarm слушает %s:%s (data=%s)", BIND_ADDRESS, BIND_PORT, DATA_DIR)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
