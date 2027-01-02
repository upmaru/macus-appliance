# Design

## Context

The owner accepted the design in upmaru/macus: [`add-exos-incus-certificate`](https://github.com/upmaru/macus/blob/develop/openspec/changes/add-exos-incus-certificate/design.md). It names the work here P1 (programs), P2 (listener) and P3 (VM test). This change records how the image does its part. The VM test found that the accepted address does not work yet, which needs a [decision of the owner](#open-the-address-of-incus).

## Open: the address of Incus

**The provider cannot use `127.0.0.2`.** The certificate of Incus is made for its host name, `127.0.0.1` and `::1`. `opsmaru_incus`, with which the provider connects, always compares the address with these names, also when it knows the fingerprint of the certificate. So it refuses the connection, and the provider answers `incus_unavailable`. This change still has the accepted address, so its VM test fails at the first use of the provider.

| Address | Works | The Mac can reach it | Needs |
| --- | --- | --- | --- |
| **`[::1]:18443`** (recommended) | After a small fix | No. The port relay connects only to `127.0.0.1` | `opsmaru_incus` opens an IPv6 connection for an IPv6 address, which it does not do today. A release of it, and exOS with that release |
| `127.0.0.1:18443` | Yes, as it is | **Yes**, through the port relay. Incus then tells it what it tells everybody, and nothing more without the key | Accepting that, or a rule in the port relay of Macus |
| `127.0.0.2:18443` | Only if the name check changes | No | A setting in `opsmaru_incus` for the expected name, a release of it, and exOS with that setting |

`[::1]` keeps both reasons for the accepted address: the Mac cannot reach it, and containers can publish port 8443. It also leaves the check of the name as it is. The design in upmaru/macus has to name the chosen address.

With `127.0.0.1` in place of the accepted address, and nothing else changed, the whole VM test passes.

| Fixed by | What |
| --- | --- |
| Design in upmaru/macus | The address `127.0.0.2:18443`, a unit of its own for it, the directory `incus-access` in the dataset of the signing key, and that Incus, the bridge and exOS core wait for none of it |
| Guest helper of Macus | The socket `/run/exos-incus-access/control.sock` and the unit name `exos-incus-access.service`. An image without that unit is `absent` |
| Server of Macus | The gateway `macus`, which signs the list, and the target `local` |
| exOS | The options `services.exos.incusAccess`, the units of the program and the provider, and what each state means |

## Decisions

### 1. Units

| Unit | Does | Needs |
| --- | --- | --- |
| `exos-incus-listener.service` | Sets the address of Incus if it has none | The state step, the bridge |
| `exos-incus-access.service` | Keeps the certificate and its projects in Incus | The state step, the mounted `/var/lib/tama-exos`, the bridge |
| `exos-incus.service` | The provider | The state step, its mounted dataset, a certificate |
| `exos-incus-follow.path` and `.service` | Starts, restarts or stops the provider when the certificate changes | |

- All services are part of `tama-exos.target` and follow the rules of the other exOS units: only with the seed and the marker, after the storage, and 20 seconds to stop.
- **The listener and the access program need a running bridge** (`Requisite=`). Both use the Unix socket of Incus, and a connection there starts an Incus that has crashed. While the appliance starts, only the guard of Macus may do that, a limited number of times. The bridge runs only after the guard has succeeded.
- **The listener unit has a short limit** of 20 seconds and then tries again by itself. So it cannot hold up the guest helper, which waits 120 seconds for a restart of the target.
- exOS core, its router, other providers, Incus, the storage and the bridge wait for none of these.

### 2. The state of the access program

Its key, certificate and record are in `/var/lib/tama-exos/incus-access`, for root only. The unit makes the directory if it is missing, and only after the dataset is mounted. An existing one stays as it is, so the program can report wrong rights.

**It has no line in `/etc/macus-exos-state`.** That list has one line for each dataset, and Macus accepts the user ID 0 only for `keys`. So the line `keys` speaks for both formats in that dataset. Its version is the version of the signing key plus the version of the access program minus 1. Both only rise, so the sum rises with either of them, and an earlier image refuses a format that it does not know. Today it is 1, as before.

The provider is like every other one: a dataset `exos-incus`, the number 450 and its own line.

### 3. The listener

The unit reads `core.https_address`. If it is empty, the unit sets `127.0.0.2:18443`. If it has another value, that stays, and the access program reports `listener_conflict`.

Incus keeps the address in its database on the data disk. An earlier image therefore also listens there after a rollback. That gives nobody access without a certificate.

### 4. Nothing of it is in an image

The appliance makes the key when the first list arrives. The image build already refuses a finished disk with `/var/lib/tama-exos` or any `/var/lib/exos-*`, and with a private key in PEM form under any name. The VM test confirms that the key has the form that this search finds.

### 5. With other versions of Macus

| Macus | Image | What happens |
| --- | --- | --- |
| Sends a list | With this change | The provider runs and can work in the listed projects |
| **Sends no list** | With this change | The program waits. It makes no certificate, and the provider does not run. Incus listens at the address |
| Sends no seed | With this change | None of these units run, and Incus has no network address |
| Sends a list | **From before this change** | The helper finds no such program and reports `absent`. Nothing is written |

### 6. The checks

`scripts/exos_state.py` reads the evaluated units of both channels. It refuses an image in which one of the units is missing, or in which the address, the gateway, the sockets, the directories, the target, the credentials of the provider or the condition on the certificate differ. It also refuses a listener or access program without the bridge, and a line `keys` that does not count both versions.

### 7. The VM test

It uses the real guest helper, exOS and Incus. It covers:

- no seed, a seed without a list, and a list with a restricted and an unrestricted project;
- the provider and its certificate in the listed project, and refused in three others;
- the address from `127.0.0.1`, from the address of the bridge and from a network namespace on the bridge;
- an address that somebody else has set;
- a bridge that does not run;
- a restart, where the certificate stays and covers nothing until a new list arrives, and where the earlier list is refused;
- another root with the same data disk;
- missing datasets and a state step that mounts nothing.

It does not cover the way from the Mac over vsock, an operation that an agent requests from exOS, a create, a container that runs, or a copy between two Incus servers. It runs the `lts` versions on x86-64.

## Risks

- **Memory.** The access program and the provider are two more Erlang programs. The limit for containers that Macus gives exOS assumes what Linux, Incus and exOS need together. The hardware test of Macus has to measure it again.
- **The `stable` channel has another Incus version,** which the VM test does not run.
- **exOS has no release yet.** Its formats can still change at version 1. A data disk that ran a draft image may have to start with empty exOS state.
