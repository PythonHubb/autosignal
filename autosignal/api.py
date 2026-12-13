import logging
import pathlib
import re
import sqlite3
from contextlib import asynccontextmanager, contextmanager

from datetime import datetime
from typing import Literal

from fastapi import FastAPI, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StrictBool
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import db, emailer, jobs, queries
from .config import DB_PATH, FEATURED, ROOT
from .pipeline import demo
from .pipeline.runner import NoBaseError
from .pipeline.text import SIGNS

log = logging.getLogger(__name__)
APP_DIR = ROOT / "app"
templates = Jinja2Templates(directory=APP_DIR / "templates")
Year = Path(ge=1900, le=2100)
LOCAL_HOST = re.compile(r"(127\.0\.0\.1|localhost|testserver)(:\d+)?")
LOCAL_ORIGIN = re.compile(r"http://(127\.0\.0\.1|localhost)(:\d+)?")


class ApiError(Exception):
    def __init__(self, status: int, error: str, code: str):
        self.status, self.error, self.code = status, error, code


def _fail(status, error, code):
    return JSONResponse({"error": error, "code": code}, status_code=status)


class FollowIn(BaseModel):
    make: str
    family: str
    year: int = Field(ge=1900, le=2100)
    following: StrictBool


class EmailIn(BaseModel):
    kind: Literal["report", "watch"]
    email: str
    make: str | None = None
    family: str | None = None
    year: int | None = Field(None, ge=1900, le=2100)


def _now() -> str:
    return datetime.now().isoformat(timespec="milliseconds")


@contextmanager
def _db(request: Request):
    """One connection per request, closed after."""
    con = db.connect(request.app.state.db_path)
    try:
        yield con
    finally:
        con.close()


@contextmanager
def _con(request: Request):
    """Like _db, but 409 until a base run exists."""
    with _db(request) as con:
        if not db.has_base(con):
            raise ApiError(409, "No cleaned data yet. Run the pipeline in the Cleaning studio.", "first_run")
        yield con


def create_app(db_path=DB_PATH, out_root=ROOT) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        db.ensure(app.state.db_path)
        yield

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.db_path, app.state.out_root = db_path, out_root

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        """A web page on another site must not reach this API through the browser (DNS rebinding, cross-site writes)."""
        origin = request.headers.get("origin")
        if not LOCAL_HOST.fullmatch(request.headers.get("host", "")) or (request.method != "GET" and origin is not None and not LOCAL_ORIGIN.fullmatch(origin)):
            return _fail(403, "That request is not allowed.", "bad_input")
        return await call_next(request)

    @app.exception_handler(ApiError)
    async def _api_error(request, e):
        return _fail(e.status, e.error, e.code)

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request, e):
        return _fail(e.status_code, "Not found." if e.status_code == 404 else "That request is not allowed.",
                     "not_found" if e.status_code == 404 else "bad_input")

    @app.exception_handler(RequestValidationError)
    async def _invalid(request, e):
        where = ".".join(str(p) for p in e.errors()[0]["loc"][1:]) if e.errors() else "request"
        return _fail(422, f"That value is not valid: {where}.", "bad_input")

    @app.exception_handler(sqlite3.OperationalError)
    async def _locked(request, e):
        if "locked" in str(e) or "busy" in str(e):  # a run holds the write lock longer than the wait
            return _fail(409, "The database is busy with a run. Try again in a moment.", "busy")
        return await _crash(request, e)

    @app.exception_handler(Exception)
    async def _crash(request, e):
        log.exception("unhandled error on %s", request.url.path)
        return _fail(500, "Something went wrong on our side.", "server_error")

    def known(con, make, family):
        if not con.execute("SELECT 1 FROM complaints WHERE make = ? AND family = ? LIMIT 1", (make, family)).fetchone():
            raise ApiError(404, f"No car called {queries.make_name(make)} {family}.", "not_found")

    def check_filters(part, sign):
        if (part and part not in queries.ANCHORS) or (sign and sign not in SIGNS):
            raise ApiError(422, "That part or sign is not known.", "bad_input")

    @app.get("/api/vehicles")
    def vehicles(request: Request, q: str = ""):
        with _con(request) as con:
            return queries.vehicles(con, q)

    @app.get("/api/report/{make}/{family:path}/{year:int}")
    def report(request: Request, make: str, family: str, year: int = Year):
        with _con(request) as con:
            r = queries.report(con, make, family, year)
            if r is None:  # unknown family, or one whose complaints name no model year
                raise ApiError(404, f"No car called {queries.make_name(make)} {family}.", "not_found")
            return r

    @app.get("/api/report/{make}/{family:path}/{year:int}/reports")
    def report_reports(request: Request, make: str, family: str, year: int = Year, part: str | None = None,
                       sign: str | None = None, offset: int = Query(0, ge=0, le=10_000_000)):
        check_filters(part, sign)
        with _con(request) as con:
            known(con, make, family)
            return queries.reports(con, make, family, year, part, sign, offset)

    @app.get("/api/explore/{body}")
    def explore(request: Request, body: str):
        with _con(request) as con:
            r = queries.explore(con, body)
            if r is None:
                raise ApiError(404, f"No body type called {body}.", "not_found")
            return r

    def start(kind):
        try:
            return JSONResponse({"run_id": jobs.start(kind, app.state.db_path, app.state.out_root)}, status_code=202)
        except jobs.Busy:
            raise ApiError(409, "Already running.", "busy")
        except NoBaseError:
            raise ApiError(409, "Run the pipeline first.", "no_base")

    @app.post("/api/pipeline/run")
    def run():
        return start("base")

    @app.post("/api/import")
    def import_new():
        return start("import")

    @app.get("/api/pipeline/status")
    def status():
        return jobs.status()

    @app.get("/api/pipeline/log")
    def pipeline_log(request: Request):
        with _db(request) as con:
            return queries.pipeline_log(con, pathlib.Path(request.app.state.out_root) / "app" / "static")

    @app.get("/api/pipeline/demo-rows")
    def demo_rows():
        return demo.demo_rows()

    @app.get("/api/follows")
    def get_follows(request: Request):
        with _db(request) as con:
            return queries.follows(con)

    @app.put("/api/follows")
    def put_follow(request: Request, body: FollowIn):
        with _con(request) as con:
            if body.following:  # a stale follow can always be removed
                known(con, body.make, body.family)
            return {"following": body.following, "count": queries.set_follow(con, body.make, body.family, body.year, body.following, _now())}

    @app.get("/api/notifications")
    def get_notifications(request: Request):
        with _db(request) as con:
            return queries.notifications(con)

    @app.post("/api/notifications/read")
    def read_notifications(request: Request):
        with _db(request) as con:
            queries.mark_read(con, _now())
        return {"unread": 0}

    @app.post("/api/email")
    def send_email(request: Request, body: EmailIn):
        if not emailer.valid_address(body.email):
            raise ApiError(422, "That does not look like an email address.", "bad_input")
        with _con(request) as con:
            if body.kind == "report":
                if not (body.make and body.family and body.year):
                    raise ApiError(422, "That value is not valid: car.", "bad_input")
                r = queries.report(con, body.make, body.family, body.year)
                if r is None:
                    raise ApiError(404, f"No car called {queries.make_name(body.make)} {body.family}.", "not_found")
                items = None
            else:
                everyone = queries.follows(con)["items"]
                if not everyone:
                    raise ApiError(422, "You do not follow any cars yet. Follow one first, then email the update.", "bad_input")
                items = [i for i in everyone if i["new"]]
                if not items:
                    raise ApiError(422, "No reports were added from the 2024 archive for the cars you follow. Import the 2024 archive first, then email the update.", "bad_input")
            msg = emailer.build_report_email(r) if items is None else emailer.build_watch_email(items)
        try:
            emailer.send(msg, body.email)
        except emailer.NotConfigured:
            raise ApiError(503, "Email is not set up on this computer. Add the SMTP settings to .env (see README), then try again.", "not_configured")
        except emailer.AuthFailed:
            log.warning("email: SMTP login refused")
            raise ApiError(502, "The mail server refused the login. Check SMTP_USER and SMTP_PASSWORD in .env.", "auth_failed")
        except emailer.RecipientRefused:
            raise ApiError(422, "The mail server refused that address.", "bad_input")
        except emailer.SendFailed as e:
            log.warning("email: send failed (%s)", e.args[0] if e.args else "error")  # class name only, the text can echo credentials
            raise ApiError(502, "The mail server did not answer. Nothing was sent; try again in a moment.", "send_failed")
        return {"ok": True}

    @app.get("/")
    def index(request: Request):
        # file times in the asset URLs: an edited css or js file is never served stale from the browser cache
        static = APP_DIR / "static"
        assets = ("css/tokens.css", "css/base.css", "css/app.css", "js/app.js", "js/report.js", "js/studio.js", "js/watchlist.js", "js/email.js")
        v = {a: int((static / a).stat().st_mtime) if (static / a).exists() else 0 for a in assets}
        return templates.TemplateResponse(request, "index.html", {"featured": FEATURED, "v": v})

    app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")
    return app


app = create_app()
