#include "common.h"

#include <errno.h>
#include <getopt.h>
#include <inttypes.h>
#include <netinet/in.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

struct FactorialArgs {
    uint64_t begin, end, mod, result;
    pthread_t thread;
};

static void *thread_factorial(void *argument) {
    struct FactorialArgs *task = argument;
    task->result = 1 % task->mod;
    for (uint64_t i = task->begin; ; ++i) {
        task->result = mult_modulo(task->result, i, task->mod);
        if (i == task->end || task->result == 0)
            break;
    }
    return NULL;
}

static bool factorial(uint64_t begin, uint64_t end, uint64_t mod,
                      uint64_t tnum, uint64_t *result) {
    *result = 1 % mod;
    if (begin > end)
        return true;

    uint64_t length = end - begin + 1;
    if (tnum > length)
        tnum = length;
    struct FactorialArgs *tasks = calloc(tnum, sizeof(*tasks));
    if (tasks == NULL) {
        perror("calloc");
        return false;
    }

    uint64_t last = begin - 1;
    uint64_t started = 0;
    for (; started < tnum; ++started) {
        uint64_t chunk = length / tnum + (started < length % tnum);
        tasks[started].begin = last + 1;
        last += chunk;
        tasks[started].end = last;
        tasks[started].mod = mod;

        int error = pthread_create(&tasks[started].thread, NULL,
                                   thread_factorial, &tasks[started]);
        if (error != 0) {
            fprintf(stderr, "pthread_create: %s\n", strerror(error));
            break;
        }
    }

    for (uint64_t i = 0; i < started; ++i) {
        pthread_join(tasks[i].thread, NULL);
        *result = mult_modulo(*result, tasks[i].result, mod);
    }
    free(tasks);
    return started == tnum;
}

static void handle_client(int fd, uint64_t tnum) {
    uint64_t request[3];
    int received;

    while ((received = recv_all(fd, request, sizeof(request))) == 1) {
        /* Формат шаблона: три uint64_t — начало, конец, модуль. */
        uint64_t begin = request[0], end = request[1], mod = request[2];
        if (begin == 0 || mod == 0) {
            fprintf(stderr, "Неверный диапазон или модуль\n");
            return;
        }

        printf("Receive: %" PRIu64 " %" PRIu64 " %" PRIu64 "\n",
               begin, end, mod);
        uint64_t result;
        if (!factorial(begin, end, mod, tnum, &result))
            return;
        printf("Total: %" PRIu64 "\n", result);

        if (send_all(fd, &result, sizeof(result)) < 0) {
            perror("send");
            return;
        }
    }

    if (received < 0)
        fprintf(stderr, "Не удалось прочитать полный запрос\n");
}

int main(int argc, char **argv) {
    static const struct option options[] = {
        {"port", required_argument, NULL, 'p'},
        {"tnum", required_argument, NULL, 't'},
        {0}
    };
    uint64_t port = 0, tnum = 0;
    int option;

    while ((option = getopt_long(argc, argv, "", options, NULL)) != -1) {
        switch (option) {
        case 'p':
            if (!parse_u64(optarg, &port))
                port = 0;
            break;
        case 't':
            if (!parse_u64(optarg, &tnum))
                tnum = 0;
            break;
        default:
            return EXIT_FAILURE;
        }
    }

    if (port == 0 || port > UINT16_MAX || tnum == 0 || tnum > 32 || optind != argc) {
        fprintf(stderr, "Using: %s --port 20001 --tnum 4 (1..32)\n", argv[0]);
        return EXIT_FAILURE;
    }

    int server_fd = socket(AF_INET, SOCK_STREAM, 0);
    if (server_fd < 0) {
        perror("socket");
        return EXIT_FAILURE;
    }

    struct sockaddr_in address = {
        .sin_family = AF_INET,
        .sin_port = htons((uint16_t)port),
        .sin_addr.s_addr = htonl(INADDR_LOOPBACK)
    };
    int reuse = 1;
    setsockopt(server_fd, SOL_SOCKET, SO_REUSEADDR, &reuse, sizeof(reuse));

    if (bind(server_fd, (struct sockaddr *)&address, sizeof(address)) < 0) {
        perror("bind");
        close(server_fd);
        return EXIT_FAILURE;
    }
    if (listen(server_fd, 128) < 0) {
        perror("listen");
        close(server_fd);
        return EXIT_FAILURE;
    }

    setvbuf(stdout, NULL, _IOLBF, 0);
    printf("Server listening at %" PRIu64 "\n", port);
    for (;;) {
        int client_fd = accept(server_fd, NULL, NULL);
        if (client_fd < 0) {
            if (errno == EINTR)
                continue;
            perror("accept");
            close(server_fd);
            return EXIT_FAILURE;
        }
        handle_client(client_fd, tnum);
        close(client_fd);
    }
}
