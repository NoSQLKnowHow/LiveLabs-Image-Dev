"""Configure the Data Fundamentals notebook and check lab readiness.

Run from the notebook with ``%run -i notebooks/data_fundamentals/assets/preparation.py`` so
the variables, helpers, and database connection remain available to later cells.
"""

# Configuration and scenarios
import os
from dotenv import load_dotenv

# === CONFIGURATION - UPDATE THESE VALUES IF NECESSARY ===
DB_USER     = os.getenv("DBUSER", "prism")
DB_PASSWORD = os.getenv("DBPASSWORD", "CHANGE_ME")
DB_DSN = os.getenv("DBCONNECTION") or "aidbfree:1521/FREEPDB1"
ONNX_MODEL  = os.getenv("ONNX_MODEL", "ALL_MINILM_L12_V2")

# Demo constants used throughout the lab. Change these once if you customize the seed data.
DEMO_BRIDGE         = "Harbor Bridge"
DEMO_SUBSTATION     = "Substation Gamma"
DEMO_PIPELINE       = "Pipeline North-7"
DEMO_CONTROL_CENTER = "City Operations Control Center"
DEMO_EOC            = "Emergency Operations Center"

SCENARIOS = [
    {
        "name": "Bridge structural risk",
        "target_asset": DEMO_BRIDGE,
        "question": f"What evidence suggests structural risk on {DEMO_BRIDGE}?",
        "related_assets": ["Harbor Bridge Sensor Array A", "Harbor Bridge Sensor Array B", DEMO_EOC],
    },
    {
        "name": "Substation cascading outage",
        "target_asset": DEMO_SUBSTATION,
        "question": f"What recent evidence points to electrical instability at {DEMO_SUBSTATION} and what connected assets may be affected?",
        "related_assets": [DEMO_CONTROL_CENTER, DEMO_EOC, "Ironworks Water Treatment Plant", "Substation Epsilon"],
    },
    {
        "name": "Pipeline leak response",
        "target_asset": DEMO_PIPELINE,
        "question": f"What leak or pressure evidence affects {DEMO_PIPELINE} and what response actions are required?",
        "related_assets": [DEMO_CONTROL_CENTER, DEMO_EOC, "Northern Reservoir"],
    },
]

print(f"Configuration complete: {len(SCENARIOS)} scenarios configured; default demo bridge is {DEMO_BRIDGE}.")

# Imports and helper functions
# Install and import dependencies
import oracledb
import json
import html
from IPython.display import HTML, display
from decimal import Decimal

import networkx as nx
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches

# Return LOB columns as Python strings instead of LOB objects
oracledb.defaults.fetch_lobs = False

def ok(msg: str) -> None:
    """Print a green check confirmation line at the end of successful cells."""
    display(HTML(
        f"<span style='color:#1a7f37;font-weight:700'>&#10003;</span>"
        f" <span style='color:#1a7f37'>{html.escape(msg)}</span>"
    ))


def show_table(headers, rows, max_width=80):
    """Display query results as a clean HTML table."""
    style_th = "border:1px solid #ddd; padding:6px 10px; background:#f4f4f4; text-align:left;"
    style_td = f"border:1px solid #ddd; padding:6px 10px; white-space:pre-wrap; max-width:{max_width}ch; word-wrap:break-word;"
    def esc(value):
        return html.escape("" if value is None else str(value))
    h = '<table style="border-collapse:collapse; font-size:13px;">'
    h += "<tr>" + "".join(f"<th style=\"{style_th}\">{esc(c)}</th>" for c in headers) + "</tr>"
    for row in rows:
        h += "<tr>" + "".join(f"<td style=\"{style_td}\">{esc(v)}</td>" for v in row) + "</tr>"
    h += "</table>"
    display(HTML(h))

ok("Dependencies loaded.")

def _json_default(obj):
    """Handle Oracle types that json.dumps doesn't know about."""
    if isinstance(obj, Decimal):
        return float(obj)
    return str(obj)

def print_json(result):
    """Pretty-print a JSON result from Oracle."""
    if isinstance(result, str):
        result = json.loads(result)
    print(json.dumps(result, indent=2, default=_json_default))

def rename_fused_score(result):
    """Rename 'score' to 'fused_score' in hybrid search results for clarity."""
    if isinstance(result, str):
        result = json.loads(result)
    for item in result:
        if 'score' in item:
            item['fused_score'] = item.pop('score')
    return result

def show_graph(edges, node_types=None, highlight_nodes=None, title=None):
    """Visualize a network graph from (from_node, relationship, to_node) tuples."""
    G = nx.DiGraph()
    for src, rel, tgt in edges:
        G.add_edge(src, tgt, label=rel)

    # Color palette by asset type
    palette = ['#4E79A7', '#F28E2B', '#59A14F', '#76B7B2', '#EDC948',
              '#B07AA1', '#FF9DA7', '#9C755F', '#BAB0AC', '#E15759']
    type_colors = {}
    if node_types:
        for i, t in enumerate(sorted(set(node_types.values()))):
            type_colors[t] = palette[i % len(palette)]

    node_colors = []
    for node in G.nodes():
        if highlight_nodes and node in highlight_nodes:
            node_colors.append('#E15759')
        elif node_types and node in node_types:
            node_colors.append(type_colors[node_types[node]])
        else:
            node_colors.append('#4E79A7')

    fig, ax = plt.subplots(figsize=(14, 9))
    pos = nx.spring_layout(G, k=2.5, seed=42)
    node_size = 2200
    # Pass the real node size to the edge renderer so arrowheads stop at the
    # circle boundary instead of being drawn underneath the node fill.
    edge_node_size = node_size + 450
    nx.draw_networkx_nodes(G, pos, node_color=node_colors,
                           node_size=node_size, alpha=0.9, ax=ax)
    nx.draw_networkx_labels(G, pos, font_size=7, font_weight='bold', ax=ax)
    nx.draw_networkx_edges(G, pos, edge_color='#555555', arrows=True,
                           arrowstyle='-|>', arrowsize=24, width=1.8,
                           node_size=edge_node_size,
                           connectionstyle='arc3,rad=0.1', ax=ax)
    edge_labels = nx.get_edge_attributes(G, 'label')
    nx.draw_networkx_edge_labels(G, pos, edge_labels,
                                  font_size=6, font_color='#444444', ax=ax)
    if title:
        ax.set_title(title, fontsize=14, fontweight='bold', pad=20)
    if node_types:
        handles = [mpatches.Patch(color=c, label=t) for t, c in type_colors.items()]
        if highlight_nodes:
            handles.append(mpatches.Patch(color='#E15759', label='critical incident'))
        ax.legend(handles=handles, loc='upper left', fontsize=8)
    ax.axis('off')
    plt.tight_layout()
    plt.show()

ok("Functions loaded, and cell complete!")

# Database connection
# Connect to Oracle AI Database 26ai (thin mode - no Oracle Client needed)
conn = oracledb.connect(user=DB_USER, password=DB_PASSWORD, dsn=DB_DSN)
cursor = conn.cursor()

# Verify the connection
cursor.execute("SELECT banner FROM v$version WHERE ROWNUM = 1")
banner = cursor.fetchone()[0]
print(f"{banner}")
ok("Connected successfully!")

# Readiness checks
# Quick workshop readiness probe. Keep this cell fast and safe to re-run.

def _scalar(sql, params=None):
    cursor.execute(sql, params or {})
    row = cursor.fetchone()
    return row[0] if row else None


def _try_scalar(label, sql, params=None):
    try:
        return _scalar(sql, params), None
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"


checks = []


def check(label, ok_flag, detail, fix, required=True):
    checks.append({
        "label": label,
        "status": "OK" if ok_flag else ("WARN" if not required else "FAIL"),
        "ok": bool(ok_flag) or not required,
        "required": required,
        "detail": detail,
        "fix": "" if ok_flag else fix,
    })


# 1. Confirm the connected schema. The notebook uses unqualified object names,
# so the connected user must own the Prism objects or have synonyms in place.
current_user, err = _try_scalar("Current user", "SELECT USER FROM DUAL")
check(
    "Connected database user",
    current_user is not None,
    f"USER={current_user}" if not err else err,
    "Re-run the connection cell after checking DB_USER, DB_PASSWORD, and DB_DSN.",
)

# 2. Required relational/vector tables.
required_tables = [
    "DISTRICTS",
    "INFRASTRUCTURE_ASSETS",
    "OPERATIONAL_PROCEDURES",
    "MAINTENANCE_LOGS",
    "INSPECTION_REPORTS",
    "INSPECTION_FINDINGS",
    "ASSET_CONNECTIONS",
    "DOCUMENT_CHUNKS",
]

try:
    placeholders = ",".join(f"'{t}'" for t in required_tables)
    cursor.execute(f"""
        SELECT table_name
        FROM user_tables
        WHERE table_name IN ({placeholders})
    """)
    found_tables = {row[0] for row in cursor.fetchall()}
    missing_tables = [t for t in required_tables if t not in found_tables]
    check(
        "Required Prism tables exist",
        not missing_tables,
        f"present={len(found_tables)}/{len(required_tables)}; missing={', '.join(missing_tables) or 'none'}",
        "Create the Prism schema objects before running this lab. See ingestion/db-startup/30-create-prism-db-objects.sh.",
    )
except Exception as exc:
    found_tables = set()
    check(
        "Required Prism tables exist",
        False,
        f"{type(exc).__name__}: {exc}",
        "Create the Prism schema objects before running this lab. See ingestion/db-startup/30-create-prism-db-objects.sh.",
    )

# 3. Row-count sanity checks. Use minimums so the check survives small dataset additions.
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
        check(
            f"{table_name} has data",
            False,
            "table missing",
            "Load the Prism sample data and run the chunk/embed ingestion step before continuing.",
        )
        continue
    count, err = _try_scalar(f"Count {table_name}", f"SELECT COUNT(*) FROM {table_name}")
    check(
        f"{table_name} has data",
        count is not None and count >= minimum,
        f"count={count}; expected>={minimum}" if not err else err,
        "Load the Prism sample data. If DOCUMENT_CHUNKS is empty, run the chunk/embed ingestion step.",
    )

# 4. Objects used by later sections.
for view_name, purpose in [
    ("V_CHUNKS_UNIFIED", "semantic search examples"),
    ("V_CHUNKS_OPERATIONAL_PROCEDURES", "SOP semantic search examples"),
    ("V_OPERATIONAL_PROCEDURE_SUMMARY", "SOP JSON projection examples"),
    ("V_ASSET_SPECS_SUMMARY", "JSON specification examples"),
]:
    view_count, err = _try_scalar(
        view_name,
        "SELECT COUNT(*) FROM user_views WHERE view_name = :view_name",
        {"view_name": view_name},
    )
    check(
        f"View {view_name} exists",
        view_count == 1,
        f"count={view_count}" if not err else err,
        f"Create or refresh {view_name}; it is used by {purpose}.",
    )

graph_count, err = _try_scalar(
    "CITYPULSE_GRAPH",
    "SELECT COUNT(*) FROM user_property_graphs WHERE graph_name = 'CITYPULSE_GRAPH'",
)
check(
    "Property graph CITYPULSE_GRAPH exists",
    graph_count == 1,
    f"count={graph_count}" if not err else err,
    "Create the CITYPULSE_GRAPH property graph before continuing.",
)

# 5. Schema compatibility checks that catch notebook/data drift.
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
    "Re-run the schema creation script that adds the CRITICALITY column.",
)

chunk_column_count, err = _try_scalar(
    "V_CHUNKS_UNIFIED columns",
    """
        SELECT COUNT(*)
        FROM user_tab_columns
        WHERE table_name = 'V_CHUNKS_UNIFIED'
          AND column_name IN ('ASSET_NAME', 'DISTRICT_NAME', 'CRITICALITY')
    """,
)
check(
    "V_CHUNKS_UNIFIED exposes asset context",
    chunk_column_count == 3,
    f"matched_columns={chunk_column_count}/3" if not err else err,
    "Refresh the helper views so vector-search examples can show asset context.",
)

substation_key_count, err = _try_scalar(
    "Substation JSON keys",
    """
        SELECT COUNT(*)
        FROM infrastructure_assets
        WHERE asset_type = 'substation'
          AND json_exists(specifications, '$.voltageRating_kv')
          AND json_exists(specifications, '$.transformerCount')
          AND json_exists(specifications, '$.peakCapacity_mw')
          AND json_exists(specifications, '$.coolingType')
    """,
)
check(
    "Substation JSON keys match notebook examples",
    substation_key_count == 3,
    f"matching_substations={substation_key_count}/3" if not err else err,
    "Reload the latest PRISM seed data or update the JSON path examples.",
)

scenario_log_count, err = _try_scalar(
    "Scenario logs",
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
    "Golden-path incident data loaded",
    scenario_log_count and scenario_log_count >= 1,
    f"matching_logs={scenario_log_count}" if not err else err,
    "Reload ingestion/db-startup/35-load-prism-initial-data.sh, then rerun vector ingestion.",
)

# 6. Demo records used throughout the notebook.
for label, asset_name in [
    ("Demo bridge", DEMO_BRIDGE),
    ("Demo substation", DEMO_SUBSTATION),
    ("Demo pipeline", DEMO_PIPELINE),
    ("Demo operations center", DEMO_CONTROL_CENTER),
    ("Demo emergency operations center", DEMO_EOC),
]:
    asset_count, err = _try_scalar(
        asset_name,
        "SELECT COUNT(*) FROM infrastructure_assets WHERE name = :name",
        {"name": asset_name},
    )
    check(
        f"{label} exists: {asset_name}",
        asset_count == 1,
        f"count={asset_count}" if not err else err,
        "Reload the Prism sample data or update the demo asset constants in this notebook.",
    )

# 7. ONNX model exists and can produce embeddings.
model_count, err = _try_scalar(
    "ONNX model",
    """
        SELECT COUNT(*)
        FROM all_mining_models
        WHERE model_name = :model_name
    """,
    {"model_name": ONNX_MODEL.upper()},
)
check(
    f"ONNX model {ONNX_MODEL} exists",
    model_count == 1,
    f"count={model_count}" if not err else err,
    "Load the ONNX embedding model.",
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
        "Confirm the model name and that the connected user can execute VECTOR_EMBEDDING with it.",
    )
else:
    check(
        f"ONNX model {ONNX_MODEL} can embed text",
        False,
        "skipped because model was not found",
        "Load the ONNX embedding model.",
    )

# 8. The HNSW vector index should exist before learners run vector searches.
# If it is missing, create it here so the rest of the notebook can proceed.
index_count, err = _try_scalar(
    "IDX_CHUNK_EMBEDDING",
    "SELECT COUNT(*) FROM user_indexes WHERE index_name = 'IDX_CHUNK_EMBEDDING'",
)
index_detail = f"count={index_count}" if not err else err

if index_count != 1:
    try:
        cursor.execute("""
            CREATE VECTOR INDEX idx_chunk_embedding
                ON document_chunks(embedding)
                ORGANIZATION INMEMORY NEIGHBOR GRAPH
                DISTANCE COSINE
                WITH TARGET ACCURACY 95
        """)
        index_count, err = _try_scalar(
            "IDX_CHUNK_EMBEDDING after create",
            "SELECT COUNT(*) FROM user_indexes WHERE index_name = 'IDX_CHUNK_EMBEDDING'",
        )
        index_detail = f"count={index_count}"
    except Exception as exc:
        index_count = 0
        index_detail = f"Automatic create failed: {type(exc).__name__}: {exc}"

check(
    "Existing HNSW vector index IDX_CHUNK_EMBEDDING",
    index_count == 1,
    index_detail,
    "The notebook could not create the vector index automatically. Check database vector memory and privileges.",
)

# Render the readiness summary.
show_table(
    ["Check", "Status", "Detail", "Fix if needed"],
    [[c["label"], c["status"], c["detail"], c["fix"]] for c in checks],
    max_width=95,
)

failures = [c for c in checks if c["status"] == "FAIL"]
warnings = [c for c in checks if c["status"] == "WARN"]

if failures:
    fixes = "\n".join(f"- {c['label']}: {c['fix']}" for c in failures)
    raise RuntimeError(
        f"Readiness check failed: {len(failures)} required check(s) failed.\n"
        f"Fix these before continuing:\n{fixes}"
    )

if warnings:
    print(f"Readiness passed with {len(warnings)} warning(s). You can continue.")
else:
    ok("Readiness passed. You can continue with Section 1.")
