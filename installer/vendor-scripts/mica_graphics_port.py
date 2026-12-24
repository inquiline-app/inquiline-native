"""Add the graphics stack to the vendor overlay: Mesa VirGL, the Cuttlefish minigbm allocator, and the generic DRM composer."""
from pathlib import Path
import os,subprocess
R=Path(__file__).resolve().parents[1]
# CPU speeds of the Macs in kHz (operating points of the kernel's t8112/t8103 device trees, without
# the boost ones): efficiency cores (cpu0-3), performance cores (cpu4-7).
MAC_CPU={'j415':([600000,912000,1284000,1752000,2004000,2256000,2424000],
                 [660000,924000,1188000,1452000,1704000,1968000,2208000,2400000,2568000,2724000,2868000,2988000,3096000,3204000]),
         'j313':([600000,972000,1332000,1704000,2064000],
                 [600000,828000,1056000,1284000,1500000,1728000,1956000,2184000,2388000,2592000,2772000,2988000])}
def mac_powerhint(text,device):
 # Google's table is for a Qualcomm chip: a second group of fast cores at cpu8, which the power
 # HAL then tries to write twice a second for ever, a lowest speed above the Mac's own, and a
 # battery saver limit above the Mac's top speed, which limits nothing. Same table, the Mac's
 # cores and speeds; the battery saver keeps Google's share of the top speed (85%).
 import json
 j=json.loads(text);little,big=MAC_CPU[device];top={}
 for n in j['Nodes']:
  if not n['Name'].startswith('CPU'):continue
  isbig='Big' in n['Name'];top[n['Name']]=int(n['Values'][0]);n['Values']=[str(v) for v in reversed(big if isbig else little)]
  if isbig:n['Paths']=[p for p in n['Paths'] if '/cpu4/' in p];assert len(n['Paths'])==1
 for a in j['Actions']:
  if a['Node'] in top:
   sp=big if 'Big' in a['Node'] else little;want=int(a['Value'])/top[a['Node']]*sp[-1]
   a['Value']=str(min(sp,key=lambda v:abs(v-want)))
 return json.dumps(j,indent=4)+'\n'
def apply(add,original):
 B=R/'experiments/mesa-android-build';O=R/'artifacts/graphics-port-review/mesa-runtime'
 if not os.environ.get('GOOGLEBOOK_GUEST_DIR'):O.mkdir(exist_ok=True)  # the installer kit is read-only
 strip=os.path.join(os.environ.get('ANDROID_NDK',''),'toolchains/llvm/prebuilt/darwin-x86_64/bin/llvm-strip')  # only used without GOOGLEBOOK_GUEST_DIR
 mesa={'lib64/egl/libEGL_asahi.so':'src/egl/libEGL_asahi.so','lib64/egl/libGLESv1_CM_asahi.so':'src/mesa/glapi/es1api/libGLESv1_CM_asahi.so','lib64/egl/libGLESv2_asahi.so':'src/mesa/glapi/es2api/libGLESv2_asahi.so','lib64/libgallium_dri.so':'src/gallium/targets/dri/libgallium_dri.so','lib64/libdrm.so':'subprojects/libdrm-2.4.133/libdrm.so'}
 for n,p in mesa.items():
  # GOOGLEBOOK_GUEST_DIR: use already-stripped libraries from publish/build-guest.sh.
  if os.environ.get('GOOGLEBOOK_GUEST_DIR'):add(n,(Path(os.environ['GOOGLEBOOK_GUEST_DIR'])/'mesa-runtime'/Path(n).name).read_bytes(),'same_process_hal_file');continue
  out=O/Path(n).name;subprocess.run([strip,'--strip-unneeded','-o',str(out),str(B/p)],check=True);add(n,out.read_bytes(),'same_process_hal_file')
 donor=R/'artifacts/graphics-port-review/extracted'
 for n in ['libminigbm_gralloc.so','libminigbm_gralloc4_utils.so','android.hardware.graphics.allocator-V3-ndk.so','android.hardware.graphics.common-V7-ndk.so']:
  add('lib64/'+n,(donor/n).read_bytes(),'same_process_hal_file')
 add('lib64/hw/mapper.minigbm.so',(donor/'mapper.minigbm.so').read_bytes(),'same_process_hal_file')
 add('lib64/hw/gralloc.default.so',(donor/'gralloc.default.so').read_bytes(),'same_process_hal_file')
 # The stock compositor embeds Qualcomm SnapAlloc metadata readers.
 # Keep its service identity/policy; use AOSP's matching generic DRM implementation.
 composer=R/'artifacts/graphics-port-review/cf-composer'
 n='android.hardware.composer.hwc3-service.drm'
 add('bin/hw/'+n,(composer/n).read_bytes(),'hal_graphics_composer_default_exec',0o755)
 # The linker ignores LD_LIBRARY_PATH for a service with capabilities, so the composer
 # loaded the stock reporter library, whose C++ ABI differs. Replace that one library
 # where the linker actually looks.
 n='drm_hwcomposer_atom_reporter.so'
 add('lib64/'+n,(composer/n).read_bytes(),'same_process_hal_file')
 n='android.hardware.graphics.allocator-service.minigbm';add('bin/hw/'+n,(donor/n).read_bytes(),'hal_graphics_allocator_default_exec',0o755)
 add('lib64/libdropmaster.so',(Path(os.environ['GOOGLEBOOK_GUEST_DIR'])/'libdropmaster.so').read_bytes(),'same_process_hal_file')
 add('etc/init/vendor.qti.hardware.display.allocator-service.rc',b'''# AOSP minigbm replaces the Qualcomm allocator.
service vendor.graphics.allocator /vendor/bin/hw/android.hardware.graphics.allocator-service.minigbm
    class hal animation
    user system
    group graphics drmrpc
    setenv LD_PRELOAD /vendor/lib64/libdropmaster.so
    onrestart restart surfaceflinger
    task_profiles ServiceCapacityLow
''','vendor_configs_file')
 add('etc/vintf/manifest/vendor.qti.hardware.display.allocator-service.xml',b'''<manifest version="9.0" type="device"><hal format="aidl"><name>android.hardware.graphics.allocator</name><version>3</version><fqname>IAllocator/default</fqname></hal></manifest>\n''','vendor_configs_file')
 add('etc/vintf/manifest/mapper.qti.xml',b'''<manifest version="9.0" type="device"><hal format="native"><name>mapper</name><fqname>@5.0/minigbm</fqname></hal></manifest>\n''','vendor_configs_file')
 # Wi-Fi firmware (this Mac's own) and the wireless regulatory database.
 G=Path(os.environ['GOOGLEBOOK_GUEST_DIR'])/'gbnet'
 # Bluetooth: the BCM4387 is driven by the kernel (hci_bcm4377). gbhci bridges its HCI user
 # channel to a pty carrying H4, and the generic HCI-over-serial HAL replaces the Qualcomm one.
 B=Path(os.environ['GOOGLEBOOK_GUEST_DIR'])/'gbhci'
 for f in sorted((B/'firmware').iterdir()):add('firmware/brcm/'+f.name,f.read_bytes(),'vendor_firmware_file')
 add('bin/gbhci',(B/'gbhci').read_bytes(),'inquiline_gbhci_exec',0o755)
 bt='android.hardware.bluetooth@aidl-service-qti'
 add('bin/hw/'+bt,(R/'artifacts/cuttlefish-bluetooth/android.hardware.bluetooth-service.cuttlefish').read_bytes(),'hal_bluetooth_default_exec',0o755)
 add('etc/init/'+bt+'.rc',b'''# Generic HCI-over-serial HAL on the gbhci pty, in place of the Qualcomm service.
service vendor.bluetooth-aidl-qti /vendor/bin/hw/android.hardware.bluetooth@aidl-service-qti --serial /data/vendor/gbhci/hci
    class hal
    user bluetooth
    group bluetooth system wakelock net_raw
    capabilities BLOCK_SUSPEND NET_ADMIN SYS_NICE

service vendor.gbhci /vendor/bin/gbhci /data/vendor/gbhci/hci
    class hal
    user root
    group root bluetooth net_admin

on post-fs-data
    mkdir /data/vendor/gbhci 0755 root root
''','vendor_configs_file')
 # This Mac's own Apple files. INQ_DEVICE is the Mac the image is built for (the installer sets it).
 # Trackpad firmware: M2 Macs only; dockchannel-hid loads it when the trackpad opens (the M1's
 # SPI trackpad needs none). isp_*: the camera sensor's calibration, loaded when the camera starts.
 AF=Path(os.environ.get('GOOGLEBOOK_APPLE_FIRMWARE','/lib/firmware/vendor/apple'))
 TPMTFW,ISP={'j415':(['tpmtfw-j415.bin'],['isp_1921_01XX.dat']),'j313':([],['isp_1820_01XX.dat','isp_1822_02XX.dat'])}[os.environ.get('INQ_DEVICE','j415')]
 for f in TPMTFW:add('firmware/apple/'+f,(AF/f).read_bytes(),'vendor_firmware_file')
 # Ambient light sensor calibration for the AOP ALS driver (this Mac's own data).
 add('firmware/apple/aop-als-cal.bin',(AF/'aop-als-cal.bin').read_bytes(),'vendor_firmware_file')
 for f in sorted((G/'firmware').iterdir()):add('firmware/brcm/'+f.name,f.read_bytes(),'vendor_firmware_file')
 add('etc/init/macbook.rc',b'''# The Qualcomm Wi-Fi HAL switches its driver on by writing to /dev/wlan; brcmfmac needs no switch.
on early-boot
    symlink /dev/null /dev/wlan

# Label the built-in keyboard's HID country code before the input system starts.
on post-fs-data
    restorecon_recursive /sys/devices/platform/soc/24eb14000.fifo

# Our kernel has no ashmem driver: use memfd for all Android shared memory (libcutils switch).
on early-init
    setprop sys.use_memfd true

''','vendor_configs_file')
 # Power HAL: Qualcomm's 'walt' governor does not exist here; its default (and the return
 # from FIXED_PERFORMANCE) must be the kernel's schedutil, or the CPUs stay at full speed.
 ph=original('etc/powerhint.json').decode()
 assert ph.count('"walt"')==1
 add('etc/powerhint.json',mac_powerhint(ph.replace('"walt"','"schedutil"'),os.environ.get('INQ_DEVICE','j415')).encode(),'vendor_configs_file',0o644)
 # Charge limit: Android sends it to IDesktopPowerChargeControl. Our HAL
 # (device/inquiline/j415/charge, built in AOSP) sets the Mac SMC limit; the stock Qualcomm
 # one, which drives nodes this Mac does not have, is switched off.
 # Installer kit: the rc/xml travel in the guest dir; on ASUS they are read from the device tree.
 CH=Path(os.environ['GOOGLEBOOK_GUEST_DIR'])/'power' if (Path(os.environ.get('GOOGLEBOOK_GUEST_DIR','/nonexistent'))/'power/vendor.inquiline.charge-control.rc').exists() else Path('/home/builder/aosp17/device/inquiline/j415/charge')
 add('bin/hw/vendor.inquiline.charge-control',(Path(os.environ['GOOGLEBOOK_GUEST_DIR'])/'power/vendor.inquiline.charge-control').read_bytes(),'hal_inquiline_charge_exec',0o755)
 add('etc/init/vendor.inquiline.charge-control.rc',(CH/'vendor.inquiline.charge-control.rc').read_bytes(),'vendor_configs_file')
 add('etc/vintf/manifest/vendor.inquiline.charge-control.xml',(CH/'vendor.inquiline.charge-control.xml').read_bytes(),'vendor_configs_file')
 add('etc/init/hal_desktop_charge_control_qcom.rc',b'# Qualcomm charge control: not on this Mac (see vendor.inquiline.charge-control.rc).\n','vendor_configs_file')
 add('etc/vintf/manifest/com.android.desktop.power.charge_control.qcom.xml',b'<manifest version="9.0" type="device"/>\n','vendor_configs_file')
 # Camera: AOSP's V4L2 camera provider (aosp-patches/camera-hal.patch, camera.sh) serves the
 # built-in camera (asahi apple-isp driver). Google's own provider stays for USB cameras.
 CAM=Path(os.environ['GOOGLEBOOK_GUEST_DIR'])/'camera'
 add('bin/hw/vendor.inquiline.camera-provider',(CAM/'vendor.inquiline.camera-provider').read_bytes(),'hal_camera_default_exec',0o755)
 for f in sorted((CAM/'lib64').iterdir()):add('lib64/'+f.name,f.read_bytes(),'vendor_file',0o644)
 add('etc/init/vendor.inquiline.camera-provider.rc',(CAM/'vendor.inquiline.camera-provider.rc').read_bytes(),'vendor_configs_file')
 add('etc/vintf/manifest/vendor.inquiline.camera-provider.xml',(CAM/'vendor.inquiline.camera-provider.xml').read_bytes(),'vendor_configs_file')
 add('etc/external_camera_config.xml',(CAM/'external_camera_config.xml').read_bytes(),'vendor_configs_file')
 for f in ISP:add('firmware/apple/'+f,(AF/f).read_bytes(),'vendor_firmware_file')
 # Sensors: our sub-HAL (device/inquiline/j415/sensors, built in AOSP) serves the Mac's
 # ambient light sensor to Android's sensors multihal (display and keyboard brightness).
 add('lib64/sensors.inquiline.so',(Path(os.environ['GOOGLEBOOK_GUEST_DIR'])/'sensors/sensors.inquiline.so').read_bytes(),'vendor_file',0o644)
 hc=original('etc/sensors/hals.conf').decode()
 if 'sensors.inquiline.so' not in hc: hc=hc.rstrip('\n')+'\nsensors.inquiline.so\n'
 # sensors.qsh.so is Qualcomm's sensor hub sub-HAL. With no Qualcomm DSP it retries its
 # connection for ~24 s, and Android's sensor service, and with it the window manager,
 # waits for that on every boot. A Mac has no Qualcomm sensors: leave it out.
 hc=''.join(l for l in hc.splitlines(True) if l.strip()!='sensors.qsh.so')
 add('etc/sensors/hals.conf',hc.encode(),'vendor_configs_file',0o644)
 props={'ro.hardware.egl':'asahi','ro.hardware.vulkan':'none','ro.hwui.use_vulkan':'false','debug.renderengine.backend':'skiaglthreaded','debug.renderengine.vulkan':'false','debug.renderengine.graphite_desktop_optin':'false','debug.hwui.renderer':'skiagl','ro.gfx.angle.supported':'false','ro.vendor.hwcomposer.mode':'client','ro.surface_flinger.has_wide_color_display':'false','ro.surface_flinger.has_HDR_display':'false'}
 props['ro.vendor.hwc.drop_drm_master']='0'
 # Audio HAL: ALSA ring of 8 x 1024 frames, twice the 4096-frame HAL buffer, so a late reader
 # or writer has one buffer of slack instead of overrunning (capture dropouts heard as crackle).
 props['ro.hardware.audio.tinyalsa.period_count']='8'
 props['ro.hardware.audio.tinyalsa.period_size_multiplier']='2'
 # Apple's display controller takes one plane here: every overlay-plane test commit fails
 # (Test-only ret=-22) and the frame falls back to client composition anyway. Skip the tests.
 props['ro.vendor.hwc.use_overlay_planes']='0'
 # Bluetooth sound is encoded by Android itself; the stock value hands it to Qualcomm's sound chip.
 props['ro.bluetooth.a2dp_offload.supported']='false'
 # Apple silicon runs Linux KVM, not Qualcomm's Gunyah: no protected VMs, so no Trusty
 # security VM (KeyMint and Gatekeeper are the software ones). The stock values make init
 # start the Trusty VM launcher again and again; it aborts each time.
 props['ro.boot.hypervisor.protected_vm.supported']='0'
 props['trusty.security_vm.enabled']='0'
 # Processor shown in Settings > About (the stock values are Qualcomm's). Information only:
 # Play certification uses the product identity, which stays Google's.
 props['ro.soc.manufacturer']='Apple'
 props['ro.soc.model']={'j415':'M2','j313':'M1'}[os.environ.get('INQ_DEVICE','j415')]
 # Default device name on a fresh install: a static overlay on SettingsProvider, built
 # in device/inquiline/j415/overlay/SettingsProviderMac (Bluetooth follows the device name).
 if os.environ.get('GOOGLEBOOK_GUEST_DIR'):
  ov=Path(os.environ['GOOGLEBOOK_GUEST_DIR'])/'overlay'/'SettingsProviderMac.apk'
  if ov.exists():add('overlay/SettingsProviderMac.apk',ov.read_bytes(),'vendor_overlay_file',0o644)
 text=original('build.prop').decode();lines=[l for l in text.splitlines() if l.split('=',1)[0] not in props]
 lines += ['# Mesa VirGL and the virtual buffer allocator.']+[k+'='+v for k,v in props.items()]
 add('build.prop',('\n'.join(lines)+'\n').encode(),'vendor_file',0o600)
 # Label only the emulated GPU's sysfs subtree using Google's existing GPU type.
 contexts=original('etc/selinux/vendor_file_contexts')+b'\n/dev/ttyprintk u:object_r:console_device:s0\n/sys/devices/platform/3f000000\\.pcie/pci0000:00/0000:00:01\\.0(/.*)? u:object_r:sysfs_gpu:s0\n/dev/dri/card[0-9]+ u:object_r:gpu_device:s0\n/sys/devices/platform/soc/206400000\\.gpu(/.*)? u:object_r:sysfs_gpu:s0\n/sys/devices/platform/soc/soc:display-subsystem(/.*)? u:object_r:sysfs_gpu:s0\n/sys/devices/platform/soc/231c00000\\.dcp(/.*)? u:object_r:sysfs_gpu:s0\n'
 # Built-in keyboard: Android reads the HID country code to pick the keyboard layout itself.
 contexts+=b'/sys/devices/platform/soc/[0-9a-f]+\\.fifo/[0-9a-f]+\\.input/[^/]+/country u:object_r:sysfs_touch:s0\n'
 contexts+=b'/vendor/bin/hw/vendor\\.inquiline\\.charge-control u:object_r:hal_inquiline_charge_exec:s0\n/vendor/bin/gbhci u:object_r:inquiline_gbhci_exec:s0\n'
 add('etc/selinux/vendor_file_contexts',contexts,'vendor_configs_file')
 add('etc/init/vm-graphics.rc',b'''# This path is the QEMU virtual GPU only, not host hardware.
on init
    restorecon_recursive /sys/devices/platform/3f000000.pcie/pci0000:00/0000:00:01.0
    restorecon_recursive /sys/devices/platform/soc/206400000.gpu
    restorecon_recursive /sys/devices/platform/soc/soc:display-subsystem
    restorecon_recursive /sys/devices/platform/soc/231c00000.dcp
    restorecon_recursive /dev/dri

''','vendor_configs_file')
