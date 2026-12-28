"""test.py HELPER: starts it the way Android's init does (service_utils.cpp) and asks everything but the restart."""
import os, re, socket, subprocess, sys, tempfile, time
name = re.search(r"^\s*socket (\S+) stream", open(sys.argv[2]).read(), re.M)[1] if len(sys.argv) > 2 else "inq-app"
with tempfile.TemporaryDirectory() as d:
    data = os.urandom(33 << 20); open(d + "/p", "wb").write(data); open(d + "/v", "w").write("1.3\n")
    l = socket.socket(socket.AF_UNIX); l.bind(d + "/s"); os.set_inheritable(l.fileno(), True)
    p = subprocess.Popen([sys.argv[1], d + "/p", d + "/v"], pass_fds=[l.fileno()], env={"ANDROID_SOCKET_" + re.sub(r"[^0-9A-Za-z]", "_", name): str(l.fileno())})
    def ask(q):
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(15); s.connect(d + "/s"); s.sendall(q); out = b""
            while b := s.recv(1 << 20): out += b
            return out
    try:
        for _ in range(100):                       # until it listens
            try: ask(b"\n"); break
            except ConnectionRefusedError: time.sleep(0.02)
        a = ask(b"about\n"); assert a.startswith(b"version=1.3\nmodel=") and a.endswith(b"\n\n") and a.count(b"\n") == 6, a
        r = ask(b"report\n"); assert r == a + data[:32 << 20], len(r)
        assert ask(b"else\n") == b""
        s = socket.socket(socket.AF_UNIX); s.connect(d + "/s"); s.sendall(b"report\n"); s.close()       # leaves in the middle
        assert ask(b"about\n") == a and p.poll() is None
        print("helper: answers, and stays")
    finally: p.kill()
