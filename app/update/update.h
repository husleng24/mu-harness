#ifndef MU_UPDATE_H
#define MU_UPDATE_H
#include "tui/tui.h"
/** @file update.h
 * @brief Official CLI release discovery and installation. Requires initialized HTTPS.
 */
/** Run an explicit check or interactive update. stop is borrowed throughout.
 * Return 0 on success, 130 on refusal or pre-install cancellation, 1 on error. */
int mu_update_command(int check, const volatile sig_atomic_t *stop);
/** Advance the single UI-owned startup check per mu_tui_updates_t. Start
 * with zeroed context and display lines. Never download an executable. */
int mu_update_tick(mu_tui_updates_t *updates, const volatile sig_atomic_t *stop);
#endif
