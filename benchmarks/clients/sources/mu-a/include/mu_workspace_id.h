#ifndef MU_WORKSPACE_ID_H
#define MU_WORKSPACE_ID_H
#include <stdint.h>
/** @file mu_workspace_id.h
 * @brief Directory identity shared by Linux file tools and local storage.
 */
/** Compare at open, before using a previously selected workspace. A match
 * identifies the directory at that instant. It does not freeze the file
 * contents or prevent inode reuse after deletion. */
typedef struct {
    uintmax_t device; /**< st_dev at selection. */
    uintmax_t inode; /**< st_ino on that device. */
} mu_workspace_id_t;
#endif
