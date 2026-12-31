# Proposal

## Why

exOS runs governed operations only with a deployment policy. On a Mac, Macus writes its baseline: the most that agents can ever get. The guest helper of Macus stores that file in a directory of exOS, and never makes the directory itself. No image has it yet, and no image turns the policy on.

This is task B1 of [`deliver-exos-baseline`](https://github.com/upmaru/macus/blob/develop/openspec/changes/deliver-exos-baseline/design.md) in upmaru/macus. The directory and the report belong to [`deliver-deployment-policy`](https://github.com/upmaru/exos/blob/develop/openspec/changes/deliver-deployment-policy/design.md) in upmaru/exos.

## What Changes

- **Policy settings:** both channels set the mode `baseline`, the issuer `macus` and the directory `/var/lib/exos-policy`. exOS makes the directory at each start of the appliance, on the root disk like the seed. Only root can write it.
- **Checks:** CI refuses an image without one of the three settings, or with a directory that somebody else could write. The image build refuses a finished disk with a policy document in it.
- **VM test:** it starts exOS without a baseline, gives it one while it runs, restarts it, and moves to another root.
- **Inputs:** `flake.lock` moves exOS to a commit with these options, and Macus, which only the test uses, to one with the guest helper for the baseline.
- Both channels get release 5.

## Capabilities

### Modified Capabilities

- `appliance-image`: adds the policy settings, their checks and their VM test.

## Impact

- **Nothing that works today changes.** An image without a baseline runs Incus and exOS as before. exOS refuses governed operations, as it does without the settings. The [design](design.md#3-without-a-baseline) lists each pair of Macus and image.
- No image gets a provider with this change, so agents still cannot reach Incus through exOS.
- The image record, the list of exOS state and the build report are unchanged. No effect on the Alpine and Docker engine images.
