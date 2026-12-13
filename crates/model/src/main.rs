use mccad_model::{Model, compile, sketch::SketchExtrusion};
use std::io::{self, Read};

fn main() {
    let command = std::env::args().nth(1);
    if command.as_deref() == Some("--schema") {
        println!(
            "{}",
            serde_json::to_string_pretty(&schemars::schema_for!(Model)).unwrap()
        );
        return;
    }
    let input = io::stdin().lock().take(1_048_577);
    if command.as_deref() == Some("--solve-sketch") {
        let result = serde_json::from_reader::<_, SketchExtrusion>(input)
            .map_err(|err| err.to_string())
            .and_then(solve_sketch);
        print_result(result);
        return;
    }
    let result = serde_json::from_reader::<_, Model>(input)
        .map_err(|e| e.to_string())
        .and_then(compile);
    print_result(result);
}

fn solve_sketch(mut extrusion: SketchExtrusion) -> Result<serde_json::Value, String> {
    extrusion.normalize(1000.)?;
    let solution = extrusion.path.solve()?;
    let solved = solution.points.is_some();
    let mut result = serde_json::to_value(solution).expect("bounded sketch solution");
    if solved {
        result["feature"] = serde_json::to_value(extrusion).expect("validated extrusion");
        result["feature"]["op"] = "sketch_extrude".into();
        result["units"] = "mm".into();
    }
    Ok(result)
}

fn print_result(result: Result<impl serde::Serialize, String>) {
    match result {
        Ok(out) => println!("{}", serde_json::to_string(&out).unwrap()),
        Err(e) => {
            eprintln!("{e}");
            std::process::exit(2)
        }
    }
}
