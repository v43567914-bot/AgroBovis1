"""Контекстный процессор: текущий раздел для хлебных крошек в шапке."""

URL_LABELS = {
    'dashboard': 'Дашборд',
    'zootechnician': 'Кабинет зоотехника',
    'groups': 'Группы животных',
    'breeding': 'Воспроизводство',
    'calves': 'Телята и приплод',
    'health': 'Здоровье и вакцинации',
    'milk_yields': 'Индивидуальные удои',
    'tasks': 'Задания',
    'reports': 'Отчёты',
    'feeding_tasks': 'Задания',
    'recipes': 'Рецепты',
    'schedule': 'Расписание',
    'plans': 'Планы',
    'feeding': 'Кормление',
    'feeding_setup': 'Рационы и планы',
    'feeding_log': 'Учёт кормления',
    'feed_consumption': 'Расход корма',
    'veterinary': 'Ветеринария',
    'finance': 'Финансы',
    'supplies': 'Склад ТМЦ',
    'global_search': 'Результаты поиска',
}


def breadcrumb(request):
    name = getattr(getattr(request, 'resolver_match', None), 'url_name', None)
    label = URL_LABELS.get(name)
    return {'current_section': label or 'Раздел'}
