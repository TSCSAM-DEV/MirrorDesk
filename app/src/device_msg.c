#include "device_msg.h"

#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#include "util/binary.h"
#include "util/log.h"

static char *
copy_string(const uint8_t *data, size_t len) {
    char *s = malloc(len + 1);
    if (!s) {
        return NULL;
    }
    memcpy(s, data, len);
    s[len] = '\0';
    return s;
}

ssize_t
sc_device_msg_deserialize(const uint8_t *buf, size_t len,
                          struct sc_device_msg *msg) {
    if (!len) {
        return 0; // no message
    }

    msg->type = buf[0];
    switch (msg->type) {
        case DEVICE_MSG_TYPE_CLIPBOARD: {
            if (len < 5) {
                // at least type + empty string length
                return 0; // no complete message
            }
            size_t clipboard_len = sc_read32be(&buf[1]);
            if (clipboard_len > len - 5) {
                return 0; // no complete message
            }
            char *text = malloc(clipboard_len + 1);
            if (!text) {
                LOG_OOM();
                return -1;
            }
            if (clipboard_len) {
                memcpy(text, &buf[5], clipboard_len);
            }
            text[clipboard_len] = '\0';

            msg->clipboard.text = text;
            return 5 + clipboard_len;
        }
        case DEVICE_MSG_TYPE_ACK_CLIPBOARD: {
            if (len < 9) {
                return 0; // no complete message
            }
            uint64_t sequence = sc_read64be(&buf[1]);
            msg->ack_clipboard.sequence = sequence;
            return 9;
        }
        case DEVICE_MSG_TYPE_UHID_OUTPUT: {
            if (len < 5) {
                // at least id + size
                return 0; // not available
            }
            uint16_t id = sc_read16be(&buf[1]);
            size_t size = sc_read16be(&buf[3]);
            if (size > len - 5) {
                return 0; // not available
            }
            uint8_t *data = malloc(size);
            if (!data) {
                LOG_OOM();
                return -1;
            }
            if (size) {
                memcpy(data, &buf[5], size);
            }

            msg->uhid_output.id = id;
            msg->uhid_output.size = size;
            msg->uhid_output.data = data;

            return 5 + size;
        }
        case DEVICE_MSG_TYPE_CLIPBOARD_FILES: {
            if (len < 5) {
                return 0; // at least directory length + file count
            }
            size_t dir_len = sc_read16be(&buf[1]);
            size_t index = 3;
            if (dir_len > len - index) {
                return 0;
            }
            index += dir_len;
            if (index + 2 > len) {
                return 0;
            }
            uint16_t count = sc_read16be(&buf[index]);
            index += 2;

            // Validate the whole message before allocating anything.
            size_t scan = index;
            for (uint16_t i = 0; i < count; ++i) {
                if (scan + 2 > len) {
                    return 0;
                }
                size_t name_len = sc_read16be(&buf[scan]);
                scan += 2;
                if (name_len > len - scan) {
                    return 0;
                }
                scan += name_len;
                if (scan + 2 > len) {
                    return 0;
                }
                size_t mime_len = sc_read16be(&buf[scan]);
                scan += 2;
                if (mime_len > len - scan) {
                    return 0;
                }
                scan += mime_len;
            }

            char *directory = copy_string(&buf[3], dir_len);
            if (!directory) {
                LOG_OOM();
                return -1;
            }

            char **names = NULL;
            char **mime_types = NULL;
            if (count) {
                names = calloc(count, sizeof(*names));
                mime_types = calloc(count, sizeof(*mime_types));
                if (!names || !mime_types) {
                    free(names);
                    free(mime_types);
                    free(directory);
                    LOG_OOM();
                    return -1;
                }
            }

            size_t pos = index;
            for (uint16_t i = 0; i < count; ++i) {
                size_t name_len = sc_read16be(&buf[pos]);
                pos += 2;
                names[i] = copy_string(&buf[pos], name_len);
                pos += name_len;
                size_t mime_len = sc_read16be(&buf[pos]);
                pos += 2;
                mime_types[i] = copy_string(&buf[pos], mime_len);
                pos += mime_len;
                if (!names[i] || !mime_types[i]) {
                    for (uint16_t j = 0; j <= i; ++j) {
                        free(names[j]);
                        free(mime_types[j]);
                    }
                    free(names);
                    free(mime_types);
                    free(directory);
                    LOG_OOM();
                    return -1;
                }
            }

            msg->clipboard_files.directory = directory;
            msg->clipboard_files.count = count;
            msg->clipboard_files.names = names;
            msg->clipboard_files.mime_types = mime_types;

            return pos;
        }
        default:
            LOGW("Unknown device message type: %d", (int) msg->type);
            return -1; // error, we cannot recover
    }
}

void
sc_device_msg_destroy(struct sc_device_msg *msg) {
    switch (msg->type) {
        case DEVICE_MSG_TYPE_CLIPBOARD:
            free(msg->clipboard.text);
            break;
        case DEVICE_MSG_TYPE_UHID_OUTPUT:
            free(msg->uhid_output.data);
            break;
        case DEVICE_MSG_TYPE_CLIPBOARD_FILES:
            for (uint16_t i = 0; i < msg->clipboard_files.count; ++i) {
                free(msg->clipboard_files.names[i]);
                free(msg->clipboard_files.mime_types[i]);
            }
            free(msg->clipboard_files.names);
            free(msg->clipboard_files.mime_types);
            free(msg->clipboard_files.directory);
            break;
        default:
            // nothing to do
            break;
    }
}
