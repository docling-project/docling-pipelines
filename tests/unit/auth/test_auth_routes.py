# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Route tests for login, logout, auth config and the current-user lookup."""

from unittest.mock import MagicMock, create_autospec, patch

import bcrypt
import jwt
import pytest
from fastapi.testclient import TestClient

import docpipe.api.main as api_main
from docpipe.api.auth.bootstrap_auth import BootstrapAdminAuthenticator
from docpipe.api.auth.jwt_handler import JWTConfig, create_access_token
from docpipe.api.auth.ldap_auth import LDAPAuthenticator
from docpipe.api.auth.models import User
from docpipe.api.auth.roles import Role
from docpipe.api.main import app
from docpipe.api.middleware import rate_limit

_SECRET = "route-test-secret-key-that-is-long-enough"  # pragma: allowlist secret
_USER_PASSWORD = "route-test-password"  # pragma: allowlist secret
_COOKIE = "docpipe_access_token"


@pytest.fixture(autouse=True)
def _reset_throttle():
    rate_limit.reset_all_state()
    yield
    rate_limit.reset_all_state()


@pytest.fixture
def jwt_config() -> JWTConfig:
    return JWTConfig(jwt_secret_key=_SECRET)


@pytest.fixture
def ldap_user() -> User:
    return User(username="alice", email="alice@example.com", full_name="Alice", roles=[Role.EDITOR])


@pytest.fixture
def client(jwt_config, ldap_user, monkeypatch):
    """Client with a mocked LDAP authenticator that accepts alice only."""
    authenticator = MagicMock()
    authenticator.authenticate.side_effect = lambda *, username, password: (
        ldap_user if (username, password) == ("alice", _USER_PASSWORD) else None
    )
    for name in ("DOCPIPE_TRUST_PROXY_HEADERS", "DOCPIPE_AUTH_COOKIE_SECURE", "DOCPIPE_AUTH_COOKIE_NAME"):
        monkeypatch.delenv(name, raising=False)
    with (
        patch("docpipe.api.main.ldap_authenticator", authenticator),
        patch("docpipe.api.main.bootstrap_authenticator", None),
        patch("docpipe.api.main.jwt_config", jwt_config),
    ):
        yield TestClient(app)


def _login(client: TestClient, *, password: str = _USER_PASSWORD, **kwargs):
    return client.post("/auth/login", json={"username": "alice", "password": password}, **kwargs)


class TestLogin:
    def test_success_returns_token_user_roles_and_sets_cookie(self, client, jwt_config):
        response = _login(client)

        assert response.status_code == 200
        body = response.json()
        assert body["token_type"] == "bearer"
        assert body["user"] == {
            "username": "alice",
            "email": "alice@example.com",
            "full_name": "Alice",
            "roles": ["editor"],
        }
        claims = jwt.decode(body["access_token"], _SECRET, algorithms=["HS256"])
        assert claims["roles"] == ["editor"]
        assert response.cookies.get(_COOKIE) == body["access_token"]

    def test_browser_client_login_omits_access_token_from_json_body(self, client):
        response = _login(client, headers={"X-Requested-With": "XMLHttpRequest"})

        assert response.status_code == 200
        body = response.json()
        assert "access_token" not in body
        assert body["user"]["username"] == "alice"
        cookie_token = response.cookies.get(_COOKIE)
        assert cookie_token
        claims = jwt.decode(cookie_token, _SECRET, algorithms=["HS256"])
        assert claims["username"] == "alice"

    def test_cookie_flags(self, client):
        header = _login(client).headers["set-cookie"].lower()

        assert "httponly" in header
        assert "samesite=lax" in header
        assert "path=/" in header
        assert "max-age=1800" in header
        assert "secure" not in header

    @pytest.mark.parametrize(
        ("setup", "expect_secure"),
        [
            pytest.param("https_url", True, id="https_scheme"),
            pytest.param("forwarded_trusted", True, id="forwarded_proto_with_trust"),
            pytest.param("forwarded_untrusted", False, id="forwarded_proto_without_trust"),
            pytest.param("forwarded_trusted_http", False, id="forwarded_proto_http"),
            pytest.param("forced", True, id="cookie_secure_override"),
        ],
    )
    def test_secure_flag(self, client, monkeypatch, setup, expect_secure):
        kwargs: dict = {}
        if setup == "https_url":
            client = TestClient(app, base_url="https://testserver")
        elif setup in {"forwarded_trusted", "forwarded_untrusted", "forwarded_trusted_http"}:
            if setup != "forwarded_untrusted":
                monkeypatch.setenv("DOCPIPE_TRUST_PROXY_HEADERS", "true")
            kwargs["headers"] = {"X-Forwarded-Proto": "http" if setup.endswith("_http") else "https"}
        elif setup == "forced":
            monkeypatch.setenv("DOCPIPE_AUTH_COOKIE_SECURE", "true")

        header = _login(client, **kwargs).headers["set-cookie"].lower()

        assert ("; secure" in header) is expect_secure

    def test_custom_cookie_name(self, client, monkeypatch):
        monkeypatch.setenv("DOCPIPE_AUTH_COOKIE_NAME", "custom_session")

        response = _login(client)

        assert response.cookies.get("custom_session") == response.json()["access_token"]

    def test_wrong_password_returns_generic_401_without_cookie(self, client):
        response = _login(client, password="wrong")  # pragma: allowlist secret

        assert response.status_code == 401
        assert response.json()["errors"][0]["message"] == "Invalid credentials"
        assert "set-cookie" not in response.headers

    def test_unknown_user_and_wrong_password_look_identical(self, client):
        unknown = client.post("/auth/login", json={"username": "nobody", "password": "x"})  # pragma: allowlist secret
        wrong = _login(client, password="x")  # pragma: allowlist secret

        assert unknown.status_code == wrong.status_code == 401
        assert unknown.json()["errors"][0]["message"] == wrong.json()["errors"][0]["message"]

    def test_no_login_method_configured_returns_503(self, jwt_config):
        with (
            patch("docpipe.api.main.ldap_authenticator", None),
            patch("docpipe.api.main.bootstrap_authenticator", None),
            patch("docpipe.api.main.jwt_config", jwt_config),
        ):
            response = TestClient(app).post("/auth/login", json={"username": "a", "password": "b"})

        assert response.status_code == 503
        assert "set-cookie" not in response.headers

    def test_missing_jwt_configuration_returns_503(self):
        with (
            patch("docpipe.api.main.ldap_authenticator", MagicMock()),
            patch("docpipe.api.main.jwt_config", None),
        ):
            response = TestClient(app).post("/auth/login", json={"username": "a", "password": "b"})

        assert response.status_code == 503

    def test_issued_token_authenticates_as_bearer_and_cookie(self, client, monkeypatch):
        monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "true")
        monkeypatch.setenv("JWT_SECRET_KEY", _SECRET)
        token = _login(client).json()["access_token"]

        by_bearer = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
        by_cookie = TestClient(app, cookies={_COOKIE: token}).get("/auth/me")

        assert by_bearer.json()["roles"] == by_cookie.json()["roles"] == ["editor"]

    @pytest.mark.parametrize("blank_username", ["", "   "])
    def test_authenticator_returning_blank_username_returns_502_without_lockout(self, *, jwt_config, blank_username):
        """A broken authenticator is a server fault: 502, no cookie, and no failed-login count."""
        broken_auth = MagicMock()
        broken_auth.authenticate.return_value = User(username=blank_username, roles=[Role.VIEWER])
        with (
            patch("docpipe.api.main.ldap_authenticator", broken_auth),
            patch("docpipe.api.main.bootstrap_authenticator", None),
            patch("docpipe.api.main.jwt_config", jwt_config),
            patch("docpipe.api.main.record_failed_login") as record_failed_login,
        ):
            response = TestClient(app).post("/auth/login", json={"username": "alice", "password": "pw"})

        assert response.status_code == 502
        assert "set-cookie" not in response.headers
        record_failed_login.assert_not_called()

    def test_unexpected_authenticator_error_returns_generic_500_without_cookie(self, jwt_config):
        """An authenticator that raises an unexpected error yields a generic 500 and no session cookie."""
        failing = create_autospec(LDAPAuthenticator, instance=True)
        failing.authenticate.side_effect = RuntimeError("directory exploded")
        with (
            patch("docpipe.api.main.ldap_authenticator", failing),
            patch("docpipe.api.main.bootstrap_authenticator", None),
            patch("docpipe.api.main.jwt_config", jwt_config),
        ):
            response = TestClient(app, raise_server_exceptions=False).post(
                "/auth/login", json={"username": "alice", "password": _USER_PASSWORD}
            )

        assert response.status_code == 500
        assert response.json()["errors"][0]["message"] == "Authentication service error"
        assert "directory exploded" not in response.text
        assert "set-cookie" not in response.headers


class TestLazyAuthInitialization:
    """Without the lifespan, login builds the LDAP authenticator and JWT config from the environment."""

    @pytest.fixture
    def lazy_globals(self, monkeypatch, tmp_path):
        """Reset the lifespan-initialized globals; monkeypatch restores them afterwards."""
        monkeypatch.chdir(tmp_path)
        monkeypatch.delenv("LDAP_SERVER", raising=False)
        monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
        monkeypatch.setattr(api_main, "ldap_authenticator", api_main._UNINITIALIZED)
        monkeypatch.setattr(api_main, "jwt_config", api_main._UNINITIALIZED)
        monkeypatch.setattr(api_main, "bootstrap_authenticator", None)
        monkeypatch.setattr(api_main, "ldap_config", None)

    @pytest.mark.usefixtures("lazy_globals")
    def test_configured_ldap_server_builds_the_authenticator_and_jwt_config_from_env(self, monkeypatch, ldap_user):
        """With LDAP_SERVER and JWT_SECRET_KEY set, login authenticates through a lazily built LDAP authenticator."""
        monkeypatch.setenv("LDAP_SERVER", "ldap://ldap.example.test")
        monkeypatch.setenv("JWT_SECRET_KEY", _SECRET)
        authenticator_cls = create_autospec(LDAPAuthenticator)
        authenticator_cls.return_value.authenticate.return_value = ldap_user
        monkeypatch.setattr(api_main, "LDAPAuthenticator", authenticator_cls)

        response = _login(TestClient(app))

        assert response.status_code == 200
        (config,) = authenticator_cls.call_args.args
        assert config.ldap_server == "ldap://ldap.example.test"
        claims = jwt.decode(response.json()["access_token"], _SECRET, algorithms=["HS256"])
        assert claims["username"] == "alice"

    @pytest.mark.usefixtures("lazy_globals")
    def test_unreadable_ldap_configuration_leaves_login_unconfigured(self, monkeypatch):
        """An LDAP configuration that fails to load disables LDAP, so login answers 503."""
        monkeypatch.setenv("JWT_SECRET_KEY", _SECRET)
        monkeypatch.setattr(api_main, "LDAPConfig", MagicMock(side_effect=ValueError("bad LDAP settings")))

        response = _login(TestClient(app))

        assert response.status_code == 503
        assert api_main.ldap_config is None

    @pytest.mark.usefixtures("lazy_globals")
    def test_without_jwt_secret_login_is_unavailable_while_auth_is_disabled(self, monkeypatch, ldap_user):
        """With auth disabled and no JWT_SECRET_KEY, the lazily validated JWT config is absent and login answers 503."""
        authenticator = create_autospec(LDAPAuthenticator, instance=True)
        authenticator.authenticate.return_value = ldap_user
        monkeypatch.setattr(api_main, "ldap_authenticator", authenticator)

        response = _login(TestClient(app))

        assert response.status_code == 503
        authenticator.authenticate.assert_not_called()


class TestLogout:
    def test_clears_cookie_for_authenticated_browser(self, client, monkeypatch):
        monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "true")
        monkeypatch.setenv("JWT_SECRET_KEY", _SECRET)
        token = _login(client).json()["access_token"]

        response = client.post("/auth/logout", headers={"X-Requested-With": "XMLHttpRequest"})

        assert response.status_code == 200
        header = response.headers["set-cookie"].lower()
        assert f"{_COOKIE}=" in header
        assert "max-age=0" in header
        assert "path=/" in header
        assert token not in header

    def test_succeeds_with_expired_cookie(self, client, jwt_config, monkeypatch):
        monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "true")
        monkeypatch.setenv("JWT_SECRET_KEY", _SECRET)
        expired = jwt.encode({"username": "alice", "exp": 1}, _SECRET, algorithm="HS256")

        response = TestClient(app, cookies={_COOKIE: expired}).post("/auth/logout")

        assert response.status_code == 200
        assert "max-age=0" in response.headers["set-cookie"].lower()

    def test_succeeds_without_any_session_when_auth_is_enabled(self, client, monkeypatch):
        monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "true")

        response = client.post("/auth/logout")

        assert response.status_code == 200
        assert "max-age=0" in response.headers["set-cookie"].lower()

    def test_secure_flag_follows_the_same_rules(self, client, monkeypatch):
        monkeypatch.setenv("DOCPIPE_AUTH_COOKIE_SECURE", "true")

        assert "; secure" in client.post("/auth/logout").headers["set-cookie"].lower()


class TestAuthConfig:
    def test_is_public_and_reports_credential_login(self, client, monkeypatch):
        monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "true")

        response = client.get("/auth/config")

        assert response.status_code == 200
        assert response.json() == {"auth_enabled": True, "credential_login": True, "providers": []}

    def test_reports_no_credential_login_without_authenticators(self, jwt_config):
        with (
            patch("docpipe.api.main.ldap_authenticator", None),
            patch("docpipe.api.main.bootstrap_authenticator", None),
            patch("docpipe.api.main.jwt_config", jwt_config),
        ):
            body = TestClient(app).get("/auth/config").json()

        assert body["credential_login"] is False

    def test_reports_auth_disabled(self, client):
        assert client.get("/auth/config").json()["auth_enabled"] is False

    def test_provider_entries_carry_only_public_fields_and_no_secrets(self, client, monkeypatch):
        monkeypatch.setenv("OAUTH2_ENABLED", "true")
        monkeypatch.setenv("OAUTH2_PROVIDER", "generic")
        monkeypatch.setenv("OAUTH2_CLIENT_ID", "client-id-value")
        monkeypatch.setenv("OAUTH2_CLIENT_SECRET", "client-secret-value")  # pragma: allowlist secret
        monkeypatch.setenv("OAUTH2_AUTHORIZATION_ENDPOINT", "https://idp.example.com/authorize")
        monkeypatch.setenv("AZURE_TENANT_ID", "tenant-id-value")

        response = client.get("/auth/config")

        providers = response.json()["providers"]
        assert providers
        for provider in providers:
            assert set(provider) == {"name", "display_name", "authorize_url"}
        text = response.text
        for forbidden in ("client-id-value", "client-secret-value", "tenant-id-value", "idp.example.com"):
            assert forbidden not in text

    def test_body_exposes_only_the_documented_top_level_keys(self, client):
        assert set(client.get("/auth/config").json()) == {"auth_enabled", "credential_login", "providers"}


class TestMe:
    def test_includes_roles(self, client, jwt_config, monkeypatch):
        monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "true")
        monkeypatch.setenv("JWT_SECRET_KEY", _SECRET)
        token = create_access_token({"username": "bob", "email": "b@x.org", "roles": ["admin"]}, jwt_config)

        response = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})

        assert response.status_code == 200
        assert response.json() == {"username": "bob", "email": "b@x.org", "full_name": "", "roles": ["admin"]}

    def test_requires_a_session_when_auth_is_enabled(self, client, monkeypatch):
        monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "true")
        monkeypatch.setenv("JWT_SECRET_KEY", _SECRET)

        assert client.get("/auth/me").status_code == 401


class TestCors:
    def test_preflight_does_not_allow_credentials(self, client):
        response = client.options(
            "/auth/login",
            headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "POST"},
        )

        assert response.status_code == 200
        assert response.headers.get("access-control-allow-credentials") != "true"

    def test_actual_response_does_not_allow_credentials(self, client):
        response = _login(client, headers={"Origin": "http://localhost:3000"})

        assert response.headers.get("access-control-allow-credentials") != "true"


_BOOTSTRAP_USERNAME = "break-glass"
_WRONG_PASSWORD = "wrong"  # pragma: allowlist secret
_BOOTSTRAP_PASSWORD = "bootstrap-route-password"  # pragma: allowlist secret
_BOOTSTRAP_HASH = bcrypt.hashpw(_BOOTSTRAP_PASSWORD.encode(), bcrypt.gensalt(rounds=4)).decode()


def _post(client: TestClient, *, username: str, password: str, **kwargs):
    return client.post("/auth/login", json={"username": username, "password": password}, **kwargs)


class TestLoginThrottle:
    def test_sixth_failed_attempt_is_blocked_with_retry_after_and_generic_body(self, client):
        for _ in range(rate_limit.RATE_LIMIT_MAX_ATTEMPTS):
            assert _login(client, password="wrong").status_code == 401  # pragma: allowlist secret

        blocked = _login(client, password="wrong")  # pragma: allowlist secret

        assert blocked.status_code == 429
        assert int(blocked.headers["retry-after"]) >= 1
        assert "alice" not in blocked.text

    def test_429_body_is_the_same_for_known_and_unknown_usernames(self, client):
        for index in range(rate_limit.RATE_LIMIT_MAX_ATTEMPTS):
            _post(client, username=f"nobody-{index}", password="x")  # pragma: allowlist secret

        known = _login(client, password="x")  # pragma: allowlist secret
        unknown = _post(client, username="nobody-xyz", password="x")  # pragma: allowlist secret

        assert known.status_code == unknown.status_code == 429
        assert known.json()["errors"] == unknown.json()["errors"]

    def test_unknown_user_failures_are_counted(self, client):
        for index in range(rate_limit.RATE_LIMIT_MAX_ATTEMPTS):
            assert (
                _post(client, username=f"nobody-{index}", password="x").status_code == 401
            )  # pragma: allowlist secret

        assert _login(client).status_code == 429

    def test_ldap_failures_are_counted(self, client):
        for _ in range(rate_limit.PAIR_LOCKOUT_THRESHOLD):
            assert _login(client, password="wrong").status_code == 401  # pragma: allowlist secret

        assert rate_limit.check_login_rate_limit(client_ip="testclient", username="alice") is False

    def test_bootstrap_failures_are_counted(self, jwt_config):
        bootstrap = BootstrapAdminAuthenticator(username=_BOOTSTRAP_USERNAME, password_hash=_BOOTSTRAP_HASH)
        with (
            patch("docpipe.api.main.ldap_authenticator", None),
            patch("docpipe.api.main.bootstrap_authenticator", bootstrap),
            patch("docpipe.api.main.jwt_config", jwt_config),
        ):
            test_client = TestClient(app)
            for _ in range(rate_limit.PAIR_LOCKOUT_THRESHOLD):
                response = _post(test_client, username=_BOOTSTRAP_USERNAME, password=_WRONG_PASSWORD)
                assert response.status_code == 401

            assert rate_limit.check_login_rate_limit(client_ip="testclient", username=_BOOTSTRAP_USERNAME) is False
            assert _post(test_client, username=_BOOTSTRAP_USERNAME, password=_BOOTSTRAP_PASSWORD).status_code == 429

    def test_successful_logins_are_not_counted(self, client):
        for _ in range(rate_limit.RATE_LIMIT_MAX_ATTEMPTS * 3):
            assert _login(client).status_code == 200

        assert not rate_limit._login_attempts
        assert _login(client).status_code == 200

    def test_success_clears_the_pair_failure_streak(self, client):
        for _ in range(rate_limit.PAIR_LOCKOUT_THRESHOLD - 1):
            _login(client, password="wrong")  # pragma: allowlist secret
        assert _login(client).status_code == 200

        _login(client, password="wrong")  # pragma: allowlist secret

        assert rate_limit._pair_state[("testclient", "alice")].failures == 1

    def test_forwarded_for_is_ignored_when_proxy_headers_are_not_trusted(self, client):
        for index in range(rate_limit.RATE_LIMIT_MAX_ATTEMPTS):
            _login(client, password="wrong", headers={"X-Forwarded-For": f"9.9.9.{index}"})  # pragma: allowlist secret

        response = _login(client, headers={"X-Forwarded-For": "8.8.8.8"})

        assert response.status_code == 429

    def test_spoofed_leading_forwarded_for_entry_does_not_evade_the_limit(self, client, monkeypatch):
        monkeypatch.setenv("DOCPIPE_TRUST_PROXY_HEADERS", "true")
        for index in range(rate_limit.RATE_LIMIT_MAX_ATTEMPTS):
            forwarded = f"1.1.1.{index}, 203.0.113.9"
            _login(client, password="wrong", headers={"X-Forwarded-For": forwarded})  # pragma: allowlist secret

        blocked = _login(client, headers={"X-Forwarded-For": "7.7.7.7, 203.0.113.9"})
        other_client = _login(client, headers={"X-Forwarded-For": "7.7.7.7, 203.0.113.10"})

        assert blocked.status_code == 429
        assert other_client.status_code == 200
