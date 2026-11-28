import logging

from django.core.cache import cache
from django.db import connection

from .cache_utils import data_version, escape_like, short_hash

logger = logging.getLogger(__name__)

PROFILE_CACHE_SECONDS = 6 * 3600


def _name_patterns(player_name: str) -> list:
    """Patterns tried in order. DB names use initials ('V Kohli'), users type 'Virat Kohli'."""
    patterns = [f"%{escape_like(player_name)}%"]
    parts = player_name.split()
    if len(parts) >= 2:
        patterns.append(f"{escape_like(parts[0][0])}%{escape_like(parts[-1])}%")
    return patterns


def _resolve_player_name(cursor, player_name: str):
    """Pick ONE canonical player: exact match first, then the most experienced fuzzy match."""
    for pattern in _name_patterns(player_name):
        cursor.execute(
            """
            SELECT player_name FROM (
                SELECT player_name, innings_batted AS n FROM vw_batter_stats
                UNION ALL
                SELECT player_name, innings_bowled AS n FROM vw_bowler_stats
            ) t
            WHERE player_name ILIKE %s
            ORDER BY (lower(player_name) = lower(%s)) DESC, n DESC NULLS LAST, player_name
            LIMIT 1;
            """,
            [pattern, player_name],
        )
        row = cursor.fetchone()
        if row:
            return row[0]
    return None


def get_player_profile_data(player_name: str):
    """Builds a complete player profile from the materialized views, or None if unknown.

    Results are cached until the next ingest (see cache_utils.data_version).
    """
    cache_key = f"player_profile:{data_version()}:{short_hash(player_name.lower())}"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached or None  # {} marks a cached "not found"

    profile = _build_profile(player_name)
    cache.set(cache_key, profile or {}, PROFILE_CACHE_SECONDS if profile else 300)
    return profile


def _build_profile(player_name: str):
    profile_data = {
        "name": player_name.title(),
        "role": "Unknown",
        "batting": None,
        "bowling": None,
        "batting_splits": [],
        "bowling_splits": [],
    }

    with connection.cursor() as cursor:
        canonical = _resolve_player_name(cursor, player_name)
        if not canonical:
            logger.info("Player profile: no match found.")
            return None
        profile_data["name"] = canonical

        cursor.execute(
            """
            SELECT innings_batted, total_runs, fours, sixes, highest_score, fifties,
                   centuries, batting_average, strike_rate
            FROM vw_batter_stats WHERE player_name = %s;
            """,
            [canonical],
        )
        bat = cursor.fetchone()
        if bat:
            profile_data["batting"] = {
                "innings": bat[0], "runs": bat[1], "fours": bat[2], "sixes": bat[3],
                "highest_score": bat[4], "fifties": bat[5], "hundreds": bat[6],
                "average": float(bat[7] or 0), "strike_rate": float(bat[8] or 0),
            }

        cursor.execute(
            """
            SELECT innings_bowled, total_wickets, best_bowling_figures,
                   bowling_economy, bowling_average, bowling_strike_rate
            FROM vw_bowler_stats WHERE player_name = %s;
            """,
            [canonical],
        )
        bowl = cursor.fetchone()
        if bowl:
            profile_data["bowling"] = {
                "innings": bowl[0], "wickets": bowl[1], "best_figure": bowl[2],
                "economy": float(bowl[3] or 0), "average": float(bowl[4] or 0),
                "strike_rate": float(bowl[5] or 0),
            }

        if profile_data["batting"]:
            cursor.execute(
                """
                SELECT bowling_team, SUM(batter_runs) AS runs,
                       ROUND((SUM(batter_runs)::numeric / NULLIF(SUM(is_legal_ball), 0)) * 100, 2) AS sr
                FROM vw_delivery_analytics WHERE batter_name = %s
                GROUP BY bowling_team ORDER BY runs DESC LIMIT 5;
                """,
                [canonical],
            )
            profile_data["batting_splits"] = [
                {"team": r[0], "runs": r[1], "strike_rate": float(r[2] or 0)} for r in cursor.fetchall()
            ]

        if profile_data["bowling"]:
            cursor.execute(
                """
                SELECT batting_team, SUM(is_bowler_wicket) AS wickets
                FROM vw_delivery_analytics WHERE bowler_name = %s
                GROUP BY batting_team ORDER BY wickets DESC LIMIT 5;
                """,
                [canonical],
            )
            profile_data["bowling_splits"] = [{"team": r[0], "wickets": r[1]} for r in cursor.fetchall()]

    batting, bowling = profile_data["batting"], profile_data["bowling"]
    if batting and bowling:
        elite = (batting["runs"] or 0) > 1000 and (bowling["wickets"] or 0) > 50
        profile_data["role"] = "Elite All-Rounder" if elite else "All-Rounder"
    elif bowling:
        profile_data["role"] = "Bowler"
    elif batting:
        profile_data["role"] = "Batter"
    else:
        return None

    return profile_data
