#!/bin/bash
set -euo pipefail
receipt=/dev/shm/m50-direct-checkpoint-20261223.txt
new=8ad32179-8f36-4653-97ce-d1f0f080d7b2
[[ $EUID == 0 && $(hostname) == __M50_PI_HOSTNAME__ && $(cat /sys/class/net/eth0/address) == __M50_ETH_MAC_LOWER__ ]]
[[ $(nmcli -g GENERAL.CONNECTION device show eth0) == m50-direct-local ]]
[[ $(nmcli -g connection.uuid connection show m50-direct-local) == "$new" ]]
[[ $(nmcli -g GENERAL.STATE device show eth0) == '100 (connected)' ]]
[[ -f "$receipt" && ! -L "$receipt" && $(stat -c %u "$receipt") = 0 ]]
checkpoint=$(cat "$receipt")
[[ $checkpoint =~ ^/org/freedesktop/NetworkManager/Checkpoint/[0-9]+$ ]]
# Keep old profile unchanged; only new profile is autoconnecting after verified success.
busctl call org.freedesktop.NetworkManager /org/freedesktop/NetworkManager org.freedesktop.NetworkManager CheckpointDestroy o "$checkpoint"
nmcli connection modify uuid "$new" connection.autoconnect yes
printf 'Committed only m50-direct-local; original netplan profile untouched.\n'
nmcli -t -f NAME,UUID,DEVICE connection show --active
