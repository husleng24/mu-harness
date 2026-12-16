#ifndef MU_TEST_STORE_FAULT_H
#define MU_TEST_STORE_FAULT_H
#include "check.h"
#include <sqlite3.h>

/* Use SQLite's VFS boundary, not a mock success/failure returned to the Host.
 * This process opens only one main database at a time. Keep rollback-journal
 * operations intact so SQLite can repair a short main-file write. */
static sqlite3_vfs *fault_original;
static const sqlite3_io_methods *methods;
static sqlite3_io_methods fault_methods;
static int inject, hits;

static int fault_write(sqlite3_file *file, const void *data, int n, sqlite3_int64 offset)
{
    if (inject == 1 || inject == 2) {
        int code = inject;
        inject = 0; ++hits;
        if (code == 2) return SQLITE_FULL;
        CHECK(n > 1 && methods->xWrite(file, data, n/2, offset) == SQLITE_OK);
        return SQLITE_IOERR_WRITE;
    }
    return methods->xWrite(file, data, n, offset);
}

static int fault_sync(sqlite3_file *file, int flags)
{
    if (inject == 3) { inject = 0; ++hits; return SQLITE_IOERR_FSYNC; }
    return methods->xSync(file, flags);
}

static int fault_open(sqlite3_vfs *vfs, const char *name, sqlite3_file *file, int flags, int *out)
{
    int rc = fault_original->xOpen(fault_original, name, file, flags, out);
    (void)vfs;
    if (rc == SQLITE_OK && (flags & SQLITE_OPEN_MAIN_DB)) {
        methods = file->pMethods;
        fault_methods = *methods;
        fault_methods.xWrite = fault_write;
        fault_methods.xSync = fault_sync;
        file->pMethods = &fault_methods;
    }
    return rc;
}

static void install_faults(sqlite3_vfs *vfs)
{
    fault_original = sqlite3_vfs_find(NULL);
    CHECK(fault_original);
    *vfs = *fault_original;
    vfs->zName = "mu-test-fault"; vfs->xOpen = fault_open;
    CHECK(sqlite3_vfs_register(vfs, 1) == SQLITE_OK);
}
#endif
