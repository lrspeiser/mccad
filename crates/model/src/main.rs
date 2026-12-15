mod contact;
use mccad_model::{Model, compile, sketch::SketchExtrusion};
use serde_json::json;
use std::io::{self, BufRead, Read, Write};

fn main() {
    let command = std::env::args().nth(1);
    if command.as_deref() == Some("--schema") {
        println!(
            "{}",
            serde_json::to_string_pretty(&schemars::schema_for!(Model)).unwrap()
        );
        return;
    }
    if command.as_deref() == Some("--motion-poses") {
        if let Err(error) = motion_session() {
            print_result::<serde_json::Value>(Err(error));
        }
        return;
    }
    if command.as_deref() == Some("--contact-scene") {
        print_result(
            serde_json::from_reader(io::stdin().lock().take(32_000_000))
                .map_err(|e| e.to_string())
                .and_then(contact::scene),
        );
        return;
    }
    let input = io::stdin().lock().take(1_048_577);
    if command.as_deref() == Some("--contact-3d") {
        print_result(
            serde_json::from_reader(input)
                .map_err(|e| e.to_string())
                .and_then(contact::batch),
        );
        return;
    }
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

fn print_result<T: serde::Serialize>(result: Result<T, String>) {
    match result {
        Ok(out) => println!("{}", serde_json::to_string(&out).unwrap()),
        Err(e) => {
            eprintln!("{e}");
            std::process::exit(2)
        }
    }
}

fn read_frame(input: &mut impl BufRead, buffer: &mut Vec<u8>, limit: u64) -> Result<bool, String> {
    buffer.clear();
    let count = input
        .take(limit + 1)
        .read_until(b'\n', buffer)
        .map_err(|error| error.to_string())?;
    if count as u64 > limit || (count > 0 && buffer.last() != Some(&b'\n')) {
        return Err("MOTION_PROTOCOL: oversized or unterminated message".into());
    }
    Ok(count > 0)
}

fn motion_session() -> Result<(), String> {
    let mut input = io::stdin().lock();
    let mut output = io::stdout().lock();
    let mut frame = Vec::new();
    if !read_frame(&mut input, &mut frame, 1_048_576)? {
        return Err("MOTION_PROTOCOL: require a model".into());
    }
    let model = serde_json::from_slice(&frame).map_err(|error| error.to_string())?;
    let compiled = compile(model)?;
    let mut send = |value| -> Result<(), String> {
        writeln!(output, "{value}")
            .and_then(|()| output.flush())
            .map_err(|error| error.to_string())
    };
    send(json!({"ready": true}))?;
    while read_frame(&mut input, &mut frame, 65_536)? {
        let reply = serde_json::from_slice(&frame)
            .map_err(|error| error.to_string())
            .and_then(|axes| mccad_model::motion_poses(&compiled, axes));
        send(match reply {
            Ok(poses) => json!({"poses": poses}),
            Err(error) => json!({"error": error}),
        })?;
    }
    Ok(())
}
