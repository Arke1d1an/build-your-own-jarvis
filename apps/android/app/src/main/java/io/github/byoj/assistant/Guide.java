package io.github.byoj.assistant;

import android.Manifest;
import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;
import android.location.Location;
import android.location.LocationListener;
import android.location.LocationManager;
import android.net.Uri;
import android.os.Bundle;
import android.os.Looper;
import android.webkit.JavascriptInterface;
import android.webkit.WebView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.Locale;
import java.util.concurrent.CountDownLatch;
import java.util.function.Supplier;

/**
 * Nearest help, offline: the phone's own GPS + compass, and a list of shelters / hospitals / fire / police saved on the
 * phone. The list is made while online (from your assistant, or straight from OpenStreetMap) and is used when there is
 * no internet. Only the built-in guide page (file:///android_asset/guide.html) can use these methods.
 * Privacy: to make the list, only a rounded position (about 10 km) is sent - to your own assistant first.
 */
public class Guide implements LocationListener, SensorEventListener {
    public static final String PAGE = "file:///android_asset/guide.html";
    public static final int REQ_LOCATION = 41;
    static final String OVERPASS = "https://overpass-api.de/api/interpreter";
    static final String[][] KIND = {{"amenity", "hospital", "hospital"}, {"amenity", "clinic", "clinic"},
            {"amenity", "fire_station", "fire"}, {"amenity", "police", "police"}, {"emergency", "assembly_point", "assembly"},
            {"amenity", "community_centre", "community"}, {"social_facility", "shelter", "shelter"}};

    final Activity act;
    final WebView web;
    final Supplier<String> base;     // the assistant's https address ("" if not set)
    final Runnable onBack;
    final File cache;
    volatile Location last;
    volatile float heading = Float.NaN;
    boolean listening;

    public Guide(Activity act, WebView web, Supplier<String> base, Runnable onBack) {
        this.act = act; this.web = web; this.base = base; this.onBack = onBack;
        this.cache = new File(act.getFilesDir(), "nearest-help.json");
    }

    boolean hasLocation() {
        return act.checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED
            || act.checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION) == PackageManager.PERMISSION_GRANTED;
    }

    boolean fromGuide() {
        final String[] u = {""};
        CountDownLatch l = new CountDownLatch(1);
        web.post(() -> { u[0] = String.valueOf(web.getUrl()); l.countDown(); });
        try { l.await(); } catch (InterruptedException ignored) {}
        return u[0].startsWith(PAGE);
    }

    /** Open the guide (from a button, the offline screen or the launcher shortcut). */
    public void open() { web.loadUrl(PAGE); }

    /** Start GPS + compass while the guide is on screen. */
    @SuppressWarnings("MissingPermission")
    public void start() {
        if (listening) return;
        if (!hasLocation()) {
            act.requestPermissions(new String[]{Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION}, REQ_LOCATION);
            return;
        }
        LocationManager lm = (LocationManager) act.getSystemService(Context.LOCATION_SERVICE);
        try {
            for (String p : new String[]{LocationManager.GPS_PROVIDER, LocationManager.NETWORK_PROVIDER}) {
                if (!lm.isProviderEnabled(p)) continue;
                Location k = lm.getLastKnownLocation(p);
                if (k != null && (last == null || k.getTime() > last.getTime())) last = k;
                lm.requestLocationUpdates(p, 2000, 3, this, Looper.getMainLooper());
            }
        } catch (Exception ignored) {}
        SensorManager sm = (SensorManager) act.getSystemService(Context.SENSOR_SERVICE);
        Sensor rv = sm.getDefaultSensor(Sensor.TYPE_ROTATION_VECTOR);
        if (rv != null) sm.registerListener(this, rv, SensorManager.SENSOR_DELAY_UI);
        listening = true;
    }

    public void stop() {
        if (!listening) return;
        try { ((LocationManager) act.getSystemService(Context.LOCATION_SERVICE)).removeUpdates(this); } catch (Exception ignored) {}
        ((SensorManager) act.getSystemService(Context.SENSOR_SERVICE)).unregisterListener(this);
        listening = false;
    }

    public void onPermission() { if (hasLocation()) start(); }

    @Override public void onLocationChanged(Location l) { if (last == null || l.getAccuracy() < 200 || l.getTime() - last.getTime() > 60000) last = l; }
    @Override public void onStatusChanged(String p, int s, Bundle b) {}
    @Override public void onProviderEnabled(String p) {}
    @Override public void onProviderDisabled(String p) {}

    final float[] rot = new float[9], ori = new float[3];
    @Override public void onSensorChanged(SensorEvent e) {
        SensorManager.getRotationMatrixFromVector(rot, e.values);
        SensorManager.getOrientation(rot, ori);
        heading = (float) ((Math.toDegrees(ori[0]) + 360) % 360);
    }
    @Override public void onAccuracyChanged(Sensor s, int a) {}

    // ------------------------------------------------------------------ for the guide page
    @JavascriptInterface public void wantLocation() { if (fromGuide()) act.runOnUiThread(this::start); }

    @JavascriptInterface public String location() {
        Location l = last;
        if (l == null || !fromGuide()) return "";
        return String.format(Locale.US, "{\"lat\":%.6f,\"lon\":%.6f,\"acc\":%.0f,\"t\":%d}", l.getLatitude(), l.getLongitude(), l.getAccuracy(), l.getTime());
    }

    @JavascriptInterface public String heading() { float h = heading; return Float.isNaN(h) || !fromGuide() ? "" : String.valueOf(h); }

    @JavascriptInterface public String places() {
        if (!fromGuide()) return "";
        try { return new String(Files.readAllBytes(cache.toPath()), StandardCharsets.UTF_8); } catch (Exception e) { return ""; }
    }

    @JavascriptInterface public void refresh(double lat, double lon) {
        if (!fromGuide()) return;
        new Thread(() -> {
            String err = update(lat, lon);
            web.post(() -> web.evaluateJavascript("window.guideUpdated&&guideUpdated(" + (err == null) + "," + JSONObject.quote(err == null ? "" : err) + ")", null));
        }).start();
    }

    @JavascriptInterface public void openMap(double lat, double lon, String name) {
        if (!fromGuide()) return;
        String label = name == null ? "" : name.replaceAll("[()]", "");
        Uri u = Uri.parse(String.format(Locale.US, "geo:%.6f,%.6f?q=%.6f,%.6f(%s)", lat, lon, lat, lon, Uri.encode(label)));
        act.runOnUiThread(() -> {
            try { act.startActivity(new Intent(Intent.ACTION_VIEW, u)); }
            catch (Exception e) {
                try { act.startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(String.format(Locale.US,
                        "https://www.openstreetmap.org/directions?to=%.6f%%2C%.6f", lat, lon)))); } catch (Exception ignored) {}
            }
        });
    }

    @JavascriptInterface public void call(String phone) {
        if (!fromGuide() || phone == null) return;
        String n = phone.split("[;,]")[0].replaceAll("[^0-9+]", "");
        if (n.isEmpty()) return;
        act.runOnUiThread(() -> { try { act.startActivity(new Intent(Intent.ACTION_DIAL, Uri.parse("tel:" + n))); } catch (Exception ignored) {} });
    }

    @JavascriptInterface public void back() { if (fromGuide()) act.runOnUiThread(onBack); }

    // ------------------------------------------------------------------ the saved list
    /** While the assistant is open and online: refresh the list quietly if it is missing, a day old, or far away. */
    @SuppressWarnings("MissingPermission")
    public void maybeRefresh() {
        if (!hasLocation()) return;
        Location l = last;
        try {
            LocationManager lm = (LocationManager) act.getSystemService(Context.LOCATION_SERVICE);
            for (String p : new String[]{LocationManager.NETWORK_PROVIDER, LocationManager.GPS_PROVIDER}) {
                Location k = lm.getLastKnownLocation(p);
                if (k != null && (l == null || k.getTime() > l.getTime())) l = k;
            }
        } catch (Exception ignored) {}
        if (l == null) return;
        final double lat = l.getLatitude(), lon = l.getLongitude();
        try {
            if (cache.exists()) {
                JSONObject o = new JSONObject(new String(Files.readAllBytes(cache.toPath()), StandardCharsets.UTF_8));
                float[] d = new float[1];
                Location.distanceBetween(lat, lon, o.getDouble("lat"), o.getDouble("lon"), d);
                if (System.currentTimeMillis() - o.getLong("t") < 86400000L && d[0] < 10000) return;
            }
        } catch (Exception ignored) {}
        new Thread(() -> update(lat, lon)).start();
    }

    /** Returns null when the list was saved, else a short reason. */
    synchronized String update(double lat, double lon) {
        double rlat = Math.round(lat * 10) / 10.0, rlon = Math.round(lon * 10) / 10.0;   // rounded: ~10 km
        JSONArray items = null; String src = null, why = "no internet";
        String b = base.get();
        if (b != null && !b.isEmpty()) {
            try {
                items = new JSONArray(http(b + String.format(Locale.US, "/hud/world/emergency/places?lat=%.1f&lon=%.1f", rlat, rlon), null));
                src = "assistant";
            } catch (Exception e) { why = "assistant: " + e.getMessage(); }
        }
        if (items == null) {
            try { items = overpass(rlat, rlon); src = "openstreetmap"; } catch (Exception e) { why = "map data: " + e.getMessage(); }
        }
        if (items == null) return why;
        try {
            JSONObject o = new JSONObject().put("t", System.currentTimeMillis()).put("lat", rlat).put("lon", rlon).put("src", src).put("items", items);
            File tmp = new File(cache.getPath() + ".tmp");
            try (OutputStream out = new FileOutputStream(tmp)) { out.write(o.toString().getBytes(StandardCharsets.UTF_8)); }
            if (!tmp.renameTo(cache)) return "could not save";
            return null;
        } catch (Exception e) { return "could not save"; }
    }

    static String http(String url, String form) throws Exception {
        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
        c.setConnectTimeout(8000); c.setReadTimeout(60000);
        c.setRequestProperty("Accept", "application/json");
        c.setRequestProperty("User-Agent", "NearestHelp/3.0 (self-hosted assistant app)");
        if (form != null) {
            c.setDoOutput(true); c.setRequestMethod("POST");
            c.setRequestProperty("Content-Type", "application/x-www-form-urlencoded");
            try (OutputStream o = c.getOutputStream()) { o.write(form.getBytes(StandardCharsets.UTF_8)); }
        }
        int code = c.getResponseCode();
        if (code != 200) throw new Exception("HTTP " + code);
        try (InputStream in = c.getInputStream()) {
            ByteArrayOutputStream bo = new ByteArrayOutputStream(); byte[] buf = new byte[16384]; int n;
            while ((n = in.read(buf)) > 0) { bo.write(buf, 0, n); if (bo.size() > 8_000_000) throw new Exception("too big"); }
            return bo.toString("UTF-8");
        }
    }

    static JSONArray overpass(double lat, double lon) throws Exception {
        StringBuilder q = new StringBuilder("[out:json][timeout:50];(");
        for (String[] k : KIND) q.append(String.format(Locale.US, "nwr[\"%s\"=\"%s\"](around:25000,%.4f,%.4f);", k[0], k[1], lat, lon));
        q.append(");out center tags;");
        JSONArray els = new JSONObject(http(OVERPASS, "data=" + URLEncoder.encode(q.toString(), "UTF-8"))).getJSONArray("elements");
        JSONArray out = new JSONArray();
        for (int i = 0; i < els.length(); i++) {
            JSONObject e = els.getJSONObject(i), t = e.optJSONObject("tags");
            if (t == null) t = new JSONObject();
            JSONObject ce = e.optJSONObject("center");
            double la = e.has("lat") ? e.getDouble("lat") : ce != null ? ce.getDouble("lat") : Double.NaN;
            double lo = e.has("lon") ? e.getDouble("lon") : ce != null ? ce.getDouble("lon") : Double.NaN;
            if (Double.isNaN(la)) continue;
            String kind = "other";
            for (String[] k : KIND) if (k[1].equals(t.optString(k[0]))) { kind = k[2]; break; }
            if ("hospital".equals(kind) && "no".equals(t.optString("emergency"))) kind = "clinic";
            String addr = (t.optString("addr:housenumber") + " " + t.optString("addr:street")).trim();
            if (!t.optString("addr:city").isEmpty()) addr += (addr.isEmpty() ? "" : ", ") + t.optString("addr:city");
            String name = t.optString("name", t.optString("official_name", kind));
            out.put(new JSONObject().put("k", kind).put("n", name).put("lat", Math.round(la * 1e5) / 1e5).put("lon", Math.round(lo * 1e5) / 1e5)
                    .put("a", addr).put("ph", t.optString("phone", t.optString("contact:phone"))).put("er", "yes".equals(t.optString("emergency"))));
        }
        return out;
    }
}
