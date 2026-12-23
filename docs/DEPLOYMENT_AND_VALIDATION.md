# Deployment and validation, 2026-12-23

## Boot and power

- Raspberry Pi 5, Ubuntu 24.04, USB-root disk. The prior EEPROM boot sequence (SD, NVMe, USB) was left unchanged; the USB disk booted successfully. Firmware-level automatic boot behavior and a hands-off normal cold boot with IDS attached have **not** been qualified yet. Do not promise that a physical reset is never needed: undervoltage or unsupported upstream supply can still stall hardware.
- The one-time FAT recovery restored the exact prior command line before any persistent root filesystem write, then installed a direct Ethernet link-local profile and independent OLED service. It verified exact disk identity/model/MAC, local boot/root mounts, original hashes, camera absent, and five stable PMIC samples before writing. A raw backup of original command line/boot partition was retained locally; no format/repair/reinstall, EEPROM update, or increased USB current override.
- Headless default target changed to multi-user; no desktop needed. One-time recovery boot took 112s including 43s recovery; normal cold-boot time is unmeasured. Do not use this figure as steady boot latency.
- Pi 5 power supply needs appropriate 5V current capacity, especially with USB boot disk, IDS and hub. Supply droop was historically observed with a weaker supply. PMIC rail telemetry is not whole-system wattage. Use a properly isolated regulated hub/power arrangement and inline meter for total draw. No software can safely remove the limitation of insufficient physical power.

## Direct link and secure AP

Direct Ethernet uses its own connection with IPv4 link-local and IPv6 link-local EUI-64, no default gateway or DNS. Preserve existing Wi-Fi profile/settings and the Windows host's separate Wi-Fi. On target, verify exact device, profile UUID and route before setup; use a scoped NetworkManager device checkpoint for wlan0 changes. The portable AP is WPA2-AES, CCMP, WPS disabled, 10.47.3.1/24, DHCP provided by NetworkManager. Its unique password is generated on target, stored only in a root-owned mode 0600 profile; a user may replace it privately. Do not put the password in command history, documents, FAT or Git.

A dedicated nftables forward chain drops all packets forwarded between wlan0 and other interfaces, even if another uplink appears. Host INPUT/OUTPUT is unaffected. The AP boot service requires that guard and NetworkManager; the AP profile itself deliberately has autoconnect=no, so the guard is mandatory before portable startup. No route changes or Internet sharing on the Windows computer.

Independent nftables INPUT guard protects only destination 10.47.3.1 TCP 8080, accepting ingress wlan0 or local loopback, dropping all other interfaces and rejecting wlan0 source addresses outside the AP subnet. Port 8080 binds the exact approved WLAN IPv4 only, never 0.0.0.0. The app requires active approved network UUID, exact local socket IP/port, source client .2-.254, expected Host, acceptable Origin/Sec-Fetch-Site and a same-origin custom browser header for AP-only authorization. Other requests require the existing key. Loopback without key and forged custom header is denied; loopback with old key works. Native photo and batch routes keep their original short-lived per-photo/one-use batch tickets. No wildcard listener or home-network auth relaxation. Access assumes AP credentials are shared only with trusted clients. HTTP is deliberately local and not suitable for public network exposure.

## OLED

SSD1306 128x64 on physical Pi pins 1=3.3V, 3=GPIO2 SDA, 5=GPIO3 SCL, 6=GND; confirm actual module silk order, power off for wiring. Linux bus /dev/i2c-1, address 0x3c (0x3d alternative only if an actual address ACK confirms). Independent root-owned boot service comes up before viewfinder; app only publishes atomic raster frames in /run/m50-oled. Early boot status, PMIC/thermal warnings and status are separate from camera acquisition. No pre-OS screen: the OLED cannot report before Linux can initialize I2C.

Boot QR encodes uppercase scheme HTTP://10.47.3.1:8080 (case-insensitive URI scheme), QR version 1-L alphanumeric, 21x21 modules, 4-module quiet zone, 2 physical pixels/module=58x58. Fixed matrix, no runtime QR dependency. A volatile marker records first authorized AP browser status/frame; QR disappears then or at 120s elapsed Linux boot, whichever comes earlier. Critical power or thermal warning always supersedes QR. No QR shown on an already-running boot past120s. Hardware cold boot/physical phone scan remains an acceptance check.

## Verified actual deployed source snapshot

| File | Actual deployed SHA-256 |
|---|---|
| viewfinder.py | 17f1b79ba334ce3bc9bb715a881a7d04798a6deaca68b0787e467c80cfdc5a2e |
| index.html | 3cbd4c3fb6c00721eb0093b01966cef746fb4a947403464a27689501e68fa7ae |
| oled_boot.py | f6d1119e3fe8e9ff7530dfbbfe286ae3d59c0db02d855d53c1d3901ece0b5a8b |
| bound WLAN wrapper (exact local version, not the redacted template) | 286a01bcb8fa6cd035e1ebee5853f1d2f8e595c32226ff26bd53f15f93a8099c |

Actual source hashes of viewfinder/index/OLED match the three files here, byte for byte. The deployment wrapper and device-targeted scripts have local identity placeholders intentionally; their hashes differ from exact deployed versions. The camera acquisition and control dependencies are source from the existing local project, not individually live-hash-verified. Scripts are reference templates, NOT a universal unattended installer. Do not weaken identity, power, checksum, no-camera or rollback gates to make them execute on another system.

## Verification results

- Wired profile active and camera AP + direct management coexisted. The portable AP joined by real iPhone client; actual no-fragment browser access created the volatile marker. After guarded update, actual listener was only 10.47.3.1:8080. Local no-key and forged header requests returned HTTP403; old key returned HTTP200. Actual camera preview 12.00056fps, width480, no reported acquisition error or reconnect. Authenticated real JPEG returned 200. No photos captured for this test.
- Live camera and hub power samples 4.87–4.94V, active flags0; not a whole-system wattage or thermal endurance qualification. OLED ACK 0x3c, 0x3d no ACK, physical display confirmed after wiring correction.
- Source-only AP trust fixtures checked bound address, source range, exact Host, Origin, custom header, active UUID, rejected home/wildcard/wired/gateway/loopback implicit trust. One-second active profile cache tested positive and negative expiry. QR gating tested warning/marker/120s. Independent OpenCV 5.0 decoded exact 58x58 QR, full128x64 OLED raster and 4x nearest rendition to the correct URI.
- Pending: hands-off cold boot after unplug/reconnect including hub/camera, physical QR scan before marker/timeout, sustained power/current and home-network actual recheck. Do not infer these from source tests.

## Rollback

Keep all original binaries and config bytes, checksums and file modes/owners locally. The actual setup retained exact original source backups, original home and original direct cable profiles. Changes were separated into guarded steps: wired profile, OLED, AP forward guard/boot service, app bind, then AP-only auth/input guard/QR. Never disable the input guard while an AP-trust app process is running. Revert exact original viewfinder and wrapper, restart app to restore keyed auth before lifting the AP input guard; leave AP forwarding guard active until AP is inactive/deleted. For AP rollback remove only exact newly named profile and service plus the dedicated guard. Do not delete existing home/netplan. Keep direct SSH proof before committing wireless changes. For boot fallback restore original command line to the exact verified USB FAT partition; never format, repair or overwrite an ambiguous disk.

Offline repository qualification: 47 unittest cases passed in 8.426 seconds on the source snapshot, plus the AP/QR script fixtures and independent decoder above. All staged Bash templates passed syntax validation and the PowerShell FAT writer parsed with zero errors. These are source tests only; they do not qualify a new hardware deployment.

## Cold-boot AP readiness correction (same day)

A genuine cold USB boot with the IDS camera connected reached Linux and the independent OLED service, but the AP service initially failed: NetworkManager reported wlan0 device not available when the boot oneshot tried to start. WLAN became ready later (state30 disconnected), both forward and input guards were active. This was a device-readiness race, not a credential or firmware failure. Manual activation of the existing AP succeeded after three fresh readings 4.94594/4.94996/4.94862V, active flags0; no NetworkManager restart.

Installed a separate exact systemd drop-in and root-only, read-only readiness helper (new files only; original AP unit and input guard dependency backed up with exact hashes). It waits at most45 seconds for wlan0 state30 or state100 with approved connection, AP capability and both guard services/tables active. Existing activation command remains unchanged. Restart=on-failure, 4s delay, StartLimitInterval=300s, Burst=3, TimeoutStart=100s; no indefinite loop. The actual target systemd verification, daemon-reload and effective property readback all passed. Actual helper returned **wlan0 ready and both mandatory guards active**, with portable AP active at 10.47.3.1. No network restart. The helper and installer in Git have local identity placeholders; source-only test suite passed 10 virtual-clock fixtures (immediate/delayed readiness, 45s timeout, missing capability/device, approved/unapproved active connection, inactive guard/missing nft table).

Exact locally installed bundle SHA256: 0b3ba4a4fd1750a92e7bdb8a4e710ca0731f1c722916303070b19c7cf5d76a60. Exact actual drop-in SHA256: 34500810540e34c31851a3a03c6c43f62a0417273951af37867595161ac341f7. Exact actual helper SHA256 (before redaction): 963221f2f5c54a4f70c88be856c7d5683cccda4fce03c55809ec7774805ab920. These digests are provenance only; do not expect a redacted template to match the actual live configuration. A second hands-off cold boot after the correction and physical phone QR scan remain untested.
