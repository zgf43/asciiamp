"""asciiamp: a terminal music player drawn in plain ASCII."""

import os

__version__ = "1.7.0"  # must match the tag of the release, or updating refuses it

# Must be set before numpy loads: it reserves about 30 MB for every thread.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
