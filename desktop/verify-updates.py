"""Exercise Sparkle against a temporary signed loopback feed without any Keychain access."""

import base64
import http.server
import os
import plistlib
import subprocess as sp
import tempfile
import threading
from functools import partial
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

os.chdir(Path(__file__).resolve().parents[1])
sparkle = Path(sp.check_output(["bash", "desktop/sparkle-release.sh"], text=True).strip())
with tempfile.TemporaryDirectory(dir=sparkle.parent) as tmp:
    root = Path(tmp)
    feed = root / "feed"
    feed.mkdir()
    secret = root / "edkey"
    key = Ed25519PrivateKey.generate()
    secret.write_bytes(base64.b64encode(key.private_bytes_raw()))
    public = base64.b64encode(key.public_key().public_bytes_raw()).decode()

    class Feed(http.server.SimpleHTTPRequestHandler):
        def do_GET(self):
            self.server.hits += 1
            super().do_GET()

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), partial(Feed, directory=str(feed)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    app = root / "Probe.app"
    c = app / "Contents"
    exe = c / "MacOS" / "Probe"
    exe.parent.mkdir(parents=True)
    sp.run(
        [
            "swiftc",
            "-swift-version",
            "5",
            "-parse-as-library",
            "-F",
            sparkle,
            "-framework",
            "Sparkle",
            "-Xlinker",
            "-rpath",
            "-Xlinker",
            "@loader_path/../Frameworks",
            "desktop/Sources/Updates.swift",
            "desktop/Sources/DisplayUnits.swift",
            "desktop/tests/UpdateProbe.swift",
            "-o",
            exe,
        ],
        check=True,
    )
    (c / "Frameworks").mkdir()
    sp.run(["cp", "-cR", sparkle / "Sparkle.framework", c / "Frameworks"], check=True)
    url = "http://127.0.0.1:" + str(server.server_port)
    sign = [sparkle / "bin" / "sign_update", "--ed-key-file", secret]
    archive = feed / "dummy.zip"
    archive.write_bytes(b"Noninstallable update detection test only.")
    attributes = sp.check_output([*sign, archive], text=True).strip()
    for case, build, minimum in [
        ("new", 47, "14.0"),
        ("same", 46, "14.0"),
        ("old", 45, "14.0"),
        ("future-os", 48, "90.0"),
        ("tampered", 47, "14.0"),
    ]:
        bundle = "com.outpace.updatetest." + case + root.name.replace("_", "")
        plist = {
            "CFBundleIdentifier": bundle,
            "CFBundleExecutable": "Probe",
            "CFBundlePackageType": "APPL",
            "CFBundleVersion": "46",
            "CFBundleShortVersionString": "1.0",
            "CFBundleName": "Outpace test",
            "SUFeedURL": url + "/" + case + ".xml",
            "SUPublicEDKey": public,
            "SUEnableAutomaticChecks": False,
            "SUAutomaticallyUpdate": False,
            "SURequireSignedFeed": True,
            "SURequireFeedBundleIdentifier": True,
            "SUVerifyUpdateBeforeExtraction": True,
            "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},
        }
        (c / "Info.plist").write_bytes(plistlib.dumps(plist))
        cast = feed / (case + ".xml")
        cast.write_text(
            f'''<?xml version="1.0" encoding="utf-8"?><rss xmlns:sparkle="http://www.andymatuschak.org/xml-namespaces/sparkle" version="2.0"><channel><title>Local test</title><sparkle:bundleIdentifier>{bundle}</sparkle:bundleIdentifier><item><title>Outpace test</title><sparkle:version>{build}</sparkle:version><sparkle:shortVersionString>1.1</sparkle:shortVersionString><sparkle:minimumSystemVersion>{minimum}</sparkle:minimumSystemVersion><enclosure url="{url}/dummy.zip" {attributes} type="application/octet-stream" /></item></channel></rss>'''
        )
        sp.run([*sign, cast], check=True)
        if case == "tampered":
            cast.write_text(cast.read_text().replace("Outpace test", "Modified feed"))
        sp.run(["codesign", "--force", "--sign", "-", app], check=True)
        server.hits = 0
        sp.run([exe, case, root / case], check=True, timeout=20)
        assert server.hits > 0
    server.shutdown()
    assert float((root / "new").read_text()) > float((root / "same").read_text())
    for case in ["old", "future-os", "tampered"]:
        assert (root / case).read_text() == (root / "same").read_text()
