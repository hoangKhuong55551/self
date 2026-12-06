from django.contrib import admin

from .models import Conversation, Friendship


@admin.register(Friendship)
class FriendshipAdmin(admin.ModelAdmin):
    list_display = ('requester', 'addressee', 'status', 'created_at', 'responded_at')
    list_filter = ('status',)
    search_fields = ('requester__username', 'addressee__username')
    raw_id_fields = ('requester', 'addressee')


# Nội dung tin nhắn là chuyện riêng của người dùng nên không đưa Message lên trang admin
@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):
    list_display = ('user_low', 'user_high', 'last_message_at')
    search_fields = ('user_low__username', 'user_high__username')
    raw_id_fields = ('user_low', 'user_high')
