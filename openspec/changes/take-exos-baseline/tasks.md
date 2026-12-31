# Tasks

B1 is the name in upmaru/macus. The checks in CI are no evidence for boot, ZFS or hardware of an image.

## 1. Inputs

- [x] 1.1 Move exOS in `flake.lock` to `c8fb5e7` or later, and Macus to a commit with [upmaru/macus#210](https://github.com/upmaru/macus/pull/210). Verification: CI evaluates and builds with `--no-update-lock-file`, so a wrong hash fails.
  - exOS is at `6cee675` and Macus at `7757622`, the merge of #210. nixpkgs is unchanged. All four jobs [passed](https://github.com/upmaru/macus-appliance/actions/runs/53010373097).

## 2. Settings and checks

- [x] 2.1 Set the mode, the issuer and the directory, and raise both channels to release 5. Requires 1.1. Verification: the CI evaluation shows the IDs `exos-26.05-lts-5` and `exos-26.05-stable-5`, and task 2.2 passes on the evaluated images.
- [x] 2.2 Check the settings and the directory in `scripts/exos_state.py`, and search the finished disk for a policy document. Verification: unit tests with a good fixture, one for each missing or different part, and one for a policy under another name.
- [x] 2.3 Describe the directory in `docs/image-contract.md`. Verification: review.

## 3. VM test

- [x] 3.1 Start exOS without a baseline, with one while it runs, after a restart and on another root. Requires 1.1. Verification: the test passes in CI, and fails once for each of the three settings when it is taken away.
  - It [passed](https://github.com/upmaru/macus-appliance/actions/runs/53010373097) on x86-64 with the `lts` versions. Each setting was then taken away alone, on a branch that is deleted again:

    | Without | VM test | Check of the units |
    | --- | --- | --- |
    | [mode](https://github.com/upmaru/macus-appliance/actions/runs/53011673464) | exOS's module refuses the configuration, so no VM starts | `exos.service does not have EXOS_POLICY_MODE=baseline` |
    | [issuer](https://github.com/upmaru/macus-appliance/actions/runs/53011741198) | The same | `exos.service does not have EXOS_POLICY_ISSUER=macus` |
    | [directory](https://github.com/upmaru/macus-appliance/actions/runs/53011748976) | The VM starts, and the test misses `/var/lib/exos-policy` before the seed | `exos.service does not have EXOS_POLICY_FILE=/var/lib/exos-policy/baseline.json` |

    The check of the units ran there also after an earlier step had failed. On the normal branch that step stops the job.

## 4. Later, not in CI

- [ ] 4.1 Build both channels with user authorization and hand the drafts to the hardware test of Macus. Verification: a link to its evidence.
