//The group editor. The whole group is held in the "state" object below, and the page is redrawn from it after every change.
//Nothing is sent to be saved until the user presses save - autofill only asks the server for suggestions.
(function () {
    'use strict';

    //places with no instrument work like one more instrument that everyone plays
    var NONE = EDITOR.noinstrument;
    var instruments = EDITOR.instruments.concat(NONE);
    var root = document.getElementById('group-editor');
    var $id = function (id) { return document.getElementById(id); };
    var fields = Array.prototype.slice.call(document.querySelectorAll('[data-field]'));

    //fields: the value of every input. seats: for each instrument, an array of chairs holding a userid or null
    //moves: where swaps have put people compared to what's saved in other groups. Holds their new place in another group
    //({groupid, instrumentname}), or null for someone who has been taken out of one
    var state = {fields: {}, seats: {}, moves: {}};
    var people = {};            //everyone we know about, by userid
    var available = {};         //userids of the people who are at camp in the selected period
    var elsewhere = {};         //the saved place in another group for everyone who has one: {groupid, instrumentname}
    var added = {};             //userids seated by the last autofill, to highlight them
    var undostack = [];
    var baseline = '';          //the last saved version of the state
    var active = null;          //the chair being filled: {instrument, index}
    var counting = null;        //the number of chairs being typed in: {instrument, text}
    var maximumchairs = 200;    //stops a slip of the finger from filling the page with chairs
    var drawing = false;
    var redraw = false;         //the board is out of date and is about to be drawn again
    var busy = false;
    var suggested = EDITOR.suggestedperiodid === null ? '' : String(EDITOR.suggestedperiodid);   //a period that was picked for the group but isn't saved
    var leaving = false;
    var optionsrequest = 0;
    var optionskey = '';        //the period and music that the current options are for
    var names = {music: {}, location: {}};
    var playedmusic = {};       //userids of players who played the chosen music in a previous camp
    var playedmusicrequest = 0;
    var playedmusickey = '';
    var smallscreen = window.matchMedia('(max-width: 1100px)');

    //---------- helpers ----------

    //creates an element. Text is always set as text, so names can't inject HTML
    function el(tag, attrs, children) {
        var node = document.createElement(tag);
        Object.keys(attrs || {}).forEach(function (key) {
            if (key === 'text') { node.textContent = attrs[key]; }
            else if (attrs[key] !== null && attrs[key] !== false) { node.setAttribute(key, attrs[key]); }
        });
        (children || []).forEach(function (child) { if (child) { node.appendChild(child); } });
        return node;
    }

    function icon(name) { return el('i', {'class': 'fa fa-' + name, 'aria-hidden': 'true'}); }

    var toasttimer;
    function notify(text, category) {
        var toast = $id('toast');
        toast.textContent = text;
        toast.className = 'show ' + (category || '');
        toast.setAttribute('role', 'status');
        clearTimeout(toasttimer);
        toasttimer = setTimeout(function () { toast.className = ''; }, category === 'error' ? 8000 : 4500);
    }

    function plural(n, word) { return n + ' ' + word + (n === 1 ? '' : 's'); }

    function request(method, url, body) {
        return fetch(url, {
            method: method,
            credentials: 'same-origin',
            headers: {'Content-Type': 'application/json;charset=UTF-8'},
            body: body === undefined ? undefined : JSON.stringify(body)
        }).then(function (response) {
            if (!response.ok) { throw new Error('The server returned an error (' + response.status + ').'); }
            return response.json();
        });
    }

    //---------- reading the state ----------

    function eachseat(fn) {
        instruments.forEach(function (i) {
            state.seats[i].forEach(function (userid, index) { fn(i, index, userid); });
        });
    }

    function findseat(userid) {
        var found = null;
        eachseat(function (i, index, u) { if (u === userid) { found = {instrument: i, index: index}; } });
        return found;
    }

    function totals() {
        var t = {chairs: 0, filled: 0};
        eachseat(function (i, index, u) { t.chairs++; if (u) { t.filled++; } });
        return t;
    }

    //a person's place in another group during this period, taking unsaved swaps into account
    function placeof(userid) {
        return Object.prototype.hasOwnProperty.call(state.moves, userid) ? state.moves[userid] : elsewhere[userid] || null;
    }

    function groupof(userid) {
        var place = placeof(userid);
        return place ? EDITOR.options.groups[place.groupid] || null : null;
    }

    function isfree(userid) { return !!available[userid] && !placeof(userid); }

    function groupname(g) { return g.absent ? 'Absent' : g.name; }

    //the players in another group, taking unsaved swaps into account
    function roster(g) {
        var players = g.players.filter(function (p) {
            var place = placeof(p.userid);
            return place && place.groupid === g.groupid;
        });
        Object.keys(state.moves).forEach(function (u) {
            var place = state.moves[u];
            if (place && place.groupid === g.groupid) { players.push({userid: u, name: people[u].name, instrumentname: place.instrumentname, swapped: true}); }
        });
        return players;
    }

    //the names of the other groups that will change when this one is saved
    function changedgroups() {
        var ids = {};
        Object.keys(state.moves).forEach(function (u) {
            [state.moves[u], elsewhere[u]].forEach(function (place) { if (place) { ids[place.groupid] = true; } });
        });
        return Object.keys(ids).map(function (id) { return EDITOR.options.groups[id] ? groupname(EDITOR.options.groups[id]) : 'another group'; });
    }

    //can someone in another group trade places with someone in this one? Both have to play the other's instrument
    function canswap(outsider, insider) {
        var place = placeof(outsider), g = groupof(outsider), seat = findseat(insider);
        return !!(place && g && !g.absent && seat && !findseat(outsider) && isfree(insider) && plays(outsider, seat.instrument) && plays(insider, place.instrumentname));
    }

    function plays(userid, instrument) { return !!(people[userid] && (instrument === NONE || people[userid].plays[instrument])); }

    //for the ends of sentences
    function on(instrument) { return instrument === NONE ? '' : ' on ' + instrument; }

    //where someone goes if no instrument has been chosen for them
    function defaultinstrument(userid) {
        var social = state.seats[NONE].length && instruments.every(function (i) { return i === NONE || !state.seats[i].length; });
        return social ? NONE : people[userid].main || NONE;
    }

    function emptychairs(instrument) { return state.seats[instrument].filter(function (u) { return !u; }).length; }

    //someone already sitting in a chair can always stay on that instrument, even if it's since been switched off for them
    function canplay(userid, instrument) {
        var seat = findseat(userid);
        return plays(userid, instrument) || (!!seat && seat.instrument === instrument);
    }

    function badge(userid, instrument) {
        var p = people[userid], play = p.plays[instrument];
        if (!instrument || instrument === NONE) { return el('span', {'class': 'ge-badge', title: p.agecategory || 'Player', text: p.agecategory.substring(0, 1) || '?'}); }
        return el('span', {'class': 'ge-badge', title: (p.agecategory || 'Player') + ', level ' + (play ? play.level : 'unknown'),
            text: p.agecategory.substring(0, 1) + (play && play.level !== null ? play.level : '?')});
    }

    //chairs have no order once saved, so sort them before comparing
    function serialise() {
        var seats = {};
        instruments.forEach(function (i) {
            seats[i] = state.seats[i].map(function (u) { return u || ''; }).sort();
        });
        var moves = Object.keys(state.moves).sort().map(function (u) { return [u, state.moves[u]]; });
        return JSON.stringify([state.fields, seats, moves]);
    }

    function isdirty() { return serialise() !== baseline; }

    //mirrors the automatic levels that the server works out from the average level of the players
    function autolevels() {
        var sum = 0, n = 0;
        eachseat(function (i, index, u) {
            var play = u && people[u].plays[i];
            if (play && play.level !== null) { sum += Number(play.level); n++; }
        });
        if (!n) { return null; }
        var average = sum / n;
        return {
            min: average === EDITOR.maximumlevel ? EDITOR.maximumlevel : Math.max(1, Math.ceil(average) - 1),
            max: Math.max(1, Math.ceil(average))
        };
    }

    //---------- changing the state ----------

    //every change goes through here so that it can be undone. draw is optional, for changes that don't affect the whole page
    function change(fn, draw) {
        var before = JSON.stringify(state);
        fn();
        if (JSON.stringify(state) !== before) {
            undostack.push(before);
            if (undostack.length > 100) { undostack.shift(); }
        }
        (draw || render)();
    }

    function undo() {
        if (!undostack.length || busy) { return; }
        state = JSON.parse(undostack.pop());
        $id('toast').className = '';
        added = {};
        active = null;
        counting = null;
        fields.forEach(function (f) { setselect(f, state.fields[f.id]); });
        render();
        refreshoptions();
        refreshmusicplayed();
    }

    function setselect(field, value) {
        value = value === null || value === undefined ? '' : String(value);
        if (field.tagName === 'SELECT' && !Array.prototype.some.call(field.options, function (o) { return o.value === value; })) {
            var name = field.id === 'musicid' ? names.music[value] : field.id === 'locationid' ? names.location[value] : null;
            field.appendChild(el('option', {value: value, text: (name || value) + ' (in use this period)'}));
        }
        field.value = value;
    }

    function setfield(id, value) {
        setselect($id(id), value);
        state.fields[id] = $id(id).value;
    }

    function unseat(userid) {
        var seat = findseat(userid);
        if (seat) { state.seats[seat.instrument][seat.index] = null; }
        delete added[userid];
    }

    //change the number of chairs. Empty chairs are always taken away before anyone loses their place
    function setchairs(instrument, count) {
        var seats = state.seats[instrument];
        while (seats.length < count) { seats.push(null); }
        while (seats.length > count) {
            var empty = seats.lastIndexOf(null);
            seats.splice(empty === -1 ? seats.length - 1 : empty, 1);
        }
    }

    //seat a player. With no index they take the first empty chair, or get a new one if they're all taken.
    //if the chair is taken the two players swap, or the seated player leaves if they can't play the other instrument.
    function seat(userid, instrument, index) {
        var seats = state.seats[instrument], from = findseat(userid);
        if (from && from.instrument === instrument) { return; }
        if (index === null || index === undefined || index >= seats.length) {
            index = seats.indexOf(null);
            if (index === -1) { index = seats.push(null) - 1; }
        }
        var displaced = seats[index];
        if (from) { state.seats[from.instrument][from.index] = displaced && plays(displaced, from.instrument) ? displaced : null; }
        seats[index] = userid;
        delete added[userid];
        if (displaced) { delete added[displaced]; }
    }

    function setplace(userid, place) {
        var saved = elsewhere[userid] || null;
        if (JSON.stringify(saved) === JSON.stringify(place)) { delete state.moves[userid]; }
        else { state.moves[userid] = place; }
    }

    //trade a player in another group for one in this group
    function swap(outsider, insider) {
        if (!canswap(outsider, insider)) { return false; }
        var place = placeof(outsider), g = groupof(outsider), chair = findseat(insider);
        change(function () {
            setplace(outsider, null);
            setplace(insider, {groupid: place.groupid, instrumentname: place.instrumentname});
            state.seats[chair.instrument][chair.index] = outsider;
            delete added[insider];
        });
        notify(people[outsider].name + ' joins this group. ' + people[insider].name + ' takes their place in ' + groupname(g) + on(place.instrumentname) + '. Not saved yet.', 'success');
        return true;
    }

    function applyinstrumentation(counts) {
        instruments.forEach(function (i) { setchairs(i, counts[i] || 0); });
    }

    //---------- drawing the page ----------

    function render() {
        var focused = document.activeElement && document.activeElement.getAttribute('data-key');
        if (active && active.index >= state.seats[active.instrument].length) { active = null; }
        //taking away a text box that's being typed in counts as leaving it, which shouldn't do anything here
        redraw = false;
        drawing = true;
        renderboard();
        drawing = false;
        renderpool();
        renderinfo();
        if (focused) {
            var again = document.querySelector('[data-key="' + focused + '"]');
            if (again) { again.focus({preventScroll: true}); }
        }
    }

    //who changed what and when, newest first. Entries from before the players were recorded don't have a player list
    function renderhistory(history) {
        var list = $id('history');
        list.textContent = '';
        history.forEach(function (entry) {
            var count = 0, players = el('dl');
            (entry.players || []).forEach(function (row) {
                count += row[1].length;
                players.appendChild(el('dt', {text: row[0]}));
                players.appendChild(el('dd', {text: row[1].join(', ')}));
            });
            list.appendChild(el('li', {}, [
                el('div', {'class': 'ge-log-meta', text: [entry.time, entry.user].filter(Boolean).join(' \u00b7 ')})
            ].concat(entry.changes.map(function (line) { return el('div', {text: line}); }), [
                count ? el('details', {}, [el('summary', {text: plural(count, 'player') + ' after this change'}), players]) : null
            ])));
        });
        $id('history_summary').textContent = history.length ? 'Last changed ' + history[0].time + (history[0].user ? ' \u00b7 ' + history[0].user : '') : 'Nothing recorded yet';
    }

    function renderboard() {
        var board = $id('board');
        board.textContent = '';
        var used = instruments.filter(function (i) { return state.seats[i].length; });
        used.forEach(function (i) {
            var seats = state.seats[i];
            var filled = seats.filter(Boolean).length;
            var chairs = seats.map(function (userid, index) {
                var isactive = active && active.instrument === i && active.index === index;
                if (!userid) {
                    return el('div', {'class': 'ge-chair ge-empty' + (isactive ? ' ge-active' : ''), 'data-chair': index}, [
                        el('button', {type: 'button', 'class': 'ge-chair-main', 'data-action': 'pick', 'data-key': i + index,
                            'aria-label': i === NONE ? 'Choose a player' : 'Choose a player for ' + i}, [icon('plus'), el('span', {'class': 'ge-name', text: 'Choose player'})])
                    ]);
                }
                var p = people[userid], away = !isfree(userid), other = groupof(userid);
                var swapped = state.moves[userid] === null && elsewhere[userid] ? EDITOR.options.groups[elsewhere[userid].groupid] : null;
                return el('div', {'class': 'ge-chair' + (isactive ? ' ge-active' : '') + (away ? ' ge-unavailable' : added[userid] ? ' ge-new' : ''),
                    'data-chair': index, 'data-drag': userid, 'data-seated': userid,
                    title: p.name + (away ? ' is not available in this period' : swapped ? ', swapped from ' + groupname(swapped) : '')}, [
                    el('button', {type: 'button', 'class': 'ge-chair-main', 'data-action': 'pick', 'data-key': i + index,
                        'aria-label': p.name + (i === NONE ? '' : ', ' + i) + (away ? ', not available in this period' : '') + (playedmusic[userid] ? ', has played this music before' : '') + '. Change player'}, [
                        badge(userid, i), el('span', {'class': 'ge-name', text: p.name}), 
                        playedmusic[userid] ? el('span', {'class': 'ge-warn ge-music-warn', title: 'Has played this music at a previous camp', text: 'Played before'}) : null,
                        away ? el('span', {'class': 'ge-warn', 'data-group': other ? other.groupid : null, text: 'Busy'}) : null,
                        swapped ? el('span', {'class': 'ge-swapped'}, [icon('exchange-alt')]) : null]),
                    el('button', {type: 'button', 'class': 'ge-icon', 'data-action': 'remove', 'data-user': userid, 'aria-label': 'Remove ' + p.name}, [icon('times')])
                ]);
            });
            board.appendChild(el('section', {'class': 'ge-section', 'data-section': i, 'aria-label': i}, [
                el('div', {'class': 'ge-section-head'}, [
                    el('span', {'class': 'ge-section-name', text: i}),
                    el('button', {type: 'button', 'class': 'ge-icon', 'data-action': 'fewer', 'data-key': i + '-', 'aria-label': 'One fewer ' + i}, [icon('minus')]),
                    counting && counting.instrument === i ?
                        el('input', {type: 'text', inputmode: 'numeric', maxlength: 3, autocomplete: 'off', 'class': 'ge-count-input', value: counting.text, 'data-key': i + '#', 'aria-label': 'Number of places for ' + i}) :
                        el('button', {type: 'button', 'class': 'ge-count', 'data-action': 'count', 'data-key': i + '#', title: 'Type a number',
                            'aria-label': i + ', ' + filled + ' of ' + seats.length + ' filled. Change the number of places', text: filled + '/' + seats.length}),
                    el('button', {type: 'button', 'class': 'ge-icon', 'data-action': 'more', 'data-key': i + '+', 'aria-label': 'One more ' + i}, [icon('plus')])
                ]),
                el('div', {'class': 'ge-chairs'}, chairs)
            ]));
        });
        if (!used.length) {
            board.appendChild(el('div', {'class': 'ge-blank', text: 'No instruments yet. Apply a template, or add instruments one at a time.'}));
        }
        var add = $id('add_instrument');
        add.textContent = '';
        add.appendChild(el('option', {value: '', text: 'Add an instrument'}));
        instruments.forEach(function (i) {
            if (!state.seats[i].length) { add.appendChild(el('option', {value: i, text: i === NONE ? NONE + ' (anyone can join)' : i})); }
        });
    }

    function renderpool() {
        var list = $id('pool_list'), instrument = $id('pool_instrument').value, musical = instrument && instrument !== NONE;
        var search = $id('pool_search').value.trim().toLowerCase();
        var current = active ? state.seats[active.instrument][active.index] : null;
        list.textContent = '';
        $id('pool_title').textContent = active ? (current ? 'Replace ' + people[current].name : 'Choose ' + (active.instrument === NONE ? 'a player' : active.instrument)) : 'Players';

        if (current) {
            list.appendChild(el('button', {type: 'button', 'class': 'ge-player ge-remove', 'data-action': 'remove', 'data-user': current}, [
                icon('times'), el('span', {'class': 'ge-player-text', text: 'Remove ' + people[current].name})]));
        }

        var rows = Object.keys(available).filter(function (u) {
            return u !== current && (!instrument || plays(u, instrument)) && people[u].name.toLowerCase().indexOf(search) !== -1;
        }).map(function (u) {
            var p = people[u];
            var place = placeof(u);
            return {userid: u, person: p, play: p.plays[instrument || p.main], seat: findseat(u), place: place, order: findseat(u) ? 1 : place ? 2 : 0};
        });
        //people who are free come first, then this group, then other groups. Within those, people who have played this music least, then main instruments, then by level
        rows.sort(function (a, b) {
            return a.order - b.order ||
                (musical ? a.person.musiccount - b.person.musiccount || b.play.isprimary - a.play.isprimary || b.play.level - a.play.level : 0) ||
                a.person.name.localeCompare(b.person.name);
        });
        rows.forEach(function (row) {
            var p = row.person, note = [], other = row.place ? groupof(row.userid) : null;
            if (row.place && !row.seat) { note.push(other && other.absent ? 'Away this period' : row.place.instrumentname === NONE ? 'In that group' : 'Playing ' + row.place.instrumentname + ' there'); }
            else if (row.seat) { note.push('In this group' + on(row.seat.instrument)); }
            else if (musical) { note.push(row.play.isprimary ? 'Main instrument' : 'Mainly ' + p.main); }
            else { note.push(Object.keys(p.plays).join(', ') || 'No instruments'); }
            if (p.musiccount) { note.push('played this music ' + plural(p.musiccount, 'time')); }
            if (row.place && !row.seat) {
                list.appendChild(el('div', {'class': 'ge-player ge-elsewhere', 'data-user': row.userid, 'data-action': other && !other.absent ? 'swap' : null,
                    'data-drag': other && !other.absent ? row.userid : null}, [
                    badge(row.userid, instrument || p.main),
                    el('span', {'class': 'ge-player-text'}, [el('span', {'class': 'ge-name', text: p.name}), el('small', {text: note.join(' \u00b7 ')})]),
                    other && !other.absent ? el('button', {type: 'button', 'class': 'ge-tag', 'data-action': 'group', 'data-group': other.groupid, 'data-user': row.userid,
                        'data-key': 'group' + row.userid, 'aria-label': 'About ' + other.name}, [el('span', {'class': 'ge-name', text: other.name})])
                        : el('span', {'class': 'ge-tag', text: other ? 'Absent' : 'Busy'}),
                    other && !other.absent ? el('button', {type: 'button', 'class': 'ge-tag ge-swap', 'data-action': 'swap', 'data-user': row.userid,
                        'data-key': 'swap' + row.userid, title: 'Drag onto a player in this group to swap them', 'aria-label': 'Swap ' + p.name + ' into this group'}, [icon('exchange-alt'), el('span', {text: ' Swap'})]) : null
                ]));
                return;
            }
            list.appendChild(el('button', {type: 'button', 'class': 'ge-player' + (row.seat ? ' ge-seated' : ''), 'data-action': 'choose',
                'data-user': row.userid, 'data-key': 'pool' + row.userid, 'data-drag': row.userid}, [
                badge(row.userid, instrument || p.main),
                el('span', {'class': 'ge-player-text'}, [el('span', {text: p.name}), el('small', {text: note.join(' \u00b7 ')})])
            ]));
        });
        if (!rows.length) {
            list.appendChild(el('div', {'class': 'ge-pool-none', text: search ? 'No matching players.' : 'Nobody at camp' + (musical ? ' plays ' + instrument : '') + ' in this period.'}));
        }
    }

    function selectedtext(id) {
        var select = $id(id);
        return select.value && select.selectedIndex >= 0 ? select.options[select.selectedIndex].text : '';
    }

    function renderinfo() {
        var t = totals(), empty = t.chairs - t.filled, dirty = isdirty(), others = changedgroups();
        $id('status_text').textContent = (t.chairs ? t.filled + ' of ' + t.chairs + ' chairs filled' : 'No chairs yet') + (dirty ? ' \u00b7 not saved' : '') +
            (others.length ? ' \u00b7 saving also changes ' + others.join(', ') : '');
        $id('progress_bar').style.width = (t.chairs ? 100 * t.filled / t.chairs : 0) + '%';
        $id('undo').disabled = busy || !undostack.length;
        //there are no levels or play totals to pick people by when there's no instrument
        $id('autofill').disabled = busy || empty === emptychairs(NONE);
        var suggesting = suggested !== '' && state.fields.periodid === suggested;
        $id('save').disabled = busy || !(dirty || suggesting);
        $id('submit').disabled = busy;

        $id('details_summary').textContent = [selectedtext('periodid') || 'No period', selectedtext('locationid').replace(/ \(holds.*/, '') || 'No location',
            $id('musicid').value ? selectedtext('musicid') : $id('musicwritein').value, state.fields.status].filter(Boolean).join(' \u00b7 ');
        $id('writein_row').hidden = !!$id('musicid').value;
        $id('music_apply_row').hidden = !currentmusic();

        var location = EDITOR.options.locations.filter(function (l) { return String(l.locationid) === state.fields.locationid; })[0];
        $id('location_hint').textContent = location && location.capacity && t.chairs > location.capacity ?
            'Holds ' + location.capacity + ', but this group has ' + plural(t.chairs, 'chair') + '.' : '';
        $id('period_hint').textContent = suggesting ? 'Suggested. Save to schedule the group here.' : '';
        $id('unschedule_row').hidden = EDITOR.started || !(state.fields.periodid || state.fields.locationid);
        var missing = [];
        if (!state.fields.periodid) { missing.push('a period'); }
        if (!state.fields.locationid) { missing.push('a location'); }
        if (empty) { missing.push(plural(empty, 'more player')); }
        $id('status_hint').textContent = state.fields.status === 'Confirmed' && missing.length ? 'Needs ' + missing.join(' and ') + ' to be confirmed.' : '';

        var auto = autolevels();
        $id('minimumlevel').options[0].text = 'Auto' + (auto ? ' (' + auto.min + ')' : '');
        $id('maximumlevel').options[0].text = 'Auto' + (auto ? ' (' + auto.max + ')' : '');
        var social = state.seats[NONE].length;
        $id('level_hint').textContent = social && social === t.chairs ? 'Places without an instrument are filled by hand.' : needslevels() ? 'Set both levels, or seat one player so they can be worked out.' : social ? 'Places without an instrument are filled by hand.' : '';
    }

    function needslevels() {
        return !autolevels() && (state.fields.minimumlevel === '0' || state.fields.maximumlevel === '0');
    }

    function currentmusic() {
        return EDITOR.options.musics.filter(function (m) { return String(m.musicid) === state.fields.musicid; })[0];
    }

    //---------- players, music and locations for the selected period ----------

    function person(p) {
        var known = people[p.userid] || (people[p.userid] = {plays: {}, main: null, musiccount: 0});
        known.name = p.name;
        known.agecategory = p.agecategory;
        if (p.instrumentname === NONE) { return known; }
        if (p.level !== null || !known.plays[p.instrumentname]) {
            known.plays[p.instrumentname] = {level: p.level, isprimary: p.isprimary ? 1 : 0};
        }
        if (p.isprimary || !known.main) { known.main = p.instrumentname; }
        return known;
    }

    function useoptions(options) {
        EDITOR.options = options;
        available = {};
        elsewhere = {};
        options.players.forEach(function (p) {
            available[p.userid] = true;
            if (p.elsewhere) { elsewhere[p.userid] = p.elsewhere; }
            person(p).musiccount = p.musiccount;
        });

        var musicid = $id('musicid');
        musicid.textContent = '';
        musicid.appendChild(el('option', {value: '', text: 'Not in the library (write your own)'}));
        options.musics.forEach(function (m) {
            names.music[m.musicid] = m.name;
            musicid.appendChild(el('option', {value: m.musicid, text: m.name}));
        });
        setselect(musicid, state.fields.musicid);

        var locationid = $id('locationid');
        locationid.textContent = '';
        locationid.appendChild(el('option', {value: '', text: 'Choose a location'}));
        options.locations.forEach(function (l) {
            names.location[l.locationid] = l.name;
            locationid.appendChild(el('option', {value: l.locationid, text: l.name + (l.capacity ? ' (holds ' + l.capacity + ')' : '')}));
        });
        setselect(locationid, state.fields.locationid);
    }

    //when the music changes, highlight anyone in this group who has played it at a previous camp
    function refreshmusicplayed(force) {
        var musicid = state.fields.musicid || '', number = ++playedmusicrequest;
        if (!force && musicid === playedmusickey) { return; }
        if (!musicid) {
            var hadplayed = playedmusickey || Object.keys(playedmusic).length;
            playedmusickey = '';
            playedmusic = {};
            if (hadplayed) { render(); }
            return;
        }
        request('GET', EDITOR.baseurl + 'musicplayers/?musicid=' + encodeURIComponent(musicid)).then(function (data) {
            if (number !== playedmusicrequest) { return; }
            if (data.message !== 'none') { throw new Error(data.message); }
            playedmusickey = musicid;
            playedmusic = {};
            (data.players || []).forEach(function (userid) { playedmusic[userid] = true; });
            render();
        }).catch(function (error) {
            if (number === playedmusicrequest) {
                playedmusickey = '';
                playedmusic = {};
                render();
                notify('Could not check who has already played this music. ' + error.message, 'error');
            }
        });
    }

    function currentkey() { return state.fields.periodid + '/' + state.fields.musicid; }

    //when the period or music changes, find out who and what is available without losing the user's changes
    function refreshoptions(force) {
        var key = currentkey(), number = ++optionsrequest;
        if (key === optionskey && !force) { return; }
        request('GET', EDITOR.baseurl + 'editoroptions/?periodid=' + encodeURIComponent(state.fields.periodid) + '&musicid=' + encodeURIComponent(state.fields.musicid)).then(function (data) {
            if (number !== optionsrequest) { return; }
            if (data.message !== 'none') { throw new Error(data.message); }
            optionskey = key;
            useoptions(data.options);
            render();
            var clashes = 0;
            eachseat(function (i, index, u) { if (u && !isfree(u)) { clashes++; } });
            if (clashes && state.fields.periodid) { notify(plural(clashes, 'player') + (clashes === 1 ? ' is' : ' are') + ' not available in this period. Replace or remove them before saving.', 'error'); }
        }).catch(function (error) {
            if (number === optionsrequest) { notify('Could not check who is available in this period. ' + error.message, 'error'); }
        });
    }

    //---------- autofill and saving ----------

    function buildrequest() {
        var body = {objects: []};
        Object.keys(state.fields).forEach(function (key) { body[key] = state.fields[key]; });
        instruments.forEach(function (i) { body[i === NONE ? 'noinstrument' : i] = state.seats[i].length; });
        eachseat(function (i, index, u) { if (u) { body.objects.push({userid: u, instrumentname: i}); } });
        body.moves = Object.keys(state.moves).map(function (u) { return {userid: u, from: elsewhere[u] || null, to: state.moves[u]}; });
        return body;
    }

    function setbusy(value) {
        busy = value;
        renderinfo();
    }

    function checkfield(id, message) {
        var valid = $id(id).value.trim() !== '';
        $id(id).classList.toggle('ge-invalid', !valid);
        if (!valid) {
            if ($id('details').contains($id(id))) { $id('details').open = true; }
            $id(id).focus();
            notify(message, 'error');
        }
        return valid;
    }

    function autofill() {
        if (busy || !checkfield('periodid', 'Choose a period before autofilling.')) { return; }
        if (needslevels()) {
            document.querySelector('.ge-autofill').scrollIntoView({block: 'center'});
            $id(state.fields.minimumlevel === '0' ? 'minimumlevel' : 'maximumlevel').focus();
            notify('Set both levels, or seat one player so the levels can be worked out.', 'error');
            return;
        }
        var body = buildrequest();
        body.primary_only = $id('primary_only').checked ? 1 : 0;
        setbusy(true);
        request('POST', EDITOR.baseurl + 'autofill/', body).then(function (data) {
            if (data.message !== 'none') { throw new Error(data.message); }
            added = {};
            active = null;
            var count = 0;
            change(function () {
                data.players.forEach(function (p) {
                    //the user may have kept editing while we waited, so only fill chairs that are still empty
                    var index = state.seats[p.instrumentname].indexOf(null);
                    if (index === -1 || findseat(p.userid) || !people[p.userid] || !isfree(p.userid)) { return; }
                    state.seats[p.instrumentname][index] = p.userid;
                    added[p.userid] = true;
                    count++;
                });
            });
            var short = instruments.filter(function (i) { return i !== NONE && emptychairs(i); });
            notify((count ? 'Added ' + plural(count, 'player') + '. ' : '') +
                (short.length ? 'Nobody else free for ' + short.join(', ') + ' at levels ' + data.minlevel + ' to ' + data.maxlevel + '.' : emptychairs(NONE) ? 'Fill the places without an instrument by hand.' : 'Every chair is filled.') +
                (count ? ' Not saved yet.' : ''), count ? 'success' : '');
        }).catch(function (error) {
            notify('Autofill didn\'t run. ' + error.message, 'error');
        }).then(function () { setbusy(false); });
    }

    function go(url) {
        leaving = true;
        window.location = url;
    }

    function save(submittype) {
        if (busy || !checkfield('groupname', 'Give the group a name before saving.')) { return; }
        if (state.fields.status === 'Confirmed' && !checkfield('periodid', 'A confirmed group needs a period.')) { return; }
        if (state.fields.status === 'Confirmed' && !checkfield('locationid', 'A confirmed group needs a location.')) { return; }
        var body = buildrequest(), others = changedgroups();
        body.submittype = submittype;
        //the server refuses to save if someone else has saved the group since this version
        body.version = EDITOR.version;
        setbusy(true);
        request('POST', EDITOR.baseurl + 'edit/', body).then(function (data) {
            if (!data.saved) { throw new Error(data.message); }
            EDITOR.version = data.version;
            if (others.length) {
                //the swaps are now part of the other groups, so start again from there. Earlier changes can't be undone past this point
                Object.keys(state.moves).forEach(function (u) {
                    if (state.moves[u]) { elsewhere[u] = state.moves[u]; }
                    else { delete elsewhere[u]; }
                });
                state.moves = {};
                undostack = [];
            }
            baseline = serialise();
            suggested = '';
            if (data.message !== 'none') {
                //saved, but the server had to change something
                if (EDITOR.isnew) { alert(data.message); go(data.url); return; }
                var parts = JSON.parse(baseline);
                parts[0].status = data.status;
                baseline = JSON.stringify(parts);
                setfield('status', data.status);
                notify(data.message, 'error');
            }
            else if (data.url !== 'none') { go(data.url); return; }
            else { notify('Changes saved' + (others.length ? ', including ' + others.join(' and ') : '') + '.' + (state.fields.periodid ? '' : ' This group isn\'t scheduled in a period.'), 'success'); }
            added = {};
            renderhistory(data.history);
            if ($id('version')) { $id('version').textContent = data.version; }
            busy = false;
            render();
            if (others.length) { refreshoptions(true); }
        }).catch(function (error) {
            notify('Not saved. ' + error.message, 'error');
            setbusy(false);
        });
    }

    function deletegroup() {
        if (busy || !confirm('Delete this group? This can\'t be undone.')) { return; }
        setbusy(true);
        request('DELETE', EDITOR.baseurl + 'edit/').then(function (data) {
            if (data.url === 'none') { throw new Error(data.message); }
            go(data.url);
        }).catch(function (error) {
            notify('Not deleted. ' + error.message, 'error');
            setbusy(false);
        });
    }

    //---------- choosing players by tapping ----------

    function openpool(instrument, index) {
        active = {instrument: instrument, index: index};
        $id('pool_instrument').value = instrument;
        $id('pool_search').value = '';
        render();
        $id('pool_list').scrollTop = 0;
        root.classList.add('ge-pool-open');
    }

    function closepool() {
        var from = active;
        active = null;
        root.classList.remove('ge-pool-open');
        render();
        if (from && smallscreen.matches) {
            var chair = document.querySelector('[data-key="' + from.instrument + from.index + '"]');
            if (chair) { chair.focus({preventScroll: true}); }
        }
    }

    function choose(userid) {
        var target = active, instrument = target ? target.instrument : $id('pool_instrument').value || defaultinstrument(userid);
        if (!canplay(userid, instrument)) { instrument = defaultinstrument(userid); target = null; }
        var from = findseat(userid);
        if (from && from.instrument === instrument) {
            notify(people[userid].name + ' is already in this group' + on(instrument) + '.');
            return;
        }
        change(function () { seat(userid, instrument, target ? target.index : null); });
        if (smallscreen.matches) { closepool(); return; }
        //on a wide screen, move on to the next empty chair of the same instrument
        var next = target ? state.seats[instrument].indexOf(null) : -1;
        active = next === -1 ? null : {instrument: instrument, index: next};
        render();
    }

    //---------- other groups: details and swapping ----------

    function groupdetails(g) {
        var players = roster(g);
        var parts = [el('b', {'class': 'ge-info-title', text: groupname(g)}),
            el('div', {text: g.music || 'No music chosen'}),
            el('div', {'class': 'ge-info-meta', text: [g.location && g.location !== 'None' ? g.location : '', g.status].filter(Boolean).join(' \u00b7 ')})];
        var list = el('dl');
        instruments.forEach(function (i) {
            var names = players.filter(function (p) { return p.instrumentname === i; }).map(function (p) { return p.name + (p.swapped ? ' (swapped in)' : ''); });
            if (names.length) { list.appendChild(el('dt', {text: i})); list.appendChild(el('dd', {text: names.join(', ')})); }
        });
        parts.push(players.length ? list : el('div', {text: 'No players yet'}));
        return parts;
    }

    //with a mouse or keyboard, the details appear beside the group's name
    var hint = $id('group_hint');
    function showhint(target) {
        var g = EDITOR.options.groups[target.getAttribute('data-group')];
        if (!g || drag) { return; }
        hint.textContent = '';
        groupdetails(g).forEach(function (n) { hint.appendChild(n); });
        hint.hidden = false;
        var box = target.getBoundingClientRect();
        var top = box.bottom + 6 + hint.offsetHeight > window.innerHeight - 8 ? box.top - hint.offsetHeight - 6 : box.bottom + 6;
        hint.style.top = Math.max(8, top) + 'px';
        hint.style.left = Math.max(8, Math.min(box.left, window.innerWidth - hint.offsetWidth - 8)) + 'px';
    }
    function hidehint() { hint.hidden = true; }

    var dialog = $id('ge_dialog');
    function opendialog(children) {
        hidehint();
        var body = $id('ge_dialog_body');
        body.textContent = '';
        children.forEach(function (n) { if (n) { body.appendChild(n); } });
        if (!dialog.open) { dialog.showModal(); }
    }

    function swapbutton(userid) {
        return el('button', {type: 'button', 'class': 'ge-btn ge-primary', 'data-action': 'swap', 'data-user': userid}, [icon('exchange-alt'), el('span', {text: ' Swap ' + people[userid].name + ' into this group'})]);
    }

    //swap with the chair being filled if there is one, and otherwise ask who to swap with
    function startswap(outsider) {
        var target = active ? state.seats[active.instrument][active.index] : null;
        if (target && canswap(outsider, target)) { finishswap(outsider, target); return; }
        var place = placeof(outsider), choices = [];
        eachseat(function (i, index, u) { if (u && canswap(outsider, u)) { choices.push({userid: u, instrument: i}); } });
        opendialog([
            el('b', {'class': 'ge-info-title', text: 'Swap ' + people[outsider].name + ' with'}),
            el('p', {text: choices.length ? 'They will take ' + people[outsider].name + '\'s place in ' + groupname(groupof(outsider)) + on(place.instrumentname) + '.'
                : whynoswap(outsider)}),
            el('div', {'class': 'ge-dialog-list'}, choices.map(function (c) {
                return el('button', {type: 'button', 'class': 'ge-player', 'data-action': 'swap-with', 'data-user': outsider, 'data-with': c.userid}, [
                    badge(c.userid, c.instrument), el('span', {'class': 'ge-player-text'}, [el('span', {text: people[c.userid].name}), el('small', {text: c.instrument})])]);
            }))
        ]);
    }

    function whynoswap(outsider) {
        return 'Nobody in this group can trade places with ' + people[outsider].name + '. It has to be someone who is free' + (placeof(outsider).instrumentname === NONE ? '' : ' and plays ' + placeof(outsider).instrumentname) +
            ', and whose instrument here ' + people[outsider].name + ' can play.';
    }

    function finishswap(outsider, insider) {
        if (dialog.open) { dialog.close(); }
        active = null;
        root.classList.remove('ge-pool-open');
        swap(outsider, insider);
    }

    var actions = {
        group: function (button) {
            var userid = button.getAttribute('data-user');
            opendialog(groupdetails(EDITOR.options.groups[button.getAttribute('data-group')]).concat(swapbutton(userid)));
        },
        swap: function (button) { startswap(button.getAttribute('data-user')); },
        'swap-with': function (button) { finishswap(button.getAttribute('data-user'), button.getAttribute('data-with')); },
        'close-dialog': function () { dialog.close(); },
        undo: undo,
        autofill: autofill,
        save: function () { save('save'); },
        submit: function () { save('submit'); },
        'delete': deletegroup,
        clear: function () {
            w3_close();
            change(function () {
                added = {};
                instruments.forEach(function (i) { state.seats[i] = state.seats[i].map(function () { return null; }); });
            });
        },
        //take the group out of its period so that it can be scheduled again later
        unschedule: function () {
            change(function () {
                setfield('periodid', '');
                setfield('locationid', '');
                setfield('status', 'Queued');
                state.moves = {};
            });
            refreshoptions();
            notify('Period and location cleared. Save to unschedule the group.');
        },
        'apply-music': function () {
            change(function () { applyinstrumentation(currentmusic().instruments); });
            notify('Chairs now match the music.', 'success');
        },
        'close-pool': closepool,
        pick: function (button) {
            openpool(button.closest('[data-section]').getAttribute('data-section'), Number(button.closest('[data-chair]').getAttribute('data-chair')));
        },
        choose: function (button) { choose(button.getAttribute('data-user')); },
        remove: function (button) {
            change(function () { unseat(button.getAttribute('data-user')); });
            if (smallscreen.matches) { closepool(); }
        },
        count: function (button) {
            var instrument = button.closest('[data-section]').getAttribute('data-section');
            counting = {instrument: instrument, text: String(state.seats[instrument].length)};
            render();
            var input = document.querySelector('.ge-count-input');
            input.focus();
            input.select();
        },
        more: function (button) { resize(button, 1); },
        fewer: function (button) { resize(button, -1); }
    };

    function resize(button, by) {
        var instrument = button.closest('[data-section]').getAttribute('data-section');
        change(function () { setchairs(instrument, state.seats[instrument].length + by); });
    }

    //finish typing the number of chairs. draw is the same as for change
    function endcount(keep, draw) {
        var instrument = counting.instrument, text = counting.text.trim(), before = totals().filled;
        counting = null;
        if (!keep || !/^\d+$/.test(text)) { (draw || render)(); return; }
        var count = Math.min(Number(text), maximumchairs);
        change(function () { setchairs(instrument, count); }, draw);
        var lost = before - totals().filled;
        if (lost) { notify(plural(lost, 'player') + ' removed from the group to make it fit. Use Undo to bring them back.'); }
        else if (count < Number(text)) { notify('The most places you can have is ' + maximumchairs + '.', 'error'); }
    }

    $id('board').addEventListener('input', function (e) {
        if (!counting || !e.target.matches('.ge-count-input')) { return; }
        counting.text = e.target.value;
        //let the user go straight from typing to pressing save
        $id('save').disabled = busy;
    });
    $id('board').addEventListener('keydown', function (e) {
        if (!counting || !e.target.matches('.ge-count-input')) { return; }
        if (e.key === 'Enter' || e.key === 'Escape') {
            e.preventDefault();
            e.stopPropagation();
            endcount(e.key === 'Enter');
        }
    });
    //the number is kept straight away, but the board is only redrawn once any press that caused this has finished.
    //Otherwise the button being pressed would be replaced and the click lost
    var pressing = false;
    function redrawsoon() { setTimeout(function () { if (redraw) { render(); } }, 0); }
    document.addEventListener('pointerdown', function () { pressing = true; }, true);
    ['pointerup', 'pointercancel'].forEach(function (type) {
        document.addEventListener(type, function () {
            pressing = false;
            redrawsoon();
        }, true);
    });
    $id('board').addEventListener('focusout', function (e) {
        if (drawing || !counting || !e.target.matches('.ge-count-input')) { return; }
        redraw = true;
        endcount(true, renderinfo);
        if (!pressing) { redrawsoon(); }
    });

    //---------- dragging ----------
    //Uses pointer events so that one implementation covers mouse, pen and touch. A mouse drag starts as soon as it moves.
    //A touch has to be held first, otherwise it would be impossible to scroll the page.

    var drag = null;
    var suppressclick = false;

    function startdrag() {
        var seat = findseat(drag.userid);
        hidehint();
        drag.started = true;
        drag.swap = !drag.fromseat && !!placeof(drag.userid);
        drag.ghost = el('div', {'class': 'ge-ghost'}, [
            badge(drag.userid, drag.fromseat ? seat.instrument : $id('pool_instrument').value || people[drag.userid].main),
            el('span', {'class': 'ge-name', text: people[drag.userid].name})]);
        document.body.appendChild(drag.ghost);
        document.body.classList.add('ge-dragging');
        if (drag.fromseat) { document.body.classList.add('ge-dragging-seat'); }
        drag.source.classList.add('ge-drag-source');
        Array.prototype.forEach.call(document.querySelectorAll('[data-section]'), function (section) {
            var chairs = section.querySelectorAll('[data-seated]'), possible = false;
            //someone in another group can only be dropped on a player they can trade places with
            Array.prototype.forEach.call(chairs, function (chair) {
                var can = drag.swap && canswap(drag.userid, chair.getAttribute('data-seated'));
                chair.classList.toggle('ge-can-swap', can);
                possible = possible || can;
            });
            section.classList.toggle('ge-can-drop', drag.swap ? possible : canplay(drag.userid, section.getAttribute('data-section')));
        });
        if (drag.touch && navigator.vibrate) { navigator.vibrate(15); }
        movedrag();
        drag.scroller = requestAnimationFrame(autoscroll);
    }

    function movedrag() {
        drag.ghost.style.transform = 'translate(' + (drag.x + 8) + 'px,' + (drag.y - (drag.touch ? 60 : 22)) + 'px)';
        Array.prototype.forEach.call(document.querySelectorAll('.ge-over'), function (n) { n.classList.remove('ge-over'); });
        drag.target = null;
        var under = document.elementFromPoint(drag.x, drag.y);
        if (!under) { return; }
        if (drag.fromseat && under.closest('[data-pool]')) { drag.target = {pool: true}; return; }
        var section = under.closest('[data-section]');
        if (drag.swap) {
            var person = under.closest('.ge-can-swap');
            drag.overboard = !!under.closest('#board');
            if (person) {
                drag.target = {swap: person.getAttribute('data-seated')};
                person.classList.add('ge-over');
            }
            return;
        }
        if (!section || !section.classList.contains('ge-can-drop')) { return; }
        var instrument = section.getAttribute('data-section'), chair = under.closest('[data-chair]'), from = findseat(drag.userid);
        if (from && from.instrument === instrument) { return; }
        drag.target = {instrument: instrument, index: chair ? Number(chair.getAttribute('data-chair')) : null};
        (chair || section).classList.add('ge-over');
    }

    //scroll the page when dragging near the top or bottom of the screen
    function autoscroll() {
        if (!drag || !drag.started) { return; }
        var top = 100, bottom = window.innerHeight - 110;
        var by = drag.y < top ? -Math.min(14, (top - drag.y) / 4) : drag.y > bottom ? Math.min(14, (drag.y - bottom) / 4) : 0;
        if (by) { window.scrollBy(0, by); movedrag(); }
        drag.scroller = requestAnimationFrame(autoscroll);
    }

    function enddrag(drop) {
        if (!drag) { return; }
        var finished = drag;
        drag = null;
        clearTimeout(finished.timer);
        if (!finished.started) { return; }
        cancelAnimationFrame(finished.scroller);
        finished.ghost.remove();
        document.body.classList.remove('ge-dragging', 'ge-dragging-seat');
        suppressclick = true;
        setTimeout(function () { suppressclick = false; }, 50);
        active = null;
        if (finished.swap) {
            render();
            if (drop && finished.target) { swap(finished.userid, finished.target.swap); }
            else if (drop && finished.overboard) {
                var possible = false;
                eachseat(function (i, index, u) { possible = possible || (u && canswap(finished.userid, u)); });
                notify(possible ? 'Drop ' + people[finished.userid].name + ' on one of the outlined players to swap them.' : whynoswap(finished.userid));
            }
            return;
        }
        change(function () {
            if (!drop || !finished.target) { return; }
            if (finished.target.pool) { unseat(finished.userid); }
            else { seat(finished.userid, finished.target.instrument, finished.target.index); }
        });
    }

    document.addEventListener('pointerdown', function (e) {
        var source = e.target.closest('[data-drag]');
        if (!source || e.button !== 0 || !e.isPrimary || e.target.closest('.ge-icon')) { return; }
        var fromseat = source.hasAttribute('data-chair');
        //when the player list covers the board there's nowhere to drag to, so players are tapped instead
        if (!fromseat && smallscreen.matches) { return; }
        drag = {userid: source.getAttribute('data-drag'), source: source, fromseat: fromseat, touch: e.pointerType === 'touch',
            pointer: e.pointerId, x: e.clientX, y: e.clientY, startx: e.clientX, starty: e.clientY, started: false};
        if (drag.touch) { drag.timer = setTimeout(startdrag, 250); }
    });
    document.addEventListener('pointermove', function (e) {
        if (!drag || e.pointerId !== drag.pointer) { return; }
        drag.x = e.clientX;
        drag.y = e.clientY;
        if (drag.started) { movedrag(); return; }
        if (Math.hypot(drag.x - drag.startx, drag.y - drag.starty) > (drag.touch ? 10 : 5)) {
            if (drag.touch) { enddrag(false); }
            else { startdrag(); }
        }
    });
    document.addEventListener('pointerup', function (e) { if (drag && e.pointerId === drag.pointer) { enddrag(true); } });
    document.addEventListener('pointercancel', function (e) { if (drag && e.pointerId === drag.pointer) { enddrag(false); } });
    document.addEventListener('touchmove', function (e) { if (drag && drag.started) { e.preventDefault(); } }, {passive: false});
    document.addEventListener('contextmenu', function (e) { if (drag && drag.touch) { e.preventDefault(); } });
    document.addEventListener('dragstart', function (e) { if (e.target.closest && e.target.closest('[data-drag]')) { e.preventDefault(); } });

    //---------- events ----------

    document.addEventListener('click', function (e) {
        if (suppressclick) { e.preventDefault(); e.stopPropagation(); return; }
        var button = e.target.closest('[data-action]');
        if (button && !button.disabled) { actions[button.getAttribute('data-action')](button); }
    }, true);

    document.addEventListener('keydown', function (e) {
        if (e.key === 'Escape') {
            if (dialog.open) { return; }
            hidehint();
            if (drag) { enddrag(false); }
            else if (active || root.classList.contains('ge-pool-open')) { closepool(); }
        }
        var typing = /^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName);
        if ((e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === 'z' && !typing) { e.preventDefault(); undo(); }
    });

    //hovering only makes sense with a mouse. On a touch screen, tapping the group's name opens the same details in a dialog
    document.addEventListener('pointerover', function (e) {
        var target = e.pointerType === 'mouse' && e.target.closest('[data-group]');
        if (target) { showhint(target); }
        else { hidehint(); }
    });
    document.addEventListener('focusin', function (e) {
        if (e.target.hasAttribute('data-group') && e.target.matches(':focus-visible')) { showhint(e.target); }
        else { hidehint(); }
    });
    document.addEventListener('scroll', hidehint, true);
    dialog.addEventListener('click', function (e) { if (e.target === dialog) { dialog.close(); } });

    fields.forEach(function (field) {
        //let the user go straight from typing to pressing save
        field.addEventListener('input', function () { $id('save').disabled = busy; });
        field.addEventListener('change', function () {
            field.classList.remove('ge-invalid');
            change(function () {
                state.fields[field.id] = field.value;
                //swaps are with groups in the old period, so they no longer apply
                if (field.id === 'periodid') { state.moves = {}; }
                if (field.id === 'musicid' && field.value) { setfield('musicwritein', ''); }
            //this often runs because the user pressed a button on the board while typing. Redrawing the board now would
            //replace that button halfway through the press and lose the click
            }, renderinfo);
            if (field.id === 'periodid' || field.id === 'musicid') { refreshoptions(); }
            if (field.id === 'musicid') { refreshmusicplayed(); }
        });
    });

    $id('add_instrument').addEventListener('change', function () {
        var instrument = this.value;
        if (instrument) { change(function () { setchairs(instrument, 1); }); }
    });

    $id('template').addEventListener('change', function () {
        var template = EDITOR.templates[Number(this.value)], skipped = false;
        if (this.value === '') { return; }
        this.value = '';
        change(function () {
            applyinstrumentation(template.instruments);
            setfield('minimumlevel', template.minimumlevel);
            setfield('maximumlevel', template.maximumlevel);
            if (template.name) { setfield('groupname', template.name); }
            if (template.locationid) {
                if (EDITOR.options.locations.some(function (l) { return l.locationid === template.locationid; })) { setfield('locationid', template.locationid); }
                else { skipped = true; }
            }
        });
        notify('Applied ' + template.name + '.' + (skipped ? ' Its usual location is already in use this period.' : ''), 'success');
    });

    $id('pool_search').addEventListener('input', renderpool);
    $id('pool_instrument').addEventListener('change', function () { active = null; render(); });

    window.addEventListener('beforeunload', function (e) {
        //a text box that's still being typed in hasn't reached the state yet
        var typing = fields.some(function (f) { return f.value !== state.fields[f.id]; });
        if (!leaving && (typing || isdirty())) { e.preventDefault(); e.returnValue = ''; }
    });

    //---------- start ----------

    ['minimumlevel', 'maximumlevel'].forEach(function (id) {
        for (var n = 0; n <= EDITOR.maximumlevel; n++) { $id(id).appendChild(el('option', {value: n, text: n || 'Auto'})); }
        $id(id).value = $id(id).getAttribute('data-value');
    });
    $id('template').appendChild(el('option', {value: '', text: 'Apply a template'}));
    EDITOR.templates.forEach(function (t, index) { $id('template').appendChild(el('option', {value: index, text: t.name})); });
    $id('pool_instrument').appendChild(el('option', {value: '', text: 'All instruments'}));
    instruments.forEach(function (i) {
        $id('pool_instrument').appendChild(el('option', {value: i, text: i === NONE ? NONE + ' (anyone)' : i}));
        state.seats[i] = [];
        setchairs(i, EDITOR.counts[i]);
    });
    state.fields.musicid = EDITOR.musicid === null ? '' : String(EDITOR.musicid);
    state.fields.locationid = EDITOR.locationid === null ? '' : String(EDITOR.locationid);
    names.music[state.fields.musicid] = EDITOR.musicname;
    names.location[state.fields.locationid] = EDITOR.locationname;
    EDITOR.groupplayers.forEach(person);
    useoptions(EDITOR.options);
    fields.forEach(function (f) { state.fields[f.id] = f.value; });
    EDITOR.groupplayers.forEach(function (p) { if (instruments.indexOf(p.instrumentname) !== -1) { seat(p.userid, p.instrumentname); } });
    optionskey = currentkey();
    baseline = serialise();
    renderhistory(EDITOR.history);
    $id('details').open = EDITOR.isnew || !smallscreen.matches;
    render();
    refreshmusicplayed(true);
})();
