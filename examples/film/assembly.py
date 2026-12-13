"""Orthographic review of actual cached STEP mesh instances. Run in the film environment."""

import argparse
import json
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Vector

from examples.film.render import FINISH, SCALE, configure, finish
from examples.film.replay import view


def render(cache, output, samples, device, stages):
    data = json.loads((cache / "tree.json").read_text())
    items = data["instances"]
    bounds = np.asarray([i["bounds"] for i in items])
    center = (bounds[:, :3].min(axis=0) + bounds[:, 3:].max(axis=0)) / 2
    changes = cache.parent / "chosen"
    if (changes / "delta.json").exists():
        delta = json.loads((changes / "delta.json").read_text())
        diff = json.loads((changes / "changes.json").read_text())
        hidden = {i["id"] for i in diff["suppressed"]} | {diff["changed_wall"]}
        data["definitions"].update(delta["definitions"])
        items.extend(delta["instances"])
    else:
        hidden = set()
    is_movie = stages == "film"
    scene = configure(880 if is_movie else 1550, samples, device)
    scene.render.resolution_y = 762 if is_movie else 1350
    scene.camera.data.clip_end = 500
    cache_mesh = {}
    paints = {}
    objs = []
    for part in items:
        k = part["ref"]
        if k not in cache_mesh:
            folder = changes if k.startswith("added-") else cache
            if not (folder / (k + ".npz")).exists():
                raise ValueError("missing mesh " + k)
            with np.load(folder / (k + ".npz")) as z:
                v = z["v"] * SCALE
                f = z["f"]
            mesh = bpy.data.meshes.new(k)
            mesh.vertices.add(len(v))
            mesh.vertices.foreach_set("co", v.ravel())
            mesh.loops.add(f.size)
            mesh.loops.foreach_set("vertex_index", f.ravel())
            mesh.polygons.add(len(f))
            mesh.polygons.foreach_set("loop_start", np.arange(len(f), dtype=np.int32) * 3)
            mesh.update()
            cache_mesh[k] = mesh
            rgba = data["definitions"][k].get("rgba") or [0.35, 0.42, 0.49, 1.0]
            rgb = tuple(rgba)
            if rgb not in paints:
                m = finish("CAD")
                bsdf = m.node_tree.nodes["Principled BSDF"]
                bsdf.inputs["Base Color"].default_value = (*rgba[:3], 1)
                bsdf.inputs["Alpha"].default_value = rgba[3]
                paints[rgb] = m
            mesh.materials.append(paints[rgb])
        ob = bpy.data.objects.new(part["id"], cache_mesh[k])
        scene.collection.objects.link(ob)
        a = np.array(part["matrix"], dtype=float)
        a[:3, 3] = (a[:3, 3] - center) * SCALE
        ob.matrix_world = Matrix(a)
        objs.append(ob)
    balls = []
    if (changes / "flow.json").exists():
        flow = json.loads((changes / "flow.json").read_text())
        FINISH["gamepiece"] = ("ffbc19", 0.02, 0.57)
        for pos in ["rear-seat", "front-seat"]:
            pt = flow["paths"][pos]["start"]
            bpy.ops.mesh.primitive_uv_sphere_add(
                segments=48,
                ring_count=24,
                radius=flow["ball_mm"] * 0.5 * SCALE,
                location=(Vector(pt) - Vector(center)) * SCALE,
            )
            b = bpy.context.active_object
            b.data.materials.append(finish("gamepiece"))
            balls.append(b)
    output.mkdir(exist_ok=True, parents=True)
    if is_movie:
        from examples.film.mixtape import animate

        return animate(scene, objs, items, balls, center, hidden, output)
    for frame in stages:
        path = output / (frame["name"] + ".png")
        if path.exists():
            continue
        view(scene, center, *frame["camera"])
        scene.camera.location += (Vector(frame.get("target", center)) - Vector(center)) * SCALE
        for ball in balls:
            ball.hide_render = not frame.get("balls", False)
        for o, p in zip(objs, items, strict=True):
            o.hide_render = not any(p["id"].startswith(k) for k in frame.get("show", [""]))
            if frame.get("single"):
                if p["id"] in hidden:
                    o.hide_render = True
            elif p["id"].startswith("added-"):
                o.hide_render = True
            if p["id"] in frame.get("hide", []):
                o.hide_render = True
        scene.render.filepath = str(path.resolve())
        bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cache", type=Path)
    ap.add_argument("output", type=Path)
    ap.add_argument("stages", type=Path)
    ap.add_argument("--device", default="CPU")
    ap.add_argument("--samples", type=int, default=5)
    a = ap.parse_args()
    render(
        a.cache,
        a.output,
        a.samples,
        a.device,
        "film" if str(a.stages) == "film" else json.loads(a.stages.read_text()),
    )
