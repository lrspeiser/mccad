"""Sign in with ChatGPT for an eligible private local McCAD pilot."""

import asyncio
import base64
import fcntl
import hashlib
import hmac
import json
import os
import secrets
import stat
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit
from uuid import uuid4

import httpx
import jwt

ISSUER = "https://auth.openai.com"
AUTHORIZE = f"{ISSUER}/api/accounts/authorize"
TOKEN = f"{ISSUER}/api/accounts/oauth/token"
REVOKE = f"{ISSUER}/api/accounts/oauth/revoke"
JWKS = f"{ISSUER}/.well-known/jwks.json"
RESOURCE = "https://api.openai.com/v1"
DYNAMIC = "dynamic_agent_client"
CALLBACK = "/auth/callback"
SCOPES = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
PLAN_SCOPES = {"resource.invoke", "chatgpt.tokens.use.direct"}


def require_pilot():
    if os.getenv("MCCAD_CHATGPT_LOCAL_PILOT") != "1":
        raise ValueError("ChatGPT plan usage is available in the eligible private local pilot.")


class AccountStore:
    def __init__(self, directory=None):
        path = directory or os.getenv("MCCAD_CHATGPT_ACCOUNT_DIR")
        self.directory = (
            Path(path) if path else (Path.home() / "Library/Application Support/McCAD/ChatGPT")
        )

    @contextmanager
    def locked(self):
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = self.directory.lstat()
        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o700
        ):
            raise ValueError("The ChatGPT account folder needs owner-only permissions (0700).")
        flags = os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(self.directory / "account.lock", flags, 0o600), "rb") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ValueError("Another Outpace CAD window is managing the ChatGPT account.") from exc
            yield

    def read(self, name):
        try:
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
            with os.fdopen(os.open(self.directory / name, flags), "rb") as file:
                info = os.fstat(file.fileno())
                if (
                    not stat.S_ISREG(info.st_mode)
                    or info.st_uid != os.getuid()
                    or stat.S_IMODE(info.st_mode) != 0o600
                    or info.st_size > 160_000
                ):
                    raise ValueError(
                        "The ChatGPT account record needs owner-only permissions (0600)."
                    )
                return json.load(file)
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as exc:
            raise ValueError("Could not read the protected ChatGPT account record.") from exc

    def write(self, name, value):
        with tempfile.NamedTemporaryFile(
            dir=self.directory, mode="w", encoding="utf-8", delete=False
        ) as file:
            temporary = Path(file.name)
            try:
                json.dump(value, file)
                file.flush()
                os.fsync(file.fileno())
                os.replace(temporary, self.directory / name)
            finally:
                temporary.unlink(missing_ok=True)


def string_field(data, name):
    value = data.get(name)
    if not isinstance(value, str) or not value or len(value) > 48_000:
        raise ValueError("OpenAI returned an incomplete ChatGPT authorization.")
    return value


def token_fields(data, previous_scopes=None):
    scopes = (
        previous_scopes
        if "scope" not in data and previous_scopes
        else (string_field(data, "scope").split())
    )
    lifetime = data.get("expires_in")
    if (
        type(lifetime) is not int
        or lifetime <= 0
        or string_field(data, "token_type").lower() != "bearer"
    ):
        raise ValueError("OpenAI returned an invalid ChatGPT session lifetime or token type.")
    return {
        "scopes": scopes,
        "access_token": string_field(data, "access_token"),
        "refresh_token": string_field(data, "refresh_token"),
        "expires_at": time.time() + lifetime,
    }


async def fetch_tokens(client, fields):
    response = await client.post(TOKEN, data=fields | {"resource": RESOURCE})
    if not response.is_success:
        try:
            retry_login = response.json().get("error") in {"invalid_grant", "invalid_client"}
        except (ValueError, AttributeError):
            retry_login = False
        if retry_login:
            raise ValueError("ChatGPT sign-in expired or was revoked. Use Continue with ChatGPT.")
        raise ValueError(
            f"OpenAI could not complete ChatGPT sign-in (HTTP {response.status_code})."
        )
    return response.json()


async def identity(client, token, client_id, nonce):
    try:
        key_id = jwt.get_unverified_header(token)["kid"]
        keys = (await client.get(JWKS)).raise_for_status().json()["keys"]
        key = next(key for key in keys if key.get("kid") == key_id and key.get("kty") == "RSA")
        claims = jwt.decode(
            token,
            jwt.PyJWK.from_dict(key).key,
            algorithms=["RS256"],
            issuer=ISSUER,
            audience=client_id,
            options={"require": ["iss", "aud", "exp", "sub", "nonce"]},
        )
        # OIDC permits an audience list only when this client is the authorized party.
        if (
            isinstance(claims["aud"], list)
            and len(claims["aud"]) > 1
            and claims.get("azp") != client_id
        ):
            raise ValueError("Unexpected OIDC authorized party")
        if not hmac.compare_digest(string_field(claims, "nonce").encode(), nonce.encode()):
            raise ValueError("Unexpected OIDC nonce")
        return {
            "subject": string_field(claims, "sub"),
            "email": string_field(claims, "email")
            if claims.get("email_verified") is True
            else None,
        }
    except (jwt.PyJWTError, ValueError, KeyError, StopIteration) as exc:
        raise ValueError("Could not verify the ChatGPT account returned by OpenAI.") from exc


def callback_result(target, state, known_client):
    url = urlsplit(target)
    if url.path != CALLBACK or url.netloc or url.scheme:
        return None
    query = parse_qs(url.query, keep_blank_values=True, max_num_fields=20)
    states = query.get("state", [])
    if len(states) != 1 or not hmac.compare_digest(states[0].encode(), state.encode()):
        return None
    if "error" in query:
        raise ValueError("ChatGPT sign-in was declined or stopped in the browser.")
    client_id = query.get("client_id", [known_client])
    code = query.get("code", [])
    if (
        len(client_id) != 1
        or not client_id[0]
        or client_id[0] == DYNAMIC
        or (known_client and known_client != client_id[0])
        or len(code) != 1
        or not code[0]
    ):
        raise ValueError("OpenAI returned an incomplete ChatGPT sign-in.")
    return {"client_id": client_id[0], "code": code[0]}


async def authorize(client, store, emit):
    current = store.read("account.json") or {}
    host = store.read("host.json")
    if host is None:
        host = {"id": uuid4().urn}
        store.write("host.json", host)
    state, nonce, verifier = (secrets.token_urlsafe(48) for _ in range(3))
    known_client = current.get("client_id")
    completed = asyncio.get_running_loop().create_future()

    async def callback(reader, writer):
        valid = False
        try:
            async with asyncio.timeout(4):
                header = await reader.readuntil(b"\r\n\r\n")
            method, target, _ = header.split(b"\r\n", 1)[0].decode("ascii").split()
            if method == "GET" and not completed.done():
                try:
                    result = callback_result(target, state, known_client)
                except ValueError as exc:
                    completed.set_exception(exc)
                    valid = True
                else:
                    if result:
                        completed.set_result(result)
                        valid = True
        except (ValueError, TimeoutError, asyncio.LimitOverrunError, asyncio.IncompleteReadError):
            pass
        try:
            line = "200 OK" if valid else "400 Bad Request"
            body = b"\nReturn to Outpace CAD for the sign-in result." if valid else b"\nInvalid callback."
            writer.write(
                f"HTTP/1.1 {line}\r\nCache-Control: no-store\r\nConnection: close\r\n"
                "Referrer-Policy: no-referrer\r\nContent-Type: text/plain; charset=utf-8\r\n"
                f"Content-Length: {len(body)}\r\n\r\n".encode()
                + body
            )
            await writer.drain()
        except OSError:
            pass
        finally:
            writer.close()

    server = await asyncio.start_server(callback, "127.0.0.1", 0, limit=16_384)
    async with server:
        redirect = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}{CALLBACK}"
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        query = {
            "client_id": known_client or DYNAMIC,
            "ext_agent_host_id": host["id"],
            "response_type": "code",
            "redirect_uri": redirect,
            "scope": SCOPES,
            "resource": RESOURCE,
            "state": state,
            "nonce": nonce,
            "code_challenge_method": "S256",
            "code_challenge": challenge.decode().rstrip("="),
        }
        if not known_client:
            query["agent_name_hint"] = "McCAD"
        # Account selection stays with OpenAI. No token hints pass through desktop events.
        emit("auth_url", url=f"{AUTHORIZE}?{urlencode(query)}")
        try:
            result = await asyncio.wait_for(completed, 300)
        except TimeoutError as exc:
            raise ValueError("ChatGPT sign-in timed out. Start again from CAD Chat.") from exc

    data = await fetch_tokens(
        client,
        result
        | {
            "grant_type": "authorization_code",
            "code_verifier": verifier,
            "redirect_uri": redirect,
        },
    )
    id_token = string_field(data, "id_token")
    verified = await identity(client, id_token, result["client_id"], nonce)
    if current and verified["subject"] != current["subject"]:
        raise ValueError("Choose the ChatGPT account already registered with Outpace CAD.")
    account = (
        verified
        | token_fields(data)
        | {
            "client_id": result["client_id"],
            "issuer": ISSUER,
            "id_token": id_token,
        }
    )
    store.write("account.json", account)
    check_scope(account)
    return account


def check_scope(account):
    if not PLAN_SCOPES.issubset(account["scopes"]):
        raise ValueError("ChatGPT plan permission was not granted in the browser.")


async def active_account(client, store):
    account = store.read("account.json")
    if not account or not account.get("refresh_token"):
        return None
    check_scope(account)
    if time.time() + 60 < account["expires_at"]:
        return account
    data = await fetch_tokens(
        client,
        {
            "grant_type": "refresh_token",
            "client_id": account["client_id"],
            "refresh_token": account["refresh_token"],
        },
    )
    updated = account | token_fields(data, previous_scopes=account["scopes"])
    store.write("account.json", updated)
    check_scope(updated)
    return updated


def bearer(account):
    return {"Authorization": f"Bearer {account['access_token']}"}


async def models(client, account):
    response = await client.get(f"{RESOURCE}/models", headers=bearer(account))
    if not response.is_success:
        raise ValueError(f"Could not read the ChatGPT plan’s models (HTTP {response.status_code}).")
    return [
        {"id": item["slug"], "title": item["display_name"]}
        for item in response.json().get("models", [])
        if item.get("visibility") == "list" and item.get("slug") and item.get("display_name")
    ]


async def disconnect(client, store):
    account = store.read("account.json") or {}
    if not account.get("refresh_token"):
        return True
    revoked = False
    for delay in (0, 0.5, 1):
        await asyncio.sleep(delay)
        try:
            response = await client.post(
                REVOKE,
                data={
                    "token": account["refresh_token"],
                    "token_type_hint": "refresh_token",
                    "client_id": account["client_id"],
                },
                timeout=4,
            )
        except httpx.RequestError:
            continue
        revoked = response.status_code == 200
        if response.status_code < 500:
            break
    store.write(
        "account.json", {key: account[key] for key in ("client_id", "subject", "email", "issuer")}
    )
    return revoked


async def manage_account(action, emit, client, store):
    with store.locked():
        if action == "chatgpt_disconnect":
            revoke_confirmed = await disconnect(client, store)
            emit("account", connected=False, has_session=False, models=[])
            if not revoke_confirmed:
                emit("error", text="Signed out on this Mac. Revoke the app in ChatGPT Settings.")
            return
        saved = store.read("account.json") or {}
        emit("account", connected=False, has_session=bool(saved.get("refresh_token")), models=[])
        if action == "chatgpt_connect":
            emit("status", text="Finish signing in with ChatGPT in your browser")
            account = await authorize(client, store, emit)
        else:
            account = await active_account(client, store)
        if account:
            emit("account", connected=True, has_session=True, email=account["email"], models=[])
            emit(
                "account",
                connected=True,
                has_session=True,
                email=account["email"],
                models=await models(client, account),
            )
