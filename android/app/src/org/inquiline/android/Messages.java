// SPDX-License-Identifier: MIT
package org.inquiline.android;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.io.RandomAccessFile;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collection;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.TreeSet;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.zip.CRC32;
import java.util.zip.DataFormatException;
import java.util.zip.Inflater;
import org.tukaani.xz.LZMA2Options;
import org.tukaani.xz.XZOutputStream;

/**
 * What the Mac app's report.py does, in Android: reads "recovery_a", takes personal details out and packs the files.
 * The rules are the same as there, change both together (test.sh compares their output).
 */
final class Messages {
    static final int FIRST = 8 << 20, SEG = 256 << 10, HEAD = 4096;   // the same in inq-recorder.c
    static final int KEEP = 64 << 20;                                 // newest text of Android that goes into a report
    static final int LARGEST = 10_000_000;                            // what our server takes
    static final String ANDROID = "2 Android.txt";

    // Android's own regular expressions know all letters without being asked, Java's elsewhere do not.
    private static final int ALL = "Dalvik".equals(System.getProperty("java.vm.name")) ? 0
            : Pattern.UNICODE_CHARACTER_CLASS | Pattern.UNICODE_CASE;
    private static final int ANY = ALL | Pattern.CASE_INSENSITIVE;

    private record Rule(Pattern find, String put) {}

    private static Rule rule(String find, int flags, String put) { return new Rule(Pattern.compile(find, flags), put); }

    private static final Rule[] HIDE = {
        rule("\\b(https?://)(?:[^\\s/@]*@)?([^\\s/?#\"'<>)\\]},;]+)[^\\s\"'<>)\\]},;]*", ALL, "$1$2/…"),
        rule("[\\w.+-]+@(?=[\\w-]+\\.[A-Za-z])[\\w.-]+", ALL, "<email>"),
        rule("\\b[0-9A-Fa-f]{2}(?:[:-][0-9A-Fa-f]{2}){5}\\b", ALL, "<mac>"),
        rule("\\b(?!127\\.0\\.0\\.1\\b|0\\.0\\.0\\.0\\b)(?:(?:25[0-5]|2[0-4]\\d|1?\\d?\\d)\\.){3}(?:25[0-5]|2[0-4]\\d|1?\\d?\\d)\\b", ALL, "<ip>"),
        rule("(?<![\\w:])(?:[23][0-9a-f]{3}|f[cd][0-9a-f]{2}|fe80)(?::[0-9a-f]{0,4}){2,7}(?![\\w:])", ANY, "<ip>"),
        rule("(\\bssid\\w*\\s*[=:]\\s*)(\"[^\"]*\"|[^\\s,;}\\]]+)", ANY, "$1<network>"),
        rule("(\\bAccount\\s*\\{\\s*name=)[^,}]*", ALL, "$1<account>"),
        rule("((?:/storage/emulated/\\d+|/sdcard|/data/media/\\d+)/)[^\\s\"')\\]},;:]+", ALL, "$1<file>"),
        rule("(\\b(?:lat|lon|lng|latitude|longitude)\\w*\\s*[=:]\\s*)-?\\d+\\.\\d+", ANY, "$1<place>"),
        rule("(\\bLocation\\[\\S+ )-?\\d+[.,]\\d+,-?\\d+[.,]\\d+", ALL, "$1<place>"),
        rule("(\\b(?:serialno|serial(?:[ _-]?number)?|imei|android_?id|gaid|adid)\\s*[=:]\\s*)[^\\s,;}\\]]+", ANY, "$1<serial>"),
        rule("(\\b\\w*(?:password|passwd|passphrase|psk|secret|token|cookie|authorization)\\w*\\s*[=:]\\s*)(?:(?:bearer|basic)\\s+)?(\"[^\"]*\"|[^\\s,;}\\]]+)", ANY, "$1<hidden>"),
        rule("\\b(?=[A-Za-z0-9_-]*[g-zG-Z_-])(?=[A-Za-z0-9_-]*\\d)(?=[A-Za-z0-9_-]*[A-Z])[A-Za-z0-9_-]{40,}={0,2}", ALL, "<token>"),
        rule("/Users/(?!Shared\\b)[^/\\s\"']+", ALL, "/Users/<name>"),
    };
    private static final Pattern SSID = Pattern.compile("\\bssid\\w*\\s*[=:]\\s*\"([^\"\\n]{3,32})\"|"
            + "\"([^\"\\n]{3,32})\"[-_]?(?:WPA|SAE|OWE|WEP|NONE|FT_|SUITE_B)", ANY);

    /** The names of Wi-Fi networks in it: once one is known, it goes wherever it stands. */
    static void networks(String text, Set<String> to) {
        for (Matcher m = SSID.matcher(text); m.find();) to.add(m.group(1) != null ? m.group(1) : m.group(2));
    }

    static List<String> longestFirst(Collection<String> words) {
        List<String> out = new ArrayList<>();
        for (String w : new TreeSet<>(words)) if (w.codePointCount(0, w.length()) >= 4) out.add(w);
        out.sort((a, b) -> b.length() - a.length());
        return out;
    }

    /** text without addresses, names of networks and accounts, places, files and keys. */
    static String clean(String text, List<String> words) {
        for (String w : words) text = text.replace(w, "<name>");
        for (Rule r : HIDE) text = r.find.matcher(text).replaceAll(r.put);
        return text;
    }

    /** The kernel's first messages, the last start first. */
    static List<String> starts(byte[] b) {
        boolean ring = starts(b, FIRST, "INQSEG01");
        int size = ring ? 4 << 20 : 16 << 20;
        Pattern head = Pattern.compile("INQLOG02 (\\d+)\n"), line = Pattern.compile("(\\d+),\\d+,(\\d+),[^;\n]*;([^\n]*)");
        List<Object[]> found = new ArrayList<>();
        for (int at = 0; at <= size; at += size) {
            if (at + 32 > b.length) break;
            Matcher m = head.matcher(new String(b, at, 32, StandardCharsets.ISO_8859_1));
            if (!m.lookingAt()) continue;
            int from = at + m.end(), to = from, end = Math.min(at + size, b.length);
            while (to < end && b[to] != 0) to++;
            StringBuilder out = new StringBuilder();
            for (String l : new String(b, from, to - from, StandardCharsets.UTF_8).split("\n", -1)) {
                Matcher p = line.matcher(l);
                if (p.lookingAt())
                    l = String.format(Locale.US, "[%12.6f] <%d> %s", Long.parseLong(p.group(2)) / 1e6,
                            Long.parseLong(p.group(1)) & 7, p.group(3));
                out.append(l).append('\n');
            }
            out.setLength(out.length() - 1);
            found.add(new Object[] {Long.parseLong(m.group(1)), out.toString()});
        }
        found.sort((x, y) -> Long.compare((Long) y[0], (Long) x[0]));
        List<String> out = new ArrayList<>();
        for (Object[] f : found) out.add((String) f[1]);
        return out;
    }

    private static boolean starts(byte[] b, int at, String with) {
        return b.length >= at + 8 && new String(b, at, 8, StandardCharsets.ISO_8859_1).equals(with);
    }

    /** The recorder's books of one kind of hardware each, by name. */
    static Set<String> books(byte[] b) {
        Set<String> out = new TreeSet<>();
        for (int o = FIRST; o + SEG <= b.length; o += SEG) if (starts(b, o, "INQDET01")) out.add(book(b, o));
        out.removeIf(n -> !n.matches("[A-Za-z ]+"));
        return out;
    }

    private static String book(byte[] b, int o) {
        String n = new String(b, o + 32, 24, StandardCharsets.ISO_8859_1);
        return n.substring(0, (n + "\0").indexOf(0));
    }

    /** What inq-recorder kept, oldest first, the newest KEEP bytes of it. A damaged segment is left out. book: "" is Android itself. */
    static List<byte[]> recorded(byte[] b, String book) {
        record Seg(long seq, long run, int at, int n) {}
        List<Seg> segs = new ArrayList<>();
        for (int o = FIRST; o + SEG <= b.length; o += SEG) {
            if (!(book.isEmpty() ? starts(b, o, "INQSEG01") : starts(b, o, "INQDET01") && book(b, o).equals(book))) continue;
            ByteBuffer h = ByteBuffer.wrap(b, o + 8, 24).order(ByteOrder.LITTLE_ENDIAN);
            long seq = h.getLong(), run = h.getLong(), n = h.getInt() & 0xffffffffL, crc = h.getInt() & 0xffffffffL;
            if (n > SEG - HEAD) continue;
            CRC32 c = new CRC32(); c.update(b, o + HEAD, (int) n);
            if (c.getValue() == crc) segs.add(new Seg(seq, run, o + HEAD, (int) n));
        }
        segs.sort((x, y) -> Long.compareUnsigned(y.seq, x.seq));
        List<byte[]> out = new ArrayList<>();
        long size = 0; Long last = null;
        byte[] part = new byte[1 << 20];
        for (Seg s : segs) {
            Inflater z = new Inflater();
            ByteArrayOutputStream text = new ByteArrayOutputStream(SEG * 8);
            try {
                z.setInput(b, s.at, s.n);
                for (int k; !z.finished() && (k = z.inflate(part)) > 0;) text.write(part, 0, k);
            } catch (DataFormatException e) {
                continue;
            } finally {
                z.end();
            }
            if (last != null && s.run != last)
                out.add("--- Android was started again after this ---\n".getBytes(StandardCharsets.US_ASCII));
            last = s.run; out.add(text.toByteArray()); size += text.size();
            if (size >= KEEP) break;
        }
        java.util.Collections.reverse(out);
        return out;
    }

    /** Fills the folder. b: recovery_a, words: this Mac's own secrets. */
    static void write(File folder, String note, String about, byte[] b, Collection<String> secrets) throws Exception {
        ExecutorService run = Executors.newFixedThreadPool(Math.max(2, Runtime.getRuntime().availableProcessors() - 2));
        try {
            List<byte[]> android = recorded(b, "");
            List<Future<Set<String>>> seen = new ArrayList<>();
            for (byte[] t : android)
                seen.add(run.submit(() -> {
                    Set<String> s = new TreeSet<>(); networks(new String(t, StandardCharsets.UTF_8), s); return s;
                }));
            Set<String> all = new TreeSet<>(secrets);
            for (Future<Set<String>> s : seen) all.addAll(s.get());
            List<String> words = longestFirst(all);
            put(folder, "0 What happened.txt", clean(note, words));
            put(folder, "1 This Mac.txt", clean(about, words));
            // The recorder never splits a message between two segments, so each can be cleaned alone.
            put(folder, ANDROID, android, words, run);
            for (String n : books(b)) put(folder, "5 Details, " + n + ".txt", recorded(b, n), words, run);
            int n = 0;
            for (String t : starts(b))
                put(folder, "3 Start of Android, " + (n++ == 0 ? "last" : "the one before") + ".txt", clean(t, words));
        } finally {
            run.shutdownNow();
        }
    }

    private static void put(File folder, String name, List<byte[]> parts, List<String> words, ExecutorService run) throws Exception {
        List<Future<byte[]>> clean = new ArrayList<>();
        for (int i = 0; i < parts.size(); i++) {
            byte[] t = parts.set(i, null);
            clean.add(run.submit(() -> clean(new String(t, StandardCharsets.UTF_8), words).getBytes(StandardCharsets.UTF_8)));
        }
        if (clean.isEmpty()) return;
        try (OutputStream o = new FileOutputStream(new File(folder, name))) {
            for (Future<byte[]> t : clean) o.write(t.get());
        }
    }

    private static void put(File folder, String name, String text) throws IOException {
        if (text.trim().isEmpty()) return;
        try (OutputStream o = new FileOutputStream(new File(folder, name))) { o.write(text.getBytes(StandardCharsets.UTF_8)); }
    }

    /** The folder as .tar.xz, small enough to send: the oldest of Android's messages go first. */
    static void pack(File folder, File target) throws IOException {
        File android = new File(folder, ANDROID);
        while (true) {
            tar(folder, target);
            long size = target.length();
            if (size <= LARGEST || !android.exists()) return;
            File cut = new File(target.getPath() + ".cut");
            try (RandomAccessFile in = new RandomAccessFile(android, "r"); OutputStream o = new FileOutputStream(cut)) {
                in.seek((long) (in.length() * (1 - 0.8 * LARGEST / size)));
                byte[] p = new byte[1 << 20];
                for (int k; (k = in.read(p)) > 0;) o.write(p, 0, k);
            }
            if (!cut.renameTo(android)) throw new IOException("the messages could not be shortened");
        }
    }

    private static void tar(File folder, File target) throws IOException {
        File[] files = folder.listFiles();
        if (files == null) throw new IOException("no files");
        Arrays.sort(files);
        try (OutputStream o = new XZOutputStream(new FileOutputStream(target), new LZMA2Options(2))) {
            byte[] p = new byte[1 << 20];
            for (File f : files) {
                long size = f.length();
                byte[] h = new byte[512];
                text(h, 0, "Inquiline Report/" + f.getName());
                text(h, 100, "0000644\0"); text(h, 108, "0000000\0"); text(h, 116, "0000000\0");
                text(h, 124, String.format(Locale.US, "%011o\0", size));
                text(h, 136, String.format(Locale.US, "%011o\0", System.currentTimeMillis() / 1000));
                text(h, 148, "        0"); text(h, 257, "ustar\00000");
                int sum = 0;
                for (byte x : h) sum += x & 255;
                text(h, 148, String.format(Locale.US, "%06o\0 ", sum));
                o.write(h);
                long left = size;
                try (InputStream in = new FileInputStream(f)) {
                    for (int k; left > 0 && (k = in.read(p, 0, (int) Math.min(left, p.length))) > 0; left -= k) o.write(p, 0, k);
                }
                if (left != 0) throw new IOException(f.getName() + " changed");
                o.write(new byte[(int) (-size & 511)]);
            }
            o.write(new byte[1024]);
        }
    }

    private static void text(byte[] h, int at, String s) {
        byte[] b = s.getBytes(StandardCharsets.UTF_8);
        System.arraycopy(b, 0, h, at, b.length);
    }

    /** Only for test.sh: recovery_a, an empty folder and the archive. */
    public static void main(String[] a) throws Exception {
        byte[] b;
        try (InputStream in = new FileInputStream(a[0])) { b = in.readAllBytes(); }
        write(new File(a[1]), "note", "about", b, new TreeSet<>());
        pack(new File(a[1]), new File(a[2]));
    }

    private Messages() {}
}
