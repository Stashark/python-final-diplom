from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from backend.importer import CatalogImportError, import_catalog


class Command(BaseCommand):
    help = "Загружает все YAML-каталоги из папки data проекта."

    def handle(self, *args, **options):
        # Папка data находится в корне репозитория, рядом с reference.
        project_root = Path(__file__).resolve().parents[5]
        catalog_files = sorted((project_root / "data").glob("*.yaml"))

        if not catalog_files:
            raise CommandError(f"В папке {project_root / 'data'} нет YAML-файлов.")

        for catalog_file in catalog_files:
            try:
                result = import_catalog(catalog_file)
            except CatalogImportError as error:
                raise CommandError(f"Ошибка в {catalog_file.name}: {error}") from error
            self.stdout.write(
                self.style.SUCCESS(
                    f"{catalog_file.name}: магазин «{result['shop']}», "
                    f"категорий — {result['categories']}, товаров — {result['goods']}"
                )
            )