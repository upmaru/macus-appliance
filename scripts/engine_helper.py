"""Build the opsmaru-containers exec bridge helper and check it against the pinned digest."""
import argparse
import os
from pathlib import Path
import subprocess

from scripts.appliance_config import require
from scripts.engine_config import DEFAULT_CONFIG, load_config
from scripts.upstream import digest


def verify_helper(path, config):
    path = Path(path)
    require(path.is_file() and not path.is_symlink(), "the helper must be a regular file")
    require(digest(path, "sha256") == config["helper"]["sha256"],
            "exec bridge helper SHA-256 differs from engine.toml")
    return path


def build_helper(source, output, config):
    """Build with the recipe in the library's priv/exec_bridge/README.md."""
    helper = config["helper"]
    source = Path(source)
    git = ["git", "-C", str(source)]
    head = subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True)
    require(head.stdout.strip() == helper["commit"], "helper source is not the pinned commit")
    status = subprocess.run([*git, "status", "--porcelain"], check=True, capture_output=True, text=True)
    require(not status.stdout, "helper source has local changes")
    require(not Path(output).exists(), "choose a new helper output path")
    env = {**os.environ, "CGO_ENABLED": "0", "GOOS": "linux", "GOARCH": "arm64",
           "GOTOOLCHAIN": f'go{helper["go_version"]}', "GOFLAGS": "-mod=readonly"}
    subprocess.run(
        ["go", "build", "-trimpath", "-buildvcs=false", "-ldflags=-s -w -buildid=",
         "-o", str(Path(output).resolve()), "."],
        check=True, cwd=source / helper["path"], env=env,
    )
    return verify_helper(output, config)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--source", type=Path, required=True, help="opsmaru-containers checkout")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        config, _ = load_config(args.config)
        build_helper(args.source, args.output, config)
        print(f'exec bridge helper {config["helper"]["sha256"]}')
    except subprocess.CalledProcessError as error:
        parser.exit(1, f"helper command {error.cmd[0]} failed with status {error.returncode}\n")
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
