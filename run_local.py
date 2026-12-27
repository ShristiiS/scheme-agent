"""The website on your own computer: python run_local.py, then open http://localhost:8000"""
import os
from http.server import ThreadingHTTPServer
import webapp
from webapp import handler

PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "public", "index.html")


class Local(handler):
    def do_GET(self):
        if self.path.startswith("/api/"):
            return super().do_GET()
        if self.path.split("?")[0] not in ("/", "/index.html"):
            return self._send(404, b"Not found", "text/plain")
        with open(PAGE, "rb") as f:
            self._send(200, f.read(), "text/html")


if __name__ == "__main__":
    webapp.SHOW = True
    print("Open http://localhost:8000 in Chrome. Press Ctrl+C here to stop.")
    ThreadingHTTPServer(("127.0.0.1", 8000), Local).serve_forever()
