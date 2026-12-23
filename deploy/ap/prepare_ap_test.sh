#!/bin/bash
# Local-only staged source. Root-run only after verified direct Ethernet + stable power.
set -euo pipefail
umask 077
[[ $EUID == 0 && $(hostname) == __M50_PI_HOSTNAME__ && $(tr -d '\000' </proc/device-tree/model) == 'Raspberry Pi 5 Model B Rev 1.1' && $(cat /sys/class/net/eth0/address) == __M50_ETH_MAC_LOWER__ ]]
home=__M50_HOME_UUID__
direct=8ad32179-8f36-4653-97ce-d1f0f080d7b2
ap=99361da2-3a10-4dbc-8f72-c22080879ba5
stage=$(realpath "${1:?AP source directory}")
receipt=/run/m50-ap-test-20261223
profile=/etc/NetworkManager/system-connections/m50-portable-ap.nmconnection
rule=/etc/m50-ap-forward-guard.nft
unit=/etc/systemd/system/m50-ap-forward-guard.service
[[ $(nmcli -g connection.id connection show uuid "$home") == __M50_HOME_PROFILE__ ]]
[[ $(nmcli -g GENERAL.CONNECTION device show eth0) == m50-direct-local && $(nmcli -g connection.uuid connection show m50-direct-local) == "$direct" && $(cat /sys/class/net/eth0/carrier) == 1 ]]
ip -6 -o addr show dev eth0 scope link | grep -Fq '__M50_PI_ETH_IPV6__/'
ip -6 route get __M50_PC_ETH_IPV6__ oif eth0 | grep -q 'dev eth0'
[[ $(nmcli -g WIFI-PROPERTIES.AP device show wlan0) == yes ]]
[[ $(nmcli -t -f UUID,DEVICE connection show --active | awk -F: '$2=="wlan0"{print $1}') =~ ^("$home")?$ ]]
for p in "$receipt" "$profile" "$rule" "$unit"; do [[ ! -e "$p" ]];done
! nmcli -g connection.id connection show uuid "$ap" >/dev/null 2>&1
! nft list table inet m50_ap_guard >/dev/null 2>&1
command -v nft >/dev/null; command -v dnsmasq >/dev/null
python3 - <<'PY'
import json,subprocess,ipaddress
target=ipaddress.ip_network('10.47.3.0/24')
for r in json.loads(subprocess.check_output(['ip','-j','-4','route','show','table','main'])):
    d=r.get('dst','default')
    if d!='default' and target.overlaps(ipaddress.ip_network(d,strict=False)):
        raise SystemExit(f'AP subnet overlaps existing route {d}')
PY
! lsusb -d 1409:8000 >/dev/null || { echo 'Unplug IDS before changes';exit 9; }
for i in $(seq 1 5);do
 f=$(vcgencmd get_throttled|cut -d= -f2);v=$(vcgencmd pmic_read_adc|sed -n 's/.*EXT5V_V.*=\([0-9.]*\)V/\1/p')
 (( (f&15)==0 )) && awk -v x="$v" 'BEGIN{exit !(x>=4.80)}' || { echo 'Power gate failed'; exit 9; }
 sleep 1
done
(cd "$stage"; sha256sum -c SHA256SUMS)
# AP test profile generated only on actual target; root file, never print PSK.
install -d -m700 "$receipt"
python3 "$stage/create_profile.py" "$receipt/profile"
nft -c -f "$stage/m50-ap-forward-guard.nft"
# Own exact files only. Guard protects forwarded wlan0 traffic first; host traffic unaffected.
install -m600 "$stage/m50-ap-forward-guard.nft" "$rule"
install -m644 "$stage/m50-ap-forward-guard.service" "$unit"
systemctl daemon-reload
systemctl start m50-ap-forward-guard.service
nft list table inet m50_ap_guard
systemctl enable m50-ap-forward-guard.service
# Test profile autoconnect=no, no service binding changed.
install -m600 "$receipt/profile" "$profile"
nmcli connection load "$profile"
rm -- "$receipt/profile"
path=$(nmcli -g GENERAL.DBUS-PATH device show wlan0)
[[ $path =~ ^/org/freedesktop/NetworkManager/Devices/[0-9]+$ ]]
raw=$(busctl call org.freedesktop.NetworkManager /org/freedesktop/NetworkManager org.freedesktop.NetworkManager CheckpointCreate aouu 1 "$path" 180 0)
checkpoint=$(printf '%s\n' "$raw"|sed -n 's/^o "\(\/org\/freedesktop\/NetworkManager\/Checkpoint\/[0-9]*\)"$/\1/p')
[[ -n $checkpoint ]]
printf '%s\n' "$checkpoint" >"$receipt/checkpoint"
systemd-run --unit=m50-ap-test-20261223 --collect --no-block /usr/bin/nmcli --wait 40 connection up uuid "$ap" ifname wlan0
echo 'AP activation queued; auto-rollback wlan0 after 180s unless explicit commit. Wired/other profiles untouched. User must verify AP join from phone. No password printed.'
