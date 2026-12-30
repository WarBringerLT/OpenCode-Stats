"""Advance the separately displayed supervisor release version."""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import zipfile


def next_supervisor_version(current: str) -> str:
    value = current.strip().removeprefix("v")
    match = re.fullmatch(r"(\d+)\.([0-9])", value)
    if not match:
        raise ValueError("Supervisor version must have the form major.minor.")
    major, minor = (int(part) for part in match.groups())
    if minor == 9:
        return f"{major + 1}.0"
    return f"{major}.{minor + 1}"


def next_from_archive(archive_path: str | Path, initial: str = "1.1") -> str:
    """Advance the latest release's value, or start at initial for older ZIPs."""
    try:
        with zipfile.ZipFile(archive_path) as archive:
            current = archive.read("SUPERVISOR_VERSION").decode("ascii").strip()
    except KeyError:
        return initial
    except (OSError, zipfile.BadZipFile, UnicodeError) as exc:
        raise ValueError(f"Could not read supervisor version from release archive: {exc}") from exc
    return next_supervisor_version(current)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--from-version", help="Current supervisor version to increment.")
    source.add_argument("--from-archive", help="Latest release ZIP; increment its embedded version.")
    parser.add_argument("--initial-version", default="1.1",
                        help="Version for the first release with no embedded version (default: 1.1).")
    args = parser.parse_args()
    try:
        result = (next_supervisor_version(args.from_version) if args.from_version is not None
                  else next_from_archive(args.from_archive, args.initial_version))
        print(result)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
