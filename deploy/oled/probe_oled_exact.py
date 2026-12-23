#!/usr/bin/env python3
"""Exact-address OLED ACK diagnostic; metadata only unless --quick is explicit.
SMBus Quick Write is address-only (no register or payload bytes). Never force
an address claimed by a kernel driver; don't fall back to data writes.
"""
import argparse, ctypes as C, errno, fcntl, os, stat, subprocess, sys
from pathlib import Path
P=argparse.ArgumentParser();P.add_argument('--quick',action='store_true');args=P.parse_args()
dev='/dev/i2c-1'
def cmd(*argv):
    p=subprocess.run(argv,text=True,capture_output=True,timeout=5)
    print(" ".join(argv), p.returncode, p.stdout.strip(), p.stderr.strip(),sep="\n")
try:
    st=os.stat(dev)
    print("dev",dev,"mode",oct(stat.S_IMODE(st.st_mode)),"uid",st.st_uid,"gid",st.st_gid,"char",stat.S_ISCHR(st.st_mode))
    print("effective uid/gid/groups",os.geteuid(),os.getegid(),os.getgroups())
    for p in (Path('/sys/class/i2c-adapter/i2c-1/name'),Path('/sys/bus/i2c/devices/1-003c/name'),Path('/sys/bus/i2c/devices/1-003d/name')):
        print(p, p.read_text().strip() if p.exists() else 'not registered')
    cmd('systemctl','show','m50-oled.service','-p','User','-p','Group','-p','DynamicUser','-p','PrivateDevices','-p','DevicePolicy','-p','ActiveState','-p','MainPID','-p','ExecStart')
    for file in ('/boot/firmware/config.txt','/boot/firmware/usercfg.txt'):
        p=Path(file)
        if p.is_file():
            print(file)
            for line in p.read_text().splitlines():
                if 'i2c' in line.lower() or line.strip().startswith(('include','[')): print(line)
    fd=os.open(dev,os.O_RDWR)
except OSError as e:
    print('open/metadata failed', e);sys.exit(2)
class Quick(C.Structure):
    _fields_=[('read_write',C.c_uint8),('command',C.c_uint8),('size',C.c_uint32),('data',C.c_void_p)]
lib=C.CDLL(None,use_errno=True);lib.ioctl.restype=C.c_int
try:
    funcs=C.c_ulong()
    if lib.ioctl(fd,0x0705,C.byref(funcs))<0:
        code=C.get_errno();raise OSError(code,os.strerror(code))
    print('I2C_FUNCS',hex(funcs.value),'SMBus Quick supported',bool(funcs.value & 0x10000))
    if not args.quick: sys.exit(0)
    if not funcs.value & 0x10000:
        print('No advertised address-only Quick capability; no transaction attempted');sys.exit(3)
    for a in (0x3c,0x3d):
        try:
            fcntl.ioctl(fd,0x0703,a) # I2C_SLAVE; not FORCE
        except OSError as e: print(hex(a),'address selection refused',e);continue
        packet=Quick(0,0,0,None) # WRITE direction, I2C_SMBUS_QUICK, zero data
        if lib.ioctl(fd,0x0720,C.byref(packet))<0:
            code=C.get_errno()
            print(hex(a),'no confirmed ACK',code,os.strerror(code))
        else: print(hex(a),'ACK (not identity or display health proof)')
finally:
    os.close(fd)
