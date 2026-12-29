# Proposal

## Why

exOS keeps its journal, its signing key and the state of its providers on the root disk of the appliance. A Macus upgrade replaces that disk, so each upgrade would lose them. [upmaru/macus](https://github.com/upmaru/macus/blob/develop/openspec/changes/keep-exos-state-on-data-disk/design.md) decided to keep them in datasets of the data disk, and its guest scripts can do that already. No image calls them yet.

Today's images also start exOS with every boot, without a seed, a signing key or a router.

## What Changes

- **State step:** the unit `tama-exos-state.service` runs `tama-storage.sh exos` from the Macus seed after the storage of Incus is mounted. exOS, its key step and each provider start only after it, only with the exOS seed that the Mac delivers, and only on their own mounted dataset. Incus and the bridge do not wait for any of it.
- **One target:** `tama-exos.target` holds the state step, the key step, exOS, its router and its providers, so the guest helper can restart all of them together.
- **What exOS needs:** the image turns on the seed file, the key step and the router.
- **`/etc/macus-exos-state`:** the image lists each directory with a fixed user ID and its state version. Nix writes the list from what the image enables.
- **Check without starting the image:** CI checks the unit files and the list that Nix evaluates for both channels. The image build checks the list in the finished disk and that it holds no signing key, and puts the state versions into the build report.
- **Test with real ZFS:** CI starts the units in a NixOS VM on x86-64 with a second disk and the guest scripts of a pinned Macus commit.
- **Inputs:** `flake.lock` moves exOS to a commit with the key step, fixed user IDs and state versions, and gets a Macus commit that only the test uses.
- Both channels get release 4.

## Capabilities

### Modified Capabilities

- `appliance-image`: adds the exOS state contract, its static check and its VM test.

## Impact

- New: `nix/exos-state.nix`, `nix/exos-numbers.nix`, `nix/tests/`, `scripts/exos_state.py`, `tests/test_exos_state.py` and a CI job.
- An earlier Macus can boot such an image. It sends no seed to it, or does not know the state step, so exOS stays off. Incus works as before.
- The build report has one more field, `exos_state_versions`. Macus accepts it already. Image record format 2 is unchanged.
- No image has a provider yet. The certificate for `exos-incus` and the listener of Incus are a later change.
- No effect on the Alpine and Docker engine images.
