"""Official Cuttlefish audio APEX and its matching virtual-device configuration."""
from pathlib import Path
import subprocess
R=Path(__file__).resolve().parents[1]
import os
MAC=Path(os.environ['GOOGLEBOOK_GUEST_DIR'])/'audio' if os.environ.get('GOOGLEBOOK_GUEST_DIR') else None
def apply(add):
 p=R/'artifacts/security-port-review/com.android.hardware.audio.apex'
 # MacBook build of the same APEX: adds the libmacspk.so speaker plugin (asahi-audio DSP to the
 # six speaker amps) and libsndcardparser.so, which maps tinyalsa card 1 to it. Sources and
 # repack steps: guest/audio/src.
 if MAC and (MAC/'com.android.hardware.audio.apex').exists():
  p=MAC/'com.android.hardware.audio.apex'
 add('apex/com.android.hardware.audio.apex',p.read_bytes(),'vendor_apex_file')
 # The new official APEX owns this interface; remove the duplicate declaration.
 add('etc/vintf/manifest/bluetooth_audio.xml',b'<manifest version="1.0" type="device"/>\n','vendor_configs_file')
 # No Qualcomm hotword DSP exists in the VM. An advertised but absent AIDL
 # sound-trigger service makes system_server wait forever (it trips the watchdog).
 add('etc/vintf/manifest/soundtrigger.qti.xml',b'<manifest version="1.0" type="device"/>\n','vendor_configs_file')
 names=['audio_effects.xml','audio_effects_config.xml','audio_policy_configuration.xml','audio_policy_volumes.xml','default_volume_tables.xml','bluetooth_with_le_audio_policy_configuration_7_0.xml','primary_audio_policy_configuration.xml','r_submix_audio_policy_configuration.xml','surround_sound_configuration_5_0.xml','usb_audio_policy_configuration.xml']
 for n in names:
  b=(R/'artifacts/cuttlefish-audio-config'/n).read_bytes();assert b.startswith(b'<?xml') or b.startswith(b'<!--'),n
  # MacBook: speakers via the card 1 plugin, headphones on the jack codec (card 0 device 0).
  if n=='primary_audio_policy_configuration.xml' and MAC and (MAC/'primary_audio_policy_configuration.mac.xml').exists():
   b=(MAC/'primary_audio_policy_configuration.mac.xml').read_bytes()
  add('etc/'+n,b,'vendor_configs_file')
