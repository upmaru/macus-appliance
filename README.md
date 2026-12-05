# macus-appliance

Prebuilt appliance images for [Macus](https://github.com/upmaru/macus).

Fresh Macus appliances used to install their kernel, ZFS and Incus packages from Alpine's repositories on first boot. Alpine keeps only the newest revision of each package on a stable branch, so every kernel update broke fresh starts until Macus requalified. This repository instead builds a locked image ahead of time, so a qualified kernel/ZFS pair stays available after Alpine moves on.

## How images reach users

1. **Lock:** a human refreshes and reviews a channel's package lock.
2. **Build:** a manually dispatched workflow verifies the upstream Alpine cloud image, installs the locked packages into it without booting it, runs static checks and attaches the image to a **draft** release.
3. **Qualify:** Macus boots the draft image on real hardware through its opt-in acceptance tooling and records boot, storage, ZFS and relay evidence.
4. **Publish:** a human publishes the release after that evidence exists.
5. **Adopt:** a Macus change pins the published image by digest in its catalog and ships in a Macus release.

Published images are never deleted or replaced. A changed image always gets a new appliance ID.

## Docker engine image

The same workflows also build the Docker engine image that Macus runs as its nested build engine and image store: Debian 13 arm64 with Docker Engine, containerd, Buildx, skopeo, umoci and the opsmaru-containers exec bridge helper, packaged as a unified Incus image whose SHA-256 is its Incus fingerprint. See the [engine image contract](docs/engine-image.md).

## exOS images

Macus is moving its guest from Alpine to [exOS](https://github.com/upmaru/exos), the NixOS-based operating environment. `flake.nix` builds an exOS appliance per channel: `lts` (Linux 6.18, ZFS 2.4.4, Incus 7.0 LTS) and `stable` (Linux 7.3, ZFS 2.4.5, Incus 7.7). See [image record format 2](docs/image-contract.md#format-2-exos-images) and the [OpenSpec change](openspec/changes/add-exos-appliance-image). The Alpine images below stay until Macus adopts an exOS image.

## Kernel channels

| Channel | Kernel and ZFS module | Alpine repository |
|---|---|---|
| `lts` (default in Macus) | `linux-lts` / `zfs-lts` | v3.24 `main` |
| `stable` (opt-in) | `linux-stable` / `zfs-stable` | v3.24 `community` |

Both channels share the same ZFS userland, Incus and QEMU packages from the same branch. Alpine edge is not used.

## Status

See the [image contract](docs/image-contract.md) for what Macus verifies and the [release process](docs/release.md) for lock refresh, builds and hardware qualification. Track implementation in [OpenSpec](openspec/changes/add-appliance-image-build).

## Development

```sh
mise trust
mise install
mise run spec:validate
mise run lint
APPLIANCE_APK_FIXTURES=1 mise exec -- python -m unittest discover -s tests -v
```

See [AGENTS.md](AGENTS.md) for project rules.

## License

MIT
