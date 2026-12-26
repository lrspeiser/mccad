"""Publish one notarized Mac build on GitHub, Sparkle and outpace.is from the signing Mac."""

import argparse
import hashlib
import json
import os
import plistlib
import re
import shutil
import subprocess as sp
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
REPO = "lrspeiser/outpace"
RELEASES = f"https://github.com/{REPO}/releases"
SITE = "https://outpace.is"
TEAM = "lrspeisers-projects"
PROJECT = "outpace-cad"
FEED = "desktop/updates/appcast.xml"
FILES = ("README.md", "website/index.html", FEED)
NS = "{http://www.andymatuschak.org/xml-namespaces/sparkle}"
DEFAULT_LINK = Path.home() / "Library/Application Support/Outpace Publisher/project.json"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def run(*args, cwd=ROOT, **kwargs):
    return sp.check_output(
        args, cwd=cwd, text=True, timeout=kwargs.pop("timeout", 600), **kwargs
    ).strip()


def git(*args):
    return run("git", *args)


def gh(*args):
    return run("gh", *args, "--repo", REPO)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def fetch(url, dest, *, compressed=False):
    run(
        "curl",
        "-fsSL",
        *(["--compressed"] if compressed else []),
        "--proto",
        "=https",
        "--proto-redir",
        "=https",
        "--retry",
        "2",
        "--max-time",
        "180",
        "-o",
        dest,
        url,
    )
    return dest


def render(text, version, size, site):
    """Touch only current download links and labels. Recordings keep their actual versions."""
    old = re.findall(re.escape(RELEASES) + r"/download/mac-v(\d+\.\d+\.\d+)/Outpace\.zip", text)
    require(old and len(set(old)) == 1, "Missing or mixed download versions")
    previous = old[0]
    label = "Preview " + previous if site else f"**{previous}**"
    require(text.count(label) == 1, f"Expected one current version label {label}")
    text = text.replace(label, label.replace(previous, version))
    text = text.replace("mac-v" + previous + "/", "mac-v" + version + "/")
    text = text.replace(
        "mac-v" + previous + ('"' if site else ")"), "mac-v" + version + ('"' if site else ")")
    )
    text, n = re.subn(
        r"Apple notarized · \d+ MiB", f"Apple notarized · {round(size / 2**20)} MiB", text
    )
    tags = re.findall(re.escape(RELEASES) + r"/(?:tag|download)/mac-v([\d.]+)", text)
    require(
        n == 1
        and set(tags) == {version}
        and f"/tag/mac-v{version}" in text
        and f"/download/mac-v{version}/Outpace.zip.sha256" in text,
        "Release links drifted",
    )
    return text


def check_feed(path, info, archive):
    root = ET.parse(path).getroot()
    items = root.findall("./channel/item")
    require(
        len(items) == 1
        and root.findtext("./channel/" + NS + "bundleIdentifier") == info["CFBundleIdentifier"],
        "Unexpected appcast identity",
    )
    item = items[0]
    version = info["CFBundleShortVersionString"]
    enc = item.find("enclosure")
    require(
        item.findtext(NS + "version") == info["CFBundleVersion"]
        and item.findtext(NS + "shortVersionString") == version
        and item.findtext(NS + "minimumSystemVersion") == info["LSMinimumSystemVersion"]
        and enc is not None
        and enc.get(NS + "edSignature")
        and enc.get("url") == f"{RELEASES}/download/mac-v{version}/Outpace.zip"
        and enc.get("length") == str(archive.stat().st_size),
        "Update metadata doesn't match archive",
    )
    return enc.get(NS + "edSignature")


def preflight(archive, tmp):
    info = plistlib.loads((ROOT / "desktop/Info.plist").read_bytes())
    require(
        re.fullmatch(r"\d+\.\d+\.\d+", info["CFBundleShortVersionString"])
        and info["SUFeedURL"] == f"https://raw.githubusercontent.com/{REPO}/main/{FEED}",
        "Unexpected version or production URL",
    )
    checksum = archive.with_suffix(".zip.sha256")
    require(
        checksum.read_text().split() == [digest(archive), "Outpace.zip"], "ZIP checksum mismatch"
    )
    with ZipFile(archive) as z:
        for name in z.namelist():
            require(
                name.startswith(("Outpace.app/", "__MACOSX/")) and ".." not in Path(name).parts,
                "Unexpected file outside app",
            )
        require(
            plistlib.loads(z.read("Outpace.app/Contents/Info.plist")) == info,
            "Bundle doesn't match the checked-out version",
        )
    run("ditto", "-xk", archive, tmp / "unpacked")
    app = tmp / "unpacked/Outpace.app"
    run("codesign", "--verify", "--deep", "--strict", app)
    signature = run("codesign", "-dv", "--verbose=4", app, stderr=sp.STDOUT)
    require(
        "TeamIdentifier=F25JD2C29Z" in signature
        and "Authority=Developer ID Application:" in signature,
        "Unexpected signing identity",
    )
    run("xcrun", "stapler", "validate", app)
    run("spctl", "--assess", "--type", "execute", app)
    for file in git(
        "ls-files",
        "mccad/*.py",
        "grotto_sdk/*.py",
        "contracts/*",
        "mccad/studio/*.html",
        "mccad/studio/*.js",
        "mccad/studio/*.css",
    ).splitlines():
        require(
            (app / "Contents/Resources/Engine" / file).read_bytes() == (ROOT / file).read_bytes(),
            f"Engine source mismatch in {file}",
        )
    cast = tmp / "appcast.xml"
    shutil.copyfile(ROOT / FEED, cast)
    old = ET.parse(cast).findtext("./channel/item/" + NS + "version")
    if int(old) == int(info["CFBundleVersion"]):
        tool = Path(run("bash", "desktop/sparkle-release.sh")) / "bin/sign_update"
        sig = check_feed(cast, info, archive)
        for params in [(cast,), (archive, sig)]:
            run(tool, "--account", info["CFBundleIdentifier"], "--verify", *params)
    else:
        require(int(old) < int(info["CFBundleVersion"]), "Refusing downgrade")
        run(sys.executable, "desktop/mac-appcast.py", archive, "--output", cast)
        check_feed(cast, info, archive)
    return info, cast, checksum


def vercel_cli():
    local = DEFAULT_LINK.parent / "tools/node_modules/.bin/vercel"
    return local if local.is_file() else "vercel"


def site_cli(folder, *args):
    return run(vercel_cli(), *args, "--scope", TEAM, cwd=folder)


def inspect(folder, url):
    result = json.loads(site_cli(folder, "inspect", url, "--json"))
    require(
        result["name"] == PROJECT
        and result["target"] == "production"
        and result["readyState"] == "READY"
        and result["contextName"] == TEAM,
        "Unexpected Vercel team, project, status or target",
    )
    return "https://" + result["url"].removeprefix("https://")


def prepare(tmp, info, archive, link):
    version = info["CFBundleShortVersionString"]
    size = archive.stat().st_size
    site = tmp / "site"
    # Never upload the checkout, build directory, ignored files, or caller's .vercel directory.
    for name in git("ls-files", "website").splitlines():
        p = Path(name).relative_to("website")
        require(
            not any(part.startswith(".") for part in p.parts) and not (ROOT / name).is_symlink(),
            "Unexpected website file",
        )
        (site / p).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, site / p)
    (site / ".vercel").mkdir()
    ids = json.loads(link.read_bytes())
    (site / ".vercel/project.json").write_text(
        json.dumps({k: ids[k] for k in ["orgId", "projectId"]})
    )
    readme = tmp / "README.md"
    readme.write_text(render((ROOT / "README.md").read_text(), version, size, False))
    home = site / "index.html"
    home.write_text(render(home.read_text(), version, size, True))
    return site, readme


def deployment_plan(site, tmp):
    current = inspect(site, SITE)
    live = fetch(SITE, tmp / "live.html").read_bytes()
    if live == (site / "index.html").read_bytes():
        return current, None
    require(
        live == (ROOT / "website/index.html").read_bytes(),
        "Live site drift. Review before publishing",
    )
    print("Staging website without changing domains", flush=True)
    result = json.loads(site_cli(site, "deploy", "--prod", "--skip-domain", "--yes", "--json"))
    require(result["status"] == "ok", "Staging did not complete")
    staged = result["deployment"]["url"]
    require(
        re.fullmatch(r"https://[a-z0-9-]+\.vercel\.app", staged)
        and inspect(site, staged) == staged,
        "Wrong staging URL",
    )
    for name in ["index.html", "site.js", "style.css"]:
        dest = tmp / ("staged-" + name)
        route = "/" if name == "index.html" else "/" + name
        run(
            vercel_cli(),
            "curl",
            route,
            "--deployment",
            staged,
            "--scope",
            TEAM,
            "--",
            "-fsS",
            "-o",
            dest,
            cwd=site,
        )
        require(dest.read_bytes() == (site / name).read_bytes(), "Unexpected staged " + name)
    print("Checked protected production stage", staged, flush=True)
    return current, staged


def ensure_release(tag, source, assets, notes, tmp):
    def lookup():
        return json.loads(gh("release", "list", "--limit", "100", "--json", "tagName,isDraft"))

    existing = next((r for r in lookup() if r["tagName"] == tag), None)
    names = [p.name for p in assets]
    remote = git("ls-remote", "origin", "refs/tags/" + tag)
    require(not remote or remote.split()[0] == source, "Tag points at a different revision")
    if existing is None:
        require(notes and notes.is_file() and notes.read_text().strip(), "Release notes required")
        gh(
            "release",
            "create",
            tag,
            "--draft",
            "--target",
            source,
            "--title",
            "Outpace for Mac " + tag.removeprefix("mac-v"),
            "--notes-file",
            notes,
        )
    if existing is None or existing["isDraft"]:
        draft = json.loads(gh("release", "view", tag, "--json", "targetCommitish,assets,isDraft"))
        require(draft["isDraft"] and draft["targetCommitish"] == source, "Different draft target")
        uploaded = {a["name"]: a for a in draft["assets"]}
        require(set(uploaded) <= set(names), "Unexpected draft assets")
        for file in assets:
            if file.name not in uploaded:
                gh("release", "upload", tag, file)
        gh("release", "download", tag, "--dir", tmp / "draft")
        for file in assets:
            require(
                digest(tmp / "draft" / file.name) == digest(file),
                "Draft content differs. No overwrite",
            )
        gh("release", "edit", tag, "--draft=false", "--latest")
    require(git("ls-remote", "origin", "refs/tags/" + tag).split()[0] == source, "Wrong GitHub tag")
    for file in assets:
        check = fetch(f"{RELEASES}/download/{tag}/{file.name}", tmp / ("live-" + file.name))
        require(digest(check) == digest(file), "Public asset differs. Not publishing the feed")
    print("Public GitHub tag, ZIP and checksum verified", flush=True)


def sync(pairs, revision, title):
    require(
        git("ls-remote", "origin", "refs/heads/main").split()[0] == revision
        and git("rev-parse", "HEAD") == revision
        and not git("status", "--porcelain"),
        "Checkout or main changed. Review and rerun",
    )
    paths = []
    for name, src in pairs:
        if (ROOT / name).read_bytes() != src.read_bytes():
            (ROOT / name).write_bytes(src.read_bytes())
            paths.append(name)
    if paths:
        git("diff", "--check", "--", *paths)
        git("commit", "--only", "-m", title, "--", *paths)
        git("push", "origin", "HEAD:main")
    require(
        git("ls-remote", "origin", "refs/heads/main").split()[0] == git("rev-parse", "HEAD"),
        "Remote main differs from release commit",
    )


def verify_public(tmp, site, cast, info, readme, timeout=660):
    raw = info["SUFeedURL"]
    targets = {
        raw: cast,
        raw.replace("/lrspeiser/outpace/", "/lrspeiser/mccad/"): cast,
        raw.replace(FEED, "README.md"): readme,
        SITE: site / "index.html",
        "https://www.outpace.is": site / "index.html",
    }
    # GitHub can serve different revisions by Accept-Encoding. Sparkle's
    # URLSession negotiates compression, while a plain curl does not.
    pending = {
        f"{url} ({mode})": (url, mode == "compressed", path)
        for url, path in targets.items()
        for mode in ("plain", "compressed")
    }
    end = time.monotonic() + timeout
    while pending:
        for label, (url, compressed, path) in list(pending.items()):
            try:
                actual = fetch(url, tmp / "check", compressed=compressed)
                if actual.read_bytes() == path.read_bytes():
                    print("Verified", label, flush=True)
                    del pending[label]
            except sp.CalledProcessError:
                pass
        if pending:
            require(time.monotonic() < end, "Public checks still pending for " + ", ".join(pending))
            print("Waiting for public caches", *pending, flush=True)
            time.sleep(15)


def publish(args, tmp):
    require(not git("status", "--porcelain"), "Use a clean release checkout")
    require(
        git("remote", "get-url", "--push", "origin")
        in [
            f"https://github.com/{REPO}.git",
            f"https://github.com/{REPO}",
            f"git@github.com:{REPO}.git",
        ],
        "Unexpected origin",
    )
    revision = git("rev-parse", "HEAD")
    source = git("rev-parse", "--verify", args.source + "^{commit}")
    git("merge-base", "--is-ancestor", source, revision)
    git(
        "diff",
        "--quiet",
        source,
        revision,
        "--",
        "desktop/Info.plist",
        "desktop/Sources",
        "desktop/Resources",
        "mccad",
        "contracts",
        "grotto_sdk",
        "crates",
        "Cargo.lock",
        "uv.lock",
    )
    require(
        revision == git("ls-remote", "origin", "refs/heads/main").split()[0],
        "Start at current origin/main",
    )
    if args.app:
        run(
            "bash",
            "desktop/notarize-mac.sh",
            args.app.resolve(),
            args.directory.resolve(),
            timeout=2400,
        )
    archive = args.directory.resolve() / "Outpace.zip"
    info, cast, checksum = preflight(archive, tmp)
    version = info["CFBundleShortVersionString"]
    tag = "mac-v" + version
    title = f"Publish Outpace {version} build {info['CFBundleVersion']} on the Mac update feed and website"
    site, readme = prepare(tmp, info, archive, args.link)
    print(title, source, digest(archive), flush=True)
    if args.verify_only:
        verify_public(tmp, site, cast, info, readme, timeout=0)
        for asset in (archive, checksum):
            require(
                digest(fetch(f"{RELEASES}/download/{tag}/{asset.name}", tmp / asset.name))
                == digest(asset),
                "Public asset differs",
            )
        return
    if not args.publish:
        print("Local checks passed. No publication requested.")
        return
    require(
        run("gh", "repo", "view", REPO, "--json", "nameWithOwner", "--jq", ".nameWithOwner")
        == REPO,
        "Wrong GitHub destination",
    )
    current, staged = deployment_plan(site, tmp)
    ensure_release(tag, source, [archive, checksum], args.notes, tmp)
    if staged:
        require(inspect(site, SITE) == current, "Production moved. Review before promoting")
        site_cli(site, "promote", staged, "--yes")
        require(inspect(site, SITE) == staged, "Vercel promotion incomplete")
    sync(zip(FILES, [readme, site / "index.html", cast]), revision, title)
    verify_public(tmp, site, cast, info, readme)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "directory", type=Path, help="Private folder for the notarized ZIP and checksum"
    )
    parser.add_argument("--app", type=Path, help="Notarize this signed .app first")
    parser.add_argument("--link", type=Path, default=DEFAULT_LINK, help="Vercel project.json")
    parser.add_argument("--source", default="HEAD", help="Exact build commit for the release tag")
    parser.add_argument("--notes", type=Path, help="Public release notes")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--publish", action="store_true")
    modes.add_argument("--verify-only", action="store_true")
    os.environ["PATH"] += os.pathsep + "/opt/homebrew/bin"
    with tempfile.TemporaryDirectory(prefix="outpace-publish-") as folder:
        publish(parser.parse_args(), Path(folder))
