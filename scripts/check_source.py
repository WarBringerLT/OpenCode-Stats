"""Read-only database compatibility check; prints no conversation contents."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from analytics import read_stats  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description="Check an OpenCode V2 source database read-only.")
    parser.add_argument("database", nargs="?", default=Path.home() / ".local/share/opencode/opencode.db")
    args = parser.parse_args()
    result = read_stats(str(args.database))
    print(f"Compatible source: {result['sessions']} sessions, "
          f"{sum(result['messages'].values())} messages, "
          f"{len(result['projects'])} displayed projects.")


if __name__ == "__main__":
    main()
