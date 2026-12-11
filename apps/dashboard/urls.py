from django.urls import path

from . import admin_views, branch_views, courier_views, exports, manager_views, receipt_views, staff_views, views

app_name = "dashboard"

urlpatterns = [
    # Rollarning bosh sahifalari (Smart Redirect kirgandan keyin shu yerga olib keladi)
    # Super Admin'ning bosh sahifasi — /admin/ (chap menyuli boshqaruv paneli); eski manzil u yerga yo'naltiradi
    path("dashboard/admin/", admin_views.AdminHomeRedirectView.as_view(), name="admin_home"),
    path("dashboard/admin/analytics/", admin_views.AnalyticsView.as_view(), name="admin_analytics"),
    path("dashboard/admin/zones/", admin_views.ZonesView.as_view(), name="admin_zones"),
    path("dashboard/admin/customers/", admin_views.CustomersView.as_view(), name="admin_customers"),
    # Xodimlar: Super Admin — barcha filiallar, Menejer — o'z filiali (bitta sahifa, ruxsat ichida tekshiriladi)
    path("dashboard/staff/", branch_views.StaffManageView.as_view(), name="staff"),
    path("dashboard/admin/staff/", branch_views.StaffManageView.as_view(), name="admin_staff"),
    path("dashboard/admin/branches/", branch_views.BranchesView.as_view(), name="branches"),
    path("dashboard/admin/branches/<int:pk>/", branch_views.BranchDetailView.as_view(), name="branch_detail"),
    path("dashboard/admin/audit/", branch_views.AuditLogView.as_view(), name="audit"),
    path("dashboard/branches/<int:pk>/location/", branch_views.branch_location_view, name="branch_location"),
    path("dashboard/finance/", branch_views.FinanceView.as_view(), name="finance"),
    path("dashboard/finance/export/", exports.finance_export_view, name="finance_export"),
    path("dashboard/staff/home/", branch_views.StaffHomeView.as_view(), name="staff_home"),
    path("dashboard/admin/products/", admin_views.ProductsView.as_view(), name="admin_products"),
    path("dashboard/admin/reviews/", admin_views.ReviewsView.as_view(), name="admin_reviews"),
    # Oshpazning bosh sahifasi — darhol oshxona ekrani
    path("dashboard/cook/", staff_views.KitchenView.as_view(), name="cook_home"),
    path("dashboard/kitchen/", staff_views.KitchenView.as_view(), name="kitchen"),
    path("dashboard/orders/<int:pk>/receipt/", receipt_views.receipt_view, name="receipt"),
    path("dashboard/kitchen/feed/", staff_views.kitchen_feed, name="kitchen_feed"),
    path("dashboard/kitchen/action/", staff_views.kitchen_action, name="kitchen_action"),
    # Menejer: bosh sahifa — chap menyu + filial statistikasi; jonli xarita va filial menyusi (stop-list) — alohida
    path("dashboard/manager/", manager_views.ManagerHomeView.as_view(), name="manager_home"),
    path("dashboard/manager/map/", staff_views.ManagerPanelView.as_view(), name="live_map"),
    path("dashboard/manager/menu/", manager_views.BranchMenuView.as_view(), name="branch_menu"),
    # Kuryerlar bo'limi: ro'yxat va har birining ish (smena) tarixi
    path("dashboard/couriers/", courier_views.CouriersView.as_view(), name="couriers"),
    path("dashboard/couriers/<int:pk>/", courier_views.CourierDetailView.as_view(), name="courier_detail"),
    path("dashboard/manager/feed/", staff_views.manager_feed, name="manager_feed"),
    path("dashboard/manager/action/", staff_views.manager_action, name="manager_action"),
    path("dashboard/inventory/", staff_views.InventoryView.as_view(), name="inventory"),
    # Kuryerning bosh sahifasi — darhol uning yetkazmalari
    path("dashboard/courier/", staff_views.CourierPanelView.as_view(), name="courier_home"),
    path("dashboard/courier/feed/", staff_views.courier_feed, name="courier_feed"),
    path("dashboard/courier/action/", staff_views.courier_action, name="courier_action"),
    path("dashboard/courier/location/", staff_views.courier_location, name="courier_location"),
    # Ishchi bo'limlar
    path("dashboard/orders/", views.OrdersBoardView.as_view(), name="orders"),
    path("dashboard/promotions/", views.PromotionsView.as_view(), name="promotions"),
    path("courier/", staff_views.CourierPanelView.as_view(), name="courier"),
]
