"""Storage for the app (users, signed-in devices, connections, conversations, memory, summaries).

Azure SQL Database (SQL Server in Azure): set in .env
    DB_BACKEND=azuresql
    AZURE_SQL_SERVER=<name>.database.windows.net
    AZURE_SQL_DATABASE=armspace
    AZURE_SQL_AUTH=sql                (or ActiveDirectoryMsi / ActiveDirectoryServicePrincipal / ActiveDirectoryInteractive)
    AZURE_SQL_USER=...
    AZURE_SQL_PASSWORD=...
Needs Microsoft "ODBC Driver 18 for SQL Server" and pyodbc. Copy existing data with migrate_to_azure.py.

Cloudflare D1 (for testing): set in .env
    DB_BACKEND=d1
    CLOUDFLARE_ACCOUNT_ID=...
    CLOUDFLARE_D1_DATABASE_ID=...
    CLOUDFLARE_API_TOKEN=...      (permission: D1 Edit)
It is SQLite, reached over Cloudflare's HTTPS API (see d1.py). Copy existing MySQL data with migrate_to_d1.py.

MySQL (default when DB_BACKEND is not d1). Connection settings come from .env:

    MYSQL_HOST=127.0.0.1
    MYSQL_PORT=3306
    MYSQL_USER=root
    MYSQL_PASSWORD=...
    MYSQL_DATABASE=eod-automation

or a full SQLAlchemy URL in DATABASE_URL (it wins if set). Tables are created on first use.
"""
import os
from datetime import datetime, timezone
from functools import lru_cache
from urllib.parse import quote_plus

from dotenv import load_dotenv
from sqlalchemy import (
    JSON, BigInteger, Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, MetaData, String, Table, Text,
    UniqueConstraint, create_engine, event, text,
)
from sqlalchemy.dialects import mssql
from sqlalchemy.dialects.mysql import MEDIUMTEXT
from sqlalchemy.engine import URL, Engine

load_dotenv()
import netfix  # noqa: E402,F401 - IPv4 first: broken IPv6 made every D1 call hang (see netfix.py)

metadata = MetaData()

# Roles people pick at sign-in. Used later to tailor the assistant per role.
ROLES = ["Relationship Manager", "Back Office", "Human Resources", "Tech & Automation", "Research & Analytics", "Intern", "Sales", "Accounts"]
# SQL Server's VARCHAR can't hold non-Latin text with the default collation, so text columns are NVARCHAR there.
LongText = Text().with_variant(MEDIUMTEXT(), "mysql").with_variant(mssql.NVARCHAR(None), "mssql")  # NVARCHAR(MAX)
UText = Text().with_variant(mssql.NVARCHAR(None), "mssql")  # Text, Unicode on SQL Server
Day = Date().with_variant(mssql.DATE(), "mssql")
Stamp = DateTime().with_variant(mssql.DATETIME2(), "mssql")  # SQL Server's DATETIME rounds to 3 ms


def Str(length: int) -> String:
    """String(length), NVARCHAR on SQL Server."""
    return String(length).with_variant(mssql.NVARCHAR(length), "mssql")


Email = Str(320)


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)  # stored as UTC, naive


users = Table(
    "users", metadata,
    Column("id", Email, primary_key=True),  # the user's verified email, lower-case
    Column("created_at", Stamp, nullable=False, default=utcnow),
    Column("last_login_at", Stamp),
    Column("role", Str(64)),  # one of ROLES; set at sign-in
    # EOD reports go To: the reporting manager (if any) + eod.EOD_TO, Cc: eod.EOD_CC.
    Column("has_manager", Boolean),  # NULL = not asked yet, False = no reporting manager
    Column("manager_email", Email),
    Column("display_name", Str(255)),  # how they sign emails/EODs; read from their sent mail, or told to the assistant
    mysql_charset="utf8mb4",
)

devices = Table(
    "devices", metadata,
    Column("token_hash", Str(64), primary_key=True),  # SHA-256 of the cookie; the raw token is never stored
    Column("user_id", Email, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("created_at", Stamp, nullable=False, default=utcnow),
    Column("last_seen_at", Stamp),
    Column("remember", Boolean),  # "Remember me" at sign-in; False: ends with the browser or 12 hours unused
    mysql_charset="utf8mb4",
)

connected_accounts = Table(
    "connected_accounts", metadata,
    Column("user_id", Email, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("toolkit", Str(64), primary_key=True),
    Column("account_id", Str(128), nullable=False),  # Composio connected account id
    Column("verified_at", Stamp, nullable=False, default=utcnow),
    mysql_charset="utf8mb4",
)

conversations = Table(
    "conversations", metadata,
    Column("id", Str(32), primary_key=True),
    Column("user_id", Email, ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("title", Str(255)),
    Column("started_at", Stamp, nullable=False, default=utcnow),
    Index("ix_conversations_user_started", "user_id", "started_at"),
    mysql_charset="utf8mb4",
)

messages = Table(
    "messages", metadata,
    Column("id", BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True),
    Column("conversation_id", Str(32), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("role", Str(16), nullable=False),  # "user" | "assistant"
    Column("content", LongText, nullable=False),
    Column("todos", JSON),
    Column("created_at", Stamp, nullable=False, default=utcnow),
    mysql_charset="utf8mb4",
)

memories = Table(
    "memories", metadata,
    Column("user_id", Email, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("content", LongText, nullable=False),  # the user's AGENTS.md
    Column("updated_at", Stamp, nullable=False, default=utcnow),
    mysql_charset="utf8mb4",
)


daily_summaries = Table(
    "daily_summaries", metadata,
    Column("user_id", Email, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("summary_date", Day, primary_key=True),  # India date the emails arrived; shown as DD-MM-YYYY
    Column("summary", LongText, nullable=False),
    Column("source", Str(16), nullable=False, default="chat"),  # "chat" (user asked) | "auto" (nightly job)
    Column("created_at", Stamp, nullable=False, default=utcnow),
    Column("updated_at", Stamp, nullable=False, default=utcnow),
    mysql_charset="utf8mb4",
)

monthly_summaries = Table(
    "monthly_summaries", metadata,
    Column("user_id", Email, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("month", Day, primary_key=True),  # first day of the month, e.g. 2026-11-01 for November 2026
    Column("summary", LongText, nullable=False),  # consolidated from that month's daily summaries
    Column("days_included", Integer, nullable=False),
    Column("created_at", Stamp, nullable=False, default=utcnow),
    Column("updated_at", Stamp, nullable=False, default=utcnow),
    mysql_charset="utf8mb4",
)


leave_days = Table(
    "leave_days", metadata,
    Column("user_id", Email, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("leave_date", Day, primary_key=True),  # a day the user was/is on leave: skipped for summaries & reports
    Column("created_at", Stamp, nullable=False, default=utcnow),
    mysql_charset="utf8mb4",
)


holidays = Table(
    "holidays", metadata,  # company-wide: the same for every user
    Column("holiday_date", Day, primary_key=True),
    Column("name", Str(255), nullable=False),
    Column("source", Str(255)),  # file it came from
    Column("uploaded_by", Email),  # HR user who uploaded it (NULL = loaded from the holidays/ folder)
    Column("created_at", Stamp, nullable=False, default=utcnow),
    mysql_charset="utf8mb4",
)

# Client Tracker (the "Client Tracker" workspace): each user's whole tracker as one JSON document, see tracker.py.
tracker_data = Table(
    "tracker_data", metadata,
    Column("user_id", Email, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("data", LongText, nullable=False),  # {clients, details, interactions, meetings, reminders, references}
    Column("rev", Integer, nullable=False, default=1),  # bumps on every save; stops two tabs overwriting each other
    Column("updated_at", Stamp, nullable=False, default=utcnow),
    mysql_charset="utf8mb4",
)

# What an RM changed in their Client Tracker, one row per change (tracker.py compares each save with the one
# before), so the EOD can include the day's updates: a prospect added or onboarded, a meeting scheduled, a follow-up set.
tracker_events = Table(
    "tracker_events", metadata,
    Column("id", BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True),
    Column("user_id", Email, ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("at", Stamp, nullable=False, default=utcnow),
    Column("kind", Str(40), nullable=False),
    Column("client", Str(255)),
    Column("detail", UText),  # JSON: what changed
    Index("ix_tracker_events_user_at", "user_id", "at"),
    mysql_charset="utf8mb4",
)

# Machine-readable analysis of RM client meetings (schemas/wealth_meeting_v2.json), see meeting_metadata.py.
# BACKEND ONLY: never shown to advisors, not in the app's API and not reachable by the assistant (db_tools.TABLES).
meeting_metadata = Table(
    "meeting_metadata", metadata,
    Column("id", Str(36), primary_key=True),  # the schema's meeting_id (UUID made by the backend)
    Column("user_id", Email, ForeignKey("users.id", ondelete="CASCADE"), nullable=False),  # the RM
    Column("source_meeting_id", Str(64), nullable=False),  # Granola note id, e.g. not_pxa7y7cmx4egyr
    Column("meeting_at", Stamp),  # UTC, naive
    Column("meeting_title", Str(500)),
    Column("client_name", Str(255)),  # from the client folders (list name or prospect name)
    Column("client_status", Str(16)),  # existing | prospect
    Column("schema_version", Str(32), nullable=False),
    Column("llm_model_used", Str(128)),
    Column("transcript_chars", Integer),
    Column("status", Str(16), nullable=False),  # ok | failed | skipped
    Column("error", UText),
    Column("data", LongText),  # the full metadata JSON, exactly in the schema's shape
    Column("processed_at", Stamp, nullable=False, default=utcnow),
    UniqueConstraint("user_id", "source_meeting_id", name="uq_meeting_metadata_source"),
    mysql_charset="utf8mb4",
)

# The user's own say on whether a Granola meeting was with a client (Meetings tab: "Client meeting" switch), see
# meeting_notes.py. It beats the automatic matching: the notes use that template, and for a Relationship Manager the
# meeting is added to / taken out of the meeting history graph and the Client Tracker.
meeting_overrides = Table(
    "meeting_overrides", metadata,
    Column("user_id", Email, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("meeting_id", Str(64), primary_key=True),  # Granola note id
    Column("client_meeting", Boolean, nullable=False),
    Column("client_name", Str(255)),  # who it was with (client_meeting only)
    Column("updated_at", Stamp, nullable=False, default=utcnow),
    mysql_charset="utf8mb4",
)


# Claude Code work in the EOD (Tech & Automation only), see claude_code.py.
# Upload keys: one per connected computer. Only the SHA-256 is stored; the key itself lives in the user's
# ~/.armspace/credentials.json. A key can only upload that user's Claude Code sessions, never read anything.
claude_tokens = Table(
    "claude_tokens", metadata,
    Column("token_hash", String(64), primary_key=True),
    Column("user_id", Email, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("machine", String(255)),  # computer name the uploader reported
    Column("created_at", DateTime, nullable=False, default=utcnow),
    Column("last_used_at", DateTime),
    mysql_charset="utf8mb4",
)

# One row per Claude Code session: prompts, Claude's replies and one-line tool summaries (secrets removed),
# never tool output or file contents. Events older than claude_code.KEEP_DAYS are dropped on the next upload.
claude_sessions = Table(
    "claude_sessions", metadata,
    Column("user_id", Email, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("session_id", String(64), primary_key=True),
    Column("project", String(255)),  # folder name the session ran in
    Column("branch", String(255)),
    Column("title", String(500)),
    Column("machine", String(255)),
    Column("first_at", DateTime),  # UTC, naive: first and last event kept
    Column("last_at", DateTime),
    Column("events", LongText, nullable=False),  # JSON [{t, k: user|assistant|tool, x}]
    Column("uploaded_at", DateTime, nullable=False, default=utcnow),
    Index("ix_claude_sessions_user_last", "user_id", "last_at"),
    mysql_charset="utf8mb4",
)


# Workbench (Tech & Automation): one row per Claude Code project (a folder in ~/.claude/projects), see workbench.py.
claude_projects = Table(
    "claude_projects", metadata,
    Column("user_id", Email, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("key", String(255), primary_key=True),  # the folder name in ~/.claude/projects, e.g. d--Projects-historical-mf
    Column("name", String(255), nullable=False),  # the project folder's own name, e.g. historical-mf
    Column("display_name", String(255)),  # set by the user in the Workbench
    Column("start_date", Date),  # first activity ever seen (only moves earlier), or set by the user
    Column("start_date_set", Boolean, nullable=False, default=False),  # the user chose it: uploads don't change it
    Column("last_active", DateTime),  # UTC, naive
    Column("sessions", Integer, nullable=False, default=0),  # session files Claude Code still has for it
    Column("status", String(32), nullable=False, default="In progress"),  # Workbench board column
    Column("description", Text),  # from the project's README / package.json / pyproject.toml, sent by the uploader
    Column("repo", String(255)),  # its GitHub repo "owner/name" (uploader 5+), to match GitHub pushes (github_sync.py)
    Column("updated_at", DateTime, nullable=False, default=utcnow),
    mysql_charset="utf8mb4",
)

# Workbench: the team's choices for one project (shared by everyone on the team), keyed by the project's name in
# lower case, which is how the same project on different people's computers is matched. See workbench.py.
workbench_projects = Table(
    "workbench_projects", metadata,
    Column("key", String(255), primary_key=True),  # project name, letters and digits only, lower case: historicalmf
    Column("display_name", String(255)),
    Column("status", String(32)),  # None: worked out from activity
    Column("start_date", Date),  # None: the earliest first activity of anyone on the team
    Column("description", Text),  # None: the one read from the project's README by the uploader
    Column("agenda", Text),  # JSON [{id, text, done, due}]: the project's to-do list
    Column("deliverables", Text),  # JSON {member: [{id, text, due, done}]}
    Column("hidden_at", DateTime),  # deleted in the Workbench: hidden until someone works on it again
    Column("merged_into", String(255)),  # another name for that project (renamed or merged): its work goes there
    Column("architecture", LongText),  # JSON {summary, nodes, edges, flows, ...}: the project's architecture diagram
    Column("updated_by", Email),
    Column("updated_at", DateTime, nullable=False, default=utcnow),
    mysql_charset="utf8mb4",
)

# Each user's running "Daily Work Report" workbook (Excel), see work_report.py. Every sent EOD adds that day's rows
# to it and attaches it; the updated file becomes the starting point for the next EOD.
work_reports = Table(
    "work_reports", metadata,
    Column("user_id", Email, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("filename", String(255), nullable=False),  # the name it was uploaded with
    Column("data", LongText, nullable=False),  # the .xlsx, base64
    Column("updated_at", DateTime, nullable=False, default=utcnow),
    mysql_charset="utf8mb4",
)


# GitHub commits already turned into Workbench deliverables (see github_sync.py), so a commit seen again in a later
# push (another branch, a merge) is never counted twice. status: done | no_project | no_member | skipped | failed.
github_commits = Table(
    "github_commits", metadata,
    Column("sha", Str(40), primary_key=True),
    Column("repo", Str(255), nullable=False),
    Column("project_key", Str(255)),
    Column("user_id", Email),
    Column("message", UText),
    Column("status", Str(20), nullable=False),
    Column("result", UText),  # what was done: ticked / in progress / added
    Column("created_at", DateTime, nullable=False, default=utcnow),
    mysql_charset="utf8mb4",
)


# ---------- Crew (people: personal details, leave requests and approvals), see crew.py ----------
# One row per person: their details as one JSON document (personal, contact, emergency, bank/ID, and the job
# fields HR keeps). Readable by the person and HR only; the directory shows a few work fields of it.
crew_profiles = Table(
    "crew_profiles", metadata,
    Column("user_id", Email, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("data", UText, nullable=False),
    Column("updated_at", Stamp, nullable=False, default=utcnow),
    Column("updated_by", Email),
    mysql_charset="utf8mb4",
)

# A leave request and what happened to it. status: pending | approved | rejected | cancelled. halves: the working
# days it takes, in half days (a half day = 1), so no fractions are stored. approver: who it was sent to.
leave_requests = Table(
    "leave_requests", metadata,
    Column("id", Str(36), primary_key=True),
    Column("user_id", Email, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("leave_type", Str(40), nullable=False),
    Column("start_date", Day, nullable=False),
    Column("end_date", Day, nullable=False),
    Column("half_day", Str(10)),  # None | "first" | "second" (one-day requests only)
    Column("halves", Integer, nullable=False),
    Column("reason", UText),
    Column("status", Str(12), nullable=False, index=True),
    Column("approver", Email),
    Column("decided_by", Email),
    Column("decided_at", Stamp),
    Column("note", UText),  # the approver's comment
    Column("created_at", Stamp, nullable=False, default=utcnow),
    mysql_charset="utf8mb4",
)

# Company-wide Crew settings HR changes (leave types and yearly quotas, weekly offs, when the leave year starts).
crew_settings = Table(
    "crew_settings", metadata,
    Column("key", Str(64), primary_key=True),
    Column("value", UText, nullable=False),  # JSON
    Column("updated_at", Stamp, nullable=False, default=utcnow),
    Column("updated_by", Email),
    mysql_charset="utf8mb4",
)


# Google Meet access a person gave ArmSpace (google_meet.py): their Google refresh token, encrypted, never shown.
google_tokens = Table(
    "google_tokens", metadata,
    Column("user_id", Email, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("google_email", Email, nullable=False),  # the Google account that gave access (one of the user's mailboxes)
    Column("refresh_token", UText, nullable=False),  # Fernet-encrypted
    Column("scopes", UText, nullable=False),  # space-separated, as Google granted them
    Column("created_at", Stamp, nullable=False, default=utcnow),
    Column("updated_at", Stamp, nullable=False, default=utcnow),
    mysql_charset="utf8mb4",
)

def backend() -> str:
    """'url' (DATABASE_URL set), 'azuresql' (Azure SQL Database), 'd1' (Cloudflare D1) or 'mysql' (default)."""
    if os.getenv("DATABASE_URL"):
        return "url"
    value = os.getenv("DB_BACKEND", "mysql").strip().lower()
    if value in ("azuresql", "azure", "mssql", "sqlserver"):
        return "azuresql"
    return "d1" if value == "d1" else "mysql"


def azure_sql_url() -> URL:
    """pyodbc URL for Azure SQL Database from the AZURE_SQL_* settings."""
    server = os.getenv("AZURE_SQL_SERVER", "").strip()
    if not server:
        raise RuntimeError("Set AZURE_SQL_SERVER (e.g. myserver.database.windows.net) in .env.")
    server = server.removeprefix("tcp:")  # the portal's form "tcp:<name>.database.windows.net,1433" works too
    server, _, port = server.partition(",")
    if "." not in server:
        server += ".database.windows.net"
    parts = {
        "Driver": "{" + os.getenv("AZURE_SQL_DRIVER", "ODBC Driver 18 for SQL Server") + "}",
        "Server": f"tcp:{server},{port or os.getenv('AZURE_SQL_PORT', '1433')}",
        "Database": os.getenv("AZURE_SQL_DATABASE", "armspace"),
        "Encrypt": "yes",
        "TrustServerCertificate": "no",
        # serverless databases that auto-paused take up to a minute to wake up
        "Connection Timeout": os.getenv("AZURE_SQL_TIMEOUT", "60"),
    }
    auth = os.getenv("AZURE_SQL_AUTH", "sql").strip()
    user, password = os.getenv("AZURE_SQL_USER", ""), os.getenv("AZURE_SQL_PASSWORD", "")
    if auth.lower() != "sql":
        parts["Authentication"] = auth  # Entra ID: ActiveDirectoryMsi, ActiveDirectoryServicePrincipal, ...
    if user:
        parts["UID"] = user  # SQL login, Entra user, service principal's client id, or a user-assigned identity's id
    if password:
        parts["PWD"] = password  # SQL password or service principal secret

    def value(v: str) -> str:
        return "{" + v.replace("}", "}}") + "}" if any(ch in v for ch in ";{}= ") and not v.startswith("{") else v

    odbc = ";".join(f"{k}={value(v)}" for k, v in parts.items())
    return URL.create("mssql+pyodbc", query={"odbc_connect": odbc})


def database_url() -> str:
    if url := os.getenv("DATABASE_URL"):
        return url
    user = quote_plus(os.getenv("MYSQL_USER", "root"))
    password = quote_plus(os.getenv("MYSQL_PASSWORD", ""))
    host = os.getenv("MYSQL_HOST", "127.0.0.1")
    port = os.getenv("MYSQL_PORT", "3306")
    name = quote_plus(os.getenv("MYSQL_DATABASE", "eod-automation"))
    return f"mysql+pymysql://{user}:{password}@{host}:{port}/{name}?charset=utf8mb4"


@lru_cache(maxsize=1)
def engine() -> Engine:
    if backend() == "d1":
        import d1
        from sqlalchemy.pool import NullPool

        # SQLite dialect, but every statement goes to Cloudflare D1 over HTTPS (see d1.py)
        eng = create_engine("sqlite://", module=d1, creator=d1.connect_from_env, poolclass=NullPool)
    elif backend() == "azuresql":
        # Azure closes idle connections after ~30 minutes: recycle earlier and test each one before use
        eng = create_engine(azure_sql_url(), pool_pre_ping=True, pool_recycle=1200, pool_size=5, max_overflow=10)
        event.listen(eng, "do_connect", _connect_with_retry)
    else:
        eng = create_engine(database_url(), pool_pre_ping=True, pool_recycle=1800, future=True)
    metadata.create_all(eng)  # creates missing tables; never drops or alters existing ones
    _add_missing_columns(eng)
    return eng


# Azure SQL errors that go away by themselves: a serverless database waking up from auto-pause (40613, login
# timeouts 258), failovers and throttling. Connections are retried for about 90 seconds before giving up.
TRANSIENT = ("40613", "40197", "40501", "49918", "49919", "49920", "10928", "10929", "4221", "(258)",
             "Login timeout expired", "delay in login response", "not currently available")
RETRY_WAITS = [5, 10, 15, 15, 15, 15, 15]


def _connect_with_retry(dialect, conn_rec, cargs, cparams):
    import logging
    import time

    for wait in [*RETRY_WAITS, None]:
        try:
            return dialect.loaded_dbapi.connect(*cargs, **cparams)
        except dialect.loaded_dbapi.Error as e:
            if wait is None or not any(m in str(e) for m in TRANSIENT):
                raise
            msg = f"Azure SQL isn't answering yet (waking up from auto-pause?); trying again in {wait}s"
            logging.getLogger("db").warning(msg)
            print(msg, flush=True)
            time.sleep(wait)


# Columns added after the first release: create_all doesn't add columns to existing tables, so do it here.
# (table, column); the type comes from the table definition above, written in the database's own dialect.
NEW_COLUMNS = [
    ("users", "role"),
    ("users", "has_manager"),
    ("users", "manager_email"),
    ("users", "display_name"),
    ("claude_projects", "description"),
    ("claude_projects", "repo"),
    ("workbench_projects", "description"),
    ("workbench_projects", "agenda"),
    ("workbench_projects", "deliverables"),
    ("workbench_projects", "hidden_at"),
    ("workbench_projects", "merged_into"),
    ("workbench_projects", "architecture"),
    ("devices", "remember"),
]


def _add_missing_columns(eng: Engine) -> None:
    from sqlalchemy import inspect

    insp = inspect(eng)
    quote = eng.dialect.identifier_preparer.quote
    add = "ADD" if eng.dialect.name == "mssql" else "ADD COLUMN"  # T-SQL has no COLUMN keyword here
    with eng.begin() as c:
        for table, column in NEW_COLUMNS:
            if column not in {col["name"] for col in insp.get_columns(table)}:
                ddl = metadata.tables[table].c[column].type.compile(dialect=eng.dialect)
                c.execute(text(f"ALTER TABLE {quote(table)} {add} {quote(column)} {ddl} NULL"))


def check() -> str:
    """Connect and create tables. Returns a short description, or raises with a readable message."""
    try:
        with engine().connect() as c:
            if engine().dialect.name == "mysql":
                version = c.execute(text("SELECT VERSION()")).scalar()
                schema = c.execute(text("SELECT DATABASE()")).scalar()
                return f"MySQL {version}, schema `{schema}`"
            if engine().dialect.name == "mssql":
                version = c.execute(text("SELECT CAST(SERVERPROPERTY('ProductVersion') AS NVARCHAR(64))")).scalar()
                edition = c.execute(text("SELECT CAST(SERVERPROPERTY('Edition') AS NVARCHAR(128))")).scalar()
                name = c.execute(text("SELECT DB_NAME()")).scalar()
                return f"Azure SQL ({edition}, {version}), database [{name}]"
            if backend() == "d1":
                # (D1 blocks sqlite_version() and similar functions, so only read the schema table)
                tables = c.execute(text("SELECT count(*) FROM sqlite_master WHERE type='table'")).scalar()
                db_id = os.getenv("CLOUDFLARE_D1_DATABASE_ID", "")
                return f"Cloudflare D1, database {db_id[:8]}..., {tables} tables"
            return engine().dialect.name
    except Exception as e:  # make the common setup mistakes obvious
        engine.cache_clear()
        msg = str(getattr(e, "orig", e))
        hint = ""
        if backend() == "d1":
            if "Authentication" in msg or "code 10000" in msg or "code 9109" in msg:
                hint = " Check CLOUDFLARE_API_TOKEN (it needs the 'D1 Edit' permission for this account)."
            elif "not found" in msg.lower() or "code 7404" in msg or "code 7500" in msg:
                hint = " Check CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_D1_DATABASE_ID."
            raise RuntimeError(f"Could not connect to Cloudflare D1: {msg.rstrip('.')}.{hint}") from e
        if backend() == "azuresql":
            if "Client with IP address" in msg or "40615" in msg:
                hint = (" This computer's IP isn't allowed: Azure portal -> SQL server -> Networking -> add a "
                        "firewall rule for it (or allow Azure services, for an App Service).")
            elif "Login failed" in msg or "18456" in msg:
                hint = " Check AZURE_SQL_USER / AZURE_SQL_PASSWORD (or AZURE_SQL_AUTH for Entra ID)."
            elif "40613" in msg or "not currently available" in msg:
                hint = " The database is waking up (serverless auto-pause). Wait a minute and start again."
            elif "Data source name not found" in msg or "Can't open lib" in msg:
                hint = " Install Microsoft 'ODBC Driver 18 for SQL Server' (or set AZURE_SQL_DRIVER)."
            elif "Cannot open database" in msg or "4060" in msg:
                hint = " Check AZURE_SQL_DATABASE matches the database name exactly."
            elif "No module named 'pyodbc'" in msg:
                hint = " Run: pip install -r requirements.txt"
            raise RuntimeError(f"Could not connect to Azure SQL: {msg.rstrip('.')}.{hint}") from e
        if "Access denied" in msg:
            hint = " Check MYSQL_USER and MYSQL_PASSWORD in .env."
        elif "Unknown database" in msg:
            hint = " Check MYSQL_DATABASE in .env matches the schema name exactly."
        elif "Can't connect" in msg or "Connection refused" in msg:
            hint = " Is the MySQL80 service running, and are MYSQL_HOST/MYSQL_PORT right?"
        raise RuntimeError(f"Could not connect to the database: {msg}.{hint}") from e


def ensure_user(conn, user_id: str) -> None:
    """Insert the user row if it's missing (portable upsert-ignore)."""
    if conn.execute(users.select().where(users.c.id == user_id)).first() is None:
        conn.execute(users.insert().values(id=user_id, created_at=utcnow()))
