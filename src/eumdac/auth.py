# TODO: refactor this
# /// script
# requires-python = ">=3.9"
# dependencies = [
#     "playwright>=1.59.0",
#     "requests>=2.32.5",
# ]
# ///
import base64
import hashlib
import json
import logging
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import NamedTuple, Union
from urllib.parse import parse_qs, urlencode, urljoin, urlparse

import requests

from eumdac.errors import EumdacError

# TODO: move to config
# ======= Configuration =======
CAS_LOGIN = "https://vuser.eumetsat.int/cas/login"
CAS_AUTHORIZE = "https://vuser.eumetsat.int/cas/oidc/oidcAuthorize"
CAS_TOKEN = "https://vuser.eumetsat.int/cas/oauth2.0/accessToken"
CLIENT_ID = "api-public-auth-code"
REDIRECT_URI = "https://vapi.eumetsat.int/cli"
SCOPES = "openid profile email"
# =============================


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


def build_auth_url(response_mode="fragment") -> tuple[str, str, str]:
    """
    Build the authorization URL and return (url, state, code_verifier).
    """
    state = rand_b64url(24)
    code_verifier = rand_b64url(64)  # 43–128 chars
    code_challenge = pkce_s256(code_verifier)

    query = {
        "response_type": "code",
        "client_id": CLIENT_ID,
        "redirect_uri": REDIRECT_URI,
        "scope": SCOPES,
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
        "response_mode": response_mode,
    }

    auth_url = f"{CAS_AUTHORIZE}?{urlencode(query)}"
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
        return (self.expires - now).total_seconds() > early_refresh_seconds


def auth_via_requests(user, passwd) -> AuthTokens:
    auth_url, state, code_verifier = build_auth_url("fragment")

    code = emulate_browser_requests(auth_url, REDIRECT_URI, user, passwd)

    data = {
        "grant_type": "authorization_code",
        "client_id": CLIENT_ID,
        "redirect_uri": REDIRECT_URI,
        "code": code,
        "code_verifier": code_verifier,
    }

    try:
        resp = requests.post(CAS_TOKEN, data=data, timeout=30)
    except Exception as exc:
        raise AuthError(f"Request failed: {exc}") from exc

    content_type = resp.headers.get("Content-Type", "")
    if "application/json" in content_type:
        #  try:
        r_json = resp.json()
        return AuthTokens(
            access_token=r_json["access_token"],
            refresh_token=r_json["refresh_token"],
            token_type=r_json["token_type"],
            expires=datetime.now(tz=timezone.utc) + timedelta(seconds=int(r_json["expires_in"])),
            scope=r_json["scope"],
        )
        #  except Exception as exc:
        #  raise AuthError(f"Unexpected response: {resp.text}") from exc
    else:
        raise AuthError(f"Unexpected response: {resp.text}")


class AuthError(EumdacError):
    pass
