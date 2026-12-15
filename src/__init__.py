"""laburo-match.

Nothing leaves the server unless we chose it. The Opik SDK reports its own errors to Comet's
Sentry and sends usage analytics, both on by default and started by `import opik` itself
(outside pytest), and FastMCP asks PyPI for a newer version every time the server starts.
All three are switched off here: this file runs before any module of the package, hence before
anything imports `opik` or `fastmcp`, which read these settings when imported. Traces go to
Opik only through `core.observability`.
"""

import os

os.environ["OPIK_SENTRY_ENABLE"] = "false"
os.environ["OPIK_ANALYTICS_ENABLE"] = "false"
os.environ["FASTMCP_CHECK_FOR_UPDATES"] = "off"
