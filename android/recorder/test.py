"""The recorder against a made-up logd: ring, restart, sudden end, incompressible text."""
import faulthandler, fcntl, os, random, shutil, signal, socket, struct, subprocess, sys, tempfile, time
import importlib.util
sp = importlib.util.spec_from_file_location("r", "read.py"); R = importlib.util.module_from_spec(sp); sp.loader.exec_module(R)
def msg(c, i, text, pri=4):
    body = bytes([pri]) + b"Tag\0" + text + b"\0"
    c.send(struct.pack("<HHiIIIII", len(body), 28, 100, 101, 1798430000 + i // 1000, i % 1000 * 1000000, 0, 1000) + body)
part_of = sys.argv[2] if len(sys.argv) > 2 else ""
if part_of != "books":
    d = tempfile.mkdtemp(); part, sock, km = f"{d}/part", f"{d}/logdr", f"{d}/kmsg"
    open(part, "wb").truncate(10 << 20)                      # 8 segments
    os.mkfifo(km); kfd = os.open(km, os.O_RDWR)
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET); srv.bind(sock); srv.listen(1)
    def start():
        p = subprocess.Popen([sys.argv[1], part, sock, km]); c, _ = srv.accept(); return p, c, c.recv(200)
    load = lambda: R.segments(open(part, "rb").read())
    p, c, q = start(); assert q.startswith(b"stream lids=0,3,4"), q
    msg(c, 1, b"hello"); os.write(kfd, b"6,1,5000000,-;kernel says hi\n"); time.sleep(1.4)
    t = (load() or load())[-1][2]; assert b"I Tag: hello\n" in t and b"K 6: kernel says hi\n" in t, t; print("tek satir 1 sn icinde diskte TAMAM")
    random.seed(1)
    for i in range(2, 60000): msg(c, i, b"line %d value %d of a usual message" % (i, random.random() * 1e9))
    time.sleep(1.5); p.kill(); p.wait(); s = load()
    nums = [int(l.split(b"line ")[1].split()[0]) for x in s for l in x[2].splitlines() if b"line " in l]
    assert nums == list(range(nums[0], 60000)), (nums[:3], nums[-1]); print("60000 satir, kill -9: bosluksuz son", len(nums), "satir TAMAM")
    c.close(); p, c, _ = start(); seq = s[-1][0]
    for i in range(700): msg(c, i, bytes(random.randrange(33, 126) for _ in range(4000)))
    os.write(kfd, b"6,2,6000000,-;last\n"); time.sleep(1.5); p.send_signal(signal.SIGKILL); p.wait(); s = load()
    print("  parcalar", [x[0] for x in s], "onceki son", seq, "son satir var:", [b": last\n" in x[2] for x in s])
    assert any(b": last\n" in x[2] for x in s[-2:]) and s[-1][0] > seq + 5 and len(s) == 8 and [x[0] for x in s] == list(range(s[0][0], s[0][0] + 8)); print("yeniden baslama, sikismayan metin, halka TAMAM")
    open(part, "r+b").write(b"") ; f = open(part, "r+b"); f.seek((8 << 20) + 3 * R.SEG + 9000); f.write(b"xx"); f.close(); assert len(load()) == 7; print("bozuk parca atlandi TAMAM")
    c.close(); p.kill(); p.wait()
    import shutil; shutil.rmtree(d)
if part_of != "ring":
    # Books: 32 MiB. The trackpad says very much, nothing of the others is lost; a second start goes on behind the first.
    d = tempfile.mkdtemp(); part, sock, km, g = f"{d}/part", f"{d}/logdr", f"{d}/kmsg", f"{d}/agx"
    open(part, "wb").truncate(32 << 20); os.mkfifo(km); kfd = os.open(km, os.O_RDWR); srv = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET); srv.bind(sock); srv.listen(1)
    fcntl.fcntl(kfd, fcntl.F_SETFL, os.O_RDWR | os.O_DIRECT)      # one message for each read, as /dev/kmsg gives them
    sw = ["/sys/module/hid_magicmouse/parameters/log_contacts", "/sys/power/pm_debug_messages", "/sys/power/pm_print_times", "/proc/dynamic_debug/control"]
    for f in sw: os.makedirs(os.path.dirname(d + "/r" + f), exist_ok=True); open(d + "/r" + f, "w").close()
    open(g, "w").write("util_device_percent 80\nachieved_frequency_hz 1398000000\nrequested_frequency_hz 1340000000\npower_mw unsupported\n")
    def start():
        p = subprocess.Popen([sys.argv[1], part, sock, km, g, d + "/r"]); c, _ = srv.accept(); c.recv(200); return p, c
    def k(level, i, text): os.write(kfd, f"{level},{i},{i * 1000},-;{text}\n SUBSYSTEM=x\n".encode())
    book = lambda n: b"".join(x[2] for x in R.segments(open(part, "rb").read(), n))
    p, c = start(); assert [open(d + "/r" + f).read() for f in sw[:3]] == ["1"] * 3 and "hci_bcm4377" in open(d + "/r" + sw[3]).read()
    msg(c, 1, b"early android"); k(6, 1, "early kernel"); k(7, 2, "hci_bcm4377 0000:01: write 1 to doorbell"); k(7, 3, "snd-soc-macaudio sound: x"); k(6, 4, "snd-soc-macaudio sound: normal")
    k(6, 5, "apple-dart 1: PM: calling a @ 1, parent: b"); k(6, 6, "PM: suspend entry (s2idle)"); k(7, 7, "PM: Wakeup pending"); k(7, 8, "apple-dcp 2: DPTXPort: APCALL 7"); k(7, 9, "other driver")
    rnd = random.Random(2)
    for i in range(60000): k(6, i, f"magicmouse 1: contacts: 1 used 1 [{i} s4 t{rnd.getrandbits(40)} p{rnd.getrandbits(40)}]")
    time.sleep(1.5); a = book("")
    for w in (b"early android", b"K 6: early kernel", b"sound: normal", b"suspend entry", b"other driver"): assert w in a, w
    for w in (b"contacts", b"doorbell", b"sound: x", b"calling", b"APCALL", b"Wakeup"): assert w not in a, w
    t = [int(l.split(b"[")[1].split()[0]) for l in book("Trackpad").splitlines()]; assert t == list(range(t[0], 60000)) and 0 < t[0], (t[0], t[-1])
    assert b"doorbell" in book("Bluetooth") and b"sound: x" in book("Sound") and book("Sleep").count(b"\n") == 2 and b"APCALL" in book("External display") and b"load 80%, 1398 MHz, wanted 1340 MHz\n" in book("Graphics")
    p.kill(); p.wait(); c.close(); p, c = start(); k(7, 10, "hci_bcm4377 0000:01: second"); time.sleep(1.4); assert b"doorbell" in book("Bluetooth") and b"second" in book("Bluetooth") and b"early android" in book("")
    # INQ_QUIET: no switch is touched, everything goes to the ring, the books stay as they were.
    p.kill(); p.wait(); c.close(); [open(d + "/r" + f, "w").close() for f in sw]; old = book("Bluetooth"); os.environ["INQ_QUIET"] = "1"; p, c = start(); del os.environ["INQ_QUIET"]
    k(7, 11, "hci_bcm4377 0000:01: quiet"); msg(c, 9, b"quiet android"); time.sleep(1.4)
    assert not any(open(d + "/r" + f).read() for f in sw) and book("Bluetooth") == old and b"0000:01: quiet" in book("") and b"quiet android" in book(""); print("INQ_QUIET: hicbir ayrinti acilmadi TAMAM")
    p.kill(); p.wait(); c.close(); shutil.rmtree(d); print("defterler: ayri, dolunca yalniz kendini siler (son", len(t), "trackpad satiri), yeniden baslayinca surer TAMAM")
