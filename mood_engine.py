from datetime import datetime


MOODS = {
    "happy": {"emoji": "😊", "color": "#FFD93D", "label": "Happy"},
    "calm": {"emoji": "😌", "color": "#6BCB77", "label": "Calm"},
    "sad": {"emoji": "😢", "color": "#4D96FF", "label": "Sad"},
    "intense": {"emoji": "🔥", "color": "#FF6B6B", "label": "Intense"},
    "neutral": {"emoji": "😐", "color": "#C4C4C4", "label": "Neutral"},
}

# Genre keywords → mood mapping.  A genre containing any of these substrings
# is counted toward the corresponding mood.
GENRE_MOOD_MAP = {
    "happy": ["pop", "dance", "disco", "funk", "party", "reggaeton", "afrobeat",
              "k-pop", "j-pop", "latin pop", "tropical"],
    "calm": ["chill", "ambient", "acoustic", "classical", "jazz", "bossa",
             "lo-fi", "lofi", "new age", "sleep", "piano", "folk",
             "singer-songwriter", "soft"],
    "sad": ["sad", "emo", "blues", "soul", "r&b", "heartbreak", "indie folk",
            "slowcore", "melanchol", "ballad"],
    "intense": ["metal", "punk", "hard rock", "hardcore", "death", "heavy",
                "industrial", "thrash", "grindcore", "screamo", "drill",
                "trap", "aggressive"],
}

# Track/artist name keywords as a last-resort fallback.
_NAME_MOOD_MAP = {
    "happy": ["happy", "joy", "sunshine", "fun", "party", "celebrate", "smile",
              "good time", "summer", "bright"],
    "calm": ["dream", "sleep", "peace", "quiet", "gentle", "soft", "breeze",
             "moonlight", "lullaby", "serenity", "ocean", "rain"],
    "sad": ["sad", "cry", "tears", "lonely", "alone", "heartbreak", "miss you",
            "gone", "broken", "pain", "sorrow", "goodbye"],
    "intense": ["rage", "fire", "war", "fight", "scream", "destroy", "burn",
                "blood", "death", "savage", "fury", "hate"],
}


def _classify_audio(avg_valence, avg_energy):
    """Map valence/energy averages to a mood key."""
    if avg_valence >= 0.6 and avg_energy >= 0.6:
        return "happy"
    if avg_valence >= 0.6 and avg_energy < 0.6:
        return "calm"
    if avg_valence < 0.4 and avg_energy >= 0.6:
        return "intense"
    if avg_valence < 0.4 and avg_energy < 0.6:
        return "sad"
    return "neutral"


def _classify_genres(genre_list):
    """Score genres against mood keywords and return the top mood."""
    scores = {mood: 0 for mood in GENRE_MOOD_MAP}
    for genre in genre_list:
        gl = genre.lower()
        for mood, keywords in GENRE_MOOD_MAP.items():
            for kw in keywords:
                if kw in gl:
                    scores[mood] += 1
                    break  # one match per genre per mood is enough
    best = max(scores, key=scores.get)
    if scores[best] == 0:
        return "neutral"
    return best


def _classify_names(track_names):
    """Last-resort: score track/artist name strings against mood keywords."""
    scores = {mood: 0 for mood in _NAME_MOOD_MAP}
    for name in track_names:
        nl = name.lower()
        for mood, keywords in _NAME_MOOD_MAP.items():
            for kw in keywords:
                if kw in nl:
                    scores[mood] += 1
                    break
    best = max(scores, key=scores.get)
    if scores[best] == 0:
        return "neutral"
    return best


def _collect_genres_for_tracks(tracks, artist_genres_by_id, artist_genres_by_name):
    """Gather genre lists for a day's tracks from whichever source is available."""
    genres = []
    for t in tracks:
        # Try by artist ID first (from batch endpoint)
        for aid in t.get("artist_ids", []):
            genres.extend(artist_genres_by_id.get(aid, []))
        # Try by artist name (from search fallback)
        if not genres and artist_genres_by_name:
            for artist_name in t.get("artists", "").split(", "):
                genres.extend(artist_genres_by_name.get(artist_name.lower(), []))
    return genres


def classify_week(days_map, audio_features, artist_genres_by_id=None,
                  artist_genres_by_name=None):
    """Classify mood for each day of the week.

    Tries three strategies in order:
      1. Audio features (valence/energy) — if endpoint not restricted
      2. Genre-based classification — via batch artists or search fallback
      3. Track-name keyword matching — last resort

    Args:
        days_map: {date_str: [track_info, ...]} from spotify_client
        audio_features: {track_id: {valence, energy, ...}} — may be empty
        artist_genres_by_id: {artist_id: [genre, ...]} — from batch endpoint
        artist_genres_by_name: {artist_name_lower: [genre, ...]} — from search

    Returns:
        List of dicts sorted by date (most recent first).
    """
    if artist_genres_by_id is None:
        artist_genres_by_id = {}
    if artist_genres_by_name is None:
        artist_genres_by_name = {}

    use_audio = bool(audio_features)
    has_genres = bool(artist_genres_by_id) or bool(artist_genres_by_name)
    result = []

    for date_str in sorted(days_map.keys(), reverse=True):
        tracks = days_map[date_str]
        dt = datetime.strptime(date_str, "%Y-%m-%d")
        day_name = dt.strftime("%A")

        if not tracks:
            result.append({
                "date": date_str,
                "day_name": day_name,
                "mood_key": None,
                "mood_label": "No data",
                "emoji": "🔇",
                "color": "#E8E8E8",
                "avg_valence": None,
                "avg_energy": None,
                "track_count": 0,
                "tracks": [],
                "method": None,
            })
            continue

        mood_key = None
        avg_v = None
        avg_e = None
        method = "name"

        # --- Strategy 1: Audio features ---
        if use_audio:
            valences = []
            energies = []
            for t in tracks:
                feat = audio_features.get(t["id"])
                if feat:
                    valences.append(feat["valence"])
                    energies.append(feat["energy"])
            if valences:
                avg_v = sum(valences) / len(valences)
                avg_e = sum(energies) / len(energies)
                mood_key = _classify_audio(avg_v, avg_e)
                method = "audio"

        # --- Strategy 2: Genre-based ---
        if mood_key is None and has_genres:
            day_genres = _collect_genres_for_tracks(
                tracks, artist_genres_by_id, artist_genres_by_name)
            if day_genres:
                mood_key = _classify_genres(day_genres)
                method = "genre"

        # --- Strategy 3: Track-name keywords ---
        if mood_key is None:
            names = []
            for t in tracks:
                names.append(t["name"])
                names.append(t.get("artists", ""))
            mood_key = _classify_names(names)
            method = "name"

        mood = MOODS[mood_key]

        result.append({
            "date": date_str,
            "day_name": day_name,
            "mood_key": mood_key,
            "mood_label": mood["label"],
            "emoji": mood["emoji"],
            "color": mood["color"],
            "avg_valence": round(avg_v, 2) if avg_v is not None else None,
            "avg_energy": round(avg_e, 2) if avg_e is not None else None,
            "track_count": len(tracks),
            "tracks": tracks[:5],
            "method": method,
        })

    return result
