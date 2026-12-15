#ifndef MU_TUI_INPUT_H
#define MU_TUI_INPUT_H
#include <stddef.h>
#include <wchar.h>
/** @file input.h
 * @brief Bounded VT/UTF-8 decoder, with no I/O or application command policy.
 */
/** Event category; paste delimiters remain explicit. IDLE is emitted only by
 * the terminal after a quiet poll with no pending bytes, never by the decoder. */
typedef enum {
    MU_KEY_NONE, MU_KEY_IDLE, MU_KEY_TEXT, MU_KEY_ENTER, MU_KEY_ESCAPE, MU_KEY_BACKSPACE,
    MU_KEY_DELETE, MU_KEY_LEFT, MU_KEY_RIGHT, MU_KEY_UP, MU_KEY_DOWN,
    MU_KEY_HOME, MU_KEY_END, MU_KEY_START, MU_KEY_FINISH, MU_KEY_WORD_LEFT, MU_KEY_WORD_RIGHT,
    MU_KEY_PAGE_UP, MU_KEY_PAGE_DOWN, MU_KEY_RESIZE, MU_KEY_PASTE_BEGIN,
    MU_KEY_PASTE_END, MU_KEY_OSC, MU_KEY_ERROR
} mu_tui_key_t;
/** One event; no external storage is borrowed. */
typedef struct {
    mu_tui_key_t kind; /**< Category; ERROR means the stream cannot be decoded safely. */
    wchar_t text; /**< Scalar only for TEXT; zero represents an unsupported key. */
} mu_tui_input_t;
/** Zero-initialize/reset; fields are private to the decoder implementation. */
typedef struct {
    unsigned char bytes[64]; /**< Fixed pending byte storage. */
    size_t used; /**< Pending bytes, never larger than storage. */
    char osc[6144]; /**< Last OSC body, valid only on MU_KEY_OSC until the next take. */
    size_t osc_used; /**< Nonzero while collecting a bounded control string. */
    int escape_tail; /**< Preserve a CSI/SS3/OSC tail following a timed-out standalone ESC. */
} mu_tui_decoder_t;
/** Available input bytes, including space needed for a delayed escape tail. */
size_t mu_tui_input_room(const mu_tui_decoder_t *decoder);
/** Append a separate valid span; empty NULL input is valid. Capacity failure
 * returns zero without changing state. Caller must first consume queued events. */
int mu_tui_input_feed(mu_tui_decoder_t *decoder, const unsigned char *bytes, size_t size);
/** Consume one event, or return zero if more bytes are needed. force expires a
 * partial sequence: lone ESC becomes ESCAPE; malformed/truncated input becomes
 * ERROR. Stop using the stream after ERROR. Requires one fixed UTF-8 locale. */
int mu_tui_input_take(mu_tui_decoder_t *decoder, int force, mu_tui_input_t *event);
#endif
