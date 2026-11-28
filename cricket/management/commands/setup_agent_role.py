"""Create/refresh the read-only Postgres role used by the AI agent.

    AGENT_DB_PASSWORD='a-long-random-secret' python manage.py setup_agent_role

Then set AGENT_DATABASE_URL to the same host/database with that role and password:
    postgresql://cricmind_agent:<password>@<host>:5432/<database>

Run it again after any migration that recreates the vw_* views (DROP ... CASCADE removes grants).
The Docker entrypoint does this automatically when AGENT_DB_PASSWORD is set.
Use --print-sql if your database user is not allowed to create roles.

Note: do not add NOSUPERUSER/NOCREATEDB/NOCREATEROLE to the ALTER ROLE statement. PostgreSQL rejects those
keywords from non-superusers even when they would change nothing (managed databases like Render).
"""
import os
import re

from django.core.management.base import BaseCommand, CommandError
from django.db import connection

VIEWS = [
    "vw_match_summary", "vw_delivery_analytics", "vw_batter_stats",
    "vw_bowler_stats", "vw_player_master", "vw_team_stats",
]
ROLE_RE = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


class Command(BaseCommand):
    help = "Create the read-only agent role and grant SELECT on the analytics views only."

    def add_arguments(self, parser):
        parser.add_argument("--role", default=os.environ.get("AGENT_DB_USER", "cricmind_agent"))
        parser.add_argument("--password", default=os.environ.get("AGENT_DB_PASSWORD"))
        parser.add_argument("--print-sql", action="store_true", help="Only print the SQL; do not execute it")

    def handle(self, *args, **options):
        role, password = options["role"], options["password"]
        if not ROLE_RE.match(role):
            raise CommandError("Role name must match [a-z_][a-z0-9_]* (max 63 chars).")
        if not password:
            raise CommandError("Provide --password or set AGENT_DB_PASSWORD.")
        if len(password) < 16:
            raise CommandError("Use a password of at least 16 characters.")

        db_name = connection.settings_dict["NAME"]
        quoted_db = connection.ops.quote_name(db_name)
        quoted_pw = "'" + password.replace("'", "''") + "'"

        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", [role])
            exists = cursor.fetchone() is not None
            statements = [
                f"ALTER ROLE {role} WITH LOGIN PASSWORD {quoted_pw} CONNECTION LIMIT 10"
                if exists else
                f"CREATE ROLE {role} WITH LOGIN PASSWORD {quoted_pw} CONNECTION LIMIT 10",
                f"ALTER ROLE {role} SET default_transaction_read_only = on",
                f"ALTER ROLE {role} SET statement_timeout = '15s'",
                f"GRANT CONNECT ON DATABASE {quoted_db} TO {role}",
                f"GRANT USAGE ON SCHEMA public TO {role}",
            ]
            for view in VIEWS:
                cursor.execute("SELECT to_regclass(%s)", [f"public.{view}"])
                if cursor.fetchone()[0] is not None:
                    statements.append(f"REVOKE ALL ON {view} FROM {role}")
                    statements.append(f"GRANT SELECT ON {view} TO {role}")
                else:
                    self.stdout.write(self.style.WARNING(f"{view} does not exist yet; skipped (run migrate first)."))

            if options["print_sql"]:
                for stmt in statements:
                    self.stdout.write(stmt.replace(quoted_pw, "'***'") + ";")
                return
            for stmt in statements:
                cursor.execute(stmt)

        self.stdout.write(self.style.SUCCESS(f"Role '{role}' is ready: SELECT on {len(VIEWS)} analytics views only."))
