package com.nemomeovv.nova;

import android.accessibilityservice.AccessibilityService;
import android.accessibilityservice.AccessibilityServiceInfo;
import android.content.Context;
import android.content.SharedPreferences;
import android.view.accessibility.AccessibilityEvent;
import android.view.accessibility.AccessibilityNodeInfo;

/**
 * NOVA-native on-device actuator. This is not the full ARTEMIS Python agent.
 * Android's accessibility permission is granted only by the device owner.
 */
public final class NovaControlService extends AccessibilityService {
    private static volatile NovaControlService instance;
    private static final String PREFS = "nova_android_agent";
    private static final String ENABLED = "enabled";

    public static boolean userEnabled(Context context) {
        return context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
                .getBoolean(ENABLED, false);
    }

    public static void setUserEnabled(Context context, boolean enabled) {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
                .edit().putBoolean(ENABLED, enabled).apply();
    }

    public static boolean connected() {
        return instance != null;
    }

    public static boolean ready(Context context) {
        return connected() && userEnabled(context);
    }

    public static synchronized boolean performSafeAction(Context context, String action) {
        NovaControlService service = instance;
        if (service == null || !userEnabled(context)) return false;
        if ("home".equals(action)) {
            return service.performGlobalAction(GLOBAL_ACTION_HOME);
        }
        if ("back".equals(action)) {
            return service.performGlobalAction(GLOBAL_ACTION_BACK);
        }
        return false;
    }

    public static String currentPackage(Context context) {
        NovaControlService service = instance;
        if (service == null || !userEnabled(context)) return "";
        AccessibilityNodeInfo root = service.getRootInActiveWindow();
        if (root == null) return "";
        try {
            CharSequence name = root.getPackageName();
            return name == null ? "" : name.toString();
        } finally {
            root.recycle();
        }
    }

    @Override
    protected void onServiceConnected() {
        super.onServiceConnected();
        instance = this;
        AccessibilityServiceInfo info = getServiceInfo();
        if (info != null) {
            info.flags |= AccessibilityServiceInfo.FLAG_REPORT_VIEW_IDS;
            setServiceInfo(info);
        }
    }

    @Override
    public void onAccessibilityEvent(AccessibilityEvent event) {
        // No global screen logs or automatic screenshot uploads.
    }

    @Override
    public void onInterrupt() {
        // Disable observation until the system restores this service.
    }

    @Override
    public void onDestroy() {
        if (instance == this) instance = null;
        super.onDestroy();
    }
}
