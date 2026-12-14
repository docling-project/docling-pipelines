# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the custom OpenAPI schema generator."""

import copy
from typing import Any

from fastapi import FastAPI

from docpipe.api import openapi as openapi_module
from docpipe.api.openapi import _remove_nullable_keywords, build_custom_openapi


class TestRemoveNullableKeywords:
    """Tests for _remove_nullable_keywords."""

    def test_removes_nullable_key(self):
        result = _remove_nullable_keywords({"type": "string", "nullable": True})
        assert "nullable" not in result

    def test_collapses_single_item_anyof_null_union(self):
        schema = {"anyOf": [{"type": "string"}, {"type": "null"}]}
        result = _remove_nullable_keywords(schema)
        assert "anyOf" not in result
        assert result["type"] == "string"

    def test_preserves_multi_item_anyof_without_null(self):
        schema = {"anyOf": [{"type": "string"}, {"type": "integer"}]}
        result = _remove_nullable_keywords(schema)
        assert result["anyOf"] == [{"type": "string"}, {"type": "integer"}]

    def test_wraps_ref_in_allof_when_collapsing_anyof(self):
        schema = {"anyOf": [{"$ref": "#/components/schemas/Foo"}, {"type": "null"}]}
        result = _remove_nullable_keywords(schema)
        assert "anyOf" not in result
        assert result["allOf"] == [{"$ref": "#/components/schemas/Foo"}]

    def test_recurses_into_nested_dict(self):
        schema = {"properties": {"name": {"type": "string", "nullable": True}}}
        result = _remove_nullable_keywords(schema)
        assert "nullable" not in result["properties"]["name"]

    def test_recurses_into_list_values(self):
        schema = {"allOf": [{"type": "string", "nullable": True}]}
        result = _remove_nullable_keywords(schema)
        assert "nullable" not in result["allOf"][0]

    def test_non_dict_input_returned_unchanged(self):
        assert _remove_nullable_keywords("string") == "string"  # type: ignore[arg-type]

    def test_does_not_mutate_input(self):
        original = {"type": "string", "nullable": True, "properties": {"x": {"nullable": True}}}
        original_copy = copy.deepcopy(original)
        _remove_nullable_keywords(original)
        assert original == original_copy

    def test_does_not_mutate_nested_anyof_input(self):
        original = {"anyOf": [{"type": "string"}, {"type": "null"}]}
        original_copy = copy.deepcopy(original)
        _remove_nullable_keywords(original)
        assert original == original_copy

    def test_result_is_independent_of_input_reference(self):
        # Regression: callers that patch the *result* must not be writing to a stale
        # pre-copy reference. Verify result and input are distinct objects.
        original = {"type": "string", "nullable": True}
        result = _remove_nullable_keywords(original)
        result["injected"] = True
        assert "injected" not in original


def _install_schema(monkeypatch, schema: dict[str, Any]) -> FastAPI:
    """Return an app whose base schema from ``get_openapi`` is ``schema``."""
    monkeypatch.setattr(openapi_module, "get_openapi", lambda **_kwargs: copy.deepcopy(schema))
    return FastAPI(title="T", version="1")


class TestBuildCustomOpenapi:
    """Tests for the schema post-processing done by build_custom_openapi."""

    def test_schema_is_built_once_and_cached_on_the_app(self):
        """The first call stores the schema on the app; later calls return that same object."""
        app = FastAPI(title="T", version="1")

        @app.get("/ping")
        def ping() -> dict[str, str]:
            return {"status": "ok"}

        generator = build_custom_openapi(app)

        first = generator()

        assert app.openapi_schema is first
        assert generator() is first
        assert first["servers"] == [{"url": "/"}]

    def test_schema_without_components_or_paths_only_gets_relative_server(self, monkeypatch):
        """A base schema with neither components nor paths is returned with only the server pinned."""
        app = _install_schema(monkeypatch, {"openapi": "3.1.0", "info": {"title": "T", "version": "1"}})

        result = build_custom_openapi(app)()

        assert result == {"openapi": "3.1.0", "info": {"title": "T", "version": "1"}, "servers": [{"url": "/"}]}

    def test_http_validation_error_keeps_existing_description_and_required(self, monkeypatch):
        """An HTTPValidationError schema that already has a description and requires detail is left as is."""
        validation_error = {
            "description": "Custom description",
            "required": ["detail", "trace"],
            "properties": {"detail": {"type": "array"}, "trace": {"type": "string"}},
        }
        app = _install_schema(
            monkeypatch,
            {"openapi": "3.1.0", "components": {"schemas": {"HTTPValidationError": validation_error}}},
        )

        result = build_custom_openapi(app)()

        assert result["components"]["schemas"]["HTTPValidationError"] == validation_error

    def test_non_operation_entries_and_schemaless_content_are_left_untouched(self, monkeypatch):
        """Extensions, path-level fields, schemaless parameters/bodies and response-less operations pass through."""
        nullable = {"anyOf": [{"type": "string"}, {"type": "null"}]}
        paths = {
            "x-internal": True,
            "/items": {
                "summary": "Items",
                "parameters": [{"name": "tenant", "in": "header", "schema": nullable}],
                "get": {
                    "parameters": [
                        {"name": "filter", "in": "query", "content": {"application/json": {"schema": nullable}}}
                    ],
                    "requestBody": {"content": {"text/plain": {"example": "raw"}}},
                },
            },
            "/api/v1/job_runs/{job_run_id}": {"get": {"operationId": "get_job_run"}},
        }
        app = _install_schema(monkeypatch, {"openapi": "3.1.0", "paths": paths})

        result = build_custom_openapi(app)()

        assert result["paths"] == paths

    def test_schemas_inside_parameters_bodies_and_responses_are_cleaned(self, monkeypatch):
        """Nullable unions are removed from parameter, request body and response schemas; job_runs loses 422."""
        nullable = {"anyOf": [{"type": "integer"}, {"type": "null"}]}
        paths = {
            "/api/v1/job_runs": {
                "parameters": [{"name": "x", "in": "query", "schema": {"type": "string"}}],
                "post": {
                    "parameters": [{"name": "limit", "in": "query", "schema": nullable}],
                    "requestBody": {"content": {"application/json": {"schema": nullable}}},
                    "responses": {
                        "200": {"description": "OK", "content": {"application/json": {"schema": nullable}}},
                        "204": {"description": "No content"},
                        "422": {"description": "Validation Error"},
                    },
                },
            }
        }
        app = _install_schema(monkeypatch, {"openapi": "3.1.0", "paths": paths})

        result = build_custom_openapi(app)()

        assert result["paths"] == {
            "/api/v1/job_runs": {
                "post": {
                    "parameters": [{"name": "limit", "in": "query", "schema": {"type": "integer"}}],
                    "requestBody": {"content": {"application/json": {"schema": {"type": "integer"}}}},
                    "responses": {
                        "200": {"description": "OK", "content": {"application/json": {"schema": {"type": "integer"}}}},
                        "204": {"description": "No content"},
                    },
                },
            }
        }
