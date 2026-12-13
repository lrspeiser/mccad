use crate::{length, valid_name};
use schemars::JsonSchema;
use serde::{Deserialize, Serialize};
use std::collections::BTreeSet;

#[derive(Debug, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Stack {
    /// Feature supplying the initial solid.
    pub base: String,
    /// Operations applied in order to the current solid.
    #[schemars(length(min = 1, max = 32))]
    pub steps: Vec<Step>,
}

#[derive(Debug, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Step {
    /// Stable within the stack. Base is a reserved name.
    pub id: String,
    #[serde(default)]
    pub suppressed: bool,
    pub operation: Operation,
}

#[derive(Debug, Serialize, Deserialize, JsonSchema)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
pub enum Operation {
    Cut {
        tool: String,
    },
    Fuse {
        tool: String,
    },
    /// Drill along -Z from a guarded top plane. An omitted depth means through.
    Drill {
        /// "base" or the ID of an earlier enabled step.
        datum: String,
        center: [f64; 2],
        diameter: f64,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        depth: Option<f64>,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        counterbore: Option<Counterbore>,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        pattern: Option<Pattern>,
    },
    /// Round the straight vertical edges at the four XY bounding corners.
    Fillet {
        radius: f64,
    },
    /// Bevel the straight vertical edges at the four XY bounding corners.
    Chamfer {
        distance: f64,
    },
}

#[derive(Debug, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Counterbore {
    pub diameter: f64,
    pub depth: f64,
}

#[derive(Debug, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Pattern {
    /// Counts along X and Y, including the first hole. Up to 32 holes total.
    pub count: [u8; 2],
    /// Positive spacing along repeated axes. Zero along an axis with count one.
    pub pitch: [f64; 2],
}

impl Stack {
    pub fn deps(&self) -> Vec<&str> {
        let mut dependencies = vec![self.base.as_str()];
        for step in &self.steps {
            if let Operation::Cut { tool } | Operation::Fuse { tool } = &step.operation {
                // Suppressed tools stay in the graph so the same step can be restored.
                dependencies.push(tool.as_str());
            }
        }
        dependencies
    }

    pub fn normalize(&mut self, factor: f64) -> Result<(), String> {
        if !(1..=32).contains(&self.steps.len()) {
            return Err("STACK_COUNT: require 1..=32 steps".into());
        }
        let mut ids = BTreeSet::from([String::from("base")]);
        for step in &self.steps {
            if !valid_name(&step.id) || !ids.insert(step.id.clone()) {
                return Err(format!("STACK_STEP_ID: {}", step.id));
            }
        }
        let mut enabled = BTreeSet::from(["base"]);
        for step in &mut self.steps {
            step.operation
                .normalize(factor)
                .map_err(|err| format!("{}: {err}", step.id))?;
            if let Operation::Drill { datum, .. } = &step.operation
                && !ids.contains(datum.as_str())
            {
                return Err(format!("STACK_DATUM_UNKNOWN: {} requires {datum}", step.id));
            }
            if step.suppressed {
                continue;
            }
            if let Operation::Drill { datum, .. } = &step.operation
                && !enabled.contains(datum.as_str())
            {
                return Err(format!(
                    "STACK_DATUM: {} requires the earlier enabled step {datum}",
                    step.id
                ));
            }
            enabled.insert(&step.id);
        }
        Ok(())
    }
}

impl Operation {
    fn normalize(&mut self, factor: f64) -> Result<(), String> {
        match self {
            Self::Drill {
                datum,
                center,
                diameter,
                depth,
                counterbore,
                pattern,
            } => {
                if !valid_name(datum) {
                    return Err("STACK_DATUM: invalid identifier".into());
                }
                for position in center.iter_mut() {
                    length(position, factor, false)?;
                }
                length(diameter, factor, true)?;
                if let Some(depth) = depth {
                    length(depth, factor, true)?;
                }
                let envelope = if let Some(seat) = counterbore {
                    length(&mut seat.diameter, factor, true)?;
                    length(&mut seat.depth, factor, true)?;
                    if seat.diameter <= *diameter || depth.is_some_and(|depth| seat.depth >= depth)
                    {
                        return Err("COUNTERBORE_SIZE: require a wider and shallower seat".into());
                    }
                    seat.diameter
                } else {
                    *diameter
                };
                if let Some(pattern) = pattern {
                    pattern.normalize(factor, envelope, *center)?;
                }
            }
            Self::Fillet { radius } => length(radius, factor, true)?,
            Self::Chamfer { distance } => length(distance, factor, true)?,
            Self::Cut { .. } | Self::Fuse { .. } => {}
        }
        Ok(())
    }
}

impl Pattern {
    fn normalize(&mut self, factor: f64, diameter: f64, center: [f64; 2]) -> Result<(), String> {
        let [nx, ny] = self.count.map(u16::from);
        if nx == 0 || ny == 0 || nx * ny > 32 {
            return Err("HOLE_PATTERN_COUNT: require 1..=32 holes".into());
        }
        for (axis, origin) in center.into_iter().enumerate() {
            let count = self.count[axis];
            let pitch = &mut self.pitch[axis];
            length(pitch, factor, count > 1)?;
            if (count == 1 && *pitch != 0.) || (count > 1 && *pitch <= diameter) {
                return Err(
                    "HOLE_PATTERN_PITCH: repeated holes need more than one diameter".into(),
                );
            }
            if (origin + *pitch * f64::from(count - 1)).abs() > 5000.000001 {
                return Err("HOLE_PATTERN_RANGE: center outside +/- 5 m".into());
            }
        }
        Ok(())
    }
}
