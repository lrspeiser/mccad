"""Preflight, independent reviewer authorization and immutable shop packet publication."""

import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from pydantic import Field, TypeAdapter

from .api import outputs
from .assembly_edit import Handle
from .delivery import BundleRef, Profile, copy_checked, signed_bytes, verify_files
from .packages import publish_files, save, sha, verified_manifest
from .revisions import FeatureID, Project, sign
from .study import digest
from .validation import Strict

PUBLIC_KEY = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
SIGNATURE = Annotated[str, Field(pattern=r"^[0-9a-f]{128}$")]


class Reviewer(Strict):
    public_key: PUBLIC_KEY
    projects: list[Project] = Field(min_length=1, max_length=100)
    profiles: list[Profile] = Field(min_length=1, max_length=2)


class Justification(Strict):
    id: FeatureID
    target: str | None = Field(default=None, max_length=128)
    note: str = Field(min_length=8, max_length=450)


class Authorize(Strict):
    preflight: Handle
    reviewer: FeatureID
    signature: SIGNATURE
    exceptions: list[Justification] = Field(default_factory=list, max_length=100)


def open_link(linked):
    run, manifest_hash = linked["run"], linked["sha256"]
    return verified_manifest(run + "." + sign(run + ":" + manifest_hash))


def payload(root, manifest, kind, file):
    if manifest.get("status") != kind:
        raise ValueError(f"Select a signed {kind} bundle")
    return json.loads(signed_bytes(root, manifest, file))


def preflight(request: BundleRef):
    origin, manifest, _, manifest_hash = verified_manifest(request.handle)
    packet = payload(origin, manifest, "shop_packet", "shop-packet.json")
    verify_files(origin, manifest)
    source = packet["source"]
    required = sorted(
        {(row["id"], row["target"]) for row in packet["issues"] if row["severity"] == "review"}
    )
    challenge = {
        "version": "mccad.shop-approval.v1",
        "packet_manifest": {"run": manifest["run"], "sha256": manifest_hash},
        "project": source["project"],
        "branch": source["branch"],
        "revision": source["revision"],
        "profile": packet["summary"]["profile"],
        "required_exceptions": [{"id": reason, "target": part} for reason, part in required],
    }
    decision = {
        "challenge": challenge,
        "issues": packet["issues"],
        "evidence": packet["evidence"],
        "eligible": packet["summary"]["blocking_count"] == 0,
    }
    if "engineering_records" in packet:
        records, claims = packet["engineering_records"], packet["evidence_claims"]
        challenge["evidence_set_sha256"] = digest({"records": records, "claims": claims})
        decision.update(engineering_records=records, evidence_claims=claims)
    with TemporaryDirectory(dir=outputs() / "v2") as temp:
        root = Path(temp)
        save(root, "release-preflight.json", decision)
        return publish_files(
            root,
            {
                "status": "release_preflight",
                **{key: challenge[key] for key in ("project", "branch", "revision")},
                **decision,
            },
        )


def approval_message(challenge, reviewer, exceptions):
    return json.dumps(
        {"challenge": challenge, "reviewer": reviewer, "exceptions": exceptions},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")


def verify_reviewer(challenge, reviewer, signature, exceptions):
    config = outputs() / "release-reviewers.json"
    if not config.is_file():
        raise ValueError("No release reviewers are configured for this workspace")
    reviewers = TypeAdapter(dict[FeatureID, Reviewer]).validate_json(config.read_bytes())
    identity = reviewers.get(reviewer)
    if (
        identity is None
        or challenge["project"] not in identity.projects
        or challenge["profile"] not in identity.profiles
    ):
        raise ValueError("Reviewer is outside the configured project or profile scope")
    signer = Ed25519PublicKey.from_public_bytes(bytes.fromhex(identity.public_key))
    try:
        signer.verify(bytes.fromhex(signature), approval_message(challenge, reviewer, exceptions))
    except InvalidSignature as error:
        raise ValueError("Reviewer signature does not match the packet and exceptions") from error
    return identity.public_key


def read_preflight(root, manifest):
    review = payload(root, manifest, "release_preflight", "release-preflight.json")
    if not review["eligible"]:
        raise ValueError("Preflight has blocking issues. Resolve them and build another packet")
    return review


def authorize(request: Authorize):
    origin, manifest, _, fingerprint = verified_manifest(request.preflight)
    review = read_preflight(origin, manifest)
    challenge = review["challenge"]
    exceptions = [row.model_dump() for row in request.exceptions]
    expected = {(row["id"], row["target"]) for row in challenge["required_exceptions"]}
    actual = {(row["id"], row["target"]) for row in exceptions}
    if expected != actual or len(actual) != len(exceptions):
        raise ValueError("Sign one justification for each of the listed review exceptions")
    public_key = verify_reviewer(challenge, request.reviewer, request.signature, exceptions)
    packet, packet_index, _, _ = open_link(challenge["packet_manifest"])
    verify_files(packet, packet_index)
    receipt = {
        "version": "mccad.approval-receipt.v1",
        "preflight_manifest": {"run": manifest["run"], "sha256": fingerprint},
        "challenge": challenge,
        "reviewer": request.reviewer,
        "public_key": public_key,
        "signature": request.signature,
        "exceptions": exceptions,
    }
    with TemporaryDirectory(dir=outputs() / "v2") as temp:
        root = Path(temp)
        save(root, "release-approval.json", receipt)
        return publish_files(
            root,
            {
                "status": "release_approval",
                "reviewer": request.reviewer,
                "revision": challenge["revision"],
                "approval_sha256": sha(root / "release-approval.json"),
            },
            run=digest(receipt)[:32],
        )


def make_archive(root, output):
    files = sorted(root.iterdir())
    with ZipFile(output, "w") as archive:
        for path in files:
            info = ZipInfo(path.name)
            info.compress_type = ZIP_DEFLATED
            with (
                archive.open(info, "w", force_zip64=True) as destination,
                path.open("rb") as source,
            ):
                shutil.copyfileobj(source, destination)


def publish(request: BundleRef):
    origin, index, approval_manifest, approval_hash = verified_manifest(request.handle)
    receipt = payload(origin, index, "release_approval", "release-approval.json")
    review_root, review_index, review_manifest, _ = open_link(receipt["preflight_manifest"])
    review = read_preflight(review_root, review_index)
    challenge = review["challenge"]
    if receipt["challenge"] != challenge:
        raise ValueError("Approval references different preflight evidence")
    current_key = verify_reviewer(
        challenge, receipt["reviewer"], receipt["signature"], receipt["exceptions"]
    )
    if current_key != receipt["public_key"]:
        raise ValueError("The configured reviewer key changed")
    packet, packet_index, packet_manifest, _ = open_link(challenge["packet_manifest"])
    output = outputs() / "v2"
    release_id = digest(
        {"version": "mccad.shop-release.v1", "approval_manifest_sha256": approval_hash}
    )
    with TemporaryDirectory(dir=output) as temp:
        root = Path(temp)
        for name in packet_index["sha256"]:
            copy_checked(packet, packet_index, name, root / name)
        copy_checked(
            review_root, review_index, "release-preflight.json", root / "release-preflight.json"
        )
        copy_checked(origin, index, "release-approval.json", root / "release-approval.json")
        (root / "packet-manifest.json").write_bytes(packet_manifest)
        (root / "preflight-manifest.json").write_bytes(review_manifest)
        (root / "approval-manifest.json").write_bytes(approval_manifest)
        released = {
            "state": "published",
            "profile": challenge["profile"],
            "release_id": release_id,
            "revision": challenge["revision"],
            "project": challenge["project"],
            "branch": challenge["branch"],
            "reviewer": receipt["reviewer"],
            "packet_manifest": challenge["packet_manifest"],
            "approval_manifest_sha256": approval_hash,
            "blocking_count": 0,
            "exception_count": len(receipt["exceptions"]),
            "scope": "Approved for shop review of the listed documentation and evidence",
        }
        if "evidence_set_sha256" in challenge:
            released["evidence_set_sha256"] = challenge["evidence_set_sha256"]
        save(root, "shop-release.json", released)
        make_archive(root, root / "shop-release.zip")
        return publish_files(
            root,
            {
                "status": "shop_release",
                "shop_release": released,
                "solids": packet_index["solids"],
                **{key: challenge[key] for key in ("project", "branch", "revision")},
            },
            run=release_id[:32],
        )
