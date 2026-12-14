#!/usr/bin/env bash
# Run as your usual Ubuntu user. Only Docker and Containerlab need sudo.
set -euo pipefail
cd "$(dirname "$0")"
exec > >(tee linux-validation.log) 2>&1
source ./validation.sh
systemctl is-active --quiet docker
node() { engine exec "$prefix-node$1" "${@:2}"; }

sudo -v
os=$(engine info --format '{{.OperatingSystem}}')
[[ $os == Ubuntu* ]] || { echo "Expected native Ubuntu Docker, got $os"; exit 1; }
engine info --format '{{.OperatingSystem}} Docker {{.ServerVersion}} {{.DockerRootDir}}'

verify() {
    lab inspect
    for n in 1 2; do
        node "$n" ip addr show dev eth1
        node "$n" ip route
        check_ping "node$n" "192.0.2.$((3-n))" 2 2
    done
}

prepare_lab "Linux lab" netopsai.clab.yml
deploy_lab
verify
echo "Taking node1 eth1 down"
node 1 ip link set eth1 down
node 1 ip link show dev eth1 | grep -w 'state DOWN'
check_ping node2 192.0.2.1 2 0
echo "Restoring node1 eth1"
node 1 ip link set eth1 up
verify
destroy_lab
echo "Redeploying"
deploy_lab
verify
