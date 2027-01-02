# Tasks

P1 to P3 are the names in upmaru/macus. The checks in CI are no evidence for boot, ZFS or hardware of an image.

## 1. Inputs

- [ ] 1.1 Move exOS and Macus in `flake.lock` to their present `develop`. Verification: CI evaluates and builds with `--no-update-lock-file`, so a wrong hash fails.

## 2. Programs and listener (P1, P2)

- [ ] 2.1 Turn on the access program and the provider, with the state on the data disk, the number 450 and the version of `keys`. Requires 1.1. Verification: task 3.1, and evaluation tests for another directory and for a higher version.
- [ ] 2.2 Set the address of Incus in a unit of its own, and let it and the access program run only with the bridge. Verification: tasks 3.1 and 4.1.
- [ ] 2.3 Raise both channels to release 6. Verification: the CI evaluation shows the IDs `exos-26.05-lts-6` and `exos-26.05-stable-6`.
- [ ] 2.4 Describe the units, the state and the address in `docs/image-contract.md`. Verification: review.

## 3. Check without starting (P1)

- [ ] 3.1 Check the parts and their settings in `scripts/exos_state.py`. Verification: unit tests with a good fixture and one for each missing or different part, and the passing CI step on the evaluated images.

## 4. VM test (P3)

- [ ] 4.1 Extend the VM test with what [decision 7](design.md#7-the-vm-test) lists. Verification: the test passes in CI.
- [ ] 4.2 Break each new guard once. Verification: a list of the breaks with the check that failed.
- [ ] 4.3 Let a real container publish port 8443, and copy an instance between two Incus servers while the address is set. Verification: the test itself. Task 3.2 of `add-exos-incus-certificate` in upmaru/macus asks for both.

## 5. Later, not in CI

- [ ] 5.1 Build both channels with user authorization and hand the drafts to the hardware test of Macus. Verification: a link to its evidence.
