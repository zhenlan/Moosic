import sqlite3
import os
from datetime import datetime, timedelta

DB_PATH = os.path.join(os.path.dirname(__file__), "listening_history.db")


def _get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    """Create tables if they don't exist, and migrate schema if needed."""
    conn = _get_conn()

    # Check if we need to migrate the plays table (old schema had
    # UNIQUE(user_id, track_id, played_at) which can collide across days)
    cursor = conn.execute("SELECT sql FROM sqlite_master WHERE name='plays'")
    row = cursor.fetchone()
    if row and "played_date" not in row["sql"].split("UNIQUE")[1] if "UNIQUE" in row["sql"] else False:
        # Migrate: create new table, copy data, swap
        conn.execute("ALTER TABLE plays RENAME TO plays_old")
        conn.execute("""
            CREATE TABLE plays (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                track_id TEXT NOT NULL,
                track_name TEXT NOT NULL,
                artists TEXT NOT NULL,
                artist_ids TEXT NOT NULL,
                album TEXT NOT NULL,
                image_url TEXT,
                played_at TEXT NOT NULL,
                played_date TEXT NOT NULL,
                UNIQUE(user_id, track_id, played_date, played_at)
            )
        """)
        conn.execute("""
            INSERT OR IGNORE INTO plays
                (user_id, track_id, track_name, artists, artist_ids,
                 album, image_url, played_at, played_date)
            SELECT user_id, track_id, track_name, artists, artist_ids,
                   album, image_url, played_at, played_date
            FROM plays_old
        """)
        conn.execute("DROP TABLE plays_old")
    else:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS plays (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                track_id TEXT NOT NULL,
                track_name TEXT NOT NULL,
                artists TEXT NOT NULL,
                artist_ids TEXT NOT NULL,
                album TEXT NOT NULL,
                image_url TEXT,
                played_at TEXT NOT NULL,
                played_date TEXT NOT NULL,
                UNIQUE(user_id, track_id, played_date, played_at)
            )
        """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS artist_genres (
            artist_id TEXT,
            artist_name TEXT,
            genres TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (artist_id, artist_name)
        )
    """)
    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_plays_user_date
        ON plays(user_id, played_date)
    """)
    conn.commit()
    conn.close()


def save_plays(user_id, days_map):
    """Persist tracks from a days_map into the database.

    Inserts are IGNORE'd on the unique constraint so duplicates are skipped.
    """
    conn = _get_conn()
    for date_str, tracks in days_map.items():
        for t in tracks:
            conn.execute("""
                INSERT OR IGNORE INTO plays
                    (user_id, track_id, track_name, artists, artist_ids,
                     album, image_url, played_at, played_date)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                user_id,
                t["id"],
                t["name"],
                t["artists"],
                ",".join(t.get("artist_ids", [])),
                t["album"],
                t.get("image"),
                t["played_at"],
                date_str,
            ))
    conn.commit()
    conn.close()


def save_artist_genres_by_id(genres_dict):
    """Save genres keyed by artist ID."""
    conn = _get_conn()
    now = datetime.utcnow().isoformat()
    for artist_id, genres in genres_dict.items():
        conn.execute("""
            INSERT OR REPLACE INTO artist_genres (artist_id, artist_name, genres, updated_at)
            VALUES (?, '', ?, ?)
        """, (artist_id, ",".join(genres), now))
    conn.commit()
    conn.close()


def save_artist_genres_by_name(genres_dict):
    """Save genres keyed by artist name (lowercase)."""
    conn = _get_conn()
    now = datetime.utcnow().isoformat()
    for name, genres in genres_dict.items():
        conn.execute("""
            INSERT OR REPLACE INTO artist_genres (artist_id, artist_name, genres, updated_at)
            VALUES ('', ?, ?, ?)
        """, (name, ",".join(genres), now))
    conn.commit()
    conn.close()


def load_artist_genres():
    """Load all cached artist genres.

    Returns (by_id, by_name) tuple of dicts.
    """
    conn = _get_conn()
    rows = conn.execute("SELECT artist_id, artist_name, genres FROM artist_genres").fetchall()
    conn.close()

    by_id = {}
    by_name = {}
    for row in rows:
        genre_list = [g for g in row["genres"].split(",") if g]
        if row["artist_id"]:
            by_id[row["artist_id"]] = genre_list
        if row["artist_name"]:
            by_name[row["artist_name"]] = genre_list
    return by_id, by_name


def get_plays_for_range(user_id, start_date, end_date):
    """Fetch stored plays for a user between start_date and end_date (inclusive).

    Returns a days_map: {date_str: [track_info, ...]}
    """
    conn = _get_conn()
    rows = conn.execute("""
        SELECT track_id, track_name, artists, artist_ids,
               album, image_url, played_at, played_date
        FROM plays
        WHERE user_id = ? AND played_date >= ? AND played_date <= ?
        ORDER BY played_date DESC, played_at DESC
    """, (user_id, start_date, end_date)).fetchall()
    conn.close()

    days_map = {}
    for row in rows:
        d = row["played_date"]
        if d not in days_map:
            days_map[d] = []
        days_map[d].append({
            "id": row["track_id"],
            "name": row["track_name"],
            "artists": row["artists"],
            "artist_ids": [a for a in row["artist_ids"].split(",") if a],
            "album": row["album"],
            "image": row["image_url"],
            "played_at": row["played_at"],
        })
    return days_map


def get_available_weeks(user_id, min_weeks=8):
    """Return a list of (week_start, week_end) tuples for navigation.

    Always provides at least `min_weeks` weeks going back from the current
    week, and extends further if the earliest recorded play is even older.
    Weeks run Monday–Sunday. Returns most recent first.
    """
    conn = _get_conn()
    rows = conn.execute("""
        SELECT MIN(played_date) as earliest FROM plays
        WHERE user_id = ?
    """, (user_id,)).fetchone()
    conn.close()

    today = datetime.utcnow()
    current_monday = today - timedelta(days=today.weekday())

    # Go back at least min_weeks
    min_start = current_monday - timedelta(weeks=min_weeks - 1)

    # If there's data older than that, extend further back
    if rows and rows["earliest"]:
        earliest = datetime.strptime(rows["earliest"], "%Y-%m-%d")
        earliest_monday = earliest - timedelta(days=earliest.weekday())
        start = min(min_start, earliest_monday)
    else:
        start = min_start

    weeks = []
    while start <= current_monday:
        end = start + timedelta(days=6)
        weeks.append((start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d")))
        start += timedelta(days=7)

    weeks.reverse()  # most recent first
    return weeks
