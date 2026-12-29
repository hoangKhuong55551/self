from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction as db_transaction
from django.utils import timezone
from django.db.models import Count, Sum, Q
from django.urls import reverse
from django.views.decorators.http import require_POST
from datetime import timedelta
from decimal import Decimal

from core import ai
from core.editing import edit_page, is_response
from core.templatetags.core_tags import currency_vn
from core.notifications import invalidate_notifications
from core.undo import delete_with_undo

from .models import (
    Wallet, Transaction, Budget, Subscription, WishlistItem, Asset, Category, Transfer, SavingGoal, WorkoutLog,
    Debt, DebtPayment, BodyMeasurement,
)
from .forms import (
    WalletForm, WalletEditForm, TransactionForm, BudgetForm, SubscriptionForm, WishlistItemForm,
    CategoryForm, TransferForm, SavingGoalForm, SavingGoalAdjustForm, TransactionFilterForm,
    TransactionImportForm, AssetForm, WorkoutLogForm, DebtForm, DebtPaymentForm, SplitBillForm,
    BodyEntryForm, process_receipt,
)
from .categorize import learn as learn_category
from .services import (
    attach_budget_forecast, category_comparison, category_spending, charge_due_subscriptions,
    SAVING_GOAL_XP, deposit_to_goal, import_transactions_csv, split_bill, monthly_cashflow, record_transaction, savings_rate,
    top_expenses, yearly_overview,
)

TRANSACTIONS_PER_PAGE = 25


FINANCE_NAV = 'finance/partials/nav.html'


def _edit_page(request, instance, form_class, **kwargs):
    return edit_page(request, instance, form_class, nav=FINANCE_NAV, **kwargs)


def _saved(result):
    return not is_response(result)


@login_required
def finance_dashboard(request):
    """Trang chủ phân hệ Tài chính."""
    today = timezone.localdate()
    wallets = Wallet.objects.filter(user=request.user, is_active=True)
    total_balance = wallets.aggregate(total=Sum('balance'))['total'] or Decimal('0')

    recent_transactions = Transaction.objects.filter(
        user=request.user
    ).select_related('wallet', 'category')[:10]

    # Thu chi tháng này
    month_stats = Transaction.objects.filter(
        user=request.user,
        date__year=today.year,
        date__month=today.month
    ).aggregate(
        total_income=Sum('amount', filter=Q(transaction_type='income')),
        total_expense=Sum('amount', filter=Q(transaction_type='expense')),
    )
    month_income = month_stats['total_income'] or Decimal('0')
    month_expense = month_stats['total_expense'] or Decimal('0')

    budgets = attach_budget_forecast(Budget.objects.filter(
        user=request.user,
        month=today.month,
        year=today.year
    ).select_related('category').with_spent(), today)

    subscriptions = Subscription.objects.filter(
        user=request.user,
        is_active=True
    ).order_by('next_billing_date')[:5]

    wishlist = WishlistItem.objects.filter(
        user=request.user,
        is_purchased=False
    ).select_related('saving_goal').order_by('-priority')[:5]

    context = {
        'wallets': wallets,
        'total_balance': total_balance,
        'recent_transactions': recent_transactions,
        'month_income': month_income,
        'month_expense': month_expense,
        'month_savings_rate': savings_rate(month_income, month_expense),
        'budgets': budgets,
        'subscriptions': subscriptions,
        'wishlist': wishlist,
        'saving_goals': SavingGoal.objects.filter(user=request.user, is_completed=False)[:3],
        'current_month': today.strftime("%m/%Y"),
        'cashflow': monthly_cashflow(request.user, today=today),
        'category_spending': category_spending(request.user, today.year, today.month),
    }
    return render(request, 'finance/dashboard.html', context)


# --- WALLETS ---
@login_required
def wallet_list(request):
    wallets = Wallet.objects.filter(user=request.user).order_by('-is_active', '-created_at')
    if request.method == 'POST':
        form = WalletForm(request.POST, user=request.user)
        if form.is_valid():
            wallet = form.save(commit=False)
            wallet.user = request.user
            wallet.save()
            messages.success(request, f"Đã thêm ví {wallet.name} thành công!")
            return redirect('finance:wallet_list')
    else:
        form = WalletForm(user=request.user)

    return render(request, 'finance/wallet_list.html', {'wallets': wallets, 'form': form})


@login_required
def wallet_edit(request, pk):
    wallet = get_object_or_404(Wallet, pk=pk, user=request.user)
    result = _edit_page(
        request, wallet, WalletEditForm, user=request.user,
        title=f'Sửa ví: {wallet.name}', back_url=reverse('finance:wallet_list'),
        delete_url=reverse('finance:wallet_delete', args=[pk]),
        delete_warning='Chỉ xoá được ví chưa có giao dịch. Ví đã dùng hãy bỏ chọn "Đang sử dụng" để khoá.',
    )
    if not _saved(result):
        return result
    messages.success(request, f"Đã cập nhật ví {wallet.name}.")
    return redirect('finance:wallet_list')


@login_required
@require_POST
def wallet_delete(request, pk):
    wallet = get_object_or_404(Wallet, pk=pk, user=request.user)
    in_use = (
        wallet.transactions.exists() or wallet.transfers_in.exists()
        or wallet.transfers_out.exists() or wallet.subscriptions.exists()
        or wallet.debts.exists() or wallet.debt_payments.exists()
    )
    if in_use:
        messages.error(request, f"Ví {wallet.name} đã có lịch sử nên không thể xoá. Hãy khoá ví thay vì xoá.")
        return redirect('finance:wallet_edit', pk=pk)
    wallet.delete()
    messages.success(request, f"Đã xoá ví {wallet.name}.")
    return redirect('finance:wallet_list')


@login_required
@require_POST
def wallet_recalculate(request, pk):
    wallet = get_object_or_404(Wallet, pk=pk, user=request.user)
    before = wallet.balance
    wallet.recalculate_balance()
    if wallet.balance == before:
        messages.info(request, f"Số dư ví {wallet.name} đã chính xác.")
    else:
        messages.warning(request, f"Đã điều chỉnh số dư ví {wallet.name}: {before:,.0f} → {wallet.balance:,.0f} đ.")
    return redirect('finance:wallet_list')


# --- CATEGORIES ---
@login_required
def category_list(request):
    categories = Category.objects.filter(user=request.user).order_by('type', 'name')
    if request.method == 'POST':
        form = CategoryForm(request.POST, user=request.user)
        if form.is_valid():
            category = form.save(commit=False)
            category.user = request.user
            category.save()
            messages.success(request, f"Đã thêm danh mục {category.name}.")
            return redirect('finance:category_list')
    else:
        form = CategoryForm(user=request.user, initial={'type': 'expense', 'color': '#6366f1'})

    return render(request, 'finance/category_list.html', {
        'expense_categories': [c for c in categories if c.type == 'expense'],
        'income_categories': [c for c in categories if c.type == 'income'],
        'form': form,
    })


@login_required
def category_edit(request, pk):
    category = get_object_or_404(Category, pk=pk, user=request.user)
    result = _edit_page(
        request, category, CategoryForm, user=request.user,
        title=f'Sửa danh mục: {category.name}', back_url=reverse('finance:category_list'),
        delete_url=reverse('finance:category_delete', args=[pk]),
        delete_warning='Giao dịch thuộc danh mục sẽ thành "Chưa phân loại" và ngân sách của danh mục sẽ bị xoá.',
    )
    if not _saved(result):
        return result
    messages.success(request, f"Đã cập nhật danh mục {category.name}.")
    return redirect('finance:category_list')


@login_required
@require_POST
def category_delete(request, pk):
    category = get_object_or_404(Category, pk=pk, user=request.user)
    category.delete()
    messages.success(request, f"Đã xoá danh mục {category.name}.")
    return redirect('finance:category_list')


# --- TRANSACTIONS ---
@login_required
def transaction_list(request):
    transactions = Transaction.objects.filter(
        user=request.user
    ).select_related('wallet', 'category').order_by('-date', '-created_at')

    filter_form = TransactionFilterForm(request.GET or None, user=request.user)
    transactions = filter_form.apply(transactions)
    totals = transactions.aggregate(
        income=Sum('amount', filter=Q(transaction_type='income')),
        expense=Sum('amount', filter=Q(transaction_type='expense')),
    )

    if request.method == 'POST':
        form = TransactionForm(request.POST, request.FILES, user=request.user)
        if form.is_valid():
            data = {f: form.cleaned_data[f] for f in form.Meta.fields if f in form.cleaned_data}
            if not data.get('receipt'):
                data.pop('receipt', None)
            record_transaction(request.user, **data)
            learn_category(request.user, data.get('note'), data.get('category'))

            messages.success(request, "Đã ghi nhận giao dịch thành công!")
            return redirect('finance:transaction_list')
    else:
        form = TransactionForm(user=request.user)

    page = Paginator(transactions, TRANSACTIONS_PER_PAGE).get_page(request.GET.get('page'))
    query = request.GET.copy()
    query.pop('page', None)

    return render(request, 'finance/transaction_list.html', {
        'transactions': page,
        'page_obj': page,
        'form': form,
        'filter_form': filter_form,
        'is_filtered': any(v for k, v in request.GET.items() if k != 'page'),
        'filter_query': query.urlencode(),
        'filtered_income': totals['income'] or Decimal('0'),
        'filtered_expense': totals['expense'] or Decimal('0'),
        'ai_enabled': ai.is_enabled(),
    })


@login_required
@require_POST
def receipt_scan(request):
    """
    Nút "Đọc hoá đơn bằng AI" ở form giao dịch: nhận ảnh, trả về các trường đã đọc được để điền vào form.
    Không lưu gì cả: người dùng xem lại rồi mới bấm "Lưu giao dịch" (ảnh vẫn nằm trong ô chọn file).
    """
    if not ai.is_enabled():
        raise Http404
    upload = request.FILES.get('receipt')
    if upload is None:
        return JsonResponse({'error': 'Hãy chọn ảnh hoá đơn trước.'}, status=400)
    try:
        image = process_receipt(upload)   # kiểm tra đúng là ảnh, thu nhỏ, bỏ EXIF (vị trí GPS...)
    except ValidationError as error:
        return JsonResponse({'error': ' '.join(error.messages)}, status=400)
    categories = list(Category.objects.filter(user=request.user).values_list('pk', 'name', 'type'))
    try:
        fields = ai.read_receipt(request.user, image.read(), categories)
    except ai.AIError as error:
        return JsonResponse({'error': str(error)}, status=422)
    return JsonResponse({'fields': fields})


@login_required
def transaction_edit(request, pk):
    txn = get_object_or_404(Transaction, pk=pk, user=request.user)
    old_wallet_id = txn.wallet_id
    old_category = txn.category
    old_receipt = txn.receipt.name
    result = _edit_page(
        request, txn, TransactionForm, user=request.user,
        title='Sửa giao dịch', back_url=reverse('finance:transaction_list'),
        delete_url=reverse('finance:transaction_delete', args=[pk]),
        delete_warning='Số dư ví sẽ được tính lại sau khi xoá.' + (' Ảnh hoá đơn sẽ mất hẳn.' if old_receipt else ''),
        undoable=not old_receipt,
    )
    if not _saved(result):
        return result
    # Tính lại cả ví cũ lẫn ví mới (nếu đổi ví)
    for wallet in Wallet.objects.filter(pk__in={old_wallet_id, result.wallet_id}):
        wallet.recalculate_balance()
    if old_receipt and old_receipt != result.receipt.name:
        result.receipt.storage.delete(old_receipt)  # ảnh cũ bị thay hoặc xoá
    if result.category_id and result.category_id != (old_category.pk if old_category else None):
        # Bạn vừa sửa danh mục: lần sau ghi chú tương tự sẽ tự vào danh mục này
        learn_category(request.user, result.note, result.category, previous=old_category)
    messages.success(request, "Đã cập nhật giao dịch, số dư ví đã được tính lại.")
    return redirect('finance:transaction_list')


@login_required
def transaction_receipt(request, pk):
    """Ảnh hoá đơn: chỉ chủ giao dịch xem được (file nằm ngoài thư mục media công khai)."""
    txn = get_object_or_404(Transaction, pk=pk, user=request.user)
    if not txn.receipt or not txn.receipt.storage.exists(txn.receipt.name):
        raise Http404
    response = FileResponse(txn.receipt.open('rb'), content_type='image/jpeg')
    response['Cache-Control'] = 'private, max-age=3600'
    return response


@login_required
@require_POST
def transaction_delete(request, pk):
    txn = get_object_or_404(Transaction, pk=pk, user=request.user)
    delete_with_undo(request, txn, "Đã xoá giao dịch, số dư ví đã được tính lại.")
    return redirect('finance:transaction_list')


@login_required
def transaction_import(request):
    result = None
    form = TransactionImportForm(request.POST or None, request.FILES or None, user=request.user)
    if request.method == 'POST' and form.is_valid():
        result = import_transactions_csv(request.user, form.cleaned_data['wallet'], form.cleaned_data['file'].read())
        if result['created']:
            messages.success(request, f"Đã nhập {result['created']} giao dịch vào ví {form.cleaned_data['wallet'].name}.")
        elif not result['errors']:
            messages.info(request, "Không có giao dịch mới nào để nhập.")
    return render(request, 'finance/transaction_import.html', {'form': form, 'result': result})


# --- TRANSFERS ---
@login_required
def transfer_list(request):
    transfers = Transfer.objects.filter(user=request.user).select_related('from_wallet', 'to_wallet')
    form = TransferForm(request.POST or None, user=request.user, initial={'date': timezone.localdate()})
    if request.method == 'POST' and form.is_valid():
        with db_transaction.atomic():
            transfer = form.save(commit=False)
            transfer.user = request.user
            transfer.save()
            transfer.from_wallet.recalculate_balance()
            transfer.to_wallet.recalculate_balance()
        messages.success(request, f"Đã chuyển {transfer.amount:,.0f} đ từ {transfer.from_wallet.name} sang {transfer.to_wallet.name}.")
        return redirect('finance:transfer_list')
    return render(request, 'finance/transfer_list.html', {'transfers': transfers[:50], 'form': form})


@login_required
@require_POST
def transfer_delete(request, pk):
    transfer = get_object_or_404(Transfer, pk=pk, user=request.user)
    wallets = [transfer.from_wallet, transfer.to_wallet]
    with db_transaction.atomic():
        transfer.delete()
        for wallet in wallets:
            wallet.recalculate_balance()
    messages.success(request, "Đã huỷ lệnh chuyển tiền.")
    return redirect('finance:transfer_list')


# --- BUDGETS ---
@login_required
def budget_list(request):
    today = timezone.localdate()
    budgets = attach_budget_forecast(Budget.objects.filter(
        user=request.user,
        year=today.year,
        month=today.month
    ).select_related('category').with_spent(), today)

    if request.method == 'POST':
        form = BudgetForm(request.POST, user=request.user)
        if form.is_valid():
            budget = form.save(commit=False)
            budget.user = request.user
            budget.save()
            messages.success(request, "Đã thiết lập hạn mức ngân sách!")
            return redirect('finance:budget_list')
    else:
        form = BudgetForm(user=request.user, initial={'month': today.month, 'year': today.year})

    return render(request, 'finance/budget_list.html', {'budgets': budgets, 'form': form, 'today': today})


@login_required
def budget_edit(request, pk):
    budget = get_object_or_404(Budget, pk=pk, user=request.user)
    result = _edit_page(
        request, budget, BudgetForm, user=request.user,
        title=f'Sửa ngân sách: {budget.category.name}', back_url=reverse('finance:budget_list'),
        delete_url=reverse('finance:budget_delete', args=[pk]),
    )
    if not _saved(result):
        return result
    messages.success(request, "Đã cập nhật ngân sách.")
    return redirect('finance:budget_list')


@login_required
@require_POST
def budget_delete(request, pk):
    get_object_or_404(Budget, pk=pk, user=request.user).delete()
    messages.success(request, "Đã xoá ngân sách.")
    return redirect('finance:budget_list')


@login_required
@require_POST
def budget_copy_last_month(request):
    """Sao chép các hạn mức tháng trước sang tháng này (bỏ qua danh mục đã có)."""
    today = timezone.localdate()
    last = today.replace(day=1) - timedelta(days=1)
    existing = set(Budget.objects.filter(
        user=request.user, month=today.month, year=today.year
    ).values_list('category_id', flat=True))
    copied = [
        Budget(user=request.user, category_id=b.category_id, month=today.month, year=today.year, amount=b.amount)
        for b in Budget.objects.filter(user=request.user, month=last.month, year=last.year)
        if b.category_id not in existing
    ]
    Budget.objects.bulk_create(copied)
    invalidate_notifications(request.user.pk)  # bulk_create không gửi signal
    messages.success(request, f"Đã sao chép {len(copied)} hạn mức từ tháng {last:%m/%Y}.")
    return redirect('finance:budget_list')


# --- SUBSCRIPTIONS ---
@login_required
def subscription_list(request):
    subs = Subscription.objects.filter(user=request.user).select_related('wallet', 'category', 'saving_goal').order_by('-is_active', 'next_billing_date')
    if request.method == 'POST':
        form = SubscriptionForm(request.POST, user=request.user)
        if form.is_valid():
            sub = form.save(commit=False)
            sub.user = request.user
            sub.save()
            messages.success(request, f"Đã thêm khoản định kỳ {sub.name}!")
            _charge_now(request, sub)
            return redirect('finance:subscription_list')
    else:
        today = timezone.localdate()  # cùng mốc ngày với charge_due_subscriptions
        form = SubscriptionForm(user=request.user, initial={'start_date': today, 'next_billing_date': today})

    active = [s for s in subs if s.is_active]
    return render(request, 'finance/subscription_list.html', {
        'subscriptions': subs, 'form': form,
        'monthly_total': sum((s.monthly_cost for s in active if not s.is_income), Decimal('0')),
        'monthly_income': sum((s.monthly_cost for s in active if s.is_income), Decimal('0')),
    })


def _charge_now(request, sub):
    """Khoản vừa tạo/sửa đã đến hạn thì ghi luôn (kiểm tra tự động chỉ chạy 1 lần/ngày)."""
    count = charge_due_subscriptions(Subscription.objects.filter(pk=sub.pk))
    if count:
        messages.info(request, f"{sub.name} đã đến hạn: đã ghi {count} giao dịch và cập nhật số dư ví.")


@login_required
def subscription_edit(request, pk):
    sub = get_object_or_404(Subscription, pk=pk, user=request.user)
    result = _edit_page(
        request, sub, SubscriptionForm, user=request.user,
        title=f'Sửa dịch vụ: {sub.name}', back_url=reverse('finance:subscription_list'),
        delete_url=reverse('finance:subscription_delete', args=[pk]),
        delete_warning='Các giao dịch đã trừ trước đây vẫn được giữ lại.',
    )
    if not _saved(result):
        return result
    messages.success(request, f"Đã cập nhật {sub.name}.")
    _charge_now(request, result)
    return redirect('finance:subscription_list')


@login_required
@require_POST
def subscription_toggle(request, pk):
    sub = get_object_or_404(Subscription, pk=pk, user=request.user)
    sub.is_active = not sub.is_active
    if sub.is_active and sub.next_billing_date < timezone.localdate():
        # Kích hoạt lại: không truy thu các kỳ trong thời gian tạm dừng
        sub.next_billing_date = timezone.localdate()
    sub.save(update_fields=['is_active', 'next_billing_date'])
    messages.success(request, f"{'Đã kích hoạt lại' if sub.is_active else 'Đã tạm dừng'} {sub.name}.")
    return redirect('finance:subscription_list')


@login_required
@require_POST
def subscription_delete(request, pk):
    sub = get_object_or_404(Subscription, pk=pk, user=request.user)
    sub.delete()
    messages.success(request, f"Đã xoá {sub.name}.")
    return redirect('finance:subscription_list')


# --- SAVING GOALS ---
@login_required
def saving_goal_list(request):
    goals = SavingGoal.objects.filter(user=request.user).prefetch_related('wishlist_items')
    form = SavingGoalForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        goal = form.save(commit=False)
        goal.user = request.user
        goal.save()
        messages.success(request, f"Đã tạo mục tiêu tiết kiệm {goal.name}.")
        return redirect('finance:saving_goal_list')
    totals = goals.aggregate(saved=Sum('current_amount'), target=Sum('target_amount'))
    return render(request, 'finance/saving_goal_list.html', {
        'goals': goals, 'form': form,
        'total_saved': totals['saved'] or Decimal('0'),
        'total_target': totals['target'] or Decimal('0'),
    })


@login_required
@require_POST
def saving_goal_adjust(request, pk):
    goal = get_object_or_404(SavingGoal, pk=pk, user=request.user)
    form = SavingGoalAdjustForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Số tiền không hợp lệ.")
        return redirect('finance:saving_goal_list')
    amount = form.cleaned_data['amount']
    if form.cleaned_data['action'] == 'withdraw':
        amount = -min(amount, goal.current_amount)
    if deposit_to_goal(goal, amount):
        messages.success(request, f"🎉 Đã đạt mục tiêu {goal.name}! +{SAVING_GOAL_XP} XP")
    else:
        verb = 'Đã nạp' if amount >= 0 else 'Đã rút'
        messages.success(request, f"{verb} {abs(amount):,.0f} đ — {goal.name} đạt {goal.progress_percent}%.")
    return redirect('finance:saving_goal_list')


@login_required
def saving_goal_edit(request, pk):
    goal = get_object_or_404(SavingGoal, pk=pk, user=request.user)
    result = _edit_page(
        request, goal, SavingGoalForm,
        title=f'Sửa mục tiêu: {goal.name}', back_url=reverse('finance:saving_goal_list'),
        delete_url=reverse('finance:saving_goal_delete', args=[pk]),
        delete_warning='Món trong Wishlist gắn với quỹ này sẽ được gỡ liên kết.',
    )
    if not _saved(result):
        return result
    goal.adjust(0)  # cập nhật trạng thái hoàn thành nếu đổi số tiền cần
    messages.success(request, f"Đã cập nhật {goal.name}.")
    return redirect('finance:saving_goal_list')


@login_required
@require_POST
def saving_goal_delete(request, pk):
    goal = get_object_or_404(SavingGoal, pk=pk, user=request.user)
    goal.delete()
    messages.success(request, f"Đã xoá mục tiêu {goal.name}.")
    return redirect('finance:saving_goal_list')


# --- WISHLIST ---
@login_required
def wishlist_view(request):
    items = WishlistItem.objects.filter(user=request.user).select_related('saving_goal').order_by('is_purchased', '-priority')
    if request.method == 'POST':
        form = WishlistItemForm(request.POST, user=request.user)
        if form.is_valid():
            item = form.save(commit=False)
            item.user = request.user
            item.save()
            messages.success(request, f"Đã thêm {item.name} vào Wishlist!")
            return redirect('finance:wishlist')
    else:
        form = WishlistItemForm(user=request.user)

    return render(request, 'finance/wishlist.html', {'items': items, 'form': form})


@login_required
def wishlist_edit(request, pk):
    item = get_object_or_404(WishlistItem, pk=pk, user=request.user, is_purchased=False)
    result = _edit_page(
        request, item, WishlistItemForm, user=request.user,
        title=f'Sửa: {item.name}', back_url=reverse('finance:wishlist'),
        delete_url=reverse('finance:wishlist_delete', args=[pk]),
    )
    if not _saved(result):
        return result
    messages.success(request, f"Đã cập nhật {item.name}.")
    return redirect('finance:wishlist')


@login_required
@require_POST
def wishlist_delete(request, pk):
    item = get_object_or_404(WishlistItem, pk=pk, user=request.user)
    item.delete()
    messages.success(request, f"Đã xoá {item.name} khỏi Wishlist.")
    return redirect('finance:wishlist')


@login_required
@require_POST
def wishlist_purchase(request, pk):
    """Xử lý hành động bấm MUA: kích hoạt Signal tạo giao dịch + tạo Asset."""
    item = get_object_or_404(WishlistItem, pk=pk, user=request.user)
    if not item.wallet_id:
        messages.error(request, f"Hãy chọn ví thanh toán cho '{item.name}' trước khi đánh dấu đã mua.")
        return redirect('finance:wishlist_edit', pk=pk)
    if not item.is_purchased:
        item.is_purchased = True
        item.purchased_date = timezone.localdate()
        item.save()  # Kích hoạt signal wishlist_purchased_handler!
        messages.success(request, f"🎉 Chúc mừng! Đã mua '{item.name}'. Tiền đã trừ và chuyển sang danh mục Tài sản/Dụng cụ.")
    return redirect('finance:wishlist')


# --- ASSETS ---
@login_required
def asset_list(request):
    assets = Asset.objects.filter(user=request.user).select_related('from_wishlist')
    form = AssetForm(request.POST or None, request.FILES or None)
    if request.method == 'POST' and form.is_valid():
        asset = form.save(commit=False)
        asset.user = request.user
        asset.save()
        messages.success(request, f"Đã thêm tài sản {asset.name}.")
        return redirect('finance:asset_list')
    total_value = assets.aggregate(total=Sum('purchase_price'))['total'] or Decimal('0')
    return render(request, 'finance/asset_list.html', {'assets': assets, 'form': form, 'total_value': total_value})


@login_required
def asset_edit(request, pk):
    asset = get_object_or_404(Asset, pk=pk, user=request.user)
    result = _edit_page(
        request, asset, AssetForm,
        title=f'Sửa tài sản: {asset.name}', back_url=reverse('finance:asset_list'),
        delete_url=reverse('finance:asset_delete', args=[pk]),
        delete_warning='Nhật ký vận động dùng dụng cụ này vẫn được giữ, chỉ bỏ liên kết.',
    )
    if not _saved(result):
        return result
    result.recalculate_usage()  # tuổi thọ có thể vừa thay đổi
    messages.success(request, f"Đã cập nhật {result.name}.")
    return redirect('finance:asset_list')


@login_required
@require_POST
def asset_delete(request, pk):
    asset = get_object_or_404(Asset, pk=pk, user=request.user)
    asset.delete()
    messages.success(request, f"Đã xoá tài sản {asset.name}.")
    return redirect('finance:asset_list')


# --- WORKOUTS ---
WORKOUT_XP = 10


@login_required
def workout_list(request):
    logs = WorkoutLog.objects.filter(user=request.user).select_related('gear_used')
    form = WorkoutLogForm(request.POST or None, user=request.user, initial={'date': timezone.localdate()})
    if request.method == 'POST' and form.is_valid():
        log = form.save(commit=False)
        log.user = request.user
        log.save()
        if hasattr(request.user, 'profile'):
            request.user.profile.award_xp_once(f'workout:{log.pk}', WORKOUT_XP, f'Vận động: {log.get_activity_type_display()}')
        messages.success(request, f"Đã ghi {log.duration_minutes} phút {log.get_activity_type_display()}. +{WORKOUT_XP} XP")
        return redirect('finance:workout_list')

    today = timezone.localdate()
    month_logs = logs.filter(date__year=today.year, date__month=today.month)
    month_stats = month_logs.aggregate(minutes=Sum('duration_minutes'), km=Sum('distance_km'), kcal=Sum('calories'))
    choices = dict(WorkoutLog.ACTIVITY_CHOICES)
    by_activity = [
        {'label': choices.get(row['activity_type'], row['activity_type']), 'minutes': row['minutes'], 'count': row['count']}
        for row in month_logs.values('activity_type').annotate(minutes=Sum('duration_minutes'), count=Count('id')).order_by('-minutes')
    ]
    # Số ngày liên tiếp có vận động, tính tới hôm nay (hoặc hôm qua nếu hôm nay chưa tập)
    active_days = set(logs.filter(date__gte=today - timedelta(days=366)).values_list('date', flat=True))
    streak, day = 0, today if today in active_days else today - timedelta(days=1)
    while day in active_days:
        streak += 1
        day -= timedelta(days=1)

    return render(request, 'finance/workout_list.html', {
        'logs': logs[:50],
        'form': form,
        'month_sessions': month_logs.count(),
        'month_minutes': month_stats['minutes'] or 0,
        'month_km': month_stats['km'] or 0,
        'month_kcal': month_stats['kcal'] or 0,
        'by_activity': by_activity,
        'streak': streak,
        'worn_gear': Asset.objects.filter(user=request.user, condition__in=['worn', 'replace'], workout_logs__isnull=False).distinct(),
    })


@login_required
def workout_edit(request, pk):
    log = get_object_or_404(WorkoutLog, pk=pk, user=request.user)
    old_gear = log.gear_used
    result = _edit_page(
        request, log, WorkoutLogForm, user=request.user,
        title='Sửa buổi vận động', back_url=reverse('finance:workout_list'),
        delete_url=reverse('finance:workout_delete', args=[pk]),
    )
    if not _saved(result):
        return result
    if old_gear and old_gear != result.gear_used:
        old_gear.recalculate_usage()
    messages.success(request, "Đã cập nhật buổi vận động.")
    return redirect('finance:workout_list')


@login_required
@require_POST
def workout_delete(request, pk):
    log = get_object_or_404(WorkoutLog, pk=pk, user=request.user)
    gear = log.gear_used
    log.delete()
    if gear:
        gear.recalculate_usage()
    messages.success(request, "Đã xoá buổi vận động.")
    return redirect('finance:workout_list')


# --- VAY / CHO MƯỢN ---
def _recalc(*wallets):
    for wallet in {w for w in wallets if w is not None}:
        wallet.recalculate_balance()


@login_required
def debt_list(request):
    debts = list(Debt.objects.filter(user=request.user).select_related('wallet')
                 .annotate(_paid_sum=Sum('payments__amount')).prefetch_related('payments__wallet'))
    for d in debts:
        d._paid = d._paid_sum or Decimal('0')

    form = DebtForm(request.POST or None, user=request.user, initial={'date': timezone.localdate()})
    if request.method == 'POST' and form.is_valid():
        with db_transaction.atomic():
            debt = form.save(commit=False)
            debt.user = request.user
            debt.save()
            _recalc(debt.wallet)
        messages.success(request, f"Đã ghi: {debt.title} {debt.amount:,.0f} đ.".replace(',', '.'))
        return redirect('finance:debt_list')

    today = timezone.localdate()
    open_debts = [d for d in debts if not d.is_settled]
    open_debts.sort(key=lambda d: (d.due_date is None, d.due_date or today))
    for d in open_debts:
        d.overdue = d.is_overdue(today)
    split_form = SplitBillForm(user=request.user, initial={'date': today, 'include_me': True})
    return render(request, 'finance/debt_list.html', {
        'split_form': split_form,
        'open_debts': open_debts,
        'settled_debts': [d for d in debts if d.is_settled],
        'lent_total': sum((d.remaining for d in open_debts if d.is_lent), Decimal('0')),
        'borrowed_total': sum((d.remaining for d in open_debts if not d.is_lent), Decimal('0')),
        'form': form,
        'wallets': Wallet.objects.filter(user=request.user, is_active=True),
        'today': today,
    })


@login_required
@require_POST
def debt_split(request):
    """Chia tiền nhóm: phần mình thành khoản chi, phần mỗi người thành khoản cho mượn."""
    form = SplitBillForm(request.POST, user=request.user)
    if not form.is_valid():
        for field, errors in form.errors.items():
            label = form.fields[field].label if field in form.fields else ''
            for e in errors:
                messages.error(request, f'{label}: {e}' if label else e)
        return redirect('finance:debt_list')
    d = form.cleaned_data
    txn, debts = split_bill(request.user, d['title'], d['total'], d['people'], d['include_me'],
                            d['wallet'], d['category'], d['date'], d['due_date'])
    who = ', '.join(f'{x.person} {currency_vn(x.amount)} đ' for x in debts)
    mine = f' · phần của mình {currency_vn(txn.amount)} đ' if txn else ''
    messages.success(request, f'Đã chia "{d["title"]}": {who}{mine}.')
    return redirect('finance:debt_list')


@login_required
@require_POST
def debt_pay(request, pk):
    debt = get_object_or_404(Debt, pk=pk, user=request.user)
    form = DebtPaymentForm(request.POST, debt=debt, user=request.user)
    if not form.is_valid():
        for errors in form.errors.values():
            for e in errors:
                messages.error(request, e)
        return redirect('finance:debt_list')
    with db_transaction.atomic():
        payment = form.save(commit=False)
        payment.debt = debt
        payment.save()
        _recalc(payment.wallet)
    debt._paid = None
    verb = 'Đã nhận lại' if debt.is_lent else 'Đã trả'
    msg = f"{verb} {payment.amount:,.0f} đ ({debt.title}).".replace(',', '.')
    if debt.is_settled:
        msg += ' Khoản này đã tất toán 🎉'
    messages.success(request, msg)
    return redirect('finance:debt_list')


@login_required
def debt_edit(request, pk):
    debt = get_object_or_404(Debt, pk=pk, user=request.user)
    # Đổi loại (cho mượn <-> đi vay) đảo dấu cả các lần trả, nên ví của lịch sử trả cũng phải tính lại
    old_wallets = [debt.wallet] + [p.wallet for p in debt.payments.select_related('wallet')]
    result = _edit_page(
        request, debt, DebtForm, user=request.user,
        title=f'Sửa: {debt.title}', back_url=reverse('finance:debt_list'),
        delete_url=reverse('finance:debt_delete', args=[pk]),
        delete_warning='Xoá cả lịch sử trả nợ của khoản này; số dư các ví liên quan được tính lại.',
    )
    if not _saved(result):
        return result
    _recalc(*old_wallets, result.wallet)
    messages.success(request, f"Đã cập nhật {result.title}.")
    return redirect('finance:debt_list')


@login_required
@require_POST
def debt_delete(request, pk):
    debt = get_object_or_404(Debt, pk=pk, user=request.user)
    wallets = [debt.wallet] + [p.wallet for p in debt.payments.select_related('wallet')]
    title = debt.title
    with db_transaction.atomic():
        debt.delete()
        _recalc(*wallets)
    messages.success(request, f"Đã xoá {title}.")
    return redirect('finance:debt_list')


@login_required
@require_POST
def debt_payment_delete(request, pk):
    payment = get_object_or_404(DebtPayment, pk=pk, debt__user=request.user)
    wallet = payment.wallet
    with db_transaction.atomic():
        payment.delete()
        _recalc(wallet)
    messages.success(request, "Đã xoá lần trả này.")
    return redirect('finance:debt_list')


# --- BÁO CÁO ---
@login_required
def report(request):
    """Báo cáo theo năm (12 tháng) và so sánh chi theo danh mục của một tháng."""
    today = timezone.localdate()
    try:
        year = int(request.GET.get('year', today.year))
        month = int(request.GET.get('month', today.month if year == today.year else 12))
        if not (2000 <= year <= today.year + 1 and 1 <= month <= 12):
            raise ValueError
    except ValueError:
        year, month = today.year, today.month

    overview = yearly_overview(request.user, year, today)
    first_year = Transaction.objects.filter(user=request.user).order_by('date').values_list('date__year', flat=True).first()
    years = list(range(today.year, (first_year or today.year) - 1, -1))
    # Tháng chưa tới: để trống (null) thay vì 0 để biểu đồ không cắm xuống
    chart = [{'label': m['label'],
              **({'income': None, 'expense': None, 'net': None} if m['future'] else
                 {'income': float(m['income']), 'expense': float(m['expense']), 'net': float(m['net'])})}
             for m in overview['months']]
    return render(request, 'finance/report.html', {
        'year': year, 'month': month, 'years': years, 'month_choices': range(1, 13),
        'overview': overview, 'chart': chart,
        'categories': category_comparison(request.user, year, month),
        'top': top_expenses(request.user, year, month),
    })


# --- CÂN NẶNG & CHỈ SỐ CƠ THỂ ---
WEIGH_IN_XP = 5


@login_required
def body_metrics(request):
    """Một mục "Đo chỉ số": ghi cân nặng, chiều cao, vòng eo, giới tính, ngày sinh -> tính chỉ số, đánh giá, lời khuyên."""
    import json

    from .body import build_report

    today = timezone.localdate()
    form = BodyEntryForm(request.POST or None, user=request.user)
    if request.method == 'POST' and form.is_valid():
        row = form.save()
        earned = hasattr(request.user, 'profile') and request.user.profile.award_xp_once(
            f'weighin:{row.date.isoformat()}', WEIGH_IN_XP, 'Đo chỉ số cơ thể')
        messages.success(request, f"Đã lưu lần đo ngày {row.date:%d/%m}, các chỉ số đã được tính lại." + (f" +{WEIGH_IN_XP} XP" if earned else ''))
        return redirect('finance:body')

    profile = form.profile
    measurements = list(BodyMeasurement.objects.filter(user=request.user)[:180])
    report = build_report(profile, measurements, today) if profile and profile.birth_date else None
    chart = [{'x': m.date.isoformat(), 'y': float(m.weight_kg)} for m in reversed(measurements)]
    return render(request, 'finance/body.html', {
        'profile': profile, 'form': form,
        'measurements': measurements[:30], 'latest': measurements[0] if measurements else None,
        'report': report,
        'chart_json': json.dumps(chart),
        'target_json': json.dumps(float(profile.target_weight) if profile and profile.target_weight else None),
        'range_json': json.dumps(list(report.healthy_range) if report else None),
    })


@login_required
def body_measurement_edit(request, pk):
    row = get_object_or_404(BodyMeasurement, pk=pk, user=request.user)
    result = edit_page(
        request, row, BodyEntryForm, nav='finance/partials/health_nav.html',
        title=f'Sửa lần đo ngày {row.date:%d/%m/%Y}', back_url=reverse('finance:body'),
        delete_url=reverse('finance:body_measurement_delete', args=[pk]),
        delete_warning='Chiều cao, giới tính và ngày sinh là thông tin chung, vẫn được giữ khi xoá lần đo này.',
    )
    if is_response(result):
        return result
    messages.success(request, f"Đã cập nhật lần đo ngày {result.date:%d/%m/%Y}.")
    return redirect('finance:body')


@login_required
@require_POST
def body_measurement_delete(request, pk):
    row = get_object_or_404(BodyMeasurement, pk=pk, user=request.user)
    row.delete()
    messages.success(request, f"Đã xoá lần đo ngày {row.date:%d/%m/%Y}.")
    return redirect('finance:body')
