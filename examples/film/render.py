"""Headless, rigid-body assembly film from a trusted Outpace archive. Uses Blender as a library."""

import argparse
import hashlib
import itertools
import json
import math
import struct
from pathlib import Path
from zipfile import ZipFile

import bpy
from mathutils import Matrix, Quaternion, Vector

from mccad.sequence import instrument_sequence, placement_hash, sample, smooth

SCALE = 0.01
# Illustrative finishes. No mesh from outside the CAD package is used.
FINISH = {
    "plate": ("9baec3", 0.76, 0.31),
    "case_base": ("174760", 0.13, 0.32),
    "case_lid": ("197c93", 0.18, 0.28),
    "case_connector": ("f09b34", 0.08, 0.31),
    "case_pcb": ("139c68", 0.08, 0.4),
    "case_chip": ("192638", 0.22, 0.34),
    "case_screw": ("cbd9e3", 0.78, 0.22),
    "m4_washer": ("a0bbcb", 0.82, 0.28),
    "m4_nut": ("b9c7da", 0.78, 0.23),
    "m4_screw": ("d8e4f2", 0.85, 0.24),
}


def mesh_from_stl(data, name):
    count = struct.unpack_from("<I", data, 80)[0]
    if len(data) != 84 + 50 * count:
        raise ValueError("expected binary STL")
    vertices = {}
    faces = []
    for tri in struct.iter_unpack("<12fH", data[84:]):
        face = tuple(vertices.setdefault(tri[i : i + 3], len(vertices)) for i in (3, 6, 9))
        if len(set(face)) == 3:
            faces.append(face)
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([[a * SCALE for a in v] for v in vertices], [], faces)
    mesh.validate()
    mesh.update()
    return mesh


def finish(name):
    rgb, metalness, roughness = FINISH.get(name, ("9bbacc", 0.25, 0.35))
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    node = mat.node_tree.nodes["Principled BSDF"]
    node.inputs["Base Color"].default_value = tuple(
        (b / 255) ** 2.2 for b in bytes.fromhex(rgb)
    ) + (1,)
    node.inputs["Metallic"].default_value = metalness
    node.inputs["Roughness"].default_value = roughness
    return mat


def load_pack(path):
    with ZipFile(path) as z:
        manifest = json.loads(z.read("manifest.json"))

        def get(name):
            data = z.read(name)
            if hashlib.sha256(data).hexdigest() != manifest["sha256"][name]:
                raise ValueError("modified archive member " + name)
            return data

        plan = json.loads(get("plan.json"))
        seq = (
            json.loads(get("sequence.json"))
            if "sequence.json" in manifest["sha256"]
            else instrument_sequence(plan)
        )
        if seq["placements_sha256"] != placement_hash(plan):
            raise ValueError("timeline belongs to another design")
        meshes = {}
        for name in plan["model"]["parts"]:
            mesh = mesh_from_stl(get(f"part-{name}.stl"), name)
            mesh.materials.append(finish(name))
            meshes[name] = mesh
        objects = {}
        for key, occ in plan["model"]["occurrences"].items():
            name = occ["part"]
            obj = bpy.data.objects.new(key, meshes[name])
            bpy.context.scene.collection.objects.link(obj)
            obj.rotation_mode = "QUATERNION"
            objects[key] = obj
        if set(objects) != set(seq["tracks"]) or len(objects) != manifest["solids"]:
            raise ValueError("assembly and sequence differ")
        return manifest, plan, seq, objects


def configure(width, samples, device):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.render.use_persistent_data = True
    scene.cycles.samples = samples
    scene.cycles.use_denoising = True
    scene.cycles.denoising_use_gpu = False
    scene.cycles.denoising_quality = "FAST"
    scene.cycles.denoising_prefilter = "FAST"
    scene.cycles.use_adaptive_sampling = False
    scene.cycles.max_bounces = 5
    if device != "CPU":
        pref = bpy.context.preferences.addons["cycles"].preferences
        pref.compute_device_type = device
        pref.refresh_devices()
        for d in pref.devices:
            d.use = d.type == device
        if not any(d.use for d in pref.devices):
            raise RuntimeError("requested GPU unavailable")
        scene.cycles.device = "GPU"
    scene.render.resolution_x = width
    scene.render.resolution_y = width * 9 // 16
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.image_settings.compression = 12
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"
    scene.world = bpy.data.worlds.new("Studio")
    scene.world.use_nodes = True
    scene.world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.56, 0.64, 0.77, 1)
    scene.world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.63
    for index, (location, power, size, color) in enumerate(
        [
            ((3, -2, 5), 380, 4.5, (1.0, 0.94, 0.86)),
            ((-2, 3, 4), 490, 3.2, (0.75, 0.87, 1.0)),
            ((-4, -3, 1), 180, 2, (0.99, 0.94, 0.82)),
            ((3, 2, -3), 260, 4, (0.78, 0.87, 1.0)),
        ]
    ):
        name = "Softbox " + str(index)
        light = bpy.data.lights.new(name, "AREA")
        light.energy = power
        light.color = color
        light.shape = "DISK"
        light.size = size
        obj = bpy.data.objects.new(name, light)
        scene.collection.objects.link(obj)
        obj.location = location
        obj.rotation_euler = (-obj.location).to_track_quat("-Z", "Y").to_euler()
    camera = bpy.data.cameras.new("Orthographic")
    camera.type = "ORTHO"
    obj = bpy.data.objects.new("Assembly camera", camera)
    scene.collection.objects.link(obj)
    scene.camera = obj
    return scene


def camera(scene, t, azimuth, zoom):
    # time, azimuth, elevation, view width in mm, focal height
    keys = [
        (0, -30, 32, 420, 0),
        (2.5, -21, 40, 427, 27),
        (4.3, -10, 64, 410, 26),
        (5.7, -8, 63, 398, 21),
        (7.5, 10, 43, 423, 32),
        (9.6, 18, 29, 414, 24),
        (10.3, 19, 25, 413, 21),
        (11.45, 13, -28, 416, -4),
        (13, 4, -37, 400, -4),
        (14.65, -22, 32, 415, 21),
        (16, -27, 35, 423, 22),
    ]
    for a, b in itertools.pairwise(keys):
        if t <= b[0]:
            f = smooth((t - a[0]) / (b[0] - a[0]))
            az, el, w, z = [x + (y - x) * f for x, y in zip(a[1:], b[1:], strict=True)]
            break
    az = math.radians(az + azimuth)
    el = math.radians(el)
    view = Vector((math.cos(az) * math.cos(el), math.sin(az) * math.cos(el), math.sin(el)))
    scene.camera.location = Vector((0, 0, z * SCALE)) + view * 8
    scene.camera.rotation_euler = (-view).to_track_quat("-Z", "Y").to_euler()
    scene.camera.data.ortho_scale = w * SCALE * zoom


def render(args):
    scene = configure(args.width, args.samples, args.device)
    manifest, plan, sequence, objects = load_pack(args.archive)
    x, y, _ = plan["model"]["features"]["blank"]["size"]
    center = Vector((x / 2, y / 2, 0))
    matrix = plan["frame_poses"]["unit_1"]["rotation"]
    azimuth = math.degrees(math.atan2(matrix[1][0], matrix[0][0])) - 90
    zoom = max(max(x, y) / 312, min(x, y) / 108 * 0.88)
    root = args.frames
    root.mkdir(parents=True, exist_ok=True)
    timeline = sequence | {
        "title": "Dual-channel instrument" if len(objects) == 61 else "Instrument assembly",
        "fps": args.fps,
        "width": args.width,
        "mass_g": manifest["mass_g"],
        "archive_sha256": hashlib.sha256(args.archive.read_bytes()).hexdigest(),
    }
    meta = root / "timeline.json"
    if meta.exists() and json.loads(meta.read_text()) != timeline:
        raise ValueError("render in a new directory for each different design or resolution")
    meta.write_text(json.dumps(timeline, indent=2) + "\n")
    count = round(args.fps * sequence["duration_s"])
    for index in args.only or range(count):
        t = index / args.fps
        file = root / f"{index:04d}.png"
        if file.exists() and not args.only:
            continue
        camera(scene, t, azimuth, zoom)
        for key, obj in objects.items():
            pose = plan["placements"][key]
            result = sample(sequence["tracks"][key], t)
            obj.hide_render = result is None
            if result is None:
                continue
            offset, spin = result
            obj.location = (Vector(pose["origin"]) + Vector(offset) - center) * SCALE
            obj.rotation_quaternion = Matrix(pose["rotation"]).to_quaternion() @ Quaternion(
                (0, 0, 1), spin
            )
        scene.render.filepath = str(file.resolve())
        bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    parser.add_argument("frames", type=Path)
    parser.add_argument("--device", default="CPU")
    parser.add_argument("--fps", type=int, default=24)
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--samples", type=int, default=8)
    parser.add_argument("--only", type=int, nargs="*")
    render(parser.parse_args())
