#!/usr/bin/env python3
"""
Spotify MCP Server

A Model Context Protocol server for Spotify library analysis
and playlist management.

Run with: spotify-bulk-actions-mcp
"""

import os
import sys
from pathlib import Path

from dotenv import load_dotenv

# Load environment variables
load_dotenv()

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.dependencies import get_access_token
from fastmcp.server.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from spotify_bulk_actions_mcp.utils.auth import is_authenticated, get_spotify_client
from spotify_bulk_actions_mcp.tools import library, search, playlist


def _build_auth():
    """MCP-layer auth for hosted deployments: WorkOS AuthKit (OAuth 2.1 + DCR).

    Fail-closed: on Cloud Run (K_SERVICE is set by the platform) the server
    refuses to start without auth configured. Locally over stdio there is no
    auth — the process boundary is the auth.
    """
    authkit_domain = os.getenv("AUTHKIT_DOMAIN")
    if not authkit_domain:
        if os.getenv("K_SERVICE"):
            raise RuntimeError(
                "Refusing to start on Cloud Run without AUTHKIT_DOMAIN set — "
                "this server must never run remotely unauthenticated."
            )
        return None
    from fastmcp.server.auth.providers.workos import AuthKitProvider

    return AuthKitProvider(
        authkit_domain=authkit_domain,
        base_url=os.environ["MCP_BASE_URL"],
    )


class AllowlistMiddleware(Middleware):
    """Only WorkOS user IDs in ALLOWED_WORKOS_USER_IDS may use the server.

    An empty or unset allowlist rejects everyone (fail closed) and logs the
    attempted subject, so the first legitimate user can be captured from logs
    and allowlisted without ever running open.
    """

    async def on_request(self, context, call_next):
        allowed = {
            s.strip()
            for s in os.getenv("ALLOWED_WORKOS_USER_IDS", "").split(",")
            if s.strip()
        }
        token = get_access_token()
        sub = token.claims.get("sub") if token else None
        if sub not in allowed:
            print(f"allowlist: rejected sub={sub!r}", file=sys.stderr)
            raise ToolError("This server is private; your user is not allowlisted.")
        return await call_next(context)


_auth = _build_auth()


def _load_icon():
    """Declare the server icon (MCP `icons` field, spec 2025-11+).

    claude.ai does not render custom-connector icons as of 2026-08 (see
    self-hosted-mcps LESSONS.md) — declared anyway so it works the day
    clients honor it. Embedded as a data URI: same-origin/data is what the
    spec allows, and it survives URL changes.
    """
    import base64

    from mcp.types import Icon

    icon_path = Path(__file__).parent / "icon.png"
    if not icon_path.exists():
        return None
    b64 = base64.b64encode(icon_path.read_bytes()).decode()
    return [Icon(src=f"data:image/png;base64,{b64}", mimeType="image/png", sizes=["128x128"])]


# Create the MCP server
mcp = FastMCP(
    "Spotify Library Manager",
    instructions="Analyze your Spotify library and create playlists from song lists",
    auth=_auth,
    icons=_load_icon(),
    website_url="https://github.com/khglynn/spotify-bulk-actions-mcp",
)

if _auth is not None:
    mcp.add_middleware(AllowlistMiddleware())


@mcp.custom_route("/health", methods=["GET"])
async def health(request: Request) -> JSONResponse:
    """Unauthenticated liveness probe for Cloud Run and the fleet watchdog."""
    return JSONResponse({"status": "ok", "server": "spotify-bulk-actions-mcp"})


# Favicon experiment (2026-08-10): claude.ai resolves custom-connector icons by
# host, falling back to the parent domain's icon when the host serves none.
# Serving one here tests whether the exact host wins over the parent fallback —
# if yes, every MCP on a custom subdomain can carry its own icon.
_ICON_PATH = Path(__file__).parent / "icon.png"


@mcp.custom_route("/favicon.ico", methods=["GET"])
async def favicon_ico(request: Request):
    from starlette.responses import Response

    return Response(_ICON_PATH.read_bytes(), media_type="image/png",
                    headers={"Cache-Control": "public, max-age=3600"})


@mcp.custom_route("/favicon.png", methods=["GET"])
async def favicon_png(request: Request):
    from starlette.responses import Response

    return Response(_ICON_PATH.read_bytes(), media_type="image/png",
                    headers={"Cache-Control": "public, max-age=3600"})


#: The phone home-screen icon (solid to its edges: iOS fills see-through
#: corners with black) and the link-preview card. og.jpg is drawn from
#: assets/og.html (the logo on navy, 1200x630).
_STATIC = Path(__file__).parent
_PICTURES = {
    "/apple-touch-icon.png": ("apple-touch-icon.png", "image/png"),
    "/apple-touch-icon-precomposed.png": ("apple-touch-icon.png", "image/png"),
    "/og.jpg": ("og.jpg", "image/jpeg"),
}


async def _picture(request: Request):
    from starlette.responses import Response

    name, media_type = _PICTURES[request.url.path]
    return Response((_STATIC / name).read_bytes(), media_type=media_type,
                    headers={"Cache-Control": "public, max-age=86400"})


for _path in _PICTURES:
    mcp.custom_route(_path, methods=["GET"])(_picture)

_TITLE = "Spotify Bulk Actions MCP"
_DESCRIPTION = "Big playlist and library changes, from Claude."


@mcp.custom_route("/", methods=["GET"])
async def root(request: Request):
    from starlette.responses import HTMLResponse

    # A link card names its picture in full: the hosted address (MCP_BASE_URL, set where it runs behind OAuth),
    # else the address this request came in on, so a copy someone else runs names its own.
    origin = (os.environ.get("MCP_BASE_URL") or str(request.base_url)).rstrip("/")
    return HTMLResponse(
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<title>{_TITLE}</title>'
        f'<meta name="description" content="{_DESCRIPTION}">'
        '<meta name="robots" content="noindex, nofollow">'
        '<link rel="icon" type="image/png" href="/favicon.png">'
        '<link rel="apple-touch-icon" href="/apple-touch-icon.png">'
        '<meta property="og:type" content="website">'
        f'<meta property="og:title" content="{_TITLE}">'
        f'<meta property="og:description" content="{_DESCRIPTION}">'
        f'<meta property="og:url" content="{origin}/">'
        f'<meta property="og:image" content="{origin}/og.jpg">'
        '<meta property="og:image:width" content="1200">'
        '<meta property="og:image:height" content="630">'
        '<meta name="twitter:card" content="summary_large_image">'
        f'</head><body><p>{_TITLE}: connect via your MCP client at /mcp.</p></body></html>',
        headers={"X-Robots-Tag": "noindex, nofollow"},
    )


# =============================================================================
# Authentication & User Info
# =============================================================================


@mcp.tool(annotations={"readOnlyHint": True})
def check_auth_status() -> dict:
    """
    Check if Spotify authentication is set up and working.

    Returns current user info if authenticated.
    """
    if not is_authenticated():
        return {
            "authenticated": False,
            "message": "Not authenticated. Run 'python setup_auth.py' to authenticate.",
        }

    try:
        client = get_spotify_client()
        if client is None:
            return {
                "authenticated": False,
                "message": "Failed to get Spotify client. Check credentials.",
            }

        user = client.current_user()
        return {
            "authenticated": True,
            "user": {
                "id": user["id"],
                "display_name": user.get("display_name"),
                "email": user.get("email"),
                "country": user.get("country"),
                "product": user.get("product"),  # premium, free, etc.
            },
        }
    except Exception as e:
        return {
            "authenticated": False,
            "error": str(e),
        }


# =============================================================================
# Library Analysis Tools
# =============================================================================


@mcp.tool(annotations={"readOnlyHint": True})
def get_top_artists(
    time_range: str = "medium_term",
    limit: int = 50,
) -> dict:
    """
    Get your top artists based on listening history.

    Great for understanding your music taste and finding festival lineups.

    Args:
        time_range: Time period:
            - "short_term": Last 4 weeks
            - "medium_term": Last 6 months (default)
            - "long_term": All time
        limit: Number of results (max 50)

    Returns:
        Ranked list of your top artists with genres and popularity.
    """
    return library.get_top_artists(time_range=time_range, limit=limit)


@mcp.tool(annotations={"readOnlyHint": True})
def get_top_tracks(
    time_range: str = "medium_term",
    limit: int = 50,
) -> dict:
    """
    Get your top tracks based on listening history.

    Args:
        time_range: Time period:
            - "short_term": Last 4 weeks
            - "medium_term": Last 6 months (default)
            - "long_term": All time
        limit: Number of results (max 50)

    Returns:
        Ranked list of your top tracks with artist and album info.
    """
    return library.get_top_tracks(time_range=time_range, limit=limit)


@mcp.tool(annotations={"readOnlyHint": True})
def get_recently_played(limit: int = 50) -> dict:
    """
    Get your recently played tracks.

    Args:
        limit: Number of results (max 50)

    Returns:
        List of recently played tracks with timestamps.
    """
    return library.get_recently_played(limit=limit)


@mcp.tool(annotations={"readOnlyHint": True})
def get_followed_artists(use_cache: bool = True) -> dict:
    """
    Get all artists you follow on Spotify.

    Args:
        use_cache: Use cached data if available (faster, default True)

    Returns:
        List of followed artists with names, genres, popularity, and images.
    """
    return library.get_followed_artists(use_cache=use_cache)


@mcp.tool(annotations={"readOnlyHint": True})
def get_saved_tracks(use_cache: bool = True) -> dict:
    """
    Get all your liked/saved songs on Spotify.

    Note: This may take 1-2 minutes for large libraries (10k songs).

    Args:
        use_cache: Use cached data if available (faster, default True)

    Returns:
        List of saved tracks with title, artist, album, and metadata.
    """
    return library.get_saved_tracks(use_cache=use_cache)


@mcp.tool(annotations={"readOnlyHint": True})
def get_library_artists(use_cache: bool = True) -> dict:
    """
    Get unique artists from your saved songs, sorted by song count.

    This shows artists you have saved songs from (even if not followed),
    ranked by how many songs you've saved.

    Args:
        use_cache: Use cached data if available

    Returns:
        Artists with their saved song counts, sorted most-to-least.
    """
    return library.get_library_artists(use_cache=use_cache)


@mcp.tool(annotations={"readOnlyHint": True})
def get_albums_by_song_count(min_songs: int = 6, use_cache: bool = True) -> dict:
    """
    Find albums where you have N or more saved songs.

    Great for finding albums worth buying on vinyl!

    Args:
        min_songs: Minimum saved songs to include album (default 6)
        use_cache: Use cached data if available

    Returns:
        Albums meeting the threshold, with artwork URLs and song lists.
    """
    return library.get_albums_by_song_count(min_songs=min_songs, use_cache=use_cache)


@mcp.tool(annotations={"readOnlyHint": True})
def export_library_summary(use_cache: bool = True) -> dict:
    """
    Export a complete summary of your Spotify library.

    Includes:
    - Followed artists
    - Top artists by saved song count
    - Albums with most saved songs

    Args:
        use_cache: Use cached data if available

    Returns:
        Complete library summary with statistics.
    """
    return library.export_library_summary(use_cache=use_cache)


# =============================================================================
# Library Modification Tools
# =============================================================================


@mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False})
def follow_artists(artist_ids: list) -> dict:
    """
    Follow artists on Spotify.

    Args:
        artist_ids: List of Spotify artist IDs to follow

    Returns:
        Result with count of artists followed.

    Example:
        follow_artists(["0OdUWJ0sBjDrqHygGUXeCF"])  # Follow Band of Horses
    """
    return library.follow_artists(artist_ids=artist_ids)


@mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": True})
def unfollow_artists(artist_ids: list, confirm: bool = False) -> dict:
    """
    Unfollow artists on Spotify.

    For safety, returns a preview unless confirm=True.

    Args:
        artist_ids: List of Spotify artist IDs to unfollow
        confirm: Set to True to actually unfollow (default False for preview)

    Returns:
        Preview of what will be unfollowed, or result if confirmed.
    """
    return library.unfollow_artists(artist_ids=artist_ids, confirm=confirm)


@mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False})
def save_tracks(track_ids: list) -> dict:
    """
    Save tracks to your Spotify library (like/heart them).

    Args:
        track_ids: List of Spotify track IDs to save

    Returns:
        Result with count of tracks saved.

    Example:
        save_tracks(["3n3Ppam7vgaVa1iaRUc9Lp"])  # Save "Mr. Brightside"
    """
    return library.save_tracks(track_ids=track_ids)


@mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": True})
def unsave_tracks(track_ids: list, confirm: bool = False) -> dict:
    """
    Remove tracks from your Spotify library.

    For safety, returns a preview unless confirm=True.

    Args:
        track_ids: List of Spotify track IDs to remove
        confirm: Set to True to actually remove (default False for preview)

    Returns:
        Preview of what will be removed, or result if confirmed.
    """
    return library.unsave_tracks(track_ids=track_ids, confirm=confirm)


# =============================================================================
# Search Tools
# =============================================================================


@mcp.tool(annotations={"readOnlyHint": True})
def search_track(title: str, artist: str, limit: int = 5) -> dict:
    """
    Search for a single track and get matches with confidence scores.

    Args:
        title: Track title
        artist: Artist name
        limit: Max results to return (default 5)

    Returns:
        Search results ranked by confidence, with preview URLs.
    """
    return search.search_track(title=title, artist=artist, limit=limit)


@mcp.tool(annotations={"readOnlyHint": True})
def search_albums(album: str, artist: str = "", limit: int = 5) -> dict:
    """
    Find an album by its name, and its artist when known.

    Args:
        album: Album name
        artist: Artist name (optional, narrows the search)
        limit: Max results (default 5, at most 10, Spotify's search cap)

    Returns:
        Matches ranked by confidence, each with its id, URI, release date and track count.
        Pass the id to get_album_tracks to list its songs.
    """
    return search.search_albums(album=album, artist=artist, limit=limit)


@mcp.tool(annotations={"readOnlyHint": True})
def get_album_tracks(album_id: str) -> dict:
    """
    List every track on an album, in album order.

    Args:
        album_id: Album ID (from search_albums)

    Returns:
        The tracks with their URIs, and track_uris ready for add_tracks_to_playlist.
    """
    return search.get_album_tracks(album_id=album_id)


@mcp.tool(annotations={"readOnlyHint": True})
def find_playlists(name: str, limit: int = 5) -> dict:
    """
    Find a playlist by its name: your own and followed playlists first, then Spotify's search.

    Args:
        name: Playlist name, or words from it
        limit: Max results from each place (default 5; at most 20 of your own, 10 from search)

    Returns:
        Matches with id, owner, track count and whether it's yours (you own it) or only in your library. Pass the id to get_playlist_tracks.
    """
    return search.find_playlists(name=name, limit=limit)


@mcp.tool(annotations={"readOnlyHint": True})
def search_track_fuzzy(title: str, artist: str, limit: int = 10) -> dict:
    """
    Broader fuzzy search when exact match fails.

    Tries multiple strategies:
    1. Exact title + artist
    2. Title only
    3. Simplified title (removing parentheses, etc.)

    Args:
        title: Track title
        artist: Artist name
        limit: Max results per strategy

    Returns:
        Combined results from all search strategies.
    """
    return search.search_track_fuzzy(title=title, artist=artist, limit=limit)


@mcp.tool(annotations={"readOnlyHint": True})
def batch_search_tracks(songs: list, delay_seconds: float = 0.2) -> dict:
    """
    Search for multiple tracks with confidence scoring.

    Categorizes results:
    - HIGH (>= 90%): Safe to auto-add
    - MEDIUM (70-89%): Should review
    - LOW (< 70%): Needs attention
    - NOT FOUND: No results

    Args:
        songs: List of {"title": "...", "artist": "..."} dicts
        delay_seconds: Delay between API calls (default 0.2s for rate limiting)

    Returns:
        Categorized results with statistics.

    Example input:
        [
            {"title": "Bohemian Rhapsody", "artist": "Queen"},
            {"title": "Hotel California", "artist": "Eagles"}
        ]
    """
    return search.batch_search_tracks(songs=songs, delay_seconds=delay_seconds)


@mcp.tool(annotations={"readOnlyHint": True})
def get_track_preview_url(track_uri: str) -> dict:
    """
    Get the 30-second preview URL for a track.

    Args:
        track_uri: Spotify track URI (e.g., "spotify:track:xxx")

    Returns:
        Track info with preview URL (if available).
    """
    return search.get_track_preview_url(track_uri=track_uri)


# =============================================================================
# Playlist Tools
# =============================================================================


@mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False})
def create_playlist(name: str, description: str = "", public: bool = False) -> dict:
    """
    Create a new Spotify playlist.

    Args:
        name: Playlist name
        description: Playlist description
        public: Whether playlist is public (default False)

    Returns:
        Created playlist info with URL.
    """
    return playlist.create_playlist(name=name, description=description, public=public)


@mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False})
def add_tracks_to_playlist(playlist_id: str, track_uris: list) -> dict:
    """
    Add tracks to an existing playlist.

    Handles batching automatically (Spotify max 100 per request).

    Args:
        playlist_id: Playlist ID (not URI)
        track_uris: List of Spotify track URIs

    Returns:
        Result with count of tracks added.
    """
    return playlist.add_tracks_to_playlist(playlist_id=playlist_id, track_uris=track_uris)


@mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False})
def create_playlist_from_search_results(
    name: str,
    batch_results: dict,
    include_confidence: str = "high",
    description: str = "",
    public: bool = False,
) -> dict:
    """
    Create a playlist from batch search results.

    Args:
        name: Playlist name
        batch_results: Results from batch_search_tracks
        include_confidence: Which confidence levels to include:
            - "high": Only >= 90% matches (safest)
            - "high_medium": >= 70% matches
            - "all": All matches (use with caution)
        description: Playlist description
        public: Whether playlist is public

    Returns:
        Created playlist info with statistics.
    """
    return playlist.create_playlist_from_search_results(
        name=name,
        batch_results=batch_results,
        include_confidence=include_confidence,
        description=description,
        public=public,
    )


@mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False})
def import_and_create_playlist(
    name: str,
    csv_content: str,
    include_confidence: str = "high",
    description: str = "",
    public: bool = False,
) -> dict:
    """
    Full workflow: Parse song list CSV, search all tracks, create playlist.

    This is the main tool for bulk playlist creation from a list of songs.

    CSV format:
        title,artist
        Bohemian Rhapsody,Queen
        Hotel California,Eagles

    Args:
        name: Playlist name
        csv_content: CSV content with columns: title, artist
        include_confidence: "high", "high_medium", or "all"
        description: Playlist description
        public: Whether playlist is public

    Returns:
        Complete results including search stats, created playlist, and songs needing review.
    """
    return playlist.import_and_create_playlist(
        name=name,
        csv_content=csv_content,
        include_confidence=include_confidence,
        description=description,
        public=public,
    )


@mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False})
def add_reviewed_tracks(playlist_id: str, reviewed_csv: str) -> dict:
    """
    Add tracks from a reviewed CSV to an existing playlist.

    Use this after reviewing uncertain matches from a batch search.

    The CSV should have an 'action' column:
    - 'approve': Add the matched track
    - 'reject': Skip this track
    - spotify:track:xxx: Use this specific URI instead

    Args:
        playlist_id: Existing playlist ID
        reviewed_csv: Reviewed CSV content with 'action' column

    Returns:
        Result with counts of added/rejected tracks.
    """
    return playlist.add_reviewed_tracks(playlist_id=playlist_id, reviewed_csv=reviewed_csv)


@mcp.tool(annotations={"readOnlyHint": True})
def get_playlist_info(playlist_id: str) -> dict:
    """
    Get information about a playlist.

    Args:
        playlist_id: Playlist ID

    Returns:
        Playlist details including name, track count, and URL.
    """
    return playlist.get_playlist_info(playlist_id=playlist_id)


@mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False})
def update_playlist(
    playlist_id: str,
    name: str = None,
    description: str = None,
    public: bool = None,
) -> dict:
    """
    Update playlist details (name, description, public status).

    Only provide the fields you want to change.

    Args:
        playlist_id: Playlist ID
        name: New playlist name (optional)
        description: New playlist description (optional)
        public: New public status (optional)

    Returns:
        Updated playlist info.
    """
    return playlist.update_playlist(
        playlist_id=playlist_id,
        name=name,
        description=description,
        public=public,
    )


@mcp.tool(annotations={"readOnlyHint": True})
def get_playlist_tracks(playlist_id: str) -> dict:
    """
    Get all tracks from a playlist.

    Args:
        playlist_id: Playlist ID

    Returns:
        List of all tracks with artist, album, and position info.
    """
    return playlist.get_playlist_tracks(playlist_id=playlist_id)


@mcp.tool(annotations={"readOnlyHint": True})
def export_playlist_to_csv(playlist_id: str) -> dict:
    """
    Export a playlist to CSV format.

    Great for backing up playlists or sharing song lists.

    Args:
        playlist_id: Playlist ID

    Returns:
        CSV content with title, artist, album, and Spotify URI.
    """
    return playlist.export_playlist_to_csv(playlist_id=playlist_id)


@mcp.tool(annotations={"readOnlyHint": True})
def compare_playlists(playlist_id_1: str, playlist_id_2: str) -> dict:
    """
    Compare two playlists to find shared and unique tracks.

    Args:
        playlist_id_1: First playlist ID
        playlist_id_2: Second playlist ID

    Returns:
        Comparison showing shared tracks and tracks unique to each playlist.
    """
    return playlist.compare_playlists(
        playlist_id_1=playlist_id_1,
        playlist_id_2=playlist_id_2,
    )


@mcp.tool(annotations={"readOnlyHint": True})
def find_duplicate_tracks(playlist_id: str) -> dict:
    """
    Find duplicate tracks in a playlist.

    Args:
        playlist_id: Playlist ID

    Returns:
        List of duplicate tracks with their positions.
    """
    return playlist.find_duplicate_tracks(playlist_id=playlist_id)


@mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": True})
def remove_duplicate_tracks(playlist_id: str, confirm: bool = False) -> dict:
    """
    Remove duplicate tracks from a playlist, keeping the first occurrence.

    For safety, returns a preview unless confirm=True.

    Args:
        playlist_id: Playlist ID
        confirm: Set to True to actually remove duplicates

    Returns:
        Preview of duplicates to remove, or result if confirmed.
    """
    return playlist.remove_duplicate_tracks(playlist_id=playlist_id, confirm=confirm)


@mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": True})
def remove_tracks_from_playlist(
    playlist_id: str,
    track_uris: list,
    confirm: bool = False,
) -> dict:
    """
    Remove specific tracks from a playlist.

    For safety, returns a preview unless confirm=True.

    Args:
        playlist_id: Playlist ID
        track_uris: List of Spotify track URIs to remove
        confirm: Set to True to actually remove

    Returns:
        Preview of what will be removed, or result if confirmed.
    """
    return playlist.remove_tracks_from_playlist(
        playlist_id=playlist_id,
        track_uris=track_uris,
        confirm=confirm,
    )


@mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False})
def reorder_playlist_tracks(
    playlist_id: str,
    range_start: int,
    insert_before: int,
    range_length: int = 1,
) -> dict:
    """
    Move tracks within a playlist.

    Args:
        playlist_id: Playlist ID
        range_start: Position of first track to move (0-indexed)
        insert_before: Position to insert before (0-indexed)
        range_length: Number of tracks to move (default 1)

    Returns:
        Result of the reorder operation.
    """
    return playlist.reorder_playlist_tracks(
        playlist_id=playlist_id,
        range_start=range_start,
        insert_before=insert_before,
        range_length=range_length,
    )


# =============================================================================
# Utility Tools
# =============================================================================


@mcp.tool(annotations={"readOnlyHint": True})
def parse_song_list_csv(csv_content: str) -> dict:
    """
    Parse a CSV of songs into a structured list.

    Use this to validate your CSV before batch searching.

    Expected CSV format:
        title,artist
        Song Name,Artist Name

    Args:
        csv_content: CSV content as string

    Returns:
        Parsed list of songs ready for batch_search_tracks.
    """
    songs = search.parse_song_list_csv(csv_content)
    return {
        "count": len(songs),
        "songs": songs,
        "ready_for_search": len(songs) > 0,
    }


@mcp.tool(annotations={"readOnlyHint": True})
def export_review_csv(batch_results: dict) -> dict:
    """
    Export medium/low confidence matches to a CSV for human review.

    Args:
        batch_results: Results from batch_search_tracks

    Returns:
        CSV content to review and edit.
    """
    csv_content = search.export_review_csv(batch_results)
    return {
        "csv_content": csv_content,
        "instructions": (
            "Edit the 'action' column:\n"
            "- 'approve': Add the matched track\n"
            "- 'reject': Skip this track\n"
            "- spotify:track:xxx: Use a different track URI\n"
            "Then use add_reviewed_tracks() to add to playlist."
        ),
    }


# =============================================================================
# Main Entry Point
# =============================================================================


def main():
    """Entry point for the MCP server.

    MCP_TRANSPORT=stdio (default) keeps the local Claude Code registration
    working unchanged; MCP_TRANSPORT=http serves streamable HTTP for hosted
    deployments, binding 0.0.0.0 on $PORT (Cloud Run injects PORT).
    """
    transport = os.getenv("MCP_TRANSPORT", "stdio")
    if transport == "stdio":
        print("Starting Spotify MCP Server (stdio)...", file=sys.stderr)
        mcp.run()
    else:
        port = int(os.getenv("PORT", "8080"))
        print(f"Starting Spotify MCP Server ({transport} on 0.0.0.0:{port})...", file=sys.stderr)
        mcp.run(transport=transport, host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()
