//! Explicit, dissipative soft-sphere contact in SI units. No imposed centerline motion.
mod surface;
use serde::{Deserialize, Serialize};
use std::ops::{Add, Mul, Neg, Sub};
use surface::Node;
pub use surface::scene;

#[derive(Clone, Copy, Default, Serialize, Deserialize, Debug)]
struct V(f64, f64, f64);
impl Add for V {
    type Output = V;
    fn add(self, b: V) -> V {
        V(self.0 + b.0, self.1 + b.1, self.2 + b.2)
    }
}
impl Sub for V {
    type Output = V;
    fn sub(self, b: V) -> V {
        self + -b
    }
}
impl Neg for V {
    type Output = V;
    fn neg(self) -> V {
        V(-self.0, -self.1, -self.2)
    }
}
impl Mul<f64> for V {
    type Output = V;
    fn mul(self, t: f64) -> V {
        V(self.0 * t, self.1 * t, self.2 * t)
    }
}
impl V {
    fn dot(self, b: V) -> f64 {
        self.0 * b.0 + self.1 * b.1 + self.2 * b.2
    }
    fn cross(self, b: V) -> V {
        V(
            self.1 * b.2 - self.2 * b.1,
            self.2 * b.0 - self.0 * b.2,
            self.0 * b.1 - self.1 * b.0,
        )
    }
    fn norm(self) -> f64 {
        self.dot(self).sqrt()
    }
    fn unit(self) -> V {
        self * (1. / self.norm().max(1e-12))
    }
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Drum {
    #[serde(default)]
    axis: Option<V>,
    #[serde(default)]
    free_axis: f64,

    center: V,
    radius: f64,
    half: f64,
    ratio: f64,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Bank {
    drums: Vec<Drum>,
    // A program starts on the first accepted exit. Times are relative seconds.
    #[serde(default)]
    program: Vec<[f64; 2]>,
    #[serde(default)]
    queue: Option<[V; 2]>,
    #[serde(default)]
    wall_bottom: f64,

    entry_velocity: V,
    lower: V,
    upper: V,
    gate_z: [f64; 2],
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Case {
    #[serde(default)]
    bank: Option<Bank>,
    diameter: f64,
    mass: f64,
    force_10: f64,
    exponent: f64,
    damping: f64,
    mu: f64,
    roll: f64,
    speed: f64,
    bias: f64,
    roller_ratio: f64,
    drum_half: f64,
    #[serde(default)]
    cutout: bool,
    roller_radius: f64,
    #[serde(default)]
    roller_mass: Option<f64>,
    roller_y: f64,
    crown: f64,
    torque: f64,
    turn: f64,
    outlet: f64,
    finish: f64,
    half_width: f64,
    height: f64,
    thickness: f64,
    walls: Vec<Vec<[f64; 2]>>,
    positions: Vec<V>,
    initial: f64,
    drop: f64,
    dt: f64,
    duration: f64,
    station: f64,
    record: bool,
}
#[derive(Clone, Copy, Default)]
struct Body {
    p: V,
    v: V,
    w: V,
    mark: V,
    f: V,
    tau: V,
    indent: f64,
}
type TraceFrame = (f64, f64, Vec<Option<(V, V, f64)>>);
#[derive(Serialize)]
pub struct Outcome {
    exits: Vec<Option<f64>>,
    station: Option<[f64; 2]>,
    max_indentation: f64,
    peak_n: f64,
    lost: usize,
    max_height: f64,
    rebound: f64,
    gap_s: f64,
    gap_start: f64,
    recovered_gap_s: f64,
    resumed_intervals_s: Vec<[f64; 2]>,
    spill_s: Vec<Option<f64>>,
    roller_min_ratio: f64,
    contact_s: [f64; 4],
    #[serde(skip_serializing_if = "Vec::is_empty")]
    drum_contact_s: Vec<f64>,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    drum_peak_n: Vec<f64>,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    surface_s: Vec<f64>,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    drive_trace: Vec<(f64, f64, Vec<f64>)>,
    trace: Vec<TraceFrame>,
}
struct Segment {
    p: V,
    u: V,
    inv: f64,
}
fn segments(w: &[[f64; 2]]) -> Vec<Segment> {
    w.windows(2)
        .map(|q| {
            let p = V(q[0][0], q[0][1], 0.);
            let u = V(q[1][0], q[1][1], 0.) - p;
            Segment {
                p,
                u,
                inv: 1. / u.dot(u).max(1e-16),
            }
        })
        .collect()
}
fn wall_delta(p: V, segments: &[Segment], height: f64, half: f64) -> V {
    let flat = V(p.0, p.1, 0.);
    let mut best = V(999., 0., 0.);
    let mut d = best.dot(best);
    for s in segments {
        let a = flat - s.p;
        let offset = a - s.u * ((a.dot(s.u) * s.inv).clamp(0., 1.));
        if offset.dot(offset) < d {
            best = offset;
            d = offset.dot(offset);
        }
    }
    let z = p.2 - p.2.clamp(0., height);
    if z == 0. {
        return best - best.unit() * half.min((d.sqrt() - 1e-9).max(0.));
    }
    best.unit() * (d.sqrt() - half).max(0.) + V(0., 0., z)
}

struct Hit {
    force: V,
    moment: V,
    normal: f64,
}
impl Case {
    fn response(&self, depth: f64, n: V, rel: V, w: V, pair: bool) -> Hit {
        let d = self.diameter;
        let (delta, m) = if pair {
            (depth / 2., self.mass / 2.)
        } else {
            (depth, self.mass)
        };
        let elastic = self.force_10 * (delta / (0.1 * d)).powf(self.exponent);
        let tangent = self.exponent * elastic / depth;
        let vn = rel.dot(n);
        let normal = (elastic - 2. * self.damping * (tangent * m).sqrt() * vn).max(0.);
        let slip = rel - n * vn;
        let traction = slip * (-self.mu * normal / (slip.dot(slip) + 0.012_f64.powi(2)).sqrt());
        let rolling = w - n * w.dot(n);
        let resistance = rolling
            * (-self.roll * normal * d * 0.5 / (rolling.dot(rolling) + 0.3_f64.powi(2)).sqrt());
        Hit {
            force: n * normal + traction,
            moment: resistance,
            normal,
        }
    }
    #[cfg(test)]
    fn run(&self) -> Result<Outcome, String> {
        self.simulate(&[])
    }
    fn simulate(&self, surfaces: &[Node]) -> Result<Outcome, String> {
        let d = self.diameter;
        let r = d / 2.;
        let dt = self.dt;
        let n = self.positions.len();
        let steps = (self.duration / dt).floor() as usize;
        if !(1..=12).contains(&n)
            || !(1..=120000).contains(&steps)
            || self.walls.len() > 6
            || self.walls.iter().any(|w| w.len() < 2 || w.len() > 48)
            || d <= 0.
            || self.mass <= 0.
            || dt <= 0.
            || self.force_10 <= 0.
            || self.exponent < 1.
            || self.half_width <= 0.
            || self.roller_radius <= 0.
            || self.drum_half <= 0.
            || self.torque < 0.
        {
            return Err("Invalid contact problem".into());
        }
        let drums = self.bank.as_ref().map_or(&[][..], |b| b.drums.as_slice());
        if self.bank.is_some()
            && (drums.is_empty()
                || drums.len() > 48
                || self.crown != 0.
                || drums.iter().any(|r| {
                    r.radius <= 0.
                        || r.half <= 0.
                        || !(0.0..=1.).contains(&r.free_axis)
                        || r.axis.is_some_and(|v| (v.norm() - 1.).abs() > 1e-7)
                }))
        {
            return Err("Invalid roller bank".into());
        }
        let bottom = self.bank.as_ref().map_or(0., |b| b.wall_bottom);
        let queue = self.bank.as_ref().and_then(|b| b.queue);
        let program = self.bank.as_ref().map_or(&[][..], |b| b.program.as_slice());
        let mut first = None;
        let mut command = 1.;
        let mut key = 0;
        let mut cache = vec![vec![(V::default(), 0.); surfaces.len()]; n];
        let goals: Vec<_> = drums
            .iter()
            .map(|r| -self.speed * r.ratio / r.radius)
            .collect();
        let mut speeds = goals.clone();
        let mut torques = vec![0.; drums.len()];
        let walls: Vec<_> = self.walls.iter().map(|w| segments(w)).collect();
        let mut particles: Vec<_> = self
            .positions
            .iter()
            .map(|p| Body {
                p: *p + V(0., 0., self.drop),
                v: self
                    .bank
                    .as_ref()
                    .map_or(V(self.initial, 0., 0.), |bank| bank.entry_velocity),
                mark: V(0., 0., 1.),
                ..Body::default()
            })
            .collect();
        let mut out = Outcome {
            exits: vec![None; n],
            station: None,
            max_indentation: 0.,
            peak_n: 0.,
            lost: 0,
            max_height: 0.,
            rebound: 0.,
            gap_s: 0.,
            gap_start: 0.,
            recovered_gap_s: 0.,
            resumed_intervals_s: Vec::new(),
            spill_s: vec![None; n],
            roller_min_ratio: 1.,
            contact_s: [0.; 4],
            drum_contact_s: vec![0.; drums.len()],
            drum_peak_n: vec![0.; drums.len()],
            trace: vec![],
            surface_s: vec![0.; surfaces.len()],
            drive_trace: vec![],
        };
        let mut alive = vec![true; n];
        let inertia = 0.4 * self.mass * r * r;
        let target = -self.speed * self.roller_ratio / self.roller_radius;
        let mut omega = target;
        let mut angle = 0.;
        let roller_inertia =
            (0.5 * self.roller_mass.unwrap_or(self.mass) * self.roller_radius * self.roller_radius)
                .max(1e-7);
        // The deck is an absorbing boundary. Leaving it is a recorded loss, not another passage.
        let left = self
            .positions
            .iter()
            .map(|p| p.0 - 0.74 * d)
            .fold(-1.9 * d, f64::min);
        let right = self
            .walls
            .iter()
            .flatten()
            .map(|p| p[0] + 0.15 * d)
            .fold(self.outlet + self.half_width + 0.35 * d, f64::max);
        let mut eligible = false;
        let mut quiet = 0.;
        let mut last_frame = -1;
        for step in 0..=steps {
            let t = step as f64 * dt;
            let mut load = 0.;
            torques.fill(0.);
            if let Some(start) = first {
                while key < program.len() && t - start + 1e-10 >= program[key][0] {
                    command = program[key][1];
                    key += 1;
                }
            }
            let mut surface_hits = 0u64;
            let mut drum_hits = 0u64;
            let mut occupied = false;
            let mut pulse = false;
            let mut hits = [false; 4];
            for (j, b) in particles.iter_mut().enumerate() {
                if !alive[j] {
                    continue;
                }
                if b.p.1 >= self.finish
                    && (b.p.0 - self.outlet).abs() <= self.half_width
                    && self.bank.as_ref().map_or(b.p.2 < self.height + r, |bank| {
                        b.p.2 >= bank.gate_z[0] && b.p.2 <= bank.gate_z[1]
                    })
                {
                    alive[j] = false;
                    out.exits[j] = Some(t);
                    first.get_or_insert(t);
                    pulse = true;
                    continue;
                }
                let outside = if let Some(bank) = &self.bank {
                    b.p.0 < bank.lower.0
                        || b.p.1 < bank.lower.1
                        || b.p.2 < bank.lower.2
                        || b.p.0 > bank.upper.0
                        || b.p.1 > bank.upper.1
                        || b.p.2 > bank.upper.2
                } else {
                    b.p.0 < left
                        || b.p.0 > right
                        || b.p.1 < -0.94 * d
                        || b.p.1 > self.finish + 0.47 * d
                        || b.p.2 > 7. * d
                };
                if outside {
                    out.spill_s[j] = Some(t);
                    out.lost += 1;
                    alive[j] = false;
                    continue;
                }
                occupied |= if let Some([lo, hi]) = queue {
                    b.p.0 >= lo.0
                        && b.p.0 <= hi.0
                        && b.p.1 >= lo.1
                        && b.p.1 <= hi.1
                        && b.p.2 >= lo.2
                        && b.p.2 <= hi.2
                } else {
                    b.p.0 >= -r
                        && b.p.0 <= self.outlet + self.half_width
                        && b.p.1 < self.finish
                        && b.p.1.abs() < 1.2 * d
                };
                if out.contact_s[0] > 0. {
                    out.rebound = out.rebound.max((b.p.2 - r).max(0.));
                }
                out.max_height = out.max_height.max(b.p.2 / d);
                if j == 0 && out.station.is_none() && b.p.0 >= self.station {
                    out.station = Some([t, b.p.1 / d]);
                }
                b.f = V(0., 0., -9.81 * self.mass);
                b.tau = V::default();
                b.indent = 0.;
                let mut apply = |delta: V,
                                 extra: f64,
                                 u: V,
                                 spin: V,
                                 kind: usize,
                                 free: Option<(V, f64)>|
                 -> V {
                    let dist = delta.norm();
                    let penetration = r + extra - dist;
                    if penetration <= 0. {
                        return V::default();
                    }
                    let normal = delta.unit();
                    let arm = normal * (-(r - penetration).max(0.));
                    let mut h = self.response(
                        penetration,
                        normal,
                        b.v + b.w.cross(arm) - u,
                        b.w - spin,
                        false,
                    );
                    if let Some((axis, fraction)) = free {
                        // Reduce axial traction in the tangent plane only.
                        let tangent = axis - normal * axis.dot(normal);
                        if tangent.dot(tangent) > 1e-8 {
                            h.force = h.force
                                - tangent
                                    * (fraction * tangent.dot(h.force) / tangent.dot(tangent));
                        }
                    }
                    hits[kind] = true;
                    b.f = b.f + h.force;
                    b.tau = b.tau + arm.cross(h.force) + h.moment;
                    b.indent = b.indent.max(penetration);
                    out.peak_n = out.peak_n.max(h.normal);
                    h.force
                };
                // Spatially varying powered surface, plus a separately motorized transfer drum.
                let s = ((b.p.0 - self.turn) / (0.55 * d) + 0.5)
                    .clamp(0., 1.)
                    .max(((b.p.1 / d - 0.25) / 0.4).clamp(0., 1.));
                let belt = V(
                    1. - 0.95 * s,
                    if b.p.0 < 0. {
                        0.
                    } else {
                        s + (1. - s) * self.bias
                    },
                    0.,
                ) * self.speed;
                if self.bank.is_none() && b.p.2 < r {
                    let mut delta = V(0., 0., b.p.2.max(1e-9));
                    if self.cutout && self.crown > 0. {
                        let open =
                            (self.crown * (2. * self.roller_radius - self.crown)).sqrt() + 0.001;
                        let dx = b.p.0 - self.outlet;
                        let dy = b.p.1 - self.roller_y;
                        let ax = self.drum_half + 0.001 - dx.abs();
                        let ay = open - dy.abs();
                        // Closest support is the exposed edge, not the center of the slot.
                        if ax > 0. && ay > 0. {
                            if ay < ax {
                                delta.1 = -ay.copysign(dy);
                            } else {
                                delta.0 = -ax.copysign(dx);
                            }
                        }
                    }
                    apply(delta, 0., belt, V::default(), 0, None);
                }
                for (i, node) in surfaces.iter().enumerate() {
                    // A distance lower bound remains valid until the particle moves by the margin.
                    let cached = &mut cache[j][i];
                    let shift = b.p - cached.0;
                    if shift.dot(shift) < cached.1 {
                        continue;
                    }
                    let reach = r * 1.2;
                    let delta = node.query(b.p, reach);
                    let margin = delta.map_or(reach, V::norm) - r;
                    *cached = (b.p, margin.max(0.).powi(2));
                    if let Some(q) = delta
                        && margin < 0.
                    {
                        apply(q, 0., V::default(), V::default(), 1, None);
                        surface_hits |= 1u64 << i;
                    }
                }
                for wall in &walls {
                    if b.p.2 <= bottom + self.height + r {
                        let delta = wall_delta(
                            b.p - V(0., 0., bottom),
                            wall,
                            self.height,
                            self.thickness / 2.,
                        );
                        if delta.dot(delta) < r * r {
                            apply(delta, 0., V::default(), V::default(), 1, None);
                        }
                    }
                }
                // Finite, flat-ended rollers from CAD. No background bed force.
                for (i, drum) in drums.iter().enumerate() {
                    let q = b.p - drum.center;
                    let dir = drum.axis.unwrap_or(V(1., 0., 0.));
                    let axial = q.dot(dir);
                    if axial.abs() > drum.half + r {
                        continue;
                    }
                    let radial = q - dir * axial;
                    if radial.dot(radial) > (r + drum.radius).powi(2) {
                        continue;
                    }
                    let axis = dir * axial.clamp(-drum.half, drum.half);
                    let arm = radial.unit() * drum.radius.min(radial.norm());
                    let delta = q - axis - arm;
                    if delta.dot(delta) >= r * r {
                        continue;
                    }
                    let spin = dir * speeds[i];
                    let force = apply(
                        delta,
                        0.,
                        spin.cross(arm),
                        spin,
                        2,
                        Some((dir, drum.free_axis)),
                    );
                    torques[i] -= arm.cross(force).dot(dir);
                    drum_hits |= 1u64 << i;
                    out.drum_peak_n[i] = out.drum_peak_n[i].max(force.norm());
                }
                if self.crown > 0. {
                    let axis = V(
                        b.p.0
                            .clamp(self.outlet - self.drum_half, self.outlet + self.drum_half),
                        self.roller_y,
                        self.crown - self.roller_radius,
                    );
                    let delta = b.p - axis;
                    // Closest point on a finite, flat-ended solid cylinder. A capsule
                    // would spuriously contact a sphere beyond the end of the drum.
                    let radial = V(0., delta.1, delta.2);
                    let arm = radial.unit() * self.roller_radius.min(radial.norm());
                    let spin = V(omega, 0., 0.);
                    let force = apply(delta - arm, 0., spin.cross(arm), spin, 2, None);
                    load -= arm.cross(force).0;
                }
            }
            for j in 0..n {
                if !alive[j] {
                    continue;
                }
                for k in 0..j {
                    if !alive[k] {
                        continue;
                    }
                    let (left, right) = particles.split_at_mut(j);
                    let a = &mut right[0];
                    let b = &mut left[k];
                    let delta = a.p - b.p;
                    let dist = delta.norm();
                    if dist >= d {
                        continue;
                    }
                    let arm = delta * (-0.5);
                    let rel = a.v + a.w.cross(arm) - b.v - b.w.cross(-arm);
                    let h = self.response(d - dist, delta.unit(), rel, a.w - b.w, true);
                    a.f = a.f + h.force;
                    b.f = b.f - h.force;
                    a.tau = a.tau + arm.cross(h.force) + h.moment;
                    b.tau = b.tau + arm.cross(h.force) - h.moment;
                    a.indent = a.indent.max((d - dist) / 2.);
                    b.indent = b.indent.max((d - dist) / 2.);
                    out.peak_n = out.peak_n.max(h.normal);
                    hits[3] = true;
                }
            }
            for (j, b) in particles.iter().enumerate() {
                if alive[j] {
                    out.max_indentation = out.max_indentation.max(b.indent / d);
                }
            }
            if pulse && eligible {
                out.recovered_gap_s = out.recovered_gap_s.max(t - quiet);
                out.resumed_intervals_s.push([quiet, t]);
            }
            if pulse || !occupied {
                eligible = pulse;
            }
            if !occupied || pulse {
                quiet = t;
            }
            if t - quiet > out.gap_s {
                out.gap_s = t - quiet;
                out.gap_start = quiet;
            }
            let frame = (t * 30. + 1e-6).floor() as i32;
            let ended = alive.iter().all(|v| !*v);
            if self.record && (frame != last_frame || ended || step == steps) {
                last_frame = frame;
                if queue.is_some() {
                    out.drive_trace.push((t, command, speeds.clone()));
                }
                out.trace.push((
                    t,
                    angle,
                    particles
                        .iter()
                        .enumerate()
                        .map(|(j, b)| alive[j].then_some((b.p, b.mark, b.indent / d)))
                        .collect(),
                ));
            }
            if ended || step == steps {
                break;
            }
            for i in 0..surfaces.len() {
                if surface_hits & (1 << i) != 0 {
                    out.surface_s[i] += dt;
                }
            }
            for (sum, present) in out.contact_s.iter_mut().zip(hits) {
                if present {
                    *sum += dt;
                }
            }
            for (i, drum) in drums.iter().enumerate() {
                if drum_hits & (1 << i) != 0 {
                    out.drum_contact_s[i] += dt;
                }
                let j = (0.5 * self.roller_mass.unwrap_or(self.mass) * drum.radius * drum.radius)
                    .max(1e-7);
                let drive =
                    ((command * goals[i] - speeds[i]) * j / 0.012).clamp(-self.torque, self.torque);
                speeds[i] += (drive + torques[i]) * dt / j;
                if goals[i].abs() > 1e-6 {
                    out.roller_min_ratio = out.roller_min_ratio.min(speeds[i] / goals[i]);
                }
            }
            let motor =
                ((target - omega) * roller_inertia / 0.012).clamp(-self.torque, self.torque);
            omega += (motor + load) * dt / roller_inertia;
            angle += omega * dt;
            if target.abs() > 1e-5 {
                out.roller_min_ratio = out.roller_min_ratio.min(omega / target);
            }
            for (j, b) in particles.iter_mut().enumerate() {
                if !alive[j] {
                    continue;
                }
                b.v = b.v + b.f * (dt / self.mass);
                b.w = b.w + b.tau * (dt / inertia);
                b.p = b.p + b.v * dt;
                b.mark = (b.mark + b.w.cross(b.mark) * dt).unit();
                if !b.p.2.is_finite()
                    || b.v.norm() > 40.
                    || b.w.norm() * r > 40.
                    || out.max_indentation > 0.35
                {
                    return Err("Unstable or outside indentation range".into());
                }
            }
        }
        Ok(out)
    }
}
pub fn batch(cases: Vec<Case>) -> Result<Vec<Outcome>, String> {
    compute(cases, &[])
}
fn compute(cases: Vec<Case>, surfaces: &[Node]) -> Result<Vec<Outcome>, String> {
    if cases.is_empty() || cases.len() > 160 || cases.iter().filter(|x| x.record).count() > 8 {
        return Err("Limit 160 cases and 8 traces".into());
    }
    cases.iter().map(|c| c.simulate(surfaces)).collect()
}
#[cfg(test)]
mod tests {
    use super::*;
    fn ball() -> Case {
        Case {
            bank: None,
            diameter: 0.1,
            mass: 0.1,
            force_10: 22.,
            exponent: 1.45,
            damping: 0.3,
            mu: 0.45,
            roll: 0.01,
            speed: 0.,
            bias: 0.,
            roller_ratio: 1.,
            drum_half: 0.05,
            cutout: false,
            roller_radius: 0.02,
            roller_mass: None,
            roller_y: 0.1,
            crown: 0.,
            torque: 0.,
            turn: 0.,
            outlet: 0.,
            finish: 0.5,
            half_width: 0.1,
            height: 0.08,
            thickness: 0.003,
            walls: vec![],
            positions: vec![V(0., 0., 0.05)],
            initial: 0.,
            drop: 0.05,
            dt: 0.0005,
            duration: 1.,
            station: 0.1,
            record: true,
        }
    }
    #[test]
    fn compression_and_dissipation() {
        let mut c = ball();
        let b = c.run().unwrap();
        assert!(b.rebound > 0. && b.rebound < c.drop);
        assert!(b.peak_n > 9.81 * c.mass);
        c.dt /= 2.;
        let refined = c.run().unwrap();
        assert!((refined.rebound - b.rebound).abs() < 0.001);
        c.damping = 0.1;
        assert!(c.run().unwrap().rebound > refined.rebound);
        c.force_10 *= 2.;
        assert!(c.run().unwrap().max_indentation < refined.max_indentation);
    }
    #[test]
    fn bank_does_not_invent_support() {
        let mut c = ball();
        c.drop = 0.;
        c.speed = 0.25;
        c.torque = 1.;
        c.bank = Some(Bank {
            program: vec![],
            wall_bottom: 0.,
            queue: None,
            drums: vec![Drum {
                axis: None,
                free_axis: 0.,
                center: V(0., 0., -0.02),
                radius: 0.02,
                half: 0.04,
                ratio: 1.,
            }],
            entry_velocity: V::default(),
            lower: V(-1., -1., -0.1),
            upper: V(1., 1., 1.),
            gate_z: [0., 0.2],
        });
        let driven = c.run().unwrap();
        assert_eq!(driven.contact_s[0], 0.);
        assert!(driven.drum_contact_s[0] > 0.);
        assert!(driven.drum_peak_n[0] > 0.);
        c.positions[0].0 = 0.2;
        let missed = c.run().unwrap();
        assert_eq!(missed.drum_contact_s[0], 0.);
        assert_eq!(missed.lost, 1);
    }
    #[test]
    fn tilted_tread_and_program_clock() {
        let mut c = ball();
        c.drop = 0.;
        c.torque = 1.;
        c.speed = 0.4;
        c.duration = 0.16;
        c.finish = 0.3;
        c.positions = vec![V(0., 0., 0.049), V(0., 0.31, 0.05)];
        c.bank = Some(Bank {
            drums: vec![Drum {
                center: V(0., 0., -0.02),
                axis: Some(V(0., 1., 0.)),
                half: 0.13,
                free_axis: 0.,
                radius: 0.02,
                ratio: 1.,
            }],
            queue: Some([V(-0.1, -0.2, -0.1), V(0.1, 0.3, 0.2)]),
            gate_z: [0., 0.2],
            upper: V(1., 1., 1.),
            lower: V(-1., -1., -1.),
            program: vec![[0.05, -1.], [0.1, 1.]],
            entry_velocity: V::default(),
            wall_bottom: 0.,
        });
        let r = c.run().unwrap();
        assert_eq!(r.exits[1], Some(0.));
        assert!(r.drive_trace.iter().any(|(_, cmd, _)| *cmd < 0.));
        assert!(r.trace[1].2[0].unwrap().0.0 < 0.);
        assert!(r.resumed_intervals_s.is_empty());
        c.positions.pop();
        let r = c.run().unwrap();
        assert!(r.drive_trace.iter().all(|(_, cmd, _)| *cmd == 1.));
        c.bank.as_mut().unwrap().drums[0].axis = Some(V(0., 0., 0.));
        assert!(c.run().is_err());
    }

    #[test]
    fn finite_drum_and_spill() {
        let mut c = ball();
        c.crown = 0.005;
        c.roller_y = 0.;
        c.drop = 0.;
        c.duration = 0.015;
        c.positions[0].0 = 0.075;
        assert_eq!(c.run().unwrap().contact_s[2], 0.);
        c.positions[0].0 = 0.;
        assert!(c.run().unwrap().contact_s[2] > 0.);
        c.positions[0].1 = -c.diameter;
        let spill = c.run().unwrap();
        assert_eq!(spill.lost, 1);
        assert_eq!(spill.exits, [None]);
    }
    #[test]
    fn finite_wall_height_and_impact() {
        let walls = segments(&[[0., 0.], [1., 0.]]);
        let d = wall_delta(V(0.5, 0., 0.14), &walls, 0.1, 0.02);
        assert!((d.2 - 0.04).abs() < 1e-9);
        let mut c = ball();
        c.positions.push(V(0.01, 0., 0.18));
        let out = c.run().unwrap();
        assert!(out.contact_s[3] > 0.);
        assert!(out.exits.iter().all(Option::is_none));
    }
}
