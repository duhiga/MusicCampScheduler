//Writes the music for the score on the stats page.
//The chords only depend on the camp, never on the player or their screen, so everyone's parts fit together if they are played at the same time.
//Each player then gets their own line through those chords, written in the key and clef of their main instrument.
var HARMONY = (function () {
    var BEATS = 5;      //in a bar, one for each period

    //notes of each chord, as degrees of the scale from 0, with the root first
    var CHORDS = { I: [0, 2, 4], ii: [1, 3, 5], iii: [2, 4, 6], IV: [3, 5, 0], V: [4, 6, 1], V7: [4, 6, 1, 3], vi: [5, 0, 2], vii: [6, 1, 3] };
    //which chords can follow each one. The ones that are listed twice are twice as likely
    var NEXT = {
        I: ['vi', 'vi', 'IV', 'IV', 'ii', 'iii', 'V'],
        ii: ['V', 'V', 'vii'],
        iii: ['vi', 'vi', 'IV'],
        IV: ['ii', 'ii', 'V', 'V', 'I', 'vii'],
        V: ['I', 'vi'],
        vi: ['ii', 'ii', 'IV', 'IV', 'iii', 'V'],
        vii: ['I', 'I', 'iii']
    };
    //every camp sounds in F major: the letter it is named after (C is 0), and how many sharps (or flats, if negative) it has.
    //No instrument gets more than two sharps or flats in this key
    var KEY = { letter: 3, fifths: -1 };

    //how far above the sounding note each instrument's part is written, in letters, and what that does to the key signature. Octaves don't matter here
    var CONCERT = { letters: 0, fifths: 0 }, INBFLAT = { letters: 1, fifths: 2 }, INF = { letters: 4, fifths: 1 }, INEFLAT = { letters: 5, fifths: 3 };
    var TRANSPOSING = {
        Clarinet: INBFLAT, Bassclarinet: INBFLAT, Trumpet: INBFLAT, Horn: INF, Coranglais: INF,
        Saxophone: INEFLAT, Tenorhorn: INEFLAT      //we don't know which saxophone people play, so they are all altos
    };
    var CLEFS = {
        alto: ['Viola'],
        bass: ['Cello', 'Doublebass', 'Bassoon', 'Contrabassoon', 'Trombone', 'Euphonium', 'Tuba']
    };
    var BASSLINE = ['Cello', 'Doublebass', 'Bassoon', 'Contrabassoon', 'Tuba', 'Bassclarinet'];
    var TENORS = ['Trombone', 'Euphonium'];     //in the bass clef, but they stay above the bass line
    var BOTTOMLINE = { treble: 2, alto: 3, bass: 4 };       //the letter on the bottom line of the stave

    function mod(a, b) { return ((a % b) + b) % b; }
    //a number from 0 to 1 that looks random, but is always the same for the same text
    function chance(text) {
        var h = 2166136261;
        for (var i = 0; i < text.length; i++) { h = Math.imul(h ^ text.charCodeAt(i), 16777619); }
        h = Math.imul(h ^ (h >>> 15), 2246822507);
        h = Math.imul(h ^ (h >>> 13), 3266489909);
        return ((h ^ (h >>> 16)) >>> 0) / 4294967296;
    }

    //How many bars are in each phrase. They are short, so that even a phone can end every line at the end of a phrase
    function phrases(bars) {
        var list = [];
        for (var left = bars; left > 0; left -= list[list.length - 1]) { list.push(left === 3 ? 3 : Math.min(2, left)); }
        return list;
    }

    //The chord for every beat of a camp: [{name, bass}]. No chord is used twice in a bar or twice in a row, and every phrase ends with a perfect cadence, V7 to I.
    //That cadence is in periods 3 and 4, as hardly anyone plays in period 5. Its chord leads on to the next phrase.
    //ending is the last two beats that anyone has played. The music stops there with a perfect cadence, even if it is in the middle of a phrase
    function progression(year, bars, ending) {
        var names = [], fixed = {}, end = 0, length = ending.length ? ending[ending.length - 1] + 1 : bars * BEATS;
        var fifth = ending.length ? ending[ending.length - 2] : length;
        phrases(bars).forEach(function (phrase) {
            end += phrase * BEATS;
            if (end - 2 < (fifth === undefined ? length - 1 : fifth)) { fixed[end - 3] = 'V'; fixed[end - 2] = 'I'; }
        });
        if (ending.length) {
            //nobody plays between the last two beats, so the chord is held
            for (var held = fifth; held < length - 1; held++) { fixed[held] = 'V'; }
            fixed[length - 1] = 'I';
        }
        //tries chords until it finds a way to the end, going back when it gets stuck
        (function choose(at) {
            if (at === length) { return true; }
            var previous = names[at - 1], bar = names.slice(at - at % BEATS, at);
            var options = fixed[at] ? [fixed[at]] : !at ? ['I', 'vi', 'IV'] : NEXT[previous].map(function (c, i) {
                return { c: c, order: chance([year, at, i].join()) };
            }).sort(function (a, b) { return a.order - b.order; }).map(function (o) { return o.c; });
            return options.some(function (c) {
                if (at > fifth && at < length - 1) { /* held */ }
                else if (at && NEXT[previous].indexOf(c) < 0) { return false; }
                //the last cadence can start in period 5, straight after the end of a phrase
                else if (bar.indexOf(c) >= 0 && !(at === fifth && at % BEATS === BEATS - 1)) { return false; }
                names.length = at;
                names.push(c);
                return choose(at + 1);
            });
        })(0);
        Object.keys(fixed).forEach(function (at) { if (fixed[at] === 'V') { names[at] = 'V7'; } });
        return names.map(function (name, at) {
            var notes = CHORDS[name], previous = names[at - 1];
            //some chords have their third in the bass, which makes a smoother bass line, but never the ones in a cadence
            var inverted = name === 'vii' || (name === 'ii' && previous !== 'IV' && chance(year + 'bass' + at) < 0.5) ||
                (name === 'I' && at > 0 && previous !== 'V7' && chance(year + 'bass' + at) < 0.6);
            return { name: name, notes: notes, bass: notes[inverted ? 1 : 0] };
        });
    }

    //One player's part: {clef, fifths, notes, grace}. Notes has a position on the stave for every beat, counting up from 0 for the bottom line, and 1 for the space above it.
    //Everything stays between the notes just below and just above the stave, which every instrument can play
    function part(year, bars, instrument, player, ending) {
        var chords = progression(year, bars, ending), transpose = TRANSPOSING[instrument] || CONCERT;
        var clef = CLEFS.alto.indexOf(instrument) >= 0 ? 'alto' : CLEFS.bass.indexOf(instrument) >= 0 ? 'bass' : 'treble';
        var isbass = BASSLINE.indexOf(instrument) >= 0;
        var low = TENORS.indexOf(instrument) >= 0 ? 3 : -1, high = isbass ? 6 : 9;
        var tonic = KEY.letter + transpose.letters;
        function degree(position) { return mod(position + BOTTOMLINE[clef] - tonic, 7); }
        //the leading note has to go up, and the seventh has to come down. Returns where a note has to go next, if it matters
        function resolves(position, at) {
            while (chords[at + 1] && chords[at + 1].name === 'V7' && chords[at].name === 'V7') { at++; }
            if (!chords[at + 1] || chords[at + 1].name !== 'I' || ['V', 'V7', 'vii'].indexOf(chords[at].name) < 0) { return null; }
            return degree(position) === 6 ? position + 1 : degree(position) === 3 ? position - 1 : null;
        }
        var notes = [], last = low + 2 + Math.floor(chance(player + year) * (high - low - 3));
        chords.forEach(function (chord, at) {
            if (at && chord.name === 'V7' && chords[at - 1].name === 'V7') { notes.push(last); return; }      //held
            var must = at && !isbass ? resolves(last, at - 1) : null, best = null, bestCost = Infinity;
            for (var p = low; p <= high; p++) {
                if (isbass ? degree(p) !== chord.bass : chord.notes.indexOf(degree(p)) < 0) { continue; }
                if (must !== null && p !== must) { continue; }
                var next = resolves(p, at);
                if (!isbass && next !== null && (next < low || next > high)) { continue; }
                //small steps are best, then staying near the middle. The random part is what makes each player's line different
                var move = Math.abs(p - last);
                var cost = (move || 1.8) + 0.25 * Math.abs(p - (low + high) / 2) + (isbass ? 0 : 2.5 * chance([player, year, at, p].join()) + (degree(p) === 6 ? 0.8 : 0));
                if (cost < bestCost) { best = p; bestCost = cost; }
            }
            notes.push(best);
            last = best;
        });
        return {
            clef: clef, fifths: KEY.fifths + transpose.fifths, notes: notes, chords: chords,
            //the next note of the chord above (or below, at the top of the stave), for an extra session in the same period
            grace: function (at) {
                for (var up = notes[at] + 1; up <= 9; up++) { if (chords[at].notes.indexOf(degree(up)) >= 0) { return up; } }
                for (var down = notes[at] - 1; ; down--) { if (chords[at].notes.indexOf(degree(down)) >= 0) { return down; } }
            }
        };
    }

    //Where the sharps or flats of a key signature go, as positions on the stave
    function signature(clef, fifths) {
        var treble = fifths > 0 ? [8, 5, 9, 6] : [4, 7, 3, 6];
        return treble.slice(0, Math.abs(fifths)).map(function (p) { return p - { treble: 0, alto: 1, bass: 2 }[clef]; });
    }

    return { BEATS: BEATS, phrases: phrases, part: part, signature: signature };
})();
