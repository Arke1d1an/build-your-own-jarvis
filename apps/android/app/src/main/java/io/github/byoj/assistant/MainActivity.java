package io.github.byoj.assistant;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.net.Uri;
import android.net.http.SslError;
import android.os.Bundle;
import android.view.WindowManager;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.PermissionRequest;
import android.webkit.SslErrorHandler;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import java.net.URLEncoder;
import java.util.ArrayList;
import java.util.List;

/**
 * Build Your Own Jarvis for Android: your own assistant (its chat window, voice and HUD) in a phone app.
 * The first time it asks for your assistant's address - best your Tailscale one (https://name.your-tailnet.ts.net),
 * which works anywhere. Only HTTPS with a certificate the phone trusts is accepted: never "proceed anyway".
 * Links that are not your assistant open in the normal browser.
 */
public class MainActivity extends Activity {
    static final String START = "file:///android_asset/start.html";
    static final int REQ_PERMS = 7, REQ_FILE = 8;

    WebView web;
    SharedPreferences prefs;
    PermissionRequest pendingPerm;
    ValueCallback<Uri[]> fileCallback;
    Guide guide;      // 3.0: nearest shelter / hospital, offline (GPS + saved list)

    String assistantUrl() { return prefs.getString("url", ""); }

    boolean isAssistant(String u) {
        String base = assistantUrl();
        if (base.isEmpty()) return false;
        try {
            Uri a = Uri.parse(u), b = Uri.parse(base);
            return "https".equals(a.getScheme()) && a.getHost() != null && a.getHost().equalsIgnoreCase(b.getHost())
                    && a.getPort() == b.getPort();
        } catch (Exception e) { return false; }
    }

    @SuppressLint({"SetJavaScriptEnabled", "AddJavascriptInterface"})
    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        prefs = getSharedPreferences("assistant", MODE_PRIVATE);
        getWindow().setStatusBarColor(Color.rgb(11, 15, 20));
        getWindow().setNavigationBarColor(Color.rgb(11, 15, 20));
        web = new WebView(this);
        web.setBackgroundColor(Color.rgb(11, 15, 20));
        setContentView(web);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(false);        // spoken replies play by themselves
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(true);
        s.setSupportMultipleWindows(false);
        s.setUserAgentString(s.getUserAgentString() + " BYOJApp/3.0 (Android)");
        CookieManager.getInstance().setAcceptCookie(true);
        web.addJavascriptInterface(new StartBridge(), "AssistantApp");
        guide = new Guide(this, web, this::assistantUrl, () -> { if (assistantUrl().isEmpty()) showStart(""); else web.loadUrl(assistantUrl()); });
        web.addJavascriptInterface(guide, "NearestHelp");

        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                String u = r.getUrl().toString();
                if (isAssistant(u) || u.startsWith("file:///android_asset/") || u.startsWith("blob:") || u.startsWith("data:")) return false;
                openOutside(r.getUrl());
                return true;
            }

            @Override
            public void onPageFinished(WebView v, String url) {
                if (url != null && url.startsWith(Guide.PAGE)) guide.start(); else guide.stop();
                if (isAssistant(url)) guide.maybeRefresh();      // keep the offline list fresh while online
                // On a phone the HUD starts as its small round head (tap it to expand).
                if (isAssistant(url)) v.evaluateJavascript("try{if(!localStorage.getItem('jarvisHud.v1'))"
                        + "localStorage.setItem('jarvisHud.v1',JSON.stringify({min:true,face:false}))}catch(e){}", null);
            }

            @Override
            public void onReceivedError(WebView v, WebResourceRequest r, WebResourceError e) {
                if (r.isForMainFrame() && isAssistant(r.getUrl().toString())) showStart(String.valueOf(e.getDescription()));
            }

            @Override
            public void onReceivedSslError(WebView v, SslErrorHandler h, SslError err) {
                h.cancel();
                if (isAssistant(err.getUrl())) showStart("cert");
            }
        });

        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onPermissionRequest(PermissionRequest req) {
                if (!isAssistant(req.getOrigin().toString())) { req.deny(); return; }
                List<String> need = new ArrayList<>();
                for (String r : req.getResources()) {
                    if (PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(r) && !has(Manifest.permission.RECORD_AUDIO)) need.add(Manifest.permission.RECORD_AUDIO);
                    if (PermissionRequest.RESOURCE_VIDEO_CAPTURE.equals(r) && !has(Manifest.permission.CAMERA)) need.add(Manifest.permission.CAMERA);
                }
                if (need.isEmpty()) { req.grant(req.getResources()); return; }
                pendingPerm = req;
                requestPermissions(need.toArray(new String[0]), REQ_PERMS);
            }

            @Override
            public boolean onShowFileChooser(WebView v, ValueCallback<Uri[]> cb, FileChooserParams p) {
                if (fileCallback != null) fileCallback.onReceiveValue(null);
                fileCallback = cb;
                try { startActivityForResult(p.createIntent(), REQ_FILE); }
                catch (ActivityNotFoundException e) { fileCallback = null; return false; }
                return true;
            }
        });

        if (wantsGuide(getIntent())) guide.open();
        else if (saved != null) web.restoreState(saved);
        else if (assistantUrl().isEmpty()) showStart("");
        else web.loadUrl(assistantUrl());
    }

    static boolean wantsGuide(Intent i) { return i != null && i.getData() != null && "byoj".equals(i.getData().getScheme()) && "guide".equals(i.getData().getHost()); }

    @Override protected void onNewIntent(Intent i) { super.onNewIntent(i); if (wantsGuide(i)) guide.open(); }

    boolean has(String p) { return checkSelfPermission(p) == PackageManager.PERMISSION_GRANTED; }

    void openOutside(Uri u) {
        String sch = u.getScheme();
        if (!"http".equals(sch) && !"https".equals(sch) && !"mailto".equals(sch)) return;
        try { startActivity(new Intent(Intent.ACTION_VIEW, u)); } catch (ActivityNotFoundException ignored) {}
    }

    void showStart(String reason) {
        try {
            web.loadUrl(START + "?url=" + URLEncoder.encode(assistantUrl(), "UTF-8") + "&reason=" + URLEncoder.encode(reason == null ? "" : reason, "UTF-8"));
        } catch (Exception e) { web.loadUrl(START); }
    }

    /** Only the built-in start page may use this (retry, set the address). */
    class StartBridge {
        boolean fromStart() {
            final String[] u = {""};
            java.util.concurrent.CountDownLatch l = new java.util.concurrent.CountDownLatch(1);
            web.post(() -> { u[0] = String.valueOf(web.getUrl()); l.countDown(); });
            try { l.await(); } catch (InterruptedException ignored) {}
            return u[0].startsWith(START);
        }

        @JavascriptInterface public void retry() { if (fromStart() && !assistantUrl().isEmpty()) web.post(() -> web.loadUrl(assistantUrl())); }

        @JavascriptInterface public boolean setUrl(String url) {
            if (!fromStart()) return false;
            String t = url.trim();
            if (!t.contains("://")) t = "https://" + t;
            Uri u = Uri.parse(t);
            if (!"https".equals(u.getScheme()) || u.getHost() == null || u.getHost().isEmpty()) return false;
            prefs.edit().putString("url", "https://" + u.getHost() + (u.getPort() > 0 ? ":" + u.getPort() : "")).apply();
            web.post(() -> web.loadUrl(assistantUrl()));
            return true;
        }

        @JavascriptInterface public void guide() { if (fromStart()) web.post(() -> guide.open()); }

        /** Look for assistants on this network; the answer comes back to the page as found([...]). */
        @JavascriptInterface public void discover() {
            if (!fromStart()) return;
            new Thread(() -> { String r = Discover.find(MainActivity.this); web.post(() -> web.evaluateJavascript("window.found&&found(" + r + ")", null)); }).start();
        }

        @JavascriptInterface public void openCaHelp() {
            if (!fromStart() || assistantUrl().isEmpty()) return;
            web.post(() -> openOutside(Uri.parse(assistantUrl() + "/hands/ca.pem")));
        }
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] perms, int[] res) {
        if (code == Guide.REQ_LOCATION) { guide.onPermission(); return; }
        if (code != REQ_PERMS || pendingPerm == null) return;
        List<String> ok = new ArrayList<>();
        for (String r : pendingPerm.getResources()) {
            if (PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(r) && has(Manifest.permission.RECORD_AUDIO)) ok.add(r);
            if (PermissionRequest.RESOURCE_VIDEO_CAPTURE.equals(r) && has(Manifest.permission.CAMERA)) ok.add(r);
        }
        if (ok.isEmpty()) pendingPerm.deny(); else pendingPerm.grant(ok.toArray(new String[0]));
        pendingPerm = null;
    }

    @Override
    protected void onActivityResult(int code, int result, Intent data) {
        if (code == REQ_FILE && fileCallback != null) {
            fileCallback.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(result, data));
            fileCallback = null;
        }
    }

    @Override protected void onSaveInstanceState(Bundle out) { super.onSaveInstanceState(out); web.saveState(out); }

    @Override
    public void onBackPressed() {
        if (web.canGoBack()) web.goBack(); else super.onBackPressed();
    }

    @Override protected void onResume() { super.onResume(); web.onResume(); if (String.valueOf(web.getUrl()).startsWith(Guide.PAGE)) guide.start(); getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON); }
    @Override protected void onPause() { guide.stop(); web.onPause(); getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON); super.onPause(); }
}
