# Spec Delta

## Purpose

Records how the in-process Slack RAG bot relates to the Kafka services once they replace its Socket Mode path. Polling
and one-shot modes are unchanged.

## ADDED Requirements

### Requirement: In-process Socket Mode is superseded by the Kafka services
After the answerer cutover completes, the bot's `--socket-mode` SHALL be retired or marked deprecated, and `scripts/slack_bot.sh` and the Slack RAG demo guide SHALL name the Kafka services as the supported live path. Channel polling (`--channel`) and one-shot querying (`--ask`) SHALL remain available.

#### Scenario: Socket Mode is started after cutover
- **WHEN** the bot is started with `--socket-mode` after the answerer cutover
- **THEN** it either exits with an error naming the Kafka services or logs a deprecation notice naming them before running

#### Scenario: Polling and one-shot modes are unaffected
- **WHEN** the bot is started with `--channel` or `--ask`
- **THEN** it behaves as before and does not require Kafka

### Requirement: Thread-level collections are not shared with message-level rows
The bot's thread-level documents (`slack://<channel>/thread/<ts>`) SHALL NOT be written to a collection that the Kafka ingest flow writes message-level rows to. The demo guide SHALL state that the in-process bot and the Kafka services must use separate collections.

#### Scenario: Guide separates the two collection sets
- **WHEN** a reader follows the demo guide to run the in-process bot beside the Kafka services
- **THEN** the guide directs them to use different collection names for the bot and for the Kafka ingest flow
