"""Local application server (standard library only).

    python -m opticalagent.gui [--port 8770] [--workspace DIR] [--open] [--records FILE] [--catalog FILE] [--workers N]

The server binds to this computer only.  It refuses requests whose Host header is not local (DNS rebinding) and
state-changing requests from another origin, serves files only from its own static folder and the workspace, loads no
external resource and makes no network call.  External commercial applications are detected, never started.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import platform
import re
import threading
import time
import webbrowser
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

import opticalagent_core
import optomechanicaldesigner
import threephotonsim
import wavefrontlab

from .. import __version__
from ..adapters.capability import LABELS, all_tools
from ..app.registry import default_registry
from opticalagent_core.runs import InputError, execute
from ..assistant import spec as design_spec
from ..assistant import workflow as wf
from optomechanicaldesigner import assembly as asm
from optomechanicaldesigner.lenscell import cadquery_available
from opticalagent_core.digest import pretty_json
from opticalagent_core.provenance import DESCRIPTIONS
from ..components import Catalog, CatalogError
from ..redesign import replay as replay_redesign
from . import alignment as al
from . import coupled as cd
from . import redesign as rd
from . import reporting
from . import selection as cs
from .modules import (COMPENSATORS, MODULES, OBJECTIVES, SYSTEM_PRESETS, Cancelled, ViewError, build_assembly, compute,
                      finite, resolve, schema)
from .workspace import INPUT_STATUSES, SCHEMA, TEMPLATES, Workspace

STATIC = Path(__file__).resolve().parent / "static"
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".svg": "image/svg+xml", ".json": "application/json", ".pdf": "application/pdf", ".md": "text/plain; charset=utf-8"}
MAX_BODY = 4_000_000                       # largest request that is accepted
REST_BYTES, REST_IDLE_S, REST_S = 64_000_000, 2.0, 10.0      # what is still read and forgotten after a refusal; then the connection is cut
SAFE = re.compile(r"^[A-Za-z0-9_.-]{1,120}$")
EXAMPLES = (
    "Design a Gaussian beam expander for a 1030 nm laser with a 3 mm input beam and a 12 mm output beam.",
    "Design a three-photon microscope with a 1700 nm excitation wavelength, NA 0.95 water immersion objective and a "
    "minimum 300 \u00b5m scanning field.",
    "Optimize a microscope relay for at least 75% transmission while limiting pupil walk to 10%.",
    "Design a lens cell for a 25.4 mm reference lens.",
    "Estimate assembly yield for a microscope with specified manufacturing tolerances.")


def running_versions() -> dict:
    """Versions of the modules loaded in this process, not of what is installed or stored elsewhere."""
    return {"opticalagent": __version__} | {m.__name__.replace("opticalagent_core", "opticalagent-core"): m.__version__ for m in (
        opticalagent_core, threephotonsim, wavefrontlab, optomechanicaldesigner)}


class LocalServer(ThreadingHTTPServer):
    """One server per port.  On Windows the default address reuse would let a second copy share the port, and the browser
    could then show another version than the one just started."""
    daemon_threads = True
    allow_reuse_address = os.name != "nt"
    request_queue_size = 64                    # connections that wait to be accepted; with the default of 5, Windows refuses the next one of a busy moment


class App:
    """Application state: workspace, engine registry, background jobs and open design sessions."""

    def __init__(self, workspace: Path, records: Path | None = None, catalogs=(), workers: int = 1):
        self.ws = Workspace(workspace)
        self.records = records
        self.reg = default_registry()
        self.jobs: dict = {}
        self.sessions: dict = {}
        self.studies: dict = {}                    # complete redesign results by digest, for acceptance
        self.catalog = Catalog.load(catalogs)      # synthetic components, plus the files named at the start
        self.selections: dict = {}                 # complete selection results by digest, for downloads
        self.coupled = cd.Desk(self.ws.results, self.catalog, workers)
        self.bench = al.Bench()
        self.lock = threading.Lock()
        self.count = 0

    def new_id(self, prefix: str) -> str:
        with self.lock:
            self.count += 1
            return f"{prefix}{self.count}"

    # ------------------------------------------------------------------ static description
    def bootstrap(self) -> dict:
        public = {"beam_expander", "vector_focus", "adaptive_optics", "slm_calibration", "scan_microscope", "relay_search",
                  "lens_cell", "scan_tolerance"}
        ext = [{**s, "inputs": self.reg.get(s["name"]).inputs, "validity": self.reg.get(s["name"]).validity}
               for s in self.reg.list() if s["name"] not in public]
        return {"version": __version__, "packages": running_versions(), "python": platform.python_version(), "modules": schema(), "system_presets": SYSTEM_PRESETS,
                "objectives": {k: dict(zip(("objective_NA", "objective_magnification", "tube_reference_mm", "n_medium"), v))
                               for k, v in OBJECTIVES.items()},
                "templates": list(TEMPLATES), "statuses": {k: DESCRIPTIONS[k] for k in INPUT_STATUSES},
                "redesign": rd.description(), "selection": cs.description(self.catalog), "coupled": self.coupled.description(), "compensators": COMPENSATORS, "examples": EXAMPLES, "tools": self.tools(), "engines": self.reg.list(),
                "capability_states": {k.value: v for k, v in LABELS.items()}, "extensions": ext,
                "extension_errors": self.reg.extension_errors,
                "design_tasks": {k: {"title": t.title, "fields": {f.name: {"title": f.title, "unit": f.unit, "kind": f.kind,
                                                                          "choices": list(f.choices)} for f in t.fields}}
                                 for k, t in design_spec.TASKS.items()}}

    def tools(self) -> list:
        cq = cadquery_available()
        return all_tools(self.records) + [
            {"tool": "CadQuery", "state": "available" if cq else "not_installed",
             "label": "Available (Python library)" if cq else "Not installed",
             "detail": "STEP export and B-rep checks enabled" if cq else "STEP export and B-rep checks disabled; the "
             "calculated profiles still work", "verified_analyses": [], "policy": "runs inside this program"}]

    # ------------------------------------------------------------------ jobs
    def start(self, kind: str, work) -> str:
        jid = self.new_id("job")
        job = {"id": jid, "kind": kind, "status": "running", "done": 0, "total": 0, "note": "", "result": None, "error": None,
               "cancel": False, "t0": time.time()}
        self.jobs[jid] = job

        def progress(d, t, note=""):
            job["done"], job["total"], job["note"] = d, t, note

        def run():
            try:
                job["result"] = work(progress, lambda: job["cancel"])
                job["status"] = "finished"
            except Cancelled:
                job["status"] = "cancelled"
            except (ViewError, asm.CadUnavailable) as e:
                job["status"], job["error"] = "failed", str(e)
            except Exception as e:  # reported to the user, never swallowed
                job["status"], job["error"] = "failed", f"{type(e).__name__}: {e}"
            job["elapsed_s"] = round(time.time() - job["t0"], 2)
        threading.Thread(target=run, daemon=True).start()
        return jid

    def job(self, jid: str) -> dict:
        j = self.jobs[jid]
        return {k: v for k, v in j.items() if k not in ("t0", "cancel")} | {
            "elapsed_s": j.get("elapsed_s", round(time.time() - j["t0"], 2))}

    def start_job(self, kind: str, body: dict) -> str:
        if kind == "tolerance":
            x, scope = body.get("inputs", {}), body.get("scope", {})
            resolve(MODULES["tolerance"], x)
            resolve(MODULES["microscope"], scope)
            return self.start(kind, lambda p, c: compute("tolerance", x, scope=scope, progress=p, cancelled=c))
        if kind == "cad_check":
            x = resolve(MODULES["cad"], body.get("inputs", {}))
            return self.start(kind, lambda p, c: finite(asm.cad_check(build_assembly(x))))
        if kind == "report":
            pid, sections = body["project"], [s for s in body.get("sections", []) if s in reporting.ORDER]
            if not sections:
                raise ViewError("choose at least one section")
            proj = self.ws.load(pid)
            results = {}
            tj = self.jobs.get(body.get("tolerance_job") or "")
            if tj and tj["status"] == "finished" and tj["kind"] == "tolerance":
                results["tolerance"] = tj["result"]
            return self.start(kind, lambda p, c: reporting.write(self.ws.reports / pid, proj, sections, results, p))
        if kind == "redesign":
            case = rd.check_case(body.get("case"))
            return self.start(kind, lambda p, c: finite(rd.view(self.study(case))))
        if kind == "selection":
            request = cs.prepare(self.catalog, body.get("request"))
            return self.start(kind, lambda p, c: finite(cs.view(self.catalog, self.keep(cs.select(self.catalog, request)))))
        if kind in ("coupled_candidates", "coupled_robust", "coupled_verify", "coupled_cad"):
            b, key, desk = cd.check_block(body.get("block")), body.get("design"), self.coupled
            desk.inputs(b)
            work = {"coupled_candidates": lambda p, c: desk.candidates(b, p, c), "coupled_robust": lambda p, c: desk.robustness(b, p, c),
                    "coupled_verify": lambda p, c: desk.verify(b, key, p, c), "coupled_cad": lambda p, c: desk.cad_check(b, key)}[kind]
            return self.start(kind, lambda p, c: finite(work(p, c)))
        if kind == "alignment_yield":
            changes, samples = body.get("hardware"), body.get("samples")
            al.hardware(changes)
            return self.start(kind, lambda p, c: finite(self.bench.yields(changes, samples, p, c)))
        if kind == "coupled_report":
            pid, proj = body["project"], self.ws.load(body["project"])
            if not proj["coupled"]:
                raise ViewError("this project has no coupled design yet")
            return self.start(kind, lambda p, c: self.coupled.report(self.ws.coupled / pid, proj["name"], proj["coupled"], p))
        if kind == "redesign_report":
            pid, proj = body["project"], self.ws.load(body["project"])
            if not proj["redesign"]:
                raise ViewError("this project has no diagnosis case yet")
            title = proj["name"] + (f": {proj['redesign']['title']}" if proj["redesign"]["title"] else "")
            return self.start(kind, lambda p, c: rd.write(self.ws.redesigns / pid, title, proj["redesign"]))
        if kind == "redesign_replay":
            self.ws.path(body["project"])
            if not SAFE.match(str(body.get("folder", ""))):
                raise ViewError("unknown saved redesign")
            f = self.ws.redesigns / body["project"] / body["folder"] / "result.json"
            if not f.is_file():
                raise ViewError("unknown saved redesign")
            stored = json.loads(f.read_text(encoding="utf-8"))
            return self.start(kind, lambda p, c: replay_redesign(stored) | {"folder": body["folder"]})
        raise ViewError(f"unknown job {kind!r}")

    def keep(self, r: dict) -> dict:
        with self.lock:
            self.selections[r["result_sha256"]] = r
            for k in list(self.selections)[:-20]:
                del self.selections[k]
        return r

    def selection_file(self, b: dict) -> tuple:
        r = self.selections.get(str(b.get("result_sha256")))
        if r is None:
            raise ViewError("select the components again before exporting")
        return cs.export(self.catalog, r, str(b.get("what")), b.get("pair"), b.get("tube"))

    def study(self, case: dict) -> dict:
        r = rd.run(case)
        with self.lock:
            self.studies[r["result_sha256"]] = r
            for k in list(self.studies)[:-40]:
                del self.studies[k]
        return r

    def reports(self, pid: str, root: Path | None = None) -> list:
        self.ws.path(pid)
        d = (root or self.ws.reports) / pid
        return [{"folder": f.name, "files": sorted(x.name for x in f.iterdir())}
                for f in sorted(d.iterdir(), reverse=True)] if d.is_dir() else []

    # ------------------------------------------------------------------ actions
    def action(self, name: str, b: dict) -> dict:
        def engine(eng, inputs):
            try:
                return finite(execute(self.reg, eng, inputs))
            except InputError as e:
                raise ViewError(str(e)) from e
        if name == "expander_search":
            x = resolve(MODULES["beam"], b)
            return engine("beam_expander", {"wavelength_nm": x["wavelength_nm"], "input_diameter_mm": x["input_diameter_mm"],
                                            "output_diameter_mm": x["target_diameter_mm"], "max_candidates": 8})
        if name == "relay_search":
            from ..microscope import scanning as sc
            from .modules import _scope
            x = resolve(MODULES["microscope"], b)
            r = sc.search_relay(_scope(x), x["min_transmission_pct"] / 100, x["max_walk_pct"], x["min_fov_um"],
                                (x["fill_min"], x["fill_max"]))
            return finite({"outputs": r, "engine": "relay_search"})
        if name == "redesign_case":
            return rd.case_from_page(str(b.get("page")), b.get("inputs") or {})
        if name == "redesign_accept":
            study = self.studies.get(str(b.get("result_sha256")))
            if study is None:
                raise ViewError("calculate the redesign again before accepting a design")
            return rd.accepted_block(study, str(b.get("proposal", "")), str(b.get("acknowledged", "")))
        if name == "selection_read":
            return cs.read(b.get("text"))
        if name == "coupled_read":
            return cd.read(b.get("text"))
        if name == "coupled_state":
            return self.coupled.state(b.get("block"))
        if name == "coupled_design":
            return self.coupled.design(b.get("block"), b.get("design"))
        if name == "alignment_overview":
            return self.bench.overview()
        if name == "alignment_assembly":
            return finite(self.bench.assembly(b.get("assembly"), b.get("hardware")))
        if name == "extension":
            if b.get("engine") not in self.reg.engines:
                raise ViewError("unknown engine")
            return engine(b["engine"], b.get("inputs", {}))
        raise ViewError(f"unknown action {name!r}")

    def step_file(self, b: dict) -> bytes:
        x = resolve(MODULES["cad"], b)
        try:
            a = build_assembly(x)
            f = self.ws.root / f"{self.new_id('export')}.step"
            asm.export_step(a, f)
        except asm.CadUnavailable as e:
            raise ViewError(str(e)) from e
        except ValueError as e:
            raise ViewError(str(e)) from e
        data = f.read_bytes()
        f.unlink()
        return data

    # ------------------------------------------------------------------ design assistant
    def session_view(self, sid: str) -> dict:
        s = self.sessions[sid]
        spec = s.spec
        titles = {f.name: f for f in design_spec.TASKS[spec.task].fields} if spec.task else {}
        items = [{"name": i.name, "title": titles[i.name].title if i.name in titles else i.name, "value": i.value,
                  "unit": i.unit, "status": i.status, "source": i.source, "note": i.note} for i in spec.items.values()]
        return finite({"id": sid, "text": s.text, "summary": s.summary(), "items": items, "missing": spec.missing,
                       "ambiguities": spec.ambiguities, "task_candidates": spec.task_candidates, "result": s.result,
                       "error": s.error, "budget": s.budget, "events": len(s.events), "provider": s.provider})

    def assistant(self, sid: str | None, act: str, b: dict) -> dict:
        try:
            if act == "new":
                text = str(b.get("text", "")).strip()
                if not text:
                    raise ViewError("enter a request first")
                sid = self.new_id("d")
                self.sessions[sid] = wf.interpret(text[:4000])
                return self.session_view(sid)
            s = self.sessions[sid]
            if act == "provide":
                s.provide(b["field"], b["value"], b.get("unit") or None, bool(b.get("measured")))
            elif act == "assume":
                s.edit_assumption(b["field"], b["value"], b.get("unit") or None)
            elif act == "defaults":
                s.accept_defaults()
            elif act == "task":
                s.choose_task(b["task"])
            elif act == "budget":
                s.set_budget(b["budget"])
            elif act == "confirm":
                s.confirm(b["spec_digest"])
            elif act == "run":
                s.execute(self.reg)
            elif act == "save":
                folder = f"{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}_{s.spec.digest()[:8]}"
                s.save(self.ws.designs / folder)
                return {**self.session_view(sid), "saved": folder}
            elif act == "replay":
                if not SAFE.match(str(b.get("folder", ""))):
                    raise ViewError("unknown saved design")
                return {"replay": wf.replay(self.ws.designs / b["folder"], self.reg)}
            else:
                raise ViewError(f"unknown step {act!r}")
        except (wf.WorkflowError, wf.BudgetError) as e:
            raise ViewError(str(e)) from e
        except KeyError as e:
            if sid in self.sessions:
                raise ViewError(f"missing or unknown field {e}") from e
            raise
        return self.session_view(sid)


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        server_version = "OpticalAgent"
        sys_version = ""
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def handle(self):
            try:
                super().handle()
            except ConnectionError:                # the page was closed or cancelled the request; nobody is left to answer
                pass

        def reply(self, code: int, data: bytes, ctype: str, extra: dict | None = None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "SAMEORIGIN")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                             "img-src 'self' data: blob:; object-src 'none'; base-uri 'none'; form-action 'none'")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            if self.close_connection:
                self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(data)

        def ok(self, obj, code: int = 200):
            self.reply(code, json.dumps(finite(obj), separators=(",", ":")).encode(), "application/json")

        def fail(self, code: int, msg: str, fields: dict | None = None):
            self.ok({"error": msg, "fields": fields or {}}, code)

        def local(self) -> bool:
            host = (self.headers.get("Host") or "").rsplit(":", 1)
            return host[0] in ("127.0.0.1", "localhost") and (len(host) == 1 or host[1] == str(self.server.server_port))

        def same_origin(self) -> bool:
            o = self.headers.get("Origin")
            return o is None or o in (f"http://127.0.0.1:{self.server.server_port}",
                                      f"http://localhost:{self.server.server_port}")

        def file(self, root: Path, rel: list, download: bool = False):
            p = root.joinpath(*rel).resolve()
            if root.resolve() not in p.parents or not p.is_file():
                raise KeyError("/".join(rel))
            extra = {"Content-Disposition": f'attachment; filename="{p.name}"'} if download else {}
            self.reply(200, p.read_bytes(), TYPES.get(p.suffix, "application/octet-stream"), extra)

        def discard(self):
            """Read and forget the body of a refused request: closing with unread data resets the connection, and the answer can be lost."""
            try:
                left = min(int(self.headers.get("Content-Length") or 0), MAX_BODY)
                self.connection.settimeout(2)
                while left > 0 and (part := self.rfile.read1(min(left, 65536))):
                    left -= len(part)
            except (OSError, ValueError):
                pass

        def refuse(self, code: int, msg: str):
            """Answers at once, then reads what still arrives in small pieces.  Closing with unread data resets the connection, and the answer can be lost.
            The sender closes first: a side that ends first keeps the port pair for minutes, and Windows then leaves a new connection from the same port waiting for 20 s."""
            self.close_connection = True
            self.connection.settimeout(REST_IDLE_S)
            try:
                self.fail(code, msg)
                left, end = REST_BYTES, time.monotonic() + REST_S
                while left > 0 and time.monotonic() < end and (part := self.rfile.read1(65536)):
                    left -= len(part)
            except OSError:                        # the sender has gone or stopped sending
                pass

        def guarded(self, fn):
            if not self.local() or not self.same_origin():
                self.close_connection = True
                self.discard()
                return self.fail(403, "only requests from this computer's own application page are accepted")
            u = urlparse(self.path)
            parts = [unquote(p) for p in u.path.split("/") if p]
            try:
                fn(parts, u.query)
            except ViewError as e:
                self.fail(422, str(e), e.fields)
            except KeyError as e:
                self.fail(404, f"not found: {e}")
            except (ValueError, TypeError) as e:
                self.fail(400, f"{type(e).__name__}: {e}")
            except (ConnectionError, TimeoutError):
                raise                                  # the connection itself is gone
            except OSError as e:                       # told without the path; without an answer the page would say that the server is gone
                self.close_connection = True
                self.fail(500, f"a file could not be read or written: {e.strerror or type(e).__name__}")

        def do_GET(self):
            self.guarded(self.get)

        def do_POST(self):
            self.guarded(self.post)

        def get(self, p, query):
            if not p:
                return self.file(STATIC, ["index.html"])
            if p == ["favicon.ico"]:
                return self.file(STATIC, ["icon.svg"])
            if p[0] == "static":
                return self.file(STATIC, p[1:])
            if p[0] == "files" and len(p) >= 3 and p[1] in ("reports", "designs", "redesigns", "coupled"):
                return self.file(getattr(app.ws, p[1]), p[2:], "download" in query)
            if p == ["api", "bootstrap"]:
                return self.ok(app.bootstrap())
            if p == ["api", "projects"]:
                return self.ok(app.ws.list())
            if p[:2] == ["api", "projects"] and len(p) == 3:
                return self.ok(app.ws.load(p[2]))
            if p[:2] == ["api", "projects"] and len(p) == 4 and p[3] == "export":
                q = app.ws.load(p[2])
                q.pop("changed_outside")
                return self.reply(200, pretty_json(q).encode(), "application/json",
                                  {"Content-Disposition": f'attachment; filename="{p[2]}.json"'})
            if p[:2] == ["api", "projects"] and len(p) == 4 and p[3] == "reports":
                return self.ok(app.reports(p[2]))
            if p[:2] == ["api", "projects"] and len(p) == 4 and p[3] == "redesigns":
                return self.ok(app.reports(p[2], app.ws.redesigns))
            if p[:2] == ["api", "projects"] and len(p) == 4 and p[3] == "coupled":
                return self.ok(app.reports(p[2], app.ws.coupled))
            if p[:2] == ["api", "jobs"] and len(p) == 3:
                return self.ok(app.job(p[2]))
            if p == ["api", "designs"]:
                return self.ok(sorted((d.name for d in app.ws.designs.iterdir() if d.is_dir()), reverse=True))
            if p[:2] == ["api", "designs"] and len(p) == 4 and p[3] == "zip" and SAFE.match(p[2]):
                d = app.ws.designs / p[2]
                if not d.is_dir():
                    raise KeyError(p[2])
                buf = io.BytesIO()
                with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                    for f in sorted(d.iterdir()):
                        z.write(f, f"{p[2]}/{f.name}")
                return self.reply(200, buf.getvalue(), "application/zip",
                                  {"Content-Disposition": f'attachment; filename="{p[2]}.zip"'})
            raise KeyError("/".join(p))

        def post(self, p, query):
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                return self.refuse(413, f"the project or request is too large ({n:,} bytes); at most {MAX_BODY:,} bytes can be saved or sent. Your changes are still in this page")
            if (self.headers.get("Content-Type") or "").split(";")[0] != "application/json":
                self.rfile.read(n)
                return self.fail(415, "JSON requests only")
            b = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(b, dict):
                raise ViewError("the request must be a JSON object")
            if p[:2] == ["api", "compute"] and len(p) == 3:
                if p[2] == "tolerance":
                    raise ViewError("tolerance analysis runs as a job")
                return self.ok(compute(p[2], b))
            if p[:2] == ["api", "action"] and len(p) == 3:
                if p[2] == "step":
                    return self.reply(200, app.step_file(b), "application/octet-stream",
                                      {"Content-Disposition": 'attachment; filename="lens_tube.step"'})
                if p[2] == "coupled_svg":
                    return self.reply(200, app.coupled.svg(b.get("block"), b.get("design")), "image/svg+xml", {"Content-Disposition": 'attachment; filename="coupled_design.svg"'})
                if p[2] == "coupled_step":
                    try:
                        data = app.coupled.step(b.get("block"), b.get("design"), app.ws.root / f"{app.new_id('export')}.step")
                    except asm.CadUnavailable as e:
                        raise ViewError(str(e)) from e
                    return self.reply(200, data, "application/octet-stream", {"Content-Disposition": 'attachment; filename="coupled_design.step"'})
                if p[2] == "selection_export":
                    data, name, ctype = app.selection_file(b)
                    return self.reply(200, data, ctype, {"Content-Disposition": f'attachment; filename="{name}"'})
                return self.ok(app.action(p[2], b))
            if p[:2] == ["api", "jobs"] and len(p) == 3:
                return self.ok({"id": app.start_job(p[2], b)}, 202)
            if p[:2] == ["api", "jobs"] and len(p) == 4 and p[3] == "cancel":
                app.jobs[p[2]]["cancel"] = True
                return self.ok({"cancel": "requested"})
            if p == ["api", "projects"]:
                return self.ok({"id": app.ws.create(str(b.get("name", "")), b.get("template"))}, 201)
            if p == ["api", "projects", "import"]:
                return self.ok({"id": app.ws.add(b)}, 201)
            if p[:2] == ["api", "projects"] and len(p) == 4 and p[3] == "save":
                app.ws.load(p[2])
                return self.ok(app.ws.save(p[2], {**b, "schema": SCHEMA}))
            if p[:2] == ["api", "projects"] and len(p) == 4 and p[3] == "duplicate":
                q = app.ws.load(p[2])
                return self.ok({"id": app.ws.add(q, str(b.get("name") or q["name"] + " (copy)"))}, 201)
            if p == ["api", "assistant", "new"]:
                return self.ok(app.assistant(None, "new", b), 201)
            if p[:2] == ["api", "assistant"] and len(p) == 4:
                return self.ok(app.assistant(p[2], p[3], b))
            raise KeyError("/".join(p))
    return Handler


def serve(port: int = 8770, workspace="opticalagent_workspace", records=None, seed: bool = True, catalogs=(), workers: int = 1):
    app = App(Path(workspace), records, catalogs, workers)
    if seed:
        app.ws.seed()
    httpd = LocalServer(("127.0.0.1", port), make_handler(app))
    return httpd, app, f"http://127.0.0.1:{httpd.server_port}/"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m opticalagent.gui", description="OpticalAgent local application")
    ap.add_argument("--port", type=int, default=8770)
    ap.add_argument("--workspace", type=Path, default=Path("opticalagent_workspace"))
    ap.add_argument("--records", type=Path, help="JSON file with your own recorded external-tool verifications")
    ap.add_argument("--catalog", type=Path, action="append", default=[], help="additional component catalogue file; can be repeated")
    ap.add_argument("--workers", type=int, default=max(1, min(6, (os.cpu_count() or 2) // 2)), help="processes for the simulated assemblies; the results do not depend on it")
    ap.add_argument("--open", action="store_true", help="open the default web browser")
    a = ap.parse_args(argv)
    try:
        httpd, _, url = serve(a.port, a.workspace, a.records, catalogs=a.catalog, workers=a.workers)
    except CatalogError as e:
        print("the component catalogue was not loaded: " + "; ".join(e.problems))
        return 2
    except FileNotFoundError as e:
        print(f"file not found: {e.filename}")
        return 2
    except OSError as e:
        print(f"cannot listen on port {a.port}: {e}. Try --port with another number.")
        return 1
    print(f"OpticalAgent {__version__} is running at {url}  (this computer only). Stop with Ctrl+C.", flush=True)
    if a.open:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0

