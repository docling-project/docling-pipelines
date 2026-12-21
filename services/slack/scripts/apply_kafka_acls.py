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
import re
import shlex
import subprocess  # nosec B404 - runs the operator-supplied kafka-acls.sh with an argument list, never a shell
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from string import Template
from typing import Literal, TypedDict

import yaml

DEFAULT_ACL_FILE = Path(__file__).resolve().parents[1] / "acl" / "kafka-acls.yaml"
ResourceType = Literal["Topic", "Group"]
_RESOURCE_FLAGS: dict[ResourceType, str] = {"Topic": "--topic", "Group": "--group"}
_VALID_RESOURCE_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]*$")


class AclEntry(TypedDict):
    """One Kafka ACL grant loaded from ``acl/kafka-acls.yaml``."""

    principal: str
    resource_type: ResourceType
    resource_name: str
    operations: list[str]


def load_acls(*, acl_file: Path, environ: Mapping[str, str]) -> list[AclEntry]:
    """Load the ACL YAML file and expand ``${VAR}`` placeholders in each ``resource_name``.

    YAML is parsed before template substitution so environment values cannot inject additional YAML entries or alter
    other fields. Every expanded ``resource_name`` is validated as a safe Kafka topic or consumer-group identifier.

    Args:
        acl_file: Path to the YAML ACL definition file.
        environ: Mapping providing values for ``${VAR}`` placeholders in ``resource_name``.

    Returns:
        Validated list of :class:`AclEntry` dictionaries ready for :func:`build_commands`.

    Raises:
        KeyError: A placeholder referenced in ``resource_name`` is missing from ``environ``.
        ValueError: The YAML structure is invalid, a referenced environment variable is empty, or an expanded
            ``resource_name`` is not a valid Kafka resource identifier.
    """
    document = yaml.safe_load(acl_file.read_text(encoding="utf-8"))
    if not isinstance(document, Mapping) or not isinstance(document.get("acls"), list):
        msg = "ACL file must be a mapping containing an 'acls' list"
        raise ValueError(msg)

    acls: list[AclEntry] = []
    for raw_entry in document["acls"]:
        acls.append(_parse_acl_entry(raw_entry=raw_entry, environ=environ))
    return acls


def build_commands(
    *, acls: Sequence[AclEntry], bootstrap_server: str, command_config: str | None, kafka_acls: str
) -> list[list[str]]:
    """Return one ``kafka-acls.sh --add`` argument list per ACL entry.

    Args:
        acls: Sequence of validated ACL entries.
        bootstrap_server: Kafka broker ``host:port`` passed to ``--bootstrap-server``.
        command_config: Optional path to admin client properties passed to ``--command-config``.
        kafka_acls: Executable name or path for ``kafka-acls.sh``.

    Returns:
        List of argument vectors, one per ACL entry.

    Raises:
        KeyError: An entry carries an unsupported ``resource_type``.
    """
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
    """Print (``--dry-run``) or execute the ``kafka-acls.sh`` commands for every ACL entry.

    Args:
        argv: Optional CLI argument sequence; defaults to ``sys.argv[1:]``.

    Returns:
        Zero on success.

    Raises:
        KeyError: A required placeholder environment variable is missing.
        ValueError: An ACL entry or expanded resource name is invalid.
        subprocess.CalledProcessError: ``kafka-acls.sh`` exits with a non-zero status when not in ``--dry-run`` mode.
    """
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
        sys.stdout.write(shlex.join(command) + "\n")
        if not args.dry_run:
            subprocess.run(command, check=True)  # nosec B603
    return 0


def _parse_acl_entry(*, raw_entry: object, environ: Mapping[str, str]) -> AclEntry:
    """Validate one parsed YAML ACL entry and expand its ``resource_name``."""
    if not isinstance(raw_entry, Mapping):
        msg = "each ACL entry must be a mapping"
        raise ValueError(msg)

    principal = raw_entry.get("principal")
    resource_type = raw_entry.get("resource_type")
    raw_resource_name = raw_entry.get("resource_name")
    raw_operations = raw_entry.get("operations")

    if not isinstance(principal, str) or not principal:
        msg = "ACL entry 'principal' must be a non-empty string"
        raise ValueError(msg)
    if resource_type not in _RESOURCE_FLAGS:
        msg = f"unsupported ACL resource_type: {resource_type!r}"
        raise ValueError(msg)
    if not isinstance(raw_resource_name, str):
        msg = "ACL entry 'resource_name' must be a string"
        raise ValueError(msg)
    if (
        not isinstance(raw_operations, list)
        or not raw_operations
        or not all(isinstance(op, str) and op for op in raw_operations)
    ):
        msg = "ACL entry 'operations' must be a non-empty list of strings"
        raise ValueError(msg)

    resource_name = _expand_resource_name(template_text=raw_resource_name, environ=environ)
    typed_resource_type: ResourceType = "Topic" if resource_type == "Topic" else "Group"
    return AclEntry(
        principal=principal,
        resource_type=typed_resource_type,
        resource_name=resource_name,
        operations=list(raw_operations),
    )


def _expand_resource_name(*, template_text: str, environ: Mapping[str, str]) -> str:
    """Expand ``${VAR}`` placeholders in a single ``resource_name`` and validate the Kafka identifier."""
    template = Template(template_text)
    for identifier in template.get_identifiers():
        if identifier not in environ:
            raise KeyError(identifier)
        if not environ[identifier]:
            msg = f"environment variable {identifier!r} must be a non-empty string"
            raise ValueError(msg)
    expanded = template.substitute(environ)
    if not _VALID_RESOURCE_NAME.fullmatch(expanded):
        msg = f"invalid Kafka resource_name {expanded!r}: must match {_VALID_RESOURCE_NAME.pattern}"
        raise ValueError(msg)
    return expanded


if __name__ == "__main__":
    sys.exit(main())
