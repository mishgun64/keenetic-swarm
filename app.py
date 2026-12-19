#!/usr/bin/env python3
"""Keenetic Swarm — веб-интерфейс управления роутерами Keenetic через gokeenapi.

Возможности:
  * добавление роутеров по IP (логин/пароль администратора Keenetic);
  * хранилище WireGuard-конфигов (.conf) в data-каталоге LXC;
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
  DELETE /api/configs/<name>                 удалить .conf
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
    """Краткая сводка для UI: без PrivateKey/PresharedKey и прочих секретов."""
    sections = parse_wg_sections(text)
    iface = next((s for s in sections if s["type"] == "interface"), {"values": {}})
    peers = [s["values"] for s in sections if s["type"] == "peer"]
    summary = {
        "address": iface["values"].get("address", ""),
        "dns": iface["values"].get("dns", ""),
        "endpoints": [p.get("endpoint", "") for p in peers if p.get("endpoint")],
        "allowed_ips": [p.get("allowedips", "") for p in peers if p.get("allowedips")],
        "peers": len(peers),
    }
    return summary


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


def conf_path(name):
    normalized = normalize_conf_name(name)
    path = WG_DIR / f"{normalized}.conf"
    if not path.is_file():
        raise ApiError(404, f"WireGuard-конфиг «{normalized}» не найден")
    return path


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
            path = WG_DIR / f"{name}.conf"
            if path.exists():
                raise ApiError(409, f"Конфиг «{name}» уже существует")
            fd, tmp_path = tempfile.mkstemp(prefix=".upload-", suffix=".conf", dir=str(WG_DIR))
            try:
                os.fchmod(fd, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(normalized)
                os.replace(tmp_path, path)
                os.chmod(path, 0o600)
            finally:
                if os.path.exists(tmp_path):
                    os.unlink(tmp_path)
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
