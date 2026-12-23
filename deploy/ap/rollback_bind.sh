#!/bin/bash
set -euo pipefail
[[ $EUID == 0 && $(hostname) == __M50_PI_HOSTNAME__ ]]
stage=$(realpath "${1:?source directory}")
p=/etc/systemd/system/m50-viewfinder.service.d/30-approved-wlan-bind.conf
b=/opt/m50-wlan-bind/bind_approved_wlan.py
cmp -s "$stage/30-approved-wlan-bind.conf" "$p"
cmp -s "$stage/bind_approved_wlan.py" "$b"
rm -- "$p" "$b";rmdir /opt/m50-wlan-bind
systemctl daemon-reload
echo 'Removed only exact added override; original fragment and earlier overrides retained. No restart.'
