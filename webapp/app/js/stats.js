//Draws the stats page. The server sends the sessions, and everything on the page is worked out from them here,
//so changing year or filtering doesn't need to go back to the server.
(function () {
    var data = JSON.parse(document.getElementById('st-data').textContent);
    var content = document.getElementById('st-content');
    var tip = document.getElementById('st-tip');
    var dialog = document.getElementById('st-dialog');
    var firstYear = data.years[0].year;

    //what is being looked at. The dashboard and year are also in the address, so the back button works
    var view = 'you', year = 'all';
    var filter = null;      //{type, value, label}: picks out some of the user's sessions
    var options = { people: 'small', music: 'all', count: 'sessions' };
    var expanded = {};

    var FAMILIES = {
        strings: { label: 'Strings', has: ['Violin', 'Viola', 'Cello', 'Doublebass', 'Harp', 'Guitar'] },
        brass: { label: 'Brass', has: ['Horn', 'Trumpet', 'Trombone', 'Tenorhorn', 'Euphonium', 'Tuba'] },
        woodwind: { label: 'Woodwind', has: ['Piccolo', 'Flute', 'Oboe', 'Coranglais', 'Clarinet', 'Bassclarinet', 'Bassoon', 'Contrabassoon', 'Saxophone', 'Recorder'] },
        other: { label: 'Percussion, piano and conducting', has: [] }
    };
    var INSTRUMENTNAMES = { Doublebass: 'Double bass', Coranglais: 'Cor anglais', Bassclarinet: 'Bass clarinet', Tenorhorn: 'Tenor horn', Windmentor: 'Wind mentor', Stringmentor: 'String mentor' };
    var KINDS = ['Solos', 'Duets', 'Trios', 'Quartets', 'Quintets', 'Sextets', 'Septets', 'Octets', 'Nonets', '10 to 19 players', 'Orchestras and big groups'];

    // ---- helpers ----
    function esc(text) {
        return String(text === null || text === undefined ? '' : text).replace(/[&<>"']/g, function (c) { return '&#' + c.charCodeAt(0) + ';'; });
    }
    function family(instrument) {
        for (var f in FAMILIES) { if (FAMILIES[f].has.indexOf(instrument) >= 0) { return f; } }
        return 'other';
    }
    function instrumentName(i) { return i ? INSTRUMENTNAMES[i] || i : 'No instrument'; }
    function kind(s) { return s.large ? KINDS[10] : s.size >= 10 ? KINDS[9] : KINDS[s.size - 1]; }
    function plural(n, one, many) { return n.toLocaleString() + ' ' + (n === 1 ? one : many || one + 's'); }
    function unique(list) { return list.filter(function (x, i) { return list.indexOf(x) === i; }); }
    function inYear(s) { return year === 'all' || s.year === year; }
    function sum(list) { return list.reduce(function (a, b) { return a + b; }, 0); }
    function workName(w) { return (w.composer ? w.composer + ': ' : '') + w.title; }
    //dates are camp time, whatever time zone the browser is in
    function date(iso, style) {
        return new Date(iso.slice(0, 10) + 'T12:00:00Z').toLocaleDateString('en-AU', Object.assign({ timeZone: 'UTC' }, style || { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' }));
    }
    function time(iso) { return iso.slice(11, 16); }
    //counts things: keys(session) gives a list of keys. Returns [{key, n, years}], most first
    function tally(list, keys, amount) {
        var found = new Map();
        list.forEach(function (s) {
            unique(keys(s)).forEach(function (k) {
                if (!found.has(k)) { found.set(k, { key: k, n: 0, years: [] }); }
                var t = found.get(k);
                t.n += amount ? amount(s) : 1;
                if (t.years.indexOf(s.year) < 0) { t.years.push(s.year); }
            });
        });
        return Array.from(found.values()).sort(function (a, b) { return b.n - a.n || b.years.length - a.years.length; });
    }
    function matches(g) {
        if (!filter) { return true; }
        var v = filter.value;
        return {
            person: function () { return !(options.people === 'small' && g.large) && g.players.some(function (p) { return p[0] === v; }); },
            instrument: function () { return g.instrument === v; },
            composer: function () { return g.composers.indexOf(v) >= 0; },
            work: function () { return g.works.indexOf(v) >= 0; },
            room: function () { return g.room === v; },
            kind: function () { return kind(g) === v; }
        }[filter.type]();
    }

    // ---- pieces of page ----
    function card(title, note, body, size, controls) {
        return '<section class="st-card ' + (size || '') + '"><div class="st-head"><div><h3>' + title + '</h3>' +
            (note ? '<p class="st-note-text">' + note + '</p>' : '') + '</div>' + (controls || '') + '</div>' + body + '</section>';
    }
    function toggle(name, choices) {
        return '<div class="st-toggle no-print" role="group">' + choices.map(function (c) {
            return '<button data-option="' + name + '" data-value="' + c[0] + '" aria-pressed="' + (options[name] === c[0]) + '">' + c[1] + '</button>';
        }).join('') + '</div>';
    }
    function pips(years) {
        var past = data.years.filter(function (y) { return y.groups; });
        return '<span class="st-pips" role="img" aria-label="Played in ' + years.slice().sort().join(', ') + '">' + past.map(function (y) {
            return '<i class="' + (years.indexOf(y.year) >= 0 ? 'on' : '') + '" title="' + y.year + '"></i>';
        }).join('') + '</span>';
    }
    //rows: [{label, sub (html), n, color, filter, value, work, tip}]
    function rank(id, rows, limit, empty) {
        if (!rows.length) { return '<p class="st-note-text">' + (empty || 'Nothing here yet.') + '</p>'; }
        var most = Math.max.apply(null, rows.map(function (r) { return r.n; }));
        var shown = expanded[id] ? rows.slice(0, 100) : rows.slice(0, limit);
        return '<div class="st-rank">' + shown.map(function (r) {
            var action = r.filter ? ' data-filter="' + r.filter + '" data-value="' + esc(r.value) + '" data-label="' + esc(r.label) + '" aria-pressed="' + !!(filter && filter.type === r.filter && filter.value === r.value) + '"'
                : r.work !== undefined ? ' data-work="' + r.work + '"' : '';
            var tag = action ? 'button' : 'div';
            var html = '<' + tag + ' class="st-row"' + action + (r.tip ? ' data-tip="' + esc(r.tip) + '"' : '') + '><span class="name">' + esc(r.label) + (r.sub ? '<small>' + r.sub + '</small>' : '') +
                '</span><span class="track"><i class="fill" style="width:' + 100 * r.n / most + '%;' + (r.color ? 'background:var(--' + r.color + ')' : '') + '"></i></span><span class="num">' + r.n.toLocaleString() + '</span></' + tag + '>';
            return r.button === undefined ? html : '<div class="st-withbutton">' + html + '<span>' + r.button + '</span></div>';
        }).join('') + '</div>' + (rows.length > limit ? '<button class="st-more no-print" data-expand="' + id + '">' +
            (expanded[id] ? 'Show fewer' : rows.length > 100 ? 'Show the top 100' : 'Show all ' + rows.length) + '</button>' : '');
    }
    //columns: [{label, top, tip, parts: [{n, color}]}]
    function columns(cols, slim) {
        var most = Math.max.apply(null, cols.map(function (c) { return sum(c.parts.map(function (p) { return p.n; })); }).concat([1]));
        return '<div class="st-columns' + (slim ? ' slim' : '') + '">' + cols.map(function (c) {
            return '<div data-tip="' + esc(c.tip) + '"><span class="top">' + esc(c.top) + '</span><span class="stack" style="height:' + 84 * sum(c.parts.map(function (p) { return p.n; })) / most + '%">' +
                c.parts.filter(function (p) { return p.n; }).map(function (p) { return '<i style="flex:' + p.n + ';background:' + p.color + '"></i>'; }).join('') + '</span></div>';
        }).join('') + '</div><div class="st-labels' + (slim ? ' slim' : '') + '">' + cols.map(function (c) { return '<span>' + esc(c.label) + '</span>'; }).join('') + '</div>';
    }
    function figures(list) {
        return '<div class="st-figures">' + list.map(function (f) {
            return '<div><b>' + (typeof f[0] === 'number' ? f[0].toLocaleString() : esc(f[0])) + '</b><span>' + f[1] + '</span>' + (f[2] ? '<small>' + f[2] + '</small>' : '') + '</div>';
        }).join('') + '</div>';
    }
    function cover(title, text, figs) {
        return '<section class="st-cover"><div><h2>' + esc(title) + '</h2><p>' + text + '</p>' + (figs && figs.length ? figures(figs) : '') + '</div></section>';
    }
    function familyLegend(families, notes) {
        return '<div class="st-legend">' + Object.keys(FAMILIES).filter(function (f) { return families.indexOf(f) >= 0; }).map(function (f) {
            return '<span><i style="background:var(--' + f + ')"></i>' + FAMILIES[f].label + '</span>';
        }).join('') + (notes ? '<span><svg width="16" height="11" viewBox="0 -250 345 250" aria-hidden="true"><path d="' + MUSICGLYPHS.accentabove.d + '"/></svg> Accent: orchestra or big group</span>' : '') + (notes === 'graces' ? '<span>Small notes: extra sessions squeezed in around a period</span>' : '') + '</div>';
    }

    // ---- the score ----
    //Each camp is a piece of music in 5/8: a bar for each day, and a quaver for each of the five periods. The notes come from harmony.js.
    //It has to add up like real music, so every period without a session is a rest. Beams are grouped 2 + 3, with the break at lunch time.
    var CLEFS = { treble: 3, alto: 2, bass: 1 };     //the line that each clef sits on, counting from the top
    //the instrument that the music is written for. It is the same for every year, so that the clef and key signature are too
    function scoreInstrument() {
        return data.primary || tally(data.groups.filter(function (g) { return g.played; }), function (g) { return [g.instrument]; })[0].key;
    }
    //which of the five periods a session is in. Extra periods, like "Period 2.5", go with the nearest one
    var STARTS = [540, 645, 900, 975, 1170];
    function periodOf(g) {
        var named = /^Period ([1-5])$/.exec(g.period);
        if (named) { return { slot: named[1] - 1, exact: true }; }
        var minutes = +g.start.slice(11, 13) * 60 + +g.start.slice(14, 16), slot = 0;
        STARTS.forEach(function (s, i) { if (Math.abs(s - minutes) < Math.abs(STARTS[slot] - minutes)) { slot = i; } });
        return { slot: slot, exact: false };
    }
    function score(years) {
        var phone = window.innerWidth <= 600;
        var width = Math.max(300, content.clientWidth - (phone ? 28 : 44));
        var sp = year === 'all' ? (phone ? 5.5 : 8) : (phone ? 6.5 : 11);      //the space between two lines, which everything else is measured in
        var labelled = year === 'all', left = labelled && !phone ? 54 : 1;
        var ink = 'var(--ink)', y = 0, out = '';

        function n1(v) { return Math.round(v * 100) / 100; }
        function glyph(name, x, gy, fill, size) {      //x is the left of the symbol
            var scale = n1(sp * (size || 1)) / 250;
            return '<path data-glyph="' + name + '" d="' + MUSICGLYPHS[name].d + '" transform="translate(' + n1(x) + ' ' + n1(gy) + ') scale(' + scale + ')" fill="' + fill + '"/>';
        }
        function line(x1, y1, x2, y2, w, cls) {
            return '<line x1="' + n1(x1) + '" y1="' + n1(y1) + '" x2="' + n1(x2) + '" y2="' + n1(y2) + '"' + (cls ? ' class="' + cls + '"' : ' stroke="var(--ink)"') + ' stroke-width="' + n1(w) + '"/>';
        }

        //the user can't open a year that they didn't play in, the same as the buttons at the top of the page
        function yearLink(yr) { return yr.plays || yr.current ? ' data-year="' + yr.year + '"' : ''; }

        years.forEach(function (yr) {
            var days = [], last = yr.current && data.today < yr.end ? data.today : yr.end, campDays = 0;
            for (var d = new Date(yr.start + 'T12:00:00Z'); d <= new Date(yr.end + 'T12:00:00Z'); d.setUTCDate(d.getUTCDate() + 1)) {
                campDays++;
                if (d.toISOString().slice(0, 10) <= last) { days.push(d.toISOString().slice(0, 10)); }
            }
            var played = data.groups.filter(function (g) { return g.played && g.year === yr.year; });
            //the music finishes with a perfect cadence on the last two beats that anyone at the camp has played, which is the same for everyone
            var ending = unique(data.sessions.filter(function (s) { return s.year === yr.year; }).map(beatOf).filter(function (b) { return b >= 0; }))
                .sort(function (a, b) { return a - b; }).slice(-2);
            function beatOf(g) {
                var day = days.indexOf(g.start.slice(0, 10));
                return day < 0 ? -1 : day * HARMONY.BEATS + periodOf(g).slot;
            }
            var part = HARMONY.part(yr.year, campDays, scoreInstrument(), data.name, ending), clef = part.clef;
            var signature = HARMONY.signature(clef, part.fifths);

            //break the music into as many lines as it takes to fit, always between phrases so that each line ends with a cadence
            var keyStart = left + 3.6 * sp, clefWidth = (3.6 + (signature.length ? signature.length * 1.05 + 0.5 : 0)) * sp, timeWidth = 2.6 * sp;
            var fits = Math.floor((width - left - clefWidth - timeWidth - sp) / (10.4 * sp));
            var phrases = HARMONY.phrases(campDays), done = 0;
            phrases = phrases.map(function (length) { var shown = Math.min(length, days.length - done); done += shown; return shown; }).filter(function (length) { return length > 0; });
            function breakLines(most) {
                return phrases.reduce(function (lines, length) {
                    if (lines.length && lines[lines.length - 1] + length <= most) { lines[lines.length - 1] += length; } else { lines.push(length); }
                    return lines;
                }, []);
            }
            var lines = breakLines(fits);
            //make the lines as even as they can be
            for (var most = fits - 1; most > 0 && breakLines(most).length === lines.length; most--) { lines = breakLines(most); }
            var bar = (width - left - clefWidth - timeWidth - sp) / Math.max.apply(null, lines);

            if (labelled && phone) {
                y += 24;
                out += '<text class="yearname" x="0" y="' + (y - 2) + '"' + yearLink(yr) + '>' + yr.year + '</text>';
            }
            var from = 0;
            lines.forEach(function (perLine) {
                var top = y + 3.1 * sp, bottom = top + 4 * sp;
                var shown = days.slice(from, from + perLine);
                var x = left + clefWidth + (from ? 0 : timeWidth);
                var right = x + shown.length * bar, ends = from + perLine >= days.length;
                if (labelled && !phone && !from) { out += '<text class="yearname" x="0" y="' + (top + 2 * sp + 6) + '"' + yearLink(yr) + '>' + yr.year + '</text>'; }
                for (var l = 0; l < 5; l++) { out += line(left, top + l * sp, right, top + l * sp, 1, 'stave'); }
                out += glyph(clef, left + 0.5 * sp, top + CLEFS[clef] * sp, ink);
                signature.forEach(function (p, i) { out += glyph(part.fifths > 0 ? 'sharp' : 'flat', keyStart + i * 1.05 * sp, top + (8 - p) * sp / 2, ink); });
                if (!from) { out += glyph('five', left + clefWidth, top + sp, ink) + glyph('eight', left + clefWidth, top + 3 * sp, ink); }

                shown.forEach(function (day, i) {
                    var start = x + i * bar;
                    out += '<text x="' + n1(start + 0.6 * sp) + '" y="' + n1(bottom + 2.5 * sp + 9) + '">' + date(day, bar > 64 ? { weekday: 'short', day: 'numeric' } : { day: 'numeric' }) + '</text>';
                    //the end of the piece has a double barline, unless the camp is still going
                    if (ends && i === shown.length - 1 && last === yr.end) {
                        out += line(right - 0.95 * sp, top, right - 0.95 * sp, bottom, 0.16 * sp) + line(right - 0.25 * sp, top, right - 0.25 * sp, bottom, 0.5 * sp);
                    } else { out += line(start + bar, top, start + bar, bottom, 0.16 * sp); }
                    out += drawBar(played.filter(function (g) { return g.start.slice(0, 10) === day; }), start, top, bar, part, (from + i) * HARMONY.BEATS);
                });
                y = bottom + 2.5 * sp + 14;
                from += perLine;
            });
        });

        //one day: five quavers' worth of notes and rests. first is the number of its first beat in the part
        function drawBar(groups, start, top, bar, part, first) {
            var middle = top + 2 * sp, html = '';
            if (!groups.length) { return glyph('barrest', start + bar / 2 - 0.57 * sp, top + sp, 'var(--rest)'); }
            var slots = [null, null, null, null, null], graces = [];
            groups.map(function (g) { var p = periodOf(g); return { g: g, slot: p.slot, exact: p.exact }; })
                .sort(function (a, b) { return b.exact - a.exact; })
                .forEach(function (n) {
                    //a second session in the same period can't take up any time, so it is a grace note
                    if (slots[n.slot]) { graces.push(n); slots[n.slot].graced = true; } else { slots[n.slot] = n; }
                });
            function noteY(position) { return top + (8 - position) * sp / 2; }
            function slotX(s) { return start + 1.3 * sp + s * (bar - 1.9 * sp) / 5; }
            slots.forEach(function (n, s) {
                if (n) { n.x = slotX(s); n.y = noteY(part.notes[first + s]); } else { html += glyph('rest', slotX(s) + 0.1 * sp, middle, 'var(--rest)'); }
            });
            [[0, 1], [2, 3, 4]].forEach(function (beat) {
                var runs = [[]];
                beat.forEach(function (s) { if (slots[s]) { runs[runs.length - 1].push(slots[s]); } else { runs.push([]); } });
                runs.filter(function (r) { return r.length; }).forEach(function (run) {
                    //the note furthest from the middle line decides which way the stems go
                    var ends = run.map(function (n) { return n.y - middle; });
                    var up = Math.max.apply(null, ends) > -Math.min.apply(null, ends), sign = up ? -1 : 1;
                    var a = run[0], b = run[run.length - 1], slope = 0, tip = 0;
                    run.forEach(function (n) { n.stem = n.x + (up ? 1.12 : 0.06) * sp; });
                    if (run.length > 1) {
                        slope = Math.max(-sp, Math.min(sp, (b.y - a.y) / 2)) / (b.stem - a.stem);
                        var ys = run.map(function (n) { return n.y + sign * 2.9 * sp - slope * (n.stem - a.stem); });
                        tip = Math[up ? 'min' : 'max'].apply(null, ys);
                        var end = tip + slope * (b.stem - a.stem), thick = -sign * 0.5 * sp, over = 0.06 * sp;
                        html += '<path class="' + (run.some(matchesNote) ? '' : 'st-dim') + '" fill="var(--ink)" d="M' + n1(a.stem - over) + ' ' + n1(tip) + 'L' + n1(b.stem + over) + ' ' + n1(end) + 'V' + n1(end + thick) + 'L' + n1(a.stem - over) + ' ' + n1(tip + thick) + 'Z"/>';
                    }
                    run.forEach(function (n) {
                        var tipY = run.length > 1 ? tip + slope * (n.stem - a.stem) : n.y + sign * 3.3 * sp;
                        var body = line(n.stem, n.y - (up ? 0.17 : -0.17) * sp, n.stem, tipY, 0.13 * sp) + glyph('head', n.x, n.y, 'var(--' + family(n.g.instrument) + ')');
                        if (run.length === 1) { body += glyph(up ? 'flagup' : 'flagdown', n.stem - 0.06 * sp, tipY, ink); }
                        //accents go outside the stave, on the opposite side to the stem
                        if (n.g.large) { body += up ? glyph('accentbelow', n.x - 0.08 * sp, Math.max(top + 4.6 * sp, n.y + 0.9 * sp), ink) : glyph('accentabove', n.x - 0.08 * sp, Math.min(top - 0.6 * sp, n.y - (n.graced ? 2 : 0.9) * sp), ink); }
                        html += note(n, body, n.x - 0.4 * sp, Math.min(n.y, tipY) - 0.6 * sp, 2 * sp, Math.abs(tipY - n.y) + 1.2 * sp);
                    });
                });
            });
            graces.forEach(function (n, i) {
                var gx = slotX(n.slot) - (1.15 + 0.9 * i) * sp, gy = noteY(part.grace(first + n.slot)), stem = gx + 0.68 * sp;
                html += note(n, line(stem, gy, stem, gy - 1.7 * sp, 0.1 * sp) + glyph('flagup', stem, gy - 1.7 * sp, ink, 0.55) + line(stem - 0.5 * sp, gy - 0.7 * sp, stem + 0.55 * sp, gy - 1.5 * sp, 0.1 * sp) +
                    glyph('head', gx, gy, 'var(--' + family(n.g.instrument) + ')', 0.62), gx - 0.1 * sp, gy - 2.2 * sp, 0.95 * sp, 2.7 * sp);
            });
            return html;
        }
        //makes a note something that can be hovered over, clicked and tabbed to
        function note(n, body, hx, hy, w, h) {
            return '<g class="st-note' + (matchesNote(n) ? '' : ' st-dim') + '" data-group="' + data.groups.indexOf(n.g) + '" tabindex="0" role="button" aria-label="' + esc(n.g.name + ', ' + date(n.g.start) + ', ' + instrumentName(n.g.instrument)) + '" data-tip="' + esc(groupTip(n.g)) + '">' +
                '<rect x="' + n1(hx) + '" y="' + n1(hy) + '" width="' + n1(w) + '" height="' + n1(h) + '" fill="transparent"/>' + body + '</g>';
        }
        return '<svg class="st-score" viewBox="0 0 ' + width + ' ' + n1(y + 4) + '" role="group" aria-label="Every session you played">' + out + '</svg>';
    }
    function hasGraces(played) {
        var seen = {};
        return played.some(function (g) { var key = g.start.slice(0, 10) + periodOf(g).slot; return seen[key] || !(seen[key] = true); });
    }
    function matchesNote(n) { return matches(n.g); }
    function groupTip(g) {
        return g.name + '\n' + date(g.start) + ', ' + g.period + '\n' + instrumentName(g.instrument) + ' · ' + plural(g.size, 'player') + (g.music ? '\n' + g.music : '');
    }

    // ---- your stats ----
    function you() {
        var scope = data.groups.filter(inYear);
        var played = scope.filter(function (g) { return g.played; });
        var allPlayed = data.groups.filter(function (g) { return g.played; });
        var camps = data.years.filter(function (y) { return y.plays; });
        var info = data.years.find(function (y) { return y.year === year; });
        var hours = Math.round(sum(played.map(function (g) { return g.minutes; })) / 60);
        function people(list) { return unique([].concat.apply([], list.map(function (g) { return g.players.map(function (p) { return p[0]; }); }))); }
        var met = people(played);
        var works = unique([].concat.apply([], played.map(function (g) { return g.works; })));
        var out = '';

        if (!played.length) {
            var text = year === 'all' ? 'You haven’t played in any groups yet. Once you have, they will show up here. In the meantime, have a look at the Music and Camp stats.'
                : info.current ? 'You haven’t played anything yet this camp. Each session shows up here when it finishes.' : 'You didn’t play at this camp.';
            out += cover(year === 'all' ? data.name : 'Your ' + year, text);
            return out + '<div class="st-grid">' + (scope.length ? sessionTable(scope) : '') + (year === 'all' || info.current ? notYet() : '') + '</div>';
        }

        if (year === 'all') {
            var first = allPlayed[0];
            out += cover(data.name, 'Your first ' + (firstYear === first.year ? 'recorded ' : '') + 'session was ' + esc(first.name) + ' on ' + date(first.start, { day: 'numeric', month: 'long', year: 'numeric' }) + ', on ' + esc(instrumentName(first.instrument).toLowerCase()) + '.', [
                [camps.length, camps.length === 1 ? 'camp' : 'camps'], [played.length, 'sessions played'], [hours, 'hours of music'], [met.length, 'people played with'], [works.length, 'known pieces played']]);
        } else {
            var before = camps.filter(function (y) { return y.year < year; }).pop();
            var known = people(allPlayed.filter(function (g) { return g.year < year; }));
            var fresh = met.filter(function (p) { return known.indexOf(p) < 0; }).length;
            var less = sum(info.spread.filter(function (s) { return s[0] < info.plays; }).map(function (s) { return s[1]; }));
            var beaten = Math.round(100 * less / Math.max(1, info.players - 1));
            out += cover('Your ' + year, beaten >= 50 ? 'You played more than ' + beaten + '% of the people at this camp' + (info.current ? ' so far' : '') + '.' : 'You played on ' + plural(unique(played.map(function (g) { return g.start.slice(0, 10); })).length, 'day') + ', from ' + esc(played[0].name) + ' to ' + esc(played[played.length - 1].name) + '.', [
                [played.length, 'sessions played', before ? change(played.length - before.plays, before.year) : ''], [hours, 'hours of music'],
                [met.length, 'people played with', known.length ? fresh + ' for the first time' : ''], [works.length, 'known pieces played']]);
        }
        out += '<div class="st-grid">';

        //the score
        var filtered = played.filter(matches);
        var chip = filter ? '<button class="st-filter no-print" data-clear="1">' + esc(filter.label) + ': ' + plural(filtered.length, 'session') + ' <span aria-hidden="true">✕</span><span class="w3-hide">Clear</span></button>' : '';
        out += card(year === 'all' ? 'Your camps, as music' : 'Your camp, as music',
            'This is real music, and you can play it with other people. ' + (data.primary ? 'Your part is written for ' + esc(instrumentName(data.primary).toLowerCase()) + ', your main instrument. ' : '') +
            'Get some friends to open their own stats page, choose the same camp, and all start together: everyone’s part follows the same chords. ' +
            'It is in 5/8, with a bar for each day and a quaver for each of the five periods. Notes are sessions you played and rests are periods you had off. Select a note for details, or anything in the lists below to pick out its notes.',
            //years that the user wasn't at are still there, as a bar of rest for each day
            score(year === 'all' ? data.years.filter(function (y) { return y.groups; }) : [info]) + familyLegend(unique(played.map(function (g) { return family(g.instrument); })), hasGraces(played) ? 'graces' : true), 'wide', chip);

        //how much
        if (year === 'all') {
            out += card('Sessions each camp', 'The average is for people who play the same main instrument.', columns(data.years.filter(function (y) { return y.groups; }).map(function (y) {
                var mine = allPlayed.filter(function (g) { return g.year === y.year; });
                return {
                    label: y.year, top: y.plays || '–', tip: y.year + ': ' + plural(y.plays, 'session') + (y.sameinstrument !== null ? '\n' + instrumentName(y.primary) + ' average: ' + y.sameinstrument : ''),
                    parts: Object.keys(FAMILIES).map(function (f) { return { n: mine.filter(function (g) { return family(g.instrument) === f; }).length, color: 'var(--' + f + ')' }; })
                };
            })) + '<div class="st-labels" aria-label="Averages">' + data.years.filter(function (y) { return y.groups; }).map(function (y) { return '<span>' + (y.sameinstrument === null ? '' : 'avg ' + y.sameinstrument) + '</span>'; }).join('') + '</div>');
        } else {
            var top = info.spread[info.spread.length - 1][0], bins = [];
            for (var n = 1; n <= top; n++) {
                var hit = info.spread.find(function (s) { return s[0] === n; });
                bins.push({ label: n % 5 === 0 || n === 1 ? n : '', top: n === info.plays ? 'You' : '', tip: plural(hit ? hit[1] : 0, 'person', 'people') + ' played ' + plural(n, 'time'), parts: [{ n: hit ? hit[1] : 0, color: n === info.plays ? 'var(--ink)' : '#c4c1b4' }] });
            }
            out += card('How you compare', 'How many people played each number of sessions.' + (info.sameinstrument ? ' ' + instrumentName(info.primary) + ' players averaged ' + info.sameinstrument + '.' : ''), columns(bins, true));
        }

        //who with
        var small = options.people === 'small';
        var companions = tally(played.filter(function (g) { return !small || !g.large; }), function (g) { return g.players.map(function (p) { return p[0]; }); });
        out += card('Who you play with', small ? 'Sessions together in groups of under 20.' : 'Sessions together, including orchestras.', rank('people', companions.map(function (c) {
            return { label: data.names[c.key], n: c.n, filter: 'person', value: c.key, tip: year === 'all' ? c.years.sort().join(', ') : '' };
        }), 10), '', toggle('people', [['small', 'Small groups'], ['all', 'Everything']]));

        var instruments = tally(played, function (g) { return [g.instrument]; });
        var third = instruments.length > 1 ? 'third' : '';     //one instrument isn't worth a chart
        if (third) {
            out += card('Instruments', '', rank('instruments', instruments.map(function (c) {
                return { label: instrumentName(c.key), n: c.n, color: family(c.key), filter: 'instrument', value: c.key };
            }), 8), third);
        }
        var kinds = tally(played, function (g) { return [kind(g)]; }).sort(function (a, b) { return KINDS.indexOf(a.key) - KINDS.indexOf(b.key); });
        out += card('Sizes of group', '', rank('kinds', kinds.map(function (c) { return { label: c.key, n: c.n, filter: 'kind', value: c.key }; }), 11), third);
        out += card('Where you play', '', rank('rooms', tally(played.filter(function (g) { return g.room; }), function (g) { return [g.room]; }).map(function (c) {
            return { label: c.key, n: c.n, filter: 'room', value: c.key };
        }), 8), third);

        out += card('Your composers', 'From sessions where someone recorded the music.', rank('composers', tally(played, function (g) { return g.composers; }).map(function (c) {
            return { label: data.composers[c.key], n: c.n, filter: 'composer', value: c.key };
        }), 8, 'None of the music you played was recorded.'));
        out += card('Your pieces', year === 'all' ? 'The ones you keep coming back to.' : '', rank('works', tally(played, function (g) { return g.works; }).map(function (c) {
            return { label: data.works[c.key].title, sub: esc(data.works[c.key].composer), n: c.n, filter: 'work', value: c.key };
        }), 6, 'None of the music you played was recorded.'));

        out += card('For the record', '', facts(played, companions), 'wide');
        if (year === 'all' || info.current) { out += notYet(); }
        out += sessionTable(scope);
        return out + '</div>';
    }
    function change(n, since) { return n === 0 ? 'same as ' + since : Math.abs(n) + (n > 0 ? ' more than ' : ' fewer than ') + since; }

    function facts(played, companions) {
        var list = [];
        var days = tally(played, function (g) { return [g.start.slice(0, 10)]; });
        list.push(['Busiest day', plural(days[0].n, 'session'), date(days[0].key)]);
        var dates = days.map(function (d) { return d.key; }).sort(), run = 1, best = 1, end = dates[0];
        for (var i = 1; i < dates.length; i++) {
            run = new Date(dates[i]) - new Date(dates[i - 1]) === 864e5 ? run + 1 : 1;
            if (run > best) { best = run; end = dates[i]; }
        }
        if (best > 1) { list.push(['Longest run of days playing', plural(best, 'day'), 'to ' + date(end)]); }
        var big = played.slice().sort(function (a, b) { return b.size - a.size; })[0];
        list.push(['Biggest group', plural(big.size, 'player'), big.name + ', ' + big.year]);
        var small = played.filter(function (g) { return !g.large; });
        list.push(['Small groups', Math.round(100 * small.length / played.length) + '%', 'of your sessions']);
        //the most often repeated small group with exactly the same people
        var lineups = tally(small.filter(function (g) { return g.size > 1; }), function (g) { return [g.players.map(function (p) { return p[0]; }).sort(function (a, b) { return a - b; }).join()]; });
        if (lineups.length && lineups[0].n > 1) {
            var members = lineups[0].key.split(',').map(function (p) { return data.names[p]; });
            list.push(['Your regular group', plural(lineups[0].n, 'session') + ' together', 'with ' + (members.length > 7 ? members.slice(0, 6).join(', ') + ' and ' + (members.length - 6) + ' more' : members.join(', '))]);
        }
        var loyal = companions.slice().sort(function (a, b) { return b.years.length - a.years.length || b.n - a.n; })[0];
        if (year === 'all' && loyal && loyal.years.length > 1) { list.push(['Most loyal companion', data.names[loyal.key], 'played together at ' + plural(loyal.years.length, 'camp')]); }
        var pairs = tally(played, function (g) { return [g.period]; });
        list.push(['Favourite time to play', pairs[0].key, plural(pairs[0].n, 'session')]);
        if (year === 'all') {
            var next = (Math.floor(played.length / 50) + 1) * 50;
            list.push(['Next milestone', next + ' sessions', (next - played.length) + ' to go']);
        }
        var activities = data.groups.filter(function (g) { return g.activity && g.status === 'Complete' && inYear(g); });
        if (activities.length) { list.push(['Off the music', plural(activities.length, 'activity', 'activities'), unique(activities.map(function (g) { return g.name; })).slice(0, 4).join(', ')]); }
        return '<dl class="st-facts" style="margin:0">' + list.map(function (f) { return '<div><dt>' + f[0] + '</dt><dd>' + esc(f[1]) + '<small>' + esc(f[2]) + '</small></dd></div>'; }).join('') + '</dl>';
    }

    //suggestions for this camp: people and music
    function notYet() {
        var out = '';
        if (data.unplayed.length) {
            out += card('Never played together', 'They’re here this year and you’ve been at camps together, but never in a small group. Put them in a <a href="' + statsHome + 'grouprequest/">group request</a>.',
                '<div class="st-people">' + data.unplayed.slice(0, expanded.unplayed ? 200 : 12).map(function (p) {
                    return '<div>' + esc(p.name) + '<small>' + esc(instrumentName(p.instrument)) + ', ' + plural(p.camps, 'camp') + ' together</small></div>';
                }).join('') + '</div>' + (data.unplayed.length > 12 ? '<button class="st-more no-print" data-expand="unplayed">' + (expanded.unplayed ? 'Show fewer' : 'Show all ' + data.unplayed.length) + '</button>' : ''));
        }
        out += bucketList();
        return out;
    }
    //popular small group music with a part for the user's main instrument, that they haven't played
    function bucketList() {
        if (!data.primary) { return ''; }
        var mine = [];
        data.groups.forEach(function (g) { if (g.played) { mine = mine.concat(g.works); } });
        var list = tally(data.sessions.filter(function (s) { return !s.large && s.instruments.indexOf(data.primary) >= 0; }), function (s) { return s.works; })
            .filter(function (w) { return mine.indexOf(w.key) < 0 && w.n > 1; });
        return card('Your bucket list', 'Popular small group music that ' + esc(instrumentName(data.primary).toLowerCase()) + ' players here have done, and you haven’t.',
            rank('bucket', list.map(function (w) {
                var row = workRow(w);
                if (!data.works[w.key].request) { row.sub += '<br>' + (data.works[w.key].musicid ? 'No ' + esc(instrumentName(data.primary).toLowerCase()) + ' part in this year’s library' : 'Not in this year’s library'); }
                row.button = requestButton(w.key);
                return row;
            }), 6, 'You’ve played it all.'));
    }
    //opens the request page with this piece filled in. Only for music that is in this year's library, with a part for the user
    function requestButton(number) {
        var w = data.works[number];
        return w.request ? '<a class="st-request no-print" aria-label="Request ' + esc(workName(w)) + '" href="' + statsHome + 'grouprequest/music/' + w.request + '/">Request</a>' : '';
    }
    function workRow(w) {
        return { label: data.works[w.key].title, sub: esc(data.works[w.key].composer) + (year === 'all' ? ' ' + pips(w.years) : ''), n: w.n, work: w.key };
    }

    //every session, newest first, including those still to come this year
    function sessionTable(scope) {
        var list = scope.filter(matches).slice().sort(function (a, b) { return (b.start || '9') < (a.start || '9') ? -1 : 1; });
        var status = list.some(function (g) { return g.status !== 'Complete'; });
        var shown = expanded.sessions ? list : list.slice(0, 15);
        return card(filter ? 'Sessions: ' + esc(filter.label) : 'Every session', plural(list.length, 'session') + (filter ? ' picked out. <button data-clear="1" style="text-decoration:underline">Show everything</button>' : ''),
            '<div class="st-scroll"><table><thead><tr><th>Date</th><th>Group</th><th class="small-hide">Music</th><th>Instrument</th><th class="small-hide">Room</th>' + (status ? '<th>Status</th>' : '') + '</tr></thead><tbody>' +
            shown.map(function (g) {
                return '<tr class="st-click" data-group="' + data.groups.indexOf(g) + '"><td class="nowrap">' + (g.start ? date(g.start, year === 'all' ? { day: 'numeric', month: 'short', year: 'numeric' } : { weekday: 'short', day: 'numeric', month: 'short' }) + '<br>' + time(g.start) : 'Queued') +
                    '</td><td><button>' + esc(g.name) + '</button></td><td class="small-hide">' + esc(g.music) + '</td><td>' + esc(instrumentName(g.instrument)) + '</td><td class="small-hide">' + esc(g.room) + '</td>' + (status ? '<td>' + esc(g.status) + '</td>' : '') + '</tr>';
            }).join('') + '</tbody></table></div>' + (list.length > 15 ? '<button class="st-more no-print" data-expand="sessions">' + (expanded.sessions ? 'Show fewer' : 'Show all ' + list.length) + '</button>' : ''), 'wide');
    }

    // ---- music stats, for the whole camp ----
    function musicStats() {
        var all = data.sessions.filter(inYear);
        if (!all.length) { return cover('Music', 'Nothing has been played yet this camp.'); }
        var named = all.filter(function (s) { return s.composers.length; });
        var scope = named.filter(function (s) { return options.music === 'all' || (options.music === 'large') === s.large; });
        var seats = options.count === 'seats' ? function (s) { return s.size; } : null;
        var works = tally(scope, function (s) { return s.works; }, seats);
        var composers = tally(scope, function (s) { return s.composers; }, seats);
        var allWorks = tally(named, function (s) { return s.works; }), allComposers = tally(named, function (s) { return s.composers; });
        var favourite = tally(named.filter(function (s) { return !s.large; }), function (s) { return s.works; })[0];
        var out = cover(year === 'all' ? 'The camp’s music' : 'The music of ' + year,
            favourite ? 'The most popular chamber piece' + (year === 'all' ? ' since ' + firstYear : '') + ' is ' + esc(workName(data.works[favourite.key])) + ', played ' + plural(favourite.n, 'time') + '.' : 'What everyone has been playing.', [
                [allWorks.length, 'different pieces'], [allComposers.length, 'composers'], [all.length, 'sessions'], [Math.round(100 * named.length / all.length) + '%', 'of sessions have music we can identify']]);
        out += '<div class="st-grid">';
        var what = toggle('music', [['all', 'All'], ['small', 'Small groups'], ['large', 'Orchestras']]);
        var count = toggle('count', [['sessions', 'Times played'], ['seats', 'Players']]);
        out += card('Most popular pieces', 'Matched by name, as the library changes every year.' + (year === 'all' ? ' The dots are the camps it was played at, from ' + firstYear + '.' : '') + ' Select a piece to see every time it was played.',
            rank('popular', works.map(workRow), 12, 'No music was recorded for these.'), '', what + count);
        out += card('Most popular composers', '', rank('popularcomposers', composers.map(function (c) { return { label: data.composers[c.key], n: c.n }; }), 15, 'No music was recorded for these.'));

        if (year === 'all') {
            var past = data.years.filter(function (y) { return y.groups; });
            var top = allComposers.slice(0, 12), cells = {};
            named.forEach(function (s) { s.composers.forEach(function (c) { cells[c + '/' + s.year] = (cells[c + '/' + s.year] || 0) + 1; }); });
            var most = Math.max.apply(null, top.map(function (c) { return Math.max.apply(null, past.map(function (y) { return cells[c.key + '/' + y.year] || 0; })); }));
            out += card('Composers, year by year', 'Sessions each camp.', '<div class="st-scroll"><table class="st-heat"><thead><tr><th></th>' + past.map(function (y) { return '<th>' + y.year + '</th>'; }).join('') + '</tr></thead><tbody>' + top.map(function (c) {
                return '<tr><td>' + esc(data.composers[c.key]) + '</td>' + past.map(function (y) {
                    var n = cells[c.key + '/' + y.year] || 0, share = n / most;
                    return '<td style="background:rgba(47,102,196,' + (n ? 0.1 + 0.9 * share : 0.03) + ');color:' + (share > 0.85 ? '#fff' : 'inherit') + '">' + (n || '') + '</td>';
                }).join('') + '</tr>';
            }).join('') + '</tbody></table></div>');
            var recent = past[past.length - 1].year;
            var due = tally(named, function (s) { return s.works; }).filter(function (w) { return w.years.length > 1 && w.years.indexOf(recent) < 0; });
            out += card('Due for a comeback', 'Played at more than one camp, but not in ' + recent + '.', rank('due', due.map(workRow), 9));
        } else {
            var earlier = tally(data.sessions.filter(function (s) { return s.year < year; }), function (s) { return s.works; }).map(function (w) { return w.key; });
            if (year !== firstYear) {
                out += card('New this year', 'Not played at any camp since ' + firstYear + '.', rank('new', allWorks.filter(function (w) { return earlier.indexOf(w.key) < 0; }).map(workRow), 9, 'No new pieces.'));
            }
        }
        if (year === 'all') { out += bucketList(); }
        var kinds = tally(all, function (s) { return [kind(s)]; }).sort(function (a, b) { return KINDS.indexOf(a.key) - KINDS.indexOf(b.key); });
        out += card('What kinds of group', 'All sessions, by number of players.', rank('allkinds', kinds.map(function (c) { return { label: c.key, n: c.n }; }), 11));

        //what each orchestra has played
        var orchestras = named.filter(function (s) { return /orchestra/i.test(s.name) && s.works.length; }).slice().reverse();
        if (orchestras.length) {
            var shown = expanded.orchestras ? orchestras : orchestras.slice(0, 12);
            out += card('Orchestra programmes', 'Only the pieces we could identify.', '<div class="st-scroll"><table><thead><tr><th>Date</th><th>Orchestra</th><th>Pieces</th><th class="small-hide">Players</th></tr></thead><tbody>' + shown.map(function (s) {
                return '<tr><td class="nowrap">' + date(s.start, { day: 'numeric', month: 'short', year: 'numeric' }) + '</td><td>' + esc(s.name) + '</td><td>' + s.works.map(function (w) { return '<button data-work="' + w + '">' + esc(workName(data.works[w])) + '</button>'; }).join('<br>') + '</td><td class="small-hide">' + s.size + '</td></tr>';
            }).join('') + '</tbody></table></div>' + (orchestras.length > 12 ? '<button class="st-more no-print" data-expand="orchestras">' + (expanded.orchestras ? 'Show fewer' : 'Show all ' + orchestras.length) + '</button>' : ''), 'wide');
        }
        return out + '</div>';
    }

    // ---- camp stats ----
    function campStats() {
        var years = data.years.filter(function (y) { return y.groups && inYear(y); });
        if (!years.length) { return cover('Camp', 'Nothing has been played yet this camp.'); }
        var sessions = data.sessions.filter(inYear);
        var total = function (key) { return sum(years.map(function (y) { return y[key]; })); };
        var one = years.length === 1 ? years[0] : null;
        var past = data.years.filter(function (y) { return y.groups; });
        var last = years[years.length - 1];
        var out = cover(year === 'all' ? 'The whole camp' : 'Camp ' + year, year === 'all' ? 'Everything played since ' + firstYear + ', by everyone.' : date(one.start, { day: 'numeric', month: 'long', year: 'numeric' }) + ' to ' + date(one.end, { day: 'numeric', month: 'long', year: 'numeric' }) + '.', [
            one ? [one.players, 'people played'] : [Math.round(total('players') / years.length), 'people play each camp, on average'], [total('groups'), 'group sessions'], [total('hours'), 'hours of playing, added up over every player']]);
        out += '<div class="st-grid">';
        if (year === 'all') {
            out += card('People who played', '', columns(past.map(function (y) { return { label: y.year, top: y.players, tip: y.year + ': ' + plural(y.players, 'person', 'people') + ' played', parts: [{ n: y.players, color: 'var(--ink)' }] }; })));
            out += card('Group sessions', '', columns(past.map(function (y) { return { label: y.year, top: y.groups, tip: y.year + ': ' + plural(y.groups, 'session'), parts: [{ n: y.groups, color: 'var(--ink)' }] }; })));
        }
        if (last.year !== firstYear) {
            var span = data.years.filter(function (y) { return y.year <= last.year && y.groups; }).length;
            out += card('Who keeps coming back', 'People who played in ' + last.year + ', by how many camps they have played at since ' + firstYear + '.', columns(last.experience.map(function (e) {
                return { label: e[0] === 1 ? 'First' : e[0] === span ? 'All ' + e[0] : e[0], top: e[1], tip: plural(e[1], 'person', 'people') + ' at ' + plural(e[0], 'camp'), parts: [{ n: e[1], color: 'var(--ink)' }] };
            })));
        }
        var players = {};
        years.forEach(function (y) { y.instruments.forEach(function (i) { players[i[0]] = (players[i[0]] || 0) + i[1]; }); });
        out += card('Main instruments', year === 'all' ? 'Average number of players at each camp.' : 'Number of players.', rank('campinstruments', Object.keys(players).map(function (i) {
            return { label: instrumentName(i), n: Math.round(10 * players[i] / years.length) / 10, color: family(i) };
        }).sort(function (a, b) { return b.n - a.n; }), 12) + familyLegend(unique(Object.keys(players).map(family))));
        var rooms = {};
        years.forEach(function (y) { y.rooms.forEach(function (r) { rooms[r[0]] = (rooms[r[0]] || 0) + r[1]; }); });
        out += card('Busiest rooms', 'Sessions held in each.', rank('camprooms', Object.keys(rooms).map(function (r) { return { label: r, n: rooms[r] }; }).sort(function (a, b) { return b.n - a.n; }), 12));
        var names = tally(sessions, function (s) { return [s.name.trim()]; }).filter(function (n) { return n.n > 1; });
        out += card('Most common group names', '', rank('names', names.map(function (n) { return { label: n.key, n: n.n }; }), 10));
        return out + '</div>';
    }

    // ---- details ----
    function openDialog(html) {
        dialog.innerHTML = '<button class="close" data-close="1" aria-label="Close">×</button>' + html;
        hideTip();
        dialog.showModal();
        dialog.scrollTop = 0;
    }
    function showGroup(g) {
        var rows = [['When', g.start ? date(g.start) + ', ' + time(g.start) + ' (' + g.period + ')' : 'Not scheduled yet'], ['Room', g.room], ['Music', g.music], ['You played', g.instrument ? instrumentName(g.instrument) : ''], ['Status', g.status === 'Complete' ? '' : g.status]];
        var order = [].concat.apply(['Conductor'], ['woodwind', 'brass', 'other', 'strings'].map(function (f) { return FAMILIES[f].has; }));
        var players = {};
        g.players.forEach(function (p) { (players[p[1]] = players[p[1]] || []).push(data.names[p[0]]); });
        (players[g.instrument] = players[g.instrument] || []).unshift('You');
        openDialog('<h3 id="st-dialog-title">' + esc(g.name) + '</h3><dl>' + rows.filter(function (r) { return r[1]; }).map(function (r) { return '<dt>' + r[0] + '</dt><dd>' + esc(r[1]) + '</dd>'; }).join('') + '</dl><table><tbody>' +
            Object.keys(players).sort(function (a, b) { return (order.indexOf(a) + 99) % 99 - (order.indexOf(b) + 99) % 99; }).map(function (i) {
                return '<tr><td class="nowrap">' + esc(i === 'null' ? 'Players' : instrumentName(i)) + '</td><td>' + esc(players[i].join(', ')) + '</td></tr>';
            }).join('') + '</tbody></table>' + (g.id ? '<p style="margin-top:14px"><a href="' + statsHome + 'group/' + g.id + '/">Open the group page</a></p>' : ''));
    }
    function showWork(number) {
        var w = data.works[number];
        var list = data.sessions.filter(function (s) { return s.works.indexOf(number) >= 0; }).slice().reverse();
        var mine = list.filter(function (s) { return s.mine; }).length;
        openDialog('<h3 id="st-dialog-title">' + esc(w.title) + '</h3><p>' + esc(w.composer) + '</p><p class="st-note-text">Played ' + plural(list.length, 'time') + (mine ? ', ' + mine + ' with you' : ', never with you') + '.</p>' +
            (w.musicid ? '<p style="margin-top:8px"><a href="' + statsHome + 'musiclibrary/details/' + w.musicid + '/">Find it in this year’s library</a></p>' : '') +
            '<table><thead><tr><th>Date</th><th>Group</th><th>Players</th></tr></thead><tbody>' + list.map(function (s) {
                return '<tr><td class="nowrap">' + date(s.start, { day: 'numeric', month: 'short', year: 'numeric' }) + '</td><td>' + esc(s.name) + (s.mine ? ' <strong>(you)</strong>' : '') + '</td><td>' + s.size + '</td></tr>';
            }).join('') + '</tbody></table>');
    }

    // ---- putting it together ----
    function render() {
        document.getElementById('st-views').innerHTML = [['you', 'You'], ['music', 'Music'], ['camp', 'Camp']].map(function (v) {
            return '<button data-view="' + v[0] + '" aria-pressed="' + (view === v[0]) + '">' + v[1] + '</button>';
        }).join('');
        document.getElementById('st-years').innerHTML = '<button data-year="all" aria-pressed="' + (year === 'all') + '">All years</button>' + data.years.slice().reverse().map(function (y) {
            return '<button data-year="' + y.year + '" aria-pressed="' + (year === y.year) + '"' + (view === 'you' && !y.plays && !y.current ? ' disabled title="You didn’t play at this camp"' : '') + '>' + y.year + '</button>';
        }).join('');
        content.innerHTML = { you: you, music: musicStats, camp: campStats }[view]();
        hideTip();
    }
    function readAddress() {
        var parts = location.hash.slice(1).split('/');
        view = ['you', 'music', 'camp'].indexOf(parts[0]) >= 0 ? parts[0] : 'you';
        year = data.years.some(function (y) { return y.year === +parts[1]; }) ? +parts[1] : 'all';
        filter = null;
        expanded = {};
        render();
    }
    function go(newView, newYear) {
        var top = document.getElementById('stats').getBoundingClientRect().top;
        location.hash = newView + '/' + newYear;
        if (top < 0) { window.scrollTo(0, 0); }
    }
    //redraws without losing the user's place on the page, or on the keyboard
    function redraw(target) {
        var keep = ['data-filter', 'data-value', 'data-option', 'data-expand'].filter(function (a) { return target.hasAttribute(a); }).map(function (a) { return '[' + a + '="' + CSS.escape(target.getAttribute(a)) + '"]'; }).join('');
        var before = target.getBoundingClientRect().top;
        render();
        var again = keep && content.querySelector(keep);
        if (again) {
            again.focus({ preventScroll: true });
            window.scrollBy(0, again.getBoundingClientRect().top - before);
        }
    }

    document.getElementById('stats').addEventListener('click', function (e) {
        if (e.target === dialog) { dialog.close(); return; }
        var t = e.target.closest('[data-close],[data-view],[data-year],[data-clear],[data-filter],[data-option],[data-expand],[data-work],[data-group]');
        if (!t || t.disabled) { return; }
        var d = t.dataset;
        if (d.close) { dialog.close(); }
        else if (d.view) { go(d.view, d.view === 'you' && year !== 'all' && !data.years.some(function (y) { return y.year === year && (y.plays || y.current); }) ? 'all' : year); }
        else if (d.year) { go(view, d.year); }
        else if (d.clear) { filter = null; redraw(t); }
        else if (d.filter) {
            var value = d.filter === 'instrument' && d.value === 'null' ? null : ['person', 'composer', 'work'].indexOf(d.filter) >= 0 ? +d.value : d.value;
            filter = filter && filter.type === d.filter && filter.value === value ? null : { type: d.filter, value: value, label: d.label };
            redraw(t);
        }
        else if (d.option) { options[d.option] = d.value; redraw(t); }
        else if (d.expand) { expanded[d.expand] = !expanded[d.expand]; redraw(t); }
        else if (d.work) { showWork(+d.work); }
        else if (d.group) { showGroup(data.groups[+d.group]); }
    });
    content.addEventListener('keydown', function (e) {
        if ((e.key === 'Enter' || e.key === ' ') && e.target.matches('.st-note')) { e.preventDefault(); showGroup(data.groups[+e.target.dataset.group]); }
    });

    function showTip(e) {
        var t = e.target.closest && e.target.closest('[data-tip]');
        if (!t || !t.dataset.tip) { hideTip(); return; }
        tip.textContent = t.dataset.tip;
        var box = t.getBoundingClientRect(), size = tip.getBoundingClientRect();
        tip.style.left = Math.max(8, Math.min(window.innerWidth - size.width - 8, box.left + box.width / 2 - size.width / 2)) + 'px';
        tip.style.top = (box.top - size.height - 8 > 50 ? box.top - size.height - 8 : box.bottom + 8) + 'px';
        tip.classList.add('show');
    }
    function hideTip() { tip.classList.remove('show'); }
    content.addEventListener('mouseover', showTip);
    content.addEventListener('focusin', showTip);
    content.addEventListener('mouseleave', hideTip);
    window.addEventListener('scroll', hideTip, { passive: true });
    window.addEventListener('hashchange', readAddress);
    var width = window.innerWidth;
    window.addEventListener('resize', function () { if (window.innerWidth !== width) { width = window.innerWidth; render(); } });
    readAddress();
})();
