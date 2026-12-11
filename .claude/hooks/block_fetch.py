"""PreToolUse hook: stop shell commands that run a paid tweet fetch.

Reads the tool call as JSON on stdin. Exit code 2 blocks it and shows stderr to
Claude. It catches ordinary CLI use only, not a button click or a direct Python
call, so the rule in CLAUDE.md still applies.
"""
import json
import re
import sys

# The fetcher CLI (as a module or a file) followed by one of its commands
CLI = re.compile(r"""(?:fetching\.fetcher|fetcher\.py)["']?\s+["']?(fetch|backtest|rebuild)\b""",
                 re.IGNORECASE)
SEPARATORS = re.compile(r"&&|\|\||[;|\n&]")


def spends_credits(command: str) -> bool:
    """True if any part of the command line would call Apify."""
    joined = re.sub(r"[\\`]\r?\n", " ", command)  # line continuations
    for part in SEPARATORS.split(joined):
        for match in CLI.finditer(part):
            if match.group(1).lower() == "rebuild":  # free unless it looks up threads
                if "--fill-threads" in part:
                    return True
            elif "--dry-run" not in part:
                return True
    return False


def main() -> int:
    try:
        command = json.load(sys.stdin)["tool_input"]["command"]
    except (ValueError, KeyError, TypeError):
        return 0
    if spends_credits(command):
        print("Blocked: this command spends the user's Apify credits. 'status' and "
              "'--dry-run' are free. Ask the user to run it themselves.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
