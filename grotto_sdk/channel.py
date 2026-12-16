"""Signed, encrypted device mailboxes on a private project transport."""

import json
import time

from . import crypto as c

PREFIX = "Grotto SDK mailbox v1\n"
FRESH = 165


class Channel:
    """One replaceable message per approved device. The host supplies a private store."""

    def __init__(self, store, scope, key, device, signer, roster):
        self.store = store
        self.scope = scope
        self.key = key
        self.device = device
        self.signer = signer
        self.roster = roster
        self.messages = {}
        self.rows = {}
        if device not in roster:
            raise ValueError("Device approval required")
        self.context = ["grotto-channel-v1", scope]

    def refresh(self):
        self.messages = {}
        self.rows = {}
        active = self.store.members()
        for row in self.store.mailboxes():
            try:
                uid = row["user"]["id"]
                if uid not in active or not row["body"].startswith(PREFIX):
                    continue
                fp, encoded = row["body"][len(PREFIX) :].split("\n", 1)
                if fp not in self.roster or self.roster[fp]["uid"] != uid:
                    continue
                if fp == self.device:
                    self.rows[fp] = int(row["id"])
                packet = json.loads(c.decrypt(self.key, c.raw(encoded), self.context))
                body = c.verify(packet, self.roster[fp])
                if (
                    body["device"] != fp
                    or body["scope"] != self.scope
                    or type(body["at"]) is not int
                    or body["at"] > time.time() + 30
                ):
                    continue
                if not isinstance(body["payload"], dict):
                    continue
                if self.messages.get(fp, {}).get("at", 0) <= body["at"]:
                    self.messages[fp] = body
            except (TypeError, ValueError, KeyError, AttributeError, RecursionError):
                continue
        return self

    def publish(self, payload):
        body = {
            "device": self.device,
            "scope": self.scope,
            "at": int(time.time()),
            "payload": payload,
        }
        packet = c.signed(body, self.signer)
        text = (
            PREFIX + self.device + "\n" + c.b64(c.encrypt(self.key, c.encode(packet), self.context))
        )
        if len(text) > 60000:
            raise ValueError("Grotto update exceeds the mailbox limit")
        self.rows[self.device] = self.store.put_mailbox(self.rows.get(self.device), text)
        self.messages[self.device] = body

    def latest(self, fp):
        return self.messages.get(fp, {}).get("payload", {})

    def online(self, fp):
        return time.time() - self.messages.get(fp, {}).get("at", 0) < FRESH

    def presence(self):
        people = []
        for fp, row in self.messages.items():
            data = row["payload"]
            active = self.online(fp)
            last_edit = data.get("last_edit")
            people.append(
                {
                    "device": fp,
                    "github_id": self.roster[fp]["uid"],
                    "last_seen": row["at"],
                    "last_edit": last_edit
                    if type(last_edit) is int and 0 < last_edit <= row["at"]
                    else None,
                    "online": active,
                    "activity": "editing"
                    if active and data.get("editing") is True
                    else "viewing"
                    if active
                    else "away",
                    "compute": bool(active and data.get("compute") is True),
                }
            )
        return people
