#!/bin/sh
set -eu

# Python ждёт готовности MinIO и создаёт только два учебных бакета.
python3 -m app.s3_backend

umask 077
printf '%s:%s\n' "$LAB_ACCESS_KEY" "$LAB_SECRET_KEY" > /run/lab8-s3fs.passwd
chmod 600 /run/lab8-s3fs.passwd

# s3fs работает в том же контейнере, где будет запущено приложение.
# Это устраняет проблему распространения FUSE mount между контейнерами.
s3fs "$LAB_WARM_BUCKET" /data/warm -f \
    -o passwd_file=/run/lab8-s3fs.passwd \
    -o url="$LAB_S3_ENDPOINT" \
    -o use_path_request_style \
    -o endpoint=us-east-1 \
    -o stat_cache_expire=1 &
PID=$!

cleanup() {
    trap - EXIT INT TERM
    if mountpoint -q /data/warm; then
        fusermount -u /data/warm || true
    fi
    if kill -0 "$PID" 2>/dev/null; then
        kill "$PID" 2>/dev/null || true
        wait "$PID" 2>/dev/null || true
    fi
}
trap cleanup EXIT
trap 'exit 0' INT TERM

# Если процесс завершился или точка не появилась, не запускаем демонстрацию.
i=0
while ! mountpoint -q /data/warm; do
    if ! kill -0 "$PID" 2>/dev/null; then
        echo "ERROR: s3fs exited before mounting" >&2
        exit 1
    fi
    i=$((i + 1))
    if [ "$i" -ge 30 ]; then
        echo "ERROR: WARM mount timeout" >&2
        exit 1
    fi
    sleep 1
done
echo "WARM_READY: /data/warm is mounted"
wait "$PID"
