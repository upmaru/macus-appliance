# Appliance image contract

Alpine images use format 1. exOS images use [format 2](#format-2-exos-images).

## Format 1 (Alpine images)

Macus pins an appliance archive and its raw disk by digest. It supplies the expected record through its NoCloud seed and checks the record and installed manifest at first boot.

### Records in the image

`/etc/macus-appliance-image` contains exactly these seven ASCII lines in order. Each line ends in LF, including the last one.

```text
format=1
appliance_id=<id>
channel=<lts|stable>
alpine_branch=v3.24
lock_sha256=<lowercase SHA-256>
manifest_sha256=<lowercase SHA-256>
kernel_release=<release>
```

`lock_sha256` covers the exact bytes of the channel's lock. The lock lists one `name=version` per line and uses C-locale sort order and LF endings.

The installed manifest is the image's `apk info -v` output sorted with `LC_ALL=C sort`. Each line ends in LF. For example, an LTS entry looks like `linux-lts-6.18.62-r0`. `manifest_sha256` covers those exact bytes and matches the digest of the released manifest.

`kernel_release` is the installed kernel's module directory name, such as `6.18.62-0-lts`. `/etc/tama-zfs-qualified-kernel` contains the same value followed by LF. Macus checks the running kernel during qualification and first boot.

Changes to these keys, their order, the manifest rule, or either file location require a new format number and a coordinated Macus change.

### Release assets

| File | Contents |
| --- | --- |
| `<id>.raw.tar.gz` | Gzip-compressed tar under 2 GiB with exactly one regular member, `disk.raw` |
| `SHA512SUMS` | SHA-512 of the compressed archive |
| `SHA256SUMS` | SHA-256 of the compressed archive and of `disk.raw` |
| `<id>.manifest` | Installed manifest bytes used for the image record |
| `<id>.build.json` | Build report |

The build report contains the following fields.

| Fields | Meaning |
| --- | --- |
| `appliance_id`, `channel`, `alpine_branch` | Image identity |
| `upstream_archive`, `upstream_archive_sha512`, `upstream_raw_sha256`, `signer_fingerprint` | Verified upstream image and signer |
| `config_sha256`, `lock_path`, `lock_sha256`, `manifest_sha256` | Configuration and package inputs and the installed manifest digest |
| `kernel_release`, `zfs_module_version` | Kernel module directory name and ZFS module APK version |
| `raw_bytes`, `raw_sha256`, `archive_bytes`, `archive_sha512` | Exact sizes and digests of the output image |
| `repository`, `commit`, `workflow_run_url` | Source repository, build commit, and GitHub Actions run |

GitHub associates a build provenance attestation with the archive. The Macus catalog's pinned digests govern runtime trust.

## Format 2 (exOS images)

exOS images are NixOS systems built from `flake.nix` with exOS as an input. IDs have the form `exos-<NixOS release>-<channel>-<release>`, such as `exos-26.05-lts-1`. `nix/channels.nix` holds each channel's release number, and the build refuses an ID that differs from what the flake builds.

### Records in the image

`/etc/macus-appliance-image` contains exactly these eight ASCII lines in order, each ending in LF.

```text
format=2
appliance_id=<id>
channel=<lts|stable>
base=exos
nixos_release=<major.minor>
system_path=/nix/store/<hash>-nixos-system-tama-incus-<version>
closure_sha256=<lowercase SHA-256>
kernel_release=<release>
```

The manifest is every store path in the closure of `system_path`, one per line, sorted with `LC_ALL=C`, without duplicates, each line ending in LF. `closure_sha256` covers those exact bytes, which are also the release's `<id>.manifest`. Store paths are addressed by the hash of their inputs, so a guest proves it booted the recorded closure by comparing `readlink /run/current-system` with `system_path`.

`kernel_release` is the kernel's `uname -r`, such as `6.18.65`. `/etc/tama-zfs-qualified-kernel` contains the same value followed by LF.

Both records live on the root partition outside the Nix store. NixOS writes `/etc/hostid` at activation: every exOS root uses host ID `00000000`, which ZFS treats as no host ID, so pools move between Alpine and exOS roots without a forced import.

### Guest unit contract v1

NixOS keeps unit files in the store, so the image carries the units and Macus's seed carries the scripts they run.

| Unit | Runs | Starts |
| --- | --- | --- |
| `tama-bootstrap.service` | `/bin/sh /usr/local/libexec/tama-bootstrap.sh` | Every boot after `cloud-final.service`, when the script exists |
| `tama-storage.service` | `tama-storage.sh`; stop runs `tama-storage.sh stop` | Every boot when `/var/lib/tama-guest/enabled` exists, before Incus |
| `tama-bridge.service` | `tama-incus-guard.sh ensure`, then `python3 tama-bridge.py` | When the marker exists, after storage and Incus |
| `incus.socket`, `incus.service` | The NixOS Incus module | After verified storage. Macus's guard owns bounded daemon restarts |
| `incus-startup.service` | The NixOS Incus instance startup and shutdown hook | Required by the guarded bridge. On power-off, it shuts down workloads before the daemon and socket stop and storage is released |
| `tama-exos.target` | Holds the units below, so that the guest helper restarts them together | Every boot |
| `tama-exos-state.service` | `/bin/sh /usr/local/libexec/tama-storage.sh exos` | After storage |
| `exos-checkpoint-key.service` | The key step of exOS | After the state step, before exOS |
| `exos.service` and `exos-<provider>.service` | exOS and each enabled provider | After the state step |
| `exos-incus-listener.service` | Gives Incus a network address for exOS, if it has none | After the state step and the bridge |
| `exos-incus-access.service` | Makes the certificate of exOS for Incus and limits it | After the state step, the bridge and the listener |
| `exos-incus-follow.path` and `.service` | Restart the Incus provider when its certificate changes | With the certificate |
| `exos-router.service` | The router of exOS, for the domain `macus.internal` | After storage. Without exOS it answers `exos_unavailable` |

The bootstrap writes `/var/lib/tama-guest/enabled` after it verifies the image, then starts `tama-storage.service`. Units send output to the journal and to `hvc0`, which Macus reads as `serial.log`. Macus's user-data for an exOS image therefore needs no `runcmd`.

### exOS state on the data disk

The units of exOS start only if the marker and the seed `/var/lib/exos-seed/seed.json` exist, which the guest helper writes when the Mac delivers it. Then it restarts `tama-exos.target`.

exOS, its key step and each provider require the state step, and each asserts that its own directory is a mount point. So no service starts on the root disk, also if the step was wrong. All of them stop before `tama-storage.service` exports the pool, within 20 seconds, because Macus gives the guest 60. Incus, the storage and the bridge do not depend on any of these units.

`/etc/macus-exos-state` tells the state step what to mount. It has one line for each directory: the name, the user ID and the state version.

```text
exos 449 1
exos-incus 450 1
keys 0 1
```

| Name | Directory | Owner |
| --- | --- | --- |
| `exos` | `/var/lib/exos` | 449 |
| `keys` | `/var/lib/tama-exos` | root |
| `exos-incus` | `/var/lib/exos-incus` | 450 |

- **Numbers** are in `nix/exos-numbers.nix`, for the user and the group. Files on the data disk carry only numbers, so a line there is never changed or removed, and a number never gets another name.
- **State versions** come from the packages of exOS. The state step refuses state with a higher version than the image has. The line `keys` counts two formats, that of the signing key and that of the [certificate for Incus](#access-of-exos-to-incus): its version is their sum minus 1.
- **The signing key** is `/var/lib/tama-exos/checkpoint.der`. The appliance makes it at its first start. No image has one. The public key is at `/run/tama-exos/checkpoint.pub`, a link to the file that the key step writes.

To add a provider, enable it in the image, give it a number and state its version in its package. Without one of them the image does not evaluate. The list and the rules for its unit follow by themselves.

### Access of exOS to Incus

exOS uses Incus with a client certificate that is limited to the projects that the owner opened. `exos-incus-access.service` makes it and is the only program of exOS with administrator's access to Incus. The provider `exos-incus` has the target `local`.

| Path or address | Who uses it |
| --- | --- |
| `/var/lib/tama-exos/incus-access` | The access program only, as root with mode `0700`. It holds the key, the certificate and what Incus should have. **No image contains one** |
| `/run/exos-incus-access/control.sock` | The guest helper hands over the list of projects that the Mac signed, and reads the state |
| `[::1]:18443` | The address of Incus for this certificate. Nothing outside the appliance reaches it, and no instance on the bridge does |

- **Before the first list** the program waits and makes no certificate, and the provider does not run. Incus, the bridge and exOS run.
- **After each later start** the appliance has the same certificate. It covers no project, so the provider can read nothing, until the Mac sends a list for this start.
- **Another address of Incus stays.** The access program then reports `listener_conflict`, and exOS cannot use Incus.
- **These units never start Incus.** The listener and the access program run only while the bridge runs, which needs the guard of Macus.

### Baseline of the exOS policy

Each image sets `services.exos.policy` to the mode `baseline`, the issuer `macus` and the directory `/var/lib/exos-policy`. The baseline is the most that agents can ever get from exOS. Macus writes it, and the guest helper stores it. **No image contains one.**

| Path | Owner and mode | Made by |
| --- | --- | --- |
| `/var/lib/exos-policy` | `root:exos`, `0750` | The image, at each start and before the helper. It is on the root disk, so a new root has an empty one |
| `/var/lib/exos-policy/baseline.json` | `root:exos`, `0640` | The guest helper, in one step: a temporary file beside it, then a rename |
| `/run/exos/policy.json` | `exos`, `0600` | exOS. It says what became of the file |

- **exOS only reads the file.** It takes a new one within five seconds, without a restart.
- **The directory tells the helper that the image takes a baseline.** Without it the helper answers `unsupported` and writes nothing.
- **Without a baseline** Incus, the bridge and exOS run. exOS refuses every governed operation, as it did before images had this directory.
- **A baseline that is gone or refused** changes nothing: exOS keeps the last one that it accepted, in its state on the data disk.

### Release assets

The asset names and archive rules are the same as format 1. The build report holds these fields.

| Fields | Meaning |
| --- | --- |
| `appliance_id`, `channel`, `base`, `nixos_release` | Image identity |
| `system_path`, `closure_sha256`, `manifest_sha256` | System closure. The two digests are equal |
| `kernel_release`, `zfs_version`, `incus_version` | Kernel, ZFS and Incus versions |
| `exos_state_versions` | The state version of each name in `/etc/macus-exos-state`, such as `{"exos": 1, "exos-incus": 1, "keys": 1}` |
| `flake_lock_sha256`, `inputs` | Digest of `flake.lock` and the locked exOS and nixpkgs revisions |
| `raw_bytes`, `raw_sha256`, `archive_bytes`, `archive_sha512` | Exact sizes and digests of the output image |
| `repository`, `commit`, `workflow_run_url` | Source repository, build commit, and GitHub Actions run |
