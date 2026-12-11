"""Prepare the RAG to Agents notebook and display its readiness results.

Run with ``%run -i notebooks/rag_to_agents/assets/preparation.py`` so the
configuration, helpers, and database connection remain available to later cells.
"""

# Configuration and demo scenarios
# === CONFIGURATION - update these values as needed ===
import os
from dotenv import load_dotenv

# Oracle AI Database 26ai
DB_USER     = os.getenv("DBUSER", "prism")
DB_PASSWORD = os.getenv("DBPASSWORD", "CHANGE_ME")
DB_DSN      = os.getenv("DBCONNECTION") or "aidbfree:1521/FREEPDB1"
ONNX_MODEL  = os.getenv("ONNX_MODEL", "ALL_MINILM_L12_V2")

# Ollama
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://ollama:11434")
OLLAMA_MODEL    = os.getenv("OLLAMA_MODEL", "llama3.2")

# Agent session. Keep stable to demonstrate memory; change or reset for a clean run.
THREAD_ID = "prism-agent-demo-001"
RESET_AGENT_STATE = True

# Demo assets from the preloaded PRISM dataset.
DEMO_BRIDGE         = "Harbor Bridge"
DEMO_SUBSTATION     = "Substation Gamma"
DEMO_PIPELINE       = "Pipeline North-7"
DEMO_CONTROL_CENTER = "City Operations Control Center"
DEMO_EOC            = "Emergency Operations Center"

SCENARIOS = [
    {
        "name": "Bridge structural triage",
        "target_asset": DEMO_BRIDGE,
        "focus": "bearing corrosion and cracking",
        "question": f"What recent issues have been reported on {DEMO_BRIDGE}?",
        "agent_prompt": (
            f"A field inspector just reported hairline cracking (~0.12 mm) near the bearing "
            f"plate at {DEMO_BRIDGE} Pier 3 south side, about 85 mm crack length. "
            "What should we do? Follow your SOP."
        ),
    },
    {
        "name": "Substation cascading outage",
        "target_asset": DEMO_SUBSTATION,
        "focus": "relay chatter cooling fan failure voltage sag cascading outage",
        "question": f"What evidence points to electrical instability at {DEMO_SUBSTATION}?",
        "agent_prompt": (
            f"Operators report relay chatter, cooling fan degradation, and voltage sag alarms at "
            f"{DEMO_SUBSTATION}. What should we do and which connected assets should we watch? "
            "Follow your SOP."
        ),
    },
    {
        "name": "Pipeline leak response",
        "target_asset": DEMO_PIPELINE,
        "focus": "pipeline leak pressure drop valve isolation emergency response",
        "question": f"What leak or pressure evidence affects {DEMO_PIPELINE}?",
        "agent_prompt": (
            f"Telemetry suggests pressure instability and possible leak response concerns for {DEMO_PIPELINE}. "
            "What should operations do next? Follow your SOP."
        ),
    },
]

ACTIVE_SCENARIO = SCENARIOS[0]
DEMO_ASSET = ACTIVE_SCENARIO["target_asset"]
DEMO_FOCUS = ACTIVE_SCENARIO["focus"]

print(f"Configuration complete: {ACTIVE_SCENARIO['name']} -> {DEMO_ASSET}")

# Imports and helper functions
import json
import time
import html
import decimal
import re
from typing import Any, Iterable

import oracledb
from contextlib import ExitStack
from IPython.display import HTML, Markdown, display

# LangGraph Oracle persistence (short-term checkpointer + long-term store).
# These create and migrate their own tables in §5.4; no DBA work required.
from langgraph_oracledb.checkpoint.oracle import OracleSaver
from langgraph_oracledb.store.oracle import OracleStore
import langgraph_oracledb.store.oracle.base as _lgo_store_base

# In-database embedding via Oracle's ONNX runtime. Same configured ONNX model used by
# the RAG retriever in §1, now also driving the agent's long-term memory.
#from langchain_community.embeddings.oracleai import OracleEmbeddings
from langchain_oracledb.embeddings.oracleai import OracleEmbeddings

# Oracle 26ai's native JSON datatype round-trips as Python dict/list via
# python-oracledb. No CLOB parsing needed. We keep fetch_lobs=False as
# defense-in-depth in case a future query pulls a CLOB column directly;
# it returns str instead of a LOB locator, so code stays simple.
oracledb.defaults.fetch_lobs = False

# --- Workaround: langgraph_oracledb config validation vs. Decimal ----------
# Not part of the lesson. OracleStore.setup() is documented as idempotent, but
# on any run after the first it takes a validation path that reads the stored
# index config back from Oracle and re-serializes it with json.dumps(). Oracle
# NUMBER values decode to decimal.Decimal, and the library passes no `default=`
# handler, so the second setup() raises:
#
#     TypeError: Object of type Decimal is not JSON serializable
#
# We shim json.dumps inside that one module. Integral Decimals must become int,
# not float: the very next thing the library does is compare the serialized
# strings, and 384.0 != 384 would turn this into a confusing "Index parameter
# mismatch" ValueError instead. Remove once fixed upstream.


def _lgo_json_default(obj: Any) -> Any:
    if isinstance(obj, decimal.Decimal):
        return int(obj) if obj == obj.to_integral_value() else float(obj)
    if hasattr(obj, "isoformat"):
        return obj.isoformat()
    raise TypeError(f"Not JSON-serializable: {type(obj).__name__}")


class _LgoSafeJson:
    """Drop-in stand-in for the `json` module as that module uses it."""

    @staticmethod
    def dumps(obj, **kwargs):
        kwargs.setdefault("default", _lgo_json_default)
        return json.dumps(obj, **kwargs)

    loads = staticmethod(json.loads)
    JSONDecodeError = json.JSONDecodeError


_lgo_store_base.json = _LgoSafeJson

def ok(msg: str) -> None:
    """Print a green check confirmation line. Use at the end of setup cells
    so you can tell at a glance the cell completed even when the `In [*]`
    indicator has scrolled off-screen."""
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


def _usage_of(msg: Any) -> dict:
    """Extract {'in': N, 'out': M} from a LangChain AIMessage.

    langchain-ollama populates the standard `usage_metadata` field, but we
    fall back to the raw Ollama fields on `response_metadata` if the
    version you have doesn't surface it there.
    """
    um = getattr(msg, "usage_metadata", None) or {}
    if um:
        return {"in": int(um.get("input_tokens", 0) or 0),
                "out": int(um.get("output_tokens", 0) or 0)}
    rm = getattr(msg, "response_metadata", None) or {}
    return {"in": int(rm.get("prompt_eval_count", 0) or 0),
            "out": int(rm.get("eval_count", 0) or 0)}


def show_table(headers: list[str], rows: Iterable[Iterable[Any]], max_width: int = 80) -> None:
    def cell(v: Any) -> str:
        s = "" if v is None else str(v)
        if len(s) > max_width:
            s = s[: max_width - 1] + "\u2026"
        return html.escape(s)

    thead = "".join(f"<th style='text-align:left;padding:4px 10px;border-bottom:1px solid #ccc'>{html.escape(h)}</th>" for h in headers)
    body = []
    for r in rows:
        tds = "".join(f"<td style='padding:4px 10px;border-bottom:1px solid #eee;vertical-align:top'>{cell(v)}</td>" for v in r)
        body.append(f"<tr>{tds}</tr>")
    display(HTML(f"<table style='border-collapse:collapse'>{thead}{''.join(body)}</table>"))


def print_json(result: Any) -> None:
    if isinstance(result, (bytes, bytearray)):
        result = result.decode("utf-8")
    if isinstance(result, str):
        try:
            result = json.loads(result)
        except json.JSONDecodeError:
            print(result)
            return
    print(json.dumps(result, indent=2, default=_json_default))


def extract_json(text: str) -> str:
    """Return the first valid JSON object from a model reply.

    Handles plain JSON, fenced JSON, and prose-wrapped JSON without using a
    greedy brace regex that can accidentally capture multiple objects.
    """
    if not isinstance(text, str):
        return text

    candidates = []
    for match in re.finditer(r"```(?:json)?\s*(.*?)```", text, re.DOTALL | re.IGNORECASE):
        candidates.append(match.group(1).strip())
    candidates.append(text.strip())

    decoder = json.JSONDecoder()
    for candidate in candidates:
        for start, ch in enumerate(candidate):
            if ch != "{":
                continue
            try:
                obj, _ = decoder.raw_decode(candidate[start:])
                return json.dumps(obj)
            except json.JSONDecodeError:
                continue
    return text


def show_trace(steps: list[dict]) -> None:
    """Render a per-step observability table for workflows and agent runs.

    Supports optional token-usage columns: entries may include 'tokens_in'
    and 'tokens_out'. Non-LLM steps leave them blank.
    """
    headers = ["#", "step", "tool/model", "latency_ms", "tok_in", "tok_out", "detail"]
    rows = []
    for i, s in enumerate(steps, 1):
        rows.append([
            i,
            s.get("step", ""),
            s.get("tool", s.get("model", "")),
            s.get("latency_ms", ""),
            s.get("tokens_in", ""),
            s.get("tokens_out", ""),
            s.get("detail", ""),
        ])
    show_table(headers, rows, max_width=100)


ok("Helpers loaded: show_table, print_json, extract_json, show_trace, ok, _usage_of, _json_default")

display(Markdown('### 0.6 Connect to Oracle'))

# Database connection
conn = oracledb.connect(user=DB_USER, password=DB_PASSWORD, dsn=DB_DSN)
cursor = conn.cursor()

cursor.execute("SELECT banner FROM v$version WHERE ROWNUM = 1")
banner = cursor.fetchone()[0]
cursor.execute("SELECT USER FROM DUAL")
me = cursor.fetchone()[0]

print(banner)
ok(f"Connected to Oracle as {me}")

display(Markdown('### 0.7 Database readiness probe'))

# Database readiness probe
def _scalar(sql: str, params: dict | None = None) -> Any:
    cursor.execute(sql, params or {})
    row = cursor.fetchone()
    return row[0] if row else None


def _try_scalar(label: str, sql: str, params: dict | None = None) -> tuple[Any, str | None]:
    try:
        return _scalar(sql, params), None
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"


checks = []


def check(label: str, ok_flag: bool, detail: str, fix: str, required: bool = True) -> None:
    checks.append({
        "label": label,
        "status": "OK" if ok_flag else ("WARN" if not required else "FAIL"),
        "ok": bool(ok_flag) or not required,
        "required": required,
        "detail": detail,
        "fix": fix,
    })


refresh_msg = "Refresh the preloaded database image or rerun the db-startup shell scripts outside this notebook."

# 1. Connected as the configured application user.
user_now, err = _try_scalar("Current user", "SELECT USER FROM DUAL")
check(
    "Configured database user connected",
    user_now == DB_USER.upper(),
    f"USER={user_now}; expected={DB_USER.upper()}" if not err else err,
    "Reconnect with the DB_USER, DB_PASSWORD, and DB_DSN values in §0.4.",
)

# 2. Canonical tables all present.
canonical_tables = [
    "DISTRICTS", "INFRASTRUCTURE_ASSETS", "MAINTENANCE_LOGS",
    "INSPECTION_REPORTS", "INSPECTION_FINDINGS", "ASSET_CONNECTIONS",
    "DOCUMENT_CHUNKS", "OPERATIONAL_PROCEDURES",
]
try:
    placeholders = ",".join(repr(t) for t in canonical_tables)
    cursor.execute(f"SELECT table_name FROM user_tables WHERE table_name IN ({placeholders})")
    found_tables = {r[0] for r in cursor.fetchall()}
    missing = [t for t in canonical_tables if t not in found_tables]
    check(
        "Canonical PRISM tables exist",
        not missing,
        f"present={len(found_tables)}/{len(canonical_tables)}; missing={', '.join(missing) or 'none'}",
        refresh_msg,
    )
except Exception as exc:
    found_tables = set()
    check("Canonical PRISM tables exist", False, f"{type(exc).__name__}: {exc}", refresh_msg)

# 3. Helper views and graph objects used later.
for view_name in ["V_CHUNKS_UNIFIED", "V_ASSET_SPECS_SUMMARY", "INSPECTION_REPORT_DV"]:
    n_view, err = _try_scalar(
        view_name,
        "SELECT COUNT(*) FROM user_views WHERE view_name = :view_name",
        {"view_name": view_name},
    )
    check(
        f"View {view_name} exists",
        n_view == 1,
        f"count={n_view}" if not err else err,
        refresh_msg,
    )

n_graph, err = _try_scalar(
    "CITYPULSE_GRAPH",
    "SELECT COUNT(*) FROM user_property_graphs WHERE graph_name = 'CITYPULSE_GRAPH'",
)
check("Property graph CITYPULSE_GRAPH exists", n_graph == 1, f"count={n_graph}" if not err else err, refresh_msg)

# 4. Row-count sanity checks. Minimums allow small dataset additions.
minimum_rows = {
    "DISTRICTS": 7,
    "INFRASTRUCTURE_ASSETS": 28,
    "MAINTENANCE_LOGS": 1,
    "INSPECTION_REPORTS": 1,
    "INSPECTION_FINDINGS": 1,
    "ASSET_CONNECTIONS": 1,
    "DOCUMENT_CHUNKS": 1,
}
for table_name, minimum in minimum_rows.items():
    if table_name not in found_tables:
        check(f"{table_name} has data", False, "table missing", refresh_msg)
        continue
    count, err = _try_scalar(table_name, f"SELECT COUNT(*) FROM {table_name}")
    check(
        f"{table_name} has expected data",
        count is not None and count >= minimum,
        f"count={count}; expected>={minimum}" if not err else err,
        refresh_msg,
    )

# 5. Schema/data compatibility checks that catch drift between notebooks and seed data.
criticality_col_count, err = _try_scalar(
    "CRITICALITY column",
    """
        SELECT COUNT(*)
        FROM user_tab_columns
        WHERE table_name = 'INFRASTRUCTURE_ASSETS'
          AND column_name = 'CRITICALITY'
    """,
)
check(
    "INFRASTRUCTURE_ASSETS.CRITICALITY exists",
    criticality_col_count == 1,
    f"count={criticality_col_count}" if not err else err,
    refresh_msg,
)

chunk_context_cols, err = _try_scalar(
    "V_CHUNKS_UNIFIED context columns",
    """
        SELECT COUNT(*)
        FROM user_tab_columns
        WHERE table_name = 'V_CHUNKS_UNIFIED'
          AND column_name IN ('ASSET_NAME', 'ASSET_TYPE', 'DISTRICT_NAME', 'CRITICALITY')
    """,
)
check(
    "V_CHUNKS_UNIFIED exposes agent context",
    chunk_context_cols == 4,
    f"matched_columns={chunk_context_cols}/4" if not err else err,
    refresh_msg,
)

scenario_log_count, err = _try_scalar(
    "Scenario log",
    """
        SELECT COUNT(*)
        FROM maintenance_logs ml
        JOIN infrastructure_assets a ON a.asset_id = ml.asset_id
        WHERE a.name = :asset_name
          AND ml.narrative LIKE '%SCADA correlation drill%'
    """,
    {"asset_name": DEMO_SUBSTATION},
)
check(
    "Golden-path substation scenario data loaded",
    scenario_log_count is not None and scenario_log_count >= 1,
    f"matching_logs={scenario_log_count}" if not err else err,
    refresh_msg,
)

# 6. Demo assets used by scenario constants.
for asset_name in [DEMO_BRIDGE, DEMO_SUBSTATION, DEMO_PIPELINE, DEMO_CONTROL_CENTER, DEMO_EOC]:
    asset_count, err = _try_scalar(
        asset_name,
        "SELECT COUNT(*) FROM infrastructure_assets WHERE name = :name",
        {"name": asset_name},
    )
    check(
        f"Demo asset exists: {asset_name}",
        asset_count == 1,
        f"count={asset_count}" if not err else err,
        "Refresh the preloaded dataset or update the scenario constants in §0.4.",
    )

# 7. ONNX model and vector index.
model_count, err = _try_scalar(
    "ONNX model",
    "SELECT COUNT(*) FROM all_mining_models WHERE model_name = :model_name",
    {"model_name": ONNX_MODEL.upper()},
)
check(
    f"ONNX model {ONNX_MODEL} loaded",
    model_count == 1,
    f"count={model_count}" if not err else err,
    refresh_msg,
)

if model_count == 1:
    dims, err = _try_scalar(
        "Embedding dimensions",
        f"""
            SELECT VECTOR_DIMS(
                VECTOR_EMBEDDING({ONNX_MODEL} USING 'readiness check' AS data)
            )
            FROM DUAL
        """,
    )
    check(
        f"ONNX model {ONNX_MODEL} can embed text",
        dims is not None and dims > 0,
        f"dimensions={dims}" if not err else err,
        refresh_msg,
    )
else:
    check(f"ONNX model {ONNX_MODEL} can embed text", False, "skipped because model was not found", refresh_msg)

index_count, err = _try_scalar(
    "IDX_CHUNK_EMBEDDING",
    "SELECT COUNT(*) FROM user_indexes WHERE index_name = 'IDX_CHUNK_EMBEDDING'",
)
check(
    "HNSW vector index IDX_CHUNK_EMBEDDING exists",
    index_count == 1,
    f"count={index_count}" if not err else err,
    refresh_msg,
)

# 8. Python dependency used in the agent memory section.
try:
    import langgraph_oracledb  # noqa: F401
    langgraph_oracledb_ok = True
except ImportError:
    langgraph_oracledb_ok = False
check(
    "langgraph-oracledb installed",
    langgraph_oracledb_ok,
    f"import={'OK' if langgraph_oracledb_ok else 'FAIL'}",
    "Use the workshop image that includes langgraph-oracledb and langchain-community.",
)

show_table(
    ["check", "status", "detail", "fix if needed"],
    [[c["label"], c["status"], c["detail"], c["fix"]] for c in checks],
    max_width=95,
)

failures = [c for c in checks if c["status"] == "FAIL"]
warnings = [c for c in checks if c["status"] == "WARN"]
if failures:
    msg = "\n".join(f"  - {c['label']}: {c['fix']}" for c in failures)
    raise RuntimeError(f"Readiness probe failed ({len(failures)} required checks). Fix:\n{msg}")

if warnings:
    ok(f"READY with {len(warnings)} warning(s): required checks passed")
else:
    ok(f"READY: {len(checks)} checks passed")

display(Markdown('### 0.8 What data can the agent see?'))

# Data available to the agent
# Asset metadata and flattened JSON specifications for the demo scenarios.
cursor.execute("""
    SELECT asset_name,
           asset_type,
           criticality,
           district_name,
           voltage_rating_kv,
           peak_capacity_mw,
           diameter_mm,
           span_length_m,
           backup_power_hours
    FROM v_asset_specs_summary
    WHERE asset_name IN (:bridge, :substation, :pipeline, :control_center, :eoc)
    ORDER BY criticality DESC, asset_name
""", {
    "bridge": DEMO_BRIDGE,
    "substation": DEMO_SUBSTATION,
    "pipeline": DEMO_PIPELINE,
    "control_center": DEMO_CONTROL_CENTER,
    "eoc": DEMO_EOC,
})
show_table([d[0].lower() for d in cursor.description], cursor.fetchall(), max_width=70)

print("\nRecent unified chunks for the active scenario asset:")
cursor.execute("""
    SELECT source_table,
           asset_name,
           severity,
           criticality,
           TO_CHAR(source_date, 'YYYY-MM-DD') AS source_date,
           SUBSTR(chunk_text, 1, 180) AS preview
    FROM v_chunks_unified
    WHERE asset_name = :asset_name
    ORDER BY source_date DESC NULLS LAST, source_table
    FETCH FIRST 5 ROWS ONLY
""", {"asset_name": DEMO_ASSET})
show_table([d[0].lower() for d in cursor.description], cursor.fetchall(), max_width=90)

print("\nDirected graph edges touching the active scenario asset:")
cursor.execute("""
    WITH directed_edges AS (
        SELECT from_asset, relationship, to_asset
        FROM GRAPH_TABLE (citypulse_graph
            MATCH (a IS asset) -[c IS connected_to]-> (b IS asset)
            COLUMNS (a.name AS from_asset,
                     c.connection_type AS relationship,
                     b.name AS to_asset)
        )
    )
    SELECT 'outgoing' AS direction, from_asset, relationship, to_asset
    FROM directed_edges
    WHERE from_asset = :asset_name
    UNION ALL
    SELECT 'incoming' AS direction, from_asset, relationship, to_asset
    FROM directed_edges
    WHERE to_asset = :asset_name
    ORDER BY direction, relationship, from_asset, to_asset
""", {"asset_name": DEMO_ASSET})
show_table([d[0].lower() for d in cursor.description], cursor.fetchall(), max_width=70)

if warnings:
    ok("Readiness warnings are present; review the readiness table above.")
else:
    ok("OK, done!")

display(Markdown('### 0.9 Known-good scenarios'))

# Known-good scenarios
scenario_rows = [
    (s["name"], s["target_asset"], s["focus"], s["question"])
    for s in SCENARIOS
]
show_table(["scenario", "target_asset", "focus", "good_search_question"], scenario_rows, max_width=95)
ok(f"Active scenario: {ACTIVE_SCENARIO['name']} -> {DEMO_ASSET}")

display(Markdown('### 0.10 Connect to Ollama'))

# Ollama connection check
from langchain_ollama import ChatOllama

llm = ChatOllama(model=OLLAMA_MODEL, base_url=OLLAMA_BASE_URL, temperature=0)

try:
    resp = llm.invoke("Respond with exactly the single word READY.")
    print(f"Reply: {resp.content.strip()!r}")
    ok(f"Ollama reachable: model={OLLAMA_MODEL}")
except Exception as exc:
    msg = str(exc).lower()
    if "model" in msg and ("not found" in msg or "404" in msg):
        raise RuntimeError(
            f"Ollama is reachable at {OLLAMA_BASE_URL} but model '{OLLAMA_MODEL}' is not pulled. "
            f"Run:  ollama pull {OLLAMA_MODEL}"
        ) from exc
    raise RuntimeError(
        f"Cannot reach Ollama at {OLLAMA_BASE_URL}. Is `ollama serve` running? "
        f"Original error: {exc}"
    ) from exc
    ok("There was a problem!")
