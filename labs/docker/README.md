# NetOpsAI Docker SSH lab

Run two independent Ubuntu 24.04 containers on a dedicated Compose bridge.
These PowerShell instructions start at the repository root with the
[development environment](../../README.md#installation--local-development) active.
Use Docker Desktop in Linux container mode, Docker Compose with `--wait`, and
OpenSSH `ssh-keygen`. The build needs access to Ubuntu package repositories.

| Service | Host SSH endpoint | Inside the bridge |
| --- | --- | --- |
| node1 | `127.0.0.1:2223` | `node1:22` |
| node2 | `127.0.0.1:2224` | `node2:22` |

Port 2222 is reserved for the existing manual lab. If either new port is busy,
stop the conflicting service or update Compose, the inventory and host key
entries together.

## 1. Prepare one client key

Run key generation once. Choose a passphrase when prompted and keep the private
key accessible only to your account. Never overwrite an existing key.

```powershell
Set-Location labs/docker
New-Item -ItemType Directory -Force secrets | Out-Null
ssh-keygen -t ed25519 -f ./secrets/id_ed25519
```

Both nodes accept the same client public key. Compose defaults to
`./secrets/id_ed25519.pub`. To use another Ed25519 key, copy `.env.example` to
`.env`, change `LAB_PUBLIC_KEY` to the single-line **public** key file and adjust
the client path in step 3. Compose reads `.env` automatically. The Python
client reads its settings from the shell environment.

Git ignores `secrets/` and `.env`. The Docker build context includes only the
Dockerfile and entrypoint. Never commit a private key or mount one into a node.

## 2. Build and start

```powershell
docker compose config --quiet
docker compose up -d --build --wait --wait-timeout 90
docker compose ps
```

Expect two healthy containers. The health check requests the local SSH server's
Ed25519 key to check the handshake. It establishes neither client trust nor login
success. For startup failures, check `docker compose logs` and the public key path.

Each node generates a unique host key at first startup and runs `sshd` in the
foreground. Only the non-root `netops` account can log in. Passwords, interactive
authentication, root login and forwarding are disabled. The account has a regular
shell. NetOpsAI restricts its own SSH calls to read-only diagnostics.

## 3. Pin trusted server keys and configure NetOpsAI

Use a trusted local Docker context. Read each server's **public** key directly
from its container. Store these in a dedicated lab file with the exact host and
port from [the inventory](inventory.example.json). This leaves your personal
`known_hosts` untouched. Never trust an unauthenticated network scan alone.

```powershell
$key1 = docker compose exec -T node1 cat /etc/ssh/ssh_host_ed25519_key.pub
$key2 = docker compose exec -T node2 cat /etc/ssh/ssh_host_ed25519_key.pub
if ($key1 -notmatch '^ssh-ed25519 ' -or $key2 -notmatch '^ssh-ed25519 ' -or
    $key1.Split(' ')[1] -eq $key2.Split(' ')[1]) {
    throw "Missing or duplicate host keys"
}
@("[127.0.0.1]:2223 $key1", "[127.0.0.1]:2224 $key2") |
    Set-Content -Encoding ascii secrets/known_hosts

$env:NETOPS_KNOWN_HOSTS_PATH = (Resolve-Path secrets/known_hosts).Path
$env:NETOPS_CRED_DOCKER_LAB_KEY_PATH = (Resolve-Path secrets/id_ed25519).Path
```

For an encrypted key, enter its passphrase at the prompt. The environment
variable is plaintext in this process and inherited by child processes. Clear
it immediately after testing. Skip this block for an unencrypted key.

```powershell
$passphrase = Read-Host "Lab key passphrase" -AsSecureString
$env:NETOPS_CRED_DOCKER_LAB_PASSPHRASE = [System.Net.NetworkCredential]::new("", $passphrase).Password
Remove-Variable passphrase
```

## 4. Run the manual smoke test

```powershell
python smoke.py
$LASTEXITCODE
Remove-Item Env:NETOPS_CRED_DOCKER_LAB_PASSPHRASE -ErrorAction SilentlyContinue
```

The script runs outside pytest and CI. Exit code 0 means all requested checks
passed. It reports statuses without printing credentials or SSH command output.

- NetOpsAI checks host resolution for `localhost`, TCP on both published ports,
  and system information, interfaces, routing table and uptime over verified SSH.
- Inside the bridge, `docker compose exec` runs an IPv4 ping by service name
  in each direction as `netops`. This exercises Docker DNS and ICMP together.
- On a host with a route to an authorized lab IPv4 address, add `--ping ADDRESS`
  to exercise NetOpsAI's host-side ICMP check. `--ping 127.0.0.1` checks only
  the host's own loopback.

On [Docker Desktop for Windows](https://docs.docker.com/desktop/features/networking/networking-how-tos/#known-limitations),
the Linux bridge lives in a VM. Use the published loopback ports from Windows.
Service names and container-private addresses belong to the Docker network.
Publishing a TCP port does not forward ICMP. If a peer check fails, isolate DNS
with `docker compose exec -T node1 getent hosts node2` and inspect the link with
`docker compose exec -T node1 ip -br addr`.

## 5. Stop or remove the lab

Use `docker compose stop` and `docker compose start` to retain the containers
and their host keys. To remove both containers and their network, run

```powershell
docker compose down
Remove-Item Env:NETOPS_KNOWN_HOSTS_PATH, Env:NETOPS_CRED_DOCKER_LAB_KEY_PATH -ErrorAction SilentlyContinue
```

The local client key and lab trust file remain in `secrets/`. After intentional
container replacement, repeat step 3 to pin the new keys. Investigate unexpected
key changes before updating trust. Recreate the nodes if you rotate the client
public key, since the entrypoint imports it at startup.
