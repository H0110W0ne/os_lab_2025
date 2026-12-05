#ifndef LAB6_COMMON_H
#define LAB6_COMMON_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

bool parse_u64(const char *text, uint64_t *number);
uint64_t mult_modulo(uint64_t a, uint64_t b, uint64_t mod);
int send_all(int socket_fd, const void *buffer, size_t size);
/* 1 — получены все байты, 0 — соединение закрыто, -1 — ошибка. */
int recv_all(int socket_fd, void *buffer, size_t size);

#endif
