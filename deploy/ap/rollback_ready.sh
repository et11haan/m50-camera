#!/bin/bash
set -euo pipefail
[[ $EUID == 0 && $(hostname) == __M50_PI_HOSTNAME__ ]]
b=/root/m50-ap-boot-ready-backup-20261223
sha256sum -c "$b/original.sha256"
sha256sum -c "$b/installed.sha256"
rm -- /etc/systemd/system/m50-portable-ap.service.d/30-wlan-ready.conf /usr/local/libexec/m50-wlan-ready.py
systemctl daemon-reload
echo 'Removed only exact new boot readiness drop-in/helper; AP remains unchanged.'
