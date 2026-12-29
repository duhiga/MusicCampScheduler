//Used by the pages that list periods, locations and group templates.
//Rows with the class "searchable" are filtered by the words in #search, and by every select with the class "list_filter":
//the select's data-filter is the name of the data attribute on the row that has to match it. Clicking a row opens its data-href.
$(document).ready(function () {

    function filterlist() {
        var words = $('#search').val().toUpperCase().split(' ');
        var shown = 0;
        $('.searchable').each(function () {
            var row = $(this);
            var text = String(row.attr('data-search')).toUpperCase();
            var show = words.every(function (word) { return text.indexOf(word) != -1; });
            $('.list_filter').each(function () {
                if ($(this).val() != '' && row.attr('data-' + $(this).data('filter')) != $(this).val()) {
                    show = false;
                }
            });
            row.toggle(show);
            shown += show ? 1 : 0;
        });
        $('#number').text(shown);
        $(document).trigger('listfiltered');
    }

    $('#search').on('input', filterlist);
    $('.list_filter').on('change', filterlist);
    //the browser can fill the filters back in when the user comes back to the page
    filterlist();
    $(window).on('pageshow', filterlist);

    $('.searchable').click(function (e) {
        if (!$(e.target).closest('a, .select_cell').length) {
            window.location = $(this).data('href');
        }
    });

    //cells can have a data-sort for when their text doesn't sort properly, like dates
    //columns with the class "no_sort" on their header can't be sorted
    var headers = {};
    $('.tablesorter th').each(function () {
        if ($(this).hasClass('no_sort')) {
            headers[$(this).index()] = { sorter: false };
        }
    });
    $('.tablesorter').tablesorter({
        headers: headers,
        textExtraction: function (cell) {
            return cell.getAttribute('data-sort') || $(cell).text();
        }
    });
});
