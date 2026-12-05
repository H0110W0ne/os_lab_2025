CC = gcc
AR = ar
CFLAGS = -std=gnu11 -Wall -Wextra -O2

.PHONY: all
all:
	@set -eu; \
	b=$$(mktemp -d ./build-lab6.XXXXXX); \
	set -x; \
	$(CC) $(CFLAGS) -pthread -c common.c -o "$$b/common.o"; \
	$(AR) rcs "$$b/liblab6.a" "$$b/common.o"; \
	$(CC) $(CFLAGS) -pthread client.c "$$b/liblab6.a" -o "$$b/client"; \
	$(CC) $(CFLAGS) -pthread server.c "$$b/liblab6.a" -o "$$b/server"; \
	set +x; \
	printf "Build directory: %s\n" "$$b"
