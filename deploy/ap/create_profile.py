#!/usr/bin/env python3
import os,secrets,sys
p=sys.argv[1]
text=f"""[connection]
id=m50-portable-ap
uuid=99361da2-3a10-4dbc-8f72-c22080879ba5
type=wifi
interface-name=wlan0
autoconnect=false
autoconnect-priority=100

[wifi]
mode=ap
ssid=M50-Camera
band=bg

[wifi-security]
key-mgmt=wpa-psk
proto=rsn;
pairwise=ccmp;
group=ccmp;
wps-method=1
psk={secrets.token_urlsafe(18)}

[ipv4]
method=shared
address1=10.47.3.1/24
never-default=true

[ipv6]
method=disabled
"""
fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
with os.fdopen(fd,'w',newline='\n') as f:f.write(text)
