package com.scrcpy.bridge;

/**
 * Wire protocol shared with the scrcpy server.
 *
 * Server -> IME frame:
 *   int32  type
 *   int32  request id
 *   int32  payload length
 *   byte[] payload (UTF-8 for text)
 *
 * IME -> server acknowledgement:
 *   int32  request id
 *   int8   status (1 = success, 0 = failure)
 */
final class BridgeProtocol {

    static final int TYPE_COMMIT_TEXT = 1;
    static final int TYPE_SET_CLIPBOARD_TEXT = 2;
    static final int TYPE_PING = 3;
    static final int TYPE_SET_CLIPBOARD_FILES = 4;

    static final int STATUS_OK = 1;
    static final int STATUS_ERROR = 0;

    static final int MAX_FRAME_SIZE = 16 * 1024 * 1024;

    private BridgeProtocol() {
        // not instantiable
    }
}
