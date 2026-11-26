"""Indexes for production traffic + semantic-cache quality fields."""
import pgvector.django
from django.contrib.postgres.indexes import GinIndex
from django.contrib.postgres.operations import TrigramExtension
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('cricket', '0016_auto_20260404_1659'),
    ]

    operations = [
        TrigramExtension(),
        migrations.AddField(
            model_name='semanticcache',
            name='hit_count',
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddField(
            model_name='semanticcache',
            name='upvotes',
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddField(
            model_name='semanticcache',
            name='downvotes',
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddField(
            model_name='semanticcache',
            name='is_blocked',
            field=models.BooleanField(default=False),
        ),
        migrations.AddIndex(
            model_name='semanticcache',
            index=pgvector.django.HnswIndex(
                name='semcache_embedding_hnsw_idx',
                fields=['question_embedding'],
                m=16,
                ef_construction=64,
                opclasses=['vector_cosine_ops'],
            ),
        ),
        migrations.AddIndex(
            model_name='semanticcache',
            index=models.Index(fields=['created_at'], name='semcache_created_idx'),
        ),
        migrations.AddIndex(
            model_name='player',
            index=GinIndex(name='player_full_name_trgm_idx', fields=['full_name'], opclasses=['gin_trgm_ops']),
        ),
        migrations.AddIndex(
            model_name='chatsession',
            index=models.Index(fields=['user', '-updated_at'], name='chat_user_updated_idx'),
        ),
    ]
