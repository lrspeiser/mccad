# Revision-pinned tolerance stacks

A part can fit at its nominal dimensions and leave too little clearance at the edges of its manufacturing tolerances. Outpace evaluates a declared linear dimension chain against a functional limit. It shows the nominal value, the worst-case interval, the conditions at both ends and which inputs contribute most to the spread. An optional statistical model estimates the fraction of assemblies within the specified limits.

[Watch the fixture replay](../examples/milestones/38-tolerance.mp4) · [Download the native project, checked STEP corners and reports](../examples/tolerance-fixture.zip)

## Set up a stack

1. Pin a native revision or a verified exchange assembly. Use `geometry_query` to identify the CAD datums and geometry that define the chain.
2. Call `tolerance_evaluate` with the source, quantity definitions and stack equations. Every quantity needs lower and upper deviations from nominal and a source record for those bounds. The deviations can be asymmetric. Use one quantity ID for each physical variable and supply its net coefficient in each stack.
3. Pick one or both functional limits. For a gap defined by pitch minus plate width, use `{"coefficients":{"plate_pitch":1,"front_width":-1},"min_mm":12}`. One stack can include a fixed offset. All lengths use millimetres.
4. Inspect the nominal and worst-case margins. The worst-case interval combines endpoints according to each coefficient’s sign. The sensitivity rows show the coefficient, the amount of spread contributed, and each variable’s offset at both extremes.
5. Use the returned artifact handle with `desktop_present`. The viewer displays the nominal dimension, the interval, the functional limits and the worst-case margin. The published bundle includes the checked STEP, all inputs and the signed calculation.

CAD quantities use exact distances, analytic radii or diameters, assembly-axis spans, or parallel-axis offsets. Specified quantities carry a documented nominal from sources such as drawings or vendor records. The response keeps exact CAD measurement evidence attached to each CAD quantity. The HTTP route is `POST /v2/analysis/tolerance`.

## Use a stated process model

Set `statistics.dependence` to `independent` or `correlated_normal`. Provide a process distribution and its evidence record for every varying quantity. Fixed quantities have zero variation. Normal distributions accept a mean offset and standard deviation. Uniform and triangular distributions use the declared endpoints, and a triangle also needs its mode. For correlated normals, enter Pearson coefficients for the relevant pairs. Unspecified pairs have zero correlation, and inconsistent correlation matrices are rejected.

For normal inputs, Outpace propagates mean and covariance through the linear dimension chain and calculates the output interval and in-spec fraction analytically. Independent uniform or triangular inputs use a seeded Monte Carlo pass. The report records the generator, seed, sample count and a binomial interval for the estimated fraction. A positive or negative covariance contribution is retained in the statistical breakdown. The process estimate depends on the provided inputs, while the worst-case interval covers all combinations in the declared rectangular bounds. [NIST sensitivity and covariance guidance](https://www.nist.gov/pml/nist-technical-note-1297/nist-technical-note-1297-appendix-law-propagation-uncertainty)

The first pass covers an explicit affine dimension chain. A change to the active contact surface, rotational play, changes in assembly constraint, elastic deformation, and general GD&T require a separately validated model. The demo distributions are illustrative assumptions.

## Reproduce the example

```sh
uv run python -m examples.tolerance_review --output /tmp/mccad-tolerance
```

The fixture requires at least 12 mm between two plates. Nominal clearance passes at 12.40 mm, but the 11.85–12.95 mm tolerance range crosses the limit. Plate-width variation contributes 0.70 mm of the spread, and mounting-pitch variation contributes 0.40 mm. Moving the rear mount by 0.50 mm raises the range to 12.35–13.45 mm. The replay rebuilds the minimum and maximum corner assemblies for both revisions, then independently checks the gaps on the reopened STEP solids.
