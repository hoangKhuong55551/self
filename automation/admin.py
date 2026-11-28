from django.contrib import admin

from .models import AutomationRule, DailyQuest, Dismissal, RuleRun


@admin.register(AutomationRule)
class AutomationRuleAdmin(admin.ModelAdmin):
    list_display = ('user', 'trigger', 'action', 'is_active', 'run_count', 'last_run_at')
    list_filter = ('trigger', 'action', 'is_active')


@admin.register(DailyQuest)
class DailyQuestAdmin(admin.ModelAdmin):
    list_display = ('user', 'date', 'title', 'completed_at')
    list_filter = ('date', 'code')


admin.site.register(RuleRun)
admin.site.register(Dismissal)
