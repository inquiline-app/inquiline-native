#!/usr/bin/env python3
# pkgcheck.py FOLDER: every APK/APEX we add must pass the rules Android applies when it reads a
# package for the first time (fresh install): resources.arsc stored uncompressed and 4-byte aligned,
# apex_payload.img stored and page aligned, an APK signing block (v2 or newer).
import os,struct,sys,zipfile
bad=n=0
for r,_,fs in os.walk(sys.argv[1]):
    for f in fs:
        if not f.endswith(('.apk','.apex')): continue
        p=os.path.join(r,f);d=open(p,'rb').read();z=zipfile.ZipFile(p);n+=1;e=[]
        for i in z.infolist():
            a={'resources.arsc':4,'apex_payload.img':4096}.get(i.filename)
            if not a: continue
            x,y=struct.unpack_from('<HH',d,i.header_offset+26);o=i.header_offset+30+x+y
            if i.compress_type: e.append(i.filename+' is compressed')
            elif o%a: e.append(i.filename+' is not aligned')
        if d[z.start_dir-16:z.start_dir]!=b'APK Sig Block 42': e.append('no v2+ signature')
        print('BAD' if e else 'ok ',os.path.relpath(p,sys.argv[1]),*e);bad+=bool(e)
sys.exit(1 if bad or not n else 0)
