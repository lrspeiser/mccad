"""Exercise a clean real Codex CLI with a one-off key and a loopback Responses fixture."""

import json
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def run(app):
    with tempfile.TemporaryDirectory(prefix="New Outpace user ") as home:
        root = Path(home).resolve()
        codex = root / ".codex"
        codex.mkdir(mode=0o700)
        client = shutil.which("codex")
        api_key = secrets.token_urlsafe(40)
        env = {
            "HOME": str(root),
            "CODEX_HOME": str(codex),
            "MCCAD_OUT": str(root / "Workspace"),
            "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
            "LANG": "en_US.UTF-8",
            "DO_NOT_TRACK": "1",
            "NO_PROXY": "127.0.0.1,localhost",
        }
        calls = []

        def cli(*args, stdin=None):
            ret = subprocess.run(
                args,
                input=stdin or "",
                capture_output=True,
                check=False,
                env=env,
                cwd=root,
                text=True,
                timeout=60,
            )
            return ret.returncode, (ret.stdout + ret.stderr).replace(api_key, "[REDACTED]")

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def do_GET(self):
                self.send_error(426 if "responses" in self.path else 404)

            def do_POST(self):
                if self.headers.get("Authorization") != "Bearer " + api_key:
                    self.send_error(401)
                    return
                data = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                if self.headers.get("Content-Encoding") == "zstd":
                    data = subprocess.check_output(["zstd", "-qd"], input=data)
                body = json.loads(data)
                assert api_key not in str(body)
                names = [tool.get("name") for tool in body.get("tools", [])]
                assert "mcp__outpace" in names or "mcp__outpace__viewer_context" in names
                out = any(
                    "viewer_open" in str(x) and "false" in str(x)
                    for x in body.get("input", [])
                    if "output" in x
                )
                calls.append(out)
                if len(calls) > 3:
                    self.send_error(400)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Connection", "close")
                self.end_headers()

                def send(kind, **fields):
                    row = {"type": kind, **fields}
                    self.wfile.write(
                        ("event: " + kind + "\ndata: " + json.dumps(row) + "\n\n").encode()
                    )

                rid = "resp_test" + str(len(calls))
                send(
                    "response.created", response={"id": rid, "status": "in_progress", "output": []}
                )
                if len(calls) == 1:
                    item = {
                        "type": "function_call",
                        "id": "fc_test1",
                        "name": "mcp__outpace__viewer_context",
                        "arguments": json.dumps({"request": {}}),
                        "call_id": "call_test_1",
                    }
                    if "mcp__outpace" in names:
                        item.update(namespace="mcp__outpace", name="viewer_context")
                else:
                    item = {
                        "type": "message",
                        "role": "assistant",
                        "id": "msg_test1",
                        "content": [
                            {
                                "type": "output_text",
                                "text": "Verified viewer is closed."
                                if out
                                else "No viewer result.",
                            }
                        ],
                    }
                send("response.output_item.done", output_index=0, item=item)
                send(
                    "response.completed",
                    response={
                        "id": rid,
                        "object": "response",
                        "status": "completed",
                        "output": [item],
                    },
                )

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as service:
            base = "http://127.0.0.1:" + str(service.server_port) + "/v1"
            env["OPENAI_BASE_URL"] = base
            threading.Thread(target=service.serve_forever, daemon=True).start()
            (codex / "config.toml").write_text(
                'cli_auth_credentials_store = "file"\nopenai_base_url = "'
                + base
                + '"\n[analytics]\nenabled = false\n'
            )
            rc, s = cli(client, "login", "status")
            assert rc and "not logged in" in s.lower(), (rc, s[:104])
            print("Started signed out", flush=True)
            binary = app / "Contents/MacOS/McCAD"
            rc, cmd = cli(binary, "--mcp-config", "codex")
            assert rc == 0 and api_key not in cmd
            args = shlex.split(cmd)
            assert args[5:] == [
                "/usr/bin/env",
                "MCCAD_OUT=" + str(root / "Workspace"),
                str(binary),
                "--mcp",
            ]
            assert args[:5] == ["codex", "mcp", "add", "outpace", "--"]
            rc, s = cli(client, *args[1:])
            assert rc == 0, s[:179]
            rc, s = cli(client, "login", "status")
            assert rc and "not logged in" in s.lower()
            rc, s = cli(client, "login", "--with-api-key", stdin=api_key + "\n")
            assert rc == 0, s[:105]
            rc, s = cli(client, "login", "status")
            assert rc == 0 and "api key" in s.lower()
            print("Codex registered the app and accepted fresh API-key auth", flush=True)
            rc, s = cli(
                client,
                "exec",
                "--skip-git-repo-check",
                "--ephemeral",
                "--json",
                "--sandbox",
                "read-only",
                "-c",
                'mcp_servers.outpace.enabled_tools=["viewer_context"]',
                "-c",
                'mcp_servers.outpace.default_tools_approval_mode="approve"',
                "-c",
                "mcp_servers.outpace.required=true",
                "-c",
                'model_provider="openai"',
                "-m",
                "gpt-5.2",
                "Read Outpace viewer_context once and report whether the viewer is open.",
            )
            assert rc == 0 and calls == [False, True], (
                "Missing authenticated request or viewer result"
            )
            assert '"tool":"viewer_context"' in s and '"viewer_open":false' in s
            assert (root / "Workspace" / "desktop").is_dir()
            for p in [*(root / "Workspace").rglob("*"), codex / "config.toml"]:
                if p.is_file():
                    assert api_key.encode() not in p.read_bytes()
            print(
                "PASS new credential verified at loopback, app called by actual CLI, returned viewer_open=false, no credential in project or MCP config",
                flush=True,
            )
            rc, _ = cli(client, "logout")
            assert rc == 0 and cli(client, "login", "status")[0] != 0
            service.shutdown()


if __name__ == "__main__":
    run(Path(sys.argv[1]).resolve())
