"""Same-directory staged writes for exports, artwork and update metadata."""

import os
import secrets
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def atomic_writer(destination: Path):
    """Use one exclusive create. A denied directory must fail without a retry loop."""
    stage = destination.with_name(".prelude-" + secrets.token_hex(12) + ".tmp")
    output = open(stage, "xb", opener=lambda path, flags: os.open(path, flags, 0o600))
    try:
        with output:
            yield output
        os.replace(stage, destination)
    except BaseException:
        stage.unlink(missing_ok=True)
        raise
