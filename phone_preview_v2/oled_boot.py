#!/usr/bin/env python3
"""Single I2C owner, independent of network and camera service. No power-control writes."""
import argparse, os, time, re, subprocess, ipaddress, threading, stat
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
FRAME=Path('/run/m50-oled/frame.bin')
AP_MARKER=Path('/run/m50-oled/ap-view-opened')
AP_UUID='99361da2-3a10-4dbc-8f72-c22080879ba5'
QR_ROWS=('111111100100101111111', '100000100111001000001', '101110101100101011101', '101110100101001011101', '101110100010101011101', '100000100001001000001', '111111101010101111111', '000000001101000000000', '111011111110111000100', '110010010010000001111', '011110110110110010000', '010000000011000110000', '010010111000110000001', '000000001101001110001', '111111101111111011100', '100000101111011100111', '101110101001011011000', '101110100100100101110', '101110101001010001101', '100000101000011100111', '111111101100110101001')
INIT=(0xAE,0xD5,0x80,0xA8,0x3F,0xD3,0,0x40,0x8D,0x14,0x20,0x00,0xA1,0xC8,0xDA,0x12,0x81,0x7F,0xD9,0xF1,0xDB,0x40,0xA4,0xA6,0x2E,0xAF)

def run(*args):
    try:
        return subprocess.check_output(args,text=True,timeout=.65,stderr=subprocess.DEVNULL).strip()
    except (OSError,subprocess.SubprocessError): return ''

def telemetry():
    flags=re.search(r'0x[0-9a-fA-F]+',run('vcgencmd','get_throttled'))
    flags=int(flags[0],16) if flags else None
    v=re.search(r'EXT5V_V\s+volt\(\d+\)=([0-9.]+)V',run('vcgencmd','pmic_read_adc'))
    v=float(v[1]) if v else None
    p=re.search(r'([0-9.]+)',run('vcgencmd','measure_temp'))
    p=float(p[1]) if p else None
    net='WAIT'
    for row in run('ip','-o','-4','addr','show','scope','global').splitlines():
        try:
            candidate=str(ipaddress.IPv4Interface(row.split()[3]).ip)
            if not ipaddress.IPv4Address(candidate).is_loopback: net=candidate; break
        except (ValueError,IndexError): continue
    cam=any(read_usb(x,'idVendor')=='1409' and read_usb(x,'idProduct')=='8000' for x in Path('/sys/bus/usb/devices').glob('*'))
    app=run('systemctl','is-active','m50-viewfinder.service') or 'WAIT'
    return flags,v,p,net,cam,app

def read_usb(path,name):
    try: return (path/name).read_text().strip().lower()
    except OSError: return ''

def parse_frame(path,now):
    try:
        # Viewfinder file is untrusted; cap reads and validate length/time.
        fd=os.open(path,os.O_RDONLY|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_NONBLOCK',0)|getattr(os,'O_BINARY',0))
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode): return None
            data=os.read(fd,1100)
        finally: os.close(fd)
        stamp,raw=data.split(b'\n',1)
        age=now-float(stamp)
        return raw if 0<=age<=2 and len(raw)==1024 else None
    except (OSError,ValueError,OverflowError): return None

def lines_for(flags,v,p,net,cam,app,uptime):
    low=(flags is not None and bool(flags&1)) or (v is not None and v<4.75)
    weak=(v is not None and v<4.80)
    hist=flags is not None and bool(flags&(1<<16))
    supply='5V '+(f'{v:.2f}V' if v is not None else '--')
    temp=f'  CPU {p:.0f}C' if p is not None else ''
    if flags is None and v is None:
        return True,['POWER UNKNOWN',supply,'CHECKING HEALTH','LINUX IS RUNNING',f'UP {uptime:.0f}s']
    if low:
        return True,['LOW VOLTAGE!',supply,'CHECK USB POWER','RESET IF HALTED','NO FORCED RESET']
    if weak:
        return True,['POWER MARGINAL',supply,'CHECK SUPPLY','UV SEEN' if hist else 'MONITOR',f'UP {uptime:.0f}s']
    if flags is not None and flags&8:
        return True,['THERMAL LIMIT',supply,temp.strip(),'COOL THE PI','NO FORCED RESET']
    return False,[f'LINUX UP {uptime:.0f}s',supply+temp,('USB CAMERA OK' if cam else 'USB CAMERA WAIT'),('APP '+app.upper())[:20],('UV SEEN ' if hist else '')+net]

def raster(lines):
    image=Image.new('1',(128,64),0); d=ImageDraw.Draw(image); font=ImageFont.load_default()
    for i,line in enumerate(lines[:5]):
        # trim only if actual rendered width exceeds panel.
        while d.textlength(line,font=font)>128: line=line[:-1]
        d.text((0,i*12),line,fill=1,font=font)
    return bytes(sum(bool(image.getpixel((x,y*8+b)))<<b for b in range(8)) for y in range(8) for x in range(128))

def qr_eligible(uptime, critical, active, marker):
    return not critical and 0<=uptime<120 and active and not marker

def ap_qr_ready():
    rows=run('/usr/bin/nmcli','-t','-f','UUID,DEVICE','connection','show','--active')
    addrs=run('/usr/sbin/ip','-o','-4','addr','show','dev','wlan0','scope','global')
    return [r for r in rows.splitlines() if r.endswith(':wlan0')]==[AP_UUID+':wlan0'] and any(' 10.47.3.1/24 ' in r+' ' for r in addrs.splitlines())

def opened_marker():
    try:
        fd=os.open(AP_MARKER,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        try:return stat.S_ISREG(os.fstat(fd).st_mode) and os.read(fd,16)==b'opened\n'
        finally:os.close(fd)
    except OSError:return False

def boot_uptime():
    try:return float(Path('/proc/uptime').read_text(encoding="utf-8").split()[0])
    except (OSError,ValueError,IndexError):return 120

def qr_raster():
    # 21x21 Version 1-L, four-module quiet zone, two hardware pixels/module.
    # White quiet field centered in 128x64; black QR modules, no interpolation.
    image=Image.new('1',(128,64),0);d=ImageDraw.Draw(image)
    d.rectangle((35,3,92,60),fill=1)
    for y,row in enumerate(QR_ROWS):
        for x,bit in enumerate(row):
            if bit=='1':d.rectangle((43+2*x,11+2*y,44+2*x,12+2*y),fill=0)
    return bytes(sum(bool(image.getpixel((x,y*8+b)))<<b for b in range(8)) for y in range(8) for x in range(128))

def send(fd, raw):
    os.write(fd,bytes((0,0x21,0,127,0x22,0,7)))
    for i in range(0,1024,128): os.write(fd,b'\x40'+raw[i:i+128])

def main():
    import fcntl
    parser=argparse.ArgumentParser(); parser.add_argument('--bus',type=int,default=1);parser.add_argument('--address',type=lambda x:int(x,0),choices=(0x3c,0x3d),default=0x3c);parser.add_argument('--frame',type=Path,default=FRAME);a=parser.parse_args()
    fixed_qr=qr_raster()
    cache=[(0,(None,None,None,'WAIT',False,'WAIT'),False)]
    def collect():
        while True:
            try: t=telemetry();cache[0]=(time.monotonic(),t,boot_uptime()<120 and not opened_marker() and ap_qr_ready())
            except Exception: pass
            time.sleep(1)
    threading.Thread(target=collect,daemon=True).start()
    while True:
        fd=None
        try:
            fd=os.open(f'/dev/i2c-{a.bus}',os.O_RDWR);fcntl.ioctl(fd,0x0703,a.address);os.write(fd,bytes((0,*INIT)))
            # First pixels immediately, before gathering health data.
            send(fd,raster(['LINUX STARTING','CHECKING POWER','ROOT FS READY','NETWORK WAIT','VIEWFINDER WAIT']))
            last=None
            while True:
                now=time.monotonic()
                stamp,t,ap_ready=cache[0]
                if now-stamp>8: t=(None,None,None,'WAIT',False,'WAIT');ap_ready=False
                uptime=boot_uptime()
                critical,lines=lines_for(*t,uptime)
                if uptime<120 and qr_eligible(uptime,critical,ap_ready,opened_marker()):raw=fixed_qr
                else:
                    raw=None if critical else parse_frame(a.frame,now)
                    if raw is None: raw=raster(lines)
                if raw!=last: send(fd,raw); last=raw
                time.sleep(.20)
        except OSError as e:
            print(f'OLED not available: {e}',flush=True);time.sleep(3)
        finally:
            if fd is not None: os.close(fd)

if __name__=='__main__': main()

