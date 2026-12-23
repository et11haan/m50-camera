#!/bin/bash
# Explicit commit only after user confirms phone joined WPA2 AP + stable wired continuity.
set -euo pipefail
[[ $EUID == 0 && $(hostname) == __M50_PI_HOSTNAME__ && $(cat /sys/class/net/eth0/address) == __M50_ETH_MAC_LOWER__ ]]
stage=$(realpath "${1:?source directory}")
receipt=/run/m50-ap-test-20261223
ap=99361da2-3a10-4dbc-8f72-c22080879ba5
unit=/etc/systemd/system/m50-portable-ap.service
[[ $(nmcli -g GENERAL.CONNECTION device show eth0) == m50-direct-local ]]
[[ $(nmcli -t -f UUID,DEVICE connection show --active | grep -E ':wlan0$') == "${ap}:wlan0" ]]
ip -o -4 addr show dev wlan0 | grep -Fq '10.47.3.1/24'
systemctl is-active --quiet m50-ap-forward-guard.service
nft list table inet m50_ap_guard | grep -Fq 'iifname "wlan0" oifname != "wlan0"'
nft list table inet m50_ap_guard | grep -Fq 'iifname != "wlan0" oifname "wlan0"' || nft list table inet m50_ap_guard | grep -Fq 'oifname "wlan0" iifname != "wlan0"'
[[ $(nmcli -g connection.autoconnect connection show uuid "$ap") == no ]]
[[ ! -e "$unit" && -f "$receipt/checkpoint" ]]
checkpoint=$(cat "$receipt/checkpoint"); [[ $checkpoint =~ ^/org/freedesktop/NetworkManager/Checkpoint/[0-9]+$ ]]
(cd "$stage";sha256sum -c SHA256SUMS)
# AP never autoconnects by itself: only dedicated service with mandatory guard can start it.
install -m644 "$stage/m50-portable-ap.service" "$unit"
systemd-analyze verify "$unit" /etc/systemd/system/m50-ap-forward-guard.service
systemctl daemon-reload
systemctl enable m50-portable-ap.service
if ! busctl call org.freedesktop.NetworkManager /org/freedesktop/NetworkManager org.freedesktop.NetworkManager CheckpointDestroy o "$checkpoint";then
 systemctl disable m50-portable-ap.service
 echo 'Checkpoint expired or commit failed; boot activation disabled. Review state.'
 exit 2
fi
rm -- "$receipt/checkpoint"; rmdir "$receipt"
echo 'Committed portable AP boot service, requires active forwarding guard. AP profile remains standalone autoconnect=no (fail closed). Home and Ethernet unchanged.'
