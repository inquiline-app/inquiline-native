"""Add the graphics stack to the vendor overlay: Aurora Silicon's Mesa, the minigbm allocator, and the generic DRM composer; and what else connects Android to the Mac."""
from pathlib import Path
import hashlib,json,os
R=Path(__file__).resolve().parents[1]
def mac_powerhint(text,cpu):
 # cpu: this Mac's slow and fast cores and their speeds, from its device tree (inqnative/devicetree.py).
 # Google's table is for a Qualcomm chip: a second group of fast cores at cpu8, which the power
 # HAL then tries to write twice a second for ever, a lowest speed above the Mac's own, and a
 # battery saver limit above the Mac's top speed, which limits nothing. Same table, the Mac's
 # cores and speeds, the boost ones too: the HAL writes the first speed of the list as the limit,
 # so a list without them switches boost off. The battery saver keeps Google's share (85%) of the
 # top speed without boost.
 j=json.loads(text);(lcpu,little,ltop),(bcpu,big,btop)=cpu['little'],cpu['big'];top={}
 for n in j['Nodes']:
  if not n['Name'].startswith('CPU'):continue
  isbig='Big' in n['Name'];top[n['Name']]=int(n['Values'][0]);n['Values']=[str(v) for v in reversed(big if isbig else little)]
  path='/sys/devices/system/cpu/cpu%d/cpufreq/'%(bcpu if isbig else lcpu)+(n.get('Path') or n['Paths'][0]).rsplit('/',1)[1]
  if 'Paths' in n:n['Paths']=[path]
  else:n['Path']=path
 for a in j['Actions']:
  if a['Node'] in top:
   sp=big if 'Big' in a['Node'] else little;want=int(a['Value'])/top[a['Node']]*(btop if 'Big' in a['Node'] else ltop)
   a['Value']=str(min(sp,key=lambda v:abs(v-want)))
 return json.dumps(j,indent=4)+'\n'
def apply(add,original):
 GUEST=Path(os.environ['GOOGLEBOOK_GUEST_DIR']);M=GUEST/'mesa-runtime'
 for n in ('lib64/egl/libEGL_aurora.so','lib64/egl/libGLESv1_CM_aurora.so','lib64/egl/libGLESv2_aurora.so','lib64/libgallium_dri.so','lib64/libdrm.so'):
  add(n,(M/Path(n).name).read_bytes(),'same_process_hal_file')
 # Vulkan: loaded by Android's Vulkan loader as vulkan.<ro.hardware.vulkan>.so.
 add('lib64/hw/vulkan.aurora.so',(M/'libvulkan_aurora.so').read_bytes(),'same_process_hal_file')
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
 add('lib64/liblz4.so',(composer/'liblz4.so').read_bytes(),'vendor_file')   # used by the composer, not in Google's vendor
 n='android.hardware.graphics.allocator-service.minigbm';add('bin/hw/'+n,(donor/n).read_bytes(),'hal_graphics_allocator_default_exec',0o755)
 add('lib64/libdropmaster.so',(GUEST/'libdropmaster.so').read_bytes(),'same_process_hal_file')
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
 G=GUEST/'gbnet'
 # Bluetooth: the BCM4387 is driven by the kernel (hci_bcm4377). gbhci bridges its HCI user
 # channel to a pty carrying H4, and the generic HCI-over-serial HAL replaces the Qualcomm one.
 B=GUEST/'gbhci'
 for f in sorted((B/'firmware').glob('*')):add('firmware/brcm/'+f.name,f.read_bytes(),'vendor_firmware_file')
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
 # This Mac's own Apple files, whatever the installer gathered for it: the trackpad's firmware where it
 # needs one, the camera's calibration, this very Mac's light sensor calibration.
 AF=Path(os.environ['GOOGLEBOOK_APPLE_FIRMWARE'])
 for f in sorted(AF.rglob('*')):
  if f.is_file():add('firmware/apple/'+f.relative_to(AF).as_posix(),f.read_bytes(),'vendor_firmware_file')
 for f in sorted((G/'firmware').glob('*')):add('firmware/brcm/'+f.name,f.read_bytes(),'vendor_firmware_file')
 for f in sorted((G/'linux').rglob('*')):      # MacBook Neo's radio: the names the kernel asks for
  if f.is_file():add('firmware/'+f.relative_to(G/'linux').as_posix(),f.read_bytes(),'vendor_firmware_file')
 add('etc/init/macbook.rc',b'''# The Qualcomm Wi-Fi HAL switches its driver on by writing to /dev/wlan; brcmfmac needs no switch.
on early-boot
    symlink /dev/null /dev/wlan

# Our kernel has no ashmem driver: use memfd for all Android shared memory (libcutils switch).
on early-init
    setprop sys.use_memfd true
    # Bluetooth sound: the stock image switches every codec but SBC off. Android encodes these itself;
    # the values are its standard order (AOSP Bluetooth config.xml, a2dp_source_codec_priority_*).
    setprop bluetooth.a2dp.source.aac_priority.config 2001
    setprop bluetooth.a2dp.source.aptx_priority.config 3001
    setprop bluetooth.a2dp.source.aptx_hd_priority.config 4001
    setprop bluetooth.a2dp.source.ldac_priority.config 5001

''','vendor_configs_file')
 # Power HAL: Qualcomm's 'walt' governor does not exist here; its default (and the return
 # from FIXED_PERFORMANCE) must be the kernel's schedutil, or the CPUs stay at full speed.
 ph=original('etc/powerhint.json').decode()
 assert ph.count('"walt"')==1
 add('etc/powerhint.json',mac_powerhint(ph.replace('"walt"','"schedutil"'),json.loads(os.environ['INQ_CPU'])).encode(),'vendor_configs_file',0o644)
 # Charge limit: Android sends it to IDesktopPowerChargeControl. Our HAL
 # (device/inquiline/j415/charge, built in AOSP) sets the Mac SMC limit; the stock Qualcomm
 # one, which drives nodes this Mac does not have, is switched off.
 CH=GUEST/'power'
 add('bin/hw/vendor.inquiline.charge-control',(CH/'vendor.inquiline.charge-control').read_bytes(),'hal_inquiline_charge_exec',0o755)
 add('etc/init/vendor.inquiline.charge-control.rc',(CH/'vendor.inquiline.charge-control.rc').read_bytes(),'vendor_configs_file')
 add('etc/vintf/manifest/vendor.inquiline.charge-control.xml',(CH/'vendor.inquiline.charge-control.xml').read_bytes(),'vendor_configs_file')
 add('etc/init/hal_desktop_charge_control_qcom.rc',b'# Qualcomm charge control: not on this Mac (see vendor.inquiline.charge-control.rc).\n','vendor_configs_file')
 add('etc/vintf/manifest/com.android.desktop.power.charge_control.qcom.xml',b'<manifest version="9.0" type="device"/>\n','vendor_configs_file')
 # A Mac without a lid: Android takes "no lid switch" for a shut lid, and then mutes Bluetooth sound
 # and ignores wake locks. inq-lid asks the Mac's own power/lid device; it leaves if there is a lid.
 add('bin/inq-lid',(GUEST/'lid'/'inq-lid').read_bytes(),'inquiline_lid_exec',0o755)
 add('etc/init/inq-lid.rc',b'''service vendor.inq-lid /vendor/bin/inq-lid
    class core
    user uhid
    group uhid input
    oneshot
''','vendor_configs_file')
 # Recorder: Android's and the kernel's messages, compressed, in the unused recovery_a partition, the newest
 # over the oldest. macOS reads them there when Android does not start any more. Nothing leaves the Mac.
 add('bin/inq-recorder',(GUEST/'recorder'/'inq-recorder').read_bytes(),'inquiline_recorder_exec',0o755)
 quiet=b'    setenv INQ_QUIET 1\n' if os.environ.get('INQ_QUIET') else b''       # no detailed messages of the drivers
 add('etc/init/inq-recorder.rc',b'''service vendor.inq-recorder /vendor/bin/inq-recorder /dev/block/by-name/recovery_a
'''+quiet+b'''    user root
    group root log
    capabilities SYSLOG
    task_profiles ServiceCapacityLow
    disabled

on post-fs
    start vendor.inq-recorder
''','vendor_configs_file')
 # App: the Mac app's window in Android (restart to macOS, report a problem, sponsor), with the domain of an
 # ordinary app. Its helper reads the recorder's partition and restarts the Mac; only this app reaches it.
 APP=GUEST/'app';kit=R.parent/'version.json'
 # Android remembers what it read of a built-in app by its path and date, and every date here is the same:
 # a new build gets a new folder, or Android would go on with the old one's permissions.
 apk=(APP/'InquilineNative.apk').read_bytes()
 add('app/InquilineNative-'+hashlib.sha256(apk).hexdigest()[:8]+'/InquilineNative.apk',apk,'vendor_app_file',0o644)
 add('bin/inq-app-helper',(APP/'inq-app-helper').read_bytes(),'inquiline_app_helper_exec',0o755)
 add('etc/inquiline-version',(json.loads(kit.read_text()).get('version','') if kit.exists() else '').encode()+b'\n','vendor_configs_file',0o644)
 add('etc/init/inq-app-helper.rc',b'''service vendor.inq-app-helper /vendor/bin/inq-app-helper /dev/block/by-name/recovery_a /vendor/etc/inquiline-version
    class main
    user root
    group root
    capabilities
    socket inq-app stream 0666 root root
    task_profiles ServiceCapacityLow
''','vendor_configs_file')
 signers=original('etc/selinux/vendor_mac_permissions.xml');assert signers.count(b'</policy>')==1
 add('etc/selinux/vendor_mac_permissions.xml',signers.replace(b'</policy>',b'<signer signature="'+(APP/'signer.hex').read_bytes().strip()+b'"><seinfo value="inquiline"/></signer></policy>'),'vendor_configs_file')
 add('etc/selinux/vendor_seapp_contexts',original('etc/selinux/vendor_seapp_contexts').rstrip(b'\n')+b'\nuser=_app seinfo=inquiline name=org.inquiline.android domain=inquiline_app type=app_data_file levelFrom=all\n','vendor_configs_file')
 # Speakers: Aurora Silicon's speakerguardd holds them (boot/speaker). This Mac's description comes
 # from the installer (inqnative/speaker.py); without one the speakers stay off, the rest works.
 # mic.bin is the built-in microphones', for libmacmic. off.txt says why one of them is missing.
 SPK=GUEST/'speaker'
 for n in ('inq-speakerguard','speakerguardd'):
  add('bin/'+n,(SPK/n).read_bytes(),'inquiline_speaker_exec',0o755)
 for n in ('params.bin','wiring.conf','mic.bin','off.txt'):
  if (SPK/n).exists():add('etc/speakerguardd/'+n,(SPK/n).read_bytes(),'vendor_configs_file',0o644)
 add('etc/init/inq-speakerguard.rc',b'''service vendor.inq-speakerguard /vendor/bin/inq-speakerguard
    user root
    group root audio readproc
    capabilities SYS_ADMIN SYS_NICE IPC_LOCK CHOWN FOWNER
    rlimit rtprio 99 99
    rlimit memlock unlimited unlimited
    disabled

on post-fs-data
    mkdir /dev/speakerguardd 0755 root root
    mkdir /data/vendor/speakerguardd 0700 root root
    start vendor.inq-speakerguard
''','vendor_configs_file')
 # Camera: AOSP's V4L2 camera provider (aosp-patches/camera-hal.patch, camera.sh) serves the
 # built-in camera (the kernel's apple-isp driver). Google's own provider stays for USB cameras.
 CAM=GUEST/'camera'
 add('bin/hw/vendor.inquiline.camera-provider',(CAM/'vendor.inquiline.camera-provider').read_bytes(),'hal_camera_default_exec',0o755)
 for f in sorted((CAM/'lib64').iterdir()):add('lib64/'+f.name,f.read_bytes(),'vendor_file',0o644)
 add('etc/init/vendor.inquiline.camera-provider.rc',(CAM/'vendor.inquiline.camera-provider.rc').read_bytes(),'vendor_configs_file')
 add('etc/vintf/manifest/vendor.inquiline.camera-provider.xml',(CAM/'vendor.inquiline.camera-provider.xml').read_bytes(),'vendor_configs_file')
 add('etc/external_camera_config.xml',(CAM/'external_camera_config.xml').read_bytes(),'vendor_configs_file')
 # Sensors: our sub-HAL (device/inquiline/j415/sensors, built in AOSP) serves the Mac's
 # ambient light sensor to Android's sensors multihal (display and keyboard brightness).
 add('lib64/sensors.inquiline.so',(GUEST/'sensors/sensors.inquiline.so').read_bytes(),'vendor_file',0o644)
 hc=original('etc/sensors/hals.conf').decode()
 if 'sensors.inquiline.so' not in hc: hc=hc.rstrip('\n')+'\nsensors.inquiline.so\n'
 # sensors.qsh.so is Qualcomm's sensor hub sub-HAL. With no Qualcomm DSP it retries its
 # connection for ~24 s, and Android's sensor service, and with it the window manager,
 # waits for that on every boot. A Mac has no Qualcomm sensors: leave it out.
 hc=''.join(l for l in hc.splitlines(True) if l.strip()!='sensors.qsh.so')
 add('etc/sensors/hals.conf',hc.encode(),'vendor_configs_file',0o644)
 props={'ro.hardware.egl':'aurora','ro.hardware.vulkan':'aurora','ro.hwui.use_vulkan':'true','debug.renderengine.backend':'skiavkthreaded','debug.renderengine.vulkan':'true','debug.renderengine.graphite_desktop_optin':'false','debug.hwui.renderer':'skiavk','ro.gfx.angle.supported':'false','ro.vendor.hwcomposer.mode':'client','ro.surface_flinger.has_wide_color_display':'false','ro.surface_flinger.has_HDR_display':'false'}
 props['ro.vendor.hwc.drop_drm_master']='0'
 # Take the built-in screen over as it is, lit. Turning it off and on again right away at the
 # start leaves Apple's display controller dark.
 props['vendor.hwc.drm.skip_internal_display_reset']='1'
 # Copy protection (HDCP) on a connected screen: when an app asks for it, not each time a screen is
 # plugged in. A screen that refuses it is asked again and again and can go dark for a moment.
 props['vendor.hwc.drm.enable_hdcp_on_hotplug']='0'
 # When Android starts to draw a frame, counted from the screen's refresh. Apple's display controller
 # reports the frame before as shown up to 2.5 ms after the refresh on an external display; asked
 # after 1 ms, Android's own value, it still counts as on its way, and every other frame is skipped.
 props['ro.surface_flinger.vsync_sf_event_phase_offset_ns']='3500000'
 # An external display counts as secure, as on Android before 17. Android 17 hides every window
 # marked secure, its own password pages too, on a display without HDCP, which needs the Secure
 # Enclave's driver; that one writes to macOS's own store and stays out.
 props['vendor.hwc.drm.force_hdcp_level']='0'
 # Audio HAL: ALSA ring of 8 x 1024 frames, twice the 4096-frame HAL buffer, so a late reader
 # or writer has one buffer of slack instead of overrunning (capture dropouts heard as crackle).
 props['ro.hardware.audio.tinyalsa.period_count']='8'
 props['ro.hardware.audio.tinyalsa.period_size_multiplier']='2'
 # Apple's display controller takes one plane here: every overlay-plane test commit fails
 # (Test-only ret=-22) and the frame falls back to client composition anyway. Skip the tests.
 props['ro.vendor.hwc.use_overlay_planes']='0'
 # Bluetooth sound is encoded by Android itself; the stock value hands it to Qualcomm's sound chip.
 props['ro.bluetooth.a2dp_offload.supported']='false'
 # Bluetooth LE: once connected, Android slows every link to 30-50 ms. A mouse then moves
 # at 22 steps a second until it asks for its own rate, half a minute later. Keep 15 ms,
 # what the link starts with; a device that asks for another rate still gets it.
 props['bluetooth.core.le.min_connection_interval_relaxed']='12'
 props['bluetooth.core.le.max_connection_interval_relaxed']='12'
 # Headset microphone: the Mac's Bluetooth chip answers the newer call setup command with the
 # older command's number, and Android's Bluetooth aborts on the mismatch. Use the older command.
 props['bluetooth.sco.disable_enhanced_connection']='true'
 # Apple silicon runs Linux KVM, not Qualcomm's Gunyah: no protected VMs, so no Trusty
 # security VM (KeyMint and Gatekeeper are the software ones). The stock values make init
 # start the Trusty VM launcher again and again; it aborts each time.
 props['ro.boot.hypervisor.protected_vm.supported']='0'
 props['trusty.security_vm.enabled']='0'
 # Processor shown in Settings > About (the stock values are Qualcomm's). Information only:
 # Play certification uses the product identity, which stays Google's.
 props['ro.soc.manufacturer']='Apple'
 props['ro.soc.model']=os.environ.get('INQ_CHIP','M2')
 # Default device name on a fresh install: a static overlay on SettingsProvider, built
 # in device/inquiline/j415/overlay/SettingsProviderMac (Bluetooth follows the device name).
 add('overlay/SettingsProviderMac.apk',(GUEST/'overlay/SettingsProviderMac.apk').read_bytes(),'vendor_overlay_file',0o644)
 # Sound goes to a connected screen that takes sound (config_deprioritizeHdmiAudioDefault).
 add('overlay/FrameworkMac.apk',(GUEST/'overlay/FrameworkMac.apk').read_bytes(),'vendor_overlay_file',0o644)
 # A Mac without a battery: no battery icon in the status bar, which would say 0 %.
 if not os.environ['INQ_BATTERY']:add('overlay/SystemUIMacNoBattery.apk',(GUEST/'overlay/SystemUIMacNoBattery.apk').read_bytes(),'vendor_overlay_file',0o644)
 if not os.environ['INQ_BATTERY']:add('overlay/SetupWizardMacNoBattery.apk',(GUEST/'overlay/SetupWizardMacNoBattery.apk').read_bytes(),'vendor_overlay_file',0o644)
 # What this Mac's processor draws at each speed, for the battery use of each app in Settings. Google's file is for its own laptop.
 if os.environ['INQ_POWER']:add('overlay/PowerMac.apk',(GUEST/'overlay/power'/(os.environ['INQ_POWER']+'.apk')).read_bytes(),'vendor_overlay_file',0o644)
 text=original('build.prop').decode();lines=[l for l in text.splitlines() if l.split('=',1)[0] not in props]
 lines += ['# This Mac.']+[k+'='+v for k,v in props.items()]
 add('build.prop',('\n'.join(lines)+'\n').encode(),'vendor_file',0o600)
 contexts=original('etc/selinux/vendor_file_contexts')+b'\n/dev/dri/card[0-9]+ u:object_r:gpu_device:s0\n'
 contexts+=b'/vendor/bin/hw/vendor\\.inquiline\\.charge-control u:object_r:hal_inquiline_charge_exec:s0\n/vendor/bin/gbhci u:object_r:inquiline_gbhci_exec:s0\n/vendor/bin/inq-lid u:object_r:inquiline_lid_exec:s0\n/vendor/bin/inq-recorder u:object_r:inquiline_recorder_exec:s0\n/vendor/bin/inq-app-helper u:object_r:inquiline_app_helper_exec:s0\n/dev/socket/inq-app u:object_r:inquiline_app_socket:s0\n/dev/block/by-name/recovery_a u:object_r:recovery_block_device:s0\n/vendor/bin/(inq-speakerguard|speakerguardd) u:object_r:inquiline_speaker_exec:s0\n/dev/speakerguardd(/.*)? u:object_r:inquiline_speaker_run:s0\n'
 add('etc/selinux/vendor_file_contexts',contexts,'vendor_configs_file')
