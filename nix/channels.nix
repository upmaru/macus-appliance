# Kernel channels of the exOS appliance. Bump a channel's `release` for every
# image that changes; an appliance ID is never reused.
#
# `lts` follows NixOS's long-term kernel and Incus LTS. `stable` follows the
# newest stable kernel and Incus feature release that the pinned ZFS supports.
pkgs:
let
  zfs = import ./zfs.nix pkgs;
in
{
  lts = {
    release = 4;
    kernelPackages = pkgs.linuxPackages;
    zfsPackage = pkgs.zfs_2_4;
    incusPackage = pkgs.incus-lts;
  };

  stable = {
    release = 3;
    kernelPackages = zfs.withKernelModule pkgs.linuxPackages_latest;
    zfsPackage = zfs.userland;
    incusPackage = pkgs.incus;
  };
}
