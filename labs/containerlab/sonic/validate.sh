#!/usr/bin/env bash
# Run from the regular Ubuntu account. Keep keys and lab state off the Windows mount.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
exec > >(tee sonic-validation.log) 2>&1
source ../validation.sh
image=docker-sonic-vs:202511-1305966
digest=sha256:b446897321bafe007a8e1ece928af875240eb2e4e4f4c3564ae025f3e1abf668
manifest=sha256:f4acbf750085e27324240d987effb62da554f44fefc8b19b5d406d9586b7b23f
archive=$HOME/.cache/netopsai/docker-sonic-vs-1305966.gz
sw() { engine exec "$prefix-sw1" "$@"; }

systemctl is-active --quiet docker
sudo -v
[[ $(engine info --format '{{.OperatingSystem}}') == Ubuntu* ]] || stop "Expected Ubuntu Docker"
engine info --format '{{.OperatingSystem}} Docker {{.ServerVersion}} cgroup {{.CgroupVersion}}'
free -m
df -h / /mnt/c
[[ $(uname -m) == x86_64 && -c /dev/net/tun && -d /sys/module/tun ]] || stop "Check TUN and CPU"
grep -qw memory /sys/fs/cgroup/cgroup.controllers || stop "Memory controller unavailable"
(( $(awk '/MemAvailable:/ {print $2}' /proc/meminfo) >= 2097152 )) || stop "Need 2 GiB free RAM"
for disk in / /mnt/c; do
    (( $(df -BM --output=avail "$disk" | tail -1 | tr -d M) >= 4096 )) || stop "Low disk space"
done
listeners=$(ss -H -lnt 'sport = :2225')
[[ -z $listeners ]] || stop "Port 2225 in use"
prepare_lab SONiC sonic.clab.yml
lab validate

candidate=$image
if ! engine image inspect "$image" >/dev/null 2>&1; then
    candidate=docker-sonic-vs:latest
    if ! engine image inspect "$candidate" >/dev/null 2>&1; then
        echo "934685abc9b73b32a1c030186e7595016b3f8269b30acc48d6159fb63d6a12b9  $archive" |
            sha256sum -c -
        engine load -i "$archive"
    fi
fi
# The containerd store may identify an image by its manifest, not its config.
id=$(engine image inspect "$candidate" --format '{{.Id}}')
if [[ $id != "$digest" && $id != "$manifest" ]]; then
    echo "Verifying the loaded image config in the Docker export"
    actual=$(engine image save "$id" | tar -xOf - "blobs/sha256/${digest#sha256:}" | sha256sum)
    [[ ${actual%% *} == "${digest#sha256:}" ]] || stop "Unexpected image config"
fi
if [[ $candidate != "$image" ]]; then
    engine tag "$id" "$image"
fi
engine image inspect "$image" --format '{{.Id}} {{.Size}} bytes'

deploy_lab
lab inspect
[[ $(engine inspect "$prefix-sw1" --format '{{.HostConfig.Memory}}') == 1073741824 ]] ||
    stop "Switch memory cap missing"
for attempt in {1..60}; do
    if sw ip link show Ethernet0 >/dev/null 2>&1 && sw ip link show Ethernet4 >/dev/null 2>&1 &&
        sw supervisorctl status syncd orchagent intfmgrd zebra | grep -c ' RUNNING ' | grep -qx 4; then
        break
    fi
    if (( attempt == 60 )); then stop "SONiC ports or services not ready after 60 attempts"; fi
    sleep 2
done
sw supervisorctl status syncd orchagent intfmgrd zebra
sw ip -br link show
sw grep -E '^(commit_id|asic_type|build_version):' /etc/sonic/sonic_version.yml
sw config interface ip add Ethernet0 192.0.2.1/30
sw config interface startup Ethernet0
sw config interface ip add Ethernet4 192.0.2.5/30
sw config interface startup Ethernet4
for attempt in {1..20}; do
    if routes=$(sw ip -4 route show) &&
        grep -Eq '^192\.0\.2\.0/30 dev Ethernet0( |$)' <<< "$routes" &&
        grep -Eq '^192\.0\.2\.4/30 dev Ethernet4( |$)' <<< "$routes"; then
        break
    fi
    if (( attempt == 20 )); then stop "SONiC routes not ready after 20 attempts"; fi
    sleep 1
done
sw ip -br link show | grep -E '^(Ethernet0|Ethernet4|eth[12]@)'
sw ip -br address show
sw ip -4 route show
sw show interfaces status
engine stats --no-stream --format '{{.Name}} {{.MemUsage}}' "$prefix"-{sw1,h1,h2}
free -m
for host in h1 h2; do
    engine exec "$prefix-$host" ip route
done
check_ping h1 192.0.2.6 3 3
check_ping h2 192.0.2.2 3 3

# A fresh host key and a dedicated account, independent of image defaults.
ssh-keygen -q -t ed25519 -N '' -f client
engine cp client.pub "$prefix-sw1:/etc/ssh/netops.pub"
engine cp "$src/diagnostic-shell.sh" "$prefix-sw1:/usr/local/bin/netops-check"
sw chmod 0644 /etc/ssh/netops.pub
sw chmod 0755 /usr/local/bin/netops-check
sw useradd -m -s /bin/sh -p '*' netops
sw mkdir -p /run/sshd
sw ssh-keygen -q -t ed25519 -N '' -f /run/netops-host
sw /usr/sbin/sshd -f /dev/null -p 2225 -h /run/netops-host \
    -o AllowUsers=netops -o PermitRootLogin=no -o AuthenticationMethods=publickey \
    -o PasswordAuthentication=no -o KbdInteractiveAuthentication=no -o DisableForwarding=yes \
    -o PermitTTY=no -o AuthorizedKeysFile=/etc/ssh/netops.pub \
    -o ForceCommand=/usr/local/bin/netops-check
host_key=$(sw cat /run/netops-host.pub)
printf '[127.0.0.1]:2225 %s\n' "$host_key" > known_hosts
lab_ssh() {
    ssh -F /dev/null -o BatchMode=yes -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes \
        -o ConnectTimeout=5 -o GlobalKnownHostsFile=/dev/null \
        -o UserKnownHostsFile="$work/known_hosts" -i client -p 2225 netops@127.0.0.1 "$@"
}
lab_ssh uptime
# A valid but unauthorized command must be refused by ForceCommand, not fail to connect.
status=0
output=$(lab_ssh id) || status=$?
[[ $status == 126 && -z $output ]] || stop "Expected SSH rejection (126), got $status"
echo "Unauthorized SSH command rejected (126)"
export NETOPS_KNOWN_HOSTS_PATH="$work/known_hosts" NETOPS_CRED_SONIC_LAB_KEY_PATH="$work/client"
export WSLENV="NETOPS_KNOWN_HOSTS_PATH/p:NETOPS_CRED_SONIC_LAB_KEY_PATH/p:${WSLENV:-}"
(cd "$src" && "../../../.venv/Scripts/python.exe" -B smoke.py)
