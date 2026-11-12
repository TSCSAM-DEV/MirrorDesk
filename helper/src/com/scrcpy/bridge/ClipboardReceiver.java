package com.scrcpy.bridge;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.util.Log;

/**
 * Publishes clipboard files pushed by the client without requiring the companion IME to be bound.
 *
 * The scrcpy server sends this broadcast after pushing the files. The helper owns the content provider, so
 * clipboard URIs it publishes keep their read grants for the application receiving the paste.
 */
public class ClipboardReceiver extends BroadcastReceiver {

    static final String ACTION = "com.scrcpy.bridge.SET_CLIPBOARD_FILES";
    private static final String TAG = "ScrcpyIme";

    @Override
    public void onReceive(Context context, Intent intent) {
        String action = intent.getAction();
        if (!ACTION.equals(action)) {
            return;
        }

        String[] names = intent.getStringArrayExtra("names");
        String[] mimeTypes = intent.getStringArrayExtra("mimeTypes");
        boolean ok = ClipboardStore.setFiles(context, names, mimeTypes);
        Log.i(TAG, "Clipboard broadcast: ok=" + ok);
        setResultCode(ok ? 1 : 0);
    }
}
