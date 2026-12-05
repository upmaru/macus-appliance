{ lib, modulesPath, ... }:

# The image must hold no private key, even a published one. Two upstream
# packages in the closure ship PEM test keys: swtpm in its installed tests,
# cloud-init in its documentation examples. Neither file is used at run time.
#
# Replacing either package through an overlay would also change every package
# that uses it in its own build or tests (tpm2-tss checks against swtpm, and
# systemd, QEMU and GTK follow from there), so nothing would come from the
# binary cache. Instead, the two NixOS modules that put these packages in the
# system are loaded with only that one package replaced.
let
  withPackage = file: name: strip:
    let
      module = import "${modulesPath}/${file}";
    in
    # The module system passes a module only the arguments it names.
    lib.setFunctionArgs
      (args: module (args // {
        pkgs = args.pkgs // {
          ${name} = args.pkgs.${name}.overrideAttrs (old: {
            postInstall = (old.postInstall or "") + strip;
          });
        };
      }))
      (lib.functionArgs module // { pkgs = false; })
    // { _file = "${modulesPath}/${file}"; };
in
{
  disabledModules = [
    "virtualisation/incus.nix"
    "services/system/cloud-init.nix"
  ];

  imports = [
    (withPackage "virtualisation/incus.nix" "swtpm" ''
      rm -rf "$out/libexec/installed-tests" "$out/share/installed-tests"
    '')
    (withPackage "services/system/cloud-init.nix" "cloud-init" ''
      find "$out" -type d -path '*/share/doc/cloud-init/examples' -prune -exec rm -rf {} +
    '')
  ];
}
