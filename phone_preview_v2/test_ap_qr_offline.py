import ast,ipaddress,threading,time,subprocess,os
from pathlib import Path
import tempfile,runpy
d=Path(__file__).parent
tree=ast.parse((d/'viewfinder.py').read_text(encoding='utf-8'))
names={'AP_UUID','AP_BIND','AP_ORIGIN','AP_MARKER','AP_CACHE_LOCK','AP_CACHE','AP_MARKED'}
nodes=[n for n in tree.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id in names for t in n.targets) or isinstance(n,ast.FunctionDef) and n.name in ('ap_active','ap_active_query','ap_client_context','mark_ap_view')]
exec(compile(ast.Module(body=nodes,type_ignores=[]),'viewfinder tests','exec'))
h={'Host':'10.47.3.1:8080','X-M50-AP':'1'}
f=ap_client_context;L=('10.47.3.1',8080);yes=lambda:True;no=lambda:False
tests=[
 (True,L,'10.47.3.2',h,yes,True),
 (True,L,'10.47.3.254',{**h,'Origin':'http://10.47.3.1:8080','Sec-Fetch-Site':'same-origin'},yes,True),
 (False,L,'10.47.3.2',h,yes,False),
 (True,('0.0.0.0',8080),'10.47.3.2',h,yes,False),
 (True,('192.168.50.10',8080),'10.47.3.2',h,yes,False),
 (True,L,'10.47.3.1',h,yes,False),(True,L,'10.47.3.0',h,yes,False),(True,L,'10.47.3.255',h,yes,False),
 (True,L,'169.254.82.155',h,yes,False),(True,L,'127.0.0.1',h,yes,False),
 (True,L,'10.47.3.2',{'Host':h['Host']},yes,False),
 (True,L,'10.47.3.2',{**h,'Host':'evil.example'},yes,False),
 (True,L,'10.47.3.2',{**h,'Origin':'https://evil.example'},yes,False),
 (True,L,'10.47.3.2',{**h,'Sec-Fetch-Site':'cross-site'},yes,False),
 (True,L,'10.47.3.2',h,no,False)]
for i,(*args,want) in enumerate(tests):assert f(*args)==want,i
# test cache one query per ttl, negative on refresh
count=[0]
def ap_active_query():count[0]+=1;return count[0]==1
AP_CACHE=(0.0,False)
assert ap_active() and ap_active() and count[0]==1
AP_CACHE=(0.0,True);assert not ap_active() and count[0]==2
m=runpy.run_path(str(d/'oled_boot.py'))
g=m['qr_eligible']; assert g(0,False,True,False) and g(119.9,False,True,False)
assert not g(120,False,True,False) and not g(10,True,True,False) and not g(10,False,False,False) and not g(10,False,True,True)
raw=m['qr_raster']();assert len(raw)==1024
from PIL import Image
im=Image.new('1',(128,64));im.putdata([255*((raw[(y//8)*128+x]>>(y%8))&1) for y in range(64) for x in range(128)])
im.save(d/'oled_actual128x64.png')
assert im.crop((35,3,93,61)).tobytes()==Image.open(d/'qr58.png').tobytes()
print('15 AP source/bind/host/origin/headers/UUID fixtures, cache expiry, 6 QR gating fixtures and exact OLED raster matched')
