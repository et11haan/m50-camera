"""Fixed version 1-L alphanumeric QR, mask 0; deterministic, build-time only."""
from PIL import Image
from pathlib import Path
ALPHA='0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:'
URL='HTTP://10.47.3.1:8080'
def bits(value,n):return [(value>>i)&1 for i in range(n-1,-1,-1)]
def mul(a,b):
    z=0
    while b:
        if b&1:z^=a
        a=(a<<1)^ (0x11d if a&128 else 0);b>>=1
    return z
def encode(s):
    stream=bits(2,4)+bits(len(s),9)
    for pos in range(0,len(s),2):
        pair=s[pos:pos+2]
        stream+=bits(ALPHA.index(pair[0])*45+ALPHA.index(pair[1]),11) if len(pair)==2 else bits(ALPHA.index(pair[0]),6)
    stream += [0]*min(4,152-len(stream))
    stream += [0]*((-len(stream))%8)
    data=[int(''.join(map(str,stream[i:i+8])),2) for i in range(0,len(stream),8)]
    while len(data)<19:data.append(0xec if (len(data)-len(stream)//8)%2==0 else 0x11)
    assert len(data)==19
    gen=[1];root=1
    for _ in range(7):
        new=[0]*(len(gen)+1)
        for i,g in enumerate(gen):new[i]^=g;new[i+1]^=mul(g,root)
        gen=new;root=mul(root,2)
    rem=data+[0]*7
    for i in range(19):
        a=rem[i]
        for j,g in enumerate(gen):rem[i+j]^=mul(a,g)
    return sum([bits(x,8) for x in data+rem[-7:]],[])
def qr(s):
    n=21;a=[[None]*n for _ in range(n)]
    def put(x,y,c):a[y][x]=int(c)
    for cx,cy in ((3,3),(17,3),(3,17)):
        for dy in range(-4,5):
            for dx in range(-4,5):
                x,y=cx+dx,cy+dy
                if 0<=x<n and 0<=y<n:put(x,y,max(abs(dx),abs(dy)) not in (2,4))
    for k in range(8,13):
        put(k,6,k%2==0);put(6,k,k%2==0)
    # format bits: ecc L=01, mask0; BCH 0x537 then xor0x5412
    data=8;fmt=data<<10
    for i in range(14,9,-1):
        if fmt>>i&1:fmt^=0x537<<(i-10)
    fmt=((data<<10)|fmt)^0x5412
    bit=lambda i:(fmt>>i)&1
    for i in range(6):put(8,i,bit(i))
    put(8,7,bit(6));put(8,8,bit(7));put(7,8,bit(8))
    for i in range(9,15):put(14-i,8,bit(i))
    for i in range(8):put(n-1-i,8,bit(i))
    for i in range(8,15):put(8,n-15+i,bit(i))
    put(8,n-8,1)
    data=iter(encode(s)); k=0;x=n-1;up=True
    while x>0:
        if x==6:x-=1
        for y in (range(n-1,-1,-1) if up else range(n)):
            for xx in (x,x-1):
                if a[y][xx] is None:
                    put(xx,y,next(data)^((xx+y)%2==0));k+=1
        x-=2;up=not up
    assert k==208 and next(data,None) is None
    return tuple(''.join(map(str,row)) for row in a)
if __name__=='__main__':
    rows=qr(URL); print('\n'.join(rows))
    im=Image.new('1',(58,58),1)
    for y,r in enumerate(rows):
        for x,b in enumerate(r):
            if b=='1':
                for dy in range(2):
                    for dx in range(2):im.putpixel((8+2*x+dx,8+2*y+dy),0)
    im.save(Path(__file__).with_name('qr58.png'))
    Path(__file__).with_name('qr_matrix.txt').write_text('\n'.join(rows)+'\n')
