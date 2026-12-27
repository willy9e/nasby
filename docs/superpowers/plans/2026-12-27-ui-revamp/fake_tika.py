import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
class H(BaseHTTPRequestHandler):
    def log_message(self,*a): pass
    def _s(self,o):
        b=json.dumps(o).encode(); self.send_response(200); self.send_header("Content-Type","application/json"); self.send_header("Content-Length",str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self): self._s({})
    def do_PUT(self):
        raw=self.rfile.read(int(self.headers.get("Content-Length",0)))
        self._s([{"Content-Type":"text/plain","tk:content":"" if raw[:2]==b"\xff\xd8" else raw.decode(errors="ignore")[:2000]}])
    do_POST=do_PUT
ThreadingHTTPServer(("127.0.0.1",9998),H).serve_forever()
