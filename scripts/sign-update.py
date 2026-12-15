"""Sign both pre-verified release artifacts using a local OpenSSL 3 executable.

Example: python3 scripts/sign-update.py v0.2.0 dist --key /private/test-ed25519.pem
The caller must check each platform's build, version and signing requirements
before invoking this tool. No input executable is launched or modified here.
"""

import argparse
import base64
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile


FILES = ("mu-linux-x86_64-gnu-full-v1", "mu-macos-universal2-full-v1")
MAX_BYTES = 64 * 1024 * 1024


def describe(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"expected a regular file at {path}")
    size = 0
    digest = hashlib.sha256()
    with path.open("rb") as artifact:
        for chunk in iter(lambda: artifact.read(65536), b""):
            size += len(chunk)
            if size > MAX_BYTES:
                raise ValueError(f"{path} exceeds {MAX_BYTES} bytes")
            digest.update(chunk)
    if size == 0:
        raise ValueError(f"empty artifact at {path}")
    return {"name": path.name, "size": size, "sha256": digest.hexdigest()}


def sign(key, payload):
    # Ed25519 SubjectPublicKeyInfo has a fixed DER prefix and 32 raw key bytes.
    public = subprocess.check_output(["openssl", "pkey", "-in", key, "-pubout", "-outform", "DER"])
    if len(public) != 44 or public[:12] != bytes.fromhex("302a300506032b6570032100"):
        raise ValueError("expected an Ed25519 signing key")
    # Ed25519 one-shot signing requires a file with a known size on OpenSSL 3.
    with tempfile.TemporaryDirectory() as tmp:
        body = Path(tmp) / "payload.json"
        body.write_bytes(payload)
        signature = subprocess.check_output(
            ["openssl", "pkeyutl", "-sign", "-rawin", "-inkey", key, "-in", body]
        )
    if len(signature) != 64:
        raise ValueError("invalid Ed25519 signature length")
    return signature


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag", help="stable release tag vX.Y.Z")
    parser.add_argument("directory", type=Path, help="directory containing both final executables")
    parser.add_argument("--key", type=Path, required=True, help="local Ed25519 PEM key outside the checkout")
    args = parser.parse_args()
    if not re.fullmatch(r"v(?:0|[1-9][0-9]{0,9})(?:\.(?:0|[1-9][0-9]{0,9})){2}", args.tag) or any(
        int(part) > 4294967295 for part in args.tag[1:].split(".")
    ):
        parser.error("expected a stable tag vX.Y.Z with unsigned 32-bit components")
    try:
        assets = [describe(args.directory / name) for name in FILES]
        if assets[0]["sha256"] == assets[1]["sha256"]:
            raise ValueError("the Linux and macOS binaries must differ")
        metadata = {"schema": 1, "project": "husleng24/mu-harness", "channel": "stable",
                    "tag": args.tag, "assets": assets}
        payload = json.dumps(metadata, separators=(",", ":")).encode("utf-8")
        signature = sign(args.key, payload)
        envelope = {"payload": base64.b64encode(payload).decode("ascii"),
                    "signature": base64.b64encode(signature).decode("ascii")}
        output = args.directory / "mu-update-v1.json"
        with output.open("x", encoding="utf-8") as stream:
            json.dump(envelope, stream, separators=(",", ":"))
            stream.write("\n")
        print(output)
    except (OSError, subprocess.CalledProcessError, ValueError) as error:
        parser.exit(1, f"Cannot sign update manifest: {error}\n")


if __name__ == "__main__":
    main()
