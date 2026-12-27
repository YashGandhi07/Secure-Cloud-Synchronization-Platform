"""The management portal on this computer: portal/serve.py [--local] [--port 8099], then http://127.0.0.1:8099

Supabase's Free plan can't host web pages, so they are served here; all data comes from the project itself. --local uses the
local Supabase instead of the project in cloud.json. Only this computer can reach the pages."""
import argparse
import json
import subprocess
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--local", action="store_true")
    p.add_argument("--port", type=int, default=8099)
    a = p.parse_args()
    if a.local:
        out = subprocess.run([HERE.parent / "scripts/supabase.sh", "status", "-o", "json"], capture_output=True, text=True, check=True).stdout
        s = json.loads(out[out.index("{"):])
        cloud = {"name": "local", "url": s["API_URL"], "key": s.get("PUBLISHABLE_KEY") or s["ANON_KEY"]}
    else:
        cloud = json.loads((HERE / "cloud.json").read_text())
    pages = {"/": ("index.html", "text/html"), "/portal.js": ("portal.js", "text/javascript"), "/portal.css": ("portal.css", "text/css")}

    class Pages(SimpleHTTPRequestHandler):
        def do_GET(self) -> None:
            path = self.path.split("?")[0]
            if self.headers.get("Host") != f"127.0.0.1:{a.port}" or path not in (*pages, "/cloud.json"):      # the first stops DNS rebinding
                return self.send_error(404)
            name, kind = pages.get(path, ("", "application/json"))
            body = (HERE / name).read_bytes() if name else json.dumps(cloud).encode()
            self.send_response(200)
            for k, v in {"Content-Type": f"{kind}; charset=utf-8", "Content-Length": str(len(body)), "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
                         "Content-Security-Policy": f"default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self' {cloud['url']}; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"}.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        do_HEAD = do_GET

        def log_message(self, *_: object) -> None:
            pass
    print(f"http://127.0.0.1:{a.port}  ({cloud['name']}; Ctrl-C ends it)", flush=True)
    ThreadingHTTPServer(("127.0.0.1", a.port), Pages).serve_forever()


if __name__ == "__main__":
    main()
