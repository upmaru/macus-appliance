# Design

## Context

The design was accepted in upmaru/macus: [`keep-exos-state-on-data-disk`](https://github.com/upmaru/macus/blob/develop/openspec/changes/keep-exos-state-on-data-disk/design.md). It calls the work here A1 (units), A2 (check without starting the image) and A3 (test with real ZFS). This change adds no decision for the owner. It records how the image does its part.

| Fixed by | What |
| --- | --- |
| Guest scripts of Macus | The action `tama-storage.sh exos`, the format of `/etc/macus-exos-state`, the names `tama-exos.target`, `tama-exos-state.service`, `exos*.service`, and the public key at `/run/tama-exos/checkpoint.pub` |
| exOS | The options for seed, key, router and user IDs, the list `services.exos.state`, and the exit status 65 of the key step for a damaged key |

## Decisions

### 1. Units

| Unit | Requires | Asserts a mount at | Condition |
| --- | --- | --- | --- |
| `tama-exos-state.service` | `tama-storage.service` | | seed, marker |
| `exos-checkpoint-key.service` | the state step | `/var/lib/tama-exos` | seed, marker |
| `exos.service` | the state step, the key step | `/var/lib/exos` | seed, marker |
| each provider | the state step | `/var/lib/<provider>` | seed, marker |
| `exos-router.service` | | | seed, marker |

"Seed" is `/var/lib/exos-seed/seed.json`, and "marker" is `/var/lib/tama-guest/enabled`, which the bootstrap writes after it has verified the image.

- `tama-exos.target` wants all of them except the key step, which exOS brings along. Each is `PartOf=` the target, so a restart of the target restarts what runs and starts what does not. The target itself also starts when one of them fails. The guest helper then reads the reason.
- Each unit is ordered after `tama-storage.service` itself, not only after the state step. So systemd stops it before the pool is exported, also when the state step has failed.
- Each has 20 seconds to stop. Macus gives the whole guest 60, and systemd's own limit is 90. A release can need the limit: Erlang loses a stop signal that arrives while it boots. A kill is safe, because exOS and the SDK write through SQLite.
- `exos.service` and the providers no longer start with `multi-user.target`.
- The router has no state and does not wait for the state step. While exOS is off, it answers `exos_unavailable` instead of closing the connection.
- Nothing here appears in a unit of Incus, the storage or the bridge.

The state step ends after 90 seconds at the latest, so that the helper, which waits 120 seconds for a restart, still learns the result.

### 2. The path of the public key

The helper reads `/run/tama-exos/checkpoint.pub`. The exOS module wants a directory `/run/exos-<name>` that belongs to its key step alone, because systemd removes it with the unit. So the image leaves the file at the default of exOS and makes a link to it at the path that the helper knows. If the key step has failed, the link leads nowhere, which the helper reads as "no key".

### 3. User IDs

`nix/exos-numbers.nix` has one number for each name. The user and the group have the same one. exOS has 449. The numbers are between 400 and 999, where NixOS puts system users and has no fixed ones of its own.

A line of that file is never changed or removed, also when an image no longer has that provider. So a number that was used cannot get another name: the build refuses two names with one number.

A new provider needs a line there, and a state version in its package. Without one of them the image does not build. It is then in `/etc/macus-exos-state` and gets its requirements, condition and assertion without another edit.

### 4. The domain of the router

The router answers for the domain that is built into the image, and exOS refuses all requests if the seed names another one. The image uses `macus.internal`, the default domain of Macus.

### 5. The check without starting the image

Nix can say what each unit file will contain without building anything. `scripts/exos_state.py` reads these texts and the list for both channels, and refuses what differs from decision 1. It finds the units by their state directories and names, not by a list of its own, so a unit that somebody adds later is checked too. Fixtures with one part missing each show that it fails.

The image build then reads the list out of the finished disk, compares it, and searches the disk for state directories and for a file in the form of a signing key.

*Alternative considered:* build the image for each pull request. Rejected: `AGENTS.md` allows image builds only by hand, and it would take most of an hour on an arm64 runner.

### 6. The VM test

The test uses the modules of the image, not a copy, with the `lts` channel on x86-64. What differs is the boot disk, the console and the providers, which are the test provider of exOS because the image has none yet.

The guest scripts come from the input `macus`, pinned in `flake.lock`. The test puts them where the seed does and runs the real bootstrap. It calls the helper's own functions for seed and health, because a build sandbox has no vsock connection from a host. **The scripts are never part of the image**: only the test refers to that input.

It covers a pool without room, a first start, a stop with export, a restart, a second root with other users on the same disk, the first root on newer state, missing datasets, and a state step that does nothing although it reports success.

### 7. What each kind of evidence shows

| | Shows | Does not show |
| --- | --- | --- |
| Check without starting | What the unit files and the list of both channels say | That they work |
| VM test | That units, exOS, scripts and ZFS work together on x86-64 with the `lts` versions | That the arm64 image boots, the `stable` versions, Virtualization.framework, the seed over vsock, and a power loss |
| Hardware test of Macus | The rest, with the draft image | |

Only the last one counts as evidence for boot, ZFS or hardware. The rule in `AGENTS.md` stays as it is.

## Risks

- **The pinned Macus commit gets old.** The image works with whatever scripts the installed Macus brings. Macus's hardware test covers the real pair, and a change of the scripts should move the pin.
- **The image is only as new as its exOS commit.** exOS has no release yet, and its state version 1 can still change before the first one. A host that ran a draft may need to start with empty exOS state.
- **No provider yet.** The rules for providers are tested with the test provider only.

## Later

The certificate program, `exos-incus` and the listener of Incus ([P1 to P3](https://github.com/upmaru/macus/blob/develop/openspec/changes/add-exos-incus-certificate/design.md)). They fit in without changing what is here: the program keeps its state inside `/var/lib/tama-exos`, and the check treats a unit with a state directory there like the key step.
