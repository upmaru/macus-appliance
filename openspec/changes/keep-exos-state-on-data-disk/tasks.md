# Tasks

A1 to A3 are the names in upmaru/macus. The checks in CI are no evidence for boot, ZFS or hardware of an image.

## 1. Inputs

- [x] 1.1 Move exOS in `flake.lock` to a commit with the key step, fixed user IDs and state versions, and add the pinned Macus commit for the test. Verification: CI evaluates and builds with `--no-update-lock-file`, so a wrong hash fails.

## 2. Units (A1)

- [x] 2.1 Add the state step, the target, the conditions, the order and the mount assertions, and turn on the seed file, the key step and the router. Verification: tasks 3.1 and 4.1.
- [x] 2.2 Write `/etc/macus-exos-state` from the enabled state, with fixed numbers. Verification: evaluation tests for a provider with a number and a version, without a number, without a version, and with a number that another name has.
- [x] 2.3 Describe the units, the list, the numbers and the report field in `docs/image-contract.md`, and raise both channels to release 4. Verification: the CI evaluation shows the IDs `exos-26.05-lts-4` and `exos-26.05-stable-4`.

## 3. Check without starting (A2)

- [x] 3.1 Add `scripts/exos_state.py` and run it in CI on both channels. Verification: unit tests with a good fixture and one fixture for each missing part, and the passing CI step on the evaluated image.
- [x] 3.2 Check the finished disk in the image build and add `exos_state_versions` to the report. Verification: unit tests for a list that differs or is missing in the disk, a signing key under any name, a state directory, and the versions in the report.

## 4. VM test (A3)

- [x] 4.1 Start the units with a second disk, real ZFS and the pinned guest scripts. Verification: the test itself covers a pool without room, first start, restart, a stop with export, a second root with other users, a full pool, a root with lower versions, a missing dataset, a missing `tama-data/exos`, and a state step that mounts nothing.
- [x] 4.2 For each important guard in 2.1 and 3.1, break it once and confirm that a test fails. Verification: the list of breaks and failing tests in the pull request.

## 5. Later, not in CI

- [ ] 5.1 Build both channels with user authorization and hand the drafts to the hardware test of Macus. Verification: a link to its evidence.
