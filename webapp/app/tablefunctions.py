import sqlalchemy
import os
from datetime import date, timedelta
from .DBSetup import *
from sqlalchemy import *
from sqlalchemy.orm import aliased
from .config import *
from .SMTPemail import *
from .errors import *

# Looks up the amount of times a user has participated in an "ismusical" group during the camp


def playcount(session, userid):
    playcount = session.query(user.userid).join(groupassignment, user.userid == groupassignment.userid).join(group, groupassignment.groupid == group.groupid).outerjoin(
        period).filter(user.userid == userid, group.ismusical == 1, period.endtime <= datetime.datetime.now()).count()
    return playcount

# get the information needed to fill in the user's schedule table


def getschedule(session, thisuser, date):
    # find the start of the next day
    nextday = date + datetime.timedelta(days=1)

    schedule = []
    # Show each period on the day it starts, even if it ends after midnight.
    for p in session.query(period).filter(period.starttime >= date, period.starttime < nextday).order_by(period.starttime).all():
        # try to find a group assignment for the user
        g = session.query(group.groupname, period.starttime, period.endtime, location.locationname, group.groupid, group.ismusical, group.iseveryone, music.musicid,
                          period.periodid, period.periodname, groupassignment.instrumentname, period.meal, group.groupdescription, music.composer, music.musicname, group.musicwritein, group.status).\
            join(period).join(groupassignment).join(user).outerjoin(instrument).outerjoin(location).outerjoin(music).\
            filter(user.userid == thisuser.userid, group.periodid == p.periodid).first()
        if g is not None:
            schedule.append(g)
        e = None
        # if we didn't find an assigned group...
        if g is None:
            # try to find an iseveryone group at the time of this period
            e = session.query(group.groupname, period.starttime, period.endtime, location.locationname, group.groupid, group.ismusical,
                              group.iseveryone, period.periodid, period.periodname, period.meal, group.groupdescription).\
                join(period).join(location).\
                filter(group.iseveryone == 1,
                       group.periodid == p.periodid).first()
        if e is not None:
            schedule.append(e)
        # if we didn't find an assigned group or an iseveryone group...
        if e is None and g is None:
            # just add the period detalis
            schedule.append(p)
    return schedule


def getgroupname(session, thisgroup):
    debuglog('GETGROUPNAME: Generating a name for requested group')
    instrumentlist = getconfig('Instruments').split(",")

    # if this group's instrumentation matches a grouptempplate, then give it the name of that template
    templatematch = session.query(grouptemplate).filter(
        *[getattr(grouptemplate, i) == getattr(thisgroup, i) for i in instrumentlist]).first()
    if templatematch is not None:
        debuglog('GETGROUPNAME: Found that this group instrumentation matches the template %s' %
                 templatematch.grouptemplatename)
        name = templatematch.grouptemplatename

    # if we don't get a match, then we find how many players there are in this group, and give it a more generic name
    else:
        count = 0
        for i in instrumentlist:
            value = getattr(thisgroup, i)
            debuglog('GETGROUPNAME: Instrument %s is value %s' % (i, value))
            if value is not None:
                count = count + int(getattr(thisgroup, i))
        debuglog('GETGROUPNAME: Found %s instruments in group.' % value)
        if count == 1:
            name = 'Solo'
        elif count == 2:
            name = 'Duet'
        elif count == 3:
            name = 'Trio'
        elif count == 4:
            name = 'Quartet'
        elif count == 5:
            name = 'Quintet'
        elif count == 6:
            name = 'Sextet'
        elif count == 7:
            name = 'Septet'
        elif count == 8:
            name = 'Octet'
        elif count == 9:
            name = 'Nonet'
        elif count == 10:
            name = 'Dectet'
        else:
            name = 'Custom Group'

    if thisgroup.musicid is not None:
        debuglog('GETGROUPNAME: Found that this groups musicid is %s' %
                 thisgroup.musicid)
        composer = session.query(music).filter(
            music.musicid == thisgroup.musicid).first().composer
        debuglog(
            'GETGROUPNAME: Found composer matching this music to be %s' % composer)
        name = composer + ' ' + name

    debuglog('GETGROUPNAME: Full name of group returned is %s' % name)
    return name

# iterates through the empty slots in a group and finds players to potentially fill them. returns a list of players.
# assignments is a list of objects with a userid and instrumentname: the players in the group as it appears in the editor.
# This function never writes to the database.
# excludeduserids is an optional list of people who must not be picked, on top of those who are already playing.


def autofill(session, thisgroup, thisperiod, primary_only, assignments, excludeduserids=()):
    # nobody can be picked twice, whether they're already in the group or get picked for an earlier instrument
    takenuserids = [a.userid for a in assignments] + list(excludeduserids)
    # get the minimum level of this group
    minlevel = thisgroup.getminlevel(session, assignments)
    maxlevel = thisgroup.getmaxlevel(session, assignments)
    if minlevel == 0 or maxlevel == 0:
        raise NameError(
            'You cannot autofill with all empty players and an auto minimum or maximum level. Set the level or pick at least one player.')
    final_list = []
    for i in getconfig('Instruments').split(","):
        if int(getattr(thisgroup, i)) > 0:
            debuglog('AUTOFILL: Group has configured %s total players for instrument %s' % (
                getattr(thisgroup, i), i))
            currentinstrumentplayers = [a for a in assignments if a.instrumentname == i]
            requiredplayers = int(getattr(thisgroup, i)) - \
                len(currentinstrumentplayers)
            debuglog('AUTOFILL: Found %s current players for instrument %s' %
                     (len(currentinstrumentplayers), i))
            debuglog('AUTOFILL: We need to autofill %s extra players for instrument %s' % (
                requiredplayers, i))
            if requiredplayers > 0:
                # get the userids of everyone that's already playing in another group this period
                everyone_playing_in_period_query = session.query(
                    user.userid.label(
                        'everyone_playing_in_period_query_userid')
                ).join(groupassignment
                       ).join(group
                              ).join(period
                                     ).filter(
                    period.periodid == thisperiod.periodid,
                    group.groupid != thisgroup.groupid
                )

                # combine the last query with another query, finding everyone that both plays an instrument that's found in thisgroup AND isn't in the list of users that are already playing in this period.
                # The admin controls if the query allows non-primary instruments by the primary_only dropdown on their UI
                possible_players_query = session.query(
                    user.userid.label('possible_players_query_userid')
                ).outerjoin(instrument
                            ).filter(
                    ~user.userid.in_(everyone_playing_in_period_query),
                    ~user.userid.in_(takenuserids),
                    user.isactive == 1,
                    user.arrival <= thisperiod.starttime,
                    user.departure >= thisperiod.endtime
                ).filter(
                    instrument.level >= minlevel,
                    instrument.level <= maxlevel,
                    instrument.instrumentname == i,
                    instrument.isactive == 1,
                    instrument.isprimary >= int(primary_only)
                )

                debuglog('AUTOFILL: Found %s possible players of a requested %s for instrument %s.' % (
                    len(possible_players_query.all()), requiredplayers, i))
                # if we found at least one possible player
                if len(possible_players_query.all()) > 0:

                    # make a query that totals the nmber of times each potential user has played at camp.
                    playcounts_subquery = session.query(
                        user.userid.label('playcounts_userid'),
                        func.count(user.userid).label("playcount")
                    ).group_by(
                        user.userid
                    ).outerjoin(groupassignment, groupassignment.userid == user.userid
                                ).outerjoin(group, group.groupid == groupassignment.groupid
                                            ).outerjoin(instrument, and_(groupassignment.instrumentname == instrument.instrumentname, user.userid == instrument.userid)
                                                        ).filter(
                        user.userid.in_(possible_players_query),
                        groupassignment.instrumentname != 'Conductor',
                        group.ismusical == 1,
                        group.periodid != None,
                        group.groupid != thisgroup.groupid,
                        # if we are autofilling primary instruments, only include playcount of primaries
                        instrument.isprimary >= int(primary_only)
                    ).subquery()

                    # if this group has assigned music
                    if thisgroup.musicid is not None:
                        # get a count of the amount of times that each potential player has played in this group
                        musiccounts_subquery = session.query(
                            user.userid.label('musiccounts_userid'),
                            func.count(user.userid).label("musiccount")
                        ).group_by(
                            user.userid
                        ).outerjoin(groupassignment, groupassignment.userid == user.userid
                                    ).outerjoin(group, group.groupid == groupassignment.groupid
                                                ).outerjoin(instrument, and_(groupassignment.instrumentname == instrument.instrumentname, user.userid == instrument.userid)
                                                            ).filter(
                            user.userid.in_(possible_players_query),
                            group.ismusical == 1,
                            group.periodid != None,
                            group.groupid != thisgroup.groupid,
                            instrument.isprimary >= int(primary_only),
                            # grab all groups that share a musicid with this group
                            group.musicid == thisgroup.musicid
                        ).subquery()
                    else:
                        # make a query with all userids, and 0s in the next column so the subsequent queries work (because no users have a playcount for this music)
                        musiccounts_subquery = session.query(
                            user.userid.label('musiccounts_userid'),
                            sqlalchemy.sql.expression.literal_column(
                                "0").label("musiccount")
                        ).filter(
                            user.userid.in_(possible_players_query),
                        ).subquery()

                    # make a query we can use to total up the number of times each user has played in a group like this
                    groupcounts_subquery = session.query(
                        user.userid.label('groupcounts_userid'),
                        func.count(user.userid).label("groupcount")
                    ).group_by(user.userid
                               ).outerjoin(groupassignment, groupassignment.userid == user.userid
                                           ).outerjoin(group, group.groupid == groupassignment.groupid
                                                       ).outerjoin(instrument, and_(groupassignment.instrumentname == instrument.instrumentname, user.userid == instrument.userid)
                                                                   ).filter(
                        user.userid.in_(possible_players_query),
                        groupassignment.instrumentname != 'Conductor',
                        group.ismusical == 1,
                        group.periodid != None,
                        group.groupid != thisgroup.groupid,
                        instrument.isprimary >= int(primary_only),
                        # grab all groups that share a name with this group, or have the same instrumentation of this group
                        or_(
                            group.groupname == thisgroup.groupname,
                            and_(*[getattr(thisgroup, inst) == getattr(group, inst)
                                   for inst in instrumentlist])
                        )
                    ).subquery()

                    # Put it all together!
                    instrument_list = session.query(
                        user.userid,
                        user.firstname,
                        user.lastname,
                        instrument.isprimary,
                        sqlalchemy.sql.expression.literal(
                            i).label("instrumentname"),
                        playcounts_subquery.c.playcount,
                        musiccounts_subquery.c.musiccount,
                        groupcounts_subquery.c.groupcount
                    ).join(instrument, instrument.userid == user.userid
                           ).outerjoin(playcounts_subquery, playcounts_subquery.c.playcounts_userid == user.userid
                                       ).outerjoin(musiccounts_subquery, musiccounts_subquery.c.musiccounts_userid == user.userid
                                                   ).outerjoin(groupcounts_subquery, groupcounts_subquery.c.groupcounts_userid == user.userid
                                                               ).filter(
                        user.userid.in_(possible_players_query),
                        instrument.instrumentname == i
                    ).order_by(
                        # order by the number of times that the players have played this specific piece of music
                        musiccounts_subquery.c.musiccount.nullsfirst(),
                        # then order by primary instruments
                        instrument.isprimary.desc(),
                        # then order by the number of times that the players have played in a group similar to this in name or instrumentation
                        groupcounts_subquery.c.groupcount.nullsfirst(),
                        # then order by their total playcounts
                        playcounts_subquery.c.playcount.nullsfirst()
                    ).limit(requiredplayers).all()
                    debuglog('AUTOFILL: Players in final list with playcounts:')
                    for pl in instrument_list:
                        debuglog('AUTOFILL: Found %s %s to play %s with totals - isprimary:%s musiccount:%s groupcount:%s playcount:%s ' %
                                 (pl.firstname, pl.lastname, pl.isprimary, pl.isprimary, pl.musiccount, pl.groupcount, pl.playcount))
                        final_list.append(pl)
                        takenuserids.append(pl.userid)
    debuglog('AUTOFILL: Completed autofill selections')
    return final_list


# Returns the userids of the players who have already played this piece of music in a previous camp.
# A previous camp is any period that started before the current camp's configured StartTime.
def getmusicplayersfrompreviouscamps(session, thisgroup, musicid, campstart=None):
    if musicid is None or musicid == '':
        return []
    if campstart is None:
        campstart = datetime.datetime.strptime(getconfig('StartTime'), '%Y-%m-%d %H:%M')
    query = session.query(groupassignment.userid).join(group).join(period).filter(
        group.ismusical == 1,
        group.musicid == musicid,
        period.starttime < campstart
    )
    if getattr(thisgroup, 'groupid', None) is not None:
        query = query.filter(group.groupid != thisgroup.groupid)
    return [str(row.userid) for row in query.distinct().all()]


# Finds everything the group editor offers for a given period: the music and locations that aren't being used by another group, and every player.
# Players in another group have that group's id and their instrument in it, and the details of those groups are returned as well.
# If there is no period selected, everything active is returned.


def geteditoroptions(session, thisgroup, selectedperiod, musicid=None):
    # people who don't play anything are included, because they can still take a place that has no instrument
    players = session.query(user.userid, user.firstname, user.lastname, user.agecategory, instrument.instrumentname, instrument.level, instrument.isprimary
                            ).outerjoin(instrument, and_(instrument.userid == user.userid, instrument.isactive == 1)
                                        ).filter(user.isactive == 1)
    musics = session.query(music).filter(music.isactive == 1)
    locations = session.query(location)
    groups = {}
    elsewhere = {}

    if selectedperiod is not None:
        # all groups in this period, except this specific group
        othergroups = [group.periodid == selectedperiod.periodid, group.groupid != thisgroup.groupid]
        players = players.filter(
            user.arrival <= selectedperiod.starttime,
            user.departure >= selectedperiod.endtime
        )
        musics = musics.filter(~music.musicid.in_(session.query(group.musicid).filter(group.musicid != None, *othergroups)))
        locations = locations.filter(or_(
            location.locationname == 'None',
            ~location.locationid.in_(session.query(group.locationid).filter(group.locationid != None, *othergroups))
        ))

        for g in session.query(group.groupid, group.groupname, group.status, group.musicwritein, music.composer, music.musicname, location.locationname
                               ).outerjoin(music, music.musicid == group.musicid
                                           ).outerjoin(location, location.locationid == group.locationid
                                                       ).filter(*othergroups).all():
            groups[g.groupid] = {
                'groupid': g.groupid,
                'name': g.groupname or 'Unnamed group',
                'absent': g.groupname == 'absent',
                'status': g.status or '',
                'music': '%s - %s' % (g.composer or 'Unknown', g.musicname or 'Untitled') if g.composer or g.musicname else g.musicwritein or '',
                'location': g.locationname or '',
                'players': []
            }
        for a in session.query(groupassignment.groupid, groupassignment.instrumentname, user.userid, user.firstname, user.lastname
                               ).join(user, user.userid == groupassignment.userid
                                      ).join(group, group.groupid == groupassignment.groupid
                                             ).filter(*othergroups).order_by(user.firstname, user.lastname).all():
            groups[a.groupid]['players'].append({
                'userid': a.userid,
                'name': '%s %s' % (a.firstname or '', a.lastname or ''),
                'instrumentname': showinstrument(a.instrumentname)
            })
            elsewhere[a.userid] = {'groupid': a.groupid, 'instrumentname': showinstrument(a.instrumentname)}

    # the number of times each player has played this group's music in other groups
    musiccounts = {}
    if musicid is not None:
        musiccounts = dict(
            (row.userid, row.musiccount) for row in session.query(
                groupassignment.userid, func.count(groupassignment.userid).label('musiccount')
            ).join(group).filter(
                group.ismusical == 1,
                group.periodid != None,
                group.groupid != thisgroup.groupid,
                group.musicid == musicid
            ).group_by(groupassignment.userid).all())

    return {
        'groups': groups,
        'players': [{
            'userid': p.userid,
            'name': '%s %s' % (p.firstname or '', p.lastname or ''),
            'agecategory': p.agecategory or '',
            'instrumentname': showinstrument(p.instrumentname),
            'level': p.level,
            'isprimary': p.isprimary,
            'musiccount': musiccounts.get(p.userid, 0),
            'elsewhere': elsewhere.get(p.userid)
        } for p in players.order_by(user.firstname, user.lastname).all()],
        'musics': [{
            'musicid': m.musicid,
            'name': '%s - %s' % (m.composer or 'Unknown', m.musicname or 'Untitled'),
            'instruments': {i: int(getattr(m, i) or 0) for i in instrumentlist}
        } for m in musics.order_by(music.composer, music.musicname).all()],
        'locations': [{
            'locationid': l.locationid,
            'name': l.locationname,
            'capacity': l.capacity
        } for l in locations.order_by(location.locationname).all()]
    }


# Saves the changes that the group editor's swaps make to other groups in the same period. Doesn't commit.
# Each move is one person: 'from' and 'to' are the place they leave and take in another group, or None if they're not in another group.
# Each of those groups gets an entry in its history, and they are returned.


def applymoves(session, thisgroup, thisperiod, thisuser, moves):
    def getothergroup(groupid):
        g = getgroup(session, groupid)
        if g.groupid == thisgroup.groupid or g.periodid != thisperiod.periodid or g.groupname == 'absent':
            raise ValidationError('Players can only be swapped with another group in the same period.')
        return g

    # a swap trades one player for another, so every place that is left in another group has to be taken again
    def places(key):
        return sorted((int(m[key]['groupid']), m[key]['instrumentname']) for m in moves if m[key])
    if places('from') != places('to'):
        raise ValidationError('A swap would leave an empty chair in another group.')

    changed = {}
    before = {}
    for m in moves:
        if m['from']:
            g = getothergroup(m['from']['groupid'])
            old = session.query(groupassignment).filter(
                groupassignment.userid == m['userid'],
                groupassignment.groupid == g.groupid,
                groupassignment.instrumentname == readinstrument(m['from']['instrumentname'])
            ).first()
            if old is None:
                raise ValidationError('%s has changed since you opened this page, so the swap is out of date. Refresh the page and try again.' % g.groupname)
            if g.groupid not in changed:
                changed[g.groupid] = g
                before[g.groupid] = g.snapshot(session)
            session.delete(old)
    session.flush()
    for m in moves:
        if m['to']:
            g = getothergroup(m['to']['groupid'])
            player = getuser(session, m['userid'])
            clash = session.query(group.groupname).join(groupassignment).filter(
                groupassignment.userid == player.userid, group.periodid == thisperiod.periodid).first()
            if clash is not None:
                raise ValidationError('%s is already playing in %s.' % (player.firstname, clash.groupname))
            if player.isactive != 1 or player.arrival > thisperiod.starttime or player.departure < thisperiod.endtime:
                raise ValidationError('%s %s is not at camp in this period.' % (player.firstname, player.lastname))
            g.addplayer(session, player, readinstrument(m['to']['instrumentname']))
            session.flush()
    for g in changed.values():
        g.version = (g.version or 0) + 1
        g.addhistory(session, thisuser, before[g.groupid], ['Swapped players with %s' % thisgroup.groupname])
    return list(changed.values())
