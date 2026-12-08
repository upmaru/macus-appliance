# Tasks

## 1. exOS base (upmaru/exos)

- [x] 1.1 Add `nixosModules.vz-guest` and a `vz-image` package; verify the image boots under QEMU UEFI in a NixOS test (UKI through systemd-boot, root growth, DHCPv4 on `eth0`, exOS runtime, no SSH).
- [x] 1.2 Merge the exOS change and repin `flake.lock` to the merged commit.

## 2. Appliance flake

- [x] 2.1 Add `flake.nix`, `nix/appliance.nix`, `nix/channels.nix` and `nix/zfs.nix`; verify both channels evaluate for `aarch64-linux` with the expected kernel, ZFS and Incus versions.
- [x] 2.2 Write image record format 2 and the closure manifest; verify the record shape and manifest rule against golden fixtures.
- [ ] 2.3 Build both channels on Linux arm64 and record the closure and image sizes in design.md.

- [x] 2.4 Remove the Incus socket's default sockets-target ordering while explicitly retaining its shutdown edges and storage prerequisite. Verify the evaluated units in both channels and bump the revised images to release 2.

- [x] 2.5 Activate the Incus instance shutdown unit through the guarded bridge and preserve soft daemon restarts. Assert the evaluated activation and shutdown edges for both channels and bump the affected image IDs.

## 3. Static checks and packaging

- [x] 3.1 Read the records and root file system from the GPT disk without mounting it; verify against a synthetic disk.
- [x] 3.2 Reuse the hygiene checks and asset packaging; verify the release job checks `base`, `manifest_sha256` and `closure_sha256`.

## 4. Workflow

- [x] 4.1 Add `exos-image.yml` (dispatch only, SHA-pinned actions, draft releases only) and a CI evaluation job.
- [ ] 4.2 Run a dry run for each channel with user authorization.

## 5. Macus hand-off (upmaru/macus)

- [ ] 5.1 Macus accepts format 2 records and `exos-` IDs, delivers a systemd flavor of the guest helpers and verifies host ID 0.
- [ ] 5.2 Macus hardware acceptance on Apple Silicon for both channels, including an Alpine-to-exOS runtime upgrade that adopts the existing pool.
- [x] 5.3 Verify the LTS image powers off on the first ordinary Macus stop with active native and nested Docker workloads, exports the owned ZFS pool, then reboots with the same storage and workload identities.
  - Passed on 2026-12-08 on a disposable Apple Silicon VM with the attested `exos-26.05-lts-3` image from `b490382`, Incus 7.0.2 and ZFS. The active-workload stop took 13.9 s and the final stop took 3.3 s, both on the first ordinary attempt. The stopped guest root recorded a successful ZFS export for each stop. The reboot preserved the pool, original native and nested Compose workloads, attached volumes and a PostgreSQL data marker. Teardown removed the test workloads and VM state. See the [attested dry run](https://github.com/upmaru/macus-appliance/actions/runs/48069363548).
