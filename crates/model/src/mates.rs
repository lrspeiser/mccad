use crate::{
    Map, Model, Point, Pose, ROOT, Rotation, dot, identity, is_identity, length, names,
    validate_rotation,
};
use schemars::JsonSchema;
use serde::{Deserialize, Serialize};
use std::collections::BTreeSet;

#[derive(Debug, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Connector {
    pub origin: Point,
    #[serde(default = "identity", skip_serializing_if = "is_identity")]
    pub rotation: Rotation,
}

impl Connector {
    pub fn normalize(&mut self, factor: f64) -> Result<(), String> {
        for value in &mut self.origin {
            length(value, factor, false)?;
        }
        validate_rotation(self.rotation)
    }

    fn pose(&self) -> Pose {
        Pose {
            origin: self.origin,
            rotation: self.rotation,
        }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Endpoint {
    pub occurrence: String,
    pub connector: String,
}

#[derive(Clone, Copy, Debug, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Coordinate {
    pub value: f64,
    /// Optional inclusive bounds in the same units as value.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub limits: Option<[f64; 2]>,
}

impl Coordinate {
    fn normalize(&mut self, factor: f64, angular: bool) -> Result<(), String> {
        fn units(value: &mut f64, factor: f64, angular: bool) -> Result<(), String> {
            if angular {
                if !value.is_finite() || value.abs() > 360. {
                    return Err("ANGLE_RANGE: require angles between -360 and 360 degrees".into());
                }
                return Ok(());
            }
            length(value, factor, false)
        }
        units(&mut self.value, factor, angular)?;
        if let Some([lo, hi]) = &mut self.limits {
            units(lo, factor, angular)?;
            units(hi, factor, angular)?;
            if *lo >= *hi || self.value < *lo || self.value > *hi {
                return Err(
                    "JOINT_LIMIT: require increasing limits containing the position".into(),
                );
            }
        }
        Ok(())
    }
}

#[derive(Clone, Debug, Serialize, Deserialize, JsonSchema)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
pub enum Joint {
    Fixed,
    Hinge {
        angle: Coordinate,
    },
    Slider {
        axial: Coordinate,
    },
    Concentric {
        angle: Coordinate,
        axial: Coordinate,
    },
    Planar {
        x: Coordinate,
        y: Coordinate,
        angle: Coordinate,
    },
}

impl Joint {
    fn normalize(&mut self, factor: f64) -> Result<(), String> {
        match self {
            Self::Fixed => (),
            Self::Hinge { angle } => angle.normalize(factor, true)?,
            Self::Slider { axial } => axial.normalize(factor, false)?,
            Self::Concentric { angle, axial } => {
                angle.normalize(factor, true)?;
                axial.normalize(factor, false)?;
            }
            Self::Planar { x, y, angle } => {
                x.normalize(factor, false)?;
                y.normalize(factor, false)?;
                angle.normalize(factor, true)?;
            }
        }
        Ok(())
    }

    fn coordinates(&self) -> Vec<(&'static str, Coordinate, &'static str)> {
        match self {
            Self::Fixed => vec![],
            Self::Hinge { angle } => vec![("angle", *angle, "deg")],
            Self::Slider { axial } => vec![("axial", *axial, "mm")],
            Self::Concentric { angle, axial } => {
                vec![("angle", *angle, "deg"), ("axial", *axial, "mm")]
            }
            Self::Planar { x, y, angle } => {
                vec![("x", *x, "mm"), ("y", *y, "mm"), ("angle", *angle, "deg")]
            }
        }
    }

    fn set_coordinate(&mut self, axis: &str, value: f64) -> Result<(), String> {
        let coordinate = match (self, axis) {
            (
                Self::Hinge { angle } | Self::Concentric { angle, .. } | Self::Planar { angle, .. },
                "angle",
            ) => angle,
            (Self::Slider { axial } | Self::Concentric { axial, .. }, "axial") => axial,
            (Self::Planar { x, .. }, "x") => x,
            (Self::Planar { y, .. }, "y") => y,
            _ => return Err(format!("MOTION_AXIS: {axis}")),
        };
        let limit = if axis == "angle" { 360. } else { 5000. };
        let [lo, hi] = coordinate.limits.unwrap_or([-limit, limit]);
        if !(lo..=hi).contains(&value) {
            return Err(format!(
                "JOINT_LIMIT: {axis} at {value} outside [{lo}, {hi}]"
            ));
        }
        // Interpolated positions must stay continuous at sub-micron increments.
        coordinate.value = value;
        Ok(())
    }

    fn pose(&self) -> Pose {
        let (origin, angle) = match self {
            Self::Fixed => ([0.; 3], 0.),
            Self::Hinge { angle } => ([0.; 3], angle.value),
            Self::Slider { axial } => ([0., 0., axial.value], 0.),
            Self::Concentric { angle, axial } => ([0., 0., axial.value], angle.value),
            Self::Planar { x, y, angle } => ([x.value, y.value, 0.], angle.value),
        };
        let (s, c) = angle.to_radians().sin_cos();
        Pose {
            origin,
            rotation: [[c, -s, 0.], [s, c, 0.], [0., 0., 1.]],
        }
    }

    fn kind(&self) -> &'static str {
        match self {
            Self::Fixed => "fixed",
            Self::Hinge { .. } => "hinge",
            Self::Slider { .. } => "slider",
            Self::Concentric { .. } => "concentric",
            Self::Planar { .. } => "planar",
        }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Mate {
    pub parent: Endpoint,
    pub child: Endpoint,
    pub joint: Joint,
    /// Verify a fixed mate at the current configuration without driving a pose.
    #[serde(default)]
    pub check_only: bool,
}

pub fn normalize(mates: &mut Map<Mate>, factor: f64) -> Result<(), String> {
    names(mates, 128)?;
    for (name, mate) in mates {
        mate.joint
            .normalize(factor)
            .map_err(|e| format!("MATE {name}: {e}"))?;
        if mate.parent.occurrence == mate.child.occurrence {
            return Err(format!(
                "MATE_SELF: {name} connects an occurrence to itself"
            ));
        }
        if mate.check_only && !matches!(mate.joint, Joint::Fixed) {
            return Err(format!("MATE_CHECK_KIND: {name} requires a fixed joint"));
        }
    }
    Ok(())
}

#[derive(Debug, Serialize)]
struct MotionCoordinate {
    axis: &'static str,
    unit: &'static str,
    #[serde(flatten)]
    coordinate: Coordinate,
}

#[derive(Debug, Serialize)]
struct JointReport {
    kind: &'static str,
    parent: String,
    child: String,
    check_only: bool,
    pivot_mm: Point,
    axis_world: Point,
    coordinates: Vec<MotionCoordinate>,
}

#[derive(Debug, Serialize)]
pub struct Kinematics {
    pub local_poses: Map<Pose>,
    pub degrees_of_freedom: usize,
    pub anchors: Vec<String>,
    joints: Map<JointReport>,
    #[serde(skip)]
    pub drivers: Vec<String>,
}

fn connector(model: &Model, endpoint: &Endpoint, mate: &str) -> Result<Pose, String> {
    let occurrence = model
        .occurrences
        .get(&endpoint.occurrence)
        .ok_or_else(|| format!("MATE_OCCURRENCE: {mate}: {}", endpoint.occurrence))?;
    model.parts[&occurrence.part]
        .connectors
        .get(&endpoint.connector)
        .map(Connector::pose)
        .ok_or_else(|| {
            format!(
                "MATE_CONNECTOR: {mate}: {}/{}",
                endpoint.occurrence, endpoint.connector
            )
        })
}

fn transpose(matrix: Rotation) -> Rotation {
    std::array::from_fn(|i| std::array::from_fn(|j| matrix[j][i]))
}

fn inverse(pose: Pose) -> Pose {
    let rotation = transpose(pose.rotation);
    Pose {
        origin: rotation.map(|axis| -dot(axis, pose.origin)),
        rotation,
    }
}

fn local(world: Pose, frame: Pose) -> Pose {
    let inv = transpose(frame.rotation);
    let delta = std::array::from_fn(|i| world.origin[i] - frame.origin[i]);
    Pose {
        origin: inv.map(|direction| dot(direction, delta)),
        rotation: inv
            .map(|row| std::array::from_fn(|j| dot(row, world.rotation.map(|basis| basis[j])))),
    }
}

struct Solver<'a> {
    model: &'a Model,
    mates: &'a Map<Mate>,
    poses: &'a mut Map<Pose>,
    drivers: Map<&'a str>,
    active: BTreeSet<String>,
    done: BTreeSet<String>,
    applied: Vec<String>,
}

impl Solver<'_> {
    fn visit(&mut self, target: &str) -> Result<Pose, String> {
        if self.done.contains(target) || !self.drivers.contains_key(target) {
            return Ok(self.poses[target]);
        }
        let key = self.drivers[target];
        if !self.active.insert(target.into()) {
            return Err(format!("MATE_CYCLE: {key} returns to {target}"));
        }
        let mate = &self.mates[key];
        let parent = self.visit(&mate.parent.occurrence)?;
        let input = connector(self.model, &mate.parent, key)?;
        let relative = mate.joint.pose();
        let end = inverse(connector(self.model, &mate.child, key)?);
        let world = parent
            .place(input.origin, input.rotation)?
            .place(relative.origin, relative.rotation)?
            .place(end.origin, end.rotation)?;
        self.poses.insert(target.into(), world);
        self.done.insert(target.into());
        self.active.remove(target);
        self.applied.push(key.into());
        Ok(world)
    }
}

pub fn solve(
    model: &Model,
    mates: &Map<Mate>,
    poses: &mut Map<Pose>,
    frames: &Map<Pose>,
) -> Result<Kinematics, String> {
    let mut drivers = Map::new();
    for (key, mate) in mates {
        connector(model, &mate.parent, key)?;
        connector(model, &mate.child, key)?;
        if !mate.check_only
            && let Some(first) = drivers.insert(mate.child.occurrence.clone(), key.as_str())
        {
            return Err(format!(
                "MATE_MULTIPLE_DRIVERS: {} via {first} and {key}",
                mate.child.occurrence
            ));
        }
    }
    let mut solver = Solver {
        model,
        mates,
        poses,
        drivers,
        active: BTreeSet::new(),
        done: BTreeSet::new(),
        applied: vec![],
    };
    let mut locals = Map::new();
    let mut anchors = Vec::new();
    for (name, occurrence) in &model.occurrences {
        if solver.drivers.contains_key(name) {
            let world = solver.visit(name)?;
            let frame = occurrence.frame.as_ref().map_or(ROOT, |id| frames[id]);
            locals.insert(name.clone(), local(world, frame));
        } else {
            anchors.push(name.clone());
        }
    }
    let mut degrees_of_freedom = 0;
    let mut joints = Map::new();
    for (name, mate) in mates {
        let datum = connector(model, &mate.parent, name)?;
        let pivot = solver.poses[&mate.parent.occurrence].place(datum.origin, datum.rotation)?;
        if mate.check_only {
            let end = connector(model, &mate.child, name)?;
            let point = solver.poses[&mate.child.occurrence].place(end.origin, end.rotation)?;
            let delta: Point = std::array::from_fn(|i| point.origin[i] - pivot.origin[i]);
            let distance = dot(delta, delta).sqrt();
            let rotation = point
                .rotation
                .iter()
                .flatten()
                .zip(pivot.rotation.iter().flatten())
                .map(|(a, b)| (a - b).abs())
                .fold(0., f64::max);
            if distance > 1e-6 || rotation > 1e-8 {
                return Err(format!(
                    "MATE_CONTRADICTION: {name}: separation {distance:.9} mm, rotation residual {rotation:.9}"
                ));
            }
        }
        let coordinates: Vec<_> = mate
            .joint
            .coordinates()
            .into_iter()
            .map(|(axis, coordinate, unit)| MotionCoordinate {
                axis,
                unit,
                coordinate,
            })
            .collect();
        degrees_of_freedom += coordinates.len();
        joints.insert(
            name.clone(),
            JointReport {
                kind: mate.joint.kind(),
                parent: mate.parent.occurrence.clone(),
                child: mate.child.occurrence.clone(),
                check_only: mate.check_only,
                pivot_mm: pivot.origin,
                axis_world: pivot.rotation.map(|row| row[2]),
                coordinates,
            },
        );
    }
    Ok(Kinematics {
        local_poses: locals,
        degrees_of_freedom,
        anchors,
        joints,
        drivers: solver.applied,
    })
}

/// Return native world poses for a continuous coordinate sample on a compiled assembly.
pub fn motion_poses(
    compiled: &crate::Compiled,
    coordinates: Map<Map<f64>>,
) -> Result<Map<Pose>, String> {
    let mut mates = compiled.model.mates.clone();
    for (name, axes) in coordinates {
        let mate = mates
            .get_mut(&name)
            .ok_or_else(|| format!("MOTION_MATE: {name}"))?;
        for (axis, value) in axes {
            mate.joint
                .set_coordinate(&axis, value)
                .map_err(|error| format!("{name}: {error}"))?;
        }
    }
    // Only anchored poses are consumed from the original placements. Driven poses
    // undergo the same traversal as ordinary compilation.
    let mut poses = compiled.placements.clone();
    solve(&compiled.model, &mates, &mut poses, &compiled.frame_poses)?;
    Ok(poses)
}
