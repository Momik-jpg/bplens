"""Terminal colors for bplens output (respects NO_COLOR and --color)."""

from __future__ import annotations

import os
import re
import sys

RESET = "\033[0m"
DIM = "\033[2m\033[37m"
BOLD = "\033[1m"
CYAN = "\033[36m"
MAGENTA = "\033[1;35m"
GREEN = "\033[32m"
RED = "\033[31m"
YELLOW = "\033[33m"
BLUE = "\033[1;34m"

_KEYWORDS = re.compile(
    r"^(\s*)(on|function|macro|if|else|sequence|multigate|switch|case|goto|return|local|pass|unconnected)\b")
_STRING = re.compile(r'"(?:[^"\\]|\\.)*"')
_NUMBER = re.compile(r"(?<![\w#.])(-?\d+(?:\.\d+)?)(?![\w])")


def enabled(mode: str = "auto", stream=None) -> bool:
    stream = stream or sys.stdout
    if mode == "always":
        return _enable_windows()
    if mode == "never" or os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        return _enable_windows()
    return hasattr(stream, "isatty") and stream.isatty() and _enable_windows()


def _enable_windows() -> bool:
    if os.name == "nt":
        os.system("")  # turns on ANSI escape handling in the Windows console
    return True


def _line(line: str) -> str:
    stripped = line.lstrip()
    if stripped.startswith("//") or stripped.startswith("#"):
        return f"{DIM}{line}{RESET}"
    if line.startswith("==="):
        return f"{MAGENTA}{line}{RESET}"
    if line and not line[0].isspace() and line.split(" ")[0] in (
            "components:", "variables:", "implements") or (line.endswith(":") and not line[0].isspace()
                                                           and " " not in line):
        return f"{BOLD}{line}{RESET}"
    if line and not line[0].isspace() and ("Blueprint" in line.split(" ")[0]):
        return f"{BLUE}{line}{RESET}"
    code, sep, comment = line.partition("  //")
    code = _STRING.sub(lambda m: f"{GREEN}{m.group(0)}{RESET}", code)
    code = _NUMBER.sub(lambda m: f"{YELLOW}{m.group(1)}{RESET}", code)
    code = _KEYWORDS.sub(lambda m: f"{m.group(1)}{CYAN}{m.group(2)}{RESET}", code)
    if "@" in code:
        code = re.sub(r"(@\S+)", f"{DIM}\\1{RESET}", code)
    return code + (f"{DIM}{sep}{comment}{RESET}" if sep else "")


def highlight(text: str) -> str:
    return "\n".join(_line(l) for l in text.split("\n"))


def diff(text: str) -> str:
    out = []
    for line in text.splitlines(keepends=True):
        if line.startswith("+") and not line.startswith("+++"):
            out.append(f"{GREEN}{line.rstrip(chr(10))}{RESET}\n")
        elif line.startswith("-") and not line.startswith("---"):
            out.append(f"{RED}{line.rstrip(chr(10))}{RESET}\n")
        elif line.startswith("@@"):
            out.append(f"{CYAN}{line.rstrip(chr(10))}{RESET}\n")
        elif line.startswith(("+++", "---")):
            out.append(f"{BOLD}{line.rstrip(chr(10))}{RESET}\n")
        else:
            out.append(line)
    return "".join(out)
