//The duties page: signing up with the buttons, and moving to another duty by dragging. Admins can do the same for anyone.
//dutiesUrl and dutiesAdmin are set by the page
$(document).ready(function () {
    var dragged = null;     //what is being dragged: {duty, userid}. There's no duty if it came from the list of people, and only admins have a userid
    var saving = false;

    function show(message, category) {
        $('#toast').removeClass('success error');
        toast($('<i>').text(message).html(), category);
    }

    //hides the people who don't match the search. short leaves out everyone who has enough duties
    function filter(list, search, short) {
        search = $.trim(search || '').toLowerCase();
        list.children().each(function () {
            this.hidden = String($(this).data('name')).toLowerCase().indexOf(search) < 0 || !!short && !this.hasAttribute('data-short');
        });
    }

    function filterpeople() {
        filter($('.du-people ul'), $('#du-search').val(), $('#du-short').prop('checked'));
    }

    //gets the duties from the server again, without losing the user's place on the page
    function refresh(done) {
        var pastopen = $('#du-past').prop('open');
        var search = $('#du-search').val(), short = $('#du-short').prop('checked'), scroll = $('.du-people ul').scrollTop();
        $('#duties').load(dutiesUrl + ' #duties > div', function (response, status) {
            if (status == 'error') {
                location.reload();
                return;
            }
            $('#du-past').prop('open', pastopen);
            $('#du-search').val(search);
            $('#du-short').prop('checked', short);
            filterpeople();
            $('.du-people ul').scrollTop(scroll);
            done();
        });
    }

    //change has the ids of the duties to add and remove, and a userid if an admin is allocating someone
    function save(change, message) {
        if (saving) { return; }
        saving = true;
        $('.du-card button').prop('disabled', true);
        $.ajax({
            type: 'POST',
            url: dutiesUrl,
            contentType: 'application/json',
            data: JSON.stringify(change)
        }).always(function (result, status) {
            var reply = status == 'success' ? null : result.responseJSON;
            if (reply && reply.confirm && confirm(reply.message + ' Allocate them anyway?')) {
                saving = false;
                save($.extend({}, change, {confirmed: true}), message);
                return;
            }
            var problem = status == 'success' ? null : reply ? reply.message : 'That didn\'t work. Check your connection and try again.';
            //refresh even if it didn't work, as the reason is probably that someone else took the place
            refresh(function () {
                saving = false;
                if (!reply || !reply.confirm) { show(problem || message, problem ? 'error' : 'success'); }
                //the button that was used is gone, so put the keyboard on the one that replaced it
                var card = $('.du-card[data-dutyid=' + (change.add || change.remove) + ']');
                var button = card.find(change.userid ? '.du-assign' : '.du-add, .du-remove')[0];
                if (button) { button.focus({preventScroll: true}); }
            });
        });
    }

    function has(card, userid) {
        return $(card).find('li').filter(function () { return $(this).data('userid') == userid; }).length > 0;
    }

    //whether the thing being dragged can be dropped on this duty, or on the list of people
    function candrop(target) {
        if (!dragged) { return false; }
        if ($(target).hasClass('du-people')) { return !!dragged.duty; }
        return dutiesAdmin ? !has(target, dragged.userid) : target.hasAttribute('data-open');
    }

    function enddrag() {
        dragged = null;
        $('#duties').removeClass('du-dragging');
        $('.du-over').removeClass('du-over');
        $('.du-has').removeClass('du-has');
    }

    //the contents of #duties get replaced, so everything listens on #duties itself
    $('#duties').on('click', '.du-add', function () {
        save({add: $(this).data('dutyid')}, 'You\'re signed up');
    }).on('click', '.du-remove', function () {
        save({remove: $(this).data('dutyid')}, 'You\'ve been removed from that duty');
    }).on('click', '.du-take', function () {
        var person = $(this).closest('li');
        save({remove: person.data('dutyid'), userid: person.data('userid')}, $.trim(person.find('span').text()) + ' was taken off that duty');
    }).on('click', '.du-assign', function () {
        choose($(this).closest('.du-card'));
    }).on('input change', '#du-search, #du-short', filterpeople).on('dragstart', '.du-me, .du-person', function (e) {
        if (saving) { return false; }
        dragged = {duty: $(this).data('dutyid'), userid: $(this).data('userid')};
        e.originalEvent.dataTransfer.effectAllowed = 'move';
        e.originalEvent.dataTransfer.setData('text/plain', '');     //Firefox won't drag without this
        //changing the page while the drag is starting cancels it in Chrome
        setTimeout(function () {
            if (dragged) {
                $('#duties').addClass('du-dragging');
                if (dutiesAdmin) { $('.du-card').filter(function () { return has(this, dragged.userid); }).addClass('du-has'); }
            }
        });
    }).on('dragend', enddrag).on('dragover', '.du-card, .du-people', function (e) {
        if (candrop(this)) {
            e.preventDefault();     //this is what allows dropping here
            if (!$(this).hasClass('du-over')) {
                $('.du-over').removeClass('du-over');
                $(this).addClass('du-over');
            }
        }
    }).on('dragleave', '.du-card, .du-people', function (e) {
        if (!this.contains(e.originalEvent.relatedTarget)) { $(this).removeClass('du-over'); }
    }).on('drop', '.du-card, .du-people', function (e) {
        if (candrop(this)) {
            e.preventDefault();
            var change = {add: $(this).data('dutyid'), remove: dragged.duty, userid: dragged.userid};
            enddrag();
            save(change, !change.add ? 'Taken off that duty' : change.remove ? 'Duty moved' : 'Duty allocated');
        }
    });

    //---------- choosing someone to add, for admins without a mouse or with a small screen ----------
    var dialog = $('#du-dialog');

    function choose(card) {
        $('#du-dialog-title').text('Add someone to ' + card.data('label'));
        $('#du-dialog-search').val('');
        dialog.find('ul').empty().append($('.du-people li').map(function () {
            var person = $(this);
            var button = $('<button type="button">').append($('<span>').text(person.children('span').text()), $('<small>').text(person.children('small').text()));
            button.prop('disabled', has(card, person.data('userid'))).click(function () {
                dialog[0].close();
                save({add: card.data('dutyid'), userid: person.data('userid')}, person.data('name') + ' was added');
            });
            return $('<li>').attr('data-name', person.data('name')).append(button)[0];
        }).get());
        dialog[0].showModal();
    }

    dialog.on('click', '.du-close', function () {
        dialog[0].close();
    }).on('click', function (e) {
        if (e.target == this) { this.close(); }     //outside the dialog
    }).on('input', '#du-dialog-search', function () {
        filter(dialog.find('ul'), $(this).val());
    });
});
