# Two-node Containerlab topology

**Preparation only.** This topology has not been deployed or verified with Containerlab.
Use a Linux lab host with Containerlab, local Docker Engine, and permission to create
network namespaces and virtual interfaces. A working Docker Desktop CLI on Windows
alone is insufficient. No installation is performed by this project.

The [Linux nodes](https://containerlab.dev/manual/kinds/linux/) run Alpine independently
of the [Compose SSH lab](../docker/README.md). They publish no ports and run no SSH
server. Containerlab uses `eth0` for management. The dedicated data link is
`node1:eth1 (192.0.2.1/30) ─── node2:eth1 (192.0.2.2/30)`.
The [startup commands](https://containerlab.dev/manual/nodes/#exec) assign these addresses.

## Deploy and inspect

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

## Destroy

Remove the lab and its generated directory from the same working directory.

```bash
sudo containerlab destroy -t netopsai.clab.yml --cleanup
```
