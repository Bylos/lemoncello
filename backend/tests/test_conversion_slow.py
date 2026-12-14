"""Slow integration test: one REAL conversion through the real MuseScore 4 AppImage.

Skipped unless both are present:
- a real score at backend/tests/fixtures/real.mscz (drop any real .mscz there)
- the MuseScore AppImage at MSCORE_PATH (default /usr/local/bin/mscore4.AppImage)
- pdftoppm (poppler-utils) for the thumbnail

Run explicitly with: uv run pytest -m slow
CI runs the default suite; these tests are skipped there.
"""

import pathlib
import uuid

import pytest

from lemoncello.config import settings

FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "real.mscz"

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(
        not FIXTURE.is_file() or not pathlib.Path(settings.mscore_path).is_file(),
        reason="needs backend/tests/fixtures/real.mscz and the MuseScore AppImage",
    ),
]


def test_real_mscz_conversion(client, admin, library, data_dir):
    r = client.post(
        f"/libraries/{library['id']}/scores/upload",
        files={"file": ("real.mscz", FIXTURE.read_bytes(), "application/octet-stream")},
        headers=admin["headers"],
    )
    assert r.status_code == 201, r.text
    score_id = r.json()["id"]

    from lemoncello.conversion import convert_score

    convert_score(uuid.UUID(score_id))

    r = client.get(f"/scores/{score_id}", headers=admin["headers"])
    score = r.json()
    assert score["status"] == "ready", score["metadata"]
    kinds = {d["kind"]: d for d in score["derived_files"]}
    # No stored PDF export (M8): the conversion produces .mxl + thumbnail only.
    assert set(kinds) == {"musicxml", "thumbnail"}
    score_dir = data_dir / "libraries" / library["id"] / "scores" / score_id
    for name in ("score.mxl", "thumb.png"):
        assert (score_dir / name).is_file(), name
    assert not (score_dir / "score.pdf").exists()
    # The minimal fixture carries workTitle/composer metaTags.
    assert score["title"] == "Test Sonata"
    assert score["composer"] == "Jane Doe"
    assert kinds["musicxml"]["generator_version"]
