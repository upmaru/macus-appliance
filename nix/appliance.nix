{ config, lib, pkgs, ... }:

# The Macus appliance on exOS: a Virtualization.framework guest that runs Incus
# with ZFS. Macus delivers its guest helpers through the NoCloud seed; this
# image carries only the packages, the boot contract and the systemd units that
# start those helpers once they exist. It never carries the helpers themselves.
let
  cfg = config.macus.appliance;
  channels = import ./channels.nix pkgs;
  channel = channels.${cfg.channel};
  nixosRelease = lib.versions.majorMinor lib.version;
  helpers = "/usr/local/libexec";
  # Written by the Macus bootstrap after it verifies the image. Until then the
  # storage, Incus and bridge units stay down, so Incus can never start on the
  # root disk before the persistent storage is mounted on /var/lib/incus.
  enabled = "/var/lib/tama-guest/enabled";
  guarded = {
    unitConfig.ConditionPathExists = enabled;
  };
in
{
  imports = [ ./no-test-keys.nix ./exos-state.nix ];

  options.macus.appliance = {
    channel = lib.mkOption {
      type = lib.types.enum (builtins.attrNames channels);
      description = "Kernel channel of this image.";
    };
    id = lib.mkOption {
      type = lib.types.str;
      readOnly = true;
      default = "exos-${nixosRelease}-${cfg.channel}-${toString channel.release}";
      description = "Appliance ID. A changed image always gets a new ID.";
    };
    nixosRelease = lib.mkOption {
      type = lib.types.str;
      readOnly = true;
      default = nixosRelease;
      description = "NixOS release of the pinned nixpkgs.";
    };
  };

  config = {
    networking.hostName = "tama-incus";
    system.stateVersion = "26.05";
    system.image.id = "macus-appliance";
    system.image.version = cfg.id;

    exos.vzGuest.rootPartitionLabel = "root";
    services.exos.enable = true;

    boot.kernelPackages = channel.kernelPackages;
    boot.kernelModules = [ "vhost_vsock" "virtiofs" "tun" ];
    boot.kernel.sysctl = {
      "net.ipv4.ip_forward" = 1;
      "net.ipv6.conf.all.forwarding" = 1;
    };

    # ZFS: Macus's storage helper owns every pool import and mount.
    boot.supportedFilesystems.zfs = true;
    boot.zfs.package = channel.zfsPackage;
    boot.zfs.forceImportRoot = false;
    boot.zfs.forceImportAll = false;
    services.zfs.autoScrub.enable = false;
    services.zfs.trim.enable = false;
    systemd.services.zfs-mount.enable = false;
    systemd.services.zfs-share.enable = false;
    systemd.services.zfs-zed.enable = false;
    # Every appliance root shares host ID 0, which ZFS treats as no host ID, so
    # a pool left imported by one root (Alpine included) imports on another
    # without force.
    networking.hostId = "00000000";

    # Incus. The module supplies QEMU, AAVMF, skopeo, umoci, virtiofsd, lxcfs,
    # nftables rules and root's subordinate ID range.
    virtualisation.incus.enable = true;
    virtualisation.incus.package = channel.incusPackage;
    virtualisation.incus.softDaemonRestart = true;
    networking.nftables.enable = true;
    # The guest is only reachable through the host's vsock relay.
    networking.firewall.enable = false;
    systemd.services.incus = guarded // {
      wantedBy = lib.mkForce [ ];
      requires = [ "tama-storage.service" ];
      after = [ "tama-storage.service" ];
      # Macus's incus guard owns the bounded restart policy and its crash evidence.
      serviceConfig.Restart = lib.mkForce "no";
    };
    systemd.sockets.incus = guarded // {
      # The storage service starts after basic.target. The socket's implicit
      # Before=sockets.target would create a boot and shutdown ordering cycle.
      unitConfig = guarded.unitConfig // { DefaultDependencies = false; };
      wantedBy = lib.mkForce [ ];
      requires = [ "tama-storage.service" ];
      after = [ "tama-storage.service" ];
      before = [ "shutdown.target" ];
      conflicts = [ "shutdown.target" ];
    };
    systemd.services.incus-startup = guarded // {
      wantedBy = lib.mkForce [ ];
      # The bridge's guard owns daemon startup and crash recovery. Arm the
      # upstream ExecStop without independently activating the daemon here.
      serviceConfig.ExecStart = lib.mkForce "${pkgs.coreutils}/bin/true";
    };
    systemd.sockets.incus-user.wantedBy = lib.mkForce [ ];

    # NoCloud seed from Macus. Networking stays with systemd-networkd.
    services.cloud-init = {
      enable = true;
      network.enable = false;
      settings.datasource_list = [ "NoCloud" "None" ];
    };

    environment.systemPackages = with pkgs; [
      python3
      e2fsprogs
      util-linux
      kmod
      nftables
    ];

    # Units that run the seed-delivered Macus helpers (guest unit contract v1).
    systemd.services.tama-bootstrap = {
      description = "Provision the Macus appliance";
      wantedBy = [ "multi-user.target" ];
      wants = [ "network-online.target" ];
      after = [ "network-online.target" "cloud-final.service" ];
      unitConfig.ConditionPathExists = "${helpers}/tama-bootstrap.sh";
      path = [ "/run/current-system/sw" ];
      serviceConfig = {
        Type = "oneshot";
        RemainAfterExit = true;
        ExecStart = "/bin/sh ${helpers}/tama-bootstrap.sh";
        StandardOutput = "journal+console";
        StandardError = "journal+console";
        TimeoutStartSec = "30min";
      };
    };

    systemd.services.tama-storage = guarded // {
      description = "Mount persistent Incus storage before starting Incus";
      wantedBy = [ "multi-user.target" ];
      before = [ "incus.socket" "incus.service" "tama-bridge.service" ];
      path = [ "/run/current-system/sw" ];
      serviceConfig = {
        Type = "oneshot";
        RemainAfterExit = true;
        ExecStart = "/bin/sh ${helpers}/tama-storage.sh";
        ExecStop = "/bin/sh ${helpers}/tama-storage.sh stop";
        StandardOutput = "journal+console";
        StandardError = "journal+console";
        TimeoutStartSec = "10min";
        TimeoutStopSec = "5min";
      };
    };

    systemd.services.tama-bridge = guarded // {
      description = "Host-CID-only Incus vsock bridge";
      wantedBy = [ "multi-user.target" ];
      # NixOS puts whole-instance shutdown in incus-startup when daemon
      # restarts are soft. Arm it along with the guarded bridge, including
      # when bootstrap explicitly starts the bridge on a fresh appliance.
      requires = [ "tama-storage.service" "incus.socket" "incus-startup.service" ];
      after = [ "tama-storage.service" "incus.socket" "incus.service" "incus-startup.service" ];
      path = [ "/run/current-system/sw" ];
      serviceConfig = {
        ExecStartPre = "/bin/sh ${helpers}/tama-incus-guard.sh ensure";
        ExecStart = "${pkgs.python3}/bin/python3 ${helpers}/tama-bridge.py";
        Restart = "on-failure";
        RestartSec = "2s";
        StandardOutput = "journal+console";
        StandardError = "journal+console";
      };
      startLimitBurst = 5;
      startLimitIntervalSec = 60;
    };

    # The image record and the qualified-kernel record sit outside the system
    # closure, so they can name it.
    image.repart.partitions."20-root" = {
      contents = {
        "/etc/macus-appliance-image".source = "${config.system.build.macusRecord}/record";
        "/etc/tama-zfs-qualified-kernel".source = "${config.system.build.macusRecord}/kernel";
      };
      # About 3.8 GiB with the EFI partition, as the Alpine images were 4 GiB.
      repartConfig.SizeMinBytes = "3584M";
    };

    system.build.macusRecord = pkgs.callPackage ./record.nix {
      inherit (cfg) id channel nixosRelease;
      system = config.system.build.toplevel;
      kernelRelease = config.boot.kernelPackages.kernel.modDirVersion;
    };

    nix.enable = false;
  };
}
