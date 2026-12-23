#!/usr/bin/env python3
"""Wait for the exact NetworkManager AP device; never change networking."""
import subprocess,time,os,sys
AP='99361da2-3a10-4dbc-8f72-c22080879ba5'
HOME='__M50_HOME_UUID__'
NM='/usr/bin/nmcli'
SYSTEMCTL='/usr/bin/systemctl'
NFT='/usr/sbin/nft'
def q(args, timeout=2):
    try:
        p=subprocess.run(args,text=True,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=timeout)
        return p.stdout.strip() if p.returncode==0 else None
    except (OSError,subprocess.SubprocessError):return None
def ready(query):
    state=query([NM,'-g','GENERAL.STATE','device','show','wlan0'])
    code=state.split()[0] if state else ''
    if code not in ('30','100'):return False,'wlan0 absent or not ready'
    if query([NM,'-g','WIFI-PROPERTIES.AP','device','show','wlan0'])!='yes':return False,'AP capability unavailable'
    if code=='100':
        active=query([NM,'-t','-f','UUID,DEVICE','connection','show','--active'])
        if not active or [x for x in active.splitlines() if x.endswith(':wlan0')] not in ([AP+':wlan0'],[HOME+':wlan0']):
            return False,'wlan0 has unapproved active connection'
    for name,table in (('m50-ap-forward-guard.service','m50_ap_guard'),('m50-ap-input-guard.service','m50_ap_input_guard')):
        if query([SYSTEMCTL,'is-active',name])!='active':return False,'mandatory guard inactive'
        if query([NFT,'list','table','inet',table]) is None:return False,'mandatory guard table missing'
    return True,'wlan0 ready and both mandatory guards active'
def wait_ready(query=q,clock=time.monotonic,sleep=time.sleep,limit=45):
    deadline=clock()+limit
    last=None
    while clock()<deadline:
        def bounded(args):
            remaining=deadline-clock()
            return None if remaining<=0 else query(args,min(2,remaining))
        ok,why=ready(bounded)
        if why!=last:print(why,flush=True);last=why
        if ok and clock()<=deadline:return True
        remaining=deadline-clock()
        if remaining>0:sleep(min(1,remaining))
    print('wlan0 readiness deadline expired; bounded systemd retry may follow',flush=True)
    return False
if __name__=='__main__':
    if os.geteuid()!=0:sys.exit('root only')
    sys.exit(0 if wait_ready() else 1)
