package io.github.byoj.assistant;

import android.content.Context;
import android.net.DhcpInfo;
import android.net.wifi.WifiManager;

import org.json.JSONArray;
import org.json.JSONObject;

import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.InetAddress;
import java.net.SocketTimeoutException;
import java.nio.charset.StandardCharsets;
import java.util.LinkedHashMap;
import java.util.Map;

/**
 * Finds assistants on the same network (for servers with no screen): sends "BYOJ-DISCOVER 1" by UDP broadcast to
 * port 47474 and collects the answers for about 2.5 seconds. An answer is only a hint: the app still connects over
 * HTTPS and accepts only a certificate the phone trusts, so a fake answer cannot read anything.
 */
public final class Discover {
    public static final int PORT = 47474;

    /** Runs on a background thread. Returns a JSON array of {name, url, version, ca}. */
    public static String find(Context ctx) {
        Map<String, JSONObject> found = new LinkedHashMap<>();
        WifiManager wm = (WifiManager) ctx.getApplicationContext().getSystemService(Context.WIFI_SERVICE);
        WifiManager.MulticastLock lock = null;
        try (DatagramSocket s = new DatagramSocket()) {
            if (wm != null) { lock = wm.createMulticastLock("byoj-discover"); lock.acquire(); }
            s.setBroadcast(true); s.setSoTimeout(400);
            byte[] ask = "BYOJ-DISCOVER 1".getBytes(StandardCharsets.US_ASCII);
            InetAddress[] targets = {InetAddress.getByName("255.255.255.255"), subnetBroadcast(wm)};
            long end = System.currentTimeMillis() + 2500, nextSend = 0;
            byte[] buf = new byte[4096];
            while (System.currentTimeMillis() < end) {
                if (System.currentTimeMillis() >= nextSend) {          // send three times: Wi-Fi drops broadcasts
                    for (InetAddress t : targets) if (t != null) try { s.send(new DatagramPacket(ask, ask.length, t, PORT)); } catch (Exception ignored) {}
                    nextSend = System.currentTimeMillis() + 800;
                }
                DatagramPacket p = new DatagramPacket(buf, buf.length);
                try { s.receive(p); } catch (SocketTimeoutException e) { continue; }
                try {
                    JSONObject o = new JSONObject(new String(p.getData(), 0, p.getLength(), StandardCharsets.UTF_8));
                    String url = o.optString("url");
                    if (o.optInt("byoj") != 1 || !url.startsWith("https://")) continue;
                    found.put(url, new JSONObject().put("name", o.optString("name", "Assistant")).put("url", url)
                            .put("version", o.optString("version")).put("ca", o.optString("ca")));
                } catch (Exception ignored) {}
            }
        } catch (Exception ignored) {
        } finally { if (lock != null && lock.isHeld()) lock.release(); }
        return new JSONArray(found.values()).toString();
    }

    @SuppressWarnings("deprecation")
    static InetAddress subnetBroadcast(WifiManager wm) {
        try {
            DhcpInfo d = wm == null ? null : wm.getDhcpInfo();
            if (d == null || d.ipAddress == 0) return null;
            int b = (d.ipAddress & d.netmask) | ~d.netmask;
            byte[] q = new byte[4];
            for (int k = 0; k < 4; k++) q[k] = (byte) ((b >> (k * 8)) & 0xFF);
            return InetAddress.getByAddress(q);
        } catch (Exception e) { return null; }
    }
}
