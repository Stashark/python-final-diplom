from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from backend.models import (
    Category,
    ConfirmEmailToken,
    Contact,
    Order,
    OrderItem,
    Parameter,
    Product,
    ProductInfo,
    ProductParameter,
    Shop,
    User,
)


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    """Панель управления пользователями сервиса."""

    model = User
    fieldsets = (
        (None, {"fields": ("email", "password", "type")} ),
        ("Личные данные", {"fields": ("first_name", "last_name", "company", "position")} ),
        ("Права доступа", {
            "fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions"),
        }),
        ("Даты", {"fields": ("last_login", "date_joined")} ),
    )
    list_display = ("email", "first_name", "last_name", "type", "is_active", "is_staff")
    list_filter = ("type", "is_active", "is_staff")
    search_fields = ("email", "first_name", "last_name", "company")
    ordering = ("email",)


@admin.register(Shop)
class ShopAdmin(admin.ModelAdmin):
    list_display = ("name", "user", "state", "url")
    list_filter = ("state",)
    search_fields = ("name", "user__email")


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name",)
    search_fields = ("name",)
    filter_horizontal = ("shops",)


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("name", "category")
    list_filter = ("category",)
    search_fields = ("name", "category__name")


@admin.register(ProductInfo)
class ProductInfoAdmin(admin.ModelAdmin):
    list_display = ("product", "shop", "external_id", "quantity", "price", "price_rrc")
    list_filter = ("shop", "product__category")
    search_fields = ("product__name", "model", "shop__name", "external_id")
    list_select_related = ("product", "shop")


@admin.register(Parameter)
class ParameterAdmin(admin.ModelAdmin):
    list_display = ("name",)
    search_fields = ("name",)


@admin.register(ProductParameter)
class ProductParameterAdmin(admin.ModelAdmin):
    list_display = ("product_info", "parameter", "value")
    list_filter = ("parameter",)
    search_fields = ("product_info__product__name", "parameter__name", "value")
    list_select_related = ("product_info", "parameter")


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    autocomplete_fields = ("product_info",)


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    # Показываем состав заказа прямо на его странице.
    list_display = ("id", "user", "dt", "state", "contact")
    list_filter = ("state", "dt")
    search_fields = ("user__email", "contact__city", "contact__street")
    readonly_fields = ("dt",)
    list_select_related = ("user", "contact")
    inlines = (OrderItemInline,)


@admin.register(OrderItem)
class OrderItemAdmin(admin.ModelAdmin):
    list_display = ("order", "product_info", "quantity")
    list_filter = ("order__state", "product_info__shop")
    search_fields = ("order__user__email", "product_info__product__name")
    list_select_related = ("order", "product_info")


@admin.register(Contact)
class ContactAdmin(admin.ModelAdmin):
    list_display = ("user", "city", "street", "house", "phone")
    search_fields = ("user__email", "city", "street", "phone")
    list_select_related = ("user",)


@admin.register(ConfirmEmailToken)
class ConfirmEmailTokenAdmin(admin.ModelAdmin):
    list_display = ("user", "key", "created_at")
    search_fields = ("user__email", "key")
    readonly_fields = ("created_at", "key")
    list_select_related = ("user",)