# Spec Delta

## ADDED Requirements

### Requirement: exOS appliance build

The repository SHALL build exOS appliance images from a Nix flake that takes exOS as an input and follows the nixpkgs revision exOS pins. `flake.lock` SHALL be the only package pin, and it SHALL change only through a human-reviewed diff, never automatically in CI. The image SHALL be a GPT disk assembled without booting a VM, with an EFI system partition holding systemd-boot and one unified kernel image, and an ext4 arm64 root partition labelled `root`. The image MUST NOT contain Macus guest helper scripts, a machine ID, SSH host keys, cloud-init instance state, logs, credentials or build host paths.

#### Scenario: Locked build

- **WHEN** an exOS image is built for a channel
- **THEN** every store path in it comes from the locked exOS and nixpkgs inputs and the reviewed files in `nix/`

#### Scenario: Image hygiene

- **WHEN** the root file system is read out of the built disk
- **THEN** it has no machine ID, host keys, cloud-init instance state, logs, credentials or build paths, and no `/etc/hostid`

### Requirement: exOS kernel channels

The exOS build SHALL offer two channels from the same nixpkgs revision. `lts` SHALL use NixOS's default long-term kernel package set, its ZFS 2.4 package and Incus LTS. `stable` SHALL use the newest kernel package set in that revision, a ZFS release whose supported kernel range includes it, and the Incus feature release. Where nixpkgs lacks such a ZFS release, the build SHALL use a reviewed override built from the signed upstream release archive, pinned by digest. An image SHALL carry exactly one kernel and its matching ZFS module, and evaluation SHALL fail when the ZFS package does not support the channel's kernel.

#### Scenario: Unsupported kernel

- **WHEN** a channel selects a kernel outside its ZFS package's supported range
- **THEN** evaluation fails and no image is built

#### Scenario: ZFS override retired

- **WHEN** nixpkgs packages a ZFS release that supports the `stable` kernel
- **THEN** a reviewed change replaces the override with the nixpkgs package and bumps the `stable` release number

### Requirement: exOS appliance identity

Each exOS image SHALL have the ID `exos-<NixOS major.minor>-<channel>-<release>`, where `release` is a positive integer committed per channel in `nix/channels.nix`. The build workflow SHALL refuse an input ID that differs from the ID the flake builds, or that already has a release or tag.

#### Scenario: Unbumped release

- **WHEN** a build is dispatched with an ID other than the one the flake builds
- **THEN** it fails before building

### Requirement: Image record format 2

Each exOS image SHALL contain `/etc/macus-appliance-image` in format 2: ASCII LF-terminated `key=value` lines, in order, for `format`, `appliance_id`, `channel`, `base`, `nixos_release`, `system_path`, `closure_sha256` and `kernel_release`, with no other keys, where `base` is `exos`. The manifest SHALL be every store path in the closure of `system_path`, sorted with `LC_ALL=C` without duplicates, each line LF-terminated, and `closure_sha256` SHALL be the SHA-256 of exactly those bytes. `/etc/tama-zfs-qualified-kernel` SHALL contain `kernel_release` followed by LF. Both files SHALL sit on the root partition outside the system closure. The build SHALL read both files back from the built disk and fail if either differs from the build's record.

#### Scenario: Record names the closure

- **WHEN** a format 2 image is built
- **THEN** its manifest contains `system_path`, hashes to `closure_sha256`, and equals the release's `<id>.manifest`

#### Scenario: Malformed record

- **WHEN** a record has a missing, extra or reordered key, another format, or an ID that names another channel or NixOS release
- **THEN** the build fails and produces no artifacts

### Requirement: Guest unit contract

Each exOS image SHALL carry systemd units that start the Macus helpers delivered by the seed under `/usr/local/libexec`: `tama-bootstrap.service` on every boot after cloud-init when its script exists, and `tama-storage.service` and `tama-bridge.service` on every boot once `/var/lib/tama-guest/enabled` exists. Incus's socket, daemon and startup units SHALL start only when that marker exists, and only after `tama-storage.service`. Unit output SHALL go to the journal and to `hvc0`. Every exOS root SHALL use ZFS host ID `00000000`.

#### Scenario: First boot before verification

- **WHEN** an exOS image boots and the Macus bootstrap has not yet verified it
- **THEN** neither Incus nor the storage helper has started, and `/var/lib/incus` is untouched

#### Scenario: Later boots

- **WHEN** an enabled appliance boots again
- **THEN** systemd starts storage, then Incus, then the bridge, without the bootstrap
- **AND** neither the socket nor a boot target is skipped to break an ordering cycle

#### Scenario: Appliance shuts down

- **WHEN** an enabled appliance shuts down
- **THEN** the active Incus instance shutdown unit stops running workloads before the daemon and socket stop and before persistent storage is released

#### Scenario: Daemon-only restart

- **WHEN** the Incus daemon restarts without powering off the appliance
- **THEN** the restart does not stop running workloads

### Requirement: exOS image workflow

exOS images SHALL be built only by manual dispatch on a GitHub-hosted Linux arm64 runner, with minimal permissions and SHA-pinned third-party actions, and SHALL produce the same asset set as format 1 images attached to a **draft** release. CI SHALL evaluate both channels on every push without building them. CI success MUST NOT be reported as boot, ZFS or hardware evidence.

#### Scenario: Draft only

- **WHEN** the exOS image workflow completes without dry run
- **THEN** its release is a draft and nothing is published
