package com.nemomeovv.nova;

import android.content.Intent;
import android.content.SharedPreferences;
import android.provider.Settings;

import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.annotation.CapacitorPlugin;
import com.getcapacitor.PluginMethod;

import java.util.UUID;

/**
 * Exposes only a constrained native interface to NOVA's authenticated WebView.
 * No arbitrary coordinates, typing or background remote-control API.
 */
@CapacitorPlugin(name = "NovaAndroidControl")
public final class NovaAndroidControlPlugin extends Plugin {
    private static final String PREFS = "nova_android_agent";

    private SharedPreferences prefs() {
        return getContext().getSharedPreferences(PREFS, android.content.Context.MODE_PRIVATE);
    }

    @PluginMethod
    public void getStatus(PluginCall call) {
        JSObject out = new JSObject();
        out.put("platform", "android");
        out.put("enabled", NovaControlService.userEnabled(getContext()));
        out.put("accessibility", NovaControlService.connected());
        out.put("ready", NovaControlService.ready(getContext()));
        out.put("currentPackage", NovaControlService.currentPackage(getContext()));
        String id = prefs().getString("deviceId", null);
        String token = prefs().getString("deviceToken", null);
        if (id == null || token == null) {
            id = UUID.randomUUID().toString().replace("-", "");
            token = UUID.randomUUID().toString().replace("-", "")
                  + UUID.randomUUID().toString().replace("-", "");
            prefs().edit().putString("deviceId", id)
                   .putString("deviceToken", token).apply();
        }
        out.put("deviceId", id);
        out.put("deviceToken", token);
        call.resolve(out);
    }

    @PluginMethod
    public void setEnabled(PluginCall call) {
        boolean enabled = call.getBoolean("enabled", false);
        NovaControlService.setUserEnabled(getContext(), enabled);
        getStatus(call);
    }

    @PluginMethod
    public void openAccessibilitySettings(PluginCall call) {
        Intent intent = new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS);
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        getContext().startActivity(intent);
        call.resolve();
    }

    @PluginMethod
    public void performSafeAction(PluginCall call) {
        String action = call.getString("action", "");
        if (!"home".equals(action) && !"back".equals(action)) {
            call.reject("Unsupported action");
            return;
        }
        if (!NovaControlService.ready(getContext())) {
            call.reject("Android automation is disabled or accessibility access is unavailable");
            return;
        }
        boolean ok = NovaControlService.performSafeAction(getContext(), action);
        JSObject out = new JSObject();
        out.put("ok", ok);
        out.put("action", action);
        call.resolve(out);
    }
}
