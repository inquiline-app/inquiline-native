#!/bin/bash
# test.sh TEXT...: the app's cleaning must give exactly what the Mac app's report.py gives, here and, with DEVICE=ip:port, in Android itself.
# TEXT: recorded messages to try it on, made-up secrets are added. Nothing of it is kept.
set -e; cd "$(dirname "$0")"; W=$(mktemp -d); trap 'rm -rf $W' EXIT
J=${AOSP:?}/prebuilts/jdk/jdk21/linux-x86/bin; mkdir -p $W/p/inq $W/java $W/py
cp ${REPORT:-../../gb/src/recorder/yeni/report.py} $W/p/inq/report.py; touch $W/p/inq/{__init__,events,installed}.py
cat > $W/t.py <<'E'
import sys, struct, zlib, random
from pathlib import Path
sys.path.insert(0, sys.argv[1]); from inq import report as r
W = Path(sys.argv[2])
fake = """12-28 10:00:00.001 wifi: ssid="Ev Ağı 5G" bssid=aa:bb:cc:dd:ee:ff psk=hunter22 freq=5180
12-28 10:00:00.002 wifi: connecting to Ev Ağı 5G now, "Kahve_Dükkanı"-WPA_PSK
12-28 10:00:00.003 net: ali.veli+x@örnek.com.tr and test@example.com 192.168.1.44 10.0.0.300 127.0.0.1 fe80::1c2b:3aff:fe4d:5e6f 2a02:e0:1::5 12:30:45
12-28 10:00:00.004 web: https://user:pw@site.example/path?q=1&t=secret), http://a.b/c "x" Authorization: Bearer abc.def token = "two words" SESSIONTOKEN:xyz
12-28 10:00:00.005 loc: Location[gps 41.012345,28.976543 hAcc=5] latitude=41.01 lon: -28.9 Lat = 1.5
12-28 10:00:00.006 file: /storage/emulated/10/Pictures/özel foto.jpg /sdcard/a.txt /data/media/0/x/y.mp4 /Users/ayşe/Desktop /Users/Shared/x
12-28 10:00:00.007 id: Account {name=ali@veli, type=com.google} serialno=C02XX imei: 356938035643809 android_id=9774d56d682e549c Serial Number: ABC123
12-28 10:00:00.008 key: AIzaSyD-9tSrke72PouQMnMX-a7eZSW0jkFMBWYx9_ ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789abcdefghijk 0123456789abcdef0123456789abcdef0123456789abcdef
12-28 10:00:00.009 two: psk=
  next line, name="open {
""".encode()
text = b"".join(Path(p).read_bytes() for p in sys.argv[3:])[-(20 << 20):]
lines = (text + fake * 3).split(b"\n")
b = bytearray(32 << 20); segs, cur, size = [], [], 0
for l in lines:                                    # whole messages in each segment, as inq-recorder does
    l = l[:8192] + b"\n"; cur.append(l); size += len(l)
    if size > 900_000: segs.append(b"".join(cur)); cur, size = [], 0
segs.append(b"".join(cur) + fake)
at = 40; seq = 7
for i, s in enumerate(segs[-90:]):
    c = zlib.compressobj(9); z = c.compress(s) + c.flush(zlib.Z_SYNC_FLUSH)
    if len(z) > r.SEG - r.HEAD: continue
    o = r.FIRST + (at % 96) * r.SEG; at += 1; seq += 1
    struct.pack_into("<8sQQII", b, o, b"INQSEG01", seq, 1000 if i < len(segs) // 2 else 2000, len(z), zlib.crc32(z)); b[o + r.HEAD:o + r.HEAD + len(z)] = z
b[r.FIRST + 3 * r.SEG:][:0]
struct.pack_into("<8sQQII", b, r.FIRST + 39 * r.SEG, b"INQSEG01", 999, 1, 100, 5)     # damaged: left out
for o, n in ((0, 41), (4 << 20, 42)):
    k = b"INQLOG02 %d\n" % n + b"6,1,123456,-;start %d of a@b.co\n SUBSYSTEM=x\n3,2,99999999,-,caller=T1;late; x\nodd line" % n
    b[o:o + len(k)] = k
for i, (n, s) in enumerate((("Trackpad", b"12-28 10:00:01.000 K 6: contacts: 1 at 192.168.1.44\n" * 900), ("External display", fake), ("Trackpad", b"12-28 10:00:02.000 K 6: contacts: 2\n"), ("../x", b"no\n"))):
    z = zlib.compress(s); o = r.FIRST + (92 + i) * r.SEG
    struct.pack_into("<8sQQII24s", b, o, b"INQDET01", 5000 + i, 2000, len(z), zlib.crc32(z), n.encode()); b[o + r.HEAD:o + r.HEAD + len(z)] = z
(W / "recovery_a").write_bytes(b)
b = bytes(b); a = r.recorded(b); words = r.networks(a)
assert r.books(b) == ["External display", "Trackpad"]
for n in r.books(b): (W / f"py/5 Details, {n}.txt").write_text(r.clean(r.recorded(b, book=n), words), encoding="utf-8", newline="")
(W / "py/2 Android.txt").write_text(r.clean(a, words), encoding="utf-8", newline="")
for n, t in enumerate(r.starts(b)):
    (W / f"py/3 Start of Android, {'last' if n == 0 else 'the one before'}.txt").write_text(r.clean(t, words), encoding="utf-8", newline="")
print(f"{len(a) >> 20} MB of text, {len(words)} network names")
E
python3 $W/t.py $W/p $W "$@"
same() {
  rm -f $W/$1/{0,1}\ *; for f in "$W"/py/*; do cmp "$f" "$W/$1/$(basename "$f")" || { diff <(tr -d '\0' < "$f") <(tr -d '\0' < "$W/$1/$(basename "$f")") | cut -c1-200 | head -${SHOW:-0}; exit 1; }; done; echo "$1: the same as report.py"
}
$J/java -Xmx512m -cp out/classes org.inquiline.android.Messages $W/recovery_a $W/java $W/java.tar.xz
mkdir $W/un; tar -xJf $W/java.tar.xz -C $W/un; diff -r "$W/un/Inquiline Report" $W/java && echo "archive: $(stat -c %s $W/java.tar.xz) bytes, opens with tar"
same java
for s in "Ev Ağı" hunter22 Kahve test@example 192.168.1.44 fe80::1 "user:pw" "abc.def" "two words" 41.012345 28.976543 özel ayşe C02XX 356938 9774d AIzaSy ABCDEFGHIJKLMNOPQRST; do
  grep -qF -- "$s" $W/java/* && { echo "LEFT IN: $s"; exit 1; }; done; echo "no made-up secret is left"
if [ "$DEVICE" ]; then
  A="$HOME/platform-tools/adb -s $DEVICE"; D=/data/local/tmp/inqt; $A shell mkdir -p $D/o; $A push $W/recovery_a out/InquilineNative.apk $D/ >/dev/null
  $A shell "cd $D && time CLASSPATH=$D/InquilineNative.apk app_process -Xmx512m / org.inquiline.android.Messages recovery_a o r.tar.xz; ls -l r.tar.xz"
  mkdir $W/android; $A pull $D/o/. $W/android/ >/dev/null; $A shell rm -r $D; same android
fi
