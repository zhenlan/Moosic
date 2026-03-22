from datetime import datetime, timedelta, timezone

import spotipy


def get_recently_played(sp, days=7):
    """Fetch recently played tracks and group them by day.

    Returns a dict: {date_str: [track_info, ...]} for each of the past `days` days.
    Spotify limits this to the most recent 50 tracks.
    """
    now = datetime.now(timezone.utc)
    start = now - timedelta(days=days)
    after_ms = int(start.timestamp() * 1000)

    results = sp.current_user_recently_played(limit=50, after=after_ms)
    items = results.get("items", [])

    # Build date range (most recent first)
    days_map = {}
    for d in range(days):
        date = (now - timedelta(days=d)).strftime("%Y-%m-%d")
        days_map[date] = []

    for item in items:
        played_at = item["played_at"]  # ISO 8601 string
        dt = datetime.fromisoformat(played_at.replace("Z", "+00:00"))
        date_str = dt.strftime("%Y-%m-%d")
        if date_str in days_map:
            track = item["track"]
            artist_ids = [a["id"] for a in track["artists"] if a.get("id")]
            days_map[date_str].append({
                "id": track["id"],
                "name": track["name"],
                "artists": ", ".join(a["name"] for a in track["artists"]),
                "artist_ids": artist_ids,
                "album": track["album"]["name"],
                "image": track["album"]["images"][0]["url"] if track["album"]["images"] else None,
                "played_at": dt.strftime("%H:%M"),
            })

    return days_map


def get_audio_features(sp, track_ids):
    """Fetch audio features for a list of track IDs.

    Returns a dict: {track_id: {valence, energy, ...}} or empty dict if the
    endpoint is restricted (403).
    """
    if not track_ids:
        return {}

    features = {}
    try:
        for i in range(0, len(track_ids), 100):
            batch = track_ids[i:i + 100]
            results = sp.audio_features(batch)
            if results:
                for feat in results:
                    if feat:
                        features[feat["id"]] = {
                            "valence": feat["valence"],
                            "energy": feat["energy"],
                            "danceability": feat["danceability"],
                            "tempo": feat["tempo"],
                        }
    except spotipy.exceptions.SpotifyException:
        # Audio features endpoint is restricted for this app — return empty
        # so the caller falls back to genre-based classification.
        return {}
    return features


def get_artist_genres(sp, artist_ids):
    """Fetch genres for a list of artist IDs via the batch artists endpoint.

    Returns a dict: {artist_id: [genre, ...]} or empty dict on 403.
    """
    if not artist_ids:
        return {}

    genres = {}
    unique_ids = list(set(artist_ids))
    try:
        # Spotify accepts up to 50 artist IDs per call
        for i in range(0, len(unique_ids), 50):
            batch = unique_ids[i:i + 50]
            results = sp.artists(batch)
            for artist in results.get("artists", []):
                if artist:
                    genres[artist["id"]] = artist.get("genres", [])
    except spotipy.exceptions.SpotifyException:
        return {}
    return genres


def get_artist_genres_via_search(sp, artist_names):
    """Fallback: look up artist genres by searching for each unique artist name.

    Returns a dict: {artist_name_lower: [genre, ...]}
    Uses sp.search() which is typically not restricted.
    """
    if not artist_names:
        return {}

    genres = {}
    for name in artist_names:
        try:
            results = sp.search(q=f'artist:"{name}"', type="artist", limit=1)
            items = results.get("artists", {}).get("items", [])
            if items:
                genres[name.lower()] = items[0].get("genres", [])
        except spotipy.exceptions.SpotifyException:
            continue
    return genres
