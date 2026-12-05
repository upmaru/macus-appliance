# Design

## Context

Macus change `add-docker-engine` (upmaru/macus) runs one Docker engine per state as Incus system container `engine` in project `macus-docker`, created by `Opsmaru.Containers.Nested.ensure/3` from an image pinned by Incus fingerprint. The engine needs `security.nesting`, which `Nested.Spec` sets. opsmaru-containers' native OCI engine (upmaru/opsmaru-containers#11) runs `docker run` containers directly on Incus, and keeps the nested engine for images and builds. Its image handoff runs `skopeo copy docker-daemon:` and `umoci unpack` inside the engine, so the engine image must carry both.

Evidence from Macus's spikes (2026-11-27 to 2026-12-04) used `images:debian/13` arm64 with Docker Engine 29.10.0 (API 1.57), containerd 2.4.2, skopeo, umoci and the packaged bridge helper (SHA-256 `b689ab97…`). The helper reproduces from opsmaru-containers `v0.3.0` (`5dc4509`) with Go 1.25.14 and the library's recipe: rebuilt on 2026-12-05 it gave the same digest.

The appliance pipeline's constraints carry over: no boot in CI, draft releases only, a human publishes after Macus records hardware acceptance, and the digest in Macus's shipped catalog is the only runtime trust root.

## Goals / Non-Goals

**Goals:**
- An engine image whose every package is fixed by a reviewed lock, with a helper whose digest is checked, pinned by Macus through one Incus fingerprint.
- Reuse this repository's dispatch, attestation and draft-release rules.

**Non-Goals:**
- Booting or qualifying the engine. Macus hardware acceptance does that (its task 5.3).
- Docker Compose, rootless extras, SSH, or any service other than dockerd, containerd and systemd's network and resolver.
- The native OCI init shim. The host pushes it into native containers; it is not part of the engine.
- Bit-for-bit reproducibility. `SOURCE_DATE_EPOCH` and sorted, clamped tar entries keep builds close, but the attested digest is the trust root.
- An x86-64 engine. Macus is Apple Silicon only.

## Decisions

### 1. Bootstrap with mmdebstrap, not by editing a downloaded image

`mmdebstrap --variant=minbase --mode=root` on the `ubuntu-24.04-arm` runner installs exactly the lock into an empty directory. Each repository line carries its own `signed-by` keyring, built from a key downloaded from its pinned URL and kept only if it is exactly one primary key with the pinned fingerprint (Debian 13 archive `04B54C3C…75B188BD`, Debian 13 security `5E04A1E3…4CCE68C6`, Docker `9DC85822…0EBFCD88`). Recommends are off.

- *Rejected: starting from `images:debian/13`.* Those images rotate daily and are not retained, so there is nothing stable to pin or verify against.
- *Rejected: snapshot.debian.org.* It would make locks rebuildable after Debian supersedes a version, but it is slow and rate limited. The lock-drift failure below, followed by a human refresh and a new engine ID, matches the appliance process.

### 2. One lock, refreshed by a human

`locks/engine.lock` holds every installed package as sorted `name=version` lines (`dpkg-query` over the image's own database, `ii` only). The build installs exactly the lock and fails if the installed set differs. `engine.toml` lists only top-level packages and the four Docker pins used when a lock is refreshed; the lock must contain every top-level package and Docker at `docker.version`.

Refreshing needs Linux arm64 and the Debian mirrors. `engine-lock.yml` is dispatch-only, has `contents: read`, and uploads the proposed lock as an artifact with its diff in the log. A human reviews and commits it. Nothing in CI writes a lock.

### 3. The helper is built outside the image and checked twice

The build job checks out `upmaru/opsmaru-containers` at `helper.commit` (git verifies the commit hash), refuses a dirty tree, and builds `priv/exec_bridge` with `GOTOOLCHAIN=go1.25.14` (the Go command verifies the toolchain through the checksum database), `CGO_ENABLED=0`, `-trimpath -buildvcs=false -ldflags='-s -w -buildid='`. The result must equal `helper.sha256`. The privileged image step checks the digest again before installing it root-owned, mode 0755, at `helper.install_path`.

### 4. Image contents and first boot

- `systemd-networkd` uses udev to initialize the Incus `eth0` link, then obtains a DHCP lease. `systemd-resolved` serves the stub linked from `/etc/resolv.conf`. Incus templates write `/etc/hostname` and `/etc/hosts` on create and copy. In `docker-engine-29.10.0-1`, the absent udev package left `eth0` pending and dockerd waiting for network-online. On an isolated Incus 7.0.2 system container, adding the signed Debian `udev` and `libkmod2` packages made the next boot acquire a lease and start dockerd without a static address. The build checks for `udevadm` and the DHCP configuration before packaging.
- `docker.service`, `docker.socket` and `containerd.service` enabled offline. No `daemon.json`: Macus passes nothing to dockerd, and the bridge dials `/run/docker.sock`.
- `/etc/machine-id` is empty, so systemd generates one on first boot. No apt lists or caches, no log files (directories such as `/var/log/journal` stay), no `/var/lib/docker` state, no SSH, no host paths. `/etc/apt/sources.list.d/macus-engine.list` and `/etc/apt/keyrings` keep the same pinned sources for an operator who wants to inspect the engine. Macus never runs apt in it.

### 5. Engine record, format 1

`/etc/macus-engine-image` holds ASCII LF-terminated lines in this order: `format=1`, `engine_id`, `debian_suite`, `docker_version`, `helper_sha256`, `lock_sha256`. `lock_sha256` is the SHA-256 of the lock bytes, which equal the installed set. Macus may read the record through the Incus files API to report what is running. A change to keys or order needs a new format and a coordinated Macus change.

### 6. Artifact: a unified Incus image

`<id>.incus.tar.xz` holds `metadata.yaml` (architecture `aarch64`, `creation_date` = `SOURCE_DATE_EPOCH`, properties `os`, `release`, `variant: docker-engine`, `serial` = engine ID, `description`), `templates/` and `rootfs/`. GNU tar writes POSIX format with numeric owners, `security.capability` xattrs, sorted names, mtimes clamped to the source commit time, and no atime or ctime headers. The archive must stay under 2 GiB. Its SHA-256 is the Incus fingerprint Macus pins: Incus computes a unified image's fingerprint as the SHA-256 of the file.

Release assets: the archive, `SHA256SUMS`, `<id>.lock` and `<id>.build.json` (engine ID, fingerprint, archive name and size, Debian version and suite, Docker version, the Docker, skopeo and umoci package versions, helper repository, commit, Go version, digest and install path, configuration and lock digests, repository, commit, workflow run URL and `SOURCE_DATE_EPOCH`). The release job re-checks the fingerprint, lock digest, ID and commit before attesting the archive.

### 7. IDs and releases

Engine IDs are `docker-engine-<Docker version>-<n>`, matching `docker.version`, and are never reused. Builds create draft releases tagged with the ID. A changed lock, helper or configuration gets a new ID. Publication follows Macus hardware acceptance, as for appliances.

## Risks / Trade-offs

- **Debian supersedes a locked version** (security updates, point releases). The build then fails on drift. A human refreshes the lock and dispatches a new ID. Already published engine images keep working.
- **Docker's repository drops 29.10.0.** It has kept every version so far. If it stops, the pin moves with a new ID and Macus re-runs acceptance.
- **Unbooted image.** CI proves the contents, not that dockerd starts under Incus nesting. Macus's acceptance boots it before publication.

## Open Questions

- Delivery into the guest: Macus can download the release asset, check the pinned SHA-256 and import it through `POST /1.0/images`, which recomputes the same fingerprint. That is a Macus decision (its task 3.4), and the asset layout here supports it.
