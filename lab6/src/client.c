#include "common.h"

#include <arpa/inet.h>
#include <getopt.h>
#include <inttypes.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

struct Job {
    struct sockaddr_in address;
    uint64_t request[3];
    uint64_t result;
    pthread_t thread;
    bool ok;
};

static bool read_servers(FILE *file, struct Job **jobs, size_t *count) {
    char line[128];
    size_t allocated = 0;
    size_t line_number = 0;
    bool ok = true;

    while (fgets(line, sizeof(line), file) != NULL) {
        ++line_number;
        if (strchr(line, '\n') == NULL && !feof(file)) {
            fprintf(stderr, "Строка %zu слишком длинная\n", line_number);
            return false;
        }
        if (line[strspn(line, " \t\r\n")] == '\0')
            continue;

        char ip[INET_ADDRSTRLEN], port_text[6], extra;
        uint64_t port;
        struct sockaddr_in address = {.sin_family = AF_INET};
        if (sscanf(line, " %15[0-9.]:%5[0-9] %c", ip, port_text, &extra) != 2 ||
            inet_pton(AF_INET, ip, &address.sin_addr) != 1 ||
            !parse_u64(port_text, &port) || port == 0 || port > UINT16_MAX) {
            fprintf(stderr, "Неверный адрес сервера в строке %zu\n", line_number);
            ok = false;
            break;
        }
        address.sin_port = htons((uint16_t)port);

        if (*count == 32) {
            fprintf(stderr, "Допускается до 32 серверов\n");
            return false;
        }
        if (*count == allocated) {
            size_t next = allocated == 0 ? 4 : allocated * 2;
            struct Job *grown = realloc(*jobs, next * sizeof(**jobs));
            if (grown == NULL) {
                perror("realloc");
                ok = false;
                break;
            }
            *jobs = grown;
            allocated = next;
        }
        (*jobs)[(*count)++] = (struct Job){.address = address};
    }

    if (ok && ferror(file)) {
        perror("fgets");
        ok = false;
    }
    return ok;
}

static void *run_job(void *argument) {
    struct Job *job = argument;
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0)
        return NULL;

    job->ok = connect(fd, (struct sockaddr *)&job->address,
                      sizeof(job->address)) == 0 &&
              send_all(fd, job->request, sizeof(job->request)) == 0 &&
              recv_all(fd, &job->result, sizeof(job->result)) == 1 &&
              job->result < job->request[2];
    close(fd);
    return NULL;
}

int main(int argc, char **argv) {
    static const struct option options[] = {
        {"k", required_argument, NULL, 'k'},
        {"mod", required_argument, NULL, 'm'},
        {"servers", required_argument, NULL, 's'},
        {0}
    };
    uint64_t k = 0, mod = 0;
    bool have_k = false;
    const char *path = NULL;
    int option;

    while ((option = getopt_long(argc, argv, "", options, NULL)) != -1) {
        switch (option) {
        case 'k':
            have_k = parse_u64(optarg, &k);
            break;
        case 'm':
            if (!parse_u64(optarg, &mod))
                mod = 0;
            break;
        case 's':
            path = optarg;
            break;
        default:
            return EXIT_FAILURE;
        }
    }

    if (!have_k || mod == 0 || path == NULL || optind != argc) {
        fprintf(stderr, "Using: %s --k 10 --mod 1009 --servers /path/to/file\n",
                argv[0]);
        return EXIT_FAILURE;
    }

    FILE *file = fopen(path, "r");
    if (file == NULL) {
        perror(path);
        return EXIT_FAILURE;
    }

    struct Job *jobs = NULL;
    size_t count = 0;
    bool ok = read_servers(file, &jobs, &count);
    fclose(file);
    if (!ok || count == 0) {
        if (ok)
            fprintf(stderr, "Файл не содержит адресов серверов\n");
        free(jobs);
        return EXIT_FAILURE;
    }

    uint64_t assigned = 0;
    size_t started = 0;
    for (; started < count; ++started) {
        /* Остаток раздаём по одному элементу первым серверам. */
        uint64_t length = k / count + (started < k % count);
        jobs[started].request[0] = length == 0 ? 1 : assigned + 1;
        assigned += length;
        jobs[started].request[1] = length == 0 ? 0 : assigned;
        jobs[started].request[2] = mod;

        int error = pthread_create(&jobs[started].thread, NULL, run_job,
                                   &jobs[started]);
        if (error != 0) {
            fprintf(stderr, "pthread_create: %s\n", strerror(error));
            ok = false;
            break;
        }
    }

    uint64_t answer = 1 % mod;
    for (size_t i = 0; i < started; ++i) {
        pthread_join(jobs[i].thread, NULL);
        if (!jobs[i].ok) {
            fprintf(stderr, "Нет корректного ответа от %s:%u\n",
                    inet_ntoa(jobs[i].address.sin_addr),
                    (unsigned)ntohs(jobs[i].address.sin_port));
            ok = false;
        } else {
            answer = mult_modulo(answer, jobs[i].result, mod);
        }
    }

    free(jobs);
    if (!ok)
        return EXIT_FAILURE;

    printf("answer: %" PRIu64 "\n", answer);
    return EXIT_SUCCESS;
}
