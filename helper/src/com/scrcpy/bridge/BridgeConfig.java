package com.scrcpy.bridge;

final class BridgeConfig {

    final int port;
    final String token;

    BridgeConfig(int port, String token) {
        this.port = port;
        this.token = token;
    }
}
