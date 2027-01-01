# Appliance release process

## Refresh the locks

Use a Linux arm64 host with root access, Python 3.12, GnuPG, curl, and the Linux disk tools used by the build workflow. Start on a feature branch from `develop`.

```sh
sudo unshare --mount --propagation private -- python3 -m scripts.refresh_locks \
  --incus-version 7.0.1-r2
git diff -- locks/
```

The refresh verifies the upstream archive, reads the base package set, and resolves both channels against the same signed v3.24 `main` and `community` APKINDEX snapshots. Pass `--channel lts` or `--channel stable` to refresh one channel. Refresh both channels together to change the exact Incus pins. Review the full diff before building, and record the refresh date and both printed APKINDEX SHA-256 digests in the lock commit. Refresh is manual, and CI runs only fixture tests and validation.

If Alpine removes a locked version, the next build fails. A human can review a fresh lock and build a new appliance ID.

## Build on GitHub Actions

Run **Appliance image** manually with a channel from `appliance.toml`, a full reviewed source commit SHA, and an unused ID. Use `alpine-<upstream version>-<channel>-<positive integer>`, such as `alpine-3.24.2-lts-1` or `alpine-3.24.2-stable-1`. Increase the suffix separately for each channel. GitHub requires the workflow to exist on the default branch before it accepts a dispatch.

Keep **dry run** enabled to build and check the image, attest the archive, and retain the assets in the workflow run. Disable it only with explicit authorization to create a draft release. Preflight checks releases and tags for the ID before allocating the build runner. The release job verifies the assets, attests the archive, and rechecks the ID. For an authorized release run, it reserves the tag at the source commit and attaches the assets to a draft. If draft creation or upload fails after the tag has been reserved, use a new ID.

The Linux arm64 runner mounts and modifies a verified raw disk without booting it. Static checks cover the exact installed package set, Limine selection, the kernel, initramfs and ZFS module, the image records, and hygiene. See [the image contract](image-contract.md) for the assets and digest rules.

## Build an exOS image

The exOS images come from `flake.nix`. `flake.lock` pins exOS and, through it, nixpkgs; a human reviews every lock change. Two channels share that pin:

| Channel | Kernel | ZFS | Incus |
| --- | --- | --- | --- |
| `lts` | `linuxPackages` (6.18 LTS) | `zfs_2_4` | `incus-lts` |
| `stable` | `linuxPackages_latest` (7.3) | 2.4.5 from `nix/zfs.nix` | `incus` |

Before building a changed image, bump the channel's `release` in `nix/channels.nix`. Run **exOS appliance image** manually with the channel, a full reviewed source commit SHA and the ID the flake builds, such as `exos-26.05-lts-1`. Check the ID locally with `nix eval --json .#appliances`. Dry runs and draft releases work as for Alpine images.

The workflow builds the disk with systemd-repart on `ubuntu-24.04-arm`, reads the records out of the root partition with `debugfs`, checks them against the manifest, dumps the root file system for the hygiene checks, the [exOS state](image-contract.md#exos-state-on-the-data-disk) checks and a search for a [policy of exOS](image-contract.md#baseline-of-the-exos-policy), and packages the same assets. It does not boot the image.

CI checks the exOS units, the state list and the policy settings of both channels without building an image, and starts them in an x86-64 VM with ZFS. That test alone uses the guest scripts of the Macus commit in `flake.lock`, so move the commit when those scripts change. The test shows only that the units and the scripts fit together. It uses no image, so it is no boot, ZFS or hardware evidence for one. Macus records that evidence in its hardware acceptance.

Delete `nix/zfs.nix` and use `zfs_2_4` for `stable` once nixpkgs packages ZFS 2.4.5 or later.

## Qualify and publish

Record the draft's run URL, archive and raw digests, and installed manifest for the Macus handoff. Use authenticated `gh release download <id> --repo upmaru/macus-appliance` to acquire the private draft assets. Macus tests the exact draft image through its opt-in hardware acceptance on isolated state and records boot, storage, ZFS and relay evidence.

A human may publish the draft once Macus has recorded qualifying evidence for the matching digests. Link that evidence in the release notes. If qualification fails, leave the release in draft and use a new ID for another attempt. A human may delete a failed draft while it is still a draft. Keep its tag so the ID remains reserved.

Keep published assets available and unchanged. A Macus release can pin them for as long as that version is in use.
