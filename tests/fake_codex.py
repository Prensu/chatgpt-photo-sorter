#!/usr/bin/env python3
"""Offline Codex CLI double. Only invoked inside the temporary integration workspace."""

import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
root = Path(__file__).resolve().parent
if args == ["login", "status"]:
    print("Logged in using " + ("an API key" if (root / "api-key").exists() else "ChatGPT"), file=sys.stderr)
    sys.exit(0)
assert not os.getenv("OPENAI_API_KEY") and not os.getenv("CODEX_API_KEY")
assert args[0] == "exec" and args[-1] == "-"
assert "--ignore-user-config" in args and "--ephemeral" in args and "--skip-git-repo-check" in args
assert args[args.index("--sandbox") + 1] == "read-only"
assert "shell_tool" in args and "apps" in args and "plugins" in args
grid = Path(args[args.index("--image") + 1])
assert grid.read_bytes().startswith(b"\xff\xd8")
assert set(os.listdir()) == {"grid.jpg", "schema.json"}
prompt = sys.stdin.read()
assert "Folder definitions" in prompt and "private-name" not in prompt and str(root) not in prompt
schema = json.loads(Path(args[args.index("--output-schema") + 1]).read_text())
assert set(schema["required"]) == set(schema["properties"]) and not schema["additionalProperties"]
labels = {}
for i, spec in schema["properties"].items():
    options = spec["enum"]
    labels[i] = next((key for key in ["travel", "vtravel"] if key in options), options[0])
with (root / "calls").open("a") as log:
    print(json.dumps(list(labels)), file=log)
if (root / "fail").exists() and "20" in labels:
    print("usage limit reached", file=sys.stderr)
    sys.exit(1)
if (root / "incomplete").exists():
    labels.pop(next(iter(labels)))
Path(args[args.index("--output-last-message") + 1]).write_text(json.dumps(labels))
