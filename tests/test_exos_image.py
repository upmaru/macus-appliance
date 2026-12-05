import hashlib
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
import uuid

from scripts.exos_image import ROOT_TYPE_ARM64, check_manifest, dump_root, gpt_partitions
from scripts.exos_image import parse_record, read_root_file, remove_tree, root_partition


SYSTEM = "/nix/store/0123456789abcdfghijklmnpqrsvwxyz-nixos-system-tama-incus-26.05"
MANIFEST = (
    "/nix/store/00000000000000000000000000000000-glibc-2.42\n"
    f"{SYSTEM}\n"
).encode("ascii")
CLOSURE = hashlib.sha256(MANIFEST).hexdigest()
RECORD = f"""format=2
appliance_id=exos-26.05-lts-1
channel=lts
base=exos
nixos_release=26.05
system_path={SYSTEM}
closure_sha256={CLOSURE}
kernel_release=6.18.65
""".encode("ascii")
ESP_TYPE = uuid.UUID("c12a7328-f81f-11d2-ba4b-00a0c93ec93b")
MIB = 1024 * 1024


def gpt_entry(type_guid, first, last, name):
    return (type_guid.bytes_le + uuid.uuid4().bytes_le + struct.pack("<QQQ", first, last, 0)
            + name.encode("utf-16-le").ljust(72, b"\x00"))


def write_gpt(disk, partitions, size):
    """A minimal 512-byte-sector GPT: header at LBA 1, 128 entries from LBA 2."""
    entries = b"".join(gpt_entry(*part) for part in partitions).ljust(128 * 128, b"\x00")
    header = struct.pack("<8sIIIIQQQQ16sQII", b"EFI PART", 0x10000, 92, 0, 0, 1,
                         size // 512 - 1, 34, size // 512 - 34, uuid.uuid4().bytes_le, 2, 128, 128)
    with disk.open("r+b") as stream:
        stream.seek(512)
        stream.write(header)
        stream.seek(1024)
        stream.write(entries)


@unittest.skipUnless(shutil.which("mkfs.ext4") and shutil.which("debugfs"), "needs e2fsprogs")
class DiskTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)
        tree = self.work / "tree"
        (tree / "etc").mkdir(parents=True)
        (tree / "etc/macus-appliance-image").write_bytes(RECORD)
        (tree / "etc/tama-zfs-qualified-kernel").write_bytes(b"6.18.65\n")
        (tree / SYSTEM.lstrip("/")).mkdir(parents=True)
        (tree / SYSTEM.lstrip("/") / "init").write_text("#!/bin/sh\n")
        self.disk = self.work / "disk.raw"
        size = 24 * MIB
        with self.disk.open("wb") as stream:
            stream.truncate(size)
        write_gpt(self.disk, [
            (ESP_TYPE, 2048, 6143, "esp"),
            (ROOT_TYPE_ARM64, 8192, 8192 + 12 * 2048 - 1, "root"),
        ], size)
        subprocess.run(["mkfs.ext4", "-q", "-F", "-E", f"offset={8192 * 512}", "-d", tree,
                        self.disk, "12M"], check=True)

    def test_partitions(self):
        parts = gpt_partitions(self.disk)
        self.assertEqual([part["name"] for part in parts], ["esp", "root"])
        root = root_partition(self.disk)
        self.assertEqual((root["offset"], root["size"]), (8192 * 512, 12 * MIB))

    def test_reads_records_and_dumps_root(self):
        root = root_partition(self.disk)
        self.assertEqual(read_root_file(self.disk, root, "etc/macus-appliance-image"), RECORD)
        self.assertEqual(read_root_file(self.disk, root, "etc/tama-zfs-qualified-kernel"),
                         b"6.18.65\n")
        with self.assertRaises(ValueError):
            read_root_file(self.disk, root, "etc/missing")
        target = self.work / "dump"
        dump_root(self.disk, root, target)
        self.assertEqual((target / "etc/macus-appliance-image").read_bytes(), RECORD)
        self.assertTrue((target / SYSTEM.lstrip("/") / "init").is_file())

    def test_refuses_a_disk_without_an_arm64_root(self):
        size = 24 * MIB
        write_gpt(self.disk, [(ESP_TYPE, 2048, 6143, "root")], size)
        with self.assertRaises(ValueError):
            root_partition(self.disk)


class RecordTest(unittest.TestCase):
    def test_golden_record(self):
        fields = parse_record(RECORD)
        self.assertEqual(fields["appliance_id"], "exos-26.05-lts-1")
        self.assertEqual(fields["system_path"], SYSTEM)
        check_manifest(MANIFEST, fields)

    def test_rejects_malformed_records(self):
        cases = [
            RECORD.replace(b"format=2", b"format=1"),
            RECORD.replace(b"channel=lts", b"channel=stable"),
            RECORD.replace(b"nixos_release=26.05", b"nixos_release=25.11"),
            RECORD.replace(b"base=exos", b"base=alpine"),
            RECORD.rstrip(b"\n"),
            RECORD + b"extra=1\n",
            RECORD.replace(b"kernel_release=6.18.65\n", b""),
            RECORD.replace(SYSTEM.encode(), b"/tmp/system"),
            RECORD.replace(CLOSURE.encode(), b"0" * 63),
        ]
        lines = RECORD.split(b"\n")
        lines[2], lines[3] = lines[3], lines[2]
        cases.append(b"\n".join(lines))
        for case in cases:
            with self.subTest(case=case), self.assertRaises(ValueError):
                parse_record(case)

    def test_rejects_a_manifest_the_record_does_not_name(self):
        fields = parse_record(RECORD)
        for manifest in (
            MANIFEST + b"/nix/store/11111111111111111111111111111111-extra\n",
            b"".join(reversed(MANIFEST.splitlines(keepends=True))),
            MANIFEST.replace(SYSTEM.encode(), b"/nix/store/22222222222222222222222222222222-x"),
        ):
            with self.subTest(manifest=manifest), self.assertRaises(ValueError):
                check_manifest(manifest, fields)


class RemoveTreeTest(unittest.TestCase):
    def test_removes_a_root_with_read_only_store_directories(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "root"
            unit = root / "nix/store/00x1-unit-systemd-timesyncd.service"
            unit.mkdir(parents=True)
            (unit / "timesyncd.service").write_text("[Unit]\n")
            (root / "etc").mkdir()
            (root / "etc/link").symlink_to("/nix/store")
            for path in (unit, unit.parent, unit.parent.parent):
                path.chmod(0o555)
            remove_tree(root)
            self.assertFalse(root.exists())


if __name__ == "__main__":
    unittest.main()
