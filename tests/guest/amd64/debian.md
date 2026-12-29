# Debian amd64 inputs for the disposable CLI control

Use [debian.lock](debian.lock) for the amd64 userspace. The kernel and its driver archive still come from [alpine.lock](alpine.lock). Do not run any package or maintainer script on the host. The guest assembler reads the data members through [launch.py](../launch.py) only after checking their lengths and SHA-256 digests.

## Origin

The Debian 13.8 trixie [InRelease](https://deb.debian.org/debian/dists/trixie/InRelease) dated 2026-11-21 matched the arm64 preparation byte for byte. The archive digests below establish input identity. This preparation did not independently verify the Debian archive signature.

| Input | SHA-256 |
| --- | --- |
| InRelease | `bfacad4ca61899ce20d4a0d439f29339f66541561b67506364efb88e27dee870` |
| [main/binary-amd64/Packages.xz](https://deb.debian.org/debian/dists/trixie/main/binary-amd64/Packages.xz), 9,679,304 bytes | `be3d7d96a040eda0505c1808cccc67f183bbc05dff0842c50f88e6c396557412` |
| [arm64 selection](../debian-arm64.lock) | `f1fb363d442f5cb7efc579af654010ee7c44069fc479821ed9ca5c79cd74e9c8` |
| amd64 selection | `3b1e0bf176caff6f018de83573121c4feb5ce44ab152169126671060aa462f3b` |

Start with the 175 package names in the arm64 selection. Replace `aarch64-linux-gnu` in package names with `x86-64-linux-gnu` and add `libquadmath0`, required by amd64 `libgcc-14-dev`. Keep `libhwasan0` for the same reason. Select records from the amd64 index, including architecture-independent packages. Require the same filename as arm64 for every architecture-independent package. This selects `linux-libc-dev` 6.12.117-1 when both 6.12.107-1 and 6.12.117-1 occur in the index. Use the amd64 index's actual filenames for the rest, since `gawk`, `grep` and `rpcsvc-proto` have different binary revisions. Sort by decreasing byte count, breaking ties by package name. The result has 176 packages, 135,846,200 bytes. This is a direct filesystem assembly for the existing build and client control. It does not install packages or resolve optional dependencies at boot.

## Preparing a fresh private cache

From the repository root, supply an existing owner-only directory as `INPUTS`. The following command only downloads public archives and checks their identity. If the distribution mirror no longer serves these revisions, use a retained copy or Debian archive with the same lengths and digests. Keep the lock unchanged.

```sh
umask 077
python3 -IB - "$INPUTS" <<'PY'
from pathlib import Path
from hashlib import sha256
import subprocess
import sys

dest = Path(sys.argv[1]) / "deb"
dest.mkdir(mode=0o700)
for line in Path("tests/guest/amd64/debian.lock").read_text().splitlines():
    package, size, digest, relative = line.split()
    url = "https://deb.debian.org/debian/" + relative
    raw = subprocess.check_output(["curl", "-q", "-fsS", "--max-filesize", size, url])
    if len(raw) != int(size) or sha256(raw).hexdigest() != digest:
        raise SystemExit("Unexpected archive for " + package)
    with (dest / (package + ".deb")).open("xb") as output:
        output.write(raw)
PY
```


## Offline verification

The initial preparation fetched 166 amd64 archives and reused ten architecture-independent archives verified against the amd64 index. An independent pass reconstructed the lock from the index and rechecked every cached file. Reading all 176 archives through `checked`, `deb_payload` and `Initramfs.package` with an in-memory digest sink found 700 ELF entries, all with machine type x86-64. The `base-files` package provides `/lib64` pointing to `usr/lib64`. The `libc6` package provides the interpreter link and its target. This verifies the inputs only. Boot, CLI behavior and actual task isolation each need separate evidence.
