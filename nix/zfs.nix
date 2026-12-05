# OpenZFS 2.4.5 for the stable channel. nixpkgs 26.05 packages 2.4.4, which
# supports Linux up to 7.2, while nixpkgs ships 7.3 as its newest kernel. 2.4.5
# supports 4.18 through 7.3. Remove this file once nixpkgs packages 2.4.5.
#
# The archive is the signed upstream release tarball. Its SHA-256 matches
# zfs-2.4.5.sha256.asc, signed by Tony Hutter
# (4F3B A9AB 6D1F 8D68 3DC2 DFB5 6AD8 60EE D459 8027).
pkgs:
let
  version = "2.4.5";
  generic = "${pkgs.path}/pkgs/os-specific/linux/zfs/generic.nix";
  inner = {
    inherit version;
    kernelModuleAttribute = "zfs_2_4";
    kernelMinSupportedMajorMinor = "4.18";
    kernelMaxSupportedMajorMinor = "7.3";
    # Unused: the source is replaced below with the release tarball.
    hash = pkgs.lib.fakeHash;
    tests = { };
  };
  src = pkgs.fetchurl {
    url = "https://github.com/openzfs/zfs/releases/download/zfs-${version}/zfs-${version}.tar.gz";
    hash = "sha256-1nuUksRFfggl/pJl5aX9TXVjsNCnXKkeW8+WdPHT3+w=";
  };
  withSource = drv: drv.overrideAttrs { inherit src; };
in
{
  userland = withSource (pkgs.callPackage generic { configFile = "user"; } inner);

  # A kernel package set whose `zfs_2_4` module is built from 2.4.5.
  withKernelModule = kernelPackages: kernelPackages.extend (self: _: {
    zfs_2_4 = withSource (self.callPackage generic {
      configFile = "kernel";
      inherit pkgs;
      inherit (self) kernel kernelModuleMakeFlags;
    } inner);
  });
}
