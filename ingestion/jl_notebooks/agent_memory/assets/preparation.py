"""Prepare the Agent Memory workshop notebook and connect to Oracle.

Run with ``%run -i notebooks/agent_memory/assets/preparation.py`` so configuration,
helpers, and the database connection remain available to later cells.
"""

# Display helpers (shared style with the rag_to_agents lab).
# ok() prints a green check so you can tell at a glance that a cell finished,
# even after the In [*] marker scrolls off-screen.
import json
import os
import html
import decimal
from typing import Any, Iterable
from IPython.display import HTML, display
from dotenv import load_dotenv

DB_USER     = os.getenv("DBUSER", "prism")
DB_PASSWORD = os.getenv("DBPASSWORD", os.getenv("PASSWORD", "CHANGE_ME"))
DB_DSN = "aidbfree:1521/FREEPDB1"

def ok(msg: str) -> None:
    """Render a green check + message as cell output."""
    display(HTML(
        f"<span style='color:#1a7f37;font-weight:700'>&#10003;</span>"
        f" <span style='color:#1a7f37'>{html.escape(msg)}</span>"
    ))


def _json_default(obj: Any) -> Any:
    if isinstance(obj, decimal.Decimal):
        return float(obj)
    if hasattr(obj, "isoformat"):
        return obj.isoformat()
    raise TypeError(f"Not JSON-serializable: {type(obj).__name__}")


def show_table(headers: list, rows: Iterable, max_width: int = 80) -> None:
    """Render a rowset as a simple HTML table."""
    def cell(v: Any) -> str:
        s = "" if v is None else str(v)
        if len(s) > max_width:
            s = s[: max_width - 1] + "\u2026"
        return html.escape(s)
    thead = "".join(
        f"<th style='text-align:left;padding:4px 10px;border-bottom:1px solid #ccc'>{html.escape(h)}</th>"
        for h in headers
    )
    body = []
    for r in rows:
        tds = "".join(
            f"<td style='padding:4px 10px;border-bottom:1px solid #eee;vertical-align:top'>{cell(v)}</td>"
            for v in r
        )
        body.append(f"<tr>{tds}</tr>")
    display(HTML(f"<table style='border-collapse:collapse'>{thead}{''.join(body)}</table>"))


def print_json(result: Any) -> None:
    """Pretty-print a JSON-ish result, handling Oracle Decimal and dates."""
    if isinstance(result, (bytes, bytearray)):
        result = result.decode("utf-8")
    if isinstance(result, str):
        try:
            result = json.loads(result)
        except json.JSONDecodeError:
            print(result)
            return
    print(json.dumps(result, indent=2, default=_json_default))


print("Helpers loaded: ok, show_table, print_json")

# === CONFIGURATION - UPDATE THESE VALUES AS NEEDED ===

# Oracle AI Database 26ai
DB_USER     = "prism"
DB_DSN      = "aidbfree:1521/FREEPDB1"

# In-database ONNX embedding model (preloaded into Oracle via UTL).
# Same model used by the rag_to_agents lab - produces 384-dim vectors.
ONNX_MODEL  = "ALL_MINILM_L12_V2"

# Ollama - local LLM for both auto-extraction and the copilot.
OLLAMA_BASE_URL = "http://ollama:11434"
OLLAMA_MODEL    = "llama3.2"

# Maintenance narratives sampled for the Part 3 auto-extraction demo.
import os
DEMO_NARRATIVE_COUNT = int(os.getenv("DEMO_NARRATIVE_COUNT", "4"))
# Inspection findings bulk-loaded for the Part 4 similar-search demo (dataset has ~220).
DEMO_FINDING_COUNT = int(os.getenv("DEMO_FINDING_COUNT", "15"))

ok(f"Config ready: db={DB_USER}@{DB_DSN}  |  onnx={ONNX_MODEL}  |  llm={OLLAMA_MODEL}  |  narratives={DEMO_NARRATIVE_COUNT}")

import oracledb

# Oracle 26ai's native JSON datatype round-trips as Python dict/list via
# python-oracledb. fetch_lobs=False keeps CLOB columns coming back as str
# instead of LOB locators so the rest of the notebook stays simple.
oracledb.defaults.fetch_lobs = False


def connect_to_oracle():
    """Connect to Oracle AI Database using the DB_* config from Part 0."""
    return oracledb.connect(user=DB_USER, password=DB_PASSWORD, dsn=DB_DSN)

vector_conn = connect_to_oracle()
ok(f"Connected - using user {vector_conn.username}")
