from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import argparse
import json
import threading
import time
import hmac

parser = argparse.ArgumentParser()
parser.add_argument("--config", required=True)
args = parser.parse_args()
config = json.loads(Path(args.config).read_text(encoding="utf-8-sig"))
started = time.monotonic()
used = set()
lock = threading.Lock()
server = None

class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        global used
        parts = self.path.split("/")
        kind = parts[3] if len(parts) > 3 else ""
        token = parts[4] if len(parts) > 4 else ""
        expected = {"auth": config["auth_path_token"], "video": config["video_path_token"]}
        paths = {"auth": config["auth_file"], "video": config["video_file"]}
        if time.monotonic() - started > 600:
            self.send_error(410, "expired")
            threading.Thread(target=server.shutdown, daemon=True).start()
            return
        if kind not in expected or not hmac.compare_digest(token, expected[kind]):
            self.send_error(404)
            return
        with lock:
            if kind in used:
                self.send_error(410, "already used")
                return
            used.add(kind)
        try:
            data = Path(paths[kind]).read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)
            self.wfile.flush()
            print(f"completed {kind} bytes={len(data)}", flush=True)
            with lock:
                done = len(used) == 2
            if done:
                threading.Timer(3, server.shutdown).start()
        except Exception as exc:
            print(f"transfer failed {kind} {type(exc).__name__}", flush=True)
            self.close_connection = True

server = ThreadingHTTPServer(("127.0.0.1", int(config["port"])), Handler)
server.timeout = 5
threading.Thread(target=lambda: (time.sleep(600), server.shutdown()), daemon=True).start()
print("temporary transfer server ready", flush=True)
server.serve_forever(poll_interval=0.2)
server.server_close()
print("temporary transfer server closed", flush=True)

