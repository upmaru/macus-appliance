import copy
import json
from pathlib import Path
import re
import tempfile
import unittest

from scripts.exos_image import build_report
from scripts.exos_state import POLICY_LIMIT, SIGNING_KEY, check, check_root, parse_list, resolve
from scripts.exos_state import state_versions


CONDITIONS = """ConditionPathExists=/var/lib/tama-guest/enabled
ConditionPathExists=/var/lib/exos-seed/seed.json
"""
POLICY = '{"format":"exos-policy/1"}'
MEMBER = f"[Unit]\nPartOf=tama-exos.target\n{CONDITIONS}"
STATEFUL = f"{MEMBER}Requires=tama-exos-state.service\nAfter=tama-storage.service tama-exos-state.service\n"
STEP = f"""{MEMBER}After=tama-storage.service
Requires=tama-storage.service

[Service]
TimeoutStopSec=20s
ExecStart=/bin/sh /usr/local/libexec/tama-storage.sh exos
RemainAfterExit=true
Type=oneshot
"""
UNITS = {
    "tama-exos-state.service": STEP,
    "exos-checkpoint-key.service": f"""{STATEFUL}AssertPathIsMountPoint=/var/lib/tama-exos
Before=exos.service

[Service]
ExecStart=/nix/store/exos/bin/exos eval
TimeoutStopSec=20s
ReadWritePaths=-/var/lib/tama-exos
""",
    "exos.service": f"""{STATEFUL}AssertPathIsMountPoint=/var/lib/exos

[Service]
ExecStart=/nix/store/exos/bin/exos start
TimeoutStopSec=20s
LoadCredential=seed.json:/var/lib/exos-seed/seed.json
LoadCredential=checkpoint.der:/var/lib/tama-exos/checkpoint.der
StateDirectory=exos
Environment="EXOS_POLICY_FILE=/var/lib/exos-policy/baseline.json"
Environment="EXOS_POLICY_ISSUER=macus"
Environment="EXOS_POLICY_MODE=baseline"
""",
    "exos-test.service": f"""{STATEFUL}AssertPathIsMountPoint=/var/lib/exos-test

[Service]
ExecStart=/nix/store/exos-test-start
TimeoutStopSec=20s
StateDirectory=exos-test
""",
    "exos-router.service": f"{MEMBER}After=tama-storage.service\n\n[Service]\nExecStart=/nix/store/caddy run\nTimeoutStopSec=20s\n",
    "exos-incus-listener.service": f"""{MEMBER}Requires=tama-exos-state.service
After=tama-storage.service tama-exos-state.service tama-bridge.service incus.service
Requisite=tama-bridge.service

[Service]
ExecStart=/nix/store/exos-incus-listener-start
TimeoutStopSec=20s
Environment="ADDRESS=[::1]:18443"
""",
    "exos-incus-access.service": f"""{STATEFUL}After=tama-bridge.service incus.service exos-incus-listener.service
Requisite=tama-bridge.service
AssertPathIsMountPoint=/var/lib/tama-exos

[Service]
ExecStart=/nix/store/exos-incus-access/bin/exos_incus_access start
TimeoutStopSec=20s
ReadWritePaths=/var/lib/tama-exos/incus-access
RuntimeDirectory=exos-incus-access
Environment="EXOS_INCUS_ACCESS_AUTHORITY=macus"
Environment="EXOS_INCUS_ACCESS_SOCKET=/var/lib/incus/unix.socket"
Environment="EXOS_INCUS_ACCESS_URL=https://[::1]:18443"
Environment="EXOS_SEED_FILE=/var/lib/exos-seed/seed.json"
Environment="RUNTIME_DIRECTORY=/run/exos-incus-access"
Environment="STATE_DIRECTORY=/var/lib/tama-exos/incus-access"
""",
    "exos-incus.service": f"""{STATEFUL}ConditionPathExists=/run/exos-incus-access/provider.json
AssertPathIsMountPoint=/var/lib/exos-incus

[Service]
ExecStart=/nix/store/exos-incus-start
TimeoutStopSec=20s
StateDirectory=exos-incus
LoadCredential=incus-client.crt:/run/exos-incus-access/pair/client.crt
LoadCredential=incus-client.key:/run/exos-incus-access/pair/client.key
LoadCredential=incus.json:/run/exos-incus-access/provider.json
Environment="EXOS_PROVIDER_TARGET=local"
""",
    "exos-incus-follow.service": f"""{MEMBER}After=tama-storage.service

[Service]
ExecStart=/nix/store/exos-incus-follow-start
TimeoutStopSec=20s
""",
    "exos-incus-follow.path": "[Path]\nPathExists=/run/exos-incus-access/changed\n",
    "tama-exos.target": "[Unit]\n",
    "tama-storage.service": "[Unit]\nBefore=incus.socket incus.service tama-bridge.service\n",
    "tama-bridge.service": "[Unit]\nAfter=tama-storage.service\nRequires=tama-storage.service\n",
    "incus.service": "[Unit]\nAfter=tama-storage.service\nRequires=tama-storage.service\n",
}
LINKS = {
    "tama-exos.target": (["multi-user.target"], []),
    "exos-checkpoint-key.service": ([], ["exos.service"]),
    "exos-incus-follow.service": ([], []),
    "exos-incus-follow.path": (["multi-user.target"], []),
}
LIST = "exos 449 1\nexos-incus 450 1\nexos-test 460 2\nkeys 0 1\n"
VERSIONS = {"exos": 1, "exos-incus": 1, "exos-test": 2, "keys": 1}
SYSTEM = "/nix/store/0123456789abcdfghijklmnpqrsvwxyz-nixos-system-tama-incus-26.05"


def facts():
    """What Nix evaluates for an image with one more provider."""
    return {
        "list": LIST,
        "state": {
            "exos": {"path": "/var/lib/exos", "uid": 449, "stateVersion": 1},
            "exos-incus": {"path": "/var/lib/exos-incus", "uid": 450, "stateVersion": 1},
            "exos-incus-access": {"path": "/var/lib/tama-exos/incus-access", "uid": 0, "stateVersion": 1},
            "exos-test": {"path": "/var/lib/exos-test", "uid": 460, "stateVersion": 2},
            "keys": {"path": "/var/lib/tama-exos", "uid": 0, "stateVersion": 1},
        },
        "users": {
            "exos": {"uid": 449, "gid": 449},
            "exos-incus": {"uid": 450, "gid": 450},
            "exos-router": {"uid": None, "gid": None},
            "exos-test": {"uid": 460, "gid": 460},
        },
        "units": {
            name: {"text": text, **dict(zip(("wantedBy", "requiredBy"),
                                            LINKS.get(name, (["tama-exos.target"], [])), strict=True))}
            for name, text in UNITS.items()
        },
        "tmpfiles": [
            {"path": "/run/tama-exos", "type": "d", "user": "root", "group": "root", "mode": "0755"},
            {"path": "/var/lib/exos-policy", "type": "d", "user": "root", "group": "exos", "mode": "0750"},
        ],
    }


class ListTest(unittest.TestCase):
    def test_versions(self):
        self.assertEqual(state_versions(LIST), VERSIONS)

    def test_refuses_what_macus_refuses(self):
        for text in (
            "", "exos 449 1\n", "keys 0 1\n", LIST.rstrip("\n"), LIST + "\n", LIST + "exos 451 1\n",
            "exos 449 1\nkeys 0 1\nexos-test 460 2",
            LIST.replace("keys 0", "keys 461"), LIST.replace("exos 449", "exos 0"),
            LIST.replace("460", "449"), LIST.replace("exos-test 460 2", "exos-test 460 0"),
            LIST.replace("exos-test 460 2", "exos-test 460"), LIST.replace("exos-test 460", "exos-test  460"),
            LIST.replace("exos-test", "exos-seed"), LIST.replace("exos-test", "incus"),
            LIST.replace("exos-test", "exos-" + "a" * 27),
        ):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_list(text)


class ContractTest(unittest.TestCase):
    def refused(self, message, change):
        broken = copy.deepcopy(facts())
        change(broken)
        self.assertNotEqual(broken, facts(), "the change did nothing")
        with self.assertRaisesRegex(ValueError, message):
            check(broken)

    def without(self, name, old, new=""):
        def change(broken):
            unit = broken["units"][name]
            unit["text"] = unit["text"].replace(old, new)
        return change

    def test_accepts_the_contract(self):
        self.assertEqual(check(facts()), VERSIONS)

    def test_each_unit_with_state_needs_the_step_and_its_mount(self):
        for name, path in (("exos.service", "/var/lib/exos"), ("exos-test.service", "/var/lib/exos-test"),
                           ("exos-incus.service", "/var/lib/exos-incus"),
                           ("exos-incus-access.service", "/var/lib/tama-exos"),
                           ("exos-checkpoint-key.service", "/var/lib/tama-exos")):
            with self.subTest(name=name):
                self.refused(f"{name} has state and no Requires",
                             self.without(name, "Requires=tama-exos-state.service\n"))
                self.refused(f"{name} has state and no After",
                             self.without(name, "After=tama-storage.service tama-exos-state.service",
                                          "After=tama-storage.service"))
                self.refused(f"{name} does not assert the mount of {path}",
                             self.without(name, f"AssertPathIsMountPoint={path}\n"))
                self.refused(f"{name} does not assert the mount of {path}",
                             self.without(name, f"AssertPathIsMountPoint={path}\n",
                                          "AssertPathIsMountPoint=/var/lib\n"))

    def test_each_member_waits_for_the_seed_and_follows_the_target(self):
        for name in ("tama-exos-state.service", "exos-checkpoint-key.service", "exos.service",
                     "exos-test.service", "exos-router.service", "exos-incus.service",
                     "exos-incus-access.service", "exos-incus-listener.service"):
            with self.subTest(name=name):
                self.refused(f"{name} starts without /var/lib/exos-seed",
                             self.without(name, "ConditionPathExists=/var/lib/exos-seed/seed.json\n"))
                # With the bar one of several conditions is enough.
                self.refused(f"{name} starts without /var/lib/exos-seed",
                             self.without(name, "Exists=/var/lib/exos-seed", "Exists=|/var/lib/exos-seed"))
                self.refused(f"{name} starts without /var/lib/tama-guest",
                             self.without(name, "ConditionPathExists=/var/lib/tama-guest/enabled\n"))
                self.refused(f"{name} does not restart", self.without(name, "PartOf=tama-exos.target\n"))
                self.refused(f"{name} can stop after",
                             self.without(name, "After=tama-storage.service", "After=basic.target"))
                self.refused(f"{name} can hold up", self.without(name, "TimeoutStopSec=20s\n"))
                self.refused(f"multi-user.target starts or waits for {name}",
                             lambda broken, name=name: broken["units"][name]["wantedBy"].append("multi-user.target"))
                self.refused(f"nothing starts {name}",
                             lambda broken, name=name: broken["units"][name].update(wantedBy=[], requiredBy=[]))

    def test_a_service_of_a_path_unit(self):
        name = "exos-incus-follow.service"
        self.refused(f"{name} starts without", self.without(name, "ConditionPathExists=/var/lib/exos-seed/seed.json\n"))
        self.refused(f"{name} can stop after", self.without(name, "After=tama-storage.service\n"))
        self.refused(f"nothing starts {name}",
                     lambda broken: broken["units"]["exos-incus-follow.path"].update(wantedBy=[]))
        self.refused(f"nothing starts {name}", lambda broken: broken["units"].pop("exos-incus-follow.path"))

    def test_step_and_target(self):
        name = "tama-exos-state.service"
        self.refused("missing", lambda broken: broken["units"].pop(name))
        self.refused("missing", lambda broken: broken["units"].pop("tama-exos.target"))
        self.refused("does not start", lambda broken: broken["units"]["tama-exos.target"].update(wantedBy=[]))
        self.refused("does not run the storage script", self.without(name, "tama-storage.sh exos", "tama-storage.sh"))
        self.refused("must stay active", self.without(name, "RemainAfterExit=true\n"))
        self.refused("must leave the pool", self.without(name, "Type=oneshot", "Type=oneshot\nExecStop=/bin/true"))
        self.refused("does not require", self.without(name, "Requires=tama-storage.service\n"))

    def test_seed_key_and_router_are_on(self):
        for name in ("exos.service", "exos-checkpoint-key.service", "exos-router.service"):
            self.refused(f"{name} is missing", lambda broken, name=name: broken["units"].pop(name))
            self.refused(f"{name} runs nothing", self.without(name, "ExecStart=", "Description="))
        self.refused("does not get the seed",
                     self.without("exos.service", "LoadCredential=seed.json:/var/lib/exos-seed/seed.json\n"))
        self.refused("does not get the signing key",
                     self.without("exos.service",
                                  "LoadCredential=checkpoint.der:/var/lib/tama-exos/checkpoint.der\n"))

    def test_incus_storage_and_bridge_do_not_depend_on_exos(self):
        for name in ("incus.service", "tama-storage.service", "tama-bridge.service"):
            for key in ("Requires", "Wants", "After", "BindsTo"):
                for other in ("tama-exos-state.service", "exos.service", "tama-exos.target"):
                    with self.subTest(name=name, key=key, other=other):
                        self.refused(f"{name} depends on {other}",
                                     self.without(name, "[Unit]\n", f"[Unit]\n{key}={other}\n"))
        self.refused("incus.service starts or waits for exos.service",
                     self.without("exos.service", "[Unit]\n", "[Unit]\nBefore=incus.service\n"))

    def test_list_has_every_unit_with_state(self):
        def unlisted(broken):
            broken["list"] = LIST.replace("exos-test 460 2\n", "")
            del broken["state"]["exos-test"]
        self.refused("exos-test.service: /var/lib/exos-test is missing in the list", unlisted)
        self.refused("no unit has the state of exos-test", lambda broken: broken["units"].pop("exos-test.service"))
        self.refused("keys is missing", lambda broken: broken.update(list=LIST.replace("keys 0 1\n", "")))
        self.refused("exos is missing", lambda broken: broken.update(list=LIST.replace("exos 449 1\n", "")))

    def test_list_has_the_fixed_numbers_and_the_versions_of_the_packages(self):
        self.refused("differs from the enabled", lambda broken: broken.update(list=LIST.replace("test 460 2", "test 460 1")))
        self.refused("differs from the enabled", lambda broken: broken.update(list=LIST.replace("exos 449", "exos 451")))
        self.refused("differs from the enabled", lambda broken: broken["state"]["exos"].update(stateVersion=None))
        for key in ("uid", "gid"):
            for name in ("exos", "exos-test"):
                self.refused(f"user and group of {name}",
                             lambda broken, name=name, key=key: broken["users"][name].update({key: 470}))
        self.refused("is not at", lambda broken: broken["state"]["keys"].update(path="/var/lib/exos-key"))

    def test_the_dataset_of_the_key_has_the_versions_of_both_formats(self):
        for name in ("keys", "exos-incus-access"):
            with self.subTest(name=name):
                changed = facts()
                changed["state"][name]["stateVersion"] = 2
                with self.assertRaisesRegex(ValueError, "differs from the enabled"):
                    check(changed)
                changed["list"] = LIST.replace("keys 0 1", "keys 0 2")
                self.assertEqual(check(changed)["keys"], 2)
        self.refused("states no version",
                     lambda broken: broken["state"]["exos-incus-access"].update(stateVersion=None))

    def test_image_without_a_part_of_the_access_to_incus(self):
        for name in ("exos-incus-access", "exos-incus-listener", "exos-incus-follow"):
            self.refused(f"{name}.service is missing",
                         lambda broken, name=name: broken["units"].pop(f"{name}.service"))
        self.refused("is not enabled", lambda broken: broken["state"].pop("exos-incus-access"))

        def without_provider(broken):
            broken["list"] = LIST.replace("exos-incus 450 1\n", "")
            del broken["state"]["exos-incus"], broken["units"]["exos-incus.service"]
        self.refused("exos-incus.service is missing", without_provider)

    def test_incus_listens_where_the_mac_cannot_reach_it(self):
        for address in ("127.0.0.1:18443", "127.0.0.2:18443", "0.0.0.0:18443", "[::]:18443", "[::1]:8443"):
            with self.subTest(address=address):
                self.refused(re.escape("does not have EXOS_INCUS_ACCESS_URL=https://[::1]:18443"),
                             self.without("exos-incus-access.service", "[::1]:18443", address))
                self.refused(re.escape("does not have ADDRESS=[::1]:18443"),
                             self.without("exos-incus-listener.service", "[::1]:18443", address))

    def test_settings_of_the_access_program(self):
        name = "exos-incus-access.service"
        for old, new in (("AUTHORITY=macus", "AUTHORITY=opsmaru"), ("SOCKET=/var/lib/incus/", "SOCKET=/run/"),
                         ("SEED_FILE=/var/lib/exos-seed/", "SEED_FILE=/srv/"),
                         ("STATE_DIRECTORY=/var/lib/tama-exos/incus-access", "STATE_DIRECTORY=/var/lib/exos-incus-access"),
                         ("RUNTIME_DIRECTORY=/run/exos-incus-access", "RUNTIME_DIRECTORY=/run/exos")):
            with self.subTest(old=old):
                self.refused(f"{name} does not have ", self.without(name, old, new))
        for change in ({"path": "/var/lib/exos-incus-access"}, {"uid": 450}):
            self.refused("certificate for Incus is not in",
                         lambda broken, change=change: broken["state"]["exos-incus-access"].update(change))

    def test_only_the_guard_starts_incus(self):
        for name in ("exos-incus-access.service", "exos-incus-listener.service"):
            self.refused(f"{name} has no Requisite", self.without(name, "Requisite=tama-bridge.service\n"))
            self.refused(f"{name} has no After",
                         self.without(name, "tama-bridge.service incus.service", "incus.service"))
        self.refused("does not wait for exos-incus-listener.service",
                     self.without("exos-incus-access.service", " exos-incus-listener.service"))

    def test_provider_of_incus_needs_its_certificate(self):
        name = "exos-incus.service"
        self.refused("starts without a certificate",
                     self.without(name, "ConditionPathExists=/run/exos-incus-access/provider.json\n"))
        for line in ("incus.json:/run/exos-incus-access/provider.json",
                     "incus-client.crt:/run/exos-incus-access/pair/client.crt",
                     "incus-client.key:/run/exos-incus-access/pair/client.key"):
            self.refused("does not get its certificate", self.without(name, f"LoadCredential={line}\n"))
        self.refused("does not have EXOS_PROVIDER_TARGET=local", self.without(name, "TARGET=local", "TARGET=other"))
        self.refused("nothing tells", self.without("exos-incus-follow.path", "/changed", "/provider.json"))

    def test_exos_takes_the_baseline_of_macus(self):
        for name, value, other in (("MODE", "baseline", "standalone"), ("ISSUER", "macus", "opsmaru"),
                                   ("FILE", "/var/lib/exos-policy/baseline.json", "/srv/baseline.json")):
            with self.subTest(name=name):
                line = f'Environment="EXOS_POLICY_{name}={value}"\n'
                self.refused(f"does not have EXOS_POLICY_{name}={value}", self.without("exos.service", line))
                self.refused(f"does not have EXOS_POLICY_{name}={value}",
                             self.without("exos.service", line, line.replace(value, other)))

    def test_only_root_can_write_the_policy_directory(self):
        message = "is not made for root and the group exos alone"
        self.refused(message, lambda broken: broken["tmpfiles"].pop())
        for change in ({"path": "/var/lib/exos-other"}, {"type": "D"}, {"user": "exos"}, {"group": "root"},
                       {"mode": "0770"}, {"mode": "0755"}):
            with self.subTest(change=change):
                self.refused(message, lambda broken, change=change: broken["tmpfiles"][-1].update(change))
        # Such a rule would bring a baseline with the image.
        self.refused(message, lambda broken: broken["tmpfiles"].append(
            {"path": "/var/lib/exos-policy/baseline.json", "type": "C", "user": "root", "group": "exos",
             "mode": "0640"}))


class RootTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "root"
        # As NixOS has it: the system links to the store directory of /etc, and that to the file.
        etc = self.root / "nix/store/1-etc/etc"
        etc.mkdir(parents=True)
        (self.root / SYSTEM.lstrip("/")).mkdir()
        (self.root / SYSTEM.lstrip("/") / "etc").symlink_to("/nix/store/1-etc/etc")
        self.file = self.root / "nix/store/2-macus-exos-state"
        self.file.write_text(LIST)
        (etc / "macus-exos-state").symlink_to("../../2-macus-exos-state")
        (self.root / "var/lib/incus").mkdir(parents=True)

    def refused(self, message):
        with self.assertRaisesRegex(ValueError, message):
            check_root(self.root, SYSTEM, LIST)

    def test_accepts_the_evaluated_list(self):
        check_root(self.root, SYSTEM, LIST)

    def test_list_differs_or_is_missing(self):
        self.file.write_text(LIST.replace("449", "448"))
        self.refused("differs")
        self.file.unlink()
        self.refused("missing in the image")

    def test_a_signing_key_under_any_name(self):
        path = self.root / "nix/store/3-innocent"
        path.write_bytes(SIGNING_KEY + bytes(32))
        self.refused("signing key in the image: nix/store/3-innocent")
        # Another file of that size is none.
        path.write_bytes(bytes(54))
        check_root(self.root, SYSTEM, LIST)

    def test_a_policy_under_any_name(self):
        path = self.root / "nix/store/3-innocent"
        for text in ('{"format":"exos-policy/1","kind":"baseline"}', '\n { "kind": "owner_grants",'
                     + " " * 100 + '"format": "exos-policy/1" }', '{"format":"exos-policy/2"}',
                     # The search first looks at 64 bytes, and whitespace can fill them.
                     " " * 63 + POLICY, " " * 64 + POLICY, " \t\r\n" * 50_000 + POLICY,
                     " " * (POLICY_LIMIT - len(POLICY)) + POLICY,
                     # exOS accepts escapes also in names.
                     '{"\\u0066ormat":"\\u0065xos-policy\\/1"}'):
            with self.subTest(text=text):
                path.write_text(text)
                self.refused("exOS policy in the image: nix/store/3-innocent")
        # Code and documents that only name the format are none, and exOS reads no larger file.
        for text in ("", "{", '{"a":' * 50_000, "[]", '{"format":1}', '{"format":"exos-policy-report/1"}',
                     'format = "exos-policy/1"', '{"text":"exos-policy/1"}',
                     POLICY + " " * POLICY_LIMIT, " " * 64, " \t\r\n" * 50_000,
                     *(" " * 1000 + value for value in ("[]", "1", "null", '"exos-policy/1"', f"[{POLICY}]", "text"))):
            with self.subTest(text=text[:40], end=text[-40:]):
                path.write_text(text)
                check_root(self.root, SYSTEM, LIST)

    def test_state_and_scripts(self):
        for path in ("var/lib/exos", "var/lib/exos-seed", "var/lib/exos-incus", "var/lib/tama-exos",
                     "var/lib/exos-policy", "usr/local/libexec"):
            with self.subTest(path=path):
                (self.root / path).mkdir(parents=True)
                self.refused("exOS state|guest scripts")
                (self.root / path).rmdir()
        (self.root / "nix/store/4-scripts").mkdir()
        script = self.root / "nix/store/4-scripts/tama-storage.sh"
        script.write_text("#!/bin/sh\n")
        self.refused("guest script in the image")

    def test_links_never_leave_the_root(self):
        (self.root / "up").symlink_to("../../../../etc")
        self.assertEqual(resolve(self.root, "/up/passwd"), self.root / "etc/passwd")
        (self.root / "loop").symlink_to("/loop")
        with self.assertRaises(ValueError):
            resolve(self.root, "/loop")


class ReportTest(unittest.TestCase):
    def test_report_has_the_state_versions(self):
        fields = {"appliance_id": "exos-26.05-lts-6", "channel": "lts", "nixos_release": "26.05",
                  "system_path": SYSTEM, "closure_sha256": "0" * 64, "kernel_release": "6.18.65"}
        report = build_report(fields, {"zfs": "2.4.4", "incus": "7.0.1"}, check(facts()),
                              "upmaru/macus-appliance", "0" * 40, "https://example.com/run")
        self.assertEqual(json.loads(json.dumps(report))["exos_state_versions"], VERSIONS)
        # The guest scripts of Macus are in no image, so their commit is not an input of one.
        self.assertEqual(set(report["inputs"]), {"exos", "nixpkgs"})


if __name__ == "__main__":
    unittest.main()
