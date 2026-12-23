#!/bin/bash
# Install new drop-in/helper only. No NM restart or connection change.
set -euo pipefail
s=$(realpath "${1:?source directory}")
[[ $EUID == 0 && $(hostname) == __M50_PI_HOSTNAME__ && $(cat /sys/class/net/eth0/address) == __M50_ETH_MAC_LOWER__ ]]
[[ $(nmcli -g GENERAL.CONNECTION device show eth0) == m50-direct-local ]]
[[ $(nmcli -g connection.id connection show uuid 99361da2-3a10-4dbc-8f72-c22080879ba5) == m50-portable-ap ]]
for name in m50-ap-forward-guard.service m50-ap-input-guard.service; do systemctl is-active --quiet "$name"; done
for t in m50_ap_guard m50_ap_input_guard;do nft list table inet "$t" >/dev/null;done
for i in $(seq 1 5);do
 f=$(vcgencmd get_throttled|cut -d= -f2);v=$(vcgencmd pmic_read_adc|sed -n 's/.*EXT5V_V.*=\([0-9.]*\)V/\1/p')
 (( (f&15)==0 )) && awk -v x="$v" 'BEGIN{exit !(x>=4.80)}' || { echo 'Power gate failed';exit 9; };sleep 1
done
unit=/etc/systemd/system/m50-portable-ap.service
d=$unit.d
orig=$d/20-input-guard.conf
drop=$d/30-wlan-ready.conf
helper=/usr/local/libexec/m50-wlan-ready.py
backup=/root/m50-ap-boot-ready-backup-20261223
[[ $(sha256sum "$unit"|cut -d' ' -f1) == 7cd46fe7039e138885600e4f013ac7a9290cc7bc54f6d716da359147ccb25f2c ]]
# Exact existing dependency drop-in preserved.
[[ $(sha256sum "$orig"|cut -d' ' -f1) == 0d52a216e36ef91b40ecad445a1862cc6ec106fa68fe18344b4db0710e5f3c8b ]]
for p in "$drop" "$helper" "$backup";do [[ ! -e $p ]];done
(cd "$s";sha256sum -c SHA256SUMS)
install -d -m700 "$backup"
cp -a "$unit" "$orig" "$backup/"
sha256sum "$unit" "$orig" > "$backup/original.sha256"
[[ -d /usr/local/libexec ]] || install -d -m755 /usr/local/libexec
install -m644 "$s/m50-wlan-ready.py" "$helper"
install -m644 "$s/30-wlan-ready.conf" "$drop"
rollback(){ rm -f -- "$drop" "$helper"; systemctl daemon-reload || true; }
trap rollback ERR
python3 -c 'import ast;ast.parse(open("/usr/local/libexec/m50-wlan-ready.py").read())'
systemd-analyze verify "$unit"
systemctl daemon-reload
sha256sum "$drop" "$helper" >"$backup/installed.sha256"
trap - ERR
systemctl show m50-portable-ap.service -p ExecStartPre -p Restart -p RestartUSec -p StartLimitIntervalUSec -p StartLimitBurst -p TimeoutStartUSec
echo 'Boot wait/retry installed; no service start/restart done. If failed/inactive, root may reset-failed then start AP. If active, leave it alone.'
