{ config, lib, pkgs, ... }:

# exOS on the data disk (guest unit contract in docs/image-contract.md). The scripts that
# mount its datasets come with the Macus seed. This module carries the units and the list of
# directories, and applies the same rules to every provider that an image enables. It also
# sets up how exOS reaches Incus.
#
# Incus, the storage and the bridge must not depend on anything here.
let
  inherit (lib) mkForce mkMerge mkOption types;

  cfg = config.services.exos;
  numbers = config.macus.exosState.numbers;
  providers = lib.attrNames (lib.filterAttrs (_: provider: provider.enable) cfg.providers);

  seedFile = "/var/lib/exos-seed/seed.json";
  keyDirectory = "/var/lib/tama-exos";
  storage = "tama-storage.service";
  step = "tama-exos-state.service";
  target = "tama-exos.target";
  bridge = "tama-bridge.service";

  # Where Incus takes the certificate of exOS. The port relay of Macus connects only to
  # 127.0.0.1, so the Mac cannot reach this address, and a container can publish port 8443.
  # Clients check the name, and the certificate of Incus names ::1.
  listener = "[::1]:18443";
  # In the dataset of the key, and not a directory of its own in the list: Macus takes the
  # user ID 0 only for `keys`.
  accessDirectory = "${keyDirectory}/incus-access";

  member = {
    partOf = [ target ];
    # Directly, and not only through the state step: systemd orders a stop only between
    # units that run, and the step may have failed.
    after = [ storage ];
    unitConfig.ConditionPathExists = [ "/var/lib/tama-guest/enabled" seedFile ];
    # Macus gives the whole guest 60 seconds to stop, and the pool can be exported only
    # after these units have ended. An Erlang release misses a stop while it boots.
    serviceConfig.TimeoutStopSec = "20s";
  };
  started = { wantedBy = mkForce [ target ]; };
  # `path` has to be a mounted dataset, whatever the step has reported.
  stateful = path: {
    requires = [ step ];
    after = [ step ];
    unitConfig.AssertPathIsMountPoint = path;
  };

  # These use the Unix socket of Incus, which would start a daemon that has crashed. Only the
  # guard of Macus may do that while the appliance starts, and the bridge runs only after the
  # guard has succeeded.
  administrator = {
    requisite = [ bridge ];
    after = [ bridge "incus.service" ];
  };

  # Two formats are in the dataset of the key. Both versions only rise, so this rises with
  # either, and an earlier image refuses what it does not know.
  both = one: other: if one == null || other == null then null else one + other - 1;
  state = removeAttrs cfg.state [ "exos-incus-access" ]
    // lib.optionalAttrs (cfg.state ? keys && cfg.state ? exos-incus-access) {
      keys = cfg.state.keys // {
        stateVersion = both cfg.state.keys.stateVersion cfg.state.exos-incus-access.stateVersion;
      };
    };

  expectedPath = name: if name == "keys" then keyDirectory else "/var/lib/${name}";
  line = name: entry: "${name} ${toString entry.uid} ${toString entry.stateVersion}\n";
in
{
  options.macus.exosState.numbers = mkOption {
    type = types.attrsOf (types.ints.between 400 999);
    description = "The fixed number of the user and group of each service with state on the data disk.";
  };

  options.services.exos.providers = mkOption {
    type = types.attrsOf (types.submodule ({ name, ... }: {
      config = lib.mkIf (numbers ? ${name}) { uid = numbers.${name}; };
    }));
  };

  config = {
    macus.exosState.numbers = import ./exos-numbers.nix;

    assertions = [
      {
        assertion = cfg.state ? exos && cfg.state ? keys;
        message = "macus.exosState: the image must keep the state of exOS and its signing key.";
      }
      {
        assertion = (cfg.state.exos-incus-access.path or null) == accessDirectory;
        message = "macus.exosState: the certificate for Incus is not in ${accessDirectory}.";
      }
      {
        assertion = config.networking.enableIPv6;
        message = "macus.exosState: Incus listens for exOS at ${listener}, which needs IPv6.";
      }
      {
        assertion = lib.allUnique (lib.attrValues numbers);
        message = "macus.exosState.numbers: two names have the same number.";
      }
    ] ++ lib.concatLists (lib.mapAttrsToList (name: entry: [
      {
        assertion = entry.uid != null && entry.uid == (if name == "keys" then 0 else numbers.${name} or null);
        message = "macus.exosState: ${name} has no fixed number. Add one to nix/exos-numbers.nix.";
      }
      {
        assertion = entry.stateVersion != null;
        message = "macus.exosState: the package of ${name} states no state version.";
      }
      {
        assertion = entry.path == expectedPath name;
        message = "macus.exosState: ${name} is not at ${expectedPath name}, where Macus mounts it.";
      }
    ]) state);

    users.users.exos.uid = numbers.exos;
    users.groups.exos.gid = numbers.exos;

    services.exos = {
      inherit seedFile;
      checkpointKeyFile = "${keyDirectory}/checkpoint.der";
      checkpointKey.create = true;
      router = {
        enable = true;
        # exOS refuses every request if the seed names another domain.
        domain = "macus.internal";
      };
      # The most that agents can ever get. Macus delivers it as `baseline.json` in this
      # directory on the root disk, and exOS only reads it. No image contains one. Without it
      # exOS runs and refuses every governed operation.
      policy = {
        mode = "baseline";
        issuer = "macus";
        directory = "/var/lib/exos-policy";
      };
      # The only program of exOS with administrator's access to Incus. It makes a certificate
      # and limits it to the projects in the list that the Mac signs. After each start it covers
      # no project until the list arrives.
      incusAccess = {
        enable = true;
        url = "https://${listener}";
        authority = "macus";
        stateDirectory = accessDirectory;
      };
      # Macus names this target on every Mac.
      providers.exos-incus = { enable = true; target = "local"; };
    };

    environment.etc."macus-exos-state".text = lib.concatStrings (lib.mapAttrsToList line state);

    # The guest helper reads the public key here. exOS wants a directory of its own for it.
    systemd.tmpfiles.settings."10-tama-exos" = {
      "/run/tama-exos".d = { mode = "0755"; user = "root"; group = "root"; };
      "/run/tama-exos/checkpoint.pub"."L+".argument = cfg.checkpointKey.publicKeyFile;
    };

    systemd.targets.tama-exos = {
      description = "exOS with its state, router and providers";
      wantedBy = [ "multi-user.target" ];
    };

    systemd.services = mkMerge ([
      {
        tama-exos-state = mkMerge [ member started {
          description = "Mount the exOS state on the data disk";
          requires = [ storage ];
          path = [ "/run/current-system/sw" ];
          serviceConfig = {
            Type = "oneshot";
            RemainAfterExit = true;
            ExecStart = "/bin/sh /usr/local/libexec/tama-storage.sh exos";
            StandardOutput = "journal+console";
            StandardError = "journal+console";
            # The guest helper waits 120 seconds for a restart of the target.
            TimeoutStartSec = "90s";
          };
        } ];
        # exOS requires it, so the target need not.
        exos-checkpoint-key = mkMerge [ member (stateful keyDirectory) ];
        exos = mkMerge [ member started (stateful "/var/lib/exos") ];
        # It has no state. Without exOS it answers that exOS is unavailable.
        exos-router = mkMerge [ member started ];

        exos-incus-listener = mkMerge [ member started administrator {
          description = "Address at which Incus takes the certificate of exOS";
          requires = [ step ];
          after = [ step ];
          path = [ "/run/current-system/sw" ];
          environment = {
            ADDRESS = listener;
            INCUS_CONF = "/tmp/incus";
          };
          # An address that somebody else has set stays. exos-incus-access reports it.
          script = ''
            present=$(incus config get core.https_address)
            if [ -z "$present" ]; then
              incus config set core.https_address "$ADDRESS"
            elif [ "$present" != "$ADDRESS" ]; then
              echo "Incus keeps its network address $present, so exOS cannot use it." >&2
            fi
          '';
          serviceConfig = {
            Type = "oneshot";
            RemainAfterExit = true;
            # The guest helper waits 120 seconds for a restart of the target.
            TimeoutStartSec = "20s";
            Restart = "on-failure";
            RestartSec = "5s";
            NoNewPrivileges = true;
            PrivateTmp = true;
            ProtectHome = true;
            ProtectSystem = "strict";
          };
        } ];
        # It waits for the address, and looks again if it is not there yet.
        exos-incus-access = mkMerge [ member started administrator (stateful keyDirectory) {
          after = [ "exos-incus-listener.service" ];
          # Outside the sandbox, which needs the directory. One that exists stays as it is, so
          # that the program sees wrong rights.
          serviceConfig.ExecStartPre = "+${pkgs.coreutils}/bin/mkdir -p -m 0700 ${accessDirectory}";
        } ];
        # Started by its path unit. It restarts the provider when the certificate changes.
        exos-incus-follow = member;
      }
    ] ++ map (name: {
      ${name} = mkMerge [ member started (stateful "/var/lib/${name}") ];
    }) providers);
  };
}
