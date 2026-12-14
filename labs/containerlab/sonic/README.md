# Single-switch SONiC VS lab

This lab uses the [containerized SONiC kind](https://containerlab.dev/manual/kinds/sonic-vs/)
on native Ubuntu Docker in WSL2. The Windows Python virtual environment runs
NetOpsAI against the loopback SSH port. Management and data traffic take
different paths. The lab does not need a VM image, KVM or Docker Desktop.

## Image and resource checks

The [official VS pipeline](https://sonic-build.azurewebsites.net/ui/sonic/pipelines/142/builds?branchName=202511)
reported success for branch **202511**, build **1305966** (20261213.2),
source [de7b0e7d94](https://github.com/sonic-net/sonic-buildimage/tree/de7b0e7d94/platform/vs/docker-sonic-vs).
The [artifact listing](https://sonic-build.azurewebsites.net/ui/sonic/pipelines/142/builds/1305966/artifacts/1589366?branchName=202511&artifactName=sonic-buildimage.vs)
identifies `target/docker-sonic-vs.gz` as 211,326,053 bytes. The embedded
`build_version` is empty. The smoke test checks the embedded commit and VS ASIC type.

| Item | Observed before download |
| --- | --- |
| CPU and kernel | 4 logical CPUs, x86_64, 6.6.87.1-microsoft-standard-WSL2 |
| Memory | 3,789 MiB total, 3,097 MiB available, 1,024 MiB swap |
| Disk | About 19 GiB free on Windows C, 954 GiB reported inside the sparse WSL filesystem |
| Networking | Network namespaces, veth, bridge, TUN/TAP and cgroup v2 memory controller present |

Check `nproc`, `uname -r`, `free -m`, `df -h / /mnt/c` and `ls -l /dev/net/tun`
before downloading. Check the actual Windows drive holding the WSL virtual disk
if it differs from C. The lab uses a 1 GiB switch cap and 64 MiB per Alpine host.
The script requires at least 2 GiB available RAM and 4 GiB free on both filesystems.
These are local safety margins for this experiment, not upstream minimums.
Stop if resources are insufficient. No WSL or host kernel tuning is required by the script.

## Prepare and run

Use Ubuntu with native Docker managed by systemd, Containerlab, OpenSSH client
tools, curl, and the project's [Windows development venv](../../../README.md#installation--local-development).
Review the topology and scripts before granting sudo. Containerlab creates
privileged lab containers and temporary host networking state.

From the checkout root in Ubuntu, fetch the pinned archive once into the Linux
user cache. Keep it outside the checkout and off the RAM-backed `/tmp` mount.

```bash
mkdir -p "$HOME/.cache/netopsai"
archive="$HOME/.cache/netopsai/docker-sonic-vs-1305966.gz"
curl -fSL --proto '=https' --max-filesize 211326053 \
  'https://sonic-build.azurewebsites.net/api/sonic/artifacts?branchName=202511&platform=vs&buildId=1305966&target=target%2Fdocker-sonic-vs.gz' \
  -o "$archive"
echo "934685abc9b73b32a1c030186e7595016b3f8269b30acc48d6159fb63d6a12b9  $archive" | sha256sum -c -
```

The SHA-256 was measured on the official HTTPS download. It is a reproducibility
check, not an upstream signature. If the artifact expires, obtain and review a
new official build before changing the pins. Do not substitute a floating tag.

```bash
bash labs/containerlab/sonic/validate.sh
```

Run as the usual Ubuntu user. Enter sudo credentials only at the terminal prompt.
The validator requires cached `alpine:3.22` and disables registry pulls. It
validates the topology, imports the cached SONiC archive if needed and checks the
Docker image configuration against `sha256:b446897321bafe007a8e1ece928af875240eb2e4e4f4c3564ae025f3e1abf668`.
On this containerd image store, Docker reported the manifest ID
`sha256:f4acbf750085e27324240d987effb62da554f44fefc8b19b5d406d9586b7b23f`.
The config blob in a streamed Docker export matched the archive. The script accepts
either known ID and verifies the exported blob if another store uses a different ID.
The archive carries a `latest` tag. The script refuses to overwrite an existing
unrelated tag and uses `docker-sonic-vs:202511-1305966` with registry pulls disabled.

## Interfaces and checks

| Host data endpoint | Switch wire | SONiC front panel | Switch address |
| --- | --- | --- | --- |
| h1 eth1, 192.0.2.2/30 | sw1 eth1 | Ethernet0 | 192.0.2.1/30 |
| h2 eth1, 192.0.2.6/30 | sw1 eth2 | Ethernet4 | 192.0.2.5/30 |

Each node uses `eth0` for management. Containerlab creates the data veth pairs.
SONiC creates front-panel TAP devices. The script waits for switch services,
assigns addresses to the front-panel ports, and brings them up using the
[SONiC configuration CLI](https://containerlab.dev/lab-examples/srl-sonic/).
Each Alpine host has a static route to the opposite subnet via its adjacent
switch address. The run fails if either port or the four services are not ready
within 60 attempts, or if both connected routes do not appear within 20 attempts.
Pings bind to `eth1` and require 3/3 replies in each direction. The [Linux lab](../README.md)
separately exercises link loss, recovery and redeployment.

## NetOpsAI integration

The [example inventory](inventory.example.json) selects platform `sonic` and
credential reference `sonic_lab`. Only port `127.0.0.1:2225` is published.
The script generates temporary Ed25519 keys, copies only the client public key
into the switch and reads the server public key directly through native Docker.
The lab SSH listener allows only the non-root `netops` account. It denies passwords,
root login, forwarding and PTYs. Its forced command rejects requests outside the
same five diagnostics as NetOpsAI.

| Diagnostic | Read-only command |
| --- | --- |
| System version | `cat /etc/sonic/sonic_version.yml` |
| Interface state | `ip -br link show` |
| Interface addresses | `ip -br address show` |
| IPv4 kernel routing table | `ip -4 route show` |
| Shared kernel uptime | `uptime` |

On this build, the Ethernet TAP devices can show Linux operstate `UNKNOWN`
even while SONiC reports both ports up. Check the `UP` and `LOWER_UP` flags,
the SONiC port table and the actual routed pings together.
These diagnostics inspect the image and Linux network namespace. They do not report hardware
ASIC counters, FRR's full routing information base or time since the switch container
started. Privileged port setup runs separately from SSH diagnostics.

The script passes temporary paths via `NETOPS_KNOWN_HOSTS_PATH` and
`NETOPS_CRED_SONIC_LAB_KEY_PATH` using WSL path translation. The Windows venv
runs [smoke.py](smoke.py) through WSL interoperability. This requires working
Windows-to-WSL localhost forwarding. The Ubuntu OpenSSH check uses its own client
configuration and the pinned trust file to avoid inheriting Containerlab's generated
SSH configuration. After a successful `uptime` request, it sends the unauthorized
`id` command to the same listener and requires exit 126 and empty standard output.
Authentication and connection failures do not count as a rejection.
Paramiko retains strict known-host checks,
explicit credentials, deadlines and output limits. The smoke test checks expected
content and reports statuses only. Pytest uses mock channels and needs no lab.

## Cleanup

Each run has a private Linux temporary directory and unique lab and network names.
The exit handler removes temporary credentials and topology files, requests
`containerlab destroy --cleanup` for the deployed lab and verifies removal before
reporting success. A cleanup error fails the run while preserving any earlier
failure status. After an untrappable interruption, check the exact run directory
printed at deployment. If its topology copy remains, run
`sudo containerlab destroy -t sonic.clab.yml --cleanup` there. Remove only that
run's temporary client key pair and trust file. The Docker image and downloaded
archive remain cached. The local transcript `sonic-validation.log` is ignored by Git.

## Recorded run on 2026-12-14

Containerlab 0.83.0 deployed all three nodes on native Docker Engine 29.10.2.
The final run reached sw1 over the published loopback SSH port from Ubuntu
and the Windows project venv. Containerlab assigned `172.20.20.4` to sw1's
management interface on this run. The inventory does not depend on this address.

Selected output from the service, port, route and memory checks

```text
syncd                            RUNNING   pid 134, uptime 0:00:23
orchagent                        RUNNING   pid 167, uptime 0:00:20
intfmgrd                         RUNNING   pid 571, uptime 0:00:06
zebra                            RUNNING   pid 615, uptime 0:00:03
  Ethernet0      25,26,27,28      10G   9100    N/A    fortyGigE0/0  routed      up       up     N/A         N/A
  Ethernet4      29,30,31,32      10G   9100    N/A    fortyGigE0/4  routed      up       up     N/A         N/A
192.0.2.0/30 dev Ethernet0 proto kernel scope link src 192.0.2.1
192.0.2.4/30 dev Ethernet4 proto kernel scope link src 192.0.2.5
clab-netopsai-kaeykuzw0a-sw1 174.7MiB / 1GiB
clab-netopsai-kaeykuzw0a-h1 508KiB / 64MiB
clab-netopsai-kaeykuzw0a-h2 496KiB / 64MiB
```

The memory snapshot left 2,925 MiB available in Ubuntu. It is a single
observation and does not establish peak consumption. The image's
`config/aaa.py` emitted a Python `SyntaxWarning` during port configuration.
The commands completed and the routed checks succeeded.

Selected output for both ping directions, SSH rejection, five diagnostics and cleanup

```text
--- 192.0.2.6 ping statistics ---
3 packets transmitted, 3 packets received, 0% packet loss
round-trip min/avg/max = 0.493/1.013/1.395 ms
--- 192.0.2.2 ping statistics ---
3 packets transmitted, 3 packets received, 0% packet loss
round-trip min/avg/max = 0.736/1.085/1.484 ms
Unauthorized SSH command rejected (126)
system_info: success
interfaces: success
interface_addresses: success
routing_table: success
uptime: success
SONiC live SSH checks passed 5/5
15:44:01 INFO Removed container name=clab-netopsai-kaeykuzw0a-h2
15:44:01 INFO Removed container name=clab-netopsai-kaeykuzw0a-h1
15:44:02 INFO Removed container name=clab-netopsai-kaeykuzw0a-sw1
Verified removal of netopsai-kaeykuzw0a
SONiC validation passed
```
