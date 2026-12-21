from django.urls import path

from .views import (
    CandleView,
    CheckoutConfirmView,
    EarningsView,
    DonationView,
    FlowerCatalogView,
    FlowerOrderDecisionView,
    FlowerOrderView,
    MemorialProofView,
    MemorialReportView,
    PayoutAccountView,
    PayoutDashboardView,
    StripeReturnView,
    TributeSummaryView,
    WithdrawRequestView,
)

urlpatterns = [
    path('flowers/', FlowerCatalogView.as_view(), name='flower-catalog'),
    path('persons/<int:person_id>/tributes/', TributeSummaryView.as_view(), name='tribute-summary'),
    path('persons/<int:person_id>/tributes/candle/', CandleView.as_view(), name='tribute-candle'),
    path('persons/<int:person_id>/tributes/flowers/', FlowerOrderView.as_view(), name='tribute-flowers'),
    path('persons/<int:person_id>/tributes/donations/', DonationView.as_view(), name='tribute-donations'),
    path('persons/<int:person_id>/tributes/withdrawals/', WithdrawRequestView.as_view(), name='tribute-withdrawals'),
    path('persons/<int:person_id>/report/', MemorialReportView.as_view(), name='memorial-report'),
    path('persons/<int:person_id>/verification/', MemorialProofView.as_view(), name='memorial-verification'),
    path('tributes/earnings/', EarningsView.as_view(), name='tribute-earnings'),
    path('tributes/payout-account/', PayoutAccountView.as_view(), name='tribute-payout-account'),
    path('tributes/payout-account/dashboard/', PayoutDashboardView.as_view(), name='tribute-payout-dashboard'),
    path('tributes/checkout/confirm/', CheckoutConfirmView.as_view(), name='tribute-checkout-confirm'),
    path('tributes/stripe/return/', StripeReturnView.as_view(), name='tribute-stripe-return'),
    path('flower-orders/<int:pk>/decide/', FlowerOrderDecisionView.as_view(), name='flower-order-decide'),
]
