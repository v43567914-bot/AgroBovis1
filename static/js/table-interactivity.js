/**
 * AgroBovis — интерактивность интерфейса
 * Выделение строк таблицы по клику, автофокус поиска по Ctrl+F.
 */

document.addEventListener('DOMContentLoaded', function() {

    // 1. Выделение строки таблицы при клике (как в настольном AgroBovis-клиенте)
    document.querySelectorAll('table tbody tr').forEach(function (row) {
        row.addEventListener('click', function (event) {
            // Клики по ссылкам/кнопкам внутри строки не снимают выделение
            if (event.target.closest('a, button, input, .no-select')) {
                return;
            }
            document.querySelectorAll('table tbody tr.selected').forEach(function (r) {
                r.classList.remove('selected');
            });
            row.classList.add('selected');
        });
    });

    // 2. Автофокус на поиск по Ctrl+F (как в настольном клиенте AgroBovis)
    document.addEventListener('keydown', function (e) {
        if ((e.ctrlKey || e.metaKey) && e.key === 'f') {
            e.preventDefault();
            const searchInput = document.querySelector('.search-input');
            if (searchInput) {
                searchInput.focus();
                searchInput.select();
            }
        }
    });
});
