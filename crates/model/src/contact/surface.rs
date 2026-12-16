//! One closest feature per installed body. AABB hierarchy shared by each set of trials.
use super::{Case, Deserialize, Outcome, V};

type Triangle = [V; 3];

fn segment(p: V, a: V, b: V) -> V {
    let q = p - a;
    let d = b - a;
    q - d * (q.dot(d) / d.dot(d).max(1e-30)).clamp(0., 1.)
}

fn closest(p: V, [a, b, c]: Triangle) -> V {
    let u = b - a;
    let v = c - a;
    let w = p - a;
    let n = u.cross(v);
    let s = n.dot(n);
    let x = w.cross(v).dot(n);
    let y = u.cross(w).dot(n);
    if s > 1e-28 && x >= 0. && y >= 0. && x + y <= s {
        return n * (w.dot(n) / s);
    }
    let mut d = segment(p, a, b);
    for q in [segment(p, a, c), segment(p, b, c)] {
        if q.dot(q) < d.dot(d) {
            d = q;
        }
    }
    d
}

fn coord(p: V, i: usize) -> f64 {
    [p.0, p.1, p.2][i]
}

pub(super) struct Node {
    lo: V,
    hi: V,
    children: Option<Box<[Node; 2]>>,
    triangles: Vec<Triangle>,
}
impl Node {
    fn build(ts: &mut [Triangle]) -> Self {
        let mut lo = V(f64::MAX, f64::MAX, f64::MAX);
        let mut hi = -lo;
        for v in ts.iter().flatten() {
            lo = V(lo.0.min(v.0), lo.1.min(v.1), lo.2.min(v.2));
            hi = V(hi.0.max(v.0), hi.1.max(v.1), hi.2.max(v.2));
        }
        let mut node = Self {
            lo,
            hi,
            children: None,
            triangles: vec![],
        };
        if ts.len() <= 6 {
            node.triangles = ts.to_vec();
        } else {
            let span = hi - lo;
            let i = if span.0 >= span.1.max(span.2) {
                0
            } else if span.1 >= span.2 {
                1
            } else {
                2
            };
            let score = |t: &Triangle| coord(t[0] + t[1] + t[2], i);
            let mid = ts.len() / 2;
            ts.select_nth_unstable_by(mid, |a, b| score(a).total_cmp(&score(b)));
            let (a, b) = ts.split_at_mut(mid);
            node.children = Some(Box::new([Self::build(a), Self::build(b)]));
        }
        node
    }
    fn bound(&self, p: V) -> f64 {
        let a = self.lo - p;
        let b = p - self.hi;
        let d = V(
            a.0.max(b.0).max(0.),
            a.1.max(b.1).max(0.),
            a.2.max(b.2).max(0.),
        );
        d.dot(d)
    }
    fn descend(&self, p: V, best: &mut V, dist: &mut f64) {
        if let Some(pair) = &self.children {
            let a = pair[0].bound(p);
            let b = pair[1].bound(p);
            let i = usize::from(b < a);
            if a.min(b) < *dist {
                pair[i].descend(p, best, dist);
            }
            if a.max(b) < *dist {
                pair[1 - i].descend(p, best, dist);
            }
        } else {
            for t in &self.triangles {
                let q = closest(p, *t);
                if q.dot(q) < *dist {
                    *best = q;
                    *dist = q.dot(q);
                }
            }
        }
    }
    pub(super) fn query(&self, p: V, limit: f64) -> Option<V> {
        let mut dist = limit * limit;
        if self.bound(p) >= dist {
            return None;
        }
        let mut v = V::default();
        self.descend(p, &mut v, &mut dist);
        (dist < limit * limit).then_some(v)
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Scene {
    surfaces: Vec<Vec<Triangle>>,
    cases: Vec<Case>,
}
pub fn scene(mut data: Scene) -> Result<Vec<Outcome>, String> {
    if data.surfaces.len() > 48
        || data.surfaces.iter().any(Vec::is_empty)
        || data.surfaces.iter().map(Vec::len).sum::<usize>() > 180_000
    {
        return Err("Invalid surface budget".into());
    }
    let nodes: Vec<_> = data.surfaces.iter_mut().map(|f| Node::build(f)).collect();
    super::compute(data.cases, &nodes)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn finite_faces_edges_corners() {
        let tree = Node::build(&mut [[V::default(), V(1., 0., 0.), V(0., 1., 0.)]; 10]);
        for (p, q) in [
            (V(0.2, 0.2, 0.3), V(0., 0., 0.3)),
            (V(1., 1., 0.), V(0.5, 0.5, 0.)),
            (V(-1., 0., -1.), V(-1., 0., -1.)),
        ] {
            assert!((tree.query(p, 2.).unwrap() - q).norm() < 1e-8);
            assert!(tree.query(p, 0.2).is_none());
        }
    }
}
