#!/bin/sh
set -eu

# Keep the authorized key root-owned even on Docker Desktop bind mounts.
key=/etc/ssh/netops_authorized_keys
if ! awk 'NR == 1 && $1 == "ssh-ed25519" { print $1, $2 } END { exit NR != 1 }' \
        /run/lab-client.pub > "$key" || ! ssh-keygen -lf "$key" >/dev/null; then
    echo "Mount one valid Ed25519 client public key at /run/lab-client.pub" >&2
    exit 1
fi
chmod 0644 "$key"

install -d -m 0755 /run/sshd
host_key=/etc/ssh/ssh_host_ed25519_key
if [ ! -f "$host_key" ]; then
    ssh-keygen -q -t ed25519 -N '' -f "$host_key"
fi
exec /usr/sbin/sshd -D -e
