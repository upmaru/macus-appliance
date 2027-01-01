# Spec Delta

## ADDED Requirements

### Requirement: exOS units on the data disk

Each exOS image SHALL carry `tama-exos-state.service`, which runs `tama-storage.sh exos` after `tama-storage.service`, and `tama-exos.target`, which holds that step, the checkpoint key step, exOS, its router and each enabled provider. The key step, exOS and each provider SHALL require the state step and SHALL assert that their own directory is a mount point. None of the units SHALL start before the exOS seed file exists and the bootstrap has enabled the appliance. Each SHALL stop before `tama-storage.service` does, within 20 seconds. Incus, the storage service, the bootstrap and the bridge SHALL NOT require, want or wait for any of them. A restart of the target SHALL restart all of them. The image SHALL NOT contain the scripts that these units run.

#### Scenario: No seed yet

- **WHEN** an appliance has started and the Mac has not delivered an exOS seed
- **THEN** Incus and the bridge run, no exOS unit has started, and the pool and the root disk have no state of exOS

#### Scenario: State step refused

- **WHEN** the state step fails
- **THEN** the key step, exOS and the providers do not start, and Incus and the bridge keep running

#### Scenario: Step without a mount

- **WHEN** the state step reports success and a dataset is not mounted
- **THEN** the service of that dataset does not start and writes nothing to the root disk

#### Scenario: One provider refused

- **WHEN** the state step refuses the dataset of one provider
- **THEN** only that provider stays off

#### Scenario: Appliance stops

- **WHEN** the appliance stops while exOS and a provider run
- **THEN** they end before the pool is exported, and the export succeeds

### Requirement: List of exOS state

Each exOS image SHALL have `/etc/macus-exos-state` with one line `<name> <user ID> <state version>` for `exos`, for `keys` with the number 0, and for each enabled provider. The build SHALL write it from what the image enables. Each name except `keys` SHALL have one fixed number for its user and its group. A number SHALL NOT be used again for another name. Evaluation SHALL fail if a number or a state version is missing.

#### Scenario: New provider

- **WHEN** an image enables a provider that has a number and a state version
- **THEN** the list has a line for it, and its unit has the requirements, the condition and the assertion

#### Scenario: Provider without a number

- **WHEN** an image enables a provider without a number or without a state version
- **THEN** evaluation fails with the name of the provider

#### Scenario: New root with other users

- **WHEN** another root with more users uses the data disk
- **THEN** each file belongs to the same service as before

### Requirement: Checks of the exOS state contract

CI SHALL check for both channels, without starting an image, that the evaluated unit files and the list satisfy the two requirements above, and SHALL fail if one part is missing. The image build SHALL compare the list in the finished disk with the evaluated one, SHALL refuse an image with exOS state or a checkpoint signing key in it, and SHALL report the state versions as `exos_state_versions`. CI SHALL also start the units in a VM with a second disk, real ZFS and the guest scripts of a Macus commit pinned in `flake.lock`. That input SHALL NOT be part of an image. Neither check MUST be reported as boot, ZFS or hardware evidence of an image.

#### Scenario: Missing requirement

- **WHEN** a unit with exOS state does not require the state step, has no assertion for its directory, or is missing in the list
- **THEN** the CI check fails and names the unit

#### Scenario: Key in the image

- **WHEN** the finished disk has a file in the form of a checkpoint signing key
- **THEN** the build fails and produces no artifacts

#### Scenario: Older image on newer state

- **WHEN** the VM test starts a root with lower state versions on a pool that a newer root has used
- **THEN** nothing of exOS starts, its state is unchanged, and Incus runs
