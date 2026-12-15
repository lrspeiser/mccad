"""Sign an Outpace CAD update ZIP and produce its signed Sparkle appcast."""

import argparse
import plistlib
import subprocess
import tempfile
import xml.etree.ElementTree as xml
from datetime import UTC, datetime
from email.utils import format_datetime
from pathlib import Path
from zipfile import ZipFile

BUNDLE = "com.mccad.desktop"
FEED_NS = "http://www.andymatuschak.org/xml-namespaces/sparkle"
RELEASE_URL = "https://github.com/lrspeiser/mccad/releases"
DESKTOP = Path(__file__).resolve().parent


def sparkle(name):
    return f"{{{FEED_NS}}}{name}"


def sign_release(archive, output):
    tools = (
        Path(
            subprocess.check_output(
                ["/bin/bash", DESKTOP / "sparkle-release.sh"], text=True
            ).strip()
        )
        / "bin"
    )
    account = ["--account", BUNDLE]
    expected_key = subprocess.check_output(
        [tools / "generate_keys", *account, "-p"], text=True
    ).strip()
    with ZipFile(archive) as release:
        names = release.namelist()
        candidates = [
            f"{bundle}/Contents/Info.plist"
            for bundle in ("Outpace CAD.app", "McCAD.app")
            if f"{bundle}/Contents/Info.plist" in names
        ]
        if len(candidates) != 1:
            raise ValueError("The ZIP must contain one Outpace CAD app bundle.")
        metadata = plistlib.loads(release.read(candidates[0]))
    source_metadata = plistlib.loads((DESKTOP / "Info.plist").read_bytes())
    if (
        metadata["CFBundleIdentifier"] != BUNDLE
        or metadata.get("SUPublicEDKey") != expected_key
        or metadata.get("SUFeedURL") != source_metadata["SUFeedURL"]
        or not metadata.get("SURequireSignedFeed")
        or not metadata.get("SURequireFeedBundleIdentifier")
        or not metadata.get("SUVerifyUpdateBeforeExtraction")
    ):
        raise ValueError(
            "The ZIP does not contain Outpace CAD with the production signing configuration."
        )
    version = metadata["CFBundleShortVersionString"]
    build = int(metadata["CFBundleVersion"])
    if output.exists():
        subprocess.run([tools / "sign_update", *account, "--verify", output], check=True)
        previous = xml.parse(output).findtext(f"./channel/item/{sparkle('version')}")
        if previous and int(previous) > build:
            raise ValueError("The appcast already advertises a newer build.")

    signature = subprocess.check_output(
        [tools / "sign_update", *account, "-p", archive], text=True
    ).strip()
    subprocess.run([tools / "sign_update", *account, "--verify", archive, signature], check=True)

    xml.register_namespace("sparkle", FEED_NS)
    feed = xml.Element("rss", {"version": "2.0"})
    channel = xml.SubElement(feed, "channel")
    xml.SubElement(channel, "title").text = "Outpace CAD for Mac"
    xml.SubElement(channel, "link").text = RELEASE_URL
    xml.SubElement(channel, sparkle("bundleIdentifier")).text = BUNDLE
    item = xml.SubElement(channel, "item")
    xml.SubElement(item, "title").text = f"Outpace CAD {version}"
    xml.SubElement(item, "link").text = f"{RELEASE_URL}/tag/mac-v{version}"
    xml.SubElement(item, "pubDate").text = format_datetime(datetime.now(UTC), usegmt=True)
    xml.SubElement(item, sparkle("version")).text = str(build)
    xml.SubElement(item, sparkle("shortVersionString")).text = version
    xml.SubElement(item, sparkle("minimumSystemVersion")).text = metadata["LSMinimumSystemVersion"]
    xml.SubElement(
        item,
        "enclosure",
        {
            "url": f"{RELEASE_URL}/download/mac-v{version}/{archive.name}",
            "length": str(archive.stat().st_size),
            "type": "application/octet-stream",
            sparkle("edSignature"): signature,
        },
    )
    xml.indent(feed, space="  ")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as directory:
        staged = Path(directory) / "appcast.xml"
        xml.ElementTree(feed).write(staged, encoding="utf-8", xml_declaration=True)
        subprocess.run([tools / "sign_update", *account, staged], check=True)
        subprocess.run([tools / "sign_update", *account, "--verify", staged], check=True)
        staged.replace(output)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("archive", type=Path, help="The final notarized Outpace-CAD.zip")
    cli.add_argument("--output", type=Path, default=DESKTOP / "updates" / "appcast.xml")
    args = cli.parse_args()
    sign_release(args.archive.resolve(), args.output.resolve())
