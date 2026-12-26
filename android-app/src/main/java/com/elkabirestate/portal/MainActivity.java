package com.elkabirestate.portal;

import android.app.Activity;
import android.app.DownloadManager;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.os.Environment;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.CookieManager;
import android.webkit.DownloadListener;
import android.webkit.JavascriptInterface;
import android.webkit.URLUtil;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.ProgressBar;
import android.widget.Toast;

public class MainActivity extends Activity {
    private static final String PREFS_NAME = "elkabir_prefs";
    private static final String KEY_SERVER_URL = "server_url";
    private static final String KEY_LAST_VERSION_CODE = "last_version_code";
    private static final String DEFAULT_PRODUCTION_URL = "https://elkabeer.vercel.app";
    private static final String SETUP_ASSET_URL = "file:///android_asset/connect.html";
    private static final int FILE_CHOOSER_REQUEST_CODE = 1042;

    private WebView webView;
    private ProgressBar progressBar;
    private ValueCallback<Uri[]> fileUploadCallback;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(Color.parseColor("#F7F4EC"));

        webView = new WebView(this);
        root.addView(webView, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT
        ));

        progressBar = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        progressBar.setMax(100);
        progressBar.setVisibility(View.GONE);
        FrameLayout.LayoutParams pbParams = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                10,
                Gravity.TOP
        );
        root.addView(progressBar, pbParams);

        setContentView(root);
        resetStaleServerUrlOnUpgrade();
        configureWebView();

        if (!handleDeepLinkIntent(getIntent())) {
            loadInitialUrl();
        }
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleDeepLinkIntent(intent);
    }

    private boolean handleDeepLinkIntent(Intent intent) {
        if (intent == null || intent.getData() == null) {
            return false;
        }
        Uri data = intent.getData();
        if ("elkabir".equalsIgnoreCase(data.getScheme()) && "connect".equalsIgnoreCase(data.getHost())) {
            String paramUrl = data.getQueryParameter("url");
            if (paramUrl != null && !paramUrl.trim().isEmpty()) {
                String normalized = normalizeServerUrl(paramUrl);
                saveServerUrl(normalized);
                webView.loadUrl(normalized + "/app/");
                return true;
            }
            webView.loadUrl(SETUP_ASSET_URL);
            return true;
        }
        return false;
    }

    private void configureWebView() {
        CookieManager cookieManager = CookieManager.getInstance();
        cookieManager.setAcceptCookie(true);
        cookieManager.setAcceptThirdPartyCookies(webView, true);

        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setDatabaseEnabled(true);
        settings.setAllowFileAccess(true);
        settings.setLoadsImagesAutomatically(true);
        settings.setBlockNetworkLoads(false);
        settings.setBlockNetworkImage(false);
        settings.setCacheMode(WebSettings.LOAD_DEFAULT);
        settings.setUseWideViewPort(true);
        settings.setLoadWithOverviewMode(true);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE);
        settings.setUserAgentString(settings.getUserAgentString() + " ElKabirEstateAPK/" + BuildConfig.VERSION_NAME);

        webView.addJavascriptInterface(new EstateBridge(), "ElKabirAndroid");

        webView.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri uri = request.getUrl();
                String scheme = uri.getScheme() == null ? "" : uri.getScheme().toLowerCase();

                if ("elkabir".equals(scheme)) {
                    webView.loadUrl(SETUP_ASSET_URL);
                    return true;
                }

                if ("http".equals(scheme) || "https".equals(scheme)) {
                    String host = uri.getHost() == null ? "" : uri.getHost().toLowerCase();
                    String serverHost = getActiveServerHost();
                    if (host.equals(serverHost)
                            || host.endsWith(".vercel.app")
                            || host.endsWith("paystack.co")
                            || host.endsWith("paystack.com")) {
                        return false;
                    }
                }

                if (!"file".equals(scheme)) {
                    try {
                        startActivity(new Intent(Intent.ACTION_VIEW, uri));
                    } catch (ActivityNotFoundException ex) {
                        Toast.makeText(MainActivity.this, "No app available to open link.", Toast.LENGTH_SHORT).show();
                    }
                    return true;
                }
                return false;
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                super.onPageFinished(view, url);
                CookieManager.getInstance().flush();
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request != null && request.isForMainFrame()) {
                    String failing = request.getUrl() != null ? request.getUrl().toString() : "";
                    if (failing.startsWith("file:///android_asset/") || failing.startsWith("data:")) {
                        return;
                    }
                    int code = error != null ? error.getErrorCode() : 0;
                    // Ignore canceled/aborted navigations (e.g. fast redirects or rapid taps)
                    if (code == -1 || code == WebViewClient.ERROR_UNKNOWN) {
                        return;
                    }
                    String active = getActiveServerUrl();
                    if (!active.equals(DEFAULT_PRODUCTION_URL)) {
                        saveServerUrl(DEFAULT_PRODUCTION_URL);
                        view.loadUrl(DEFAULT_PRODUCTION_URL + "/app/");
                        return;
                    }
                    String reason = error != null && error.getDescription() != null
                            ? error.getDescription().toString()
                            : "Network unavailable";
                    showOfflineRetryScreen(view, reason);
                }
            }
        });

        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onProgressChanged(WebView view, int newProgress) {
                if (newProgress < 100) {
                    progressBar.setVisibility(View.VISIBLE);
                    progressBar.setProgress(newProgress);
                } else {
                    progressBar.setVisibility(View.GONE);
                }
            }

            @Override
            public boolean onShowFileChooser(
                    WebView view,
                    ValueCallback<Uri[]> filePathCallback,
                    FileChooserParams fileChooserParams
            ) {
                if (fileUploadCallback != null) {
                    fileUploadCallback.onReceiveValue(null);
                }
                fileUploadCallback = filePathCallback;
                Intent intent;
                try {
                    intent = fileChooserParams.createIntent();
                    startActivityForResult(intent, FILE_CHOOSER_REQUEST_CODE);
                } catch (ActivityNotFoundException ex) {
                    fileUploadCallback = null;
                    Toast.makeText(MainActivity.this, "Unable to open file picker.", Toast.LENGTH_SHORT).show();
                    return false;
                }
                return true;
            }
        });

        webView.setDownloadListener(new DownloadListener() {
            @Override
            public void onDownloadStart(
                    String url,
                    String userAgent,
                    String contentDisposition,
                    String mimeType,
                    long contentLength
            ) {
                try {
                    DownloadManager.Request req = new DownloadManager.Request(Uri.parse(url));
                    if (mimeType != null && !mimeType.isEmpty()) {
                        req.setMimeType(mimeType);
                    }
                    String cookies = CookieManager.getInstance().getCookie(url);
                    if (cookies != null) {
                        req.addRequestHeader("Cookie", cookies);
                    }
                    req.addRequestHeader("User-Agent", userAgent);
                    String fileName = URLUtil.guessFileName(url, contentDisposition, mimeType);
                    req.setTitle(fileName);
                    req.setDescription("Downloading from El-Kabir Estate Portal");
                    req.setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
                    req.setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, fileName);

                    DownloadManager dm = (DownloadManager) getSystemService(DOWNLOAD_SERVICE);
                    if (dm != null) {
                        dm.enqueue(req);
                        Toast.makeText(MainActivity.this, "Downloading " + fileName + "...", Toast.LENGTH_SHORT).show();
                    }
                } catch (Exception ex) {
                    try {
                        startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
                    } catch (Exception ignored) {
                        Toast.makeText(MainActivity.this, "Download failed.", Toast.LENGTH_SHORT).show();
                    }
                }
            }
        });
    }

    private void resetStaleServerUrlOnUpgrade() {
        SharedPreferences prefs = getSharedPreferences(PREFS_NAME, MODE_PRIVATE);
        int lastCode = prefs.getInt(KEY_LAST_VERSION_CODE, 0);
        if (lastCode < BuildConfig.VERSION_CODE) {
            prefs.edit()
                    .remove(KEY_SERVER_URL)
                    .putInt(KEY_LAST_VERSION_CODE, BuildConfig.VERSION_CODE)
                    .apply();
        }
    }

    private void loadInitialUrl() {
        String activeUrl = getActiveServerUrl();
        webView.loadUrl(activeUrl + "/app/");
    }

    private void showOfflineRetryScreen(WebView view, String reason) {
        String safeReason = reason == null ? "" : reason.replace("<", "&lt;").replace(">", "&gt;");
        String html = "<!DOCTYPE html><html><head><meta charset='UTF-8'>"
                + "<meta name='viewport' content='width=device-width,initial-scale=1.0'>"
                + "<style>body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;"
                + "background:#F7F4EC;color:#17231C;font-family:-apple-system,sans-serif;padding:24px;text-align:center;}"
                + ".card{max-width:360px;width:100%;background:#fff;border:1px solid #E2DDD0;border-radius:18px;padding:24px;}"
                + "h2{margin:0 0 8px;font-size:18px;color:#144D32;}p{margin:0 0 18px;font-size:13.5px;color:#5C6B61;line-height:1.5;}"
                + ".hint{font-size:11.5px;color:#8A948D;margin:-8px 0 16px;}"
                + "button{width:100%;height:46px;border:0;border-radius:12px;background:#144D32;color:#fff;font-size:14.5px;font-weight:700;}</style>"
                + "</head><body><div class='card'><h2>Connection Interrupted</h2>"
                + "<p>Could not reach El-Kabir Estate right now. Check your mobile data or Wi-Fi and tap below to reload.</p>"
                + (safeReason.isEmpty() ? "" : "<div class='hint'>" + safeReason + "</div>")
                + "<button type='button' onclick='ElKabirAndroid.retryConnection()'>Try Again</button>"
                + "</div></body></html>";
        view.loadDataWithBaseURL(null, html, "text/html", "UTF-8", null);
    }

    private String getActiveServerUrl() {
        SharedPreferences prefs = getSharedPreferences(PREFS_NAME, MODE_PRIVATE);
        String saved = prefs.getString(KEY_SERVER_URL, "");
        if (saved != null && !saved.trim().isEmpty()) {
            return normalizeServerUrl(saved);
        }
        if (BuildConfig.DEFAULT_SERVER_URL != null && !BuildConfig.DEFAULT_SERVER_URL.trim().isEmpty()) {
            return normalizeServerUrl(BuildConfig.DEFAULT_SERVER_URL);
        }
        return DEFAULT_PRODUCTION_URL;
    }

    private String getActiveServerHost() {
        String active = getActiveServerUrl();
        if (active.isEmpty()) return "";
        Uri parsed = Uri.parse(active);
        return parsed.getHost() == null ? "" : parsed.getHost().toLowerCase();
    }

    private void saveServerUrl(String url) {
        getSharedPreferences(PREFS_NAME, MODE_PRIVATE)
                .edit()
                .putString(KEY_SERVER_URL, normalizeServerUrl(url))
                .apply();
    }

    private String normalizeServerUrl(String raw) {
        String s = raw == null ? "" : raw.trim();
        if (s.isEmpty()) return "";
        if (!s.startsWith("http://") && !s.startsWith("https://")) {
            s = "https://" + s;
        }
        while (s.endsWith("/")) {
            s = s.substring(0, s.length() - 1);
        }
        if (s.endsWith("/app")) {
            s = s.substring(0, s.length() - 4);
        }
        return s;
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == FILE_CHOOSER_REQUEST_CODE && fileUploadCallback != null) {
            Uri[] results = WebChromeClient.FileChooserParams.parseResult(resultCode, data);
            fileUploadCallback.onReceiveValue(results);
            fileUploadCallback = null;
        }
    }

    @Override
    public void onBackPressed() {
        if (webView != null && webView.canGoBack()) {
            webView.goBack();
        } else {
            super.onBackPressed();
        }
    }

    @Override
    protected void onPause() {
        super.onPause();
        CookieManager.getInstance().flush();
    }

    @Override
    protected void onStop() {
        super.onStop();
        CookieManager.getInstance().flush();
    }

    private final class EstateBridge {
        @JavascriptInterface
        public String getAppVersion() {
            return BuildConfig.VERSION_NAME;
        }

        @JavascriptInterface
        public String getServerUrl() {
            return getActiveServerUrl();
        }

        @JavascriptInterface
        public void setServerUrl(final String rawUrl) {
            final String normalized = normalizeServerUrl(rawUrl);
            if (normalized.isEmpty()) return;
            saveServerUrl(normalized);
            runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    webView.loadUrl(normalized + "/app/");
                }
            });
        }

        @JavascriptInterface
        public void openServerSetup() {
            runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    webView.loadUrl(SETUP_ASSET_URL);
                }
            });
        }

        @JavascriptInterface
        public void persistSession() {
            CookieManager.getInstance().flush();
        }

        @JavascriptInterface
        public void retryConnection() {
            runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    loadInitialUrl();
                }
            });
        }

        @JavascriptInterface
        public void clearServerUrl() {
            getSharedPreferences(PREFS_NAME, MODE_PRIVATE).edit().remove(KEY_SERVER_URL).apply();
            runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    loadInitialUrl();
                }
            });
        }
    }
}
