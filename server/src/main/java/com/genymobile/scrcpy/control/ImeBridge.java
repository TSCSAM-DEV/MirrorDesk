package com.genymobile.scrcpy.control;

import com.genymobile.scrcpy.util.Ln;

import java.io.BufferedInputStream;
import java.io.BufferedOutputStream;
import java.io.BufferedReader;
import java.io.ByteArrayOutputStream;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.IOException;
import java.io.InputStreamReader;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.SocketTimeoutException;
import java.nio.charset.StandardCharsets;
import java.util.UUID;

/**
 * Sends text to the companion Android input method, which commits it through a real InputConnection.
 *
 * Android can only inject key events for characters available in the virtual keyboard layout. Persian (and any
 * non-ASCII) text therefore cannot be typed with KeyCharacterMap. The companion IME receives UTF-8 text over a
 * loopback socket and commits it with InputConnection.commitText(), which supports arbitrary Unicode.
 */
public final class ImeBridge {

    public enum Result {
        OK,
        FAILED,
        NOT_READY,
        TIMEOUT,
    }

    private static final String HELPER_PACKAGE = "com.scrcpy.bridge";
    private static final String IME_COMPONENT = HELPER_PACKAGE + "/.ScrcpyImeService";
    private static final String CONFIG_RECEIVER = HELPER_PACKAGE + "/.ConfigReceiver";

    private static final int TYPE_COMMIT_TEXT = 1;
    private static final int TYPE_SET_CLIPBOARD_TEXT = 2;
    private static final int TYPE_SET_CLIPBOARD_FILES = 4;
    private static final int ACK_TIMEOUT_MS = 2000;

    private final Object lock = new Object();
    private final String token = UUID.randomUUID().toString();

    private ServerSocket serverSocket;
    private Socket socket;
    private DataInputStream input;
    private DataOutputStream output;

    private Thread acceptThread;
    private volatile boolean closed;

    private String previousIme;
    private boolean imeSelected;

    private int nextRequestId = 1;

    private ImeBridge() {
    }

    /**
     * Start the bridge if the companion app is installed. Returns null when the bridge cannot be used.
     */
    public static ImeBridge start() {
        if (!isHelperInstalled()) {
            Ln.d("IME bridge helper not installed");
            return null;
        }

        ImeBridge bridge = new ImeBridge();
        if (!bridge.init()) {
            bridge.close();
            return null;
        }
        return bridge;
    }

    private static boolean isHelperInstalled() {
        String output = exec("pm", "path", HELPER_PACKAGE);
        return output.contains("package:");
    }

    private boolean init() {
        previousIme = exec("settings", "get", "secure", "default_input_method").trim();
        if (previousIme.isEmpty() || "null".equals(previousIme)) {
            previousIme = null;
        }

        // The client pushes clipboard files here with adb (as the shell user). The helper app must be able to
        // read this directory even though it is created by the shell: open it up for the helper process.
        String clipDir = "/sdcard/Android/data/" + HELPER_PACKAGE + "/files/clip";
        new java.io.File(clipDir).mkdirs();
        exec("chmod", "0777", clipDir);

        try {
            serverSocket = new ServerSocket();
            serverSocket.setReuseAddress(true);
            serverSocket.bind(new InetSocketAddress(InetAddress.getByName("127.0.0.1"), 0), 2);
        } catch (IOException e) {
            Ln.e("Could not create IME bridge socket", e);
            return false;
        }

        int port = serverSocket.getLocalPort();
        Ln.i("Starting IME bridge on port " + port);

        acceptThread = new Thread(this::acceptLoop, "ime-bridge-accept");
        acceptThread.setDaemon(true);
        acceptThread.start();

        // Configure the helper first, so that the IME connects as soon as the system creates it.
        exec("am", "broadcast", "-a", "com.scrcpy.bridge.CONFIGURE", "-n", CONFIG_RECEIVER,
                "--ei", "port", String.valueOf(port), "--es", "token", token);

        return true;
    }

    public boolean isReady() {
        synchronized (lock) {
            return socket != null && !socket.isClosed();
        }
    }

    /**
     * Select the companion IME and wait until it connects. Called lazily, when non-ASCII text is typed, so that
     * ASCII-only sessions never change the device keyboard.
     */
    public boolean ensureActive() {
        if (closed) {
            return false;
        }
        if (isReady()) {
            return true;
        }

        if (!imeSelected) {
            exec("ime", "enable", IME_COMPONENT);
            String result = exec("ime", "set", IME_COMPONENT);
            imeSelected = true;
            Ln.i("IME bridge selected: " + IME_COMPONENT + (result.isEmpty() ? "" : " (" + result + ")"));
        }

        long deadline = System.currentTimeMillis() + 2500;
        synchronized (lock) {
            while (!closed && (socket == null || socket.isClosed())) {
                long remaining = deadline - System.currentTimeMillis();
                if (remaining <= 0) {
                    break;
                }
                try {
                    lock.wait(remaining);
                } catch (InterruptedException e) {
                    Thread.currentThread().interrupt();
                    break;
                }
            }
            return socket != null && !socket.isClosed();
        }
    }

    private void acceptLoop() {
        while (!closed) {
            Socket s = null;
            try {
                s = serverSocket.accept();
                s.setTcpNoDelay(true);
                s.setSoTimeout(3000);

                DataInputStream in = new DataInputStream(new BufferedInputStream(s.getInputStream()));
                DataOutputStream out = new DataOutputStream(new BufferedOutputStream(s.getOutputStream()));

                String clientToken = in.readUTF();
                if (!token.equals(clientToken)) {
                    Ln.w("IME bridge rejected connection with invalid token");
                    s.close();
                    continue;
                }

                s.setSoTimeout(0);

                synchronized (lock) {
                    closeSocketLocked();
                    socket = s;
                    input = in;
                    output = out;
                    lock.notifyAll();
                }
                Ln.i("IME bridge connected");
            } catch (IOException e) {
                if (!closed) {
                    Ln.w("IME bridge accept error: " + e.getMessage());
                }
                if (s != null) {
                    try {
                        s.close();
                    } catch (IOException ignored) {
                        // ignore
                    }
                }
            }
        }
    }

    public Result sendText(String text) {
        return request(TYPE_COMMIT_TEXT, text.getBytes(StandardCharsets.UTF_8));
    }

    public Result setClipboardText(String text) {
        return request(TYPE_SET_CLIPBOARD_TEXT, text.getBytes(StandardCharsets.UTF_8));
    }

    public Result setClipboardFiles(String[] names, String[] mimeTypes) {
        try {
            ByteArrayOutputStream bytes = new ByteArrayOutputStream();
            DataOutputStream out = new DataOutputStream(bytes);
            out.writeShort(names.length);
            for (int i = 0; i < names.length; i++) {
                writeShortString(out, names[i]);
                writeShortString(out, mimeTypes[i]);
            }
            out.flush();
            return request(TYPE_SET_CLIPBOARD_FILES, bytes.toByteArray());
        } catch (IOException e) {
            // ByteArrayOutputStream never throws IOException
            return Result.FAILED;
        }
    }

    /**
     * Make pushed clipboard files readable by the helper application.
     *
     * The client pushes them with adb, so they are created by the shell user. The destination directory is
     * created by the shell too, which leaves it unreadable for the helper unless its permissions are opened.
     */
    public static void prepareClipboardFiles(String[] names) {
        String clipDir = "/sdcard/Android/data/" + HELPER_PACKAGE + "/files/clip";
        exec("chmod", "0777", clipDir);
        if (names != null) {
            for (String name : names) {
                if (name != null && !name.isEmpty()) {
                    exec("chmod", "0666", clipDir + "/" + name);
                }
            }
        }
    }

    /**
     * Publish clipboard files through the helper broadcast receiver.
     *
     * This does not require the companion IME to be bound, so it also works right after connecting or when
     * another keyboard is active.
     */
    public static boolean setClipboardFilesByBroadcast(String[] names, String[] mimeTypes) {
        if (names == null || mimeTypes == null || names.length == 0 || names.length != mimeTypes.length) {
            return false;
        }
        StringBuilder namesArg = new StringBuilder();
        StringBuilder mimesArg = new StringBuilder();
        for (int i = 0; i < names.length; i++) {
            if (i > 0) {
                namesArg.append(',');
                mimesArg.append(',');
            }
            namesArg.append(names[i]);
            mimesArg.append(mimeTypes[i]);
        }
        String output = exec("am", "broadcast",
                "-a", "com.scrcpy.bridge.SET_CLIPBOARD_FILES",
                "-n", HELPER_PACKAGE + "/.ClipboardReceiver",
                "--esa", "names", namesArg.toString(),
                "--esa", "mimeTypes", mimesArg.toString());
        Ln.i("Clipboard broadcast result: " + output.trim());
        return output.contains("Broadcast completed")
                && !output.toLowerCase(java.util.Locale.ROOT).contains("error");
    }

    private static void writeShortString(DataOutputStream out, String value) throws IOException {
        byte[] data = (value != null ? value : "").getBytes(StandardCharsets.UTF_8);
        out.writeShort(data.length);
        out.write(data);
    }

    private Result request(int type, byte[] payload) {
        synchronized (lock) {
            if (closed || socket == null || socket.isClosed() || output == null) {
                return Result.NOT_READY;
            }

            int requestId = nextRequestId++;
            try {
                output.writeInt(type);
                output.writeInt(requestId);
                output.writeInt(payload.length);
                output.write(payload);
                output.flush();

                socket.setSoTimeout(ACK_TIMEOUT_MS);
                int ackId = input.readInt();
                int status = input.readUnsignedByte();
                if (ackId != requestId) {
                    Ln.w("IME bridge unexpected ack id: " + ackId + " (expected " + requestId + ")");
                    return Result.FAILED;
                }
                return status == 1 ? Result.OK : Result.FAILED;
            } catch (SocketTimeoutException e) {
                Ln.w("IME bridge ack timeout");
                return Result.TIMEOUT;
            } catch (IOException e) {
                Ln.w("IME bridge write failed: " + e.getMessage());
                closeSocketLocked();
                return Result.FAILED;
            }
        }
    }

    public void close() {
        closed = true;

        synchronized (lock) {
            closeSocketLocked();
        }

        if (serverSocket != null) {
            try {
                serverSocket.close();
            } catch (IOException e) {
                // ignore
            }
        }
        if (acceptThread != null) {
            acceptThread.interrupt();
        }

        if (imeSelected) {
            restoreIme();
        }
    }

    private void restoreIme() {
        String current = exec("settings", "get", "secure", "default_input_method").trim();
        if (!IME_COMPONENT.equals(current)) {
            // The user changed the input method during the session; do not override their choice.
            return;
        }
        if (previousIme != null) {
            Ln.i("Restoring previous IME: " + previousIme);
            exec("ime", "set", previousIme);
        }
    }

    private void closeSocketLocked() {
        if (socket != null) {
            try {
                socket.close();
            } catch (IOException e) {
                // ignore
            }
            socket = null;
            input = null;
            output = null;
        }
    }

    private static String exec(String... cmd) {
        Process process = null;
        try {
            process = new ProcessBuilder(cmd).redirectErrorStream(true).start();
            BufferedReader reader = new BufferedReader(new InputStreamReader(process.getInputStream(), StandardCharsets.UTF_8));
            StringBuilder output = new StringBuilder();
            String line;
            while ((line = reader.readLine()) != null) {
                if (output.length() > 0) {
                    output.append('\n');
                }
                output.append(line);
            }
            process.waitFor();
            return output.toString();
        } catch (IOException | InterruptedException e) {
            Ln.w("Command failed: " + String.join(" ", cmd) + " (" + e.getMessage() + ")");
            if (e instanceof InterruptedException) {
                Thread.currentThread().interrupt();
            }
            return "";
        } finally {
            if (process != null) {
                process.destroy();
            }
        }
    }
}
