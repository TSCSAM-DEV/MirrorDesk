#ifndef SC_CLIPBOARD_XFER_H
#define SC_CLIPBOARD_XFER_H

#include "common.h"

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "util/intr.h"
#include "util/thread.h"
#include "util/vecdeque.h"

struct sc_controller;

enum sc_clipboard_xfer_kind {
    SC_CLIPBOARD_XFER_PUSH,
    SC_CLIPBOARD_XFER_PULL,
};

struct sc_clipboard_xfer_request {
    enum sc_clipboard_xfer_kind kind;

    // For PUSH: local files to transfer to the device.
    // For PULL: unused.
    char **local_paths;
    char **names;
    char **mime_types;
    size_t count;

    // For PULL: device directory containing the files.
    char *device_dir;
};

struct sc_clipboard_xfer_request_queue
    SC_VECDEQUE(struct sc_clipboard_xfer_request);

struct sc_clipboard_xfer {
    char *serial;
    struct sc_controller *controller;

    sc_thread thread;
    sc_mutex mutex;
    sc_cond event_cond;
    bool stopped;
    bool initialized;

    unsigned counter;

    struct sc_clipboard_xfer_request_queue queue;
    struct sc_intr intr;
};

bool
sc_clipboard_xfer_init(struct sc_clipboard_xfer *xfer,
                       struct sc_controller *controller, const char *serial);

void
sc_clipboard_xfer_destroy(struct sc_clipboard_xfer *xfer);

/**
 * If the computer clipboard contains files or an image, transfer it to the
 * device and make the server paste it. Returns false if the clipboard contains
 * only text (the caller then uses the regular text clipboard path), or if the
 * transfer could not be started.
 *
 * Must be called on the main thread (the Windows clipboard is read here).
 */
bool
sc_clipboard_xfer_paste_rich(struct sc_clipboard_xfer *xfer);

/**
 * Called from the receiver thread when the device clipboard contains files.
 * Takes ownership of the arrays and their strings.
 */
void
sc_clipboard_xfer_pull(struct sc_clipboard_xfer *xfer, char *device_dir,
                       char **names, char **mime_types, size_t count);

void
sc_clipboard_xfer_stop(struct sc_clipboard_xfer *xfer);

void
sc_clipboard_xfer_join(struct sc_clipboard_xfer *xfer);

#endif
