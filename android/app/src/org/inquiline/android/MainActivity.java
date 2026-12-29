// SPDX-License-Identifier: MIT
package org.inquiline.android;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.Dialog;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Intent;
import android.content.res.ColorStateList;
import android.content.res.Configuration;
import android.graphics.Typeface;
import android.graphics.drawable.ColorDrawable;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.net.LocalSocket;
import android.net.Uri;
import android.os.Bundle;
import android.text.Editable;
import android.text.TextWatcher;
import android.text.format.Formatter;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup.LayoutParams;
import android.view.WindowInsets;
import android.widget.BaseAdapter;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ListView;
import android.widget.ProgressBar;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;
import java.io.BufferedInputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.RandomAccessFile;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.Map;

/** The window of the Mac app, in Android: restart to macOS, report a problem, sponsor. */
public final class MainActivity extends Activity {
    private static final String SPONSOR = "https://github.com/sponsors/mehmedian";
    private static final String ISSUES = "https://github.com/inquiline-app/inquiline-native/issues/new";

    private int page, card, line, text, second, plain, accent;
    private String version = "";
    private TextView name;
    private Dialog sheet;
    private Report.Phase shown;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        boolean dark = (getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES;
        page = dark ? 0xff282828 : 0xffececec;
        card = dark ? 0xff323232 : 0xfff7f7f7;
        line = dark ? 0xff444444 : 0xffdcdcdc;
        text = dark ? 0xffe6e6e6 : 0xff222222;
        second = dark ? 0xffa0a0a0 : 0xff6e6e6e;
        plain = dark ? 0xff5c5c5e : 0xffffffff;
        accent = dark ? 0xff0a6fe0 : 0xff0068da;

        LinearLayout all = column();
        all.addView(card(header()));
        name = label("Inquiline Native", 14, text);
        LinearLayout first = row(name, null);
        LinearLayout report = row(label("Something doesn't work?", 14, text),
                button("Report a Problem…", false, v -> { Report.open = new Report(this); showReport(); }));
        LinearLayout sponsor = row(label("Support development", 14, text), button("Sponsor…", false, v -> web(SPONSOR)));
        all.addView(card(first, report, sponsor));

        FrameLayout middle = new FrameLayout(this);
        middle.addView(all, new FrameLayout.LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT));
        ScrollView scroll = new ScrollView(this) {
            @Override protected void onMeasure(int w, int h) {      // as wide as the Mac's window, in the middle
                int side = Math.max(dp(20), (MeasureSpec.getSize(w) - dp(520)) / 2);
                middle.setPadding(side, dp(12), side, dp(12));
                super.onMeasure(w, h);
            }
        };
        scroll.setBackgroundColor(page);
        scroll.setFillViewport(false);
        scroll.addView(middle);
        scroll.setOnApplyWindowInsetsListener((v, i) -> {
            android.graphics.Insets e = i.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
            v.setPadding(e.left, e.top, e.right, e.bottom);
            return WindowInsets.CONSUMED;
        });
        setContentView(scroll);
        getWindow().setBackgroundDrawable(new ColorDrawable(page));
        int light = android.view.WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                | android.view.WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS
                | android.view.WindowInsetsController.APPEARANCE_LIGHT_CAPTION_BARS;
        getWindow().getInsetsController().setSystemBarsAppearance(dark ? 0 : light, light);

        new Thread(() -> {
            try (LocalSocket s = Report.helper("about")) {
                Map<String, String> m = Report.about(s.getInputStream());
                runOnUiThread(() -> { version = m.getOrDefault("version", ""); name.setText("Inquiline Native " + version); });
            } catch (IOException e) {
                android.util.Log.w("Inquiline", "about", e);
            }
        }, "about").start();
        if (Report.open != null) showReport();
    }

    @Override protected void onDestroy() {
        if (Report.open != null) Report.open.changed = () -> {};
        if (sheet != null) { sheet.setOnDismissListener(null); sheet.dismiss(); }
        super.onDestroy();
    }

    private View header() {
        ImageView icon = new ImageView(this);
        icon.setImageResource(R.drawable.logo);
        LinearLayout words = column();
        TextView title = label("macOS", 17, text);
        title.setTypeface(Typeface.create(Typeface.DEFAULT, 600, false));
        words.addView(title);
        words.addView(label("If Android starts again, hold the power button while the Mac starts and choose macOS.", 13, second));
        LinearLayout h = new LinearLayout(this);
        h.setGravity(Gravity.CENTER_VERTICAL);
        h.setPadding(dp(12), dp(14), dp(14), dp(14));
        h.addView(icon, new LinearLayout.LayoutParams(dp(56), dp(56)));
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(0, LayoutParams.WRAP_CONTENT, 1);
        p.setMargins(dp(12), 0, dp(12), 0);
        h.addView(words, p);
        h.addView(button("Restart to macOS…", true, v -> restart()));
        return h;
    }

    private void restart() {
        new AlertDialog.Builder(this).setTitle("Restart to macOS?")
            .setMessage("Android closes, along with everything open in it.")
            .setNegativeButton("Cancel", null)
            .setPositiveButton("Restart", (d, w) -> new Thread(() -> {
                boolean ok = false;
                try (LocalSocket s = Report.helper("restart")) {
                    ok = s.getInputStream().read() == 'o';
                } catch (IOException e) {
                    android.util.Log.w("Inquiline", "restart", e);
                }
                if (!ok) runOnUiThread(() -> Toast.makeText(this, "The Mac could not be restarted from here. Use Android's power menu.", Toast.LENGTH_LONG).show());
            }, "restart").start())
            .show();
    }

    private void web(String url) {
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
        } catch (ActivityNotFoundException e) {
            Toast.makeText(this, url, Toast.LENGTH_LONG).show();
        }
    }

    // Report a Problem

    private void showReport() {
        sheet = new Dialog(this);
        sheet.requestWindowFeature(android.view.Window.FEATURE_NO_TITLE);
        sheet.setCanceledOnTouchOutside(false);
        sheet.setOnDismissListener(d -> { sheet = null; if (Report.open != null) Report.open.discard(); });
        shown = null;
        Report.open.changed = this::fillReport;
        fillReport();
        sheet.show();
        sheet.getWindow().setBackgroundDrawable(shape(page, dp(12), line));
        sheet.getWindow().setLayout(Math.min(dp(440), getResources().getDisplayMetrics().widthPixels - dp(24)), LayoutParams.WRAP_CONTENT);
    }

    private void fillReport() {
        Report r = Report.open;
        if (r == null || sheet == null) return;
        boolean working = r.phase == Report.Phase.COLLECTING || r.phase == Report.Phase.SENDING;
        sheet.setCancelable(!working);
        LinearLayout all = column();
        all.setPadding(dp(20), dp(20), dp(20), dp(20));
        TextView title = label(r.phase == Report.Phase.SENT ? "Report sent. Thank you!" : "Report a Problem", 15, text);
        title.setTypeface(Typeface.create(Typeface.DEFAULT, 600, false));
        all.addView(title);
        Button next = null;
        switch (r.phase) {
            case WRITING, COLLECTING -> {
                all.addView(gap(label("What happened, and what were you doing just before?", 14, text)));
                EditText note = new EditText(this);
                note.setText(r.note);
                note.setSelection(note.length());
                note.setTextSize(14);
                note.setTextColor(text);
                note.setGravity(Gravity.TOP | Gravity.START);
                note.setMinLines(4);
                note.setMaxLines(8);
                note.setBackground(shape(card, dp(5), line));
                note.setPadding(dp(8), dp(6), dp(8), dp(6));
                note.setEnabled(!working);
                all.addView(gap(note));
                all.addView(gap(label("The report has the messages of Android, how busy the graphics were, and this Mac's model. Email addresses, network and account names, "
                        + "addresses, places and serial numbers are taken out. You can read it before you send it.", 12, second)));
                Button go = button("Continue", true, v -> r.collect(getApplicationContext()));
                go.setEnabled(!working && !r.note.isBlank());
                note.addTextChangedListener(new TextWatcher() {
                    @Override public void beforeTextChanged(CharSequence s, int a, int b, int c) {}
                    @Override public void onTextChanged(CharSequence s, int a, int b, int c) {}
                    @Override public void afterTextChanged(Editable s) { r.note = s.toString(); go.setEnabled(!r.note.isBlank()); }
                });
                next = go;
                if (!working) note.requestFocus();
            }
            case READY, SENDING -> {
                all.addView(gap(label("The report is ready (" + Formatter.formatShortFileSize(this, r.bytes) + ").", 14, text)));
                all.addView(gap(label("Only the developer of Inquiline Native can read it. It is deleted after 30 days.", 12, second)));
                next = button("Send", true, v -> r.send(getApplicationContext(), version));
                next.setEnabled(!working);
            }
            case SENT -> {
                TextView code = label(r.code, 20, text);
                code.setTypeface(Typeface.MONOSPACE);
                code.setTextIsSelectable(true);
                all.addView(gap(row(code, button("Copy", false,
                        v -> getSystemService(ClipboardManager.class).setPrimaryClip(ClipData.newPlainText("Report", r.code))))));
                all.addView(gap(label("If you write about this problem on GitHub or Reddit, add this code. It lets the developer find your report.", 12, second)));
                next = button("Done", true, v -> sheet.dismiss());
            }
        }
        if (r.error != null) all.addView(gap(label(r.error, 14, second)));
        LinearLayout foot = new LinearLayout(this);
        foot.setGravity(Gravity.CENTER_VERTICAL);
        if (r.phase == Report.Phase.READY) foot.addView(button("Show Files", false, v -> files(r)));
        if (r.phase == Report.Phase.WRITING) foot.addView(button("or GitHub Issue…", false, v -> web(ISSUES)));
        foot.addView(new View(this), new LinearLayout.LayoutParams(0, 1, 1));
        if (working) foot.addView(new ProgressBar(this), new LinearLayout.LayoutParams(dp(20), dp(20)));
        if (r.phase != Report.Phase.SENT) {
            Button cancel = button("Cancel", false, v -> sheet.dismiss());
            cancel.setEnabled(!working);
            foot.addView(cancel, beside());
        }
        foot.addView(next, beside());
        all.addView(gap(foot));
        ScrollView s = new ScrollView(this);
        s.addView(all);
        sheet.setContentView(s);
    }

    private void files(Report r) {
        File[] all = r.files().listFiles();
        if (all == null) return;
        Arrays.sort(all);
        String[] names = new String[all.length];
        for (int i = 0; i < all.length; i++) names[i] = all[i].getName() + "  (" + Formatter.formatShortFileSize(this, all[i].length()) + ")";
        new AlertDialog.Builder(this).setTitle("Inquiline Report").setItems(names, (d, i) -> read(r, all[i]))
            .setPositiveButton("Done", null).show();
    }

    /** One file of the report. It can have half a million lines, so only those on screen are read. */
    private void read(Report r, File f) {
        new Thread(() -> {
            long[] at = new long[1024];
            int n = 1;
            try (InputStream in = new BufferedInputStream(new FileInputStream(f), 1 << 16)) {
                byte[] b = new byte[1 << 16];
                long pos = 0;
                for (int k; (k = in.read(b)) > 0; pos += k)
                    for (int i = 0; i < k; i++)
                        if (b[i] == '\n') {
                            if (n == at.length) at = Arrays.copyOf(at, n * 2);
                            at[n++] = pos + i + 1;
                        }
            } catch (IOException e) {
                return;
            }
            long[] lines = at;
            int count = n;
            runOnUiThread(() -> { if (!isDestroyed()) show(r, f, lines, count); });
        }, "read").start();
    }

    private void show(Report r, File f, long[] at, int count) {
        RandomAccessFile in;
        try { in = new RandomAccessFile(f, "r"); } catch (IOException e) { return; }
        ListView list = new ListView(this);
        list.setDivider(null);
        list.setFastScrollEnabled(true);
        list.setPadding(dp(16), dp(8), dp(16), 0);
        list.setAdapter(new BaseAdapter() {
            @Override public int getCount() { return count; }
            @Override public Object getItem(int i) { return i; }
            @Override public long getItemId(int i) { return i; }
            @Override public boolean isEnabled(int i) { return false; }
            @Override public boolean areAllItemsEnabled() { return false; }
            @Override public View getView(int i, View old, android.view.ViewGroup parent) {
                TextView t = old instanceof TextView o ? o : label("", 12, text);
                t.setTypeface(Typeface.MONOSPACE);
                try {
                    long end = i + 1 < count ? at[i + 1] - 1 : in.length();
                    byte[] b = new byte[(int) Math.min(16384, Math.max(0, end - at[i]))];
                    in.seek(at[i]);
                    in.readFully(b);
                    t.setText(new String(b, StandardCharsets.UTF_8));
                } catch (IOException e) {
                    t.setText("");
                }
                return t;
            }
        });
        Dialog d = new AlertDialog.Builder(this).setTitle(f.getName()).setView(list)
            .setPositiveButton("Done", (x, w) -> files(r)).create();
        d.setOnDismissListener(x -> { try { in.close(); } catch (IOException e) { /* only read */ } });
        d.show();
    }

    // The look of the Mac's window

    private int dp(float v) { return Math.round(v * getResources().getDisplayMetrics().density); }

    private LinearLayout column() {
        LinearLayout l = new LinearLayout(this);
        l.setOrientation(LinearLayout.VERTICAL);
        return l;
    }

    private GradientDrawable shape(int fill, float round, int edge) {
        GradientDrawable d = new GradientDrawable();
        d.setColor(fill);
        d.setCornerRadius(round);
        d.setStroke(Math.max(1, dp(0.5f)), edge);
        return d;
    }

    private View card(View... rows) {
        LinearLayout c = column();
        c.setBackground(shape(card, dp(10), line));
        for (int i = 0; i < rows.length; i++) {
            if (i > 0) {
                View v = new View(this);
                v.setBackgroundColor(line);
                LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(LayoutParams.MATCH_PARENT, Math.max(1, dp(0.5f)));
                p.setMargins(dp(12), 0, dp(12), 0);
                c.addView(v, p);
            }
            if (rows.length > 1) rows[i].setPadding(dp(12), dp(6), dp(10), dp(6));
            c.addView(rows[i]);
        }
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT);
        p.setMargins(0, dp(8), 0, dp(8));
        c.setLayoutParams(p);
        return c;
    }

    private LinearLayout row(View left, View right) {
        LinearLayout r = new LinearLayout(this);
        r.setGravity(Gravity.CENTER_VERTICAL);
        r.setMinimumHeight(dp(44));
        r.addView(left, new LinearLayout.LayoutParams(0, LayoutParams.WRAP_CONTENT, 1));
        if (right != null) r.addView(right);
        return r;
    }

    private TextView label(String s, float size, int color) {
        TextView t = new TextView(this);
        t.setText(s);
        t.setTextSize(size);
        t.setTextColor(color);
        return t;
    }

    private Button button(String s, boolean main, View.OnClickListener go) {
        Button b = new Button(this, null, 0, 0);
        b.setText(s);
        b.setTextSize(13);
        b.setGravity(Gravity.CENTER);
        b.setSingleLine();
        int color = main ? 0xffffffff : text;
        b.setTextColor(new ColorStateList(new int[][] {{-android.R.attr.state_enabled}, {}}, new int[] {color & 0x66ffffff, color}));
        GradientDrawable d = shape(main ? accent : plain, dp(7), main ? accent : line);
        b.setBackground(new RippleDrawable(ColorStateList.valueOf(0x33888888), d, d));
        b.setPadding(dp(14), dp(7), dp(14), dp(7));
        b.setClickable(true);
        b.setFocusable(true);
        b.setOnClickListener(go);
        return b;
    }

    private View gap(View v) {
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT);
        p.topMargin = dp(12);
        v.setLayoutParams(p);
        return v;
    }

    private LinearLayout.LayoutParams beside() {
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT);
        p.leftMargin = dp(8);
        return p;
    }
}
