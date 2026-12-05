CC = gcc
CFLAGS = -std=c11 -Wall -Wextra -O2

.PHONY: all
all:
	@set -eu; \
	b=$$(mktemp -d ./build-lab7.XXXXXX); \
	set -x; \
	$(CC) $(CFLAGS) tcpclient.c -o "$$b/tcpclient"; \
	$(CC) $(CFLAGS) tcpserver.c -o "$$b/tcpserver"; \
	$(CC) $(CFLAGS) udpclient.c -o "$$b/udpclient"; \
	$(CC) $(CFLAGS) udpserver.c -o "$$b/udpserver"; \
	set +x; \
	printf "Build directory: %s\n" "$$b"
