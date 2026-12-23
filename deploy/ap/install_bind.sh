#!/bin/bash
set -euo pipefail
[[ $EUID == 0 && $(hostname) == __M50_PI_HOSTNAME__ && $(cat /sys/class/net/eth0/address) == __M50_ETH_MAC_LOWER__ ]]
stage=$(realpath "${1:?source directory}")
base=/etc/systemd/system/m50-viewfinder.service
old=$base.d
app=/home/__M50_PI_USER__/m50-preview/phone_preview_v2/viewfinder.py
[[ $(sha256sum "$app"|cut -d' ' -f1) == 7caa2a971d2157064a84b67ba265243337d75dfd99ddc5f0e36523228b9e1c0d ]]
[[ $(sha256sum "$base"|cut -d' ' -f1) == 64ebfa2d342df5743572db9cb7870c03fffcf78b3ab3fb3797fb863e8ac79a96 ]]
[[ $(sha256sum "$old/10-low-power.conf"|cut -d' ' -f1) == e2f821b6b11d9e2706118bb1c9137d4f81561c9dbc6584e09b54b65bccbf04f7 ]]
[[ $(sha256sum "$old/20-demand-preview.conf"|cut -d' ' -f1) == 4a4658614870f8f1c88923380ae10b9c73726edf820abc7ab9e48df07c899dbe ]]
[[ $(systemctl show m50-viewfinder.service -p User --value) == __M50_PI_USER__ && $(systemctl show m50-viewfinder.service -p WorkingDirectory --value) == /home/__M50_PI_USER__/m50-preview/phone_preview_v2 ]]
[[ $(nmcli -g GENERAL.CONNECTION device show eth0) == m50-direct-local ]]
[[ $(nmcli -g GENERAL.CONNECTION device show wlan0) == m50-portable-ap ]]
! lsusb -d 1409:8000 >/dev/null || exit 9
for i in $(seq 1 5);do
 f=$(vcgencmd get_throttled|cut -d= -f2);v=$(vcgencmd pmic_read_adc|sed -n 's/.*EXT5V_V.*=\([0-9.]*\)V/\1/p')
 (( (f&15)==0 )) && awk -v x="$v" 'BEGIN{exit !(x>=4.80)}' || exit 9
 sleep 1
done
[[ ! -e /opt/m50-wlan-bind && ! -e "$old/30-approved-wlan-bind.conf" ]]
(cd "$stage";sha256sum -c SHA256SUMS)
mkdir -m755 /opt/m50-wlan-bind
rollback(){ rm -f -- "$old/30-approved-wlan-bind.conf" /opt/m50-wlan-bind/bind_approved_wlan.py; rmdir /opt/m50-wlan-bind; systemctl daemon-reload || true; }
trap rollback ERR
install -m644 "$stage/bind_approved_wlan.py" /opt/m50-wlan-bind/bind_approved_wlan.py
install -m644 "$stage/30-approved-wlan-bind.conf" "$old/30-approved-wlan-bind.conf"
systemd-analyze verify "$base"
systemctl daemon-reload
trap - ERR
systemctl show m50-viewfinder.service -p ExecStartPre -p ExecStart
echo 'Exact new bind override staged; no restart. Existing auth, camera and OLED flags unchanged. Service uses approved wlan0 IP only on next start.'
