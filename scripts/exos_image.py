"""Build an exOS appliance disk with Nix and stage its format-2 release assets."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
import uuid

from scripts import exos_state
from scripts.appliance_config import require
from scripts.image_artifacts import package
from scripts.image_hygiene import check_hygiene


ROOT = Path(__file__).resolve().parents[1]
CHANNELS = ("lts", "stable")
APPLIANCE_ID = re.compile(r"exos-(?P<release>[0-9]+\.[0-9]+)-(?P<channel>lts|stable)-[1-9][0-9]*")
STORE_PATH = re.compile(r"/nix/store/[0-9a-df-np-sv-z]{32}-[A-Za-z0-9+._?=-]+")
KERNEL_RELEASE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]*")
SHA256 = re.compile(r"[0-9a-f]{64}")
RECORD_KEYS = ("format", "appliance_id", "channel", "base", "nixos_release", "system_path",
               "closure_sha256", "kernel_release")
RECORD = "etc/macus-appliance-image"
KERNEL_RECORD = "etc/tama-zfs-qualified-kernel"
ROOT_PARTITION = "root"
# GPT type GUID of an arm64 root partition (Discoverable Partitions Specification).
ROOT_TYPE_ARM64 = uuid.UUID("b921b045-1df0-41c3-af44-4c6f280d3fae")
SECTOR = 512


def parse_record(data):
    """The fields of a format-2 record, validating its exact shape."""
    require(data.endswith(b"\n") and data.isascii(), "record must be ASCII and end in LF")
    lines = data.decode("ascii").split("\n")[:-1]
    require(len(lines) == len(RECORD_KEYS), "record has the wrong number of lines")
    fields = {}
    for key, line in zip(RECORD_KEYS, lines, strict=True):
        name, separator, value = line.partition("=")
        require(separator and name == key and value, f"record line must be {key}=<value>")
        fields[key] = value
    require(fields["format"] == "2", "record format must be 2")
    match = APPLIANCE_ID.fullmatch(fields["appliance_id"])
    require(match is not None, "malformed appliance ID")
    require(match["channel"] == fields["channel"], "appliance ID names another channel")
    require(match["release"] == fields["nixos_release"], "appliance ID names another NixOS release")
    require(fields["base"] == "exos", "record base must be exos")
    require(STORE_PATH.fullmatch(fields["system_path"]) is not None, "malformed system path")
    require(SHA256.fullmatch(fields["closure_sha256"]) is not None, "malformed closure digest")
    require(KERNEL_RELEASE.fullmatch(fields["kernel_release"]) is not None, "malformed kernel release")
    return fields


def check_manifest(manifest, fields):
    """The manifest is the sorted closure that the record names and hashes."""
    require(manifest.endswith(b"\n") and manifest.isascii(), "manifest must be ASCII and end in LF")
    paths = manifest.decode("ascii").split("\n")[:-1]
    require(paths == sorted(set(paths)), "manifest must be sorted and unique")
    require(all(STORE_PATH.fullmatch(path) for path in paths), "manifest holds a non-store path")
    require(fields["system_path"] in paths, "manifest does not contain the system")
    require(hashlib.sha256(manifest).hexdigest() == fields["closure_sha256"],
            "closure digest differs from the manifest")


def gpt_partitions(disk):
    """Name, type, byte offset and byte size of each partition in a 512-byte-sector GPT."""
    with disk.open("rb") as stream:
        stream.seek(SECTOR)
        header = stream.read(92)
        require(header[:8] == b"EFI PART", "disk has no GPT header")
        entries_lba, count, size = struct.unpack_from("<QII", header, 72)
        require(0 < count <= 256 and size >= 128, "unexpected GPT entry table")
        stream.seek(entries_lba * SECTOR)
        table = stream.read(count * size)
    partitions = []
    for index in range(count):
        entry = table[index * size:(index + 1) * size]
        if entry[:16] == bytes(16):
            continue
        first, last = struct.unpack_from("<QQ", entry, 32)
        name = entry[56:128].decode("utf-16-le").rstrip("\x00")
        partitions.append({
            "name": name,
            "type": uuid.UUID(bytes_le=entry[:16]),
            "offset": first * SECTOR,
            "size": (last - first + 1) * SECTOR,
        })
    return partitions


def root_partition(disk):
    roots = [part for part in gpt_partitions(disk) if part["name"] == ROOT_PARTITION]
    require(len(roots) == 1, "disk must have exactly one root partition")
    require(roots[0]["type"] == ROOT_TYPE_ARM64, "root partition is not an arm64 root")
    return roots[0]


def debugfs(disk, partition, request):
    result = subprocess.run(
        ["debugfs", "-R", request, f'{disk}?offset={partition["offset"]}'],
        check=True, capture_output=True,
    )
    return result.stdout


def read_root_file(disk, partition, path):
    data = debugfs(disk, partition, f"cat /{path}")
    require(data, f"/{path} is missing or empty in the image")
    return data


def dump_root(disk, partition, target):
    """Copy the root file system out of the image for offline inspection."""
    target.mkdir()
    subprocess.run(["debugfs", "-R", f"rdump / {target}", f'{disk}?offset={partition["offset"]}'],
                   check=True, capture_output=True)


def remove_tree(path):
    """Remove a dumped root: its Nix store directories are read-only, as in the image."""
    for parent, dirs, _ in os.walk(path):
        for name in dirs:
            directory = Path(parent) / name
            if not directory.is_symlink():
                directory.chmod(0o755)
    path.chmod(0o755)
    shutil.rmtree(path)


def nix(subcommand, *args, capture=True):
    """Run a flake command against the reviewed lock: inputs that are missing or
    out of date fail the build instead of being resolved anew, as in CI."""
    command = ["nix", "--extra-experimental-features", "nix-command flakes", subcommand,
               "--no-update-lock-file", *args]
    result = subprocess.run(command, cwd=ROOT, check=True, text=True,
                            capture_output=capture)
    return result.stdout if capture else None


def flake_inputs():
    lock = json.loads((ROOT / "flake.lock").read_text())
    def locked(name):
        node = lock["nodes"][name]["locked"]
        return {key: node[key] for key in ("type", "owner", "repo", "rev", "narHash") if key in node}
    exos = lock["nodes"][lock["nodes"]["root"]["inputs"]["exos"]]
    return {
        "exos": locked(lock["nodes"]["root"]["inputs"]["exos"]),
        "nixpkgs": locked(exos["inputs"]["nixpkgs"]),
    }


def build_report(fields, facts, state_versions, repository, commit, workflow_run_url):
    return {
        "appliance_id": fields["appliance_id"],
        "channel": fields["channel"],
        "base": "exos",
        "nixos_release": fields["nixos_release"],
        "system_path": fields["system_path"],
        "closure_sha256": fields["closure_sha256"],
        "kernel_release": fields["kernel_release"],
        "zfs_version": facts["zfs"],
        "incus_version": facts["incus"],
        "exos_state_versions": state_versions,
        "flake_lock_sha256": hashlib.sha256((ROOT / "flake.lock").read_bytes()).hexdigest(),
        "inputs": flake_inputs(),
        "repository": repository,
        "commit": commit,
        "workflow_run_url": workflow_run_url,
    }


def build(channel, appliance_id, repository, commit, workflow_run_url, output):
    require(channel in CHANNELS, f"unknown channel {channel}")
    facts = json.loads(nix("eval", "--json", f".#appliances.{channel}"))
    require(facts["id"] == appliance_id,
            f"flake builds {facts['id']}; bump the channel release in nix/channels.nix")
    state = json.loads(nix("eval", "--json", f".#exosState.{channel}"))
    state_versions = exos_state.check(state)
    image_out = Path(nix("build", "--no-link", "--print-out-paths", f".#packages.aarch64-linux.exos-{channel}").strip())
    record_out = Path(nix("build", "--no-link", "--print-out-paths",
                          f".#packages.aarch64-linux.exos-{channel}-record").strip())
    record = (record_out / "record").read_bytes()
    manifest = (record_out / "manifest").read_bytes()
    fields = parse_record(record)
    require(fields["appliance_id"] == appliance_id and fields["channel"] == channel,
            "record names another appliance")
    require(fields["kernel_release"] == facts["kernelRelease"], "record names another kernel")
    check_manifest(manifest, fields)

    with tempfile.TemporaryDirectory(prefix=".exos-image-", dir=output.parent) as directory:
        work = Path(directory)
        disk = work / "disk.raw"
        shutil.copyfile(image_out / facts["imageFile"], disk)
        os.chmod(disk, 0o644)
        partition = root_partition(disk)
        require(read_root_file(disk, partition, RECORD) == record, "image record differs")
        require(read_root_file(disk, partition, KERNEL_RECORD)
                == f'{fields["kernel_release"]}\n'.encode(), "qualified-kernel record differs")
        root = work / "root"
        dump_root(disk, partition, root)
        require((root / fields["system_path"].lstrip("/")).is_dir(), "image lacks its system")
        require(not (root / "etc/hostid").exists(), "image root carries /etc/hostid")
        check_hygiene(root, build_paths=(str(ROOT), str(work)))
        exos_state.check_root(root, fields["system_path"], state["list"])
        remove_tree(root)

        report = build_report(fields, facts, state_versions, repository, commit, workflow_run_url)
        package(disk, output, report, manifest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", required=True, choices=CHANNELS)
    parser.add_argument("--appliance-id", required=True)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--workflow-run-url", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    require(APPLIANCE_ID.fullmatch(args.appliance_id) is not None, "malformed appliance ID")
    build(args.channel, args.appliance_id, args.repository, args.commit, args.workflow_run_url,
          args.output.resolve())


if __name__ == "__main__":
    main()
