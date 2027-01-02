"""Check the exOS state contract of an image without starting it.

    nix eval --json .#exosState.lts | python3 -m scripts.exos_state

The input is what Nix evaluated for the image: its unit files, the list of exOS state, the
users and the directories that it makes. docs/image-contract.md has the contract.
"""
import json
import os
from pathlib import Path
import re
import stat
import sys

from scripts.appliance_config import require


LIST = "etc/macus-exos-state"
KEYS = "keys"
KEY_DIRECTORY = "/var/lib/tama-exos"
SEED = "/var/lib/exos-seed/seed.json"
MARKER = "/var/lib/tama-guest/enabled"
# Macus writes the baseline here, and exOS only reads it.
POLICY_DIRECTORY = "/var/lib/exos-policy"
POLICY = {
    "EXOS_POLICY_MODE": "baseline",
    "EXOS_POLICY_ISSUER": "macus",
    "EXOS_POLICY_FILE": f"{POLICY_DIRECTORY}/baseline.json",
}
# Any version and kind of a policy document, and the largest one that exOS reads.
POLICY_FORMAT = "exos-policy/"
POLICY_LIMIT = 256 * 1024
# exOS's only program with administrator's access to Incus, and what it needs. It keeps its
# certificate in the dataset of the signing key. The address is not 127.0.0.1, because that
# one can be reached from the Mac. It has to be a name in the certificate of Incus.
ACCESS = "exos-incus-access"
ACCESS_DIRECTORY = f"{KEY_DIRECTORY}/incus-access"
ACCESS_RUN = "/run/exos-incus-access"
LISTENER = "[::1]:18443"
STORAGE = "tama-storage.service"
STEP = "tama-exos-state.service"
TARGET = "tama-exos.target"
BRIDGE = "tama-bridge.service"
NAME = re.compile(r"exos|keys|(?!exos-seed$)(?=.{1,31}$)exos(-[a-z0-9]+)+")
LINE = re.compile(r"(\S+) (0|[1-9][0-9]{0,4}) ([1-9][0-9]{0,8})")
# Each makes one unit act on or wait for another one.
DEPENDENCIES = ("After", "Before", "BindsTo", "Conflicts", "OnFailure", "OnSuccess", "PartOf",
                "PropagatesStopTo", "Requires", "Requisite", "StopPropagatedFrom", "Upholds", "Wants")
# The start of every ML-DSA-65 private key in the form that exOS writes, and its size.
SIGNING_KEY = bytes.fromhex("3034020100300b060960864801650304031204228020")
SIGNING_KEY_SIZE = 54
STATE = ("exos", "exos-*", "tama-exos")
HELPER = re.compile(r"tama-[a-z-]+\.(sh|py)")


def parse_list(text):
    """The number and state version of each name, or an error for what Macus would refuse."""
    require(text.endswith("\n") and text.isascii(), "the list must be ASCII and end in LF")
    result = {}
    for line in text.split("\n")[:-1]:
        match = LINE.fullmatch(line)
        require(match is not None and NAME.fullmatch(match[1]), f"malformed line in the list: {line!r}")
        name, number, version = match[1], int(match[2]), int(match[3])
        require(name not in result, f"{name} is twice in the list")
        require((name == KEYS) == (number == 0), f"{name} has the wrong number {number}")
        require(number not in {other for other, _ in result.values()}, f"two names have the number {number}")
        result[name] = (number, version)
    for name in ("exos", KEYS):
        require(name in result, f"{name} is missing in the list")
    return result


def state_versions(text):
    return {name: version for name, (_, version) in parse_list(text).items()}


def parse_unit(text):
    """The values of each setting. An empty value removes the earlier ones, as in systemd."""
    settings = {}
    for line in text.splitlines():
        key, separator, value = line.partition("=")
        if separator and re.fullmatch(r"[A-Za-z]+", key):
            settings[key] = [*settings.get(key, []), value.strip()] if value.strip() else []
    return settings


def environment(unit):
    return dict(value.strip('"').partition("=")[::2] for value in unit.get("Environment", []))


def words(unit, key):
    return {word for value in unit.get(key, []) for word in value.split()}


def state_directories(unit):
    """The directories below /var/lib that must be mounted before this unit starts."""
    own = {word.split("/")[0] for word in words(unit, "StateDirectory")}
    found = {f"/var/lib/{name}" for name in own if name == "exos" or name.startswith("exos-")}
    writable = {path.lstrip("-+") for path in words(unit, "ReadWritePaths")}
    if "tama-exos" in own or any(path == KEY_DIRECTORY or path.startswith(f"{KEY_DIRECTORY}/")
                                 for path in writable):
        found.add(KEY_DIRECTORY)
    return found


def check(facts):
    """Refuses an image whose units or list break the contract. Returns the state versions."""
    entries = parse_list(facts["list"])
    evaluated = {name: (item["uid"], item["stateVersion"]) for name, item in facts["state"].items()}
    require(ACCESS in evaluated and KEYS in evaluated, f"{ACCESS} or {KEYS} is not enabled")
    # Two formats are in one dataset. Each version only rises, so the sum tells every change.
    number, key = evaluated[KEYS]
    _, access = evaluated.pop(ACCESS)
    require(key is not None and access is not None, f"{ACCESS} or {KEYS} states no version")
    evaluated[KEYS] = (number, key + access - 1)
    require(entries == evaluated, "the list differs from the enabled exOS state")
    for name, (number, _) in entries.items():
        path = KEY_DIRECTORY if name == KEYS else f"/var/lib/{name}"
        require(facts["state"][name]["path"] == path, f"the state of {name} is not at {path}")
        if name != KEYS:
            require(facts["users"].get(name) == {"uid": number, "gid": number},
                    f"the user and group of {name} do not have the number {number}")

    units = {name: parse_unit(unit["text"]) for name, unit in facts["units"].items()}
    require(TARGET in units, f"{TARGET} is missing")
    require("multi-user.target" in facts["units"][TARGET]["wantedBy"], f"{TARGET} does not start")
    check_step(units.get(STEP))

    members = {name for name in units
               if name == STEP or name.startswith("exos") and name.endswith(".service")}
    for name in ("exos.service", "exos-checkpoint-key.service", "exos-router.service"):
        require(name in members, f"{name} is missing")
    for name in sorted(members):
        by_path = facts["units"].get(f"{name.removesuffix('.service')}.path", {"wantedBy": []})
        check_member(name, units[name], facts["units"][name], by_path["wantedBy"], members)

    holders = {}
    for name, unit in units.items():
        for path in state_directories(unit):
            holders.setdefault(path, []).append(name)
            check_holder(name, unit, path)
    listed = {KEY_DIRECTORY if name == KEYS else f"/var/lib/{name}": name for name in entries}
    for path, names in sorted(holders.items()):
        require(path in listed, f"{', '.join(names)}: {path} is missing in the list")
    for path, name in listed.items():
        require(path in holders, f"no unit has the state of {name}")

    credentials = words(units["exos.service"], "LoadCredential")
    require(f"seed.json:{SEED}" in credentials, "exos.service does not get the seed")
    require(f"checkpoint.der:{KEY_DIRECTORY}/checkpoint.der" in credentials,
            "exos.service does not get the signing key")
    check_policy(units["exos.service"], facts["tmpfiles"])
    check_incus(units, facts["state"][ACCESS])

    # Incus, the storage, the bridge and everything else must work without exOS.
    for name, unit in units.items():
        if name in members or name == TARGET:
            continue
        used = {other for key in DEPENDENCIES for other in words(unit, key)} & (members | {TARGET})
        require(not used, f"{name} depends on {', '.join(sorted(used))}")
    return {name: version for name, (_, version) in entries.items()}


def check_step(unit):
    require(unit is not None, f"{STEP} is missing")
    require(unit.get("ExecStart") == ["/bin/sh /usr/local/libexec/tama-storage.sh exos"],
            f"{STEP} does not run the storage script")
    require(unit.get("Type") == ["oneshot"] and unit.get("RemainAfterExit") == ["true"],
            f"{STEP} must stay active after it has run")
    require(not unit.get("ExecStop"), f"{STEP} must leave the pool to {STORAGE}")
    require(STORAGE in words(unit, "Requires"), f"{STEP} does not require {STORAGE}")


def check_member(name, unit, links, by_path, members):
    # The rules of the image alone make a unit too, also if exOS does not define it.
    require(unit.get("ExecStart"), f"{name} runs nothing")
    conditions = unit.get("ConditionPathExists", [])
    for path in (SEED, MARKER):
        require(path in conditions, f"{name} starts without {path}")
    require(TARGET in words(unit, "PartOf"), f"{name} does not restart with {TARGET}")
    require(STORAGE in words(unit, "After"), f"{name} can stop after {STORAGE}")
    require(unit.get("TimeoutStopSec") == ["20s"], f"{name} can hold up the export of the pool")
    starters = {*links["wantedBy"], *links["requiredBy"]}
    require(starters or by_path, f"nothing starts {name}")
    for other in sorted({*starters, *words(unit, "Before")} - members - {TARGET}):
        require(False, f"{other} starts or waits for {name}")


def check_policy(unit, tmpfiles):
    """exOS takes its baseline from Macus, in a directory that it cannot write."""
    check_environment("exos.service", unit, POLICY)
    # Another rule could put a baseline there.
    rules = [rule for rule in tmpfiles if f"{rule['path']}/".startswith(f"{POLICY_DIRECTORY}/")]
    require(rules == [{"path": POLICY_DIRECTORY, "type": "d", "user": "root", "group": "exos", "mode": "0750"}],
            f"{POLICY_DIRECTORY} is not made for root and the group exos alone")


def check_environment(name, unit, expected):
    variables = environment(unit)
    for key, value in expected.items():
        require(variables.get(key) == value, f"{name} does not have {key}={value}")


def check_incus(units, state):
    """exOS reaches Incus only with the certificate that its access program makes and limits."""
    require(state["path"] == ACCESS_DIRECTORY and state["uid"] == 0,
            f"the certificate for Incus is not in {ACCESS_DIRECTORY} for root")
    access, listener, provider, follow = (
        f"{name}.service" for name in (ACCESS, "exos-incus-listener", "exos-incus", "exos-incus-follow"))
    for name in (access, listener, provider, follow):
        require(name in units, f"{name} is missing")
    check_environment(access, units[access], {
        "EXOS_INCUS_ACCESS_URL": f"https://{LISTENER}",
        "EXOS_INCUS_ACCESS_AUTHORITY": "macus",
        "EXOS_INCUS_ACCESS_SOCKET": "/var/lib/incus/unix.socket",
        "EXOS_SEED_FILE": SEED,
        "STATE_DIRECTORY": ACCESS_DIRECTORY,
        "RUNTIME_DIRECTORY": ACCESS_RUN,
    })
    check_environment(listener, units[listener], {"ADDRESS": LISTENER})
    require(listener in words(units[access], "After"), f"{access} does not wait for {listener}")
    # Both use the Unix socket of Incus, which would start a daemon that the guard has given up.
    for name in (access, listener):
        for key in ("Requisite", "After"):
            require(BRIDGE in words(units[name], key), f"{name} has no {key}={BRIDGE}")
    check_environment(provider, units[provider], {"EXOS_PROVIDER_TARGET": "local"})
    require(f"{ACCESS_RUN}/provider.json" in units[provider].get("ConditionPathExists", []),
            f"{provider} starts without a certificate")
    given = {f"incus.json:{ACCESS_RUN}/provider.json", f"incus-client.crt:{ACCESS_RUN}/pair/client.crt",
             f"incus-client.key:{ACCESS_RUN}/pair/client.key"}
    require(words(units[provider], "LoadCredential") == given, f"{provider} does not get its certificate")
    path = units.get("exos-incus-follow.path", {})
    require(path.get("PathExists") == [f"{ACCESS_RUN}/changed"], f"nothing tells {provider} of a new certificate")


def check_holder(name, unit, path):
    for key in ("Requires", "After"):
        require(STEP in words(unit, key), f"{name} has state and no {key}={STEP}")
    require(path in unit.get("AssertPathIsMountPoint", []), f"{name} does not assert the mount of {path}")


def resolve(root, path):
    """The file in a dumped root that `path` names there. Links in it are absolute."""
    parts, current = list(Path(path).parts), []
    for _ in range(1000):
        if not parts:
            return root.joinpath(*current)
        part = parts.pop(0)
        if part == "/":
            current = []
        elif part == "..":
            current = current[:-1]
        elif root.joinpath(*current, part).is_symlink():
            parts = [*Path(os.readlink(root.joinpath(*current, part))).parts, *parts]
        else:
            current.append(part)
    raise ValueError(f"too many links in {path}")


def is_policy(path):
    """Whether a file is a policy document of exOS, under any name."""
    with path.open("rb") as stream:
        start = stream.read(64)
        # JSON can start with any amount of whitespace, so whitespace alone says nothing yet.
        if start.strip() and not start.lstrip().startswith(b"{"):
            return False
        try:
            document = json.loads(start + stream.read())
        except (ValueError, RecursionError):
            return False
    return isinstance(document, dict) and str(document.get("format")).startswith(POLICY_FORMAT)


def check_root(root, system, expected):
    """The finished disk has the evaluated list, and no exOS state, policy or Macus script."""
    path = resolve(root, f"{system}/{LIST}")
    require(path.is_file(), f"/{LIST} is missing in the image")
    require(path.read_bytes() == expected.encode(), f"/{LIST} in the image differs from the evaluated one")
    for pattern in STATE:
        for found in (root / "var/lib").glob(pattern):
            require(False, f"exOS state in the image: {found.relative_to(root)}")
    require(not os.path.lexists(root / "usr/local/libexec"), "the image has guest scripts")
    for parent, _, files in os.walk(root):
        for name in files:
            path = Path(parent) / name
            require(not HELPER.fullmatch(name), f"guest script in the image: {path.relative_to(root)}")
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode):
                continue
            if info.st_size == SIGNING_KEY_SIZE:
                require(not path.read_bytes().startswith(SIGNING_KEY),
                        f"signing key in the image: {path.relative_to(root)}")
            if info.st_size <= POLICY_LIMIT:
                require(not is_policy(path), f"exOS policy in the image: {path.relative_to(root)}")


def main():
    print(json.dumps(check(json.load(sys.stdin)), sort_keys=True))


if __name__ == "__main__":
    main()
