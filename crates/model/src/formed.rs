//! Analytic feature inputs with unit-normalized geometry and bounded profiles.
use crate::{Point, length, orientation, profile_loop};
use schemars::JsonSchema;
use serde::{Deserialize, Serialize};

fn point(values: &mut [f64], factor: f64) -> Result<(), String> {
    for value in values {
        length(value, factor, false)?;
    }
    Ok(())
}

fn degrees(value: &mut f64, low: f64, high: f64) -> Result<(), String> {
    let millidegrees = *value * 1000.;
    if !(*value >= low && *value <= high) || (millidegrees - millidegrees.round()).abs() > 1e-7 {
        return Err(format!(
            "INVALID_ANGLE: require {low}..={high} degrees on a 0.001 degree grid"
        ));
    }
    *value = millidegrees.round() / 1000.;
    Ok(())
}

#[derive(Debug, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Revolution {
    pub origin: Point,
    /// Ordered radius and height pairs in the local XZ plane.
    #[schemars(length(min = 3, max = 256))]
    profile: Vec<[f64; 2]>,
    angle_deg: f64,
}

impl Revolution {
    pub(crate) fn normalize(&mut self, factor: f64) -> Result<(), String> {
        point(&mut self.origin, factor)?;
        profile_loop(&mut self.profile, factor)?;
        if self.profile.iter().any(|p| p[0] < 0.) {
            return Err("REVOLVE_RADIUS: the section must stay on one side of the Z axis".into());
        }
        degrees(&mut self.angle_deg, 0.001, 360.)
    }
}

#[derive(Debug, Serialize, Deserialize, JsonSchema)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
pub enum SweepSegment {
    Line { end: Point },
    Arc { via: Point, end: Point },
}

#[derive(Debug, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct CircularSweep {
    start: Point,
    #[schemars(length(min = 1, max = 32))]
    path: Vec<SweepSegment>,
    radius: f64,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    inner_radius: Option<f64>,
}

impl CircularSweep {
    pub(crate) fn normalize(&mut self, factor: f64) -> Result<(), String> {
        point(&mut self.start, factor)?;
        length(&mut self.radius, factor, true)?;
        if let Some(inner) = &mut self.inner_radius {
            length(inner, factor, true)?;
            if self.radius - *inner < 0.001 - 1e-9 {
                return Err("SWEEP_WALL: require at least 1 um between the radii".into());
            }
        }
        if !(1..=32).contains(&self.path.len()) {
            return Err("SWEEP_PATH_COUNT: require 1..=32 segments".into());
        }
        let mut start = self.start;
        for segment in &mut self.path {
            let end = match segment {
                SweepSegment::Line { end } => {
                    point(end, factor)?;
                    *end
                }
                SweepSegment::Arc { via, end } => {
                    point(via, factor)?;
                    point(end, factor)?;
                    let grid = |p: Point| p.map(|v| (v * 1000.).round() as i64);
                    let [a, b, c] = [grid(start), grid(*via), grid(*end)];
                    if (0..3).all(|i| {
                        let j = (i + 1) % 3;
                        orientation([a[i], a[j]], [b[i], b[j]], [c[i], c[j]]) == 0
                    }) {
                        return Err("SWEEP_ARC: require three non-collinear points".into());
                    }
                    *end
                }
            };
            if start == end {
                return Err("SWEEP_SEGMENT: repeated endpoints".into());
            }
            start = end;
        }
        if start == self.start {
            return Err("SWEEP_PATH: the circular sweep needs distinct path endpoints".into());
        }
        Ok(())
    }
}

#[derive(Debug, Serialize, Deserialize, JsonSchema)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
pub enum LoftSection {
    Circle {
        z: f64,
        center: [f64; 2],
        radius: f64,
    },
    Polygon {
        z: f64,
        #[schemars(length(min = 3, max = 64))]
        profile: Vec<[f64; 2]>,
    },
}

#[derive(Debug, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Loft {
    /// Increasing heights in parallel XY planes, with matching polygon vertex order.
    #[schemars(length(min = 2, max = 12))]
    sections: Vec<LoftSection>,
    ruled: bool,
}

impl Loft {
    pub(crate) fn normalize(&mut self, factor: f64) -> Result<(), String> {
        if !(2..=12).contains(&self.sections.len()) {
            return Err("LOFT_SECTIONS: require 2..=12 sections".into());
        }
        let mut previous = None;
        let mut profile_type = None;
        for section in &mut self.sections {
            let (z, polygon) = match section {
                LoftSection::Circle { z, center, radius } => {
                    point(center, factor)?;
                    length(radius, factor, true)?;
                    (z, (0, false))
                }
                LoftSection::Polygon { z, profile } => {
                    if profile.len() > 64 {
                        return Err("LOFT_PROFILE_SIZE: at most 64 vertices per section".into());
                    }
                    profile_loop(profile, factor)?;
                    let area_twice: f64 = profile
                        .iter()
                        .zip(profile.iter().cycle().skip(1))
                        .map(|(a, b)| a[0] * b[1] - a[1] * b[0])
                        .sum();
                    (z, (profile.len(), area_twice > 0.))
                }
            };
            length(z, factor, false)?;
            if previous.is_some_and(|height| *z <= height) {
                return Err("LOFT_ORDER: section Z values must increase".into());
            }
            if profile_type.is_some_and(|first| first != polygon) {
                return Err(
                    "LOFT_CORRESPONDENCE: require circles or matching polygon counts and winding"
                        .into(),
                );
            }
            profile_type = Some(polygon);
            previous = Some(*z);
        }
        Ok(())
    }
}

#[derive(Debug, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct DraftedExtrusion {
    #[schemars(length(min = 3, max = 256))]
    profile: Vec<[f64; 2]>,
    z: f64,
    height: f64,
    /// A positive draft narrows toward the top cap.
    taper_deg: f64,
}

impl DraftedExtrusion {
    pub(crate) fn normalize(&mut self, factor: f64) -> Result<(), String> {
        profile_loop(&mut self.profile, factor)?;
        length(&mut self.z, factor, false)?;
        length(&mut self.height, factor, true)?;
        degrees(&mut self.taper_deg, -45., 45.)
    }
}

#[derive(Debug, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct SheetBend {
    width: f64,
    thickness: f64,
    inside_radius: f64,
    /// Straight lengths from the flange ends to the bend tangency points.
    first_flange: f64,
    second_flange: f64,
    angle_deg: f64,
    /// Neutral-axis depth divided by sheet thickness, supplied by the designer.
    k_factor: f64,
}

impl SheetBend {
    pub(crate) fn normalize(&mut self, factor: f64) -> Result<(), String> {
        for value in [
            &mut self.width,
            &mut self.thickness,
            &mut self.inside_radius,
            &mut self.first_flange,
            &mut self.second_flange,
        ] {
            length(value, factor, true)?;
        }
        if !(0. ..=0.5).contains(&self.k_factor) {
            return Err("SHEET_K_FACTOR: require a neutral-axis fraction from 0 to 0.5".into());
        }
        degrees(&mut self.angle_deg, 0.1, 180.)
    }
}
