package com.genymobile.scrcpy.control;

public final class DeviceMessage {

    public static final int TYPE_CLIPBOARD = 0;
    public static final int TYPE_ACK_CLIPBOARD = 1;
    public static final int TYPE_UHID_OUTPUT = 2;
    public static final int TYPE_CLIPBOARD_FILES = 3;

    private int type;
    private String text;
    private long sequence;
    private int id;
    private byte[] data;
    private String directory;
    private String[] names;
    private String[] mimeTypes;

    private DeviceMessage() {
    }

    public static DeviceMessage createClipboard(String text) {
        DeviceMessage event = new DeviceMessage();
        event.type = TYPE_CLIPBOARD;
        event.text = text;
        return event;
    }

    public static DeviceMessage createAckClipboard(long sequence) {
        DeviceMessage event = new DeviceMessage();
        event.type = TYPE_ACK_CLIPBOARD;
        event.sequence = sequence;
        return event;
    }

    public static DeviceMessage createUhidOutput(int id, byte[] data) {
        DeviceMessage event = new DeviceMessage();
        event.type = TYPE_UHID_OUTPUT;
        event.id = id;
        event.data = data;
        return event;
    }

    public static DeviceMessage createClipboardFiles(String directory, String[] names, String[] mimeTypes) {
        DeviceMessage event = new DeviceMessage();
        event.type = TYPE_CLIPBOARD_FILES;
        event.directory = directory;
        event.names = names;
        event.mimeTypes = mimeTypes;
        return event;
    }

    public int getType() {
        return type;
    }

    public String getText() {
        return text;
    }

    public long getSequence() {
        return sequence;
    }

    public int getId() {
        return id;
    }

    public byte[] getData() {
        return data;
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
