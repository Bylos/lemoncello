"""Operations CLI — the single entry point for running and maintaining Lemoncello.

    lemoncello serve | worker | migrate | init-db | rescan | doctor

All operational logic lives in the package (never in shell scripts); the package
never performs system administration — `install.sh` owns apt/users/systemd.
Config comes from the environment (systemd EnvironmentFile=/etc/lemoncello.env)
or, as a fallback, from /etc/lemoncello.env, or from ./.env in development.
"""

import argparse
import sys
import uuid
from pathlib import Path

from lemoncello.config import settings


def migrations_dir() -> Path:
    """Locate the Alembic script directory.

    Wheel installs ship the migrations inside the package; a source checkout uses
    the repository-root `migrations/` (or the current working directory).
    """
    packaged = Path(__file__).resolve().parent / "migrations"
    if (packaged / "versions").is_dir():
        return packaged
    for candidate in (
        Path(__file__).resolve().parents[2] / "migrations",
        Path.cwd() / "migrations",
    ):
        if (candidate / "versions").is_dir():
            return candidate
    return packaged  # let Alembic report the missing scripts with its own error


def _alembic_config() -> "object":
    from alembic.config import Config

    cfg = Config()
    cfg.set_main_option("script_location", str(migrations_dir()))
    # env.py overrides sqlalchemy.url from the app settings anyway.
    cfg.set_main_option("sqlalchemy.url", settings.database_url)
    return cfg


def cmd_serve(args: argparse.Namespace) -> int:
    """Run the API (uvicorn) on a local port, plain HTTP behind the user's proxy."""
    import uvicorn

    uvicorn.run(
        "lemoncello.api:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        log_level=args.loglevel,
    )
    return 0


def cmd_worker(args: argparse.Namespace) -> int:
    """Run the Celery conversion worker."""
    from lemoncello.worker import celery_app

    celery_app.worker_main(
        [
            "worker",
            "--loglevel",
            args.loglevel,
            "--concurrency",
            str(args.concurrency),
        ]
    )
    return 0


def cmd_migrate(args: argparse.Namespace) -> int:
    """Apply Alembic migrations (default: head)."""
    from alembic import command

    command.upgrade(_alembic_config(), args.revision)
    print(f"migrations applied up to {args.revision}")
    return 0


def _ensure_role_and_database() -> bool:
    """Best-effort creation of the application role and database.

    Connects to the `postgres` maintenance database derived from DATABASE_URL.
    Failures (already existing, insufficient privileges) are not fatal here:
    `migrate` reports a precise error if the database is truly missing. Returns
    True when the role and database exist (or were created).
    """
    import psycopg
    from psycopg import sql
    from sqlalchemy.engine import make_url

    url = make_url(settings.database_url)
    db_name, user, password = (
        url.database or "lemoncello",
        url.username or "lemoncello",
        url.password,
    )
    maintenance = url.set(database="postgres")
    try:
        with psycopg.connect(
            maintenance.render_as_string(hide_password=False), autocommit=True
        ) as conn:
            exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (user,)).fetchone()
            if not exists:
                conn.execute(
                    sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                        sql.Identifier(user), sql.Literal(password or "")
                    )
                )
                print(f"created role {user}")
            exists = conn.execute(
                "SELECT 1 FROM pg_database WHERE datname = %s", (db_name,)
            ).fetchone()
            if not exists:
                conn.execute(
                    sql.SQL("CREATE DATABASE {} OWNER {}").format(
                        sql.Identifier(db_name), sql.Identifier(user)
                    )
                )
                print(f"created database {db_name}")
    except Exception as e:
        print(
            f"note: could not ensure role/database ({e}); "
            "create them as the PostgreSQL superuser if they are missing, e.g.:\n"
            f"  sudo -u postgres psql -c \"CREATE USER {user} WITH PASSWORD '...'\"\n"
            f"  sudo -u postgres psql -c 'CREATE DATABASE {db_name} OWNER {user}'",
            file=sys.stderr,
        )
        return False
    return True


def cmd_init_db(args: argparse.Namespace) -> int:
    """Initialize the database: ensure role/database exist, then apply migrations."""
    _ensure_role_and_database()
    return cmd_migrate(args)


def cmd_rescan(args: argparse.Namespace) -> int:
    """Regenerate all derived files (optionally one library): cache rebuild + re-queue."""
    from sqlalchemy import select

    from lemoncello.db import SessionLocal
    from lemoncello.models import Library, Score
    from lemoncello.rescan import rescan_scores

    db = SessionLocal()
    try:
        query = select(Score).order_by(Score.created_at)
        if args.library:
            library = db.execute(
                select(Library).where(Library.id == args.library)
            ).scalar_one_or_none()
            if library is None:
                print(f"library {args.library} not found", file=sys.stderr)
                return 2
            query = query.where(Score.library_id == library.id)
        scores = db.execute(query).scalars().all()
        total, enqueued = rescan_scores(db, scores)
    finally:
        db.close()
    target = f"library {args.library}" if args.library else "all libraries"
    print(f"rescan of {target}: {total} score(s), {enqueued} conversion(s) enqueued")
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    """Check every prerequisite (DB, Redis, MuseScore, fonts, /data, config)."""
    from lemoncello import __version__
    from lemoncello.doctor import run_doctor

    print(f"lemoncello {__version__} — doctor")
    report = run_doctor(migrations_dir())
    print(report.render())
    return 1 if report.failed else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lemoncello",
        description="Lemoncello operations CLI (self-hosted score library and playback server)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("serve", help="run the API (uvicorn) on a local port")
    p.add_argument("--host", default="127.0.0.1", help="bind host (default: 127.0.0.1)")
    p.add_argument("--port", type=int, default=8000, help="bind port (default: 8000)")
    p.add_argument("--reload", action="store_true", help="auto-reload (development only)")
    p.add_argument("--loglevel", default="info")
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser("worker", help="run the Celery conversion worker")
    p.add_argument("--concurrency", type=int, default=1, help="worker processes (default: 1)")
    p.add_argument("--loglevel", default="info")
    p.set_defaults(func=cmd_worker)

    p = sub.add_parser("migrate", help="apply Alembic migrations")
    p.add_argument("--revision", default="head", help="target revision (default: head)")
    p.set_defaults(func=cmd_migrate)

    p = sub.add_parser("init-db", help="ensure role/database exist, then apply migrations")
    p.add_argument("--revision", default="head")
    p.set_defaults(func=cmd_init_db)

    p = sub.add_parser(
        "rescan", help="regenerate derived files (cache rebuild) and re-queue conversions"
    )
    p.add_argument(
        "--library", type=uuid.UUID, default=None, help="restrict to one library id (default: all)"
    )
    p.set_defaults(func=cmd_rescan)

    p = sub.add_parser("doctor", help="diagnose the installation with actionable messages")
    p.set_defaults(func=cmd_doctor)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
