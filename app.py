import glob
import os
import secrets
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv
from flask import Flask, redirect, render_template, request, session, url_for
import spotipy
from spotipy.cache_handler import MemoryCacheHandler
from spotipy.oauth2 import SpotifyOAuth

from spotify_client import get_audio_features, get_artist_genres, get_artist_genres_via_search, get_recently_played
from mood_engine import classify_week
from storage import (
    init_db, save_plays, save_artist_genres_by_id, save_artist_genres_by_name,
    load_artist_genres, get_plays_for_range, get_available_weeks,
)

load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET_KEY", secrets.token_hex(32))

# Initialise database on startup
init_db()

SCOPE = "user-read-recently-played"


def _get_oauth(token_info=None):
    # Use an in-memory cache handler so Spotipy never writes .cache files.
    # Pass the current token_info (if any) so refresh still works.
    cache = MemoryCacheHandler(token_info=token_info)
    return SpotifyOAuth(
        client_id=os.getenv("SPOTIPY_CLIENT_ID"),
        client_secret=os.getenv("SPOTIPY_CLIENT_SECRET"),
        redirect_uri=os.getenv("SPOTIPY_REDIRECT_URI"),
        scope=SCOPE,
        show_dialog=True,
        open_browser=False,
        cache_handler=cache,
    )


def _get_spotify():
    """Return an authenticated Spotify client or None if not logged in."""
    token_info = session.get("token_info")
    if not token_info:
        return None

    oauth = _get_oauth(token_info=token_info)
    if oauth.is_token_expired(token_info):
        token_info = oauth.refresh_access_token(token_info["refresh_token"])
        session["token_info"] = token_info

    return spotipy.Spotify(auth=token_info["access_token"])


# -- Routes -------------------------------------------------------------------

@app.route("/")
def index():
    logged_in = "token_info" in session
    return render_template("index.html", logged_in=logged_in)


@app.route("/login")
def login():
    oauth = _get_oauth()
    # Generate a state parameter to protect against CSRF
    state = secrets.token_urlsafe(16)
    session["oauth_state"] = state
    auth_url = oauth.get_authorize_url(state=state)
    return redirect(auth_url)


@app.route("/callback")
def callback():
    # Verify state parameter to prevent CSRF
    expected_state = session.pop("oauth_state", None)
    received_state = request.args.get("state")
    if not expected_state or expected_state != received_state:
        return redirect(url_for("index"))

    oauth = _get_oauth()
    code = request.args.get("code")
    if not code:
        return redirect(url_for("index"))

    token_info = oauth.get_access_token(code, as_dict=True)
    session["token_info"] = token_info
    return redirect(url_for("dashboard"))


@app.route("/logout")
def logout():
    session.clear()
    # Remove any stale Spotipy cache files left from earlier runs
    for cache_file in glob.glob(".cache*"):
        os.remove(cache_file)
    return redirect(url_for("index"))


@app.route("/dashboard")
def dashboard():
    sp = _get_spotify()
    if not sp:
        return redirect(url_for("login"))

    # Get user profile for display & as storage key
    try:
        user = sp.current_user()
    except spotipy.exceptions.SpotifyException as e:
        if e.http_status == 403:
            session.clear()
            return _render_403_error()
        raise
    user_id = user["id"]
    display_name = user.get("display_name", "Listener")

    # ------------------------------------------------------------------
    # Always fetch the latest plays from Spotify and persist them
    # ------------------------------------------------------------------
    try:
        fresh_days_map = get_recently_played(sp, days=7)
        save_plays(user_id, fresh_days_map)

        # Build a flat list of the last 50 tracks (most recent first)
        recent_tracks = []
        for date_str, tracks in fresh_days_map.items():
            for t in tracks:
                recent_tracks.append({**t, "date": date_str})
        recent_tracks.sort(key=lambda t: (t["date"], t["played_at"]), reverse=True)
    except spotipy.exceptions.SpotifyException as e:
        if e.http_status == 403:
            session.clear()
            return _render_403_error()
        raise

    # ------------------------------------------------------------------
    # Determine which week to display
    # ------------------------------------------------------------------
    weeks = get_available_weeks(user_id)
    selected_week = request.args.get("week")  # format: "YYYY-MM-DD"

    if selected_week and any(w[0] == selected_week for w in weeks):
        week_start = selected_week
        week_end = next(w[1] for w in weeks if w[0] == selected_week)
    elif weeks:
        week_start, week_end = weeks[0]
    else:
        # No data at all yet — show empty current week
        now = datetime.now(timezone.utc)
        monday = now - timedelta(days=now.weekday())
        week_start = monday.strftime("%Y-%m-%d")
        week_end = (monday + timedelta(days=6)).strftime("%Y-%m-%d")

    # ------------------------------------------------------------------
    # Load tracks for the selected week from the DB
    # ------------------------------------------------------------------
    days_map = get_plays_for_range(user_id, week_start, week_end)

    # Fill in any missing days in the range
    ws = datetime.strptime(week_start, "%Y-%m-%d")
    for i in range(7):
        d = (ws + timedelta(days=i)).strftime("%Y-%m-%d")
        if d not in days_map:
            days_map[d] = []

    # ------------------------------------------------------------------
    # Mood classification (genre data from cache + fresh lookups)
    # ------------------------------------------------------------------
    all_track_ids = list({t["id"] for tracks in days_map.values() for t in tracks})
    all_artist_ids = list({
        aid for tracks in days_map.values()
        for t in tracks for aid in t.get("artist_ids", [])
    })
    all_artist_names = list({
        name.strip()
        for tracks in days_map.values()
        for t in tracks for name in t.get("artists", "").split(", ")
        if name.strip()
    })

    # Try audio features (may return empty if restricted)
    features = get_audio_features(sp, all_track_ids)

    # Load cached genres from DB, then fill in missing ones
    cached_by_id, cached_by_name = load_artist_genres()

    # Only look up artists we haven't cached yet
    missing_ids = [a for a in all_artist_ids if a not in cached_by_id]
    if missing_ids:
        new_by_id = get_artist_genres(sp, missing_ids)
        if new_by_id:
            save_artist_genres_by_id(new_by_id)
            cached_by_id.update(new_by_id)

    missing_names = [n for n in all_artist_names if n.lower() not in cached_by_name]
    if missing_names and not any(a in cached_by_id for a in all_artist_ids):
        new_by_name = get_artist_genres_via_search(sp, missing_names)
        if new_by_name:
            save_artist_genres_by_name(new_by_name)
            cached_by_name.update(new_by_name)

    week_moods = classify_week(days_map, features, cached_by_id, cached_by_name)

    # Format week label for display
    ws_dt = datetime.strptime(week_start, "%Y-%m-%d")
    we_dt = datetime.strptime(week_end, "%Y-%m-%d")
    week_label = f"{ws_dt.strftime('%b %d')} – {we_dt.strftime('%b %d, %Y')}"

    return render_template(
        "dashboard.html",
        week_moods=week_moods,
        display_name=display_name,
        weeks=weeks,
        selected_week=week_start,
        week_label=week_label,
        recent_tracks=recent_tracks,
    )


def _render_403_error():
    return render_template(
        "error.html",
        title="Account Not Registered",
        message=(
            "This Spotify account is not registered for the app. "
            "In Development Mode, each user must be explicitly added."
        ),
        steps=[
            'Go to <a href="https://developer.spotify.com/dashboard">developer.spotify.com/dashboard</a>',
            "Select your app &rarr; Settings &rarr; User Management",
            "Add the Spotify email address of the account you want to use",
            "Wait a moment, then try logging in again",
        ],
    )


if __name__ == "__main__":
    app.run(debug=True)
