#!/usr/bin/env python3
"""Удалённый бэкенд Keenetic Swarm для управления сервером AmneziaWG 3.1.

Скрипт устанавливается на VPN-сервер (root) и запускается по SSH из
основного приложения. Протокол — один JSON-запрос в stdin и один JSON-ответ
в stdout. Управление клиентами выполняется через manage_amneziawg.sh из
/root/awg, дополнительно бэкенд умеет редактировать AllowedIPs пиров
непосредственно в /etc/amnezia/amneziawg/awg0.conf и применять конфигурацию
к работающему интерфейсу awg0.

Зависимости — только Python 3 stdlib.
"""

import fcntl
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

AGENT_VERSION = "1.1.0"
DEFAULT_AWG_DIR = Path("/root/awg")
SERVER_CONF = Path("/etc/amnezia/amneziawg/awg0.conf")
MANAGE_NAME = "manage_amneziawg.sh"

CLIENT_NAME_RE = re.compile(r"^[a-zA-Z0-9_-]{1,63}$")
DURATION_RE = re.compile(r"^[0-9]+[hdw]$")
KEY_RE = re.compile(r"^[A-Za-z0-9+/=]{40,64}$")
SECTION_RE = re.compile(r"^\s*\[(Interface|Peer)]\s*$", re.I)
NAME_COMMENT_RE = re.compile(r"^\s*#_Name\s*=\s*(.+?)\s*$")
KV_RE = re.compile(r"^\s*([A-Za-z0-9_]+)\s*=\s*(.*?)\s*$")

MANAGE_TIMEOUT = 180


class AgentError(Exception):
    pass


def awg_dir():
    pointer = Path("/etc/amneziawg-installer.dir")
    try:
        if pointer.is_file():
            line = pointer.read_text(encoding="utf-8", errors="strict").strip()
            if line.startswith("/") and Path(line).is_dir():
                return Path(line.rstrip("/") or "/")
    except OSError:
        pass
    return DEFAULT_AWG_DIR


def manage_path():
    return awg_dir() / MANAGE_NAME


def validate_client_name(name):
    value = str(name or "")
    if not CLIENT_NAME_RE.match(value):
        raise AgentError(
            "Некорректное имя клиента: допустимы латиница, цифры, _ и - (до 63 символов)"
        )
    return value


def validate_public_key(value):
    key = str(value or "").strip()
    if not KEY_RE.match(key):
        raise AgentError("Некорректный PublicKey пира")
    return key


def normalize_allowed_ips(value):
    raw = str(value or "").strip()
    if not raw:
        raise AgentError("Список AllowedIPs не может быть пустым")
    if len(raw) > 2048:
        raise AgentError("Слишком длинный список AllowedIPs")
    tokens = [token.strip() for token in raw.replace("\n", ",").split(",")]
    tokens = [token for token in tokens if token]
    if not tokens:
        raise AgentError("Список AllowedIPs не может быть пустым")
    if len(tokens) > 64:
        raise AgentError("Слишком много записей в AllowedIPs (максимум 64)")
    normalized = []
    for token in tokens:
        if any(ch.isspace() for ch in token):
            raise AgentError(f"Некорректная запись AllowedIPs: {token!r}")
        try:
            network = ipaddress.ip_network(token, strict=False)
        except ValueError:
            raise AgentError(
                f"Некорректный CIDR в AllowedIPs: {token!r} (пример: 10.9.8.2/32)"
            )
        text = str(network)
        if text not in normalized:
            normalized.append(text)
    return ", ".join(normalized)


def parse_json_output(text):
    raw = (text or "").strip()
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass
    for line in reversed(raw.splitlines()):
        line = line.strip()
        if not line or line[0] not in "[{":
            continue
        try:
            return json.loads(line)
        except json.JSONDecodeError:
            continue
    return None


def _tail(text, limit=4000):
    value = str(text or "")
    return value[-limit:]


def run_manage(args, timeout=MANAGE_TIMEOUT):
    manage = manage_path()
    if not manage.is_file():
        raise AgentError(
            f"Скрипт управления не найден: {manage}. Установлен ли AmneziaWG 3.1 "
            "скриптом bivlked/amneziawg-installer?"
        )
    base_dir = awg_dir()
    cmd = [
        "bash",
        str(manage),
        "--json",
        "--no-color",
        "--yes",
        f"--conf-dir={base_dir}",
    ] + [str(item) for item in args]
    env = dict(os.environ)
    env["AWG_YES"] = "1"
    env["NO_COLOR"] = "1"
    try:
        proc = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=env,
        )
    except subprocess.TimeoutExpired:
        raise AgentError(
            f"manage_amneziawg.sh не завершился за {timeout} с: {' '.join(cmd[1:])}"
        )
    parsed = parse_json_output(proc.stdout)
    return {
        "rc": proc.returncode,
        "data": parsed,
        "stdout": _tail(proc.stdout, 8000),
        "stderr": _tail(proc.stderr, 8000),
    }


def manage_error_message(result):
    data = result.get("data")
    if isinstance(data, dict) and data.get("error"):
        return str(data["error"])
    if isinstance(data, dict):
        for item in data.get("results") or []:
            if isinstance(item, dict) and item.get("status") in (
                "error",
                "invalid_name",
                "not_found",
                "exists",
            ):
                return f"{item.get('name', 'клиент')}: {item.get('status')}"
    if result.get("stderr"):
        return result["stderr"].strip()[-1000:]
    if result.get("stdout"):
        return result["stdout"].strip()[-1000:]
    return f"manage_amneziawg.sh завершился с кодом {result.get('rc')}"


def result_ok(result):
    data = result.get("data")
    if isinstance(data, dict) and "ok" in data:
        return bool(data["ok"]) and result.get("rc") == 0
    return result.get("rc") == 0


def require_manage_ok(result, what="операция"):
    if result_ok(result):
        return result.get("data")
    raise AgentError(f"Не удалось выполнить {what}: {manage_error_message(result)}")


def parse_conf_peers(text):
    """Разбирает peer-секции awg0.conf, не раскрывая секреты."""
    lines = text.splitlines()
    blocks = []
    current = None
    for idx, line in enumerate(lines):
        match = SECTION_RE.match(line)
        if match:
            if current is not None:
                current["end"] = idx
                blocks.append(current)
            current = {
                "type": match.group(1).lower().rstrip("."),
                "start": idx,
                "end": len(lines),
                "lines": [],
            }
            continue
        if current is not None:
            current["lines"].append((idx, line))
    if current is not None:
        current["end"] = len(lines)
        blocks.append(current)

    peers = []
    for block in blocks:
        if block["type"] != "peer":
            continue
        peer = {
            "name": "",
            "public_key": "",
            "endpoint": "",
            "allowed_ips": "",
            "persistent_keepalive": "",
            "has_preshared_key": False,
        }
        for _, line in block["lines"]:
            name_match = NAME_COMMENT_RE.match(line)
            if name_match:
                peer["name"] = name_match.group(1).strip()
                continue
            kv = KV_RE.match(line)
            if not kv:
                continue
            key = kv.group(1).lower()
            value = kv.group(2).strip()
            if key == "publickey":
                peer["public_key"] = value
            elif key == "endpoint":
                peer["endpoint"] = value
            elif key == "allowedips":
                peer["allowed_ips"] = value
            elif key == "persistentkeepalive":
                peer["persistent_keepalive"] = value
            elif key == "presharedkey":
                peer["has_preshared_key"] = bool(value)
        peer["display_name"] = peer["name"] or (
            peer["public_key"][:16] + "…" if peer["public_key"] else "пир"
        )
        peers.append(peer)
    return peers


def parse_conf_interface(text):
    lines = text.splitlines()
    info = {
        "address": "",
        "listen_port": "",
        "mtu": "",
        "jc": "",
        "jmin": "",
        "jmax": "",
        "protocol": "",
        "content_padding_addition": "",
    }
    in_interface = False
    for line in lines:
        match = SECTION_RE.match(line)
        if match:
            in_interface = match.group(1).lower() == "interface"
            continue
        if not in_interface:
            continue
        kv = KV_RE.match(line)
        if not kv:
            continue
        key = kv.group(1).lower()
        value = kv.group(2).strip()
        if key == "address":
            info["address"] = value
        elif key == "listenport":
            info["listen_port"] = value
        elif key == "mtu":
            info["mtu"] = value
        elif key in ("jc", "jmin", "jmax"):
            info[key] = value
        elif key == "contentpaddingaddition":
            info["content_padding_addition"] = value
    return info


def read_server_conf_text():
    if not SERVER_CONF.is_file():
        raise AgentError(f"Файл конфигурации сервера не найден: {SERVER_CONF}")
    try:
        return SERVER_CONF.read_text(encoding="utf-8")
    except OSError as exc:
        raise AgentError(f"Не удалось прочитать {SERVER_CONF}: {exc}")


def find_client_conf_path(name):
    base = awg_dir()
    candidates = [base / f"{name}.conf", base / "clients" / f"{name}.conf"]
    for path in candidates:
        if path.is_file():
            return path
    return None


def find_client_vpnuri_path(name):
    base = awg_dir()
    candidates = [base / f"{name}.vpnuri", base / "clients" / f"{name}.vpnuri"]
    for path in candidates:
        if path.is_file():
            return path
    return None


class FileLock:
    def __init__(self, path, timeout=15):
        self.path = path
        self.timeout = timeout
        self.fd = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.fd = os.open(str(self.path), os.O_CREAT | os.O_RDWR, 0o600)
        deadline = time.monotonic() + self.timeout
        while True:
            try:
                fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    os.close(self.fd)
                    self.fd = None
                    raise AgentError(
                        "Не удалось получить блокировку конфигурации (выполняется другая операция)"
                    )
                time.sleep(0.2)

    def __exit__(self, exc_type, exc, tb):
        if self.fd is not None:
            try:
                fcntl.flock(self.fd, fcntl.LOCK_UN)
            finally:
                os.close(self.fd)
                self.fd = None


def atomic_write_server_conf(text):
    original_stat = SERVER_CONF.stat()
    mode = original_stat.st_mode & 0o777
    fd, tmp_path = tempfile.mkstemp(
        prefix=".awg0.conf.", suffix=".tmp", dir=str(SERVER_CONF.parent)
    )
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        os.replace(tmp_path, SERVER_CONF)
        try:
            os.chmod(SERVER_CONF, mode or 0o600)
        except OSError:
            pass
    finally:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)


def atomic_write_text(path, text):
    original_stat = path.stat()
    mode = original_stat.st_mode & 0o777
    fd, tmp_path = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        os.replace(tmp_path, path)
        try:
            os.chmod(path, mode or 0o600)
        except OSError:
            pass
    finally:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)


def apply_live_config():
    """Применяет awg0.conf к работающему интерфейсу без разрыва других пиров."""
    strip = subprocess.run(
        ["awg-quick", "strip", "awg0"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=20,
    )
    if strip.returncode == 0 and strip.stdout.strip():
        fd, tmp_path = tempfile.mkstemp(prefix="awg-syncconf-", suffix=".conf", dir="/tmp")
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(strip.stdout)
            sync = subprocess.run(
                ["awg", "syncconf", "awg0", tmp_path],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            if sync.returncode == 0:
                return True, ""
            return False, (sync.stderr or sync.stdout or "awg syncconf failed").strip()
        finally:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
    # Если awg-quick strip недоступен — перезапускаем сервис (как manage restart).
    restart = subprocess.run(
        ["systemctl", "restart", "awg-quick@awg0"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=45,
    )
    if restart.returncode == 0:
        return True, ""
    detail = (restart.stderr or restart.stdout or "systemctl restart failed").strip()
    if strip.returncode != 0:
        detail = (
            "awg-quick strip: "
            + (strip.stderr or strip.stdout or "failed").strip()
            + "; systemctl restart: "
            + detail
        )
    return False, detail


def update_peer_allowed_ips(peer_name, peer_public_key, allowed_ips):
    normalized = normalize_allowed_ips(allowed_ips)
    name = str(peer_name or "").strip()
    public_key = str(peer_public_key or "").strip()
    if public_key:
        validate_public_key(public_key)
    if not name and not public_key:
        raise AgentError("Не указан пир (имя или PublicKey)")

    lock_path = awg_dir() / ".awg_config.lock"
    with FileLock(lock_path, timeout=20):
        original = read_server_conf_text()
        lines = original.splitlines(keepends=True)
        plain_lines = [line.rstrip("\r\n") for line in lines]
        blocks = []
        current = None
        for idx, line in enumerate(plain_lines):
            match = SECTION_RE.match(line)
            if match:
                if current is not None:
                    current["end"] = idx
                    blocks.append(current)
                current = {
                    "type": match.group(1).lower().rstrip("."),
                    "start": idx,
                    "end": len(lines),
                }
        if current is not None:
            current["end"] = len(lines)
            blocks.append(current)

        matched = []
        for block in blocks:
            if block["type"] != "peer":
                continue
            block_name = ""
            block_key = ""
            allowed_indices = []
            for idx in range(block["start"] + 1, block["end"]):
                line = plain_lines[idx]
                name_match = NAME_COMMENT_RE.match(line)
                if name_match:
                    block_name = name_match.group(1).strip()
                    continue
                kv = KV_RE.match(line)
                if not kv:
                    continue
                key = kv.group(1).lower()
                if key == "publickey":
                    block_key = kv.group(2).strip()
                elif key == "allowedips":
                    allowed_indices.append(idx)
            if name and block_name == name:
                if public_key and block_key and block_key != public_key:
                    raise AgentError(
                        "Имя пира и PublicKey указывают на разные секции [Peer]"
                    )
                matched.append((block, allowed_indices))
            elif not name and public_key and block_key == public_key:
                matched.append((block, allowed_indices))
        if not matched:
            raise AgentError("Пир не найден в awg0.conf")
        if len(matched) > 1:
            raise AgentError("Найдено несколько подходящих секций [Peer] — уточните пир")
        block, allowed_indices = matched[0]
        if len(allowed_indices) > 1:
            raise AgentError("В секции [Peer] найдено несколько строк AllowedIPs")
        newline = "\n"
        if allowed_indices:
            idx = allowed_indices[0]
            lines[idx] = f"AllowedIPs = {normalized}{newline}"
        else:
            insert_at = block["end"]
            while insert_at > block["start"] + 1 and not plain_lines[insert_at - 1].strip():
                insert_at -= 1
            lines.insert(insert_at, f"AllowedIPs = {normalized}{newline}")
        updated = "".join(lines)
        atomic_write_server_conf(updated)
        ok, detail = apply_live_config()
        if not ok:
            # Возвращаем прежний файл и пытаемся привести живой интерфейс к нему.
            try:
                atomic_write_server_conf(original)
            except OSError:
                pass
            try:
                apply_live_config()
            except Exception:  # noqa: BLE001
                pass
            raise AgentError(
                f"Не удалось применить AllowedIPs к интерфейсу awg0: {detail}. "
                "Файл awg0.conf возвращён к прежнему состоянию."
            )
    return normalized


def parse_manage_clients(list_result, stats_result):
    list_data = list_result.get("data")
    stats_data = stats_result.get("data")
    list_items = list_data if isinstance(list_data, list) else []
    stats_items = stats_data if isinstance(stats_data, list) else []
    stats_by_name = {
        str(item.get("name")): item
        for item in stats_items
        if isinstance(item, dict) and item.get("name")
    }
    merged = []
    for item in list_items:
        if not isinstance(item, dict):
            continue
        entry = dict(item)
        name = str(entry.get("name") or "")
        stat = stats_by_name.get(name) or {}
        for key in ("rx", "tx", "last_handshake"):
            if key in stat:
                entry[key] = stat[key]
        if "status" in stat and not entry.get("status"):
            entry["status"] = stat["status"]
        if "status_code" in stat and not entry.get("status_code"):
            entry["status_code"] = stat["status_code"]
        conf_path = find_client_conf_path(name) if name else None
        entry["config_available"] = bool(conf_path)
        entry["vpnuri_available"] = bool(find_client_vpnuri_path(name)) if name else False
        merged.append(entry)
    # Клиенты, которых нет в list, но есть в stats (на всякий случай).
    seen = {str(item.get("name")) for item in merged}
    for item in stats_items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "")
        if not name or name in seen:
            continue
        entry = dict(item)
        entry["config_available"] = bool(find_client_conf_path(name))
        entry["vpnuri_available"] = bool(find_client_vpnuri_path(name))
        merged.append(entry)
    merged.sort(key=lambda item: str(item.get("name") or "").lower())
    return merged


def handle_probe():
    missing = []
    if not manage_path().is_file():
        missing.append(str(manage_path()))
    if not SERVER_CONF.is_file():
        missing.append(str(SERVER_CONF))
    awg_bin = shutil.which("awg")
    if not awg_bin:
        missing.append("awg (amneziawg-tools)")
    if missing:
        raise AgentError(
            "На сервере не найдена установка AmneziaWG 3.1 (amneziawg-installer): "
            + ", ".join(missing)
        )
    manage_version = ""
    try:
        text = manage_path().read_text(encoding="utf-8", errors="replace")
        match = re.search(r'^SCRIPT_VERSION="([^"]+)"', text, re.M)
        if match:
            manage_version = match.group(1)
    except OSError:
        pass
    interface = parse_conf_interface(read_server_conf_text())
    return {
        "ok": True,
        "agent_version": AGENT_VERSION,
        "hostname": socket.gethostname(),
        "manage_version": manage_version,
        "manage_path": str(manage_path()),
        "server_conf": str(SERVER_CONF),
        "awg_bin": awg_bin,
        "interface": interface,
    }


def handle_status():
    manage_path_check = manage_path()
    if not manage_path_check.is_file():
        raise AgentError(f"Скрипт управления не найден: {manage_path_check}")
    check_result = run_manage(["check"], timeout=90)
    list_result = run_manage(["list"], timeout=90)
    stats_result = run_manage(["stats"], timeout=90)

    check_data = check_result.get("data")
    if not isinstance(check_data, dict):
        check_data = {
            "ok": False,
            "error": manage_error_message(check_result),
        }
    warnings = []
    if not result_ok(check_result):
        warnings.append(
            "check: " + (check_data.get("error") or manage_error_message(check_result))
        )
    if not result_ok(list_result):
        warnings.append("list: " + manage_error_message(list_result))
    if not result_ok(stats_result):
        warnings.append("stats: " + manage_error_message(stats_result))

    clients = parse_manage_clients(list_result, stats_result)
    conf_text = read_server_conf_text()
    peers = parse_conf_peers(conf_text)
    clients_by_name = {
        str(item.get("name")): item for item in clients if item.get("name")
    }
    for peer in peers:
        client = clients_by_name.get(peer.get("name"))
        if not client:
            continue
        for key in ("status", "status_code", "rx", "tx", "last_handshake", "expires_at"):
            if key in client:
                peer[key] = client[key]
    return {
        "ok": True,
        "agent_version": AGENT_VERSION,
        "hostname": socket.gethostname(),
        "manage_version": (
            check_data.get("script_version") if isinstance(check_data, dict) else ""
        )
        or "",
        "check": check_data,
        "interface": parse_conf_interface(conf_text),
        "clients": clients,
        "peers": peers,
        "warnings": warnings,
        "fetched_at": int(time.time()),
    }


def client_config(name, kind="conf"):
    name = validate_client_name(name)
    path = find_client_conf_path(name) if kind == "conf" else find_client_vpnuri_path(name)
    if path is None:
        raise AgentError(
            f"Файл клиента {'vpn://' if kind == 'vpnuri' else '.conf'} не найден для «{name}»"
        )
    try:
        content = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise AgentError(f"Не удалось прочитать {path}: {exc}")
    if len(content.encode("utf-8")) > 256 * 1024:
        raise AgentError("Файл клиента слишком большой")
    return content


def remove_client_dns(name):
    name = validate_client_name(name)
    conf_path = find_client_conf_path(name)
    if conf_path is None:
        raise AgentError(f"Файл клиента {name}.conf не найден")
    lock_path = awg_dir() / ".awg_config.lock"
    with FileLock(lock_path, timeout=20):
        try:
            original = conf_path.read_text(encoding="utf-8")
        except OSError as exc:
            raise AgentError(f"Не удалось прочитать {conf_path}: {exc}")
        dns_re = re.compile(r"^\s*DNS\s*=", re.I)
        lines = original.splitlines(keepends=True)
        kept = []
        removed = 0
        for line in lines:
            if dns_re.match(line):
                removed += 1
                continue
            kept.append(line)
        if not removed:
            raise AgentError(f"Параметр DNS не найден в {conf_path}")
        atomic_write_text(conf_path, "".join(kept))
        removed_files = []
        for suffix in (".png", ".vpnuri", ".vpnuri.png"):
            candidate = conf_path.parent / f"{name}{suffix}"
            try:
                if candidate.exists() or candidate.is_symlink():
                    candidate.unlink()
                    removed_files.append(candidate.name)
            except OSError:
                pass
    return {
        "ok": True,
        "result": {
            "message": f"Параметр DNS удалён из конфига клиента {name}",
            "removed_lines": removed,
            "removed_files": removed_files,
        },
        "stderr": "",
    }


def handle_client_add(req):
    name = validate_client_name(req.get("name"))
    args = ["add"]
    expires = str(req.get("expires") or "").strip()
    if expires:
        if not DURATION_RE.match(expires):
            raise AgentError(
                "Некорректный срок действия: используйте формат 1h, 12h, 1d, 7d, 30d, 4w"
            )
        args.append(f"--expires={expires}")
    allowed_ips = str(req.get("allowed_ips") or "").strip()
    if allowed_ips:
        normalized = normalize_allowed_ips(allowed_ips)
        args.append(f"--allowed-ips={normalized}")
    psk = req.get("psk")
    if psk is True:
        args.append("--psk")
    elif psk is False:
        args.append("--no-psk")
    args.append(name)
    result = run_manage(args)
    data = require_manage_ok(result, f"добавление клиента {name}")
    return {"ok": True, "result": data, "stderr": result.get("stderr", "")}


def handle_client_remove(req):
    name = validate_client_name(req.get("name"))
    result = run_manage(["remove", name])
    data = require_manage_ok(result, f"удаление клиента {name}")
    return {"ok": True, "result": data, "stderr": result.get("stderr", "")}


def handle_client_regen(req):
    name = validate_client_name(req.get("name"))
    result = run_manage(["regen", name])
    data = require_manage_ok(result, f"перегенерацию клиента {name}")
    return {"ok": True, "result": data, "stderr": result.get("stderr", "")}


def handle_client_rename(req):
    old = validate_client_name(req.get("old_name"))
    new = validate_client_name(req.get("new_name"))
    result = run_manage(["rename", old, new])
    data = require_manage_ok(result, f"переименование клиента {old}")
    return {"ok": True, "result": data, "stderr": result.get("stderr", "")}


def handle_client_expiry(req):
    name = validate_client_name(req.get("name"))
    action = str(req.get("action") or "show").strip()
    if action not in ("show", "set", "extend", "clear"):
        raise AgentError("Допустимые действия срока: show, set, extend, clear")
    args = ["expiry", name, action]
    if action in ("set", "extend"):
        duration = str(req.get("duration") or "").strip()
        if not DURATION_RE.match(duration):
            raise AgentError(
                "Укажите срок действия: 1h, 12h, 1d, 7d, 30d или 4w"
            )
        args.append(duration)
    result = run_manage(args)
    data = require_manage_ok(result, f"изменение срока клиента {name}")
    return {"ok": True, "result": data, "stderr": result.get("stderr", "")}


def handle_client_modify(req):
    name = validate_client_name(req.get("name"))
    param = str(req.get("param") or "").strip()
    if param not in ("DNS", "Endpoint", "AllowedIPs", "PersistentKeepalive"):
        raise AgentError(
            "Допустимые параметры для изменения: DNS, Endpoint, AllowedIPs, PersistentKeepalive"
        )
    value = str(req.get("value") or "").strip()
    if not value:
        if param == "DNS":
            return remove_client_dns(name)
        raise AgentError("Значение параметра не может быть пустым")
    if len(value) > 1024 or any(ch in value for ch in "\r\n"):
        raise AgentError("Некорректное значение параметра")
    if param == "AllowedIPs":
        value = normalize_allowed_ips(value)
    result = run_manage(["modify", name, param, value])
    data = require_manage_ok(result, f"изменение {param} клиента {name}")
    return {"ok": True, "result": data, "stderr": result.get("stderr", "")}


def handle_restart():
    result = run_manage(["restart"], timeout=90)
    data = require_manage_ok(result, "перезапуск сервиса AmneziaWG")
    return {"ok": True, "result": data, "stderr": result.get("stderr", "")}


def handle_port(req):
    try:
        port = int(req.get("port"))
    except (TypeError, ValueError):
        raise AgentError("Некорректный номер порта")
    if not 1 <= port <= 65535:
        raise AgentError("Порт должен быть в диапазоне 1–65535")
    result = run_manage(["port", str(port)], timeout=180)
    data = require_manage_ok(result, f"смену порта на {port}")
    return {"ok": True, "result": data, "stderr": result.get("stderr", "")}


def handle_exit_ip(req):
    value = str(req.get("value") or "").strip()
    if value != "off":
        try:
            parsed = ipaddress.ip_address(value)
        except ValueError:
            raise AgentError("Укажите IPv4-адрес выхода или off")
        if parsed.version != 4:
            raise AgentError("Поддерживается только IPv4-адрес выхода или off")
        value = str(parsed)
    result = run_manage(["exit-ip", value], timeout=120)
    data = require_manage_ok(result, "изменение адреса выхода")
    return {"ok": True, "result": data, "stderr": result.get("stderr", "")}


def handle_block_ru(req):
    action = str(req.get("action") or "status").strip()
    if action not in ("status", "on", "off", "update"):
        raise AgentError("Допустимые действия block-ru: status, on, off, update")
    result = run_manage(["block-ru", action], timeout=300)
    data = require_manage_ok(result, f"block-ru {action}")
    return {"ok": True, "result": data, "stderr": result.get("stderr", "")}


def handle_backup():
    result = run_manage(["backup"], timeout=180)
    data = require_manage_ok(result, "резервное копирование")
    return {"ok": True, "result": data, "stderr": result.get("stderr", "")}


def dispatch(req):
    command = str(req.get("command") or "").strip()
    if command == "probe":
        return handle_probe()
    if command == "status":
        return handle_status()
    if command == "client_config":
        name = validate_client_name(req.get("name"))
        kind = "vpnuri" if req.get("kind") == "vpnuri" else "conf"
        content = client_config(name, kind)
        suffix = "vpnuri" if kind == "vpnuri" else "conf"
        return {
            "ok": True,
            "name": name,
            "filename": f"{name}.{suffix}",
            "content": content,
        }
    if command == "client_add":
        return handle_client_add(req)
    if command == "client_remove":
        return handle_client_remove(req)
    if command == "client_regen":
        return handle_client_regen(req)
    if command == "client_rename":
        return handle_client_rename(req)
    if command == "client_expiry":
        return handle_client_expiry(req)
    if command == "client_modify":
        return handle_client_modify(req)
    if command == "client_dns_remove":
        return remove_client_dns(req.get("name"))
    if command == "restart":
        return handle_restart()
    if command == "port":
        return handle_port(req)
    if command == "exit_ip":
        return handle_exit_ip(req)
    if command == "block_ru":
        return handle_block_ru(req)
    if command == "backup":
        return handle_backup()
    if command == "peer_allowed_ips":
        name = str(req.get("peer_name") or "").strip()
        public_key = str(req.get("peer_public_key") or "").strip()
        normalized = update_peer_allowed_ips(
            name, public_key, req.get("allowed_ips")
        )
        return {
            "ok": True,
            "peer_name": name,
            "peer_public_key": public_key,
            "allowed_ips": normalized,
            "message": f"AllowedIPs пира обновлён и применён: {normalized}",
        }
    raise AgentError(f"Неизвестная команда: {command or '(пусто)'}")


def main():
    try:
        raw = sys.stdin.read()
        if not raw.strip():
            raise AgentError("Пустое тело запроса")
        try:
            req = json.loads(raw)
        except json.JSONDecodeError:
            raise AgentError("Некорректный JSON запроса")
        if not isinstance(req, dict):
            raise AgentError("Ожидался JSON-объект")
        response = dispatch(req)
    except AgentError as exc:
        response = {"ok": False, "error": str(exc)}
    except Exception as exc:  # noqa: BLE001
        response = {"ok": False, "error": f"Внутренняя ошибка бэкенда: {exc}"}
    sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
    sys.stdout.flush()
    return 0 if response.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
