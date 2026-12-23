# M50 handheld IDS camera / Raspberry Pi viewfinder

Portable monochrome camera prototype. Browser-based viewfinder, camera controls, original PNGs, native photo tickets and ZIP downloads. Raspberry Pi 5 / Ubuntu 24.04; IDS U3 camera through Aravis. The camera runs a single acquisition owner and serves the latest frame, rather than adding a network frame queue.

## Quick usage

1. Boot from the already-prepared USB system disk on a supply that can comfortably power the Pi plus camera and USB media. Use the approved power arrangement; do not override undervoltage protections.
2. Join the device's WPA2 **M50-Camera** wireless network using the password configured locally.
3. Open http://10.47.3.1:8080 on that isolated network. During the first 120 seconds after Linux boots, the OLED can show this URL as a QR code, provided the AP is active and the browser has not already opened the viewfinder. Power/thermal warnings always take priority.

The isolated AP accepts its WPA2 clients without a second private URL key. Home Wi-Fi still requires the original private URL token. The Ethernet link is management-only, not a WAN gateway, public listener or Internet-sharing network.

## Source layout

- `camera_source.py`: IDS and demo-camera acquisition.
- `phone_preview_v2/`: exact current deployed viewfinder, HTML, independent OLED daemon, fixed QR generator, source-level tests.
- `deploy/`: systemd, NetworkManager, and nftables deployment templates. **Do not execute unchanged**: they intentionally omit device-specific identifiers, user/home paths and configuration values. Fill placeholders from locally verified readbacks, re-review expected installed hashes and manifests, and keep local credentials outside the repo.
- `docs/DEPLOYMENT_AND_VALIDATION.md`: architecture, setup, boot limits, measured results and rollback.

## Offline tests

With Python 3 plus Pillow available, from the repository root:

```
cd phone_preview_v2
python generate_fixed_qr.py
python -m unittest discover -v
```

The QR tests use generated synthetic patterns; no camera or photographs are needed. For live camera deployment use Ubuntu's appropriate Aravis packages and verified udev rules. Do not use test/demo instructions to override real hardware protection.

No passwords, private URL keys, temporary SSH keys, captures, calibration/boot disk backups, logs or private device records are committed.
