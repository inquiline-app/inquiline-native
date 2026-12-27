#!/usr/bin/env python3
"""Writes android.config: what Android needs on top of Aurora's distribution configuration, all Macs at once.
usage: config.py <aurora .config> <Google android-base.config> <0.2 .config> <Aurora asahi.config> > android.config
1. Google's own required list, except what that release removed or what Android does not need switched off.
2. Drivers Aurora ships as modules are built in when they are Apple hardware or 0.2 had them, the others left out: we ship no modules."""
import re, sys
def rd(f):
    d = {}
    for l in open(f):
        m = re.match(r'^(CONFIG_\w+)=(.*)$', l.strip()) or re.match(r'^# (CONFIG_\w+) is not set$', l.strip())
        if m: d[m[1]] = m[2] if m.lastindex == 2 else 'n'
    return d
aurora, google, carried, apple = map(rd, sys.argv[1:5])
out = {}
for k, v in aurora.items():
    if v == 'm':
        out[k] = 'y' if carried.get(k) == 'y' or k in apple or k.startswith(('CONFIG_HID_', 'CONFIG_JOYSTICK_', 'CONFIG_MMC')) else 'n'
SKIP = {"CONFIG_ANDROID_BINDERFS", 'CONFIG_ANDROID_BINDER_IPC', 'CONFIG_MODVERSIONS', 'CONFIG_STATIC_USERMODEHELPER'}
for k, v in google.items():
    if k not in SKIP and v == 'y' and aurora.get(k, 'n') != 'y': out[k] = v
for k in """ANDROID_BINDER_IPC_RUST CPUSETS_V1 PROC_PID_CPUSET MEMCG_V1 F2FS_FS F2FS_FS_SECURITY F2FS_FS_COMPRESSION
F2FS_FS_LZ4 F2FS_FS_ZSTD F2FS_FS_LZO LRU_GEN LRU_GEN_ENABLED ANON_VMA_NAME XFRM_OFFLOAD DMABUF_HEAPS DMABUF_HEAPS_SYSTEM DMABUF_HEAPS_CMA
BPF_JIT_ALWAYS_ON BT_AOSPEXT DM_DEFAULT_KEY DM_VERITY_VERIFY_ROOTHASH_SIG USB_CONFIGFS_F_FS USB_CONFIGFS_F_MIDI NETFILTER_XT_TARGET_IDLETIMER
IP_NF_IPTABLES_LEGACY IP6_NF_IPTABLES_LEGACY FUNCTION_GRAPH_RETVAL SYNTH_EVENTS HIST_TRIGGERS FTRACE_SYSCALLS
VHOST_VSOCK
TIGON3 TIGON3_HWMON AQTION""".split():      # last line, the wired network of the desktops (1 and 10 Gbit/s)
    out['CONFIG_' + k] = 'y'
for k, v in out.items(): print(f'{k}={v}' if v != 'n' else f'# {k} is not set')
