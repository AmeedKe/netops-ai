# Two-node Containerlab topology

Validated on Ubuntu 26.04.1 LTS in WSL2 with Containerlab 0.83.0 and native Docker
Engine 29.10.2. The WSL systemd service owns `/var/run/docker.sock`. The validation
scripts select that socket and check the server OS before creating containers.
Windows Docker Desktop and the [Compose lab](../docker/README.md) are independent.
For the routed switch lab, see [SONiC VS](sonic/README.md).

The [Linux nodes](https://containerlab.dev/manual/kinds/linux/) run Alpine independently
of the [Compose SSH lab](../docker/README.md). They publish no ports and run no SSH
server. Containerlab uses `eth0` for management. The dedicated data link is
`node1:eth1 (192.0.2.1/30) ─── node2:eth1 (192.0.2.2/30)`.
The [startup commands](https://containerlab.dev/manual/nodes/#exec) assign these addresses.

## Run the complete check

In an Ubuntu terminal at the repository root, review the script and topology,
then run the following command as your normal user. Supply sudo authentication
only at the local prompt. Docker and Containerlab need elevated access here.

```bash
bash labs/containerlab/validate-linux.sh
```

The script requires a cached `alpine:3.22` image. Both validators use
[validation.sh](validation.sh) to give each temporary topology a unique lab
and management network name and disable registry pulls. The Linux test requires
2/2 replies each way, disables node1's data interface, checks for state `DOWN`
and requires ping exit 1 with exactly 2 sent and 0 received. A Docker error,
missing ping command or partial loss fails the test. It restores the link,
retests, destroys, redeploys and repeats the healthy checks. Success requires
verified cleanup. The complete local transcript is saved in the ignored
`labs/containerlab/linux-validation.log`. Management addresses can change across
deployments. All test pings bind to `eth1` to keep them off the management bridge.

## Manual deployment and inspection

From the repository root on the Linux host, review the topology before running
privileged commands. The first deployment may need to pull the Alpine image.

```bash
cd labs/containerlab
containerlab version
sudo docker version
sudo containerlab deploy -t netopsai.clab.yml
sudo containerlab inspect -t netopsai.clab.yml
sudo docker exec clab-netopsai-node1 ip addr show dev eth1
sudo docker exec clab-netopsai-node2 ip addr show dev eth1
sudo docker exec clab-netopsai-node1 ping -c 2 192.0.2.2
sudo docker exec clab-netopsai-node2 ping -c 2 192.0.2.1
```

Check for both running nodes, the assigned addresses, and replies in each direction.
Pinging management addresses would test a different path.

To reproduce the outage manually, leave `eth0` up. Expect the first ping to fail.

```bash
sudo docker exec clab-netopsai-node1 ip link set eth1 down
sudo docker exec clab-netopsai-node2 ping -I eth1 -c 2 -W 1 192.0.2.1
sudo docker exec clab-netopsai-node1 ip link set eth1 up
sudo docker exec clab-netopsai-node2 ping -I eth1 -c 2 -W 2 192.0.2.1
sudo docker exec clab-netopsai-node1 ping -I eth1 -c 2 -W 2 192.0.2.2
```

## Destroy

Remove the lab and its generated directory from the same working directory.

```bash
sudo containerlab destroy -t netopsai.clab.yml --cleanup
```

## Recorded run on 2026-12-14

Both Alpine nodes were running. Selected output from `ip addr` and `ip route`
on node1 followed by node2 during the initial deployment

```text
    inet 192.0.2.1/30 scope global eth1
default via 172.20.20.1 dev eth0
172.20.20.0/24 dev eth0 scope link  src 172.20.20.2
192.0.2.0/30 dev eth1 scope link  src 192.0.2.1

    inet 192.0.2.2/30 scope global eth1
default via 172.20.20.1 dev eth0
172.20.20.0/24 dev eth0 scope link  src 172.20.20.3
192.0.2.0/30 dev eth1 scope link  src 192.0.2.2
```

| Stage | node1 → node2 | node2 → node1 |
| --- | --- | --- |
| Initial | 2/2 replies | 2/2 replies |
| node1 eth1 down | Not tested | 0/2 replies |
| Restored | 2/2 replies | 2/2 replies |
| Redeployed | 2/2 replies | 2/2 replies |

Selected failure, recovery and final cleanup output

```text
Taking node1 eth1 down
45: eth1@if46: <BROADCAST,MULTICAST,M-DOWN> mtu 9500 qdisc noqueue state DOWN
2 packets transmitted, 0 packets received, 100% packet loss
Restoring node1 eth1
45: eth1@if46: <BROADCAST,MULTICAST,UP,LOWER_UP,M-DOWN> mtu 9500 qdisc noqueue state UP
2 packets transmitted, 2 packets received, 0% packet loss
Verified removal of netopsai-rta1dndapn
Linux lab validation passed
```
