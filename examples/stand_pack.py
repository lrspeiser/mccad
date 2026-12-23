"""One offline handoff for a design review, with checksums for each original artifact."""

import json
import sys
from hashlib import sha256
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

BASE = Path(__file__).parent
NAMES = {"winner": "C-walnut-bridge", "round": "B-ash-round", "panel": "A-maple-solid"}


def assemble(results, output):
    report = json.loads((results / "comparison.json").read_bytes())
    with ZipFile(output, "w", compression=ZIP_DEFLATED, compresslevel=9) as out:
        guide = (BASE.parent / "docs" / "stand.md").read_text()
        base = "https://github.com/lrspeiser/outpace/blob/main/"
        guide = (
            guide.replace("](../", "](" + base)
            .replace("](revisions.md)", "](" + base + "docs/revisions.md)")
            .replace("](milestones.md)", "](" + base + "docs/milestones.md)")
        )
        out.writestr("README.md", guide)
        out.write(BASE / "stand" / "studio.json", "studio.json")
        for name in ["comparison.json", "options.jpg"]:
            out.write(results / name, name)
        for stem, directory in NAMES.items():
            source = results / f"{stem}.zip"
            if sha256(source.read_bytes()).hexdigest() != report["exports"][stem]["archive_sha256"]:
                raise ValueError(f"changed archive for {stem}")
            with ZipFile(source) as archive:
                files = json.loads(archive.read("manifest.json"))["sha256"]
                for member in [*files, "manifest.json"]:
                    data = archive.read(member)
                    if member in files and sha256(data).hexdigest() != files[member]:
                        raise ValueError(f"checksum mismatch for {member}")
                    out.writestr(directory + "/" + member, data)
        for name in ["winner-fit.step", "low-fit.step", "rejected-140mm.step"]:
            out.write(results / name, "review-only/" + name)
    with ZipFile(output) as verify:
        if verify.testzip() is not None:
            raise ValueError("archive integrity failure")


if __name__ == "__main__":
    assemble(Path(sys.argv[1]), Path(sys.argv[2]))
