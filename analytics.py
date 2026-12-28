"""Schema-aware, read-only summaries of an OpenCode V2 SQLite database."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3


METRICS = (
    "tokens_input", "tokens_output", "tokens_reasoning",
    "tokens_cache_read", "tokens_cache_write",
)


def read_stats(path: str) -> dict:
    source = Path(path).expanduser().resolve(strict=True)
    if not source.is_file() or source.suffix.lower() not in {".db", ".sqlite", ".sqlite3"}:
        raise ValueError("Choose an existing SQLite database file.")
    # mode=ro observes the live WAL without writing to the source database.
    uri = source.as_uri() + "?mode=ro"
    db = sqlite3.connect(uri, uri=True, timeout=2)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA query_only=ON")
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"session_v2", "session_message"}.issubset(tables):
            raise ValueError("This database has no compatible OpenCode V2 session tables.")
        columns = {row[1] for row in db.execute("PRAGMA table_info(session_v2)")}
        if not {"id", "time_created", "directory", "title", *METRICS}.issubset(columns):
            raise ValueError("This OpenCode version has unsupported session columns.")
        now = datetime.now(timezone.utc)
        start = (now.date() - timedelta(days=364)).isoformat()
        days = {(now.date() - timedelta(days=i)).isoformat(): 0 for i in range(365)}
        projects = defaultdict(lambda: {"sessions": 0, "recent": 0, "input": 0, "output": 0})
        hours = [0] * 24
        weekdays = [0] * 7
        totals = {name: 0 for name in METRICS}
        count = 0
        for row in db.execute(
            "SELECT id, directory, time_created, " + ", ".join(METRICS) + " FROM session_v2"
        ):
            count += 1
            for name in METRICS:
                totals[name] += row[name] or 0
            dt = datetime.fromtimestamp(row["time_created"] / 1000, timezone.utc)
            day = dt.date().isoformat()
            if day in days:
                days[day] += 1
            hours[dt.hour] += 1
            weekdays[dt.weekday()] += 1
            name = Path(row["directory"] or "Unknown").name or "Unknown"
            project = projects[name]
            project["sessions"] += 1
            project["recent"] += int(day >= (now.date() - timedelta(days=29)).isoformat())
            project["input"] += row["tokens_input"] or 0
            project["output"] += row["tokens_output"] or 0
        message_types = Counter()
        user_chars = 0
        for row in db.execute(
            "SELECT type, COUNT(*) AS n, "
            "COALESCE(SUM(CASE WHEN type='user' THEN LENGTH(json_extract(data, '$.text')) ELSE 0 END),0) AS chars "
            "FROM session_message GROUP BY type"
        ):
            message_types[row["type"]] = row["n"]
            user_chars += row["chars"]
        model_rows = db.execute(
            "SELECT json_extract(data,'$.model.providerID') AS provider, "
            "json_extract(data,'$.model.modelID') AS model, COUNT(*) AS messages, "
            "COALESCE(SUM(CAST(json_extract(data,'$.tokens.input') AS INTEGER)),0) AS input, "
            "COALESCE(SUM(CAST(json_extract(data,'$.tokens.output') AS INTEGER)),0) AS output "
            "FROM session_message WHERE type='assistant' GROUP BY provider, model "
            "ORDER BY input DESC LIMIT 12"
        ).fetchall()
        daily_rows = db.execute(
            "SELECT date(time_created/1000,'unixepoch') AS day, "
            "COALESCE(SUM(CAST(json_extract(data,'$.tokens.input') AS INTEGER)),0) AS input, "
            "COALESCE(SUM(CAST(json_extract(data,'$.tokens.output') AS INTEGER)),0) AS output "
            "FROM session_message WHERE type='assistant' AND time_created >= ? "
            "GROUP BY day ORDER BY day",
            (int(datetime.fromisoformat(start).replace(tzinfo=timezone.utc).timestamp() * 1000),),
        ).fetchall()
        top = db.execute(
            "SELECT title, directory, tokens_input, tokens_output, tokens_cache_read "
            "FROM session_v2 ORDER BY "
            "(tokens_input + tokens_output + tokens_cache_read) DESC LIMIT 8"
        ).fetchall()
        return {
            "updated_at": now.isoformat(),
            "sessions": count,
            "messages": dict(message_types),
            "user_chars": user_chars,
            "user_tokens_estimate": round(user_chars / 4),
            "tokens": totals,
            "daily": [dict(row) for row in daily_rows],
            "calendar": [{"date": day, "count": n} for day, n in sorted(days.items())],
            "hours_utc": hours,
            "weekdays_utc": weekdays,
            "projects": sorted(
                [{"name": name, **p} for name, p in projects.items()],
                key=lambda p: (p["recent"], p["sessions"]), reverse=True,
            )[:12],
            "models": [
                {"name": f"{row['provider'] or 'unknown'}/{row['model'] or 'unknown'}",
                 "messages": row["messages"], "input": row["input"], "output": row["output"]}
                for row in model_rows
            ],
            "top_sessions": [
                {"title": row["title"] or "Untitled", "project": Path(row["directory"] or "").name,
                 "input": row["tokens_input"], "output": row["tokens_output"],
                 "cache_read": row["tokens_cache_read"]} for row in top
            ],
        }
    finally:
        db.close()
