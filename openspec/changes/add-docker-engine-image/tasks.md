# Tasks

## 1. Configuration and lock

- [x] 1.1 Add `engine.toml` (schema 1) and its loader with the Debian 13, Docker 29.10.0 and helper pins from design.md Context, and `check_engine_id`; verify fixtures for each invalid case in the spec.
- [x] 1.2 Add the Debian lock format, the installed-set reader over the image's dpkg database, and the lock refresh (`python -m scripts.engine_lock`); verify canonical form, epochs and tildes, and refusal of a lock without a top-level package or for another Docker version.
- [x] 1.3 Add the dispatch-only, read-only `engine-lock.yml` that uploads a proposed lock; verify with actionlint.
- [ ] 1.4 With user authorization, dispatch `engine-lock.yml` (or run the refresh on another Linux arm64 host), review the proposed lock and commit it as `locks/engine.lock`.
  - Proposed on 2026-12-05 by `scripts.engine_lock` on a local OrbStack Ubuntu 24.04 arm64 machine (`engine-lock.yml` cannot be dispatched before this change is on `develop`): 153 packages, SHA-256 `907db5092220e07548e8451be0c740152d9b049d8c8e64435a7385a273b8b5c1`, Docker 29.10.0, containerd.io 2.4.2-4, Buildx 0.39.1, skopeo 1.18.0+ds1-1+b5, umoci 0.4.7+ds-4+b10, systemd 257.13-1~deb13u1. Committed to the PR for human review.

## 2. Build

- [x] 2.1 Add pinned-key download and verification into per-repository keyrings; verify with generated keys that the pinned keys pass and a wrong or extra key fails.
- [x] 2.2 Add the helper build from the pinned commit and its digest check; verify a wrong commit, a dirty tree and a wrong digest are refused. The recipe reproduced `b689ab97…` with Go 1.25.14 on 2026-12-05.
- [x] 2.3 Add the mmdebstrap bootstrap of exactly the lock, the engine configuration, the engine record, cleaning and static checks; verify against a fixture root that configure and clean pass the checks and hygiene, and that package drift or a disabled unit fails.
- [x] 2.4 Package the unified Incus image and release assets; verify the archive layout, mtimes, fingerprint, `SHA256SUMS`, lock and report.
- [x] 2.5 Add `.github/workflows/engine-image.yml`; verify with actionlint.

## 3. Documentation

- [x] 3.1 Write `docs/engine-image.md` (record, assets, report fields, IDs) and update `AGENTS.md` and `README.md` for two image kinds and the scoped package-source rule.

## 4. Verification and first image

- [x] 4.1 Run the unit tests, lint, actionlint and `mise exec -- openspec validate --all --strict --no-interactive`.
- [ ] 4.2 With user authorization, after this change is on `develop`, dispatch `engine-image.yml` with `dry_run` for the committed lock and record the run, fingerprint and archive size. CI success is not boot evidence.
- [ ] 4.3 With user authorization, dispatch `docker-engine-29.10.0-1` without `dry_run` and hand the draft release to Macus (its tasks 2.1 and 2.2). Do not publish the release.

## 5. Engine DHCP correction

- [x] 5.1 Lock `udev` and its new dependency and add static checks for `udevadm` and the `eth0` DHCP configuration. Verify refusal of both missing prerequisites with fixture tests.
- [ ] 5.2 Dry-run the corrected build with ID `docker-engine-29.10.0-2`; record the exact installed lock and archive fingerprint.
- [ ] 5.3 With user authorization, qualify the rebuilt engine in a disposable Incus project and confirm it gets a DHCP lease and starts dockerd without changes to the instance's network configuration.
