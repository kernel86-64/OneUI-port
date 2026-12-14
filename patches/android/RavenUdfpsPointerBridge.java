package com.android.server.wm;

import android.content.Context;
import android.graphics.Point;
import android.hardware.biometrics.fingerprint.PointerContext;
import android.util.Slog;
import android.view.Display;
import android.view.MotionEvent;
import android.view.WindowManager;
import android.view.WindowManagerPolicyConstants;
import com.android.server.biometrics.sensors.BaseClientMonitor;
import com.android.server.biometrics.sensors.fingerprint.Udfps;
import com.android.server.biometrics.sensors.fingerprint.aidl.FingerprintProvider;

/** Forward real pointer coordinates to raven's standard AIDL fingerprint HAL. */
public final class RavenUdfpsPointerBridge implements WindowManagerPolicyConstants.PointerEventListener {
    private static final float WIDTH = 1440f;
    private static final float HEIGHT = 3120f;
    private static final float SENSOR_X = 720f;
    private static final float SENSOR_Y = 2361f;
    private static final float SENSOR_RADIUS = 142f;
    private final Display display;
    private final Point dimensions = new Point();
    private FingerprintProvider activeProvider;
    private long activeRequest;
    private int activeSensor;
    private int activePointer = -1;
    private long gestureStart;
    private float lastX;
    private float lastY;

    public RavenUdfpsPointerBridge(Context context) {
        WindowManager manager = (WindowManager) context.getSystemService("window");
        display = manager == null ? null : manager.getDefaultDisplay();
    }

    private static float nativeSize(float logical, float scale) {
        return Float.isNaN(logical) || Float.isInfinite(logical) ? 0f : Math.max(0f, logical * scale);
    }

    private PointerContext pointer(MotionEvent event) {
        PointerContext pointer = new PointerContext();
        pointer.pointerId = activePointer;
        pointer.x = lastX;
        pointer.y = lastY;
        pointer.time = event.getEventTime();
        pointer.gestureStart = gestureStart;
        int state = display == null ? 0 : display.getState();
        pointer.isAod = state == 3 || state == 4;
        return pointer;
    }

    private void release(MotionEvent event) {
        if (activeProvider == null) return;
        FingerprintProvider provider = activeProvider;
        PointerContext pointer = pointer(event);
        long request = activeRequest;
        int sensor = activeSensor;
        activeProvider = null;
        activePointer = -1;
        provider.onPointerUp(request, sensor, pointer);
    }

    @Override public void onPointerEvent(MotionEvent event) {
        if (event == null || display == null) return;
        try {
            int action = event.getActionMasked();
            if (activeProvider != null) {
                BaseClientMonitor client = activeProvider.semGetCurrentClient();
                if (!(client instanceof Udfps) || client.mRequestId != activeRequest
                        || client.mSensorId != activeSensor) {
                    // Preserve the old request identity; the provider's scheduler
                    // rejects stale operations instead of forwarding to a new client.
                    release(event);
                    return;
                }
                if (action == 3) {
                    release(event);
                } else if (action == 1 || action == 6) {
                    int index = event.getActionIndex();
                    if (index >= 0 && index < event.getPointerCount()
                            && event.getPointerId(index) == activePointer) release(event);
                }
                return;
            }
            if (action != 0 && action != 5) return;
            int index = event.getActionIndex();
            if (index < 0 || index >= event.getPointerCount()) return;
            FingerprintProvider provider = FingerprintProvider.sInstance;
            if (provider == null) return;
            BaseClientMonitor client = provider.semGetCurrentClient();
            if (!(client instanceof Udfps) || client.mSensorId != 0) return;
            display.getRealSize(dimensions);
            if (dimensions.x <= 0 || dimensions.y <= 0) return;
            int rotation = display.getRotation();
            float rawX = event.getRawX(index), rawY = event.getRawY(index);
            float x, y, scale;
            switch (rotation) {
                case 0:
                    x = rawX * WIDTH / dimensions.x;
                    y = rawY * HEIGHT / dimensions.y;
                    scale = WIDTH / dimensions.x;
                    break;
                case 1:
                    x = WIDTH - rawY * WIDTH / dimensions.y;
                    y = rawX * HEIGHT / dimensions.x;
                    scale = WIDTH / dimensions.y;
                    break;
                case 2:
                    x = WIDTH - rawX * WIDTH / dimensions.x;
                    y = HEIGHT - rawY * HEIGHT / dimensions.y;
                    scale = WIDTH / dimensions.x;
                    break;
                case 3:
                    x = rawY * WIDTH / dimensions.y;
                    y = HEIGHT - rawX * HEIGHT / dimensions.x;
                    scale = WIDTH / dimensions.y;
                    break;
                default:
                    return;
            }
            if (Float.isNaN(x) || Float.isInfinite(x) || Float.isNaN(y) || Float.isInfinite(y)) return;
            float dx = x - SENSOR_X, dy = y - SENSOR_Y;
            if (dx * dx + dy * dy > SENSOR_RADIUS * SENSOR_RADIUS) return;
            activeProvider = provider;
            activeRequest = client.mRequestId;
            activeSensor = client.mSensorId;
            activePointer = event.getPointerId(index);
            gestureStart = event.getDownTime();
            lastX = x;
            lastY = y;
            PointerContext pointer = pointer(event);
            pointer.minor = nativeSize(event.getTouchMinor(index), scale);
            pointer.major = nativeSize(event.getTouchMajor(index), scale);
            pointer.orientation = event.getOrientation(index);
            provider.onPointerDown(activeRequest, activeSensor, pointer);
            provider.onUdfpsUiEvent(2, activeRequest, activeSensor);
        } catch (RuntimeException error) {
            Slog.w("RavenUdfpsPointerBridge", "Pointer forwarding failed", error);
            try { release(event); } catch (RuntimeException ignored) { }
        }
    }
}
