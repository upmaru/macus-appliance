"""Exact Debian package locks for the Docker engine image, and their human-run refresh."""
import argparse
from pathlib import Path
import subprocess
import tempfile

from scripts.appliance_config import require
from scripts.engine_config import DEFAULT_CONFIG, PACKAGE, VERSION, docker_version, load_config
from scripts.package_lock import write_lock


def encode_lock(packages):
    require(packages and all(PACKAGE.fullmatch(name) and VERSION.fullmatch(version)
                             for name, version in packages.items()), "invalid package lock entry")
    return "".join(sorted(f"{name}={version}\n" for name, version in packages.items())).encode("ascii")


def decode_lock(data):
    packages = {}
    for entry in data.decode("ascii").splitlines():
        name, separator, version = entry.partition("=")
        require(separator and name not in packages, f"invalid or duplicate lock entry: {entry}")
        packages[name] = version
    require(encode_lock(packages) == data, "lock must use sorted name=version LF-terminated lines")
    return packages


def check_lock(config, locked):
    require(set(config["image"]["packages"]) <= locked.keys(), "lock omits a top-level package")
    require(docker_version(locked["docker-ce"]) == config["docker"]["version"]
            and docker_version(locked["docker-ce-cli"]) == config["docker"]["version"],
            f'lock must pin Docker {config["docker"]["version"]}')
    return locked


def dpkg_installed(root):
    """Return the installed set from the image's own dpkg database."""
    result = subprocess.run(
        ["dpkg-query", f"--admindir={root}/var/lib/dpkg", "--show",
         "--showformat=${db:Status-Abbrev}\t${Package}\t${Version}\n"],
        check=True, capture_output=True, text=True,
    )
    packages = {}
    for line in result.stdout.splitlines():
        status, name, version = line.split("\t")
        if status.strip() == "un":
            continue
        require(status.strip() == "ii", f"package {name} is not fully installed ({status.strip()})")
        require(name not in packages, f"more than one installed version of {name}")
        packages[name] = version
    return packages


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--output", type=Path, help="write here instead of the configured lock")
    args = parser.parse_args()
    # Imported here so the lock format stays usable without the build host tools.
    from scripts.engine_image import bootstrap, fetch_keys, require_build_host
    try:
        config, _ = load_config(args.config)
        require_build_host()
        pins = config["docker"]["pins"]
        include = [f"{name}={pins[name]}" if name in pins else name
                   for name in config["image"]["packages"]]
        with tempfile.TemporaryDirectory(prefix="macus-engine-lock-") as directory:
            workspace = Path(directory)
            keys = fetch_keys(config, workspace / "keys")
            root = workspace / "root"
            bootstrap(root, config, keys, include)
            data = encode_lock(check_lock(config, dpkg_installed(root)))
        target = args.output or args.config.parent / config["image"]["lock"]
        write_lock(target, data)
        print(f"wrote {len(data.splitlines())} packages to {target}")
    except subprocess.CalledProcessError as error:
        parser.exit(1, f"lock command {error.cmd[0]} failed with status {error.returncode}\n")
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
