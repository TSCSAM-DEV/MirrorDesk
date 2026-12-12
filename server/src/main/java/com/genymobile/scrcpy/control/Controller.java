package com.genymobile.scrcpy.control;

import com.genymobile.scrcpy.AndroidVersions;
import com.genymobile.scrcpy.AsyncProcessor;
import com.genymobile.scrcpy.CleanUp;
import com.genymobile.scrcpy.Options;
import com.genymobile.scrcpy.device.Device;
import com.genymobile.scrcpy.display.DisplayInfo;
import com.genymobile.scrcpy.model.DeviceApp;
import com.genymobile.scrcpy.model.Point;
import com.genymobile.scrcpy.model.Position;
import com.genymobile.scrcpy.model.Size;
import com.genymobile.scrcpy.util.Ln;
import com.genymobile.scrcpy.util.LogUtils;
import com.genymobile.scrcpy.video.CameraCapture;
import com.genymobile.scrcpy.video.CaptureControl;
import com.genymobile.scrcpy.video.NewDisplayCapture;
import com.genymobile.scrcpy.video.SurfaceCapture;
import com.genymobile.scrcpy.video.VideoSource;
import com.genymobile.scrcpy.video.VirtualDisplayListener;
import com.genymobile.scrcpy.wrappers.ClipboardManager;
import com.genymobile.scrcpy.wrappers.InputManager;
import com.genymobile.scrcpy.wrappers.ServiceManager;

import android.content.ClipData;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.SystemClock;
import android.util.Pair;
import android.view.InputDevice;
import android.view.KeyCharacterMap;
import android.view.KeyEvent;
import android.view.MotionEvent;

import java.io.File;
import java.io.IOException;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicReference;

public class Controller implements AsyncProcessor, VirtualDisplayListener {

    /*
     * For event injection, there are two display ids:
     *  - the displayId passed to the constructor (which comes from --display-id passed by the client, 0 for the main display);
     *  - the virtualDisplayId used for mirroring, notified by the capture instance via the VirtualDisplayListener interface.
     *
     * (In case the ScreenCapture uses the "SurfaceControl API", then both ids are equals, but this is an implementation detail.)
     *
     * In order to make events work correctly in all cases:
     *  - virtualDisplayId must be used for events relative to the display (mouse and touch events with coordinates);
     *  - displayId must be used for other events (like key events).
     *
     * If a new separate virtual display is created (using --new-display), then displayId == Device.DISPLAY_ID_NONE. In that case, all events are
     * sent to the virtual display id.
     */

    private static final class DisplayData {
        private final int virtualDisplayId;
        private final PositionMapper positionMapper;

        private DisplayData(int virtualDisplayId, PositionMapper positionMapper) {
            this.virtualDisplayId = virtualDisplayId;
            this.positionMapper = positionMapper;
        }
    }

    private static final int DEFAULT_DEVICE_ID = 0;

    // control_msg.h values of the pointerId field in inject_touch_event message
    private static final int POINTER_ID_MOUSE = -1;

    // Interval between simulated user activity events
    private static final long KEEP_ACTIVE_INTERVAL_MS = 4000;

    private static final ScheduledExecutorService EXECUTOR = Executors.newSingleThreadScheduledExecutor();
    private ExecutorService startAppExecutor;

    private Thread thread;
    private Thread keepActiveThread;

    private UhidManager uhidManager;

    private final ImeBridge imeBridge;

    private final boolean camera;
    private final int displayId;
    private final boolean supportsInputEvents;
    private final ControlChannel controlChannel;
    private final CleanUp cleanUp;
    private final DeviceMessageSender sender;
    private final boolean clipboardAutosync;
    private final boolean powerOn;
    private final boolean keepActive;

    private final KeyCharacterMap charMap = KeyCharacterMap.load(KeyCharacterMap.VIRTUAL_KEYBOARD);

    private final AtomicBoolean isSettingClipboard = new AtomicBoolean();

    /** Restores the previous clipboard text after a paste fallback, without blocking the control thread. */
    private final ScheduledExecutorService clipboardRestoreExecutor =
            Executors.newSingleThreadScheduledExecutor();
    private static final long CLIPBOARD_RESTORE_DELAY_MS = 700;

    private final AtomicReference<DisplayData> displayData = new AtomicReference<>();
    private final Object displayDataAvailable = new Object(); // condition variable

    private long lastTouchDown;
    private final PointersState pointersState = new PointersState();
    private final MotionEvent.PointerProperties[] pointerProperties = new MotionEvent.PointerProperties[PointersState.MAX_POINTERS];
    private final MotionEvent.PointerCoords[] pointerCoords = new MotionEvent.PointerCoords[PointersState.MAX_POINTERS];

    private boolean keepDisplayPowerOff;

    // Used for resetting video encoding on RESET_VIDEO message or for sending camera controls
    private SurfaceCapture surfaceCapture;

    public Controller(ControlChannel controlChannel, CleanUp cleanUp, Options options) {
        this.camera = options.getVideoSource() == VideoSource.CAMERA;
        this.controlChannel = controlChannel;
        this.cleanUp = cleanUp;

        if (this.camera) {
            // Unused for camera
            this.displayId = Device.DISPLAY_ID_NONE;
            this.supportsInputEvents = false;
            this.sender = null;
            this.clipboardAutosync = false;
            this.powerOn = false;
            this.keepActive = false;
            this.imeBridge = null;
            return;
        }

        this.displayId = options.getDisplayId();

        this.clipboardAutosync = options.getClipboardAutosync();
        this.powerOn = options.getPowerOn();
        this.keepActive = options.getKeepActive();
        initPointers();
        sender = new DeviceMessageSender(controlChannel);

        supportsInputEvents = Device.supportsInputEvents(displayId);
        if (!supportsInputEvents) {
            Ln.w("Input events are not supported for secondary displays before Android 10");
        }

        // Unicode text injection goes through the companion IME when it is installed.
        imeBridge = ImeBridge.start();
        ClipboardFileExporter.cleanupOldSessions();

        // Make sure the clipboard manager is always created from the main thread (even if clipboardAutosync is disabled)
        ClipboardManager clipboardManager = ServiceManager.getClipboardManager();
        if (clipboardAutosync) {
            // If control and autosync are enabled, synchronize Android clipboard to the computer automatically
            if (clipboardManager != null) {
                clipboardManager.addPrimaryClipChangedListener(() -> {
                    if (isSettingClipboard.get()) {
                        // This is a notification for the change we are currently applying, ignore it
                        return;
                    }
                    // Exporting large clipboard files may block, so do it outside the clipboard callback thread.
                    EXECUTOR.execute(() -> {
                        if (!isSettingClipboard.get()) {
                            sendClipboardToClient();
                        }
                    });
                });
            } else {
                Ln.w("No clipboard manager, copy-paste between device and computer will not work");
            }
        }
    }

    @Override
    public void onNewVirtualDisplay(int virtualDisplayId, PositionMapper positionMapper) {
        DisplayData data = new DisplayData(virtualDisplayId, positionMapper);
        DisplayData old = this.displayData.getAndSet(data);
        if (old == null) {
            // The very first time the Controller is notified of a new virtual display
            synchronized (displayDataAvailable) {
                displayDataAvailable.notify();
            }
        }
    }

    public void setSurfaceCapture(SurfaceCapture surfaceCapture) {
        this.surfaceCapture = surfaceCapture;
    }

    private UhidManager getUhidManager() {
        if (uhidManager == null) {
            int uhidDisplayId = displayId;
            if (Build.VERSION.SDK_INT >= AndroidVersions.API_35_ANDROID_15) {
                if (displayId == Device.DISPLAY_ID_NONE) {
                    // Mirroring a new virtual display id (using --new-display-id feature) on Android >= 15, where the UHID mouse pointer can be
                    // associated to the virtual display
                    try {
                        // Wait for at most 1 second until a virtual display id is known
                        DisplayData data = waitDisplayData(1000);
                        if (data != null) {
                            uhidDisplayId = data.virtualDisplayId;
                        }
                    } catch (InterruptedException e) {
                        // do nothing
                    }
                }
            }

            String displayUniqueId = null;
            if (uhidDisplayId > 0) {
                // Ignore Device.DISPLAY_ID_NONE and 0 (main display)
                DisplayInfo displayInfo = ServiceManager.getDisplayManager().getDisplayInfo(uhidDisplayId);
                if (displayInfo != null) {
                    displayUniqueId = displayInfo.getUniqueId();
                }
            }
            uhidManager = new UhidManager(sender, displayUniqueId);
        }

        return uhidManager;
    }

    private void initPointers() {
        for (int i = 0; i < PointersState.MAX_POINTERS; ++i) {
            MotionEvent.PointerProperties props = new MotionEvent.PointerProperties();
            props.toolType = MotionEvent.TOOL_TYPE_FINGER;

            MotionEvent.PointerCoords coords = new MotionEvent.PointerCoords();
            coords.orientation = 0;
            coords.size = 0;

            pointerProperties[i] = props;
            pointerCoords[i] = coords;
        }
    }

    private void control() throws IOException {
        // on start, power on the device
        if (!camera && powerOn && displayId == 0 && !Device.isScreenOn(displayId)) {
            Device.pressReleaseKeycode(KeyEvent.KEYCODE_POWER, displayId, Device.INJECT_MODE_ASYNC);

            // dirty hack
            // After POWER is injected, the device is powered on asynchronously.
            // To turn the device screen off while mirroring, the client will send a message that
            // would be handled before the device is actually powered on, so its effect would
            // be "canceled" once the device is turned back on.
            // Adding this delay prevents to handle the message before the device is actually
            // powered on.
            SystemClock.sleep(500);
        }

        boolean alive = true;
        while (!Thread.currentThread().isInterrupted() && alive) {
            alive = handleEvent();
        }
    }

    private void startKeepActiveThread() {
        keepActiveThread = new Thread(() -> {
            try {
                while (true) {
                    Thread.sleep(KEEP_ACTIVE_INTERVAL_MS);
                    int actionDisplayId = getActionDisplayId();
                    if (actionDisplayId != Device.DISPLAY_ID_NONE) {
                        Device.keepActive(actionDisplayId);
                    }
                }
            } catch (InterruptedException e) {
                // ignore
            } catch (Throwable e) {
                Ln.e("Keep active error", e);
            } finally {
                Ln.d("Keep active thread stopped");
            }
        });
        keepActiveThread.setName("keep-active");
        keepActiveThread.setDaemon(true);
        keepActiveThread.start();
    }

    @Override
    public void start(TerminationListener listener) {
        if (keepActive) {
            startKeepActiveThread();
        }

        thread = new Thread(() -> {
            try {
                control();
            } catch (IOException e) {
                Ln.e("Controller error", e);
            } finally {
                Ln.d("Controller stopped");
                if (uhidManager != null) {
                    uhidManager.closeAll();
                }
                listener.onTerminated(true);
            }
        }, "control-recv");
        thread.start();
        if (sender != null) {
            sender.start();
        }
    }

    @Override
    public void stop() {
        if (imeBridge != null) {
            imeBridge.close();
        }
        if (keepActiveThread != null) {
            keepActiveThread.interrupt();
        }
        if (thread != null) {
            thread.interrupt();
        }
        if (sender != null) {
            sender.stop();
        }
    }

    @Override
    public void join() throws InterruptedException {
        if (thread != null) {
            thread.join();
        }
        if (sender != null) {
            sender.join();
        }
    }

    private boolean handleEvent() throws IOException {
        ControlMessage msg;
        try {
            msg = controlChannel.recv();
        } catch (ControlProtocolException e) {
            Ln.e("Control protocol error", e);
            return false;
        } catch (IOException e) {
            // this is expected on close
            return false;
        }

        int type = msg.getType();

        // Events for all sources (display or camera)
        switch (type) {
            case ControlMessage.TYPE_RESET_VIDEO:
                resetVideo();
                return true;
            default:
                // fall through
        }

        if (!camera) {
            switch (type) {
                case ControlMessage.TYPE_INJECT_KEYCODE:
                    if (supportsInputEvents) {
                        injectKeycode(msg.getAction(), msg.getKeycode(), msg.getRepeat(), msg.getMetaState());
                    }
                    return true;
                case ControlMessage.TYPE_INJECT_TEXT:
                    if (supportsInputEvents) {
                        injectText(msg.getText());
                    }
                    return true;
                case ControlMessage.TYPE_INJECT_TOUCH_EVENT:
                    if (supportsInputEvents) {
                        injectTouch(
                                msg.getAction(), msg.getPointerId(), msg.getPosition(), msg.getPressure(), msg.getActionButton(), msg.getButtons());
                    }
                    return true;
                case ControlMessage.TYPE_INJECT_SCROLL_EVENT:
                    if (supportsInputEvents) {
                        injectScroll(msg.getPosition(), msg.getHScroll(), msg.getVScroll(), msg.getButtons());
                    }
                    return true;
                case ControlMessage.TYPE_BACK_OR_SCREEN_ON:
                    if (supportsInputEvents) {
                        pressBackOrTurnScreenOn(msg.getAction());
                    }
                    return true;
                case ControlMessage.TYPE_EXPAND_NOTIFICATION_PANEL:
                    Device.expandNotificationPanel();
                    return true;
                case ControlMessage.TYPE_EXPAND_SETTINGS_PANEL:
                    Device.expandSettingsPanel();
                    return true;
                case ControlMessage.TYPE_COLLAPSE_PANELS:
                    Device.collapsePanels();
                    return true;
                case ControlMessage.TYPE_GET_CLIPBOARD:
                    getClipboard(msg.getCopyKey());
                    return true;
                case ControlMessage.TYPE_SET_CLIPBOARD:
                    setClipboard(msg.getText(), msg.getPaste(), msg.getSequence());
                    return true;
                case ControlMessage.TYPE_SET_CLIPBOARD_FILES:
                    setClipboardFiles(msg.getNames(), msg.getMimeTypes(), msg.getPaste(), msg.getSequence());
                    return true;
                case ControlMessage.TYPE_SET_DISPLAY_POWER:
                    if (supportsInputEvents) {
                        setDisplayPower(msg.getOn());
                    }
                    return true;
                case ControlMessage.TYPE_ROTATE_DEVICE:
                    int actionDisplayId = getActionDisplayId();
                    if (actionDisplayId != Device.DISPLAY_ID_NONE) {
                        Device.rotateDevice(actionDisplayId);
                    }
                    return true;
                case ControlMessage.TYPE_UHID_CREATE:
                    getUhidManager().open(msg.getId(), msg.getVendorId(), msg.getProductId(), msg.getText(), msg.getData());
                    return true;
                case ControlMessage.TYPE_UHID_INPUT:
                    getUhidManager().writeInput(msg.getId(), msg.getData());
                    return true;
                case ControlMessage.TYPE_UHID_DESTROY:
                    getUhidManager().close(msg.getId());
                    return true;
                case ControlMessage.TYPE_OPEN_HARD_KEYBOARD_SETTINGS:
                    openHardKeyboardSettings();
                    return true;
                case ControlMessage.TYPE_START_APP:
                    startAppAsync(msg.getText());
                    return true;
                case ControlMessage.TYPE_RESIZE_DISPLAY:
                    resizeDisplay(msg.getWidth(), msg.getHeight());
                    return true;
                case ControlMessage.TYPE_SCAN_FILE:
                    scanFile(msg.getText());
                    return true;
                default:
                    // fall through
            }
        } else {
            assert surfaceCapture instanceof CameraCapture;
            CameraCapture cameraCapture = (CameraCapture) surfaceCapture;
            switch (type) {
                case ControlMessage.TYPE_CAMERA_SET_TORCH:
                    cameraCapture.setTorchEnabled(msg.getOn());
                    return true;
                case ControlMessage.TYPE_CAMERA_ZOOM_IN:
                    cameraCapture.zoomIn();
                    return true;
                case ControlMessage.TYPE_CAMERA_ZOOM_OUT:
                    cameraCapture.zoomOut();
                    return true;
                default:
                    // fall through
            }
        }

        throw new AssertionError("Unexpected message type: " + type);
    }

    private boolean injectKeycode(int action, int keycode, int repeat, int metaState) {
        if (keepDisplayPowerOff && action == KeyEvent.ACTION_UP && (keycode == KeyEvent.KEYCODE_POWER || keycode == KeyEvent.KEYCODE_WAKEUP)) {
            assert displayId != Device.DISPLAY_ID_NONE;
            scheduleDisplayPowerOff(displayId);
        }
        return injectKeyEvent(action, keycode, repeat, metaState, Device.INJECT_MODE_ASYNC);
    }

    private boolean injectChar(char c) {
        String decomposed = KeyComposition.decompose(c);
        char[] chars = decomposed != null ? decomposed.toCharArray() : new char[]{c};
        KeyEvent[] events = charMap.getEvents(chars);
        if (events == null) {
            return false;
        }

        int actionDisplayId = getActionDisplayId();
        if (actionDisplayId != Device.DISPLAY_ID_NONE) {
            for (KeyEvent event : events) {
                if (!Device.injectEvent(event, actionDisplayId, Device.INJECT_MODE_ASYNC)) {
                    return false;
                }
            }
        }
        return true;
    }

    private int injectText(String text) {
        if (imeBridge != null) {
            boolean nonAscii = !isAscii(text);
            if (!nonAscii && !imeBridge.isReady()) {
                // ASCII typing keeps using regular key events; do not switch the device keyboard.
                return injectTextLegacy(text);
            }

            if (nonAscii && !imeBridge.ensureActive()) {
                Ln.w("IME bridge could not be activated");
            }

            ImeBridge.Result result = imeBridge.sendText(text);
            Ln.d("IME bridge sendText: chars=" + text.length() + " nonAscii=" + nonAscii + " result=" + result);
            if (result == ImeBridge.Result.OK) {
                return text.length();
            }
            if (result == ImeBridge.Result.TIMEOUT) {
                // The text may still be committed by the IME; do not inject it again to avoid duplicates.
                Ln.w("IME bridge did not acknowledge the text in time");
                return text.length();
            }
            if (result == ImeBridge.Result.FAILED) {
                Ln.w("IME bridge could not commit text, using fallback");
            }
        }
        return injectTextFallback(text);
    }

    /**
     * Non-ASCII text that the companion keyboard could not commit: paste it instead.
     *
     * Some editors (MIUI's notes WebView among them) keep the InputConnection of the keyboard that was selected
     * before the companion, so commitText() reports success while nothing appears. Setting the clipboard and
     * injecting PASTE goes through the editor's own paste handler and always works. The previous clipboard text is
     * restored afterwards so the user's clipboard is not silently replaced.
     */
    private int pasteUnicodeText(String text) {
        if (!supportsInputEvents) {
            return 0;
        }

        String previousClipboard = Device.getClipboardText();

        boolean previous = isSettingClipboard.getAndSet(true);
        boolean ok;
        try {
            // setClipboardText() also returns false when the clipboard already holds this exact text, which is a
            // success for this purpose; compare first so an already-matching clipboard is not treated as a failure.
            ok = text.equals(previousClipboard) || Device.setClipboardText(text);
        } finally {
            isSettingClipboard.set(previous);
        }

        if (!ok) {
            Ln.w("Could not set the device clipboard for Unicode text");
            return 0;
        }

        pressReleaseCtrlV();
        Ln.d("Unicode text pasted through the device clipboard");

        if (previousClipboard != null && !previousClipboard.equals(text)) {
            // The editor reads the clipboard asynchronously: restoring it immediately would hand back the old
            // text before the paste handler has read the new one. Restore it a moment later instead.
            restoreClipboardLater(previousClipboard);
        }
        return text.length();
    }

    private void restoreClipboardLater(String clipboard) {
        clipboardRestoreExecutor.schedule(() -> {
            boolean previous = isSettingClipboard.getAndSet(true);
            try {
                Device.setClipboardText(clipboard);
            } catch (Throwable t) {
                Ln.w("Could not restore the device clipboard", t);
            } finally {
                isSettingClipboard.set(previous);
            }
        }, CLIPBOARD_RESTORE_DELAY_MS, TimeUnit.MILLISECONDS);
    }

    /**
     * Send Ctrl+V to the device.
     *
     * KEYCODE_PASTE alone is ignored by some editors, while a real Ctrl+V reaches their paste handler. The CTRL
     * modifier is held around the V press so the editor sees a genuine chord.
     */
    private void pressReleaseCtrlV() {
        injectKeyEvent(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_CTRL_LEFT, 0,
                       KeyEvent.META_CTRL_LEFT_ON | KeyEvent.META_CTRL_ON, Device.INJECT_MODE_ASYNC);
        injectKeyEvent(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_V, 0,
                       KeyEvent.META_CTRL_LEFT_ON | KeyEvent.META_CTRL_ON, Device.INJECT_MODE_ASYNC);
        injectKeyEvent(KeyEvent.ACTION_UP, KeyEvent.KEYCODE_V, 0,
                       KeyEvent.META_CTRL_LEFT_ON | KeyEvent.META_CTRL_ON, Device.INJECT_MODE_ASYNC);
        injectKeyEvent(KeyEvent.ACTION_UP, KeyEvent.KEYCODE_CTRL_LEFT, 0, 0, Device.INJECT_MODE_ASYNC);
    }

    private int injectTextFallback(String text) {
        if (isAscii(text)) {
            return injectTextLegacy(text);
        }
        return pasteUnicodeText(text);
    }

    private static boolean isAscii(String text) {
        for (int i = 0; i < text.length(); i++) {
            if (text.charAt(i) > 0x7f) {
                return false;
            }
        }
        return true;
    }

    /**
     * Fallback for non-ASCII text when the companion IME is not available: set the device clipboard and inject
     * PASTE. This works in most editable fields, but replaces the device clipboard content.
     */
    private int injectTextLegacy(String text) {
        int successCount = 0;
        for (char c : text.toCharArray()) {
            if (!injectChar(c)) {
                Ln.w("Could not inject char u+" + String.format("%04x", (int) c));
                continue;
            }
            successCount++;
        }
        return successCount;
    }

    private Pair<Point, Integer> getEventPointAndDisplayId(Position position) {
        // it hides the field on purpose, to read it with atomic access
        @SuppressWarnings("checkstyle:HiddenField")
        DisplayData displayData = this.displayData.get();
        // In scrcpy, displayData should never be null (a touch event can only be generated from the client when a video frame is present).
        // However, it is possible to send events without video playback when using scrcpy-server alone (except for virtual displays).
        assert displayData != null || displayId != Device.DISPLAY_ID_NONE : "Cannot receive a positional event without a display";

        Point point;
        int targetDisplayId;
        if (displayData != null) {
            point = displayData.positionMapper.map(position);
            if (point == null) {
                if (Ln.isEnabled(Ln.Level.VERBOSE)) {
                    Size eventSize = position.getScreenSize();
                    Size currentSize = displayData.positionMapper.getVideoSize();
                    Ln.v("Ignore positional event generated for size " + eventSize + " (current size is " + currentSize + ")");
                }
                return null;
            }
            targetDisplayId = displayData.virtualDisplayId;
        } else {
            // No display, use the raw coordinates
            point = position.getPoint();
            targetDisplayId = displayId;
        }

        return Pair.create(point, targetDisplayId);
    }

    private boolean injectTouch(int action, long pointerId, Position position, float pressure, int actionButton, int buttons) {
        long now = SystemClock.uptimeMillis();

        Pair<Point, Integer> pair = getEventPointAndDisplayId(position);
        if (pair == null) {
            return false;
        }

        Point point = pair.first;
        int targetDisplayId = pair.second;

        int pointerIndex = pointersState.getPointerIndex(pointerId);
        if (pointerIndex == -1) {
            Ln.w("Too many pointers for touch event");
            return false;
        }
        Pointer pointer = pointersState.get(pointerIndex);
        pointer.setPoint(point);
        pointer.setPressure(pressure);

        int source;
        boolean activeSecondaryButtons = ((actionButton | buttons) & ~MotionEvent.BUTTON_PRIMARY) != 0;
        if (pointerId == POINTER_ID_MOUSE && (action == MotionEvent.ACTION_HOVER_MOVE || activeSecondaryButtons)) {
            // real mouse event, or event incompatible with a finger
            pointerProperties[pointerIndex].toolType = MotionEvent.TOOL_TYPE_MOUSE;
            source = InputDevice.SOURCE_MOUSE;
            pointer.setUp(buttons == 0);
        } else {
            // POINTER_ID_GENERIC_FINGER, POINTER_ID_VIRTUAL_FINGER or real touch from device
            pointerProperties[pointerIndex].toolType = MotionEvent.TOOL_TYPE_FINGER;
            source = InputDevice.SOURCE_TOUCHSCREEN;
            // Buttons must not be set for touch events
            buttons = 0;
            pointer.setUp(action == MotionEvent.ACTION_UP);
        }

        int pointerCount = pointersState.update(pointerProperties, pointerCoords);
        if (pointerCount == 1) {
            if (action == MotionEvent.ACTION_DOWN) {
                lastTouchDown = now;
            }
        } else {
            // secondary pointers must use ACTION_POINTER_* ORed with the pointerIndex
            if (action == MotionEvent.ACTION_UP) {
                action = MotionEvent.ACTION_POINTER_UP | (pointerIndex << MotionEvent.ACTION_POINTER_INDEX_SHIFT);
            } else if (action == MotionEvent.ACTION_DOWN) {
                action = MotionEvent.ACTION_POINTER_DOWN | (pointerIndex << MotionEvent.ACTION_POINTER_INDEX_SHIFT);
            }
        }

        /* If the input device is a mouse (on API >= 23):
         *   - the first button pressed must first generate ACTION_DOWN;
         *   - all button pressed (including the first one) must generate ACTION_BUTTON_PRESS;
         *   - all button released (including the last one) must generate ACTION_BUTTON_RELEASE;
         *   - the last button released must in addition generate ACTION_UP.
         *
         * Otherwise, Chrome does not work properly: <https://github.com/Genymobile/scrcpy/issues/3635>
         */
        if (Build.VERSION.SDK_INT >= AndroidVersions.API_23_ANDROID_6_0 && source == InputDevice.SOURCE_MOUSE) {
            if (action == MotionEvent.ACTION_DOWN) {
                if (actionButton == buttons) {
                    // First button pressed: ACTION_DOWN
                    MotionEvent downEvent = MotionEvent.obtain(lastTouchDown, now, MotionEvent.ACTION_DOWN, pointerCount, pointerProperties,
                            pointerCoords, 0, buttons, 1f, 1f, DEFAULT_DEVICE_ID, 0, source, 0);
                    if (!Device.injectEvent(downEvent, targetDisplayId, Device.INJECT_MODE_ASYNC)) {
                        return false;
                    }
                }

                // Any button pressed: ACTION_BUTTON_PRESS
                MotionEvent pressEvent = MotionEvent.obtain(lastTouchDown, now, MotionEvent.ACTION_BUTTON_PRESS, pointerCount, pointerProperties,
                        pointerCoords, 0, buttons, 1f, 1f, DEFAULT_DEVICE_ID, 0, source, 0);
                if (!InputManager.setActionButton(pressEvent, actionButton)) {
                    return false;
                }
                if (!Device.injectEvent(pressEvent, targetDisplayId, Device.INJECT_MODE_ASYNC)) {
                    return false;
                }

                return true;
            }

            if (action == MotionEvent.ACTION_UP) {
                // Any button released: ACTION_BUTTON_RELEASE
                MotionEvent releaseEvent = MotionEvent.obtain(lastTouchDown, now, MotionEvent.ACTION_BUTTON_RELEASE, pointerCount, pointerProperties,
                        pointerCoords, 0, buttons, 1f, 1f, DEFAULT_DEVICE_ID, 0, source, 0);
                if (!InputManager.setActionButton(releaseEvent, actionButton)) {
                    return false;
                }
                if (!Device.injectEvent(releaseEvent, targetDisplayId, Device.INJECT_MODE_ASYNC)) {
                    return false;
                }

                if (buttons == 0) {
                    // Last button released: ACTION_UP
                    MotionEvent upEvent = MotionEvent.obtain(lastTouchDown, now, MotionEvent.ACTION_UP, pointerCount, pointerProperties,
                            pointerCoords, 0, buttons, 1f, 1f, DEFAULT_DEVICE_ID, 0, source, 0);
                    if (!Device.injectEvent(upEvent, targetDisplayId, Device.INJECT_MODE_ASYNC)) {
                        return false;
                    }
                }

                return true;
            }
        }

        MotionEvent event = MotionEvent.obtain(lastTouchDown, now, action, pointerCount, pointerProperties, pointerCoords, 0, buttons, 1f, 1f,
                DEFAULT_DEVICE_ID, 0, source, 0);
        return Device.injectEvent(event, targetDisplayId, Device.INJECT_MODE_ASYNC);
    }

    private boolean injectScroll(Position position, float hScroll, float vScroll, int buttons) {
        long now = SystemClock.uptimeMillis();

        Pair<Point, Integer> pair = getEventPointAndDisplayId(position);
        if (pair == null) {
            return false;
        }

        Point point = pair.first;
        int targetDisplayId = pair.second;

        MotionEvent.PointerProperties props = pointerProperties[0];
        props.id = 0;

        MotionEvent.PointerCoords coords = pointerCoords[0];
        coords.x = point.getX();
        coords.y = point.getY();
        coords.setAxisValue(MotionEvent.AXIS_HSCROLL, hScroll);
        coords.setAxisValue(MotionEvent.AXIS_VSCROLL, vScroll);

        MotionEvent event = MotionEvent.obtain(lastTouchDown, now, MotionEvent.ACTION_SCROLL, 1, pointerProperties, pointerCoords, 0, buttons, 1f, 1f,
                DEFAULT_DEVICE_ID, 0, InputDevice.SOURCE_MOUSE, 0);
        return Device.injectEvent(event, targetDisplayId, Device.INJECT_MODE_ASYNC);
    }

    /**
     * Schedule a call to set display power to off after a small delay.
     */
    private static void scheduleDisplayPowerOff(int displayId) {
        EXECUTOR.schedule(() -> {
            Ln.i("Forcing display off");
            Device.setDisplayPower(displayId, false);
        }, 200, TimeUnit.MILLISECONDS);
    }

    private boolean pressBackOrTurnScreenOn(int action) {
        boolean injectBack;
        // Device.isScreenOn(displayId) ignores the displayId below Android 14
        if (Build.VERSION.SDK_INT >= AndroidVersions.API_34_ANDROID_14) {
            // Inject BACK if the screen is on for the current virtual display id
            int actionDisplayId = getActionDisplayId();
            injectBack = actionDisplayId == Device.DISPLAY_ID_NONE || Device.isScreenOn(actionDisplayId);
        } else {
            // Inject BACK if the display is not the main display, or if the main display is on
            injectBack = displayId != 0 || Device.isScreenOn(0);
        }
        if (injectBack) {
            return injectKeyEvent(action, KeyEvent.KEYCODE_BACK, 0, 0, Device.INJECT_MODE_ASYNC);
        }

        // Screen is off
        // Only press POWER on ACTION_DOWN
        if (action != KeyEvent.ACTION_DOWN) {
            // do nothing
            return true;
        }

        if (keepDisplayPowerOff) {
            assert displayId != Device.DISPLAY_ID_NONE;
            scheduleDisplayPowerOff(displayId);
        }
        return pressReleaseKeycode(KeyEvent.KEYCODE_POWER, Device.INJECT_MODE_ASYNC);
    }

    private void getClipboard(int copyKey) {
        // On Android >= 7, press the COPY or CUT key if requested
        if (copyKey != ControlMessage.COPY_KEY_NONE && Build.VERSION.SDK_INT >= AndroidVersions.API_24_ANDROID_7_0 && supportsInputEvents) {
            int key = copyKey == ControlMessage.COPY_KEY_COPY ? KeyEvent.KEYCODE_COPY : KeyEvent.KEYCODE_CUT;
            // Wait until the event is finished, to ensure that the clipboard text we read just after is the correct one
            pressReleaseKeycode(key, Device.INJECT_MODE_WAIT_FOR_FINISH);
        }

        // If clipboard autosync is enabled, then the device clipboard is synchronized to the computer clipboard whenever it changes, in
        // particular when COPY or CUT are injected, so it should not be synchronized twice. On Android < 7, do not synchronize at all rather than
        // copying an old clipboard content.
        if (!clipboardAutosync) {
            sendClipboardToClient();
        }
    }

    private void sendClipboardToClient() {
        ClipData clip = Device.getClipboardClip();
        if (clip != null) {
            boolean hasUri = false;
            for (int i = 0; i < clip.getItemCount(); i++) {
                if (clip.getItemAt(i).getUri() != null) {
                    hasUri = true;
                    break;
                }
            }
            if (hasUri) {
                ClipboardFileExporter.Exported exported = ClipboardFileExporter.export(clip);
                if (exported != null) {
                    sender.send(DeviceMessage.createClipboardFiles(exported.getDirectory(), exported.getNames(), exported.getMimeTypes()));
                    return;
                }
                Ln.w("Could not export clipboard files, falling back to text");
            }
        }

        String text = Device.getClipboardText();
        if (text != null) {
            sender.send(DeviceMessage.createClipboard(text));
        }
    }

    private boolean setClipboard(String text, boolean paste, long sequence) {
        isSettingClipboard.set(true);
        boolean ok = Device.setClipboardText(text);
        isSettingClipboard.set(false);
        if (ok) {
            Ln.i("Device clipboard set");
        }

        // On Android >= 7, also press the PASTE key if requested
        if (paste && Build.VERSION.SDK_INT >= AndroidVersions.API_24_ANDROID_7_0 && supportsInputEvents) {
            pressReleaseKeycode(KeyEvent.KEYCODE_PASTE, Device.INJECT_MODE_ASYNC);
        }

        if (sequence != ControlMessage.SEQUENCE_INVALID) {
            // Acknowledgement requested
            DeviceMessage msg = DeviceMessage.createAckClipboard(sequence);
            sender.send(msg);
        }

        return ok;
    }

    private boolean setClipboardFiles(String[] names, String[] mimeTypes, boolean paste, long sequence) {
        if (names == null || mimeTypes == null || names.length == 0 || names.length != mimeTypes.length) {
            return false;
        }

        List<Uri> uris = new ArrayList<>();
        List<String> validNames = new ArrayList<>();
        List<String> mimes = new ArrayList<>();
        for (int i = 0; i < names.length; i++) {
            String name = names[i];
            if (!isValidClipboardName(name)) {
                Ln.w("Invalid clipboard file name, ignoring");
                continue;
            }
            String mime = mimeTypes[i] != null && !mimeTypes[i].isEmpty() ? mimeTypes[i] : "application/octet-stream";
            // The helper app serves the files pushed by the client into its external files directory.
            uris.add(Uri.parse("content://com.scrcpy.bridge.files/clip/" + Uri.encode(name)));
            validNames.add(name);
            mimes.add(mime);
        }
        if (uris.isEmpty()) {
            return false;
        }

        String[] validNamesArray = validNames.toArray(new String[0]);
        String[] mimesArray = mimes.toArray(new String[0]);

        // The files were pushed by the shell; make sure the helper application can read them.
        ImeBridge.prepareClipboardFiles(validNamesArray);

        isSettingClipboard.set(true);
        boolean ok = false;
        boolean viaBroadcast = false;
        try {
            // Fast path: reuse an already connected IME bridge. Do not switch the input method just for a
            // paste: the helper may not be bound before the next input connection is created.
            if (imeBridge != null && imeBridge.isReady()) {
                ImeBridge.Result result = imeBridge.setClipboardFiles(validNamesArray, mimesArray);
                ok = result == ImeBridge.Result.OK;
            }

            if (!ok) {
                // The broadcast receiver sets the clipboard from the helper process, which owns the content
                // provider, so the URI read grants are delivered correctly.
                ok = ImeBridge.setClipboardFilesByBroadcast(validNamesArray, mimesArray);
                viaBroadcast = ok;
            }

            if (!ok) {
                try {
                    // Last resort: the shell may set the clipboard directly when the URIs are
                    // publicly readable (they are not for the helper provider).
                    ok = Device.setClipboardUris(uris, mimes);
                } catch (Throwable t) {
                    Ln.w("Could not set file clipboard from the server: " + t.getMessage());
                }
            }
        } finally {
            isSettingClipboard.set(false);
        }

        if (ok) {
            Ln.i("Device clipboard set to " + uris.size() + " file(s)");
        } else {
            Ln.w("Could not set the device file clipboard");
        }

        // On Android >= 7, also press the PASTE key if requested
        if (paste && Build.VERSION.SDK_INT >= AndroidVersions.API_24_ANDROID_7_0 && supportsInputEvents) {
            if (viaBroadcast) {
                // The broadcast is asynchronous from the receiver's point of view; give the clipboard
                // service a moment before the paste key is injected.
                try {
                    Thread.sleep(120);
                } catch (InterruptedException e) {
                    Thread.currentThread().interrupt();
                }
            }
            pressReleaseKeycode(KeyEvent.KEYCODE_PASTE, Device.INJECT_MODE_ASYNC);
        }

        if (sequence != ControlMessage.SEQUENCE_INVALID) {
            sender.send(DeviceMessage.createAckClipboard(sequence));
        }

        return ok;
    }

    private static boolean isValidClipboardName(String name) {
        return name != null && !name.isEmpty() && name.length() <= 200
                && name.indexOf('/') < 0 && name.indexOf('\\') < 0 && name.indexOf('\0') < 0
                && !name.contains("..");
    }

    private void openHardKeyboardSettings() {
        Intent intent = new Intent("android.settings.HARD_KEYBOARD_SETTINGS");
        ServiceManager.getActivityManager().startActivity(intent);
    }

    private boolean injectKeyEvent(int action, int keyCode, int repeat, int metaState, int injectMode) {
        int actionDisplayId = getActionDisplayId();
        if (actionDisplayId == Device.DISPLAY_ID_NONE) {
            return false;
        }
        return Device.injectKeyEvent(action, keyCode, repeat, metaState, actionDisplayId, injectMode);
    }

    private boolean pressReleaseKeycode(int keyCode, int injectMode) {
        int actionDisplayId = getActionDisplayId();
        if (actionDisplayId == Device.DISPLAY_ID_NONE) {
            return false;
        }
        return Device.pressReleaseKeycode(keyCode, actionDisplayId, injectMode);
    }

    private int getActionDisplayId() {
        if (displayId != Device.DISPLAY_ID_NONE) {
            // Real screen mirrored, use the source display id
            return displayId;
        }

        // Virtual display created by --new-display, use the virtualDisplayId
        DisplayData data = displayData.get();
        if (data == null) {
            return Device.DISPLAY_ID_NONE;
        }

        return data.virtualDisplayId;
    }

    private void startAppAsync(String name) {
        if (startAppExecutor == null) {
            startAppExecutor = Executors.newSingleThreadExecutor();
        }

        // Listing and selecting the app may take a lot of time
        startAppExecutor.submit(() -> startApp(name));
    }

    private void startApp(String name) {
        boolean forceStopBeforeStart = name.startsWith("+");
        if (forceStopBeforeStart) {
            name = name.substring(1);
        }

        DeviceApp app;
        boolean searchByName = name.startsWith("?");
        if (searchByName) {
            name = name.substring(1);

            Ln.i("Processing Android apps... (this may take some time)");
            List<DeviceApp> apps = Device.findByName(name);
            if (apps.isEmpty()) {
                Ln.w("No app found for name \"" + name + "\"");
                return;
            }

            if (apps.size() > 1) {
                String title = "No unique app found for name \"" + name + "\":";
                Ln.w(LogUtils.buildAppListMessage(title, apps));
                return;
            }

            app = apps.get(0);
        } else {
            app = Device.findByPackageName(name);
            if (app == null) {
                Ln.w("No app found for package \"" + name + "\"");
                return;
            }
        }

        int startAppDisplayId = getStartAppDisplayId();
        if (startAppDisplayId == Device.DISPLAY_ID_NONE) {
            Ln.e("No known display id to start app \"" + name + "\"");
            return;
        }

        Ln.i("Starting app \"" + app.getName() + "\" [" + app.getPackageName() + "] on display " + startAppDisplayId + "...");
        Device.startApp(app.getPackageName(), startAppDisplayId, forceStopBeforeStart);
    }

    private int getStartAppDisplayId() {
        if (displayId != Device.DISPLAY_ID_NONE) {
            return displayId;
        }

        // Mirroring a new virtual display id (using --new-display-id feature)
        try {
            // Wait for at most 1 second until a virtual display id is known
            DisplayData data = waitDisplayData(1000);
            if (data != null) {
                return data.virtualDisplayId;
            }
        } catch (InterruptedException e) {
            // do nothing
        }

        // No display id available
        return Device.DISPLAY_ID_NONE;
    }

    private DisplayData waitDisplayData(long timeoutMillis) throws InterruptedException {
        long deadline = System.currentTimeMillis() + timeoutMillis;

        synchronized (displayDataAvailable) {
            DisplayData data = displayData.get();
            while (data == null) {
                long timeout = deadline - System.currentTimeMillis();
                if (timeout < 0) {
                    return null;
                }
                if (timeout > 0) {
                    displayDataAvailable.wait(timeout);
                }
                data = displayData.get();
            }

            return data;
        }
    }

    private void setDisplayPower(boolean on) {
        // Change the power of the main display when mirroring a virtual display
        int targetDisplayId = displayId != Device.DISPLAY_ID_NONE ? displayId : 0;
        boolean setDisplayPowerOk = Device.setDisplayPower(targetDisplayId, on);
        if (setDisplayPowerOk) {
            // Do not keep display power off for virtual displays: MOD+p must wake up the physical device
            keepDisplayPowerOff = displayId != Device.DISPLAY_ID_NONE && !on;
            Ln.i("Device display turned " + (on ? "on" : "off"));
            if (cleanUp != null) {
                boolean mustRestoreOnExit = !on;
                cleanUp.setRestoreDisplayPower(mustRestoreOnExit);
            }
        }
    }

    private void resetVideo() {
        if (surfaceCapture != null) {
            Ln.i("Video capture reset");
            surfaceCapture.getCaptureControl().reset(CaptureControl.RESET_REASON_CLIENT_RESET);
        }
    }

    private void resizeDisplay(int width, int height) {
        NewDisplayCapture newDisplayCapture = (NewDisplayCapture) surfaceCapture;
        newDisplayCapture.requestResize(width, height);
    }

    private void scanFile(String path) {
        try {
            @SuppressWarnings("deprecation")
            Intent intent = new Intent(Intent.ACTION_MEDIA_SCANNER_SCAN_FILE, Uri.fromFile(new File(path)));
            Device.sendBroadcast(intent);
        } catch (Throwable t) {
            Ln.e("MediaStore scan failed for " + path, t);
        }
    }
}
