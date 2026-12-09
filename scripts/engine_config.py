"""Load the reviewed schema-1 Docker engine image configuration."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import tomllib

from scripts.appliance_config import https_url, require, table


DEFAULT_CONFIG = Path(__file__).resolve().parents[1] / "engine.toml"
# Debian package names are lower case; the Docker repository adds `containerd.io`.
PACKAGE = re.compile(r"[a-z0-9][a-z0-9+.-]+")
# Debian versions: optional epoch, upstream version, optional revision.
VERSION = re.compile(r"(?:[0-9]+:)?[0-9][A-Za-z0-9.+~-]*")
DIGEST = re.compile(r"[0-9a-f]{64}")
FINGERPRINT = re.compile(r"[0-9A-F]{40}")
DOCKER_PACKAGES = {"containerd.io", "docker-buildx-plugin", "docker-ce", "docker-ce-cli"}
# Packages needed for the build store, native image handoff and network bootstrap.
REQUIRED_PACKAGES = DOCKER_PACKAGES | {"skopeo", "udev", "umoci", "systemd", "systemd-sysv", "ca-certificates"}


def key(config, prefix, url, fingerprint):
    require(https_url(config[url]), f"{prefix}.{url} must be an HTTPS URL")
    require(FINGERPRINT.fullmatch(config[fingerprint]), f"invalid {prefix}.{fingerprint}")


def load_config(path=DEFAULT_CONFIG):
    raw = Path(path).read_bytes()
    config = table(tomllib.loads(raw.decode("utf-8")), "config",
                   schema=int, debian=dict, docker=dict, helper=dict, image=dict)
    require(config["schema"] == 1, "schema must be 1")

    debian = table(config["debian"], "debian", version=str, suite=str, arch=str, mirror=str,
                   security_mirror=str, archive_key_url=str, archive_key_fingerprint=str,
                   security_key_url=str, security_key_fingerprint=str)
    require((debian["version"], debian["suite"]) == ("13", "trixie"), "the engine is Debian 13 (trixie)")
    require(debian["arch"] == "arm64", "Debian architecture must be arm64")
    require(debian["mirror"] == "https://deb.debian.org/debian"
            and debian["security_mirror"] == "https://security.debian.org/debian-security",
            "Debian repositories must be the official mirrors")
    key(debian, "debian", "archive_key_url", "archive_key_fingerprint")
    key(debian, "debian", "security_key_url", "security_key_fingerprint")

    docker = table(config["docker"], "docker", version=str, repository=str, signing_key_url=str,
                   signer_fingerprint=str, pins=dict)
    require(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", docker["version"]), "invalid docker.version")
    require(docker["repository"] == "https://download.docker.com/linux/debian",
            "docker.repository must be Docker's Debian repository")
    key(docker, "docker", "signing_key_url", "signer_fingerprint")
    pins = docker["pins"]
    require(pins.keys() == DOCKER_PACKAGES, f"docker.pins must name exactly {sorted(DOCKER_PACKAGES)}")
    require(all(type(value) is str and VERSION.fullmatch(value) for value in pins.values()),
            "docker.pins must hold Debian versions")
    for name in ("docker-ce", "docker-ce-cli"):
        require(docker_version(pins[name]) == docker["version"],
                f"docker.pins.{name} must be Docker {docker['version']}")

    capability = {"loopback_tcp": bool} if "loopback_tcp" in config["helper"] else {}
    helper = table(config["helper"], "helper", repository=str, commit=str, path=str,
                   go_version=str, sha256=str, install_path=str, **capability)
    require(helper["repository"] == "upmaru/opsmaru-containers", "helper must come from opsmaru-containers")
    require(re.fullmatch(r"[0-9a-f]{40}", helper["commit"]), "helper.commit must be a full commit SHA")
    require(helper["path"] == "priv/exec_bridge", "helper.path must be the library's exec bridge")
    require(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", helper["go_version"]), "invalid helper.go_version")
    require(DIGEST.fullmatch(helper["sha256"]) and len(set(helper["sha256"])) > 1, "invalid helper.sha256")
    install = PurePosixPath(helper["install_path"])
    require(install.is_absolute() and ".." not in install.parts
            and install.parts[1:3] == ("usr", "local"), "helper.install_path must be under /usr/local")

    image = table(config["image"], "image", packages=list, lock=str)
    names = image["packages"]
    require(all(type(name) is str and PACKAGE.fullmatch(name) for name in names),
            "image.packages must contain Debian package names")
    require(len(set(names)) == len(names) and names == sorted(names),
            "image.packages must be sorted and unique")
    require(REQUIRED_PACKAGES <= set(names), f"image.packages must include {sorted(REQUIRED_PACKAGES)}")
    lock = PurePosixPath(image["lock"])
    require(not lock.is_absolute() and lock.parts[:1] == ("locks",) and lock.suffix == ".lock"
            and (Path(path).parent / lock).resolve().is_relative_to(Path(path).parent.resolve() / "locks"),
            "image.lock must be inside locks/")
    return config, hashlib.sha256(raw).hexdigest()


def docker_version(debian_version):
    """`5:29.10.0-1~debian.13~trixie` is Docker 29.10.0."""
    match = re.fullmatch(r"(?:[0-9]+:)?([0-9]+\.[0-9]+\.[0-9]+)-[0-9].*", debian_version)
    return match.group(1) if match else None


def check_engine_id(config, engine_id):
    prefix = f'docker-engine-{config["docker"]["version"]}-'
    require(re.fullmatch(re.escape(prefix) + r"[1-9][0-9]*", engine_id),
            f"engine ID must match {prefix}<positive integer>")
    return engine_id


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--engine-id", required=True)
    args = parser.parse_args()
    try:
        config, digest = load_config(args.config)
        check_engine_id(config, args.engine_id)
        print(json.dumps({"engine_id": args.engine_id, "docker_version": config["docker"]["version"],
                          "helper_commit": config["helper"]["commit"], "config_sha256": digest}))
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
