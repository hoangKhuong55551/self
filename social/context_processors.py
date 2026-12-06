def social_counts(request):
    """Số lời mời kết bạn và tin nhắn chưa đọc cho huy hiệu trên menu."""
    if not request.user.is_authenticated:
        return {}
    from .services import counts

    return {'social': counts(request.user)}
