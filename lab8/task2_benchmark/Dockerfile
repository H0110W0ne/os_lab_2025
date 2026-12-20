# MinIO CE: официальный выпуск, содержащий исправление безопасности 2025-10-15.
FROM golang:1.24.8-bookworm AS builder
ENV CGO_ENABLED=0 GOTOOLCHAIN=local GOMAXPROCS=2
RUN GOBIN=/out go install -p 2 github.com/minio/minio@RELEASE.2025-10-15T17-29-55Z

FROM debian:bookworm-slim
COPY --from=builder /out/minio /usr/local/bin/minio
RUN mkdir -p /data /home/minio && chown 10001:10001 /data /home/minio
ENV HOME=/home/minio
USER 10001:10001
ENTRYPOINT ["minio"]
