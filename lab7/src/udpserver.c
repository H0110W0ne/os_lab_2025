#include <arpa/inet.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/socket.h>
#include <unistd.h>

int main(int argc, char *argv[]) {
  if (argc != 3) {
    fprintf(stderr, "Usage: %s <port> <buffer-size>\n", argv[0]);
    return EXIT_FAILURE;
  }

  char *end;
  long port = strtol(argv[1], &end, 10);
  if (*end != '\0' || port < 1 || port > 65535) {
    fprintf(stderr, "Port must be between 1 and 65535.\n");
    return EXIT_FAILURE;
  }

  long size = strtol(argv[2], &end, 10);
  if (*end != '\0' || size < 1 || size > 65507) {
    fprintf(stderr, "UDP buffer size must be between 1 and 65507.\n");
    return EXIT_FAILURE;
  }

  int fd = socket(AF_INET, SOCK_DGRAM, 0);
  if (fd < 0) {
    perror("socket");
    return EXIT_FAILURE;
  }

  struct sockaddr_in server = {0};
  server.sin_family = AF_INET;
  server.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
  server.sin_port = htons((unsigned short)port);
  if (bind(fd, (struct sockaddr *)&server, sizeof(server)) < 0) {
    perror("bind");
    return EXIT_FAILURE;
  }

  char *buf = malloc((size_t)size);
  if (buf == NULL) {
    perror("malloc");
    return EXIT_FAILURE;
  }

  puts("SERVER starts...");
  fflush(stdout);
  for (;;) {
    struct sockaddr_in client;
    socklen_t client_len = sizeof(client);
    ssize_t n = recvfrom(fd, buf, (size_t)size, 0,
                         (struct sockaddr *)&client, &client_len);
    if (n < 0) {
      perror("recvfrom");
      break;
    }

    char ip[INET_ADDRSTRLEN];
    inet_ntop(AF_INET, &client.sin_addr, ip, sizeof(ip));
    fputs("REQUEST ", stdout);
    fwrite(buf, 1, (size_t)n, stdout);
    printf("      FROM %s : %u\n", ip, (unsigned int)ntohs(client.sin_port));
    fflush(stdout);

    // Адрес для ответа и количество байтов получены из recvfrom.
    if (sendto(fd, buf, (size_t)n, 0, (struct sockaddr *)&client, client_len) < 0) {
      perror("sendto");
    }
  }

  free(buf);
  close(fd);
  return EXIT_FAILURE;
}
