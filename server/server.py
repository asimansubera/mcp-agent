"""
MCP Local Server - built with FastMCP
9 tools: filesystem (create_directory, delete_directory, write_file, read_file, delete_file)
         + SQLite   (db_write, db_read, db_delete, db_clear)

FastMCP auto-generates JSON schemas from type hints + docstrings.

Idempotent by design:
  - create_directory : exist_ok=True
  - write_file       : always overwrites
  - delete_file      : no-op if missing
  - delete_directory : no-op if missing
  - db_write         : UPSERT on unique key
  - db_delete        : no-op if key missing
  - db_clear         : always succeeds
"""

import os
import shutil
import sqlite3
from pathlib import Path

from mcp.server.fastmcp import FastMCP

# ── paths ──────────────────────────────────────────────────────────────────────
WORKSPACE = Path(os.environ.get("MCP_WORKSPACE", "/tmp/mcp_workspace"))
DB_PATH   = Path(os.environ.get("MCP_DB_PATH",   "/tmp/mcp_workspace/data.db"))

WORKSPACE.mkdir(parents=True, exist_ok=True)
DB_PATH.parent.mkdir(parents=True, exist_ok=True)

# ── server ─────────────────────────────────────────────────────────────────────
mcp = FastMCP("local-fs-db-server")


# ── helper ─────────────────────────────────────────────────────────────────────
def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS notes (
            id      INTEGER PRIMARY KEY AUTOINCREMENT,
            key     TEXT NOT NULL UNIQUE,
            value   TEXT NOT NULL,
            updated DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.commit()

    # migration: rename 'created' -> 'updated' if old schema exists
    columns = {row[1] for row in conn.execute("PRAGMA table_info(notes)").fetchall()}
    if "created" in columns and "updated" not in columns:
        conn.execute("ALTER TABLE notes RENAME COLUMN created TO updated")
        conn.commit()

    return conn


# ── Tool 1: create_directory ───────────────────────────────────────────────────
@mcp.tool()
def create_directory(path: str) -> str:
    """Create a directory (and any missing parents) inside the workspace.
    Safe to call multiple times - does nothing if the directory already exists.

    Args:
        path: Relative path to create, e.g. 'reports/2024'
    """
    target = WORKSPACE / path
    target.mkdir(parents=True, exist_ok=True)
    return f"OK: directory created: {target}"


# ── Tool 2: delete_directory ───────────────────────────────────────────────────
@mcp.tool()
def delete_directory(path: str, recursive: bool = False) -> str:
    """Delete a directory from the workspace.
    Use recursive=True to delete a directory that contains files or subdirectories.
    Safe to call if the directory does not exist - returns a warning instead of an error.

    Args:
        path:      Relative path of the directory to delete, e.g. 'reports/2024'
        recursive: If True, delete the directory and all its contents (default False)
    """
    target = WORKSPACE / path
    if not target.exists():
        return f"WARNING: directory not found: {path}"
    if not target.is_dir():
        return f"ERROR: not a directory: {path}"
    if recursive:
        shutil.rmtree(target)
        return f"OK: deleted directory (recursive): {target}"
    try:
        target.rmdir()
        return f"OK: deleted directory: {target}"
    except OSError:
        return (
            f"ERROR: directory not empty: {path}. "
            "Use recursive=True to delete it with all its contents."
        )


# ── Tool 3: write_file ─────────────────────────────────────────────────────────
@mcp.tool()
def write_file(path: str, content: str) -> str:
    """Write text content to a file inside the workspace.
    Always overwrites existing content - safe to call multiple times.

    Args:
        path:    Relative file path, e.g. 'notes/hello.txt'
        content: Text content to write
    """
    target = WORKSPACE / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return f"OK: file written: {target} ({len(content)} chars)"


# ── Tool 4: read_file ──────────────────────────────────────────────────────────
@mcp.tool()
def read_file(path: str) -> str:
    """Read and return the text content of a file inside the workspace.

    Args:
        path: Relative file path to read
    """
    target = WORKSPACE / path
    if not target.exists():
        return f"ERROR: file not found: {path}"
    content = target.read_text(encoding="utf-8")
    return f"OK: content of {path}:\n{content}"


# ── Tool 5: delete_file ────────────────────────────────────────────────────────
@mcp.tool()
def delete_file(path: str) -> str:
    """Delete a file from the workspace.
    Safe to call if the file does not exist - returns a warning instead of an error.

    Args:
        path: Relative file path to delete, e.g. 'notes/hello.txt'
    """
    target = WORKSPACE / path
    if not target.exists():
        return f"WARNING: file not found: {path}"
    if not target.is_file():
        return f"ERROR: not a file: {path}. Use delete_directory to remove directories."
    target.unlink()
    return f"OK: deleted file: {path}"


# ── Tool 6: db_write ───────────────────────────────────────────────────────────
@mcp.tool()
def db_write(key: str, value: str) -> str:
    """Insert or update a key-value note in the SQLite database.
    Uses UPSERT - if the key already exists its value is updated, not duplicated.
    Safe to call multiple times with the same key.

    Args:
        key:   Unique note key / label
        value: Note value / content
    """
    conn = _get_conn()
    conn.execute(
        """
        INSERT INTO notes (key, value, updated)
        VALUES (?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(key) DO UPDATE SET
            value   = excluded.value,
            updated = CURRENT_TIMESTAMP
        """,
        (key, value),
    )
    conn.commit()
    conn.close()
    return f"OK: db upserted key='{key}' value='{value}'"


# ── Tool 7: db_read ────────────────────────────────────────────────────────────
@mcp.tool()
def db_read(key: str = "", limit: int = 10) -> str:
    """Read notes from the SQLite database. Optionally filter by key.

    Args:
        key:   Filter by this exact key (leave empty to return all rows)
        limit: Maximum number of rows to return (default 10)
    """
    conn = _get_conn()
    if key:
        rows = conn.execute(
            "SELECT id, key, value, updated FROM notes WHERE key=? ORDER BY id DESC LIMIT ?",
            (key, limit),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT id, key, value, updated FROM notes ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    conn.close()

    if not rows:
        return "OK: no rows found."

    lines = ["id | key | value | updated"]
    lines += [f"{r[0]} | {r[1]} | {r[2]} | {r[3]}" for r in rows]
    return "\n".join(lines)


# ── Tool 8: db_delete ──────────────────────────────────────────────────────────
@mcp.tool()
def db_delete(key: str) -> str:
    """Delete a single note from the SQLite database by key.
    Safe to call if the key does not exist - returns a warning instead of an error.

    Args:
        key: The exact key of the note to delete
    """
    conn = _get_conn()
    cur  = conn.execute("DELETE FROM notes WHERE key=?", (key,))
    conn.commit()
    conn.close()
    if cur.rowcount == 0:
        return f"WARNING: no row found with key='{key}'"
    return f"OK: deleted db row with key='{key}'"


# ── Tool 9: db_clear ───────────────────────────────────────────────────────────
@mcp.tool()
def db_clear() -> str:
    """Delete ALL notes from the SQLite database. This cannot be undone.
    Use db_delete to remove a single row by key instead.
    """
    conn = _get_conn()
    cur  = conn.execute("DELETE FROM notes")
    conn.commit()
    conn.close()
    return f"OK: cleared all db rows ({cur.rowcount} deleted)"


# ── entrypoint ─────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    mcp.run(transport="stdio")