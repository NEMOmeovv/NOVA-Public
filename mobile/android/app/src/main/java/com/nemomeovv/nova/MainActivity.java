package com.nemomeovv.nova;

import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.provider.Settings;
import android.webkit.ClientCertRequest;
import android.webkit.CookieManager;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebView;
import android.widget.Toast;

import androidx.core.content.FileProvider;

import com.getcapacitor.Bridge;
import com.getcapacitor.BridgeActivity;
import com.getcapacitor.BridgeWebViewClient;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.Key;
import java.security.KeyStore;
import java.security.PrivateKey;
import java.security.cert.Certificate;
import java.security.cert.X509Certificate;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.KeyManagerFactory;
import javax.net.ssl.SSLContext;
import javax.net.ssl.TrustManagerFactory;

public class MainActivity extends BridgeActivity {

    private static final String ANDROID_UPDATE_PATH = "/api/app-builds/android/download";

    private String novaHost = "";
    private String novaOrigin = "";
    private volatile boolean updateDownloadInProgress = false;
    private volatile File pendingApk;

    @Override
    public void onCreate(android.os.Bundle savedInstanceState) {
        registerPlugin(NovaAndroidControlPlugin.class);
        super.onCreate(savedInstanceState);
    }

    @Override
    protected void load() {
        try {
            loadNovaServerConfig();
        } catch (Exception error) {
            super.load();
            Toast.makeText(
                    this,
                    "NOVA 서버 설정 오류: " + error.getMessage(),
                    Toast.LENGTH_LONG
            ).show();
            return;
        }

        super.load();

        if (bridge == null) {
            return;
        }

        WebView webView = bridge.getWebView();
        String currentUa = webView.getSettings().getUserAgentString();
        if (currentUa == null) {
            currentUa = "";
        }
        if (!currentUa.contains("NOVA-Android/")) {
            String marker = getAppVersionUserAgentMarker();
            webView.getSettings().setUserAgentString(currentUa + marker);
        }

        bridge.setWebViewClient(
                new NovaWebViewClient(bridge, this, novaHost, novaOrigin)
        );

        webView.setDownloadListener((url, userAgent, contentDisposition, mimeType, contentLength) -> {
            if (url != null
                    && url.startsWith(novaOrigin)
                    && url.contains(ANDROID_UPDATE_PATH)) {
                String cookie = CookieManager.getInstance().getCookie(url);
                downloadAndInstallUpdate(url, webView.getSettings().getUserAgentString(), cookie);
                return;
            }

            if (url != null) {
                try {
                    startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
                } catch (Exception ignored) {
                    Toast.makeText(this, "다운로드 링크를 열 수 없습니다.", Toast.LENGTH_SHORT).show();
                }
            }
        });

        webView.reload();
    }

    private void loadNovaServerConfig() throws Exception {
        try (InputStream stream = getAssets().open("capacitor.config.json");
             ByteArrayOutputStream buffer = new ByteArrayOutputStream()) {
            byte[] chunk = new byte[4096];
            int read;
            while ((read = stream.read(chunk)) >= 0) {
                buffer.write(chunk, 0, read);
            }

            String raw = buffer.toString(StandardCharsets.UTF_8.name());
            JSONObject root = new JSONObject(raw);
            String url = root.getJSONObject("server").getString("url");
            URL parsed = new URL(url);

            if (!"https".equalsIgnoreCase(parsed.getProtocol())) {
                throw new IllegalStateException("production server must use HTTPS");
            }

            novaHost = parsed.getHost();
            int port = parsed.getPort();
            novaOrigin = parsed.getProtocol()
                    + "://"
                    + parsed.getHost()
                    + (port > 0 ? ":" + port : "");

            if (novaHost.trim().isEmpty()) {
                throw new IllegalStateException("server host is empty");
            }
        }
    }

    private String getAppVersionUserAgentMarker() {
        try {
            android.content.pm.PackageInfo info =
                    getPackageManager().getPackageInfo(getPackageName(), 0);
            String versionName = info.versionName != null ? info.versionName : "0";
            long versionCode;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
                versionCode = info.getLongVersionCode();
            } else {
                versionCode = info.versionCode;
            }
            return " NOVA-Android/" + versionName + "-vc" + versionCode;
        } catch (Exception ignored) {
            return " NOVA-Android/0-vc0";
        }
    }

    @Override
    public void onResume() {
        super.onResume();

        File apk = pendingApk;
        if (apk != null
                && Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
                && getPackageManager().canRequestPackageInstalls()) {
            pendingApk = null;
            installApk(apk);
        }
    }

    private void downloadAndInstallUpdate(String url, String userAgent, String cookie) {
        if (updateDownloadInProgress) {
            Toast.makeText(this, "업데이트를 이미 다운로드 중입니다.", Toast.LENGTH_SHORT).show();
            return;
        }

        updateDownloadInProgress = true;
        Toast.makeText(this, "NOVA 업데이트 다운로드 중...", Toast.LENGTH_SHORT).show();

        new Thread(() -> {
            HttpsURLConnection connection = null;
            try {
                URL target = new URL(url);
                connection = (HttpsURLConnection) target.openConnection();
                connection.setSSLSocketFactory(buildClientSslContext().getSocketFactory());
                connection.setConnectTimeout(15_000);
                connection.setReadTimeout(60_000);
                connection.setInstanceFollowRedirects(true);
                connection.setRequestProperty("Accept", "application/vnd.android.package-archive");
                if (userAgent != null && !userAgent.trim().isEmpty()) {
                    connection.setRequestProperty("User-Agent", userAgent);
                }
                if (cookie != null && !cookie.trim().isEmpty()) {
                    connection.setRequestProperty("Cookie", cookie);
                }

                int status = connection.getResponseCode();
                if (status < 200 || status >= 300) {
                    throw new IllegalStateException("HTTP " + status);
                }

                File downloadDir = getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS);
                if (downloadDir == null) {
                    throw new IllegalStateException("download directory unavailable");
                }
                if (!downloadDir.exists() && !downloadDir.mkdirs()) {
                    throw new IllegalStateException("cannot create download directory");
                }

                File apk = new File(downloadDir, "NOVA-Android-update.apk");
                try (InputStream input = connection.getInputStream();
                     FileOutputStream output = new FileOutputStream(apk, false)) {
                    byte[] buffer = new byte[64 * 1024];
                    int read;
                    while ((read = input.read(buffer)) >= 0) {
                        output.write(buffer, 0, read);
                    }
                    output.flush();
                }

                pendingApk = apk;
                runOnUiThread(() -> {
                    updateDownloadInProgress = false;
                    requestInstall(apk);
                });
            } catch (Exception error) {
                runOnUiThread(() -> {
                    updateDownloadInProgress = false;
                    Toast.makeText(
                            this,
                            "업데이트 다운로드 실패: " + error.getMessage(),
                            Toast.LENGTH_LONG
                    ).show();
                });
            } finally {
                if (connection != null) {
                    connection.disconnect();
                }
            }
        }, "nova-update-download").start();
    }

    private SSLContext buildClientSslContext() throws Exception {
        KeyStore clientStore = loadClientStore();

        KeyManagerFactory keyManagerFactory =
                KeyManagerFactory.getInstance(KeyManagerFactory.getDefaultAlgorithm());
        keyManagerFactory.init(clientStore, new char[0]);

        TrustManagerFactory trustManagerFactory =
                TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm());
        trustManagerFactory.init((KeyStore) null);

        SSLContext context = SSLContext.getInstance("TLS");
        context.init(
                keyManagerFactory.getKeyManagers(),
                trustManagerFactory.getTrustManagers(),
                null
        );
        return context;
    }

    private KeyStore loadClientStore() throws Exception {
        try (InputStream stream =
                     getResources().openRawResource(R.raw.nova_client_android)) {
            KeyStore store = KeyStore.getInstance("PKCS12");
            store.load(stream, new char[0]);
            return store;
        }
    }

    private void requestInstall(File apk) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
                && !getPackageManager().canRequestPackageInstalls()) {
            pendingApk = apk;
            Toast.makeText(
                    this,
                    "한 번만 '이 출처 허용'을 켜면 이후 앱에서 바로 업데이트할 수 있습니다.",
                    Toast.LENGTH_LONG
            ).show();

            Intent settingsIntent = new Intent(
                    Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                    Uri.parse("package:" + getPackageName())
            );
            startActivity(settingsIntent);
            return;
        }

        pendingApk = null;
        installApk(apk);
    }

    private void installApk(File apk) {
        try {
            Uri apkUri = FileProvider.getUriForFile(
                    this,
                    getPackageName() + ".fileprovider",
                    apk
            );

            Intent installIntent = new Intent(Intent.ACTION_VIEW);
            installIntent.setDataAndType(
                    apkUri,
                    "application/vnd.android.package-archive"
            );
            installIntent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
            installIntent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            startActivity(installIntent);
        } catch (Exception error) {
            Toast.makeText(
                    this,
                    "업데이트 설치 화면을 열 수 없습니다: " + error.getMessage(),
                    Toast.LENGTH_LONG
            ).show();
        }
    }

    private static final class NovaWebViewClient extends BridgeWebViewClient {
        private final Context context;
        private final String novaHost;
        private final String novaOrigin;

        NovaWebViewClient(
                Bridge bridge,
                Context context,
                String novaHost,
                String novaOrigin
        ) {
            super(bridge);
            this.context = context.getApplicationContext();
            this.novaHost = novaHost;
            this.novaOrigin = novaOrigin;
        }

        @Override
        public void onReceivedClientCertRequest(WebView view, ClientCertRequest request) {
            if (!novaHost.equalsIgnoreCase(request.getHost())) {
                request.cancel();
                return;
            }

            try (InputStream stream =
                         context.getResources().openRawResource(R.raw.nova_client_android)) {

                KeyStore store = KeyStore.getInstance("PKCS12");
                store.load(stream, new char[0]);

                List<String> aliases = Collections.list(store.aliases());
                if (aliases.isEmpty()) {
                    request.cancel();
                    return;
                }

                String alias = aliases.get(0);
                Key key = store.getKey(alias, new char[0]);
                if (!(key instanceof PrivateKey)) {
                    request.cancel();
                    return;
                }

                Certificate[] chain = store.getCertificateChain(alias);
                if (chain == null || chain.length == 0) {
                    request.cancel();
                    return;
                }

                List<X509Certificate> certificates = new ArrayList<>();
                for (Certificate certificate : chain) {
                    if (certificate instanceof X509Certificate) {
                        certificates.add((X509Certificate) certificate);
                    }
                }

                if (certificates.isEmpty()) {
                    request.cancel();
                    return;
                }

                request.proceed(
                        (PrivateKey) key,
                        certificates.toArray(new X509Certificate[0])
                );
            } catch (Exception ignored) {
                request.cancel();
            }
        }

        @Override
        public void onReceivedError(
                WebView view,
                WebResourceRequest request,
                WebResourceError error
        ) {
            super.onReceivedError(view, request, error);
            if (request != null && request.isForMainFrame()) {
                showConnectionError(view, error != null ? error.getErrorCode() : -1);
            }
        }

        @Override
        public void onReceivedHttpError(
                WebView view,
                WebResourceRequest request,
                WebResourceResponse errorResponse
        ) {
            super.onReceivedHttpError(view, request, errorResponse);
            if (request != null
                    && request.isForMainFrame()
                    && errorResponse != null
                    && errorResponse.getStatusCode() >= 500) {
                showConnectionError(view, errorResponse.getStatusCode());
            }
        }

        private void showConnectionError(WebView view, int code) {
            String html =
                    "<!doctype html><html lang='ko'><head>"
                    + "<meta charset='utf-8'>"
                    + "<meta name='viewport' content='width=device-width,initial-scale=1,viewport-fit=cover'>"
                    + "<style>"
                    + "html,body{margin:0;min-height:100%;background:#111;color:#eee;font-family:Arial,sans-serif}"
                    + "body{display:flex;align-items:center;justify-content:center;padding:28px;box-sizing:border-box}"
                    + ".box{width:min(100%,420px);padding:24px;border:1px solid #333;border-radius:14px;background:#1b1b1b}"
                    + "h1{font-size:24px;margin:0 0 12px}p{color:#aaa;line-height:1.6}"
                    + "button{width:100%;margin-top:12px;padding:12px;border:1px solid #555;border-radius:8px;background:#252525;color:#eee;font-size:16px}"
                    + "</style></head><body><div class='box'>"
                    + "<h1>NOVA 연결 실패</h1>"
                    + "<p>서버 또는 네트워크에 연결할 수 없습니다.<br>오류 코드: "
                    + code
                    + "</p>"
                    + "<button onclick=\"location.href='" + novaOrigin + "/'\">다시 연결</button>"
                    + "</div></body></html>";

            view.loadDataWithBaseURL(
                    novaOrigin + "/",
                    html,
                    "text/html",
                    "UTF-8",
                    null
            );
        }
    }
}
