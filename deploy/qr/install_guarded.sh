#!/bin/bash
set -euo pipefail
umask 077
s=$(realpath "${1:?source directory}")
[[ $EUID == 0 && $(hostname) == __M50_PI_HOSTNAME__ && $(cat /sys/class/net/eth0/address) == __M50_ETH_MAC_LOWER__ ]]
[[ $(nmcli -g GENERAL.CONNECTION device show eth0) == m50-direct-local ]]
[[ $(nmcli -t -f UUID,DEVICE connection show --active|grep ':wlan0$') == '99361da2-3a10-4dbc-8f72-c22080879ba5:wlan0' ]]
systemctl is-active --quiet m50-ap-forward-guard.service
nft list table inet m50_ap_guard >/dev/null
for i in $(seq 1 5);do
 f=$(vcgencmd get_throttled|cut -d= -f2);v=$(vcgencmd pmic_read_adc|sed -n 's/.*EXT5V_V.*=\([0-9.]*\)V/\1/p')
 (( (f&15)==0 )) && awk -v x="$v" 'BEGIN{exit !(x>=4.80)}' || { echo 'Power gate failed';exit 9; };sleep 1
done
base=/home/__M50_PI_USER__/m50-preview/phone_preview_v2
wrap=/opt/m50-wlan-bind/bind_approved_wlan.py
oled=/opt/m50-oled/oled_boot.py
b=/home/__M50_PI_USER__/m50-preview/ap-qr-backup-20261223
guard=/etc/systemd/system/m50-ap-input-guard.service
rule=/etc/m50-ap-input-guard.nft
apdrop=/etc/systemd/system/m50-portable-ap.service.d/20-input-guard.conf
appdrop=/etc/systemd/system/m50-viewfinder.service.d/40-ap-input-guard.conf
check(){ [[ $(sha256sum "$1"|cut -d' ' -f1) == "$2" ]]; }
check "$base/viewfinder.py" 7caa2a971d2157064a84b67ba265243337d75dfd99ddc5f0e36523228b9e1c0d
check "$base/index.html" aeda390e032bef7acbae9e7c6f03dfe7d26490c73a746eb11f31f8256f336433
check "$oled" fa3d48e0a57e0d21abe781a28089e58431e178a5a2adbf4b190cb827ddf5efbe
check "$wrap" 2256c62265c926d4affc73429d26d36d37a347dcde59f1352efce01c2e8390cb
check /etc/systemd/system/m50-viewfinder.service.d/30-approved-wlan-bind.conf 2e59947e81ed23034a030df67c1d0cf4bf2c5ae3237c900123759a9285da1279
for p in "$b" "$guard" "$rule" "$apdrop" "$appdrop";do [[ ! -e $p ]];done
! nft list table inet m50_ap_input_guard >/dev/null 2>&1
(cd "$s";sha256sum -c SHA256SUMS)
nft -c -f "$s/m50-ap-input-guard.nft"
mkdir -m700 "$b"
cp -a "$base/viewfinder.py" "$base/index.html" "$oled" "$wrap" "$b/"
# Guard FIRST, source never becomes active without it.
install -m600 "$s/m50-ap-input-guard.nft" "$rule"
install -m644 "$s/m50-ap-input-guard.service" "$guard"
install -d -m755 "$(dirname "$apdrop")"
install -m644 "$s/require-input-guard.conf" "$apdrop"
install -m644 "$s/require-input-guard.conf" "$appdrop"
systemd-analyze verify "$guard" /etc/systemd/system/m50-portable-ap.service /etc/systemd/system/m50-viewfinder.service
systemctl daemon-reload
systemctl start m50-ap-input-guard.service
systemctl is-active --quiet m50-ap-input-guard.service
nft list table inet m50_ap_input_guard
systemctl enable m50-ap-input-guard.service
replace(){
 src=$1;dest=$2
 t=$(mktemp "${dest}.m50-qr.XXXXXX")
 install -o "$(stat -c %u "$dest")" -g "$(stat -c %g "$dest")" -m "$(stat -c %a "$dest")" "$src" "$t"
 mv -T -- "$t" "$dest"
}
onfail(){ echo 'Partial source install; reverting originals; guard remains safe'; cp -a "$b/viewfinder.py" "$base/viewfinder.py"; cp -a "$b/index.html" "$base/index.html"; cp -a "$b/oled_boot.py" "$oled"; cp -a "$b/bind_approved_wlan.py" "$wrap"; }
trap onfail ERR
replace "$s/viewfinder.py" "$base/viewfinder.py"
replace "$s/index.html" "$base/index.html"
replace "$s/oled_boot.py" "$oled"
replace "$s/bind_approved_wlan.py" "$wrap"
python3 - <<'PY'
import ast
for p in ('/home/__M50_PI_USER__/m50-preview/phone_preview_v2/viewfinder.py','/opt/m50-oled/oled_boot.py','/opt/m50-wlan-bind/bind_approved_wlan.py'):
    ast.parse(open(p).read())
PY
sha256sum "$base/viewfinder.py" "$base/index.html" "$oled" "$wrap" "$guard" "$rule" "$apdrop" "$appdrop" >"$b/installed.sha256"
trap - ERR
echo 'Installed guard and exact code. No restart. After approved short interruption, restart ONLY viewfinder and OLED.'
