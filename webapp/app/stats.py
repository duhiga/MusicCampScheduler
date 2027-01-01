#Gathers everything for the stats page, from this camp's database and the databases of previous camps.
import datetime
import os
import re
from collections import Counter, defaultdict
import sqlalchemy
from sqlalchemy.pool import NullPool
from .config import *
from .musicnames import identify, workkey

#Previous camps don't change, so each one is only read once by each process: database name -> camp
PREVIOUSCAMPS = {}
#groups with this many players, and anything called an orchestra, aren't counted as playing "with" someone in a small group
LARGEGROUP = 20
ACTIVITIES = re.compile(r'archery|canoe|kids club|sitting|dummy room', re.I)

#the names of the databases of previous camps, from HistoryDatabases in .env. If it isn't set, the page only covers this camp
def historydatabases():
    return [d.strip() for d in os.environ.get('HistoryDatabases', '').split(',') if d.strip()]

#people have a different ID each year, so they are recognised by their name
def personkey(firstname, lastname):
    return ' '.join(('%s %s' % (firstname or '', lastname or '')).lower().split())

#Reads one camp. Older databases don't have all of today's columns, so this can't use the classes in DBSetup, and only asks for columns that every year has
def readcamp(connection):
    def query(sql):
        return connection.execute(sqlalchemy.text(sql)).fetchall()

    end = query('select max(endtime) from periods')[0][0]
    if end is None:
        raise Exception('it has no periods')
    primaries = {}
    for i in query('select userid::text, instrumentname, isprimary from instruments where isactive = 1 order by isprimary, instrumentid desc'):
        primaries[i.userid] = i.instrumentname
    players = defaultdict(list)
    plays = Counter()
    for a in query('select userid::text, groupid, instrumentname from groupassignments order by groupassignmentid'):
        players[a.groupid].append((a.userid, a.instrumentname))
        plays[a.userid] += 1

    #if two people have the same name, the one who played the most gets it and the others are kept apart, so that nobody's plays are added together
    people = {}
    seen = Counter()
    for u in sorted(query('select userid::text, firstname, lastname, isactive from users'), key=lambda u: (-plays[u.userid], -(u.isactive or 0), u.userid)):
        key = personkey(u.firstname, u.lastname)
        seen[key] += 1
        people[u.userid] = {
            'key': key if seen[key] == 1 else '%s #%d' % (key, seen[key]),
            'name': ' '.join(('%s %s' % (u.firstname or '', u.lastname or '')).split()),
            'isactive': u.isactive == 1,
            'primary': primaries.get(u.userid)
        }

    groups = []
    for g in query('''select g.groupid, g.groupname, g.ismusical, g.status, g.musicwritein, m.composer, m.musicname, l.locationname, p.starttime, p.endtime, p.periodname
                      from groups g left join periods p using (periodid) left join locations l on l.locationid = g.locationid left join musics m on m.musicid = g.musicid
                      where lower(g.groupname) <> 'absent' order by p.starttime, g.groupid'''):
        if not players[g.groupid]:
            continue
        start, finish = g.starttime, g.endtime
        #a period was once put in the wrong year, a year early
        while start is not None and start < end - datetime.timedelta(days=60):
            start, finish = [t.replace(year=t.year + 1) for t in (start, finish)]
        name = (g.groupname or '').strip()
        large = len(players[g.groupid]) >= LARGEGROUP or 'orchestra' in name.lower()
        works, composers = identify(g.composer, g.musicname, g.musicwritein, name)
        groups.append({
            'id': g.groupid,
            'name': name,
            'start': start,
            'end': finish,
            'period': g.periodname or '',
            'room': g.locationname if g.locationname and g.locationname != 'None' else '',
            'confirmed': g.status == 'Confirmed',
            'status': g.status or '',
            'isplay': g.ismusical == 1 and not ACTIVITIES.search(name),
            'large': large,
            'music': ' – '.join(' '.join(t.split()) for t in (g.composer, g.musicname) if t) or ' '.join((g.musicwritein or '').split()),
            'works': works,
            'composers': composers,
            'players': players[g.groupid]
        })
    starts = [p.starttime for p in query('select starttime from periods') if p.starttime and p.starttime > end - datetime.timedelta(days=60)]
    return {'year': end.year, 'start': min(starts).date(), 'end': end.date(), 'people': people, 'groups': groups}

#Returns previous camps, oldest first. A database that can't be read is left out and logged, as the rest of the page still works
def previouscamps(url):
    camps = []
    for database in historydatabases():
        if database not in PREVIOUSCAMPS:
            #a new connection just for this, that can't change anything
            engine = sqlalchemy.create_engine(url.set(database=database), poolclass=NullPool,
                                              connect_args={'connect_timeout': 5, 'options': '-c default_transaction_read_only=on'})
            try:
                with engine.connect() as connection:
                    PREVIOUSCAMPS[database] = readcamp(connection)
                log('STATS: read previous camp %s from database %s' % (PREVIOUSCAMPS[database]['year'], database))
            except Exception as ex:
                log('STATS: could not read database %s, which is in HistoryDatabases: %s' % (database, ex))
                continue
            finally:
                engine.dispose()
        camps.append(PREVIOUSCAMPS[database])
    return sorted(camps, key=lambda c: c['year'])

#Gives everything a number the first time it is seen, so that the page is only sent each name once
class Numbered:
    def __init__(self):
        self.numbers = {}
        self.items = []

    def number(self, key, item):
        if key not in self.numbers:
            self.numbers[key] = len(self.items)
            self.items.append(item)
        return self.numbers[key]

#Returns everything the stats page shows to this user. The totals and charts are worked out from it in stats.js
def getstats(session, thisuser, now=None):
    now = now or datetime.datetime.now()
    current = readcamp(session.connection())
    camps = [c for c in previouscamps(session.get_bind().url) if c['year'] != current['year']] + [current]
    me = current['people'][str(thisuser.userid)]
    primary = me['primary']
    instruments = getconfig('Instruments').split(',')

    names, works, composers = Numbered(), Numbered(), Numbered()
    years, mygroups, sessions = [], [], []
    campsplayed = defaultdict(set)      #person -> years that they played in
    smallgroupmates = set()             #people that this user has been in a small group with
    myyears = set()

    for camp in camps:
        iscurrent = camp is current
        year = camp['year']
        people = camp['people']
        #in this camp we know exactly who the user is. In others, look for their name
        if iscurrent:
            myid = str(thisuser.userid)
        else:
            myid = next((userid for userid, p in people.items() if p['key'] == me['key']), None)
        plays = Counter()
        rooms = Counter()
        hours = 0
        count = 0
        for g in camp['groups']:
            complete = g['confirmed'] and g['end'] is not None and g['end'] <= now
            played = complete and g['isplay']
            mine = next((i for userid, i in g['players'] if userid == myid), False)
            if not (played or mine is not False):
                continue
            #players can't see which groups they're in at this camp until the groups are confirmed
            if iscurrent and not g['confirmed'] and not thisuser.canmanagegroups:
                continue
            workids = [works.number(workkey(w), {'composer': w[0], 'title': w[1]}) for w in g['works']]
            composerids = [composers.number(c, c) for c in g['composers']]
            if played:
                length = (g['end'] - g['start']).total_seconds() / 3600
                count += 1
                hours += length * len(g['players'])
                rooms[g['room']] += 1
                for userid, i in g['players']:
                    plays[userid] += 1
                    if userid in people:
                        campsplayed[people[userid]['key']].add(year)
                sessions.append({
                    'year': year, 'start': g['start'].isoformat(), 'period': g['period'], 'name': g['name'], 'size': len(g['players']), 'large': g['large'],
                    'works': workids, 'composers': composerids, 'mine': mine is not False,
                    'instruments': sorted(set(i for userid, i in g['players'] if i))
                })
            if mine is not False:
                if played:
                    myyears.add(year)
                    if not g['large']:
                        smallgroupmates.update(people[userid]['key'] for userid, i in g['players'] if userid in people)
                mygroups.append({
                    'year': year,
                    'id': g['id'] if iscurrent else None,
                    'name': g['name'],
                    'start': g['start'].isoformat() if g['start'] else None,
                    'minutes': int((g['end'] - g['start']).total_seconds() // 60) if g['start'] and g['end'] else 0,
                    'period': g['period'],
                    'room': g['room'],
                    'instrument': mine,
                    'status': 'Complete' if complete else 'In progress' if g['confirmed'] and g['start'] and g['start'] <= now else 'Upcoming' if g['confirmed'] else g['status'],
                    'played': played,
                    'activity': not g['isplay'],
                    'large': g['large'],
                    'size': len(g['players']),
                    'music': g['music'],
                    'works': workids,
                    'composers': composerids,
                    'players': [[names.number(people[userid]['key'], people[userid]['name']), i] for userid, i in g['players'] if userid != myid and userid in people]
                })

        myprimary = people[myid]['primary'] if myid else None
        sameinstrument = [plays[userid] for userid, p in people.items() if p['isactive'] and p['primary'] == myprimary] if myprimary else []
        years.append({
            'year': year,
            'current': iscurrent,
            'start': camp['start'].isoformat(),
            'end': camp['end'].isoformat(),
            'plays': plays[myid] if myid else 0,
            'primary': myprimary,
            'sameinstrument': round(sum(sameinstrument) / len(sameinstrument), 1) if sameinstrument else None,
            #how many people played each number of times
            'spread': sorted(Counter(plays.values()).items()),
            'players': len(plays),
            'groups': count,
            'hours': round(hours),
            'rooms': [r for r in rooms.most_common() if r[0]],
            'instruments': Counter(people[userid]['primary'] for userid in plays if userid in people and people[userid]['primary']).most_common()
        })

    #how many of each year's players were new, had been once before and so on
    for y in years:
        experience = Counter(sum(1 for other in played if other <= y['year']) for played in campsplayed.values() if y['year'] in played)
        y['experience'] = sorted(experience.items())

    #people who are here this year, who have been at the same camps as this user without ever being in a small group together
    unplayed = []
    for userid, p in current['people'].items():
        shared = len((campsplayed[p['key']] & myyears) - {current['year']})
        if userid != str(thisuser.userid) and p['isactive'] and p['primary'] and shared >= 2 and p['key'] not in smallgroupmates:
            unplayed.append({'name': p['name'], 'instrument': p['primary'], 'camps': shared})
    unplayed.sort(key=lambda p: (-p['camps'], p['name']))

    #link pieces to this year's music library
    for m in session.execute(sqlalchemy.text('select * from musics where isactive = 1 order by musicid')):
        for w in identify(m.composer, m.musicname, None, None)[0]:
            number = works.numbers.get(workkey(w))
            if number is not None:
                works.items[number].setdefault('musicid', m.musicid)
                #the user can only request an edition with a part for them
                if primary in instruments and (m._mapping[primary] or 0) > 0:
                    works.items[number].setdefault('request', m.musicid)

    return {
        'name': me['name'],
        'today': now.date().isoformat(),
        'primary': primary,
        'years': years,
        'names': names.items,
        'works': works.items,
        'composers': composers.items,
        'groups': mygroups,
        'sessions': sessions,
        'unplayed': unplayed
    }
