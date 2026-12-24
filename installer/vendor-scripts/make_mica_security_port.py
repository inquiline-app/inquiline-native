#!/usr/bin/env python3
"""Rebuild the vendor partition for a VM: software KeyMint and the other virtual-device
services replace hardware the VM does not have. Never edits the original image.
Preserves all existing vendor files/metadata through EROFS incremental import.
Only the modified vendor mount omits its obsolete stock AVB hash. Other mounts
retain original AVB; encryption and global SELinux enforcement remain unchanged.
"""
from pathlib import Path
import hashlib,io,json,os,stat,struct,subprocess,sys,tarfile
from cpio_tools import read,write
from erofs_metadata import metadata
from relocate_vendor import relocate
R=Path(__file__).resolve().parents[1]
# INQ_VENDOR: the installer on the user's Mac. Input is the vendor_a EROFS from the user's own
# Google download; output is only vendor.erofs in INQ_OUT (the installer writes it to super).
INSTALLER=os.environ.get('INQ_VENDOR')
if INSTALLER:O=Path(os.environ['INQ_OUT']);O.mkdir(parents=True)
else:O=R/'artifacts/mica'/sys.argv[1];assert O.parent==R/'artifacts/mica';O.mkdir()
D=Path(os.environ.get('INQ_TOOLS',R/'experiments/erofs-utils/1.9.4/bin'));E=Path(os.environ['INQ_TOOLS'])/'debugfs' if INSTALLER else R/'experiments/ext4-tools/e2fsprogs/1.47.4/sbin/debugfs'
if INSTALLER:raw=Path(INSTALLER);off=0
else:raw=R/'artifacts/mica-recovery.raw';off=5647630336
partsize=385949696
payload=R/'artifacts/security-port-review/rust_nonsecure_payload.img'
# Optional: take rebuilt guest components and the policy tool from publish/build-guest.sh output.
GUEST=Path(os.environ['GOOGLEBOOK_GUEST_DIR']) if os.environ.get('GOOGLEBOOK_GUEST_DIR') else None
TOOLS=Path(os.environ['GOOGLEBOOK_TOOLS_DIR']) if os.environ.get('GOOGLEBOOK_TOOLS_DIR') else None
def ext(path):
 p=subprocess.run([str(E),'-R','cat '+path,str(payload)],capture_output=True,check=True);assert p.stdout;return p.stdout
files={}
removed=[] # vendor paths deleted from the image (EROFS whiteouts)
def original(path):
 return subprocess.check_output([str(D/'dump.erofs'),f'--offset={off}','--path=/'+path,'--cat',str(raw)])
def add(n,b,label,mode=0o644):files[n]=(b,label,mode)
add('build.prop',original('build.prop')+b'\n# The VM has no StrongBox hardware.\nro.vendor.apex.com.android.hardware.keymint.strongbox.desktop=none\n','vendor_file',0o600)
n='etc/init/hw/init.qti.kernel.rc';b=original(n)
old=b'on post-fs-data\n    # Late attach SOCCP and start ADSP and CDSP\n    wait_for_prop vendor.all.modules.ready 1\n    restart start-subsys'
assert b.count(old)==1
b=b.replace(old,b'# The Qualcomm coprocessors do not exist in a VM.\non post-fs-data && property:ro.boot.vm.qti_subsystems=1\n    wait_for_prop vendor.all.modules.ready 1\n    restart start-subsys')
add(n,b,'vendor_configs_file')
n='etc/selinux/vendor_file_contexts'
m=metadata(raw,'/'+n,off)
add(n,original(n)+b'\n/dev/ttyprintk u:object_r:console_device:s0\n/vendor/bin/hw/vendor\\.inquiline\\.charge-control u:object_r:hal_inquiline_charge_exec:s0\n',m['xattrs']['security.selinux'].decode().split(':')[2],m['mode']&0o7777)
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
if '--graphics' in sys.argv:
 from mica_graphics_port import apply
 apply(add,original)
extra_dirs,new_dirs=[],['lib64/vm_keymint']
if '--bluetooth' in sys.argv:
 from mica_bluetooth_port import apply as bluetooth
 old,new=bluetooth(add,original,files);extra_dirs+=old;new_dirs+=new
if '--allocator-alignment' in sys.argv:
 assert '--graphics' in sys.argv
 donor=R/'artifacts/graphics-port-review/minigbm-alignment'
 add('lib64/libvm_minigbm_align.so',(donor/'libvm_minigbm_align.so').read_bytes(),'same_process_hal_file')
 name='android.hardware.graphics.allocator-service.minigbm'
 add('bin/hw/'+name,(donor/name).read_bytes(),'hal_graphics_allocator_default_exec',0o755)
 (O/'allocator-alignment.json').write_bytes((donor/'manifest.json').read_bytes())
if '--venus' in sys.argv:
 # Application Vulkan on the Apple GPU: Mesa Honeykrisp (Vulkan 1.4), loaded by Android's
 # Vulkan loader as vulkan.<ro.hardware.vulkan>.so. SurfaceFlinger/HWUI stay on tested GLES.
 driver=GUEST/'mesa-runtime'/'libvulkan_asahi.so'
 add('lib64/hw/vulkan.asahi.so',driver.read_bytes(),'same_process_hal_file')
 b,label,mode=files['build.prop']
 assert b'ro.hardware.vulkan=none\n' in b
 files['build.prop']=(b.replace(b'ro.hardware.vulkan=none\n',b'ro.hardware.vulkan=asahi\n'),label,mode)
 (O/'vulkan.json').write_text(json.dumps({'status':'Honeykrisp Vulkan driver installed','driver_sha256':hashlib.sha256(driver.read_bytes()).hexdigest(),'driver':'Mesa 26.2.4 Android ARM64 Honeykrisp (asahi)'},indent=1)+'\n')
 # There is no Qualcomm video hardware on Apple silicon. The stock Qualcomm Codec2 service
 # still starts and advertises hardware decoders that cannot work; apps pick those first.
 # Remove the service and its HAL declaration so Android uses its own software codecs.
 add('etc/init/vendor.qti.media.c2@1.0-service.rc',b'# Removed: no Qualcomm video hardware on this device.\n','vendor_configs_file')
 add('etc/vintf/manifest/c2_manifest_aidlv2_vendor.xml',b'<manifest version="2.0" type="device">\n</manifest>\n','vendor_configs_file')
# The MacBook keyboard backlight is a PWM LED (kbd_backlight), not a child of the keyboard's
# input device, so Android's keyboard backlight control cannot find it on its own. Point the
# internal keyboard at it, by its name (the trackpad shares its 05ac:0356 ids); Android then drives it with the
# brightness keys, dims it when idle, and shows it in its settings like on any laptop.
m=metadata(raw,'/usr/idc/Elan_Touchpad.idc',off)
# The M1 Air's keyboard sits on SPI and has another name.
KBD={'j415':'Apple MTP keyboard','j313':'Apple SPI Keyboard'}[os.environ.get('INQ_DEVICE','j415')]
add('usr/idc/'+KBD.replace(' ','_')+'.idc',b'# '+KBD.encode()+b' (MacBook internal)\ndevice.additionalSysfsLedsNode = /sys/class/leds/white:kbd_backlight\n',m['xattrs']['security.selinux'].decode().split(':')[2],m['mode']&0o7777)
# The trackpad reports how hard a finger presses, in grams. Android's gesture library takes that number for the size
# of the contact and calls anything over 200 a palm, whose movement it ignores until the finger is lifted: a click
# held a little firmly (300-400 g) could not drag a window. Tell palms by the size of the contact instead, with
# libinput's limit for these trackpads (AttrPalmSizeThreshold 1600, in the driver's units, 98 per mm).
TPAD={'j415':'Apple MTP multi-touch','j313':'Apple SPI Trackpad'}[os.environ.get('INQ_DEVICE','j415')]
add('usr/idc/'+TPAD.replace(' ','_')+'.idc',b'# '+TPAD.encode()+b' (MacBook internal)\ngestureProp.Palm_Pressure = 100000\ngestureProp.Palm_Width = 16.3\ngestureProp.Multiple_Palm_Width = 16.3\n',m['xattrs']['security.selinux'].decode().split(':')[2],m['mode']&0o7777)
# Android's input service runs as system; give it the LED's brightness file the way AOSP's
# ueventd.rc does for the LEDs of other keyboards.
# Accelerometer and gyroscope (AOP, IIO buffer): the sensors HAL runs as system, reads the
# samples from the device and switches the sensor on and off.
MOTION=b'\n# Motion sensors (IIO)\n/dev/iio:device* 0660 system system\n'
for s_,k_ in ((b'accel',b'accel'),(b'gyro',b'anglvel')):
 for a_ in [b'sampling_frequency',b'buffer/enable',b'scan_elements/in_timestamp_en']+[b'scan_elements/in_'+k_+b'_'+x+b'_en' for x in (b'x',b'y',b'z')]:
  MOTION+=b'/sys/devices/platform/soc/24ac00000.aop/'+s_+b'*/iio:device* '+a_+b' 0664 system system\n'
if os.environ.get('INQ_DEVICE','j415')=='j313':
 # The M1 has no motion sensors Android could use: do not announce any.
 for s_ in ('accelerometer','gyroscope'):
  removed.append(f'etc/permissions/android.hardware.sensor.{s_}.xml')
 n='etc/permissions/features.xml';b=files[n][0] if n in files else original(n);m=metadata(raw,'/'+n,off)
 l=b'  <feature name="android.hardware.sensor.gyroscope"/>\n';assert b.count(l)==1
 add(n,b.replace(l,b''),m['xattrs']['security.selinux'].decode().split(':')[2],m['mode']&0o7777)
n='etc/ueventd.rc';m=metadata(raw,'/'+n,off)
add(n,original(n)+b'\n# MacBook keyboard backlight (pwm-leds)\n/sys/devices/platform/led-controller/leds/* brightness 0664 system system\n\n# Cameras (V4L2)\n/dev/video* 0660 system camera\n'+MOTION,m['xattrs']['security.selinux'].decode().split(':')[2],m['mode']&0o7777)
if '--quiet-absent-hardware' in sys.argv:
 # The VM has no TPM. Left alone, init restarts this service (and dumps a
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
           'etc/init/desktop_kernel_max_rollforward_boot.rc']:
  removed.append(n)
 # Started by Qualcomm's main init file: its test scripts, and the driver of a 60 GHz Wi-Fi card.
 n='etc/init/hw/init.qcom.rc';b=original(n);m=metadata(raw,'/'+n,off)
 for old in (b'import /vendor/etc/init/hw/init.qti.ufs.rc\n',b'    start qti-testscripts\n',b'    # Load WIGIG platform driver\n    exec u:r:vendor_modprobe:s0 -- /vendor/bin/modprobe -a -d /vendor/lib/modules msm_11ad_proxy\n'):
  assert b.count(old)==1,old
  b=b.replace(old,b'')
 add(n,b,m['xattrs']['security.selinux'].decode().split(':')[2],m['mode']&0o7777)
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
n='lib64/libwifi-hal.so';m=metadata(raw,'/'+n,off)
add(n,(GUEST/'wifi'/'libwifi-hal.so').read_bytes(),m['xattrs']['security.selinux'].decode().split(':')[2],m['mode']&0o7777)
if '--host-control' in sys.argv:
 # Fixed-verb control channel (power off, paste, density) read from the serial console.
 add('bin/vm-host-control.sh',(R/'scripts/guest_host_control.sh').read_bytes(),'vendor_shell_exec',0o755)
 add('etc/init/vm-host-control.rc',b'''service vm-host-control /system/bin/sh /vendor/bin/vm-host-control.sh
    disabled
    user shell
    group shell graphics log readproc input
    seclabel u:r:shell:s0
    console ttyprintk

on post-fs-data
    start vm-host-control
''','vendor_configs_file')
if '--host-input' in sys.argv:
 # Absolute pointer and clipboard helper (scrcpy-style injection as shell); see scripts/guest_input.
 add('etc/vm-input.jar',(GUEST/'vm-input.jar' if GUEST else R/'artifacts/graphics-port-review/guest-input/vm-input.jar').read_bytes(),'vendor_configs_file')
 add('bin/vm-input-service.sh',(R/'scripts/guest_input_service.sh').read_bytes(),'vendor_shell_exec',0o755)
 add('etc/init/vm-input.rc',b'''service vm-input /system/bin/sh /vendor/bin/vm-input-service.sh
    disabled
    user shell
    group shell input log inet readproc uhid
    seclabel u:r:shell:s0
    console ttyprintk

on property:sys.boot_completed=1
    start vm-input
''','vendor_configs_file')
if '--stress-test' in sys.argv:
 # Test images only: drive theme switches and app launches after boot (see guest_stress_test.sh).
 add('bin/vm-stress-test.sh',(R/'scripts/guest_stress_test.sh').read_bytes(),'vendor_shell_exec',0o755)
 add('etc/init/vm-stress-test.rc',b'''service vm-stress-test /system/bin/sh /vendor/bin/vm-stress-test.sh
    disabled
    oneshot
    user shell
    group shell graphics log readproc input
    seclabel u:r:shell:s0
    console ttyprintk

on post-fs-data
    start vm-stress-test
''','vendor_configs_file')
if '--chrome-diagnostic' in sys.argv:
 assert '--venus' in sys.argv
 add('bin/vm-chrome-diagnostic.sh',(R/'scripts/guest_chrome_diagnostic.sh').read_bytes(),'vendor_shell_exec',0o755)
 add('etc/init/vm-chrome-diagnostic.rc',b'''service vm-chrome-diagnostic /system/bin/sh /vendor/bin/vm-chrome-diagnostic.sh
    disabled
    oneshot
    user shell
    group shell graphics log readproc
    seclabel u:r:shell:s0
    console ttyprintk

on post-fs-data
    start vm-chrome-diagnostic
''','vendor_configs_file')
if '--vulkan-desktop' in sys.argv:
 assert '--venus' in sys.argv
 b,label,mode=files['build.prop']
 props={'ro.hwui.use_vulkan':('false','true'),'debug.renderengine.backend':('skiaglthreaded','skiavkthreaded'),'debug.renderengine.vulkan':('false','true'),'debug.hwui.renderer':('skiagl','skiavk')}
 for k,(old,new) in props.items():
  before=(k+'='+old+'\n').encode();assert before in b,k
  b=b.replace(before,(k+'='+new+'\n').encode())
 add('build.prop',b,label,mode)
 (O/'vulkan-desktop-experiment.json').write_text(json.dumps({'status':'experimental; Vulkan transfer probe passed, compositor compatibility unverified','properties':{k:v[1] for k,v in props.items()}})+'\n')

if '--full-redraw' in sys.argv:
 # A/B experiment, not the default: distinguish guest buffer-age/partial
 # redraw faults from viewer damage tracking. Official HWUI Properties.h.
 b,label,mode=files['build.prop']
 b+=b'\n# VM graphics diagnostic: redraw complete application surfaces.\ndebug.hwui.use_partial_updates=false\ndebug.hwui.skip_empty_damage=false\n'
 files['build.prop']=(b,label,mode)
 (O/'full-redraw-experiment.json').write_text(json.dumps({'status':'diagnostic A/B trial, not proven fix','properties':{'debug.hwui.use_partial_updates':'false','debug.hwui.skip_empty_damage':'false'}})+'\n')
if '--runtime-diagnostics' in sys.argv:
 add('etc/init/vm-runtime-diagnostic.rc',b'''service vm-runtime-diagnostic /system/bin/sh /vendor/bin/vm-runtime-diagnostic.sh
    disabled
    oneshot
    user shell
    group shell log readproc graphics
    seclabel u:r:shell:s0
    console ttyprintk

on property:sys.boot_completed=1
    start vm-runtime-diagnostic
''','vendor_configs_file')
 add('bin/vm-runtime-diagnostic.sh',(R/'scripts/guest_runtime_diagnostic.sh').read_bytes(),'vendor_shell_exec',0o755)
if '--audio' in sys.argv:
 from mica_audio_port import apply
 apply(add)
 (O/'audio-port.json').write_text(json.dumps({'source':'official Cuttlefish build 16373615 audio APEX','deselected':'com.android.hardware.audio.desktop','host_audio':'none'})+'\n')
if '--vm-compat' in sys.argv:
 # Keep A/B boot-control behaviour without the ChromeOS firmware calls.
 add('bin/hw/android.hardware.boot-service.android-desktop',(R/'artifacts/security-port-review/boot-service.default').read_bytes(),'hal_bootctl_default_exec',0o755)
 # Policy from source: Googlebook vendor CIL + device/inquiline/j415/sepolicy/inquiline.cil,
 # compiled by /home/builder/gb/sepolicy.sh with the platform's secilc flags.
 SP=Path(os.environ.get('INQUILINE_SEPOLICY','/home/builder/gb/out/sepolicy'))
 for n in ('precompiled_sepolicy','vendor_sepolicy.cil'):
  m=metadata(raw,'/etc/selinux/'+n,off)
  add('etc/selinux/'+n,(SP/n).read_bytes(),m['xattrs']['security.selinux'].decode().split(':')[2],m['mode']&0o7777)
 (O/'vm-compat.json').write_text(json.dumps({'boot_control':'official AOSP default, original service identity','selinux':'enforcing; only three observed graphics clients get read/write/map/getattr on allocator memfd buffers'})+'\n')
if '--locksettings' in sys.argv:
 from mica_locksettings_port import apply
 apply(add)
 (O/'locksettings-port.json').write_text(json.dumps({'gatekeeper':'official AOSP nonsecure build 16373615','weaver':'not advertised; AOSP optional-service fallback','security':'software-only VM-generated secrets; not hardware-backed'})+'\n')
if '--offline-desktop' in sys.argv:
 # Equivalent provisioning flags to official AOSP Provision DefaultActivity,
 # applied to fresh userdata, before any account exists.
 add('etc/init/vm-offline-desktop.rc',b'''service vm-offline-desktop /system/bin/sh /vendor/bin/vm-offline-desktop.sh
    disabled
    oneshot
    user shell
    group shell log readproc graphics
    seclabel u:r:shell:s0
    console ttyprintk

on property:sys.boot_completed=1
    start vm-offline-desktop
''','vendor_configs_file')
 add('bin/vm-offline-desktop.sh',(R/'scripts/guest_offline_desktop.sh').read_bytes(),'vendor_shell_exec',0o755)
 (O/'offline-desktop.json').write_text(json.dumps({'purpose':'skip first-run setup on fresh userdata','source':'AOSP Provision DefaultActivity provisioning flags','accounts':'none','consumer_onboarding':'not completed'})+'\n')
if '--diagnostics' in sys.argv and '--quiet-diagnostics' not in sys.argv:
 add('etc/init/vm-state.rc',b'''# Read-only state snapshots over the isolated guest serial console.
service vm-state /system/bin/sh /vendor/bin/vm-state.sh
    disabled
    oneshot
    user shell
    group shell log readproc graphics
    seclabel u:r:shell:s0
    console ttyprintk

on post-fs-data
    start vm-state
''','vendor_configs_file')
 add('bin/vm-state.sh',b'''#!/system/bin/sh
sleep 45
for pass in 1 2 3 4 5 6 7 8; do
    echo VM_STATE_BEGIN_$pass
    svc power stayon true
    getprop sys.boot_completed
    getprop init.svc.media.swcodec
    ls -lZ /dev/dma_heap
    ps -A -o PID,PPID,STAT,WCHAN,NAME
    cat /proc/meminfo
    dumpsys -t 5 input
    dumpsys -t 5 power
    dumpsys -t 5 window windows
    dumpsys -t 5 activity activities
    echo VM_STATE_END_$pass
    sleep 30
done
''','vendor_shell_exec',0o755)
with tarfile.open(O/'overlay.tar','w',format=tarfile.PAX_FORMAT) as t:
 dirs=['.','bin','bin/hw','etc','etc/init','etc/init/hw','etc/selinux','etc/vintf','etc/vintf/manifest','lib64','lib64/hw','lib64/egl','lib64/vm_keymint']
 if '--audio' in sys.argv:dirs.append('apex')
 dirs+=extra_dirs+new_dirs[1:]
 # Every folder of an added file keeps its stock label (or gets a vendor one if new): a folder
 # left out of the overlay would be created unlabelled, and services could not look inside.
 for n in sorted(files):
  parts=n.split('/')[:-1]
  for i in range(1,len(parts)+1):
   d='/'.join(parts[:i])
   if d in dirs:continue
   try:metadata(raw,'/'+d,off);dirs.append(d)
   except Exception:new_dirs.append(d);dirs.append(d)
 for n in dirs:
  m=metadata(raw,'/'+n if n!='.' else '/',off) if n not in new_dirs else {'mode':0o40755,'uid':0,'gid':2000,'mtime':1230768000,'xattrs':{'security.selinux':b'u:object_r:vendor_file:s0' if n.startswith('lib64') else b'u:object_r:vendor_firmware_file:s0' if n.startswith('firmware') else b'u:object_r:vendor_configs_file:s0'}}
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
 f.seek(off+1024);sb=f.read(128);assert sb[:4]==bytes.fromhex('e2e1f5e0')
 size=struct.unpack_from('<I',sb,36)[0]*4096
 f.seek(off);v.write_bytes(f.read(size))
subprocess.run([str(D/'mkfs.erofs'),'--incremental=data','--tar=f','--aufs','--ovlfs-strip=1','-x0','-b4096','-T1230768000','-zlz4hc',str(v),str(O/'overlay.tar')],check=True)
# mkfs incremental tar import clears root xattrs, and cannot grow this inode.
# Restore its existing shared-xattr reference exactly; original shared table stays.
with raw.open('rb') as f:
 f.seek(off+54*32);old=f.read(48)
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
for p in ['/etc/init/hw/init.android-desktop.rc','/etc/selinux/precompiled_sepolicy']:
 if p=='/etc/selinux/precompiled_sepolicy' and '--vm-compat' in sys.argv:continue
 assert subprocess.check_output([str(D/'dump.erofs'),'--path='+p,'--cat',str(v)])==subprocess.check_output([str(D/'dump.erofs'),'--offset='+str(off),'--path='+p,'--cat',str(raw)])
for n in [p for p in dirs if p not in new_dirs]:
 assert metadata(v,'/'+n if n!='.' else '/')==metadata(raw,'/'+n if n!='.' else '/',off),n
if INSTALLER:
 print(O);sys.exit(0)
# APFS clone is a separate regular file; writes copy-on-write, not shared writes.
copy=O/'googlebook.raw';subprocess.run(['cp','--reflink=auto',str(raw),str(copy)],check=True)
if v.stat().st_size>partsize:
 (O/'relocation.json').write_text(json.dumps(relocate(copy,v),indent=2)+'\n')
else:
 with copy.open('r+b') as f:f.seek(off);f.write(v.read_bytes());f.write(bytes(partsize-v.stat().st_size))
base=R/'artifacts/mica/normal'
ram=subprocess.check_output(['lz4','-d','-c',str(base/'virtio_gpu_signed_transport_initrd.img')])
entries=read((base/'vendor_0_platform.cpio').read_bytes());name='first_stage_ramdisk/fstab.android-desktop'
mode,b=entries[name];s=b.decode();s='\n'.join(l.replace(',avb=vbmeta','') if l.startswith('vendor ') else l for l in s.splitlines())+'\n'
ram+=write({name:(mode,s.encode())})
(O/'initrd.img').write_bytes(subprocess.check_output(['lz4','-l','-c'],input=ram))
(O/'manifest.json').write_text(json.dumps({'source':'official Android CI 16373615 software KeyMint','changed_mount':'vendor only; stock AVB removed only for modified vendor filesystem','selinux':('enforcing; three graphics-client memfd sharing rules added' if '--vm-compat' in sys.argv else 'enforcing, policy unchanged'),'encryption':'unchanged','files':{n:{'sha256':hashlib.sha256(b).hexdigest(),'label':label,'mode':oct(mode)} for n,(b,label,mode) in files.items()},'vendor_bytes':v.stat().st_size},indent=2)+'\n')
print(O)
