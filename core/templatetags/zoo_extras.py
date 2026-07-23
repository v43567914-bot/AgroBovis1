from django import template

register = template.Library()


@register.simple_tag(takes_context=True)
def querystring(context, **kwargs):
    """Возвращает текущую query string с переопределёнными параметрами.

    Используется в пагинации, чтобы при переходе между страницами
    сохранялись существующие GET-фильтры (поиск, даты и т.п.).
    """
    request = context.get("request")
    params = request.GET.copy() if request else {}
    for key, value in kwargs.items():
        params[key] = value
    return params.urlencode()


@register.filter
def get_item(dictionary, key):
    """Доступ к элементу словаря по ключу в шаблоне: {{ mydict|get_item:key }}."""
    if not dictionary:
        return None
    try:
        return dictionary.get(key)
    except (AttributeError, TypeError):
        return None
