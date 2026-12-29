"""Read-only R67–R71 acceptance checks. See docs/r67-r71-verifier.md."""
import argparse
from pathlib import Path
import sys

from r67_r71.verify import canonical, verify


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    try:
        result = verify(parser.parse_args(argv).directory)
    except (ValueError, OSError, RecursionError) as exc:
        print(canonical(dict(status='INVALID', error=str(exc))), file=sys.stderr)
        return 2
    print(canonical(result))
    return int(bool(result['missing']))


if __name__ == '__main__':
    raise SystemExit(main())
