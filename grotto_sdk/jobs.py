"""Opt-in, bounded, data-only jobs. The application owns the recipe allowlist."""

import time
import uuid

from .crypto import encode, sha

TTL = 900
MAX_DEVICES = 8


def submit(channel, request):
    targets = sorted(
        row["device"]
        for row in channel.presence()
        if row["compute"] and row["device"] != channel.device
    )
    if not targets:
        raise ValueError("Enable compute on a second approved device, then refresh.")
    return {
        "id": uuid.uuid4().hex,
        "devices": [channel.device] + targets[: MAX_DEVICES - 1],
        "expires": int(time.time()) + TTL,
        "request": request,
    }


def validate(channel, owner, job):
    if not isinstance(job, dict) or len(encode(job)) > 8192:
        return False
    devices = job.get("devices")
    return (
        type(job.get("expires")) is int
        and time.time() < job["expires"] <= time.time() + TTL + 30
        and isinstance(devices, list)
        and 2 <= len(devices) <= MAX_DEVICES
        and devices[0] == owner
        and all(isinstance(d, str) and d in channel.roster for d in devices)
        and len(devices) == len(set(devices))
        and isinstance(job.get("request"), dict)
        and isinstance(job.get("id"), str)
        and len(job["id"]) == 32
    )


def process(channel, payload, execute, *, consent):
    if not consent:
        return
    # At most one bounded recipe per idle turn. Never accept code, paths or a command line.
    for owner in [channel.device, *sorted(fp for fp in channel.messages if fp != channel.device)]:
        source = payload if owner == channel.device else channel.latest(owner)
        job = source.get("job")
        if (
            not source.get("compute")
            or not validate(channel, owner, job)
            or channel.device not in job["devices"]
        ):
            continue
        key = sha(encode(job))
        completed = payload.get("results", [])
        if any(row["key"] == key for row in completed):
            continue
        try:
            output = execute(
                job["request"], job["devices"].index(channel.device), len(job["devices"])
            )
            if len(encode(output)) > 4000:
                raise ValueError("Result too large")
        except (
            ValueError,
            RuntimeError,
            ArithmeticError,
            KeyError,
            TypeError,
            ImportError,
            OSError,
        ):
            output = {"error": "Cannot run this recipe on this device"}
        payload["results"] = [*completed[-5:], {"key": key, "value": output}]
        break


def collect(channel, job):
    key = sha(encode(job))
    results = {}
    for device in job["devices"]:
        rows = channel.latest(device).get("results")
        if isinstance(rows, list):
            for row in rows:
                if (
                    isinstance(row, dict)
                    and row.get("key") == key
                    and isinstance(row.get("value"), dict)
                ):
                    results[device] = row["value"]
    return results
