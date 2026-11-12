package com.genymobile.scrcpy.wrappers;

import com.genymobile.scrcpy.FakeContext;

import android.content.ClipData;
import android.content.ClipDescription;
import android.content.Context;
import android.net.Uri;

import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;

public final class ClipboardManager {
    private final android.content.ClipboardManager manager;

    static ClipboardManager create() {
        android.content.ClipboardManager manager = (android.content.ClipboardManager) FakeContext.get().getSystemService(Context.CLIPBOARD_SERVICE);
        if (manager == null) {
            // Some devices have no clipboard manager
            // <https://github.com/Genymobile/scrcpy/issues/1440>
            // <https://github.com/Genymobile/scrcpy/issues/1556>
            return null;
        }
        return new ClipboardManager(manager);
    }

    private ClipboardManager(android.content.ClipboardManager manager) {
        this.manager = manager;
    }

    public CharSequence getText() {
        ClipData clipData = manager.getPrimaryClip();
        if (clipData == null || clipData.getItemCount() == 0) {
            return null;
        }
        return clipData.getItemAt(0).getText();
    }

    public ClipData getPrimaryClip() {
        return manager.getPrimaryClip();
    }

    public boolean setText(CharSequence text) {
        ClipData clipData = ClipData.newPlainText(null, text);
        manager.setPrimaryClip(clipData);
        return true;
    }

    public boolean setUris(List<Uri> uris, List<String> mimeTypes) {
        if (uris.isEmpty()) {
            return false;
        }

        Set<String> types = new LinkedHashSet<>();
        for (int i = 0; i < uris.size(); i++) {
            String mime = i < mimeTypes.size() ? mimeTypes.get(i) : null;
            types.add(mime != null && !mime.isEmpty() ? mime : "application/octet-stream");
        }

        ClipDescription description = new ClipDescription("scrcpy", types.toArray(new String[0]));
        ClipData clipData = new ClipData(description, new ClipData.Item(uris.get(0)));
        for (int i = 1; i < uris.size(); i++) {
            clipData.addItem(new ClipData.Item(uris.get(i)));
        }
        manager.setPrimaryClip(clipData);
        return true;
    }

    public void addPrimaryClipChangedListener(android.content.ClipboardManager.OnPrimaryClipChangedListener listener) {
        manager.addPrimaryClipChangedListener(listener);
    }
}
