#!/usr/bin/env python3
# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Render or apply acl/kafka-acls.yaml with the Kafka ``kafka-acls.sh`` tool.

The local Compose broker has no authorizer and does not enforce ACLs. Use this against a cluster with authorization
enabled. ``${KAFKA_INPUT_TOPIC}`` and ``${KAFKA_GROUP_ID}`` in the file are expanded from the environment.

Examples::

    KAFKA_INPUT_TOPIC=docpipe.input KAFKA_GROUP_ID=docpipe-event-consumer \\
      uv run --extra ops python scripts/apply_kafka_acls.py --bootstrap-server broker:9092 --dry-run
"""

import argparse
import os
import subprocess  # nosec B404 - runs the operator-supplied kafka-acls.sh with an argument list, never a shell
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from string import Template
from typing import Any

import yaml

DEFAULT_ACL_FILE = Path(__file__).resolve().parents[1] / "acl" / "kafka-acls.yaml"
_RESOURCE_FLAGS = {"Topic": "--topic", "Group": "--group"}


def load_acls(*, acl_file: Path, environ: Mapping[str, str]) -> list[dict[str, Any]]:
    """Load the ACL file and expand ``${VAR}`` references from ``environ`` (a missing variable raises ``KeyError``)."""
    text = Template(acl_file.read_text(encoding="utf-8")).substitute(environ)
    document = yaml.safe_load(text)
    acls: list[dict[str, Any]] = document["acls"]
    return acls


def build_commands(
    *, acls: Sequence[Mapping[str, Any]], bootstrap_server: str, command_config: str | None, kafka_acls: str
) -> list[list[str]]:
    """Return one ``kafka-acls.sh --add`` argument list per ACL entry."""
    commands: list[list[str]] = []
    for acl in acls:
        command = [kafka_acls, "--bootstrap-server", bootstrap_server]
        if command_config:
            command += ["--command-config", command_config]
        command += ["--add", "--allow-principal", acl["principal"]]
        for operation in acl["operations"]:
            command += ["--operation", operation]
        command += [_RESOURCE_FLAGS[acl["resource_type"]], acl["resource_name"]]
        commands.append(command)
    return commands


def main(argv: Sequence[str] | None = None) -> int:
    """Print (``--dry-run``) or run the ``kafka-acls.sh`` commands for every ACL entry."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else None)
    parser.add_argument("--acl-file", type=Path, default=DEFAULT_ACL_FILE)
    parser.add_argument("--bootstrap-server", required=True)
    parser.add_argument("--command-config", help="Client properties file with the admin credentials")
    parser.add_argument("--kafka-acls", default="kafka-acls.sh", help="Path to the kafka-acls.sh tool")
    parser.add_argument("--dry-run", action="store_true", help="Print the commands without running them")
    args = parser.parse_args(argv)

    acls = load_acls(acl_file=args.acl_file, environ=os.environ)
    commands = build_commands(
        acls=acls,
        bootstrap_server=args.bootstrap_server,
        command_config=args.command_config,
        kafka_acls=args.kafka_acls,
    )
    for command in commands:
        sys.stdout.write(" ".join(command) + "\n")
        if not args.dry_run:
            subprocess.run(command, check=True)  # nosec B603
    return 0


if __name__ == "__main__":
    sys.exit(main())
