from __future__ import annotations

import argparse
import os
import uvicorn


def main() -> None:
    parser = argparse.ArgumentParser(description="AI WINDOWS Backend CLI")
    sub = parser.add_subparsers(dest="cmd")

    serve_p = sub.add_parser("serve", help="Run the AI WINDOWS FastAPI & WebSocket brain")
    serve_p.add_argument("--host", default=os.getenv("AI_WINDOWS_HOST", "127.0.0.1"))
    serve_p.add_argument("--port", type=int, default=int(os.getenv("AI_WINDOWS_PORT", "8765")))

    args = parser.parse_args()
    if args.cmd == "serve" or args.cmd is None:
        host = getattr(args, "host", "127.0.0.1")
        port = getattr(args, "port", 8765)
        uvicorn.run("ai_windows.api.app:create_app", factory=True, host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
