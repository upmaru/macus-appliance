# Tasks

P1 to P3 are the names in upmaru/macus. The checks in CI are no evidence for boot, ZFS or hardware of an image.

**The address is open.** The provider cannot use the accepted `127.0.0.2`, see [the design](design.md#open-the-address-of-incus). So the VM test of this change fails at the first use of the provider. To test everything else, a short-lived branch used `127.0.0.1` and was otherwise the same. Its [VM test passed](https://github.com/upmaru/macus-appliance/actions/runs/53287287992) with the real guest helper on x86-64 and the `lts` versions.

## 1. Inputs

- [x] 1.1 Move exOS and Macus in `flake.lock` to their present `develop`. Verification: CI evaluates and builds with `--no-update-lock-file`, so a wrong hash fails.
  - exOS is at `a3449b8` and Macus at `8455599`. nixpkgs is unchanged. CI [evaluated](https://github.com/upmaru/macus-appliance/actions/runs/53285617935) both channels and built exOS for the VM test.

## 2. Programs and listener (P1, P2)

- [x] 2.1 Turn on the access program and the provider, with the state on the data disk, the number 450 and the version of `keys`. Requires 1.1. Verification: task 3.1, and evaluation tests for another directory and for a higher version.
- [ ] 2.2 Decide the [address](design.md#open-the-address-of-incus), and set it in a unit of its own, and let it and the access program run only with the bridge. Verification: tasks 3.1 and 4.1.
- [x] 2.3 Raise both channels to release 6. Verification: the CI evaluation shows the IDs `exos-26.05-lts-6` and `exos-26.05-stable-6`.
- [x] 2.4 Describe the units, the state and the address in `docs/image-contract.md`. Verification: review.

## 3. Check without starting (P1)

- [x] 3.1 Check the parts and their settings in `scripts/exos_state.py`. Verification: unit tests with a good fixture and one for each missing or different part, and the passing CI step on the evaluated images.
  - It [passed](https://github.com/upmaru/macus-appliance/actions/runs/53285617935) for both channels. Each of its new guards was broken once, and a unit test failed each time.

## 4. VM test (P3)

- [ ] 4.1 Extend the VM test with what [decision 7](design.md#7-the-vm-test) lists. Verification: the test passes in CI with the chosen address.
- [x] 4.2 Break each new guard once. Verification: a list of the breaks with the check that failed.
  - Each was broken alone on a branch with `127.0.0.1`, which is deleted again:

    | Broken | VM test | Check of the units |
    | --- | --- | --- |
    | [No listener unit](https://github.com/upmaru/macus-appliance/actions/runs/53288563496) | The unit is missing beside the others | `exos-incus-listener.service is missing` |
    | [No access program](https://github.com/upmaru/macus-appliance/actions/runs/53288569844) | Nix refuses the configuration | The same |
    | [No provider](https://github.com/upmaru/macus-appliance/actions/runs/53288576674) | An evaluation test misses the line `exos-incus` | `exos-incus-follow.service runs nothing` |
    | [No wait for the bridge](https://github.com/upmaru/macus-appliance/actions/runs/53288582769) | Both units run without the bridge | `has no Requisite=tama-bridge.service` |
    | [Another address is replaced](https://github.com/upmaru/macus-appliance/actions/runs/53288588311) | The address that somebody else has set is gone | Passes, because it does not read the script |
    | [Another state directory is allowed](https://github.com/upmaru/macus-appliance/actions/runs/53288595497) | An evaluation test misses the refusal | Passes, because the directory itself is right |
    | [`keys` counts one version](https://github.com/upmaru/macus-appliance/actions/runs/53288602011) | An evaluation test finds version 1 in place of 3 | Passes, because both versions are 1 today |
- [ ] 4.3 Let a real container publish port 8443, and copy an instance between two Incus servers while the address is set. Verification: the test itself. Task 3.2 of `add-exos-incus-certificate` in upmaru/macus asks for both.

## 5. Later, not in CI

- [ ] 5.1 Build both channels with user authorization and hand the drafts to the hardware test of Macus. Verification: a link to its evidence.
