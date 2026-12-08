from django.core import mail
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from unittest.mock import Mock, patch

from rest_framework.test import APIClient

from backend.models import Category, ConfirmEmailToken, Contact, Order, Product, ProductInfo, Shop, User


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    ORDER_ADMIN_EMAIL="admin@example.com",
)
class CustomerOrderFlowTests(TestCase):
    """Проверяет основной путь покупателя от регистрации до получения заказа."""

    def setUp(self):
        from backend.tasks import send_email

        # Выполняем отправку письма сразу, чтобы для тестов не требовался брокер.
        email_task_patch = patch(
            "backend.signals.send_email.delay",
            side_effect=lambda subject, body, recipients: send_email.run(
                subject, body, recipients
            ),
        )
        email_task_patch.start()
        self.addCleanup(email_task_patch.stop)
        self.client = APIClient()
        self.password = "A-Strong-Password-938!"
        self.email = "buyer@example.com"

        category = Category.objects.create(name="Смартфоны")
        self.products = []
        # Создаём предложения двух магазинов, чтобы проверить смешанный заказ.
        for index, shop_name in enumerate(("Магазин один", "Магазин два"), start=1):
            shop = Shop.objects.create(name=shop_name)
            product = Product.objects.create(
                name=f"Телефон {index}",
                category=category,
            )
            self.products.append(
                ProductInfo.objects.create(
                    product=product,
                    shop=shop,
                    external_id=index,
                    quantity=10,
                    price=100 * index,
                    price_rrc=120 * index,
                )
            )

    def test_registration_confirmation_login_and_order(self):
        # Регистрация создаёт неактивную учётную запись и отправляет письмо с токеном.
        response = self.client.post(
            "/api/v1/user/register",
            {
                "first_name": "Анна",
                "last_name": "Покупатель",
                "email": self.email,
                "password": self.password,
            },
            format="json",
        )
        self.assertTrue(response.json()["Status"])
        user = User.objects.get(email=self.email)
        self.assertFalse(user.is_active)
        self.assertEqual(len(mail.outbox), 1)

        confirmation_token = ConfirmEmailToken.objects.get(user=user)
        response = self.client.post(
            "/api/v1/user/register/confirm",
            {"email": self.email, "token": confirmation_token.key},
            format="json",
        )
        self.assertTrue(response.json()["Status"])
        user.refresh_from_db()
        self.assertTrue(user.is_active)

        response = self.client.post(
            "/api/v1/user/login",
            {"email": self.email, "password": self.password},
            format="json",
        )
        self.assertTrue(response.json()["Status"])
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {response.json()['Token']}")

        # Один заказ содержит товары от двух поставщиков.
        response = self.client.post(
            "/api/v1/basket",
            {
                "items": [
                    {"product_info": self.products[0].id, "quantity": 2},
                    {"product_info": self.products[1].id, "quantity": 1},
                ]
            },
            format="json",
        )
        self.assertTrue(response.json()["Status"])
        basket = Order.objects.get(user=user, state="basket")
        self.assertEqual(basket.ordered_items.count(), 2)

        contact_response = self.client.post(
            "/api/v1/user/contact",
            {
                "city": "Комсомольск-на-Амуре",
                "street": "Ленина",
                "house": "1",
                "phone": "+79990000000",
            },
            format="json",
        )
        self.assertTrue(contact_response.json()["Status"])
        contact = Contact.objects.get(user=user)

        response = self.client.post(
            "/api/v1/order",
            {"id": basket.id, "contact": contact.id},
            format="json",
        )
        self.assertTrue(response.json()["Status"])
        basket.refresh_from_db()
        self.assertEqual(basket.state, "new")
        self.assertEqual(basket.contact_id, contact.id)
        self.assertEqual(len(mail.outbox), 3)
        self.assertEqual(mail.outbox[1].to, [self.email])
        self.assertEqual(mail.outbox[2].to, ["admin@example.com"])
        self.assertIn("Телефон 1", mail.outbox[2].body)

        response = self.client.get("/api/v1/order")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)
        self.assertEqual(len(response.json()[0]["ordered_items"]), 2)

    @patch("backend.views.get")
    def test_supplier_api_uses_shared_catalog_importer(self, mocked_get):
        supplier = User.objects.create_user(
            email="supplier@example.com",
            password=self.password,
            username="supplier",
            type="shop",
            is_active=True,
        )
        catalog_yaml = """
shop: Тестовый поставщик
categories:
  - id: 91001
    name: Тестовая категория

goods:
  - id: 91002
    category: 91001
    model: demo-model
    name: Тестовый товар
    price: 100
    price_rrc: 120
    quantity: 5
    parameters:
      Цвет: синий
"""
        response_mock = Mock()
        response_mock.content = catalog_yaml.encode("utf-8")
        mocked_get.return_value = response_mock

        self.client.force_authenticate(user=supplier)
        response = self.client.post(
            "/api/v1/partner/update",
            {"url": "https://supplier.example/catalog.yaml"},
            format="json",
        )
        self.assertTrue(response.json()["Status"], response.content)
        self.assertEqual(ProductInfo.objects.filter(shop__name="Тестовый поставщик").count(), 1)
        self.assertEqual(
            ProductInfo.objects.get(shop__name="Тестовый поставщик").product_parameters.count(),
            1,
        )

        # Повторная загрузка обновляет предложение, а не создаёт копию.
        repeated_response = self.client.post(
            "/api/v1/partner/update",
            {"url": "https://supplier.example/catalog.yaml"},
            format="json",
        )
        self.assertTrue(repeated_response.json()["Status"], repeated_response.content)
        self.assertEqual(ProductInfo.objects.filter(shop__name="Тестовый поставщик").count(), 1)


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class AdminPanelTests(TestCase):
    def test_staff_can_open_order_and_catalog_admin_pages(self):
        admin_user = User.objects.create_superuser(
            email="admin@example.com",
            password="A-Strong-Password-938!",
        )
        self.client.force_login(admin_user)

        # Проверяем, что основные разделы админки открываются для администратора.
        admin_pages = (
            "admin:backend_order_changelist",
            "admin:backend_order_add",
            "admin:backend_productinfo_changelist",
            "admin:backend_shop_changelist",
            "admin:backend_category_changelist",
        )
        for page_name in admin_pages:
            with self.subTest(page=page_name):
                response = self.client.get(reverse(page_name))
                self.assertEqual(response.status_code, 200)

    @patch("backend.tasks.do_import.delay")
    def test_admin_can_start_catalog_import_task(self, mocked_delay):
        mocked_delay.return_value = Mock(id="test-task-id")
        admin_user = User.objects.create_superuser(
            email="celery-admin@example.com",
            password="A-Strong-Password-938!",
        )
        self.client.force_login(admin_user)

        response = self.client.post(
            reverse("admin:backend_shop_import_catalog"),
            {"filename": "shop1.yaml"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["Status"])
        mocked_delay.assert_called_once()
        self.assertTrue(mocked_delay.call_args.args[0].endswith("data/shop1.yaml"))

    def test_changing_order_status_emails_the_customer(self):
        from django.contrib import admin

        user = User.objects.create_user(
            email="order-owner@example.com",
            password="A-Strong-Password-938!",
            username="order-owner",
            is_active=True,
        )
        contact = Contact.objects.create(
            user=user,
            city="Хабаровск",
            street="Ленина",
            phone="+79990000000",
        )
        order = Order.objects.create(user=user, contact=contact, state="new")
        order.state = "delivered"
        model_admin = admin.site._registry[Order]

        # Письмо должно отправиться после фиксации изменения статуса.
        with self.captureOnCommitCallbacks(execute=True):
            model_admin.save_model(RequestFactory().post("/admin/"), order, form=None, change=True)

        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [user.email])
        self.assertIn("Доставлен", mail.outbox[0].body)