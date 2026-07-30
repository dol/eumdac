import base64
import hashlib
import json
import logging
import os
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, NamedTuple, Union
from urllib.parse import parse_qs, urlencode, urljoin, urlparse

import requests

from eumdac.errors import EumdacError
from eumdac.lockfile import open_locked
from eumdac.logging import logger
from eumdac.request import post


def rand_b64url(num_bytes: int = 32) -> str:
    """
    Return a URL-safe base64 string without '=' padding.
    Uses cryptographically secure randomness.
    """
    # token_urlsafe already returns base64url without '='
    return secrets.token_urlsafe(num_bytes)


def pkce_s256(code_verifier: str) -> str:
    """
    Compute S256 PKCE code_challenge for a given code_verifier.
    """
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    b64 = base64.urlsafe_b64encode(digest).decode("ascii")
    return b64.rstrip("=")


def build_auth_url(redirect_uri, cas_authorize) -> tuple[str, str, str]:
    """
    Build the authorization URL and return (url, state, code_verifier).
    """
    state = rand_b64url(24)
    code_verifier = rand_b64url(64)  # 43–128 chars
    code_challenge = pkce_s256(code_verifier)

    query = {
        "response_type": "code",
        "client_id": "api-public-auth-code",
        "redirect_uri": redirect_uri,
        "scope": "openid profile email",
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
        "response_mode": "fragment",
    }

    auth_url = f"{cas_authorize}?{urlencode(query)}"
    return auth_url, state, code_verifier


def emulate_browser_requests(
    auth_url: str,
    redirect_uri: str,
    username: str,
    password: str,
) -> str:
    """Perform the CAS PKCE login using requests only; return the authorization code.

    1. GET auth_url — CAS responds with a login form (may chain through redirects).
    2. Parse the hidden form fields (CAS uses an 'execution' CSRF token).
    3. POST credentials + hidden fields to the form action.
    4. Manually follow the HTTP redirect chain.
    5. When the Location header points to redirect_uri, the code is in the
       URL fragment (e.g. #code=...&state=...) — readable from the header
       without ever fetching the page.
    """
    session = requests.Session()

    session.headers["User-Agent"] = (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    )

    # Step 1: GET auth URL, following server-side redirects to the login form.
    resp = session.get(auth_url, timeout=20)
    if not resp.ok:
        raise SystemExit(f"CAS auth URL returned HTTP {resp.status_code}.\n" f"URL: {auth_url}")

    # Step 2: Parse the login form.
    match = re.search(r"<input.*?name=\"execution\".*?value=\"(.*?)\"", resp.text)
    if not match:
        raise Exception("Could not find exectuion in response")
    execution = match.groups(1)[0]

    form_action = urljoin(resp.url, "login")
    form_data = {
        "_eventId": "submit",
        "execution": execution,
        "username": username,
        "password": password,
    }

    # Step 3: POST credentials; do NOT follow redirects automatically so we can
    # inspect each Location header before the requests library follows it.
    resp = session.post(form_action, data=form_data, allow_redirects=False, timeout=20)

    # Step 4: Walk the redirect chain manually.
    for _ in range(15):  # safety cap on redirect hops
        if resp.status_code not in (301, 302, 303, 307, 308):
            raise Exception("Incorrect Credentials")

        location = resp.headers.get("Location", "")
        if not location:
            break

        location = urljoin(resp.url, location)
        logging.debug(location)

        parsed = urlparse(location)
        params = parse_qs(parsed.fragment)
        logging.debug(params)

        if "code" in params:
            return params["code"][0]

        # Follow the redirect to the next hop.
        if resp.status_code == 303:
            # 303 See Other always uses GET regardless of original method.
            resp = session.get(location, allow_redirects=False, timeout=20)
        elif resp.status_code in (301, 302):
            # Convention (not RFC): browsers reissue as GET; we do the same.
            resp = session.get(location, allow_redirects=False, timeout=20)
        else:
            # 307/308 preserve the method.
            resp = session.post(location, data=form_data, allow_redirects=False, timeout=20)

    # If we land on a page rather than a redirect, check for a login error message.
    if resp.status_code == 200 and resp.text:
        lowered = resp.text.lower()
        if "invalid credentials" in lowered or "authentication failed" in lowered:
            raise Exception(
                "CAS rejected the credentials.\n"
                "Check eumetsat_username and eumetsat_password in credentials.yaml."
            )
    raise Exception(
        "Authorization code not captured after following the redirect chain.\n"
        f"Last URL: {resp.url}  (HTTP {resp.status_code})\n"
        "The CAS flow may have changed — try the Playwright version:\n"
        "  python tools/renew_refresh_token.py --env <ENV> --headed"
    )


class AuthTokens(NamedTuple):
    access_token: str
    refresh_token: str
    token_type: str
    expires: datetime
    scope: str

    @classmethod
    def from_json(cls, json_str: str) -> "AuthTokens":
        data = json.loads(json_str)
        data["expires"] = datetime.fromisoformat(data["expires"])
        return cls(**data)

    @classmethod
    def from_file(cls, filepath: Union[str, Path]) -> "AuthTokens":
        with open(filepath, "r") as f:
            json_str = f.read()
        return cls.from_json(json_str)

    def as_json(self) -> str:
        return json.dumps(
            {
                "access_token": self.access_token,
                "refresh_token": self.refresh_token,
                "token_type": self.token_type,
                "expires": self.expires.isoformat(),
                "scope": self.scope,
            }
        )

    def to_file(self, filepath: Union[str, Path]) -> None:
        with open(filepath, "w") as f:
            f.write(self.as_json())
        os.chmod(filepath, 0o600)

    def expired(
        self, early_refresh_seconds: int = 600, now: datetime = datetime.now(tz=timezone.utc)
    ) -> bool:
        return (self.expires - now).total_seconds() < early_refresh_seconds


class Creds(NamedTuple):
    user: str
    pw: str


class OAuth2Client:
    def __init__(
        self,
        cas_token_uri: str,
        cas_authorize_uri: str,
        redirect_uri: str,
        client_id: str = "api-public-auth-code",
    ):
        self.client_id = client_id
        self.cas_token_uri = cas_token_uri
        self.redirect_uri = redirect_uri
        self.cas_authorize_uri = cas_authorize_uri

    def authenticate_with_credentials(self, creds: Creds) -> AuthTokens:
        """Authenticate using username and password."""
        logger.debug("authenticate_with_credentials")
        auth_url, state, code_verifier = build_auth_url(self.redirect_uri, self.cas_authorize_uri)
        code = emulate_browser_requests(auth_url, self.redirect_uri, creds.user, creds.pw)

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
        logger.debug("authenticate_with_refresh_token")
        data = {
            "grant_type": "refresh_token",
            "client_id": self.client_id,
            "refresh_token": refresh_token,
        }

        return self._request_tokens(data)

    def _request_tokens(self, data: dict) -> AuthTokens:
        """Send token request to OAuth provider and parse response."""
        resp = post(self.cas_token_uri, data=data, timeout=30)
        resp.raise_for_status()

        content_type = resp.headers.get("Content-Type", "")
        if "application/json" not in content_type:
            raise AuthError(f"Unexpected response [non-json]: {resp.text}")

        try:
            r_json = resp.json()
            return AuthTokens(
                access_token=r_json["access_token"],
                refresh_token=r_json["refresh_token"],
                token_type=r_json["token_type"],
                expires=datetime.now(tz=timezone.utc)
                + timedelta(seconds=int(r_json["expires_in"])),
                scope=r_json["scope"],
            )
        except Exception as exc:
            raise AuthError(f"Unexpected response [json decoding]: {resp.text}") from exc


class OAuth2TokenManager:
    def __init__(
        self,
        client: Any,
        creds: Creds | None = None,
        tokens_file: str | Path | None = None,
        _wait_for_tokens_timeout=timedelta(seconds=3),
        _wait_for_tokens_check_freq=timedelta(seconds=0.5),
    ):
        self.creds = creds
        self.client = client
        self.tokens_file = (
            Path(tokens_file) if tokens_file else Path("~/.eumdac/token").expanduser()
        )
        self._lock_file = self.tokens_file.with_suffix(".lock")
        self._wait_for_tokens_timeout = _wait_for_tokens_timeout
        self._wait_for_tokens_check_freq = _wait_for_tokens_check_freq

    def update_token(self, force_refresh=False) -> AuthTokens:
        logger.debug("update_token")
        if self._lock_file.exists():
            logger.debug("- lock file exists")
            if self._lock_file_too_old():
                logger.debug("- lock file too old, deleting")
                self._lock_file.unlink()

            token = self._wait_for_tokens(
                self._wait_for_tokens_timeout, self._wait_for_tokens_check_freq
            )
            if token is not None:
                return token

        current_token = self._tokens_or_none()
        if current_token is not None:
            if current_token.expired() or force_refresh:
                logger.debug(f"expired: {current_token.expired()}")
                logger.debug(f"force refresh: {force_refresh}")
                try:
                    return self._write_token_file_from_refresh_token(current_token.refresh_token)
                except requests.HTTPError as exp:
                    logger.warning(
                        "Credentials based authentication required as refresh token is invalid"
                    )
                    if 401 == exp.response.status_code:
                        return self._write_token_file_from_credentials()
                    else:
                        raise exp
            else:
                return current_token
        return self._write_token_file_from_credentials()

    def _lock_file_too_old(self):
        file_time = self._lock_file.stat().st_mtime
        current_time = time.time()
        age = current_time - file_time
        return age > 15

    def _write_token_file_from_refresh_token(self, refresh_token):
        logger.debug("- get token from refresh token")
        token = self.client.authenticate_with_refresh_token(refresh_token)
        with open_locked(lockfile_path=self._lock_file, delete=True):
            token.to_file(self.tokens_file)
        return token

    def _write_token_file_from_credentials(self):
        self.creds = self._ensure_credentials()
        logger.debug("- get token credentials")
        token = self.client.authenticate_with_credentials(self.creds)
        with open_locked(lockfile_path=self._lock_file, delete=True):
            token.to_file(self.tokens_file)
        return token

    def _ensure_credentials(self) -> Creds:
        if self.creds is None:
            raise NoCredentialsProvidedError("No credenetials provided")
        return self.creds

    def _tokens_or_none(self) -> AuthTokens | None:
        if not self.tokens_file.exists():
            logger.debug("- tokens file doesnt exist")
            return None
        try:
            ret = AuthTokens.from_file(self.tokens_file)
            logger.debug(f"- Got token from file {self.tokens_file}")
            return ret
        except json.decoder.JSONDecodeError:
            logger.debug(f"- JSON Decode Error on {self.tokens_file}")
            return None
        except KeyError:
            logger.debug(f"- Key Error on {self.tokens_file}")
            return None

    def _wait_for_tokens(
        self, _timeout=timedelta(seconds=3), _check_frequency=timedelta(seconds=0.5)
    ) -> AuthTokens | None:
        logger.debug(f"- wait for tokens (timeout: {_timeout})")
        wait_time = timedelta(0)
        while wait_time < _timeout:
            tokens = self._tokens_or_none()
            if tokens is not None:
                logger.debug("- return token")
                return tokens
            logger.debug(f"- sleeping for {_check_frequency} seconds")
            time.sleep(_check_frequency.total_seconds())
            wait_time += _check_frequency
        logger.debug("- token lock still present, returning None")
        return None


class AuthError(EumdacError):
    pass


class NoCredentialsProvidedError(AuthError):
    pass
