#!/bin/bash
# gb/sign-release.sh: sign our two vendor APEXes with our own release keys (never the public
# AOSP test keys). Keys stay in gb/keys on this machine; they are not part of the kit.
#   audio      payload already signed with our macbook_apex.pem: only the container is re-signed
#   gatekeeper payload and container
set -e
umask 077
GB=/home/builder/gb; K=$GB/keys; A=/home/builder/aosp17/out/host/linux-x86/bin
export PATH=/home/builder/aosp17/prebuilts/jdk/jdk21/linux-x86/bin:$A:$PATH
AUD=$GB/src/work/guest/audio/com.android.hardware.audio.apex
GK=$(realpath $GB/src/work/ws/artifacts/security-port-review/com.android.hardware.gatekeeper.nonsecure.apex)
ALIGN=$GB/src/work/guest/audio/src/align.py
mkdir -p $K; T=$(mktemp -d); trap 'rm -rf $T' EXIT
[ -f $K/gatekeeper_apex.pem ] || openssl genrsa -out $K/gatekeeper_apex.pem 4096 2>/dev/null
if [ ! -f $K/container.pk8 ]; then
  openssl req -x509 -newkey rsa:4096 -nodes -sha256 -days 10950 -subj "/CN=Inquiline Native" -keyout $K/container.pem -out $K/container.x509.pem 2>/dev/null
  openssl pkcs8 -topk8 -inform PEM -outform DER -nocrypt -in $K/container.pem -out $K/container.pk8
fi
container() { # <dir> <out>
  ( cd $1; rm -rf META-INF; zip -q -0 -X $T/u.apex apex_payload.img resources.arsc; zip -q -X -r $T/u.apex $(ls | grep -vxE "apex_payload.img|resources.arsc") )
  python3 $ALIGN $T/u.apex $T/al.apex
  apksigner sign --key $K/container.pk8 --cert $K/container.x509.pem --min-sdk-version 33 --v1-signing-enabled false --v2-signing-enabled true --v3-signing-enabled true --alignment-preserved --out $2 $T/al.apex
  rm -f $T/u.apex $T/al.apex $2.idsig
}
mkdir $T/a $T/g
( cd $T/a; unzip -q $AUD ); ( cd $T/g; unzip -q $GK )
sha256sum $T/a/apex_payload.img > $T/a.sum; container $T/a $T/audio.apex
P=$T/g/apex_payload.img; avbtool info_image --image $P > $T/info
SALT=$(awk '/Salt:/{print $2}' $T/info); KEYNAME=$(sed -n "s/.*Prop: apex.key -> '\(.*\)'.*/\1/p" $T/info); OLD=$(avbtool print_partition_digests --image $P 2>/dev/null || true)
grep -E "Image size|Algorithm|Salt|apex.key|Root Digest|FEC" $T/info
avbtool erase_footer --image $P
avbtool add_hashtree_footer --do_not_generate_fec --algorithm SHA256_RSA4096 --hash_algorithm sha256 --salt $SALT --prop "apex.key:$KEYNAME" --key $K/gatekeeper_apex.pem --image $P
avbtool extract_public_key --key $K/gatekeeper_apex.pem --output $T/g/apex_pubkey
avbtool verify_image --image $P --key $T/g/apex_pubkey 2>/dev/null || avbtool verify_image --image $P --key $K/gatekeeper_apex.pem
echo "--- after"; avbtool info_image --image $P | grep -E "Image size|Algorithm|Salt|apex.key|Root Digest|FEC"
container $T/g $T/gk.apex
mkdir $T/v; ( cd $T/v; unzip -q $T/audio.apex apex_payload.img; sha256sum apex_payload.img; cut -c1-64 $T/a.sum )
for f in $T/audio.apex $T/gk.apex; do apksigner verify --print-certs --min-sdk-version 35 $f | grep -m1 DN; python3 - $f <<'PY'
import zipfile,sys,struct
f=sys.argv[1]; z=zipfile.ZipFile(f); i=z.getinfo('apex_payload.img'); d=open(f,'rb'); d.seek(i.header_offset+26); n,e=struct.unpack('<HH',d.read(4)); o=i.header_offset+30+n+e
print('payload offset',o,'aligned' if o%4096==0 else 'NOT ALIGNED','stored' if i.compress_type==0 else 'COMPRESSED'); assert o%4096==0 and i.compress_type==0
PY
done
umask 022; install -m 644 $T/audio.apex $AUD; install -m 644 $T/gk.apex $GK; ls -la $AUD $GK $K; echo SIGNED_RELEASE
