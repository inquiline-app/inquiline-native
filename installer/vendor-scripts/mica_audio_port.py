"""Android's sound: our build of AOSP's audio APEX, with its matching configuration."""
from pathlib import Path
import math,os
R=Path(__file__).resolve().parents[1]
MAC=Path(os.environ['GOOGLEBOOK_GUEST_DIR'])/'audio'
def speaker_curve(tables,lowest):
 """Android's speaker volume steps on this Mac's own volume law, as Aurora reads it from the Mac's tuning:
 dB = lowest * (1 - sqrt(position)), or cubic where the tuning states no range (0)."""
 mb=lambda x:round(100*(lowest*(1-math.sqrt(x/100)) if lowest<0 else 60*math.log10(x/100)))
 xs=(1,2,4,6,9,13,16,20,25,30,36,42,49,56,64,72,81,90,100)
 for name,first in (('DEFAULT_DEVICE_CATEGORY_SPEAKER_VOLUME_CURVE',''),('DEFAULT_NON_MUTABLE_SPEAKER_VOLUME_CURVE',f'        <point>0,{mb(1)}</point>\n')):
  a=tables.index(f'<reference name="{name}">');a=tables.index('        <point>',a);z=tables.index('    </reference>',a)
  tables=tables[:a]+first+''.join(f'        <point>{x},{mb(x)}</point>\n' for x in xs)+tables[z:]
 return tables
def without_builtin_mic(policy):
 """The same policy for a Mac that has no microphone of its own (Mac mini, Mac Studio): Android would
 otherwise keep opening one that is not there. A headset's microphone stays."""
 port=policy.index('        <devicePort tagName="Built-In Mic"');end=policy.index('</devicePort>\n',port)+len('</devicePort>\n')
 policy=policy[:port]+policy[end:]
 for text in ('        <item>Built-In Mic</item>\n','Built-In Mic,'):
  assert policy.count(text)==1,text
  policy=policy.replace(text,'')
 return policy
def apply(add,original):
 # AOSP's audio APEX, with libmacspk.so and libmacmic.so (Aurora Silicon's speaker and microphone
 # chains) and libsndcardparser.so, which gives tinyalsa the Mac's own card. Sources and build: boot/speaker.
 add('apex/com.android.hardware.audio.apex',(MAC/'com.android.hardware.audio.apex').read_bytes(),'vendor_apex_file')
 # The new official APEX owns this interface; remove the duplicate declaration.
 add('etc/vintf/manifest/bluetooth_audio.xml',b'<manifest version="1.0" type="device"/>\n','vendor_configs_file')
 # AOSP's USB sound module (headsets, DACs, microphones) is in that APEX, but AOSP leaves its declaration
 # to the device that lists the module in its policy, as ours does.
 add('etc/vintf/manifest/audio_usb.xml',b'<manifest version="1.0" type="device">\n  <hal format="aidl">\n    <name>android.hardware.audio.core</name>\n    <version>5</version>\n    <fqname>IModule/usb</fqname>\n  </hal>\n</manifest>\n','vendor_configs_file')
 # No Qualcomm hotword DSP exists here. An advertised but absent AIDL
 # sound-trigger service makes system_server wait forever (it trips the watchdog).
 add('etc/vintf/manifest/soundtrigger.qti.xml',b'<manifest version="1.0" type="device"/>\n','vendor_configs_file')
 # Google's own list of sound effects for this system, under the name AOSP's effects service reads.
 add('etc/audio_effects_config.xml',original('etc/audio_effects.xml'),'vendor_configs_file')
 names=['audio_policy_configuration.xml','audio_policy_volumes.xml','default_volume_tables.xml','bluetooth_with_le_audio_policy_configuration_7_0.xml','primary_audio_policy_configuration.xml','r_submix_audio_policy_configuration.xml','surround_sound_configuration_5_0.xml','usb_audio_policy_configuration.xml']
 for n in names:
  # Ours: speakers via the card 1 plugin, headphones on the jack codec (card 0 device 0).
  p=MAC/'primary_audio_policy_configuration.mac.xml' if n=='primary_audio_policy_configuration.xml' else R/'artifacts/cuttlefish-audio-config'/n
  b=p.read_bytes();assert b.startswith(b'<?xml') or b.startswith(b'<!--'),n
  w=MAC.parent/'speaker/wiring.conf'
  if n=='primary_audio_policy_configuration.xml' and not (MAC.parent/'speaker/mic.bin').exists():
   b=without_builtin_mic(b.decode()).encode()
  if n=='default_volume_tables.xml' and w.exists():
   v=[l[7:] for l in w.read_text().splitlines() if l.startswith('volume=')]
   if v:b=speaker_curve(b.decode(),float(v[0])).encode()
  add('etc/'+n,b,'vendor_configs_file')
