"""Frame exposure control, independent of hardware and transport."""
from dataclasses import replace
from math import isfinite
from PIL import Image

PRESETS = {"fast":(480,30.0), "balanced":(640,24.0), "detail":(960,18.0)}


def meter(im):
    """Percentiles in the central 80%, using a tiny thumb to limit work."""
    x,y = im.width//10, im.height//10
    im = im.crop((x,y,im.width-x,im.height-y)).resize((80,60),Image.Resampling.BOX)
    h=im.histogram()
    n=sum(h); i=0; total=h[0]
    while total < .85*n:
        i+=1
        total+=h[i]
    return i, sum(h[250:])/n


def next_controls(s, p85, clips, auto_shutter, auto_gain):
    if not (auto_shutter or auto_gain) or not isfinite(p85):
        return s
    # Favor light collection over gain, but never knowingly drive a shutter
    # longer than 80% of a frame (nor longer than 32ms).
    cap=min(32.0,800.0/max(1,s.fps))
    E,G=s.exposure,s.gain
    low,high=150,185
    if clips>=.025: p85=max(p85,205)
    too_dark=p85<low
    too_bright=p85>high
    if not (too_dark or too_bright): return s
    if too_dark:
        if auto_shutter and E+.19<cap:
            E=min(cap,E*min(1.25,max(1.10,170/max(1,p85)))+.035)
        elif auto_gain and G<100: G=min(100,G+(5 if p85<95 else 2))
    else:
        if auto_gain and G>0: G=max(0,G-(7 if p85>=205 else 3))
        elif auto_shutter: E=max(.05,E*max(.77,min(.92,170/max(1,p85))))
    if auto_shutter: E=round(min(cap,E),3)
    return replace(s,exposure=E,gain=G)
