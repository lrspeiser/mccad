"""Create an offline side-by-side report using native user MCP turn records and views."""

import argparse
import base64
import json
from html import escape
from pathlib import Path


def clock(seconds):
    minutes, seconds = divmod(round(seconds), 60)
    return f"{minutes}:{seconds:02}"


def photo(file, alt):
    if not file.is_file():
        return ""
    data = base64.b64encode(file.read_bytes()).decode()
    return f'<button class="photo" title="Enlarge"><img src="data:image/png;base64,{data}" alt="{escape(alt)}"></button>'


def records(folder, mode):
    rows = []
    for file in folder.glob("*.json"):
        run = json.loads(file.read_text())
        if run.get("mode") == mode and "elapsed" in run:
            rows.append((file, run))
    rows.sort(key=lambda pair: pair[1]["progress"]["activity"]["started"])
    if not rows or len({r["end"]["project"] for _, r in rows}) != 1:
        raise ValueError("Expected a single tested project in " + str(folder))
    return rows


def card(rows, note):
    file, last = rows[-1]
    folder = file.parent
    mode = last["mode"]
    total = sum(r["elapsed"] for _, r in rows)
    first = rows[0][1]
    question = first["end"].get("question") or first["chat"]["messages"][-1]["text"]
    dialogue = last["chat"]["messages"]
    steps = [m["iteration"] for m in dialogue if m.get("iteration")]
    options = last["chat"].get("options", [])
    shots = steps + options
    header = "CAD preview" if options else "Checkpoint only" if steps else "No CAD preview"
    model = folder / f"view-{len(shots)}-cad.png"
    if not model.is_file():
        model = file.with_name(file.stem + "-cad.png")
    if not model.is_file():
        model = file.with_suffix(".png")
    number = len(steps)
    story = ""
    for i, step in enumerate(shots, 1):
        desc = (
            f"{step['solids']} solids · {step['interference_count']} overlaps"
            if "solids" in step
            else "Preview"
        )
        view = folder / f"view-{i}-cad.png"
        story += f'<div class="frame">{photo(view, step["label"])}<p><b>{i:02} &nbsp; {escape(step["label"])}</b><br>{desc}</p></div>'
    timing = ""
    timings = []
    for i, (path, run) in enumerate(rows):
        state = run["end"]
        runlog = run["progress"]["activity"]
        timings.extend(
            [
                s["finished"] - runlog["started"]
                for s in runlog["steps"]
                if s["label"] == "Created a CAD checkpoint"
            ]
        )
        failure = state.get("error")
        label = f"Turn {i + 1}"
        if i and run["text"] == rows[i - 1][1]["text"]:
            label = "Retry"
        if failure:
            label += " · " + failure
        timing += (
            f'<div class="row"><span>{escape(label)}</span><b>{clock(run["elapsed"])}</b></div>'
        )
    if timings:
        timing += f'<div class="row"><span>First checkpoint in build turn</span><b>{clock(timings[0])}</b></div>'
    checks = ""
    for option in options:
        review = option.get("brief_checks") or {}
        for check in review.get("checks", []):
            checks += (
                "<p><b>"
                + escape(check["label"])
                + " · "
                + escape(check["status"])
                + "</b><br>"
                + escape(check.get("detail", ""))
                + "</p>"
            )
    transcript = "".join(
        "<p><b>"
        + ("You" if m["role"] == "user" else "Outpace")
        + "</b><br>"
        + escape(m["text"])
        + "</p>"
        for m in dialogue
    )
    return f'''<article class="{mode}">
    <header><div><h2>{mode.title()}</h2><small>{"Continuing Codex thread" if mode == "agent" else "Fresh session per turn"}</small></div><div class="total">{clock(total)}<small>active time</small></div></header>
    <section data-tab="result">{photo(model, header)}
    <h3>{header} &nbsp; · &nbsp; {number} checkpoints</h3><p>{escape(note)}</p>
    <div class="timing">{timing}</div>
    <details><summary>Full Outpace window</summary>{photo(file.with_suffix(".png"), "Native result")}</details>
    </section>
    <section data-tab="question" hidden>{photo(rows[0][0].with_suffix(".png"), "First response")}
    <h3>First response &nbsp; · &nbsp; {clock(first["elapsed"])}</h3><p>{escape(question)}</p></section>
    <section data-tab="steps" hidden>{story or "No saved checkpoints."}</section>
    <section data-tab="checks" hidden>{checks or "No final check receipt."}</section>
    <section data-tab="chat" hidden>{transcript}</section></article>'''


STYLE = """
*{box-sizing:border-box}body{background:#081116;color:#ecf5f4;font:16px/1.47 -apple-system,BlinkMacSystemFont,system-ui,sans-serif;margin:0}
main{max-width:1430px;margin:auto;padding:27px 38px}header,.row,nav{display:flex;justify-content:space-between;gap:18px;align-items:center}
nav{flex-wrap:wrap;justify-content:flex-start;gap:7px;margin:18px 0}
h1,h2,h3,p{margin:0}h1{font-size:32px;letter-spacing:-1px;font-weight:640;margin-top:3px}h2,.total{font-size:25px;line-height:1.1;font-weight:640}
h3{font-size:18px;letter-spacing:-.3px}p{margin:8px 0 13px;white-space:pre-wrap;color:#c1cfd3;overflow-wrap:anywhere}
small,footer{display:block;font-size:14px;line-height:1.45;font-weight:420;color:#a6b7bf;margin-top:5px}
strong{color:#5addc6;font-size:12px;letter-spacing:2px}.total{text-align:right;color:var(--accent);font-variant-numeric:tabular-nums}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:18px}article{min-width:0;border:1px solid #26383e;border-radius:17px;overflow:hidden;background:#101e25;--accent:#66e5ce}
.guided{--accent:#b5c9ff}article header{padding:17px 21px;border-top:3px solid var(--accent);background:#13232b}
section{padding:16px 21px}button{border:1px solid #33444b;background:#102029;color:#b9cace;border-radius:9px;padding:8px 15px;font:inherit;font-size:14px;cursor:pointer}
button.on{background:#70e2cd;color:#07211d;font-weight:650;border-color:transparent}button:hover,summary:hover{color:white;border-color:#76e6ce}
button.photo{background:#0b151a;width:100%;cursor:zoom-in;border-radius:10px;display:block;overflow:hidden;padding:0;margin:0 0 14px}
.photo img{display:block;width:100%;height:clamp(225px,31vh,390px);object-fit:contain}
.timing{font-size:14px}.row{padding:6px 0;border-top:1px solid #2b3b42;color:#b7cbd0}.row b{color:white;font-variant-numeric:tabular-nums}
details{margin-top:12px;color:#9bb1ba;font-size:14px}summary{cursor:pointer;margin-bottom:8px;color:var(--accent,#8cead7)}b{color:var(--accent)}
dialog{border:none;background:transparent;padding:0;max-width:98vw;max-height:98vh;cursor:zoom-out}dialog img{max-width:97vw;max-height:96vh;display:block}dialog::backdrop{background:#030709ee}footer{padding:10px 2px}
@media(max-width:760px){main{padding:20px 13px}.grid{grid-template-columns:1fr}h1{font-size:26px}nav button{padding:7px 10px}}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--title", default="Design trial")
    parser.add_argument("--agent", default="")
    parser.add_argument("--guided", default="")
    parser.add_argument("--notes", default="")
    args = parser.parse_args()
    a = records(args.folder / "agent", "agent")
    g = records(args.folder / "guided", "guided")
    if [r["text"] for _, r in a[:2]] != [r["text"] for _, r in g[:2]]:
        raise ValueError("The opening messages differ")
    brief = "\n\n".join(escape(r["text"]) for _, r in a[:2])
    tabs = "".join(
        f'<button data-view="{k}">{v}</button>'
        for k, v in [
            ("result", "Result"),
            ("question", "First question"),
            ("steps", "CAD steps"),
            ("checks", "Checks"),
            ("chat", "Conversation"),
        ]
    )
    page = f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
    <title>{escape(args.title)}</title><style>{STYLE}</style><main>
    <strong>OUTPACE &nbsp; / &nbsp; NATIVE MCP TEST</strong><h1>{escape(args.title)}</h1>
    <nav>{tabs}</nav><div class="grid">{card(a, args.agent)}{card(g, args.guided)}</div>
    <footer>{escape(args.notes)} Times are minutes and seconds from Send to idle, including retries and excluding time between messages. Click any view to enlarge.
    <details><summary>Same messages sent to both modes</summary><p>{brief}</p></details></footer></main>
    <dialog aria-label="Expanded view"><img alt="Expanded native capture"></dialog>"""
    page += """
    <script>
    function show(name){
      for(const s of document.querySelectorAll('section'))s.hidden=s.dataset.tab!==name;
      for(const b of document.querySelectorAll('nav button'))b.classList.toggle('on',b.dataset.view===name)
    }
    for(const b of document.querySelectorAll('nav button'))b.onclick=()=>show(b.dataset.view);
    show(location.hash.slice(1)||'result');
    const d=document.querySelector('dialog');
    for(const b of document.querySelectorAll('.photo'))b.onclick=()=>{d.firstChild.src=b.firstChild.src;d.showModal()};
    d.onclick=()=>d.close();
    </script></html>"""
    (args.folder / "comparison.html").write_text(page)


if __name__ == "__main__":
    main()
