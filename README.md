# Spotify Weekly Mood Dashboard

A Flask web app that analyzes your Spotify listening history from the past week and assigns each day a mood based on the audio features (valence & energy) of the tracks you played.

## Moods

| Mood     | Emoji | Criteria                                |
|----------|-------|-----------------------------------------|
| Happy    | 😊    | High valence (≥0.6) + High energy (≥0.6)|
| Calm     | 😌    | High valence (≥0.6) + Low energy (<0.6) |
| Sad      | 😢    | Low valence (<0.4) + Low energy (<0.6)  |
| Intense  | 🔥    | Low valence (<0.4) + High energy (≥0.6) |
| Neutral  | 😐    | Mid valence (0.4–0.6)                   |

## Setup

### 1. Create a Spotify Developer App

1. Go to [Spotify Developer Dashboard](https://developer.spotify.com/dashboard)
2. Click **Create App**
3. Set the **Redirect URI** to `http://127.0.0.1:5000/callback`
4. Note your **Client ID** and **Client Secret**

### 2. Configure Environment Variables

Copy the `.env` file and fill in your credentials:

```
SPOTIPY_CLIENT_ID=your_client_id
SPOTIPY_CLIENT_SECRET=your_client_secret
SPOTIPY_REDIRECT_URI=http://127.0.0.1:5000/callback
FLASK_SECRET_KEY=any-random-string-here
```

### 3. Install Dependencies

```bash
pip install -r requirements.txt
```

### 4. Run the App

```bash
python app.py
```

Open [http://127.0.0.1:5000](http://127.0.0.1:5000) in your browser, click **Login with Spotify**, and authorize the app.

## Project Structure

```
MySpotify/
├── app.py               # Flask routes & OAuth flow
├── spotify_client.py     # Spotify API calls (recently played + audio features)
├── mood_engine.py        # Mood classification (valence/energy quadrant)
├── templates/
│   ├── base.html         # Shared layout
│   ├── index.html        # Landing page
│   └── dashboard.html    # Weekly mood cards
├── static/
│   └── style.css         # Dark theme, mood-colored cards
├── .env                  # Spotify credentials (not committed)
├── .gitignore
├── requirements.txt
└── README.md
```

## Limitations

- Spotify's recently played API returns a maximum of **50 tracks**, so heavy listeners may not see data for all 7 days.
- New Spotify Developer apps are in **Development Mode** (max 25 users). You can request Extended Quota through the Spotify Dashboard for wider use.
