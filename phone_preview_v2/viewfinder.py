"""Handheld IDS viewfinder: one camera reader, one latest frame, no network queue."""
import argparse
from contextlib import suppress
from dataclasses import replace
from datetime import datetime, timezone
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import ipaddress
import subprocess
import json
import math
import os
from pathlib import Path
import queue
import secrets
import socket
import shutil
import tempfile
import zipfile
from xml.etree import ElementTree
from stat import S_ISREG
import signal
import sys
import threading
import time
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from camera_source import DemoCamera, Settings, USB3VisionCamera, UEyeCamera, open_camera
from auto_control import PRESETS, meter, next_controls
from PIL import Image, ImageDraw, ImageFilter, ImageOps


def resize(im, width):
    return im.resize((width, max(1, round(im.height * width / im.width))), Image.Resampling.BILINEAR)


def crop_box(size, center, width=480):
    """A proportional unresampled crop, clamped to the available preview."""
    sw,sh=size
    cw=min(sw,width)
    ch=max(1,min(sh,round(sh*cw/sw)))
    x=max(0,min(sw-cw,round(center[0]*sw-cw/2)))
    y=max(0,min(sh-ch,round(center[1]*sh-ch/2)))
    return x,y,x+cw,y+ch


FOCUS_THRESHOLDS={"sensitive":52,"normal":84,"strict":108}

def source_focus_png(image, size, strictness="normal"):
    """Source-resolution edge detection, sparse transparent preview mask."""
    if min(image.size)<5: return b""
    edge=image.filter(ImageFilter.SMOOTH).filter(ImageFilter.FIND_EDGES)
    # Pillow passes the outer one-pixel border through unchanged.
    edge.paste(0,(0,0,edge.width,2))
    edge.paste(0,(0,edge.height-2,edge.width,edge.height))
    edge.paste(0,(0,0,2,edge.height))
    edge.paste(0,(edge.width-2,0,edge.width,edge.height))
    # Suppress single-pixel noise before the stricter contrast cutoff.
    cutoff=FOCUS_THRESHOLDS[strictness]
    edge=edge.point([0]*cutoff+[255]*(256-cutoff))
    if edge.size!=size:
        # Pool first so narrow in-focus detail can survive preview resizing.
        edge=edge.resize(size,Image.Resampling.BOX)
    mask=Image.frombytes("P",size,edge.point([0]*15+[1]*241).tobytes())
    mask.putpalette([0,0,0,67,251,110])
    out=io.BytesIO()
    mask.save(out,format="PNG",bits=1,transparency=0,compress_level=1)
    return out.getvalue()


def render(im, w, overlay):
    g = resize(im, w)
    if overlay == "clean":
        return g
    out = g.convert("RGB")
    if overlay in ("focus", "both"):
        edge = g.filter(ImageFilter.FIND_EDGES)
        edge = edge.crop((1, 1, g.width - 1, g.height - 1))
        mask = Image.new("L", g.size)
        mask.paste(edge.point(lambda n: 180 if n >= 34 else 0), (1, 1))
        out.paste((68, 255, 115), mask=mask)
    if overlay in ("exposure", "both"):
        out.paste((255, 167, 56), mask=g.point(lambda n: 190 if n >= 250 else 0))
        out.paste((54, 139, 255), mask=g.point(lambda n: 150 if n <= 5 else 0))
    return out


def pi_temperature(root=Path("/sys/class/thermal")):
    accepted=("cpu-thermal","soc-thermal","bcm2712-thermal")
    found={}
    for zone in root.glob("thermal_zone*"):
        try:
            label=(zone/"type").read_text().strip()
            kind=label.lower().replace("_","-")
            if kind not in accepted: continue
            value=int((zone/"temp").read_text().strip())/1000.0
            if -40<=value<=150: found[kind]=(round(value,1),label)
        except (OSError,ValueError): pass
    return next((found[k] for k in accepted if k in found),(None,None))


def confirmed_gain_unit(raw):
    unit=str(raw or "").strip().casefold()
    if unit=="db": return "dB"
    if unit in ("x","Ã—","factor"): return "factor"
    return "native"


def read_gain_unit(cam):
    # Aravis Device.get_feature + GcFloat.get_unit. Older introspection
    # builds can still expose the same read-only descriptor via XML.
    try: device=cam.get_device()
    except Exception: return "native"
    with suppress(Exception):
        unit=confirmed_gain_unit(device.get_feature("Gain").get_unit())
        if unit!="native": return unit
    with suppress(Exception):
        raw=device.get_genicam_xml()
        if isinstance(raw,tuple): raw=raw[0]
        if isinstance(raw,(str,bytes,bytearray)) and len(raw)<2_000_000:
            for element in ElementTree.fromstring(raw).iter():
                if element.get("Name")=="Gain":
                    for child in element:
                        if child.tag.rsplit("}",1)[-1]=="Unit":
                            unit=confirmed_gain_unit(child.text)
                            if unit!="native": return unit
    return "native"


def camera_temperature(backend):
    if not isinstance(backend,USB3VisionCamera): return None,None
    cam=backend.camera
    # IDS documents Celsius at DeviceTemperature for USB3 Vision. Retain
    # the existing selector rather than writing via GenICam.
    try:
        if not cam.is_feature_available("DeviceTemperature"): return None,None
    except (AttributeError,TypeError):
        pass
    except Exception: return None,None
    for read_node in ("get_float","get_integer"):
        try:
            value=float(getattr(cam,read_node)("DeviceTemperature"))
            if not math.isfinite(value) or not -40<=value<=150: continue
            source="DeviceTemperature"
            with suppress(Exception):
                label=cam.get_string("DeviceTemperatureSelector")
                if label: source+=":"+str(label)[:64]
            return round(value,1),source
        except Exception: pass
    return None,None


TINY={
   "0":("111","101","101","101","111"), "1":("010","110","010","010","111"),
   "2":("111","001","111","100","111"), "3":("111","001","111","001","111"),
   "4":("101","101","111","001","001"), "5":("111","100","111","001","111"),
   "6":("111","100","111","101","111"), "7":("111","001","010","010","010"),
   "8":("111","101","111","101","111"), "9":("111","101","111","001","111"),
   "C":("111","100","100","100","111"), "P":("110","101","110","100","100"),
   "-":("000","000","111","000","000"), " ":("000",)*5,
}


def tiny_text(d,x,y,chars):
    for ch in chars:
        for dy,row in enumerate(TINY[ch]):
            for dx,pixel in enumerate(row):
                if pixel=="1": d.point((x+dx,y+dy),fill=255)
        x+=4


def oled_pixels(im,camera_temp=None,pi_temp=None):
    result = Image.new("1",(128,64))
    d=ImageDraw.Draw(result)
    if im is not None:
        g = ImageOps.pad(im, (128, 64), Image.Resampling.BILINEAR)
        edge = g.filter(ImageFilter.FIND_EDGES)
        result.paste(edge.point(lambda n: 255 if n >= 30 else 0).convert("1"),(0,0))
        d.rectangle((53, 23, 75, 41), outline=255)
        scale = min(128/im.width,64/im.height)
        x0,y0=(128-im.width*scale)/2,(64-im.height*scale)/2
        for y in range(8, 51, 12):
            for x in range(8, 121, 12):
                if not (x0+3 <= x < 125-x0 and y0+3 <= y < 61-y0): continue
                sample = g.crop((x-2,y-2,x+3,y+3))
                hist = sample.histogram()
                if sum(hist[250:]) >= 21:
                    d.rectangle((x-3,y-3,x+3,y+3),fill=0)
                    d.line((x-2,y-2,x+2,y+2),fill=255)
                    d.line((x+2,y-2,x-2,y+2),fill=255)
                elif sum(hist[:6]) >= 21 and 10 < x < 118:
                    d.rectangle((x-3,y-3,x+3,y+3),fill=0)
                    d.ellipse((x-2,y-2,x+2,y+2),outline=255)
    d.rectangle((0,56,127,63),fill=0)
    f=lambda value: str(round(value)) if value is not None else "--"
    tiny_text(d,2,58,"C"+f(camera_temp)+" P"+f(pi_temp))
    return bytes(sum(bool(result.getpixel((x,y*8+bit))) << bit for bit in range(8))
                 for y in range(8) for x in range(128))


def publish_oled_frame(state, path):
    """Publish disposable frame atomically; independent status daemon owns I2C."""
    try:
        state.oled_status = "publisher ready"
        last=None
        path=Path(path)
        while not state.stop.is_set():
            with state.cv: current=state.frame
            # No frame on disconnect/boot: daemon displays diagnostic text, not stale image.
            if current is not None and not state.reconnecting and not state.error:
                ct,pt=state.camera_temperature[0],state.pi_temperature[0]
                published=(current[0],ct,pt)
                if published!=last:
                    last=published
                    tmp=path.with_suffix('.tmp')
                    # Linux monotonic timestamp taken only when an actual new frame arrives.
                    tmp.write_bytes((str(time.monotonic())+'\n').encode('ascii')+oled_pixels(current[4],ct,pt))
                    os.replace(tmp,path)
            else:
                last=None
                with suppress(FileNotFoundError): path.unlink()
            state.stop.wait(.08)
    except Exception as e:
        state.oled_status=str(e)
        state.oled_enabled=False
    finally:
        with suppress(OSError): Path(path).unlink()


def oled_loop(state, bus, address):
    import fcntl
    try:
        fd = os.open("/dev/i2c-"+str(bus), os.O_RDWR)
        try:
            fcntl.ioctl(fd, 0x0703, address)
            def cmd(*data): os.write(fd, bytes((0, *data)))
            cmd(0xAE,0xD5,0x80,0xA8,0x3F,0xD3,0,0x40,0x8D,0x14,0x20,0x00,0xA1,0xC8,
                0xDA,0x12,0x81,0x7F,0xD9,0xF1,0xDB,0x40,0xA4,0xA6,0x2E,0xAF)
            state.oled_status = "ready"
            last=None
            while not state.stop.is_set():
                with state.cv: current = state.frame
                image=current[4] if current else None
                ct,pt=state.camera_temperature[0],state.pi_temperature[0]
                published=(current[0] if current else 0,ct,pt)
                if published!=last:
                    last=published
                    cmd(0x21,0,127,0x22,0,7)
                    p=oled_pixels(image,ct,pt)
                    for i in range(0,1024,128): os.write(fd,b"\x40"+p[i:i+128])
                state.stop.wait(0.08)
            with suppress(OSError): cmd(0xAE)
        finally: os.close(fd)
    except Exception as e:
        state.oled_status = str(e)
        state.oled_enabled = False


QUIET_WIDTHS = {"fast":480,"balanced":640,"detail":800}

class CameraState:
    def __init__(self, camera_factory, out, width, q, exposure, fps, gain, preset, oled=False,
                 *, low_power=False, demand_preview=False, linear_gain_model=None, stall_seconds=3.0, reopen_min=.4, reopen_max=8.0, thermal_root=Path("/sys/class/thermal")):
        self.camera_factory, self.out, self.width, self.quality = camera_factory, out, width, q
        self.settings = Settings(exposure, gain, fps)
        self.cv = threading.Condition()
        self.stop = threading.Event()
        self.jobs = queue.Queue(1)
        self.frame = None
        self.seq = 0
        self.overlay = "both"
        self.preset = preset
        self.low_power = low_power
        self.demand_preview = demand_preview
        self.preview_demand_until = 0.0
        self.input_frames = 0
        self.linear_gain_model=linear_gain_model
        self.focus_png=b""
        self.crop_lease=None
        self.frame_geometry=None
        self.focus_demand=(0.0,"normal")
        self.next_emit = 0.0
        self.auto_shutter = self.auto_gain = False
        self.auto_error = None
        self.gain_actual = None
        self.gain_unit = "%"
        self.gain_min = None
        self.camera_model=None
        self.last_meter = (None,None)
        self.started = time.monotonic()
        self.last_auto = self.started
        self.thumb_cache = {}
        self.thumb_lock = threading.Lock()
        self.error = None
        self.actual = None
        self.oled_status = "initializing" if oled else "off"
        self.oled_enabled = oled
        self.camera = None
        self.link_error = None
        self.reconnecting = False
        self.reopen_attempts = 0
        self.stall_seconds = stall_seconds
        self.reopen_min, self.reopen_max = reopen_min, reopen_max
        self.stream_id=secrets.token_urlsafe(12)
        self.pi_temperature=(None,None)
        self.camera_temperature=(None,None)
        self.last_camera_temp=0.0
        self.thermal_root=thermal_root
        self.health=threading.Thread(target=self.poll_pi_health,daemon=True)
        self.health.start()
        self.worker = threading.Thread(target=self.run, daemon=True)
        self.worker.start()

    def poll_pi_health(self):
        while not self.stop.is_set():
            self.pi_temperature=pi_temperature(self.thermal_root)
            if self.stop.wait(5): break

    def job(self, mode, settings=None):
        event, result = threading.Event(), {}
        with self.cv:
            if self.error: raise RuntimeError(self.error)
            if self.stop.is_set(): raise RuntimeError("Camera service is stopping")
            try: self.jobs.put_nowait((mode, settings, event, result))
            except queue.Full: raise RuntimeError("Camera busy; retry")
        if not event.wait(12): raise RuntimeError("Camera did not complete request")
        if result.get("error") is not None: raise RuntimeError(result["error"])
        return result

    def live_controls(self, desired):
        c = self.camera
        if isinstance(c, USB3VisionCamera):
            dev=c.camera
            if desired.exposure != self.settings.exposure:
                lo,hi=dev.get_exposure_time_bounds()
                dev.set_exposure_time(max(lo,min(hi,desired.exposure*1000)))
            if desired.gain != self.settings.gain:
                lo,hi=dev.get_gain_bounds()
                dev.set_gain(lo+(hi-lo)*desired.gain/100)
            self.gain_actual=dev.get_gain()

            return replace(desired,exposure=dev.get_exposure_time()/1000,fps=dev.get_frame_rate())
        if isinstance(c, UEyeCamera):
            u,h=c.api,c.handle
            if desired.exposure != self.settings.exposure:
                lo,hi=u.double(),u.double()
                c.check(u.is_Exposure(h,u.IS_EXPOSURE_CMD_GET_EXPOSURE_RANGE_MIN,lo,u.sizeof(lo)),"Exposure min")
                c.check(u.is_Exposure(h,u.IS_EXPOSURE_CMD_GET_EXPOSURE_RANGE_MAX,hi,u.sizeof(hi)),"Exposure max")
                e=u.double(max(lo.value,min(hi.value,desired.exposure)))
                c.check(u.is_Exposure(h,u.IS_EXPOSURE_CMD_SET_EXPOSURE,e,u.sizeof(e)),"Set exposure")
            if desired.gain != self.settings.gain:
                c.check(u.is_SetHardwareGain(h,desired.gain,u.IS_IGNORE_PARAMETER,u.IS_IGNORE_PARAMETER,u.IS_IGNORE_PARAMETER),"Set gain")
            e=u.double()
            c.check(u.is_Exposure(h,u.IS_EXPOSURE_CMD_GET_EXPOSURE,e,u.sizeof(e)),"Read exposure")
            self.gain_actual=desired.gain
            self.gain_unit="%"
            return replace(desired,exposure=e.value,fps=self.actual.fps)
        result=c.apply(desired)
        self.gain_actual=desired.gain
        self.gain_unit="%"
        return result

    def refresh_gain_readback(self, *, probe=False):
        if not isinstance(self.camera,USB3VisionCamera):
            self.gain_actual=self.actual.gain if self.actual else None
            self.gain_unit,self.gain_min="%",None
            return
        cam=self.camera.camera
        if probe:
            self.camera_model=None
            with suppress(Exception): self.camera_model=cam.get_model_name()
            self.gain_unit=read_gain_unit(cam)
            if self.gain_unit=="native" and self.linear_gain_model:
                with suppress(Exception):
                    if self.camera_model==self.linear_gain_model:
                        self.gain_unit="factor"

        self.gain_actual=self.gain_min=None
        with suppress(Exception):
            g, lo=float(cam.get_gain()),float(cam.get_gain_bounds()[0])
            if math.isfinite(g) and math.isfinite(lo):
                self.gain_actual,self.gain_min=g,lo

    def status(self):
        a = self.actual
        return {"error":self.error, "seq":self.seq, "oled":self.oled_status,
                "reconnecting":self.reconnecting, "reopen_attempts":self.reopen_attempts,
                "stream_id":self.stream_id,"camera_temp_c":self.camera_temperature[0],
                "camera_temp_source":self.camera_temperature[1],"pi_temp_c":self.pi_temperature[0],
                "pi_temp_source":self.pi_temperature[1],
                "exposure":a.exposure if a else None, "fps":a.fps if a else None,
                "gain":a.gain if a else None,"gain_actual":self.gain_actual,"gain_unit":self.gain_unit,"gain_min":self.gain_min,"camera_model":self.camera_model,
                "low_power":self.low_power,"capture_fps_requested":self.settings.fps,"demand_preview":self.demand_preview,"preview_idle":self.demand_preview and not self.oled_enabled and time.monotonic()>=self.preview_demand_until,"input_frames":self.input_frames,
                "preset":self.preset,"width":self.width,"overlay":self.overlay, "overlay_engine":"browser",
                "auto_shutter":self.auto_shutter,"auto_gain":self.auto_gain,"auto_error":self.auto_error,
                "meter_p85":self.last_meter[0],"near_white_ratio":self.last_meter[1]}

    def set_options(self, opts):
        if "preset" in opts:
            name=opts["preset"]
            if name not in PRESETS: raise ValueError("Unknown speed preset")
        else:name=self.preset
        new_width,new_fps=PRESETS[name] if "preset" in opts else (self.width,self.settings.fps)
        if self.low_power:
            new_width=QUIET_WIDTHS[name] if "preset" in opts else self.width
            new_fps=self.settings.fps
        if self.low_power and set(opts)=={"preset"}:
            self.width,self.preset=new_width,name
            self.next_emit=0.0
            return self.status()
        if name != self.preset: self.next_emit=0.0
        es=opts.get("auto_shutter",self.auto_shutter)
        gs=opts.get("auto_gain",self.auto_gain)
        if type(es) is not bool or type(gs) is not bool: raise ValueError("Expected boolean auto switches")
        # Switching off auto locks the last physical setting; changing one
        # manual control never changes the other, or resets FPS / profile.
        a=self.actual or self.settings
        opts={**opts,"fps":new_fps}
        requested=valid_settings(opts,replace(self.settings,exposure=a.exposure,gain=a.gain))
        e=requested.exposure if not es else a.exposure
        g=requested.gain if not gs else a.gain
        desired=replace(requested,exposure=e,gain=g)
        previous=self.settings
        try:
            if desired.fps!=previous.fps:
                self.actual=self.camera.apply(desired)
                self.refresh_gain_readback()
            elif desired!=previous:
                self.actual=self.live_controls(desired)
        except Exception:
            try: self.actual=self.camera.apply(previous)
            except Exception as e: self.link_error=e
            raise
        self.settings=desired
        self.width,self.preset=new_width,name
        self.auto_shutter,self.auto_gain=es,gs
        self.auto_error=None
        self.last_auto=time.monotonic()
        return self.status()

    def still(self):
        camera = self.camera
        try:
            camera.apply(replace(self.settings, full=True, still=True))
            end=time.monotonic()+4
            image=None
            while time.monotonic()<end and image is None:
                image=camera.read()
            if image is None: raise RuntimeError("No still frame received")
            self.out.mkdir(parents=True,exist_ok=True)
            stamp=datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
            final=self.out / ("M50-"+stamp+".png")
            temp=final.with_suffix(".tmp")
            try:
                image.save(temp,format="PNG",compress_level=2)
                temp.replace(final)
            finally: temp.unlink(missing_ok=True)
            return {"filename":final.name,"width":image.width,"height":image.height,"mode":image.mode}
        finally:
            try: self.actual=camera.apply(self.settings)
            except Exception as e:
                # A saved PNG is already committed even if restoring USB
                # preview fails. Let the supervisor restore the preview.
                self.link_error=e

    def drain_jobs(self, error):
        while True:
            try: _,_,event,result=self.jobs.get_nowait()
            except queue.Empty: return
            result["error"]=error
            event.set()

    def close_backend(self):
        camera,self.camera=self.camera,None
        if camera is not None:
            with suppress(Exception): camera.close()

    def mark_lost(self, exc):
        detail=str(exc).strip() or type(exc).__name__
        info=f"Camera disconnected or stalled; reconnecting ({detail})"
        with self.cv:
            self.error=info
            self.reconnecting=True
            self.frame=None
            self.focus_png=b""
            self.frame_geometry=None
            self.actual=None
            self.gain_actual=self.gain_min=None
            self.camera_temperature=(None,None)
            self.last_camera_temp=0.0
            self.drain_jobs(info)
            self.cv.notify_all()
        # Repeated absence is logged only when the reason changes.
        if getattr(self,"_logged_error",None)!=info:
            self._logged_error=info
            print(info,flush=True)

    def run(self):
        backoff=self.reopen_min
        try:
            while not self.stop.is_set():
                try:
                    self.camera=self.camera_factory()
                    self.actual=self.camera.apply(self.settings)
                    self.refresh_gain_readback(probe=True)
                    self.link_error=None
                    self.last_auto=time.monotonic()
                    last_good=self.last_auto
                    while not self.stop.is_set():
                        try: mode,settings,event,result=self.jobs.get_nowait()
                        except queue.Empty: pass
                        else:
                            try:
                                if mode=="settings": result.update(self.set_options(settings))
                                else: result.update(self.still())
                            except Exception as e: result["error"]=str(e)
                            finally: event.set()
                            if self.link_error is not None:
                                raise self.link_error
                            last_good=time.monotonic()
                            continue
                        image=self.camera.read()
                        if image is None:
                            if time.monotonic()-last_good>=self.stall_seconds:
                                raise RuntimeError(f"No frames received for {self.stall_seconds:g}s")
                            self.stop.wait(.02)
                            continue
                        stamp=last_good=time.monotonic()
                        self.input_frames+=1
                        if stamp-self.last_camera_temp>=15:
                            self.last_camera_temp=stamp
                            self.camera_temperature=camera_temperature(self.camera)
                        if (self.auto_shutter or self.auto_gain) and not self.auto_error and stamp-self.last_auto>=.25:
                            self.last_auto=stamp
                            p85,clips=self.last_meter=meter(image)
                            actual=replace(self.settings,exposure=self.actual.exposure,gain=self.actual.gain,fps=self.actual.fps)
                            desired=next_controls(actual,p85,clips,self.auto_shutter,self.auto_gain)
                            desired=replace(desired,fps=self.settings.fps)
                            if desired!=self.settings:
                                try:
                                    self.actual=self.live_controls(desired)
                                    self.settings=desired
                                except Exception as e: self.auto_error=str(e)
                        # Keep reading the SDK and supervising the link; only skip disposable preview encoding.
                        # The first frame after startup/recovery is always published.
                        if self.demand_preview and not self.oled_enabled and self.frame is not None and stamp>=self.preview_demand_until:
                            continue
                        if self.low_power and self.preset=="detail":
                            if stamp < self.next_emit: continue
                            period=1/8
                            self.next_emit=(self.next_emit if self.next_emit>=stamp-2*period else stamp)+period
                        lease=self.crop_lease
                        sw,sh=image.size
                        area=(0,0,sw,sh)
                        crop_active=lease is not None and stamp<lease[2] and sw>480
                        if crop_active:
                            area=crop_box(image.size,lease[1])
                            focus_input=result=image.crop(area)
                        else:
                            focus_input=image
                            result=resize(image,self.width)
                        geometry=(sw,sh,area[0],area[1],area[2]-area[0],area[3]-area[1],int(crop_active))
                        f=io.BytesIO()
                        result.save(f,format="JPEG",quality=self.quality)
                        focus_until,focus_hint=self.focus_demand
                        focus=source_focus_png(focus_input,result.size,focus_hint) if self.overlay in ("focus","both") and stamp<focus_until else b""
                        encode=(time.monotonic()-stamp)*1000
                        small=resize(image,160) if self.oled_enabled else None
                        with self.cv:
                            recovered=self.reconnecting
                            self.error=None
                            self.reconnecting=False
                            if recovered: self.auto_error=None
                            self.seq+=1
                            self.frame=(self.seq,stamp,encode,f.getvalue(),small)
                            self.focus_png=focus
                            self.frame_geometry=geometry
                            self.cv.notify_all()
                        if recovered:
                            print("Camera streaming again",flush=True)
                            self._logged_error=None
                        backoff=self.reopen_min
                except Exception as e:
                    if not self.stop.is_set(): self.mark_lost(e)
                finally:
                    self.close_backend()
                if self.stop.wait(backoff): break
                self.reopen_attempts+=1
                backoff=min(self.reopen_max,backoff*2)
        finally:
            with self.cv:
                self.drain_jobs("Camera service is stopping")
                self.cv.notify_all()


def valid_settings(j, base):
    a=float(j.get("exposure",base.exposure)); f=float(j.get("fps",base.fps))
    g=int(j.get("gain",base.gain))
    if not (math.isfinite(a) and math.isfinite(f) and .01<=a<=999 and 1<=f<=60 and 0<=g<=100):
        raise ValueError("Exposure .01-999 ms, FPS 1-60, gain 0-100")
    return Settings(a,g,f)


class Server(ThreadingHTTPServer):
    daemon_threads=True
    allow_reuse_address=True


BATCH_MAX_PHOTOS = 24
BATCH_MAX_BYTES = 128 * 1024 * 1024
BATCH_TTL = 60
SINGLE_PHOTO_TTL = 300

AP_UUID="99361da2-3a10-4dbc-8f72-c22080879ba5"
AP_BIND="10.47.3.1"
AP_ORIGIN="http://10.47.3.1:8080"
AP_MARKER=Path("/run/m50-oled/ap-view-opened")

AP_CACHE_LOCK=threading.Lock()
AP_CACHE=(0.0,False)
AP_MARKED=False

def ap_active():
    global AP_CACHE
    with AP_CACHE_LOCK:
        now=time.monotonic()
        if now<AP_CACHE[0]:return AP_CACHE[1]
        result=ap_active_query()
        AP_CACHE=(now+1.0,result)
        return result

def ap_active_query():
    try:
        rows=subprocess.check_output(["/usr/bin/nmcli","-t","-f","UUID,DEVICE","connection","show","--active"],text=True,timeout=.75,stderr=subprocess.DEVNULL)
        return [row for row in rows.splitlines() if row.endswith(":wlan0")]==[AP_UUID+":wlan0"]
    except (OSError,subprocess.SubprocessError):return False

def ap_client_context(enabled, local, peer, headers, active):
    if not enabled or local!=(AP_BIND,8080):return False
    try:
        ip=ipaddress.IPv4Address(peer)
        net=ipaddress.IPv4Network("10.47.3.0/24")
        if ip not in net or ip in (net.network_address,net.broadcast_address,ipaddress.IPv4Address(AP_BIND)):return False
    except (ValueError,TypeError):return False
    if headers.get("Host")!="10.47.3.1:8080":return False
    if headers.get("Origin") not in (None,AP_ORIGIN):return False
    if headers.get("Sec-Fetch-Site") not in (None,"same-origin","none"):return False
    if headers.get("X-M50-AP")!="1":return False
    return active()

def mark_ap_view():
    global AP_MARKED
    if AP_MARKED:return
    try:
        fd=os.open(AP_MARKER,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o644)
        try:os.write(fd,b"opened\n")
        finally:os.close(fd)
        AP_MARKED=True
    except FileExistsError:AP_MARKED=True
    except OSError:pass

def make_handler(state, key, ap_trust=False):
    page=Path(__file__).with_name("index.html").read_bytes()
    def photo_path(name):
        if not (name.isascii() and name.startswith("M50-") and name.endswith(".png") and name[4:-4].replace("-","").isdigit()):
            return None
        f=state.out/name
        if not f.is_file() or f.is_symlink(): return None
        return f
    tickets = {}
    image_tickets = {}
    ticket_lock = threading.Lock()
    batch_lock = threading.Lock()
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        def setup(self):
            self.request.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self.request.settimeout(15)
            super().setup()

        def log_message(self,*args): pass

        def write(self, code, mime, data=b"", **headers):
            self.send_response(code)
            self.send_header("Content-Type",mime)
            self.send_header("Content-Length",str(len(data)))
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Referrer-Policy","no-referrer")
            self.send_header("X-Frame-Options","DENY")
            for k,v in headers.items():self.send_header(k.replace("_","-"),str(v))
            self.end_headers()
            if data:
                with suppress(BrokenPipeError,ConnectionResetError):self.wfile.write(data)

        def response(self, code, data):
            self.write(code,"application/json",json.dumps(data).encode())

        def authorised(self):
            if ap_client_context(ap_trust,self.connection.getsockname(),self.client_address[0],self.headers,ap_active):
                if urlsplit(self.path).path in ("/status","/frame"):mark_ap_view()
                return True
            if hmac.compare_digest(key.encode("ascii"),self.headers.get("X-View-Key","").encode("utf-8")): return True
            self.response(403,{"error":"Open the private preview link"})
            return False

        def send_original(self, file, attachment=False):
            try:
                fd=os.open(file,os.O_RDONLY|getattr(os,"O_NOFOLLOW",0)|getattr(os,"O_BINARY",0)|getattr(os,"O_NONBLOCK",0))
                src=os.fdopen(fd,"rb")
            except OSError:
                return self.response(404,{"error":"No such photo"})
            with src:
                stat=os.fstat(src.fileno())
                if not S_ISREG(stat.st_mode): return self.response(404,{"error":"No such photo"})
                self.send_response(200)
                self.send_header("Content-Type","image/png")
                self.send_header("Content-Length",str(stat.st_size))
                self.send_header("Content-Disposition",f'{"attachment" if attachment else "inline"}; filename="{file.name}"')
                self.send_header("Cache-Control","private, no-store")
                self.send_header("Cross-Origin-Resource-Policy","same-origin")
                self.send_header("Referrer-Policy","no-referrer")
                self.send_header("X-Content-Type-Options","nosniff")
                self.end_headers()
                with suppress(OSError): shutil.copyfileobj(src,self.wfile,length=128*1024)

        def create_image_ticket(self, data):
            name=data.get("photo")
            if not isinstance(name,str) or len(name)>100:
                return self.response(400,{"error":"Invalid photo"})
            if photo_path(name) is None:
                return self.response(404,{"error":"No such photo"})
            now=time.monotonic()
            with ticket_lock:
                for expired,(expiry,_) in list(image_tickets.items()):
                    if expiry<=now: del image_tickets[expired]
                if len(image_tickets)>=32: image_tickets.pop(next(iter(image_tickets)))
                ticket=secrets.token_urlsafe(24)
                image_tickets[ticket]=(now+SINGLE_PHOTO_TTL,name)
            self.response(200,{"inline":"/native-photo/"+ticket,"download":"/native-photo/"+ticket+"?download=1"})

        def native_photo(self, uri):
            ticket=uri.path.removeprefix("/native-photo/")
            if len(ticket)!=32 or self.headers.get("Sec-Fetch-Site")=="cross-site":
                return self.response(403,{"error":"Photo link expired. Reopen it from Photos."})
            with ticket_lock: grant=image_tickets.get(ticket)
            if not grant or grant[0]<=time.monotonic():
                return self.response(403,{"error":"Photo link expired. Reopen it from Photos."})
            file=photo_path(grant[1])
            if file is None: return self.response(404,{"error":"No such photo"})
            self.send_original(file,parse_qs(uri.query).get("download")==["1"])

        def do_GET(self):
            uri=urlsplit(self.path)
            if uri.path=="/":
                self.write(200,"text/html; charset=utf-8",page)
                return
            if uri.path.startswith("/native-photo/"): return self.native_photo(uri)
            if not self.authorised():return
            if uri.path=="/status":
                self.response(200,state.status())
            elif uri.path=="/gallery":
                try: offset=max(0,min(10000,int(parse_qs(uri.query).get("offset",["0"])[0])))
                except ValueError:return self.response(400,{"error":"Invalid page"})
                names=sorted((f.name for f in state.out.glob("M50-*.png") if photo_path(f.name)),reverse=True)
                self.response(200,{"photos":names[offset:offset+24],"next":offset+24 if len(names)>offset+24 else None})
            elif uri.path=="/frame":
                q=parse_qs(uri.query)
                try: after=int(q.get("after",["0"])[0])
                except ValueError:return self.response(400,{"error":"Invalid sequence"})
                marker=q.get("stream",[""])[0]
                requested_focus=q.get("focus",[""])[0]
                if requested_focus=="source": requested_focus="normal"
                mask_ok=requested_focus in FOCUS_THRESHOLDS
                crop=q.get("crop",[""])[0]
                client=q.get("view",[""])[0]
                center=None
                if crop:
                    if len(client)!=24 or any(c not in "0123456789abcdef" for c in client):
                        return self.response(400,{"error":"Invalid viewport session"})
                    if crop!="off":
                        try:
                            center=tuple(float(n) for n in crop.split(","))
                            if len(center)!=2 or not all(math.isfinite(n) and 0<=n<=1 for n in center):
                                raise ValueError
                        except ValueError: return self.response(400,{"error":"Invalid crop position"})
                if marker and marker!=state.stream_id: after=0
                with state.cv:
                    now=time.monotonic()
                    if state.demand_preview:
                        was_idle=now>=state.preview_demand_until
                        state.preview_demand_until=now+2.0
                        # A newly opened viewer must not receive an old cached image after idle.
                        if state.frame is not None and (was_idle or now-state.frame[1]>.5):
                            after=max(after,state.seq)
                    if mask_ok: state.focus_demand=(now+1.0,requested_focus)
                    if crop:
                        lease=state.crop_lease
                        if lease is None or lease[0]==client or now>=lease[2]:
                            state.crop_lease=(client,center,now+2.0) if center else None
                    state.cv.wait_for(lambda:state.seq>after or state.error,timeout=1.5)
                    last=state.frame
                    focus=state.focus_png if mask_ok else b""
                    geometry=state.frame_geometry
                if state.error:return self.response(503,{"error":state.error})
                if not last or last[0]<=after:return self.write(204,"image/jpeg",X_Stream_Id=state.stream_id)
                seq,ts,encode,pic,_=last
                mime="image/jpeg" if not focus else "application/octet-stream"
                self.write(200,mime,pic+focus,X_Sequence=seq,X_Read_Age_Ms=round((time.monotonic()-ts)*1000,2),
                           X_Encode_Ms=round(encode,2),X_Overlay_Engine="camera-peaking" if focus else "browser",
                           X_Focus_Bytes=len(focus),X_Stream_Id=state.stream_id,
                           X_View_Region=",".join(map(str,geometry)) if geometry else "")
            elif uri.path.startswith(("/photo/","/thumb/")):
                name=uri.path.split("/")[-1]
                f=photo_path(name)
                if f is None:return self.response(404,{"error":"No such photo"})
                if uri.path.startswith("/thumb/"):
                    with state.thumb_lock:
                        if name not in state.thumb_cache:
                            try:
                                with Image.open(f) as im:
                                    if im.mode.startswith("I"):
                                        im=im.point(lambda x: x*(1/257)).convert("L")
                                    im.thumbnail((240,200),Image.Resampling.BILINEAR)
                                    buf=io.BytesIO(); im.convert("L").save(buf,"JPEG",quality=72)
                                    if len(state.thumb_cache)>47: state.thumb_cache.pop(next(iter(state.thumb_cache)))
                                    state.thumb_cache[name]=buf.getvalue()
                            except (OSError,ValueError):
                                return self.response(500,{"error":"Thumbnail unavailable"})
                        data=state.thumb_cache[name]
                    return self.write(200,"image/jpeg",data)
                self.send_original(f)
            else:self.response(404,{"error":"Unknown route"})

        def make_ticket(self, j):
            names=j.get("photos")
            if not isinstance(names,list) or not 1 <= len(names) <= BATCH_MAX_PHOTOS:
                return self.response(400,{"error":f"Select 1 to {BATCH_MAX_PHOTOS} photos"})
            if any(not isinstance(name,str) or len(name)>100 for name in names) or len(set(names)) != len(names):
                return self.response(400,{"error":"Invalid photo selection"})
            paths=[photo_path(name) for name in names]
            if any(p is None for p in paths):
                return self.response(404,{"error":"A selected photo no longer exists"})
            try: total=sum(p.stat().st_size for p in paths)
            except OSError: return self.response(404,{"error":"A selected photo no longer exists"})
            if total > BATCH_MAX_BYTES:
                return self.response(413,{"error":"Selection is over 128 MiB. Try fewer photos."})
            now=time.monotonic()
            with ticket_lock:
                for t in list(tickets):
                    if tickets[t][0] <= now: del tickets[t]
                if len(tickets) >= 8:
                    return self.response(429,{"error":"Too many pending downloads. Try again shortly."})
                token=secrets.token_urlsafe(24)
                tickets[token]=(now+BATCH_TTL,tuple(names))
            self.response(200,{"ticket":token})

        def download_batch(self):
            content_type=self.headers.get_content_type()
            try: n=int(self.headers.get("Content-Length","0"))
            except ValueError: n=0
            if not 1 <= n <= 128 or content_type!="application/x-www-form-urlencoded" or self.headers.get("Sec-Fetch-Site")=="cross-site":
                return self.response(400,{"error":"Invalid download request"})
            form=parse_qs(self.rfile.read(n).decode("ascii",errors="replace"))
            with ticket_lock:
                grant=tickets.pop(form.get("ticket",[""])[0],None)
            if grant is None or grant[0] <= time.monotonic():
                return self.response(403,{"error":"Download expired or already used. Prepare it again."})
            if not batch_lock.acquire(blocking=False):
                return self.response(503,{"error":"A download is already running. Try again shortly."})
            try:
                # PNG is already compressed. Store each original verbatim and keep
                # large data out of heap on both Pi and browser.
                with tempfile.TemporaryFile(dir=state.out) as archive:
                    remaining=BATCH_MAX_BYTES
                    with zipfile.ZipFile(archive,"w",compression=zipfile.ZIP_STORED) as z:
                        for name in grant[1]:
                            path=photo_path(name)
                            if path is None: raise FileNotFoundError(name)
                            fd=os.open(path,os.O_RDONLY|getattr(os,"O_NOFOLLOW",0)|getattr(os,"O_BINARY",0)|getattr(os,"O_NONBLOCK",0))
                            with os.fdopen(fd,"rb") as source:
                                st=os.fstat(source.fileno())
                                if not S_ISREG(st.st_mode) or st.st_size > remaining: raise OverflowError
                                with z.open(name,"w") as dest:
                                    left=st.st_size
                                    while left:
                                        part=source.read(min(left,256*1024))
                                        if not part: raise OSError("Original changed")
                                        dest.write(part)
                                        left-=len(part)
                                remaining-=st.st_size
                    size=archive.tell()
                    archive.seek(0)
                    self.send_response(200)
                    self.send_header("Content-Type","application/zip")
                    self.send_header("Content-Disposition",'attachment; filename="M50-photos.zip"')
                    self.send_header("Content-Length",str(size))
                    self.send_header("Cache-Control","no-store")
                    self.send_header("Referrer-Policy","no-referrer")
                    self.send_header("X-Content-Type-Options","nosniff")
                    self.end_headers()
                    with suppress(OSError): shutil.copyfileobj(archive,self.wfile,length=256*1024)
            except OverflowError: self.response(413,{"error":"Selection is over 128 MiB. Try fewer photos."})
            except FileNotFoundError: self.response(404,{"error":"A selected photo no longer exists"})
            except OSError: self.response(503,{"error":"Unable to prepare the ZIP. Check free storage."})
            finally: batch_lock.release()

        def do_POST(self):
            path=urlsplit(self.path).path
            if path=="/batch-download": return self.download_batch()
            if not self.authorised():return
            try:
                n=int(self.headers.get("Content-Length","0"))
                if not 1<=n<=4096:return self.response(400,{"error":"Invalid body length"})
                j=json.loads(self.rfile.read(n))
                if not isinstance(j,dict):raise ValueError("Expected an object")
                path=urlsplit(self.path).path
                if path=="/photo-ticket": return self.create_image_ticket(j)
                if path=="/batch-ticket": return self.make_ticket(j)
                if path=="/settings":
                    return self.response(200,state.job("settings",j))
                if path=="/overlay":
                    mode=j.get("mode")
                    if mode not in ("clean","focus","exposure","both"):raise ValueError("Unknown overlay")
                    state.overlay=mode
                    return self.response(200,{"ok":True})
                if path=="/capture":
                    return self.response(200,state.job("capture"))
                return self.response(404,{"error":"Unknown route"})
            except (TypeError,ValueError,OverflowError) as e:self.response(400,{"error":str(e)})
            except RuntimeError as e:self.response(503,{"error":str(e)})
    return Handler


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bind",default="127.0.0.1")
    p.add_argument("--port",type=int,default=8080)
    p.add_argument("--ap-trust",action="store_true",help="Exact isolated M50 AP only; requires policy guard")
    p.add_argument("--demo",action="store_true")
    p.add_argument("--preset",choices=PRESETS,default="balanced")
    p.add_argument("--width",type=int,choices=(480,640,800,960,1280))
    p.add_argument("--fps",type=float)
    p.add_argument("--low-power",action="store_true",help="Fixed sensor cadence; preview presets change width and cap Detail delivery")
    p.add_argument("--demand-preview",action="store_true",help="Skip JPEG encoding without recent viewer requests; keep camera capture and supervision active")
    p.add_argument("--linear-gain-model",help="Use a measured linear gain model only for this exact camera model, if Gain unit is absent")
    p.add_argument("--key-file",type=Path,help="One-line private token to preserve the launch URL")
    p.add_argument("--exposure",type=float,default=12)
    p.add_argument("--gain",type=int,default=0)
    p.add_argument("--quality",type=int,default=72,choices=range(40,96))
    p.add_argument("--oled",action="store_true",help="Drive optional SSD1306 over hardware I2C")
    p.add_argument("--oled-frame-file",type=Path,help="Publish OLED raster for independent boot daemon; requires --oled")
    p.add_argument("--oled-bus",type=int,default=1)
    p.add_argument("--oled-address",type=lambda x:int(x,0),default=0x3c,choices=(0x3c,0x3d))
    p.add_argument("--out",type=Path,default=Path.home()/"Pictures"/"M50 Phone")
    a=p.parse_args()
    if a.ap_trust and (a.bind!=AP_BIND or a.port!=8080 or not ap_active()):p.error("AP trust requires exact active approved AP and address")
    if a.oled_frame_file and not a.oled:p.error("--oled-frame-file requires --oled")
    width,fps=PRESETS[a.preset]
    if a.low_power:
        width,fps=QUIET_WIDTHS[a.preset],12
    a.width=width if a.width is None else a.width
    a.fps=fps if a.fps is None else a.fps
    valid_settings(vars(a),Settings())
    key=a.key_file.read_text(encoding="utf-8-sig").strip() if a.key_file else secrets.token_urlsafe(18)
    if len(key)<20 or not key.isascii() or not all(c.isalnum() or c in "-_" for c in key):p.error("Key file must contain one URL-safe private token")
    state=CameraState(DemoCamera if a.demo else open_camera,a.out,a.width,a.quality,a.exposure,a.fps,a.gain,a.preset,oled=a.oled,low_power=a.low_power,demand_preview=a.demand_preview,linear_gain_model=a.linear_gain_model)
    with Server((a.bind,a.port),make_handler(state,key,a.ap_trust)) as srv:
        oled=(threading.Thread(target=publish_oled_frame,args=(state,a.oled_frame_file),daemon=True) if a.oled_frame_file else threading.Thread(target=oled_loop,args=(state,a.oled_bus,a.oled_address),daemon=True)) if a.oled else None
        if oled: oled.start()
        host=a.bind if a.bind!="0.0.0.0" else "PI-IP"
        if a.ap_trust:print("Isolated AP link: "+AP_ORIGIN,flush=True)
        else:print("Private link: http://%s:%d/#%s" % (host,srv.server_port,key),flush=True)
        def terminate(_signum,_frame): raise KeyboardInterrupt
        signal.signal(signal.SIGTERM,terminate)
        try: srv.serve_forever()
        except KeyboardInterrupt:pass
        finally:
            state.stop.set()
            with state.cv: state.cv.notify_all()
            state.worker.join(timeout=6)
            state.health.join(timeout=1)
            if oled: oled.join(timeout=2)


if __name__=="__main__":
    main()



