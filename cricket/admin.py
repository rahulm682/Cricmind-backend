from django.contrib import admin
from .models import Player, Match, InningMetadata, Delivery, Powerplay, SemanticCache, SmartSQLExample

@admin.register(Player)
class PlayerAdmin(admin.ModelAdmin):
    list_display = ('player_id', 'full_name')
    search_fields = ('player_id', 'full_name')


@admin.register(Match)
class MatchAdmin(admin.ModelAdmin):
    list_display = ('match_id', 'match_date', 'venue', 'match_type', 'match_winner')
    search_fields = ('match_id', 'venue', 'event_name')
    list_filter = ('match_type', 'match_date')

@admin.register(Delivery)
class DeliveryAdmin(admin.ModelAdmin):
    list_display = ('match', 'inning_number', 'over_number', 'ball_number', 'batter', 'bowler', 'total_runs')
    search_fields = ('match__match_id', 'batter__full_name', 'bowler__full_name')
    list_filter = ('inning_number', 'is_wicket', 'is_wide', 'is_noball')

@admin.register(InningMetadata)
class InningMetadataAdmin(admin.ModelAdmin):
    list_display = ('match', 'inning_number', 'batting_team', 'target_runs')
    ordering = ('match', 'inning_number')
    
    list_filter = ('inning_number', 'batting_team')
    search_fields = ('match__match_id', 'batting_team')

@admin.register(Powerplay)
class PowerplayAdmin(admin.ModelAdmin):
    list_display = ('match', 'inning_number', 'powerplay_type', 'start_over', 'end_over')
    ordering = ('match', 'inning_number', 'start_over')
    list_filter = ('powerplay_type', 'inning_number')    
    search_fields = ('match__match_id',)


@admin.register(SmartSQLExample)
class SmartSQLExampleAdmin(admin.ModelAdmin):
    list_display = ('question', 'short_sql', 'created_at')
    search_fields = ('question', 'sql_query')
    exclude = ('embedding',)

    @admin.display(description='SQL')
    def short_sql(self, obj):
        return obj.sql_query[:80]


@admin.register(SemanticCache)
class SemanticCacheAdmin(admin.ModelAdmin):
    list_display = ('original_question', 'created_at', 'hit_count', 'upvotes', 'downvotes', 'is_blocked')
    list_filter = ('is_blocked', 'created_at')
    search_fields = ('original_question',)
    exclude = ('question_embedding',)
    readonly_fields = ('response_payload', 'created_at', 'hit_count', 'upvotes', 'downvotes')
    actions = ['block_selected']

    @admin.action(description='Block selected answers (stop serving them)')
    def block_selected(self, request, queryset):
        queryset.update(is_blocked=True)
