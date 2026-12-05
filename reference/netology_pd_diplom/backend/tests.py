from django.core import mail
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from backend.models import Category, ConfirmEmailToken, Contact, Order, Product, ProductInfo, Shop, User


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class CustomerOrderFlowTests(TestCase):
    """Проверяет основной путь покупателя от регистрации до получения заказа."""

    def setUp(self):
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
        self.assertEqual(len(mail.outbox), 2)

        response = self.client.get("/api/v1/order")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)
        self.assertEqual(len(response.json()[0]["ordered_items"]), 2)