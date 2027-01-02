# Proposal

## Why

Agents will use Incus through exOS. exOS has the parts for it: `exos-incus-access`, which makes a certificate and limits it to the projects that the owner opened, and the provider `exos-incus`, which works with that certificate. Macus has its part too: it signs the list of projects, and its guest helper hands the list over. No image has the two programs of exOS yet, and no image lets Incus listen for them.

This is P1 to P3 of [`add-exos-incus-certificate`](https://github.com/upmaru/macus/blob/develop/openspec/changes/add-exos-incus-certificate/design.md#9-tasks-for-upmarumacus-appliance) in upmaru/macus. The programs belong to [`add-incus-access-program`](https://github.com/upmaru/exos/blob/develop/openspec/changes/add-incus-access-program/design.md) in upmaru/exos.

## What Changes

- **Access program and provider:** both channels run `exos-incus-access` and `exos-incus`, with the target `local`. They start only with the exOS seed that the Mac delivers.
- **State:** the certificate is in the dataset of the signing key, on the data disk. The provider gets a dataset of its own and the fixed number 450.
- **Listener:** a unit sets the address of Incus to `[::1]:18443` if it has none. It never changes another address. The certificate of Incus names `::1`, and nothing outside the appliance can reach it.
- **Checks:** CI refuses an image without one of these parts, or with other settings.
- **VM test:** it hands over signed lists with the guest helper of Macus and uses the certificate against a real Incus. It covers a start without a list, a restart and another root.
- **Inputs:** `flake.lock` moves exOS and Macus to their present `develop`. Only the test uses Macus.
- Both channels get release 6.

## Capabilities

### Modified Capabilities

- `appliance-image`: adds the access of exOS to Incus, its checks and its VM test.

## Impact

- **Without a list nothing that works today changes.** exOS has no certificate, the provider does not run, and Incus and the bridge run as before. The [design](design.md#5-with-other-versions-of-macus) lists each pair of Macus and image.
- **Two more programs run in the appliance** and need memory. The hardware test of Macus measures it.
- `/etc/macus-exos-state` and the build report get the line `exos-incus`. Their formats and the image record are unchanged.
- No effect on the Alpine and Docker engine images.
