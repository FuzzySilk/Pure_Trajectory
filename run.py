"""Start the local application: python run.py [--port 8741]."""
import argparse

import uvicorn

from app.main import create_app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Pure Trajectory local application")
    parser.add_argument("--port", type=int, default=8741)
    args = parser.parse_args()
    print("Pure Trajectory: http://127.0.0.1:%d" % args.port)
    application = create_app()
    server = uvicorn.Server(uvicorn.Config(application, host="127.0.0.1", port=args.port, log_level="info"))
    application.state.shutdown_callback = lambda: setattr(server, "should_exit", True)
    server.run()
