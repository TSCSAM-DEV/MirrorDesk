package com.scrcpy.bridge;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;
import android.webkit.MimeTypeMap;

import java.io.File;
import java.io.FileNotFoundException;

/**
 * Serves clipboard payloads (images, videos, documents) to applications that paste them.
 *
 * The provider is not exported: access is granted per-URI by the Android clipboard service when the item is pasted.
 */
public class ClipboardFileProvider extends ContentProvider {

    static final String AUTHORITY = "com.scrcpy.bridge.files";
    private static final String PATH = "clip";

    static File clipDir(Context context) {
        // Use the external files directory so that the files can also be written by adb (shell) before the
        // clipboard URI is published. The app itself always has read access to this directory.
        File base = context.getExternalFilesDir(null);
        if (base == null) {
            // Some devices return null before external storage is fully mounted; the conventional path is still
            // valid and writable by the owning app.
            base = new File("/sdcard/Android/data/" + context.getPackageName() + "/files");
        }
        File dir = new File(base, PATH);
        if (!dir.exists()) {
            dir.mkdirs();
        }
        return dir;
    }

    static Uri uriFor(String name) {
        return Uri.parse("content://" + AUTHORITY + "/" + PATH + "/" + Uri.encode(name));
    }

    @Override
    public boolean onCreate() {
        Context context = getContext();
        if (context != null) {
            clipDir(context);
        }
        return true;
    }

    @Override
    public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
        if (!"r".equals(mode)) {
            throw new FileNotFoundException("Read-only provider");
        }
        File file = resolve(uri);
        return ParcelFileDescriptor.open(file, ParcelFileDescriptor.MODE_READ_ONLY);
    }

    @Override
    public String getType(Uri uri) {
        String name = uri.getLastPathSegment();
        if (name == null) {
            return "application/octet-stream";
        }
        int dot = name.lastIndexOf('.');
        if (dot >= 0 && dot < name.length() - 1) {
            String extension = name.substring(dot + 1).toLowerCase();
            String mime = MimeTypeMap.getSingleton().getMimeTypeFromExtension(extension);
            if (mime != null) {
                return mime;
            }
        }
        return "application/octet-stream";
    }

    @Override
    public Cursor query(Uri uri, String[] projection, String selection, String[] selectionArgs, String sortOrder) {
        File file = resolve(uri);
        String[] columns = projection != null ? projection
                : new String[]{OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE};
        MatrixCursor cursor = new MatrixCursor(columns, 1);
        Object[] row = new Object[columns.length];
        for (int i = 0; i < columns.length; i++) {
            if (OpenableColumns.DISPLAY_NAME.equals(columns[i])) {
                row[i] = file.getName();
            } else if (OpenableColumns.SIZE.equals(columns[i])) {
                row[i] = file.length();
            } else {
                row[i] = null;
            }
        }
        cursor.addRow(row);
        return cursor;
    }

    @Override
    public Uri insert(Uri uri, ContentValues values) {
        throw new UnsupportedOperationException("Not supported");
    }

    @Override
    public int delete(Uri uri, String selection, String[] selectionArgs) {
        return 0;
    }

    @Override
    public int update(Uri uri, ContentValues values, String selection, String[] selectionArgs) {
        return 0;
    }

    private File resolve(Uri uri) {
        String name = uri.getLastPathSegment();
        if (name == null || name.isEmpty() || name.contains("/") || name.contains("..")) {
            throw new IllegalArgumentException("Invalid path");
        }
        File dir = clipDir(getContext());
        File file = new File(dir, name);
        try {
            if (!file.getCanonicalPath().startsWith(dir.getCanonicalPath() + File.separator)) {
                throw new IllegalArgumentException("Invalid path");
            }
        } catch (java.io.IOException e) {
            throw new IllegalArgumentException("Invalid path", e);
        }
        return file;
    }
}
