"""Test bootstrap: keep runtime data out of the repository.

`app.config` reads DATA_DIR at import time and `app.auth` may generate
secrets there, so this must run before any test imports the app.
"""
import atexit
import os
import shutil
import tempfile

if "DATA_DIR" not in os.environ:
    _data_dir = tempfile.mkdtemp(prefix="wr-test-")
    atexit.register(shutil.rmtree, _data_dir, ignore_errors=True)
    os.environ["DATA_DIR"] = _data_dir
