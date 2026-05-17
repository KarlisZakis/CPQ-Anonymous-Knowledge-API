"""Minimal MCP stdio handshake test — verifies server starts and exposes the tool."""
import json
import subprocess
import sys


def main() -> None:
    proc = subprocess.Popen(
        [sys.executable, "sap_kb_mcp_server.py"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, bufsize=1,
    )
    assert proc.stdin and proc.stdout and proc.stderr

    def send(msg: dict) -> None:
        proc.stdin.write(json.dumps(msg) + "\n")
        proc.stdin.flush()

    def recv() -> dict:
        line = proc.stdout.readline()
        return json.loads(line) if line else {}

    send({
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "smoke", "version": "0.0"},
        },
    })
    init = recv()
    print("INITIALIZE result:", json.dumps(init, indent=2)[:400])

    send({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})

    send({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    tools = recv()
    print("\nTOOLS:", json.dumps(tools, indent=2)[:1500])

    proc.stdin.close()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
    err = proc.stderr.read()
    if err.strip():
        print("\nSTDERR:", err[:500])


if __name__ == "__main__":
    main()
