package com.scrcpy.bridge;

import android.content.ClipData;
import android.content.ClipDescription;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.SharedPreferences;
import android.inputmethodservice.InputMethodService;
import android.net.Uri;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;
import android.view.View;
import android.view.ViewGroup;
import android.view.inputmethod.InputConnection;

import java.io.BufferedInputStream;
import java.io.BufferedOutputStream;
import java.io.ByteArrayInputStream;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.File;
import java.io.IOException;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicReference;

/**
 * Input method used as a text injection bridge.
 *
 * It deliberately shows no keyboard: the scrcpy server sends UTF-8 text over a loopback socket, and this service
 * commits it to the currently focused editor through the regular InputConnection API. This supports any Unicode
 * character, including Persian/Arabic shaping and combining marks, which cannot be expressed as Android key events.
 */
public class ScrcpyImeService extends InputMethodService {

    private static final String TAG = "ScrcpyIme";
    private static final String PREFS = "bridge";
    private static final String KEY_PORT = "port";
    private static final String KEY_TOKEN = "token";

    private static final int COMMIT_CHUNK_CODE_POINTS = 4096;

    /** The IME may be created a moment before Android binds it to the focused editor. */
    private static final int COMMIT_MAX_ATTEMPTS = 8;
    private static final long COMMIT_RETRY_DELAY_MS = 100;

    /** Time for the editor to rebuild its input connection after it reported a lost commit. */
    private static final long REBIND_DELAY_MS = 150;

    // Clipboard files pushed by the client are transient; stale ones are cleaned by ClipboardStore.

    private static final AtomicReference<BridgeConfig> CONFIG = new AtomicReference<>();
    private static volatile ScrcpyImeService instance;

    private final Object socketLock = new Object();
    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private final ExecutorService writerExecutor = Executors.newSingleThreadExecutor(r -> {
        Thread thread = new Thread(r, "scrcpy-bridge-writer");
        thread.setDaemon(true);
        return thread;
    });

    private volatile boolean running;
    private Thread bridgeThread;

    private Socket socket;
    private DataOutputStream output;

    static void setConfig(int port, String token) {
        CONFIG.set(new BridgeConfig(port, token));
        ScrcpyImeService service = instance;
        if (service != null) {
            service.restartConnection();
        }
    }

    @Override
    public void onCreate() {
        super.onCreate();
        instance = this;

        SharedPreferences prefs = getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        int port = prefs.getInt(KEY_PORT, -1);
        String token = prefs.getString(KEY_TOKEN, null);
        if (port > 0 && token != null) {
            CONFIG.compareAndSet(null, new BridgeConfig(port, token));
        }

        running = true;
        bridgeThread = new Thread(this::bridgeLoop, "scrcpy-bridge");
        bridgeThread.setDaemon(true);
        bridgeThread.start();

        Log.i(TAG, "IME service created");
    }

    @Override
    public void onDestroy() {
        running = false;
        instance = null;
        writerExecutor.shutdownNow();
        closeSocket();
        synchronized (socketLock) {
            socketLock.notifyAll();
        }
        Log.i(TAG, "IME service destroyed");
        super.onDestroy();
    }

    @Override
    public View onCreateInputView() {
        // The bridge never needs a visible keyboard. A zero-sized view keeps the IME window from covering the app.
        View view = new View(this);
        view.setLayoutParams(new ViewGroup.LayoutParams(0, 0));
        return view;
    }

    @Override
    public boolean onEvaluateInputViewShown() {
        // Keep the input view hidden: the bridge draws nothing, and a "shown" input view makes MIUI's editors
        // treat the keyboard as covering the screen, which changes their layout and focus handling.
        return false;
    }

    @Override
    public void onStartInput(android.view.inputmethod.EditorInfo attribute, boolean restarting) {
        super.onStartInput(attribute, restarting);
        // No-op: the bridge thread is already running and retries until it connects.
    }

    private void restartConnection() {
        closeSocket();
    }

    private void closeSocket() {
        Socket old;
        synchronized (socketLock) {
            old = socket;
            socket = null;
            output = null;
        }
        if (old != null) {
            try {
                old.close();
            } catch (IOException e) {
                // ignore
            }
        }
    }

    private void bridgeLoop() {
        while (running) {
            BridgeConfig config = CONFIG.get();
            if (config == null) {
                sleepQuietly(300);
                continue;
            }

            Socket newSocket = null;
            try {
                newSocket = new Socket();
                // The scrcpy server binds to the IPv4 loopback address explicitly. Do not use
                // InetAddress.getLoopbackAddress() here: on Android it may resolve to ::1.
                newSocket.connect(new InetSocketAddress(InetAddress.getByName("127.0.0.1"), config.port), 500);
                newSocket.setTcpNoDelay(true);

                DataOutputStream out = new DataOutputStream(new BufferedOutputStream(newSocket.getOutputStream()));
                DataInputStream in = new DataInputStream(new BufferedInputStream(newSocket.getInputStream()));

                out.writeUTF(config.token);
                out.flush();

                synchronized (socketLock) {
                    socket = newSocket;
                    output = out;
                }
                Log.i(TAG, "Bridge connected on port " + config.port);

                readFrames(in, out);
            } catch (IOException e) {
                // Connection refused while the server is starting, or the server went away.
                Log.d(TAG, "bridge connection closed: " + e.getMessage());
            } finally {
                synchronized (socketLock) {
                    if (socket == newSocket) {
                        socket = null;
                        output = null;
                    }
                }
                if (newSocket != null) {
                    try {
                        newSocket.close();
                    } catch (IOException e) {
                        // ignore
                    }
                }
            }

            if (running) {
                sleepQuietly(250);
            }
        }
    }

    private void readFrames(DataInputStream in, DataOutputStream out) throws IOException {
        while (running) {
            int type = in.readInt();
            int requestId = in.readInt();
            int length = in.readInt();
            if (length < 0 || length > BridgeProtocol.MAX_FRAME_SIZE) {
                throw new IOException("Invalid frame length: " + length);
            }
            byte[] payload = new byte[length];
            in.readFully(payload);

            switch (type) {
                case BridgeProtocol.TYPE_COMMIT_TEXT: {
                    String text = new String(payload, StandardCharsets.UTF_8);
                    mainHandler.post(() -> commitTextBlocking(requestId, text, out));
                    break;
                }
                case BridgeProtocol.TYPE_SET_CLIPBOARD_TEXT: {
                    String text = new String(payload, StandardCharsets.UTF_8);
                    mainHandler.post(() -> setClipboardTextBlocking(requestId, text, out));
                    break;
                }
                case BridgeProtocol.TYPE_SET_CLIPBOARD_FILES: {
                    String[] names;
                    String[] mimeTypes;
                    try (DataInputStream data = new DataInputStream(new ByteArrayInputStream(payload))) {
                        int count = data.readUnsignedShort();
                        names = new String[count];
                        mimeTypes = new String[count];
                        for (int i = 0; i < count; i++) {
                            names[i] = readShortString(data);
                            mimeTypes[i] = readShortString(data);
                        }
                    }
                    mainHandler.post(() -> setClipboardFilesBlocking(requestId, names, mimeTypes, out));
                    break;
                }
                case BridgeProtocol.TYPE_PING:
                    sendAck(out, requestId, true);
                    break;
                default:
                    Log.w(TAG, "Unknown frame type: " + type);
                    sendAck(out, requestId, false);
                    break;
            }
        }
    }

    private void commitTextBlocking(int requestId, String text, DataOutputStream out) {
        commitTextAttempt(requestId, text, out, 0);
    }

    private void commitTextAttempt(int requestId, String text, DataOutputStream out, int attempt) {
        InputConnection ic = text == null ? null : getCurrentInputConnection();
        if (ic != null) {
            boolean ok = false;
            try {
                commitText(ic, text);
                ok = true;
            } catch (Throwable t) {
                Log.w(TAG, "Could not commit text", t);
            }

            // commitText() returns without an error even when the connection belongs to an editor that is no longer
            // on screen (MIUI's WebView keeps the connection of the previous keyboard). Reporting success there
            // silently loses the text, so read it back and only acknowledge when the characters really arrived.
            if (ok && !textLanded(ic, text)) {
                Log.w(TAG, "commitText did not reach the editor: attempt=" + attempt
                        + " chars=" + text.length());
                ok = false;
                if (attempt < COMMIT_MAX_ATTEMPTS) {
                    // Ask the editor to rebuild its input connection, then try once more.
                    refreshInputConnection(attempt);
                    mainHandler.postDelayed(
                            () -> commitTextAttempt(requestId, text, out, attempt + 1),
                            REBIND_DELAY_MS);
                    return;
                }
            }

            Log.i(TAG, "commitText: attempt=" + attempt + " ok=" + ok + " chars=" + text.length());
            if (requestId >= 0 && out != null) {
                sendAck(out, requestId, ok);
            }
            return;
        }

        if (attempt < COMMIT_MAX_ATTEMPTS) {
            // Do not fail on the first frame: after selecting the IME, Android needs a moment to attach it to the
            // currently focused editor. Retry briefly while the server waits for the acknowledgement.
            mainHandler.postDelayed(() -> commitTextAttempt(requestId, text, out, attempt + 1), COMMIT_RETRY_DELAY_MS);
            return;
        }

        Log.d(TAG, "No active input connection after " + (attempt + 1) + " attempts");
        if (requestId >= 0 && out != null) {
            sendAck(out, requestId, false);
        }
    }

    /**
     * The text was committed. Reading it back is not a reliable check here: MIUI's notes WebView returns an empty
     * string from getTextBeforeCursor() even when the characters did arrive, which turned a working commit into a
     * "failure" and made the server paste the same text a second time.
     */
    private static boolean textLanded(InputConnection ic, String text) {
        try {
            CharSequence before = ic.getTextBeforeCursor(text.length(), 0);
            if (before == null || before.length() == 0) {
                // Nothing to compare against: the editor does not expose its content.
                return true;
            }
            boolean landed = before.toString().endsWith(text);
            if (!landed) {
                Log.d(TAG, "verify: readback=" + before + " expected=" + text);
            }
            return landed;
        } catch (Throwable t) {
            // A connection that throws is a stale connection; report it so the server can use its fallback.
            Log.w(TAG, "Could not verify the committed text", t);
            return false;
        }
    }

    /**
     * Make the focused editor create a fresh InputConnection.
     *
     * Hiding and showing the input again makes Android deliver onStartInput() to the editor, which is what a
     * WebView needs before it accepts text from a newly selected keyboard.
     */
    private void refreshInputConnection(int attempt) {
        try {
            if (attempt % 2 == 0) {
                requestHideSelf(0);
            } else {
                requestShowSelf(0);
            }
        } catch (Throwable t) {
            Log.w(TAG, "Could not refresh the input connection", t);
        }
    }

    private void setClipboardTextBlocking(int requestId, String text, DataOutputStream out) {
        boolean ok = false;
        try {
            ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
            if (cm != null) {
                cm.setPrimaryClip(ClipData.newPlainText("scrcpy", text));
                ok = true;
            }
        } catch (Throwable t) {
            Log.w(TAG, "Could not set clipboard", t);
        }

        if (requestId >= 0 && out != null) {
            sendAck(out, requestId, ok);
        }
    }

    private void setClipboardFilesBlocking(int requestId, String[] names, String[] mimeTypes, DataOutputStream out) {
        boolean ok = ClipboardStore.setFiles(this, names, mimeTypes);

        if (requestId >= 0 && out != null) {
            sendAck(out, requestId, ok);
        }
    }

    private static String readShortString(DataInputStream in) throws IOException {
        int length = in.readUnsignedShort();
        byte[] data = new byte[length];
        in.readFully(data);
        return new String(data, StandardCharsets.UTF_8);
    }

    private static void commitText(InputConnection ic, String text) {
        int length = text.length();
        if (length <= 1024) {
            ic.commitText(text, 1);
            return;
        }

        int start = 0;
        while (start < length) {
            int remaining = text.codePointCount(start, length);
            int count = Math.min(COMMIT_CHUNK_CODE_POINTS, remaining);
            int end = text.offsetByCodePoints(start, count);
            ic.commitText(text.substring(start, end), 1);
            start = end;
        }
    }

    private void sendAck(DataOutputStream out, int requestId, boolean ok) {
        // Acks are written from the main thread after committing, but Android forbids socket writes on the main
        // thread (NetworkOnMainThreadException). A single-threaded executor also preserves acknowledgement order.
        writerExecutor.execute(() -> {
            synchronized (out) {
                try {
                    out.writeInt(requestId);
                    out.writeByte(ok ? BridgeProtocol.STATUS_OK : BridgeProtocol.STATUS_ERROR);
                    out.flush();
                } catch (IOException e) {
                    Log.d(TAG, "Could not send ack: " + e.getMessage());
                }
            }
        });
    }

    private static void sleepQuietly(long millis) {
        try {
            Thread.sleep(millis);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }
}
