use crate::{Map, Vertex, length, names, orientation, valid_name};
use schemars::JsonSchema;
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, BTreeSet, VecDeque};

#[derive(Debug, Serialize, Deserialize, JsonSchema)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
pub enum Segment {
    Line {
        start: String,
        end: String,
    },
    Arc {
        start: String,
        via: String,
        end: String,
    },
}

impl Segment {
    fn endpoints(&self) -> (&str, &str) {
        match self {
            Self::Line { start, end } | Self::Arc { start, end, .. } => (start, end),
        }
    }
}

#[derive(Debug, Serialize, Deserialize, JsonSchema)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
pub enum Constraint {
    X {
        point: String,
        value: f64,
    },
    Y {
        point: String,
        value: f64,
    },
    Dx {
        first: String,
        second: String,
        value: f64,
    },
    Dy {
        first: String,
        second: String,
        value: f64,
    },
    Horizontal {
        first: String,
        second: String,
    },
    Vertical {
        first: String,
        second: String,
    },
    Coincident {
        first: String,
        second: String,
    },
}

#[derive(Debug, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Sketch {
    /// Include endpoint, arc control and optional construction point IDs.
    #[schemars(length(min = 2, max = 64))]
    points: Vec<String>,
    /// One ordered closed loop. An arc goes from start to end through via.
    #[schemars(length(min = 2, max = 64))]
    segments: Vec<Segment>,
    /// Named signed offsets and geometric equalities. Axes are in the sketch plane.
    constraints: Map<Constraint>,
}

#[derive(Debug, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct SketchExtrusion {
    pub path: Sketch,
    pub z: f64,
    pub height: f64,
}

type Coordinates = Map<[f64; 2]>;

#[derive(Serialize)]
pub struct Freedom<'a> {
    point: &'a str,
    axis: &'static str,
}

#[derive(Serialize)]
pub struct Conflict<'a> {
    constraints: BTreeSet<&'a str>,
    actual_mm: f64,
    required_mm: f64,
}

#[derive(Serialize)]
pub struct Solution<'a> {
    status: &'static str,
    degrees_of_freedom: usize,
    free_dimensions: Vec<Freedom<'a>>,
    conflicts: Vec<Conflict<'a>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub points: Option<Coordinates>,
}

fn um(mm: f64) -> i64 {
    (mm * 1000.).round() as i64
}

fn mm(um: i64) -> f64 {
    um as f64 / 1000.
}

impl SketchExtrusion {
    pub fn normalize(&mut self, factor: f64) -> Result<(), String> {
        length(&mut self.z, factor, false)?;
        length(&mut self.height, factor, true)?;
        self.path.normalize(factor)
    }
}

impl Sketch {
    fn normalize(&mut self, factor: f64) -> Result<(), String> {
        if !(2..=64).contains(&self.points.len()) || !(2..=64).contains(&self.segments.len()) {
            return Err("SKETCH_COUNT: require 2..=64 points and segments".into());
        }
        self.points.sort();
        if self.points.iter().any(|id| !valid_name(id)) {
            return Err("SKETCH_POINT_ID: require a valid lower-case identifier".into());
        }
        if self.points.windows(2).any(|pair| pair[0] == pair[1]) {
            return Err("SKETCH_POINT_ID: duplicate point".into());
        }
        if !self.constraints.is_empty() {
            names(&self.constraints, 256)?;
        }
        for item in self.constraints.values_mut() {
            match item {
                Constraint::X { value, .. }
                | Constraint::Y { value, .. }
                | Constraint::Dx { value, .. }
                | Constraint::Dy { value, .. } => length(value, factor, false)?,
                _ => {}
            }
        }
        for (segment, next) in self
            .segments
            .iter()
            .zip(self.segments.iter().cycle().skip(1))
        {
            let (start, end) = segment.endpoints();
            self.check_point(start)?;
            self.check_point(end)?;
            if start == end || end != next.endpoints().0 {
                return Err(format!(
                    "SKETCH_LOOP: {start} to {end} does not join the next segment"
                ));
            }
            if let Segment::Arc { via, .. } = segment {
                self.check_point(via)?;
            }
        }
        Ok(())
    }

    fn check_point(&self, id: &str) -> Result<usize, String> {
        self.points
            .binary_search_by(|point| point.as_str().cmp(id))
            .map_err(|_| format!("SKETCH_UNKNOWN_POINT: {id}"))
    }

    pub fn solve(&self) -> Result<Solution<'_>, String> {
        // Node zero is the absolute datum. Other nodes are point/axis coordinates.
        let x = |id: &str| self.check_point(id).map(|index| 2 * index + 1);
        let y = |id: &str| x(id).map(|node| node + 1);
        let mut graph = Relations::new(self.points.len() * 2 + 1);
        for (id, constraint) in &self.constraints {
            match constraint {
                Constraint::X { point, value } => graph.link(0, x(point)?, um(*value), id),
                Constraint::Y { point, value } => graph.link(0, y(point)?, um(*value), id),
                Constraint::Dx {
                    first,
                    second,
                    value,
                } => graph.link(x(first)?, x(second)?, um(*value), id),
                Constraint::Dy {
                    first,
                    second,
                    value,
                } => graph.link(y(first)?, y(second)?, um(*value), id),
                Constraint::Horizontal { first, second } => {
                    graph.link(y(first)?, y(second)?, 0, id)
                }
                Constraint::Vertical { first, second } => graph.link(x(first)?, x(second)?, 0, id),
                Constraint::Coincident { first, second } => {
                    graph.link(x(first)?, x(second)?, 0, id);
                    graph.link(y(first)?, y(second)?, 0, id);
                }
            }
        }
        let rooted = graph.component(0, None);
        let mut visited: BTreeSet<_> = rooted.keys().copied().collect();
        let mut free = Vec::new();
        for (index, point) in self.points.iter().enumerate() {
            for (axis, name) in ["x", "y"].into_iter().enumerate() {
                let node = index * 2 + axis + 1;
                if !visited.contains(&node) {
                    visited.extend(graph.component(node, None).into_keys());
                    free.push(Freedom { point, axis: name });
                }
            }
        }
        let status = if !graph.conflicts.is_empty() {
            "inconsistent"
        } else if free.is_empty() {
            "solved"
        } else {
            "underconstrained"
        };
        let points = if status == "solved" {
            let positions: Map<Vertex> = self
                .points
                .iter()
                .enumerate()
                .map(|(index, name)| {
                    (
                        name.clone(),
                        [rooted[&(index * 2 + 1)].0, rooted[&(index * 2 + 2)].0],
                    )
                })
                .collect();
            self.validate_positions(&positions)?;
            Some(
                positions
                    .into_iter()
                    .map(|(name, point)| (name, point.map(mm)))
                    .collect(),
            )
        } else {
            None
        };
        Ok(Solution {
            status,
            degrees_of_freedom: free.len(),
            free_dimensions: free,
            conflicts: graph.conflicts,
            points,
        })
    }

    fn validate_positions(&self, points: &Map<Vertex>) -> Result<(), String> {
        if points.values().flatten().any(|v| v.abs() > 5_000_000) {
            return Err("SKETCH_RANGE: solved point outside +/- 5 m".into());
        }
        for segment in &self.segments {
            let (start, end) = segment.endpoints();
            if points[start] == points[end] {
                return Err(format!("SKETCH_COLLAPSED: {start} to {end}"));
            }
            if let Segment::Arc { via, .. } = segment
                && orientation(points[start], points[via], points[end]) == 0
            {
                return Err(format!("SKETCH_COLLINEAR_ARC: {start}, {via}, {end}"));
            }
        }
        Ok(())
    }
}

type Witness<'a> = (i64, Vec<&'a str>);

struct Relations<'a> {
    edges: Vec<Vec<(usize, i64, &'a str)>>,
    conflicts: Vec<Conflict<'a>>,
}

impl<'a> Relations<'a> {
    fn new(count: usize) -> Self {
        Self {
            edges: vec![Vec::new(); count],
            conflicts: Vec::new(),
        }
    }

    fn component(&self, source: usize, until: Option<usize>) -> BTreeMap<usize, Witness<'a>> {
        let mut explored = BTreeMap::from([(source, (0, vec![]))]);
        let mut queue = VecDeque::from([source]);
        while let Some(node) = queue.pop_front() {
            if Some(node) == until {
                break;
            }
            for &(next, delta, label) in &self.edges[node] {
                if !explored.contains_key(&next) {
                    let (offset, path) = &explored[&node];
                    let mut witness = path.clone();
                    witness.push(label);
                    explored.insert(next, (offset + delta, witness));
                    queue.push_back(next);
                }
            }
        }
        explored
    }

    fn link(&mut self, a: usize, b: usize, delta: i64, label: &'a str) {
        if let Some((actual, path)) = self.component(a, Some(b)).remove(&b) {
            if actual != delta {
                self.conflicts.push(Conflict {
                    constraints: path.into_iter().chain([label]).collect(),
                    actual_mm: mm(actual),
                    required_mm: mm(delta),
                });
            }
        } else {
            self.edges[a].push((b, delta, label));
            self.edges[b].push((a, -delta, label));
        }
    }
}
