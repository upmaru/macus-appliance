# Proposal

## Why

Macus serves the Docker API on its gateway (upmaru/macus change `add-docker-engine`). Containers run natively on Incus as OCI instances through opsmaru-containers' native engine, and a nested Docker engine keeps the image store, builds, pulls and pushes. That engine runs in an Incus system container created from a pinned image. Macus never installs packages into a running instance and never builds an image on the user's machine, so the image has to exist, measured and pinned, before Macus can enable Docker. Macus's catalog records an Incus fingerprint, the Docker version, the bridge helper digest, the source revision and an attestation, and until a measured image exists Docker reports `unavailable`.

This repository already builds locked images on a manually dispatched workflow, with SHA-pinned actions, build provenance attestation and draft-only releases. The engine image reuses that machinery instead of a second pipeline.

## What Changes

- **A second image kind, the Docker engine.** Debian 13 (trixie) arm64 with Docker Engine 29.10.0, containerd and the Buildx plugin from Docker's Debian repository, skopeo and umoci from Debian (the native engine converts built images with them before handing them to Incus), systemd and udev, and the opsmaru-containers exec bridge helper at `/usr/local/libexec/opsmaru/exec-socket-bridge`. It is an Incus system container image, a unified `tar.xz` whose SHA-256 is its Incus fingerprint.
- **Scoped package sources.** The Alpine-only source rule stays for appliance images. The engine image uses only Debian's official `trixie`, `trixie-updates` and `trixie-security` `main` repositories and Docker's `trixie stable` repository, each verified against a pinned signing-key fingerprint.
- **`engine.toml` and `locks/engine.lock`.** One reviewed configuration and one exact `name=version` lock that a human refreshes and reviews. A dispatch-only, read-only workflow proposes a lock as an artifact; it never commits.
- **Pinned helper.** The helper is built from a pinned opsmaru-containers commit with the library's recipe and Go toolchain, and the build refuses it unless its SHA-256 equals the digest in `engine.toml`, which equals the library's published table.
- **Engine record.** `/etc/macus-engine-image` format 1 records the engine ID, Debian suite, Docker version, helper digest and lock digest.
- **Workflow `engine-image.yml`.** Same shape as `appliance-image.yml`: `workflow_dispatch` only, validation, unused-ID preflight, an arm64 build job, attestation and a draft release tagged `docker-engine-<Docker version>-<n>`.

## Capabilities

### New Capabilities

- `engine-image`: engine configuration and lock, the bootstrap build, static checks, the engine record, the Incus image artifact and its draft release.

### Modified Capabilities

None. `appliance-image` is unchanged.

## Impact

- New: `engine.toml`, `locks/engine.lock` (after the first human-reviewed refresh), `scripts/engine_*.py`, `.github/workflows/engine-image.yml` and `engine-lock.yml`, `tests/test_engine.py`, `docs/engine-image.md`. `scripts/image_hygiene.py` takes a pattern list so both image kinds share it.
- `AGENTS.md` and `README.md` describe two image kinds and scope the package-source rule.
- Macus consumes the image through its catalog (upmaru/macus `add-docker-engine`, tasks 2.1 and 2.2), never through this repository at runtime.
