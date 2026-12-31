# Tasks

B1 is the name in upmaru/macus. The checks in CI are no evidence for boot, ZFS or hardware of an image.

## 1. Inputs

- [ ] 1.1 Move exOS in `flake.lock` to `c8fb5e7` or later, and Macus to a commit with [upmaru/macus#210](https://github.com/upmaru/macus/pull/210). Verification: CI evaluates and builds with `--no-update-lock-file`, so a wrong hash fails. **Until then the jobs of CI that use Nix fail.**

## 2. Settings and checks

- [ ] 2.1 Set the mode, the issuer and the directory, and raise both channels to release 5. Requires 1.1. Verification: the CI evaluation shows the IDs `exos-26.05-lts-5` and `exos-26.05-stable-5`, and task 2.2 passes on the evaluated images.
- [x] 2.2 Check the settings and the directory in `scripts/exos_state.py`, and search the finished disk for a policy document. Verification: unit tests with a good fixture, one for each missing or different part, and one for a policy under another name.
- [x] 2.3 Describe the directory in `docs/image-contract.md`. Verification: review.

## 3. VM test

- [ ] 3.1 Start exOS without a baseline, with one while it runs, after a restart and on another root. Requires 1.1. Verification: the test passes in CI, and fails once for each of the three settings when it is taken away.

## 4. Later, not in CI

- [ ] 4.1 Build both channels with user authorization and hand the drafts to the hardware test of Macus. Verification: a link to its evidence.
