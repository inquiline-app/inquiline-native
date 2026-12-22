# kitcheck.py RAW OUTER_GPT_JSON VENDOR CORE: is VENDOR byte-identical to vendor_a in ASUS's image?
import json,sys
sys.path.insert(0,sys.argv[4])
from inqnative import lp
base,end=json.loads(open(sys.argv[2]).read())['super']
f=open(sys.argv[1],'rb');f.seek(base);parts=lp.parse(f.read(1<<20))
(o,l),=parts['vendor_a'];v=open(sys.argv[3],'rb').read()
f.seek(base+o);img=f.read(len(v))
print('MATCHES_IMAGE' if img==v else 'DIFFERS_FROM_IMAGE',o,l,len(v))
