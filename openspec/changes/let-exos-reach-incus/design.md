# Design

## Context

The owner accepted the design in upmaru/macus: [`add-exos-incus-certificate`](https://github.com/upmaru/macus/blob/develop/openspec/changes/add-exos-incus-certificate/design.md). It names the work here P1 (programs), P2 (listener) and P3 (VM test). This change records how the image does its part. On 3 January 2027 the owner changed the address of Incus in it to `[::1]:18443`, after the VM test here had found that `127.0.0.2:18443` cannot work ([decision 3](#3-the-listener)).

| Fixed by | What |
| --- | --- |
| Design in upmaru/macus | The address `[::1]:18443`, a unit of its own for it, the directory `incus-access` in the dataset of the signing key, and that Incus, the bridge and exOS core wait for none of it |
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

The unit reads `core.https_address`. If it is empty, the unit sets `[::1]:18443`. If it has another value, that stays, and the access program reports `listener_conflict`.

**The client checks the name.** The certificate that Incus makes for itself names its host name, `127.0.0.1` and `::1`. `opsmaru_incus`, with which the provider connects, always compares the address with these names, also when it knows the fingerprint of the certificate.

| Address | The name is right | The Mac can reach it |
| --- | --- | --- |
| **`[::1]:18443`** | Yes | No. The port relay connects only to `127.0.0.1` |
| `127.0.0.1:18443` | Yes | **Yes**, through the port relay |
| `127.0.0.2:18443`, the first choice | **No** | No |

- **Nothing outside reaches `::1`.** Linux drops a packet for it that comes in through a network device. The appliance needs no firewall rule for that, and has none.
- **Every appliance has `::1`.** Linux gives it to the loopback device unless IPv6 is off. An image with `networking.enableIPv6 = false` does not evaluate. That `eth0` has no IPv6 address from the network makes no difference.
- **No unit forbids it.** The units of Incus, the listener, the access program and the provider limit neither address families nor IP addresses. Only the router and the key step do, and they do not use Incus.
- **exOS needs no new version.** The provider locks `opsmaru_incus` 0.2.15 and Mint 1.12.2, which connect to an IPv6 address as they are.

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
- the address itself, with the name in the certificate of Incus checked by `curl` and by the provider;
- that Incus answers at no other address: not at `127.0.0.1`, not at the addresses of the network device and the bridge, and not through the port relay of Macus. Another program answers at each of them, so the test shows that they can be reached;
- the same from a network namespace on the bridge, which stands in for an instance, and a packet from there for `::1`;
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
