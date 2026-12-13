import re
import smtplib
import ssl
from datetime import date
from email.message import EmailMessage

from jinja2 import Environment, FileSystemLoader, select_autoescape

from . import config

NOTE = "Reported by owners, not confirmed defects."
ADDRESS = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+")
_env = Environment(loader=FileSystemLoader(config.ROOT / "app" / "templates"), autoescape=select_autoescape(["html"]))


class NotConfigured(Exception):
    pass


class SendFailed(Exception):
    pass


class AuthFailed(SendFailed):
    pass


class RecipientRefused(SendFailed):
    pass


def valid_address(s) -> bool:
    return isinstance(s, str) and len(s) <= 254 and ADDRESS.fullmatch(s) is not None


def _month(d: str) -> str:
    return date.fromisoformat(d[:10]).strftime("%B %Y")


def _short(text, n=280) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[:n].rsplit(" ", 1)[0] + "…"


def _message(subject, text, html) -> EmailMessage:
    msg = EmailMessage()
    msg["Subject"] = subject
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")
    return msg


def build_report_email(report: dict) -> EmailMessage:
    name = f"{report['year']} {report['make_name']} {report['family']}"
    span = f"{_month(report['received_from'])} and {_month(report['received_to'])}"
    parts = report["parts"][:5]
    top = max((p["n"] for p in parts), default=1) or 1
    quote = _short(report["reports"][0]["text"]) if report.get("reports") else None
    miles = f"{report['median_miles']:,}" if report.get("median_miles") is not None else "n/a"
    html = _env.get_template("email_report.html").render(
        name=name, span=span, r=report, miles=miles, quote=quote, note=NOTE,
        parts=[{**p, "pct": max(round(p["n"] * 100 / top), 4)} for p in parts], signs=report["signs"][:4])
    text = [f"{name}", f"{report['complaints']:,} {'complaint' if report['complaints'] == 1 else 'complaints'} from owners, received by NHTSA between {span}. {NOTE}", "",
            f"Crashes: {report['crash']:,}", f"People injured: {report['injured']:,}", f"Typical miles: {miles}", ""]
    if parts:
        text += ["What owners report most"] + [f"- {p['label']}: {p['n']:,}" for p in parts] + [""]
    if report["signs"]:
        text += ["Signs in the owners' words"] + [f"- {s['sign']}: {s['n']:,}" for s in report["signs"][:4]] + [""]
    if quote:
        text += ["In their words", f'"{quote}"', ""]
    text.append("You asked AutoSignal to email you this copy. Data: NHTSA vehicle complaints, cleaned by AutoSignal's pipeline.")
    return _message(f"Your {name} report", "\n".join(text), html)


WATCH_SUBJECT = "Added from the 2024 archive: the cars you follow"


def build_watch_email(items: list[dict]) -> EmailMessage:
    cars = [{**i, "name": f"{i['year']} {i['make_name']} {i['family']}",
             "quote": _short(i["latest"]["text"]) if i.get("latest") else None} for i in items]
    html = _env.get_template("email_watch.html").render(cars=cars, note=NOTE)
    text = [WATCH_SUBJECT, NOTE, ""]
    for c in cars:
        text.append(c["name"])
        text.append(f"{c['new']:,} {'report' if c['new'] == 1 else 'reports'} added from the 2024 archive ({c['complaints']:,} in total)" if c["new"] else "Nothing added from the 2024 archive.")
        if c.get("top_new"):
            text.append(f"Most reported: {c['top_new']['label']} ({c['top_new']['n']:,})")
        if c["quote"]:
            text.append(f'"{c["quote"]}"')
        text.append("")
    text.append("You asked AutoSignal to email you this copy. Data: NHTSA vehicle complaints, cleaned by AutoSignal's pipeline.")
    return _message(WATCH_SUBJECT, "\n".join(text), html)


def send(msg: EmailMessage, to: str) -> None:
    cfg = config.smtp()
    try:
        port = int(cfg["port"]) if cfg else 0
    except ValueError:
        port = 0
    if not cfg or port <= 0:
        raise NotConfigured()
    msg["To"], msg["From"] = to, cfg["from"]
    try:
        with smtplib.SMTP(cfg["host"], port, timeout=15) as s:
            s.starttls(context=ssl.create_default_context())
            s.login(cfg["user"], cfg["password"])
            s.send_message(msg)
    except smtplib.SMTPAuthenticationError:
        raise AuthFailed() from None
    except smtplib.SMTPRecipientsRefused:
        raise RecipientRefused() from None
    except (smtplib.SMTPException, OSError, ssl.SSLError, UnicodeError, ValueError) as e:  # the text of these can echo the login
        raise SendFailed(type(e).__name__) from None
