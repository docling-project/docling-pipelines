"""Register the event schema with Schema Registry."""

import argparse
import json
import logging
import os
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

SCHEMA_REGISTRY_URL = os.environ["SCHEMA_REGISTRY_URL"].rstrip("/")


def register_schema(*, topic: str, schema_file: str) -> None:
    subject = quote(f"{topic}-value", safe="")
    schema = Path(schema_file).read_text(encoding="utf-8")
    request = Request(
        f"{SCHEMA_REGISTRY_URL}/subjects/{subject}/versions",
        data=json.dumps({"schema": schema, "schemaType": "JSON"}).encode("utf-8"),
        headers={"Content-Type": "application/vnd.schemaregistry.v1+json"},
        method="POST",
    )

    with urlopen(request, timeout=5) as response:
        result = json.load(response)
    logger.info("Registered %s for %s (id=%s)", schema_file, subject, result["id"])


def main() -> None:
    parser = argparse.ArgumentParser(description="Register a JSON schema with Schema Registry for one or more topics.")
    parser.add_argument("args", nargs="+", help="Topics followed by schema file, or topics with --schema-file.")
    parser.add_argument("--schema-file", "-s", dest="schema_file", default=None, help="Path to the JSON schema file.")
    parsed_args = parser.parse_args()

    if parsed_args.schema_file:
        schema_file = parsed_args.schema_file
        topics = parsed_args.args
    else:
        if len(parsed_args.args) < 2:
            parser.error("Must provide at least one topic and a schema file.")
        schema_file = parsed_args.args[-1]
        topics = parsed_args.args[:-1]

    for topic in topics:
        topic_clean = topic.strip()
        if not topic_clean:
            continue
        try:
            register_schema(topic=topic_clean, schema_file=schema_file)
        except Exception as error:
            logger.exception("Failed to register schema for topic %s", topic_clean)
            raise SystemExit(1) from error


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
