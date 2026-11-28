"""Run every RAG SQL example against the real database (read-only) to catch broken examples
after a schema/view change.  Exit status is non-zero if any example errors.

    python manage.py validate_sql_examples
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, connection, transaction

from cricket.models import SmartSQLExample


class Command(BaseCommand):
    help = "Validate that every SmartSQLExample query executes successfully."

    def handle(self, *args, **options):
        failures, empty = [], []
        examples = list(SmartSQLExample.objects.all())
        if not examples:
            raise CommandError("No SmartSQLExample rows found. Run seed_sql_examples first.")

        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION READ ONLY")
                cursor.execute("SET LOCAL statement_timeout = '15000'")
            for example in examples:
                try:
                    with transaction.atomic():  # savepoint, so one failure doesn't poison the rest
                        with connection.cursor() as cursor:
                            cursor.execute(example.sql_query)
                            if not cursor.fetchmany(1):
                                empty.append(example.question)
                except DatabaseError as exc:
                    failures.append((example.question, str(exc).splitlines()[0]))

        for question in empty:
            self.stdout.write(self.style.WARNING(f"No rows: {question}"))
        for question, error in failures:
            self.stdout.write(self.style.ERROR(f"FAILED: {question}\n    {error}"))
        self.stdout.write(f"{len(examples)} examples checked, {len(failures)} failed, {len(empty)} returned no rows.")
        if failures:
            raise CommandError(f"{len(failures)} example(s) are broken.")
