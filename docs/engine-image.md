# Docker engine image contract, format 1

Macus runs its nested Docker engine (image store, builds, pulls and pushes) in an Incus system container created from this image. Native `docker run` containers run on Incus directly and do not use it. Macus pins the image by its Incus fingerprint in its shipped catalog. Nothing here is trusted at runtime except through that fingerprint.

## Contents

- Debian 13 (`trixie`) arm64, minbase, with exactly the packages in `locks/engine.lock`.
- Docker Engine, CLI, containerd and the Buildx plugin from Docker's Debian repository, at the pins in `engine.toml`.
- `skopeo` and `umoci` from Debian, used by opsmaru-containers' native engine to hand built images to Incus.
- The opsmaru-containers exec bridge helper at `/usr/local/libexec/opsmaru/exec-socket-bridge`, root-owned, mode 0755. dockerd listens on `/run/docker.sock`.
- `systemd`, udev, `systemd-networkd` (DHCP on `eth0`) and `systemd-resolved`. `docker.service`, `docker.socket` and `containerd.service` are enabled.
- An empty `/etc/machine-id`. No SSH, apt lists or caches, log files or Docker state.

Macus must create the instance with `security.nesting=true`, which `Opsmaru.Containers.Nested.Spec` sets.

## Record in the image

`/etc/macus-engine-image` contains exactly these six ASCII lines in order, each ending in LF:

```text
format=1
engine_id=<id>
debian_suite=trixie
docker_version=<Docker version>
helper_sha256=<lowercase SHA-256>
lock_sha256=<lowercase SHA-256>
```

`lock_sha256` covers the exact bytes of `locks/engine.lock`, which equal the installed set as `dpkg-query` reports it, one `name=version` per line in C-locale order. Changes to the keys, their order or the location need a new format number and a coordinated Macus change.

## Release assets

Engine IDs are `docker-engine-<Docker version>-<n>`, for example `docker-engine-29.10.0-1`, and are never reused.

| File | Contents |
| --- | --- |
| `<id>.incus.tar.xz` | Unified Incus image: `metadata.yaml`, `templates/`, `rootfs/`. Under 2 GiB. Its SHA-256 is the Incus fingerprint. |
| `SHA256SUMS` | SHA-256 of the archive |
| `<id>.lock` | The lock the image was built from |
| `<id>.build.json` | Build report |

The build report fields:

| Fields | Meaning |
| --- | --- |
| `engine_id` | Release tag and engine ID |
| `incus_fingerprint`, `archive_name`, `archive_bytes` | Archive SHA-256 (the Incus fingerprint), file name and size |
| `debian_version`, `debian_suite`, `docker_version` | `13`, `trixie` and the Docker version |
| `packages` | Installed versions of `containerd.io`, `docker-buildx-plugin`, `docker-ce`, `docker-ce-cli`, `skopeo` and `umoci` |
| `helper` | `repository`, `commit`, `go_version`, `sha256` and `install_path` of the exec bridge helper. Optional `loopback_tcp: true` identifies a pinned helper that accepts `--loopback-tcp PORT`. |
| `config_sha256`, `lock_path`, `lock_sha256` | Digests of `engine.toml` and the lock |
| `repository`, `commit`, `workflow_run_url` | Source repository, commit and GitHub Actions run |
| `source_date_epoch` | Source commit time used for metadata and clamped file times |

The loopback capability describes the helper in the image. Macus qualifies the
complete forwarding path with the measured image and independently verifies
each publication before enabling a listener.

Verify provenance with `gh attestation verify <id>.incus.tar.xz --repo upmaru/macus-appliance`.

## Building

1. Refresh the lock: dispatch **Docker engine lock proposal** (`engine-lock.yml`) for a commit, or run `sudo python3 -m scripts.engine_lock` on Linux arm64 with `mmdebstrap`. Review the diff and commit `locks/engine.lock` yourself.
2. Dispatch **Docker engine image** (`engine-image.yml`) with an unused engine ID and the full commit SHA, first with `dry_run`. It creates a draft release only without `dry_run`.
3. Macus runs hardware acceptance on the draft. A human publishes it afterwards, and a Macus change pins its fingerprint.
