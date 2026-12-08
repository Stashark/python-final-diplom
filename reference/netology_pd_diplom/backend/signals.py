from typing import Type

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db.models.signals import post_save
from django.dispatch import receiver, Signal
from django_rest_passwordreset.signals import reset_password_token_created

from backend.models import ConfirmEmailToken, Order, User
from backend.tasks import send_email

new_user_registered = Signal()
new_order = Signal()


def queue_email(subject, body, recipients):
    """Ставит отправку письма в фоновую очередь Celery."""
    send_email.delay(subject, body, recipients)


@receiver(reset_password_token_created)
def password_reset_token_created(sender, instance, reset_password_token, **kwargs):
    """Отправляет пользователю письмо с токеном сброса пароля."""
    message = EmailMultiAlternatives(
        subject=f"Сброс пароля для {reset_password_token.user}",
        body=reset_password_token.key,
        from_email=settings.EMAIL_HOST_USER,
        to=[reset_password_token.user.email],
    )
    queue_email(message.subject, message.body, message.to)


@receiver(post_save, sender=User)
def new_user_registered_signal(sender: Type[User], instance: User, created: bool, **kwargs):
    """Отправляет ссылочный токен для подтверждения нового аккаунта."""
    if created and not instance.is_active:
        token, _ = ConfirmEmailToken.objects.get_or_create(user_id=instance.pk)
        message = EmailMultiAlternatives(
            subject=f"Подтверждение электронной почты для {instance.email}",
            body=f"Ваш код подтверждения: {token.key}",
            from_email=settings.EMAIL_HOST_USER,
            to=[instance.email],
        )
        queue_email(message.subject, message.body, message.to)


@receiver(new_order)
def new_order_signal(user_id, order_id, **kwargs):
    """Отправляет покупателю подтверждение заказа и администратору накладную."""
    user = User.objects.get(id=user_id)
    order = Order.objects.get(id=order_id, user=user)
    order_lines = [
        f"{item.product_info.product.name} — {item.quantity} шт. × {item.product_info.price} руб."
        for item in order.ordered_items.select_related("product_info__product")
    ]
    total = sum(
        item.quantity * item.product_info.price
        for item in order.ordered_items.select_related("product_info")
    )
    # Собираем данные заказа один раз для письма покупателю и администраторам.
    invoice = (
        f"Заказ №{order.id}\n"
        f"Покупатель: {user.get_full_name()} ({user.email})\n"
        f"Адрес доставки: {order.contact}\n\n"
        + "\n".join(order_lines)
        + f"\n\nИтого: {total} руб."
    )

    queue_email(
        f"Подтверждение заказа №{order.id}",
        f"Ваш заказ принят.\n\n{invoice}",
        [user.email],
    )

    admin_email = getattr(settings, "ORDER_ADMIN_EMAIL", "").strip()
    if admin_email:
        queue_email(
            f"Накладная по заказу №{order.id}",
            invoice,
            [admin_email],
        )