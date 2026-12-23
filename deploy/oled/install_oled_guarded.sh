#!/bin/bash
# Deliberately not an EEPROM/boot-order installer. No reboot; separate start test.
set -euo pipefail
[[ $EUID == 0 ]] || { echo 'Run under sudo only after verified stable power'; exit 1; }
S=$(realpath "${1:?staging directory}")
A=/home/__M50_PI_USER__/m50-preview
V=$A/phone_preview_v2/viewfinder.py
D=/etc/systemd/system/m50-viewfinder.service.d/20-demand-preview.conf
B=$A/oled-boot-backup-20261223
O=/opt/m50-oled
U=/etc/systemd/system/m50-oled.service
T=/etc/tmpfiles.d/m50-oled.conf
OLD=f78e32808bdcaf709f6ae7b554ac460029252155920da51b0835f54b52d2944c
[[ $(cat /proc/device-tree/model | tr -d '\0') = *'Raspberry Pi 5'* ]] || exit 2
[[ $(hostname) = '__M50_PI_HOSTNAME__' ]] || exit 2
if lsusb -d 1409:8000 >/dev/null; then echo 'Unplug IDS camera before writes'; exit 9; fi
for _ in $(seq 1 5); do
 f=$(vcgencmd get_throttled |cut -d= -f2)
 (( (f & 15) == 0 )) || { echo 'Active power/thermal fault'; exit 9; }
 v=$(vcgencmd pmic_read_adc | sed -n 's/.*EXT5V_V.*=\([0-9.]*\)V/\1/p')
 awk -v x="$v" 'BEGIN{exit !(x>=4.80)}' || { echo 'Input <4.80V stop'; exit 9; }
 sleep 1
done
[[ $(sha256sum "$V"|cut -d' ' -f1) == "$OLD" ]] || { echo 'Deployed viewfinder differs; review';exit 3; }
[[ -f $D ]] && grep -Fq -- '--demand-preview' "$D" && ! grep -Fq -- '--oled' "$D" || exit 3
[[ -c /dev/i2c-1 ]] || { echo 'Enable/verify I2C first, separate guarded boot configuration';exit 4; }
getent group plugdev >/dev/null; id -nG __M50_PI_USER__ |grep -qw plugdev
/usr/bin/python3 -c 'import PIL; from PIL import ImageDraw,ImageFont'
for p in "$B" "$O" "$U" "$T"; do [[ ! -e $p ]] || { echo "Would overwrite $p";exit 3;};done
( cd "$S"; sha256sum -c SHA256SUMS )
mkdir -m 700 "$B"
cp -a "$V" "$B/viewfinder.py.original"; cp -a "$D" "$B/20-demand-preview.conf.original"
# Back up exact original before any change. Restore automatically on partial error.
changed=0
rollback(){
 if (( changed )); then
  cp -a "$B/viewfinder.py.original" "$V"; cp -a "$B/20-demand-preview.conf.original" "$D"
  systemctl disable m50-oled.service >/dev/null 2>&1 || true
  for p in "$U" "$T" "$O/oled_boot.py";do [[ ! -f $p ]] || rm -- "$p";done
  rmdir "$O" 2>/dev/null || true
  systemctl daemon-reload || true
 fi
}
trap rollback ERR
changed=1
install -d -m 755 "$O"
install -m 644 "$S/oled_boot.py" "$O/oled_boot.py"
install -m 644 "$S/m50-oled.service" "$U"
install -m 644 "$S/m50-oled.conf" "$T"
install -o "$(stat -c %u "$V")" -g "$(stat -c %g "$V")" -m "$(stat -c %a "$V")" "$S/viewfinder.py" "$V"
install -m 644 "$S/20-demand-preview.conf" "$D"
systemd-analyze verify "$U" /etc/systemd/system/m50-viewfinder.service
systemd-tmpfiles --create "$T"
systemctl daemon-reload
systemctl enable m50-oled.service
sha256sum "$V" "$D" "$U" "$T" "$O/oled_boot.py" > "$B/installed.sha256"
changed=0
trap - ERR
echo 'Staged OLED files and enabled boot service. No camera restart/reboot; independently test power, display and service start.'
