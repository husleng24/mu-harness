#ifndef MU_TUI_DEMO_H
#define MU_TUI_DEMO_H
#include "mu_adapter.h"
/** @file demo.h
 * @brief Explicit offline decision fixture; executes only through the real Host.
 */
/** Construct a credential-free model for read PATH, write PATH TEXT or wait.
 * Follows a newly published instruction or returns the actual latest tool result.
 * With Store, recall returns the selected historical observation without tool I/O.
 * Each open owns a fresh state.
 */
mu_model_adapter_t mu_tui_demo_model(void);
#endif
