#include <arpa/inet.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/socket.h>
#include <unistd.h>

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

  long size = strtol(argv[3], &end, 10);
  if (*end != '\0' || size < 1 || size > 65507) {
    fprintf(stderr, "UDP buffer size must be between 1 and 65507.\n");
    return EXIT_FAILURE;
  }

  struct sockaddr_in server = {0};
  server.sin_family = AF_INET;
  server.sin_port = htons((unsigned short)port);
  if (inet_pton(AF_INET, argv[1], &server.sin_addr) != 1) {
    fprintf(stderr, "Invalid IPv4 address: %s\n", argv[1]);
    return EXIT_FAILURE;
  }

  int fd = socket(AF_INET, SOCK_DGRAM, 0);
  if (fd < 0) {
    perror("socket");
    return EXIT_FAILURE;
  }

  char *buf = malloc((size_t)size);
  if (buf == NULL) {
    perror("malloc");
    return EXIT_FAILURE;
  }

  puts("Enter string");
  fflush(stdout);
  int status = EXIT_SUCCESS;
  ssize_t n;
  while ((n = read(STDIN_FILENO, buf, (size_t)size)) > 0) {
    if (sendto(fd, buf, (size_t)n, 0, (struct sockaddr *)&server, sizeof(server)) < 0) {
      perror("sendto");
      status = EXIT_FAILURE;
      break;
    }

    // sendto уже использовал буфер, теперь в него можно принять ответ.
    ssize_t received = recvfrom(fd, buf, (size_t)size, 0, NULL, NULL);
    if (received < 0) {
      perror("recvfrom");
      status = EXIT_FAILURE;
      break;
    }
    fputs("REPLY FROM SERVER= ", stdout);
    fwrite(buf, 1, (size_t)received, stdout);
    putchar('\n');
    fflush(stdout);
  }
  if (n < 0) {
    perror("read");
    status = EXIT_FAILURE;
  }

  free(buf);
  close(fd);
  return status;
}
