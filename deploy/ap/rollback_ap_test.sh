#!/bin/bash
# Roll back only M50 AP and its dedicated nft table; preserve home and direct Ethernet.
set -euo pipefail
[[ $EUID == 0 && $(hostname) == __M50_PI_HOSTNAME__ && $(cat /sys/class/net/eth0/address) == __M50_ETH_MAC_LOWER__ ]]
stage=$(realpath "${1:?source directory}")
ap=99361da2-3a10-4dbc-8f72-c22080879ba5
receipt=/run/m50-ap-test-20261223
(cd "$stage";sha256sum -c SHA256SUMS)
for n in m50-portable-ap.service m50-ap-forward-guard.service;do
 dest=/etc/systemd/system/$n
 if [[ -f $dest ]];then cmp -s "$stage/$n" "$dest" || { echo "Unexpected changed $dest; no deletion";exit 2;};fi
done
if [[ -f /etc/m50-ap-forward-guard.nft ]];then cmp -s "$stage/m50-ap-forward-guard.nft" /etc/m50-ap-forward-guard.nft || exit 2;fi
if [[ -f /etc/systemd/system/m50-portable-ap.service ]];then systemctl disable --now m50-portable-ap.service;fi
if [[ -f "$receipt/checkpoint" ]];then
 cp=$(cat "$receipt/checkpoint");[[ $cp =~ ^/org/freedesktop/NetworkManager/Checkpoint/[0-9]+$ ]]
 busctl call org.freedesktop.NetworkManager /org/freedesktop/NetworkManager org.freedesktop.NetworkManager CheckpointRollback o "$cp" || true
 rm -- "$receipt/checkpoint"
fi
if nmcli -g connection.id connection show uuid "$ap" >/dev/null 2>&1; then
 [[ $(nmcli -g connection.id connection show uuid "$ap") == m50-portable-ap ]]
 nmcli connection delete uuid "$ap"
fi
# Never lift the guard while this AP could be active.
! nmcli -t -f UUID,DEVICE connection show --active |grep -Fq "$ap:"
if [[ -f /etc/systemd/system/m50-ap-forward-guard.service ]];then systemctl disable --now m50-ap-forward-guard.service;fi
for n in /etc/systemd/system/m50-portable-ap.service /etc/systemd/system/m50-ap-forward-guard.service /etc/m50-ap-forward-guard.nft; do [[ ! -f $n ]] || rm -- "$n";done
[[ ! -d "$receipt" ]] || rmdir "$receipt"
systemctl daemon-reload
echo 'Removed only M50 AP/guard. Home and direct link retained.'
