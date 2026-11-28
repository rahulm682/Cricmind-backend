import logging
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from cricket.models import SemanticCache

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Deletes Semantic Cache records older than N days (default: SEMANTIC_CACHE_TTL_DAYS). Schedule it daily."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=settings.SEMANTIC_CACHE_TTL_DAYS)
        parser.add_argument("--include-upvoted", action="store_true", help="Also delete entries users upvoted")

    def handle(self, *args, **options):
        cutoff = timezone.now() - timedelta(days=options["days"])
        queryset = SemanticCache.objects.filter(created_at__lt=cutoff)
        if not options["include_upvoted"]:
            queryset = queryset.filter(upvotes=0)
        deleted, _ = queryset.delete()
        message = f"Deleted {deleted} semantic cache records older than {options['days']} days."
        self.stdout.write(self.style.SUCCESS(message))
        logger.info(message)
