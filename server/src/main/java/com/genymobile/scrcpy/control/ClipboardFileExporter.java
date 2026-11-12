package com.genymobile.scrcpy.control;

import com.genymobile.scrcpy.FakeContext;
import com.genymobile.scrcpy.util.Ln;

import android.content.ClipData;
import android.content.ContentResolver;
import android.database.Cursor;
import android.net.Uri;
import android.provider.OpenableColumns;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;

/**
 * Exports the content URIs of the device clipboard to files readable by the scrcpy client.
 *
 * The server runs as the shell user, so it can copy the clipboard content to /data/local/tmp, where the client can
 * fetch it with "adb pull". Copying (rather than streaming) keeps the protocol simple and works for any provider.
 */
public final class ClipboardFileExporter {

    private static final String BASE_DIR = "/data/local/tmp/scrcpy-clip";
    private static final long MAX_FILE_BYTES = 1024L * 1024 * 1024; // 1 GiB per file
    private static final long MAX_TOTAL_BYTES = 1536L * 1024 * 1024; // 1.5 GiB per clipboard
    private static final long STALE_SESSION_MS = 24L * 60 * 60 * 1000;

    public static final class Exported {
        private final String directory;
        private final String[] names;
        private final String[] mimeTypes;

        private Exported(String directory, String[] names, String[] mimeTypes) {
            this.directory = directory;
            this.names = names;
            this.mimeTypes = mimeTypes;
        }

        public String getDirectory() {
            return directory;
        }

        public String[] getNames() {
            return names;
        }

        public String[] getMimeTypes() {
            return mimeTypes;
        }
    }

    private ClipboardFileExporter() {
        // not instantiable
    }

    /**
     * Export all URI items from the given clip. Returns null if the clip contains no readable URI.
     */
    public static Exported export(ClipData clip) {
        if (clip == null || clip.getItemCount() == 0) {
            return null;
        }

        List<Uri> uris = new ArrayList<>();
        for (int i = 0; i < clip.getItemCount(); i++) {
            Uri uri = clip.getItemAt(i).getUri();
            if (uri != null) {
                uris.add(uri);
            }
        }
        if (uris.isEmpty()) {
            return null;
        }

        ContentResolver resolver = FakeContext.get().getContentResolver();
        String session = String.format(Locale.US, "s%d-%d", android.os.Process.myPid(), System.currentTimeMillis());
        File dir = new File(BASE_DIR, session);
        if (!dir.mkdirs()) {
            Ln.w("Could not create clipboard export directory: " + dir);
            return null;
        }

        List<String> names = new ArrayList<>();
        List<String> mimeTypes = new ArrayList<>();
        Set<String> usedNames = new HashSet<>();
        long totalBytes = 0;

        for (int i = 0; i < uris.size(); i++) {
            Uri uri = uris.get(i);
            String mime = resolver.getType(uri);
            if (mime == null) {
                mime = clip.getDescription().getMimeType(i < clip.getDescription().getMimeTypeCount() ? i : 0);
            }
            if (mime == null) {
                mime = "application/octet-stream";
            }

            String name = queryDisplayName(resolver, uri);
            if (name == null) {
                name = uri.getLastPathSegment();
            }
            if (name == null || name.isEmpty()) {
                name = "clip-" + (i + 1) + extensionForMime(mime);
            }
            name = sanitize(name, usedNames);

            File file = new File(dir, name);
            long copied;
            try {
                copied = copy(resolver, uri, file, MAX_FILE_BYTES);
            } catch (SecurityException e) {
                Ln.w("No permission to read clipboard URI " + uri + ": " + e.getMessage());
                continue;
            } catch (IOException e) {
                Ln.w("Could not export clipboard URI " + uri + ": " + e.getMessage());
                continue;
            }

            if (copied <= 0) {
                Ln.w("Clipboard URI is empty or too large: " + uri);
                file.delete();
                continue;
            }
            if (totalBytes + copied > MAX_TOTAL_BYTES) {
                Ln.w("Clipboard files exceed the total size limit, ignoring the rest");
                file.delete();
                break;
            }

            totalBytes += copied;
            names.add(name);
            mimeTypes.add(mime);
            Ln.d("Exported clipboard file: " + name + " (" + copied + " bytes, " + mime + ")");
        }

        if (names.isEmpty()) {
            deleteRecursively(dir);
            return null;
        }

        return new Exported(dir.getAbsolutePath(), names.toArray(new String[0]), mimeTypes.toArray(new String[0]));
    }

    /**
     * Remove session directories left behind by previous scrcpy servers.
     */
    public static void cleanupOldSessions() {
        File base = new File(BASE_DIR);
        File[] children = base.listFiles();
        if (children == null) {
            return;
        }
        long now = System.currentTimeMillis();
        for (File child : children) {
            if (child.isDirectory() && now - child.lastModified() > STALE_SESSION_MS) {
                deleteRecursively(child);
            }
        }
    }

    private static String queryDisplayName(ContentResolver resolver, Uri uri) {
        try (Cursor cursor = resolver.query(uri, new String[]{OpenableColumns.DISPLAY_NAME}, null, null, null)) {
            if (cursor != null && cursor.moveToFirst()) {
                int column = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME);
                if (column >= 0) {
                    return cursor.getString(column);
                }
            }
        } catch (RuntimeException e) {
            Ln.d("Could not query display name for " + uri + ": " + e.getMessage());
        }
        return null;
    }

    private static long copy(ContentResolver resolver, Uri uri, File destination, long maxBytes) throws IOException {
        try (InputStream in = resolver.openInputStream(uri)) {
            if (in == null) {
                throw new IOException("openInputStream() returned null");
            }
            try (OutputStream out = new FileOutputStream(destination)) {
                byte[] buffer = new byte[64 * 1024];
                long total = 0;
                int r;
                while ((r = in.read(buffer)) != -1) {
                    total += r;
                    if (total > maxBytes) {
                        throw new IOException("File exceeds the size limit");
                    }
                    out.write(buffer, 0, r);
                }
                return total;
            }
        }
    }

    private static String sanitize(String name, Set<String> usedNames) {
        StringBuilder sb = new StringBuilder(name.length());
        for (int i = 0; i < name.length(); i++) {
            char c = name.charAt(i);
            if (c == '/' || c == '\\' || c == '\0' || Character.isISOControl(c)) {
                sb.append('_');
            } else {
                sb.append(c);
            }
        }
        String clean = sb.toString().trim();
        if (clean.isEmpty() || ".".equals(clean) || "..".equals(clean)) {
            clean = "clip";
        }
        if (clean.length() > 120) {
            String extension = extensionOf(clean);
            clean = clean.substring(0, 120 - extension.length()) + extension;
        }

        String candidate = clean;
        int index = 2;
        while (!usedNames.add(candidate)) {
            String extension = extensionOf(clean);
            String base = clean.substring(0, clean.length() - extension.length());
            candidate = base + "-" + index + extension;
            index++;
        }
        return candidate;
    }

    private static String extensionOf(String name) {
        int dot = name.lastIndexOf('.');
        if (dot > 0 && dot < name.length() - 1 && name.length() - dot <= 10) {
            return name.substring(dot);
        }
        return "";
    }

    private static String extensionForMime(String mime) {
        switch (mime) {
            case "image/png":
                return ".png";
            case "image/jpeg":
                return ".jpg";
            case "image/gif":
                return ".gif";
            case "image/webp":
                return ".webp";
            case "video/mp4":
                return ".mp4";
            case "video/webm":
                return ".webm";
            case "audio/mpeg":
                return ".mp3";
            case "application/pdf":
                return ".pdf";
            case "text/plain":
                return ".txt";
            default:
                return "";
        }
    }

    private static void deleteRecursively(File file) {
        if (file.isDirectory()) {
            File[] children = file.listFiles();
            if (children != null) {
                for (File child : children) {
                    deleteRecursively(child);
                }
            }
        }
        file.delete();
    }
}
