// SPDX-License-Identifier: MIT
package org.inquiline.android;

import android.content.Context;
import android.net.LocalSocket;
import android.net.LocalSocketAddress;
import android.net.http.HttpEngine;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import java.io.ByteArrayOutputStream;
import java.io.EOFException;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.LinkedHashMap;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import org.json.JSONException;
import org.json.JSONObject;

/** "Report a Problem…": collects Android's messages, shows them, and sends them only when asked. */
final class Report {
    enum Phase { WRITING, COLLECTING, READY, SENDING, SENT }

    static final String SERVER = "https://inquiline-report.together-signal-x7k2.workers.dev/report";

    /** The open report. It outlives the window, which Android makes anew when it changes. */
    static Report open;

    Phase phase = Phase.WRITING;
    String note = "", error, code;
    long bytes;
    Runnable changed = () -> {};
    private final File folder;
    private static final Handler MAIN = new Handler(Looper.getMainLooper());

    Report(Context c) {
        folder = new File(c.getCacheDir(), "report");
        delete(folder);
    }

    File files() { return new File(folder, "Inquiline Report"); }

    private File archive() { return new File(folder, "report.tar.xz"); }

    void collect(Context c) {
        become(Phase.COLLECTING, null);
        String device = Settings.Global.getString(c.getContentResolver(), Settings.Global.DEVICE_NAME);
        work(() -> {
            delete(folder);
            if (!files().mkdirs()) throw new IOException("There is no room for the report.");
            Set<String> words = new TreeSet<>();
            // The name the person gave it. Google's own would only take the model out everywhere, ours the name of this app.
            if (device != null && !device.equalsIgnoreCase(Build.MODEL) && !device.equalsIgnoreCase(Build.BRAND)
                    && !device.equalsIgnoreCase(Build.DEVICE) && !device.equalsIgnoreCase(Build.PRODUCT)
                    && !device.equalsIgnoreCase("Inquiline") && !device.equalsIgnoreCase("Inquiline Native")) words.add(device);
            byte[] b;
            Map<String, String> mac;
            try (LocalSocket s = helper("report")) {
                InputStream in = s.getInputStream();
                mac = about(in);
                ByteArrayOutputStream all = new ByteArrayOutputStream(32 << 20);
                in.transferTo(all);
                b = all.toByteArray();
            }
            if (b.length <= Messages.FIRST) throw new IOException("Android's messages could not be read.");
            words.add(mac.getOrDefault("serial", ""));
            String about = "Report made: " + new SimpleDateFormat("yyyy-MM-dd HH:mm:ss Z", Locale.US).format(new Date())
                    + ", in Android\nInquiline Native: " + mac.get("version") + "\nMac: " + mac.get("model") + " (" + mac.get("board")
                    + ")\nAndroid: " + Build.FINGERPRINT + "\nKernel: " + mac.get("kernel") + "\n";
            Messages.write(files(), note, about, b, words);
            Messages.pack(files(), archive());
            bytes = archive().length();
            return Phase.READY;
        }, Phase.WRITING);
    }

    void send(Context c, String version) {
        become(Phase.SENDING, null);
        work(() -> {
            // Android's own engine tries IPv6 and IPv4 side by side. The plain one waits for a dead IPv6 to time out first.
            HttpEngine engine = new HttpEngine.Builder(c).build();
            HttpURLConnection h = (HttpURLConnection) engine.openConnection(new URL(SERVER));
            try {
                h.setRequestMethod("POST");
                h.setDoOutput(true);
                h.setConnectTimeout(30_000);
                h.setReadTimeout(300_000);
                h.setFixedLengthStreamingMode(archive().length());
                h.setRequestProperty("Content-Type", "application/x-xz");
                h.setRequestProperty("User-Agent", "Inquiline Native " + version + " (Android)");
                try (OutputStream o = h.getOutputStream(); InputStream in = new FileInputStream(archive())) { in.transferTo(o); }
                boolean ok = h.getResponseCode() == 200;
                JSONObject answer;
                try (InputStream in = ok ? h.getInputStream() : h.getErrorStream()) {
                    answer = new JSONObject(in == null ? "{}" : new String(in.readAllBytes(), StandardCharsets.UTF_8));
                }
                code = answer.optString("code");
                if (!ok || code.isEmpty()) throw new IOException(answer.optString("error", "The report could not be sent. Try again later."));
                return Phase.SENT;
            } catch (JSONException | android.net.http.HttpException | java.net.SocketTimeoutException e) {
                throw new IOException("The report could not be sent. Try again later.", e);
            } finally {
                h.disconnect();
                try { engine.shutdown(); } catch (IllegalStateException e) { /* still closing the connection: it ends with the app */ }
            }
        }, Phase.READY);
    }

    /** Nothing of a report stays on the Mac. */
    void discard() {
        open = null;
        changed = () -> {};
        delete(folder);
    }

    private interface Work { Phase run() throws Exception; }

    private void work(Work w, Phase otherwise) {
        new Thread(() -> {
            Phase p = otherwise;
            String why = null;
            try {
                p = w.run();
            } catch (Exception e) {
                android.util.Log.w("Inquiline", "report", e);
                why = e instanceof IOException && e.getMessage() != null ? e.getMessage() : "Something went wrong. Try again.";
            } catch (OutOfMemoryError e) {
                why = "There is not enough memory for the report. Close other apps and try again.";
            }
            Phase to = p;
            String said = why;
            MAIN.post(() -> become(to, said));
        }, "report").start();
    }

    private void become(Phase p, String why) {
        phase = p;
        error = why;
        changed.run();
    }

    private static void delete(File f) {
        File[] in = f.listFiles();
        if (in != null) for (File x : in) delete(x);
        f.delete();
    }

    // The helper (inq-app-helper), which only this app can reach.

    static LocalSocket helper(String ask) throws IOException {
        LocalSocket s = new LocalSocket();
        try {
            s.connect(new LocalSocketAddress("inq-app", LocalSocketAddress.Namespace.RESERVED));
            s.setSoTimeout(30_000);
            s.getOutputStream().write((ask + "\n").getBytes(StandardCharsets.US_ASCII));
            return s;
        } catch (IOException e) {
            s.close();
            throw e;
        }
    }

    /** name=value lines up to an empty one, and not a byte more. */
    static Map<String, String> about(InputStream in) throws IOException {
        Map<String, String> out = new LinkedHashMap<>();
        ByteArrayOutputStream line = new ByteArrayOutputStream();
        while (true) {
            int c = in.read();
            if (c < 0) throw new EOFException();
            if (c != '\n') { line.write(c); continue; }
            String l = line.toString(StandardCharsets.UTF_8);
            if (l.isEmpty()) return out;
            int at = l.indexOf('=');
            if (at > 0) out.put(l.substring(0, at), l.substring(at + 1));
            line.reset();
        }
    }
}
