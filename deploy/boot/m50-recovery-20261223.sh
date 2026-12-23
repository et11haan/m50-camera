#!/bin/bash
# One-time offline recovery. No EEPROM, no power limit override, no passwords, no reboot.
set -euo pipefail
boot=/boot/firmware
stage=$boot/m50-recovery-20261223
log=/run/m50-recovery-20261223.log
exec > >(tee -a "$log") 2>&1
normal(){ systemctl start --no-block multi-user.target || true; }
trap normal EXIT
printf 'M50 one-time recovery started\n'
# Verify exact device identity and actual boot filesystem before touching persistent media.
[[ $EUID == 0 && $(hostname) == __M50_PI_HOSTNAME__ ]] || { echo 'Hostname mismatch';exit 2; }
model=$(tr -d '\000' </proc/device-tree/model)
[[ $model == 'Raspberry Pi 5 Model B Rev 1.1' && $(cat /sys/class/net/eth0/address) == __M50_ETH_MAC_LOWER__ ]] || { echo 'Hardware mismatch';exit 2; }
[[ " $(cat /proc/cmdline) " == *' m50_recovery=20261223 '* ]] || { echo 'Recovery marker absent'; exit 2; }
[[ $(findmnt -n -o FSTYPE --target "$boot") == vfat && $(findmnt -n -o TARGET --target "$boot") == "$boot" ]] || { echo 'Boot filesystem not mounted';exit 2; }
[[ $(findmnt -n -o SOURCE /) == /dev/sda2 && $(findmnt -n -o SOURCE --target "$boot") == /dev/sda1 ]] || { echo 'Boot/root device mismatch';exit 2; }
[[ -d "$stage" && ! -L "$stage" ]] || exit 2
# Verify exact original and modified command-line bytes. No trusting FAT filename unless hash check passes.
(cd "$stage"; sha256sum -c original.sha256; sha256sum -c payload.sha256)
expected=$(awk '{print $1}' "$stage/modified.sha256")
[[ $(sha256sum "$boot/cmdline.txt"|cut -d' ' -f1) == "$expected" ]] || { echo 'Unexpected current cmdline; no writes';exit 2; }
# Guard first write. If power weak, do not self-restore; user can restore backup on PC.
! lsusb -d 1409:8000 >/dev/null || { echo 'Camera connected; no persistent writes';exit 9; }
for i in 1 2 3 4 5; do
 flags=$(vcgencmd get_throttled|cut -d= -f2);v=$(vcgencmd pmic_read_adc|sed -n 's/.*EXT5V_V.*=\([0-9.]*\)V/\1/p')
 printf 'Power sample %s %s %sV\n' "$i" "$flags" "$v"
 (( (flags & 15) == 0 )) && awk -v x="$v" 'BEGIN{exit !(x>=4.80)}' || { echo 'Power gate failed; no persistent writes';exit 9; };sleep 1
done
# Self-restore original exact command line BEFORE creating rootfs files. Known original also saved off-Pi.
tmp=$boot/cmdline.m50-restore.tmp
[[ ! -e "$tmp" ]] || { echo 'Unexpected restore temp exists';exit 2; }
cp -- "$stage/cmdline.original" "$tmp"
orig=$(awk '{print $1}' "$stage/original.sha256")
[[ $(sha256sum "$tmp"|cut -d' ' -f1) == "$orig" ]]
sync -f "$tmp"
mv -T -- "$tmp" "$boot/cmdline.txt"
sync -f "$boot/cmdline.txt"
[[ $(sha256sum "$boot/cmdline.txt"|cut -d' ' -f1) == "$orig" ]] || { echo 'Critical: cmdline restore mismatch';exit 2; }
printf 'Original cmdline restored and checksum verified; next boot normal.\n'
# Exact separately named profile. No edits to existing netplan or home WLAN; no gateway, no DNS.
new=8ad32179-8f36-4653-97ce-d1f0f080d7b2
profile=/etc/NetworkManager/system-connections/m50-direct-local.nmconnection
[[ -d /etc/NetworkManager/system-connections && ! -e "$profile" ]] || { echo 'Direct profile exists or NetworkManager path missing; inspect manually';exit 2; }
! grep -Rqs -- "$new" /etc/NetworkManager/system-connections /run/NetworkManager/system-connections || { echo 'Direct UUID already present';exit 2; }
install -o root -g root -m600 "$stage/m50-direct-local.nmconnection" "$profile"
printf 'New dedicated Ethernet link-local profile created; original home and netplan remain untouched.\n'
# Direct management comes first; do not make SSH recovery dependent on optional OLED.
# NetworkManager may be starting concurrently during normal boot. Bound the wait.
for _ in $(seq 1 25); do
 systemctl is-active --quiet NetworkManager.service && break
 sleep 1
done
if systemctl is-active --quiet NetworkManager.service; then
 if nmcli --wait 10 connection load "$profile"; then
  nmcli --wait 30 connection up uuid "$new" ifname eth0 || echo 'Direct activation did not complete; persisted profile available on next boot'
 else
  echo 'NM reload failed; profile remains available next boot, original untouched'
 fi
else
 echo 'NetworkManager still starting; persisted profile available for autoconnect'
fi
# Optional exact prior OLED package, only if reviewed switch file is present; safe staged installer rechecks power/IDS/source and preserves originals.
if [ -f "$stage/INSTALL_OLED" ];then
 ram=/dev/shm/m50-oled-bootstrap-20261223
 [[ ! -e "$ram" ]] || { echo 'Existing OLED RAM stage; skip OLED';exit 2; }
 install -d -m700 "$ram"
 python3 -m zipfile -e "$stage/m50_candidate_exact_paths.zip" "$ram"
 (cd "$ram"; sha256sum -c SHA256SUMS)
 bash "$ram/install_oled_guarded.sh" "$ram"
 systemctl start --no-block m50-oled.service
fi
printf 'Recovery done. No forced reboot. Check direct SSH host fingerprint and active profile.\n'
