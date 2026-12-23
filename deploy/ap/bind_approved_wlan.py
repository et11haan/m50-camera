#!/usr/bin/env python3
"""Strict WiFi-only authenticated app launcher; never bind wildcard or eth0."""
import ipaddress,os,subprocess,sys,time
HOME='__M50_HOME_UUID__'
AP='99361da2-3a10-4dbc-8f72-c22080879ba5'
RFC1918=tuple(ipaddress.ip_network(s) for s in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16'))
def q(*argv):
    return subprocess.check_output(argv,text=True,stderr=subprocess.DEVNULL,timeout=3)
def select(active,addresses):
    matches=[v.split(':',1)[0] for v in active.splitlines() if v in (HOME+':wlan0',AP+':wlan0')]
    if len(matches)!=1:return None
    ips=[]
    for line in addresses.splitlines():
        p=line.split()
        if len(p)<4 or p[2]!='inet' or p[1]!='wlan0':continue
        try:
            addr=ipaddress.IPv4Interface(p[3]).ip
            if any(addr in n for n in RFC1918):ips.append(addr)
        except ValueError:pass
    if len(ips)!=1:return None
    return str(ips[0]) if matches[0]==HOME or str(ips[0])=='10.47.3.1' else None
def resolve():
    try:return select(q('/usr/bin/nmcli','-t','-f','UUID,DEVICE','connection','show','--active'),q('/usr/sbin/ip','-o','-4','addr','show','dev','wlan0','scope','global'))
    except (OSError,subprocess.SubprocessError):return None
def camera():
    try:return subprocess.run(['/usr/bin/lsusb','-d','1409:8000'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=3).returncode==0
    except (OSError,subprocess.SubprocessError):return False
if __name__=='__main__':
    if sys.argv[1:]==['--wait']:
        end=time.monotonic()+40
        while time.monotonic()<end:
            if resolve() and camera():sys.exit(0)
            time.sleep(2)
        sys.exit('No approved WLAN and/or IDS; no listener')
    if sys.argv[1:]!=['--launch']:sys.exit('Use --wait or --launch')
    ip=resolve()
    if not ip or not camera():sys.exit('No approved WLAN and/or IDS; no listener')
    argv=['/usr/bin/python3','-u','viewfinder.py','--bind',ip,'--port','8080','--preset','fast','--fps','12','--quality','62','--exposure','32','--gain','37','--key-file','/home/__M50_PI_USER__/m50-preview/viewfinder.key','--low-power','--linear-gain-model','U3-300xSE-M','--demand-preview','--oled','--oled-frame-file','/run/m50-oled/frame.bin']
    if ip=="10.47.3.1" and (AP+":wlan0") in q("/usr/bin/nmcli","-t","-f","UUID,DEVICE","connection","show","--active").splitlines():argv.append("--ap-trust")
    os.execv(argv[0],argv)
