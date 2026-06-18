from http.server import BaseHTTPRequestHandler, HTTPServer

from app.controllers.item_controller import ItemController
from app.views import json_view

HOST = "localhost"
PORT = 8000


class AppHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        result = ItemController.handle_get(self.path)
        if result is None:
            result = json_view.error(404, {"error": "Not found"})

        status, headers, body = result
        self.send_response(status)
        for key, value in headers.items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args) -> None:
        print(f"[{self.log_date_time_string()}] {format % args}")


def main() -> None:
    server = HTTPServer((HOST, PORT), AppHandler)
    print(f"Serving on http://{HOST}:{PORT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
        server.server_close()


if __name__ == "__main__":
    main()
