//The duties page: signing up with the buttons, and moving to another duty by dragging. Admins and duty managers can do the same for anyone,
//and family leaders for their family.
//Where it says admins below, that includes duty managers.
//dutiesUrl, dutiesAdmin and dutiesLeading are set by the page. dutiesLeading is for family leaders who aren't admins
$(document).ready(function () {
    var dragged = null;     //what is being dragged: {duty, userid}. There's no duty if it came from the list of people, and only admins and family leaders have a userid
    var saving = false;

    function show(message, category) {
        $('#toast').removeClass('success error');
        toast($('<i>').text(message).html(), category);
    }

    //hides the people who don't match the search. If there's a panel, its checkboxes choose the ages to show, and can leave out everyone who has enough duties.
    //An admin's own family is shown whatever their age. Family leaders don't have any checkboxes
    function filter(list, search, panel) {
        var short = !!panel && panel.find('.du-short').prop('checked');
        var ages = panel && panel.find('.du-age').length ? panel.find('.du-age:checked').map(function () { return this.value; }).get() : null;
        search = $.trim(search || '').toLowerCase();
        list.children().each(function () {
            this.hidden = String($(this).data('name')).toLowerCase().indexOf(search) < 0 || short && !this.hasAttribute('data-short') ||
                !!ages && !this.hasAttribute('data-always') && $.inArray(this.getAttribute('data-age'), ages) < 0;
        });
    }

    function filterpeople() {
        filter($('.du-people ul'), $('#du-search').val(), $('.du-people'));
    }

    //gets the duties from the server again, without losing the user's place on the page
    function refresh(done) {
        var pastopen = $('#du-past').prop('open');
        var search = $('#du-search').val(), scroll = $('.du-people ul').scrollTop();
        var checked = $('.du-people :checkbox').map(function () { return this.checked; }).get();
        $('#duties').load(dutiesUrl + ' #duties > div', function (response, status) {
            if (status == 'error') {
                location.reload();
                return;
            }
            $('#du-past').prop('open', pastopen);
            $('#du-search').val(search);
            $('.du-people :checkbox').each(function (i) { this.checked = checked[i]; });
            filterpeople();
            $('.du-people ul').scrollTop(scroll);
            done();
        });
    }

    //change has the ids of the duties to add and remove, and a userid if it's for someone else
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

    //adds or changes a duty, for admins. If it doesn't work then failed is called with the reason, and nothing is refreshed so that they can fix it
    function saveduty(duty, message, failed, done) {
        if (saving) { return; }
        saving = true;
        $.ajax({
            type: 'POST',
            url: dutiesUrl,
            contentType: 'application/json',
            data: JSON.stringify({duty: duty})
        }).always(function (result, status) {
            if (status != 'success') {
                saving = false;
                failed(result.responseJSON ? result.responseJSON.message : 'That didn\'t work. Check your connection and try again.');
                return;
            }
            refresh(function () {
                saving = false;
                show(message, 'success');
                done($('.du-card[data-dutyid=' + result.dutyid + ']'));
            });
        });
    }

    //deletes a duty and takes everyone off it, for admins
    function deleteduty(card) {
        var people = card.find('.du-signedup li:not(.du-none)').length;
        if (saving || !confirm('Delete ' + card.data('label') + '?' + (people ? ' ' + (people == 1 ? '1 person is' : people + ' people are') + ' signed up, and will be taken off it.' : '') + ' This can\'t be undone.')) { return; }
        saving = true;
        $('.du-card button').prop('disabled', true);
        $.ajax({
            type: 'POST',
            url: dutiesUrl,
            contentType: 'application/json',
            data: JSON.stringify({'delete': card.data('dutyid')})
        }).always(function (result, status) {
            var problem = status == 'success' ? null : result.responseJSON ? result.responseJSON.message : 'That didn\'t work. Check your connection and try again.';
            refresh(function () {
                saving = false;
                show(problem || 'Duty deleted', problem ? 'error' : 'success');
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
        if ($(target).is('.du-hidden, .du-everyone')) { return false; }
        if (dutiesAdmin) { return !has(target, dragged.userid); }
        return dutiesLeading ? problem(target, dragged.userid) === null : target.hasAttribute('data-open');
    }

    //for family leaders, the reason that someone in their family can't sign up for this duty, or null if they can
    function problem(card, userid) {
        return ($(card).data('family') || {})[userid];
    }

    function enddrag() {
        dragged = null;
        $('#duties').removeClass('du-dragging');
        $('.du-over').removeClass('du-over');
        $('.du-has').removeClass('du-has');
        $('.du-can').removeClass('du-can');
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
    }).on('click', '.du-new', function () {
        edit(null);
    }).on('click', '.du-edit', function () {
        edit($(this).closest('.du-card'));
    }).on('click', '.du-delete', function () {
        deleteduty($(this).closest('.du-card'));
    }).on('input change', '#du-search, .du-people :checkbox', filterpeople).on('dragstart', '.du-me, .du-person', function (e) {
        if (saving) { return false; }
        dragged = {duty: $(this).data('dutyid'), userid: $(this).data('userid')};
        e.originalEvent.dataTransfer.effectAllowed = 'move';
        e.originalEvent.dataTransfer.setData('text/plain', '');     //Firefox won't drag without this
        //changing the page while the drag is starting cancels it in Chrome
        setTimeout(function () {
            if (dragged) {
                $('#duties').addClass('du-dragging');
                if (dutiesAdmin) { $('.du-card').filter(function () { return has(this, dragged.userid); }).addClass('du-has'); }
                else { $('.du-card').filter(function () { return candrop(this); }).addClass('du-can'); }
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

    filterpeople();

    //---------- choosing someone to add, for admins and family leaders without a mouse or with a small screen ----------
    var dialog = $('#du-dialog');

    function choose(card) {
        $('#du-dialog-title').text('Add someone to ' + card.data('label'));
        $('#du-dialog-search').val('');
        dialog.find('ul').empty().append($('.du-people li').map(function () {
            var person = $(this);
            var reason = dutiesLeading ? problem(card, person.data('userid')) : null;
            var button = $('<button type="button">').append($('<span>').text(person.children('span').text()), $('<small>').text(reason || person.children('small').text()));
            button.prop('disabled', dutiesLeading ? reason !== null : has(card, person.data('userid'))).click(function () {
                dialog[0].close();
                save({add: card.data('dutyid'), userid: person.data('userid')}, person.data('name') + ' was added');
            });
            return $('<li>').attr('data-name', person.data('name')).append(button)[0];
        }).get());
        dialog[0].showModal();
    }

    //---------- the list of people, for admins and family leaders with a small screen ----------
    var peopledialog = $('#du-people-dialog');

    function filterpeopledialog() {
        var list = peopledialog.find('ul');
        filter(list, peopledialog.find('input[type=search]').val(), peopledialog);
        peopledialog.find('h2 span').text(list.children(':not([hidden])').length);
    }

    $('#duties').on('click', '.du-showpeople', function () {
        peopledialog.find('input[type=search]').val('');
        peopledialog.find('ul').empty().append($('.du-people li').clone().prop('hidden', false).removeAttr('draggable'));
        filterpeopledialog();
        peopledialog[0].showModal();
        peopledialog.find('ul').scrollTop(0);
    });
    peopledialog.on('input change', 'input', filterpeopledialog).on('click', '.du-close', function () {
        peopledialog[0].close();
    }).on('click', function (e) {
        if (e.target == this) { this.close(); }     //outside the dialog
    });

    //---------- adding or changing a duty, for admins ----------
    var editor = $('#du-editor'), editing = null;     //editing is the id of the duty, or null for a new one

    function showtimes() {
        $('#du-periodtimes').text($('#du-period option:selected').data('times') || '');
    }

    //a duty needs a number of people, unless it's for everyone
    function showpeople() {
        $('#du-people-label').toggle(!$('#du-allcampers').prop('checked'));
    }

    function showtimeboxes() {
        editor.find('.du-times, .du-timeshint').toggle(!$('#du-allday').prop('checked'));
    }

    //adds a box for a task, after the given one or at the end
    function addtask(text, after) {
        var row = $('<li>').append($('<input type="text" aria-label="Task" autocomplete="off">').val(text),
            $('<button type="button" class="du-removetask" aria-label="Remove this task" title="Remove this task">').html('&times;'));
        if (after) { row.insertAfter(after); } else { editor.find('.du-tasklist ul').append(row); }
        return row.find('input');
    }

    function edit(card) {
        var button = card ? card.find('.du-edit') : null;
        editing = card ? card.data('dutyid') : null;
        $('#du-editor-title').text(card ? 'Edit ' + card.data('label') : 'New duty');
        editor.find('.du-newonly').toggle(!card);
        //a new duty starts on the next period, unless they already chose one for the last duty they added
        if (card) {
            $('#du-period').val(button.attr('data-periodid'));
        } else if (!editor.data('chosen')) {
            $('#du-period').val($('#du-period option[data-upcoming]').first().val() || $('#du-period option').last().val());
        } else {
            $('#du-period').val(editor.data('chosen'));
        }
        $('#du-name').val(card ? button.attr('data-name') : '');
        $('#du-editor-description').val(card ? button.attr('data-description') : '');
        editor.find('.du-tasklist ul').empty();
        $.each(card ? JSON.parse(button.attr('data-tasks')) : [], function (i, task) { addtask(task); });
        $('#du-allcampers').prop('checked', !!card && button[0].hasAttribute('data-allcampers'));
        $('#du-allday').prop('checked', !!card && button[0].hasAttribute('data-allday'));
        showtimeboxes();
        $('#du-people-needed').val(card ? button.attr('data-people') : '');
        showpeople();
        $('#du-starttime').val(card ? button.attr('data-starttime') : '');
        $('#du-endtime').val(card ? button.attr('data-endtime') : '');
        editor.find('.du-error').text('');
        showtimes();
        editor[0].showModal();
        $('#du-name').focus();
    }

    editor.on('change', '#du-period', showtimes).on('change', '#du-allcampers', showpeople).on('change', '#du-allday', showtimeboxes).on('click', '.du-addtask', function () {
        addtask('').focus();
    }).on('click', '.du-removetask', function () {
        var row = $(this).closest('li'), next = row.next().add(row.prev()).last().find('input');
        row.remove();
        (next.length ? next : editor.find('.du-addtask')).focus();
    }).on('keydown', '.du-tasklist input', function (e) {
        //Enter starts another task, instead of saving
        if (e.key == 'Enter' && !e.originalEvent.isComposing) {
            e.preventDefault();
            addtask('', $(this).closest('li')).focus();
        }
    }).on('submit', 'form', function (e) {
        e.preventDefault();
        //the browser gives an empty value for a time that is only partly filled in
        var allday = $('#du-allday').prop('checked');
        if (!allday && ($('#du-starttime')[0].validity.badInput || $('#du-endtime')[0].validity.badInput)) {
            editor.find('.du-error').text('Finish entering the times, or leave both empty.');
            return;
        }
        var isnew = editing === null;
        var duty = {name: $('#du-name').val(), description: $('#du-editor-description').val(),
            tasks: editor.find('.du-tasklist input').map(function () { return this.value; }).get(), allcampers: $('#du-allcampers').prop('checked'), allday: allday, starttime: $('#du-starttime').val(), endtime: $('#du-endtime').val()};
        if (!duty.allcampers) { duty.people = $('#du-people-needed').val(); }
        if (isnew) {
            duty.periodid = $('#du-period').val();
        } else {
            duty.dutyid = editing;
        }
        editor.find('.du-error').text('');
        saveduty(duty, isnew ? 'Duty added' : 'Changes saved', function (problem) {
            editor.find('.du-error').text(problem);
        }, function (card) {
            if (isnew) { editor.data('chosen', duty.periodid); }
            editor[0].close();
            card.closest('details').prop('open', true);
            card.find('.du-edit').focus();
        });
    }).on('click', '.du-close', function () {
        editor[0].close();
    });

    dialog.on('click', '.du-close', function () {
        dialog[0].close();
    }).on('click', function (e) {
        if (e.target == this) { this.close(); }     //outside the dialog
    }).on('input', '#du-dialog-search', function () {
        filter(dialog.find('ul'), $(this).val());
    });
});
