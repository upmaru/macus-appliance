{ config, lib, pkgs, ... }:

let
  storage = "/var/lib/incus";
  state = "${storage}/.tama-ingress";
  guard = {
    ConditionPathExists = "/var/lib/tama-guest/enabled";
    AssertPathIsMountPoint = storage;
  };
  stateRule = pkgs.writeText "tama-ingress-tmpfiles.conf" ''
    d ${state} 0700 caddy caddy -
  '';
  test = lib.getExe' pkgs.coreutils "test";
in
{
  services.exos.ingress = {
    enable = true;
    stateDirectory = state;
  };

  # Prepare the private source before systemd assembles Caddy's mount namespace.
  systemd.services.tama-ingress-storage = {
    description = "Prepare persistent Macus ingress CA storage";
    requires = [ "tama-storage.service" ];
    after = [ "tama-storage.service" ];
    unitConfig = guard;
    serviceConfig = {
      Type = "oneshot";
      ExecStartPre = "${test} ! -L ${state}";
      ExecStart = "${lib.getExe' config.systemd.package "systemd-tmpfiles"} --create ${stateRule}";
      ExecStartPost = "${test} -d ${state}";
    };
  };

  systemd.services.caddy = {
    requires = [ "tama-ingress-storage.service" "tama-storage.service" ];
    after = [ "tama-ingress-storage.service" "tama-storage.service" ];
    unitConfig = guard;
  };
}
