{
  description = "Prebuilt Macus appliance images on exOS";

  inputs.exos.url = "github:upmaru/exos/develop";
  inputs.nixpkgs.follows = "exos/nixpkgs";
  # Only the VM test reads this, for the guest scripts that Macus delivers with its seed.
  # No image may refer to it.
  inputs.macus = {
    url = "github:upmaru/macus/develop";
    flake = false;
  };

  outputs = { self, nixpkgs, exos, macus }:
    let
      system = "aarch64-linux";
      lib = nixpkgs.lib;
      # Everything in an image. The VM test uses the same list.
      modules = channel: [
        exos.nixosModules.exos
        exos.nixosModules.providers
        exos.nixosModules.incus-access
        exos.nixosModules.router
        exos.nixosModules.vz-guest
        ./nix/appliance.nix
        { macus.appliance.channel = channel; }
      ];
      appliance = channel: lib.nixosSystem {
        inherit system;
        modules = modules channel;
      };
      channels = [ "lts" "stable" ];
      configurations = lib.genAttrs channels appliance;
      image = config: config.config.system.build.image.overrideAttrs (old: {
        passthru = (old.passthru or { }) // {
          record = config.config.system.build.macusRecord;
          id = config.config.macus.appliance.id;
        };
      });
    in {
      nixosConfigurations = lib.mapAttrs' (channel: config:
        lib.nameValuePair "exos-${channel}" config) configurations;

      # nix build .#exos-lts → result/<image>.raw plus the record in passthru.
      packages.${system} = lib.mapAttrs' (channel: config:
        lib.nameValuePair "exos-${channel}" (image config)) configurations
      // lib.mapAttrs' (channel: config:
        lib.nameValuePair "exos-${channel}-record" config.config.system.build.macusRecord)
        configurations;

      # Static facts the build workflow checks before it builds anything.
      appliances = lib.mapAttrs (_: config: {
        inherit (config.config.macus.appliance) id channel nixosRelease;
        kernelRelease = config.config.boot.kernelPackages.kernel.modDirVersion;
        zfs = config.config.boot.zfs.package.version;
        incus = config.config.virtualisation.incus.package.version;
        imageFile = config.config.image.filePath;
      }) configurations;

      # What scripts/exos_state.py checks, in CI and before an image is packaged.
      exosState = lib.mapAttrs (_: config: {
        inherit (config.config.services.exos) state;
        list = config.config.environment.etc."macus-exos-state".text;
        units = lib.mapAttrs (_: unit: { inherit (unit) text wantedBy requiredBy; })
          (lib.filterAttrs (_: unit: unit.enable) config.config.systemd.units);
        users = lib.mapAttrs (_: user: {
          inherit (user) uid;
          inherit (config.config.users.groups.${user.group}) gid;
        }) (lib.filterAttrs (name: _: lib.hasPrefix "exos" name) config.config.users.users);
        # The files and directories in `systemd.tmpfiles.settings`, as exOS makes its own.
        tmpfiles = lib.concatLists (lib.concatLists (lib.mapAttrsToList (_:
          lib.mapAttrsToList (path: lib.mapAttrsToList (_: rule: {
            inherit path;
            inherit (rule) type user group mode;
          }))
        ) config.config.systemd.tmpfiles.settings));
      }) configurations;

      checks.x86_64-linux.exos-state = import ./nix/tests/exos-state.nix {
        inherit exos macus;
        pkgs = nixpkgs.legacyPackages.x86_64-linux;
        modules = modules "lts";
      };
    };
}
