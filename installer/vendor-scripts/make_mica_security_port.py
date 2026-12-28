#!/usr/bin/env python3
"""Build Android's vendor partition for a Mac from the user's own Google download: the parts of
Google's image that belong to Qualcomm and Chromebook hardware go, the Mac's own come in.
Never edits the original image: existing files keep their content and metadata (EROFS incremental
import). Only the modified vendor mount omits its obsolete stock AVB hash. Other mounts retain the
original AVB; encryption and global SELinux enforcement remain unchanged.
Called by inqnative/assemble.py: INQ_VENDOR the stock vendor_a EROFS, INQ_OUT where vendor.erofs goes.
"""
from pathlib import Path
import io,os,struct,subprocess,tarfile
from erofs_metadata import metadata
import mica_audio_port,mica_graphics_port,mica_heat_port,mica_locksettings_port,mica_video_port
R=Path(__file__).resolve().parents[1]
raw=Path(os.environ['INQ_VENDOR']);O=Path(os.environ['INQ_OUT']);O.mkdir(parents=True)
D=Path(os.environ['INQ_TOOLS']);E=D/'debugfs'
GUEST=Path(os.environ['GOOGLEBOOK_GUEST_DIR'])  # our own parts and what the installer gathered from this Mac
payload=R/'artifacts/security-port-review/rust_nonsecure_payload.img'
def ext(path):
 p=subprocess.run([str(E),'-R','cat '+path,str(payload)],capture_output=True,check=True);assert p.stdout;return p.stdout
files={}
removed=[] # vendor paths deleted from the image (EROFS whiteouts)
def original(path):
 return subprocess.check_output([str(D/'dump.erofs'),'--path=/'+path,'--cat',str(raw)])
def add(n,b,label,mode=0o644):files[n]=(b,label,mode)
n='etc/init/hw/init.qti.kernel.rc';b=original(n)
old=b'on post-fs-data\n    # Late attach SOCCP and start ADSP and CDSP\n    wait_for_prop vendor.all.modules.ready 1\n    restart start-subsys'
assert b.count(old)==1
b=b.replace(old,b'# A Mac has no Qualcomm coprocessors.\non post-fs-data && property:ro.boot.vm.qti_subsystems=1\n    wait_for_prop vendor.all.modules.ready 1\n    restart start-subsys')
add(n,b,'vendor_configs_file')
add('bin/hw/android.hardware.security.keymint-service',ext('/bin/hw/android.hardware.security.keymint-service.nonsecure'),'hal_keymint_default_exec',0o755)
# Private crypto avoids replacing the original vendor library for other services.
add('lib64/vm_keymint/libcrypto.so',ext('/lib64/libcrypto.so'),'vendor_file')
add('etc/init/vm-software-keymint.rc',b'''# AOSP software KeyMint: not hardware-backed.
service vendor.keymint-default /vendor/bin/hw/android.hardware.security.keymint-service
    class early_hal
    user nobody
    setenv LD_LIBRARY_PATH /vendor/lib64/vm_keymint:/vendor/lib64
''','vendor_configs_file')
for n in ['keymint','secureclock','sharedsecret']:
 name=f'android.hardware.security.{n}-service.xml'
 add('etc/vintf/manifest/vm-'+name,ext('/etc/vintf/'+name),'vendor_configs_file')
mica_graphics_port.apply(add,original)
# Video: the service for Apple silicon's own decoder takes the place of Qualcomm's, which still
# starts and advertises hardware decoders that cannot work; apps pick those first.
mica_video_port.apply(add,original)
# The MacBook keyboard backlight is a PWM LED (kbd_backlight), not a child of the keyboard's
# input device, so Android's keyboard backlight control cannot find it on its own. Point the
# internal keyboard at it, by its name (the trackpad shares its 05ac:0356 ids); Android then drives it with the
# brightness keys, dims it when idle, and shows it in its settings like on any laptop.
m=metadata(raw,'/usr/idc/Elan_Touchpad.idc')
# Which of the two a Mac has depends on its bus; the file with the other name is never read.
for KBD in ('Apple MTP keyboard','Apple SPI Keyboard'):
 add('usr/idc/'+KBD.replace(' ','_')+'.idc',b'# '+KBD.encode()+b' (MacBook internal)\ndevice.additionalSysfsLedsNode = /sys/class/leds/white:kbd_backlight\n',m['xattrs']['security.selinux'].decode().split(':')[2],m['mode']&0o7777)
# The trackpad reports how hard a finger presses, in grams. Android's gesture library takes that number for the size
# of the contact and calls anything over 200 a palm, whose movement it ignores until the finger is lifted: a click
# held a little firmly (300-400 g) could not drag a window. Tell palms by the size of the contact instead, with
# libinput's limit for these trackpads (AttrPalmSizeThreshold 1600, in the driver's units, 98 per mm).
for TPAD in ('Apple MTP multi-touch','Apple SPI Trackpad'):
 add('usr/idc/'+TPAD.replace(' ','_')+'.idc',b'# '+TPAD.encode()+b' (MacBook internal)\ngestureProp.Palm_Pressure = 100000\ngestureProp.Palm_Width = 16.3\ngestureProp.Multiple_Palm_Width = 16.3\n',m['xattrs']['security.selinux'].decode().split(':')[2],m['mode']&0o7777)
# Android's input service runs as system; give it the LED's brightness file the way AOSP's
# ueventd.rc does for the LEDs of other keyboards.
if not os.environ['INQ_MOTION']:
 # This Mac's description lists no motion sensors: do not announce any.
 for s_ in ('accelerometer','gyroscope'):
  removed.append(f'etc/permissions/android.hardware.sensor.{s_}.xml')
 n='etc/permissions/features.xml';b=original(n);m=metadata(raw,'/'+n)
 l=b'  <feature name="android.hardware.sensor.gyroscope"/>\n';assert b.count(l)==1
 add(n,b.replace(l,b''),m['xattrs']['security.selinux'].decode().split(':')[2],m['mode']&0o7777)
n='etc/ueventd.rc';m=metadata(raw,'/'+n)
add(n,original(n)+b'\n# MacBook keyboard backlight (pwm-leds)\n/sys/class/leds/*kbd_backlight brightness 0664 system system\n\n# Cameras (V4L2)\n/dev/video* 0660 system camera\n',m['xattrs']['security.selinux'].decode().split(':')[2],m['mode']&0o7777)
# A Mac has no TPM. Left alone, init restarts this service (and dumps a
# tombstone) every 5 seconds. Disable it before it first starts. (A stop-on-restart
# trigger does not work for the TPM daemon: a vendor script cannot watch its init.svc property.)
add('etc/init/vm-absent-hardware.rc',b'''on early-init
    stop android.system.desktop.security.gscd

# gscutil.rc (system) waits up to 10 s for the ChromeOS security chip (/dev/tpm0) at
# post-fs, on every boot. A Mac has no such chip. Point the path at /dev/null for that
# step so init does not wait; gscutil then fails at once, as it did after the timeout.
on fs
    symlink /dev/null /dev/tpm0

on post-fs-data
    rm /dev/tpm0
''','vendor_configs_file')
# Apple silicon has none of the Qualcomm coprocessors (ADSP/CDSP/modem, QSEE/QTEE TrustZone,
# IPA) or the Chromebook fingerprint sensor this vendor image was built for. Their services
# either crash-loop or idle. Remove each one, its program and its HAL declaration, so init,
# servicemanager and apps never see them. Wi-Fi, Bluetooth, audio, camera and Trusty stay.
# The touchpad inhibitor (off while the lid is closed) knows only ChromeOS device names and would
# look for them once a second forever; a Mac sleeps when its lid closes.
# Secretkeeper stores virtual machines' secrets in the security chip's own system (Trusty). There is
# none here, and stopping the service is not enough: while it is declared, Android's VM manager asks
# for it, init starts it again and it aborts. Undeclared, the VM manager does without it.
for n in ['etc/init/hlosminkdaemon.rc','bin/hlosminkdaemon',
          'etc/init/android.hardware.security.secretkeeper.trusty.desktop.rc','bin/hw/android.hardware.security.secretkeeper.trusty','etc/vintf/manifest/android.hardware.security.secretkeeper.trusty.xml',
          'etc/init/touchpad-inhibitor-service.rc','bin/hw/touchpad-inhibitor',
          'etc/init/vendor.qti.tftp.rc','bin/tftp_server',
          'etc/init/init.qlm-service.rc','bin/qlm-service',
          'etc/init/init.qt-service.rc','bin/qt-service',
          'etc/init/init.time_daemon.rc','bin/time_daemon',
          'etc/init/ipacm-diag.rc','bin/ipacm-diag',
          'etc/init/qseecomd.rc','bin/qseecomd',
          'etc/init/vendor.qti.adsprpc-guestos-service.rc','bin/adsprpcd',
          'etc/init/vendor.qti.audio-adsprpc-service.rc','bin/audioadsprpcd',
          'etc/init/vendor.qti.cdsprpc-service.rc','bin/cdsprpcd',
          'etc/init/vendor.qti.hardware.dsp-service.rc','bin/dspservice','etc/vintf/manifest/vendor.qti.hardware.dsp-service.xml',
          'etc/init/vendor.qti.hardware.perf2-hal-service.rc','bin/hw/vendor.qti.hardware.perf2-hal-service','etc/vintf/manifest/vendor.qti.hardware.perf2.xml',
          'etc/init/vendor.qti.hardware.servicetrackeraidl-service.rc','bin/hw/vendor.qti.hardware.servicetrackeraidl-service','etc/vintf/manifest/vendor.qti.hardware.servicetrackeraidl-service.xml',
          'etc/init/vendor.sensors.sscrpcd.rc','bin/sscrpcd',
          'etc/init/vendor.qti.hardware.sensorscalibrate-service.rc','bin/hw/vendor.qti.hardware.sensorscalibrate-service','etc/vintf/manifest/vendor.qti.hardware.sensorscalibrate.xml',
          'bin/cnss-daemon','bin/ssgqmigd','bin/ssgqmigd64','bin/pd-mapper','bin/pm-service','bin/pm-proxy',
          'apex/com.android.hardware.fingerprint.crosfp.apex',
          'firmware/ap-ec-fw.zip','firmware/kiwi','firmware/wigig.ini',
          'firmware/gen70500_gmu.bin','firmware/gen70500_sqe.fw','firmware/gen70500_zap.mbn',
          # Chromebook firmware updater (EC/AP flash tools): must never run on a Mac.
          'etc/init/fwupd.rc','bin/fwupd-binder','bin/fwupd_blocking_update','bin/fwupdmgr',
          # Qualcomm: copy protection keys (QTEE), graphics memory counters (kgsl), modem storage,
          # Wi-Fi firmware log, IPC security, UFS storage checks.
          'etc/init/hdcp-provisioning-service.rc','bin/hdcp-provisioning-service',
          'etc/init/memtrack_qti.rc','bin/hw/vendor.qti.hardware.memtrack-service','etc/vintf/manifest/memtrack_qti.xml',
          'etc/init/vendor.qti.rmt_storage_qmaa.rc','bin/rmt_storage',
          'bin/cnss_diag','bin/irsc_util',
          'etc/init/hw/init.qti.ufs.rc','bin/init.qti.ufs.debug.sh',
          # Chromebook firmware: writes a boot counter into the firmware's own storage.
          'etc/init/desktop_kernel_max_rollforward_boot.rc',
          # Chromebook controller's sleep reports: one asks for the other once a second for ever, and
          # that one ends at once without the controller. Android does without (it only looks once).
          'etc/init/suspend_diagnostics.rc','bin/hw/suspend_diagnostics',
          'etc/init/suspend_notification_service.rc','bin/hw/suspend_notification_service','etc/vintf/manifest/com.android.desktop.power.suspend_notification_service.xml',
          # Qualcomm: diagnostics, coprocessor wake-ups, display tuning, amplifier calibration (Android
          # shows its button only where it is declared), memory power, Wi-Fi statistics, sensor hub.
          'etc/init/vendor.qti.diag.rc','bin/diag-router',
          'etc/init/vendor.qti.smp2p.rc','etc/init/vendor.qti.fastrpc.pd-default-config.rc',
          'etc/init/qdcmss.rc','bin/qdcmss','etc/init/qttestservice.rc','bin/qttestservice',
          'etc/init/init.qti.display_boot.rc','bin/init.qti.display_boot.sh',
          'etc/init/vendor.qti.hardware.display.color-service.rc','bin/hw/vendor.qti.hardware.display.color-service',
          'etc/init/vendor.qti.hardware.display.demura-service.rc','bin/hw/vendor.qti.hardware.display.demura-service','etc/vintf/manifest/vendor.qti.hardware.display.demura-service.xml',
          'etc/init/vendor.qcom.amp.calib.rc','bin/hw/vendor.qcom.amp.calib','etc/vintf/manifest/vendor.qcom.amp.calib.xml',
          'etc/init/vendor.qti.psiclient@1.0-service.rc','bin/hw/vendor.qti.psiclient@1.0-service',
          'etc/init/vendor.qti.hardware.wifi.wifilearner@1.0-service.rc','bin/wifilearner',
          'etc/init/dump_trigger.rc','bin/dump_trigger','etc/init/init.vendor.sensors.rc',
          # Declared, but nothing on a Mac answers: Qualcomm's sound graph, Bluetooth extras, memory refresh.
          'etc/vintf/manifest/Manifest_IAGM.xml','etc/vintf/manifest/Manifest_IPAL.xml','etc/vintf/manifest/Manifest_IListenSoundModel.xml',
          'etc/vintf/manifest/bt_lmp_event-saidl.xml','etc/vintf/manifest/bttpi-saidl.xml','etc/vintf/manifest/vendor.qti.hardware.bluetooth.btavsprovider.xml','etc/vintf/manifest/qasr_vintf.xml',
          # Google's own recovery system for the Chromebook: writes a partition a Mac does not have.
          'etc/init/ota_recovery_updater.rc','bin/ota_recovery_updater','etc/recovery/ota_recovery.img',
          # Tells apps this is a Qualcomm AI chip, so that they fetch models built for it.
          'etc/permissions/com.google.android.feature.aicore_qc_hamoa.xml']:
 # Google's Chromebook firmware and serial number tools (vpd, futility, ec, i2c, camera-tool) stay: they
 # start only when asked, and Android waits for ever for them where they are missing.
 removed.append(n)
# Started by Qualcomm's main init file: its test scripts, and the driver of a 60 GHz Wi-Fi card.
n='etc/init/hw/init.qcom.rc';b=original(n);m=metadata(raw,'/'+n)
for old in (b'import /vendor/etc/init/hw/init.qti.ufs.rc\n',b'    start qti-testscripts\n',b'    # Load WIGIG platform driver\n    exec u:r:vendor_modprobe:s0 -- /vendor/bin/modprobe -a -d /vendor/lib/modules msm_11ad_proxy\n'):
 assert b.count(old)==1,old
 b=b.replace(old,b'')
add(n,b,m['xattrs']['security.selinux'].decode().split(':')[2],m['mode']&0o7777)
# Google reads ahead 2 MB while starting and 512 KB after, but names its own disks (dm-0 to dm-2).
# Here /data and the system have other numbers and kept the kernel's 128 KB: same sizes, by mount.
disks=['/dev/sys/block/by-name/userdata']+['/sys/block/${dev.mnt.dev.%s}'%p for p in ('root','system_ext','product','vendor')]
add('etc/init/inquiline-read-ahead.rc',''.join('on %s\n'%t+''.join('    write %s/queue/read_ahead_kb %d\n'%(d,kb) for d in disks)+'\n'
 for t,kb in (('post-fs-data',2048),('property:sys.boot_completed=1',512))).encode(),'vendor_configs_file')
# These live in shared Qualcomm or system init files; keep them from ever starting.
add('etc/init/macbook-absent-hardware.rc',b'''on early-init
    stop cnss-daemon
    stop ssgqmigd
    stop vendor.pd_mapper
    stop vendor.per_mgr
    stop vendor.per_proxy
    stop timberslide
    # UDS attestation needs the ChromeOS GSC security chip, which a Mac does not have.
    stop android.system.desktop.security.udsattestation

# Started from system_ext on boot completion; vendor init files are read after it.
on property:sys.boot_completed=1
    stop vendor.qspmsvc

# AOP ambient light sensor: the built-in driver probes before /vendor/firmware (its
# calibration, aop-als-cal.bin) is there, so that first probe fails. Probe it again as soon
# as init starts (/vendor is mounted by then), before the sensors HAL looks for it.
on early-init
    write /sys/bus/platform/drivers/iio_aop_als/bind als

# Battery level: Google's health HAL rescales it the ChromeOS way (4..97 % of the real charge
# shown as 0..100 %). A negative minimum turns that off, so Android shows the level the Mac's
# battery controller reports, as macOS does. Runs after init.bluey.rc's 4/97 (same trigger,
# files are read in name order).
on boot
    setprop vendor.cros_ec.display_soc.min_real_pct -1
''','vendor_configs_file')
# Wi-Fi: the image's library asks for link statistics with Qualcomm's own driver commands. Ours answers
# those calls from the Mac's driver and passes everything else on (device/inquiline/j415/wifi).
n='lib64/libwifi-hal.so';m=metadata(raw,'/'+n)
add(n,(GUEST/'wifi'/'libwifi-hal.so').read_bytes(),m['xattrs']['security.selinux'].decode().split(':')[2],m['mode']&0o7777)
if os.environ.get('INQ_TEST'):   # test builds only (kit/boot/show-log)
 T=Path(os.environ['INQ_TEST'])
 add('etc/init/inq-diag.rc',(T/'inq-diag.rc').read_bytes(),'vendor_configs_file')
 add('bin/inq-diag.sh',(T/'inq-diag.sh').read_bytes(),'vendor_shell_exec',0o755)
 add('bin/inq-glprobe',(T/'inq-glprobe').read_bytes(),'same_process_hal_file',0o755)
mica_audio_port.apply(add,original)
mica_heat_port.apply(add,original,raw)
# Keep A/B boot-control behaviour without the ChromeOS firmware calls.
add('bin/hw/android.hardware.boot-service.android-desktop',(R/'artifacts/security-port-review/boot-service.default').read_bytes(),'hal_bootctl_default_exec',0o755)
# Policy: this Mac's compiled one (inqnative/sepolicy.py): Google's own plus kit/sepolicy/inquiline.cil.
SP=Path(os.environ['INQUILINE_SEPOLICY'])
for n in ('precompiled_sepolicy','vendor_sepolicy.cil'):
 m=metadata(raw,'/etc/selinux/'+n)
 add('etc/selinux/'+n,(SP/n).read_bytes(),m['xattrs']['security.selinux'].decode().split(':')[2],m['mode']&0o7777)
mica_locksettings_port.apply(add)
with tarfile.open(O/'overlay.tar','w',format=tarfile.PAX_FORMAT) as t:
 dirs=['.','bin','bin/hw','etc','etc/init','etc/init/hw','etc/selinux','etc/vintf','etc/vintf/manifest','lib64','lib64/hw','lib64/egl','lib64/vm_keymint','apex']
 new_dirs=['lib64/vm_keymint']
 # Every folder of an added file keeps its stock label (or gets a vendor one if new): a folder
 # left out of the overlay would be created unlabelled, and services could not look inside.
 for n in sorted(files):
  parts=n.split('/')[:-1]
  for i in range(1,len(parts)+1):
   d='/'.join(parts[:i])
   if d in dirs:continue
   try:metadata(raw,'/'+d);dirs.append(d)
   except Exception:new_dirs.append(d);dirs.append(d)
 for n in dirs:
  m=metadata(raw,'/'+n if n!='.' else '/') if n not in new_dirs else {'mode':0o40755,'uid':0,'gid':2000,'mtime':1230768000,'xattrs':{'security.selinux':b'u:object_r:vendor_file:s0' if n.startswith('lib64') else b'u:object_r:vendor_firmware_file:s0' if n.startswith('firmware') else b'u:object_r:vendor_configs_file:s0'}}
  ti=tarfile.TarInfo(n);ti.type=tarfile.DIRTYPE;ti.mode=m['mode']&0o7777;ti.uid=m['uid'];ti.gid=m['gid'];ti.mtime=m['mtime']
  ti.pax_headers={} if n=='.' else {'SCHILY.xattr.'+k:v.decode() for k,v in m['xattrs'].items()};t.addfile(ti)
 for n in removed:
  d,b=os.path.split(n);ti=tarfile.TarInfo(os.path.join(d,'.wh.'+b));ti.mtime=1230768000;t.addfile(ti)
 for n,(b,label,mode) in files.items():
  ti=tarfile.TarInfo(n);ti.size=len(b);ti.mode=mode;ti.uid=0;ti.gid=0;ti.mtime=1230768000
  ti.pax_headers={'SCHILY.xattr.security.selinux':f'u:object_r:{label}:s0'}
  t.addfile(ti,io.BytesIO(b))
v=O/'vendor.erofs'
with raw.open('rb') as f:
 f.seek(1024);sb=f.read(128);assert sb[:4]==bytes.fromhex('e2e1f5e0')
 size=struct.unpack_from('<I',sb,36)[0]*4096
 f.seek(0);v.write_bytes(f.read(size))
subprocess.run([str(D/'mkfs.erofs'),'--incremental=data','--tar=f','--aufs','--ovlfs-strip=1','-x0','-b4096','-T1230768000','-zlz4hc',str(v),str(O/'overlay.tar')],check=True)
# mkfs incremental tar import clears root xattrs, and cannot grow this inode.
# Restore its existing shared-xattr reference exactly; original shared table stays.
with raw.open('rb') as f:
 f.seek(54*32);old=f.read(48)
with v.open('r+b') as f:
 f.seek(54*32);new=f.read(48)
 assert old[2:4]==new[2:4] and not (old[0]&1 or new[0]&1)
 f.seek(54*32+32);f.write(old[32:48])
 # EROFS CRC32C covers the rest of the first 4 KiB block, including root inode.
 f.seek(1024);b=bytearray(f.read(3072));b[4:8]=bytes(4);crc=0xffffffff
 for value in b:
  crc^=value
  for _ in range(8):crc=(crc>>1)^(0x82f63b78 if crc&1 else 0)
 f.seek(1028);f.write(struct.pack('<I',crc))
assert v.stat().st_size<1024*1024*1024
subprocess.run([str(D/'fsck.erofs'),str(v)],check=True)
# Validate old init files survived and all additions match byte-for-byte.
for n,(b,label,mode) in files.items():
 assert subprocess.check_output([str(D/'dump.erofs'),'--path=/'+n,'--cat',str(v)])==b,n
for n in removed:
 d,b=os.path.split(n);ls=subprocess.check_output([str(D/'dump.erofs'),'--ls','--path=/'+d,str(v)]).decode().split()
 assert b not in ls,n
p='/etc/init/hw/init.android-desktop.rc'
assert subprocess.check_output([str(D/'dump.erofs'),'--path='+p,'--cat',str(v)])==subprocess.check_output([str(D/'dump.erofs'),'--path='+p,'--cat',str(raw)])
for n in [p for p in dirs if p not in new_dirs]:
 assert metadata(v,'/'+n if n!='.' else '/')==metadata(raw,'/'+n if n!='.' else '/'),n
