# Spec Delta

## ADDED Requirements

### Requirement: Engine configuration and lock

The Docker engine image SHALL be defined by one reviewed `engine.toml` in a versioned schema and one lock, `locks/engine.lock`, of sorted LF-terminated `name=version` lines covering every installed package. The configuration SHALL pin Debian 13 (`trixie`) arm64, the official Debian `main` repositories for `trixie`, `trixie-updates` and `trixie-security`, Docker's Debian `trixie stable` repository, the HTTPS URL and fingerprint of each repository's signing key, the Docker version, the helper's source commit, Go version, SHA-256 and install path, and the top-level packages, which SHALL include Docker Engine, its CLI, containerd, the Buildx plugin, skopeo, umoci, systemd and udev. The lock SHALL contain every top-level package and Docker at the configured version. A lock SHALL change only through a human-reviewed refresh. CI MAY propose a lock as a workflow artifact but MUST NOT commit one.

#### Scenario: Invalid configuration

- **WHEN** `engine.toml` has a missing or unknown key, another Debian release or architecture, an unofficial repository, a malformed fingerprint, a non-HTTPS key URL, a Docker pin for another version, a helper from another repository or with a short commit, or omits skopeo, umoci or udev
- **THEN** the build fails before downloading anything

#### Scenario: Lock for another Docker version

- **WHEN** the lock's `docker-ce` version is not the configured Docker version
- **THEN** the build fails before bootstrapping

### Requirement: Engine build

The build SHALL run on Linux arm64 without booting the image. It SHALL keep each signing key only if the downloaded file holds exactly one primary key with the pinned fingerprint, bind each repository to its own key, and install exactly the lock. It SHALL install the exec bridge helper only if its SHA-256 equals the configured digest, root-owned with mode 0755 at the configured path, after building it from the pinned commit with the library's recipe. It SHALL enable dockerd, its socket, containerd, `systemd-networkd` with DHCP on `eth0` and `systemd-resolved`. It SHALL include the udev executable and check the exact DHCP network configuration before packaging. It SHALL fail without producing artifacts when a key, the helper or the installed set does not match, a service is not enabled, or a required executable is missing. The image MUST NOT contain a machine ID (an empty `/etc/machine-id` is required), SSH host keys, apt lists or caches, log files, Docker or containerd state, credentials or build host paths.

#### Scenario: Locked build

- **WHEN** a build runs while the repositories still serve every locked version
- **THEN** the image holds exactly the lock and the pinned helper, the services are enabled, and every static check passes

#### Scenario: Repository drift

- **WHEN** a locked version is unavailable or the installed set differs from the lock
- **THEN** the build fails and produces no image or release

#### Scenario: Missing DHCP prerequisites

- **WHEN** the image lacks `udevadm` or the expected DHCP configuration for `eth0`
- **THEN** the static build fails before packaging the image

#### Scenario: Wrong helper or key

- **WHEN** the helper digest or a signing key fingerprint differs from `engine.toml`
- **THEN** the build fails before installing anything from it

### Requirement: Engine record

Each engine image SHALL contain `/etc/macus-engine-image` in format 1: ASCII LF-terminated lines, in order, `format`, `engine_id`, `debian_suite`, `docker_version`, `helper_sha256` and `lock_sha256`, with no other keys. `lock_sha256` SHALL be the SHA-256 of the lock bytes. A change to the keys, their order or the location SHALL use a new format number coordinated with Macus.

#### Scenario: Record matches the release

- **WHEN** Macus reads the record from a running engine
- **THEN** its engine ID, Docker version, helper digest and lock digest equal the release's build report

### Requirement: Engine artifact and release

The build SHALL package a unified Incus image, `<id>.incus.tar.xz`, under 2 GiB, holding `metadata.yaml` with architecture `aarch64`, `templates/` for `/etc/hostname` and `/etc/hosts`, and `rootfs/`, with numeric owners and file capabilities preserved. Its SHA-256 SHALL be reported as the Incus fingerprint. The release SHALL attach the archive, `SHA256SUMS`, the lock as `<id>.lock` and a build report recording the fingerprint, archive size, Debian and Docker versions, the Docker, skopeo and umoci package versions, the helper's source and digest, the configuration and lock digests, the source repository and commit and the workflow run. Engine IDs SHALL be `docker-engine-<Docker version>-<n>` and SHALL never be reused. The workflow SHALL run only on `workflow_dispatch`, SHALL refuse an ID that has a release or tag, SHALL attest the archive's build provenance and SHALL create only a draft release.

#### Scenario: Dry run

- **WHEN** the workflow runs with `dry_run` set
- **THEN** it builds, checks and attests the archive and creates no tag or release

#### Scenario: Reused ID

- **WHEN** a build is dispatched with an engine ID that already has a release or tag
- **THEN** it fails before building

#### Scenario: Fingerprint

- **WHEN** Incus imports the released archive
- **THEN** the image's fingerprint equals the build report's `incus_fingerprint`
