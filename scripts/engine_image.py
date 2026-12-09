"""Build the locked Debian 13 Docker engine as an Incus container image on Linux arm64."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile

from scripts.appliance_config import require
from scripts.engine_config import DEFAULT_CONFIG, check_engine_id, load_config
from scripts.engine_helper import verify_helper
from scripts.engine_lock import check_lock, decode_lock, dpkg_installed, encode_lock
from scripts.image_hygiene import check_hygiene, clean_image
from scripts.upstream import digest, download


RECORD = "etc/macus-engine-image"
ASSET_LIMIT = 2 * 1024**3
KEYS = {
    "debian-archive": ("debian", "archive_key_url", "archive_key_fingerprint"),
    "debian-security": ("debian", "security_key_url", "security_key_fingerprint"),
    "docker": ("docker", "signing_key_url", "signer_fingerprint"),
}
SERVICES = {
    "multi-user.target.wants": ("containerd.service", "docker.service", "systemd-networkd.service"),
    "sockets.target.wants": ("docker.socket",),
    # systemd-resolved.service is WantedBy=sysinit.target in Debian 13.
    "sysinit.target.wants": ("systemd-resolved.service",),
}
EXECUTABLES = ("usr/bin/dockerd", "usr/bin/docker", "usr/bin/containerd", "usr/bin/skopeo",
               "usr/bin/udevadm", "usr/bin/umoci", "usr/libexec/docker/cli-plugins/docker-buildx")
# Debian state that must not ship. /etc/machine-id is kept as an empty file, which systemd fills
# on first boot, and /var/log keeps its directories (for example the persistent journal).
STATE = (
    "var/lib/dbus/machine-id", "etc/ssh/ssh_host_*", "etc/hostname", "etc/apt/sources.list",
    "var/cache/apt/*.bin", "var/cache/apt/archives/*.deb", "var/cache/apt/archives/partial/*",
    "var/lib/apt/lists/*", "var/cache/debconf/*-old", "var/lib/dpkg/*-old",
    "root/.*history", "home/*/.*history", "root/.netrc", "home/*/.netrc",
    "root/.git-credentials", "home/*/.git-credentials", "root/.ssh/authorized_keys*",
    "home/*/.ssh/authorized_keys*", "tmp/*", "var/tmp/*", "etc/docker/key.json",
    "var/lib/docker/*", "var/lib/containerd/*", "etc/apt/apt.conf.d/99mmdebstrap",
)
NETWORK_CONFIG = "etc/systemd/network/10-eth0.network"
NETWORK = "[Match]\nName=eth0\n\n[Network]\nDHCP=yes\n"
HOSTS = """127.0.0.1\tlocalhost
127.0.1.1\t{{ instance.name }}
::1\tlocalhost ip6-localhost ip6-loopback
ff02::1\tip6-allnodes
ff02::2\tip6-allrouters
"""


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def require_build_host():
    require(platform.system() == "Linux" and platform.machine() == "aarch64",
            "a Linux arm64 host is required")
    require(os.geteuid() == 0, "root is required to bootstrap the engine image")
    require(shutil.which("mmdebstrap") and shutil.which("dpkg-query"), "mmdebstrap and dpkg are required")


def fingerprints(home, path):
    result = run("gpg", "--homedir", home, "--batch", "--with-colons", "--show-keys", str(path),
                 capture_output=True, text=True)
    keys, primary = [], False
    for line in result.stdout.splitlines():
        fields = line.split(":")
        if fields[0] == "pub":
            primary = True
        elif fields[0] == "sub":
            primary = False
        elif fields[0] == "fpr" and primary:
            keys.append(fields[9])
            primary = False
    return keys


def fetch_keys(config, directory, inputs=None):
    """Download each signing key and keep it only if it is exactly the pinned key."""
    directory.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="macus-gpg-") as home:
        for name, (section, url, fingerprint) in KEYS.items():
            armored = directory / f"{name}.asc"
            if inputs is None:
                download(config[section][url], armored)
            else:
                shutil.copyfile(inputs / f"{name}.asc", armored)
            expected = config[section][fingerprint]
            require(fingerprints(home, armored) == [expected],
                    f"{name} signing key is not exactly {expected}")
            keyring = directory / f"{name}.gpg"
            run("gpg", "--homedir", home, "--batch", "--quiet", "--import", str(armored))
            with keyring.open("wb") as stream:
                run("gpg", "--homedir", home, "--batch", "--export", expected, stdout=stream)
            armored.unlink()
    return directory


def sources(config, keys, image=False):
    """One-line sources, each bound to its own key. In the image the keys live in /etc/apt/keyrings."""
    debian, docker = config["debian"], config["docker"]
    path = (lambda name: f"/etc/apt/keyrings/{name}.gpg") if image else (lambda name: str(keys / f"{name}.gpg"))
    suite = debian["suite"]
    return [
        f'deb [signed-by={path("debian-archive")}] {debian["mirror"]} {suite} main',
        f'deb [signed-by={path("debian-archive")}] {debian["mirror"]} {suite}-updates main',
        f'deb [signed-by={path("debian-security")}] {debian["security_mirror"]} {suite}-security main',
        f'deb [arch={debian["arch"]} signed-by={path("docker")}] {docker["repository"]} {suite} stable',
    ]


def bootstrap(root, config, keys, include, source_date_epoch=None):
    env = {**os.environ, "LC_ALL": "C"}
    if source_date_epoch is not None:
        env["SOURCE_DATE_EPOCH"] = str(source_date_epoch)
    run("mmdebstrap", "--mode=root", "--variant=minbase", "--format=directory",
        f'--architectures={config["debian"]["arch"]}', f"--keyring={keys}",
        '--aptopt=APT::Install-Recommends "false"', '--aptopt=Acquire::Retries "3"',
        "--include=" + ",".join(include), config["debian"]["suite"], str(root),
        *sources(config, keys), env=env)


def install(path, data, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    if os.geteuid() == 0:
        os.chown(path, 0, 0)
    path.chmod(mode)


def record_bytes(engine_id, config, helper_sha256, lock_data):
    return (f"format=1\nengine_id={engine_id}\ndebian_suite={config['debian']['suite']}\n"
            f"docker_version={config['docker']['version']}\nhelper_sha256={helper_sha256}\n"
            f"lock_sha256={hashlib.sha256(lock_data).hexdigest()}\n").encode("ascii")


def configure(root, config, keys, helper, record):
    """Write the engine's own files. Nothing here starts a service."""
    target = root / config["helper"]["install_path"].lstrip("/")
    for parent in reversed(target.relative_to(root).parents[:-1]):
        (root / parent).mkdir(mode=0o755, exist_ok=True)
    install(target, helper.read_bytes(), 0o755)
    install(root / NETWORK_CONFIG, NETWORK.encode())
    for name in KEYS:
        install(root / f"etc/apt/keyrings/{name}.gpg", (keys / f"{name}.gpg").read_bytes())
    lists = "".join(line + "\n" for line in sources(config, keys, image=True))
    install(root / "etc/apt/sources.list.d/macus-engine.list", lists.encode())
    install(root / "etc/hosts", b"127.0.0.1\tlocalhost\n::1\tlocalhost ip6-localhost ip6-loopback\n")
    units = sorted(unit for wanted in SERVICES.values() for unit in wanted)
    run("chroot", str(root), "systemctl", "enable", *units,
        env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"})
    resolver = root / "etc/resolv.conf"
    resolver.unlink(missing_ok=True)
    resolver.symlink_to("../run/systemd/resolve/stub-resolv.conf")
    install(root / RECORD, record)


def clean(root):
    clean_image(root, STATE)
    for parent, _, files in os.walk(root / "var/log"):
        for name in files:
            (Path(parent) / name).unlink()
    install(root / "etc/machine-id", b"", 0o444)


def check_engine(root, config, lock_data, record):
    installed = encode_lock(dpkg_installed(root))
    require(installed == lock_data, "installed packages differ from the lock")
    for directory, units in SERVICES.items():
        for unit in units:
            require((root / "etc/systemd/system" / directory / unit).is_symlink(), f"{unit} is not enabled")
    for name in EXECUTABLES:
        path = root / name
        require(path.is_file() and os.access(path, os.X_OK), f"missing executable /{name}")
    network = root / NETWORK_CONFIG
    require(network.is_file() and network.read_bytes() == NETWORK.encode(),
            "eth0 DHCP configuration is missing or changed")
    helper = root / config["helper"]["install_path"].lstrip("/")
    verify_helper(helper, config)
    require(helper.stat().st_mode & 0o7777 == 0o755 and helper.stat().st_uid == 0, "helper must be root 0755")
    require((root / RECORD).read_bytes() == record, "engine record mismatch")
    require(os.readlink(root / "etc/resolv.conf") == "../run/systemd/resolve/stub-resolv.conf",
            "resolv.conf must point at systemd-resolved")
    require((root / "etc/machine-id").read_bytes() == b"", "machine-id must be empty")
    require(not any(files for _, _, files in os.walk(root / "var/log")), "log files remain")


def metadata(engine_id, config, creation_date):
    docker = config["docker"]["version"]
    when = "    when:\n    - create\n    - copy\n"
    return (
        "architecture: aarch64\n"
        f"creation_date: {creation_date}\n"
        "properties:\n"
        "  architecture: aarch64\n"
        f'  description: "Macus Docker engine {engine_id} (Debian {config["debian"]["version"]}, Docker {docker})"\n'
        "  os: debian\n"
        f'  release: {config["debian"]["suite"]}\n'
        f'  serial: "{engine_id}"\n'
        "  variant: docker-engine\n"
        "templates:\n"
        f"  /etc/hostname:\n{when}    template: hostname.tpl\n"
        f"  /etc/hosts:\n{when}    template: hosts.tpl\n"
    ).encode("ascii")


def package(stage, output, config, report, lock_data, creation_date):
    """Pack a unified Incus image. Its Incus fingerprint is the archive's SHA-256."""
    engine_id = report["engine_id"]
    require(not output.exists(), "artifact output already exists")
    output.parent.mkdir(parents=True, exist_ok=True)
    install(stage / "metadata.yaml", metadata(engine_id, config, creation_date))
    install(stage / "templates/hostname.tpl", b"{{ instance.name }}\n")
    install(stage / "templates/hosts.tpl", HOSTS.encode())
    with tempfile.TemporaryDirectory(prefix=".engine-assets-", dir=output.parent) as directory:
        staged = Path(directory) / "assets"
        staged.mkdir()
        archive = staged / f"{engine_id}.incus.tar.xz"
        run("tar", "--create", "--file", str(archive), "--directory", str(stage),
            "--format=posix", "--numeric-owner", "--xattrs", "--xattrs-include=security.capability",
            "--sort=name", f"--mtime=@{creation_date}", "--clamp-mtime",
            "--pax-option=exthdr.name=%d/PaxHeaders/%f,delete=atime,delete=ctime",
            "--use-compress-program=xz -T0 -6", "metadata.yaml", "templates", "rootfs")
        require(archive.stat().st_size < ASSET_LIMIT, "compressed image must be below 2 GiB")
        fingerprint = digest(archive, "sha256")
        built = {**report, "incus_fingerprint": fingerprint,
                 "archive_name": archive.name, "archive_bytes": archive.stat().st_size}
        (staged / "SHA256SUMS").write_text(f"{fingerprint}  {archive.name}\n")
        (staged / f"{engine_id}.lock").write_bytes(lock_data)
        (staged / f"{engine_id}.build.json").write_text(json.dumps(built, indent=2) + "\n")
        staged.rename(output)
    return built


def build(args, config, config_sha256, workspace):
    lock_path = args.config.parent / config["image"]["lock"]
    lock_data = lock_path.read_bytes()
    locked = check_lock(config, decode_lock(lock_data))
    helper = verify_helper(args.helper, config)
    keys = fetch_keys(config, workspace / "keys", args.key_inputs)
    stage = workspace / "stage"
    stage.mkdir(mode=0o755)
    root = stage / "rootfs"
    bootstrap(root, config, keys, [f"{name}={version}" for name, version in locked.items()],
              args.source_date_epoch)
    record = record_bytes(args.engine_id, config, config["helper"]["sha256"], lock_data)
    configure(root, config, keys, helper, record)
    clean(root)
    check_engine(root, config, lock_data, record)
    check_hygiene(root, build_paths=(workspace, Path.cwd()), patterns=STATE,
                  secrets=(os.environ.get("GH_TOKEN"), os.environ.get("GITHUB_TOKEN")))
    root.chmod(0o755)
    report = {
        "engine_id": args.engine_id,
        "debian_version": config["debian"]["version"],
        "debian_suite": config["debian"]["suite"],
        "docker_version": config["docker"]["version"],
        "packages": {name: locked[name] for name in
                     ("containerd.io", "docker-buildx-plugin", "docker-ce", "docker-ce-cli",
                      "skopeo", "umoci")},
        "helper": {key: config["helper"][key] for key in
                   ("repository", "commit", "go_version", "sha256", "install_path", "loopback_tcp")
                   if key in config["helper"]},
        "config_sha256": config_sha256,
        "lock_path": config["image"]["lock"],
        "lock_sha256": hashlib.sha256(lock_data).hexdigest(),
        "repository": args.repository,
        "commit": args.commit,
        "workflow_run_url": args.workflow_run_url,
        "source_date_epoch": args.source_date_epoch,
    }
    return package(stage, args.output, config, report, lock_data, args.source_date_epoch)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--engine-id", required=True)
    parser.add_argument("--helper", type=Path, required=True, help="built by scripts.engine_helper")
    parser.add_argument("--key-inputs", type=Path, help="reuse downloaded keys; fingerprints still checked")
    parser.add_argument("--source-date-epoch", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repository")
    parser.add_argument("--commit")
    parser.add_argument("--workflow-run-url")
    args = parser.parse_args()
    try:
        config, config_sha256 = load_config(args.config)
        check_engine_id(config, args.engine_id)
        require_build_host()
        require(not args.output.exists(), "choose a new artifact output directory")
        require(re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", args.repository or ""),
                "a GitHub owner/repository is required")
        require(re.fullmatch(r"[a-f0-9]{40}", args.commit or ""), "a full commit SHA is required")
        prefix = f"https://github.com/{args.repository}/actions/runs/"
        require(re.fullmatch(re.escape(prefix) + r"[0-9]+", args.workflow_run_url or ""),
                "the GitHub Actions run URL is required")
        with tempfile.TemporaryDirectory(prefix="macus-engine-") as directory:
            built = build(args, config, config_sha256, Path(directory))
        print(json.dumps({key: built[key] for key in ("engine_id", "incus_fingerprint", "archive_bytes")},
                         indent=2))
    except subprocess.CalledProcessError as error:
        parser.exit(1, f"build command {error.cmd[0]} failed with status {error.returncode}\n")
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
