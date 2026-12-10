"""M6 operations CLI: `lemoncello serve|worker|migrate|init-db|rescan|doctor`.

The CLI is the [project.scripts] entry point; all operational logic lives in the
package. Tests cover the parser, the migrate wiring, doctor checks (each check
against broken/fixed conditions) and the shared rescan used by the CLI command.
"""

import argparse
import uuid
from pathlib import Path

import pytest
from conftest import mscz_bytes
from sqlalchemy import select

from lemoncello import cli
from lemoncello.config import settings
from lemoncello.doctor import Check, DoctorReport, run_doctor
from lemoncello.models import DerivedFile, DerivedKind, Score, ScoreStatus

# --------------------------------------------------------------------- parser


def test_parser_help_exits_zero():
    with pytest.raises(SystemExit) as exc:
        cli.main(["--help"])
    assert exc.value.code == 0


def test_parser_requires_a_command():
    with pytest.raises(SystemExit) as exc:
        cli.main([])
    assert exc.value.code == 2


def test_parser_rejects_unknown_command():
    with pytest.raises(SystemExit) as exc:
        cli.main(["frobnicate"])
    assert exc.value.code == 2


def test_parser_all_commands_registered():
    parser = cli.build_parser()
    for cmd in ("serve", "worker", "migrate", "init-db", "rescan", "doctor"):
        args = parser.parse_args([cmd])
        assert args.command == cmd
        assert callable(args.func)


def test_migrations_dir_finds_versions():
    d = cli.migrations_dir()
    assert (d / "versions").is_dir()
    assert list((d / "versions").glob("*.py")), "migration scripts must be found"


# --------------------------------------------------------------------- migrate


def test_migrate_runs_alembic_upgrade_head(monkeypatch, capsys):
    import alembic.command

    calls = []
    monkeypatch.setattr(alembic.command, "upgrade", lambda cfg, rev: calls.append((cfg, rev)))
    rc = cli.main(["migrate"])
    assert rc == 0
    assert len(calls) == 1
    cfg, rev = calls[0]
    assert rev == "head"
    # The script location points at the migrations directory found by the CLI.
    assert "migrations" in cfg.get_main_option("script_location")


def test_migrate_custom_revision(monkeypatch):
    import alembic.command

    calls = []
    monkeypatch.setattr(alembic.command, "upgrade", lambda cfg, rev: calls.append(rev))
    assert cli.main(["migrate", "--revision", "base"]) == 0
    assert calls == ["base"]


# --------------------------------------------------------------------- init-db


def test_init_db_never_crashes_without_superuser(monkeypatch, capsys):
    """Role/database creation is best-effort (the configured user may lack CREATEDB);
    the command must not crash — migrate reports a precise error if the DB is missing."""
    import alembic.command

    monkeypatch.setattr(alembic.command, "upgrade", lambda cfg, rev: None)
    rc = cli.main(["init-db"])
    assert rc == 0  # the migrate step is stubbed; ensure-role step must not raise


# --------------------------------------------------------------------- doctor


def test_doctor_report_exit_code_semantics():
    assert DoctorReport(checks=[Check("a", "ok", "fine")]).failed is False
    assert DoctorReport(checks=[Check("a", "warn", "meh")]).failed is False
    assert DoctorReport(checks=[Check("a", "fail", "boom")]).failed is True
    text = DoctorReport(checks=[Check("a", "fail", "boom", hint="fix it")]).render()
    assert "[fail] a: boom" in text and "hint: fix it" in text and "doctor: FAIL" in text


def test_doctor_check_config_warns_on_default_jwt_secret(monkeypatch):
    from lemoncello import doctor

    monkeypatch.setattr(settings, "jwt_secret", doctor.DEFAULT_JWT_SECRET)
    c = doctor.check_config()
    assert c.level == "warn" and "JWT_SECRET" in c.hint
    monkeypatch.setattr(settings, "jwt_secret", "a-long-random-secret")
    assert doctor.check_config().level == "ok"


def test_doctor_check_data_dir(monkeypatch, tmp_path):
    from lemoncello import doctor

    monkeypatch.setattr(settings, "data_dir", str(tmp_path / "missing"))
    c = doctor.check_data_dir()
    assert c.level == "fail" and "mkdir -p" in c.hint
    monkeypatch.setattr(settings, "data_dir", str(tmp_path))
    assert doctor.check_data_dir().level == "ok"


def test_doctor_check_mscore_binary(monkeypatch, tmp_path):
    from lemoncello import doctor

    monkeypatch.setattr(settings, "mscore_path", str(tmp_path / "nope.AppImage"))
    c = doctor.check_mscore_binary()
    assert c.level == "fail" and "MSCORE_PATH" in c.hint
    fake = tmp_path / "mscore4.AppImage"
    fake.write_bytes(b"#!/bin/sh\n")
    fake.chmod(0o755)
    monkeypatch.setattr(settings, "mscore_path", str(fake))
    assert doctor.check_mscore_binary().level == "ok"


def test_doctor_check_tool_on_path():
    from lemoncello import doctor

    assert doctor.check_tool_on_path("python", "python3", "python").level in ("ok", "fail")
    c = doctor.check_tool_on_path("nope", "lemoncello-no-such-binary-xyz", "nothing")
    assert c.level == "fail" and "not found" in c.detail


def test_doctor_check_soundfonts_unset(monkeypatch):
    from lemoncello import doctor

    monkeypatch.setattr(settings, "soundfont_path", None)
    monkeypatch.setattr(settings, "soundfonts_dir", None)
    c = doctor.check_soundfonts()
    assert c.level == "warn" and "silent" in c.hint


def test_doctor_check_soundfonts_dir_with_file(monkeypatch, tmp_path):
    from lemoncello import doctor

    sf = tmp_path / "GeneralUserGS.sf2"
    sf.write_bytes(b"sf2")
    monkeypatch.setattr(settings, "soundfont_path", None)
    monkeypatch.setattr(settings, "soundfonts_dir", str(tmp_path))
    assert doctor.check_soundfonts().level == "ok"


def test_doctor_check_database_ok_on_test_db():
    from lemoncello import doctor

    # The test suite runs against the dedicated test database.
    assert doctor.check_database().level == "ok"


def test_doctor_check_redis_reports_fail_or_ok():
    from lemoncello import doctor

    c = doctor.check_redis()
    assert c.level in ("ok", "fail")
    if c.level == "fail":
        assert "redis-server" in c.hint


def test_run_doctor_structure(monkeypatch):
    """run_doctor returns one check per prerequisite; with the test DB up and the
    converter checks stubbed, no check may crash the report."""
    from lemoncello import doctor

    monkeypatch.setattr(
        doctor, "check_mscore_version", lambda: Check("musescore-version", "ok", "4.7.7")
    )
    monkeypatch.setattr(doctor, "check_redis", lambda: Check("redis", "ok", "PONG"))
    report = run_doctor(cli.migrations_dir())
    names = [c.name for c in report.checks]
    for expected in (
        "jwt-secret",
        "database",
        "migrations",
        "redis",
        "data-dir",
        "musescore",
        "xvfb-run",
        "pdftoppm",
        "fonts",
        "soundfonts",
    ):
        assert expected in names, expected
    assert all(c.level in ("ok", "warn", "fail") for c in report.checks)


def test_cmd_doctor_exit_codes(monkeypatch, capsys):
    from lemoncello import doctor

    monkeypatch.setattr(
        doctor, "run_doctor", lambda md: DoctorReport(checks=[Check("x", "ok", "fine")])
    )
    assert cli.main(["doctor"]) == 0
    monkeypatch.setattr(
        doctor,
        "run_doctor",
        lambda md: DoctorReport(checks=[Check("x", "fail", "boom", hint="do this")]),
    )
    assert cli.main(["doctor"]) == 1
    out = capsys.readouterr().out
    assert "[fail] x: boom" in out and "hint: do this" in out


# --------------------------------------------------------------------- rescan


def _upload_mscz(client, headers, library_id):
    r = client.post(
        f"/libraries/{library_id}/scores/upload",
        files={"file": ("song.mscz", mscz_bytes(), "application/octet-stream")},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_rescan_scores_deletes_derived_and_requeues(
    client, admin, library, data_dir, enqueued_conversions
):
    from lemoncello.db import SessionLocal
    from lemoncello.rescan import rescan_scores

    score = _upload_mscz(client, admin["headers"], library["id"])
    assert score["status"] == "pending"
    db = SessionLocal()
    try:
        row = db.get(Score, uuid.UUID(score["id"]))
        score_dir = Path(data_dir) / "libraries" / library["id"] / "scores" / score["id"]
        score_dir.mkdir(parents=True, exist_ok=True)
        mxl = score_dir / "score.mxl"
        mxl.write_bytes(b"fake-mxl")
        custom = score_dir / "thumb.png"
        custom.write_bytes(b"fake-thumb")
        db.add(
            DerivedFile(
                score_id=row.id,
                kind=DerivedKind.musicxml,
                storage_path=str(mxl),
                generator_version="4.7.7",
            )
        )
        db.add(
            DerivedFile(
                score_id=row.id,
                kind=DerivedKind.thumbnail,
                storage_path=str(custom),
                generator_version="custom:user",
            )
        )
        row.status = ScoreStatus.ready
        db.commit()

        total, enqueued = rescan_scores(db, [row])
        assert (total, enqueued) == (1, 1)
        assert row.status == ScoreStatus.pending
        assert not mxl.exists(), "derived files are a cache: deleted on rescan"
        assert custom.exists(), "custom user thumbnails survive a rescan"
        remaining = (
            db.execute(select(DerivedFile).where(DerivedFile.score_id == row.id)).scalars().all()
        )
        assert [d.kind for d in remaining] == [DerivedKind.thumbnail]
    finally:
        db.close()
    assert score["id"] in enqueued_conversions


def test_rescan_marks_native_scores_ready(client, admin, library, enqueued_conversions):
    from conftest import PDF_BYTES

    from lemoncello.db import SessionLocal
    from lemoncello.rescan import rescan_scores

    r = client.post(
        f"/libraries/{library['id']}/scores/upload",
        files={"file": ("etude.pdf", PDF_BYTES, "application/octet-stream")},
        headers=admin["headers"],
    )
    assert r.status_code == 201, r.text
    db = SessionLocal()
    try:
        row = db.get(Score, uuid.UUID(r.json()["id"]))
        total, enqueued = rescan_scores(db, [row])
        assert (total, enqueued) == (1, 0)
        assert row.status == ScoreStatus.ready
    finally:
        db.close()
    assert enqueued_conversions == []


def test_cli_rescan_command_all_libraries(client, admin, library, enqueued_conversions):
    score = _upload_mscz(client, admin["headers"], library["id"])
    args = argparse.Namespace(command="rescan", library=None)
    assert cli.cmd_rescan(args) == 0
    assert score["id"] in enqueued_conversions


def test_cli_rescan_command_single_library(client, admin, library, enqueued_conversions, capsys):
    score = _upload_mscz(client, admin["headers"], library["id"])
    args = argparse.Namespace(command="rescan", library=uuid.UUID(library["id"]))
    assert cli.cmd_rescan(args) == 0
    assert score["id"] in enqueued_conversions
    out = capsys.readouterr().out
    assert "1 score(s), 1 conversion(s) enqueued" in out


def test_cli_rescan_unknown_library_exits_2(admin, capsys):
    args = argparse.Namespace(command="rescan", library=uuid.uuid4())
    assert cli.cmd_rescan(args) == 2
    assert "not found" in capsys.readouterr().err


def test_api_rescan_endpoint_still_works(client, admin, library, enqueued_conversions):
    """The API rescan endpoint now shares the CLI rescan logic."""
    _upload_mscz(client, admin["headers"], library["id"])
    r = client.post(f"/libraries/{library['id']}/rescan", headers=admin["headers"])
    assert r.status_code == 200, r.text
    assert r.json() == {"scores": 1, "enqueued": 1}
