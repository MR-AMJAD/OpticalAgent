"""Requests to the local server: the limit is exact, a refusal reaches the sender, and saving works while the projects are read."""
import http.client
import http.server
import json
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from opticalagent.gui import server
from opticalagent.gui.server import MAX_BODY, serve

BLOCK = b" " * 65536


class Requests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.httpd, cls.app, cls.url = serve(0, cls.dir.name)
        cls.port, cls.errors = cls.httpd.server_port, []
        cls.httpd.handle_error = lambda *a: cls.errors.append(a)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.pid = cls.app.ws.list()[0]["id"]

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.dir.cleanup()

    def setUp(self):
        self.before = self.files()

    def tearDown(self):
        """After every case: no program error, stored projects unchanged, and the next request is answered."""
        self.assertEqual(self.errors, [])
        self.assertEqual(self.files(), self.before)
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        c.request("GET", "/api/projects")
        self.assertEqual(c.getresponse().status, 200)
        c.close()

    def files(self):
        return {f.name: f.read_bytes() for f in self.app.ws.projects.iterdir()}

    def open(self, size, path="/api/action/alignment_overview", more=""):
        c = socket.create_connection(("127.0.0.1", self.port), timeout=30)
        self.addCleanup(c.close)
        c.sendall(f"POST {path} HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nContent-Type: application/json\r\n".encode() + (f"Content-Length: {size}\r\n" if size is not None else "").encode() + f"{more}\r\n".encode())
        return c

    @staticmethod
    def fill(c, size, start=b"{}"):
        """Sends a JSON object followed by blanks, the whole announced size, before any answer is read."""
        c.sendall(start)
        left = size - len(start)
        while left > 0:
            c.sendall(BLOCK[:left])
            left -= len(BLOCK)

    @staticmethod
    def answer(c):
        r = http.client.HTTPResponse(c)
        r.begin()
        return r.status, json.loads(r.read()), r.getheader("Connection")

    def test_limit_is_exact(self):
        for size in (MAX_BODY - 1, MAX_BODY):
            c = self.open(size)
            self.fill(c, size)
            st, d, connection = self.answer(c)
            self.assertEqual((st, connection), (200, None), size)
            self.assertIsInstance(d, dict)

    def test_refusal_always_arrives(self):
        for size in (MAX_BODY + 1, 4_100_000, 5_000_000, 10_000_000):
            for wait in (0, 0.05):
                for _ in range(5):
                    c = self.open(size)
                    time.sleep(wait)
                    self.fill(c, size)
                    st, d, connection = self.answer(c)
                    self.assertEqual((st, connection), (413, "close"), size)
                    self.assertIn("4,000,000", d["error"])

    def test_the_sender_closes_first(self):
        """The answer ends by its length.  If the server ended the connection first, Windows would keep the port pair and let a later connection wait."""
        c = self.open(MAX_BODY + 1)
        self.fill(c, MAX_BODY + 1)
        self.assertEqual(self.answer(c)[0], 413)
        c.settimeout(0.5)                          # shorter than REST_IDLE_S
        with self.assertRaises(TimeoutError):
            c.recv(1)

    def together(self, *work):
        """Runs all functions at once and gives their results.  Every thread is waited for, and an error in any of them fails the test with its stage."""
        out, stage = [None] * len(work), ["not started"] * len(work)

        def one(i):
            try:
                out[i] = work[i](lambda name: stage.__setitem__(i, name))
            except BaseException as e:
                out[i] = e
        threads = [threading.Thread(target=one, args=(i,)) for i in range(len(work))]
        try:
            [t.start() for t in threads]
        finally:
            [t.join(90) for t in threads if t.ident]
        self.assertEqual([i for i, t in enumerate(threads) if t.is_alive()], [], f"still running at: {stage}")
        bad = [f"{i} at {stage[i]}: {type(r).__name__}: {r}" for i, r in enumerate(out) if isinstance(r, BaseException)]
        self.assertEqual(bad, [])
        return out

    def test_several_senders_at_once(self):
        def sender(at):
            at("connect")
            c = self.open(10_000_000)
            at("request")
            self.fill(c, 10_000_000)
            at("reply")
            return self.answer(c)[0]

        def ordinary(at):
            at("connect")
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
            c.connect()
            at("request")
            c.request("GET", "/api/projects")
            at("reply")
            status = c.getresponse().status
            c.close()
            return status
        self.assertEqual(self.together(*[sender] * 8, ordinary), [413] * 8 + [200])

    def test_connections_wait_for_a_busy_server(self):
        """Nobody accepts for a moment.  With the short default queue, Windows refuses the seventh connection and tries again only after half a second."""
        self.assertEqual(self.httpd.request_queue_size, 64)
        s = server.LocalServer(("127.0.0.1", 0), http.server.BaseHTTPRequestHandler)
        self.addCleanup(s.server_close)

        def connect(at):
            at("connect")
            c = socket.create_connection(s.server_address, timeout=20)
            self.addCleanup(c.close)
            return True
        self.assertEqual(self.together(*[connect] * 40), [True] * 40)

    def test_saving_while_the_projects_are_read(self):
        """Windows refuses to replace a file that is open.  Every save is answered with 200, every list is complete, and the file holds the last save."""
        pid = self.app.ws.create("Read and saved")
        self.addCleanup(lambda: self.app.ws.path(pid).unlink(missing_ok=True))
        p, stop = self.app.ws.load(pid), threading.Event()
        p.pop("changed_outside")
        count = len(self.files())

        def ask(method, path, body=None):
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
            try:
                c.request(method, path, body, {"Content-Type": "application/json"} if body else {})
                r = c.getresponse()
                return r.status, json.loads(r.read())
            finally:
                c.close()

        def write(at):
            try:
                for i in range(60):
                    at(f"save {i}")
                    st, d = ask("POST", f"/api/projects/{pid}/save", json.dumps(p | {"name": f"save {i}"}))
                    if st != 200:
                        raise AssertionError(f"{st}: {d}")
            finally:
                stop.set()

        def read(at):
            n = 0
            while not stop.is_set():
                at(f"list {n}")
                st, d = ask("GET", "/api/projects")
                if st != 200 or len(d) != count or any("error" in x for x in d):
                    raise AssertionError(f"{st}: {d}")
                n += 1
            return n
        self.together(write, read, read, read)
        self.assertEqual(self.app.ws.load(pid)["name"], "save 59")
        self.app.ws.path(pid).unlink()

    def test_a_refusal_ends(self):
        with mock.patch.multiple(server, REST_BYTES=1_000_000, REST_IDLE_S=0.3):
            c, t0 = self.open(10 ** 15), time.monotonic()
            with self.assertRaises(OSError):
                self.fill(c, 10 ** 15)
            self.assertLess(time.monotonic() - t0, 20)

    def test_a_file_that_cannot_be_written_is_told(self):
        data = json.dumps(self.app.ws.load(self.pid) | {"name": "Changed"}).encode()
        with mock.patch.object(Path, "replace", side_effect=PermissionError(13, "Access is denied", self.dir.name)):
            c = self.open(len(data), f"/api/projects/{self.pid}/save")
            c.sendall(data)
            st, d, _ = self.answer(c)
        self.assertEqual(st, 500)
        self.assertIn("Access is denied", d["error"])
        self.assertNotIn(Path(self.dir.name).name, d["error"])
        self.assertFalse(self.app.ws.path(self.pid).with_suffix(".tmp").exists())


if __name__ == "__main__":
    unittest.main()
