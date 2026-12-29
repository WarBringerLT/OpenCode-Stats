"""Advance a three-digit decimal odometer version for the next merged-PR release."""
from __future__ import annotations

import argparse
import re


def next_version(current: str) -> str:
    value = current.removeprefix("v")
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", value)
    if not match:
        raise ValueError("Version must have the form major.minor.patch.")
    major, minor, patch = (int(part) for part in match.groups())
    if max(major, minor, patch) > 9:
        raise ValueError("Odometer version digits must each be between 0 and 9.")
    if patch < 9:
        patch += 1
    else:
        patch = 0
        if minor < 9:
            minor += 1
        else:
            minor = 0
            major += 1
    return f"{major}.{minor}.{patch}"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-version", required=True)
    args = parser.parse_args()
    try:
        print(next_version(args.from_version))
    except ValueError as exc:
        parser.error(str(exc))
