#!/bin/bash
set -euo pipefail
[[ $EUID == 0 && $(hostname) == __M50_PI_HOSTNAME__ ]]
s=$(realpath "${1:?source directory}")
b=/home/__M50_PI_USER__/m50-preview/ap-qr-backup-20261223
base=/home/__M50_PI_USER__/m50-preview/phone_preview_v2
wrap=/opt/m50-wlan-bind/bind_approved_wlan.py;oled=/opt/m50-oled/oled_boot.py
guard=/etc/systemd/system/m50-ap-input-guard.service;rule=/etc/m50-ap-input-guard.nft
apdrop=/etc/systemd/system/m50-portable-ap.service.d/20-input-guard.conf
appdrop=/etc/systemd/system/m50-viewfinder.service.d/40-ap-input-guard.conf
sha256sum -c "$b/installed.sha256"
cp -a "$b/viewfinder.py" "$base/viewfinder.py"
cp -a "$b/index.html" "$base/index.html"
cp -a "$b/oled_boot.py" "$oled"
cp -a "$b/bind_approved_wlan.py" "$wrap"
# Stop/restart original auth code BEFORE removing spoof guard.
systemctl restart m50-viewfinder.service m50-oled.service
for p in "$apdrop" "$appdrop";do cmp -s "$s/require-input-guard.conf" "$p";rm -- "$p";done
systemctl daemon-reload
systemctl disable --now m50-ap-input-guard.service
cmp -s "$s/m50-ap-input-guard.service" "$guard";cmp -s "$s/m50-ap-input-guard.nft" "$rule"
rm -- "$guard" "$rule";systemctl daemon-reload
echo 'Original authenticated app/OLED restored; only exact QR guard removed. AP forward guard untouched.'
