#!/usr/bin/env python3
"""gb/power_profile.py: one power_profile overlay per Apple chip, from Aurora's device trees.

Android shares a battery's use among the apps by multiplying how long each app kept a core at each
speed with what a core draws at that speed (power_profile.xml, cpu.scaling_step_power.policyN, mA).
The vendor image carries the values of Google's own laptop. Aurora's device trees have them for
every Apple core and speed (opp-microwatt, what the kernel's own scheduler uses), so this writes
two profiles per chip from those: for a Mac that starts on a small core, and (-fast) on a big one.

Usage: power_profile.py <dtb directory> <output directory>
"""
import re, subprocess, sys
from pathlib import Path

# Android counts in mAh at the battery's own voltage: three cells in series in a MacBook, a single one in MacBook Neo.
VOLTS = {'t8140': 3.85}
THREE_CELLS = 11.5
# Not in the device tree. Round estimates for a MacBook, in mA at that voltage.
REST = [('screen.on.display0', 110), ('screen.full.display0', 270), ('ambient.on.display0', 0),
        ('cpu.idle', 4),
        ('wifi.controller.idle', 1), ('wifi.controller.rx', 45), ('wifi.controller.tx', 95),
        ('wifi.controller.voltage', 0),
        ('bluetooth.controller.idle', 0.1), ('bluetooth.controller.rx', 4.5),
        ('bluetooth.controller.tx', 4.5), ('bluetooth.controller.voltage', 0)]
CAPACITY = 5000  # only until the battery has told its own


def tree(dtb):
    """The device tree as nested dicts; properties are raw strings of dtc's output."""
    text = subprocess.run(['dtc', '-q', '-I', 'dtb', '-O', 'dts', str(dtb)], check=True,
                          capture_output=True, text=True).stdout
    root = {}; stack = [root]
    for line in text.splitlines():
        line = line.strip()
        if line.endswith('{'):
            node = {}; stack[-1][line[:-1].strip()] = node; stack.append(node)
        elif line == '};':
            stack.pop()
        elif line.endswith(';') and len(stack) > 1:
            k, _, v = line[:-1].partition(' = '); stack[-1][k] = v
    return root['/']


def cells(v):
    return [int(x, 0) for x in re.findall(r'0x[0-9a-fA-F]+|\b\d+\b', v)]


def nodes(n):
    for v in n.values():
        if isinstance(v, dict):
            yield v
            yield from nodes(v)


REFERENCE = 't8142-j813.dtb'  # the newest chip whose every speed has a value


def clusters(dtb):
    """[(first core, relative speed, [(Hz, microwatt or None, boost)])] of each group of cores that changes speed together."""
    t = tree(dtb)
    by_phandle = {cells(n['phandle'])[0]: n for n in nodes(t) if 'phandle' in n}
    cpus = [v for k, v in t['cpus'].items() if k.startswith('cpu@')]
    out, seen = [], set()
    for i, c in enumerate(cpus):
        domain = tuple(cells(c['performance-domains']))
        if domain in seen:
            continue
        seen.add(domain)
        steps = []
        for o in by_phandle[cells(c['operating-points-v2'])[0]].values():
            if isinstance(o, dict) and 'opp-hz' in o:
                hi, lo = cells(o['opp-hz'])
                steps.append((hi << 32 | lo, cells(o['opp-microwatt'])[0] if 'opp-microwatt' in o else None, 'turbo-mode' in o))
        # Android lists the normal speeds first, then the boost ones, both upwards.
        steps.sort(key=lambda s: (s[2], s[0]))
        out.append((i, cells(c['capacity-dmips-mhz'])[0] / 1024, steps))
    return out


def estimate(hz, speed, ref):
    """What a core without a value draws: the reference chip's core at that speed. Its big core also stands for a middle one
    (M5 Pro and Max), which does less work at the same speed and is taken to draw less in proportion."""
    small, big = ref[0][2], ref[-1][2]
    curve, scale = (small, 1) if speed < 0.9 and hz <= small[-1][0] * 1.05 and hz not in MIDDLE else (big, speed)
    for (h0, w0, _), (h1, w1, _) in zip(curve, curve[1:]):
        if hz <= h1:
            break
    return max(round((w0 + (w1 - w0) * (hz - h0) / (h1 - h0)) * scale), 1000)


MIDDLE = set()


def policies(dtb, ref):
    found = clusters(dtb); known = True
    for n, (first, speed, steps) in enumerate(found):
        if any(uw is None for _, uw, _ in steps):
            known = False
            MIDDLE.clear()
            if speed < 0.9 and steps[-1][0] > ref[0][2][-1][0] * 1.05:
                MIDDLE.update(hz for hz, _, _ in steps)
            steps[:] = [(hz, estimate(hz, speed, ref), b) for hz, _, b in steps]
    return known, [f[0] for f in found], numbered(found), numbered(started_fast(found))


def started_fast(found):
    """Linux calls the core it starts on 0 and keeps the others in order. M4 and later start on a big core: that core's
    group comes first, and the groups before it move up by one."""
    boot = next(n for n, (_, speed, _) in enumerate(found) if speed == max(f[1] for f in found))
    if boot == 0:
        return found
    return [(0, 0, found[boot][2])] + [(first + (n < boot), 0, steps) for n, (first, _, steps) in enumerate(found) if n != boot]


def numbered(groups):
    """{policy number: speeds}. Linux numbers a policy by its first core. Apple also sells chips with some cores switched
    off, and then the groups after them start earlier: every number up to a group's own start means that group."""
    out = {}
    for (prev, _, _), (first, _, steps) in zip([(-1, 0, 0)] + groups, groups):
        for i in range(prev + 1, first + 1):
            out[i] = steps
    return out


def xml(pol, soc):
    volts = VOLTS.get(soc, THREE_CELLS); more = THREE_CELLS / volts
    o = ['<?xml version="1.0" encoding="utf-8"?>', '<device name="Android">',
         f'    <item name="battery.capacity">{CAPACITY}</item>']
    o += [f'    <item name="{k}">{round(volts * 1000) if k.endswith("voltage") else round(v * more, 2)}</item>' for k, v in REST]
    for p, steps in pol.items():
        o.append(f'    <array name="cpu.scaling_step_power.policy{p}">')
        o += [f'        <value>{uw / 1000 / volts:.1f}</value>' for _, uw, _ in steps]
        o.append('    </array>')
    return '\n'.join(o + ['</device>', ''])


def main(dtbs, out):
    out = Path(out); ref = clusters(Path(dtbs) / REFERENCE); done = {}
    # Apple silicon Macs only: the same tree also has iPads and Intel Macs' T2 chips.
    for dtb in sorted(Path(dtbs).glob('t*-j*.dtb')):
        soc = dtb.name.split('-')[0]
        if not (soc.startswith('t60') or soc in ('t8103', 't8112', 't8122', 't8132', 't8140', 't8142', 't8152')):
            continue
        try:
            known, starts, pol, fast = policies(dtb, ref)
        except KeyError as e:
            print(f'{dtb.name}: no {e}'); continue
        for s in pol.values():
            w = [uw for _, uw, _ in s]
            assert all(b > a * 0.9 for a, b in zip(w, w[1:])), (dtb.name, 'power falls while speed rises', w)
            assert 1000 <= min(w) and max(w) < 12e6, (dtb.name, w)
        x = (xml(pol, soc), xml(fast, soc))
        # One file per chip. A MacBook Pro may have a few more speeds than the Air with the same chip: the longest list has all.
        size = sum(len(pol[f]) for f in starts)
        if soc in done and known and done[soc][0] and size == done[soc][4]:
            assert done[soc][2] == x, (dtb.name, 'differs from', done[soc][3])
        if soc not in done or (size, known) > (done[soc][4], done[soc][0]):
            done[soc] = (known, starts, x, dtb.name, size)
    for soc, (known, starts, x, name, _) in done.items():
        for d, text in zip((out / soc, out / f'{soc}-fast'), x):
            d.mkdir(parents=True, exist_ok=True); (d / 'power_profile.xml').write_text(text)
        print(soc, starts, 'Aurora' if known else 'estimated', name)


if __name__ == '__main__':
    main(*sys.argv[1:])
