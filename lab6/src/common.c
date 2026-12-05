#include "common.h"

#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>

bool parse_u64(const char *text, uint64_t *number) {
    if (*text == '\0' || text[strspn(text, "0123456789")] != '\0')
        return false;

    errno = 0;
    unsigned long long value = strtoull(text, NULL, 10);
    if (errno == ERANGE)
        return false;

    *number = value;
    return true;
}

uint64_t mult_modulo(uint64_t a, uint64_t b, uint64_t mod) {
    /* Промежуточное произведение двух uint64_t помещается в 128 бит. */
    return (__uint128_t)a * b % mod;
}

int send_all(int socket_fd, const void *buffer, size_t size) {
    const unsigned char *data = buffer;

    while (size > 0) {
        ssize_t sent = send(socket_fd, data, size, MSG_NOSIGNAL);
        if (sent < 0 && errno == EINTR)
            continue;
        if (sent <= 0)
            return -1;
        data += sent;
        size -= sent;
    }
    return 0;
}

int recv_all(int socket_fd, void *buffer, size_t size) {
    unsigned char *data = buffer;
    size_t received = 0;

    /* TCP может доставить одно сообщение несколькими частями. */
    while (received < size) {
        ssize_t count = recv(socket_fd, data + received, size - received, 0);
        if (count < 0 && errno == EINTR)
            continue;
        if (count < 0)
            return -1;
        if (count == 0)
            return received == 0 ? 0 : -1;
        received += count;
    }
    return 1;
}
