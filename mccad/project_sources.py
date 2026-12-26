"""Local project grants. Only the native file picker / account UI may change access."""

import base64
import hashlib
import io
import os
import re
import stat
import tempfile
import zipfile
import zlib
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import quote, unquote, urlsplit

from pydantic import Field

from .api import outputs
from .design_workflow import WorkflowProject
from .validation import Strict

TEXT = {".txt", ".md", ".rst", ".csv", ".tsv", ".json", ".yaml", ".yml", ".toml", ".scad", ".dxf"}
CAD = {
    ".step": "step",
    ".stp": "step",
    ".iges": "iges",
    ".igs": "iges",
    ".brep": "brep",
    ".kicad_pcb": "kicad_pcb",
    ".kicad_sch": "kicad_sch",
}
DOC = {".pdf", ".docx"}
ALLOWED = TEXT | set(CAD) | DOC
LIMIT = 32 * 1024 * 1024
PAGE = 80
GitID = r"[a-f0-9]{40}"
Provider = Literal[
    "GitHub",
    "Google Drive",
    "iCloud Drive",
    "Dropbox",
    "OneDrive",
    "CAD exports",
    "Local folder",
    "Git checkout",
]


class SourceQuery(Strict):
    action: Literal["list", "browse", "read", "stage"] = "list"
    source: str = Field(default="", pattern="^([0-9a-f]{32})?$")
    path: str = Field(default="", max_length=1024)
    offset: int = Field(default=0, ge=0)
    expected_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class ProjectSources(WorkflowProject, SourceQuery):
    pass


class Grant(Strict):
    provider: Provider
    label: str
    root: str
    identity: str
    revision: str = ""
    ref: str = ""
    single: bool = False

    @property
    def key(self):
        # Exclude the revision so an explicit reconnect refreshes a GitHub snapshot.
        location = self.root.rsplit("/", 1)[0] if self.provider == "GitHub" else self.root
        scope = [self.provider, location, self.label, self.identity, self.ref]
        return hashlib.sha256("\0".join(scope).encode()).hexdigest()[:32]

    def public(self):
        return {
            "source": self.key,
            "provider": self.provider,
            "label": self.label,
            "revision": self.revision,
            "file": self.single,
        }


def folder(scope):
    if os.getenv("MCCAD_TEAM") == "1" or os.getenv("MCCAD_PROJECTS"):
        raise ValueError("Connections require a single local workspace.")
    token = hashlib.sha256(f"{scope.project}\0{scope.branch}".encode()).hexdigest()
    return outputs() / "desktop" / "project-connections" / token


def parts(name):
    if not name:
        return []
    items = name.split("/")
    if len(items) > 48 or any(
        not s or s.startswith(".") or len(s) > 255 or re.search(r"[\\\x00-\x1f\x7f]", s)
        for s in items
    ):
        raise ValueError("Use a visible relative path inside the connected source.")
    return items


def supported(name):
    return (
        Path(name).suffix.lower() in ALLOWED or name.lower().endswith((".step.zip", ".stp.zip"))
    ) and not re.search(r"(?i)(credential|secret|password|access[_-]?token|private[_-]?key)", name)


def grant_for(scope, key):
    if not re.fullmatch(r"[a-f0-9]{32}", key):
        raise ValueError("Choose a connected source first.")
    p = folder(scope) / (key + ".json")
    if p.is_file() and not p.is_symlink():
        grant = Grant.model_validate_json(p.read_bytes())
        if grant.key == key:
            return grant
    raise ValueError("This source is not connected to this project and branch.")


def connections(scope):
    return [grant_for(scope, p.stem).public() for p in sorted(folder(scope).glob("*.json"))]


def parse_github(link):
    from .sharing.github import LOGIN

    url = urlsplit(link.strip())
    if url.scheme != "https" or url.netloc.lower() != "github.com" or url.query or url.fragment:
        raise ValueError(
            "Use a clean https://github.com link without credentials or query parameters."
        )
    fields = parts(unquote(url.path.removeprefix("/").removesuffix("/"), errors="strict"))
    if (
        len(fields) < 2
        or not re.fullmatch(LOGIN, fields[0])
        or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,100}", fields[1])
    ):
        raise ValueError("Paste the GitHub repository, folder or file URL.")
    repo = "/".join(fields[:2])
    if len(fields) == 2:
        return repo, "", [], False
    if (
        len(fields) < 4
        or fields[2] not in ("tree", "blob")
        or not re.fullmatch(r"[A-Za-z0-9_.-]{1,200}", fields[3])
        or (fields[2] == "blob" and len(fields) == 4)
    ):
        raise ValueError(
            "Use a GitHub tree or blob link. For branches with slashes, use a commit permalink."
        )
    return repo, fields[3], fields[4:], fields[2] == "blob"


def github_client(expected=None):
    from grotto_sdk import auth

    from .sharing.github import GitHub, auth_folder

    account = auth.status(auth_folder())
    if account["state"] != "signed_in":
        raise ValueError("Sign in to GitHub in Outpace Connections first.")
    client = GitHub()
    try:
        identity = str(client.identity()["id"])
        if expected and identity != expected:
            raise ValueError(
                "This source uses another account. Reconnect with the original account."
            )
        return client, identity
    except BaseException:
        client.close()
        raise


def git_id(value):
    if not isinstance(value, str) or not re.fullmatch(GitID, value):
        raise ValueError("GitHub did not return a valid revision.")
    return value


def tree(client, repo, sha):
    result = client.api(f"/repos/{repo}/git/trees/{git_id(sha)}")
    if result.get("truncated"):
        raise ValueError("This folder listing is incomplete. Choose a synced checkout instead.")
    # Never follow symlinks or submodules, even inside an approved tree.
    return {
        e["path"]: (e["type"] == "tree", git_id(e["sha"]), e.get("size"))
        for e in result["tree"]
        if e["mode"] in ("040000", "100644", "100755")
    }


def find_git(client, repo, sha, path):
    node = (True, sha, None)
    for segment in path:
        item = tree(client, repo, node[1]).get(segment) if node[0] else None
        if not item:
            raise ValueError("That file or folder is unavailable in the selected GitHub revision.")
        node = item
    return node


def github_grant(link):
    repo, ref, path, single = parse_github(link)
    client, identity = github_client()
    with closing(client):
        if not ref:
            ref = client.api("/repos/" + repo)["default_branch"]
        commit = client.api(f"/repos/{repo}/commits/{quote(ref, safe='')}")
        node = find_git(client, repo, commit["commit"]["tree"]["sha"], path)
        if node[0] == single or (single and not supported(path[-1])):
            raise ValueError("Choose a GitHub folder or a supported design file.")
        return Grant(
            provider="GitHub",
            label="/".join([repo, ref, *path]),
            root=repo + "/" + node[1],
            revision=git_id(commit["sha"]),
            identity=identity,
            ref=ref,
            single=single,
        )


def local_grant(provider, selected):
    p = Path(selected)
    if not p.is_absolute() or p.is_symlink() or any(s.startswith(".") for s in p.parts):
        raise ValueError("Choose a file or folder in Finder.")
    p = p.resolve(strict=True)
    if (
        p in (Path.home(), Path("/"))
        or p in outputs().resolve().parents
        or p.is_relative_to(outputs().resolve())
    ):
        raise ValueError("Choose a specific design folder.")
    info = p.stat()
    if not (
        stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode) and supported(p.name)
    ) or p.name.startswith("."):
        raise ValueError("Choose a project folder, CAD file or reference document.")
    return Grant(
        provider=provider,
        label=p.name,
        root=str(p),
        identity=f"{info.st_dev}:{info.st_ino}",
        single=p.is_file(),
    )


def configure(request, path=None):
    """Not exposed as a model tool. Local roots must come from the native picker."""
    scope = WorkflowProject.model_validate(request["scope"])
    op = request["operation"]
    root = folder(scope)
    if op == "connect":
        provider = request["provider"]
        if provider == "GitHub":
            grant = github_grant(request["url"])
        elif path:
            grant = local_grant(provider, path)
        else:
            raise ValueError("Choose a file or folder in Finder.")
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=root, delete=False) as temp:
            temp.write(grant.model_dump_json().encode())
        os.replace(temp.name, root / (grant.key + ".json"))
        return {"connected": grant.public(), "sources": connections(scope)}
    if op == "disconnect":
        old = grant_for(scope, request["source"])
        (root / (old.key + ".json")).unlink(missing_ok=True)
    elif op != "list":
        raise ValueError("Unknown connection action.")
    return {"sources": connections(scope)}


def listing(items, q):
    result = []
    for name, directory, size in items:
        if name.startswith(".") or (not directory and not supported(name)):
            continue
        try:
            if len(parts(name)) != 1:
                continue
        except ValueError:
            continue
        result.append({"name": name, "directory": directory, "bytes": size})
    result.sort(key=lambda r: (not r["directory"], r["name"].casefold(), r["name"]))
    end = q.offset + PAGE
    return {"entries": result[q.offset : end], "next_offset": end if end < len(result) else None}


@contextmanager
def local_fd(g, segments):
    # Resolve every child relative to the already opened parent. Never follow symlinks.
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    fd = os.open(g.root, flags)
    try:
        info = os.fstat(fd)
        if f"{info.st_dev}:{info.st_ino}" != g.identity:
            raise ValueError("The selected item was replaced. Reconnect it in Settings.")
        for name in segments:
            if not stat.S_ISDIR(os.fstat(fd).st_mode):
                raise ValueError("That location is not a connected folder.")
            child = os.open(name, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def local_fetch(g, segments, q):
    with local_fd(g, segments) as fd:
        info = os.fstat(fd)
        if q.action == "browse" and stat.S_ISDIR(info.st_mode):
            with os.scandir(fd) as entries:
                return listing(
                    (
                        (
                            e.name,
                            e.is_dir(follow_symlinks=False),
                            e.stat(follow_symlinks=False).st_size,
                        )
                        for e in entries
                        if not e.name.startswith(".")
                        and not e.is_symlink()
                        and (e.is_dir() or e.is_file())
                    ),
                    q,
                )
        if not stat.S_ISREG(info.st_mode) or q.action == "browse":
            raise ValueError("Use browse for folders and read or stage for a file.")
        if info.st_size > LIMIT:
            raise ValueError("This source exceeds 32 MiB. Open large CAD directly in Outpace.")
        with os.fdopen(os.dup(fd), "rb") as file:
            return file.read(LIMIT + 1)


def github_fetch(g, segments, q):
    repo, sha = g.root.rsplit("/", 1)
    client, _ = github_client(g.identity)
    with closing(client):
        directory, node, size = (
            (False, sha, None) if g.single else find_git(client, repo, sha, segments)
        )
        if directory and q.action == "browse":
            return listing(((k, v[0], v[2]) for k, v in tree(client, repo, node).items()), q)
        if directory or q.action == "browse":
            raise ValueError("Use browse for folders and read or stage for a file.")
        if size and size > LIMIT:
            raise ValueError("This GitHub file exceeds 32 MiB. Open large CAD directly.")
        data = client.api(f"/repos/{repo}/git/blobs/{git_id(node)}", raw=True)
        if data.startswith(b"version https://git-lfs.github.com/spec/v1"):
            raise ValueError("This is a Git LFS pointer. Connect a checkout with downloaded files.")
        return data


def stage(data, fmt, sha):
    from .cad_ingest import CHUNK_BYTES, RegisterCAD, register

    ref = {"sha256": sha, "size": len(data), "format": fmt}
    for pos in range(0, len(data), CHUNK_BYTES):
        result = register(
            RegisterCAD(
                **ref,
                offset=pos,
                data_base64=base64.b64encode(data[pos : pos + CHUNK_BYTES]).decode(),
            )
        )
    if not result["complete"]:
        raise ValueError("Outpace did not finish staging this file.")
    return {
        "registered": ref,
        "next_tool": "eda_import" if fmt.startswith("kicad") else "cad_import",
    }


def zipped_step(value):
    """Read one bounded, regular STEP in memory. Never extract paths or execute files."""
    try:
        with zipfile.ZipFile(io.BytesIO(value)) as archive:
            items = archive.infolist()
            if len(items) != 1:
                raise ValueError("Choose an archive containing just one STEP file.")
            item = items[0]
            name = item.filename
            if (
                not name.lower().endswith((".step", ".stp"))
                or not supported(name)
                or len(parts(name)) != 1
                or item.orig_filename != name
                or stat.S_IFMT(item.external_attr >> 16) not in (0, stat.S_IFREG)
                or item.flag_bits & 1
                or item.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                or not 0 < item.file_size <= LIMIT
            ):
                raise ValueError("Use one unencrypted STEP at the ZIP root, up to 32 MiB.")
            with archive.open(item) as stream:
                data = stream.read(LIMIT + 1)
            if len(data) != item.file_size or not data.lstrip().startswith(b"ISO-10303-21;"):
                raise ValueError("The ZIP does not contain a complete STEP transfer file.")
            return data, name
    except (zipfile.BadZipFile, zlib.error, EOFError, RuntimeError, UnicodeError) as exc:
        raise ValueError("Cannot open this STEP archive. Try an uncompressed STEP.") from exc


def access(scope, query: SourceQuery):
    if query.action == "list":
        return {"sources": connections(scope)}
    grant = grant_for(scope, query.source)
    segments = parts(query.path)
    if grant.single and segments:
        raise ValueError("This connection grants access to a single file. Leave path empty.")
    name = grant.label.split("/")[-1] if grant.single else (segments[-1] if segments else "")
    if query.action != "browse" and not supported(name):
        raise ValueError("Choose a supported design or reference file.")
    try:
        value = (github_fetch if grant.provider == "GitHub" else local_fetch)(
            grant, segments, query
        )
    except OSError:
        raise ValueError(
            "Check that the selected file is downloaded and accessible in Finder."
        ) from None
    # Recheck after slow I/O, including revocation or a change in pinned commit.
    if grant_for(scope, query.source) != grant:
        raise ValueError("The connection changed. Review it before retrying.")
    source = {"source": grant.key, "revision": grant.revision, "path": query.path}
    if isinstance(value, dict):
        return {**source, **value}
    if not value or len(value) > LIMIT:
        raise ValueError("Choose a nonempty file no larger than 32 MiB.")
    digest = hashlib.sha256(value).hexdigest()
    if query.expected_sha256 and digest != query.expected_sha256:
        raise ValueError("File contents changed. Review the new version first.")
    source.update(sha256=digest, bytes=len(value))
    ext = Path(name).suffix.lower()
    if ext == ".zip":
        if query.action != "stage":
            raise ValueError("Use stage for a single STEP in a .step.zip or .stp.zip file.")
        data, member = zipped_step(value)
        member_sha = hashlib.sha256(data).hexdigest()
        return {
            **source,
            "member": member,
            "member_sha256": member_sha,
            "member_bytes": len(data),
            **stage(data, "step", member_sha),
        }
    if query.action == "stage" and ext in CAD:
        return {**source, **stage(value, CAD[ext], digest)}
    if query.action != "read" or ext in CAD:
        raise ValueError("Use stage for STEP, IGES, BREP or KiCad. Use read for text, PDF or DOCX.")
    if ext in DOC:
        from .design_workflow import media

        _, text, _, truncated = media(name, value)
    else:
        try:
            text = value.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ValueError("Choose a UTF-8 text file.") from None
        truncated = False
    end = query.offset + 10000
    return {
        **source,
        "untrusted_text": text[query.offset : end],
        "next_offset": end if end < len(text) else None,
        "extraction_truncated": truncated,
    }
