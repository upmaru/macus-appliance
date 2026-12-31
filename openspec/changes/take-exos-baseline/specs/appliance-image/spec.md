# Spec Delta

## ADDED Requirements

### Requirement: Baseline of the exOS policy

Each exOS image SHALL set the policy mode of exOS to `baseline`, its issuer to `macus` and its directory to `/var/lib/exos-policy` on the root disk. The directory SHALL exist before the guest helper starts, SHALL belong to root and the group `exos`, and SHALL have the mode `0750`, so that only root can write it. No image SHALL contain a policy document. Incus, the bridge and exOS SHALL run without one.

#### Scenario: No baseline

- **WHEN** an appliance has a seed and Macus has sent no baseline
- **THEN** exOS, its router and its providers run, and exOS reports the document as `missing`

#### Scenario: Baseline while exOS runs

- **WHEN** the guest helper stores a baseline
- **THEN** exOS reports it as `active` without a restart

#### Scenario: exOS tries to change its baseline

- **WHEN** the account of exOS writes, removes or adds a file in the directory
- **THEN** the system refuses it

#### Scenario: New root

- **WHEN** another root starts with the same data disk
- **THEN** the directory is empty, and the helper can store the baseline before the seed arrives

### Requirement: Checks of the policy settings

CI SHALL check for both channels, without starting an image, that exOS has the three settings and that the directory has this owner, group and mode, and SHALL fail if one of them is missing or differs. The image build SHALL refuse a finished disk that has the directory or a policy document of exOS under any name. The VM test SHALL start exOS without a baseline, with one and on another root. Neither check MUST be reported as boot, ZFS or hardware evidence of an image.

#### Scenario: Missing setting

- **WHEN** an image lacks the mode, the issuer or the directory
- **THEN** the CI check fails and names what is missing

#### Scenario: Policy in the image

- **WHEN** the finished disk has a policy document of exOS
- **THEN** the build fails and produces no artifacts
