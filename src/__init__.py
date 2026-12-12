"""laburo-match.

The Opik SDK reports its own errors to Comet's Sentry and sends usage analytics, both on by
default and started by `import opik` itself (outside pytest). Nothing leaves the server unless
we chose it, so both are switched off here: this file runs before any module of the package,
hence before anything imports `opik`. Traces go to Opik only through `core.observability`.
"""

import os

os.environ["OPIK_SENTRY_ENABLE"] = "false"
os.environ["OPIK_ANALYTICS_ENABLE"] = "false"
