FROM ubuntu:24.04

RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        openssh-server iproute2 iputils-ping procps \
    && rm -rf /var/lib/apt/lists/* /etc/ssh/ssh_host_* \
    && useradd --create-home --shell /bin/bash netops \
    && printf '%s\n' \
        'HostKey /etc/ssh/ssh_host_ed25519_key' \
        'AllowUsers netops' \
        'PermitRootLogin no' \
        'AuthenticationMethods publickey' \
        'PubkeyAuthentication yes' \
        'AuthorizedKeysFile /etc/ssh/netops_authorized_keys' \
        'PasswordAuthentication no' \
        'KbdInteractiveAuthentication no' \
        'DisableForwarding yes' \
        > /etc/ssh/sshd_config.d/00-netopsai.conf

COPY --chmod=755 entrypoint.sh /usr/local/bin/lab-entrypoint

HEALTHCHECK --interval=10s --timeout=5s --start-period=5s --retries=3 \
    CMD ssh-keyscan -T 3 -t ed25519 127.0.0.1 >/dev/null 2>&1 || exit 1

ENTRYPOINT ["/usr/local/bin/lab-entrypoint"]
