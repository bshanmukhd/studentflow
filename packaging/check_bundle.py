"""Fail if a built package contains secrets or local data.

    python packaging/check_bundle.py dist/StudentFlow.app [--env-file ~/studentflow/.env]

Checks every file (binaries too) for: .env files, databases, the user's data folder, private keys and password
assignments, and, with --env-file, every value of that file (SAP host, user, password …). Names the file and the
key that matched, never the value.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

BAD_NAMES = re.compile(r"(^|/)(\.env(\..*)?|.*\.duckdb(\.wal)?|studentflow\.log|groups\.yaml)$")
ALLOWED = {"config/groups.yaml"}  # the shipped default groups, not the user's
BAD_BYTES = {re.compile(rb"-----BEGIN (RSA |EC )?PRIVATE KEY-----\r?\n[A-Za-z0-9+/]{40}"): "a private key",  # the header alone is in TLS libraries
             re.compile(rb"(SAP_PASSWORD|_PASSWD)=[^\s\x00]"): "a password assignment"}


def env_values(path: Path) -> dict[str, bytes]:
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        k, sep, v = line.partition("=")
        v = v.strip().strip('"').strip("'")
        if sep and not k.strip().startswith("#") and len(v) >= 4:  # "101", "443" are everywhere
            out[k.strip()] = v.encode()
    return out


def check(root: Path, secrets: dict[str, bytes]) -> list[str]:
    problems = []
    for f in sorted(p for p in root.rglob("*") if p.is_file() and not p.is_symlink()):
        rel = f.relative_to(root).as_posix()
        if BAD_NAMES.search(rel) and not any(rel.endswith(a) for a in ALLOWED):
            problems.append(f"{rel}: file must not be shipped")
        data = f.read_bytes()
        problems += [f"{rel}: contains {what}" for pat, what in BAD_BYTES.items() if pat.search(data)]
        problems += [f"{rel}: contains the value of {k} from the env file" for k, v in secrets.items() if v in data]
    return problems


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("bundle", type=Path)
    ap.add_argument("--env-file", type=Path)
    a = ap.parse_args()
    secrets = env_values(a.env_file.expanduser()) if a.env_file else {}
    problems = check(a.bundle, secrets)
    for p in problems:
        print("FAIL", p)
    print(f"{'FAILED' if problems else 'OK'}: {a.bundle} ({len(secrets)} env values checked)")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
