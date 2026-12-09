{
  description = "Prebuilt Macus appliance images on exOS";

  inputs.exos.url = "github:upmaru/exos/develop";
  inputs.nixpkgs.follows = "exos/nixpkgs";

  outputs = { self, nixpkgs, exos }:
    let
      system = "aarch64-linux";
      lib = nixpkgs.lib;
      appliance = channel: lib.nixosSystem {
        inherit system;
        modules = [
          exos.nixosModules.exos
          exos.nixosModules.vz-guest
          ./nix/appliance.nix
          { macus.appliance.channel = channel; }
        ] ++ lib.optionals (channel == "lts") [
          exos.nixosModules.ingress
          ./nix/ingress.nix
        ];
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
    };
}
