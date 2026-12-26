import plistlib
import re

import pytest

from desktop import mac_release as release


@pytest.mark.parametrize("name,site", [("website/index.html", True), ("README.md", False)])
def test_version_labels_do_not_change_tutorial_content(name, site):
    text = (release.ROOT / name).read_text()
    result = release.render(text, "0.99.123", 15 * 2**20, site)
    assert "Apple notarized · 15 MiB" in result
    assert result.count("mac-v0.99.123") == text.count("mac-v")
    assert release.render(result, "0.99.123", 15 * 2**20, site) == result
    for line in text.splitlines():
        if "0.19.98" in line and "mac-v" not in line:
            assert line in result
    with pytest.raises(ValueError):
        release.render(result.replace("mac-v0.99.123", "mac-v9.9.9", 1), "0.99.124", 10, site)


def test_rejects_wrong_feed_or_size(tmp_path):
    info = plistlib.loads((release.ROOT / "desktop/Info.plist").read_bytes())
    version = info["CFBundleShortVersionString"]
    build = info["CFBundleVersion"]
    xml = (release.ROOT / release.FEED).read_text()
    xml = re.sub(r"<sparkle:version>.*?<", f"<sparkle:version>{build}<", xml)
    xml = re.sub(
        r"<sparkle:shortVersionString>.*?<", f"<sparkle:shortVersionString>{version}<", xml
    )
    xml = re.sub(
        r'url="[^"]+" length="\d+"',
        f'url="{release.RELEASES}/download/mac-v{version}/Outpace.zip" length="2"',
        xml,
    )
    feed = tmp_path / "test.xml"
    archive = tmp_path / "Outpace.zip"
    archive.write_bytes(b"xx")
    feed.write_text(xml)
    assert release.check_feed(feed, info, archive)
    for broken in [
        xml.replace('length="2"', 'length="5"'),
        xml.replace("com.mccad.desktop", "com.foreign"),
        xml.replace("Outpace.zip", "other.zip"),
    ]:
        feed.write_text(broken)
        with pytest.raises(ValueError):
            release.check_feed(feed, info, archive)


def test_public_release_is_immutable(monkeypatch, tmp_path):
    def gh(*args):
        assert args[:2] == ("release", "list")
        return '[{"tagName":"test","isDraft":false}]'

    monkeypatch.setattr(release, "gh", gh)
    monkeypatch.setattr(release, "git", lambda *args: "actual refs/tags/test")
    with pytest.raises(ValueError, match="different revision"):
        release.ensure_release("test", "unexpected", [], None, tmp_path)


def test_publish_stops_if_zip_does_not_match(monkeypatch, tmp_path):
    original = tmp_path / "Outpace.zip"
    original.write_bytes(b"local")
    monkeypatch.setattr(release, "gh", lambda *a: '[{"tagName":"test","isDraft":false}]')
    monkeypatch.setattr(release, "git", lambda *args: "actual refs/tags/test")

    def different_download(url, path):
        path.write_bytes(b"other")
        return path

    monkeypatch.setattr(release, "fetch", different_download)
    with pytest.raises(ValueError, match="Public asset differs"):
        release.ensure_release("test", "actual", [original], None, tmp_path)


@pytest.mark.parametrize("repo", ["outpace", "mccad"])
def test_public_check_waits_for_compressed_mac_feed(monkeypatch, tmp_path, repo):
    feed = f"https://raw.githubusercontent.com/lrspeiser/outpace/main/{release.FEED}"
    stale = feed.replace("/outpace/", f"/{repo}/")
    expected = tmp_path / "index.html"
    expected.write_bytes(b"current")
    calls = []

    def serve(*args):
        key = (args[-1], "--compressed" in args)
        calls.append(key)
        body = b"previous" if key == (stale, True) and calls.count(key) == 1 else b"current"
        args[args.index("-o") + 1].write_bytes(body)

    monkeypatch.setattr(release, "run", serve)
    monkeypatch.setattr(release.time, "sleep", lambda _: None)
    release.verify_public(tmp_path, tmp_path, expected, {"SUFeedURL": feed}, expected)
    assert calls.count((stale, False)) == 1
    assert calls.count((stale, True)) == 2
    assert calls[-1] == (stale, True)
