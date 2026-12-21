#!/bin/sh
# Create the Slack topics next to the core kafka-init topics. Safe to re-run: topics are created with
# --if-not-exists and retention is re-applied to the existing topics afterwards.
set -eu

: "${KAFKA_INPUT_TOPIC:?KAFKA_INPUT_TOPIC environment variable is required}"
BOOTSTRAP="${KAFKA_BOOTSTRAP_SERVERS:-${KAFKA_BOOTSTRAP_SERVER:-kafka:29092}}"
INGEST_DLQ_TOPIC="${DOCPIPE_EVENT_DLQ_TOPIC:-${KAFKA_INPUT_TOPIC}.dlq}"
WORKING_RETENTION_MS="${SLACK_WORKING_RETENTION_MS:-604800000}"
DLQ_RETENTION_MS="${SLACK_DLQ_RETENTION_MS:-1209600000}"
PARTITIONS="${SLACK_TOPIC_PARTITIONS:-1}"
KAFKA_BIN="${KAFKA_BIN:-/opt/kafka/bin}"

for value in "$WORKING_RETENTION_MS" "$DLQ_RETENTION_MS" "$PARTITIONS"; do
  case "$value" in
    '' | *[!0-9]*) printf 'Retention and partition settings must be positive integers, got: %s\n' "$value" >&2; exit 1 ;;
    *[!0]*) ;; # digits only with at least one non-zero digit: positive
    *) printf 'Retention and partition settings must be positive integers, got: %s\n' "$value" >&2; exit 1 ;;
  esac
done

for topic in "$KAFKA_INPUT_TOPIC" "$INGEST_DLQ_TOPIC"; do
  case "$topic" in
    '' | -* | .* | *[!A-Za-z0-9._-]*)
      printf 'Topic name must be a valid Kafka identifier, got: %s\n' "$topic" >&2
      exit 1
      ;;
  esac
done

# create_topic NAME RETENTION_MS: log compaction is never enabled (the raw key is a thread anchor, not unique).
create_topic() {
  printf '\n=== Creating topic: %s (retention.ms=%s) ===\n' "$1" "$2"
  "$KAFKA_BIN/kafka-topics.sh" --bootstrap-server "$BOOTSTRAP" \
    --create --topic "$1" --partitions "$PARTITIONS" --replication-factor 1 --if-not-exists \
    --config "retention.ms=$2" --config cleanup.policy=delete
  "$KAFKA_BIN/kafka-configs.sh" --bootstrap-server "$BOOTSTRAP" \
    --alter --entity-type topics --entity-name "$1" --add-config "retention.ms=$2,cleanup.policy=delete"
}

# set_retention NAME RETENTION_MS: topic owned by core; only retention.ms is touched.
set_retention() {
  printf '\n=== Setting retention.ms=%s on core topic: %s ===\n' "$2" "$1"
  "$KAFKA_BIN/kafka-configs.sh" --bootstrap-server "$BOOTSTRAP" \
    --alter --entity-type topics --entity-name "$1" --add-config "retention.ms=$2"
}

create_topic slack.raw "$WORKING_RETENTION_MS"
create_topic slack.questions "$WORKING_RETENTION_MS"
create_topic slack.questions.dlq "$DLQ_RETENTION_MS"
set_retention "$KAFKA_INPUT_TOPIC" "$WORKING_RETENTION_MS"
set_retention "$INGEST_DLQ_TOPIC" "$DLQ_RETENTION_MS"

printf '\n=== Kafka topics after Slack initialization ===\n'
"$KAFKA_BIN/kafka-topics.sh" --bootstrap-server "$BOOTSTRAP" --list
