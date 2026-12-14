#!/bin/sh
# OpenSSH ForceCommand for the lab account. Never evaluate client input.
case "$SSH_ORIGINAL_COMMAND" in
    'cat /etc/sonic/sonic_version.yml') exec cat /etc/sonic/sonic_version.yml ;;
    'ip -br link show') exec ip -br link show ;;
    'ip -br address show') exec ip -br address show ;;
    'ip -4 route show') exec ip -4 route show ;;
    'uptime') exec uptime ;;
    *) exit 126 ;;
esac
