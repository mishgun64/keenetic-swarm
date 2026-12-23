# Keenetic Swarm — веб-интерфейс управления роутерами Keenetic через gokeenapi.
#
# Бинарник gokeenapi берётся из официального образа (pinned version), чтобы
# не собирать Go-проект у себя и не зависеть от релизов на GitHub при сборке.
# Приложение — чистый Python stdlib (без pip-зависимостей), образ собирается
# локально на control_node (pull_policy: never в docker-compose.yml).

ARG GOKEENAPI_IMAGE=noksa/gokeenapi:1.7.2
FROM ${GOKEENAPI_IMAGE} AS gokeenapi

FROM python:3.12-slim-bookworm

WORKDIR /app

COPY --from=gokeenapi /opt/gokeenapi/gokeenapi /usr/local/bin/gokeenapi
RUN chmod 0755 /usr/local/bin/gokeenapi

# SSH-клиент нужен для управления удалёнными серверами AmneziaWG 3.1
# (бэкенд awg_agent.py устанавливается на VPN-сервер по SSH).
RUN apt-get update \
    && apt-get install -y --no-install-recommends openssh-client \
    && rm -rf /var/lib/apt/lists/*

# OpenSSH-клиент вызывает getpwuid(getuid()); если UID 1000 отсутствует в
# /etc/passwd, ssh падает с "No user exists for uid 1000". Создаём запись для
# UID/GID контейнера (роль keenetic/config запускает контейнер как 1000:1000).
RUN (getent group 1000 || groupadd --gid 1000 keenetic) \
    && (getent passwd 1000 || useradd --uid 1000 --gid 1000 --home-dir /tmp --no-create-home --shell /usr/sbin/nologin keenetic)

COPY app.py awg_agent.py index.html app.js theme.js qrcode.js style.css ./

ENV PYTHONUNBUFFERED=1 \
    HOME=/tmp \
    TZ=Europe/Moscow \
    KEENETIC_UI_BIND=0.0.0.0 \
    KEENETIC_UI_PORT=8080 \
    KEENETIC_DATA_DIR=/data \
    GOKEENAPI_BIN=/usr/local/bin/gokeenapi

EXPOSE 8080

# UID/GID совпадают с keenetic_uid/gid и владельцем data-каталога в роли.
USER 1000:1000

# /healthz не требует авторизации и не обращается к роутерам.
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz')" || exit 1

CMD ["python3", "app.py"]
