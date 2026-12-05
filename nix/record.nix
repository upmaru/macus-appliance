# Image record format 2 and its evidence. See docs/image-contract.md.
#
#   record    /etc/macus-appliance-image
#   kernel    /etc/tama-zfs-qualified-kernel
#   manifest  the system closure, one store path per line, C-locale sorted
{ lib, runCommand, closureInfo, id, channel, nixosRelease, system, kernelRelease }:

let
  closure = closureInfo { rootPaths = [ system ]; };
in
assert lib.assertMsg (builtins.match "[A-Za-z0-9][A-Za-z0-9._-]*" kernelRelease != null)
  "unexpected kernel release ${kernelRelease}";
runCommand "macus-appliance-record-${id}" { } ''
  mkdir "$out"
  LC_ALL=C sort -u ${closure}/store-paths > "$out/manifest"
  grep -qx '${system}' "$out/manifest"
  closure_sha256=$(sha256sum "$out/manifest" | cut -d ' ' -f 1)
  printf '%s\n' \
    'format=2' \
    'appliance_id=${id}' \
    'channel=${channel}' \
    'base=exos' \
    'nixos_release=${nixosRelease}' \
    'system_path=${system}' \
    "closure_sha256=$closure_sha256" \
    'kernel_release=${kernelRelease}' > "$out/record"
  printf '%s\n' '${kernelRelease}' > "$out/kernel"
''
