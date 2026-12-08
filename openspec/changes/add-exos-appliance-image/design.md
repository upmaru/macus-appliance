# Design

## Context

Macus boots the appliance under Virtualization.framework with EFI, a root disk, a data disk, a NoCloud seed, NAT networking, vsock and a virtio console logged to `serial.log`. The seed writes Macus's guest helpers into `/usr/local/libexec` and runs `tama-bootstrap.sh`, which verifies the image record, sets up storage, starts Incus and the vsock bridge, and reports progress as `MACUS_OBSERVATION` lines on the console.

exOS (upmaru/exos) pins nixpkgs 26.05 and provides `nixosModules.exos` (its management runtime) and `nixosModules.vz-guest` (EFI boot through a unified kernel image, `console=hvc0`, `eth0` by DHCPv4, no login, a GPT image built with systemd-repart).

Versions on 2026-12-05, from the pinned nixpkgs (`9aa1957`, 2026-11-29):

| Component | `lts` | `stable` |
| --- | --- | --- |
| Kernel | `linuxPackages` 6.18.65 | `linuxPackages_latest` 7.3.6 |
| ZFS | `zfs_2_4` 2.4.4 | 2.4.5 from `nix/zfs.nix` |
| Incus | `incus-lts` 7.0.2 | `incus` 7.7.0 |

## Decisions

### 1. Build with systemd-repart, not a VM

`image.repart` assembles the GPT disk from store paths without booting a VM, so the arm64 runner needs no KVM. The EFI partition holds systemd-boot and the unified kernel image; nothing updates the boot loader in place. The root partition is ext4, at least 3.5 GiB, and grows to the disk at boot.

### 2. One nixpkgs pin, channels choose packages

Both channels evaluate the same nixpkgs. A channel sets only the kernel package set, the ZFS package and the Incus package. The build refuses a kernel that its ZFS package marks unsupported, because NixOS marks such a module broken and evaluation fails. `nixos-unstable` was considered for `stable`; on 2026-12-05 it has the same kernel, ZFS and Incus versions, so a second pin adds churn without newer packages.

### 3. ZFS 2.4.5 override for `stable`

`nix/zfs.nix` calls nixpkgs's own `zfs/generic.nix` with version 2.4.5 and a 7.3 kernel limit, and replaces its source with the signed release tarball (SHA-256 `d67b9492…3dfec`, matching `zfs-2.4.5.sha256.asc`). Delete the file and return to `zfs_2_4` once nixpkgs packages 2.4.5.

### 4. Appliance ID in the repository

`nix/channels.nix` holds a release number per channel, and the ID is `exos-<NixOS release>-<channel>-<release>`, such as `exos-26.05-lts-1`. The workflow refuses an input ID that differs from what the flake builds, so every changed image needs a reviewed bump.

### 5. Image record format 2

```text
format=2
appliance_id=<id>
channel=<lts|stable>
base=exos
nixos_release=<major.minor>
system_path=<store path of the NixOS system>
closure_sha256=<lowercase SHA-256 of the manifest>
kernel_release=<uname -r>
```

The manifest is every store path in the system closure, one per line, sorted with `LC_ALL=C` and de-duplicated, each line ending in LF. The record and `/etc/tama-zfs-qualified-kernel` are written into the root partition outside the closure, so the record can name the closure. Macus verifies a booted image by comparing `readlink /run/current-system` with `system_path`; store paths are content-addressed by their inputs, so that check covers the whole closure.

### 6. Guest unit contract v1

NixOS keeps `/etc/systemd/system` in the store, so Macus cannot install units from its seed. The image therefore carries the units, and Macus keeps the scripts:

| Unit | Runs | Starts when |
| --- | --- | --- |
| `tama-bootstrap.service` | `/usr/local/libexec/tama-bootstrap.sh` | Every boot after `cloud-final`, if the script exists |
| `tama-storage.service` | `tama-storage.sh` / `tama-storage.sh stop` | Every boot, if `/var/lib/tama-guest/enabled` exists; before Incus |
| `tama-bridge.service` | `tama-incus-guard.sh ensure`, then `python3 tama-bridge.py` | Same condition; after storage and Incus |
| `incus.socket`, `incus.service`, `incus-startup.service` | NixOS module | Same condition; never started by `sockets.target` or `multi-user.target` |

On first boot the bootstrap verifies the image, writes the `enabled` marker and starts `tama-storage`, then Incus and the bridge. On later boots systemd starts them in order. Macus's exOS user-data therefore needs no `runcmd`.

The Incus socket requires the appliance storage service, which starts after `basic.target`. The `-1` drafts retained the socket's default ordering before `sockets.target`, which `basic.target` waits for. On hardware this cycle caused systemd to drop a job during boot and shutdown. Disable the socket's default dependencies and declare its `Before=shutdown.target` and `Conflicts=shutdown.target` explicitly. The socket requires and starts after storage, so it stops before storage. The appliance evaluation checks these invariants for each channel. The fixed images use new IDs ending in `-2`.

The appliance keeps the NixOS Incus module's soft daemon restart behavior. That puts
instance shutdown in `incus-startup.service`. Suppressing the module's automatic boot
activation also left this unit inactive, so Incus passed running workloads on to late
system shutdown and ZFS could not export. The guarded bridge now requires and starts
after `incus-startup.service`, including on the first boot when bootstrap starts the
bridge explicitly. Its start is a no-op so Macus's existing guard still owns daemon
activation and recovery. NixOS orders the unit after the Incus socket and daemon, so systemd
stops instances before either stops and before storage is released. Both configurations
use new image IDs ending in `-3`.

### 7. ZFS host identity

ZFS on NixOS requires `networking.hostId`. The image sets `00000000`, which OpenZFS treats as no host ID, matching Alpine roots that have no `/etc/hostid`. NixOS writes `/etc/hostid` at activation; Macus's format-2 verifier must accept that file only when it holds four zero bytes. Cross-root import is proven only by Macus hardware acceptance.

### 8. Static verification without booting

`scripts/exos_image.py` reads the GPT, locates the arm64 root partition, reads both records from it with `debugfs`, dumps the root file system, and reuses the existing hygiene check. The manifest must hash to the record's digest and contain `system_path`.

## Risks

- The 3.5 GiB root minimum is an estimate; the first build reports the closure size.
- Kernel 7.3 with ZFS 2.4.5 is upstream-supported but new; the `stable` image needs its own hardware qualification.
- Moving a runtime from `stable` to `lts` is unsafe: Incus 7.0 refuses a database written by 7.7. Macus should refuse that downgrade.
