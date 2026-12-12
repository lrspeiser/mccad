use mccad_model::{Model, compile};
use std::io::{self, Read};

fn main() {
    if std::env::args().nth(1).as_deref() == Some("--schema") {
        println!(
            "{}",
            serde_json::to_string_pretty(&schemars::schema_for!(Model)).unwrap()
        );
        return;
    }
    let input = io::stdin().lock().take(1_048_577);
    match serde_json::from_reader::<_, Model>(input)
        .map_err(|e| e.to_string())
        .and_then(compile)
    {
        Ok(out) => println!("{}", serde_json::to_string(&out).unwrap()),
        Err(e) => {
            eprintln!("{e}");
            std::process::exit(2)
        }
    }
}
