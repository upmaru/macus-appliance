{ pkgs, modules, exos, macus }:

# The exOS units of the image with a second disk, real ZFS and the guest scripts of a pinned
# Macus commit. It runs on x86-64 without the image's own boot disk, so it is no evidence
# about booting an image, Virtualization.framework or the hardware.
let
  inherit (pkgs) lib;

  python = "${pkgs.python3}/bin/python3";
  openssl = "${pkgs.openssl}/bin/openssl";
  sqlite = "${pkgs.sqlite}/bin/sqlite3 -readonly";
  helper = "${python} -B ${./guest_helper.py}";
  ask = "${python} -I ${exos}/nix/tests/provider/ask.py /run/exos-providers/exos-incus/http.sock";
  curl = "${pkgs.curl}/bin/curl -sk --max-time 5";
  router = "${python} -B ${exos}/nix/tests/router_client.py ${openssl} /tmp/shared/key.pem /run/exos-router/router.sock";

  # The names that the scripts have in the seed.
  scripts = pkgs.runCommand "macus-guest-scripts" { } ''
    mkdir "$out"
    for name in bootstrap.sh bridge.py incus-guard.sh storage.sh verify-appliance-image.sh; do
      install -m 0755 "${macus}/Integration/guest/$name" "$out/tama-$name"
    done
  '';

  # The Mac's side of the seed: a gateway that signs requests, and a reader of the journal.
  seed = pkgs.writeShellScript "make-seed" ''
    set -euo pipefail
    umask 077
    cd /tmp/shared
    ${openssl} genpkey -algorithm ML-DSA-65 -out key.pem
    encode() { base64 -w0 | tr '+/' '-_' | tr -d '='; }
    public=$(${openssl} pkey -in key.pem -pubout -outform DER | tail -c 1952 | encode)
    reader=$(for part in ML-KEM-768:1184 X25519:32; do
      ${openssl} genpkey -algorithm "''${part%:*}" | ${openssl} pkey -pubout -outform DER | tail -c "''${part#*:}"
    done | encode)
    ${pkgs.jq}/bin/jq -n --arg key "$public" --arg reader "$reader" '{
      version: 1, host_id: "exos-test", domain: "macus.internal", targets: ["exos-test", "local"],
      reader: {alg: "X-Wing", public_key: $reader},
      gateways: [{id: "macus", keys: [{key_id: "k1", public_key: $key}]}]
    }' > seed.json
  '';

  package = (pkgs.callPackage "${exos}/nix/tests/provider/package.nix" { }).overrideAttrs (old: {
    passthru = (old.passthru or { }) // { stateVersion = 1; };
  });
  provider = label: {
    enable = true;
    inherit package label;
    executable = "${package}/bin/exos_test";
    target = "local";
  };
  numbers = { exos-test = 460; exos-more = 461; };

  configured = settings: (import (pkgs.path + "/nixos/lib/eval-config.nix") {
    system = null;
    modules = modules ++ [ { nixpkgs.pkgs = pkgs; } ] ++ settings;
  }).config;
  # The messages of the image's own assertions that fail with these settings.
  refusals = settings: map (a: a.message)
    (lib.filter (a: !a.assertion && lib.hasPrefix "macus.exosState" a.message)
      (configured settings).assertions);
  one = {
    macus.exosState.numbers.exos-test = 460;
    services.exos.providers.exos-test = provider null;
  };

  root = {
    imports = modules;

    # The test driver has a shell on hvc0.
    exos.vzGuest.console = "ttyS0";
    systemd.services.tama-bootstrap.environment.TAMA_CONSOLE = "/dev/ttyS0";
    systemd.services.tama-bridge.environment.TAMA_CONSOLE = "/dev/ttyS0";
    # The root disk of the test has no partitions.
    boot.growPartition = lib.mkForce false;

    macus.exosState = { inherit numbers; };
    services.exos.providers.exos-test = provider "docker";

    virtualisation = {
      cores = 2;
      # The storage script wants at least 3.5 GiB for ZFS.
      memorySize = 4096;
      diskSize = 4096;
      vlans = [ ];
      # /dev/vdb of both roots. QEMU locks it, so only one of them can run.
      qemu.drives = lib.mkAfter [ {
        name = "data";
        file = ''"$SHARED_DIR"/data.raw'';
        driveExtraOpts.format = "raw";
      } ];
    };
  };
in
assert refusals [ ] == [ ];
assert refusals [ one ] == [ ];
assert refusals [ one { macus.exosState.numbers = lib.mkForce { exos = 449; exos-incus = 450; }; } ]
  == [ "macus.exosState: exos-test has no fixed number. Add one to nix/exos-numbers.nix." ];
assert refusals [ one { macus.exosState.numbers.exos-test = lib.mkForce 449; } ]
  == [ "macus.exosState.numbers: two names have the same number." ];
assert refusals [ one {
  services.exos.providers.exos-test.package = lib.mkForce (package.overrideAttrs { passthru = { }; });
} ] == [ "macus.exosState: the package of exos-test states no state version." ];
assert refusals [ { services.exos.incusAccess.stateDirectory = lib.mkForce "/var/lib/exos-incus-access"; } ]
  == [ "macus.exosState: the certificate for Incus is not in /var/lib/tama-exos/incus-access." ];
assert refusals [ { networking.enableIPv6 = lib.mkForce false; } ]
  == [ "macus.exosState: Incus listens for exOS at [::1]:18443, which needs IPv6." ];
# An earlier image has to refuse a later format of the certificate, which is in the dataset of the key.
assert (configured [ {
  services.exos.incusAccess.package =
    (pkgs.callPackage "${exos}/nix/exos-incus-access.nix" { }).overrideAttrs { passthru.stateVersion = 3; };
} ]).environment.etc."macus-exos-state".text == "exos 449 1\nexos-incus 450 1\nkeys 0 3\n";

pkgs.testers.runNixOSTest {
  name = "exos-state";

  nodes.first = root;

  # What an upgrade could bring: another provider, and other users that take the numbers
  # NixOS would have given to exOS.
  nodes.second = {
    imports = [ root ];
    services.exos.providers.exos-more = provider null;
    users.users = lib.genAttrs (map (n: "added-${toString n}") (lib.range 1 5)) (_: {
      isSystemUser = true;
      group = "nogroup";
    });
  };

  testScript = { nodes, ... }: ''
    import base64
    import hashlib
    import json
    import re
    import shlex
    import time

    state = ["exos", "keys", "exos-incus", "exos-test"]
    paths = {name: f"/var/lib/{name}" for name in state} | {"keys": "/var/lib/tama-exos"}
    versions = {"exos": 1, "exos-incus": 1, "exos-test": 1, "keys": 1}
    step = "tama-exos-state.service"
    key_step = "exos-checkpoint-key.service"
    listener = "exos-incus-listener.service"
    program = "exos-incus-access.service"
    # Without the provider for Incus, which runs only while there is a certificate for it.
    units = [step, key_step, listener, program, "exos.service", "exos-router.service", "exos-test.service"]
    provider = "exos-incus.service"
    address = "[::1]:18443"
    certificate_directory = "/run/exos-incus-access"
    private_key = "/var/lib/tama-exos/checkpoint.der"
    policy_directory = "/var/lib/exos-policy"

    def show(root, unit, name):
        return root.succeed(f"systemctl show -P {name} {unit}").strip()

    def active(root):
        return [unit for unit in units if show(root, unit, "ActiveState") == "active"]

    def helper(root, action):
        return json.loads(root.succeed(f"${helper} {action}").splitlines()[-1])

    def restart(root):
        """Also where exOS stays off, which the helper would report as a failure."""
        root.execute(f"systemctl reset-failed {step} 'exos*.service'")
        root.succeed("systemctl restart tama-exos.target")

    def send(root, **request):
        return json.loads(root.succeed(f"${router} {shlex.quote(json.dumps(request))}"))

    def ready(root):
        return send(root, host="localhost", path="/ready", signed=False)["status"]

    def wait_until_ready(root):
        for _ in range(120):
            if show(root, "exos-router.service", "ActiveState") == "active" and ready(root) == 200:
                return
            root.sleep(1)
        raise Exception("exOS never became ready")

    def journal(root, what="count(*)"):
        return int(root.succeed(f"${sqlite} /var/lib/exos/exos.db 'SELECT {what} FROM journal_entries'"))

    def use(root):
        """A signed request through router, core and provider, which core and provider write down."""
        root.wait_until_succeeds("test -S /run/exos-providers/exos-test/http.sock")
        before = journal(root, "max(sequence)")
        requests = "wc -l < /var/lib/exos-test/requests"
        count = int(root.succeed(f"test ! -e /var/lib/exos-test/requests && echo 0 || {requests}"))
        # The provider refuses changes until core has sent it the reader key.
        for _ in range(60):
            answer = send(root, host="docker.macus.internal", path="/containers/create", method="POST", body="{}")
            if answer["status"] == 200:
                break
            root.sleep(1)
        t.assertEqual(answer["status"], 200, answer)
        t.assertGreater(journal(root, "max(sequence)"), before)
        t.assertGreater(int(root.succeed(requests)), count)

    def write_baseline(revision):
        """Its path and hash. It has every field that Macus writes, so an exOS that is too old
        for one of them refuses it."""
        owner = ["macus:owner"]
        agents = {
            "principals": [],
            "new_principals": [{"gateway": "macus", "prefix": "agent:"}],
            "targets": ["exos-test"],
            "namespaces": ["agents"],
        }
        size = {"memory_bytes": 3 * 1024**3, "disk_bytes": 24 * 1024**3}
        create = ["incus_instance_create"]
        document = {
            "format": "exos-policy/1", "kind": "baseline", "issuer": "macus", "target": "exos-test",
            "revision": revision, "owners": owner,
            "capacity": [{
                "target": "exos-test", **size,
                "keep_free_memory_bytes": 512 * 1024**2, "keep_free_disk_bytes": 4 * 1024**3,
            }],
            "grants": [
                {**agents, "id": "reads", "operations": ["incus_instance_list"], "approval": "restricted"},
                {
                    **agents, "id": "creates", "operations": create, "approval": "always",
                    "limits": {"cpu": 4, **size}, "images": ["0" * 64], "image_remotes": ["local"],
                    "instance_types": ["container"], "profiles": ["default"], "networks": ["incusbr0"],
                    "device_types": ["disk", "nic"], "config_keys": ["limits.cpu", "limits.memory"],
                },
            ],
            "approvers": [
                {"principals": owner, "targets": ["exos-test"], "operations": create, "namespaces": ["agents"]}
            ],
            "operator_readers": [{"principals": owner, "targets": ["exos-test"]}],
        }
        data = json.dumps(document).encode()
        name = f"baseline-{revision}.json"
        (first.shared_dir / name).write_bytes(data)
        return f"/tmp/shared/{name}", hashlib.sha256(data).hexdigest()

    def wait_for_policy(root, state, sha256, revision):
        """Until exOS says this about its file. It looks at it every five seconds."""
        document = {"state": state, "reason": None, "sha256": sha256}
        for _ in range(60):
            report = helper(root, "policy")["report"]
            if report and report["document"] == document:
                t.assertEqual((report["mode"], report["target"]), ("baseline", "exos-test"))
                t.assertEqual(report["active"] and report["active"]["revision"], revision)
                return
            root.sleep(1)
        raise Exception(f"exOS never reported {document}, but {helper(root, 'policy')}")

    def policy_files(root):
        """The directory and everything in it, with owner, group and mode."""
        return root.succeed(f"find {policy_directory} -printf '%P %U:%g %m\\n' | sort").splitlines()

    def give_list(root, *projects):
        """Signs the list of agent projects as the Mac does, and lets the helper hand it over."""
        claims = {
            "format": "exos-incus-access/1", "issuer": "macus", "target": "exos-test",
            "issued_at": time.time_ns() // 1_000_000, "start": helper(root, "access")["start"],
            "revision": 1, "generation": 1, "projects": projects, "revoked": [],
        }
        payload = json.dumps(claims, sort_keys=True, separators=(",", ":")).encode()
        shared = first.shared_dir
        (shared / "message").write_bytes(b"exos-incus-access/1\0" + payload)
        root.succeed(
            "${openssl} pkeyutl -sign -rawin -inkey /tmp/shared/key.pem"
            " -in /tmp/shared/message -out /tmp/shared/signature"
        )
        parts = [base64.urlsafe_b64encode(part).rstrip(b"=") for part in
                 (payload, (shared / "signature").read_bytes())]
        (shared / "list").write_bytes(b".".join([b"v1", *parts]))
        answer = helper(root, "access /tmp/shared/list")
        t.assertEqual(answer["code"], 200, answer)

    def wait_for_access(root, state, reason=None):
        """Until the program reports this. It compares itself with Incus once a minute."""
        for _ in range(120):
            report = helper(root, "access")
            if (report["state"], report.get("reason")) == (state, reason):
                return report
            root.sleep(1)
        raise Exception(f"expected {state} and {reason}, but {report}")

    def trusted(root):
        """The projects of each certificate that Incus accepts, and whether it is limited to them."""
        listed = json.loads(root.succeed("incus config trust list --format json"))
        return {entry["fingerprint"]: (entry["restricted"], entry["projects"] or []) for entry in listed}

    def incus_address(root):
        return root.succeed("incus config get core.https_address").strip()

    def instances(root, project):
        """Reads the instances of a project through the provider, as exOS would."""
        body = json.dumps({
            "provider": "exos-incus", "target": "local", "generation": "1",
            "operation_id": "incus_instance_list", "contract_version": "1", "input": {"project": project},
        })
        return json.loads(root.succeed(f"runuser -u exos -- ${ask} /provider/reads {shlex.quote(body)}"))

    def without_list(root, fingerprint):
        """What exOS has in Incus after a start of the appliance, before the Mac has sent its list."""
        report = wait_for_access(root, "waiting")
        t.assertEqual((report["certificate"]["fingerprint"], report["projects"]), (fingerprint, []))
        root.wait_until_succeeds(
            "incus config trust list --format json | ${pkgs.jq}/bin/jq -e 'all(.projects == [] or .projects == null)'",
            timeout=60,
        )
        t.assertEqual(trusted(root), {fingerprint: (True, [])})
        # The provider has its certificate again and can read nothing with it.
        root.wait_until_succeeds("test -S /run/exos-providers/exos-incus/http.sock", timeout=60)
        for project in ["agents", "closed", "open", "default"]:
            t.assertIn("error", instances(root, project))

    def provider_works(root, fingerprint):
        """In the one project that is on the list and restricted, with this certificate."""
        report = wait_for_access(root, "ready")
        t.assertEqual(report["certificate"]["fingerprint"], fingerprint)
        t.assertEqual(report["projects"], ["agents"])
        t.assertEqual(report["skipped"], [{"project": "open", "reason": "unrestricted"}])
        t.assertEqual(trusted(root), {fingerprint: (True, ["agents"])})
        root.wait_until_succeeds(
            f"${openssl} x509 -in /run/credentials/{provider}/incus-client.crt -outform DER"
            f" | sha256sum | grep ^{fingerprint}",
            timeout=60,
        )
        # The provider checks that the certificate of Incus names this address.
        given = json.loads(root.succeed(f"cat /run/credentials/{provider}/incus.json"))
        t.assertEqual(given["url"], f"https://{address}")
        root.wait_until_succeeds("test -S /run/exos-providers/exos-incus/http.sock", timeout=60)
        # exOS itself has checked the provider and offers its operations.
        root.wait_until_succeeds("journalctl -b -u exos.service | grep 'Provider exos-incus is active'", timeout=60)
        answer = instances(root, "agents")
        t.assertEqual(answer.get("result", {}).get("count"), 0, answer)
        # `closed` is restricted and not on the list. `open` is on the list and not restricted.
        for project in ["closed", "open", "default"]:
            t.assertIn("error", instances(root, project))
        pair = f"{certificate_directory}/pair"
        for project in ["agents", "closed", "open", "default"]:
            code = root.succeed(
                f"${curl} --cert {pair}/client.crt --key {pair}/client.key -o /dev/null -w '%{{http_code}}'"
                f" https://{address}/1.0/projects/{project}"
            )
            t.assertIn(code, ["200"] if project == "agents" else ["403", "404"], project)

    def digest(root):
        return root.succeed(f"sha256sum < {private_key}").split()[0]

    def incus_works(root):
        root.succeed("incus query /1.0/storage-pools/default | grep -q tama-data/workloads")
        t.assertEqual(show(root, "tama-bridge.service", "ActiveState"), "active")

    def provision(root, record, adopt=None):
        """What the seed of Macus writes to a new root, and its bootstrap."""
        root.wait_for_unit("multi-user.target")
        with subtest("The image brings no script of Macus, and starts nothing without them"):
            root.fail("test -e /usr/local/libexec")
            t.assertEqual(active(root), [])
        root.succeed(
            "install -D -m 0755 -t /usr/local/libexec ${scripts}/*",
            f"install -m 0644 {record}/record /etc/macus-appliance-image",
            f"install -m 0644 {record}/record /etc/macus-appliance-expected",
            f"install -m 0644 {record}/kernel /etc/tama-zfs-qualified-kernel",
        )
        if adopt:
            root.succeed(
                "install -d -m 0700 /etc/tama-storage && "
                f"printf 'pool_guid=%s\\nlayout=zfs-v1\\n' {adopt} > /etc/tama-storage/adopt"
            )
        root.succeed("systemctl start tama-bootstrap.service", timeout=600)
        incus_works(root)

    def on_root(root, path):
        """What lies where a dataset is not mounted. ZFS may have removed the directory too."""
        root.fail(f"findmnt {path}")
        return root.succeed(f"ls -A {path} 2>/dev/null || true")

    def halt(root):
        # For the target alone, systemctl would not wait until its units have stopped.
        root.succeed(f"systemctl stop tama-exos.target {step} 'exos*.service'")
        t.assertEqual(active(root), [])

    def unmount(root, *names):
        halt(root)
        for name in names:
            root.succeed(f"zfs unmount tama-data/exos/{name}")

    def stop(root):
        """Shuts down with exOS running. The next start of this root can check the export."""
        t.assertEqual(active(root), units)
        root.succeed(": > /var/log/tama-storage.log")
        root.shutdown()

    def check_stop(root):
        log = root.succeed("cat /var/log/tama-storage.log")
        t.assertIn("TAMA_ZFS_EXPORT_OK", log)
        # Nothing of exOS was left for the storage script to kill.
        t.assertIsNone(re.search(r"TAMA_STORAGE_HOLDER [0-9]+ .*(exos|beam|caddy)", log), log)

    with (first.shared_dir / "data.raw").open("wb") as data:
        data.truncate(6 * 1024**3)

    first.start()
    provision(first, "${nodes.first.system.build.macusRecord}")
    first.succeed("${seed}")
    incus = show(first, "incus.service", "MainPID")

    with subtest("Without a seed nothing of exOS starts or leaves a trace"):
        t.assertEqual(show(first, "tama-exos.target", "ActiveState"), "active")
        restart(first)
        t.assertEqual(active(first), [])
        for unit in [*units, provider]:
            t.assertEqual(show(first, unit, "ConditionResult"), "no", unit)
        t.assertEqual(helper(first, "access"), {"state": "waiting"})
        t.assertEqual((incus_address(first), trusted(first)), ("", {}))
        found = first.succeed("ls -d /var/lib/exos* /var/lib/tama-exos /run/tama-exos-state 2>/dev/null || true")
        t.assertEqual(found.split(), [policy_directory])
        t.assertEqual(policy_files(first), [" 0:exos 750"])
        t.assertEqual(helper(first, "policy"), {"state": "missing", "sha256": None, "report": None})
        first.fail("zfs list tama-data/exos")
        t.assertEqual(helper(first, "health")["state"], "absent")

    with subtest("A pool without room refuses exOS, and it starts once there is room"):
        available = int(first.succeed("zfs get -Hpo value available tama-data"))
        first.succeed(f"zfs create -o mountpoint=none -o reservation={available - 1024**3} tama-data/filler")
        health = helper(first, "seed /tmp/shared/seed.json")
        t.assertEqual((health["state"], health["reason"]), ("refused", "no_space"))
        t.assertEqual(active(first), ["exos-router.service"])
        t.assertEqual(ready(first), 503)
        first.fail("zfs list tama-data/exos")
        incus_works(first)
        first.succeed("zfs destroy tama-data/filler")
        t.assertEqual(helper(first, "retry")["state"], "ready")
        wait_until_ready(first)

    with subtest("Each service has its own dataset, and Incus did not notice"):
        t.assertEqual(active(first), units)
        health = helper(first, "health")
        t.assertEqual(health["image_versions"], versions)
        t.assertEqual(health["state_versions"], health["image_versions"])
        t.assertEqual(health["checkpoint_key"]["state"], "present")
        owners = {
            "exos": "exos:exos 449:449", "keys": "root:root 0:0",
            "exos-incus": "exos-incus:exos-incus 450:450", "exos-test": "exos-test:exos-test 460:460",
        }
        for name, path in paths.items():
            t.assertEqual(first.succeed(f"findmnt -no SOURCE {path}").strip(), f"tama-data/exos/{name}")
            t.assertEqual(first.succeed(f"stat -c '%U:%G %u:%g %a' {path}").strip(), f"{owners[name]} 700")
        t.assertEqual(first.succeed(f"stat -c '%U %a %s' {private_key}").strip(), "root 400 54")
        t.assertEqual(show(first, "incus.service", "MainPID"), incus)
        # All of this without a baseline.
        wait_for_policy(first, "missing", None, None)
        use(first)
        key = digest(first)

    with subtest("exOS takes a baseline while it runs, and cannot change it"):
        process = show(first, "exos.service", "MainPID")
        baseline, sha256 = write_baseline(1)
        answer = helper(first, f"policy {baseline}")
        t.assertEqual((answer["state"], answer["sha256"]), ("installed", sha256))
        wait_for_policy(first, "active", sha256, 1)
        t.assertEqual(policy_files(first), [" 0:exos 750", "baseline.json 0:exos 640"])
        first.succeed(f"runuser -u exos -- cat {policy_directory}/baseline.json | cmp - {baseline}")
        for command in ["tee -a {}/baseline.json", "touch {}/other", "rm -f {}/baseline.json"]:
            first.fail(f"runuser -u exos -- {command.format(policy_directory)} < /dev/null")
        # Another account cannot even read it.
        first.fail(f"runuser -u nobody -- cat {policy_directory}/baseline.json")
        t.assertEqual(show(first, "exos.service", "MainPID"), process)
        use(first)

    with subtest("Incus listens for exOS at one address, which nothing outside can reach"):
        t.assertEqual(incus_address(first), address)
        listening = first.succeed("ss -Hltn 'sport = :18443'").splitlines()
        t.assertEqual([line.split()[3] for line in listening], [address])
        t.assertIn(" ::1/128 ", first.succeed("ip -6 -o address show dev lo"))
        first.succeed(f"${pkgs.curl}/bin/curl -sS --max-time 5 --cacert /var/lib/incus/server.crt https://{address}/1.0")

        def hosts(device):
            """Each address of this device as it is in a URL, where a link-local one names its device."""
            found: list[str] = []
            for entry in json.loads(first.succeed(f"ip -json address show dev {device}"))[0]["addr_info"]:
                if entry["family"] == "inet":
                    found.append(entry["local"])
                elif entry["local"] != "::1":
                    zone = f"%25{device}" if entry["scope"] == "link" else ""
                    found.append(f"[{entry['local']}{zone}]")
            return found

        def only_the_other_port(inside, addresses):
            """Something answers at each of these addresses, and Incus does not."""
            for host in addresses:
                first.wait_until_succeeds(f"{inside} ${curl} -o /dev/null 'http://{host}:18444/'", timeout=30)
                first.fail(f"{inside} ${curl} 'https://{host}:18443/1.0'")

        # It answers at every address of the VM, so each of them can be reached.
        first.succeed(
            "systemd-run --unit=everywhere ${python} -m http.server --bind :: --directory /var/empty 18444"
        )
        # Stands in for an instance on the bridge.
        bridge = first.succeed("incus network get incusbr0 ipv4.address").strip()
        host, prefix = bridge.split("/")
        inside = "ip netns exec instance"
        first.succeed(
            "ip netns add instance",
            "ip link add instance0 type veth peer name eth0 netns instance",
            "ip link set instance0 master incusbr0 up",
            f"ip -n instance address add {host.rsplit('.', 1)[0]}.250/{prefix} dev eth0",
            "ip -n instance link set lo up && ip -n instance link set eth0 up",
            f"ip -n instance route add default via {host}",
        )
        first.wait_until_succeeds(f"{inside} ping -c 1 -W 1 {host}", timeout=30)

        t.assertEqual(hosts("lo"), ["127.0.0.1"])
        network = [name for name in hosts("eth0") if not name.startswith("[")]
        t.assertEqual(len(network), 1)
        t.assertIn(host, hosts("incusbr0"))
        only_the_other_port("", [*hosts("lo"), *hosts("eth0"), *hosts("incusbr0")])
        # The port relay, with which the Mac reaches published ports.
        t.assertEqual([helper(first, f"port {port}") for port in (18444, 18443)], [True, False])

        # The bridge has a link-local IPv6 address only, and the instance names its own device for it.
        local = [name for name in hosts("incusbr0") if name.startswith("[fe80:")]
        t.assertEqual(len(local), 1)
        only_the_other_port(inside, [host, *network, local[0].replace("incusbr0", "eth0")])
        # Without an own ::1 the instance sends to the bridge, and Linux drops what comes in for ::1.
        gateway = local[0][1:].split("%")[0]
        first.succeed(
            "ip -n instance address delete ::1/128 dev lo",
            f"ip -n instance -6 route replace default via {gateway} dev eth0",
        )
        dropped = "awk '$1 == \"Ip6InHdrErrors\" { print $2 }' /proc/net/dev_snmp6/incusbr0"
        count = int(first.succeed(dropped))
        first.fail(f"{inside} ${curl} https://{address}/1.0")
        t.assertGreater(int(first.succeed(dropped)), count)
        first.succeed("ip netns delete instance", "systemctl stop everywhere.service")
        # A container can still publish the usual port of Incus on all addresses.
        first.succeed("${python} -c 'import socket; socket.create_server((\"\", 8443))'")

    with subtest("Without a list exOS has no certificate, and the provider for Incus does not run"):
        report = wait_for_access(first, "waiting")
        t.assertEqual((report["projects"], report.get("certificate")), ([], None))
        t.assertEqual(trusted(first), {})
        directory = first.succeed("stat -c '%U:%G %a' /var/lib/tama-exos/incus-access").strip()
        t.assertEqual(directory, "root:root 700")
        t.assertEqual((show(first, provider, "ActiveState"), show(first, provider, "ConditionResult")), ("inactive", "no"))
        incus_works(first)

    with subtest("With the list of the Mac the provider works in a listed and restricted project only"):
        first.succeed(
            "incus project create agents -c restricted=true",
            "incus project create closed -c restricted=true",
            "incus project create open",
        )
        give_list(first, "agents", "open")
        fingerprint = wait_for_access(first, "ready")["certificate"]["fingerprint"]
        provider_works(first, fingerprint)
        # The image build searches the finished disk for keys that start like this.
        start = first.succeed(f"head -n 1 {certificate_directory}/pair/client.key").strip()
        t.assertEqual(start, "-----BEGIN EC PRIVATE KEY-----")
        t.assertEqual(show(first, "incus.service", "MainPID"), incus)
        use(first)

    with subtest("An address of Incus that somebody else has set stays"):
        first.succeed("incus config set core.https_address 127.0.0.1:8443")
        helper(first, "restart")
        t.assertEqual(incus_address(first), "127.0.0.1:8443")
        wait_for_access(first, "refused", "listener_conflict")
        first.wait_until_succeeds(f"test $(systemctl show -P ActiveState {provider}) = inactive", timeout=60)
        t.assertEqual(active(first), units)
        first.succeed("incus config unset core.https_address")
        helper(first, "restart")
        t.assertEqual(incus_address(first), address)
        provider_works(first, fingerprint)

    with subtest("Nothing of exOS asks for Incus before the guard of Macus has started it"):
        first.succeed("systemctl stop tama-bridge.service")
        restart(first)
        t.assertEqual(active(first), [unit for unit in units if unit not in (listener, program)])
        first.succeed("systemctl start tama-bridge.service")
        helper(first, "restart")
        t.assertEqual(active(first), units)
        provider_works(first, fingerprint)

    with subtest("One restart of the target restarts all of exOS and nothing else"):
        def runs():
            return {unit: show(first, unit, "InvocationID") for unit in units}
        before = runs()
        helper(first, "restart")
        after = runs()
        for unit in units:
            t.assertNotEqual(before[unit], after[unit], unit)
        wait_until_ready(first)
        t.assertEqual((digest(first), show(first, "incus.service", "MainPID")), (key, incus))

    with subtest("After a restart of the appliance exOS has its key and journal"):
        entries = journal(first)
        stop(first)
        first.start()
        first.wait_for_unit("multi-user.target")
        wait_until_ready(first)
        check_stop(first)
        t.assertEqual(active(first), units)
        t.assertEqual(digest(first), key)
        t.assertGreaterEqual(journal(first), entries)
        wait_for_policy(first, "active", sha256, 1)
        use(first)
        first.wait_for_unit("tama-bridge.service")
        incus_works(first)

    with subtest("After the restart the same certificate covers nothing until the Mac sends its list again"):
        without_list(first, fingerprint)
        # The list from before the restart does not count.
        answer = helper(first, "access /tmp/shared/list")
        t.assertEqual((answer["code"], answer["error"]), (422, "wrong_start"))
        without_list(first, fingerprint)
        give_list(first, "agents", "open")
        provider_works(first, fingerprint)

    with subtest("No service starts on the root disk, whatever the state step reports"):
        override = f"/run/systemd/system/{step}.d"
        unmount(first, *state)
        first.succeed(
            f"mkdir -p {override} && printf '[Service]\\nExecStart=\\nExecStart=/run/current-system/sw/bin/true\\n' "
            f"> {override}/test.conf && systemctl daemon-reload"
        )
        restart(first)
        t.assertEqual(active(first), [step, listener, "exos-router.service"])
        for unit in [key_step, program, provider, "exos-test.service"]:
            t.assertEqual(show(first, unit, "AssertResult"), "no", unit)
        # exOS did not get to its own assertion, because the key step had failed.
        first.succeed("zfs mount tama-data/exos/keys")
        restart(first)
        t.assertEqual(active(first), [step, key_step, listener, program, "exos-router.service"])
        t.assertEqual(show(first, "exos.service", "AssertResult"), "no")
        unmount(first, "keys")
        for path in paths.values():
            t.assertEqual(on_root(first, path), "", path)
        first.succeed(f"rm -r {override} && systemctl daemon-reload")
        helper(first, "restart")
        wait_until_ready(first)

    with subtest("A damaged key keeps exOS off and is reported"):
        halt(first)
        first.succeed(
            f"mv {private_key} /var/lib/tama-exos/saved",
            f"head -c 54 /dev/zero > {private_key} && chmod 0400 {private_key}",
        )
        damaged = digest(first)
        health = helper(first, "restart")
        t.assertEqual((health["state"], health["checkpoint_key"]["state"]), ("ready", "damaged"))
        t.assertNotIn("exos.service", active(first))
        t.assertEqual(digest(first), damaged)
        first.succeed(f"mv -f /var/lib/tama-exos/saved {private_key}")
        helper(first, "restart")
        wait_until_ready(first)

    with subtest("exOS and the provider still write when workloads have filled the pool"):
        first.succeed("zfs create -o mountpoint=/mnt/filler -o compression=off tama-data/filler")
        first.fail("dd if=/dev/urandom of=/mnt/filler/data bs=1M", timeout=600)
        first.succeed("sync")
        first.fail("dd if=/dev/urandom of=/mnt/filler/more bs=1M count=64 conv=fsync")
        use(first)
        helper(first, "restart")
        wait_until_ready(first)
        use(first)
        first.succeed("zfs destroy tama-data/filler")

    with subtest("A missing dataset of a provider stops only that provider"):
        unmount(first, "exos-test")
        first.succeed("zfs rename tama-data/exos/exos-test tama-data/saved")
        health = helper(first, "restart")
        t.assertEqual(health["refused_providers"], {"exos-test": "state_missing"})
        wait_until_ready(first)
        t.assertEqual(active(first), units[:-1])
        first.fail("zfs list tama-data/exos/exos-test")
        t.assertEqual(on_root(first, paths["exos-test"]), "")
        first.succeed("zfs rename tama-data/saved tama-data/exos/exos-test")
        helper(first, "restart")
        wait_until_ready(first)
        use(first)

    with subtest("Without tama-data/exos nothing is made anew"):
        unmount(first, *state)
        first.succeed("zfs rename tama-data/exos tama-data/saved")
        health = helper(first, "restart")
        t.assertEqual((health["state"], health["reason"]), ("refused", "state_missing"))
        t.assertEqual(active(first), ["exos-router.service"])
        first.fail("zfs list tama-data/exos")
        for path in paths.values():
            t.assertEqual(on_root(first, path), "", path)
        incus_works(first)
        first.succeed("zfs rename tama-data/saved tama-data/exos")
        helper(first, "restart")
        wait_until_ready(first)
        t.assertEqual(digest(first), key)

    use(first)
    entries = journal(first)
    guid = first.succeed("zpool get -Ho value guid tama-data").strip()
    router_id = first.succeed("id -u exos-router")
    stop(first)

    second.start()
    provision(second, "${nodes.second.system.build.macusRecord}", adopt=guid)

    with subtest("Another root has no baseline until the Mac sends it, which is before the seed"):
        t.assertEqual(helper(second, "policy"), {"state": "missing", "sha256": None, "report": None})
        answer = helper(second, f"policy {baseline}")
        t.assertEqual(answer, {"state": "installed", "sha256": sha256, "report": None})
        t.assertEqual(active(second), [])

    with subtest("Another root with other users and a new provider has the same state"):
        # As an image would have it whose exOS writes another format.
        text = second.succeed("cat /etc/macus-exos-state")
        t.assertEqual(text, "exos 449 1\nexos-incus 450 1\nexos-more 461 1\nexos-test 460 1\nkeys 0 1\n")
        second.succeed("rm /etc/macus-exos-state")
        second.succeed(f"printf %s {shlex.quote(text.replace('exos 449 1', 'exos 449 2'))} > /etc/macus-exos-state")
        # NixOS chose the number of the router, which has no state.
        t.assertNotEqual(second.succeed("id -u exos-router"), router_id)
        health = helper(second, "seed /tmp/shared/seed.json")
        t.assertEqual(health["state_versions"], versions | {"exos": 2, "exos-more": 1})
        wait_until_ready(second)
        t.assertEqual(active(second), units)
        t.assertEqual(show(second, "exos-more.service", "ActiveState"), "active")
        t.assertEqual(second.succeed("stat -c %U /var/lib/exos/exos.db /var/lib/exos-test/requests").split(), ["exos", "exos-test"])
        t.assertEqual(digest(second), key)
        t.assertGreaterEqual(journal(second), entries)
        wait_for_policy(second, "active", sha256, 1)
        use(second)

    with subtest("Another root has the same certificate, and no project before the list arrives"):
        without_list(second, fingerprint)
        give_list(second, "agents", "open")
        provider_works(second, fingerprint)
        t.assertEqual(incus_address(second), address)

    with subtest("exOS keeps the baseline that it has when the file is gone, and takes a newer one"):
        second.succeed(f"rm {policy_directory}/baseline.json")
        wait_for_policy(second, "missing", None, 1)
        baseline, sha256 = write_baseline(2)
        helper(second, f"policy {baseline}")
        wait_for_policy(second, "active", sha256, 2)

    def content(root, path):
        """Every file with its content, owner, mode and time."""
        return root.succeed(f"tar --sort=name --numeric-owner -C {path} -cf - . | sha256sum")

    halt(second)
    contents = {name: content(second, path) for name, path in paths.items()}
    record = second.succeed("zfs get -Ho value tama:exos-state tama-data")
    second.shutdown()

    with subtest("The earlier root does not touch the state of a newer one"):
        first.start()
        first.wait_for_unit("multi-user.target")
        first.wait_for_unit("tama-bridge.service")
        check_stop(first)
        health = helper(first, "health")
        t.assertEqual((health["state"], health["reason"]), ("refused", "state_newer"))
        t.assertEqual(active(first), ["exos-router.service"])
        t.assertEqual(show(first, provider, "ActiveState"), "inactive")
        t.assertEqual(ready(first), 503)
        incus_works(first)
        t.assertEqual(first.succeed("zfs get -Ho value tama:exos-state tama-data"), record)
        for name, path in paths.items():
            t.assertEqual(on_root(first, path), "", path)
            first.succeed(f"mkdir -p /mnt/{name} && mount -t zfs -o ro,zfsutil tama-data/exos/{name} /mnt/{name}")
            t.assertEqual(content(first, f"/mnt/{name}"), contents[name], name)
  '';
}
