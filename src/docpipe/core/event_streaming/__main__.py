# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Entry point for python -m docpipe.core.event_streaming."""

import sys

from docpipe.cli.ingest_worker import main

if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
