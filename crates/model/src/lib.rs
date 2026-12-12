//! Validate a bounded feature graph before any native kernel sees it.
//! The compiled order and transitive fingerprints are stable across map order.
use schemars::JsonSchema;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, BTreeSet};

type Map<T> = BTreeMap<String, T>;
type Point = [f64; 3];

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
    Cut {
        stock: String,
        tool: String,
    },
    Fuse {
        left: String,
        right: String,
    },
}

#[derive(Debug, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Part {
    pub body: String,
    pub density_kg_m3: f64,
}

#[derive(Debug, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Occurrence {
    pub part: String,
    pub origin: Point,
}

#[derive(Debug, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Model {
    pub version: Version,
    pub unit: Unit,
    pub features: Map<Feature>,
    pub parts: Map<Part>,
    pub occurrences: Map<Occurrence>,
}

#[derive(Debug, Serialize)]
pub struct Compiled {
    pub model: Model,
    pub order: Vec<String>,
    pub fingerprints: Map<String>,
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

fn names<T>(items: &Map<T>, limit: usize) -> Result<(), String> {
    if items.is_empty() || items.len() > limit {
        return Err(format!("COUNT_OUT_OF_RANGE: require 1..={limit} entries"));
    }
    for name in items.keys() {
        if name.len() > 48
            || !name.starts_with(|c: char| c.is_ascii_lowercase())
            || !name
                .bytes()
                .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == b'_')
        {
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

impl Feature {
    fn deps(&self) -> Vec<&str> {
        match self {
            Self::Cut { stock, tool } => vec![stock, tool],
            Self::Fuse { left, right } => vec![left, right],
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
            Self::Cylinder {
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

pub fn compile(mut model: Model) -> Result<Compiled, String> {
    names(&model.features, 256)?;
    names(&model.parts, 32)?;
    names(&model.occurrences, 64)?;
    let factor = match model.unit {
        Unit::Mm => 1000.,
        Unit::Um => 1.,
        Unit::In => 25400.,
    };
    model.unit = Unit::Mm;
    for (name, node) in &mut model.features {
        node.normalize(factor).map_err(|e| format!("{name}: {e}"))?;
    }
    let mut order = Vec::new();
    let mut marks = Map::new();
    let mut active = BTreeSet::new();
    for (id, part) in &model.parts {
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
            hash((part, &marks[&format!("feature.{}", part.body)])),
        );
    }
    if order.len() != model.features.len() {
        return Err("UNUSED_FEATURE".into());
    }
    let mut used = BTreeSet::new();
    for (id, occ) in &mut model.occurrences {
        for v in &mut occ.origin {
            length(v, factor, false)?
        }
        let parent = marks
            .get(&format!("part.{}", occ.part))
            .ok_or_else(|| format!("UNKNOWN_PART: {}", occ.part))?;
        marks.insert(format!("occurrence.{id}"), hash((&occ, parent)));
        used.insert(&occ.part);
    }
    if used.len() != model.parts.len() {
        return Err("UNUSED_PART".into());
    }
    Ok(Compiled {
        model,
        order,
        fingerprints: marks,
        compiler: env!("CARGO_PKG_VERSION"),
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::{Value, json};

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
}
