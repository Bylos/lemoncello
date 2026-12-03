"""On-disk storage layout for score files.

Layout: {DATA_DIR}/libraries/{library_id}/scores/{score_id}/original.{ext}
"""

import uuid
from pathlib import Path

from lemoncello.config import settings


def library_dir(library_id: uuid.UUID) -> Path:
    return Path(settings.data_dir) / "libraries" / str(library_id)


def score_dir(library_id: uuid.UUID, score_id: uuid.UUID) -> Path:
    return library_dir(library_id) / "scores" / str(score_id)
