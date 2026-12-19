# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Names and help text of the platform metrics the runbook's alert thresholds refer to.

Every name here is exported on ``/metrics`` by the service that owns it. Keeping them in one module lets a test prove
that each metric named in the runbook exists.
"""

# Consumer lag (records not yet committed) per consumer group and topic, from the broker's committed offsets.
METRIC_CONSUMER_LAG = "slack_consumer_lag"
# Records retained in a dead-letter topic (high watermark minus low watermark).
METRIC_DEAD_LETTER_DEPTH = "slack_dead_letter_depth"
# Seconds from receiving a Socket Mode envelope to the broker confirming it (histogram).
METRIC_BRIDGE_PRODUCE_LATENCY = "slack_bridge_produce_latency_seconds"
# Socket Mode connections re-established after an outage.
METRIC_BRIDGE_RECONNECTS = "slack_bridge_reconnects_total"
# Bridge deliveries the broker rejected or that timed out, and records that could not even be queued.
METRIC_BRIDGE_DELIVERY_FAILURES = "slack_bridge_delivery_failures_total"
METRIC_BRIDGE_PRODUCE_ERRORS = "slack_bridge_produce_errors_total"
# Router deliveries that failed (the record stays uncommitted and is retried).
METRIC_ROUTER_DELIVERY_FAILURES = "slack_router_delivery_failures_total"
# HTTP 429 responses from the Slack Web API, by calling component.
METRIC_SLACK_429 = "slack_http_429_total"
# Seconds spent in one stage of one service (histogram).
METRIC_STAGE_DURATION = "slack_stage_duration_seconds"
# Lag samples that failed (the lag gauge then keeps its last value).
METRIC_LAG_SAMPLE_ERRORS = "slack_lag_sample_errors_total"

METRIC_HELP: dict[str, str] = {
    METRIC_CONSUMER_LAG: "Records not yet committed by a consumer group, per topic",
    METRIC_DEAD_LETTER_DEPTH: "Records retained in a dead-letter topic",
    METRIC_BRIDGE_PRODUCE_LATENCY: "Seconds from receiving an envelope to the broker confirming it",
    METRIC_BRIDGE_RECONNECTS: "Socket Mode connections re-established after an outage",
    METRIC_BRIDGE_DELIVERY_FAILURES: "Bridge deliveries that failed or timed out",
    METRIC_BRIDGE_PRODUCE_ERRORS: "Bridge records that could not be queued for delivery",
    METRIC_ROUTER_DELIVERY_FAILURES: "Router deliveries that failed",
    METRIC_SLACK_429: "HTTP 429 responses from the Slack Web API by component",
    METRIC_STAGE_DURATION: "Seconds spent in one stage of one service",
    METRIC_LAG_SAMPLE_ERRORS: "Consumer lag samples that failed",
}

# Stage labels (``stage``) used with METRIC_STAGE_DURATION, by ``service`` label.
STAGES_ROUTER = ("classify", "deliver", "commit")
STAGES_ANSWERER = ("lease", "retrieve", "thread_context", "synthesize", "post")
STAGES_REPLAY = ("scan", "produce")
