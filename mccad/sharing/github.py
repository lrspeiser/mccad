"""GitHub identity, private project repository and conditional writes. No git checkout."""

import base64
import json
import re
import shutil
import subprocess
from pathlib import Path

import httpx

LOGIN = r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,37}[a-zA-Z0-9])?"
REPOSITORY = rf"{LOGIN}/outpace-[a-f0-9]{{16}}"
MAX_BYTES = 32 * 1024 * 1024
MARKER = "Outpace project sharing v1"
ENROLL = "Outpace device request v1\n"


class Offline(RuntimeError):
    pass


class Changed(ValueError):
    pass


def gh_path():
    for p in ("/opt/homebrew/bin/gh", "/usr/local/bin/gh", shutil.which("gh")):
        if p and Path(p).is_file():
            return p
    raise ValueError("Install GitHub CLI from cli.github.com and run gh auth login on this Mac.")


def credential():
    # The app never puts this credential in a URL, command argument, tool output or file.
    result = subprocess.run(
        [gh_path(), "auth", "token", "--hostname", "github.com"],
        capture_output=True,
        timeout=15,
        check=False,
    )
    if result.returncode or not result.stdout.strip():
        raise ValueError("Sign in on this Mac with gh auth login --hostname github.com")
    return result.stdout.decode().strip()


class GitHub:
    def __init__(self):
        self.http = httpx.Client(
            base_url="https://api.github.com",
            headers={
                "Authorization": "Bearer " + credential(),
                "Accept": "application/vnd.github+json",
                "User-Agent": "Outpace-Sync",
            },
            timeout=25,
            follow_redirects=False,
            trust_env=False,
        )

    def close(self):
        self.http.close()

    def api(self, path, method="GET", body=None, *, optional=False, raw=False):
        if not path.startswith("/") or path.startswith("//") or ".." in path:
            raise ValueError("Invalid GitHub endpoint")
        headers = {"Accept": "application/vnd.github.raw+json"} if raw else {}
        try:
            with self.http.stream(method, path, json=body, headers=headers) as response:
                status = response.status_code
                if status == 404 and optional:
                    return None
                if status in (409, 422):
                    raise Changed(
                        "GitHub rejected the change. Refresh the project and retry without overwriting other edits."
                    )
                if status >= 500:
                    raise Offline(
                        f"GitHub temporarily unavailable ({status}). Local changes are safe."
                    )
                if status >= 300:
                    raise ValueError(
                        f"GitHub access failed ({status}). Check the private project, invitation and signed-in account."
                    )
                buf = bytearray()
                for chunk in response.iter_bytes():
                    buf.extend(chunk)
                    if len(buf) > (MAX_BYTES if raw else 4 * 1024 * 1024):
                        raise ValueError("GitHub response exceeds the project limit")
                return bytes(buf) if raw else json.loads(buf) if buf else {}
        except httpx.HTTPError as error:
            raise Offline(
                "GitHub is unreachable. Local changes are safe. Retry Sync when connected."
            ) from error

    def identity(self):
        return self.api("/user")

    def create(self, name):
        info = self.api(
            "/user/repos",
            "POST",
            {
                "name": name,
                "private": True,
                "has_issues": True,
                "auto_init": True,
                "description": MARKER,
            },
        )
        self.repo = info["full_name"]
        self.check()
        self.api(
            self.base + "/issues",
            "POST",
            {
                "title": MARKER,
                "body": "Outpace device enrollment. Only public keys and account identifiers belong here. Verify the fingerprint before approval.",
            },
        )
        return self.repo

    @property
    def base(self):
        if not re.fullmatch(REPOSITORY, self.repo):
            raise ValueError("Choose a dedicated Outpace repository")
        return "/repos/" + self.repo

    def check(self):
        info = self.api(self.base)
        if (
            info.get("private") is not True
            or info.get("fork")
            or info.get("description") != MARKER
            or info["owner"]["type"] != "User"
            or info["full_name"].lower() != self.repo.lower()
        ):
            raise ValueError(
                "Sharing requires a dedicated private Outpace repository owned by an individual"
            )
        self.owner = info["owner"]["id"]
        self.number = info["id"]
        self.branch = info["default_branch"]
        if not re.fullmatch(r"[\w-]{1,60}", self.branch):
            raise ValueError("Unexpected project branch")
        return info

    def resolve(self, name):
        if not re.fullmatch(LOGIN, name):
            raise ValueError("Enter one GitHub username")
        user = self.api("/users/" + name)
        if user["type"] != "User" or user["login"].lower() != name.lower():
            raise ValueError("Check the GitHub username")
        return {"login": user["login"], "id": user["id"]}

    def members(self):
        users = self.api(self.base + "/collaborators?per_page=100")
        if len(users) >= 100:
            raise ValueError("Project exceeds the supported team size")
        return {u["id"]: u["login"] for u in users} | {self.owner: self.repo.split("/")[0]}

    def invite(self, name, uid):
        user = self.resolve(name)
        if user["id"] != uid or uid == self.owner:
            raise ValueError("Review the GitHub profile before inviting")
        invite = self.api(
            self.base + "/collaborators/" + user["login"], "PUT", {"permission": "push"}
        )
        if invite and invite["invitee"]["id"] != uid:
            self.api(self.base + f"/invitations/{int(invite['id'])}", "DELETE")
            raise ValueError("GitHub identity changed during the invitation")
        return {"state": "invited" if invite else "already_member", **user}

    def invitations(self):
        return [
            {
                "repo": row["repository"]["full_name"],
                "invitation": row["id"],
                "from": row["inviter"]["login"],
            }
            for row in self.api("/user/repository_invitations?per_page=100")
            if row["repository"].get("private")
            and re.fullmatch(REPOSITORY, row["repository"]["full_name"])
            and row["repository"].get("description") == MARKER
        ]

    def accept(self, invitation):
        if not any(
            row["invitation"] == invitation and row["repo"] == self.repo
            for row in self.invitations()
        ):
            raise ValueError("No matching Outpace invitation for this GitHub account")
        self.api(f"/user/repository_invitations/{int(invitation)}", "PATCH")

    def remove(self, name, uid):
        if self.resolve(name)["id"] != uid or uid == self.owner:
            raise ValueError("Review the GitHub identity before revoking")
        for row in self.api(self.base + "/invitations?per_page=100"):
            if row["invitee"]["id"] == uid:
                self.api(self.base + f"/invitations/{int(row['id'])}", "DELETE")
        if uid in self.members():
            self.api(self.base + "/collaborators/" + name, "DELETE")

    def enroll(self, device):
        self.api(
            self.base + "/issues/1/comments",
            "POST",
            {"body": ENROLL + json.dumps(device, separators=(",", ":"))},
        )

    def requests(self):
        rows = self.api(self.base + "/issues/1/comments?per_page=100")
        for row in rows:
            if row["created_at"] != row["updated_at"] or not row["body"].startswith(ENROLL):
                continue
            try:
                yield row["user"]["id"], json.loads(row["body"][len(ENROLL) :])
            except ValueError:
                continue

    def read(self, file):
        result = self.api(self.base + "/contents/" + file, optional=True)
        if result is None:
            return None, None
        if (
            result.get("type") != "file"
            or result.get("encoding") != "base64"
            or result["size"] > 256 * 1024
        ):
            raise ValueError("Invalid project index")
        return json.loads(base64.b64decode(result["content"])), result["sha"]

    def write(self, file, data, old=None):
        body = {
            "message": "Update Outpace " + file.split("/")[0],
            "branch": self.branch,
            "content": base64.b64encode(data).decode(),
        }
        if old:
            body["sha"] = old
        result = self.api(self.base + "/contents/" + file, "PUT", body)
        return result["content"]["sha"]

    def download(self, digest):
        if not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError("Invalid snapshot address")
        return self.api(self.base + "/contents/objects/" + digest, raw=True)
