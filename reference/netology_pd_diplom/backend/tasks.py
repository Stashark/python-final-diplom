from celery import shared_task
from django.conf import settings
from django.core.mail import EmailMultiAlternatives


@shared_task
def send_email(subject, body, recipients):
    """Отправляет письмо получателям в отдельной фоновой задаче."""
    message = EmailMultiAlternatives(
        subject=subject,
        body=body,
        from_email=settings.EMAIL_HOST_USER,
        to=recipients,
    )
    return message.send()


@shared_task
def do_import(catalog_path):
    """Загружает каталог из файла в фоновой задаче."""
    from backend.importer import import_catalog

    return import_catalog(catalog_path)