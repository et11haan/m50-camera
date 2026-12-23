#!/bin/bash
set -euo pipefail
[[ $EUID == 0 ]] || exit 1
A=/home/__M50_PI_USER__/m50-preview
B=$A/oled-boot-backup-20261223
V=$A/phone_preview_v2/viewfinder.py
D=/etc/systemd/system/m50-viewfinder.service.d/20-demand-preview.conf
O=/opt/m50-oled
U=/etc/systemd/system/m50-oled.service
T=/etc/tmpfiles.d/m50-oled.conf
[[ -f $B/installed.sha256 ]] && sha256sum -c "$B/installed.sha256" || { echo 'Installed candidate changed; inspect manually';exit 3;}
[[ -f $B/viewfinder.py.original && -f $B/20-demand-preview.conf.original ]] || exit 3
# Hardware remains unchanged; only own scoped files and unit altered.
systemctl disable --now m50-oled.service
cp -a "$B/viewfinder.py.original" "$V"; cp -a "$B/20-demand-preview.conf.original" "$D"
rm -- "$U" "$T" "$O/oled_boot.py"
rmdir "$O"
systemctl daemon-reload
echo 'OLED rollback complete. Existing viewfinder process not restarted; restart separately after stable-power check.'
