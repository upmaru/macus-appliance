# Spec Delta

## ADDED Requirements

### Requirement: Access of exOS to Incus

Each exOS image SHALL run the access program of exOS and its Incus provider for the target `local`. The access program SHALL accept lists of the gateway `macus` only, SHALL start only with the exOS seed, and SHALL keep its state in `/var/lib/tama-exos/incus-access` on the data disk, for root only. The provider SHALL run only while the program has a certificate for it. No image SHALL contain a key, a certificate or a list. Incus, the storage, the bridge and exOS core SHALL NOT wait for or depend on any of it.

#### Scenario: No list

- **WHEN** an appliance has a seed and no certificate yet, and the Mac has sent no list
- **THEN** the program reports `waiting`, Incus knows no certificate of exOS, and the provider does not run
- **AND** Incus, the bridge and exOS run

#### Scenario: List of the Mac

- **WHEN** the guest helper hands over a signed list
- **THEN** the provider runs, and its certificate works only in the projects that are on the list and restricted

#### Scenario: Restart

- **WHEN** the appliance starts again
- **THEN** it has the same certificate, with which the provider can read in no project until the Mac sends a list for this start

#### Scenario: New root

- **WHEN** another root starts with the same data disk
- **THEN** it uses the same certificate after the seed and a list have arrived

### Requirement: Address of Incus for exOS

Each exOS image SHALL set the network address of Incus to `[::1]:18443` if Incus has none, and SHALL NOT replace another one. The certificate of Incus SHALL name this address, and the provider SHALL check that. Incus SHALL NOT answer there from outside the appliance, through the port relay of Macus or from an instance on the bridge.

#### Scenario: No address yet

- **WHEN** exOS starts with a seed and Incus has no network address
- **THEN** Incus listens at `[::1]:18443` and at no other address

#### Scenario: Outside

- **WHEN** the Mac asks the port relay for port 18443, or an instance on the bridge tries it at an address of the appliance
- **THEN** neither reaches Incus

#### Scenario: Another address

- **WHEN** somebody else has given Incus a network address
- **THEN** it stays, and the access program reports `listener_conflict`

### Requirement: Only the guard starts Incus

The units that use the Unix socket of Incus for exOS SHALL run only while the bridge runs, so that they never start an Incus that the guard of Macus has given up.

#### Scenario: Bridge does not run

- **WHEN** the units of exOS start and the bridge does not run
- **THEN** exOS starts, and neither the access program nor the unit for the address does

### Requirement: State versions of the key dataset

The line `keys` in `/etc/macus-exos-state` SHALL have a version that rises when the format of the signing key or that of the access program rises.

#### Scenario: New format of the access program

- **WHEN** an image has a higher state version of the access program
- **THEN** its line `keys` has a higher version, and an earlier image refuses the state

### Requirement: Checks of the access to Incus

CI SHALL check for both channels, without starting an image, that the units of the access program, the address, the provider and their order are there with these settings, and SHALL fail if one is missing or differs. The VM test SHALL use the guest helper of Macus and a real Incus, without a list, with one, after a restart and on another root. Neither check MUST be reported as boot, ZFS or hardware evidence of an image.

#### Scenario: Missing part

- **WHEN** an image lacks the access program, the provider or the unit for the address
- **THEN** the CI check fails and names what is missing
