#This file contains initial setup for the database
import sqlalchemy
import untangle
import time
import datetime
import csv
import json
import re
from sqlalchemy import create_engine, Column, Integer, String, DateTime, ForeignKey, exists, Enum, types, UniqueConstraint, ForeignKeyConstraint, Text, func
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, relationship, aliased, sessionmaker, scoped_session
from sqlalchemy.dialects.mysql.base import MSBinary
from sqlalchemy.schema import Column
from sqlalchemy.dialects.postgresql import UUID
import enum
import uuid
import os
from .config import *
from sqlalchemy import *
from sqlalchemy.orm import aliased
import math
from .errors import *


engine = create_engine(getconfig('DATABASE_URL'))
Session = scoped_session(sessionmaker(bind=engine))
Base = declarative_base()

#Reserved instrument name for a place in a group that anyone can take, whatever they play. Used for social activities.
#It only exists in the pages and in what they send us: in the database these players have no instrumentname, and the number of places is in group.noinstrument
NOINSTRUMENT = 'None'

#converts between an instrumentname as it is in the database and as it is shown in the group editor
def showinstrument(instrumentname):
    return instrumentname or NOINSTRUMENT

def readinstrument(instrumentname):
    return None if isreservedinstrument(instrumentname) else instrumentname

def isreservedinstrument(instrumentname):
    return (instrumentname or '').strip().lower() in ('', NOINSTRUMENT.lower())

def shutdown_session(exception=None):
    Session.remove()

def serialize_class(inst, cls):
    convert = dict()
    # add your coversions for things like datetimes
    # and what-not that aren't serializable.
    d = dict()
    for c in cls.__table__.columns:
        v = getattr(inst, c.name)
        if c.type in convert.keys() and v is not None:
            try:
                d[c.name] = convert[c.type](v)
            except:
                d[c.name] = "Error:  Failed to covert using ", str(convert[c.type])
        elif v is None:
            d[c.name] = str()
        else:
            d[c.name] = v
    return d

#people who come to camp together. See families.py
class family(Base):
    __tablename__ = 'families'

    familyid = Column(Integer, primary_key=True, unique=True)
    familyname = Column(String, nullable=False)

class user(Base):
    __tablename__ = 'users'

    userid = Column(UUID, primary_key=True, unique=True)
    logonid = Column(UUID, unique=True)
    firstname = Column(String)
    lastname = Column(String)
    email = Column(String)
    arrival = Column(DateTime)
    departure = Column(DateTime)
    grouprequestcount = Column(Integer)
    isannouncer = Column(Integer)
    isconductor = Column(Integer)
    isadmin = Column(Integer)
    isdutymanager = Column(Integer, default=0, server_default='0')
    isschedulemanager = Column(Integer, default=0, server_default='0')
    isactive = Column(Integer)
    dietaryrequirements = Column(String, default='Normal')
    agecategory = Column(String, default='Adult')
    familyid = Column(Integer, ForeignKey('families.familyid', ondelete='SET NULL'), index=True)
    isfamilyleader = Column(Integer, default=0, server_default='0')

    @property
    def serialize(self):
        return serialize_class(self, self.__class__)

    #whether this user can add, change and delete duties, and allocate people to them
    @property
    def canmanageduties(self):
        return self.isadmin == 1 or self.isdutymanager == 1

    #whether this user can see the schedules of the people in their family, mark them absent and change their duties
    @property
    def leadsfamily(self):
        return self.familyid is not None and self.isfamilyleader == 1

    #whether this user can create, change, delete and confirm groups and events, and use the group scheduler
    @property
    def canmanagegroups(self):
        return self.isadmin == 1 or self.isschedulemanager == 1

    #whether this user can see a group's details. Until a group is confirmed, only the people who can manage it can see it
    def canseegroup(self, thisgroup):
        return self.canmanagegroups or thisgroup.status == 'Confirmed' or thisgroup.groupname == 'absent'

    #whether this user can create small groups and instrumentations for a period, without the limits on group requests
    @property
    def canconduct(self):
        return self.isconductor == 1 or self.canmanagegroups

    #whether this user can sync the music library with the Google sheet
    @property
    def cansynclibrary(self):
        return self.isadmin == 1 or self.isconductor == 1

    #whether this user can change the announcement on everyone's home page
    @property
    def canannounce(self):
        return self.isadmin == 1 or self.isannouncer == 1

    #adds this user to a group. The group object passed in must have at least a groupid and periodid
    def addtogroup(self, session, thisgroup, instrumentname=None):
        #check if this user plays this instrument (if an instrument was specified)
        if instrumentname is not None and session.query(instrument).filter(instrument.userid == self.userid, instrument.instrumentname == instrumentname).first() is None:
            log('ADDPLAYER: Found that player %s %s does not play instrument %s, cannot assign them to group %s' % (self.firstname,self.lastname,instrumentname,thisgroup.groupid))
            raise Exception('Found that player %s %s does not play instrument %s, cannot assign them to group %s' % (self.firstname,self.lastname,instrumentname,thisgroup.groupid))
        #if the user is already in this group, don't add another groupassignment, just log it
        if session.query(groupassignment).filter(groupassignment.userid == self.userid, groupassignment.groupid == thisgroup.groupid).first() is not None:
            log('ADDPLAYER: Found that player %s %s is already in group %s. Made no changes to this player.' % (self.firstname,self.lastname,thisgroup.groupid))
        #if the user is already playing in another group at this time, raise an exception
        elif thisgroup.periodid is not None and session.query(groupassignment).join(group).filter(groupassignment.userid == self.userid, group.periodid == thisgroup.periodid).first() is not None:
            log('ADDPLAYER: Found that player %s %s is already assigned to a group during this period.' % (self.firstname,self.lastname))
            raise Exception('Found that player %s %s is already assigned to a group during this period.' % (self.firstname,self.lastname))
        else:
            playergroupassignment = groupassignment(userid = self.userid, groupid = thisgroup.groupid, instrumentname = instrumentname)
            session.add(playergroupassignment)

    #marking a user absent for a period simply assigns them to a group called "absent" during that period
    def markabsent(self,session,thisperiod):
        lockperiods(session,thisperiod.periodid)
        absentgroup = session.query(group.groupid, group.periodid).join(period).filter(group.groupname == 'absent', period.periodid == thisperiod.periodid).first()
        if absentgroup is None:
            absentgroup = group(groupname = "absent", periodid = thisperiod.periodid)
            session.add(absentgroup)
            #flush rather than commit: this gives us a groupid, but keeps the period locked
            session.flush()
        self.addtogroup(session,absentgroup)

    #marking a user present searches for an absent listing for them, and removes it
    def markpresent(self,session,thisperiod):
        absentassignment = session.query(groupassignment).join(group).filter(group.groupname == 'absent', group.periodid == thisperiod.periodid, groupassignment.userid == self.userid).first()
        if absentassignment is not None:
            session.delete(absentassignment)

#gets a user object from a userid, or a logodin if the logon flag is set to true
def getuser(session,userid,logon=False):
    if userid is None:
        return None
    else:
        if logon:
            thisuser = session.query(user).filter(user.logonid == userid).first()
        else:
            thisuser = session.query(user).filter(user.userid == userid).first()
        if thisuser is None:
            raise NotFoundError('Could not find user in database')
        else:
            return thisuser

class music(Base):
    __tablename__ = 'musics'

    musicid = Column(Integer, primary_key=True, unique=True)
    isactive = Column(Integer, default='1')
    composer = Column(Text(convert_unicode=True))
    musicname = Column(Text(convert_unicode=True))
    arrangement = Column(Text(convert_unicode=True))
    location = Column(Text(convert_unicode=True))
    boxid = Column(Text(convert_unicode=True))
    catalogdetail = Column(Text(convert_unicode=True))
    notes = Column(Text(convert_unicode=True))
    link = Column(Text(convert_unicode=True))
    
    @property
    def serialize(self):
        return serialize_class(self, self.__class__)

#gets a music object from a musicid
def getmusic(session,musicid):
    if musicid is None:
        return None
    else:
        thismusic = session.query(music).filter(music.musicid == musicid).first()
        if thismusic is None:
            raise NotFoundError('Could not find music in database')
        else:
            return thismusic

#both group and grouptemplate tables and classes are initialized without the instrument columns
class group(Base):
    __tablename__ = 'groups'

    groupid = Column(Integer, primary_key=True, unique=True)
    groupname = Column(String)
    groupdescription = Column(String)
    locationid = Column(Integer, ForeignKey('locations.locationid', ondelete='SET NULL'))
    requesttime = Column(DateTime)
    requesteduserid = Column(UUID, ForeignKey('users.userid', ondelete='SET NULL'))
    periodid = Column(Integer, ForeignKey('periods.periodid', ondelete='CASCADE'))
    minimumlevel = Column(Integer, default='0')
    maximumlevel = Column(Integer, default='0')
    musicid = Column(Integer, ForeignKey('musics.musicid',ondelete='SET NULL'), nullable=True)
    musicwritein = Column(String)
    ismusical = Column(Integer, default='0')
    iseveryone = Column(Integer, default='0')
    status = Column(String)
    lastchecked = Column(DateTime, default=func.current_date())
    version = Column(Integer, default=0)
    log = Column(Text(convert_unicode=True))
    noinstrument = Column(Integer, default=0, server_default='0')   #number of places for people without an instrument

    @property
    def serialize(self):
        return serialize_class(self, self.__class__)

    #returns the total number of players that are needed for this group
    @property
    def totalinstrumentation(self):
        total = int(self.noinstrument or 0)
        for i in getconfig('Instruments').split(","):
            total = total + int(getattr(self,i) or 0)
        return int(total)

    #returns everything about this group that is worth recording in its history, as it is in this session right now
    def snapshot(self,session):
        def number(value):
            try:
                return int(value or 0)
            except ValueError:
                return 0
        session.flush()
        thisperiod = session.query(period).filter(period.periodid == self.periodid).first() if self.periodid else None
        thislocation = session.query(location).filter(location.locationid == self.locationid).first() if self.locationid else None
        thismusic = session.query(music).filter(music.musicid == self.musicid).first() if self.musicid else None
        players = session.query(user.userid, user.firstname, user.lastname, groupassignment.instrumentname).join(
            groupassignment, groupassignment.userid == user.userid).filter(
            groupassignment.groupid == self.groupid).order_by(user.firstname, user.lastname).all()
        return {
            'name': self.groupname or '',
            'details': {
                'Description': self.groupdescription or '',
                'Period': '%s %s' % (thisperiod.starttime.strftime('%a %d %b'), thisperiod.periodname) if thisperiod else '',
                'Location': thislocation.locationname if thislocation else '',
                'Music': '%s - %s' % (thismusic.composer or 'Unknown', thismusic.musicname or 'Untitled') if thismusic else self.musicwritein or '',
                'Status': self.status or '',
                'Minimum level': str(number(self.minimumlevel) or 'Auto'),
                'Maximum level': str(number(self.maximumlevel) or 'Auto'),
                'Counts towards play totals': 'Yes' if number(self.ismusical) else 'No'
            },
            'chairs': dict([(i, number(getattr(self,i))) for i in getconfig('Instruments').split(",")] + [(NOINSTRUMENT, number(self.noinstrument))]),
            'players': {p.userid: ('%s %s' % (p.firstname or '', p.lastname or ''), showinstrument(p.instrumentname)) for p in players}
        }

    #adds an entry to this group's history. Doesn't commit, so the entry is only kept if the change it describes is.
    #before is the snapshot from before the change, or None if the group is new. notes are extra lines to go at the top of the entry.
    #thisuser is the person who made the change, or None if the app did it by itself. Nothing is added if there is nothing to say.
    def addhistory(self,session,thisuser,before=None,notes=()):
        after = self.snapshot(session)
        lines = list(notes) + describechanges(before,after)
        if not lines:
            return
        roster = {}
        for name, instrumentname in after['players'].values():
            roster.setdefault(instrumentname,[]).append(name)
        session.add(grouplog(
            groupid = self.groupid,
            logtime = datetime.datetime.now(),
            userid = thisuser.userid if thisuser is not None else None,
            username = '%s %s' % (thisuser.firstname or '', thisuser.lastname or '') if thisuser is not None else None,
            changes = json.dumps(lines),
            players = json.dumps(roster)
        ))

    #returns this group's history for display, newest first
    def gethistory(self,session):
        def when(time):
            return time.strftime('%a %d %b, %H:%M' if time.year == datetime.datetime.now().year else '%a %d %b %Y, %H:%M')
        history = []
        for entry in session.query(grouplog).filter(grouplog.groupid == self.groupid).order_by(grouplog.grouplogid.desc()).all():
            roster = json.loads(entry.players)
            history.append({
                'time': when(entry.logtime),
                'user': entry.username or 'Automatic',
                'changes': json.loads(entry.changes),
                'players': [[i, roster[i]] for i in sorted(roster, key=lambda i: instrumentlist.index(i) if i in instrumentlist else len(instrumentlist))]
            })
        #entries from before the grouplogs table existed are all in one column, in the form "time;text,time;text"
        for entry in reversed(re.split(r',(?=\d{4}-\d\d-\d\d \d\d:\d\d;)', self.log or '')):
            time, separator, text = entry.partition(';')
            if separator:
                who = re.search(r' \((?:Requested )?by ([^()]*)\)$', text)
                history.append({
                    'time': when(datetime.datetime.strptime(time, '%Y-%m-%d %H:%M')),
                    'user': who.group(1) if who else '',
                    'changes': [text[:who.start()] if who else text],
                    'players': None
                })
        return history

    #assignments is an optional list of objects with a userid and instrumentname. If given, it is used in place of the players saved in the database
    def getAverageLevel(self,session,assignments=None):
        debuglog('GETAVERAGELEVEL: Getting average level of group %s' % (self.groupid))
        if assignments is not None:
            if len(assignments) == 0:
                return None
            return session.query(func.avg(instrument.level)).filter(
                or_(*[and_(instrument.userid == a.userid, instrument.instrumentname == a.instrumentname) for a in assignments])
            ).scalar()
        levelob = session.query(
            func.avg(instrument.level
            ).label('averageLevel')
            ).join(user, user.userid == instrument.userid
            ).join(
                groupassignment,
                and_(
                    groupassignment.instrumentname == instrument.instrumentname,
                    user.userid == groupassignment.userid)
            ).filter(groupassignment.groupid == self.groupid).first()
        debuglog('GETAVERAGELEVEL: Found average level of group %s to be %s' % (self.groupid,levelob.averageLevel))
        return levelob.averageLevel

    #this function obtains the minimum level that players will be filled automatically into a group, depending on if it's explicitly set, or has players already assigned
    def getminlevel(self,session,assignments=None):
        debuglog('GETMINLEVEL: finding minimum level of group %s' % (self.groupid))
        #if the group is set to "auto", i.e. blank or 0, find the minimum level of all the players currently playing in the group
        if self.minimumlevel is None or self.minimumlevel == '' or self.minimumlevel == '0' or self.minimumlevel == 0:
            averageLevel = self.getAverageLevel(session,assignments)
            #if we find at least one player in this group, set the minimumlevel to be the average level rounded down
            if averageLevel is not None:
                # if the average level equals the maximum level possible, it is full of people of maximum level. Set the minimum auto assignment level to be the maximum
                if float(averageLevel) == float(getconfig('MaximumLevel')):
                    level = int(getconfig('MaximumLevel'))
                else:
                    # the minimum level will be the average level rounded down
                    level = int(math.ceil(averageLevel)) - 1
                    if level < 1:
                        level = 1
            #if we don't find a player in this group, set the minimum level to be 0 (not allowed to autofill)
            else: 
                level = 0
        #if this group's minimum level is explicitly set, use that setting
        else:
            level = self.minimumlevel
        debuglog('GETMINLEVEL: Found minimum level of group %s to be %s' % (self.groupid,level))
        return int(level)

    #this function obtains the max level, depending on if it's explicitly set, or has players already assigned
    def getmaxlevel(self,session,assignments=None):
        debuglog('GETMAXLEVEL: finding maximum level of group %s' % (self.groupid))
        #if the group is set to "auto", i.e. blank or 0, find the minimum level of all the players currently playing in the group
        if self.maximumlevel is None or self.maximumlevel == '' or self.maximumlevel == '0' or self.maximumlevel == 0:
            averageLevel = self.getAverageLevel(session,assignments)
            #if we find at least one player in this group, set the minimumlevel to be the average level, rounded up
            if averageLevel is not None:
                # the minimum level will be the average level rounded up
                level = int(math.ceil(averageLevel))
                if level < 1:
                    level = 1
            #if we don't find a player in this group, set the minimum level to be 0 (not allowed to autofill)
            else: 
                level = 0
        #if this group's minimum level is explicitly set, use that setting
        else:
            level = self.maximumlevel
        debuglog('GETMAXLEVEL: Found maximum level of group %s to be %s' % (self.groupid,level))
        return int(level)

    #deletes the group. Doesn't commit, so that any locks are held until the caller is finished
    def delete(self, session):
        thisgroupassignments = session.query(groupassignment).filter(groupassignment.groupid == self.groupid).all()
        for a in thisgroupassignments:
            session.delete(a)
        session.flush()
        session.delete(self)
        session.flush()

    #returns whether this group has everything it needs to be confirmed: a name, period, location, and a player in every chair
    def readytoconfirm(self, playercount):
        return bool(self.groupname and self.periodid and self.locationid) and self.totalinstrumentation > 0 and self.totalinstrumentation == playercount

    #checks if the group can be confirmed, and confirms the group. Raises a ValidationError without changing anything if it can't be.
    #Doesn't commit. The group and its period have to be locked first, see lockperiods
    def confirm(self, session):
        log('CONFIRMGROUP: Attempting to confirm group name:%s id:%s' % (self.groupname,self.groupid))
        if not self.readytoconfirm(session.query(groupassignment).filter(groupassignment.groupid == self.groupid).count()):
            raise ValidationError('It needs a name, a period, a location and a player in every chair.')
        thisperiod = getperiod(session,self.periodid)
        others = session.query(group).filter(group.periodid == self.periodid, group.groupid != self.groupid)
        if others.join(location).filter(group.locationid == self.locationid, location.locationname != 'None').first() is not None:
            raise ValidationError('Its location is already being used at this time.')
        if self.musicid is not None and others.filter(group.musicid == self.musicid).first() is not None:
            raise ValidationError('Its music is already being used at this time.')
        if self.checkplayerclash(session,thisperiod):
            raise ValidationError('At least one of its players is in another group at this time.')
        unavailable = session.query(user).join(groupassignment, groupassignment.userid == user.userid).filter(
            groupassignment.groupid == self.groupid,
            or_(user.isactive != 1, user.arrival > thisperiod.starttime, user.departure < thisperiod.endtime)).first()
        if unavailable is not None:
            raise ValidationError('%s %s is inactive or not at camp at this time.' % (unavailable.firstname, unavailable.lastname))
        self.status = 'Confirmed'
        log('CONFIRMGROUP: Successfully confirmed group name:%s id:%s' % (self.groupname,self.groupid))

    #adds a single player to this group. The object passed in needs to have at least a userid
    def addplayer(self,session,player,instrumentname):
        #check if this user plays this instrument. Anyone can take a place that has no instrument
        if instrumentname is not None and session.query(instrument).filter(instrument.userid == player.userid, instrument.instrumentname == instrumentname).first() is None:
            log('ADDPLAYER: Found that player %s %s does not play instrument %s, cannot assign them to group %s' % (player.firstname,player.lastname,instrumentname,self.groupid))
            raise Exception('Found that player %s %s does not play instrument %s, cannot assign them to group %s' % (player.firstname,player.lastname,instrumentname,self.groupid))
        #if the player is already in this group, don't make another groupassignment, just log it.
        if session.query(groupassignment).filter(groupassignment.userid == player.userid, groupassignment.groupid == self.groupid).first() is not None:
            log('ADDPLAYER: Found that player %s %s is already in this group. Made no changes to this player.' % (player.firstname,player.lastname))
        #if the player is in another group at this time, raise an exception
        elif self.periodid is not None and session.query(groupassignment).join(group).filter(groupassignment.userid == player.userid, group.periodid == self.periodid).first() is not None:
            log('ADDPLAYER: Found that player %s %s is already assigned to a group during this period.' % (player.firstname,player.lastname))
            raise Exception('Found that player %s %s is already assigned to a group during this period.' % (player.firstname,player.lastname))
        #otherwise, create a groupassignment for them
        else:
            log('ADDPLAYER: Adding player %s %s to group playing instrument %s' % (player.firstname,player.lastname,instrumentname))
            playergroupassignment = groupassignment(userid = player.userid, groupid = self.groupid, instrumentname = instrumentname)
            session.add(playergroupassignment)

    #checks if this group can fit into a given period or not (checks player clashes with other groups)
    def checkplayerclash(self,session,selectedperiod):
        playersPlayingInPeriod = session.query(groupassignment.userid).join(group).filter(group.groupid != self.groupid).filter(group.periodid == selectedperiod.periodid)
        if session.query(groupassignment.userid).filter(groupassignment.groupid == self.groupid, groupassignment.userid.in_(playersPlayingInPeriod)).first() is not None:
            log('CHECKPLAYERCLASH: Found a player clash for group with id:%s and period id:%s' % (self.groupid,selectedperiod.periodid))
            return True
        else:
            log('CHECKPLAYERCLASH: Found that group id:%s can fit into period id:%s' % (self.groupid,selectedperiod.periodid))
            return False

    def purgeoldplayers(self,session):
        log('GROUPPURGE: Purging old players from group name:%s id:%s' % (self.groupname,self.groupid))
        oldplayers = session.query(groupassignment
                        ).join(user
                        ).filter(
                            groupassignment.groupid == self.groupid,
                            or_(
                            user.departure < datetime.datetime.now(),
                            user.isactive != 1
                            )
                        ).all()
        if len(oldplayers) > 0:
            before = self.snapshot(session)
            for p in oldplayers:
                session.delete(p)
            self.version = (self.version or 0) + 1
            self.addhistory(session,None,before,['Took out players who have left camp or are no longer active'])
        return False

#compares two group snapshots and describes the differences in words. If there is no snapshot from before, the group is new
def describechanges(before,after):
    lines = []
    isnew = before is None
    if isnew:
        before = {'name': '', 'details': {}, 'chairs': {}, 'players': {}}
    elif before['name'] != after['name']:
        lines.append('Renamed from "%s" to "%s"' % (before['name'], after['name']))
    for key, new in after['details'].items():
        old = before['details'].get(key,'')
        #a new group's other details are just the defaults
        if new == old or (isnew and key not in ('Period','Location','Music')):
            continue
        elif old == '':
            lines.append('%s set to %s' % (key, new))
        elif new == '':
            lines.append('%s cleared (was %s)' % (key, old))
        else:
            lines.append('%s changed from %s to %s' % (key, old, new))
    chairs = ['%s %s to %s' % (i, before['chairs'].get(i,0), n) for i, n in after['chairs'].items() if n != before['chairs'].get(i,0)]
    if chairs and not isnew:
        lines.append('Chairs changed: %s' % ', '.join(chairs))
    def describe(p):
        return p[0] if p[1] == NOINSTRUMENT else '%s (%s)' % p
    added = [describe(p) for u, p in after['players'].items() if u not in before['players']]
    removed = [describe(p) for u, p in before['players'].items() if u not in after['players']]
    if added:
        lines.append('Added %s' % ', '.join(added))
    if removed:
        lines.append('Removed %s' % ', '.join(removed))
    for u, (name, instrumentname) in after['players'].items():
        if u in before['players'] and before['players'][u][1] != instrumentname:
            lines.append('Moved %s from %s to %s' % (name, before['players'][u][1], instrumentname))
    return lines

#Locks stop two people from saving clashing groups at the same time. They are held until the session commits or rolls back.
#Anything that checks for clashes in a period has to lock the period before it checks. The second person to save waits here for the first, then sees what they saved.
#To avoid deadlocks, always lock periods before groups, and lock everything you need of each in one call.
#Objects that were already loaded are refreshed, as they may have changed while we waited.
def lockperiods(session,*periodids):
    return session.query(period).filter(period.periodid.in_([p for p in periodids if p])
                    ).order_by(period.periodid).populate_existing().with_for_update().all()

def lockgroups(session,*groupids):
    return session.query(group).filter(group.groupid.in_([g for g in groupids if g])
                    ).order_by(group.groupid).populate_existing().with_for_update().all()

#gets a group object from a groupid
def getgroup(session,groupid):
    if groupid is None:
        return None
    else:
        thisgroup = session.query(group).filter(group.groupid == groupid).first()
        if thisgroup is None:
            raise NotFoundError('Could not find group in database')
        else:
            return thisgroup

#one entry in the history of a group. The name of the user is kept as well as their id, so that the history still makes sense if they're deleted
class grouplog(Base):
    __tablename__ = 'grouplogs'

    grouplogid = Column(Integer, primary_key=True, unique=True)
    groupid = Column(Integer, ForeignKey('groups.groupid', ondelete='CASCADE'), index=True)
    logtime = Column(DateTime)
    userid = Column(UUID, ForeignKey('users.userid', ondelete='SET NULL'))
    username = Column(String)
    changes = Column(Text)      #JSON list of sentences
    players = Column(Text)      #JSON of who was in the group after the change: {instrument: [names]}

class grouptemplate(Base):
    __tablename__ = 'grouptemplates'

    grouptemplateid = Column(Integer, primary_key=True, unique=True)
    grouptemplatename = Column(String)
    size = Column(String)
    minimumlevel = Column(Integer)
    maximumlevel = Column(Integer)
    defaultlocationid = Column(Integer, ForeignKey('locations.locationid', ondelete='SET NULL'))

    @property
    def serialize(self):
        return serialize_class(self, self.__class__)

#gets a grouptemplate object from a grouptemplateid
def getgrouptemplate(session,grouptemplateid):
    if grouptemplateid is None:
        return None
    else:
        thisgrouptemplate = session.query(grouptemplate).filter(grouptemplate.grouptemplateid == grouptemplateid).first()
        if thisgrouptemplate is None:
            raise NotFoundError('Could not find grouptemplate in database')
        else:
            return thisgrouptemplate

class instrument(Base):
    __tablename__ = 'instruments'

    instrumentid = Column(Integer, primary_key=True, unique=True)
    userid = Column(UUID, ForeignKey('users.userid', ondelete='CASCADE'))
    instrumentname = Column(String)
    level = Column(Integer)
    isprimary = Column(Integer)
    isactive = Column(Integer)

    @property
    def serialize(self):
        return serialize_class(self, self.__class__)

#gets a instrument object from a instrumentid
def getinstrument(session,instrumentid):
    if instrumentid is None:
        return None
    else:
        thisinstrument = session.query(instrument).filter(instrument.instrumentid == instrumentid).first()
        if thisinstrument is None:
            raise NotFoundError('Could not find instrument in database')
        else:
            return thisinstrument

class groupassignment(Base):
    __tablename__ = 'groupassignments'

    groupassignmentid = Column(Integer, primary_key=True, unique=True)
    userid = Column(UUID, ForeignKey('users.userid', ondelete='CASCADE'))
    groupid = Column(Integer, ForeignKey('groups.groupid', ondelete='CASCADE'))
    instrumentname = Column(String)

    @property
    def serialize(self):
        return serialize_class(self, self.__class__)

#gets a groupassignment object from a groupassignmentid
def getgroupassignment(session,groupassignmentid):
    if groupassignmentid is None:
        return None
    else:
        thisgroupassignment = session.query(groupassignment).filter(groupassignment.groupassignmentid == groupassignmentid).first()
        if thisgroupassignment is None:
            raise Exception('Could not find groupassignment in database')
        else:
            return thisgroupassignment

class location(Base):
    __tablename__ = 'locations'

    locationid = Column(Integer, primary_key=True, unique=True)
    locationname = Column(String)
    capacity = Column(Integer, default='0')
    autoallocate = Column(Integer, default='1')

    @property
    def serialize(self):
        return serialize_class(self, self.__class__)

#gets a location object from a locationid
def getlocation(session,locationid):
    if locationid is None:
        return None
    else:
        if locationid is None:
            return None
        else:
            thislocation = session.query(location).filter(location.locationid == locationid).first()
            if thislocation is None:
                raise NotFoundError('Could not find location in database')
            else:
                return thislocation

class period(Base):
    __tablename__ = 'periods'

    periodid = Column(Integer, primary_key=True, unique=True)
    starttime = Column(DateTime)
    endtime = Column(DateTime)
    periodname = Column(String)
    meal = Column(Integer)
    confirmed = Column(Integer, default=0, server_default='0')     #1 once its scheduling is finished. A day is still being scheduled until all of its periods are confirmed

    @property
    def serialize(self):
        return serialize_class(self, self.__class__)

    def getmealstats(self, session):
        if (self.meal != 1):
            return null
        else:
            mealstats = {
                'name':self.periodname,
                'periodid': self.periodid,
                'starttime':self.starttime,
                'endtime':self.endtime,
            }
            absentusers_subquery = session.query(user.userid
                ).join(groupassignment
                ).join(group
                ).filter(
                    group.groupname == 'absent',
                    group.periodid == self.periodid
                    )
            #find the users that are present and not marked absent
            mealstats['totals'] = {
                'byDietaryRequirement': session.query(
                        user.agecategory,
                        user.dietaryrequirements,
                        func.count(user.agecategory + user.dietaryrequirements).label("count")
                    ).filter(
                        user.arrival <= self.starttime, 
                        user.departure >= self.starttime, 
                        user.isactive == 1,
                        ~user.userid.in_(absentusers_subquery)
                    ).group_by(user.agecategory, user.dietaryrequirements
                    ).order_by(user.agecategory, user.dietaryrequirements
                    ).all(),
                'byAgeCategory': session.query(
                        user.agecategory.label("name"),
                        func.count(user.agecategory).label("count")
                    ).filter(
                        user.arrival <= self.starttime, 
                        user.departure >= self.starttime, 
                        user.isactive == 1,
                        ~user.userid.in_(absentusers_subquery)
                    ).group_by(user.agecategory
                    ).order_by(user.agecategory
                    ).all()
            }
            mealstats['total'] = 0
            for category in mealstats['totals']['byAgeCategory']:
                mealstats['total'] = int(mealstats['total']) + int(category.count)
            return mealstats

#gets a period object from a periodid
def getperiod(session,periodid):
    if periodid is None:
        return None
    else:
        thisperiod = session.query(period).filter(period.periodid == periodid).first()
        if thisperiod is None:
            raise NotFoundError('Could not find period in database')
        else:
            return thisperiod

#A job that people sign themselves up for during a period, such as cleaning up after dinner. See duties.py
class duty(Base):
    __tablename__ = 'duties'

    dutyid = Column(Integer, primary_key=True, unique=True)
    periodid = Column(Integer, ForeignKey('periods.periodid', ondelete='CASCADE'), nullable=False, index=True)
    dutyname = Column(String, nullable=False)
    dutydescription = Column(String)
    tasks = Column(Text)    #JSON list of the things to do, as strings
    people = Column(Integer, nullable=False)    #how many people are needed. If it's 0, only admins and duty managers can see the duty, unless it's for all campers
    allcampers = Column(Integer, default=0, server_default='0')     #1 if everyone does it, so nobody signs up and it's on everyone's schedule
    allday = Column(Integer, default=0, server_default='0')     #1 if it goes on all day, so it has no times. The period only says which day it's on
    #only set if the duty has its own time. Otherwise it's at the same time as the period
    starttime = Column(DateTime)
    endtime = Column(DateTime)
    #set when an admin or duty manager adds or changes the duty on the website. Uploading config.xml then leaves it alone
    edited = Column(Integer, default=0, server_default='0')
    configname = Column(String)     #the duty's name in config.xml, if it has been renamed on the website

class dutyassignment(Base):
    __tablename__ = 'dutyassignments'
    __table_args__ = (UniqueConstraint('dutyid', 'userid'),)

    dutyassignmentid = Column(Integer, primary_key=True, unique=True)
    dutyid = Column(Integer, ForeignKey('duties.dutyid', ondelete='CASCADE'), nullable=False)
    userid = Column(UUID, ForeignKey('users.userid', ondelete='CASCADE'), nullable=False, index=True)

class announcement(Base):
    __tablename__ = 'announcements'

    announcementid = Column(Integer, primary_key=True, unique=True)
    creationtime = Column(DateTime)
    content = Column(Text(convert_unicode=True))

#gets a announcement object from a announcementid
def getannouncement(session,announcementid):
    if announcementid is None:
        return None
    else:
        thisannouncement = session.query(announcement).filter(announcement.announcementid == announcementid).first()
        if thisannouncement is None:
            raise NotFoundError('Could not find announcement in database')
        else:
            return thisannouncement

#an invite email that was sent as part of a batch from the user administration page. See invites.py
class inviteemail(Base):
    __tablename__ = 'inviteemails'

    inviteid = Column(Integer, primary_key=True, unique=True)
    batchid = Column(UUID, index=True)
    userid = Column(UUID)
    status = Column(String) #Waiting, Sent or Failed
    problem = Column(Text)
    updatetime = Column(DateTime)

#add the columns for each instrument in the application configuration to the group, grouptemplate, music and location tables
instrumentlist = getconfig('Instruments').split(",")
if any(isreservedinstrument(i) for i in instrumentlist):
    raise CriticalError('The Instruments setting has a blank instrument or one called "%s". That name is reserved for places in a group without an instrument.' % NOINSTRUMENT)
log('Setting up columns for instruments in database: %s' % getconfig('Instruments'))
for i in instrumentlist:
    setattr(group, i, Column(Integer, default='0'))
    setattr(grouptemplate, i, Column(Integer, default='0'))
    setattr(music, i, Column(Integer, default='0'))
    setattr(location, i, Column(Integer, default='1'))

log('Synchronising database schema...')
try:
    Base.metadata.create_all(engine)
    #create_all doesn't add columns to tables that already exist
    if 'noinstrument' not in [c['name'] for c in sqlalchemy.inspect(engine).get_columns('groups')]:
        engine.execute('ALTER TABLE groups ADD COLUMN IF NOT EXISTS noinstrument INTEGER DEFAULT 0')
        log('Added the noinstrument column to the groups table')
    if 'edited' not in [c['name'] for c in sqlalchemy.inspect(engine).get_columns('duties')]:
        engine.execute('ALTER TABLE duties ADD COLUMN IF NOT EXISTS edited INTEGER DEFAULT 0, ADD COLUMN IF NOT EXISTS configname VARCHAR')
        log('Added the edited and configname columns to the duties table')
    if 'allcampers' not in [c['name'] for c in sqlalchemy.inspect(engine).get_columns('duties')]:
        engine.execute('ALTER TABLE duties ADD COLUMN IF NOT EXISTS allcampers INTEGER DEFAULT 0')
        log('Added the allcampers column to the duties table')
    if 'tasks' not in [c['name'] for c in sqlalchemy.inspect(engine).get_columns('duties')]:
        engine.execute('ALTER TABLE duties ADD COLUMN IF NOT EXISTS tasks TEXT')
        log('Added the tasks column to the duties table')
    if 'allday' not in [c['name'] for c in sqlalchemy.inspect(engine).get_columns('duties')]:
        engine.execute('ALTER TABLE duties ADD COLUMN IF NOT EXISTS allday INTEGER DEFAULT 0')
        log('Added the allday column to the duties table')
    if not {'isdutymanager', 'isschedulemanager'} <= {c['name'] for c in sqlalchemy.inspect(engine).get_columns('users')}:
        engine.execute('ALTER TABLE users ADD COLUMN IF NOT EXISTS isdutymanager INTEGER DEFAULT 0, ADD COLUMN IF NOT EXISTS isschedulemanager INTEGER DEFAULT 0')
        log('Added the isdutymanager and isschedulemanager columns to the users table')
    if not {'familyid', 'isfamilyleader'} <= {c['name'] for c in sqlalchemy.inspect(engine).get_columns('users')}:
        engine.execute('ALTER TABLE users ADD COLUMN IF NOT EXISTS familyid INTEGER REFERENCES families(familyid) ON DELETE SET NULL, ADD COLUMN IF NOT EXISTS isfamilyleader INTEGER DEFAULT 0')
        engine.execute('CREATE INDEX IF NOT EXISTS ix_users_familyid ON users (familyid)')
        log('Added the familyid and isfamilyleader columns to the users table')
    if 'confirmed' not in [c['name'] for c in sqlalchemy.inspect(engine).get_columns('periods')]:
        engine.execute('ALTER TABLE periods ADD COLUMN IF NOT EXISTS confirmed INTEGER DEFAULT 0')
        log('Added the confirmed column to the periods table')
    log('Sucessfully synchronised database schema')
except Exception as ex:
        log('Failed to synchronise database schema with exception: %s.' % ex)

#this section manages the admin user. This will be the user that the admin will use to set up the database from the webapp
session = Session()
#try to find a user named 'Administrator' whos ID matches the app's configured AdminUUID
admin = session.query(user).filter(user.logonid == getconfig('AdminUUID'), user.firstname == 'Administrator').first()
#if we don't find one, it means that this is the first boot, or the AdminUUID has been changed
if admin is None:
    #try to find a user called Administrator
    findadmin = session.query(user).filter(user.firstname == 'Administrator').first()
    #if we find one, it means that someone has changed the AdminUUID parameter. Update this user to match it.
    if findadmin is not None:
        log('Found Administrator user did not match AdminUUID parameter. Updating the user details to match.')
        findadmin.logonid = getconfig('AdminUUID')
        session.merge(findadmin)
    #if we don't find one, this is the first boot of the app. Create the administrator user.
    else:
        log('Welcome to the music camp scheduler! This is the first boot of the app. Look in your applicaiton parameters for the AdminUUID parameter, then log in to the setup page with websitename/user/AdminUUID(replace this with your admin UUID)/setup/')
        admin = user(logonid = getconfig('AdminUUID'), userid = str(uuid.uuid4()), firstname = 'Administrator', lastname = 'A', isactive = 0, \
            arrival = datetime.datetime.strptime(getconfig('StartTime'), '%Y-%m-%d %H:%M'), departure = datetime.datetime.strptime(getconfig('EndTime'), '%Y-%m-%d %H:%M'))
        session.add(admin)
    session.commit()

session.flush()

#reads the duties inside a <Period> of config.xml, as a list of dictionaries with the columns of a duty. date is the day that the period is on.
#A duty with a Date is only for that day, and replaces the one with the same name that is for every day
def readduties(periodconfig,date):
    everyday, thisday = {}, {}
    for d in periodconfig.get_elements('Duty'):
        name = (d['Name'] or '').strip()
        people = (d['People'] or '').strip()
        allcampers = 1 if (d['AllCampers'] or '').strip() == '1' else 0
        if allcampers and people == '':
            people = '0'
        if name == '' or not people.isdecimal():
            raise ValidationError('Every Duty in the period "%s" needs a Name, and either a People of 0 or more or AllCampers="1"' % periodconfig['Name'])
        if d['Date']:
            try:
                onlydate = datetime.datetime.strptime(d['Date'].strip(), '%Y-%m-%d').date()
            except ValueError:
                raise ValidationError('The Date of the duty "%s" must be in the format YYYY-MM-DD' % name)
            if onlydate != date.date():
                continue
        allday = 1 if (d['AllDay'] or '').strip() == '1' else 0
        times = [None, None]
        if allday and (d['StartTime'] or d['EndTime']):
            raise ValidationError('The duty "%s" is AllDay, so it can\'t have a StartTime or EndTime' % name)
        if d['StartTime'] or d['EndTime']:
            try:
                times = [datetime.datetime.combine(date.date(), datetime.datetime.strptime(d[t] or '', '%H:%M').time()) for t in ('StartTime','EndTime')]
            except ValueError:
                raise ValidationError('The duty "%s" needs both a StartTime and an EndTime in the format HH:mm, or neither' % name)
            if times[1] <= times[0]:
                raise ValidationError('The EndTime of the duty "%s" must be after its StartTime' % name)
        (thisday if d['Date'] else everyday)[name] = {'dutyname': name, 'dutydescription': (d['Description'] or '').strip(),
            'tasks': json.dumps([t.cdata.strip() for t in d.get_elements('Task') if t.cdata.strip()]),
            'people': int(people), 'allcampers': allcampers, 'allday': allday, 'starttime': times[0], 'endtime': times[1]}
    return list({**everyday, **thisday}.values())

#Database Build section. The below configures periods and groups depending on how the config.xml is configured.
def dbbuild(configfile):
    try:
        log('Initiating initial database build from config file')
        conf = untangle.parse(configfile)
        #Grab the camp start and end times from the config file
        CampStartTime = datetime.datetime.strptime(getconfig('StartTime'), '%Y-%m-%d %H:%M')
        CampEndTime = datetime.datetime.strptime(getconfig('EndTime'), '%Y-%m-%d %H:%M')
        #Prepare for the loop, which will go through each day of camp and create an instance of each day's period
        ThisDay = datetime.datetime.strptime(datetime.datetime.strftime(CampStartTime, '%Y-%m-%d'), '%Y-%m-%d')
        #start our session, then go through the loop
        session = Session()
        loop = 'start'
        find_location = session.query(location).filter(location.locationname == 'None').first()
        if find_location is None:
            session.add(location(locationname = 'None', autoallocate = 0))
            log('Created location: None')
        for x in range(0,len(conf.root.CampDetails.Location)):
            find_location = session.query(location).filter(location.locationname == conf.root.CampDetails.Location[x]['Name']).first()
            if find_location is None:
                newlocation = location(
                    locationname=conf.root.CampDetails.Location[x]['Name'],
                    capacity=conf.root.CampDetails.Location[x]['Capacity']
                    )
                log('Created location: %s' % newlocation.locationname)
                if conf.root.CampDetails.Location[x]['AutoAllocate'] is not None:
                    newlocation.autoallocate = conf.root.CampDetails.Location[x]['AutoAllocate']
                if conf.root.CampDetails.Location[x]['DisabledInstruments'] is not None:
                    for i in conf.root.CampDetails.Location[x]['DisabledInstruments'].split(','):
                        setattr(newlocation,i,0)
                session.add(newlocation)
        session.commit()
        #For each day covered by the camp start and end time
        while loop == 'start':
            log('Creating initial groups for %s' % ThisDay)
            #For each period covered by the camp's configured period list
            for x in range(0,len(conf.root.CampDetails.Period)):
                ThisStartTime = datetime.datetime.strptime((datetime.datetime.strftime(ThisDay, '%Y-%m-%d') + ' ' + conf.root.CampDetails.Period[x]['StartTime']),'%Y-%m-%d %H:%M')
                ThisEndTime = datetime.datetime.strptime((datetime.datetime.strftime(ThisDay, '%Y-%m-%d') + ' ' + conf.root.CampDetails.Period[x]['EndTime']),'%Y-%m-%d %H:%M')
                ThisPeriodName = conf.root.CampDetails.Period[x]['Name']
                ThisPeriodMeal = conf.root.CampDetails.Period[x]['Meal']
                ThisPeriodDuties = readduties(conf.root.CampDetails.Period[x],ThisDay)
                find_period = session.query(period).filter(period.periodname == ThisPeriodName,period.starttime == ThisStartTime,period.endtime == ThisEndTime).first()
                #only create periods and groups if we are inside the specific camp start and end time
                if ThisStartTime <= CampEndTime and ThisStartTime >= CampStartTime:
                    find_period = session.query(period).filter(period.periodname == ThisPeriodName,period.starttime == ThisStartTime,period.endtime == ThisEndTime).first()
                    #if no period exists in the database, create it
                    if find_period is None:
                        find_period = period(periodname = ThisPeriodName,starttime = ThisStartTime,endtime = ThisEndTime,meal=ThisPeriodMeal)
                        session.add(find_period)
                        log('Created period: %s at %s with meal switch set to %s' % (find_period.periodname, find_period.starttime, find_period.meal))
                    #create this period's duties. If one already exists, only its details are updated, so nobody loses their place.
                    #Duties that an admin has changed on the website are left as they are
                    session.flush()
                    for d in ThisPeriodDuties:
                        find_duty = session.query(duty).filter(duty.periodid == find_period.periodid, func.coalesce(duty.configname, duty.dutyname) == d['dutyname']).first()
                        if find_duty is None:
                            session.add(duty(periodid = find_period.periodid, **d))
                            log('Created duty: %s for %s people during period %s at %s' % (d['dutyname'], d['people'], find_period.periodname, find_period.starttime))
                        elif not find_duty.edited:
                            for key, value in d.items():
                                setattr(find_duty, key, value)
                    #check if this period has public events that need to be created
                    for x in range(0,len(conf.root.CampDetails.PublicEvent)):
                        find_event = session.query(group).filter(group.groupname == conf.root.CampDetails.PublicEvent[x]['Name'],group.periodid == find_period.periodid,group.iseveryone == 1,group.ismusical == 0).first()
                        if find_event is None and find_period.periodname == conf.root.CampDetails.PublicEvent[x]['Period']:
                            find_location = session.query(location).filter(location.locationname == conf.root.CampDetails.PublicEvent[x]['Location']).first()
                            if find_location is None:
                                log('User input a location that does not exist when configuring event %s' % conf.root.CampDetails.PublicEvent[x]['Name'])
                            else:
                                find_event = group(groupname = conf.root.CampDetails.PublicEvent[x]['Name'],periodid = find_period.periodid,iseveryone = 1,ismusical = 0,locationid = find_location.locationid,status="Confirmed",requesttime=datetime.datetime.now())
                                if conf.root.CampDetails.PublicEvent[x]['Description'] is not None:
                                    find_event.groupdescription = conf.root.CampDetails.PublicEvent[x]['Description']
                                session.add(find_event)
                                log('Created public event: %s during period %s at %s' % (find_event.groupname, find_period.periodname, find_period.starttime))
                    #if no absentgroup exists in the database, create it
                    find_absent_group = session.query(group).filter(group.groupname == 'absent',group.periodid == find_period.periodid).first()
                    if find_absent_group is None:
                        find_absent_group = group(groupname = 'absent',periodid = find_period.periodid,ismusical=0,status="Confirmed",requesttime=datetime.datetime.now(),minimumlevel=0,maximumlevel=0)
                        session.add(find_absent_group)
                        log('Created group: placeholder for absentees at %s' % (find_period.starttime))
                #if we hit the camp's configured end time, then stop looping
                if ThisStartTime > CampEndTime:
                    loop = 'stop'
            ThisDay = ThisDay + datetime.timedelta(days=1)    
        #create group templates
        session.commit()
        for x in range(0,len(conf.root.CampDetails.GroupTemplate)):
            find_template = session.query(grouptemplate).filter(grouptemplate.grouptemplatename == conf.root.CampDetails.GroupTemplate[x]['Name']).first()
            if find_template is None:
                template = grouptemplate()
                attributelist = [a for a in dir(template) if not a.startswith('_') and not callable(getattr(template,a)) and not a == 'grouptemplateid' and not a == 'metadata' and not a == 'serialize']
                for v in attributelist:
                    if conf.root.CampDetails.GroupTemplate[x]['%s' % v] is not None:
                        setattr(template, v, conf.root.CampDetails.GroupTemplate[x]['%s' % v])
                    else:
                        setattr(template, v, 0)
                setattr(template, 'grouptemplatename', conf.root.CampDetails.GroupTemplate[x]['Name'])
                setattr(template, 'size', conf.root.CampDetails.GroupTemplate[x]['Size'])
                setattr(template, 'minimumlevel', conf.root.CampDetails.GroupTemplate[x]['MinimumLevel'])
                setattr(template, 'maximumlevel', conf.root.CampDetails.GroupTemplate[x]['MaximumLevel'])
                if conf.root.CampDetails.GroupTemplate[x]['DefaultLocation'] is not None:
                    defaultloc = session.query(location).filter(location.locationname == conf.root.CampDetails.GroupTemplate[x]['DefaultLocation']).first()
                    log('Found group default location for %s to be %s' % (template.grouptemplatename, defaultloc.locationname))
                    setattr(template, 'defaultlocationid', defaultloc.locationid)
                else:
                    noneloc = session.query(location).filter(location.locationname == 'None').first()
                    log('No default location set for template %s. Setting default location to be %s' % (template.grouptemplatename, noneloc.locationname))
                    setattr(template, 'defaultlocationid', noneloc.locationid)
                session.add(template)
                session.commit()
                log('Created grouptemplate: %s with size %s' % (template.grouptemplatename, template.size))
        session.commit()
        
        log('Finished database build')
        return 'Success'
    
    except Exception as ex:
        session.rollback()
        
        return ('Failed to import with exception: %s.' % ex)

def importusers(file):
    try:
        session = Session()
        CampStartTime = datetime.datetime.strptime(getconfig('StartTime'), '%Y-%m-%d %H:%M')
        CampEndTime = datetime.datetime.strptime(getconfig('EndTime'), '%Y-%m-%d %H:%M')
        #the below reads the camp input file and creates the users and instrument bindings it finds there.
        #ifile  = open(file, "rb")
        reader = csv.reader(file, delimiter=',')
        rownum = 0
        for row in reader:
            # if this isn't the header row, extract the data
            if rownum != 0:
                thisuser = user()
                thisuser.userid = str(uuid.uuid4())
                thisuser.logonid = str(uuid.uuid4())
                thisuser.isactive = 1
                thisuser.grouprequestcount = 0
                thisuser.firstname = row[0]
                thisuser.lastname = row[1][:2] #[:2] means just get the first two letters
                if row[12] != '':
                    thisuser.isannouncer = row[12]
                if row[13] != '':
                    thisuser.isconductor = row[13]
                if row[14] != '':
                    thisuser.isadmin = row[14]
                if row[2] != '':
                    thisuser.arrival =  datetime.datetime.strptime(row[2], "%d/%m/%Y %H:%M")
                if row[2] == '':
                    thisuser.arrival = CampStartTime
                if row[3] != '':
                    thisuser.departure =  datetime.datetime.strptime(row[3], "%d/%m/%Y %H:%M")
                if row[3] == '':
                    thisuser.departure = CampEndTime
                if row[15] != '':
                    thisuser.email = row[15]
                if row[16] != '':
                    thisuser.agecategory = row[16]
                if row[17] != '':
                    thisuser.dietaryrequirements = row[17]
                #these columns were added later, so older files don't have them
                if len(row) > 18 and row[18].strip() != '':
                    thisuser.isdutymanager = row[18]
                if len(row) > 19 and row[19].strip() != '':
                    thisuser.isschedulemanager = row[19]
                session.add(thisuser)
                log('Created user: %s %s' % (thisuser.firstname, thisuser.lastname))
                session.commit()
                if not isreservedinstrument(row[4]):
                    instrument1 = instrument(userid = thisuser.userid, instrumentname = row[4].capitalize().replace(" ", ""), level = row[5], isprimary = 1, isactive = 1)
                    session.add(instrument1)
                    log('Created instrument listing: %s at level %s for %s' % (instrument1.instrumentname, instrument1.level, thisuser.firstname))
                if not isreservedinstrument(row[6]):
                    instrument2 = instrument(userid = thisuser.userid, instrumentname = row[6].capitalize().replace(" ", ""), level = row[7], isprimary = 0, isactive = 1)
                    session.add(instrument2)
                    log('Created instrument listing: %s at level %s for %s' % (instrument2.instrumentname, instrument2.level, thisuser.firstname))
                if not isreservedinstrument(row[8]):
                    instrument3 = instrument(userid = thisuser.userid, instrumentname = row[8].capitalize().replace(" ", ""), level = row[9], isprimary = 0, isactive = 1)
                    session.add(instrument3)
                    log('Created instrument listing: %s at level %s for %s' % (instrument3.instrumentname, instrument3.level, thisuser.firstname))
                if not isreservedinstrument(row[10]):
                    instrument4 = instrument(userid = thisuser.userid, instrumentname = row[10].capitalize().replace(" ", ""), level = row[11], isprimary = 0, isactive = 1)
                    session.add(instrument4)
                    log('Created instrument listing: %s at level %s for %s' % (instrument4.instrumentname, instrument4.level, thisuser.firstname))
            rownum += 1
        session.commit()
        
        return ('Success')
    except Exception as ex:
        session.rollback()
        
        log('IMPORTUSERS: Failed to import with exception: %s.' % ex)
        return ('Failed to import with exception: %s.' % ex)

def importmusic(file):
    try:
        session = Session()
        reader = csv.reader(file, delimiter=',')
        headers = []
        headerfound = False
        for row in reader:
            #if this is the first iteration, the headers should be here
            if not headerfound:
                for column in row:
                    headers.append(column)
                log('IMPORTMUSIC: Headers for this import:')
                log(headers)
                headerfound = True
            #if it's not the first iteration, it's a data row
            else:
                thismusic = music()
                for idx, item in enumerate(row):
                    if headers[idx] in getconfig('Instruments').split(",") and item == '':
                        setattr(thismusic,headers[idx],0)
                    elif item != '':
                        setattr(thismusic,headers[idx],item)
                matchingtemplate = session.query(grouptemplate).filter(*[getattr(thismusic,i) == getattr(grouptemplate,i) for i in instrumentlist]).first()
                if matchingtemplate is not None:
                    log('Found a template matching this music: %s' % matchingtemplate.grouptemplatename)
                    thismusic.grouptemplateid = matchingtemplate.grouptemplateid
                session.add(thismusic)
        session.commit()
        
        return ('Success')
    except Exception as ex:
        session.rollback()
        
        log('IMPORTMUSIC: Failed to import with exception: %s.' % ex)
        return ('Failed to import with exception: %s.' % ex)