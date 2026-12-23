"""IDS USB camera acquisition and a test pattern for the viewer."""

from array import array
from contextlib import suppress
from ctypes import POINTER, byref, cast, pointer, string_at
from dataclasses import dataclass
import time
import sys
from pathlib import Path

from PIL import Image, ImageDraw


@dataclass(frozen=True)
class Settings:
    exposure: float = 12.0
    gain: int = 0
    fps: float = 30.0
    full: bool = False
    still: bool = False


def decode_mono12(width, height, pixels, padding):
    stride = width * 2 + padding
    if len(pixels) < stride * height:
        raise RuntimeError('Incomplete Mono12 image')
    if padding:
        pixels = b''.join(pixels[row:row + width * 2]
                          for row in range(0, stride * height, stride))
    else:
        pixels = pixels[:stride * height]
    values = array('H')
    values.frombytes(pixels)
    if sys.byteorder != 'little':
        values.byteswap()
    if max(values) > 4095:
        raise RuntimeError('Mono12 samples exceed the expected 12-bit range')
    # Preserve every code while scaling 0–4095 to the 16-bit PNG range.
    scaled = array('H', ((value << 4) | (value >> 8) for value in values))
    if sys.byteorder != 'little':
        scaled.byteswap()
    return Image.frombytes('I;16', (width, height), scaled.tobytes())


def open_camera():
    for device in Path('/sys/bus/usb/devices').glob('*'):
        try:
            vendor = (device / 'idVendor').read_text().strip()
            product = (device / 'idProduct').read_text().strip()
        except OSError:
            continue
        if (vendor, product) == ('1409', '8000'):
            return USB3VisionCamera()
    return UEyeCamera()


class USB3VisionCamera:
    def __init__(self):
        try:
            import gi
            gi.require_version('Aravis', '0.8')
            from gi.repository import Aravis
        except (ImportError, ValueError) as exc:
            raise RuntimeError('Install Mono Camera with the updated U3 installer.') from exc

        self.api = Aravis
        self.stream = None
        Aravis.update_device_list()
        for index in range(Aravis.get_n_devices()):
            model = Aravis.get_device_model(index) or ''
            if model.lower().startswith('u3-300'):
                self.camera = Aravis.Camera.new(Aravis.get_device_id(index))
                break
        else:
            raise RuntimeError('U3 camera on USB, but Aravis cannot open it. Replug the camera after installing.')

        # A previous process can exit while the camera is still acquiring.
        self.camera.stop_acquisition()
        self.camera.set_pixel_format_from_string('Mono8')
        self.camera.clear_triggers()
        self.camera.set_acquisition_mode(Aravis.AcquisitionMode.CONTINUOUS)
        if self.camera.is_exposure_auto_available():
            self.camera.set_exposure_time_auto(Aravis.Auto.OFF)
        if self.camera.is_gain_auto_available():
            self.camera.set_gain_auto(Aravis.Auto.OFF)

    def set_area(self, full):
        camera = self.camera
        camera.set_region(0, 0, -1, -1)
        decimation = ('DecimationHorizontal', 'DecimationVertical')
        if all(camera.is_feature_available(node) for node in decimation):
            factor = 1 if full else 4
            for node in decimation:
                if camera.get_integer_bounds(node)[1] < factor:
                    factor = 1
            for node in decimation:
                camera.set_integer(node, factor)
        camera.set_region(0, 0, camera.get_width_bounds()[1], camera.get_height_bounds()[1])

    def apply(self, settings):
        self.close()
        camera = self.camera
        self.mono12 = settings.still
        camera.set_pixel_format_from_string('Mono12' if self.mono12 else 'Mono8')
        self.set_area(settings.full)
        low, high = camera.get_frame_rate_bounds()
        camera.set_frame_rate(max(low, min(high, settings.fps)))
        low, high = camera.get_exposure_time_bounds()
        camera.set_exposure_time(max(low, min(high, settings.exposure * 1000)))
        low, high = camera.get_gain_bounds()
        camera.set_gain(low + (high - low) * settings.gain / 100)

        self.stream = camera.create_stream(None, None)
        if self.stream is None:
            raise RuntimeError('Could not create the USB3 Vision stream.')
        payload = camera.get_payload()
        for _ in range(4):
            self.stream.push_buffer(self.api.Buffer.new_allocate(payload))
        camera.start_acquisition()
        return Settings(camera.get_exposure_time() / 1000, settings.gain,
                        camera.get_frame_rate(), settings.full, settings.still)

    def read(self):
        buffer = self.stream.timeout_pop_buffer(500_000)
        if buffer is None:
            return None
        try:
            if buffer.get_status() != self.api.BufferStatus.SUCCESS:
                return None
            width, height = buffer.get_image_width(), buffer.get_image_height()
            padding, _ = buffer.get_image_padding()
            pixels = bytes(buffer.get_image_data())
            if self.mono12:
                return decode_mono12(width, height, pixels, padding)
            return Image.frombytes('L', (width, height), pixels, 'raw', 'L', width + padding, 1)
        finally:
            self.stream.push_buffer(buffer)

    def close(self):
        if self.stream is not None:
            try:
                self.camera.stop_acquisition()
            finally:
                self.stream = None


class UEyeCamera:
    def __init__(self):
        try:
            from pyueye import ueye
        except (ImportError, OSError) as exc:
            raise RuntimeError(
                "Install the IDS Software Suite ARM64 USB driver, then reconnect."
            ) from exc

        self.api = ueye
        self.handle = ueye.HIDS(0)
        self.buffers = []
        self.opened = self.queued = self.streaming = False
        self.full = None
        self.check(ueye.is_InitCamera(self.handle, None), "Open uEye camera")
        self.opened = True
        try:
            self.configure()
        except Exception:
            self.close()
            raise

    def check(self, result, action):
        if result != self.api.IS_SUCCESS:
            raise RuntimeError(f"{action} failed (uEye {result})")

    def configure(self):
        u, h = self.api, self.handle
        # Use the factory image area for both preview and stills.
        self.check(u.is_ResetToDefault(h), "Load factory camera settings")
        self.check(u.is_SetDisplayMode(h, u.IS_SET_DM_DIB), "Select image memory mode")
        self.check(u.is_SetColorMode(h, u.IS_CM_MONO8), "Select Mono8")
        self.check(u.is_SetExternalTrigger(h, u.IS_SET_TRIGGER_OFF), "Select free run")
        self.full_area = u.IS_RECT()
        self.check(u.is_AOI(h, u.IS_AOI_IMAGE_GET_AOI, self.full_area, u.sizeof(self.full_area)),
                   "Read full image area")

    def set_area(self, full):
        u, h = self.api, self.handle
        self.release_buffers()
        aoi = self.full_area
        self.check(u.is_AOI(h, u.IS_AOI_IMAGE_SET_AOI, aoi, u.sizeof(aoi)), "Set image area")
        aoi = u.IS_RECT()
        self.check(u.is_AOI(h, u.IS_AOI_IMAGE_GET_AOI, aoi, u.sizeof(aoi)), "Read active image area")
        self.width, self.height = aoi.s32Width.value, aoi.s32Height.value
        if min(self.width, self.height) <= 0:
            raise RuntimeError("Camera reported an empty image area")
        for _ in range(4):
            memory, buffer_id = u.c_mem_p(), u.int()
            result = u.is_AllocImageMem(h, self.width, self.height, 8, memory, buffer_id)
            self.check(result, "Allocate image buffer")
            self.buffers.append((memory, buffer_id))
            self.check(u.is_AddToSequence(h, memory, buffer_id), "Add image buffer")

        width, height, depth, pitch = u.int(), u.int(), u.int(), u.int()
        self.check(u.is_InquireImageMem(h, memory, buffer_id, width, height, depth, pitch),
                   "Read image stride")
        self.pitch = pitch.value
        self.check(u.is_ImageQueue(h, u.IS_IMAGE_QUEUE_CMD_INIT, None, 0), "Start image queue")
        self.queued = True
        self.full = full

    def apply(self, settings):
        u, h = self.api, self.handle
        if self.streaming:
            self.check(u.is_StopLiveVideo(h, u.IS_FORCE_VIDEO_STOP), "Pause stream")
            self.streaming = False
            self.check(u.is_ImageQueue(h, u.IS_IMAGE_QUEUE_CMD_FLUSH, None, 0), "Flush image queue")
        if self.full is None:
            self.set_area(True)

        fps = u.double()
        self.check(u.is_SetFrameRate(h, settings.fps, fps), "Set frame rate")
        low, high = u.double(), u.double()
        for command, value in ((u.IS_EXPOSURE_CMD_GET_EXPOSURE_RANGE_MIN, low),
                               (u.IS_EXPOSURE_CMD_GET_EXPOSURE_RANGE_MAX, high)):
            self.check(u.is_Exposure(h, command, value, u.sizeof(value)), "Read exposure range")
        exposure = u.double(max(low.value, min(high.value, settings.exposure)))
        self.check(u.is_Exposure(h, u.IS_EXPOSURE_CMD_SET_EXPOSURE, exposure, u.sizeof(exposure)),
                   "Set exposure")
        self.check(u.is_Exposure(h, u.IS_EXPOSURE_CMD_GET_EXPOSURE, exposure, u.sizeof(exposure)),
                   "Read actual exposure")
        self.check(u.is_SetHardwareGain(h, settings.gain, u.IS_IGNORE_PARAMETER,
                                       u.IS_IGNORE_PARAMETER, u.IS_IGNORE_PARAMETER), "Set gain")
        self.check(u.is_CaptureVideo(h, u.IS_DONT_WAIT), "Start live preview")
        self.streaming = True
        return Settings(exposure.value, settings.gain, fps.value, settings.full)

    def read(self):
        u, h = self.api, self.handle
        address, sequence_id = u.c_mem_p(), u.c_int()
        wait = u.IMAGEQUEUEWAITBUFFER(timeout=500, ppcMem=cast(byref(address), POINTER(u.c_char_p)),
                                      pnMemId=pointer(sequence_id))
        result = u.is_ImageQueue(h, u.IS_IMAGE_QUEUE_CMD_WAIT, wait, u.sizeof(wait))
        if result in (u.IS_TIMED_OUT, u.IS_CAPTURE_STATUS):
            return None
        self.check(result, "Receive image")
        try:
            if not address.value:
                raise RuntimeError("uEye returned an empty image buffer")
            pixels = string_at(address, self.pitch * self.height)
            return Image.frombytes("L", (self.width, self.height), pixels, "raw", "L", self.pitch, 1)
        finally:
            self.check(u.is_UnlockSeqBuf(h, sequence_id, address), "Release image buffer")

    def release_buffers(self):
        if not self.buffers:
            return
        u, h = self.api, self.handle
        if self.queued:
            self.check(u.is_ImageQueue(h, u.IS_IMAGE_QUEUE_CMD_EXIT, None, 0), "Close image queue")
            self.queued = False
        self.check(u.is_ClearSequence(h), "Clear image sequence")
        while self.buffers:
            memory, buffer_id = self.buffers[-1]
            self.check(u.is_FreeImageMem(h, memory, buffer_id), "Free image buffer")
            self.buffers.pop()

    def close(self):
        if not self.opened:
            return
        u, h = self.api, self.handle
        if self.streaming:
            with suppress(Exception):
                u.is_StopLiveVideo(h, u.IS_FORCE_VIDEO_STOP)
        with suppress(Exception):
            self.release_buffers()
        self.opened = False
        u.is_ExitCamera(h)


class DemoCamera:
    def __init__(self):
        self.index = 0
        self.chart = Image.new("L", (1280, 900), 26)
        draw = ImageDraw.Draw(self.chart)
        for i in range(12):
            x = 76 + i * 94
            draw.rectangle((x, 88, x + 93, 185), fill=round(255 * i / 11))
        for i, period in enumerate((2, 4, 8, 16)):
            x0 = 90 + i * 300
            for x in range(x0, x0 + 200, period * 2):
                draw.rectangle((x, 280, x + period - 1, 620), fill=210)
        draw.line((620, 730, 660, 730), fill=240, width=3)
        draw.line((640, 710, 640, 750), fill=240, width=3)

    def apply(self, settings):
        self.settings = settings
        return settings

    def read(self):
        time.sleep(1 / self.settings.fps)
        image = self.chart.copy()
        x = 76 + self.index * 18 % 1088
        ImageDraw.Draw(image).rectangle((x, 792, x + 36, 820), fill=220)
        self.index += 1
        brightness = self.settings.exposure / 12 * (1 + self.settings.gain / 100)
        if self.settings.full:
            image = image.resize((4104, 3006))
        else:
            image = image.resize((1024, 750))
        return image.point(lambda pixel: min(255, round(pixel * brightness)))

    def close(self):
        pass
