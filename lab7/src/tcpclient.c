#include <arpa/inet.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/socket.h>
#include <unistd.h>

static int send_all(int fd, const char *buf, size_t size) {
  // TCP может принять за один вызов только часть буфера.
  while (size > 0) {
    ssize_t sent = send(fd, buf, size, MSG_NOSIGNAL);
    if (sent < 0 && errno == EINTR) {
      continue;
    }
    if (sent <= 0) {
      return -1;
    }
    buf += sent;
    size -= (size_t)sent;
  }
  return 0;
}

int main(int argc, char *argv[]) {
  if (argc != 4) {
    fprintf(stderr, "Usage: %s <server-ip> <port> <buffer-size>\n", argv[0]);
    return EXIT_FAILURE;
  }

  char *end;
  long port = strtol(argv[2], &end, 10);
  if (*end != '\0' || port < 1 || port > 65535) {
    fprintf(stderr, "Port must be between 1 and 65535.\n");
    return EXIT_FAILURE;
  }

  errno = 0;
  long size = strtol(argv[3], &end, 10);
  if (errno == ERANGE || *end != '\0' || size < 1 || size > 1048576) {
    fprintf(stderr, "Buffer size must be between 1 and 1048576.\n");
    return EXIT_FAILURE;
  }

  struct sockaddr_in server = {0};
  server.sin_family = AF_INET;
  server.sin_port = htons((unsigned short)port);
  if (inet_pton(AF_INET, argv[1], &server.sin_addr) != 1) {
    fprintf(stderr, "Invalid IPv4 address: %s\n", argv[1]);
    return EXIT_FAILURE;
  }

  int fd = socket(AF_INET, SOCK_STREAM, 0);
  if (fd < 0) {
    perror("socket");
    return EXIT_FAILURE;
  }
  if (connect(fd, (struct sockaddr *)&server, sizeof(server)) < 0) {
    perror("connect");
    return EXIT_FAILURE;
  }

  char *buf = malloc((size_t)size);
  if (buf == NULL) {
    perror("malloc");
    return EXIT_FAILURE;
  }

  puts("Input message to send");
  fflush(stdout);
  int status = EXIT_SUCCESS;
  ssize_t n;
  while ((n = read(STDIN_FILENO, buf, (size_t)size)) > 0) {
    if (send_all(fd, buf, (size_t)n) < 0) {
      perror("send");
      status = EXIT_FAILURE;
      break;
    }
  }
  if (n < 0) {
    perror("read");
    status = EXIT_FAILURE;
  }

  free(buf);
  close(fd);
  return status;
}
