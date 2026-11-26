"""Ingest Cricsheet ball-by-ball JSON files and refresh the analytics materialized views.

    python manage.py ingest_cricsheet jsons/ipl_json
    python manage.py ingest_cricsheet jsons/ipl_json/1082592.json --skip-refresh

Exit status is non-zero if any file failed, so CI/cron/deploy hooks notice problems.
"""
import json
import os
from datetime import datetime

from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, connection, transaction

from cricket.cache_utils import bump_data_version
from cricket.models import Delivery, InningMetadata, Match, Player, Powerplay

# Refresh order matters: later views read from earlier ones.
MATERIALIZED_VIEWS = [
    "vw_match_summary",
    "vw_delivery_analytics",
    "vw_batter_stats",
    "vw_bowler_stats",
    "vw_player_master",
    "vw_team_stats",
]


def refresh_all_materialized_views(concurrently: bool = True, log=None) -> None:
    """Refresh every view. CONCURRENTLY keeps the API readable during the refresh; it needs a
    unique index and an already-populated view, so we fall back to a normal refresh if it fails."""
    log = log or (lambda msg: None)
    # CONCURRENTLY cannot run inside a transaction block.
    use_concurrent = concurrently and not connection.in_atomic_block
    for view in MATERIALIZED_VIEWS:
        with connection.cursor() as cursor:
            if use_concurrent:
                try:
                    cursor.execute(f"REFRESH MATERIALIZED VIEW CONCURRENTLY {view};")
                    continue
                except DatabaseError as exc:
                    log(f"{view}: concurrent refresh unavailable ({exc.__class__.__name__}); doing a blocking refresh.")
            cursor.execute(f"REFRESH MATERIALIZED VIEW {view};")


class Command(BaseCommand):
    help = "Ingests Cricsheet JSON files into the database and refreshes the materialized views."

    def add_arguments(self, parser):
        parser.add_argument("path", type=str, help="Path to a Cricsheet JSON file or a directory of them")
        parser.add_argument("--skip-refresh", action="store_true", help="Do not refresh the materialized views")
        parser.add_argument("--force-refresh", action="store_true", help="Refresh views even if nothing new was ingested")
        parser.add_argument("--blocking-refresh", action="store_true", help="Use a blocking REFRESH instead of CONCURRENTLY")
        parser.add_argument("--fail-fast", action="store_true", help="Stop at the first file that fails")

    def handle(self, *args, **options):
        path = options["path"]
        if os.path.isfile(path):
            files = [path]
        elif os.path.isdir(path):
            files = sorted(
                os.path.join(path, name) for name in os.listdir(path) if name.endswith(".json")
            )
        else:
            raise CommandError(f"Path does not exist: {path}")

        existing = set(Match.objects.values_list("match_id", flat=True))
        ingested = skipped = 0
        failures = []

        for filepath in files:
            match_id = os.path.splitext(os.path.basename(filepath))[0]
            if match_id in existing:
                skipped += 1
                continue
            try:
                balls = self.process_file(filepath, match_id)
                ingested += 1
                self.stdout.write(self.style.SUCCESS(f"Ingested {match_id} ({balls} balls)"))
            except Exception as exc:
                failures.append((match_id, f"{exc.__class__.__name__}: {exc}"))
                self.stderr.write(self.style.ERROR(f"Failed {match_id}: {exc}"))
                if options["fail_fast"]:
                    raise CommandError(f"Stopped at {match_id}: {exc}")

        self.stdout.write(f"Done: {ingested} ingested, {skipped} already present, {len(failures)} failed.")

        if not options["skip_refresh"] and (ingested or options["force_refresh"]):
            self.stdout.write(self.style.WARNING("Refreshing materialized views..."))
            refresh_all_materialized_views(
                concurrently=not options["blocking_refresh"],
                log=lambda msg: self.stdout.write(self.style.WARNING(msg)),
            )
            bump_data_version()  # invalidate cached player profiles / searches
            self.stdout.write(self.style.SUCCESS("Materialized views refreshed."))

        if failures:
            summary = "; ".join(f"{mid} ({err})" for mid, err in failures[:5])
            raise CommandError(f"{len(failures)} file(s) failed: {summary}")

    def process_file(self, filepath: str, match_id: str) -> int:
        with open(filepath, "r", encoding="utf-8") as handle:
            data = json.load(handle)

        info = data.get("info")
        if not isinstance(info, dict) or "innings" not in data:
            raise ValueError("not a Cricsheet match file (missing 'info' or 'innings')")

        people = info.get("registry", {}).get("people", {})  # {"V Kohli": "ba607b88", ...}

        def person_id(name, required=True):
            player_id = people.get(name)
            if player_id is None and required:
                raise ValueError(f"player '{name}' missing from the registry")
            return player_id

        outcome = info.get("outcome", {})
        by = outcome.get("by", {})
        teams = info.get("teams") or ["Unknown", "Unknown"]
        event = info.get("event", {})
        toss = info.get("toss", {})
        player_of_match = (info.get("player_of_match") or [None])[0]
        match_date = datetime.strptime((info.get("dates") or ["1970-01-01"])[0], "%Y-%m-%d").date()

        with transaction.atomic():
            Player.objects.bulk_create(
                [Player(player_id=pid, full_name=name) for name, pid in people.items()],
                ignore_conflicts=True,
            )

            # NOTE: Cricsheet files do not include team captains, so those columns stay NULL.
            match = Match.objects.create(
                match_id=match_id,
                team_a=teams[0],
                team_b=teams[1] if len(teams) > 1 else "Unknown",
                match_type=info.get("match_type", "Unknown"),
                match_date=match_date,
                venue=info.get("venue", "Unknown"),
                event_name=event.get("name"),
                event_stage=event.get("stage"),
                event_match_number=event.get("match_number"),
                toss_winner=toss.get("winner") or "",
                toss_decision=toss.get("decision") or "",
                match_winner=outcome.get("winner"),
                win_margin_runs=by.get("runs"),
                win_margin_wickets=by.get("wickets"),
                player_of_match=player_of_match,
            )

            innings_rows, powerplay_rows, deliveries = [], [], []

            for inning_idx, inning in enumerate(data["innings"], start=1):
                innings_rows.append(InningMetadata(
                    match=match,
                    inning_number=inning_idx,
                    batting_team=inning.get("team"),
                    target_runs=inning.get("target", {}).get("runs"),
                ))
                for pp in inning.get("powerplays", []):
                    powerplay_rows.append(Powerplay(
                        match=match,
                        inning_number=inning_idx,
                        powerplay_type=pp.get("type", "unknown"),
                        start_over=pp.get("from", 0.0),
                        end_over=pp.get("to", 0.0),
                    ))

                for over in inning.get("overs", []):
                    for ball_idx, ball in enumerate(over.get("deliveries", []), start=1):
                        runs = ball.get("runs", {})
                        extras = ball.get("extras", {})
                        wickets = ball.get("wickets", [])
                        first_wicket = wickets[0] if wickets else {}
                        fielders = first_wicket.get("fielders") or []

                        deliveries.append(Delivery(
                            match=match,
                            inning_number=inning_idx,
                            over_number=over.get("over"),
                            ball_number=ball_idx,
                            batter_id=person_id(ball.get("batter")),
                            bowler_id=person_id(ball.get("bowler")),
                            non_striker_id=person_id(ball.get("non_striker")),
                            batter_runs=runs.get("batter", 0),
                            extra_runs=runs.get("extras", 0),
                            total_runs=runs.get("total", 0),
                            is_wide="wides" in extras,
                            is_noball="noballs" in extras,
                            is_wicket=bool(wickets),
                            dismissal_kind=first_wicket.get("kind"),
                            player_out_id=person_id(first_wicket.get("player_out"), required=False),
                            fielder_id=person_id(fielders[0].get("name"), required=False) if fielders else None,
                        ))

            InningMetadata.objects.bulk_create(innings_rows)
            Powerplay.objects.bulk_create(powerplay_rows)
            Delivery.objects.bulk_create(deliveries, batch_size=5000)

        return len(deliveries)

'''
    docker-compose exec web python manage.py flush -> to remove all the data from database
    docker-compose exec web python manage.py ingest_cricsheet jsons/ipl_json
'''