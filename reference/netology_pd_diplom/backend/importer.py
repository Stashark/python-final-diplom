# Загрузка каталога поставщика из YAML-файла в базу данных.

from pathlib import Path

import yaml
from django.db import transaction

from backend.models import (
    Category,
    Parameter,
    Product,
    ProductInfo,
    ProductParameter,
    Shop,
)


class CatalogImportError(ValueError):
    # Ошибка структуры или содержимого файла каталога.


def load_catalog(path):
    # Читает YAML-файл и возвращает его содержимое в виде словаря.
    try:
        with Path(path).open(encoding="utf-8") as catalog_file:
            data = yaml.safe_load(catalog_file)
    except (OSError, yaml.YAMLError) as error:
        raise CatalogImportError(f"Не удалось прочитать каталог: {error}") from error

    if not isinstance(data, dict):
        raise CatalogImportError("Корневое значение YAML должно быть словарём.")
    if not isinstance(data.get("shop"), str) or not data["shop"].strip():
        raise CatalogImportError("В каталоге должно быть указано непустое название магазина.")
    for key in ("categories", "goods"):
        if not isinstance(data.get(key), list):
            raise CatalogImportError(f"Поле «{key}» должно содержать список.")
    return data


def import_catalog(path):
    # Импортирует каталог целиком в одной транзакции и возвращает статистику.
    data = load_catalog(path)
    categories_data = data["categories"]
    goods_data = data["goods"]

    category_ids = {item.get("id") for item in categories_data if isinstance(item, dict)}
    if len(category_ids) != len(categories_data) or None in category_ids:
        raise CatalogImportError("Каждая категория должна быть словарём с уникальным id.")
    for item in goods_data:
        if not isinstance(item, dict):
            raise CatalogImportError("Каждый товар должен быть словарём.")
        required = ("id", "category", "name", "price", "price_rrc", "quantity")
        if any(key not in item for key in required):
            raise CatalogImportError("В товаре отсутствует одно из обязательных полей.")
        if item["category"] not in category_ids:
            raise CatalogImportError(f"Для товара «{item['name']}» не найдена категория.")
        if not isinstance(item.get("parameters", {}), dict):
            raise CatalogImportError(f"Параметры товара «{item['name']}» должны быть словарём.")

    with transaction.atomic():
        shop, _ = Shop.objects.get_or_create(name=data["shop"].strip())
        categories = {}
        for item in categories_data:
            category, _ = Category.objects.get_or_create(
                id=item["id"], defaults={"name": item["name"]}
            )
            if category.name != item["name"]:
                category.name = item["name"]
                category.save(update_fields=["name"])
            category.shops.add(shop)
            categories[item["id"]] = category

        imported = 0
        for item in goods_data:
            product, _ = Product.objects.get_or_create(
                name=item["name"], category=categories[item["category"]]
            )
            product_info, _ = ProductInfo.objects.update_or_create(
                shop=shop,
                external_id=item["id"],
                defaults={
                    "product": product,
                    "model": item.get("model", ""),
                    "quantity": item["quantity"],
                    "price": item["price"],
                    "price_rrc": item["price_rrc"],
                },
            )
            ProductParameter.objects.filter(product_info=product_info).delete()
            for name, value in item.get("parameters", {}).items():
                parameter, _ = Parameter.objects.get_or_create(name=str(name))
                ProductParameter.objects.create(
                    product_info=product_info,
                    parameter=parameter,
                    value=str(value),
                )
            imported += 1

    return {"shop": shop.name, "categories": len(categories), "goods": imported}