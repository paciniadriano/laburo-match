"""Evals. `src` is imported first: it switches off the Opik SDK's own error reporting and
analytics, which `import opik` would otherwise start (see `src/__init__.py`)."""

import src  # noqa: F401
