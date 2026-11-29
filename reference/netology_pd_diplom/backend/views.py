import json
from rest_framework.request import Request
from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.db import IntegrityError
from django.db.models import Q, Sum, F
from django.http import JsonResponse
from requests import get
from rest_framework.authtoken.models import Token
from rest_framework.generics import ListAPIView
from rest_framework.response import Response
from rest_framework.views import APIView
from yaml import load as load_yaml, Loader

from backend.models import Shop, Category, Product, ProductInfo, Parameter, ProductParameter, Order, OrderItem, \
    Contact, ConfirmEmailToken
from backend.serializers import UserSerializer, CategorySerializer, ShopSerializer, ProductInfoSerializer, \
    OrderItemSerializer, OrderSerializer, ContactSerializer
from backend.signals import new_user_registered, new_order


class RegisterAccount(APIView):
    # Регистрация методом покупателя

    def post(self, request, *args, **kwargs):
        required_fields = {'first_name', 'last_name', 'email', 'password'}
        if not required_fields.issubset(request.data):
            return JsonResponse({
                'Status': False,
                'Errors': 'Не указаны все необходимые аргументы',
            })

        try:
            validate_password(request.data['password'])
        except ValidationError as password_error:
            return JsonResponse({
                'Status': False,
                'Errors': {'password': password_error.messages},
            })

        serializer = UserSerializer(data=request.data)
        if not serializer.is_valid():
            return JsonResponse({'Status': False, 'Errors': serializer.errors})

        user = serializer.save(username=request.data['email'])
        user.set_password(request.data['password'])
        user.save()
        return JsonResponse({'Status': True})


class ConfirmAccount(APIView):
    """
    Класс для подтверждения почтового адреса
    """

    # Регистрация методом POST
    def post(self, request, *args, **kwargs):
        """
                Подтверждает почтовый адрес пользователя.

                Args:
                - request (Request): The Django request object.

                Returns:
                - JsonResponse: The response indicating the status of the operation and any errors.
                """
        # проверяем обязательные аргументы
        if {'email', 'token'}.issubset(request.data):

            token = ConfirmEmailToken.objects.filter(user__email=request.data['email'],
                                                     key=request.data['token']).first()
            if token:
                token.user.is_active = True
                token.user.save()
                token.delete()
                return JsonResponse({'Status': True})
            else:
                return JsonResponse({'Status': False, 'Errors': 'Неправильно указан токен или email'})

        return JsonResponse({'Status': False, 'Errors': 'Не указаны все необходимые аргументы'})


class AccountDetails(APIView):
    """
    A class for managing user account details.

    Methods:
    - get: Retrieve the details of the authenticated user.
    - post: Update the account details of the authenticated user.

    Attributes:
    - None
    """

    # получить данные
    def get(self, request: Request, *args, **kwargs):
        """
               Retrieve the details of the authenticated user.

               Args:
               - request (Request): The Django request object.

               Returns:
               - Response: The response containing the details of the authenticated user.
        """
        if not request.user.is_authenticated:
            return JsonResponse({'Status': False, 'Error': 'Log in required'}, status=403)

        serializer = UserSerializer(request.user)
        return Response(serializer.data)

    # Редактирование методом POST
    def post(self, request, *args, **kwargs):
        """
                Update the account details of the authenticated user.

                Args:
                - request (Request): The Django request object.

                Returns:
                - JsonResponse: The response indicating the status of the operation and any errors.
                """
        if not request.user.is_authenticated:
            return JsonResponse({'Status': False, 'Error': 'Log in required'}, status=403)
        # проверяем обязательные аргументы

        if 'password' in request.data:
            errors = {}
            # проверяем пароль на сложность
            try:
                validate_password(request.data['password'])
            except Exception as password_error:
                error_array = []
                # noinspection PyTypeChecker
                for item in password_error:
                    error_array.append(item)
                return JsonResponse({'Status': False, 'Errors': {'password': error_array}})
            else:
                request.user.set_password(request.data['password'])

        # проверяем остальные данные
        user_serializer = UserSerializer(request.user, data=request.data, partial=True)
        if user_serializer.is_valid():
            user_serializer.save()
            return JsonResponse({'Status': True})
        else:
            return JsonResponse({'Status': False, 'Errors': user_serializer.errors})


class LoginAccount(APIView):
    """
    Класс для авторизации пользователей
    """

    # Авторизация методом POST
    def post(self, request, *args, **kwargs):
        """
                Authenticate a user.

                Args:
                    request (Request): The Django request object.

                Returns:
                    JsonResponse: The response indicating the status of the operation and any errors.
                """
        if {'email', 'password'}.issubset(request.data):
            user = authenticate(request, username=request.data['email'], password=request.data['password'])

            if user is not None:
                if user.is_active:
                    token, _ = Token.objects.get_or_create(user=user)

                    return JsonResponse({'Status': True, 'Token': token.key})

            return JsonResponse({'Status': False, 'Errors': 'Не удалось авторизовать'})

        return JsonResponse({'Status': False, 'Errors': 'Не указаны все необходимые аргументы'})


class CategoryView(ListAPIView):
    """
    Класс для просмотра категорий
    """
    queryset = Category.objects.all()
    serializer_class = CategorySerializer


class ShopView(ListAPIView):
    """
    Класс для просмотра списка магазинов
    """
    queryset = Shop.objects.filter(state=True)
    serializer_class = ShopSerializer


class ProductInfoView(APIView):
    """
        A class for searching products.

        Methods:
        - get: Retrieve the product information based on the specified filters.

        Attributes:
        - None
        """

    def get(self, request: Request, *args, **kwargs):
        """
               Retrieve the product information based on the specified filters.

               Args:
               - request (Request): The Django request object.

               Returns:
               - Response: The response containing the product information.
               """
        query = Q(shop__state=True)
        shop_id = request.query_params.get('shop_id')
        category_id = request.query_params.get('category_id')
        search = request.query_params.get('search', '').strip()

        for parameter_name, value in (('shop_id', shop_id), ('category_id', category_id)):
            if value:
                try:
                    int(value)
                except (TypeError, ValueError):
                    return Response(
                        {'Status': False, 'Errors': f'Параметр {parameter_name} должен быть числом'},
                        status=400,
                    )

        if shop_id:
            query &= Q(shop_id=shop_id)

        if category_id:
            query &= Q(product__category_id=category_id)
            if search:
                query &= (
                        Q(product__name__icontains=search)
                        | Q(model__icontains=search)
                        | Q(product__category__name__icontains=search)
                )

            queryset = ProductInfo.objects.filter(query).select_related(
                'shop', 'product__category'
            ).prefetch_related('product_parameters__parameter').distinct()
        serializer = ProductInfoSerializer(queryset, many=True)
        return Response(serializer.data)
# Добавлен поиск товаров и проверка фильтров каталога


class BasketView(APIView):
    """
    A class for managing the user's shopping basket.

    Methods:
    - get: Retrieve the items in the user's basket.
    - post: Add an item to the user's basket.
    - put: Update the quantity of an item in the user's basket.
    - delete: Remove an item from the user's basket.

    Attributes:
    - None
    """

    # получить корзину
    def get(self, request, *args, **kwargs):
        """
                Retrieve the items in the user's basket.

                Args:
                - request (Request): The Django request object.

                Returns:
                - Response: The response containing the items in the user's basket.
                """
        if not request.user.is_authenticated:
            return JsonResponse({'Status': False, 'Error': 'Log in required'}, status=403)
        basket = Order.objects.filter(
            user_id=request.user.id, state='basket').prefetch_related(
            'ordered_items__product_info__product__category',
            'ordered_items__product_info__product_parameters__parameter').annotate(
            total_sum=Sum(F('ordered_items__quantity') * F('ordered_items__product_info__price'))).distinct()

        serializer = OrderSerializer(basket, many=True)
        return Response(serializer.data)

    # редактировать корзину
    def post(self, request, *args, **kwargs):
        """
               Add an items to the user's basket.

               Args:
               - request (Request): The Django request object.

               Returns:
               - JsonResponse: The response indicating the status of the operation and any errors.
               """
        if not request.user.is_authenticated:
            return JsonResponse({'Status': False, 'Error': 'Log in required'}, status=403)

        items = request.data.get('items')
        if items is None:
            return JsonResponse({'Status': False, 'Errors': 'Не указаны все необходимые аргументы'})

        try:
            items = json.loads(items) if isinstance(items, str) else items
        except (TypeError, ValueError):
            return JsonResponse({'Status': False, 'Errors': 'Неверный формат запроса'})

        if not isinstance(items, list) or not items:
            return JsonResponse({'Status': False, 'Errors': 'Список товаров должен быть непустым'})

        basket, _ = Order.objects.get_or_create(user_id=request.user.id, state='basket')
        objects_created = 0
        for order_item in items:
            if not isinstance(order_item, dict):
                return JsonResponse({'Status': False, 'Errors': 'Каждый товар должен быть объектом'})
            order_item = {**order_item, 'order': basket.id}
            serializer = OrderItemSerializer(data=order_item)
            if not serializer.is_valid():
                return JsonResponse({'Status': False, 'Errors': serializer.errors})
            try:
                serializer.save()
            except IntegrityError as error:
                return JsonResponse({'Status': False, 'Errors': str(error)})
            objects_created += 1

            return JsonResponse({'Status': True, 'Создано объектов': objects_created})

    # удалить товары из корзины
    def delete(self, request, *args, **kwargs):
        """
                Remove  items from the user's basket.

                Args:
                - request (Request): The Django request object.

                Returns:
                - JsonResponse: The response indicating the status of the operation and any errors.
                """
        if not request.user.is_authenticated:
            return JsonResponse({'Status': False, 'Error': 'Log in required'}, status=403)

        items_sting = request.data.get('items')
        if items_sting:
            items_list = items_sting.split(',')
            basket, _ = Order.objects.get_or_create(user_id=request.user.id, state='basket')
            query = Q()
            objects_deleted = False
            for order_item_id in items_list:
                if order_item_id.isdigit():
                    query = query | Q(order_id=basket.id, id=order_item_id)
                    objects_deleted = True

            if objects_deleted:
                deleted_count = OrderItem.objects.filter(query).delete()[0]
                return JsonResponse({'Status': True, 'Удалено объектов': deleted_count})
        return JsonResponse({'Status': False, 'Errors': 'Не указаны все необходимые аргументы'})

    # добавить позиции в корзину
    def put(self, request, *args, **kwargs):
        """
               Update the items in the user's basket.

               Args:
               - request (Request): The Django request object.

               Returns:
               - JsonResponse: The response indicating the status of the operation and any errors.
               """
        if not request.user.is_authenticated:
            return JsonResponse({'Status': False, 'Error': 'Log in required'}, status=403)

        items = request.data.get('items')
        if items is None:
            return JsonResponse({'Status': False, 'Errors': 'Не указаны все необходимые аргументы'})

        try:
            items = json.loads(items) if isinstance(items, str) else items
        except (TypeError, ValueError):
            return JsonResponse({'Status': False, 'Errors': 'Неверный формат запроса'})

        if not isinstance(items, list) or not items:
            return JsonResponse({'Status': False, 'Errors': 'Список товаров должен быть непустым'})

        for item in items:
            if not isinstance(item, dict) or not {'id', 'quantity'}.issubset(item):
                return JsonResponse({'Status': False, 'Errors': 'Укажите id товара и количество'})
            if (
                    isinstance(item['id'], bool)
                    or not str(item['id']).isdigit()
                    or isinstance(item['quantity'], bool)
                    or not str(item['quantity']).isdigit()
                    or int(item['quantity']) < 1
            ):
                return JsonResponse({'Status': False, 'Errors': 'ID и количество должны быть положительными числами'})

        basket = Order.objects.filter(user_id=request.user.id, state='basket').first()
        if basket is None:
            return JsonResponse({'Status': True, 'Обновлено объектов': 0})

        objects_updated = 0
        for item in items:
            objects_updated += OrderItem.objects.filter(
                order=basket,
                id=int(item['id']),
            ).update(quantity=int(item['quantity']))

        return JsonResponse({'Status': True, 'Обновлено объектов': objects_updated})


class PartnerUpdate(APIView):
    """
    A class for updating partner information.

    Methods:
    - post: Update the partner information.

    Attributes:
    - None
    """

    def post(self, request, *args, **kwargs):
        """
                Update the partner price list information.

                Args:
                - request (Request): The Django request object.

                Returns:
                - JsonResponse: The response indicating the status of the operation and any errors.
                """
        if not request.user.is_authenticated:
            return JsonResponse({'Status': False, 'Error': 'Log in required'}, status=403)

        if request.user.type != 'shop':
            return JsonResponse({'Status': False, 'Error': 'Только для магазинов'}, status=403)

        url = request.data.get('url')
        if url:
            validate_url = URLValidator()
            try:
                validate_url(url)
            except ValidationError as e:
                return JsonResponse({'Status': False, 'Error': str(e)})
            else:
                stream = get(url).content

                data = load_yaml(stream, Loader=Loader)

                shop, _ = Shop.objects.get_or_create(name=data['shop'], user_id=request.user.id)
                for category in data['categories']:
                    category_object, _ = Category.objects.get_or_create(id=category['id'], name=category['name'])
                    category_object.shops.add(shop.id)
                    category_object.save()
                ProductInfo.objects.filter(shop_id=shop.id).delete()
                for item in data['goods']:
                    product, _ = Product.objects.get_or_create(name=item['name'], category_id=item['category'])

                    product_info = ProductInfo.objects.create(product_id=product.id,
                                                              external_id=item['id'],
                                                              model=item['model'],
                                                              price=item['price'],
                                                              price_rrc=item['price_rrc'],
                                                              quantity=item['quantity'],
                                                              shop_id=shop.id)
                    for name, value in item['parameters'].items():
                        parameter_object, _ = Parameter.objects.get_or_create(name=name)
                        ProductParameter.objects.create(product_info_id=product_info.id,
                                                        parameter_id=parameter_object.id,
                                                        value=value)

                return JsonResponse({'Status': True})

        return JsonResponse({'Status': False, 'Errors': 'Не указаны все необходимые аргументы'})


class PartnerState(APIView):
    """
       A class for managing partner state.

       Methods:
       - get: Retrieve the state of the partner.

       Attributes:
       - None
       """
    # получить текущий статус
    def get(self, request, *args, **kwargs):
        """
               Retrieve the state of the partner.

               Args:
               - request (Request): The Django request object.

               Returns:
               - Response: The response containing the state of the partner.
               """
        if not request.user.is_authenticated:
            return JsonResponse({'Status': False, 'Error': 'Log in required'}, status=403)

        if request.user.type != 'shop':
            return JsonResponse({'Status': False, 'Error': 'Только для магазинов'}, status=403)

        shop = request.user.shop
        serializer = ShopSerializer(shop)
        return Response(serializer.data)

    # изменить текущий статус
    def post(self, request, *args, **kwargs):
        """
               Update the state of a partner.

               Args:
               - request (Request): The Django request object.

               Returns:
               - JsonResponse: The response indicating the status of the operation and any errors.
               """
        if not request.user.is_authenticated:
            return JsonResponse({'Status': False, 'Error': 'Log in required'}, status=403)

        if request.user.type != 'shop':
            return JsonResponse({'Status': False, 'Error': 'Только для магазинов'}, status=403)
        state = request.data.get('state')
        if state is None:
            return JsonResponse({'Status': False, 'Errors': 'Не указаны все необходимые аргументы'})

        state_values = {
            '1': True,
            'true': True,
            'yes': True,
            'on': True,
            '0': False,
            'false': False,
            'no': False,
            'off': False,
        }
        normalized_state = str(state).strip().lower()
        if normalized_state not in state_values:
            return JsonResponse({'Status': False, 'Errors': 'Некорректное значение статуса'})

        Shop.objects.filter(user_id=request.user.id).update(state=state_values[normalized_state])
        return JsonResponse({'Status': True})


class PartnerOrders(APIView):
    """
    Класс для получения заказов поставщиками
     Methods:
    - get: Retrieve the orders associated with the authenticated partner.

    Attributes:
    - None
    """

    def get(self, request, *args, **kwargs):
        """
               Retrieve the orders associated with the authenticated partner.

               Args:
               - request (Request): The Django request object.

               Returns:
               - Response: The response containing the orders associated with the partner.
               """
        if not request.user.is_authenticated:
            return JsonResponse({'Status': False, 'Error': 'Log in required'}, status=403)

        if request.user.type != 'shop':
            return JsonResponse({'Status': False, 'Error': 'Только для магазинов'}, status=403)

        order = Order.objects.filter(
            ordered_items__product_info__shop__user_id=request.user.id).exclude(state='basket').prefetch_related(
            'ordered_items__product_info__product__category',
            'ordered_items__product_info__product_parameters__parameter').select_related('contact').annotate(
            total_sum=Sum(F('ordered_items__quantity') * F('ordered_items__product_info__price'))).distinct()

        serializer = OrderSerializer(order, many=True)
        return Response(serializer.data)


class ContactView(APIView):
    # Просмотр, создание, изменение и удаление контактов пользователя

    # получить мои контакты
    def get(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return JsonResponse({'Status': False, 'Error': 'Log in required'}, status=403)
        contacts = Contact.objects.filter(user=request.user)
        serializer = ContactSerializer(contacts, many=True)
        return Response(serializer.data)

    # добавить новый контакт
    def post(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return JsonResponse({'Status': False, 'Error': 'Log in required'}, status=403)

        contact_data = request.data.copy()
        contact_data['user'] = request.user.id
        serializer = ContactSerializer(data=contact_data)
        if not serializer.is_valid():
            return JsonResponse({'Status': False, 'Errors': serializer.errors})
        serializer.save()
        return JsonResponse({'Status': True})

    # удалить контакт
    def delete(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return JsonResponse({'Status': False, 'Error': 'Log in required'}, status=403)

        contact_ids = request.data.get('items')
        if isinstance(contact_ids, str):
            contact_ids = contact_ids.split(',')
        if not isinstance(contact_ids, list) or not contact_ids:
            return JsonResponse({'Status': False, 'Errors': 'Не указаны все необходимые аргументы'})

        if any(not str(contact_id).isdigit() for contact_id in contact_ids):
            return JsonResponse({'Status': False, 'Errors': 'ID контактов должны быть числами'})

        deleted_count = Contact.objects.filter(
            user=request.user,
            id__in=[int(contact_id) for contact_id in contact_ids],
        ).delete()[0]
        return JsonResponse({'Status': True, 'Удалено объектов': deleted_count})

    # редактировать контакт
    def put(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return JsonResponse({'Status': False, 'Error': 'Log in required'}, status=403)

        contact_id = request.data.get('id')
        if contact_id is None or not str(contact_id).isdigit():
            return JsonResponse({'Status': False, 'Errors': 'Укажите корректный ID контакта'})

        contact = Contact.objects.filter(id=int(contact_id), user=request.user).first()
        if contact is None:
            return JsonResponse({'Status': False, 'Errors': 'Контакт не найден'})

        contact_data = request.data.copy()
        contact_data['user'] = request.user.id
        serializer = ContactSerializer(contact, data=contact_data, partial=True)
        if not serializer.is_valid():
            return JsonResponse({'Status': False, 'Errors': serializer.errors})

        return JsonResponse({'Status': False, 'Errors': 'Не указаны все необходимые аргументы'})
        serializer.save()
        return JsonResponse({'Status': True})


class OrderView(APIView):

    # получить мои заказы
    def get(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return JsonResponse({'Status': False, 'Error': 'Log in required'}, status=403)
        order = Order.objects.filter(
            user_id=request.user.id).exclude(state='basket').prefetch_related(
            'ordered_items__product_info__product__category',
            'ordered_items__product_info__product_parameters__parameter').select_related('contact').annotate(
            total_sum=Sum(F('ordered_items__quantity') * F('ordered_items__product_info__price'))).distinct()

        serializer = OrderSerializer(order, many=True)
        return Response(serializer.data)

    # разместить заказ из корзины
    def post(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return JsonResponse({'Status': False, 'Error': 'Log in required'}, status=403)

        order_id = request.data.get('id')
        contact_id = request.data.get('contact')
        try:
            order_id = int(order_id)
            contact_id = int(contact_id)
        except (TypeError, ValueError):
            return JsonResponse({'Status': False, 'Errors': 'Укажите корректные ID корзины и контакта'})

        if order_id < 1 or contact_id < 1:
            return JsonResponse({'Status': False, 'Errors': 'ID должны быть положительными числами'})

        basket = Order.objects.filter(
            id=order_id,
            user=request.user,
            state='basket',
        ).first()
        if basket is None:
            return JsonResponse({'Status': False, 'Errors': 'Корзина не найдена'})
        if not basket.ordered_items.exists():
            return JsonResponse({'Status': False, 'Errors': 'Нельзя оформить пустую корзину'})

        contact = Contact.objects.filter(id=contact_id, user=request.user).first()
        if contact is None:
            return JsonResponse({'Status': False, 'Errors': 'Контакт не найден'})

        basket.contact = contact
        basket.state = 'new'
        basket.save(update_fields=['contact', 'state'])
        new_order.send(sender=self.__class__, user_id=request.user.id)
        return JsonResponse({'Status': True})
