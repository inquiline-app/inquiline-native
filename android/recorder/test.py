"""The recorder against a made-up logd: ring, restart, sudden end, incompressible text."""
import os, random, signal, socket, struct, subprocess, sys, tempfile, time
import importlib.util
sp = importlib.util.spec_from_file_location("r", "read.py"); R = importlib.util.module_from_spec(sp); sp.loader.exec_module(R)
d = tempfile.mkdtemp(); part, sock, km = f"{d}/part", f"{d}/logdr", f"{d}/kmsg"
open(part, "wb").truncate(10 << 20)                      # 8 segments
os.mkfifo(km); kfd = os.open(km, os.O_RDWR)
srv = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET); srv.bind(sock); srv.listen(1)
def start():
    p = subprocess.Popen([sys.argv[1], part, sock, km]); c, _ = srv.accept(); return p, c, c.recv(200)
def msg(c, i, text, pri=4):
    body = bytes([pri]) + b"Tag\0" + text + b"\0"
    c.send(struct.pack("<HHiIIIII", len(body), 28, 100, 101, 1798430000 + i // 1000, i % 1000 * 1000000, 0, 1000) + body)
load = lambda: R.segments(open(part, "rb").read())
p, c, q = start(); assert q.startswith(b"stream lids=0,3,4"), q
msg(c, 1, b"hello"); os.write(kfd, b"6,1,5000000,-;kernel says hi\n"); time.sleep(1.4)
t = load()[-1][2]; assert b"I Tag: hello\n" in t and b"K 6: kernel says hi\n" in t, t; print("tek satir 1 sn icinde diskte TAMAM")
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
import shutil; shutil.rmtree(d)
