package com.scrcpy.bridge;

import android.content.ClipData;
import android.content.ClipDescription;
import android.content.ClipboardManager;
import android.content.Context;
import android.net.Uri;
import android.util.Log;

import java.io.File;
import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;

/**
 * Publishes clipboard files pushed by the client as content URIs.
 *
 * Both the input method and the broadcast receiver use this class, so file paste works even when the
 * companion IME has not been bound as the active input method yet.
 */
final class ClipboardStore {

    private static final String TAG = "ScrcpyIme";

    // Clipboard files pushed by the client are transient; remove stale ones.
    private static final long CLIPBOARD_FILE_MAX_AGE_MS = 24L * 60 * 60 * 1000;

    private ClipboardStore() {
        // not instantiable
    }

    static boolean setFiles(Context context, String[] names, String[] mimeTypes) {
        boolean ok = false;
        try {
            ClipboardManager cm = (ClipboardManager) context.getSystemService(Context.CLIPBOARD_SERVICE);
            if (cm != null && names != null && names.length > 0) {
                File dir = ClipboardFileProvider.clipDir(context);
                Log.i(TAG, "Clipboard dir: " + dir.getAbsolutePath()
                        + " exists=" + dir.exists() + " canRead=" + dir.canRead());
                cleanupOldClipboardFiles(dir);

                List<Uri> uris = new ArrayList<>();
                Set<String> types = new LinkedHashSet<>();
                for (int i = 0; i < names.length; i++) {
                    String name = names[i];
                    if (name == null || name.isEmpty()) {
                        continue;
                    }
                    File file = new File(dir, name);
                    if (!file.isFile()) {
                        Log.w(TAG, "Clipboard file missing: " + name
                                + " path=" + file.getAbsolutePath()
                                + " exists=" + file.exists()
                                + " canRead=" + file.canRead()
                                + " len=" + file.length());
                        continue;
                    }
                    String mime = mimeTypes != null && i < mimeTypes.length && mimeTypes[i] != null && !mimeTypes[i].isEmpty()
                            ? mimeTypes[i] : "application/octet-stream";
                    types.add(mime);
                    uris.add(ClipboardFileProvider.uriFor(name));
                }

                if (!uris.isEmpty()) {
                    String[] mimeArray = types.toArray(new String[0]);
                    ClipData clip = new ClipData(new ClipDescription("scrcpy", mimeArray), new ClipData.Item(uris.get(0)));
                    for (int i = 1; i < uris.size(); i++) {
                        clip.addItem(new ClipData.Item(uris.get(i)));
                    }
                    cm.setPrimaryClip(clip);
                    ok = true;
                    Log.i(TAG, "Clipboard set to " + uris.size() + " file(s)");
                }
            }
        } catch (Throwable t) {
            Log.w(TAG, "Could not set file clipboard", t);
        }
        return ok;
    }

    private static void cleanupOldClipboardFiles(File dir) {
        File[] files = dir.listFiles();
        if (files == null) {
            return;
        }
        long cutoff = System.currentTimeMillis() - CLIPBOARD_FILE_MAX_AGE_MS;
        for (File file : files) {
            if (file.isFile() && file.lastModified() < cutoff) {
                if (!file.delete()) {
                    Log.d(TAG, "Could not delete old clipboard file: " + file.getName());
                }
            }
        }
    }
}
