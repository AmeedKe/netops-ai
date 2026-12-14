#!/usr/bin/env bash
# Shared by the two Ubuntu validation scripts. Source from the topology directory.
socket=unix:///var/run/docker.sock
engine() { sudo docker --host "$socket" "$@"; }
lab() (umask 022; sudo env DOCKER_HOST="$socket" containerlab "$@" -t "$topology")
stop() { echo "$*" >&2; exit 1; }

# The Alpine hosts use BusyBox ping. Require both its status and its exact summary.
check_ping() {
    local host=$1 peer=$2 count=$3 received=$4 status=0 expected=0 loss=0 output
    if (( received == 0 )); then
        expected=1
        loss=100
    fi
    output=$(engine exec "$prefix-$host" ping -I eth1 -c "$count" -W 2 "$peer") || status=$?
    printf '%s\n' "$output"
    if (( status != expected )) ||
        ! grep -Fxq "$count packets transmitted, $received packets received, $loss% packet loss" <<< "$output"; then
        echo "Unexpected ping result from $host to $peer (exit $status)" >&2
        if (( status == 0 )); then return 1; fi
        return "$status"
    fi
}

resources_absent() {
    local containers networks
    containers=$(engine ps -aq --filter "name=^/$prefix-") || return 1
    networks=$(engine network ls -q --filter "name=^$run_name$") || return 1
    [[ -z $containers && -z $networks && ! -e $work/$prefix &&
        ! -e /etc/ssh/ssh_config.d/$prefix.conf ]] || return 1
    local result=0
    grep -Fq "$prefix-" /etc/hosts || result=$?
    [[ $result == 1 ]]
}

deploy_lab() {
    resources_absent || stop "Cannot confirm a clean environment for $run_name"
    # A partial deployment also needs teardown.
    active=1
    lab deploy
}

destroy_lab() {
    local failed=0
    lab destroy --cleanup || failed=1
    resources_absent || failed=1
    active=0
    if (( failed )); then
        echo "Could not verify teardown of $run_name" >&2
        return 1
    fi
    echo "Verified removal of $run_name"
}

finish_validation() {
    local status=$? failed=0
    trap - EXIT
    # Only remove the files in this run's private mktemp directory.
    rm -f -- "$work/client" "$work/client.pub" "$work/known_hosts" || failed=1
    if (( active )); then
        destroy_lab || failed=1
    fi
    cd "$src" || failed=1
    rm -f -- "$topology" || failed=1
    rmdir -- "$work" || failed=1
    if (( failed )); then
        echo "Cleanup failed for $run_name ($work)" >&2
        if (( status == 0 )); then status=1; fi
    fi
    if (( status == 0 )); then echo "$label validation passed"; fi
    exit "$status"
}

prepare_lab() {
    src=$PWD
    label=$1
    active=0
    engine image inspect alpine:3.22 >/dev/null || stop "Missing cached alpine:3.22"
    work=$(mktemp -d /tmp/netopsai-XXXXXXXXXX)
    run_name=${work##*/}
    run_name=${run_name,,}
    prefix=clab-$run_name
    topology=$work/$2
    trap finish_validation EXIT
    # Keep the checked-in topology unchanged and isolate even the management bridge.
    {
        printf 'name: %s\nmgmt:\n  network: %s\n' "$run_name" "$run_name"
        sed -e '/^name:/d' -e 's/^\( *\)image: alpine:3\.22$/&\n\1image-pull-policy: Never/' "$2"
    } > "$topology"
    cd "$work"
}
