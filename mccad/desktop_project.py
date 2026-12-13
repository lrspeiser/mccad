"""Open and save native project files from the macOS file dialogs or terminal."""

import argparse
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import TypeAdapter

from .desktop_bridge import Present, desktop_present
from .eda import import_bytes
from .packages import materialize
from .project_archive import restore_file, write_archive
from .revisions import Branch, Materialize, Project, Read


def save(request, destination, replace=False):
    if destination.suffix.lower() != ".mccad":
        raise ValueError("Save the native project with the .mccad extension")
    with TemporaryDirectory(prefix=".mccad-save-", dir=destination.parent) as directory:
        staged = Path(directory) / destination.name
        index = write_archive(request, staged)
        try:
            if replace:
                os.replace(staged, destination)
            else:
                os.link(staged, destination)
        except FileExistsError as exc:
            raise ValueError("File already exists. Choose another name or use --replace.") from exc
    return {"project": index.project, "revision": index.head, "revision_count": index.count}


def open_file(path, project, branch="main"):
    outcome = restore_file(path, project, branch=branch)
    try:
        built = materialize(
            Materialize(
                project=outcome["project"], branch=branch, revision=outcome["imported_head"]
            )
        )
        if built.get("geometry") == "empty":
            return outcome | {"run": built["run"], "geometry": "empty"}
        desktop_present(Present(handle=built["handle"]))
    except (ValueError, RuntimeError) as exc:
        raise ValueError(
            f"Project source restored. The viewer build failed and can be retried. {exc}"
        ) from exc
    return outcome | {"run": built["run"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    exporting = commands.add_parser("save")
    exporting.add_argument("project")
    exporting.add_argument("revision")
    exporting.add_argument("path", type=Path)
    exporting.add_argument("--replace", action="store_true")
    importing = commands.add_parser("open")
    importing.add_argument("path", type=Path)
    importing.add_argument("--as", dest="project")
    importing.add_argument("--branch", default="main")
    board = commands.add_parser("board")
    board.add_argument("path", type=Path)
    request = parser.parse_args()
    try:
        if request.action == "save":
            result = save(
                Read(project=request.project, revision=request.revision),
                request.path,
                request.replace,
            )
        elif request.action == "board":
            if (
                request.path.suffix.lower() != ".kicad_pcb"
                or request.path.stat().st_size > 16 * 1024 * 1024
            ):
                raise ValueError("Choose a .kicad_pcb file up to 16 MiB")
            built = import_bytes(request.path.read_bytes())
            desktop_present(Present(handle=built["handle"]))
            result = {"run": built["run"]}
        else:
            target = (
                TypeAdapter(Project).validate_python(request.project) if request.project else None
            )
            branch = TypeAdapter(Branch).validate_python(request.branch)
            result = open_file(request.path, target, branch)
    except (ValueError, RuntimeError, OSError) as exc:
        print(str(exc)[:1200], file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
