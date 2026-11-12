#include "clipboard_xfer.h"

#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

#ifdef _WIN32
#include <direct.h>
#include <windows.h>
#else
#include <sys/stat.h>
#endif

#include "adb/adb.h"
#include "control_msg.h"
#include "controller.h"
#include "events.h"
#include "util/log.h"

#ifdef _WIN32
#include "clipboard_win.h"
#endif

#define HELPER_CLIP_DIR "/sdcard/Android/data/com.scrcpy.bridge/files/clip"

static const char *
mime_for_name(const char *name) {
    const char *dot = strrchr(name, '.');
    if (!dot) {
        return "application/octet-stream";
    }
    const char *ext = dot + 1;

    static const struct {
        const char *extension;
        const char *mime;
    } map[] = {
        { "png",  "image/png" },
        { "jpg",  "image/jpeg" },
        { "jpeg", "image/jpeg" },
        { "gif",  "image/gif" },
        { "webp", "image/webp" },
        { "bmp",  "image/bmp" },
        { "heic", "image/heic" },
        { "mp4",  "video/mp4" },
        { "m4v",  "video/mp4" },
        { "webm", "video/webm" },
        { "mkv",  "video/x-matroska" },
        { "mov",  "video/quicktime" },
        { "3gp",  "video/3gpp" },
        { "mp3",  "audio/mpeg" },
        { "m4a",  "audio/mp4" },
        { "wav",  "audio/wav" },
        { "ogg",  "audio/ogg" },
        { "pdf",  "application/pdf" },
        { "zip",  "application/zip" },
        { "apk",  "application/vnd.android.package-archive" },
        { "txt",  "text/plain" },
    };

    for (size_t i = 0; i < ARRAY_LEN(map); ++i) {
        if (!strcasecmp(ext, map[i].extension)) {
            return map[i].mime;
        }
    }
    return "application/octet-stream";
}

static char *
basename_of(const char *path) {
    const char *base = path;
    for (const char *p = path; *p; ++p) {
        if (*p == '/' || *p == '\\') {
            base = p + 1;
        }
    }
    return strdup(base);
}

static char *
make_remote_name(const char *local_path, unsigned counter) {
    char *base = basename_of(local_path);
    if (!base) {
        return NULL;
    }

    char clean[160];
    size_t j = 0;
    for (size_t i = 0; base[i] && j < sizeof(clean) - 1; ++i) {
        unsigned char c = (unsigned char) base[i];
        clean[j++] = (c < 32 || c == '/' || c == '\\') ? '_' : (char) c;
    }
    clean[j] = '\0';
    free(base);
    if (!j) {
        strcpy(clean, "clip");
    }

    // Do not stack prefixes when the file already comes from a previous
    // transfer (e.g. copying back a file pulled as "clip-2-photo.png").
    const char *start = clean;
    if (strncmp(start, "clip-", 5) == 0) {
        const char *p = start + 5;
        const char *digits = p;
        while (*p >= '0' && *p <= '9') {
            ++p;
        }
        if (p > digits && *p == '-' && p[1]) {
            start = p + 1;
        }
    }

    char name[220];
    int r = snprintf(name, sizeof(name), "clip-%u-%s", counter, start);
    if (r < 0 || (size_t) r >= sizeof(name)) {
        return NULL;
    }
    return strdup(name);
}

#ifdef _WIN32
static char *
temp_root(void) {
    const char *base = getenv("TEMP");
    if (!base || !*base) {
        base = getenv("TMP");
    }
    if (!base || !*base) {
        base = ".";
    }
    char path[512];
    int r = snprintf(path, sizeof(path), "%s\\scrcpy-clipboard", base);
    if (r < 0 || (size_t) r >= sizeof(path)) {
        return NULL;
    }
    _mkdir(path);
    return strdup(path);
}

static char *
write_image_temp(const uint8_t *data, size_t size, unsigned counter) {
    char *root = temp_root();
    if (!root) {
        return NULL;
    }
    char path[700];
    int r = snprintf(path, sizeof(path), "%s\\clip-%u-%llu.png", root,
                     counter, (unsigned long long) GetTickCount64());
    free(root);
    if (r < 0 || (size_t) r >= sizeof(path)) {
        return NULL;
    }

    FILE *file = fopen(path, "wb");
    if (!file) {
        return NULL;
    }
    bool ok = fwrite(data, 1, size, file) == size;
    fclose(file);
    return ok ? strdup(path) : NULL;
}
#else
static char *
temp_root(void) {
    return strdup("/tmp/scrcpy-clipboard");
}

static char *
write_image_temp(const uint8_t *data, size_t size, unsigned counter) {
    (void) data;
    (void) size;
    (void) counter;
    return NULL;
}
#endif

static void
free_request(struct sc_clipboard_xfer_request *req) {
    for (size_t i = 0; i < req->count; ++i) {
        free(req->local_paths[i]);
        free(req->names[i]);
        free(req->mime_types[i]);
    }
    free(req->local_paths);
    free(req->names);
    free(req->mime_types);
    free(req->device_dir);
}

static void
process_push(struct sc_clipboard_xfer *xfer,
             const struct sc_clipboard_xfer_request *req) {
    char **ok_names = calloc(req->count, sizeof(*ok_names));
    char **ok_mimes = calloc(req->count, sizeof(*ok_mimes));
    if (!ok_names || !ok_mimes) {
        LOG_OOM();
        free(ok_names);
        free(ok_mimes);
        return;
    }

    size_t ok_count = 0;
    for (size_t i = 0; i < req->count; ++i) {
        if (xfer->stopped) {
            break;
        }

        char remote[1024];
        int r = snprintf(remote, sizeof(remote), "%s/%s", HELPER_CLIP_DIR,
                         req->names[i]);
        if (r < 0 || (size_t) r >= sizeof(remote)) {
            LOGE("Clipboard file name too long");
            continue;
        }

        LOGI("Pushing clipboard file %s...", req->names[i]);
        if (!sc_adb_push(&xfer->intr, xfer->serial, req->local_paths[i],
                         remote, 0)) {
            LOGE("Could not push clipboard file");
            continue;
        }

        ok_names[ok_count] = strdup(req->names[i]);
        ok_mimes[ok_count] = strdup(req->mime_types[i]);
        if (!ok_names[ok_count] || !ok_mimes[ok_count]) {
            free(ok_names[ok_count]);
            free(ok_mimes[ok_count]);
            LOG_OOM();
            break;
        }
        ok_count++;
    }

    if (ok_count && !xfer->stopped) {
        struct sc_control_msg msg;
        msg.type = SC_CONTROL_MSG_TYPE_SET_CLIPBOARD_FILES;
        msg.set_clipboard_files.sequence = SC_SEQUENCE_INVALID;
        msg.set_clipboard_files.paste = true;
        msg.set_clipboard_files.count = (uint16_t) ok_count;
        msg.set_clipboard_files.names = ok_names;
        msg.set_clipboard_files.mime_types = ok_mimes;

        if (sc_controller_push_msg(xfer->controller, &msg)) {
            LOGI("Clipboard files transferred (%u)", (unsigned) ok_count);
            ok_names = NULL; // ownership transferred to the controller
            ok_mimes = NULL;
        } else {
            LOGE("Could not request clipboard files");
        }
    } else {
        LOGE("No clipboard file could be transferred");
    }

    if (ok_names) {
        for (size_t i = 0; i < ok_count; ++i) {
            free(ok_names[i]);
        }
        free(ok_names);
    }
    if (ok_mimes) {
        for (size_t i = 0; i < ok_count; ++i) {
            free(ok_mimes[i]);
        }
        free(ok_mimes);
    }
}

struct pull_result {
    char **paths;
    size_t count;
};

static void
task_set_files(void *userdata) {
    assert(sc_thread_is_main());

    struct pull_result *result = userdata;
#ifdef _WIN32
    bool ok = sc_clipboard_win_set_files((const char *const *) result->paths,
                                         result->count);
    if (ok) {
        LOGI("Device clipboard files copied");
    } else {
        LOGE("Could not set clipboard files");
    }
#else
    LOGW("File clipboard is not supported on this platform");
#endif

    for (size_t i = 0; i < result->count; ++i) {
        free(result->paths[i]);
    }
    free(result->paths);
    free(result);
}

static void
process_pull(struct sc_clipboard_xfer *xfer,
             const struct sc_clipboard_xfer_request *req) {
    char *root = temp_root();
    if (!root) {
        LOGE("Could not get temporary directory");
        return;
    }

    char dir[768];
#ifdef _WIN32
    int r = snprintf(dir, sizeof(dir), "%s\\pull-%u-%llu", root, xfer->counter++,
                     (unsigned long long) GetTickCount64());
    if (r >= 0 && (size_t) r < sizeof(dir)) {
        _mkdir(dir);
    }
#else
    int r = snprintf(dir, sizeof(dir), "%s/pull-%u", root, xfer->counter++);
    if (r >= 0 && (size_t) r < sizeof(dir)) {
        mkdir(dir, 0755);
    }
#endif
    free(root);
    if (r < 0 || (size_t) r >= sizeof(dir)) {
        return;
    }

    char **local_paths = calloc(req->count, sizeof(*local_paths));
    if (!local_paths) {
        LOG_OOM();
        return;
    }

    size_t ok_count = 0;
    for (size_t i = 0; i < req->count; ++i) {
        if (xfer->stopped) {
            break;
        }
        char remote[1024];
        char local[1024];
        int rr = snprintf(remote, sizeof(remote), "%s/%s", req->device_dir,
                          req->names[i]);
        int rl = snprintf(local, sizeof(local), "%s/%s", dir, req->names[i]);
        if (rr < 0 || (size_t) rr >= sizeof(remote)
                || rl < 0 || (size_t) rl >= sizeof(local)) {
            LOGE("Clipboard file path too long");
            continue;
        }

        LOGI("Pulling clipboard file %s...", req->names[i]);
        if (!sc_adb_pull(&xfer->intr, xfer->serial, remote, local, 0)) {
            LOGE("Could not pull clipboard file");
            continue;
        }
        local_paths[ok_count] = strdup(local);
        if (!local_paths[ok_count]) {
            LOG_OOM();
            break;
        }
        ok_count++;
    }

    if (!ok_count) {
        free(local_paths);
        LOGE("No clipboard file could be pulled");
        return;
    }

    struct pull_result *result = malloc(sizeof(*result));
    if (!result) {
        LOG_OOM();
        for (size_t i = 0; i < ok_count; ++i) {
            free(local_paths[i]);
        }
        free(local_paths);
        return;
    }

    result->paths = malloc(ok_count * sizeof(*result->paths));
    if (!result->paths) {
        LOG_OOM();
        free(result);
        for (size_t i = 0; i < ok_count; ++i) {
            free(local_paths[i]);
        }
        free(local_paths);
        return;
    }

    // Transfer the paths to the result and release the temporary array.
    for (size_t i = 0; i < ok_count; ++i) {
        result->paths[i] = local_paths[i];
    }
    result->count = ok_count;
    free(local_paths);

    if (!sc_run_on_main_thread(task_set_files, result, false)) {
        LOGW("Could not post clipboard files to the main thread");
        for (size_t i = 0; i < result->count; ++i) {
            free(result->paths[i]);
        }
        free(result->paths);
        free(result);
    }
}

static int
run_xfer(void *data) {
    struct sc_clipboard_xfer *xfer = data;

    for (;;) {
        sc_mutex_lock(&xfer->mutex);
        while (!xfer->stopped && sc_vecdeque_is_empty(&xfer->queue)) {
            sc_cond_wait(&xfer->event_cond, &xfer->mutex);
        }
        if (xfer->stopped) {
            sc_mutex_unlock(&xfer->mutex);
            break;
        }

        assert(!sc_vecdeque_is_empty(&xfer->queue));
        struct sc_clipboard_xfer_request req = sc_vecdeque_pop(&xfer->queue);
        sc_mutex_unlock(&xfer->mutex);

        if (req.kind == SC_CLIPBOARD_XFER_PUSH) {
            process_push(xfer, &req);
        } else {
            process_pull(xfer, &req);
        }
        free_request(&req);
    }

    return 0;
}

static bool
start(struct sc_clipboard_xfer *xfer) {
    if (xfer->initialized) {
        return true;
    }
    if (!sc_thread_create(&xfer->thread, run_xfer, "scrcpy-clip", xfer)) {
        LOGE("Could not start clipboard transfer thread");
        return false;
    }
    xfer->initialized = true;
    return true;
}

static bool
enqueue(struct sc_clipboard_xfer *xfer,
        const struct sc_clipboard_xfer_request *req) {
    if (!start(xfer)) {
        return false;
    }

    sc_mutex_lock(&xfer->mutex);
    bool was_empty = sc_vecdeque_is_empty(&xfer->queue);
    bool ok = sc_vecdeque_push(&xfer->queue, *req);
    if (ok && was_empty) {
        sc_cond_signal(&xfer->event_cond);
    }
    sc_mutex_unlock(&xfer->mutex);

    if (!ok) {
        LOG_OOM();
    }
    return ok;
}

bool
sc_clipboard_xfer_init(struct sc_clipboard_xfer *xfer,
                       struct sc_controller *controller, const char *serial) {
    sc_vecdeque_init(&xfer->queue);

    bool ok = sc_mutex_init(&xfer->mutex);
    if (!ok) {
        return false;
    }
    ok = sc_cond_init(&xfer->event_cond);
    if (!ok) {
        sc_mutex_destroy(&xfer->mutex);
        return false;
    }
    ok = sc_intr_init(&xfer->intr);
    if (!ok) {
        sc_cond_destroy(&xfer->event_cond);
        sc_mutex_destroy(&xfer->mutex);
        return false;
    }

    xfer->serial = strdup(serial);
    if (!xfer->serial) {
        sc_intr_destroy(&xfer->intr);
        sc_cond_destroy(&xfer->event_cond);
        sc_mutex_destroy(&xfer->mutex);
        return false;
    }

    xfer->controller = controller;
    xfer->stopped = false;
    xfer->initialized = false;
    xfer->counter = 0;
    return true;
}

void
sc_clipboard_xfer_destroy(struct sc_clipboard_xfer *xfer) {
    sc_cond_destroy(&xfer->event_cond);
    sc_mutex_destroy(&xfer->mutex);
    sc_intr_destroy(&xfer->intr);
    free(xfer->serial);

    while (!sc_vecdeque_is_empty(&xfer->queue)) {
        struct sc_clipboard_xfer_request req = sc_vecdeque_pop(&xfer->queue);
        free_request(&req);
    }
    sc_vecdeque_destroy(&xfer->queue);
}

bool
sc_clipboard_xfer_paste_rich(struct sc_clipboard_xfer *xfer) {
#ifdef _WIN32
    if (!xfer) {
        return false;
    }

    struct sc_clipboard_content content;
    if (!sc_clipboard_win_get_content(&content)) {
        LOGD("Clipboard does not contain rich content");
        return false;
    }

    LOGD("Clipboard rich content type=%d", (int) content.type);

    if (content.type != SC_CLIPBOARD_CONTENT_FILES
            && content.type != SC_CLIPBOARD_CONTENT_IMAGE) {
        sc_clipboard_win_content_destroy(&content);
        return false;
    }

    size_t count = 0;
    char **local_paths = NULL;
    char **names = NULL;
    char **mime_types = NULL;

    if (content.type == SC_CLIPBOARD_CONTENT_FILES) {
        count = content.file_count;
        local_paths = calloc(count, sizeof(*local_paths));
        names = calloc(count, sizeof(*names));
        mime_types = calloc(count, sizeof(*mime_types));
        if (!local_paths || !names || !mime_types) {
            LOG_OOM();
            goto error;
        }

        for (size_t i = 0; i < count; ++i) {
            local_paths[i] = strdup(content.files[i]);
            names[i] = local_paths[i] ? make_remote_name(local_paths[i],
                                                         xfer->counter + (unsigned) i)
                                      : NULL;
            mime_types[i] = names[i] ? strdup(mime_for_name(names[i])) : NULL;
            if (!local_paths[i] || !names[i] || !mime_types[i]) {
                LOG_OOM();
                goto error;
            }
        }
    } else {
        count = 1;
        local_paths = calloc(1, sizeof(*local_paths));
        names = calloc(1, sizeof(*names));
        mime_types = calloc(1, sizeof(*mime_types));
        if (!local_paths || !names || !mime_types) {
            LOG_OOM();
            goto error;
        }

        local_paths[0] = write_image_temp(content.image_data,
                                         content.image_size,
                                         xfer->counter);
        if (!local_paths[0]) {
            LOGE("Could not write clipboard image to a temporary file");
            goto error;
        }
        names[0] = make_remote_name(local_paths[0], xfer->counter);
        mime_types[0] = strdup("image/png");
        if (!names[0] || !mime_types[0]) {
            LOG_OOM();
            goto error;
        }
    }

    sc_clipboard_win_content_destroy(&content);

    struct sc_clipboard_xfer_request req = {
        .kind = SC_CLIPBOARD_XFER_PUSH,
        .local_paths = local_paths,
        .names = names,
        .mime_types = mime_types,
        .count = count,
        .device_dir = NULL,
    };

    if (!enqueue(xfer, &req)) {
        free_request(&req);
        return false;
    }

    xfer->counter++;
    return true;

error:
    sc_clipboard_win_content_destroy(&content);
    if (local_paths) {
        for (size_t i = 0; i < count; ++i) {
            free(local_paths[i]);
            free(names ? names[i] : NULL);
            free(mime_types ? mime_types[i] : NULL);
        }
    }
    free(local_paths);
    free(names);
    free(mime_types);
    return false;
#else
    (void) xfer;
    return false;
#endif
}

void
sc_clipboard_xfer_pull(struct sc_clipboard_xfer *xfer, char *device_dir,
                       char **names, char **mime_types, size_t count) {
    if (xfer && count) {
        struct sc_clipboard_xfer_request req = {
            .kind = SC_CLIPBOARD_XFER_PULL,
            .local_paths = NULL,
            .names = names,
            .mime_types = mime_types,
            .count = count,
            .device_dir = device_dir,
        };

        if (enqueue(xfer, &req)) {
            return; // ownership transferred to the queue
        }
    }

    free(device_dir);
    for (size_t i = 0; i < count; ++i) {
        free(names ? names[i] : NULL);
        free(mime_types ? mime_types[i] : NULL);
    }
    free(names);
    free(mime_types);
}

void
sc_clipboard_xfer_stop(struct sc_clipboard_xfer *xfer) {
    if (xfer->initialized) {
        sc_mutex_lock(&xfer->mutex);
        xfer->stopped = true;
        sc_cond_signal(&xfer->event_cond);
        sc_intr_interrupt(&xfer->intr);
        sc_mutex_unlock(&xfer->mutex);
    }
}

void
sc_clipboard_xfer_join(struct sc_clipboard_xfer *xfer) {
    if (xfer->initialized) {
        sc_thread_join(&xfer->thread, NULL);
    }
}
