"""One encrypted object, one peer and one short-lived Grotto Link session."""

import json
import queue
import subprocess
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from .crypto import b64, decrypt, encode, encrypt, raw, sha, signed, verify

MAX_BYTES = 32 * 1024 * 1024

BLOCK = 4 * 1024 * 1024
OFFER = "link/offer.json"
ANSWER = "link/answer.json"


def binary():
    candidates = [
        Path(__file__).resolve().parents[1] / "bin/grotto-idle-link",
        Path.home() / "Applications/Grotto.app/Contents/MacOS/grotto-idle-link",
        Path("/Applications/Grotto.app/Contents/MacOS/grotto-idle-link"),
    ]
    for path in candidates:
        if not path.is_file():
            continue
        if sys.platform == "darwin":
            requirement = 'anchor apple generic and certificate leaf[subject.OU] = "F25JD2C29Z"'
            check = subprocess.run(
                ["/usr/bin/codesign", "--verify", "-R=" + requirement, str(path)],
                capture_output=True,
                check=False,
                timeout=10,
            )
            if check.returncode:
                continue
        return str(path)
    raise ValueError("Grotto Link is unavailable. Check the signed app or use GitHub sync")


class Link:
    def __init__(self, folder, lifetime, local=False):
        config = {
            "mode": "connect",
            "disablePortMapping": True,
            "expiresAt": int((time.time() + lifetime + 15) * 1000),
        }
        if folder:
            config.update(
                mode="serve",
                backend="batch-cache",
                routes="batch-cache",
                cacheDirectory=str(folder),
            )
        if local:
            config.update(includeLoopback=True, disableHost=True, disableStun=True)
        self.process = subprocess.Popen(
            [binary(), "stdio"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            env={"PATH": "/usr/bin:/bin"},
        )
        self.events = queue.Queue()
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()
        try:
            self.send(config)
            ready = self.wait("ready", 22)
            self.peer = {"candidates": ready["candidates"], "publicKey": ready["publicKey"]}
            self.listener = ready.get("listen", "")
        except BaseException:
            self.close()
            raise

    def _read(self):
        try:
            for line in self.process.stdout:
                self.events.put(json.loads(line))
        finally:
            self.events.put({"event": "eof"})

    def send(self, data):
        self.process.stdin.write(json.dumps(data) + "\n")
        self.process.stdin.flush()

    def wait(self, name, seconds):
        end = time.monotonic() + seconds
        while True:
            try:
                e = self.events.get(timeout=max(0, end - time.monotonic()))
            except queue.Empty as error:
                raise TimeoutError("Grotto WireGuard handshake timed out") from error
            if e["event"] == name:
                return e
            if e["event"] in ("eof", "error", "closed"):
                raise ValueError("Grotto Link closed before completing the transfer")

    def close(self):
        try:
            self.process.stdin.close()
        except BrokenPipeError:
            pass
        try:
            self.process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.reader.join(timeout=2)
        self.process.stdout.close()


@contextmanager
def tunnel(folder, seconds, local):
    link = Link(folder, seconds, local)
    try:
        yield link
    finally:
        link.close()


def frames(data):
    for i in range(0, len(data), BLOCK):
        block = data[i : i + BLOCK]
        digest = sha(block)
        yield str(uuid.UUID(digest[:32])), digest, block


def signal(git, file, key, scope, fp, signer, body):
    _, old = git.read(file)
    packet = signed({"device": fp, "scope": scope, **body}, signer)
    wrapped = {"payload": b64(encrypt(key, encode(packet), [file, scope]))}
    git.write(file, encode(wrapped), old)


def message(git, file, key, scope, roster, fp):
    data, _ = git.read(file)
    if not data:
        return None
    try:
        msg = json.loads(decrypt(key, raw(data["payload"]), [file, scope]))
        sender = msg["body"]["device"]
        if sender == fp or sender not in roster:
            return None
        body = verify(msg, roster[sender])
        if body["scope"] == scope and time.time() < body["expires"] < time.time() + 360:
            return body
    except (ValueError, KeyError, TypeError):
        pass
    return None


def offer(
    git, scope, key, fp, signer, roster, data, *, seconds=90, local=False, still_current=None
):
    if len(data) > MAX_BYTES or sha(data) != scope["digest"]:
        raise ValueError("Invalid encrypted transfer")
    with TemporaryDirectory(prefix="outpace-wire-") as tmp:
        folder = Path(tmp).resolve()
        chunks = []
        for name, digest, block in frames(data):
            (folder / (name + "." + digest)).write_bytes(block)
            chunks.append(digest)
        with tunnel(folder, seconds, local) as link:
            nonce = uuid.uuid4().hex
            until = int(time.time()) + seconds
            signal(
                git,
                OFFER,
                key,
                scope,
                fp,
                signer,
                {"nonce": nonce, "expires": until, "peer": link.peer, "chunks": chunks},
            )
            while time.time() < until:
                answer = message(git, ANSWER, key, scope, roster, fp)
                if not answer or answer.get("nonce") != nonce:
                    time.sleep(min(2, seconds / 10))
                    continue
                if still_current and not still_current():
                    raise ValueError("This offer expired because the project changed")
                if roster[answer["device"]]["uid"] not in git.members():
                    raise ValueError("Peer no longer has access")
                link.send({"peer": answer["peer"]})
                path = link.wait("connected", 18)["path"]
                # Only report delivery when the peer confirms the complete object digest.
                while time.time() < until:
                    ack = message(git, ANSWER, key, scope, roster, fp)
                    if ack and ack["device"] == answer["device"] and ack.get("received") == nonce:
                        return {
                            "state": "delivered",
                            "transport": "grotto-wireguard",
                            "bytes": len(data),
                            "path": path,
                            "sha256": scope["digest"],
                        }
                    time.sleep(1)
                break
    return {"state": "expired", "transport": "none"}


def receive(git, scope, key, fp, signer, roster, *, local=False):
    msg = message(git, OFFER, key, scope, roster, fp)
    if not msg or not 1 <= len(msg["chunks"]) <= MAX_BYTES // BLOCK:
        raise ValueError("No live Grotto offer for this snapshot")
    with tunnel(None, 70, local) as link:
        answer = {"nonce": msg["nonce"], "expires": msg["expires"], "peer": link.peer}
        signal(git, ANSWER, key, scope, fp, signer, answer)
        link.send({"peer": msg["peer"]})
        path = link.wait("connected", 22)["path"]
        if not link.listener.startswith("127.0.0.1:"):
            raise ValueError("Expected a local Grotto Link")
        blocks = []
        with httpx.Client(
            base_url="http://" + link.listener, trust_env=False, timeout=20
        ) as client:
            for digest in msg["chunks"]:
                name = str(uuid.UUID(digest[:32]))
                for attempt in range(2):
                    try:
                        block = bytearray()
                        with client.stream(
                            "GET",
                            "/grotto/v1/outputs/" + name,
                            headers={"X-Grotto-Sha256": digest},
                            timeout=8 if not attempt else 20,
                        ) as response:
                            response.raise_for_status()
                            for part in response.iter_raw():
                                block.extend(part)
                                if len(block) > BLOCK:
                                    raise ValueError("Oversize Grotto block")
                        if sha(block) != digest:
                            raise ValueError("Grotto block integrity check failed")
                        blocks.append(block)
                        break
                    except httpx.TransportError:
                        if attempt:
                            raise
                        time.sleep(0.5)
        data = b"".join(blocks)
        if sha(data) != scope["digest"]:
            raise ValueError("Grotto snapshot integrity check failed")
        signal(
            git,
            ANSWER,
            key,
            scope,
            fp,
            signer,
            {"received": msg["nonce"], "expires": msg["expires"]},
        )
        return data, {
            "transport": "grotto-wireguard",
            "path": path,
            "bytes": len(data),
            "sha256": scope["digest"],
        }
