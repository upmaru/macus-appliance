import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import tomllib
import unittest
from unittest.mock import patch

from scripts import engine_image
from scripts.engine_config import DEFAULT_CONFIG, check_engine_id, docker_version, load_config
from scripts.engine_helper import build_helper, verify_helper
from scripts.engine_image import STATE, check_engine, clean, configure, fetch_keys, metadata
from scripts.engine_image import package, record_bytes, sources
from scripts.engine_lock import check_lock, decode_lock, dpkg_installed, encode_lock
from scripts.image_hygiene import check_hygiene


def gnu_tar():
    """package() relies on GNU tar options (--sort, --xattrs-include, --pax-option)."""
    try:
        result = subprocess.run(["tar", "--version"], capture_output=True, text=True)
    except OSError:
        return False
    return "GNU tar" in result.stdout


ID = "docker-engine-29.10.0-1"
HELPER = b"exec bridge fixture\n"
HELPER_SHA256 = hashlib.sha256(HELPER).hexdigest()
LOCKED = {
    "ca-certificates": "20250419",
    "containerd.io": "2.4.2-4~debian.13~trixie",
    "dbus": "1.16.2-2",
    "docker-buildx-plugin": "0.39.1-1~debian.13~trixie",
    "docker-ce": "5:29.10.0-1~debian.13~trixie",
    "docker-ce-cli": "5:29.10.0-1~debian.13~trixie",
    "iproute2": "6.15.0-1",
    "libc6": "2.41-12",
    "skopeo": "1.18.0+ds1-1+b5",
    "systemd": "257.9-1~deb13u1",
    "systemd-resolved": "257.9-1~deb13u1",
    "systemd-sysv": "257.9-1~deb13u1",
    "udev": "257.9-1~deb13u1",
    "umoci": "0.4.7+ds-4+b9",
}


def write_config(directory, mutate=None):
    data = tomllib.loads(DEFAULT_CONFIG.read_text())
    data["helper"]["sha256"] = HELPER_SHA256
    if mutate:
        mutate(data)
    path = Path(directory) / "engine.toml"
    path.write_text(dump_toml(data))
    return path


def dump_toml(data):
    """Enough TOML for the engine config: tables of strings, ints and string lists."""
    def value(item):
        if isinstance(item, list):
            return "[" + ", ".join(value(entry) for entry in item) + "]"
        return json.dumps(item)

    lines = []

    def emit(prefix, table):
        scalars = {key: item for key, item in table.items() if not isinstance(item, dict)}
        if prefix:
            lines.append(f"[{prefix}]")
        lines.extend(f"{json.dumps(key)} = {value(item)}" for key, item in scalars.items())
        for key, item in table.items():
            if isinstance(item, dict):
                emit(f"{prefix}.{key}" if prefix else key, item)

    emit("", data)
    return "\n".join(lines) + "\n"


class EngineConfigTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)

    def test_repository_config_loads(self):
        config, digest = load_config()
        self.assertEqual(config["docker"]["version"], "29.10.0")
        self.assertEqual(digest, hashlib.sha256(DEFAULT_CONFIG.read_bytes()).hexdigest())
        self.assertEqual(check_engine_id(config, ID), ID)
        self.assertIs(config["helper"]["loopback_tcp"], True)

    def test_older_helper_config_can_omit_loopback_tcp(self):
        config, _ = load_config(write_config(self.directory, lambda data: data["helper"].pop("loopback_tcp")))
        self.assertNotIn("loopback_tcp", config["helper"])

    def test_engine_ids(self):
        config, _ = load_config()
        for bad in ("docker-engine-29.10.1-1", "docker-engine-29.10.0-0", "alpine-3.24.2-lts-1",
                    "docker-engine-29.10.0-1a"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                check_engine_id(config, bad)

    def test_invalid_config(self):
        def set_value(section, key, item):
            return lambda data: data[section].__setitem__(key, item)

        cases = {
            "suite": set_value("debian", "suite", "bookworm"),
            "arch": set_value("debian", "arch", "amd64"),
            "mirror": set_value("debian", "mirror", "https://example.com/debian"),
            "fingerprint": set_value("debian", "archive_key_fingerprint", "04b54c3c"),
            "key url": set_value("debian", "security_key_url", "http://example.com/key.asc"),
            "docker repository": set_value("docker", "repository", "https://example.com/docker"),
            "docker pin": lambda data: data["docker"]["pins"].__setitem__(
                "docker-ce", "5:29.10.1-1~debian.13~trixie"),
            "extra pin": lambda data: data["docker"]["pins"].__setitem__("docker-compose-plugin", "1"),
            "helper commit": set_value("helper", "commit", "5dc4509"),
            "helper source": set_value("helper", "repository", "someone/fork"),
            "helper digest": set_value("helper", "sha256", "0" * 64),
            "helper loopback capability string": set_value("helper", "loopback_tcp", "true"),
            "helper loopback capability number": set_value("helper", "loopback_tcp", 1),
            "helper path": set_value("helper", "install_path", "/opt/../usr/bin/bridge"),
            "missing skopeo": lambda data: data["image"]["packages"].remove("skopeo"),
            "missing udev": lambda data: data["image"]["packages"].remove("udev"),
            "unsorted": lambda data: data["image"]["packages"].reverse(),
            "lock outside": set_value("image", "lock", "../engine.lock"),
            "unknown key": set_value("image", "extra", "value"),
            "schema": lambda data: data.__setitem__("schema", 2),
        }
        for name, mutate in cases.items():
            with self.subTest(name=name), self.assertRaises(ValueError):
                load_config(write_config(self.directory, mutate))

    def test_docker_version_from_debian_version(self):
        self.assertEqual(docker_version("5:29.10.0-1~debian.13~trixie"), "29.10.0")
        self.assertIsNone(docker_version("29.10"))


class EngineLockTest(unittest.TestCase):
    def test_round_trip_and_canonical_form(self):
        data = encode_lock(LOCKED)
        self.assertEqual(decode_lock(data), LOCKED)
        self.assertTrue(data.startswith(b"ca-certificates=20250419\ncontainerd.io=2.4.2-4~debian"))
        for bad in (data.replace(b"dbus", b"zzz"), data.rstrip(b"\n"), data + b"dbus=1\n",
                    b"Docker=1\n"):
            with self.subTest(bad=bad[:20]), self.assertRaises(ValueError):
                decode_lock(bad)

    def test_lock_must_hold_top_level_packages_and_docker_version(self):
        config, _ = load_config()
        self.assertEqual(check_lock(config, LOCKED), LOCKED)
        missing = {name: version for name, version in LOCKED.items() if name != "umoci"}
        with self.assertRaises(ValueError):
            check_lock(config, missing)
        with self.assertRaises(ValueError):
            check_lock(config, {**LOCKED, "docker-ce": "5:29.10.1-1~debian.13~trixie"})

    def test_dpkg_installed(self):
        output = "ii \tlibc6\t2.41-12\nun \told\t\nii \tdbus\t1.16.2-2\n"
        result = subprocess.CompletedProcess([], 0, stdout=output, stderr="")
        with patch("scripts.engine_lock.subprocess.run", return_value=result) as run:
            self.assertEqual(dpkg_installed(Path("/root-fixture")), {"libc6": "2.41-12", "dbus": "1.16.2-2"})
        self.assertIn("--admindir=/root-fixture/var/lib/dpkg", run.call_args.args[0])
        broken = subprocess.CompletedProcess([], 0, stdout="iU \tdbus\t1.16.2-2\n", stderr="")
        with patch("scripts.engine_lock.subprocess.run", return_value=broken), self.assertRaises(ValueError):
            dpkg_installed(Path("/root-fixture"))


class EngineImageTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.config, _ = load_config(write_config(self.directory))
        self.keys = self.directory / "keys"
        self.keys.mkdir()
        for name in ("debian-archive", "debian-security", "docker"):
            (self.keys / f"{name}.gpg").write_bytes(name.encode())
        self.helper = self.directory / "helper"
        self.helper.write_bytes(HELPER)
        self.root = self.directory / "stage" / "rootfs"
        self.root.mkdir(parents=True)
        self.lock = encode_lock(LOCKED)
        self.record = record_bytes(ID, self.config, HELPER_SHA256, self.lock)

    def test_golden_record(self):
        self.assertEqual(self.record, (
            f"format=1\nengine_id={ID}\ndebian_suite=trixie\ndocker_version=29.10.0\n"
            f"helper_sha256={HELPER_SHA256}\nlock_sha256={hashlib.sha256(self.lock).hexdigest()}\n"
        ).encode())

    def test_sources_bind_each_repository_to_its_key(self):
        lines = sources(self.config, self.keys, image=True)
        self.assertEqual(lines, [
            "deb [signed-by=/etc/apt/keyrings/debian-archive.gpg] https://deb.debian.org/debian trixie main",
            "deb [signed-by=/etc/apt/keyrings/debian-archive.gpg] https://deb.debian.org/debian trixie-updates main",
            "deb [signed-by=/etc/apt/keyrings/debian-security.gpg] "
            "https://security.debian.org/debian-security trixie-security main",
            "deb [arch=arm64 signed-by=/etc/apt/keyrings/docker.gpg] "
            "https://download.docker.com/linux/debian trixie stable",
        ])
        self.assertIn(str(self.keys / "docker.gpg"), sources(self.config, self.keys)[3])

    def fake_root(self):
        """What mmdebstrap and the packages leave behind, before configure and clean."""
        for name in engine_image.EXECUTABLES:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"#!/bin/sh\n")
            path.chmod(0o755)
        for name, data in (("etc/hostname", b"runner\n"), ("etc/machine-id", b"0123\n"),
                           ("etc/apt/sources.list", b"deb x\n"), ("var/lib/apt/lists/x_Packages", b"x"),
                           ("var/cache/apt/pkgcache.bin", b"x"), ("var/log/apt/history.log", b"x"),
                           ("etc/apt/apt.conf.d/99mmdebstrap", b"x"), ("var/log/dpkg.log", b"x")):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        (self.root / "var/log/journal").mkdir()

    def enable(self, *args, **_kwargs):
        """Model `systemctl enable`: link only the units the command names, by their install target."""
        if args[:4] == ("chroot", str(self.root), "systemctl", "enable"):
            for unit in args[4:]:
                target = next(wants for wants, units in engine_image.SERVICES.items() if unit in units)
                wants = self.root / "etc/systemd/system" / target
                wants.mkdir(parents=True, exist_ok=True)
                (wants / unit).symlink_to(f"/usr/lib/systemd/system/{unit}")

    def test_configure_enables_every_required_unit(self):
        self.fake_root()
        with patch("scripts.engine_image.run", side_effect=self.enable) as run:
            configure(self.root, self.config, self.keys, self.helper, self.record)
        requested = set(run.call_args.args[4:])
        self.assertEqual(requested, {unit for units in engine_image.SERVICES.values() for unit in units})

    def test_a_unit_left_out_of_enable_fails_the_check(self):
        self.fake_root()

        def enable_without_containerd(*args, **kwargs):
            self.enable(*(arg for arg in args if arg != "containerd.service"), **kwargs)

        with patch("scripts.engine_image.run", side_effect=enable_without_containerd):
            configure(self.root, self.config, self.keys, self.helper, self.record)
        clean(self.root)
        with patch("scripts.engine_image.dpkg_installed", return_value=LOCKED), \
                self.assertRaisesRegex(ValueError, "containerd.service is not enabled"):
            check_engine(self.root, self.config, self.lock, self.record)

    def test_configure_clean_and_check(self):
        self.fake_root()
        with patch("scripts.engine_image.run", side_effect=self.enable):
            configure(self.root, self.config, self.keys, self.helper, self.record)
        clean(self.root)
        with patch("scripts.engine_image.dpkg_installed", return_value=LOCKED):
            if os.geteuid() == 0:
                check_engine(self.root, self.config, self.lock, self.record)
            else:
                with self.assertRaisesRegex(ValueError, "root 0755"):
                    check_engine(self.root, self.config, self.lock, self.record)
        check_hygiene(self.root, build_paths=(self.directory,), patterns=STATE)
        helper = self.root / "usr/local/libexec/opsmaru/exec-socket-bridge"
        self.assertEqual(helper.read_bytes(), HELPER)
        self.assertEqual(helper.stat().st_mode & 0o777, 0o755)
        self.assertTrue((self.root / "var/log/journal").is_dir())
        self.assertFalse((self.root / "etc/hostname").exists())
        self.assertEqual((self.root / "etc/machine-id").read_bytes(), b"")
        lists = (self.root / "etc/apt/sources.list.d/macus-engine.list").read_text()
        self.assertNotIn(str(self.directory), lists)

    def test_check_refuses_drift(self):
        self.fake_root()
        with patch("scripts.engine_image.run", side_effect=self.enable):
            configure(self.root, self.config, self.keys, self.helper, self.record)
        clean(self.root)
        drifted = {**LOCKED, "dbus": "1.16.2-3"}
        with patch("scripts.engine_image.dpkg_installed", return_value=drifted), \
                self.assertRaisesRegex(ValueError, "differ from the lock"):
            check_engine(self.root, self.config, self.lock, self.record)
        (self.root / "etc/systemd/system/sockets.target.wants/docker.socket").unlink()
        with patch("scripts.engine_image.dpkg_installed", return_value=LOCKED), \
                self.assertRaisesRegex(ValueError, "docker.socket is not enabled"):
            check_engine(self.root, self.config, self.lock, self.record)

    def test_check_refuses_missing_dhcp_prerequisites(self):
        self.fake_root()
        with patch("scripts.engine_image.run", side_effect=self.enable):
            configure(self.root, self.config, self.keys, self.helper, self.record)
        clean(self.root)
        for name, message in (("usr/bin/udevadm", "missing executable /usr/bin/udevadm"),
                              (engine_image.NETWORK_CONFIG, "eth0 DHCP configuration is missing or changed")):
            with self.subTest(name=name):
                path = self.root / name
                original = path.with_suffix(".original")
                path.rename(original)
                try:
                    with patch("scripts.engine_image.dpkg_installed", return_value=LOCKED), \
                            self.assertRaisesRegex(ValueError, message):
                        check_engine(self.root, self.config, self.lock, self.record)
                finally:
                    original.rename(path)

    def test_dirty_state_is_found(self):
        self.fake_root()
        with self.assertRaises(ValueError):
            check_hygiene(self.root, patterns=STATE)

    def test_metadata(self):
        data = metadata(ID, self.config, 1764892800).decode()
        self.assertTrue(data.startswith("architecture: aarch64\ncreation_date: 1764892800\n"))
        self.assertIn(f'serial: "{ID}"', data)
        self.assertIn("  /etc/hostname:\n    when:\n    - create\n    - copy\n    template: hostname.tpl\n", data)

    @unittest.skipUnless(gnu_tar(), "packaging needs GNU tar (the Linux build host has it)")
    def test_package_is_a_unified_incus_image(self):
        (self.root / "etc").mkdir()
        (self.root / "etc/os-release").write_text("ID=debian\n")
        output = self.directory / "out"
        report = {"engine_id": ID, "lock_sha256": hashlib.sha256(self.lock).hexdigest()}
        built = package(self.root.parent, output, self.config, report, self.lock, 1764892800)
        archive = output / f"{ID}.incus.tar.xz"
        fingerprint = hashlib.sha256(archive.read_bytes()).hexdigest()
        self.assertEqual(built["incus_fingerprint"], fingerprint)
        self.assertEqual((output / "SHA256SUMS").read_text(), f"{fingerprint}  {archive.name}\n")
        self.assertEqual((output / f"{ID}.lock").read_bytes(), self.lock)
        self.assertEqual(json.loads((output / f"{ID}.build.json").read_text()), built)
        with tarfile.open(archive) as stream:
            names = stream.getnames()
            self.assertEqual(names[0], "metadata.yaml")
            self.assertTrue({"rootfs/etc/os-release", "templates/hostname.tpl", "templates/hosts.tpl"}
                            <= set(names))
            self.assertTrue(all(member.mtime <= 1764892800 for member in stream.getmembers()))
        with self.assertRaises(ValueError):
            package(self.root.parent, output, self.config, report, self.lock, 1764892800)

    def test_helper_digest(self):
        self.assertEqual(verify_helper(self.helper, self.config), self.helper)
        self.helper.write_bytes(b"other")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            verify_helper(self.helper, self.config)

    @unittest.skipUnless(shutil.which("git"), "requires git")
    def test_helper_source_must_be_the_pinned_commit(self):
        source = self.directory / "source"
        source.mkdir()
        git = ["git", "-C", str(source), "-c", "user.name=fixture", "-c", "user.email=f@example.invalid"]
        subprocess.run([*git, "init", "-q"], check=True)
        subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "fixture"], check=True)
        with self.assertRaisesRegex(ValueError, "pinned commit"):
            build_helper(source, self.directory / "built", self.config)
        head = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
        pinned = copy.deepcopy(self.config)
        pinned["helper"]["commit"] = head
        (source / "stray").write_text("x")
        with self.assertRaisesRegex(ValueError, "local changes"):
            build_helper(source, self.directory / "built", pinned)


@unittest.skipUnless(shutil.which("gpg"), "requires GnuPG")
class EngineKeyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        home = Path(directory.name)
        cls.addClassCleanup(subprocess.run, ["gpgconf", "--homedir", str(home), "--kill", "gpg-agent"],
                            capture_output=True)
        cls.gpg = ["gpg", "--homedir", str(home), "--batch", "--pinentry-mode", "loopback", "--passphrase", ""]
        cls.keys = {name: cls.generate_key(f"{name} <{name}@example.invalid>")
                    for name in ("debian-archive", "debian-security", "docker", "other")}

    @classmethod
    def generate_key(cls, identity):
        subprocess.run(cls.gpg + ["--quick-generate-key", identity, "ed25519", "sign", "0"],
                       check=True, capture_output=True)
        result = subprocess.check_output(cls.gpg + ["--with-colons", "--list-keys", identity], text=True)
        return next(line.split(":")[9] for line in result.splitlines() if line.startswith("fpr:"))

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.inputs = self.directory / "inputs"
        self.inputs.mkdir()
        for name in ("debian-archive", "debian-security", "docker"):
            self.export(name, name)

    def export(self, name, key):
        armored = subprocess.check_output(self.gpg + ["--armor", "--export", self.keys[key]])
        (self.inputs / f"{name}.asc").write_bytes(armored)

    def config(self):
        def pin(data):
            data["debian"]["archive_key_fingerprint"] = self.keys["debian-archive"]
            data["debian"]["security_key_fingerprint"] = self.keys["debian-security"]
            data["docker"]["signer_fingerprint"] = self.keys["docker"]
        config, _ = load_config(write_config(self.directory, pin))
        return config

    def test_pinned_keys_become_keyrings(self):
        keys = fetch_keys(self.config(), self.directory / "keys", self.inputs)
        self.assertEqual(sorted(path.name for path in keys.iterdir()),
                         ["debian-archive.gpg", "debian-security.gpg", "docker.gpg"])

    def test_wrong_or_extra_key_is_refused(self):
        self.export("docker", "other")
        with self.assertRaisesRegex(ValueError, "docker signing key"):
            fetch_keys(self.config(), self.directory / "keys", self.inputs)
        both = subprocess.check_output(
            self.gpg + ["--armor", "--export", self.keys["docker"], self.keys["other"]])
        (self.inputs / "docker.asc").write_bytes(both)
        with self.assertRaisesRegex(ValueError, "docker signing key"):
            fetch_keys(self.config(), self.directory / "keys2", self.inputs)


if __name__ == "__main__":
    unittest.main()
