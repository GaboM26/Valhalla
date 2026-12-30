"""Signs the installer that GitHub built from main and publishes it as a release.

    python -m tools.release new-key    make the signing key, once
    python -m tools.release publish    release the version now on main
"""
import argparse
import base64
import getpass
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from src.valhalla.updates import signing

REPOSITORY = "GaboM26/Valhalla"
INSTALLER = "Valhalla-setup.exe"


def gh(*arguments) -> str:
    return subprocess.run(["gh", *arguments], check=True, stdout=subprocess.PIPE, text=True).stdout


def new_key():
    key = Ed25519PrivateKey.generate()
    print("Private key. Save it in Valhalla and never share it:")
    print("  " + base64.b64encode(key.private_bytes_raw()).decode("ascii"))
    print("Public key. It goes in src/valhalla/updates/signing.py and is safe to share:")
    print("  " + signing.public_key_of(key))


def read_private_key() -> Ed25519PrivateKey:
    text = getpass.getpass("Signing key (hidden while you paste it): ").strip()
    try:
        key = Ed25519PrivateKey.from_private_bytes(base64.b64decode(text, validate=True))
    except ValueError:
        sys.exit("That is not a signing key.")
    if signing.public_key_of(key) != signing.PUBLIC_KEY:
        sys.exit("Installed copies would reject this key: it doesn't match PUBLIC_KEY in signing.py.")
    return key


def publish():
    commit = json.loads(gh("api", f"repos/{REPOSITORY}/commits/main"))
    sha = commit["sha"]
    file = json.loads(gh("api", f"repos/{REPOSITORY}/contents/src/valhalla/version.py?ref={sha}"))
    version = re.search(r'VERSION = "([0-9.]+)"', base64.b64decode(file["content"]).decode("utf-8")).group(1)
    runs = json.loads(gh("api", f"repos/{REPOSITORY}/actions/workflows/tests.yml/runs"
                                f"?head_sha={sha}&event=push&status=success"))["workflow_runs"]
    if not runs:
        sys.exit(f"The tests have not passed yet for the latest commit on main ({sha[:7]}).")
    released = json.loads(gh("api", f"repos/{REPOSITORY}/releases"))
    if any(release["tag_name"] == f"v{version}" for release in released):
        sys.exit(f"Version {version} is already released. Raise VERSION in src/valhalla/version.py first.")

    print(f"Version {version}, commit {sha[:7]}: {commit['commit']['message'].splitlines()[0]}")
    print("Everyone who clicks Check for updates will get this version.")
    key = read_private_key()
    with tempfile.TemporaryDirectory() as folder:
        gh("run", "download", str(runs[0]["id"]), "--repo", REPOSITORY, "--name", "Valhalla-setup", "--dir", folder)
        installer = Path(folder) / INSTALLER
        description = Path(folder) / "update.json"
        description.write_bytes(signing.sign(signing.describe(installer.read_bytes(), version), key))
        print(gh("release", "create", f"v{version}", str(installer), str(description), "--repo", REPOSITORY,
                 "--target", sha, "--title", f"Valhalla {version}",
                 "--notes", f"Download and run `{INSTALLER}`, or choose **More > Check for updates** in Valhalla."))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("new-key", "publish"))
    {"new-key": new_key, "publish": publish}[parser.parse_args().command]()


if __name__ == "__main__":
    main()
