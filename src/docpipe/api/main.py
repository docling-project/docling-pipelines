# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""FastAPI application main entry point.

This module configures the FastAPI application with:
- Transaction middleware for request tracking across the application
- Security headers middleware for enhanced security
- CORS middleware for cross-origin resource sharing
- Standardized error handlers following IBM Cloud standards
- OAuth2/OIDC authentication with LDAP support
"""

import logging
import os
import shutil
import subprocess  # nosec B404
import sys
import time
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, NoReturn, cast
from urllib.parse import unquote

import httpx
import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.routing import iter_route_contexts
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.routing import get_route_path

from docpipe.api.api_router import api_router
from docpipe.api.auth.bootstrap_auth import BootstrapAdminAuthenticator
from docpipe.api.auth.config import get_auth_settings
from docpipe.api.auth.dependencies import CSRF_HEADER, get_current_user, require_session
from docpipe.api.auth.jwt_handler import JWTClaims, JWTConfig, create_access_token
from docpipe.api.auth.ldap_auth import LDAPAuthenticator, LDAPConfig
from docpipe.api.auth.models import AuthConfigResponse, LoginRequest, LoginResponse, User, is_valid_username
from docpipe.api.auth.oauth2_config import get_oauth2_config
from docpipe.api.auth.oauth2_provider import group_claim_names
from docpipe.api.auth.oauth2_routes import list_enabled_providers
from docpipe.api.auth.oauth2_routes import router as oauth2_router
from docpipe.api.auth.ports import AuthenticatorPort
from docpipe.api.auth.session_cookie import clear_session_cookie, set_session_cookie
from docpipe.api.auth.startup_validation import validate_auth_startup
from docpipe.api.dependencies import create_retrieval_services
from docpipe.api.middleware.api_logging_middleware import ApiLoggingMiddleware
from docpipe.api.middleware.error_handler import (
    docpipe_exception_handler,
    generic_exception_handler,
    http_exception_handler,
    validation_exception_handler,
)
from docpipe.api.middleware.payload_validation import PayloadValidationMiddleware
from docpipe.api.middleware.rate_limit import (
    get_client_ip,
    login_retry_after,
    record_failed_login,
    reset_login_failures,
)
from docpipe.api.middleware.security_headers import SecurityHeadersMiddleware
from docpipe.api.middleware.transaction_middleware import TransactionMiddleware
from docpipe.api.openapi import build_custom_openapi
from docpipe.api.routes.retrieval import retrieval_v1_router, retrieval_v2_router
from docpipe.core.constants.constants import EnvironmentVariables
from docpipe.core.event_streaming.factory import EventStreamingFactory
from docpipe.core.job_management.adapters.config.job_management_factory import get_default_factory
from docpipe.exceptions.docpipe_exceptions import DocpipeException, ExternalServiceError
from docpipe.utils.infrastructure.audit import sanitize_for_log
from docpipe.utils.infrastructure.logging import (
    configure_third_party_loggers,
    set_dpk_log_level_from_ds_log_level,
    setup_logging,
)

set_dpk_log_level_from_ds_log_level()
setup_logging()
log_level_name = os.getenv(EnvironmentVariables.DS_LOG_LEVEL, "INFO").upper()
log_level = logging.getLevelName(log_level_name)
_handler = logging.StreamHandler(sys.stdout)
configure_third_party_loggers(log_level=log_level, handler=_handler)

logger = logging.getLogger(__name__)

# Hop-by-hop headers must not be forwarded by a proxy — they are connection-level
# and meaningful only between two adjacent nodes. Forwarding them intact causes
# content-length / transfer-encoding mismatches and broken chunked responses.
_HOP_BY_HOP_HEADERS: frozenset[str] = frozenset(
    {
        "connection",
        "content-length",  # httpx recomputes from actual body; forwarding causes duplicate header
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailers",
        "transfer-encoding",
        "upgrade",
    }
)


def _wait_for_bff(*, bff_url: str, retries: int = 20, delay: float = 0.2) -> bool:
    """Poll the BFF /health endpoint until it responds with a 2xx status.

    Args:
        bff_url: Base URL of the BFF server (e.g. http://localhost:3001).
        retries: Maximum number of attempts before giving up.
        delay: Seconds to wait between attempts.

    Returns:
        True if the BFF became healthy within the retry budget, False otherwise.
    """
    for _ in range(retries):
        try:
            response = httpx.get(f"{bff_url}/health", timeout=0.5)
            if 200 <= response.status_code < 300:
                return True
        except httpx.TransportError:
            pass
        time.sleep(delay)
    return False


def _start_bff() -> tuple[subprocess.Popen | None, str]:
    """Start the bundled BFF (Node/Express) sidecar.

    The BFF bundle is shipped inside the wheel at docpipe/api/bff/server.cjs.
    It only requires `node` — no npm or node_modules needed at runtime.
    No-op if node is not available or the bundle is missing (e.g. wheel built without npm).
    No-op if BFF_URL is already set in the environment (e.g. injected by a pod spec or
    docker-compose), which means the BFF is already running as a separate container.

    Returns:
        A (process, bff_url) tuple. Both are empty/None when the sidecar is not started.
        The caller falls back to the BFF_URL environment variable when the returned URL
        is empty (e.g. external BFF pre-configured via docker-compose or k8s env injection).
    """
    if os.getenv("BFF_URL"):
        logger.info("BFF_URL already set - skipping sidecar start (external BFF assumed)")
        return None, ""

    bff_bundle = Path(__file__).parent / "bff" / "server.cjs"
    if not bff_bundle.exists():
        logger.warning("BFF not started: bff/server.cjs not found in wheel")
        return None, ""
    node_bin = shutil.which("node")
    if not node_bin:
        logger.warning("BFF not started: node not found in PATH")
        return None, ""

    bff_port = int(os.getenv("BFF_PORT", "3001"))
    fastapi_port = int(os.getenv("FASTAPI_PORT", "8080"))
    env = {
        **os.environ,
        "BACKEND_API_URL": f"http://localhost:{fastapi_port}",
        "BFF_PORT": str(bff_port),
    }
    logger.info("Starting BFF sidecar on port %d...", bff_port)
    # Inherit parent stdout/stderr (stdout=None, stderr=None is the default, stated
    # explicitly for clarity). Using subprocess.PIPE without a reader thread would
    # fill the OS pipe buffer (~64 KB) and deadlock the child process under load.
    process = subprocess.Popen(  # nosec B603
        [node_bin, str(bff_bundle)],
        env=env,
        stdout=None,
        stderr=None,
    )
    bff_url = f"http://localhost:{bff_port}"
    if not _wait_for_bff(bff_url=bff_url):
        logger.warning("BFF sidecar did not become healthy within startup budget - continuing anyway")
    logger.info("BFF sidecar started (pid=%d)", process.pid)
    return process, bff_url


def _initialize_platform_services() -> None:
    """Initialize storage, secret providers and audit handlers, failing startup on a storage error."""
    try:
        get_default_factory().initialize_storage()
    except Exception as exc:
        msg = f"STARTUP ERROR — storage initialization failed: {exc}"
        print(msg, file=sys.stderr, flush=True)
        logger.error("Storage initialization failed during startup: %s", exc)
        raise
    # Register secret providers (no-op when secrets.vault.enabled=false in config)
    from docpipe.integrations.secrets.vault_initializer import initialize_secret_providers

    initialize_secret_providers()
    # Build the audit handlers now so a bad audit.file shows up at start-up (fail-open: stdout stays active)
    from docpipe.utils.infrastructure.audit import initialize_audit_logger

    initialize_audit_logger()


def _create_bff_client(*, started_bff_url: str) -> httpx.AsyncClient | None:
    """Build the shared BFF client, or return ``None`` when no BFF URL is known.

    The client is reused across all ``proxy_to_bff`` requests so the connection pool is kept
    and TCP setup is paid once. The URL comes from the sidecar, or falls back to a
    pre-configured external ``BFF_URL`` (set by docker-compose / k8s before the process starts).
    """
    bff_url = (started_bff_url or os.getenv("BFF_URL", "")).rstrip("/")
    return httpx.AsyncClient(timeout=30.0, base_url=bff_url) if bff_url else None


def _register_custom_operators_path() -> None:
    """Add the custom operators catalog to ``DOCPIPE_CUSTOM_OPERATORS`` for runtime discovery."""
    from docpipe.utils.infrastructure.filesystem import get_data_path

    custom_operators_dir = get_data_path(sub_dir="/custom_operators")
    existing_custom_ops = os.getenv(EnvironmentVariables.DOCPIPE_CUSTOM_OPERATORS, "")
    custom_op_paths = [p for p in existing_custom_ops.split(",") if p.strip()]
    if custom_operators_dir not in custom_op_paths:
        custom_op_paths.append(custom_operators_dir)
        os.environ[EnvironmentVariables.DOCPIPE_CUSTOM_OPERATORS] = ",".join(custom_op_paths)


def _terminate_bff(*, bff_process: subprocess.Popen) -> None:
    """Send SIGTERM to the BFF sidecar.

    ``bff_process.wait()`` is not called: it blocks and would stall the uvicorn event loop
    during shutdown. The OS reaps the child after it exits.
    """
    logger.info("Shutting down BFF sidecar...")
    bff_process.terminate()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Start the API's resources and release them on shutdown.

    Each resource registers its cleanup on an ``AsyncExitStack`` right after it is acquired,
    so a failing startup step releases only what was already started, in reverse order, and
    one failing cleanup does not skip the others. The auth globals are always reset. The
    event listener is stopped only if ``start()`` returned.

    Args:
        app: The FastAPI application.

    Yields:
        Control to the running application.
    """
    app.state.bff_client = None
    app.state.retrieval = None
    async with AsyncExitStack() as cleanup:
        cleanup.callback(_reset_auth_on_shutdown)
        _initialize_auth_at_startup()
        _initialize_platform_services()
        event_listener = EventStreamingFactory.create_kafka_listener()
        bff_process, started_bff_url = _start_bff()
        if bff_process is not None:
            cleanup.callback(_terminate_bff, bff_process=bff_process)
        app.state.bff_client = _create_bff_client(started_bff_url=started_bff_url)
        if app.state.bff_client is not None:
            cleanup.push_async_callback(app.state.bff_client.aclose)
        _register_custom_operators_path()
        app.state.retrieval = create_retrieval_services()
        if app.state.retrieval is not None:
            cleanup.push_async_callback(app.state.retrieval.jobs.shutdown)
        if event_listener is not None:
            event_listener.start()
            cleanup.push_async_callback(event_listener.stop)
        yield


app = FastAPI(
    title="Docpipe Opensource API",
    description="API for Docpipe opensource",
    version="0.1.0",
    docs_url="/api/v1/docs",
    redoc_url="/api/v1/redoc",
    openapi_url="/api/v1/openapi.json",
    servers=[
        {"url": "http://localhost:8080", "description": "Local development server"},
        {"url": "https://api.docpipe.example.com", "description": "Production server"},
    ],
    openapi_tags=[
        {
            "name": "Projects",
            "description": "Project management operations for creating, listing, retrieving, updating, and deleting projects",
        },
        {
            "name": "Flows",
            "description": "Flow management operations for creating, reading, updating, and deleting data processing flows",
        },
        {
            "name": "Operators",
            "description": "Operator metadata operations for retrieving information about available operators, their configurations, and capabilities",
        },
        {
            "name": "Providers",
            "description": "Provider operations for listing available models from LLM/embedding providers (ollama, watsonx)",
        },
        {
            "name": "job-runs",
            "description": "Job run operations for creating, listing, monitoring, canceling, and deleting executions",
        },
        {
            "name": "Retrieval",
            "description": "Questions answered from the vector stores of a document library or a document set",
        },
        {
            "name": "System",
            "description": "System health and status endpoints",
        },
    ],
    lifespan=lifespan,
)


# Override the default OpenAPI schema generator
cast(Any, app).openapi = build_custom_openapi(app)

# Middleware registered in reverse execution order (last added = outermost).
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(ApiLoggingMiddleware)
app.add_middleware(TransactionMiddleware)

cors_origins_env = os.getenv("CORS_ORIGINS", "http://localhost:3000")
allowed_origins = [origin.strip() for origin in cors_origins_env.split(",") if origin.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

_UNINITIALIZED = object()

ldap_config: LDAPConfig | None = None
ldap_authenticator: LDAPAuthenticator | object | None = _UNINITIALIZED
jwt_config: JWTConfig | object | None = _UNINITIALIZED
bootstrap_authenticator: BootstrapAdminAuthenticator | object | None = _UNINITIALIZED


def _init_ldap_authenticator() -> LDAPAuthenticator | None:
    """Initialize the LDAP authenticator from the current environment if configured."""
    global ldap_config
    try:
        ldap_config = LDAPConfig()
        # LDAP counts as configured only when a server is set, so a deployment with neither LDAP
        # nor the bootstrap administrator answers login with 503.
        if ldap_config and ldap_config.ldap_server:
            return LDAPAuthenticator(ldap_config)
    except Exception as e:
        logger.error("Failed to initialize LDAP configuration: %s", e)
        ldap_config = None
    return None


def _get_ldap_authenticator() -> LDAPAuthenticator | None:
    """Return the active LDAP authenticator, initializing lazily when lifespan did not run."""
    if ldap_authenticator is not _UNINITIALIZED:
        return cast(LDAPAuthenticator | None, ldap_authenticator)
    return _init_ldap_authenticator()


def _get_jwt_config() -> JWTConfig | None:
    """Return the active JWT configuration, validating lazily when lifespan did not run."""
    if jwt_config is not _UNINITIALIZED:
        return cast(JWTConfig | None, jwt_config)
    return validate_auth_startup(settings=get_auth_settings(), cors_origins=allowed_origins)


def _get_bootstrap_authenticator() -> BootstrapAdminAuthenticator | None:
    """Return the active bootstrap authenticator, initializing lazily when lifespan did not run."""
    if bootstrap_authenticator is not _UNINITIALIZED:
        return cast(BootstrapAdminAuthenticator | None, bootstrap_authenticator)
    return BootstrapAdminAuthenticator.from_settings(settings=get_auth_settings())


def _initialize_auth_at_startup() -> None:
    """Validate and initialize auth configuration during application lifespan startup."""
    global ldap_authenticator, jwt_config, bootstrap_authenticator
    settings = get_auth_settings()
    if ldap_authenticator is _UNINITIALIZED:
        ldap_authenticator = _init_ldap_authenticator()
    # Fails startup with a ConfigurationError when auth is enabled and JWT_SECRET_KEY is missing, weak or
    # a placeholder. A bad configuration must never silently disable login.
    if jwt_config is _UNINITIALIZED:
        jwt_config = validate_auth_startup(settings=settings, cors_origins=allowed_origins)
    # The bootstrap administrator is configured outside the LDAP try block on purpose: a partial
    # or invalid configuration must stop startup instead of silently disabling the break-glass login.
    if bootstrap_authenticator is _UNINITIALIZED:
        bootstrap_authenticator = BootstrapAdminAuthenticator.from_settings(settings=settings)
    logger.info(
        "OIDC role mapping reads groups from the %s claim(s)",
        ", ".join(group_claim_names(config=get_oauth2_config())),
    )


def _reset_auth_on_shutdown() -> None:
    """Reset lifespan-initialized auth globals on shutdown."""
    global ldap_authenticator, jwt_config, bootstrap_authenticator
    ldap_authenticator = _UNINITIALIZED
    jwt_config = _UNINITIALIZED
    bootstrap_authenticator = _UNINITIALIZED


# More specific handlers first, then generic.
app.add_exception_handler(DocpipeException, cast(Any, docpipe_exception_handler))
app.add_exception_handler(StarletteHTTPException, cast(Any, http_exception_handler))
app.add_exception_handler(RequestValidationError, cast(Any, validation_exception_handler))
app.add_exception_handler(Exception, generic_exception_handler)


@app.get(
    "/",
    tags=["system"],
    operation_id="read_root",
    summary="API root endpoint",
)
async def root():
    """Root endpoint returning welcome message."""
    from docpipe.api.dto.flow_dto import RootResponse

    return RootResponse(message="Welcome to Docpipe Opensource API")


@app.get(
    "/health",
    tags=["system"],
    operation_id="health_check",
    summary="Health check endpoint",
)
async def health_check():
    """Health check endpoint returning service status."""
    from docpipe.api.dto.flow_dto import HealthCheckResponse

    return HealthCheckResponse(status="healthy")


@app.post("/auth/login", response_model=LoginResponse, response_model_exclude_none=True)
async def login(credentials: LoginRequest, request: Request, response: Response):
    """Authenticate with the configured authenticators, set the session cookie and return the token.

    Browser clients (requests carrying ``X-Requested-With``) receive only the HttpOnly session
    cookie and the ``user`` object in the JSON body (``access_token`` is omitted). Non-browser
    script clients receive ``access_token`` in the JSON body as well.

    Args:
        credentials: Login credentials (username and password)
        request: FastAPI request object (used for rate limiting and the cookie ``Secure`` flag)
        response: Response that carries the session cookie

    Returns:
        LoginResponse with the access token (for script clients) and the authenticated user

    Raises:
        HTTPException: 401 if authentication fails, 429 if throttled, 503 if no login method is configured
        ExternalServiceError: 502 if an authenticator accepts the credentials but returns an empty username
    """
    settings = get_auth_settings()
    client_ip = get_client_ip(
        request=request,
        trust_proxy_headers=settings.trust_proxy_headers,
        trusted_proxy_count=settings.trusted_proxy_count,
    )
    retry_after = login_retry_after(client_ip=client_ip, username=credentials.username)
    if retry_after:
        logger.warning("Login throttled for client address: %s", sanitize_for_log(client_ip))
        # The body is identical whether or not the username exists.
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed login attempts. Please wait before retrying.",
            headers={"Retry-After": str(retry_after)},
        )

    active_bootstrap = _get_bootstrap_authenticator()
    active_ldap = _get_ldap_authenticator()
    active_jwt = _get_jwt_config()
    authenticators: list[AuthenticatorPort] = [
        candidate for candidate in (active_bootstrap, active_ldap) if candidate is not None
    ]
    if not authenticators or active_jwt is None:
        logger.error("Authentication not configured")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication service not configured",
        )

    try:
        user: User | None = None
        for authenticator in authenticators:
            user = authenticator.authenticate(username=credentials.username, password=credentials.password)
            if user is not None:
                break

        if not user:
            record_failed_login(client_ip=client_ip, username=credentials.username)
            logger.warning("Failed login attempt for user: %s", sanitize_for_log(credentials.username))
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid credentials",
            )

        if not is_valid_username(user.username):
            # The password was accepted but the authenticator returned a broken user. This is a
            # server-side fault, so it must not count toward the caller's failed-login lockout.
            logger.error(
                "Authenticator returned an empty username for login: %s", sanitize_for_log(credentials.username)
            )
            raise ExternalServiceError("Authenticator returned an empty username")

        reset_login_failures(client_ip=client_ip, username=credentials.username)
        token_data = {
            JWTClaims.USERNAME: user.username,
            JWTClaims.EMAIL: user.email,
            JWTClaims.FULL_NAME: user.full_name,
            JWTClaims.ROLES: [role.value for role in user.roles],
        }
        access_token: str = create_access_token(token_data, active_jwt)
        set_session_cookie(
            response=response,
            request=request,
            settings=settings,
            token=access_token,
            max_age_seconds=active_jwt.jwt_access_token_expire_minutes * 60,
        )

        logger.info("User logged in successfully: %s", sanitize_for_log(user.username))
        is_browser_client = bool(request.headers.get(CSRF_HEADER, "").strip())
        return LoginResponse(
            access_token=None if is_browser_client else access_token,
            user=user,
        )

    except (HTTPException, DocpipeException):
        raise
    except Exception as e:
        logger.error("Login error for user %s: %s", sanitize_for_log(credentials.username), e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Authentication service error",
        ) from e


@app.post("/auth/logout")
async def logout(request: Request, response: Response):
    """Clear the session cookie.

    Succeeds with or without a valid session, so an expired cookie can still be cleared. A
    token that was already issued stays valid until it expires (up to 30 minutes).

    Args:
        request: FastAPI request object
        response: Response that carries the expiring cookie

    Returns:
        Confirmation message
    """
    clear_session_cookie(response=response, request=request, settings=get_auth_settings())
    return {"message": "Logged out"}


@app.get("/auth/config", response_model=AuthConfigResponse)
async def get_auth_config():
    """Describe the authentication setup to unauthenticated callers.

    Returns:
        Whether auth is enabled, whether credential login is available, and the OIDC providers
        (name, display name and authorize URL only; never ids, secrets or endpoint addresses)
    """
    active_bootstrap = _get_bootstrap_authenticator()
    active_ldap = _get_ldap_authenticator()
    active_jwt = _get_jwt_config()
    return AuthConfigResponse(
        auth_enabled=get_auth_settings().enabled,
        credential_login=(active_bootstrap is not None or active_ldap is not None) and active_jwt is not None,
        providers=list_enabled_providers(),
    )


@app.get("/auth/me", response_model=User)
async def get_current_user_info(current_user: Annotated[User, Depends(get_current_user)]):
    """Get current authenticated user information.

    Args:
        current_user: Current authenticated user from the session

    Returns:
        User information, including roles
    """
    return current_user


app.include_router(oauth2_router)
app.add_middleware(PayloadValidationMiddleware)
app.include_router(api_router)
app.include_router(retrieval_v1_router)
app.include_router(retrieval_v2_router)


def _raise_for_unmatched_api_v1_request(*, request: Request) -> NoReturn:
    """Return 405 (with Allow) or 404 for /api/v1 requests that fell through api_router."""
    route_path = get_route_path(request.scope)
    allowed_methods: set[str] = set()
    for context in iter_route_contexts(request.app.routes):
        if context.endpoint is proxy_to_bff or not context.methods:
            continue
        if context.path_regex.match(route_path):
            allowed_methods.update(context.methods)
    if allowed_methods:
        raise HTTPException(
            status_code=status.HTTP_405_METHOD_NOT_ALLOWED,
            detail="Method Not Allowed",
            headers={"Allow": ", ".join(sorted(allowed_methods))},
        )
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")


# BFF proxy: forward non-v1 /api/* requests to the BFF server after enforcing session auth.
# BFF_URL is set by _start_bff() in lifespan — read dynamically inside the handler.
# Note: Starlette prefers a full (path + method) match on this catch-all over a path-only
# (Match.PARTIAL) match on api_router, so /api/v1/* requests with unsupported methods or
# unknown paths reach this handler and must be rejected explicitly rather than forwarded.
@app.api_route(
    "/api/{path:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    operation_id="proxy_to_bff",
    dependencies=[Depends(require_session)],
)
async def proxy_to_bff(path: str, request: Request) -> Response:
    """Proxy non-v1 /api/* requests to the BFF server when BFF_URL is set.

    Requires a valid session (when auth is enabled), rejects dot-segment or
    backslash traversal paths with 400, and refuses /api/v1/* paths with 404 or
    405 instead of forwarding them to the BFF. Uses the shared AsyncClient from
    app.state so the connection pool is reused across requests.

    Args:
        path: Sub-path captured below ``/api/``.
        request: Incoming FastAPI request.

    Returns:
        Upstream BFF HTTP response with hop-by-hop headers stripped.

    Raises:
        HTTPException: 400 if ``path`` contains dot-segments or backslashes;
            401/403 via ``require_session`` when unauthenticated or missing the
            CSRF header on a cookie-authenticated mutation; 404 when ``path``
            targets an unknown ``/api/v1/*`` route or no BFF client is configured;
            405 (with ``Allow``) when ``path`` targets an existing ``/api/v1/*``
            route with an unsupported method; 503/504 on BFF connection or
            timeout errors.
    """
    unquoted_path = unquote(path)
    raw_segments = [segment for segment in path.split("/") if segment]
    decoded_segments = [segment for segment in unquoted_path.split("/") if segment]
    if (
        "\\" in path
        or "\\" in unquoted_path
        or any(segment in {".", ".."} for segment in (*raw_segments, *decoded_segments))
    ):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid request path")

    if decoded_segments and decoded_segments[0] == "v1":
        _raise_for_unmatched_api_v1_request(request=request)

    client: httpx.AsyncClient | None = request.app.state.bff_client
    if client is None:
        raise HTTPException(status_code=404, detail="Not found")

    # Build target path + query string.
    target = f"/api/{path}"
    params = str(request.url.query)
    if params:
        target = f"{target}?{params}"

    # Forward all inbound headers except hop-by-hop and host (host is rewritten
    # by httpx to match the BFF base_url).
    # Preserve X-Transaction-ID so the full request chain is traceable end-to-end.
    forward_headers = {
        k: v for k, v in request.headers.items() if k.lower() not in _HOP_BY_HOP_HEADERS and k.lower() != "host"
    }

    try:
        response = await client.request(
            method=request.method,
            url=target,
            headers=forward_headers,
            content=request.stream(),  # stream body chunk-by-chunk — avoids OOM on large payloads
        )
    except httpx.ConnectError as exc:
        raise HTTPException(status_code=503, detail="BFF unavailable") from exc
    except httpx.TimeoutException as exc:
        raise HTTPException(status_code=504, detail="BFF request timed out") from exc

    # Strip hop-by-hop headers from the upstream response before forwarding to
    # the client — they are meaningless outside the BFF→FastAPI connection.
    response_headers = {k: v for k, v in response.headers.items() if k.lower() not in _HOP_BY_HOP_HEADERS}
    return Response(
        content=response.content,
        status_code=response.status_code,
        headers=response_headers,
    )


def mount_ui_routes(target_app: FastAPI, ui_static_dir: Path) -> None:
    """Register /ui static file and SPA fallback routes on the given app.

    No-op (with a warning) when ui_static_dir does not exist — e.g. in
    environments where the frontend has not been built. Extracted as a
    standalone function so it can be exercised in tests against a
    temporary directory, independent of the real build output.
    """
    if not ui_static_dir.exists():
        logger.warning("Frontend static directory not found at %s. UI will not be available.", ui_static_dir)
        return

    # Mount assets directory for CSS/JS files
    assets_dir = ui_static_dir / "assets"
    if assets_dir.exists():
        target_app.mount("/ui/assets", StaticFiles(directory=assets_dir), name="ui-assets")

    # Resolve once at mount time so serve_ui does not pay the syscall cost on
    # every request. All path safety checks are performed against this resolved root.
    _safe_root = ui_static_dir.resolve()

    # Serve index.html for root /ui path
    @target_app.get("/ui")
    async def serve_ui_root():
        """Serve the SPA index.html for the /ui root path."""
        return FileResponse(_safe_root / "index.html")

    # Catch-all route for client-side routing (must be last)
    @target_app.get("/ui/{full_path:path}")
    async def serve_ui(full_path: str):
        """Serve static assets by path or fall back to index.html for SPA routes.

        Path traversal protection:
        - resolved_path.is_relative_to() blocks all "../.." escape attempts.
        - An additional symlink check ensures a symlink inside the static dir
          cannot point outside the root (defence-in-depth for volume mounts).
        """
        if "." in full_path.split("/")[-1]:
            # Resolve expands all ".." components to an absolute path.
            file_path = (_safe_root / full_path).resolve()
            # Guard 1: the resolved path must remain inside the static root.
            if not file_path.is_relative_to(_safe_root):
                raise HTTPException(status_code=400, detail="Invalid path")
            # Guard 2: if the raw path is a symlink, its target must also be
            # inside the root — prevents symlink-escape attacks on volume mounts.
            raw_path = _safe_root / full_path
            if raw_path.is_symlink() and not raw_path.resolve().is_relative_to(_safe_root):
                raise HTTPException(status_code=400, detail="Invalid path")
            if file_path.exists() and file_path.is_file():
                return FileResponse(file_path)
            raise HTTPException(status_code=404, detail="Asset not found")
        # Extension-less paths are client-side routes — serve the SPA shell.
        return FileResponse(_safe_root / "index.html")

    logger.info("Frontend static files mounted from %s", ui_static_dir)


# Mount static files for React frontend
static_dir = Path(__file__).parent / "static"
mount_ui_routes(app, static_dir)


def run() -> None:
    """Start the Uvicorn server for the Docpipe API."""
    uvicorn.run(
        "docpipe.api.main:app",
        host="127.0.0.1",
        port=8080,
        reload=True,
    )


if __name__ == "__main__":
    run()
