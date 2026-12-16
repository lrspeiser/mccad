"""One signing and exchange identity per local account and dedicated repository."""

import base64
import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ed25519, x25519
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def b64(data):
    return base64.b64encode(data).decode()


def raw(data):
    return base64.b64decode(data, validate=True)


def save(path, data):
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(encode(data))
    Path(f.name).replace(path)


def identity(folder, number, uid):
    path = folder / f"{number}-{uid}.key"
    if not path.exists():
        with open(path, "xb", opener=lambda name, flags: os.open(name, flags, 0o600)) as f:
            f.write(os.urandom(64))
    if path.is_symlink() or path.stat().st_mode & 0o077:
        raise ValueError("The Outpace device key must be private to your account")
    key = path.read_bytes()
    signer = ed25519.Ed25519PrivateKey.from_private_bytes(key[:32])
    exchange = x25519.X25519PrivateKey.from_private_bytes(key[32:])
    device = {
        "uid": uid,
        "repo": number,
        "sign": b64(signer.public_key().public_bytes_raw()),
        "box": b64(exchange.public_key().public_bytes_raw()),
    }
    return device, signer, exchange


def fingerprint(device):
    return sha(encode(device))


def signed(body, signer):
    return {"body": body, "signature": b64(signer.sign(encode(body)))}


def verify(packet, device):
    try:
        ed25519.Ed25519PublicKey.from_public_bytes(raw(device["sign"])).verify(
            raw(packet["signature"]), encode(packet["body"])
        )
        return packet["body"]
    except (ValueError, InvalidSignature) as exc:
        raise ValueError("Invalid Outpace device signature") from exc


def encrypt(key, data, context):
    nonce = os.urandom(12)
    return nonce + AESGCM(key).encrypt(nonce, data, encode(context))


def decrypt(key, data, context):
    try:
        return AESGCM(key).decrypt(data[:12], data[12:], encode(context))
    except InvalidTag as error:
        raise ValueError("Outpace snapshot authentication failed") from error


def derive(secret, public, context):
    shared = secret.exchange(x25519.X25519PublicKey.from_public_bytes(raw(public)))
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=encode(context)).derive(
        shared
    )


def wrap(key, devices, context):
    ephemeral = x25519.X25519PrivateKey.generate()
    return {
        "ephemeral": b64(ephemeral.public_key().public_bytes_raw()),
        "keys": {
            fp: b64(encrypt(derive(ephemeral, d["box"], [context, fp]), key, context))
            for fp, d in devices.items()
        },
    }


def unwrap(envelope, fp, secret, context):
    if fp not in envelope["keys"]:
        raise ValueError("This Mac needs approval from the project owner")
    return decrypt(
        derive(secret, envelope["ephemeral"], [context, fp]), raw(envelope["keys"][fp]), context
    )
