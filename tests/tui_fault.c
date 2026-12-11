#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <stdlib.h>
#include <signal.h>
#include <string.h>
#include <unistd.h>

/* Link-time faults only in this test frontend; no production fault switches. */
ssize_t __real_write(int fd, const void *bytes, size_t size);
ssize_t __wrap_write(int fd, const void *bytes, size_t size)
{
    static unsigned int calls;
    const char *mode = getenv("MU_TEST_WRITE");
    if (fd == STDOUT_FILENO) {
        ++calls;
        if (calls == 1 && mode != NULL && strcmp(mode, "cancel-open") == 0) {
            (void)raise(SIGTERM); errno = EINTR; return -1;
        }
        if (mode != NULL && strcmp(mode, "short") == 0) {
            if (calls % 3u == 1) { errno = EINTR; return -1; }
            if (calls % 3u == 2) { errno = EAGAIN; return -1; }
            if (size > 7) size = 7;
        } else if (calls == 3) {
            if (mode != NULL && strcmp(mode, "cancel") == 0) { (void)raise(SIGTERM); errno = EINTR; }
            else errno = EIO;
            return -1;
        }
    }
    return __real_write(fd, bytes, size);
}
