import importlib.util,contextlib,io
from pathlib import Path
p=Path(__file__).with_name('m50-wlan-ready.py')
spec=importlib.util.spec_from_file_location('ready',p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
def model(delay=0,state='30 (disconnected)',cap='yes',active=None,guard=True,table=True,limit=45):
    now=[0.0]; calls=[]
    def clock():return now[0]
    def sleep(seconds):now[0]+=seconds
    def query(args,timeout):
        assert 0<timeout<=2
        calls.append(args)
        if args[0]==m.NM:
            if 'GENERAL.STATE' in args:return state if now[0]>=delay else None
            if 'WIFI-PROPERTIES.AP' in args:return cap
            if 'UUID,DEVICE' in args:return active
        elif args[0]==m.SYSTEMCTL:return 'active' if guard else 'failed'
        elif args[0]==m.NFT:return 'table' if table else None
        raise AssertionError(args)
    with contextlib.redirect_stdout(io.StringIO()):result=m.wait_ready(query,clock,sleep,limit)
    return result,now[0],calls
assert model()[:2]==(True,0)
assert model(delay=12)[:2]==(True,12)
assert model(delay=46)[:2]==(False,45)
assert model(cap='no')[:2]==(False,45)
assert model(state='20 (unavailable)')[:2]==(False,45)
assert model(state='100 (connected)',active=m.AP+':wlan0')[:2]==(True,0)
assert model(state='100 (connected)',active=m.HOME+':wlan0')[:2]==(True,0)
assert model(state='100 (connected)',active='unapproved:wlan0')[:2]==(False,45)
assert model(guard=False)[:2]==(False,45)
assert model(table=False)[:2]==(False,45)
print('10 virtual-clock fixtures PASS; delayed 12s ready, timeout45, unknown connected/guard/capability fail closed; no network mutations')
