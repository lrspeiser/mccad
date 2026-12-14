"""Compare three toggle cover and hook load paths with signed bench CAD evidence."""

import argparse
import copy
import json
from pathlib import Path

from mccad.brief_checks import Contract
from mccad.chat_iterations import DesignReview, review_design
from mccad.design_workflow import (
    AttachmentName,
    WorkflowEvidence,
    WorkflowNotes,
    WorkflowProject,
    WorkflowReview,
    WorkflowReviewWrite,
    upload_attachment,
    workflow_link_evidence,
    workflow_read,
    workflow_save_notes,
    workflow_save_review,
)
from mccad.packages import verified_manifest
from mccad.project_setup import ProjectCreate, create_project
from mccad.revisions import Missing, Read, Write, read

TITLE = "Switch Cover & Coat Hook · Three Concepts"
NOTES = """Compare three concepts for a one-gang U.S. toggle light switch cover and coat hook.
Use the previous bench plate envelope (69.85 × 114.30 mm), a centered 12 × 24 mm toggle
opening, and 60.33 mm mounting pitch. Review both modeled screwdriver approaches.
Compare a one-piece PLA prototype, a replaceable hook fastened to the prototype cover,
and a separately supported hook beside a standard cover. Determine how each is made
and assembled, and what could fail. Device match, garment load and electrical suitability
are open. Retain a separate load path for the third concept.
"""


def manufacture(part, material, process, operations, inspection):
    return {
        "part": part,
        "material": material,
        "process": process,
        "operations": operations,
        "inspection": inspection,
    }


def failure(mode, effect, mitigation, validation, consequence="high"):
    return {
        "mode": mode,
        "effect": effect,
        "mitigation": mitigation,
        "validation": validation,
        "consequence": consequence,
    }


def concept(key, name, approach, path, benefits, tradeoffs, making, failures, blockers):
    return {
        "id": key,
        "name": name,
        "approach": approach,
        "load_path": path,
        "benefits": benefits,
        "tradeoffs": tradeoffs,
        "manufacturing": making,
        "failures": failures,
        "release_blockers": blockers,
    }


def review():
    physical = [
        "Qualify the actual switch, box, cover and installation.",
        "Define garment mass, snag load and a sustained-load test for the assembled design.",
    ]
    return WorkflowReview.model_validate(
        {
            "summary": (
                "All options use the same nominal bench toggle envelope. The one-piece and replaceable "
                "hooks send garment loads into the cover. The independent bracket keeps that load away "
                "from the switch cover and is the leading architecture for the intended use."
            ),
            "requirements": [
                {
                    "statement": "Provide toggle and mounting access.",
                    "acceptance": "Verify modeled opening and tool corridors. Trial-fit the specified actual device.",
                    "source": "Bench fixture notes",
                },
                {
                    "statement": "Provide a coat hook below the switch.",
                    "acceptance": "Define garment loads and obstruction limits, then test the assembled hook.",
                    "source": "Project brief",
                },
                {
                    "statement": "Keep the electrical enclosure function intact.",
                    "acceptance": "Verify box coverage, seating and suitability with the specified device.",
                    "source": "Project brief and Leviton 80701-W reference",
                },
                {
                    "statement": "Compare all three load paths.",
                    "acceptance": "Provide signed CAD for each and a manufacturing and validation plan.",
                    "source": "Project brief",
                },
            ],
            "questions": [
                "Which switch and cover are fitted at the intended site?",
                "What garment mass, snag load and service environment are required?",
                "What mounting substrate and accessible load-bearing support are available?",
            ],
            "concepts": [
                concept(
                    "integral",
                    "One-piece printed cover and hook",
                    "Print the cover and offset hook as one part for a bench fit prototype.",
                    "Coat → hook root → cover → cover screws and device mounting",
                    ["One custom part", "No hook-to-cover hardware"],
                    [
                        "A failed hook means replacing the cover",
                        "Both features share a print orientation",
                    ],
                    [
                        manufacture(
                            "Cover and hook",
                            "PLA for bench trials",
                            "FFF prototype",
                            [
                                "Compare flat and on-edge slicing.",
                                "Evaluate supports under the offset hook.",
                                "Finish the aperture, bores and back seating surface.",
                            ],
                            "Gauge bores and aperture. Check rear flatness and layer integrity at the root.",
                        )
                    ],
                    [
                        failure(
                            "Hook-root cracking or creep",
                            "The hook deforms or cracks the cover.",
                            "Screen root geometry and process orientation.",
                            "Load printed assemblies in the final orientation and measure sustained deflection.",
                        ),
                        failure(
                            "Cover mount loosened by a snag",
                            "The cover can move at the box opening.",
                            "Keep this a fit prototype unless the shared load path can be qualified.",
                            "Test the actual cover fasteners, assembly and load path.",
                        ),
                    ],
                    physical
                    + [
                        "Qualify the chosen print orientation and the cover screws under hook loads."
                    ],
                ),
                concept(
                    "replaceable",
                    "Replaceable hook fastened to the cover",
                    "A separate offset hook flange is attached to the prototype cover by two modeled bench fasteners.",
                    "Coat → hook flange → two hook fasteners → cover → device mounting",
                    [
                        "Replace the hook separately",
                        "Choose a separate print orientation for each part",
                    ],
                    ["More hardware and assembly", "The cover still carries the coat load"],
                    [
                        manufacture(
                            "Prototype plate",
                            "PLA for bench trials",
                            "FFF prototype",
                            [
                                "Print the plate with closed-back receiver pockets.",
                                "Finish the seating face and gauge the pockets.",
                            ],
                            "Check the remaining rear wall, hole pitch and rear flushness.",
                        ),
                        manufacture(
                            "Hook flange and two fasteners",
                            "Prototype PLA and off-the-shelf metal hardware class",
                            "Print and bench assemble",
                            [
                                "Orient the hook for its load path.",
                                "Trial the flange screw access and confirm usable fastener engagement.",
                            ],
                            "Check clearance, clamp fit and depth against the actual selected screws.",
                        ),
                    ],
                    [
                        failure(
                            "Receiver pullout or loosening",
                            "The hook detaches or damages the cover.",
                            "Keep fastener engagement and backing in the load-path review.",
                            "Run static and cyclic tests on the intended joint, including loose-fastener cases.",
                        ),
                        failure(
                            "Fastener breaks through cover rear",
                            "The cover fails to seat or a fastener enters the enclosure space.",
                            "Keep a closed back and limit fastener reach.",
                            "Inspect depth and tolerance stack-up before testing any device fit.",
                        ),
                    ],
                    physical
                    + ["Select and qualify the real fasteners and their receiver engagement."],
                ),
                concept(
                    "independent",
                    "Independently supported hook",
                    "Place a separate hook bracket below a standard cover reference. The two bodies are mechanically separate.",
                    "Coat → hook bracket → independent attachment and support",
                    [
                        "Garment loads bypass the cover",
                        "An existing compatible cover can remain in service",
                    ],
                    [
                        "Requires a separate mounting location",
                        "Additional visible bracket and hardware",
                    ],
                    [
                        manufacture(
                            "Toggle cover",
                            "Compatible commercial cover",
                            "Buy; CAD body is an envelope reference",
                            ["Verify device and box compatibility against the vendor information."],
                            "Check opening, mounting pitch and seating on the actual assembly.",
                        ),
                        manufacture(
                            "Independent hook bracket",
                            "Prototype PLA or a separately qualified production material",
                            "FFF form prototype, then qualify the production route",
                            [
                                "Print the test bracket.",
                                "Keep the bracket fastener pattern separate from the faceplate.",
                                "Choose actual hardware after the support is identified.",
                            ],
                            "Inspect the separation, attachment access and production part geometry.",
                        ),
                    ],
                    [
                        failure(
                            "Bracket attachment pullout",
                            "The bracket and garment can fall.",
                            "Specify the actual support and a compatible independent attachment.",
                            "Test static, snag and cyclic loads on a representative support.",
                        ),
                        failure(
                            "Garment obstructs the switch",
                            "The switch may be hard to reach while the hook is used.",
                            "Validate reach with the bracket and garment present.",
                            "Check switch movement and hand access on the physical mock-up.",
                            "medium",
                        ),
                    ],
                    physical
                    + ["Identify and verify the independent support and attachment hardware."],
                ),
            ],
        }
    )


def box(origin, size):
    return {"op": "box", "origin": origin, "size": size}


def cylinder(origin, radius, height):
    return {"op": "cylinder", "origin": origin, "radius": radius, "height": height}


def cut(stock, tool):
    return {"op": "cut", "stock": stock, "tool": tool}


def fuse(left, right):
    return {"op": "fuse", "left": left, "right": right}


def graph(case):
    data = json.loads((Path(__file__).parent / "fixtures" / "toggle_hook_bench.json").read_text())
    model = data["graph"]
    features, parts, occurrences = (model[key] for key in ("features", "parts", "occurrences"))

    def add_group(name, body, density=1240):
        parts[name] = {"body": body, "density_kg_m3": density}
        occurrences[name] = {"part": name, "origin": [0, 0, 0]}

    if case == "integral":
        return data
    hook = copy.deepcopy(features["hook"])
    for unused in ("body", "reinforced", "boss", "hook"):
        del features[unused]
    cover = next(iter(parts.values()))
    cover["body"] = "drilled"
    if case == "replaceable":
        for name, x in (("left", 9), ("right", 23)):
            pocket, receiver = "pocket_" + name, "receiver_" + name
            features[pocket] = cylinder([x, -40, 0.9], 1.6, 4)
            features[receiver] = cut(cover["body"], pocket)
            cover["body"] = receiver
        features["flange"] = box([6, -57, 4], [20, 22, 4])
        hook["start"][2] = 6
        features["hook"] = hook
        flange = "hook_flange"
        features[flange] = fuse("flange", "hook")
        for name, x in (("left", 9), ("right", 23)):
            opening, flange_cut = "flange_hole_" + name, "flange_cut_" + name
            features[opening] = cylinder([x, -40, 3.5], 1.7, 5.5)
            features[flange_cut] = cut(flange, opening)
            flange = flange_cut
            features["stem_" + name] = cylinder([x, -40, 1.25], 1.5, 7.25)
            features["head_" + name] = cylinder([x, -40, 8], 2.65, 2)
            features["fastener_" + name] = fuse("stem_" + name, "head_" + name)
            add_group("fastener_" + name, "fastener_" + name, 7850)
        add_group("hook_flange", flange)
    else:
        for point in [
            hook["start"],
            *(
                point
                for segment in hook["path"]
                for point in segment.values()
                if isinstance(point, list)
            ),
        ]:
            point[0] -= 16
            point[1] -= 40
        features["hook"] = hook
        features["bracket"] = box([-19, -111.15, 0], [38, 50, 5])
        features["bracket_hook"] = fuse("bracket", "hook")
        bracket = "bracket_hook"
        for name, x in (("left", -11), ("right", 11)):
            hole, new = "bracket_hole_" + name, "bracket_cut_" + name
            features[hole] = cylinder([x, -75, -1], 2.25, 7)
            features[new] = cut(bracket, hole)
            bracket = new
        add_group("independent_bracket", bracket)
    return data


def checks(case):
    rows = [
        {
            "kind": "span",
            "label": "69.85 mm cover width",
            "axis": "x",
            "minimum": 69.849,
            "maximum": 69.851,
        },
        {
            "kind": "region",
            "label": "Clear centered 12 × 24 mm toggle aperture",
            "origin_mm": [-5.999, -11.999, -0.001],
            "size_mm": [11.998, 23.998, 4.002],
            "minimum": 0,
            "maximum": 0,
        },
    ]
    for name, y in (("Lower", -30.165), ("Upper", 30.165)):
        rows.extend(
            [
                {
                    "kind": "through_bore",
                    "label": name + " mounting bore",
                    "axis": "z",
                    "center_mm": [0, y],
                    "minimum": 4.499,
                    "maximum": 4.501,
                },
                {
                    "kind": "region",
                    "label": name + " screwdriver envelope",
                    "origin_mm": [-5, y - 5, 4.001],
                    "size_mm": [10, 10, 47],
                    "minimum": 0,
                    "maximum": 0,
                },
            ]
        )
    if case == "independent":
        rows.append(
            {
                "kind": "region",
                "label": "4 mm separation below cover",
                "origin_mm": [-19, -61.149, -0.001],
                "size_mm": [38, 3.998, 46],
                "minimum": 0,
                "maximum": 0,
            }
        )
    if case == "replaceable":
        rows.append(
            {
                "kind": "region",
                "label": "Receiver pockets have a closed bench back",
                "origin_mm": [7, -42, 0.001],
                "size_mm": [18, 4, 0.80],
                "minimum": 1,
                "maximum": 1,
            }
        )
    rows.append(
        {
            "kind": "external",
            "label": "Production strength and installation",
            "needed": "Qualify actual coat loads, substrate, production material, and electrical installation.",
        }
    )
    return Contract.model_validate({"checks": rows})


def build(project, output=None):
    identity = WorkflowProject(project=project)
    try:
        accepted = read(Read(project=project))
    except Missing:
        from mccad.project_intent import ProjectIntent

        accepted = create_project(
            ProjectCreate(
                project=project,
                key="switch-concepts-start",
                metadata=ProjectIntent(title=TITLE, intent=NOTES),
            )
        )
    current = workflow_read(identity)
    state = workflow_save_notes(
        WorkflowNotes(
            project=project,
            expected_version=current["version"],
            notes=NOTES,
        )
    )
    state = upload_attachment(
        AttachmentName(project=project, filename="fixture-notes.md"),
        NOTES.encode(),
    )
    structured = review()
    workflow_save_review(
        WorkflowReviewWrite(
            project=project,
            expected_version=state["version"],
            review=structured,
        )
    )
    if output:
        output.mkdir(parents=True, exist_ok=True)
    for option in structured.concepts:
        result = review_design(
            DesignReview(
                request=Write.model_validate(
                    {
                        "project": project,
                        "base": accepted["revision"],
                        "key": "switch-" + option.id,
                        "source": graph(option.id),
                    }
                ),
                label=option.name,
                brief=(
                    NOTES
                    if option.id == "integral"
                    else "Toggle faceplate and detachable garment bracket, tested on a bench fixture. "
                    "Review the separate parts and the measured fixture clearances."
                ),
                checks=checks(option.id),
            )
        )
        assert result["interference_count"] == 0, result["issues"]
        assert not result["can_commit"]
        failed = [
            row["label"] for row in result["brief_checks"]["checks"] if row["status"] == "failed"
        ]
        assert not failed, (option.id, failed)
        workflow_link_evidence(
            WorkflowEvidence(
                project=project,
                concept=option.id,
                handle=result["handle"],
            )
        )
        if output:
            folder, _, _, _ = verified_manifest(result["handle"])
            (output / (option.id + ".step")).write_bytes((folder / "assembly.step").read_bytes())
            (output / (option.id + "-checks.json")).write_text(
                json.dumps(result["brief_checks"], indent=2) + "\n"
            )
        print(f"{option.name}: {result['solids']} solids, {result['interference_count']} overlaps.")
    return workflow_read(identity)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--project", default="toggle-cover-concepts")
    cli.add_argument("--out", type=Path)
    args = cli.parse_args()
    build(args.project, args.out)
