//The families page. People are dragged between families, and between the leaders and members of a family. The buttons do the same without a mouse.
//familiesUrl is set by the page
$(document).ready(function () {
    var dragged = null;     //the person being dragged: {userid, name, familyid, leader}. familyid is '' if they aren't in a family
    var saving = false;

    function show(message, category) {
        $('#toast').removeClass('success error');
        toast($('<i>').text(message).html(), category);
    }

    function filter(list, search) {
        search = $.trim(search || '').toLowerCase();
        list.children().each(function () {
            this.hidden = String($(this).attr('data-name')).toLowerCase().indexOf(search) < 0;
        });
    }

    //gets the page from the server again, without losing the user's place on it
    function refresh(done) {
        var search = $('#fm-search').val(), scroll = $('.fm-people ul').scrollTop();
        $('#families').load(familiesUrl + ' #families > div', function (response, status) {
            if (status == 'error') {
                location.reload();
                return;
            }
            $('#fm-search').val(search);
            filter($('.fm-people ul'), search);
            $('.fm-people ul').scrollTop(scroll);
            done();
        });
    }

    //makes a change, see changefamilies on the server. If failed is given, it's called with the reason that it didn't work instead of refreshing
    function save(change, message, failed, done) {
        if (saving) { return; }
        saving = true;
        $.ajax({
            type: 'POST',
            url: familiesUrl,
            contentType: 'application/json',
            data: JSON.stringify(change)
        }).always(function (result, status) {
            var problem = status != 'success' ? 'That didn\'t work. Check your connection and try again.' : result.message != 'none' ? result.message : null;
            if (problem && failed) {
                saving = false;
                failed(problem);
                return;
            }
            refresh(function () {
                saving = false;
                show(problem || message, problem ? 'error' : 'success');
                if (!problem && done) { done(); }
            });
        });
    }

    function read(item) {
        return {userid: item.attr('data-userid'), name: item.attr('data-name'), familyid: item.attr('data-familyid'), leader: item[0].hasAttribute('data-leader')};
    }

    //moves someone into a family, out of one, or between its leaders and members
    function assign(person, familyid, leader, familyname, button) {
        var message = !familyid ? person.name + ' was taken out of their family' :
            familyid == 'new' ? 'New family created for ' + person.name :
            leader ? person.name + ' is now a leader of ' + familyname :
            person.familyid == familyid ? person.name + ' is no longer a leader' : person.name + ' was added to ' + familyname;
        save({action: 'assign', userids: [person.userid], familyid: familyid, leader: leader}, message, null, function () {
            //if a button was used it's gone, so put the keyboard on the one that replaced it
            if (!button) { return; }
            $('.fm-card .fm-person').filter(function () { return $(this).attr('data-userid') == person.userid; }).find('.fm-promote').each(function () { this.focus({preventScroll: true}); });
        });
    }

    function candrop(zone) {
        return !!dragged && !(zone.getAttribute('data-familyid') == dragged.familyid && zone.hasAttribute('data-leader') == dragged.leader);
    }

    function enddrag() {
        dragged = null;
        $('#families').removeClass('fm-dragging');
        $('.fm-over').removeClass('fm-over');
    }

    //the contents of #families get replaced, so everything listens on #families itself
    $('#families').on('dragstart', '.fm-person', function (e) {
        if (saving) { return false; }
        dragged = read($(this));
        e.originalEvent.dataTransfer.effectAllowed = 'move';
        e.originalEvent.dataTransfer.setData('text/plain', '');     //Firefox won't drag without this
        //changing the page while the drag is starting cancels it in Chrome
        setTimeout(function () { if (dragged) { $('#families').addClass('fm-dragging'); } });
    }).on('dragend', enddrag).on('dragover', '.fm-zone', function (e) {
        if (candrop(this)) {
            e.preventDefault();     //this is what allows dropping here
            if (!$(this).hasClass('fm-over')) {
                $('.fm-over').removeClass('fm-over');
                $(this).addClass('fm-over');
            }
        }
    }).on('dragleave', '.fm-zone', function (e) {
        if (!this.contains(e.originalEvent.relatedTarget)) { $(this).removeClass('fm-over'); }
    }).on('drop', '.fm-zone', function (e) {
        if (candrop(this)) {
            e.preventDefault();
            var person = dragged;
            enddrag();
            assign(person, this.getAttribute('data-familyid'), this.hasAttribute('data-leader'), $(this).closest('.fm-card').attr('data-name'));
        }
    }).on('click', '.fm-promote', function () {
        var person = read($(this).closest('.fm-person'));
        assign(person, person.familyid, !person.leader, $(this).closest('.fm-card').attr('data-name'), true);
    }).on('click', '.fm-remove', function () {
        assign(read($(this).closest('.fm-person')), '', false);
    }).on('keydown', '.fm-name', function (e) {
        if (e.key == 'Enter') { this.blur(); }
        if (e.key == 'Escape') { this.value = this.defaultValue; this.blur(); }
    }).on('change', '.fm-name', function () {
        var input = this;
        if ($.trim(input.value) == input.defaultValue) { return; }
        save({action: 'rename', familyid: $(input).closest('.fm-card').attr('data-familyid'), name: input.value}, 'Family renamed', function (problem) {
            input.value = input.defaultValue;
            show(problem, 'error');
        });
    }).on('click', '.fm-delete', function () {
        var card = $(this).closest('.fm-card'), people = card.find('.fm-person').length;
        if (!confirm('Delete ' + card.attr('data-name') + '?' + (people ? ' The people in it will stay at camp, but won\'t be in a family.' : ''))) { return; }
        save({action: 'delete', familyid: card.attr('data-familyid')}, 'Family deleted');
    }).on('click', '.fm-new', function () {
        choose(null);
    }).on('click', '.fm-add', function () {
        choose($(this).closest('.fm-card'));
    }).on('input', '#fm-search', function () {
        filter($('.fm-people ul'), this.value);
    });
    filter($('.fm-people ul'), $('#fm-search').val());

    //---------- choosing people for a new family, or to add to one ----------
    var dialog = $('#fm-dialog'), adding = null;     //adding is the family they are being added to, or null for a new one

    function showcount() {
        var count = dialog.find('ul :checked').length;
        dialog.find('.fm-save').text(adding ? 'Add ' + (count == 1 ? '1 person' : count + ' people') : 'Create family' + (count ? ' with ' + (count == 1 ? '1 person' : count + ' people') : ''))
            .prop('disabled', !!adding && !count);
    }

    function choose(card) {
        adding = card ? {familyid: card.attr('data-familyid'), name: card.attr('data-name')} : null;
        $('#fm-dialog-title').text(adding ? 'Add people to ' + adding.name : 'New family');
        dialog.find('.fm-newonly').toggle(!adding);
        $('#fm-dialog-name, #fm-dialog-search').val('');
        dialog.find('.fm-error').text('');
        dialog.find('ul').empty().append(document.importNode($('#fm-choices')[0].content, true));
        //people who are already in this family
        if (adding) { dialog.find('li').filter(function () { return this.getAttribute('data-familyid') == adding.familyid; }).remove(); }
        showcount();
        dialog[0].showModal();
        dialog.find('ul').scrollTop(0);
    }

    dialog.on('input', '#fm-dialog-search', function () {
        filter(dialog.find('ul'), this.value);
    }).on('keydown', '#fm-dialog-search', function (e) {
        if (e.key == 'Enter') { e.preventDefault(); }
    }).on('change', 'ul :checkbox', showcount).on('submit', 'form', function (e) {
        e.preventDefault();
        var userids = dialog.find('ul :checked').map(function () { return this.value; }).get();
        var change = adding ? {action: 'assign', userids: userids, familyid: adding.familyid} : {action: 'create', userids: userids, name: $('#fm-dialog-name').val()};
        dialog.find('.fm-error').text('');
        save(change, adding ? 'Added to ' + adding.name : 'Family created', function (problem) {
            dialog.find('.fm-error').text(problem);
        }, function () {
            dialog[0].close();
        });
    }).on('click', '.fm-close', function () {
        dialog[0].close();
    }).on('click', function (e) {
        if (e.target == this) { this.close(); }     //outside the dialog
    });
});
