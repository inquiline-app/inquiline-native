"""The chip's temperature for Android (thermal service): Google's file for this system names sensors of its own board."""
import json,os
from erofs_metadata import metadata
def config(heat):
 zones,limit=heat['zones'],heat['limit']
 virtual=lambda name,kind,**more:{'Name':name,'Type':kind,'VirtualSensor':True,'Formula':'MAXIMUM','Combination':zones,'Coefficient':[1]*len(zones),'Multiplier':0.001,**more}
 sensors=[{'Name':z,'Type':'UNKNOWN'} for z in zones]+[virtual('VIRTUAL-CPU','CPU')]
 if limit:
  # Apps ask for this one to turn their quality down in time (PowerManager's thermal status and headroom). A Mac reports
  # no temperature of its case; what slows it down is the chip's, so "severe" is where the kernel starts to do that.
  sensors.append(virtual('VIRTUAL-SKIN','SKIN',Offset=0,PollingDelay=10000,PassiveDelay=2000,
   HotThreshold=['NaN','NaN','NaN',limit,'NaN','NaN','NaN'],HotHysteresis=[0,0,0,5,0,0,0],SendCallback=True))
 return json.dumps({'Sensors':sensors},indent=2)+'\n'
def apply(add,original,raw):
 heat=json.loads(os.environ['INQ_HEAT'])
 if not heat['zones']:return
 add('etc/thermal_info_mac.json',config(heat).encode(),'vendor_configs_file')
 # The service does not start if a sensor of its file is missing, so the script that links the kernel's sensors
 # for it names our file only when they are all there.
 n='bin/thermal_symlinks_desktop';m=metadata(raw,'/'+n);b=original(n).decode();last='setprop vendor.thermal.link_ready 1'
 assert b.count(last)==1
 there=' && '.join(f'[ -L /dev/thermal/tz-by-name/{z} ]' for z in heat['zones'])
 add(n,b.replace(last,f'if {there}; then setprop vendor.thermal.config thermal_info_mac.json; fi\n{last}').encode(),m['xattrs']['security.selinux'].decode().split(':')[2],m['mode']&0o7777)
