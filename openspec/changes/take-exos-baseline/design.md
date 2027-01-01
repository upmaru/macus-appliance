# Design

## Context

The decisions were made in upmaru/macus and upmaru/exos. This change adds none for the owner. It records how the image does its part.

| Fixed by | What |
| --- | --- |
| Guest helper of Macus | The path `/var/lib/exos-policy/baseline.json`, owner `root:exos` and mode `0640`. It writes a temporary file beside it and renames it. It answers `unsupported` if the directory is missing, and never makes it |
| exOS | The options `services.exos.policy`, the directory with `root:exos` and `0750`, the report in `/run/exos/policy.json`, and what a missing or refused file means |

## Decisions

### 1. Three settings, and nothing else

```nix
services.exos.policy = {
  mode = "baseline";
  issuer = "macus";
  directory = "/var/lib/exos-policy";
};
```

The module of exOS does the rest: it makes the directory with systemd-tmpfiles, before any service starts, and tells exOS the name of the file. The image adds no rule of its own, so the two cannot disagree.

- **exOS can read the file and not write it.** The directory belongs to root, and the group `exos` may only read and enter it. The unit of exOS also sees the whole root disk as read-only, apart from its own directories.
- **The helper can replace the file in one step,** because it runs as root and the temporary file is on the same file system.
- **It is no state of exOS.** The file is on the root disk, is not in `/etc/macus-exos-state` and has no dataset. A new root has an empty directory, and the Mac sends the baseline again, before the seed.
- **exOS does not wait for the file.** Neither the target nor any unit has a condition on it.

### 2. Which exOS

| exOS | What it can do |
| --- | --- |
| `46302a8`, pinned before | It does not have the options, so the image does not evaluate |
| From `6d71145` | It has them, but refuses the baseline of Macus as `policy_malformed`, because it does not know the field `capacity` |
| **From `c8fb5e7`** | It takes the baseline of Macus. **This is the lowest that works** |
| `6cee675`, **pinned now** | The commit for which upmaru/macus checked its documents |

nixpkgs is the same in all of them, so the kernel, ZFS and Incus do not change.

The VM test needs the guest helper with `PUT /policy`. The pinned Macus commit `7757622` is the merge of [upmaru/macus#210](https://github.com/upmaru/macus/pull/210).

### 3. Without a baseline

exOS starts, and its catalog, journal, router and own operations work. **Every governed operation is refused** with the reason `policy_incomplete`. Without the settings it refuses them too, with `policy_unconfigured`. So the settings take nothing away.

| Macus | Image | What happens |
| --- | --- | --- |
| Sends a baseline | With this change | The baseline is stored and exOS takes it within five seconds, or at its start |
| **From before the baseline** | With this change | No file ever arrives. Incus, the bridge and exOS run as today. exOS refuses governed operations, as today. The next Macus that can send a baseline needs no new image |
| Sends a baseline | **From before this change** | The helper answers `unsupported` and writes nothing. Everything runs as today. Macus says that the appliance has to be upgraded |

One difference can be seen from outside: exOS answers its two signed policy routes now. Before, they did not exist. Without a baseline they refuse, and nobody can grant anything.

**A baseline alone allows nothing.** exOS also needs the owner's grants, a provider and, for a change, an approval.

**Back to an earlier image:** the published ones keep no state of exOS on the data disk and have no policy mode. exOS refuses governed operations there, and what it stored on the data disk stays.

### 4. The checks

`scripts/exos_state.py` reads the evaluated unit of exOS and the rules for directories that Nix gives it, for both channels. It refuses:

- an exOS without the mode, the issuer or the file at the path that the helper uses;
- a directory that is missing, or has another owner, group or mode;
- any other rule in `systemd.tmpfiles.settings` for a path in that directory, because it could bring a baseline with the image.

The image build then searches the finished disk. It refuses `/var/lib/exos-policy`, and any file that is a JSON object whose `format` starts with `exos-policy/`, under any name. A baseline in an image would count on every Mac whose own one has not arrived.

It does not find a policy inside a script or another text. Review covers that.

### 5. The VM test

It uses the real helper of the pinned Macus commit and the real exOS. The baseline in the test has every field that Macus writes, so a pinned exOS that is too old for one of them fails the test.

It covers exOS without a file, a file while exOS runs, exOS trying to change it, a restart, another root that gets the file before the seed, a file that is gone and a newer file. It does not cover the way from the Mac over vsock, or an operation that the policy allows, because the image has no provider for it.

## Risks

- **The pinned exOS changes more than the policy.** It is 30 merged pull requests ahead of the one before. The VM test covers what the image uses of it.
- **exOS has no release yet.** Its tables changed and its state version is still 1. A data disk that ran a draft image with exOS state may have to start with empty exOS state.
