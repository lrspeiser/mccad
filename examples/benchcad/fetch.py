"""Fetch selected evaluation cases at the benchmark's pinned Public revision."""

import hashlib
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from huggingface_hub import HfApi, hf_hub_download

repo = "BenchCAD/benchcad-2.0-public"
revision = "1ef73a9bb7410977c40bebf182c6016127982b3c"
prefixes = tuple(f"task{t}/cases/case{i:03d}/" for t in (1, 2) for i in range(1, 6))


def main(dest, selection=prefixes, tasks=(1, 2)):
    api = HfApi()
    api.auth_check(repo, repo_type="dataset", token=True)

    def fetch(name):
        path = Path(
            hf_hub_download(
                repo, name, repo_type="dataset", revision=revision, local_dir=dest, token=True
            )
        )
        if name in expected and hashlib.sha256(path.read_bytes()).hexdigest() != expected[name]:
            raise ValueError(f"Manifest mismatch for {name}")
        return path

    expected = {}
    manifest = fetch("MANIFEST.sha256")
    for line in manifest.read_text().splitlines():
        if line.strip():
            digest, name = line.split(None, 1)
            expected[name.lstrip("*").removeprefix("./")] = digest
    for task in tasks:
        fetch(f"task{task}/CANARY.txt")
    names = [
        n
        for n in expected
        if n.startswith(selection)
        or n in ("dataset.json", "PACKAGE.md", "VERSION")
        or n in {f"task{i}/TASK.md" for i in tasks}
    ]
    with ThreadPoolExecutor(5) as pool:
        list(pool.map(fetch, names))
    for prefix in selection:
        folder = dest / prefix
        data = json.loads((folder / "case.json").read_text())
        for file in data["input"] + data["gt"]:
            assert expected[prefix + file["path"]] == file["sha256"]
        print(prefix, len(data["input"]), "input files verified")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
