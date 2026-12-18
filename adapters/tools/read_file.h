#ifndef MU_READ_FILE_H
#define MU_READ_FILE_H
#include "mu_adapter.h"
/** @file read_file.h
 * @brief Read-only text tool for Linux and macOS, independent of model protocols.
 */
/** Maximum content bytes returned by one range read. */
#define MU_READ_RANGE_CAP 4096u
/** Maximum encoded observation bytes; includes worst-case JSON escaping. */
#define MU_READ_OUTPUT_CAP 32768u
/** Construct read_file metadata and callbacks; no I/O until open/execute.
 * @param[in] workspace Non-root absolute directory path without empty/dot
 * components, borrowed until close succeeds.
 * @return Common tool descriptor. Host must still authorize every action.
 * Arguments are exactly path (relative UTF-8 string), offset (0..INT64_MAX),
 * and length (1..4096 bytes). Numeric arguments must be unsigned JSON integer
 * literals, not signed, fractional or exponent forms; no floating conversion
 * can silently round an offset. Workspace and relative paths are at most 1023
 * bytes. Reject dot components, symlinks, hardlinks, nonregular files, NUL/binary
 * or invalid UTF-8. The result reports path, offset, bytes, more and content.
 * Length is a ceiling. A split final code point is left for the next read.
 * Only when more is true it also reports next_offset, the first unread byte
 * (offset + bytes). One lookahead byte may be read to check the boundary
 * and more. Only the returned text is validated in full. Another read
 * requires independent authorization.
 * An executed read failure returns ERROR and a JSON object. Inspect code,
 * not the diagnostic text in error. Only read_offset includes size_bytes
 * (observed file size, after opening for read). read_nul identifies a NUL
 * in the requested range. read_utf8 also covers starting inside a code
 * point or a nonempty range too short to return even the first code point.
 * read_directory identifies an inspected directory at the requested leaf.
 * It never enumerates entries. read_open does not establish absence.
 * Other codes are read_changed, read_cancelled, read_io,
 * read_close, read_resource and read_arguments. cleanup_error is none,
 * file_close or directory_close, independent of the primary error.
 * No bytes of the range are returned on failure. Host validation and
 * authorization failures do not execute this tool. Old records may contain
 * plain text or a close diagnostic without code.
 * Directory descriptors anchor traversal. Linux uses O_PATH and /proc/self/fd.
 * macOS inspects without following links, opens only regular files by volume
 * and file ID via /.vol and rechecks the binding. Unsupported volumes fail
 * without reopening the mutable name or reading a FIFO/device.
 * This is not a sandbox against the
 * same UID, privileged writers, directory relocation or malicious filesystems.
 * Cancellation is cooperative between syscalls, not preemption of blocked FS I/O.
 */
mu_tool_adapter_t mu_read_file_tools(const char *workspace);
#endif
