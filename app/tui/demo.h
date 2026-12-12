#ifndef MU_TUI_DEMO_H
#define MU_TUI_DEMO_H
#include "mu_adapter.h"
/** @file demo.h
 * @brief Explicit offline decision fixture; executes only through the real Host.
 */
/** Construct a credential-free model: read PATH, write PATH TEXT, or wait.
 * The second decision returns the actual tool observation, not a preset answer.
 * Each open owns a fresh state; it is not a conversation or production model.
 */
mu_model_adapter_t mu_tui_demo_model(void);
#endif
