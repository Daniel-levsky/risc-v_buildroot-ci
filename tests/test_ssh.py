"""SSH access to the target: dropbear in the image, QEMU forwards a host port to it.

The serial console is how a lab reaches a board that does not boot; SSH is how
everything else (deploy, logs, remote test runs) reaches it once it does. These
tests check the second path end to end:

1. Key login works and the command runs on the guest.
2. Exit status, stdout and stderr come back separately and unchanged.
3. Files survive a round trip with scp.
4. Password logins are refused (dropbear -s -g, rootfs-overlay/etc/default/dropbear).

A fresh key pair is generated for every run and installed over the serial console,
so no private key lives in the repository or in the image.
"""
import hashlib
import os
import subprocess
import time
import uuid

import pytest

SSH_OPTS = [
    "-F", "/dev/null",                 # ignore any user/system ssh_config
    "-o", "StrictHostKeyChecking=no",  # host key is regenerated on every boot (snapshot=on)
    "-o", "UserKnownHostsFile=/dev/null",
    "-o", "LogLevel=ERROR",
    "-o", "ConnectTimeout=30",
    "-o", "BatchMode=yes",              # never prompt: fail instead
]
# Without KVM even the first key exchange can take a few seconds.
SSH_TIMEOUT = 120
CONNECT_RETRY_S = 90


class SSH:
    def __init__(self, port: int, key):
        self.port = port
        self.key = str(key)
        # A HOME that exists and is ours: in the build container HOME may point
        # to a directory that is not there, and ssh would complain on stderr.
        self.env = {**os.environ, "HOME": str(key.parent)}

    def run(self, cmd: str, *extra: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["ssh", *SSH_OPTS, "-i", self.key, "-p", str(self.port), *extra,
             "root@127.0.0.1", cmd],
            capture_output=True, text=True, timeout=SSH_TIMEOUT, env=self.env,
        )

    def scp(self, src: str, dst: str) -> subprocess.CompletedProcess:
        # -O: classic SCP protocol. OpenSSH 9 defaults to SFTP, which dropbear lacks.
        return subprocess.run(
            ["scp", "-O", *SSH_OPTS, "-i", self.key, "-P", str(self.port), src, dst],
            capture_output=True, text=True, timeout=SSH_TIMEOUT, env=self.env,
        )


@pytest.fixture(scope="module")
def ssh(qemu, console, tmp_path_factory) -> SSH:
    key = tmp_path_factory.mktemp("ssh") / "id_ed25519"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "rvci-test",
                    "-f", str(key)], check=True)
    pub = key.with_suffix(".pub").read_text().strip()

    out, rc = console.run(
        "mkdir -p /root/.ssh && chmod 700 /root/.ssh && "
        f"echo '{pub}' > /root/.ssh/authorized_keys && chmod 600 /root/.ssh/authorized_keys"
    )
    assert rc == 0, out

    client = SSH(qemu.ssh_port, key)
    deadline = time.monotonic() + CONNECT_RETRY_S
    while True:
        result = client.run("true")
        if result.returncode == 0:
            return client
        if time.monotonic() > deadline:
            pytest.fail(f"no SSH connection on port {client.port}: {result.stderr.strip()}")
        time.sleep(3)


def test_ssh_key_login(ssh, arch_info):
    result = ssh.run("uname -m")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == arch_info["uname"]


def test_ssh_and_console_reach_the_same_system(ssh, console):
    token = uuid.uuid4().hex
    assert ssh.run(f"echo {token} > /tmp/ssh_token").returncode == 0
    out, rc = console.run("cat /tmp/ssh_token")
    assert rc == 0 and out == token


def test_ssh_exit_status_and_streams(ssh):
    result = ssh.run("echo to-stdout; echo to-stderr >&2; exit 7")
    assert result.returncode == 7
    assert result.stdout.strip() == "to-stdout"
    assert result.stderr.strip() == "to-stderr"


def test_scp_round_trip(ssh, tmp_path):
    data = os.urandom(256 * 1024)
    src = tmp_path / "blob.bin"
    src.write_bytes(data)

    up = ssh.scp(str(src), "root@127.0.0.1:/tmp/blob.bin")
    assert up.returncode == 0, up.stderr
    remote = ssh.run("sha256sum /tmp/blob.bin")
    assert remote.returncode == 0, remote.stderr
    assert remote.stdout.split()[0] == hashlib.sha256(data).hexdigest()

    back = tmp_path / "back.bin"
    down = ssh.scp("root@127.0.0.1:/tmp/blob.bin", str(back))
    assert down.returncode == 0, down.stderr
    assert back.read_bytes() == data


def test_password_login_is_refused(ssh):
    result = ssh.run("true", "-o", "PubkeyAuthentication=no",
                     "-o", "PreferredAuthentications=password,keyboard-interactive")
    assert result.returncode == 255
    assert "Permission denied" in result.stderr
