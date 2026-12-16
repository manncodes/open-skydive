"""Check the packaged dashboard without starting a desktop or an inference server."""

import http.client
import re
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from open_skydive import server


class DashboardTests(unittest.TestCase):
    def test_relaunch_cannot_bind_a_second_live_dashboard(self):
        with ThreadingHTTPServer(("127.0.0.1", 0), server.Handler) as first:
            with self.assertRaises(OSError):
                with server.DashboardServer(first.server_address, server.Handler):
                    self.fail("A second launch could start another VM on the same port")

    def test_dashboard_loads_every_local_asset(self):
        with server.DashboardServer(("127.0.0.1", 0), server.Handler) as httpd:
            origin = f"http://127.0.0.1:{httpd.server_port}"
            with patch.object(server, "URL", origin):
                worker = threading.Thread(target=httpd.serve_forever, args=(0.05,), daemon=True)
                worker.start()
                try:

                    def get(path):
                        client = http.client.HTTPConnection(
                            "127.0.0.1", httpd.server_port, timeout=3
                        )
                        try:
                            client.request("GET", path)
                            response = client.getresponse()
                            self.assertEqual(response.status, 200, path)
                            return response.read().decode("utf8")
                        finally:
                            client.close()

                    page = get("/")
                    self.assertIn(server.TOKEN, page)
                    self.assertIn("Open Skydive", page)
                    assets = re.findall(r'(?:src|href)="([^"]+\.(?:js|css))"', page)
                    self.assertCountEqual(assets, ["app.js", "app.css"])
                    for asset in assets:
                        self.assertGreater(len(get("/" + asset)), 100)
                finally:
                    httpd.shutdown()
                    worker.join(timeout=1)
