#!/usr/bin/env python3
"""Command line tool for scheduling a day of camp. Run with --help, or see scripts/README.md.

Commands that change something only show what they would do, unless --apply is given.
Groups are left unconfirmed. Only the confirm command confirms them, and nothing here changes a group once it is confirmed.
People that someone else seated are never moved, unless they are named with --with-permission.

Nothing about a particular camp belongs in this file. Instruments, templates, periods and locations come from the database,
and anything else a camp wants comes from the rules in its guide (see Rules in campdb.py).
"""
import argparse
import collections
import datetime
import random
import re
import sys
import types

from campdb import Rules, ToolError, clean, connect, latestbackup, parsenow, takebackup

ACTOR = types.SimpleNamespace(userid=None, firstname='AI', lastname='scheduler')
CREATED = 'Created the group'
# these go in the history, so that a place a person asked for is still treated as theirs the next time this runs
PERMITTED = 'With permission from a person, moved: '
GROUPPERMITTED = 'Moved the group with permission from a person'


class Camp:
    """Everything in the database that scheduling needs, read in one go."""

    def __init__(self, m, session, now, rules):
        self.m, self.session, self.now, self.rules = m, session, now, rules
        self.instruments = [i for i in m.instrumentlist]
        self.users = {u.userid: u for u in session.query(m.user).all()}
        self.periods = {p.periodid: p for p in session.query(m.period).all()}
        self.locations = {l.locationid: l for l in session.query(m.location).all()}
        self.musics = {x.musicid: x for x in session.query(m.music).all()}
        self.groups = {g.groupid: g for g in session.query(m.group).all()}
        self.templates = session.query(m.grouptemplate).order_by(m.grouptemplate.grouptemplatename).all()
        rules.check(self.instruments, [l.locationname for l in self.locations.values()])
        self.plays = collections.defaultdict(dict)     # userid: {instrument name: instrument}
        for i in session.query(m.instrument).filter(m.instrument.isactive == 1).all():
            self.plays[i.userid][i.instrumentname] = i
        self.seats = collections.defaultdict(list)     # groupid: [(userid, instrument name)]
        self.busy = {}                                 # (periodid, userid): group
        for a in session.query(m.groupassignment).order_by(m.groupassignment.groupassignmentid).all():
            self.seats[a.groupid].append((a.userid, a.instrumentname))
            g = self.groups.get(a.groupid)
            if g is not None and g.periodid:
                self.busy[g.periodid, a.userid] = g
        names = collections.Counter(self.fullname(u) for u in self.users.values() if u.isactive == 1)
        self.duplicates = {n for n, count in names.items() if count > 1}

    @staticmethod
    def fullname(u):
        return re.sub(r'\s+', ' ', '%s %s' % (u.firstname or '', u.lastname or '')).strip()

    def name(self, userid):
        name = self.fullname(self.users[userid])
        return '%s#%s' % (name, userid[:8]) if name in self.duplicates else name

    def level(self, userid, instrumentname):
        i = self.plays[userid].get(instrumentname)
        return int(i.level or 0) if i else 0

    def isprimary(self, userid, instrumentname):
        i = self.plays[userid].get(instrumentname)
        return bool(i and i.isprimary)

    def player(self, userid, instrumentname):
        return '%s L%s%s' % (self.name(userid), self.level(userid, instrumentname), '' if self.isprimary(userid, instrumentname) else ' (secondary)')

    def chairs(self, g):
        return {i: int(getattr(g, i) or 0) for i in self.instruments if int(getattr(g, i) or 0)}

    def empty(self, g):
        """The chairs that still need a player, leaving out any that only a person fills."""
        seated = collections.Counter(i for u, i in self.seats[g.groupid])
        return {i: n - seated[i] for i, n in self.chairs(g).items() if n > seated[i] and i not in self.rules.leave_empty}

    def here(self, userid, p):
        u = self.users[userid]
        return u.isactive == 1 and u.arrival <= p.starttime and u.departure >= p.endtime

    def isabsent(self, userid, p):
        g = self.busy.get((p.periodid, userid))
        return g is not None and g.groupname == 'absent'

    def players(self, p):
        """Everyone who plays an instrument and is at camp and not marked absent in this period."""
        return [u for u in self.users if self.here(u, p) and not self.isabsent(u, p)
                and any(i not in self.rules.leave_empty and int(x.level or 0) > 0 for i, x in self.plays[u].items())]

    def free(self, p):
        return [u for u in self.players(p) if (p.periodid, u) not in self.busy]

    def groupsin(self, p):
        return sorted((g for g in self.groups.values() if g.periodid == p.periodid and g.groupname != 'absent'),
                      key=lambda g: (not g.iseveryone, -len(self.seats[g.groupid]), g.groupid))

    def event(self, p):
        return next((g for g in self.groupsin(p) if g.iseveryone), None)

    def playing(self, p):
        """Whether this is a normal playing period: not a meal, and nothing is on for the whole camp."""
        return p.meal != 1 and self.event(p) is None

    def large(self):
        """The templates that are marked as large on the website, such as orchestras."""
        return [t for t in self.templates if t.size == 'L']

    def islarge(self, g):
        return clean(g.groupname) in {clean(t.grouptemplatename) for t in self.large()}

    def findtemplate(self, text, choices=None):
        choices = self.templates if choices is None else choices
        found = [t for t in choices if clean(t.grouptemplatename) == clean(text)]
        if not found:
            raise ToolError('There is no template called "%s". There is: %s' % (text, ', '.join(t.grouptemplatename for t in choices)))
        return found[0]

    def templatechairs(self, t):
        return {i: int(getattr(t, i) or 0) for i in self.instruments if int(getattr(t, i) or 0)}

    def isroom(self, l):
        return clean(l.locationname) not in {'none'} | {clean(x) for x in self.rules.not_rooms}

    def day(self, date):
        return sorted((p for p in self.periods.values() if p.starttime.date() == date), key=lambda p: p.starttime)

    def history(self, userid, until=None):
        """The musical groups someone is scheduled in, up to and including a date."""
        return sorted((g for g in self.groups.values() if g.ismusical and g.periodid and g.groupname != 'absent'
                       and (until is None or self.periods[g.periodid].starttime.date() <= until)
                       and any(u == userid and i not in self.rules.leave_empty for u, i in self.seats[g.groupid])),
                      key=lambda g: self.periods[g.periodid].starttime)

    def tallies(self, date):
        """For each player: plays that day, plays so far, playing periods they could have played in, and plays by group name."""
        result = {}
        available = collections.Counter()
        for p in self.periods.values():
            if self.playing(p) and p.starttime.date() <= date:
                available.update(self.players(p))
        played = collections.defaultdict(list)
        for g in self.groups.values():
            if g.ismusical and g.periodid and g.groupname != 'absent' and self.periods[g.periodid].starttime.date() <= date:
                for u, i in self.seats[g.groupid]:
                    if i not in self.rules.leave_empty:
                        played[u].append(g)
        for u in self.users:
            result[u] = types.SimpleNamespace(
                today=sum(self.periods[g.periodid].starttime.date() == date for g in played[u]),
                total=len(played[u]), available=available[u],
                rate=len(played[u]) / available[u] if available[u] else 0,
                names=collections.Counter(clean(g.groupname) for g in played[u]))
        return result

    def adjustedplays(self, date):
        """Each player's plays so far, plus the same credit that autofill gives for periods they weren't at camp for.
        They are compared with everyone of their level who has the same primary instrument."""
        periods = [p for p in self.periods.values() if p.starttime.date() <= date]
        plays, absences = set(), set()
        for p in periods:
            for g in self.groups.values():
                if g.periodid == p.periodid and (g.ismusical or g.groupname == 'absent'):
                    (absences if g.groupname == 'absent' else plays).update(
                        (u, p.periodid) for u, i in self.seats[g.groupid] if g.groupname == 'absent' or i not in self.rules.leave_empty)
        stays = {u: (x.arrival, x.departure) for u, x in self.users.items()}
        mains = {u: next((i for i, x in self.plays[u].items() if x.isprimary), None) for u in self.users}
        levels = {u: self.level(u, mains[u]) for u in self.users}
        result = collections.Counter(u for u, p in plays)
        for main in set(mains.values()):
            userids = [u for u in self.users if mains[u] == main]
            peers = [u for u in userids if self.users[u].isactive == 1]
            result.update(self.m.missedcredits(userids, peers, periods, stays, levels, plays, absences))
        return result

    def turns(self, instrumentname, userids, low, high, primary, name=None, chairs=None):
        """Players in the order that autofill would pick them for an instrument, in a group with this name and these chairs."""
        draft = self.m.group(groupname=name, **{i: (chairs or {}).get(i, 0) for i in self.instruments})
        return self.m.rankplayers(self.session, draft, instrumentname, low, high, int(primary), userids)

    def musicname(self, g):
        x = self.musics.get(g.musicid)
        return '%s - %s' % (x.composer, x.musicname) if x else (g.musicwritein or '')

    def label(self, p):
        return '%s %s-%s %s [period %s]' % (p.starttime.strftime('%a %d %b'), p.starttime.strftime('%H:%M'), p.endtime.strftime('%H:%M'), p.periodname, p.periodid)

    def locationproblems(self, chairs, l, others=()):
        """Why a group with these chairs can't go in this location. Others are the groups already in the period."""
        problems = []
        place = clean(l.locationname)
        if place == 'none':
            return problems
        if any(g.locationid == l.locationid for g in others):
            problems.append('%s is already being used' % l.locationname)
        for i, n in chairs.items():
            if n and place in map(clean, self.rules.not_allowed.get(i, [])):
                problems.append('%s cannot go to %s' % (i, l.locationname))
            if n and i in self.rules.only_allowed and place not in map(clean, self.rules.only_allowed[i]):
                problems.append('%s can only go to %s, not %s' % (i, ' or '.join(self.rules.only_allowed[i]), l.locationname))
        for i in chairs:
            if chairs[i] and getattr(l, i) == 0:
                problems.append('%s is not allowed in %s' % (i, l.locationname))
        return problems

    def findperson(self, text):
        text = text.strip()
        if re.fullmatch(r'(.*#)?[0-9a-f-]{8,36}', text):
            found = [u for u in self.users if u.startswith(text.split('#')[-1])]
        else:
            found = [k for k, u in self.users.items() if u.isactive == 1 and clean(self.fullname(u)) == clean(text)]
        if not found:
            near = [self.name(k) for k, u in self.users.items() if u.isactive == 1 and clean(text).split(' ')[0] in clean(self.fullname(u))]
            raise ToolError('Nobody active is called "%s".%s' % (text, ' Did you mean: %s?' % ', '.join(sorted(near)) if near else ''))
        if len(found) > 1:
            raise ToolError('More than one person is called "%s": use one of %s' % (text, ', '.join(self.name(u) for u in found)))
        return found[0]

    def findperiod(self, text, date=None):
        if str(text).isdigit() and int(text) in self.periods:
            return self.periods[int(text)]
        raise ToolError('There is no period %s. Use the number shown in square brackets by the "day" command.' % text)

    def findgroup(self, text):
        g = self.groups.get(int(text))
        if g is None:
            raise ToolError('There is no group %s.' % text)
        return g

    def findlocation(self, text):
        found = [l for l in self.locations.values() if clean(l.locationname) == clean(text)]
        if not found:
            raise ToolError('There is no location called "%s". There is: %s' % (text, ', '.join(l.locationname for l in self.locations.values())))
        return found[0]

    def findinstrument(self, text):
        found = [i for i in self.instruments if i.lower() == text.strip().lower().replace(' ', '')]
        if not found:
            raise ToolError('There is no instrument called "%s". There is: %s' % (text, ', '.join(self.instruments)))
        return found[0]

    def seat(self, text):
        person, separator, instrumentname = text.rpartition(':')
        if not separator:
            raise ToolError('Write each player as "Name:Instrument", not "%s".' % text)
        return self.findperson(person), self.findinstrument(instrumentname)

    def readchairs(self, text):
        chairs = {}
        for part in text.split(','):
            i, separator, n = part.partition('=')
            if not separator or not n.strip().isdigit():
                raise ToolError('Write chairs as "Instrument=2,Instrument=1", not "%s".' % text)
            chairs[self.findinstrument(i)] = int(n)
        return chairs


def say(text=''):
    print(text)


def showgroup(camp, g, indent='  '):
    p = camp.periods.get(g.periodid)
    l = camp.locations.get(g.locationid)
    details = [g.status or 'no status', l.locationname if l else 'NO LOCATION', 'levels %s-%s' % (g.minimumlevel or 'auto', g.maximumlevel or 'auto')]
    if camp.musicname(g):
        details.append('music: ' + camp.musicname(g))
    if g.groupdescription:
        details.append('note: ' + g.groupdescription)
    say('%s#%s %s (%s)' % (indent, g.groupid, g.groupname, '; '.join(details)))
    if g.iseveryone:
        say('%s    for the whole camp' % indent)
        return
    roster = collections.defaultdict(list)
    for u, i in camp.seats[g.groupid]:
        roster[i].append(camp.player(u, i) if i else camp.name(u))
    if roster:
        say('%s    %s' % (indent, ' | '.join('%s: %s' % (i or 'No instrument', ', '.join(roster[i])) for i in camp.instruments + [None] if i in roster)))
    empty = camp.empty(g)
    if empty:
        say('%s    EMPTY CHAIRS: %s' % (indent, ', '.join('%s x%s' % e for e in empty.items())))
    if forperson(camp, g):
        say('%s    To be chosen by a person: %s' % (indent, ', '.join(forperson(camp, g))))
    if roster and g.periodid and g.status != 'Confirmed':
        ourseats = seatedbytool(camp, g)
        theirs = [camp.name(u) for u, i in camp.seats[g.groupid] if u not in ourseats]
        if theirs:
            say('%s    Seated by a person, so ask before moving: %s' % (indent, 'everyone' if not ourseats else ', '.join(theirs)))


def forperson(camp, g):
    """The empty chairs that this tool isn't allowed to fill."""
    return [i for i, n in camp.chairs(g).items() if i in camp.rules.leave_empty and n > sum(x == i for u, x in camp.seats[g.groupid])]


def finddate(camp, text):
    if text in (None, 'tomorrow'):
        return camp.now.date() + datetime.timedelta(days=1)
    if text == 'today':
        return camp.now.date()
    return parsenow(text).date()


# ---- commands that only read ----

def day(camp, args):
    date = finddate(camp, args.date)
    periods = camp.day(date)
    if not periods:
        raise ToolError('There are no periods on %s. Camp runs from %s to %s.' % (date, min(p.starttime for p in camp.periods.values()), max(p.endtime for p in camp.periods.values())))
    for p in periods:
        groups = camp.groupsin(p)
        if p.meal == 1 and all(g.iseveryone for g in groups):
            continue
        absent = [camp.name(u) for (period, u), g in camp.busy.items() if period == p.periodid and g.groupname == 'absent']
        say('\n== %s%s' % (camp.label(p), '' if camp.playing(p) else ' - NOT A NORMAL PLAYING PERIOD'))
        say('  %s of %s players are playing.%s' % (len(set(camp.players(p)) - set(camp.free(p))), len(camp.players(p)), ' Absent: %s' % ', '.join(absent) if absent else ''))
        for g in groups:
            showgroup(camp, g)
        if camp.playing(p):
            used = {g.locationid for g in groups}
            say('  Free locations: %s' % ', '.join('%s (%s)' % (l.locationname, l.capacity) for l in camp.locations.values()
                                                   if l.locationid not in used and clean(l.locationname) != 'none'))


def free(camp, args):
    p = camp.findperiod(args.period)
    date = p.starttime.date()
    tallies = camp.tallies(date)
    everyone = camp.free(p)
    say('%s: %s of %s players are free' % (camp.label(p), len(everyone), len(camp.players(p))))
    say('Each player: level, plays that day / plays so far / adjusted plays. * is a secondary instrument.')
    say('At each level, primary instruments and then the fewest adjusted plays are first, as in autofill. Adjusted adds what the average player of their instrument and level played in the periods they were not at camp for.')
    maximum = int(camp.m.getconfig('MaximumLevel'))
    for i in camp.instruments:
        found = [u for u in everyone if i in camp.plays[u] and i not in camp.rules.leave_empty and camp.level(u, i) >= camp.rules.lowest_level]
        if found:
            ranked = sorted(camp.turns(i, found, camp.rules.lowest_level, maximum, False), key=lambda r: (-r.isprimary, -camp.level(r.userid, i)))
            say('  %s: %s' % (i, ', '.join('%s%s L%s %s/%s/%.1f' % (camp.name(r.userid), '' if r.isprimary else '*', camp.level(r.userid, i), tallies[r.userid].today, r.playcount, r.adjustedplaycount) for r in ranked)))


def waiting(camp):
    return sorted((g for g in camp.groups.values() if not g.periodid and g.groupname != 'absent' and not g.iseveryone),
                  key=lambda g: g.requesttime or datetime.datetime.min)


def beginners(camp, g):
    return [camp.name(u) for u, i in camp.seats[g.groupid] if i and i not in camp.rules.leave_empty and camp.level(u, i) < camp.rules.lowest_level]


def levelrange(camp, g):
    levels = [camp.level(u, i) for u, i in camp.seats[g.groupid] if i and i not in camp.rules.leave_empty]
    if not levels:
        return None
    return min(levels), max(levels)


def requests(camp, args):
    """Shows the waiting requests, and for each one how it fits in each playing period of the day."""
    date = finddate(camp, args.date)
    periods = [p for p in camp.day(date) if camp.playing(p)]
    tallies = camp.tallies(date)
    playdays = sorted({p.starttime.date() for p in camp.periods.values() if camp.playing(p)})
    shown = waiting(camp)
    ourseats = {}     # groupid: the people this tool seated
    say('%s requests are waiting. Oldest first.' % len(shown))
    for g in shown:
        seated = camp.seats[g.groupid]
        requester = camp.users.get(g.requesteduserid)
        asked = sum(x.requesteduserid == g.requesteduserid and bool(x.periodid) for x in camp.groups.values()) if requester else 0
        say('\n#%s %s - by %s on %s (they have had %s other requests scheduled)%s' % (
            g.groupid, g.groupname, camp.fullname(requester) if requester else 'unknown', g.requesttime.strftime('%a %d %b') if g.requesttime else '?', asked,
            '; music: ' + camp.musicname(g) if camp.musicname(g) else ''))
        if g.groupdescription:
            say('   note: %s' % g.groupdescription)
        say('   Named: %s' % (', '.join('%s: %s (%s today)' % (i, camp.player(u, i) if i else camp.name(u), tallies[u].today) for u, i in seated) or 'nobody'))
        if beginners(camp, g):
            say('   FOR A PERSON TO SCHEDULE: below level %s: %s' % (camp.rules.lowest_level, ', '.join(beginners(camp, g))))
            continue
        empty = camp.empty(g)
        if empty:
            say('   Empty: %s' % ', '.join('%s x%s' % e for e in empty.items()))
        possible = [d for d in playdays if d >= date and any(all(camp.here(u, p) and not camp.isabsent(u, p) for u, i in seated) for p in camp.day(d) if camp.playing(p))]
        if len(possible) <= 2:
            say('   %s' % ('LAST CHANCE: everyone named is only here together on %s' % ', '.join(d.strftime('%a %d') for d in possible) if possible else 'IMPOSSIBLE: the people named are not at camp together again'))
        levels = levelrange(camp, g)
        for p in periods:
            blocked = []
            for u, i in seated:
                other = camp.busy.get((p.periodid, u))
                if not camp.here(u, p):
                    blocked.append('%s is not at camp' % camp.name(u))
                elif other is not None and other.groupname == 'absent':
                    blocked.append('%s is absent' % camp.name(u))
                elif other is not None:
                    if other.groupid not in ourseats:
                        ourseats[other.groupid] = seatedbytool(camp, other)
                    why = ' (confirmed)' if other.status == 'Confirmed' else '' if u in ourseats[other.groupid] else ' (seated by a person, so ask before moving)'
                    blocked.append('%s is in %s #%s%s' % (camp.name(u), other.groupname, other.groupid, why))
            if g.musicid and any(o.musicid == g.musicid for o in camp.groupsin(p)):
                blocked.append('the music is being used')
            if blocked:
                say('   %s [%s]: blocked - %s' % (p.periodname, p.periodid, '; '.join(blocked)))
                continue
            short = []
            for i, n in empty.items():
                found = [u for u in camp.free(p) if i in camp.plays[u] and u not in [s[0] for s in seated]
                         and (levels is None or levels[0] - 1 <= camp.level(u, i) <= levels[1] + 1) and camp.level(u, i) >= camp.rules.lowest_level]
                short.append('%s: %s for %s' % (i, len(found), n))
                if len(found) < n:
                    short[-1] += ' NOT ENOUGH'
            say('   %s [%s]: %s%s' % (p.periodname, p.periodid, 'NOT ENOUGH PLAYERS' if any('NOT' in s for s in short) else 'FITS', ' - free players of a similar level: ' + ', '.join(short) if short else ''))


def showplayer(camp, args):
    u = camp.findperson(args.name)
    person = camp.users[u]
    say('%s (%s), at camp %s to %s' % (camp.name(u), person.agecategory, person.arrival, person.departure))
    say('Plays %s' % ', '.join('%s L%s%s' % (i, x.level, '' if x.isprimary else ' (secondary)') for i, x in camp.plays[u].items()))
    for p in sorted(camp.periods.values(), key=lambda p: p.starttime):
        g = camp.busy.get((p.periodid, u))
        if g is not None:
            say('  %s: %s #%s%s' % (camp.label(p), g.groupname, g.groupid, ''.join(' on ' + i for x, i in camp.seats[g.groupid] if x == u and i)))


def fairness(camp, args):
    date = finddate(camp, args.date)
    tallies = camp.tallies(date)
    playing = [p for p in camp.day(date) if camp.playing(p)]
    large = [t.grouptemplatename for t in camp.large()]
    here = [u for u in camp.users if any(u in camp.players(p) for p in playing)]
    adjusted = camp.adjustedplays(date)
    say('Players at camp on %s, least played first. The percentage is the share of the periods they were free for that they have played in.' % date)
    say('Adjusted adds what the average player of their instrument and level played in the periods they were not at camp for, so late arrivals can be compared with everyone else.')
    for u in sorted(here, key=lambda u: (adjusted[u], tallies[u].rate)):
        t = tallies[u]
        main = next(((i, x.level) for i, x in camp.plays[u].items() if x.isprimary), ('no primary', ''))
        say('  adjusted=%.1f  %3.0f%% %s/%s today=%s  %s, %s L%s, %s  %s' % (
            adjusted[u], 100 * t.rate, t.total, t.available, t.today, camp.name(u), main[0], main[1], camp.users[u].agecategory,
            ', '.join(['%s: %s' % (n, t.names[clean(n)]) for n in large] + ['other: %s' % (t.total - sum(t.names[clean(n)] for n in large))])))


def templates(camp, args):
    for t in camp.templates:
        l = camp.locations.get(t.defaultlocationid)
        say('%s (%s): levels %s-%s, %s; %s' % (t.grouptemplatename, 'large' if t.size == 'L' else 'small', t.minimumlevel or 'auto', t.maximumlevel or 'auto', l.locationname if l else 'no location',
                                              ', '.join('%s=%s' % x for x in camp.templatechairs(t).items())))


def findmusic(camp, args):
    wanted = camp.readchairs(args.chairs) if args.chairs else None
    found = [x for x in camp.musics.values() if x.isactive != 0
             and (not args.search or args.search.lower() in ('%s %s %s' % (x.composer, x.musicname, x.arrangement)).lower())
             and (wanted is None or {i: int(getattr(x, i) or 0) for i in camp.instruments if int(getattr(x, i) or 0)} == wanted)]
    used = collections.Counter(g.musicid for g in camp.groups.values() if g.periodid)
    say('%s found' % len(found))
    for x in sorted(found, key=lambda x: (used[x.musicid], str(x.composer)))[:args.limit]:
        say('  music %s: %s - %s (%s), scheduled %s times' % (x.musicid, x.composer, x.musicname, ' '.join('%s=%s' % (i, getattr(x, i)) for i in camp.instruments if int(getattr(x, i) or 0)), used[x.musicid]))


def review(camp, args):
    """Checks a whole day, and says what a person still has to do."""
    date = finddate(camp, args.date)
    tallies = camp.tallies(date)
    adjusted = camp.adjustedplays(date)
    problems, notes = [], []
    periods = [p for p in camp.day(date) if camp.playing(p)]
    for p in periods:
        groups = [g for g in camp.groupsin(p) if not g.iseveryone]
        players, unused = camp.players(p), camp.free(p)
        say('%s: %s of %s players playing (%.0f%%) in %s groups' % (camp.label(p), len(players) - len(unused), len(players), 100 * (len(players) - len(unused)) / max(1, len(players)), len(groups)))
        spare = collections.Counter(next((i for i, x in camp.plays[u].items() if x.isprimary), 'no primary') for u in unused)
        say('   free: %s' % (', '.join('%s %s' % (n, i) for i, n in spare.most_common()) or 'nobody'))
        everyone = collections.Counter(u for g in camp.groups.values() if g.periodid == p.periodid for u, i in camp.seats[g.groupid])
        problems += ['%s: %s is in more than one group' % (p.periodname, camp.name(u)) for u, n in everyone.items() if n > 1]
        music = collections.Counter(g.musicid for g in groups if g.musicid)
        problems += ['%s: the same music is in more than one group: %s' % (p.periodname, camp.musics[x].musicname) for x, n in music.items() if n > 1]
        for g in groups:
            title = '%s #%s %s' % (p.periodname, g.groupid, g.groupname)
            seated = camp.seats[g.groupid]
            chairs = camp.chairs(g)
            if camp.empty(g):
                problems.append('%s: empty chairs: %s' % (title, ', '.join('%s x%s' % e for e in camp.empty(g).items())))
            if forperson(camp, g):
                notes.append('%s: choose a %s' % (title, ', '.join(forperson(camp, g))))
            for i, n in collections.Counter(i for u, i in seated if i).items():
                if n > chairs.get(i, 0):
                    problems.append('%s: %s players for %s %s chairs' % (title, n, chairs.get(i, 0), i))
            l = camp.locations.get(g.locationid)
            if l is None:
                problems.append('%s: no location' % title)
            else:
                problems += ['%s: %s' % (title, x) for x in camp.locationproblems(chairs, l, [o for o in groups if o is not g])]
                if not camp.isroom(l):
                    notes.append('%s: has no real room (%s)' % (title, l.locationname))
                elif l.capacity and len(seated) > l.capacity and not any(clean(t.grouptemplatename) == clean(g.groupname) and t.defaultlocationid == l.locationid for t in camp.templates):
                    notes.append('%s: %s players, but %s holds %s' % (title, len(seated), l.locationname, l.capacity))
            for u, i in seated:
                if not camp.here(u, p):
                    problems.append('%s: %s is inactive or not at camp' % (title, camp.name(u)))
                if i and i not in camp.plays[u]:
                    problems.append('%s: %s does not play %s' % (title, camp.name(u), i))
            levels = levelrange(camp, g)
            if levels and g.ismusical and not camp.islarge(g) and levels[1] - levels[0] > 1:
                notes.append('%s: mixed levels, %s to %s' % (title, *levels))
            secondary = [camp.player(u, i) + ' on ' + i for u, i in seated if i and i in camp.plays[u] and i not in camp.rules.leave_empty and not camp.isprimary(u, i)]
            if secondary and g.ismusical:
                notes.append('%s: secondary instruments: %s' % (title, ', '.join(secondary)))
    everyone = {u for p in periods for u in camp.players(p)}
    say('Plays per person on the day: %s' % ', '.join('%s people play %s' % (n, k) for k, n in sorted(collections.Counter(tallies[u].today for u in everyone).items())))
    idle = sorted((u for u in everyone if tallies[u].today == 0 and any(i not in camp.rules.leave_empty and camp.level(u, i) >= camp.rules.lowest_level for i in camp.plays[u])), key=lambda u: adjusted[u])
    say('Not playing at all, leaving out anyone below level %s: %s' % (camp.rules.lowest_level, ', '.join('%s (%s, %.1f adjusted plays so far)' % (camp.name(u), '/'.join('%s L%s' % (i, x.level) for i, x in camp.plays[u].items() if x.isprimary) or 'no primary', adjusted[u]) for u in idle) or 'nobody'))
    say('\nPROBLEMS TO FIX (%s)' % len(problems))
    for x in problems:
        say('  - ' + x)
    say('\nFOR A PERSON TO CHECK (%s)' % len(notes))
    for x in notes:
        say('  - ' + x)
    say('\n%s requests are still waiting.' % len(waiting(camp)))


def suggest(camp, args):
    """Finds small groups that get as many of the free players as possible playing, at similar levels and fairly."""
    p = camp.findperiod(args.period)
    others = camp.groupsin(p)
    tallies = camp.tallies(p.starttime.date())
    excluded = {camp.findperson(x) for x in args.exclude or []}
    everyone = [u for u in camp.free(p) if u not in excluded and (args.max_today is None or tallies[u].today < args.max_today)]
    pool = collections.defaultdict(list)
    for u in everyone:
        for i, x in camp.plays[u].items():
            if i not in camp.rules.leave_empty and int(x.level or 0) >= max(camp.rules.lowest_level, args.min_level) and (x.isprimary or args.secondaries):
                pool[i].append(u)
    rooms = [l for l in camp.locations.values() if l.capacity and l.autoallocate != 0 and camp.isroom(l)
             and l.locationid not in {g.locationid for g in others} and clean(l.locationname) not in {clean(x) for x in args.keep_free or []}]
    limit = min(args.groups or len(rooms), len(rooms))
    # the small templates on the website, or only the ones asked for, and any extra ones that were described
    wanted = [camp.findtemplate(x) for x in args.template] if args.template else [] if args.formation else [t for t in camp.templates if t.size == 'S']
    formations = [(t.grouptemplatename, camp.templatechairs(t)) for t in wanted]
    for text in args.formation or []:
        name, separator, chairs = text.partition(':')
        if not separator:
            raise ToolError('Write each formation as "Name:Instrument=2,Instrument=1", not "%s".' % text)
        formations.append((name.strip(), {i: n for i, n in camp.readchairs(chairs).items() if n}))
    formations = [f for f in formations if f[1] and all(len(pool[i]) >= n for i, n in f[1].items())]
    # these don't change between tries, so are only worked out once
    level = {(u, i): camp.level(u, i) for i in pool for u in pool[i]}
    maximum = int(camp.m.getconfig('MaximumLevel'))
    # whose turn it is, from the app's autofill, for every kind of group and range of levels that is tried below
    turns = {}
    for name, chairs in formations:
        for i in chairs:
            for low in range(1, maximum + 1):
                able = [u for u in pool[i] if low <= level[u, i] <= low + args.spread]
                if able:
                    turns[name, i, low] = {r.userid: r for r in camp.turns(i, able, max(low, camp.rules.lowest_level, args.min_level), low + args.spread, not args.secondaries, name, chairs)}
    order = {key: {u: camp.m.turnorder(r) for u, r in ranked.items()} for key, ranked in turns.items()}
    # for comparing whole sets of groups: it is better to use people who have had fewer turns, and worse to use secondary instruments
    most = max([r.adjustedplaycount for ranked in turns.values() for r in ranked.values()] + [1])
    penalty = {key: {u: r.adjustedgroupcount + 3 * r.adjustedplaycount / most + (0 if r.isprimary else 5) for u, r in ranked.items()} for key, ranked in turns.items()}
    suitable = {}
    for name, chairs in formations:
        fits = sorted((l for l in rooms if l.capacity >= sum(chairs.values()) and not camp.locationproblems(chairs, l)), key=lambda l: l.capacity)
        liked = {clean(l) for i in chairs for l in camp.rules.prefer.get(i, [])}
        fits.sort(key=lambda l: clean(l.locationname) not in liked)
        suitable[name] = [l.locationid for l in fits]
    rng = random.Random(args.seed)
    best = (float('-inf'), [])
    for attempt in range(args.tries):
        used, picked, score, spare = set(), [], 0.0, {l.locationid for l in rooms}
        choices = list(formations)
        while len(picked) < limit and choices:
            name, chairs = rng.choice(choices)
            low = rng.randint(1, maximum)
            seats = []
            for i, n in chairs.items():
                taken = {s[0] for s in seats}
                # whoever's turn it is, like autofill. Only ties are broken at random
                able = sorted((turn, rng.random(), u) for u, turn in order.get((name, i, low), {}).items() if u not in used and u not in taken)
                if len(able) < n:
                    break
                seats += [(u, i) for turn, x, u in able[:n]]
            else:
                l = next((l for l in suitable[name] if l in spare), None)
                if l is not None:
                    spare.remove(l)
                    used |= {u for u, i in seats}
                    picked.append((name, chairs, seats, camp.locations[l]))
                    levels = [level[seat] for seat in seats]
                    score += 10 * len(seats) - 3 * (max(levels) - min(levels)) - sum(penalty[name, i, low][u] for u, i in seats)
                    continue
            if rng.random() < 0.15:
                choices.remove(next(f for f in choices if f[0] == name))
        if score > best[0]:
            best = (score, picked)
    say('%s: %s players to choose from and %s free rooms. This gets %s more people playing in %s groups.' % (camp.label(p), len(everyone), len(rooms), sum(len(g[2]) for g in best[1]), len(best[1])))
    for name, chairs, seats, l in best[1]:
        levels = [camp.level(u, i) for u, i in seats]
        say('\n%s in %s: %s' % (name, l.locationname, ', '.join('%s: %s (%s today)' % (i, camp.player(u, i), tallies[u].today) for u, i in seats)))
        say('  create --period %s --name "%s" --location "%s" --min %s --max %s --players "%s"' % (
            p.periodid, name, l.locationname, min(levels), max(levels), ','.join('%s:%s' % (camp.name(u), i) for u, i in seats)))
    used = {u for g in best[1] for u, i in g[2]}
    say('\nStill free: %s' % (', '.join(sorted('%s (%s)' % (camp.name(u), next((i for i, x in camp.plays[u].items() if x.isprimary), 'no primary')) for u in everyone if u not in used)) or 'nobody'))


def showgroups(camp, args):
    for text in args.group:
        g = camp.findgroup(text)
        say(camp.label(camp.periods[g.periodid]) if g.periodid else 'No period')
        showgroup(camp, g)
        for entry in g.gethistory(camp.session):
            say('      %s, %s: %s' % (entry['time'], entry['user'], '; '.join(entry['changes'])))


def backup(camp, args):
    say('Backed up to %s' % takebackup(camp.m, camp.session))


# ---- commands that change things ----

class Change:
    """A change to one or more groups. Locks everything first and writes the history, the same way as the group editor on the website."""

    def __init__(self, camp, groups=(), periods=()):
        self.camp, m = camp, camp.m
        session = camp.session
        ids = [g.groupid for g in groups]
        m.lockperiods(session, *{p.periodid for p in periods if p} | {g.periodid for g in groups if g.periodid})
        self.groups = m.lockgroups(session, *ids)
        if len(self.groups) != len(set(ids)):
            raise ToolError('Someone just deleted that group.')
        # what was read before the lock may be out of date by now
        session.expire_all()
        camp.__init__(m, session, camp.now, camp.rules)
        for g in self.groups:
            check(camp, g)
        for p in [p for p in periods if p] + [camp.periods[g.periodid] for g in self.groups if g.periodid]:
            if p.starttime <= camp.now:
                raise ToolError('%s has already started.' % camp.label(p))
        self.before = {g.groupid: g.snapshot(session) for g in self.groups}

    def new(self, **values):
        g = self.camp.m.group(ismusical=1, iseveryone=0, status='Queued', requesttime=datetime.datetime.now(), version=0, noinstrument=0,
                              **{**{i: 0 for i in self.camp.instruments}, **values})
        self.camp.session.add(g)
        self.camp.session.flush()
        self.groups.append(g)
        self.before[g.groupid] = None
        self.camp.groups[g.groupid] = g
        return g

    def finish(self, *notes, confirming=False):
        session = self.camp.session
        session.flush()
        for g in self.groups:
            if g.status == 'Confirmed' and not confirming:
                raise ToolError('Only the confirm command can confirm a group.')
            g.version = (g.version or 0) + 1
            g.addhistory(session, ACTOR, self.before[g.groupid], notes)
        session.flush()


def ours(entry):
    return entry['user'] == '%s %s' % (ACTOR.firstname, ACTOR.lastname)


def seatedbytool(camp, g):
    """The people in a group that this tool chose. If the history doesn't clearly say so, they count as seated by a person."""
    log = g.gethistory(camp.session)
    found = set()
    # nobody else has ever touched the group
    onlyours = bool(log) and CREATED in log[-1]['changes'] and all(ours(e) for e in log)
    for u, i in camp.seats[g.groupid]:
        name = '%s %s' % (camp.users[u].firstname or '', camp.users[u].lastname or '')
        # the history only has names, so it can't tell apart two people who share one
        if camp.fullname(camp.users[u]) in camp.duplicates:
            if onlyours and not any(line.startswith(PERMITTED) and name in line[len(PERMITTED):].split(', ') for e in log for line in e['changes']):
                found.add(u)
            continue
        for e in log:     # newest first, so this stops at whoever last chose this place
            if any(line.startswith(PERMITTED) and name in line[len(PERMITTED):].split(', ') for line in e['changes']):
                break
            if any(line.startswith('Moved %s from ' % name) for line in e['changes']) and not ours(e):
                break
            if any(line.startswith('Added ') and name in [x.rpartition(' (')[0] or x for x in line[6:].split(', ')] for line in e['changes']):
                if ours(e):
                    found.add(u)
                break
    return found


def placedbytool(camp, g):
    """Whether this tool chose the period that a group is in."""
    for e in g.gethistory(camp.session):
        if any(line.startswith(('Period set to ', 'Period changed from ')) for line in e['changes']):
            return ours(e) and GROUPPERMITTED not in e['changes']
    return False


def permission(camp, args, moving):
    """Reads --with-permission. Returns who it names, and the line for the history."""
    permitted = [camp.findperson(x) for x in dict.fromkeys(args.with_permission or [])]
    for u in permitted:
        if u not in moving:
            raise ToolError('--with-permission names %s, but this does not move them.' % camp.name(u))
    names = ['%s %s' % (camp.users[u].firstname or '', camp.users[u].lastname or '') for u in permitted]
    return permitted, [PERMITTED + ', '.join(names)] if names else []


def protect(camp, seats, permitted=()):
    """Refuses to take people out of a place that a person gave them. Seats is a list of (group, userid)."""
    theirs = ['%s in #%s %s' % (camp.name(u), g.groupid, g.groupname) for g, u in seats
              if u not in permitted and any(x == u for x, i in camp.seats[g.groupid]) and u not in seatedbytool(camp, g)]
    if theirs:
        raise ToolError('A person seated %s. Leave them there, or ask the person you are working for. If they agree, add --with-permission "NAME" for each one.' % ', '.join(theirs))


def protectgroup(camp, g, permitted):
    """Refuses to move a whole group out of a period that a person put it in. Returns the lines for the history."""
    if not g.periodid or placedbytool(camp, g):
        return []
    if not permitted:
        raise ToolError('A person put #%s %s in %s. Leave it there, or ask the person you are working for. If they agree, add --move-with-permission.' % (g.groupid, g.groupname, camp.label(camp.periods[g.periodid])))
    return [GROUPPERMITTED]


def check(camp, g):
    if g.status == 'Confirmed':
        raise ToolError('#%s %s is confirmed, so a person has already approved it. Ask them to unconfirm it if it has to change.' % (g.groupid, g.groupname))
    if g.groupname == 'absent' or g.iseveryone:
        raise ToolError('#%s is not a group that can be scheduled.' % g.groupid)


def addseat(camp, g, userid, instrumentname):
    """Seats a player, with all of the checks that the website makes."""
    if instrumentname in camp.rules.leave_empty:
        raise ToolError('Only a person can choose the %s. Leave that chair empty.' % instrumentname)
    if instrumentname not in camp.plays[userid]:
        raise ToolError('%s does not play %s. They play %s.' % (camp.name(userid), instrumentname, ', '.join(camp.plays[userid]) or 'nothing'))
    if camp.level(userid, instrumentname) < camp.rules.lowest_level:
        raise ToolError('%s is level %s on %s. Only a person can put players below level %s in a group.' % (camp.name(userid), camp.level(userid, instrumentname), instrumentname, camp.rules.lowest_level))
    if any(u == userid for u, i in camp.seats[g.groupid]):
        raise ToolError('%s is already in %s.' % (camp.name(userid), g.groupname))
    if g.periodid:
        p = camp.periods[g.periodid]
        if not camp.here(userid, p):
            raise ToolError('%s is inactive or not at camp for %s.' % (camp.name(userid), camp.label(p)))
        other = camp.busy.get((p.periodid, userid))
        if other is not None:
            raise ToolError('%s is %s in %s.' % (camp.name(userid), 'absent' if other.groupname == 'absent' else 'already in %s #%s' % (other.groupname, other.groupid), p.periodname))
        camp.busy[p.periodid, userid] = g
    seated = sum(i == instrumentname for u, i in camp.seats[g.groupid])
    if seated >= int(getattr(g, instrumentname) or 0):
        raise ToolError('%s has no empty %s chair. Add one with "edit --chairs %s=%s".' % (g.groupname, instrumentname, instrumentname, seated + 1))
    camp.seats[g.groupid].append((userid, instrumentname))
    camp.session.add(camp.m.groupassignment(userid=userid, groupid=g.groupid, instrumentname=instrumentname))
    camp.session.flush()


def removeseat(camp, g, userid):
    found = [s for s in camp.seats[g.groupid] if s[0] == userid]
    if not found:
        raise ToolError('%s is not in %s.' % (camp.name(userid), g.groupname))
    if found[0][1] in camp.rules.leave_empty:
        raise ToolError('Only a person can change the %s.' % found[0][1])
    camp.seats[g.groupid].remove(found[0])
    if g.periodid:
        camp.busy.pop((g.periodid, userid), None)
    camp.session.query(camp.m.groupassignment).filter_by(userid=userid, groupid=g.groupid).delete()
    camp.session.flush()
    return found[0][1]


def setlocation(camp, g, l):
    others = [o for o in camp.groupsin(camp.periods[g.periodid]) if o.groupid != g.groupid] if g.periodid else []
    problems = camp.locationproblems(camp.chairs(g), l, others)
    if problems:
        raise ToolError('%s: %s.' % (g.groupname, '; '.join(problems)))
    g.locationid = l.locationid


def setmusic(camp, g, musicid):
    if musicid not in camp.musics:
        raise ToolError('There is no music %s.' % musicid)
    if g.periodid and any(o.musicid == musicid and o.groupid != g.groupid for o in camp.groupsin(camp.periods[g.periodid])):
        raise ToolError('That music is already being used in this period.')
    g.musicid = musicid


def dofill(camp, g, passes, only=None, exclude=()):
    """Runs the app's autofill for each pass in turn. Chairs that only a person fills are left out."""
    m = camp.m
    p = camp.periods[g.periodid]
    for low, high, primary in passes:
        empty = {i: n for i, n in camp.empty(g).items() if not only or i in only}
        if not empty:
            break
        # a copy that isn't saved, like the website's autofill button uses, with only the chairs we want to fill
        draft = m.group(groupid=g.groupid, groupname=g.groupname, musicid=g.musicid, minimumlevel=low or 0, maximumlevel=high or 0,
                        **{i: (int(getattr(g, i) or 0) if i in empty else 0) for i in camp.instruments})
        seat = collections.namedtuple('seat', ['userid', 'instrumentname'])
        seated = [seat(u, i) for u, i in camp.seats[g.groupid] if i not in camp.rules.leave_empty]
        if not (low and high) and not seated:
            raise ToolError('Give --min and --max: there is nobody in the group to work the level out from.')
        draft.minimumlevel = max(camp.rules.lowest_level, draft.getminlevel(camp.session, seated))
        if draft.getmaxlevel(camp.session, seated) < camp.rules.lowest_level:
            raise ToolError('This would need players below level %s. Only a person can put them in a group.' % camp.rules.lowest_level)
        found = m.autofill(camp.session, draft, p, int(primary), seated, list(exclude) + [u for u, i in camp.seats[g.groupid]])
        say('  %s, levels %s to %s: %s' % ('primary instruments' if primary else 'any instrument', draft.getminlevel(camp.session, seated), draft.getmaxlevel(camp.session, seated),
                                          ', '.join('%s %s' % (camp.player(f.userid, f.instrumentname), f.instrumentname) for f in found) or 'nobody found'))
        for f in found:
            addseat(camp, g, f.userid, f.instrumentname)


def readpasses(args, default=(None, None)):
    """The autofill passes that were asked for, in order, as (minimum level, maximum level, primary instruments only)."""
    if args.passes:
        if args.min or args.max or args.any_instrument:
            raise ToolError('Use --pass, or --min, --max and --any-instrument, but not both.')
        found = []
        for text in args.passes:
            match = re.fullmatch(r'(\d+)(?:-(\d+))?(:any)?', text.strip())
            if not match:
                raise ToolError('Write each pass as "2-4", or "2-4:any" to allow secondary instruments, not "%s".' % text)
            found.append((int(match[1]), int(match[2] or match[1]), not match[3]))
        return found
    return [(args.min or default[0], args.max or default[1], not args.any_instrument)]


def excluded(camp, args):
    return [camp.findperson(x) for x in args.exclude or []]


def orchestra(camp, args):
    template = camp.findtemplate(args.template, camp.large())
    name = template.grouptemplatename
    passes = readpasses(args, (template.minimumlevel, template.maximumlevel))
    p = camp.findperiod(args.period)
    # orchestras are often set up ahead of time with their music, and only need their players
    existing = [g for g in camp.groupsin(p) if clean(g.groupname) == clean(name)]
    similar = [g for g in camp.groupsin(p) if clean(name) in clean(g.groupname) and g not in existing]
    if similar and not existing:
        raise ToolError('%s looks like the %s for this period. Fill it with "fill %s --pass ..." instead.' % (', '.join('#%s %s' % (g.groupid, g.groupname) for g in similar), name, similar[0].groupid))
    change = Change(camp, existing, [p])
    if {g.groupid for g in camp.groupsin(p) if clean(g.groupname) == clean(name)} != {g.groupid for g in existing}:
        raise ToolError('Someone else just made a %s. Run this again.' % name)
    if len(existing) > 1:
        raise ToolError('There is more than one %s in this period.' % name)
    if existing:
        g = change.groups[0]
        if args.chairs:
            setchairs(camp, g, camp.readchairs(args.chairs))
    else:
        # the lock above read everything again, so this has to come from there
        template = camp.findtemplate(args.template, camp.large())
        chairs = camp.templatechairs(template)
        chairs.update(camp.readchairs(args.chairs) if args.chairs else {})
        g = change.new(groupname=name, periodid=p.periodid, minimumlevel=passes[0][0] or 0, maximumlevel=passes[0][1] or 0, **chairs)
        camp.seats[g.groupid] = []
    if args.location or not g.locationid:
        l = camp.findlocation(args.location) if args.location else camp.locations.get(camp.findtemplate(args.template, camp.large()).defaultlocationid)
        if existing and l is not None and not args.location and camp.locationproblems(camp.chairs(g), l, [o for o in camp.groupsin(p) if o is not g]):
            say('  It has no location, and its usual one, %s, is not available. Choose one with "edit %s --location".' % (l.locationname, g.groupid))
            l = None
        if l is not None:
            setlocation(camp, g, l)
    dofill(camp, g, passes, exclude=excluded(camp, args))
    change.finish('Filled %s' % name if existing else CREATED)
    showgroup(camp, g)


def setchairs(camp, g, chairs):
    seated = collections.Counter(i for u, i in camp.seats[g.groupid])
    for i, n in chairs.items():
        if n < seated[i]:
            raise ToolError('%s already has %s players on %s. Remove some first.' % (g.groupname, seated[i], i))
        setattr(g, i, n)


def create(camp, args):
    p = camp.findperiod(args.period)
    change = Change(camp, [], [p])
    seats = [camp.seat(x) for x in args.players.split(',')] if args.players else []
    chairs = dict(collections.Counter(i for u, i in seats))
    if args.template:
        chairs = camp.templatechairs(camp.findtemplate(args.template))
    if args.chairs:
        chairs.update(camp.readchairs(args.chairs))
    if not chairs:
        raise ToolError('Give the group some --chairs, --players or a --template.')
    g = change.new(groupname=args.name, periodid=p.periodid, minimumlevel=args.min or 0, maximumlevel=args.max or 0,
                   groupdescription=args.description, musicwritein=args.writein, **chairs)
    camp.seats[g.groupid] = []
    if args.location:
        setlocation(camp, g, camp.findlocation(args.location))
    if args.music:
        setmusic(camp, g, args.music)
    for u, i in seats:
        addseat(camp, g, u, i)
    if args.fill:
        dofill(camp, g, readpasses(args), exclude=excluded(camp, args))
    change.finish(CREATED)
    showgroup(camp, g)


def fill(camp, args):
    change = Change(camp, [camp.findgroup(args.group)])
    g = change.groups[0]
    if not g.periodid:
        raise ToolError('Schedule this group into a period before filling it.')
    dofill(camp, g, readpasses(args), {camp.findinstrument(i) for i in args.only.split(',')} if args.only else None, excluded(camp, args))
    change.finish('Filled empty chairs')
    showgroup(camp, g)


def schedule(camp, args):
    """Puts a waiting request, or a group that is in another period, into a period."""
    p = camp.findperiod(args.period)
    change = Change(camp, [camp.findgroup(args.group)], [p])
    g = change.groups[0]
    notes = protectgroup(camp, g, args.move_with_permission)
    if beginners(camp, g):
        raise ToolError('%s below level %s, so a person has to schedule this group.' % (' and '.join(beginners(camp, g)) + (' is' if len(beginners(camp, g)) == 1 else ' are'), camp.rules.lowest_level))
    for u, i in camp.seats[g.groupid]:
        other = camp.busy.get((p.periodid, u))
        if not camp.here(u, p):
            raise ToolError('%s is not at camp in this period.' % camp.name(u))
        if other is not None and other.groupid != g.groupid:
            raise ToolError('%s is %s in this period.' % (camp.name(u), 'absent' if other.groupname == 'absent' else 'already in %s #%s' % (other.groupname, other.groupid)))
    for u, i in camp.seats[g.groupid]:
        if g.periodid:
            camp.busy.pop((g.periodid, u), None)
        camp.busy[p.periodid, u] = g
    g.periodid = p.periodid
    if g.musicid:
        setmusic(camp, g, g.musicid)
    setlocation(camp, g, camp.findlocation(args.location))
    if args.fill and camp.empty(g):
        dofill(camp, g, readpasses(args), exclude=excluded(camp, args))
    change.finish('Scheduled the group', *notes)
    showgroup(camp, g)


def unschedule(camp, args):
    """Takes a request back out of its period, and takes out the players that this tool added."""
    change = Change(camp, [camp.findgroup(args.group)])
    g = change.groups[0]
    log = g.gethistory(camp.session)
    if log and ours(log[-1]) and CREATED in log[-1]['changes']:
        raise ToolError('This group was made by this tool, not requested by anyone. Use "delete" instead.')
    notes = protectgroup(camp, g, args.move_with_permission)
    added = seatedbytool(camp, g)
    for u, i in list(camp.seats[g.groupid]):
        if u in added and i not in camp.rules.leave_empty:
            removeseat(camp, g, u)
        elif camp.fullname(camp.users[u]) in camp.duplicates:
            say('  %s was left in, because someone else has the same name and the history does not say which of them was added.' % camp.name(u))
    if any(ours(e) and line.startswith('Removed ') for e in log for line in e['changes']):
        say('  Someone was taken out of this group earlier. Check its history with "group %s" and add them back if they should be in it.' % g.groupid)
    g.periodid = None
    g.locationid = None
    change.finish('Took the group back out of the schedule', *notes)
    showgroup(camp, g)


def edit(camp, args):
    change = Change(camp, [camp.findgroup(args.group)])
    g = change.groups[0]
    removing = [camp.findperson(x) for x in args.remove or []]
    adding = [camp.seat(x) for x in args.add or []]
    permitted, notes = permission(camp, args, removing + [u for u, i in adding])
    protect(camp, [(g, u) for u in removing], permitted)
    if args.name:
        g.groupname = args.name
    if args.description is not None:
        g.groupdescription = args.description or None
    if args.min is not None:
        g.minimumlevel = args.min
    if args.max is not None:
        g.maximumlevel = args.max
    if args.music:
        setmusic(camp, g, args.music)
    if args.writein is not None:
        g.musicwritein = args.writein or None
    for u in removing:
        removeseat(camp, g, u)
    if args.chairs:
        setchairs(camp, g, camp.readchairs(args.chairs))
    for u, i in adding:
        addseat(camp, g, u, i)
    if args.location or (g.locationid and args.chairs):
        setlocation(camp, g, camp.findlocation(args.location) if args.location else camp.locations[g.locationid])
    change.finish('Edited the group', *notes)
    showgroup(camp, g)


def swap(camp, args):
    """Swaps two people who play the same instruments and are in different groups in the same period."""
    a, b = camp.findperson(args.first), camp.findperson(args.second)
    p = camp.findperiod(args.period)
    groups = [camp.busy.get((p.periodid, u)) for u in (a, b)]
    if groups[0] is None and groups[1] is None:
        raise ToolError('Neither of them is playing in this period.')
    if groups[0] is groups[1]:
        raise ToolError('They are in the same group.')
    change = Change(camp, [g for g in groups if g is not None])
    groups = [camp.busy.get((p.periodid, u)) for u in (a, b)]
    permitted, notes = permission(camp, args, [a, b])
    protect(camp, [(g, u) for g, u in zip(groups, (a, b)) if g is not None], permitted)
    chairs = [removeseat(camp, g, u) if g is not None else None for g, u in zip(groups, (a, b))]
    for g, u, i in ((groups[0], b, chairs[0]), (groups[1], a, chairs[1])):
        if g is not None:
            addseat(camp, g, u, i)
    change.finish('Swapped %s and %s' % (camp.name(a), camp.name(b)), *notes)
    for g in change.groups:
        showgroup(camp, g)


def delete(camp, args):
    """Deletes a group, but only if this tool made it and nobody else has touched it since."""
    change = Change(camp, [camp.findgroup(args.group)])
    g = change.groups[0]
    log = g.gethistory(camp.session)
    # the oldest entry has to be us creating it: a group from before histories were kept may only have our entries
    if not log or not ours(log[-1]) or CREATED not in log[-1]['changes'] or not all(ours(e) for e in log):
        raise ToolError('Only groups that were made by this tool, and not changed by anyone else, can be deleted.')
    seated = [u for u, i in camp.seats[g.groupid]]
    protect(camp, [(g, u) for u in seated], permission(camp, args, seated)[0])
    say('Deleting #%s %s and its %s players' % (g.groupid, g.groupname, len(camp.seats[g.groupid])))
    g.delete(camp.session)


def confirm(camp, args):
    """Confirms groups, with the same checks as the website. Any that can't be confirmed are left as they are, and it says why."""
    wanted = [camp.findgroup(x) for x in dict.fromkeys(args.group)]
    for g in wanted:
        if g.status == 'Confirmed':
            say('#%s %s is already confirmed' % (g.groupid, g.groupname))
    change = Change(camp, [g for g in wanted if g.status != 'Confirmed'])
    confirmed, problems = [], []
    for g in change.groups:
        try:
            l = camp.locations.get(g.locationid)
            broken = camp.locationproblems(camp.chairs(g), l) if l else []
            if broken:
                raise ToolError('; '.join(broken) + '.')
            g.confirm(camp.session)
            confirmed.append(g)
        except (camp.m.ValidationError, ToolError) as ex:
            problems.append('#%s %s: %s' % (g.groupid, g.groupname, ex))
    change.groups = confirmed
    change.finish('Confirmed when asked to by a person', confirming=True)
    for g in confirmed:
        say('Confirmed #%s %s, %s' % (g.groupid, g.groupname, camp.label(camp.periods[g.periodid])))
    for x in problems:
        say('NOT CONFIRMED %s' % x)


def arguments():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--database', help='database URL. Defaults to SCHEDULER_DATABASE_URL, then DATABASE_URL in .env')
    parser.add_argument('--guide', help='file with the rules for this camp. Defaults to SCHEDULER_GUIDE, then ai-guide.md')
    parser.add_argument('--no-rules', action='store_true', help='allow changes even though there are no rules')
    parser.add_argument('--now', help='pretend it is this time (YYYY-MM-DD HH:MM). For rehearsing on an old backup')
    commands = parser.add_subparsers(dest='command', required=True)

    def add(name, function, help, *names, writes=False):
        c = commands.add_parser(name, help=help)
        c.set_defaults(function=function, writes=writes, apply=False)
        for n in names:
            c.add_argument(n)
        if writes:
            c.add_argument('--apply', action='store_true', help='save the change. Without this, it is only shown')
        return c

    def filling(c):
        c.add_argument('--min', type=int, help='minimum level. Left out, it is worked out from who is in the group')
        c.add_argument('--max', type=int)
        c.add_argument('--pass', dest='passes', action='append', metavar='LEVELS', help='fill in several goes, each only for chairs still empty: "--pass 3-4 --pass 5 --pass 3-5:any". :any allows secondary instruments')
        c.add_argument('--any-instrument', action='store_true', help='let people play secondary instruments too')
        c.add_argument('--exclude', action='append', metavar='NAME', help='never pick this person')

    def permitting(c):
        c.add_argument('--with-permission', action='append', metavar='NAME', help='move this person even though someone else seated them. Only for when a person has asked for or agreed to it. Can be repeated')

    def permittinggroup(c):
        c.add_argument('--move-with-permission', action='store_true', help='move the group even though a person put it in its period. Only for when a person has asked for or agreed to it')

    for name, function, help in (
            ('day', day, 'every period of a day: groups, who is absent, free locations'),
            ('requests', requests, 'the waiting requests, and where each fits in the day'),
            ('fairness', fairness, 'how much everyone has played, least first'),
            ('review', review, 'check a finished day for problems')):
        add(name, function, help).add_argument('date', nargs='?', help='YYYY-MM-DD, today or tomorrow. Defaults to tomorrow')
    add('free', free, 'who is free in a period, by instrument', 'period')
    add('player', showplayer, 'one person and everything they are scheduled in', 'name')
    add('group', showgroups, 'groups and their history').add_argument('group', nargs='+', type=int)
    add('templates', templates, 'the group templates')
    add('backup', backup, 'save the whole database into backups/')
    c = add('music', findmusic, 'search the music library')
    c.add_argument('--search', help='part of the composer or title')
    c.add_argument('--chairs', help='exact instrumentation, like "Instrument=2,Instrument=1"')
    c.add_argument('--limit', type=int, default=20)
    c = add('suggest', suggest, 'small groups that would use the free players in a period', 'period')
    c.add_argument('--groups', type=int, help='at most this many groups. Defaults to the number of free rooms')
    c.add_argument('--spread', type=int, default=1, help='biggest difference in level within a group')
    c.add_argument('--min-level', type=int, default=1)
    c.add_argument('--template', action='append', metavar='NAME', help='only make this kind of group. Can be repeated. Defaults to all of the small templates')
    c.add_argument('--formation', action='append', metavar='NAME:CHAIRS', help='make this kind of group, which has no template. Without --template, only these are made. Written like "Name:Instrument=4"')
    c.add_argument('--secondaries', action='store_true', help='use secondary instruments too')
    c.add_argument('--exclude', action='append', metavar='NAME')
    c.add_argument('--max-today', type=int, help='leave out people who already play this many times that day')
    c.add_argument('--keep-free', action='append', metavar='LOCATION', help='do not use this location')
    c.add_argument('--tries', type=int, default=3000)
    c.add_argument('--seed', type=int, default=1, help='change this for a different suggestion')

    c = add('orchestra', orchestra, 'fill a large group that has a template, creating it if it is not there yet', writes=True)
    c.add_argument('template', help='name of a large template, from the "templates" command')
    c.add_argument('period')
    c.add_argument('--chairs', help='chairs that differ from the template, like "Instrument=12,Instrument=0"')
    c.add_argument('--location', help="defaults to the template's own")
    filling(c)
    c = add('create', create, 'create a group', writes=True)
    c.add_argument('--period', required=True)
    c.add_argument('--name', required=True)
    c.add_argument('--template')
    c.add_argument('--chairs')
    c.add_argument('--players', help='"Name:Instrument,Name:Instrument". Chairs are made for them if none are given')
    c.add_argument('--location')
    c.add_argument('--description')
    c.add_argument('--music', type=int, help='music number from the "music" command')
    c.add_argument('--writein', help='music that is not in the library')
    c.add_argument('--fill', action='store_true', help='autofill the empty chairs')
    filling(c)
    c = add('fill', fill, 'autofill the empty chairs in a group', 'group', writes=True)
    c.add_argument('--only', help='only these instruments, like "Instrument,Instrument"')
    filling(c)
    c = add('schedule', schedule, 'put a waiting request into a period', 'group', 'period', writes=True)
    c.add_argument('--location', required=True)
    c.add_argument('--fill', action='store_true', help='autofill the empty chairs')
    filling(c)
    permittinggroup(c)
    permittinggroup(add('unschedule', unschedule, 'undo "schedule"', 'group', writes=True))
    c = add('edit', edit, 'change an unconfirmed group', 'group', writes=True)
    c.add_argument('--name')
    c.add_argument('--description')
    c.add_argument('--location')
    c.add_argument('--chairs', help='new number of chairs for some instruments, like "Instrument=0,Instrument=9"')
    c.add_argument('--min', type=int)
    c.add_argument('--max', type=int)
    c.add_argument('--music', type=int)
    c.add_argument('--writein')
    c.add_argument('--remove', action='append', metavar='NAME')
    c.add_argument('--add', action='append', metavar='NAME:INSTRUMENT')
    permitting(c)
    permitting(add('swap', swap, 'swap two people in a period. One of them can be free', 'period', 'first', 'second', writes=True))
    add('confirm', confirm, 'confirm groups. Only for when a person has asked for it', writes=True).add_argument('group', nargs='+', type=int)
    permitting(add('delete', delete, 'delete a group that this tool made', 'group', writes=True))
    return parser.parse_args()


def main():
    args = arguments()
    rules = Rules(args.guide)
    if args.writes and args.apply and rules.source is None and not args.no_rules:
        raise ToolError('There are no rules for this camp, so nothing can be saved. Put ai-guide.md in the root of the repo, or give its place with --guide.')
    m = connect(args.database)
    session = m.Session()
    try:
        camp = Camp(m, session, parsenow(args.now), rules)
        say('[%s | %s%s | %s]' % (m.databasename, camp.now.strftime('%a %d %b %Y %H:%M'), ' (pretend)' if args.now else '', 'rules from ' + rules.source if rules.source else 'NO RULES FOUND'))
        if args.writes and args.apply and latestbackup(m, session) is None:
            say('There is no recent backup of this database, so taking one first: %s' % takebackup(m, session))
        args.function(camp, args)
        if args.writes and args.apply:
            session.commit()
            say('SAVED')
        elif args.writes:
            say('NOT SAVED. This is what would happen: run it again with --apply to save it.')
    finally:
        session.rollback()
        m.Session.remove()


if __name__ == '__main__':
    try:
        main()
    except ToolError as ex:
        sys.exit('ERROR: %s' % ex)
    except BrokenPipeError:
        pass
