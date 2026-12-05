# Proposal

## Why

Macus appliances run on Alpine Linux with OpenRC, built by installing an APK lock into the signed Alpine cloud image. Macus is moving its guest to [exOS](https://github.com/upmaru/exos), the NixOS-based operating environment, so that the appliance, exOS and its management runtime share one declarative base. NixOS already packages every component the appliance needs: Linux 6.18 LTS and 7.3, ZFS, Incus LTS and feature releases, QEMU with AAVMF, skopeo, umoci, virtiofsd and lxcfs. A Nix build also pins the full closure through `flake.lock`, which replaces the hand-reviewed APK locks.

Users choose between two images per release:

- `lts` follows NixOS's long-term kernel (6.18) and Incus LTS (7.0).
- `stable` follows the newest stable kernel (7.3) and Incus feature release (7.7) that ZFS supports.

nixpkgs 26.05 packages ZFS 2.4.4, which stops at Linux 7.2, and nixpkgs no longer ships 7.0 to 7.2. OpenZFS 2.4.5 (released 2026-12-03) supports 7.3, so the `stable` image overrides ZFS to 2.4.5 until nixpkgs packages it.

## What Changes

- **Nix flake:** `flake.nix` takes `exos` as an input and follows its nixpkgs pin. `nix/appliance.nix` adds Incus, ZFS, cloud-init and the Macus unit skeleton to exOS's Virtualization.framework guest profile. `nix/channels.nix` defines `lts` and `stable` and the committed release number that forms each appliance ID. `nix/zfs.nix` builds OpenZFS 2.4.5 from the signed release tarball for `stable`.
- **Boot contract:** the image boots a unified kernel image through systemd-boot, logs to `hvc0`, names its NIC `eth0`, configures it by DHCPv4 and has no login. Incus, the storage helper and the vsock bridge start only after the Macus bootstrap has verified the image and written `/var/lib/tama-guest/enabled`, so Incus can never start on the root disk before persistent storage is mounted. The Incus socket starts after storage and stops before storage on shutdown.
- **Guest unit contract v1:** the image carries systemd units `tama-bootstrap`, `tama-storage` and `tama-bridge` that run `/usr/local/libexec/tama-*` from the Macus seed when present. The helpers themselves stay in Macus.
- **ZFS host identity:** every exOS root uses host ID `00000000`, which ZFS treats as no host ID, so pools move between Alpine and exOS roots without a forced import.
- **Image record format 2:** `/etc/macus-appliance-image` names the appliance, channel, base, NixOS release, system store path, closure digest and kernel release. The release manifest is the sorted system closure.
- **Workflow:** `exos-image.yml` builds a channel with Nix on `ubuntu-24.04-arm`, reads the records and root file system out of the disk without booting it, runs the existing hygiene checks and attaches the same asset set to a **draft** release. CI evaluates both channels on every push.

The Alpine pipeline stays until Macus has adopted and published an exOS image.

## Capabilities

### Modified Capabilities

- `appliance-image`: adds the exOS base, its two channels, image record format 2, the guest unit contract and the Nix build workflow.

## Impact

- New: `flake.nix`, `flake.lock`, `nix/`, `scripts/exos_image.py`, `tests/test_exos_image.py`, `.github/workflows/exos-image.yml`, a CI evaluation job and documentation.
- Requires exOS's `vz-guest` profile (upmaru/exos, same branch name). `flake.lock` pins it to an unmerged exOS commit until that change merges.
- Macus needs a coordinated change (upmaru/macus) before it can boot these images: catalog and draft-qualification support for format 2 and `exos-` IDs, a systemd flavor of the guest helpers, a user-data without `runcmd` for exOS images, and a verifier that accepts host ID 0.
- No effect on existing Alpine images or the Alpine workflow.
