"""Index interaction sites, automatic handlers and declarations in the desktop app.

Run from the repo root with tree-sitter and tree-sitter-swift installed.
Repeated controls count as one site. This is a source map, not evidence of execution.
"""

import csv
import re
import sys
from pathlib import Path

import tree_sitter_swift
from tree_sitter import Language, Parser

CONTROLS = {
    "Button",
    "Menu",
    "MenuButton",
    "MenuBarExtra",
    "Link",
    "NavigationLink",
    "Picker",
    "Toggle",
    "TextField",
    "TextEditor",
    "SecureField",
    "DatePicker",
    "ColorPicker",
    "Slider",
    "Stepper",
    "MultiDatePicker",
    "PhotosPicker",
    "TextInput",
    "DisclosureGroup",
    "List",
    "Table",
    "TabView",
    "Form",
    "ScrollViewReader",
    "NSButton",
    "NSSegmentedControl",
    "NSMenuItem",
    "NSMenu",
    "NSTextView",
    "NSPopUpButton",
    "NSOpenPanel",
    "NSSavePanel",
    "NSAlert",
    "sheet",
    "popover",
    "alert",
    "confirmationDialog",
    "fileImporter",
    "fileExporter",
    "fileMover",
    "contextMenu",
    "toolbar",
    "keyboardShortcut",
    "gesture",
    "simultaneousGesture",
    "highPriorityGesture",
    "onLongPressGesture",
    "onTapGesture",
    "onDrop",
    "dropDestination",
    "draggable",
    "onDrag",
    "onSubmit",
    "onOpenURL",
    "onCommand",
    "onKeyPress",
    "onExitCommand",
    "onMoveCommand",
    "onDeleteCommand",
    "onContinuousHover",
    "onPasteCommand",
    "onReceive",
    "onChange",
    "task",
    "onAppear",
    "CommandGroup",
    "CommandMenu",
    "Window",
    "WindowGroup",
    "Settings",
    "openURL",
    "openWindow",
    "open",
    "activateFileViewerSelecting",
    "loadFileURL",
    "loadHTMLString",
    "onHover",
    "onCopyCommand",
    "onCutCommand",
    "onKeyDown",
    "ButtonStyle",
    "NSClickGestureRecognizer",
    "NSPanGestureRecognizer",
    "NSMagnificationGestureRecognizer",
    "openFile",
    "revealFile",
    "atURL",
    "openPanel",
    "onMove",
    "onDelete",
    "PasteButton",
    "ShareLink",
    "DropDelegate",
    "DragGesture",
    "TapGesture",
    "MagnifyGesture",
    "RotateGesture",
    "CopyControl",
    "onDisappear",
    "onPreferenceChange",
    "onContinueUserActivity",
    "onPlayPauseCommand",
    "onWindowResizabilityChange",
    "signInWithAppleButton",
    "TimelineView",
    "addLocalMonitorForEvents",
    "addGlobalMonitorForEvents",
    "doubleAction",
    "present",
    "openDocument",
    "NSSharingServicePicker",
    "addGestureRecognizer",
}
parser = Parser(Language(tree_sitter_swift.language()))
writer = csv.writer(
    sys.stdout, delimiter="\t", quoting=csv.QUOTE_NONE, quotechar=None, lineterminator="\n"
)


def clean(x):
    return " ".join(x.split())


def add(path, line, scope, kind, name, label, handler):
    writer.writerow([path, line, scope, kind, name, clean(label)[:190], clean(handler)[:360]])


def swift(path):
    raw = path.read_bytes()
    lines = raw.decode().splitlines()
    catalog = {}

    def visit(n, scope):
        def source(t):
            return raw[t.start_byte : t.end_byte].decode() if t else ""

        field = n.child_by_field_name("name")
        key = source(field)
        if n.type in (
            "function_declaration",
            "init_declaration",
            "secondary_constructor",
            "property_declaration",
            "class_declaration",
            "protocol_declaration",
        ) and (n.type != "property_declaration" or n.child_by_field_name("computed_value")):
            key = key or "init"
            if n.type not in ("class_declaration", "protocol_declaration"):
                add(
                    path,
                    n.start_point.row + 1,
                    scope,
                    "Property" if n.type == "property_declaration" else "Function",
                    key,
                    lines[n.start_point.row],
                    "",
                )
            scope = (scope + "." + key).strip(".")
        if n.type == "call_expression" and len(n.named_children) >= 2:
            target, suffix = n.named_children[0], n.named_children[-1]
            if target.type == "navigation_expression":
                target = target.named_children[-1]
            name = source(target).strip(".?")
            if name in CONTROLS:
                line = target.start_point.row + 1
                parts = suffix.named_children
                labels = [source(t) for t in parts if t.type == "value_arguments"]
                actions = [source(t) for t in parts if t.type == "lambda_literal"]
                label = (
                    actions[-1]
                    if len(actions) > 1 and name in {"Button", "Menu", "DisclosureGroup", "Link"}
                    else " ".join(labels)
                )
                catalog[(line, target.start_point.column + int(source(target).startswith(".")))] = (
                    scope,
                    name,
                    label,
                    actions[0] if actions else " ".join(labels),
                )
        for child in n.named_children:
            visit(child, scope)

    visit(parser.parse(raw).root_node, "")
    # Backstop calls in newer Swift grammar constructs, including builders parsed as errors.
    for i, line in enumerate(lines, 1):
        if line.strip().startswith("//"):
            continue
        for m in re.finditer(r"\b(\w+)\s*(?=[({])", line):
            name = m[1]
            if (
                name in CONTROLS
                and not line[: m.start()].endswith("func ")
                and not (name == "NSTextView" and "{" in line)
                and not (name == "open" and line[m.end() :].lstrip().startswith("{"))
                and not any((i, m.start() + d) in catalog for d in [-1, 0, 1])
            ):
                catalog[i, m.start()] = (
                    "Source check",
                    name,
                    line[m.start() :],
                    " ".join(lines[i - 1 : i + 2]),
                )
    for (line, _), (scope, name, label, action) in sorted(catalog.items()):
        kind = (
            "Automatic"
            if name
            in (
                "onChange",
                "task",
                "onAppear",
                "onReceive",
                "onPreferenceChange",
                "onDisappear",
                "TimelineView",
            )
            else "Control"
        )
        add(path, line, scope, kind, name, label, action)


def web(path):
    lines = path.read_text().splitlines()
    scope = path.stem
    for i, line in enumerate(lines, 1):
        for hit in re.finditer(
            r"""(?:href\s*=|src\s*=|location.href\s*=)\s*['"]([^'"]+)['"]""", line
        ):
            ref = hit[1]
            if not ref.startswith(("data:", "#")):
                add(path, i, scope, "Reference", "Web resource", ref, line)
        function = re.search(r"\bfunction\s+(\w+)\s*\(", line)
        if function:
            scope = function[1]
            add(path, i, path.stem, "Web function", scope, line, "")
        for hit in re.finditer(
            r"""<(button|input|textarea|select|a|summary)\b|\b(bind|addEventListener|onclick|onchange|oninput|onsubmit|onkeydown|onpointerdown|onpointerup)\s*[(=]""",
            line,
            re.IGNORECASE,
        ):
            add(
                path,
                i,
                scope,
                "Web control",
                hit[1] or hit[2],
                line[hit.start() :],
                " ".join(lines[i - 1 : i + 2]),
            )


for f in sorted(Path("desktop/Sources").glob("*.swift")):
    for i, line in enumerate(f.read_text().splitlines(), 1):
        for hit in re.finditer(r'https?://[^\s"]+', line):
            add(f, i, f.stem, "Reference", "URL", hit[0], line)
    swift(f)
for f in sorted(Path("mccad/studio").glob("*")):
    if f.suffix in (".html", ".js"):
        web(f)
