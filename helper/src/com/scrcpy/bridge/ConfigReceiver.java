package com.scrcpy.bridge;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.util.Log;

/**
 * Receives the loopback port and session token from the scrcpy server.
 *
 * The receiver is protected by android.permission.DUMP so that only adb/shell (which owns that permission) can
 * reconfigure the bridge. The token is still validated by the server on every connection.
 */
public class ConfigReceiver extends BroadcastReceiver {

    private static final String TAG = "ScrcpyIme";
    private static final String PREFS = "bridge";
    private static final String ACTION_CONFIGURE = "com.scrcpy.bridge.CONFIGURE";

    @Override
    public void onReceive(Context context, Intent intent) {
        String action = intent.getAction();
        if (action == null) {
            return;
        }

        if (ACTION_CONFIGURE.equals(action)) {
            int port = intent.getIntExtra("port", -1);
            String token = intent.getStringExtra("token");
            if (port <= 0 || token == null || token.isEmpty()) {
                Log.w(TAG, "Invalid bridge configuration ignored");
                return;
            }

            SharedPreferences prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
            prefs.edit()
                    .putInt("port", port)
                    .putString("token", token)
                    .commit();

            ScrcpyImeService.setConfig(port, token);
            Log.i(TAG, "Bridge configured on port " + port);
        }
    }
}
