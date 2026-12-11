"""Optionally clear this workshop run’s CITY_* tables.

Run with ``%run -i notebooks/agent_memory/assets/reset_workspace.py`` only when a clean reset is needed.
"""

# Optional: wipe all CITY_* tables for a clean slate.
# Safe to run multiple times; safe to skip.
_to_drop = (
    # Drop the hand-rolled tables first (they have FKs into CITY_ASSET).
    "CITY_INSPECTION_FINDING", "CITY_ASSET",
    # Then the SDK's tables (FK-cascaded in this order).
    "CITY_MEMORY", "CITY_MESSAGE", "CITY_RECORD_CHUNKS",
    "CITY_THREAD", "CITY_ACTOR_PROFILE",
    "CITY_ORACLEAGENTMEMORY_SCHEMA_META",
)
with vector_conn.cursor() as cur:
    for t in _to_drop:
        try:
            cur.execute(f'DROP TABLE "{t}" CASCADE CONSTRAINTS')
            print(f"  dropped {t}")
        except Exception:
            pass  # table didn't exist - fine
vector_conn.commit()
ok("Workspace clean. RESTART THE KERNEL before re-running Part 2 if you've already done it.")