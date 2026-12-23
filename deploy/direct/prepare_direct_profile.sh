#!/bin/bash
# Root-only, one direct Ethernet profile; preserves existing netplan and all Wi-Fi.
set -euo pipefail
old=__M50_ORIGINAL_ETH_UUID__
new=8ad32179-8f36-4653-97ce-d1f0f080d7b2
receipt=/dev/shm/m50-direct-checkpoint-20261223.txt
[[ $EUID == 0 && $(hostname) == __M50_PI_HOSTNAME__ && $(cat /sys/class/net/eth0/address) == __M50_ETH_MAC_LOWER__ ]]
[[ $(nmcli -g connection.id connection show uuid "$old") == netplan-eth0 ]]
[[ ! -e "$receipt" ]] || { echo 'Existing checkpoint receipt; inspect, do not repeat';exit 2; }
! lsusb -d 1409:8000 >/dev/null || { echo 'Unplug IDS, no profile change';exit 9; }
for i in 1 2 3 4 5; do
 flags=$(vcgencmd get_throttled|cut -d= -f2);v=$(vcgencmd pmic_read_adc|sed -n 's/.*EXT5V_V.*=\([0-9.]*\)V/\1/p')
 (( (flags & 15)==0 )) && awk -v x="$v" 'BEGIN{exit !(x>=4.80)}' || { echo 'Power gate failed';exit 9; }
 sleep 1
done
! nmcli -g connection.id connection show uuid "$new" >/dev/null 2>&1 || { echo 'Profile already exists; inspect';exit 2; }
# No activation yet; only creates own profile. No gateway/DNS and same link-local IPv6 EUI64.
nmcli connection add type ethernet ifname eth0 con-name m50-direct-local connection.uuid "$new" connection.autoconnect no connection.autoconnect-priority 100 802-3-ethernet.mac-address __M50_ETH_MAC_UPPER__ ipv4.method link-local ipv4.never-default yes ipv6.method link-local ipv6.addr-gen-mode eui64 ipv6.never-default yes
nmcli -g connection.id,connection.uuid,connection.autoconnect,802-3-ethernet.mac-address,ipv4.method,ipv4.never-default,ipv6.method,ipv6.addr-gen-mode,ipv6.never-default connection show uuid "$new"
# Scope checkpoint to only exact eth0 device. NetworkManager daemon auto-rolls back in 180s, even if SSH closes.
path=$(nmcli -g GENERAL.DBUS-PATH device show eth0)
[[ $path =~ ^/org/freedesktop/NetworkManager/Devices/[0-9]+$ ]] || { echo 'Cannot resolve eth0 D-Bus path; no activation';exit 2; }
raw=$(busctl call org.freedesktop.NetworkManager /org/freedesktop/NetworkManager org.freedesktop.NetworkManager CheckpointCreate aouu 1 "$path" 180 0)
checkpoint=$(printf '%s\n' "$raw"|sed -n 's/^o "\(\/org\/freedesktop\/NetworkManager\/Checkpoint\/[0-9]*\)"$/\1/p')
[[ -n $checkpoint ]] || { echo 'No valid checkpoint; no activation';exit 2; }
printf '%s\n' "$checkpoint" > "$receipt"
chmod 644 "$receipt"
printf 'Checkpoint %s; if unable to reconnect, old profile will restore after 180s.\n' "$checkpoint"
# Activate outside SSH session so disconnect cannot interrupt NM command. No reboot.
systemd-run --unit=m50-direct-activation-20261223 --collect --no-block /usr/bin/nmcli --wait 35 connection up uuid "$new" ifname eth0
printf 'Activation queued. Verify same Pi IPv6 strict host key and independent peer address before commit.\n'
# Do not auto-commit. From verified second session, inspect exact active UUID, route, 5V then separately destroy checkpoint and enable autoconnect.
