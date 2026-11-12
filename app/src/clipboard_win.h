#ifndef SC_CLIPBOARD_WIN_H
#define SC_CLIPBOARD_WIN_H

#include "common.h"

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

enum sc_clipboard_content_type {
    SC_CLIPBOARD_CONTENT_NONE,
    SC_CLIPBOARD_CONTENT_TEXT,
    SC_CLIPBOARD_CONTENT_FILES,
    SC_CLIPBOARD_CONTENT_IMAGE,
};

struct sc_clipboard_content {
    enum sc_clipboard_content_type type;
    char *text; // owned, for TEXT
    char **files; // owned, for FILES
    size_t file_count;
    uint8_t *image_data; // owned, PNG for IMAGE
    size_t image_size;
};

/**
 * Read the current Windows clipboard.
 *
 * Prefer files (CF_HDROP), then images (PNG/CF_DIB), then text. Must be called
 * on the main thread (SDL clipboard access requires it).
 */
bool
sc_clipboard_win_get_content(struct sc_clipboard_content *content);

void
sc_clipboard_win_content_destroy(struct sc_clipboard_content *content);

/**
 * Publish local files on the Windows clipboard (CF_HDROP). If there is exactly
 * one image file, also publish it as CF_DIB so that image editors can paste it.
 */
bool
sc_clipboard_win_set_files(const char *const *paths, size_t count);

bool
sc_clipboard_win_set_text(const char *text);

#endif
