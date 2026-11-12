#include "clipboard_win.h"

#include <windows.h>
#include <shellapi.h>
#include <shlobj.h>
#include <SDL3/SDL_clipboard.h>

#include <stdlib.h>
#include <string.h>
#include <wchar.h>

#define STB_IMAGE_IMPLEMENTATION
#include "third_party/stb_image.h"
#define STB_IMAGE_WRITE_IMPLEMENTATION
#include "third_party/stb_image_write.h"

#include "util/log.h"

static wchar_t *
utf8_to_wide(const char *utf8) {
    if (!utf8) {
        return NULL;
    }
    int len = MultiByteToWideChar(CP_UTF8, 0, utf8, -1, NULL, 0);
    if (len <= 0) {
        return NULL;
    }
    wchar_t *w = malloc((size_t) len * sizeof(wchar_t));
    if (!w) {
        return NULL;
    }
    if (!MultiByteToWideChar(CP_UTF8, 0, utf8, -1, w, len)) {
        free(w);
        return NULL;
    }
    return w;
}

static char *
wide_to_utf8(const wchar_t *w) {
    if (!w) {
        return NULL;
    }
    int len = WideCharToMultiByte(CP_UTF8, 0, w, -1, NULL, 0, NULL, NULL);
    if (len <= 0) {
        return NULL;
    }
    char *s = malloc((size_t) len);
    if (!s) {
        return NULL;
    }
    if (!WideCharToMultiByte(CP_UTF8, 0, w, -1, s, len, NULL, NULL)) {
        free(s);
        return NULL;
    }
    return s;
}

static bool
open_clipboard(void) {
    // Another application may hold the clipboard for a short time.
    for (int i = 0; i < 10; ++i) {
        if (OpenClipboard(NULL)) {
            return true;
        }
        Sleep(10);
    }
    return false;
}

static uint8_t *
read_file_bytes(const char *path, size_t *size) {
    wchar_t *w = utf8_to_wide(path);
    if (!w) {
        return NULL;
    }
    HANDLE file = CreateFileW(w, GENERIC_READ, FILE_SHARE_READ, NULL,
                              OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    free(w);
    if (file == INVALID_HANDLE_VALUE) {
        return NULL;
    }

    LARGE_INTEGER file_size;
    if (!GetFileSizeEx(file, &file_size) || file_size.QuadPart <= 0
            || file_size.QuadPart > 256LL * 1024 * 1024) {
        CloseHandle(file);
        return NULL;
    }

    uint8_t *data = malloc((size_t) file_size.QuadPart);
    if (!data) {
        CloseHandle(file);
        return NULL;
    }

    DWORD total = 0;
    while (total < (DWORD) file_size.QuadPart) {
        DWORD read;
        if (!ReadFile(file, data + total, (DWORD) file_size.QuadPart - total,
                      &read, NULL) || read == 0) {
            free(data);
            CloseHandle(file);
            return NULL;
        }
        total += read;
    }
    CloseHandle(file);

    *size = total;
    return data;
}

static bool
get_files(struct sc_clipboard_content *content) {
    if (!IsClipboardFormatAvailable(CF_HDROP)) {
        return false;
    }
    if (!open_clipboard()) {
        return false;
    }

    bool ok = false;
    HANDLE handle = GetClipboardData(CF_HDROP);
    if (handle) {
        HDROP drop = (HDROP) handle;
        UINT count = DragQueryFileW(drop, 0xFFFFFFFFu, NULL, 0);
        if (count > 0 && count <= 64) {
            char **files = calloc(count, sizeof(*files));
            if (files) {
                UINT found = 0;
                for (UINT i = 0; i < count; ++i) {
                    UINT len = DragQueryFileW(drop, i, NULL, 0);
                    if (!len) {
                        continue;
                    }
                    wchar_t *w = malloc(((size_t) len + 1) * sizeof(wchar_t));
                    if (!w) {
                        break;
                    }
                    if (DragQueryFileW(drop, i, w, len + 1)) {
                        files[found] = wide_to_utf8(w);
                        if (files[found]) {
                            found++;
                        }
                    }
                    free(w);
                }
                if (found) {
                    content->type = SC_CLIPBOARD_CONTENT_FILES;
                    content->files = files;
                    content->file_count = found;
                    ok = true;
                } else {
                    free(files);
                }
            }
        }
    }

    CloseClipboard();
    return ok;
}

static UINT
registered_format(const wchar_t *name) {
    UINT format = RegisterClipboardFormatW(name);
    return format;
}

// Copy a clipboard global memory block into a newly allocated buffer.
static uint8_t *
copy_clipboard_data(HANDLE handle, size_t *size) {
    SIZE_T length = GlobalSize(handle);
    if (!length || length > 256 * 1024 * 1024) {
        return NULL;
    }
    void *source = GlobalLock(handle);
    if (!source) {
        return NULL;
    }
    uint8_t *data = malloc(length);
    if (data) {
        memcpy(data, source, length);
        *size = length;
    }
    GlobalUnlock(handle);
    return data;
}

static bool
get_png(struct sc_clipboard_content *content) {
    static UINT png_formats[2];
    static bool formats_initialized;

    if (!formats_initialized) {
        png_formats[0] = registered_format(L"PNG");
        png_formats[1] = registered_format(L"image/png");
        formats_initialized = true;
    }

    for (size_t i = 0; i < 2; ++i) {
        UINT format = png_formats[i];
        if (!format || !IsClipboardFormatAvailable(format)) {
            continue;
        }
        if (!open_clipboard()) {
            return false;
        }
        bool ok = false;
        HANDLE handle = GetClipboardData(format);
        if (handle) {
            size_t size;
            uint8_t *data = copy_clipboard_data(handle, &size);
            if (data) {
                content->type = SC_CLIPBOARD_CONTENT_IMAGE;
                content->image_data = data;
                content->image_size = size;
                ok = true;
            }
        }
        CloseClipboard();
        return ok;
    }

    return false;
}

struct png_buffer {
    uint8_t *data;
    size_t size;
    size_t capacity;
};

static void
png_write_callback(void *context, void *data, int size) {
    struct png_buffer *buffer = context;
    if (size <= 0) {
        return;
    }
    size_t needed = buffer->size + (size_t) size;
    if (needed > buffer->capacity) {
        size_t capacity = buffer->capacity ? buffer->capacity * 2 : 65536;
        while (capacity < needed) {
            capacity *= 2;
        }
        uint8_t *new_data = realloc(buffer->data, capacity);
        if (!new_data) {
            return;
        }
        buffer->data = new_data;
        buffer->capacity = capacity;
    }
    memcpy(buffer->data + buffer->size, data, (size_t) size);
    buffer->size = needed;
}

static uint8_t *
dib_to_png(const uint8_t *dib, size_t dib_size, size_t *png_size) {
    if (dib_size < sizeof(BITMAPINFOHEADER)) {
        return NULL;
    }

    const BITMAPINFOHEADER *header = (const BITMAPINFOHEADER *) dib;
    if (header->biSize < sizeof(BITMAPINFOHEADER) || header->biPlanes != 1) {
        return NULL;
    }

    int width = header->biWidth;
    int height = header->biHeight;
    bool top_down = height < 0;
    if (height < 0) {
        height = -height;
    }
    if (width <= 0 || height <= 0 || width > 20000 || height > 20000) {
        return NULL;
    }

    int bpp = header->biBitCount;
    if (bpp != 24 && bpp != 32) {
        return NULL;
    }
    if (header->biCompression != BI_RGB && header->biCompression != BI_BITFIELDS) {
        return NULL;
    }

    size_t pixel_offset = header->biSize;
    if (header->biCompression == BI_BITFIELDS
            && header->biSize == sizeof(BITMAPINFOHEADER)) {
        pixel_offset += 3 * sizeof(DWORD);
    }

    size_t stride = (((size_t) width * (size_t) bpp + 31) / 32) * 4;
    if (pixel_offset + stride * (size_t) height > dib_size) {
        return NULL;
    }

    const uint8_t *pixels = dib + pixel_offset;
    uint8_t *rgba = malloc((size_t) width * (size_t) height * 4);
    if (!rgba) {
        return NULL;
    }

    // Some applications store opaque images as 32bpp with a zero alpha channel.
    bool all_alpha_zero = true;
    if (bpp == 32) {
        for (int y = 0; y < height && all_alpha_zero; ++y) {
            const uint8_t *row = pixels + (size_t) y * stride;
            for (int x = 0; x < width; ++x) {
                if (row[(size_t) x * 4 + 3]) {
                    all_alpha_zero = false;
                    break;
                }
            }
        }
    }

    for (int y = 0; y < height; ++y) {
        int source_y = top_down ? y : height - 1 - y;
        const uint8_t *source = pixels + (size_t) source_y * stride;
        uint8_t *dest = rgba + (size_t) y * (size_t) width * 4;
        for (int x = 0; x < width; ++x) {
            uint8_t b = source[(size_t) x * (bpp / 8) + 0];
            uint8_t g = source[(size_t) x * (bpp / 8) + 1];
            uint8_t r = source[(size_t) x * (bpp / 8) + 2];
            uint8_t a = bpp == 32 && !all_alpha_zero
                      ? source[(size_t) x * 4 + 3] : 255;
            dest[(size_t) x * 4 + 0] = r;
            dest[(size_t) x * 4 + 1] = g;
            dest[(size_t) x * 4 + 2] = b;
            dest[(size_t) x * 4 + 3] = a;
        }
    }

    struct png_buffer buffer = {0};
    int ok = stbi_write_png_to_func(png_write_callback, &buffer, width, height,
                                    4, rgba, width * 4);
    free(rgba);
    if (!ok || !buffer.data) {
        free(buffer.data);
        return NULL;
    }

    *png_size = buffer.size;
    return buffer.data;
}

static bool
get_dib(struct sc_clipboard_content *content) {
    UINT format = IsClipboardFormatAvailable(CF_DIBV5) ? CF_DIBV5 : CF_DIB;
    if (!IsClipboardFormatAvailable(format)) {
        return false;
    }
    if (!open_clipboard()) {
        return false;
    }

    bool ok = false;
    HANDLE handle = GetClipboardData(format);
    if (handle) {
        size_t dib_size;
        uint8_t *dib = copy_clipboard_data(handle, &dib_size);
        if (dib) {
            size_t png_size;
            uint8_t *png = dib_to_png(dib, dib_size, &png_size);
            free(dib);
            if (png) {
                content->type = SC_CLIPBOARD_CONTENT_IMAGE;
                content->image_data = png;
                content->image_size = png_size;
                ok = true;
            }
        }
    }

    CloseClipboard();
    return ok;
}

bool
sc_clipboard_win_get_content(struct sc_clipboard_content *content) {
    memset(content, 0, sizeof(*content));
    content->type = SC_CLIPBOARD_CONTENT_NONE;

    if (get_files(content)) {
        return true;
    }
    if (get_png(content)) {
        return true;
    }
    if (get_dib(content)) {
        return true;
    }

    char *text = SDL_GetClipboardText();
    if (text && *text) {
        content->text = strdup(text);
        if (content->text) {
            content->type = SC_CLIPBOARD_CONTENT_TEXT;
            SDL_free(text);
            return true;
        }
    }
    SDL_free(text);
    return false;
}

void
sc_clipboard_win_content_destroy(struct sc_clipboard_content *content) {
    switch (content->type) {
        case SC_CLIPBOARD_CONTENT_TEXT:
            free(content->text);
            break;
        case SC_CLIPBOARD_CONTENT_FILES:
            for (size_t i = 0; i < content->file_count; ++i) {
                free(content->files[i]);
            }
            free(content->files);
            break;
        case SC_CLIPBOARD_CONTENT_IMAGE:
            free(content->image_data);
            break;
        default:
            break;
    }
    memset(content, 0, sizeof(*content));
}

static HGLOBAL
create_dib_from_rgba(const uint8_t *rgba, int width, int height) {
    size_t stride = (((size_t) width * 3 + 3) / 4) * 4;
    size_t size = sizeof(BITMAPINFOHEADER) + stride * (size_t) height;
    HGLOBAL handle = GlobalAlloc(GMEM_MOVEABLE | GMEM_ZEROINIT, size);
    if (!handle) {
        return NULL;
    }

    BITMAPINFOHEADER *header = GlobalLock(handle);
    if (!header) {
        GlobalFree(handle);
        return NULL;
    }
    header->biSize = sizeof(BITMAPINFOHEADER);
    header->biWidth = width;
    header->biHeight = height; // bottom-up (the default DIB orientation)
    header->biPlanes = 1;
    header->biBitCount = 24;
    header->biCompression = BI_RGB;
    header->biSizeImage = (DWORD) (stride * (size_t) height);

    uint8_t *pixels = (uint8_t *) (header + 1);
    for (int y = 0; y < height; ++y) {
        const uint8_t *source = rgba + (size_t) (height - 1 - y)
                                        * (size_t) width * 4;
        uint8_t *dest = pixels + (size_t) y * stride;
        for (int x = 0; x < width; ++x) {
            uint8_t a = source[(size_t) x * 4 + 3];
            uint8_t r = source[(size_t) x * 4 + 0];
            uint8_t g = source[(size_t) x * 4 + 1];
            uint8_t b = source[(size_t) x * 4 + 2];
            if (a != 255) {
                // Composite transparent pixels on white, as 24bpp DIB has no
                // alpha channel.
                r = (uint8_t) ((r * a + 255 * (255 - a)) / 255);
                g = (uint8_t) ((g * a + 255 * (255 - a)) / 255);
                b = (uint8_t) ((b * a + 255 * (255 - a)) / 255);
            }
            dest[(size_t) x * 3 + 0] = b;
            dest[(size_t) x * 3 + 1] = g;
            dest[(size_t) x * 3 + 2] = r;
        }
    }

    GlobalUnlock(handle);
    return handle;
}

static HGLOBAL
create_dib_from_file(const char *path) {
    size_t file_size;
    uint8_t *file_data = read_file_bytes(path, &file_size);
    if (!file_data) {
        return NULL;
    }

    int width, height, channels;
    uint8_t *rgba = stbi_load_from_memory(file_data, (int) file_size, &width,
                                          &height, &channels, 4);
    free(file_data);
    if (!rgba) {
        return NULL;
    }

    HGLOBAL dib = create_dib_from_rgba(rgba, width, height);
    stbi_image_free(rgba);
    return dib;
}

bool
sc_clipboard_win_set_files(const char *const *paths, size_t count) {
    if (!count || count > 64) {
        return false;
    }

    wchar_t **wide_paths = calloc(count, sizeof(*wide_paths));
    if (!wide_paths) {
        return false;
    }
    size_t chars = 0;
    for (size_t i = 0; i < count; ++i) {
        wide_paths[i] = utf8_to_wide(paths[i]);
        if (!wide_paths[i]) {
            for (size_t j = 0; j < i; ++j) {
                free(wide_paths[j]);
            }
            free(wide_paths);
            return false;
        }
        chars += wcslen(wide_paths[i]) + 1;
    }

    size_t drop_size = sizeof(DROPFILES) + (chars + 1) * sizeof(wchar_t);
    HGLOBAL drop_handle = GlobalAlloc(GMEM_MOVEABLE | GMEM_ZEROINIT, drop_size);
    if (!drop_handle) {
        for (size_t i = 0; i < count; ++i) {
            free(wide_paths[i]);
        }
        free(wide_paths);
        return false;
    }

    DROPFILES *drop = GlobalLock(drop_handle);
    drop->pFiles = sizeof(DROPFILES);
    drop->fWide = TRUE;
    wchar_t *cursor = (wchar_t *) ((uint8_t *) drop + sizeof(DROPFILES));
    for (size_t i = 0; i < count; ++i) {
        size_t len = wcslen(wide_paths[i]);
        memcpy(cursor, wide_paths[i], (len + 1) * sizeof(wchar_t));
        cursor += len + 1;
        free(wide_paths[i]);
    }
    *cursor = L'\0';
    GlobalUnlock(drop_handle);
    free(wide_paths);

    HGLOBAL dib_handle = count == 1 ? create_dib_from_file(paths[0]) : NULL;

    if (!open_clipboard()) {
        GlobalFree(drop_handle);
        if (dib_handle) {
            GlobalFree(dib_handle);
        }
        return false;
    }

    EmptyClipboard();
    bool ok = SetClipboardData(CF_HDROP, drop_handle) != NULL;
    if (ok) {
        drop_handle = NULL; // ownership transferred to the clipboard
    }
    if (dib_handle) {
        if (SetClipboardData(CF_DIB, dib_handle)) {
            dib_handle = NULL;
        }
    }
    CloseClipboard();

    if (drop_handle) {
        GlobalFree(drop_handle);
    }
    if (dib_handle) {
        GlobalFree(dib_handle);
    }
    return ok;
}

bool
sc_clipboard_win_set_text(const char *text) {
    return SDL_SetClipboardText(text);
}
