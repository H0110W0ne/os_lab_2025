#include <errno.h>
#include <netinet/in.h>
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

  errno = 0;
  long size = strtol(argv[2], &end, 10);
  if (errno == ERANGE || *end != '\0' || size < 1 || size > 1048576) {
    fprintf(stderr, "Buffer size must be between 1 and 1048576.\n");
    return EXIT_FAILURE;
  }

  int listener = socket(AF_INET, SOCK_STREAM, 0);
  if (listener < 0) {
    perror("socket");
    return EXIT_FAILURE;
  }

  int reuse = 1;
  if (setsockopt(listener, SOL_SOCKET, SO_REUSEADDR, &reuse, sizeof(reuse)) < 0) {
    perror("setsockopt");
    return EXIT_FAILURE;
  }

  struct sockaddr_in server = {0};
  server.sin_family = AF_INET;
  server.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
  server.sin_port = htons((unsigned short)port);
  if (bind(listener, (struct sockaddr *)&server, sizeof(server)) < 0) {
    perror("bind");
    return EXIT_FAILURE;
  }
  if (listen(listener, 5) < 0) {
    perror("listen");
    return EXIT_FAILURE;
  }

  char *buf = malloc((size_t)size);
  if (buf == NULL) {
    perror("malloc");
    return EXIT_FAILURE;
  }

  for (;;) {
    int client = accept(listener, NULL, NULL);
    if (client < 0) {
      perror("accept");
      break;
    }
    puts("connection established");
    fflush(stdout);

    ssize_t n;
    while ((n = read(client, buf, (size_t)size)) > 0) {
      if (fwrite(buf, 1, (size_t)n, stdout) != (size_t)n || fflush(stdout) == EOF) {
        perror("stdout");
        return EXIT_FAILURE;
      }
    }
    if (n < 0) {
      perror("read");
    }
    // EOF или ошибка завершают работу с этим клиентом.
    close(client);
  }

  free(buf);
  close(listener);
  return EXIT_FAILURE;
}
