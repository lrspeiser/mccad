import json

import pytest

from desktop.transfer_preview import Plan, copy_project, workspace
from mccad.design_workflow import WorkflowProject, store
from mccad.packages import publish_files, save, verified_manifest
from mccad.project_chat import ProjectChatLocation, saved_project_chat


def preview(tmp_path):
    source = tmp_path / "scratch"
    target = tmp_path / "destination"
    target.mkdir()
    project = WorkflowProject(project="sample")
    with workspace(source):
        (source / "v2").mkdir(parents=True)
        temp = source / "build"
        temp.mkdir()
        (temp / "assembly.step").write_bytes(b"example")
        receipt = publish_files(
            temp,
            {
                "status": "preview",
                "project": project.project,
                "branch": "main",
                "revision": "f" * 64,
            },
        )
        run = receipt["run"]
        turn = "9" * 32
        folder = source / "desktop" / "chats" / turn
        folder.mkdir(parents=True)
        save(folder, "context.json", {"project": project.project})
        save(folder, "agent-session.json", {"test": "nontransferable"})
        save(folder, f"option-{run}.json", {"id": run, "handle": receipt["handle"]})
        chat = source / "desktop" / "conversations" / project.project
        chat.mkdir(parents=True)
        save(
            chat,
            "main.json",
            {
                "project": project.project,
                "options": [{"id": run}],
                "turn": turn,
                "agentLink": turn,
                "messages": [{"role": "user", "text": "Sample"}],
                "viewedRun": run,
            },
        )
        with store(project, write=True) as row:
            row["notes"] = "Saved notes"
    return Plan(
        source=source, destination=target, title="Example", selected=run, project=project.project
    )


def test_fixed_scope_local_transfer(tmp_path):
    plan = preview(tmp_path)
    request = ProjectChatLocation(project=plan.project)
    assert not copy_project(plan)["installed"]
    with workspace(plan.destination):
        assert saved_project_chat(request) is None
    assert copy_project(plan, apply=True)["installed"]
    with workspace(plan.destination):
        chat = saved_project_chat(request)
        assert chat["messages"][0]["text"] == "Sample" and "agentLink" not in chat
        folder = plan.destination / "desktop" / "chats" / chat["turn"]
        assert not (folder / "agent-session.json").exists()
        receipt = json.loads((folder / f"option-{plan.selected}.json").read_text())
        assert verified_manifest(receipt["handle"])[1]["run"] == plan.selected
        with store(request) as row:
            assert row["notes"] == "Saved notes"
    with pytest.raises(ValueError, match="already contains"):
        copy_project(plan, apply=True)


def test_reject_changed_preview_without_installing(tmp_path):
    plan = preview(tmp_path)
    (plan.source / "v2" / plan.selected / "assembly.step").write_bytes(b"changed")
    with pytest.raises(ValueError, match="digest mismatch"):
        copy_project(plan, apply=True)
    assert not (plan.destination / "desktop" / "conversations" / plan.project).exists()


def with_drawing_and_print(plan):
    import hashlib

    from mccad.sketch_chat import SketchInput, sketch_submit

    with workspace(plan.source):
        root = plan.source / "desktop"
        ref = sketch_submit(
            SketchInput(
                project=plan.project,
                width=500,
                height=300,
                strokes=[{"tool": "box", "points": [[20, 20], [80, 80]]}],
            )
        )["sketch"]
        path = root / "conversations" / plan.project / "main.json"
        chat = json.loads(path.read_bytes())
        chat["pinnedSketches"] = {"design": ref}
        chat["messages"][0]["sketch"] = ref
        context = root / "chats" / chat["turn"]
        save(context, "context.json", {"project": plan.project, "sketch": ref})
        group = "a" * 32
        folder = root / "manufacturing" / group
        folder.mkdir(parents=True)
        plate = folder / "plate.3mf"
        plate.write_bytes(b"sample")
        (folder / "extra.3mf").write_bytes(b"unrelated")
        manifest = json.loads((plan.source / "v2" / plan.selected / "manifest.json").read_bytes())
        chat["messages"].append(
            {
                "role": "assistant",
                "manufacturing": {
                    "run": plan.selected,
                    "revision": manifest["revision"],
                    "folder": group,
                    "files": [
                        {
                            "filename": plate.name,
                            "bytes": 6,
                            "sha256": hashlib.sha256(plate.read_bytes()).hexdigest(),
                        }
                    ],
                },
            }
        )
        save(path.parent, path.name, chat)
    return ref, plate


def test_transfer_rebinds_drawings_and_checks_exports(tmp_path):
    from mccad.sketch_chat import SketchRef, sketch_read

    plan = preview(tmp_path)
    original, plate = with_drawing_and_print(plan)
    result = copy_project(plan, apply=True)
    assert result["drawings"] == result["exports"] == 1
    with workspace(plan.destination):
        chat = saved_project_chat(ProjectChatLocation(project=plan.project))
        handle = chat["messages"][0]["sketch"]
        assert original != handle == chat["pinnedSketches"]["design"]
        assert sketch_read(SketchRef(project=plan.project, sketch=handle))
        context = plan.destination / "desktop/chats" / chat["turn"] / "context.json"
        assert json.loads(context.read_bytes())["sketch"] == handle
        output = plan.destination / plate.relative_to(plan.source)
        assert output.read_bytes() == plate.read_bytes()
        assert not (output.parent / "extra.3mf").exists()


def test_reject_damaged_plate(tmp_path):
    plan = preview(tmp_path)
    _, plate = with_drawing_and_print(plan)
    plate.write_bytes(b"change")
    with pytest.raises(ValueError, match="Export digest"):
        copy_project(plan, apply=True)
    assert not (plan.destination / "desktop/conversations").exists()


def test_older_option_stays_available_from_message(tmp_path):
    plan = preview(tmp_path)
    with workspace(plan.source):
        scratch = plan.source / "prior"
        scratch.mkdir()
        (scratch / "assembly.step").write_bytes(b"older")
        prior = publish_files(
            scratch, {"status": "preview", "project": plan.project, "branch": "main"}
        )
        run = prior["run"]
        file = plan.source / "desktop/conversations" / plan.project / "main.json"
        chat = json.loads(file.read_bytes())
        folder = plan.source / "desktop/chats" / chat["turn"]
        save(folder, f"option-{run}.json", {"id": run, "handle": prior["handle"]})
        with pytest.raises(ValueError, match="Unexpected chat artifact"):
            copy_project(plan, apply=True)
        chat["messages"][0]["cadRun"] = run
        save(file.parent, file.name, chat)
    assert copy_project(plan, apply=True)["previews"] == 2
    with workspace(plan.destination):
        receipt = plan.destination / "desktop/chats" / chat["turn"] / f"option-{run}.json"
        path, *_ = verified_manifest(json.loads(receipt.read_bytes())["handle"])
        assert (path / "assembly.step").read_bytes() == b"older"
