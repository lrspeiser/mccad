//! Validate a bounded feature graph before any native kernel sees it.
//! The compiled order and transitive fingerprints are stable across map order.
use schemars::JsonSchema;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, BTreeSet};

pub mod formed;
mod mates;
pub use mates::motion_poses;
pub mod sketch;
mod stack;
use formed::{CircularSweep, DraftedExtrusion, Loft, Revolution, SheetBend, SheetFold};
use mates::{Connector, Kinematics, Mate};
use sketch::SketchExtrusion;
use stack::Stack;

type Map<T> = BTreeMap<String, T>;
type Point = [f64; 3];
type Rotation = [Point; 3];

fn identity() -> Rotation {
    [[1., 0., 0.], [0., 1., 0.], [0., 0., 1.]]
}

fn is_identity(r: &Rotation) -> bool {
    *r == identity()
}

fn dot(a: Point, b: Point) -> f64 {
    a.into_iter().zip(b).map(|(x, y)| x * y).sum()
}

fn validate_rotation(r: Rotation) -> Result<(), String> {
    let [a, b, c] = r;
    let cross = [
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    ];
    if r.iter()
        .flatten()
        .any(|v| !v.is_finite() || v.abs() > 1.000000001)
        || r.into_iter().any(|row| (dot(row, row) - 1.).abs() > 1e-10)
        || dot(a, b).abs() > 1e-10
        || cross.iter().zip(c).any(|(x, y)| (x - y).abs() > 1e-10)
    {
        return Err("INVALID_ROTATION: require a right-handed orthonormal matrix".into());
    }
    Ok(())
}

#[derive(Clone, Copy, Debug, Serialize)]
pub struct Pose {
    pub origin: Point,
    pub rotation: Rotation,
}

impl Pose {
    fn place(self, t: Point, r: Rotation) -> Result<Self, String> {
        let origin: Point = std::array::from_fn(|i| self.origin[i] + dot(self.rotation[i], t));
        if origin.iter().any(|x| x.abs() > 5000.000001) {
            return Err("WORLD_ORIGIN_OUT_OF_RANGE".into());
        }
        let rotation = self
            .rotation
            .map(|row| std::array::from_fn(|j| dot(row, [r[0][j], r[1][j], r[2][j]])));
        Ok(Self { origin, rotation })
    }
}

const ROOT: Pose = Pose {
    origin: [0.; 3],
    rotation: [[1., 0., 0.], [0., 1., 0.], [0., 0., 1.]],
};

#[derive(Debug, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Frame {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub parent: Option<String>,
    pub origin: Point,
    /// Proper row-major rotation. Parent point = rotation * local point + origin.
    #[serde(default = "identity", skip_serializing_if = "is_identity")]
    pub rotation: Rotation,
}

#[derive(Debug, Serialize, Deserialize, JsonSchema)]
pub enum Version {
    #[serde(rename = "model.v1")]
    V1,
}

#[derive(Clone, Copy, Debug, Serialize, Deserialize, JsonSchema)]
#[serde(rename_all = "lowercase")]
pub enum Unit {
    Mm,
    Um,
    In,
}

#[derive(Debug, Serialize, Deserialize, JsonSchema)]
#[serde(tag = "op", rename_all = "snake_case", deny_unknown_fields)]
pub enum Feature {
    /// Minimum corner and positive lengths, in the model's units.
    Box {
        origin: Point,
        size: Point,
    },
    /// Origin at the center of the bottom cap. Extrudes along +Z.
    Cylinder {
        origin: Point,
        radius: f64,
        height: f64,
    },
    /// Cylinder with its axis along +Y, for drilling the other face of a tube.
    CylinderY {
        origin: Point,
        radius: f64,
        height: f64,
    },
    /// Simple XY loop in model units, implicitly closed, extruded from z toward +Z.
    Extrude {
        #[schemars(length(min = 3, max = 256))]
        profile: Vec<[f64; 2]>,
        z: f64,
        height: f64,
    },
    /// Simple XZ loop, implicitly closed, extruded from y toward +Y.
    ExtrudeXz {
        #[schemars(length(min = 3, max = 256))]
        profile: Vec<[f64; 2]>,
        y: f64,
        height: f64,
    },
    /// Simple YZ loop, extruded from x toward +X.
    ExtrudeYz {
        #[schemars(length(min = 3, max = 256))]
        profile: Vec<[f64; 2]>,
        x: f64,
        height: f64,
    },
    /// Rectangle constrained to the XY axes, located by its lower-left corner.
    RectangleExtrude {
        origin: Point,
        size: [f64; 2],
        height: f64,
    },
    /// Ordered line and circular-arc profile rebuilt from named constraints.
    SketchExtrude(SketchExtrusion),
    Revolve(Revolution),
    Sweep(CircularSweep),
    Loft(Loft),
    DraftExtrude(DraftedExtrusion),
    SheetBend(SheetBend),
    SheetFold(SheetFold),
    /// Regular polygon centred on the bottom face. Flat normal along +X.
    RegularPrism {
        origin: Point,
        sides: u8,
        across_flats: f64,
        height: f64,
    },
    /// A named sequence of editable operations on a solid.
    FeatureStack(Stack),
    /// Reflect a solid about an offset global plane.
    Mirror {
        source: String,
        plane: MirrorPlane,
        offset: f64,
    },
    Cut {
        stock: String,
        tool: String,
    },
    Fuse {
        left: String,
        right: String,
    },
    Intersect {
        left: String,
        right: String,
    },
}

#[derive(Debug, Serialize, Deserialize, JsonSchema)]
#[serde(rename_all = "lowercase")]
pub enum MirrorPlane {
    Xy,
    Xz,
    Yz,
}

#[derive(Debug, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Part {
    pub body: String,
    pub density_kg_m3: f64,
    #[serde(default, skip_serializing_if = "Map::is_empty")]
    pub connectors: Map<Connector>,
}

#[derive(Debug, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
#[serde(rename_all = "snake_case")]
pub enum Role {
    Product,
    Payload,
    Tooling,
    Surroundings,
    KeepOut,
}

#[derive(Debug, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Occurrence {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub role: Option<Role>,
    pub part: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub frame: Option<String>,
    #[serde(default = "identity", skip_serializing_if = "is_identity")]
    pub rotation: Rotation,
    pub origin: Point,
}

#[derive(Debug, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Model {
    pub version: Version,
    pub unit: Unit,
    #[schemars(extend("maxProperties" = 2048))]
    pub features: Map<Feature>,
    #[schemars(extend("maxProperties" = 256))]
    pub parts: Map<Part>,
    #[schemars(extend("maxProperties" = 1024))]
    pub occurrences: Map<Occurrence>,
    #[serde(default, skip_serializing_if = "Map::is_empty")]
    #[schemars(extend("maxProperties" = 128))]
    pub frames: Map<Frame>,
    #[serde(default, skip_serializing_if = "Map::is_empty")]
    pub mates: Map<Mate>,
}

#[derive(Debug, Serialize)]
pub struct Compiled {
    pub model: Model,
    pub order: Vec<String>,
    pub fingerprints: Map<String>,
    pub placements: Map<Pose>,
    pub frame_poses: Map<Pose>,
    #[serde(skip_serializing_if = "Map::is_empty")]
    pub sketch_points: Map<Map<[f64; 2]>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub kinematics: Option<Kinematics>,
    pub compiler: &'static str,
}

fn length(x: &mut f64, factor: f64, positive: bool) -> Result<(), String> {
    let um = *x * factor;
    if !um.is_finite()
        || um.abs() > 5_000_000.000001
        || (um - um.round()).abs() > 1e-6
        || (positive && um.round() < 1.0)
    {
        return Err(format!(
            "INVALID_LENGTH: {x}, require 1 um grid, +/- 5 m and positive size"
        ));
    }
    *x = (um.round() as i64) as f64 / 1000.;
    Ok(())
}

fn valid_name(name: &str) -> bool {
    name.len() <= 48
        && name.starts_with(|c: char| c.is_ascii_lowercase())
        && name
            .bytes()
            .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == b'_')
}

fn names<T>(items: &Map<T>, limit: usize) -> Result<(), String> {
    if items.is_empty() || items.len() > limit {
        return Err(format!("COUNT_OUT_OF_RANGE: require 1..={limit} entries"));
    }
    for name in items.keys() {
        if !valid_name(name) {
            return Err(format!("INVALID_ID: {name}"));
        }
    }
    Ok(())
}

fn hash(value: impl Serialize) -> String {
    format!(
        "{:x}",
        Sha256::digest(serde_json::to_vec(&value).expect("finite typed values"))
    )
}

// Work in exact integer microns after normalization. Differences are at most
// 10^7, so cross-products fit in i64, even at the coordinate limit.
type Vertex = [i64; 2];

fn orientation(a: Vertex, b: Vertex, c: Vertex) -> i64 {
    (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
}

fn intersects(a: Vertex, b: Vertex, c: Vertex, d: Vertex) -> bool {
    for i in 0..2 {
        if a[i].max(b[i]) < c[i].min(d[i]) || c[i].max(d[i]) < a[i].min(b[i]) {
            return false;
        }
    }
    orientation(a, b, c).signum() * orientation(a, b, d).signum() <= 0
        && orientation(c, d, a).signum() * orientation(c, d, b).signum() <= 0
}

fn profile_loop(points: &mut [[f64; 2]], factor: f64) -> Result<(), String> {
    let n = points.len();
    if !(3..=256).contains(&n) {
        return Err("INVALID_PROFILE_SIZE".into());
    }
    let mut p = Vec::with_capacity(n);
    for point in points {
        for x in point.iter_mut() {
            length(x, factor, false)?;
        }
        p.push(point.map(|v| (v * 1000.).round() as i64));
    }
    for i in 0..n {
        let (a, b, c) = (p[i], p[(i + 1) % n], p[(i + 2) % n]);
        if orientation(a, b, c) == 0 {
            return Err("DEGENERATE_PROFILE: repeated or collinear vertices".into());
        }
        for j in (i + 2)..n {
            if (j + 1) % n != i && intersects(a, b, p[j], p[(j + 1) % n]) {
                return Err("SELF_INTERSECTING_PROFILE".into());
            }
        }
    }
    Ok(())
}

impl Feature {
    fn deps(&self) -> Vec<&str> {
        match self {
            Self::Cut { stock, tool } => vec![stock, tool],
            Self::Fuse { left, right } | Self::Intersect { left, right } => vec![left, right],
            Self::FeatureStack(stack) => stack.deps(),
            Self::Mirror { source, .. } => vec![source],
            _ => vec![],
        }
    }
    fn normalize(&mut self, factor: f64) -> Result<(), String> {
        match self {
            Self::Box { origin, size } => {
                for v in origin {
                    length(v, factor, false)?
                }
                for v in size {
                    length(v, factor, true)?
                }
            }
            Self::CylinderY {
                origin,
                radius,
                height,
            }
            | Self::Cylinder {
                origin,
                radius,
                height,
            } => {
                for v in origin {
                    length(v, factor, false)?
                }
                length(radius, factor, true)?;
                length(height, factor, true)?;
            }
            Self::ExtrudeYz {
                profile,
                x: z,
                height,
            }
            | Self::ExtrudeXz {
                profile,
                y: z,
                height,
            }
            | Self::Extrude { profile, z, height } => {
                profile_loop(profile, factor)?;
                length(z, factor, false)?;
                length(height, factor, true)?;
            }
            Self::RectangleExtrude {
                origin,
                size,
                height,
            } => {
                for v in origin {
                    length(v, factor, false)?;
                }
                for v in size {
                    length(v, factor, true)?;
                }
                length(height, factor, true)?;
            }
            Self::SketchExtrude(sketch) => sketch.normalize(factor)?,
            Self::Revolve(feature) => feature.normalize(factor)?,
            Self::Sweep(feature) => feature.normalize(factor)?,
            Self::Loft(feature) => feature.normalize(factor)?,
            Self::DraftExtrude(feature) => feature.normalize(factor)?,
            Self::SheetBend(feature) => feature.normalize(factor)?,
            Self::SheetFold(feature) => feature.normalize(factor)?,
            Self::FeatureStack(stack) => stack.normalize(factor)?,
            Self::Mirror { offset, .. } => length(offset, factor, false)?,
            Self::RegularPrism {
                origin,
                sides,
                across_flats,
                height,
            } => {
                if !(3..=64).contains(sides) {
                    return Err("INVALID_POLYGON".into());
                }
                for v in origin {
                    length(v, factor, false)?;
                }
                length(across_flats, factor, true)?;
                length(height, factor, true)?;
            }
            _ => {}
        }
        Ok(())
    }
}

fn visit(
    id: &str,
    features: &Map<Feature>,
    active: &mut BTreeSet<String>,
    order: &mut Vec<String>,
    marks: &mut Map<String>,
) -> Result<(), String> {
    let key = format!("feature.{id}");
    if marks.contains_key(&key) {
        return Ok(());
    }
    if !active.insert(id.into()) {
        return Err(format!("CYCLE: {id}"));
    }
    let node = features
        .get(id)
        .ok_or_else(|| format!("UNKNOWN_FEATURE: {id}"))?;
    let mut inputs = Vec::new();
    for dep in node.deps() {
        visit(dep, features, active, order, marks)?;
        inputs.push(marks[&format!("feature.{dep}")].clone());
    }
    marks.insert(key, hash((node, inputs)));
    order.push(id.into());
    active.remove(id);
    Ok(())
}

fn resolve_frame(
    id: &str,
    frames: &Map<Frame>,
    cache: &mut Map<Pose>,
    active: &mut BTreeSet<String>,
    marks: &mut Map<String>,
) -> Result<Pose, String> {
    if let Some(&pose) = cache.get(id) {
        return Ok(pose);
    }
    if !active.insert(id.to_owned()) {
        return Err(format!("FRAME_CYCLE: {id}"));
    }
    let frame = frames
        .get(id)
        .ok_or_else(|| format!("UNKNOWN_FRAME: {id}"))?;
    let (parent, dep) = if let Some(name) = &frame.parent {
        let pose = resolve_frame(name, frames, cache, active, marks)?;
        (pose, Some(&marks[&format!("frame.{name}")]))
    } else {
        (ROOT, None)
    };
    let pose = parent.place(frame.origin, frame.rotation)?;
    marks.insert(format!("frame.{id}"), hash((frame, dep)));
    active.remove(id);
    cache.insert(id.to_string(), pose);
    Ok(pose)
}

pub fn compile(mut model: Model) -> Result<Compiled, String> {
    let blank = model.features.is_empty() && model.parts.is_empty() && model.occurrences.is_empty();
    if !blank {
        names(&model.features, 2048)?;
        names(&model.parts, 256)?;
        names(&model.occurrences, 1024)?;
    }
    let factor = match model.unit {
        Unit::Mm => 1000.,
        Unit::Um => 1.,
        Unit::In => 25400.,
    };
    model.unit = Unit::Mm;
    let mut sketch_points = Map::new();
    for (name, node) in &mut model.features {
        node.normalize(factor).map_err(|e| format!("{name}: {e}"))?;
        if let Feature::SketchExtrude(extrusion) = node {
            let solution = extrusion
                .path
                .solve()
                .map_err(|err| format!("{name}: {err}"))?;
            match solution.points {
                Some(points) => {
                    sketch_points.insert(name.clone(), points);
                }
                None => {
                    let diagnostic =
                        serde_json::to_string(&solution).expect("bounded sketch solution");
                    return Err(format!("SKETCH_UNSOLVED: {name}: {diagnostic}"));
                }
            }
        }
    }
    let mut order = Vec::new();
    let mut marks = Map::new();
    let mut active = BTreeSet::new();
    for (id, part) in &mut model.parts {
        if !part.connectors.is_empty() {
            names(&part.connectors, 32)?;
            for (key, connector) in &mut part.connectors {
                connector
                    .normalize(factor)
                    .map_err(|err| format!("{id}/{key}: {err}"))?;
            }
        }
        if !(0.001..=100_000.).contains(&part.density_kg_m3) {
            return Err(format!("INVALID_DENSITY: {id}"));
        }
        visit(
            &part.body,
            &model.features,
            &mut active,
            &mut order,
            &mut marks,
        )?;
        marks.insert(
            format!("part.{id}"),
            hash((&*part, &marks[&format!("feature.{}", part.body)])),
        );
    }
    if order.len() != model.features.len() {
        return Err("UNUSED_FEATURE".into());
    }
    if !model.frames.is_empty() {
        names(&model.frames, 128)?;
    }
    for (id, frame) in &mut model.frames {
        if model.occurrences.contains_key(id) {
            return Err(format!("DUPLICATE_ASSEMBLY_NAME: {id}"));
        }
        for v in &mut frame.origin {
            length(v, factor, false)?;
        }
        validate_rotation(frame.rotation)?;
    }
    let mut placements = Map::new();
    let mut frame_poses = Map::new();
    let mut used = BTreeSet::new();
    for (id, occ) in &mut model.occurrences {
        for v in &mut occ.origin {
            length(v, factor, false)?
        }
        validate_rotation(occ.rotation)?;
        let base = if let Some(frame) = &occ.frame {
            resolve_frame(
                frame,
                &model.frames,
                &mut frame_poses,
                &mut active,
                &mut marks,
            )?
        } else {
            ROOT
        };
        placements.insert(id.clone(), base.place(occ.origin, occ.rotation)?);
        let parent = marks
            .get(&format!("part.{}", occ.part))
            .ok_or_else(|| format!("UNKNOWN_PART: {}", occ.part))?;
        let key = if let Some(frame) = &occ.frame {
            hash((&occ, parent, &marks[&format!("frame.{frame}")]))
        } else {
            hash((&occ, parent))
        };
        marks.insert(format!("occurrence.{id}"), key);
        used.insert(&occ.part);
    }
    if frame_poses.len() != model.frames.len() {
        return Err("UNUSED_FRAME".into());
    }
    if used.len() != model.parts.len() {
        return Err("UNUSED_PART".into());
    }
    let kinematics = if model.mates.is_empty() {
        None
    } else {
        mates::normalize(&mut model.mates, factor)?;
        let report = mates::solve(&model, &model.mates, &mut placements, &frame_poses)?;
        for name in &report.drivers {
            let mate = &model.mates[name];
            let child = format!("occurrence.{}", mate.child.occurrence);
            let parent = format!("occurrence.{}", mate.parent.occurrence);
            let fingerprint = hash((&marks[&child], &marks[&parent], mate));
            marks.insert(child, fingerprint);
        }
        for (name, mate) in &model.mates {
            let parent = format!("occurrence.{}", mate.parent.occurrence);
            let child = format!("occurrence.{}", mate.child.occurrence);
            marks.insert(
                format!("mate.{name}"),
                hash((mate, &marks[&parent], &marks[&child])),
            );
        }
        Some(report)
    };
    Ok(Compiled {
        model,
        order,
        fingerprints: marks,
        placements,
        frame_poses,
        sketch_points,
        kinematics,
        compiler: env!("CARGO_PKG_VERSION"),
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::{Value, json};

    #[test]
    fn blank_project_requires_no_phantom_geometry() {
        let mut model = json!({
            "version": "model.v1", "unit": "mm",
            "features": {}, "parts": {}, "occurrences": {}
        });
        let blank = check(model.clone()).unwrap();
        assert!(blank.order.is_empty() && blank.placements.is_empty());
        model["features"] = fixture()["features"].clone();
        assert!(check(model).is_err());
    }

    #[test]
    fn simple_extrusion_in_microns() {
        let mut v = fixture();
        v["features"]["base"] = json!({"op":"extrude","z":0,"height":25400,
            "profile":[[0,0],[25400,0],[13000,17000],[0,25400]]});
        v["unit"] = json!("um");
        v["features"]["hole"] =
            json!({"op":"cylinder","origin":[10000,10000,0],"radius":2000,"height":30000});
        let model = serde_json::to_value(check(v).unwrap().model).unwrap();
        assert_eq!(model["features"]["base"]["profile"][1][0], 25.4);
    }

    #[test]
    fn reject_bad_profiles() {
        for profile in [
            json!([[0, 0], [10, 10], [0, 10], [10, 0]]),
            json!([[0, 0], [10, 0], [10, 10], [5, 0], [0, 10]]),
            json!([[0, 0], [1, 0], [1, 0], [0, 1]]),
            json!([[0, 0], [1, 0], [2, 0]]),
            json!([[0, 0], [1, 1]]),
        ] {
            let mut v = fixture();
            v["features"]["base"] = json!({"op":"extrude","profile":profile,"z":0,"height":1});
            assert!(check(v).is_err());
        }
    }

    fn fixture() -> Value {
        json!({"version":"model.v1","unit":"mm",
            "features":{"base":{"op":"box","origin":[0,0,0],"size":[25.4,25.4,25.4]},
            "hole":{"op":"cylinder","origin":[10,10,0],"radius":2,"height":30},
            "final":{"op":"cut","stock":"base","tool":"hole"}},
            "parts":{"block":{"body":"final","density_kg_m3":2600}},
            "occurrences":{"one":{"part":"block","origin":[0,0,0]}}})
    }
    fn check(v: Value) -> Result<Compiled, String> {
        compile(serde_json::from_value(v).unwrap())
    }
    #[test]
    fn occurrence_limit_covers_complete_mounted_assemblies() {
        let mut v = fixture();
        for i in 1..1024 {
            v["occurrences"][format!("copy_{i}")] = v["occurrences"]["one"].clone();
        }
        assert_eq!(check(v.clone()).unwrap().placements.len(), 1024);
        v["occurrences"]["one_more"] = v["occurrences"]["one"].clone();
        assert!(check(v).is_err());
    }
    #[test]
    fn dirty_propagates() {
        let first = check(fixture()).unwrap();
        assert_eq!(first.order, ["base", "hole", "final"]);
        let mut v = fixture();
        v["features"]["hole"]["radius"] = json!(3);
        let next = check(v).unwrap();
        assert_eq!(
            first.fingerprints["feature.base"],
            next.fingerprints["feature.base"]
        );
        for k in [
            "feature.hole",
            "feature.final",
            "part.block",
            "occurrence.one",
        ] {
            assert_ne!(first.fingerprints[k], next.fingerprints[k])
        }
    }
    #[test]
    fn canonical_units() {
        let mut other = fixture();
        other["unit"] = json!("in");
        other["features"]["base"]["size"] = json!([1, 1, 1]);
        other["features"]["hole"]["origin"] = json!([0, 0, 0]);
        assert_eq!(
            check(fixture()).unwrap().fingerprints["feature.base"],
            check(other).unwrap().fingerprints["feature.base"]
        );
    }
    #[test]
    fn reject_cycle_and_dangling_ref() {
        for (dep, reason) in [("final", "CYCLE"), ("lost", "UNKNOWN_FEATURE")] {
            let mut v = fixture();
            v["features"]["final"]["stock"] = json!(dep);
            assert!(check(v).unwrap_err().contains(reason));
        }
    }
    #[test]
    fn reject_off_grid_and_negative() {
        for radius in [0., -1., 0.0005, 5001.] {
            let mut v = fixture();
            v["features"]["hole"]["radius"] = json!(radius);
            assert!(check(v).unwrap_err().contains("INVALID_LENGTH"))
        }
    }

    #[test]
    fn nested_pose_and_parent_invalidation() {
        let mut v = fixture();
        v["frames"] = json!({"parent":{"origin":[10,20,30],"rotation":[[0,-1,0],[1,0,0],[0,0,1]]},"child":{"origin":[1,2,3],"parent":"parent"}});
        v["occurrences"]["one"]["frame"] = json!("child");
        v["occurrences"]["one"]["origin"] = json!([1, 0, 1]);
        let a = check(v.clone()).unwrap();
        assert_eq!(a.placements["one"].origin, [8., 22., 34.]);
        v["frames"]["parent"]["origin"] = json!([9, 20, 30]);
        let b = check(v).unwrap();
        for key in ["frame.parent", "frame.child", "occurrence.one"] {
            assert_ne!(a.fingerprints[key], b.fingerprints[key])
        }
        assert_eq!(a.fingerprints["part.block"], b.fingerprints["part.block"]);
    }

    #[test]
    fn reject_bad_frames() {
        let mut v = fixture();
        v["frames"] = json!({"a":{"origin":[0,0,0],"parent":"a"}});
        v["occurrences"]["one"]["frame"] = json!("a");
        assert!(check(v.clone()).unwrap_err().contains("FRAME_CYCLE"));
        v["frames"]["a"]["parent"] = json!("missing");
        assert!(check(v.clone()).unwrap_err().contains("UNKNOWN_FRAME"));
        v["frames"]["a"]["parent"] = json!(null);
        for bad in [
            json!([[1, 0, 0], [0, 1, 0], [0, 0, -1]]),
            json!([[1, 0, 0], [1, 0, 0], [0, 0, 1]]),
        ] {
            v["occurrences"]["one"]["rotation"] = bad;
            assert!(check(v.clone()).unwrap_err().contains("INVALID_ROTATION"));
        }
    }
}
