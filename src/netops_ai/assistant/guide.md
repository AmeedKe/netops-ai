# NetOpsAI troubleshooting notes

## tcp-connectivity | TCP connectivity checks
IP routing gets packets toward the destination. TCP connection setup also requires a reachable listener and a working return path. A successful connection establishes transport access at that moment without verifying application login.

Compare the registered endpoint and test time with the application failure before drawing conclusions.

## tcp-refusal | TCP connection refused
A refused TCP connection often follows a reset during setup. A closed port or an active reject policy can produce this symptom even when the host is reachable.

Confirm the registered port, listener state and access policy before assuming a device outage.

## tcp-timeout | TCP connection timeout and reachability
A TCP timeout means setup did not finish in time. Silent filtering, loss on either path and a slow endpoint can look alike. A hostname lookup can also consume part of the check.

Compare name resolution, ICMP replies and the TCP result for the same device and time window.

## dns-lookup | DNS resolution failures and unknown hosts
A DNS name error differs from a resolver timeout. A missing name, an absent address record and an unreachable resolver require different follow-up. The local resolver can also use cached answers and hosts files.

Verify the hostname and expected A or AAAA records. Compare the resolver in the failing environment with a known working one.

## icmp-loss | Ping failure, ICMP packet loss and high latency
A missing echo reply alone does not establish a host outage. ICMP policy and rate limiting can hide a working service. Round-trip latency includes both directions.

Compare repeated loss and delay with the normal baseline and a TCP check on the registered service.

## ssh-auth | SSH authentication failed or permission denied
An authentication rejection occurs after reaching an SSH server. Account policy, an incorrect username or a rejected key can prevent login. A successful TCP check alone cannot establish authentication.

Confirm the inventory credential reference and authorized public key with the administrator. Keep private keys and passwords out of chat.

## identity-key | SSH host key verification and server identity
A host key mismatch can indicate a rebuilt server, a changed endpoint or an unexpected identity. A missing trusted entry can also prevent connection before user authentication.

Verify the host fingerprint through a trusted channel and check the exact host and port entry. Keep strict host verification enabled.

## tcp-ssh | SSH connectivity and connection timeout
SSH needs a working TCP connection before host verification and login. An open socket with no timely SSH handshake can point to the wrong listener or an overloaded service.

Compare TCP connectivity with the SSH failure stage and check the expected listener on the registered port.

## interfaces-state | Network interface down and lost carrier
Administrative state describes whether a port is enabled. Operational state describes whether it can carry traffic. An enabled interface that is down can indicate a missing peer or carrier. An unused port may be intentionally disabled.

Compare the intended state, peer link and interface error counters. Treat missing administrative flags as unknown.

## routing-default | IP routing, missing default route and unreachable networks
Traffic follows a matching route. A more specific IPv4 prefix can carry traffic without a default route. A default route disappearing between complete snapshots only affects destinations that depended on it.

Check the destination prefix, next hop, egress interface and return route against the intended topology.

## sonic-architecture | SONiC architecture, Redis, SWSS, orchagent and syncd
SONiC components exchange state through Redis databases. SWSS orchagent processes state changes and requests forwarding updates. Syncd consumes ASIC_DB operations through the switch abstraction layer. A working management connection alone does not prove forwarding.

Compare intended routes and interface state with forwarding state and service readiness before attributing a fault to hardware.

## counters-drops | SONiC troubleshooting, interface errors and packet drops
Drops and errors can help localize forwarding loss. An accumulated counter may describe an old incident. Changes over the affected interval matter more than a single total.

Compare ingress and egress counter changes on both ends of the affected link with recent packet loss.

## vs-links | Containerlab SONiC VS port mapping and data plane
The SONiC VS management port is eth0. Containerlab wires eth1 and eth2 correspond to front-panel Ethernet0 and Ethernet4. The front-panel interfaces carry the routed addresses.

Check front-panel state and connected routes, then verify that host probes use data interfaces instead of the management path.

## docker-ssh | NetOpsAI Docker Desktop SSH lab ports and setup
The two Docker lab nodes publish SSH on loopback ports 2223 and 2224. The manual lab uses 2222. Container-private addresses may be unreachable directly from Windows.

Confirm published ports, container health and trusted host keys for each endpoint. Use the matching lab inventory.

## linux-link | NetOpsAI Linux Containerlab link failure and recovery
The Ubuntu WSL lab uses native Docker and a dedicated eth1 link. Management uses eth0. The failure scenario checks zero replies during link loss and all expected replies after restoration.

Review interface state, bound probe counts and cleanup in the Linux validation log. Distinguish execution errors from packet loss.

## lab-sonic | NetOpsAI SONiC routed lab readiness and teardown
The WSL switch lab checks service readiness and connected routes before host-to-host traffic. Each host reaches the opposite subnet via its adjacent switch port. Management reachability is a separate check.

Review the lab validation transcript for both directions, SSH host verification and removal of the temporary topology.
