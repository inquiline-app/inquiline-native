"""Video in hardware: LineageOS's FFmpeg Codec2 service on Aurora's video decoder (apple/avd).

It writes its pictures straight into the buffers Android shows. The service asks the kernel which
codecs this Mac's decoder has, so one list serves every Mac; Android ignores an entry in the XML
whose codec the service does not offer. The encoder is AOSP's V4L2 component on Aurora's apple-ave;
the service offers it only where a stream really starts. Everything else stays with Android's own software codecs."""
from pathlib import Path
import os
SERVICE='android.hardware.media.c2-service-ffmpeg'
# 4K at 60 frames a second, in the 16x16 blocks the list counts in.
RATE=(3840//16)*(2160//16)*60
def codec(name,mime,bitrate):
 return f'''        <MediaCodec name="c2.v4l2.{name}.decoder" type="{mime}">
            <Limit name="size" min="64x64" max="4096x4096" />
            <Limit name="alignment" value="2x2" />
            <Limit name="block-size" value="16x16" />
            <Limit name="block-count" range="1-65536" />
            <Limit name="blocks-per-second" range="1-{RATE}" />
            <Limit name="bitrate" range="1-{bitrate}000000" />
            <Limit name="performance-point-3840x2160" value="60" />
            <Limit name="concurrent-instances" max="16" />
            <Feature name="adaptive-playback" />
        </MediaCodec>
'''
XML='''<?xml version="1.0" encoding="utf-8" ?>
<!-- Apple silicon's video decoder and H.264 encoder. 8-bit video; the rest stays with Android's software codecs. -->
<Included>
    <Decoders>
'''+codec('avc','video/avc',200)+codec('hevc','video/hevc',200)+codec('vp9','video/x-vnd.on2.vp9',200)+codec('av1','video/av01',200)+f'''    </Decoders>
    <Encoders>
        <MediaCodec name="c2.v4l2.avc.encoder" type="video/avc">
            <Limit name="size" min="320x240" max="4096x4096" />
            <Limit name="alignment" value="2x2" />
            <Limit name="block-size" value="16x16" />
            <Limit name="block-count" range="1-{(4096//16)*(2304//16)}" />
            <Limit name="blocks-per-second" range="1-2073600" />
            <Limit name="bitrate" range="100000-50000000" />
            <Limit name="concurrent-instances" max="2" />
            <Feature name="bitrate-modes" value="VBR,CBR" />
        </MediaCodec>
    </Encoders>
</Included>
'''
RC=f'''# In place of the Qualcomm service: Apple silicon's video decoder.
service vendor.media.c2.v4l2 /vendor/bin/hw/{SERVICE}
    class hal
    user mediacodec
    group camera mediadrm drmrpc
    setenv LD_LIBRARY_PATH /vendor/lib64/inquiline-c2:/vendor/lib64
    ioprio rt 4
    task_profiles ProcessCapacityHigh
'''
VINTF='''<manifest version="2.0" type="device">
    <hal format="aidl">
        <name>android.hardware.media.c2</name>
        <version>1</version>
        <fqname>IComponentStore/default</fqname>
    </hal>
</manifest>
'''
def apply(add,original):
 V=Path(os.environ['GOOGLEBOOK_GUEST_DIR'])/'video'
 add('bin/hw/'+SERVICE,(V/SERVICE).read_bytes(),'mediacodec_exec',0o755)
 for f in sorted((V/'lib64').iterdir()):add('lib64/inquiline-c2/'+f.name,f.read_bytes(),'vendor_file',0o644)
 for n in ('default','extended'):
  p=f'android.hardware.media.c2-ffmpeg-{n}-seccomp_policy'
  add('etc/seccomp_policy/'+p,(V/p).read_bytes(),'vendor_configs_file')
 add('etc/init/vendor.qti.media.c2@1.0-service.rc',RC.encode(),'vendor_configs_file')
 add('etc/vintf/manifest/c2_manifest_aidlv2_vendor.xml',VINTF.encode(),'vendor_configs_file')
 add('etc/media_codecs_inquiline.xml',XML.encode(),'vendor_configs_file')
 n='etc/media_codecs_hamoa.xml';b=original(n)
 a=b'    <Include href="media_codecs_google_c2.xml" />';assert b.count(a)==1
 add(n,b.replace(a,b'    <Include href="media_codecs_inquiline.xml" />\n'+a),'vendor_configs_file')
