## Context

PR #971 extracts shared Docker Compose service definitions into `deployments/docker/services/` (`docling-serve`, `ollama`, `opensearch`, `postgres`) and standardizes the `all-in-one-deployment`, `event-streaming`, `openlineage`, and `opentelemetry` stacks to include them. In addition, the sample stacks (`event-streaming`, `openlineage`, `opentelemetry`) now use the default `cpu` image profile so `docker_full_flow.json` runs `docling_library` in-container, include `opensearch-dashboards`, and standardize one-shot init service naming (`ollama-init`, `schema-registry-init`).

## Goals / Non-Goals

**Goals:**
- Record the spec-level behavioral deltas across all five Docker deployment capabilities using the standard `openspec/changes/<name>/` and `openspec archive` workflow.
- Preserve existing requirement contracts outside the refactored Compose details.

**Non-Goals:**
- Modifying any Compose files, Python code, or runtime behavior in this OpenSpec change (those changes are already committed on the PR branch).
- Expanding `DocpipeConfigLoader` to interpolate `${...}` placeholders (documented as a manual workaround in `all-in-one-deployment/README.md`).

## Decisions

- **Use `RENAMED` + `MODIFIED` deltas for the three sample deployment specs**: Renaming `Slim Backend Deployment ...` to `Backend Deployment ...` keeps requirement names aligned with the default `cpu` build profile without leaving stale duplicate requirements.
- **Archive directly after strict validation**: All five Compose stacks and READMEs are already implemented and verified on the branch, so archiving keeps `openspec/specs/` and `openspec/changes/archive/` consistent within PR #971.
