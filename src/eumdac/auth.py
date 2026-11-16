import base64
import hashlib
import html
import json
import os
import re
import secrets
import tempfile
import time
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path
from typing import NamedTuple
from urllib.parse import parse_qs, urlencode, urljoin, urlparse

import requests

from eumdac.config import config
from eumdac.errors import EumdacError
from eumdac.lockfile import open_locked
from eumdac.logging import logger
from eumdac.request import post


def rand_b64url(num_bytes: int = 32) -> str:
    """
    Return a URL-safe base64 string without '=' padding.
    """
    return secrets.token_urlsafe(num_bytes)


def pkce_s256(code_verifier: str) -> str:
    """
    Compute the S256 PKCE code challenge for a code verifier.
    """
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    encoded_digest = base64.urlsafe_b64encode(digest).decode("ascii")
    return encoded_digest.rstrip("=")


def build_auth_url(
    redirect_uri: str,
    cas_authorize: str,
    client_id: str = "api-public-auth-code",
) -> tuple[str, str, str]:
    """
    Build the authorization URL.

    Returns:
        A tuple containing ``(url, state, code_verifier)``.
    """
    state = rand_b64url(24)
    code_verifier = rand_b64url(64)
    code_challenge = pkce_s256(code_verifier)

    query = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": "openid profile email",
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
        "response_mode": "fragment",
    }

    separator = "&" if "?" in cas_authorize else "?"
    auth_url = f"{cas_authorize}{separator}{urlencode(query)}"
    return auth_url, state, code_verifier


class _LoginFormParser(HTMLParser):
    """Extract the first HTML form action and its hidden input fields."""

    def __init__(self) -> None:
        super().__init__()
        self.form_action: str | None = None
        self.hidden_fields: dict[str, str] = {}
        self._inside_form = False
        self._form_found = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)

        if tag.lower() == "form" and not self._form_found:
            self._inside_form = True
            self._form_found = True
            self.form_action = attributes.get("action")

        if tag.lower() == "input" and self._inside_form:
            input_type = (attributes.get("type") or "").lower()
            name = attributes.get("name")
            value = attributes.get("value") or ""
            if name and input_type == "hidden":
                self.hidden_fields[name] = value


def _parse_login_form(response: requests.Response) -> tuple[str, dict[str, str]]:
    parser = _LoginFormParser()
    parser.feed(response.text)
    parser.close()

    execution = parser.hidden_fields.get("execution")
    if not execution:
        # Keep a fallback for malformed HTML used by some CAS deployments.
        match = re.search(
            r"""<input\b[^>]*\bname\s*=\s*["']execution["'][^>]*\bvalue\s*=\s*["']([^"']*)["']""",
            response.text,
            flags=re.IGNORECASE,
        )
        if match:
            execution = html.unescape(match.group(1))

    if not execution:
        raise AuthError("Could not find the CAS execution token in the login form.")

    form_action = urljoin(response.url or "", parser.form_action or "login")
    return form_action, parser.hidden_fields


def emulate_browser_requests(
    auth_url: str,
    redirect_uri: str,
    username: str,
    password: str,
    expected_state: str | None = None,
) -> str:
    """
    Perform the CAS PKCE login using requests only.

    The authorization code is returned from the redirect URL fragment without
    fetching the redirect URI.
    """
    session = requests.Session()
    session.headers["User-Agent"] = (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    )

    try:
        response = session.get(auth_url, timeout=20)
        response.raise_for_status()
    except requests.RequestException as exc:
        raise AuthError(f"Unable to retrieve the CAS login page: {exc}") from exc

    form_action, hidden_fields = _parse_login_form(response)
    form_data = {
        **hidden_fields,
        "_eventId": "submit",
        "execution": hidden_fields.get("execution", ""),
        "username": username,
        "password": password,
    }

    try:
        response = session.post(
            form_action,
            data=form_data,
            allow_redirects=False,
            timeout=20,
        )

        for _ in range(15):
            if response.status_code not in (301, 302, 303, 307, 308):
                break

            location_header = response.headers.get("Location")
            if not location_header:
                break

            location = urljoin(response.url, location_header)
            fragment_params = parse_qs(urlparse(location).fragment)

            code_values = fragment_params.get("code")
            if code_values:
                if expected_state is not None:
                    returned_state = fragment_params.get("state", [None])[0]
                    if returned_state != expected_state:
                        raise AuthError("CAS returned an invalid OAuth state.")

                return code_values[0]

            if response.status_code in (301, 302, 303):
                response = session.get(
                    location,
                    allow_redirects=False,
                    timeout=20,
                )
            else:
                response = session.post(
                    location,
                    data=form_data,
                    allow_redirects=False,
                    timeout=20,
                )
        else:
            raise AuthError("Too many redirects while authenticating with CAS.")

    except requests.RequestException as exc:
        raise AuthError(f"Unable to complete the CAS login: {exc}") from exc
    finally:
        session.close()

    if response.text:
        lowered_response = response.text.lower()
        if (
            "account is not recognised" in lowered_response
            or "invalid credentials" in lowered_response
        ):
            raise AuthError(
                "The authentication has failed, please "
                "review the provided username and password.\n"
                "The existing token data has not been modified."
            )

    raise AuthError(
        "Authorization code was not captured after following the redirect chain. "
        f"Last URL: {response.url} (HTTP {response.status_code})."
    )


class AuthTokens(NamedTuple):
    """OAuth2 token set as returned by the authorization server.

    A NamedTuple holding the access token, refresh token, token type,
    expiration time and granted scope. Supports serialization to and
    from JSON, and atomic persistence to a file with restricted permissions.
    """

    access_token: str
    refresh_token: str
    token_type: str
    expires: datetime
    scope: str

    @classmethod
    def from_json(cls, json_str: str) -> "AuthTokens":
        """Create an AuthTokens instance from a JSON string; naive expiry times are assumed to be UTC."""
        data = json.loads(json_str)
        expires = datetime.fromisoformat(data["expires"])
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=UTC)
        data["expires"] = expires
        return cls(**data)

    @classmethod
    def from_file(cls, filepath: str | Path) -> "AuthTokens":
        """Read tokens from a JSON file."""
        with open(filepath, "r", encoding="utf-8") as token_file:
            return cls.from_json(token_file.read())

    def as_json(self) -> str:
        """Serialize to a JSON string; expiry is written in ISO format."""
        return json.dumps(
            {
                "access_token": self.access_token,
                "refresh_token": self.refresh_token,
                "token_type": self.token_type,
                "expires": self.expires.isoformat(),
                "scope": self.scope,
            }
        )

    def to_file(self, filepath: str | Path) -> None:
        """Atomically write the tokens to a file with 0600 permissions, creating parent directories as needed."""
        path = Path(filepath)
        path.parent.mkdir(parents=True, exist_ok=True)

        file_descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{path.name}.",
            dir=path.parent,
            text=True,
        )

        try:
            with os.fdopen(file_descriptor, "w", encoding="utf-8") as token_file:
                token_file.write(self.as_json())
                token_file.flush()
                os.fsync(token_file.fileno())

            os.chmod(temporary_name, 0o600)
            os.replace(temporary_name, path)
        except Exception:
            try:
                os.unlink(temporary_name)
            except FileNotFoundError:
                pass
            raise

    def expired(
        self,
        early_refresh_seconds: int = 600,
        now: datetime | None = None,
    ) -> bool:
        """Return True if the token is due for refresh.

        Accounts for the expiration being within `early_refresh_seconds`
        (default: 600 s) of `now`, i.e. the token is treated as expired
        shortly *before* its actual expiry to allow timely refresh.
        """
        if now is None:
            now = datetime.now(tz=UTC)
        if self.expires.tzinfo is None:
            expiry = self.expires.replace(tzinfo=UTC)
        else:
            expiry = self.expires
        return (expiry - now).total_seconds() < early_refresh_seconds


class Creds(NamedTuple):
    """Username and password pair used for credentials-based authentication."""

    user: str
    pw: str


class OAuth2Client:
    """Client for the EUMETSAT OAuth2 authorization flow (PKCE, authorization-code grant).

    Performs the browser-emulated CAS login for credentials-based
    authentication and the refresh-token flow, returning AuthTokens.
    """

    def __init__(
        self,
        cas_token_uri: str,
        cas_authorize_uri: str,
        redirect_uri: str,
        client_id: str = "api-public-auth-code",
    ):
        """Initializes the client endpoints and client ID."""
        self.client_id = client_id
        self.cas_token_uri = cas_token_uri
        self.redirect_uri = redirect_uri
        self.cas_authorize_uri = cas_authorize_uri

    def authenticate_with_credentials(self, creds: Creds) -> AuthTokens:
        """Authenticate using username and password.

        Performs the full CAS PKCE authorization-code flow: builds the
        authorization URL, emulates the browser login to capture the
        authorization code from the redirect fragment, then exchanges the
        code for tokens.
        """
        logger.trace("authenticate_with_credentials")
        auth_url, state, code_verifier = build_auth_url(
            self.redirect_uri,
            self.cas_authorize_uri,
            self.client_id,
        )
        code = emulate_browser_requests(
            auth_url,
            self.redirect_uri,
            creds.user,
            creds.pw,
            expected_state=state,
        )

        data = {
            "grant_type": "authorization_code",
            "client_id": self.client_id,
            "redirect_uri": self.redirect_uri,
            "code": code,
            "code_verifier": code_verifier,
        }
        return self._request_tokens(data)

    def authenticate_with_refresh_token(self, refresh_token: str) -> AuthTokens:
        """Authenticate using a refresh token."""
        logger.trace("authenticate_with_refresh_token")
        data = {
            "grant_type": "refresh_token",
            "client_id": self.client_id,
            "refresh_token": refresh_token,
        }
        return self._request_tokens(data)

    def _request_tokens(self, data: dict[str, str]) -> AuthTokens:
        """Send a token request to the OAuth provider and parse its response."""
        response = post(self.cas_token_uri, data=data, timeout=30)
        try:
            response.raise_for_status()
        except requests.HTTPError as exc:
            raise AuthError(f"Token request failed: {response.text}") from exc

        content_type = response.headers.get("Content-Type", "")
        if "application/json" not in content_type.lower():
            raise AuthError(f"Unexpected non-JSON token response: {response.text}")

        try:
            token_data = response.json()
            return AuthTokens(
                access_token=token_data["access_token"],
                refresh_token=token_data["refresh_token"],
                token_type=token_data["token_type"],
                expires=datetime.now(tz=UTC) + timedelta(seconds=int(token_data["expires_in"])),
                scope=token_data["scope"],
            )
        except (TypeError, ValueError, KeyError) as exc:
            raise AuthError(f"Unexpected JSON token response: {response.text}") from exc


class OAuth2TokenManager:
    """Manages retrieval, refresh and persistence of OAuth2 tokens.

    Coordinates concurrent EUMDAC processes through a lock file next to
    the tokens file: waits briefly for another process to finish its token
    request, and removes stale locks. Falls back from refresh-token to
    credentials-based authentication when the refresh token is rejected.
    """

    def __init__(
        self,
        client: OAuth2Client,
        tokens_file: str | Path | None = None,
        _wait_for_tokens_timeout: timedelta = timedelta(seconds=3),
        _wait_for_tokens_check_freq: timedelta = timedelta(seconds=0.5),
    ):
        """Initializes the token manager, but does not request a token.

        Parameters
        ----------
        - `client`: *OAuth2Client*
            Client used to perform the actual token requests
            (credentials- or refresh-token based).
        - `tokens_file`: *(str, Path), optional*
            Path to the file where tokens are persisted and shared between
            sessions, will be initialized to ``~/.eumdac/token`` if not provided.
        - `_wait_for_tokens_timeout`: *timedelta, default: 3s*
            maximum time to wait for another process's token request to
            finish, when a concurrent token request lock is held
        - `_wait_for_tokens_check_freq`: *timedelta, default: 0.5s*
            polling interval while waiting for the lock to clear
        """
        self.creds = None
        self.client = client
        self.tokens_file = Path(tokens_file) if tokens_file else config.eumdac_home / "tokens"
        self._lock_file = self.tokens_file.with_suffix(".lock")
        self._wait_for_tokens_timeout = _wait_for_tokens_timeout
        self._wait_for_tokens_check_freq = _wait_for_tokens_check_freq

    def set_credentials(self, creds: Creds):
        """Set the credentials used to request new tokens.

        Needed when no valid cached or refresh token is available.
        Returns the manager instance to allow chaining, e.g.:
        ``mgr = OAuth2TokenManager(client).set_credentials(creds)``.

        Parameters
        ----------
        - `creds`: *Creds*
            Username and password pair.
        """
        self.creds = creds
        return self

    def update_token(self, force_recreate: bool = False, force_refresh: bool = False) -> AuthTokens:
        """Return valid tokens, refreshing or recreating them as necessary.

        Parameters
        ----------
        - `force_recreate`: *bool*
            bypass cached tokens and refresh flow, authenticate from credentials
        - `force_refresh`: *bool*
            request a new token via the refresh token even if still valid

        Returns tokens from the tokens file if present and not due for
        refresh; otherwise attempts a refresh-token flow, falling back to
        credentials-based authentication when the refresh token is invalid
        (HTTP 401). Raises NoCredentialsProvidedError if credentials are
        needed but were not supplied.
        """
        logger.trace(f"update_token, force_refresh: {force_refresh}")

        if self._lock_file.exists():
            logger.trace("- lock file exists")
            if self._lock_file_too_old():
                logger.trace("- lock file too old, deleting")
                try:
                    self._lock_file.unlink()
                except FileNotFoundError:
                    pass
            else:
                token = self._wait_for_tokens(
                    self._wait_for_tokens_timeout,
                    self._wait_for_tokens_check_freq,
                )
                if token is not None:
                    return token

        if force_recreate:
            logger.debug("Using credentials-based authentication")
            return self._write_token_file_from_credentials()

        current_token = self._tokens_or_none()
        if current_token is not None and not current_token.expired() and not force_refresh:
            logger.debug("Using token from token file")
            return current_token

        if current_token is not None:
            logger.debug(
                "Refreshing token; expired=%s, force_refresh=%s",
                current_token.expired(),
                force_refresh,
            )
            try:
                return self._write_token_file_from_refresh_token(current_token.refresh_token)
            except (requests.HTTPError, AuthError) as exc:
                response = exc.response if isinstance(exc, requests.HTTPError) else None
                if response is None and exc.__cause__ is not None:
                    cause = exc.__cause__
                    if isinstance(cause, requests.HTTPError):
                        response = cause.response

                if response is not None and response.status_code == 401:
                    if self.creds is None:
                        raise NoCredentialsProvidedError(
                            "The saved token has expired and its refresh token is no "
                            "longer valid, but no username and password are available "
                            "to create a new one."
                        ) from exc
                    logger.warning(
                        "Refresh token is invalid, could not refresh access token. "
                        "Attempting to generate a new refresh token using credentials..."
                    )
                    return self._write_token_file_from_credentials()
                raise

        return self._write_token_file_from_credentials()

    def _lock_file_too_old(self) -> bool:
        try:
            file_time = self._lock_file.stat().st_mtime
        except FileNotFoundError:
            return False
        return time.time() - file_time > 15

    def _write_token_file_from_refresh_token(self, refresh_token: str) -> AuthTokens:
        logger.trace("- get token from refresh token")
        token = self.client.authenticate_with_refresh_token(refresh_token)
        with open_locked(lockfile_path=self._lock_file, delete=True):
            token.to_file(self.tokens_file)
        return token

    def _write_token_file_from_credentials(self) -> AuthTokens:
        logger.trace("- get token from credentials")
        self.creds = self._ensure_credentials()
        token = self.client.authenticate_with_credentials(self.creds)
        with open_locked(lockfile_path=self._lock_file, delete=True):
            token.to_file(self.tokens_file)
        return token

    def _ensure_credentials(self) -> Creds:
        if self.creds is None:
            raise NoCredentialsProvidedError(
                "No credentials provided and the stored token cannot be refreshed. "
                "Set the EUMDAC_USER and EUMDAC_PW environment variables, or run "
                "'eumdac auth --interactive' to authenticate again."
            )
        return self.creds

    def _tokens_or_none(self) -> AuthTokens | None:
        if not self.tokens_file.exists():
            logger.trace("- token file does not exist")
            return None

        try:
            token = AuthTokens.from_file(self.tokens_file)
            logger.trace("- got token from file %s", self.tokens_file)
            return token
        except (json.decoder.JSONDecodeError, KeyError, TypeError, ValueError, OSError):
            logger.trace("- unable to read token file %s", self.tokens_file)
            return None

    def _wait_for_tokens(
        self,
        _timeout: timedelta = timedelta(seconds=3),
        _check_frequency: timedelta = timedelta(seconds=0.5),
    ) -> AuthTokens | None:
        logger.trace("- wait for tokens (timeout: %s)", _timeout)
        deadline = time.monotonic() + _timeout.total_seconds()

        while time.monotonic() < deadline:
            tokens = self._tokens_or_none()
            if tokens is not None:
                logger.trace("- return token")
                return tokens

            sleep_seconds = min(
                _check_frequency.total_seconds(),
                max(0, deadline - time.monotonic()),
            )
            if sleep_seconds > 0:
                logger.trace("- sleeping for %s seconds", sleep_seconds)
                time.sleep(sleep_seconds)

        logger.trace("- token lock still present, returning None")
        return None


class AuthError(EumdacError):
    """Raised when the OAuth2 authorization or token flow fails."""


class NoCredentialsProvidedError(AuthError):
    """Raised when credentials-based authentication is required but no credentials are available."""
