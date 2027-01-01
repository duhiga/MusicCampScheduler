from flask import Flask, render_template, request, redirect, jsonify, make_response, json, request, url_for, send_from_directory, flash, after_this_request
from collections import namedtuple
from functools import wraps
from werkzeug.utils import secure_filename
import sys
import types
import time
import datetime
import re
import json
import untangle
import uuid
import sqlalchemy
import os
from io import BytesIO
import datetime
from .DBSetup import *
from sqlalchemy import *
from sqlalchemy.orm import aliased, sessionmaker, scoped_session
from .config import *
from .SMTPemail import *
from .invites import *
from .tablefunctions import *
from .syncLibrary import *
from .stats import getstats
from .duties import getduties, getdutypeople, agecategories, dutyprogress, changeduties, saveduty, deleteduty, familyoptions
from .families import getfamily, getfamilymember, changefamilies, listfamilies, setfamily, findfamily
from io import StringIO
import qrcode
import base64
import gzip
from .errors import *

#Make the WSGI interface available at the top level so wfastcgi can get it.
app = Flask(__name__)
wsgi_app = app.wsgi_app
#These are the extension types that we are accepting to be uploaded
app.config['ALLOWED_EXTENSIONS'] = set(['txt', 'pdf', 'png', 'jpg', 'jpeg', 'gif', 'xml', 'csv'])
app.secret_key = getconfig('SecretKey')
Session = scoped_session(sessionmaker(bind=engine))

#give the database connection back at the end of every request. Without this, requests hold on to connections until none are left
@app.teardown_appcontext
def shutdown_session(exception=None):
    Session.remove()

#For a given file, return whether it's an allowed type or not
def allowed_file(filename):
    return '.' in filename and \
           filename.rsplit('.', 1)[1] in app.config['ALLOWED_EXTENSIONS']

def errorpage(thisuser,message):
    return render_template('errorpage.html', \
                                        thisuser=thisuser, \
                                        campname=getconfig('Name'), favicon=getconfig('Favicon_URL'), instrumentlist=getconfig('Instruments').split(","), supportemailaddress=getconfig('SupportEmailAddress'), \
                                        errormessage = message
                                        )

#the root page isn't meant to be navigable.  It shows the user an error and
#tells them how to get to their user home.
@app.route('/')
def rootpage():
    return render_template('index.html')

#upon the URL request in the form domain/user/<logonid> the user receives their home. The home contains the groups they 
#are playing in. Optionally, this page presents their home in the future or the past, and gives them further options.
@app.route('/user/<logonid>/')
def home(logonid,inputdate='n'):

    try:
        session = Session()
        thisuser = getuser(session,logonid,True)
        log('HOME: user firstname:%s lastname:%s method:%s' % (thisuser.firstname, thisuser.lastname, request.method))
    except Exception as ex:
        return str(ex)

    try:
        debuglog('HOME: date modifier is currently set to %s' % inputdate)
        #get the current announcement
        currentannouncement = session.query(announcement).order_by(desc(announcement.creationtime)).first()
        if currentannouncement is not None:
            announcementcontent = currentannouncement.content
        else:
            announcementcontent = ''
        #get impontant datetimes
        today = datetime.datetime.combine(datetime.date.today(), datetime.time.min) #get today's date
        debuglog('HOME: Today is %s' % today.strftime('%Y-%m-%d %H:%M'))
        campstarttime = datetime.datetime.strptime(getconfig('StartTime'), '%Y-%m-%d %H:%M')
        campendtime = datetime.datetime.strptime(getconfig('EndTime'), '%Y-%m-%d %H:%M')
        #if the suer has submitted a date, convert it to a datetime and use it as the display date
        if inputdate != 'n': 
            displaydate = datetime.datetime.strptime(inputdate, '%Y-%m-%d')
        #if the user has not submitted a date and today is before the start of camp, use the first day of camp as the display date
        elif today < datetime.datetime.strptime(getconfig('StartTime'), '%Y-%m-%d %H:%M'): 
            displaydate = datetime.datetime.strptime(getconfig('StartTime').split()[0], '%Y-%m-%d')
        #if today is after the start of camp, use today as the display date
        else:
            displaydate = today
        
        #get an array containing the dates that the camp is running
        dates = []
        for d in range((campendtime.date()-campstarttime.date()).days + 1):
            dates.append(campstarttime + timedelta(days=d))

        #Family leaders can look at the schedule of anyone in their family. The page is about person, but it's still thisuser who is using it.
        #Never put the logonid of person in the page, as it would let thisuser do anything as them
        person = getfamilymember(session,thisuser,request.args.get('member'))

        #get the person's schedule, an array of objects depending on their state during each period
        schedule = getschedule(session,person,displaydate,thisuser)

        #the day is still being scheduled until all of its periods are confirmed
        unscheduled = any(p.confirmed != 1 for p in getdayperiods(session,displaydate))

        #Duties are shown with their period, with a button for each one that this person can sign up for. Once they have enough duties, they
        #aren't offered any more here. A duty they're signed up for gets its own entry in the schedule.
        #Duties for all campers always get their own entry, so that everyone notices them.
        #All day duties don't have a time. They go at the top, with a bar down the side of everything else,
        #and so do the buttons to sign up for them
        duties = getduties(session,person)
        progress = dutyprogress(duties)
        periodduties = {}
        timeline = [(p, None) for p in schedule]
        alldayduties, alldayoffers = [], []
        for d in duties:
            if d['everyone']:
                if d['included'] and d['starttime'].date() == displaydate.date():
                    if d['allday']:
                        alldayduties.append(d)
                    else:
                        timeline.append((None, d))
                continue
            if not d['mine'] and not (d['canjoin'] and progress['togo']):
                continue
            if d['allday']:
                if d['starttime'].date() == displaydate.date():
                    (alldayduties if d['mine'] else alldayoffers).append(d)
            elif d['mine']:
                if d['starttime'].date() == displaydate.date():
                    timeline.append((None, d))
            else:
                periodduties.setdefault(d['period'].periodid,[]).append(d)
        timeline.sort(key=lambda entry: entry[1]['starttime'] if entry[1] else entry[0].starttime)

        return render_template('home.html', \
                            thisuser=thisuser, \
                            person=person, \
                            family=getfamily(session,thisuser), \
                            date=displaydate,\
                            schedule=schedule, \
                            dates=dates, \
                            today=today, \
                            campname=getconfig('Name'), favicon=getconfig('Favicon_URL'), instrumentlist=getconfig('Instruments').split(","), supportemailaddress=getconfig('SupportEmailAddress'), \
                            currentannouncement=announcementcontent, \
                            now = datetime.datetime.now(), \
                            unscheduled=unscheduled, \
                            periodduties=periodduties, \
                            timeline=timeline, \
                            alldayduties=alldayduties, \
                            alldayoffers=alldayoffers, \
                            dutyprogress=progress, \
                            )

    except Exception as ex:
        log('Failed to execute %s for user %s %s with exception: %s.' % (request.method, thisuser.firstname, thisuser.lastname, ex))
        message = ('Failed to execute %s with exception: %s. Try refreshing the page and trying again or contact camp administration.' % (request.method, ex))
        session.rollback()
        if request.method == 'GET':
            return render_template('errorpage.html', \
                                        thisuser=thisuser, \
                                        campname=getconfig('Name'), favicon=getconfig('Favicon_URL'), instrumentlist=getconfig('Instruments').split(","), supportemailaddress=getconfig('SupportEmailAddress'), \
                                        errormessage = 'Failed to display page. %s' % ex
                                        )
        else:
            return jsonify(message = message, url = 'none')

#NOT CURRENTLY USED Currently broken. Doesn't like the fact that the getschedule function returns an array of inconsistant objects. Either make them consistant,
#or put logic into the 'for s in ...' part of the below function. Or maybe improve the query in the getschedule function.
"""@app.route('/user/<logonid>/requestschedule/', methods=["POST"])
def requestschedule(logonid):
    log('Schedule request for date %s' % request.json['date'])
    #convert the inputdate to a datetime object
    date = datetime.datetime.strptime(request.json['date'], '%Y-%m-%d')
    session = Session()
    #gets the data associated with this user
    thisuser = session.query(user).filter(user.logonid == logonid).first()
    if thisuser is None:
        return jsonify(message = 'Your user does not exist. Something went wrong.', url = 'none', status_code = 400)

    schedule_serialized = []
    for s in getschedule(session,thisuser,date):
        schedule_serialized.append({'groupname': s.groupname, 'starttime': s.starttime, 'endtime': s.endtime,\
            'locationname': s.locationname, 'groupid': s.groupid, 'ismusical': s.ismusical, 'iseveryone': s.iseveryone,\
            'preiodid': s.periodid, 'periodname': s.periodname, 'instrumentname': s.instrumentname})

    return jsonify(schedule_serialized)"""

#When the user selects the "next day" and "previous day" links on their home, it goes to this URL. this route redirects them back
#to the user home with a date modifier.
@app.route('/user/<logonid>/date/<date>/')
def homeDateModifier(logonid,date):
    return home(logonid,date)

#Makes a post query that marks a player adsent for a given period. This is triggered off the above (two) home functions.
#Family leaders can do it for someone in their family, by adding their userid as member
@app.route("/user/<logonid>/period/<periodid>/absent/<command>/", methods=["POST"])
def mark_absent(logonid,periodid,command):

    try:
        session = Session()
        thisuser = getuser(session,logonid,True)
        log('ABSENTREQUEST: user firstname:%s lastname:%s method:%s' % (thisuser.firstname, thisuser.lastname, request.method))
    except Exception as ex:
        return str(ex)

    try:
        thisperiod = getperiod(session,periodid)
        person = getfamilymember(session,thisuser,request.args.get('member'))
        if person is not thisuser:
            log('ABSENTREQUEST: %s %s is doing this for %s %s in their family' % (thisuser.firstname, thisuser.lastname, person.firstname, person.lastname))
        if command == 'confirm':
            person.markabsent(session,thisperiod)
        if command == 'cancel':            
            person.markpresent(session,thisperiod)

    except Exception as ex:
        log('Failed to execute %s for user %s %s with exception: %s.' % (request.method, thisuser.firstname, thisuser.lastname, ex))
        message = ('Failed to execute %s with exception: %s. Try refreshing the page and trying again or contact camp administration.' % (request.method, ex))
        session.rollback()
        #the home page tells the user that it didn't work if it gets an error status
        return jsonify(message = message, url = 'none'), 409
    else:
        session.commit()
        return jsonify(message = 'success', url = 'none')

#where to send someone after they create a group. They can't open the group until it's confirmed unless they manage groups, so others go to their
#home, showing the day that the group is on if it has one, and the schedule of the person the group is for
def newgroupurl(session, thisuser, thisgroup, person=None):
    url = '/user/%s/' % thisuser.logonid
    if thisuser.canseegroup(thisgroup):
        return url + 'group/%s/' % thisgroup.groupid
    if thisgroup.periodid is not None:
        url += 'date/%s/' % getperiod(session,thisgroup.periodid).starttime.strftime('%Y-%m-%d')
    if person is not None and person.userid != thisuser.userid:
        url += '?member=%s' % person.userid
    return url

#The group page displays all the people in a given group, along with possible substitutes
@app.route('/user/<logonid>/group/<groupid>/')
def grouppage(logonid,groupid):

    try:
        session = Session()
        thisuser = getuser(session,logonid,True)
        log('GROUPPAGE: user firstname:%s lastname:%s method:%s' % (thisuser.firstname, thisuser.lastname, request.method))
    except Exception as ex:
        return str(ex)

    try:
        thisgroup = getgroup(session,groupid)
        if not thisuser.canseegroup(thisgroup):
            raise NotFoundError('This group is not confirmed yet. You can see it once it has been confirmed.')
        thislocation = getlocation(session,thisgroup.locationid)
        thisperiod = getperiod(session,thisgroup.periodid)
        thisgrouprequestor = getuser(session,thisgroup.requesteduserid)

        if thisgroup.musicid is not None:
            thismusic = getmusic(session, thisgroup.musicid)
        else:
            thismusic = None

        #gets the list of players playing in the given group
        players = session.query(user.userid, user.firstname, user.lastname, groupassignment.instrumentname).join(groupassignment).join(group).\
                                filter(group.groupid == groupid).order_by(groupassignment.instrumentname).all()
        
        #find the substitutes for this group. Anyone can take a place that has no instrument, so those aren't listed
        hasinstruments = any(p.instrumentname for p in players)
        if hasinstruments and thisgroup.status == 'Confirmed' and thisgroup.iseveryone != 1 and thisgroup.groupname != 'absent':
            minimumlevel = thisgroup.getminlevel(session)
            maximumlevel = thisgroup.getmaxlevel(session)
            #get the list of instruments played in this group and removes duplicates to be used as a subquery later
            instruments_in_group_query = session.query(groupassignment.instrumentname).join(group).filter(group.groupid == thisgroup.groupid).group_by(groupassignment.instrumentname)
            debuglog('GROUPPAGE: Found instruments in group to be %s' % instruments_in_group_query.all())
            #get the userids of everyone that's already playing in something this period
            everyone_playing_in_periodquery = session.query(user.userid).join(groupassignment).join(group).join(period).filter(period.periodid == thisgroup.periodid)
            #combine the last two queries with another query, finding everyone that both plays an instrument that's found in this
            #group AND isn't in the list of users that are already playing in this period.
            substitutes = session.query(
                                    instrument.instrumentname, 
                                    user.userid, 
                                    user.firstname, 
                                    user.lastname
                                ).join(user
                                ).filter(
                                    ~user.userid.in_(everyone_playing_in_periodquery), 
                                    user.isactive == 1, 
                                    user.arrival <= thisperiod.starttime, 
                                    user.departure >= thisperiod.endtime,
                                    instrument.instrumentname.in_(instruments_in_group_query), 
                                    instrument.level >= minimumlevel, 
                                    instrument.level <= maximumlevel, 
                                    instrument.isactive == 1
                                ).order_by(instrument.instrumentname)
        else:
            substitutes = None

        return render_template('grouppage.html', \
                            thisperiod=thisperiod, \
                            campname=getconfig('Name'), favicon=getconfig('Favicon_URL'), instrumentlist=getconfig('Instruments').split(","), supportemailaddress=getconfig('SupportEmailAddress'), \
                            thisgroup=thisgroup, \
                            players=players, \
                            substitutes=substitutes, \
                            hasinstruments=hasinstruments, \
                            thisuser=thisuser, \
                            thislocation=thislocation, \
                            thismusic=thismusic, \
                            thisgrouprequestor=thisgrouprequestor, \
                            )
    
    except Exception as ex:
        handle_exception(request.method, thisuser.firstname, thisuser.lastname, ex)
        message = ('Failed to execute %s with exception: %s. Try refreshing the page and trying again or contact camp administration.' % (request.method, ex))
        session.rollback()
        if request.method == 'GET':
            return render_template('errorpage.html', \
                                        thisuser=thisuser, \
                                        campname=getconfig('Name'), favicon=getconfig('Favicon_URL'), instrumentlist=getconfig('Instruments').split(","), supportemailaddress=getconfig('SupportEmailAddress'), \
                                        errormessage = 'Failed to display page. %s' % ex
                                        )
        else:
            return jsonify(message = message, url = 'none')

#Group editor page. Only accessable by admins and schedule managers. Navigate here from a group to edit group.
@app.route('/user/<logonid>/group/<groupid>/edit/', methods=['GET', 'POST', 'DELETE'])
def editgroup(logonid,groupid,periodid=None):

    try:
        session = Session()
        thisuser = getuser(session,logonid,True)
        log('GROUPEDIT: user firstname:%s lastname:%s method:%s' % (thisuser.firstname, thisuser.lastname, request.method))
    except Exception as ex:
        
        return str(ex)

    try:
        if not thisuser.canmanagegroups:
            
            raise Exception('You do not have permission to do this')
        if periodid == 'None':
            periodid = None
        if groupid == 'new' or groupid is None:
            groupid = None
            thisgroup = group(ismusical = 1, requesteduserid = thisuser.userid)
            requestor = thisuser
        else:
            thisgroup = session.query(group).filter(group.groupid == groupid).first()
            if thisgroup is None:
                raise NotFoundError('This group no longer exists. Someone may have deleted it.')
            #the people in this group are away, so they can't be edited or swapped into other groups. They're only added and removed by marking them absent or present
            if thisgroup.groupname == 'absent':
                raise ValidationError('The absent group cannot be edited. Mark people as absent or present from their home page instead.')
            requestor = session.query(user).filter(user.userid == thisgroup.requesteduserid).first()
        if request.method == 'GET':

            tomorrow = datetime.datetime.combine(datetime.date.today(), datetime.time.min) + datetime.timedelta(days=1)

            #Current period tracks the period that the group is already set to (none, if it's a new group)
            currentperiod = session.query(period).filter(period.periodid == thisgroup.periodid).first()

            #print out the list of players and remove any that have already left camp
            thisgroupplayers = session.query(user.userid, user.firstname, user.lastname, groupassignment.instrumentname, user.departure).join(groupassignment).join(group).filter(group.groupid == thisgroup.groupid).order_by(groupassignment.instrumentname).all()

            #find all periods from now until the end of time to display to the user, then removes any periods that the people in this group cannot play in
            thisgroupplayers_query = session.query(user.userid).join(groupassignment).join(group).filter(group.groupid == thisgroup.groupid).order_by(groupassignment.instrumentname)
            periodlist = session.query(period).order_by(period.starttime).all()
            if thisgroupplayers_query.first() is not None:
                lastarrival = session.query(func.max(user.arrival).label("lastarrival")).filter(user.userid.in_(thisgroupplayers_query)).first().lastarrival
                firstdeparture = session.query(func.min(user.departure).label("firstdeparture")).filter(user.userid.in_(thisgroupplayers_query)).first().firstdeparture
            else:
                lastarrival = datetime.datetime.strptime(getconfig('StartTime'), '%Y-%m-%d %H:%M')
                firstdeparture = datetime.datetime.strptime(getconfig('EndTime'), '%Y-%m-%d %H:%M')
            debuglog('GROUPEDIT: Last Arrival time of players in this group: %s' % lastarrival)
            debuglog('GROUPEDIT: First Departure time of players in this group: %s' % firstdeparture)
            periods = []
            for p in periodlist:
                if thisgroupplayers_query.first() is None or ((currentperiod and p.periodid == currentperiod.periodid) \
                        or (len(session.query(user.userid).join(groupassignment).join(group).join(period).filter(group.periodid == p.periodid, or_(user.userid.in_(thisgroupplayers_query))).all()) == 0\
                        and p.starttime >= lastarrival and p.starttime <= firstdeparture)):
                    periods.append(p)

            #if there was no selected period by the user, select the first period
            if periodid is not None:
                selectedperiod = session.query(period).filter(period.periodid == periodid).first()
            elif currentperiod is None:
                debuglog('GROUPEDIT: This is a periodless group. Selecting a period for the group.')
                foundperiod = False
                for p in periods:
                    if p.starttime > tomorrow and session.query(period.periodid).join(group).filter(period.periodid == p.periodid, group.iseveryone == 1).first() is None:
                        selectedperiod = p
                        foundperiod = True
                        break
                if not foundperiod:
                    selectedperiod = None
            else:
                selectedperiod = currentperiod
            thislocation = session.query(location).join(group).filter(group.groupid == groupid).first()
            #gets the list of players playing in the given group, along with their level on the instrument they're playing
            thisgroupplayers = session.query(user.userid, user.firstname, user.lastname, user.agecategory, groupassignment.instrumentname, instrument.level, instrument.isprimary
                                ).join(groupassignment, groupassignment.userid == user.userid
                                ).outerjoin(instrument, and_(instrument.userid == user.userid, instrument.instrumentname == groupassignment.instrumentname)
                                ).filter(groupassignment.groupid == thisgroup.groupid).order_by(groupassignment.groupassignmentid).all()
            instruments = getconfig('Instruments').split(",")
            counts = {i: int(getattr(thisgroup,i) or 0) for i in instruments}
            counts[NOINSTRUMENT] = int(thisgroup.noinstrument or 0)

            #everything the editor's javascript needs to draw the group
            editordata = {
                'instruments': instruments,
                'maximumlevel': int(getconfig('MaximumLevel')),
                'noinstrument': NOINSTRUMENT,
                'counts': counts,
                'groupplayers': [{
                    'userid': p.userid,
                    'name': '%s %s' % (p.firstname or '', p.lastname or ''),
                    'agecategory': p.agecategory or '',
                    'instrumentname': showinstrument(p.instrumentname),
                    'level': p.level,
                    'isprimary': p.isprimary
                } for p in thisgroupplayers],
                'templates': [{
                    'name': t.grouptemplatename,
                    'minimumlevel': t.minimumlevel or 0,
                    'maximumlevel': t.maximumlevel or 0,
                    'locationid': t.defaultlocationid,
                    'instruments': {i: int(getattr(t,i) or 0) for i in instruments}
                } for t in session.query(grouptemplate).order_by(grouptemplate.grouptemplatename).all()],
                'options': geteditoroptions(session,thisgroup,selectedperiod,thisgroup.musicid),
                'musicid': thisgroup.musicid,
                'locationid': thisgroup.locationid,
                #sent back when saving, to check that nobody else has saved the group in the meantime
                'version': thisgroup.version or 0,
                #a group without a period is offered the first one that suits it, which isn't saved until the user saves the group
                'suggestedperiodid': selectedperiod.periodid if currentperiod is None and selectedperiod is not None else None,
                #a group that has already played stays in its period, so that everyone's play totals are kept
                'history': thisgroup.gethistory(session) if groupid is not None else [],
                'started': currentperiod is not None and currentperiod.starttime < datetime.datetime.now()
            }
            thismusic = getmusic(session,thisgroup.musicid)
            editordata['musicname'] = '%s - %s' % (thismusic.composer or 'Unknown', thismusic.musicname or 'Untitled') if thismusic else ''
            editordata['locationname'] = thislocation.locationname if thislocation else ''
            #the period being edited is always offered, even if someone in the group can't make it
            if selectedperiod is not None and selectedperiod not in periods:
                periods.append(selectedperiod)
                periods.sort(key=lambda p: p.starttime)

            template = render_template('editgroup.html', \
                                selectedperiod=selectedperiod, \
                                campname=getconfig('Name'), favicon=getconfig('Favicon_URL'), instrumentlist=instruments, supportemailaddress=getconfig('SupportEmailAddress'), \
                                thisgroup=thisgroup, \
                                thisuser=thisuser, \
                                periods=periods, \
                                maximumlevel=int(getconfig('MaximumLevel')), \
                                editordata=editordata, \
                                requestor=requestor, \
                                )
            
            return template

        if request.method == 'DELETE':
            if groupid is not None:
                if not lockgroups(session,thisgroup.groupid):
                    raise ConflictError('Someone else has already deleted this group.')
                thisgroup.delete(session)
                session.commit()
                url = ('/user/' + str(thisuser.logonid) + '/')
                message = 'none'
                flash(u'Group Deleted','message')
                debuglog('Sending user to URL: %s' % url)
                
                return jsonify(message = message, url = url)
            else:
                raise Exception('You must have a period selected before autofilling.')
            
        if request.method == 'POST':
            #format the packet received from the server as JSON
            content = request.json
            #swaps with other groups are saved separately from this group's attributes
            moves = content.pop('moves', None) or []
            #the version of the group that the user started editing from
            loadedversion = content.pop('version', None)
            if content['groupname'] == '' or content['groupname'] == 'null' or content['groupname'] is None:
                raise Exception('You must give this group a name before saving.')
            #from here on, nobody else can save a group in this period (or the one this group is leaving) until we're finished
            lockperiods(session,thisgroup.periodid,content['periodid'] if content['periodid'] != 'null' else None)
            lockedgroups = lockgroups(session,thisgroup.groupid,*[m[key]['groupid'] for m in moves for key in ('from','to') if m[key]])
            if groupid is not None:
                if thisgroup not in lockedgroups:
                    raise ConflictError('Someone else deleted this group while you were editing it.')
                #saving replaces the whole group, so it would undo anything that was saved since the user opened the page
                if loadedversion is None or int(loadedversion) != (thisgroup.version or 0):
                    raise ConflictError('This group has changed since you opened it, and saving would undo those changes. Open the group in a new tab to see what changed, then refresh this page and make your changes again.')
            if content['periodid'] != '' and content['periodid'] != 'null' and content['periodid'] is not None:
                thisperiod = getperiod(session,content['periodid'])
            else:
                #a group without a period isn't scheduled yet. It keeps its players, but there is nothing for them to clash with
                thisperiod = None
                if moves:
                    raise ValidationError('Players can only be swapped with another group in the same period.')
            #remember what the group was like, so that the changes can be written to its history
            before = thisgroup.snapshot(session) if groupid is not None else None
            thisgroupassignments = session.query(groupassignment).filter(groupassignment.groupid == thisgroup.groupid).all()
            for a in thisgroupassignments:
                session.delete(a)

            #add the content in the packet to this group's attributes
            for key,value in content.items():
                if value is None or value == 'null' or value == '':
                    debuglog('Setting %s to be NULL' % (key))
                    setattr(thisgroup,key,None)
                else:
                    debuglog('Setting %s to be %s' % (key, value))
                    setattr(thisgroup,key,value)
            if groupid == None:
                session.add(thisgroup)
                thisgroup.requesttime = datetime.datetime.now()
                #flush rather than commit: this gives us a groupid, but nothing is left behind if one of the checks below fails
                session.flush()

            if thisperiod is not None and content['locationid'] is not None and content['locationid'] != '':
                location_clash = session.query(location.locationname, group.groupid).join(group).join(period).filter(period.periodid == thisperiod.periodid, location.locationid == content['locationid'], location.locationname != 'None', group.groupid != thisgroup.groupid).first()
                if location_clash is not None:
                    debuglog('Group %s is already using this location %s' % (location_clash.groupid, location_clash.locationname))
                    raise Exception('This location is already being used at this time. Select another.')

            if thisperiod is not None and content['musicid'] != '' and content['musicid'] != 'null' and content['musicid'] is not None:
                music_clash = session.query(music.musicname, music.composer, group.groupid).join(group).join(period).filter(period.periodid == thisperiod.periodid, music.musicid == content['musicid'], group.groupid != thisgroup.groupid).first()
                if music_clash is not None:
                    debuglog('Group %s is already using this music %s %s' % (music_clash.groupid, music_clash.composer, music_clash.musicname))
                    raise Exception('This music is already being used at this time. You cannot schedule in this period.')

            #move players in and out of other groups first, so that the clash checks below see where everyone ends up
            swappedgroups = applymoves(session,thisgroup,thisperiod,thisuser,moves)
            historynotes = ['Created the group'] if groupid is None else []
            if swappedgroups:
                historynotes.append('Swapped players with %s' % ', '.join([g.groupname or 'another group' for g in swappedgroups]))
            movedaway = [m['userid'] for m in moves if m['to']]
            if any(p['userid'] in movedaway for p in content['objects']):
                raise ValidationError('Somebody has been swapped into another group but is still in this one.')

            foundfilled = False
            for p in content['objects']:
                if p['userid'] != '' and p['userid'] is not None:
                    foundfilled = True
                    playeruser = session.query(user).filter(user.userid == p['userid']).first()
                    #if the player is already playing in something, we have a clash and we have to exit completely. This may happen if multiple people are creating groups at the same time.
                    currentassignment = None
                    if thisperiod is not None:
                        currentassignment = session.query(groupassignment.instrumentname, group.groupname, group.groupid).join(group).filter(groupassignment.userid == p['userid']).filter(group.periodid == thisperiod.periodid).first()
                    if currentassignment is not None:
                        #if the player is already playing in something, we have a clash and we have to exit completely. This may happen if multiple people are creating groups at the same time.
                        if currentassignment.groupid != thisgroup.groupid:
                            raise Exception('Found a clash for %s. They are already %sin %s. Refresh the page and try again.' % (playeruser.firstname, 'playing %s ' % currentassignment.instrumentname if currentassignment.instrumentname else '', currentassignment.groupname))
                    #if we found a player and no clash, we can assign this player to the group
                    if playeruser is None:
                        url = ('/user/' + str(thisuser.logonid) + '/')
                        raise Exception('Could not find one of your selected players in the database. Please refresh the page and try again.')
                    else:
                        #if the player is inactive or not attending camp at this time, they should never have been shown to the admin and chosen - this could happen if they were set to inactive while the admin had the page open
                        if playeruser.isactive != 1 or (thisperiod is not None and (playeruser.arrival > thisperiod.starttime or playeruser.departure < thisperiod.endtime)):
                            raise Exception('The user %s %s is set to inactive and they cannot be assigned. Refresh the page and try again with a different user.' % (playeruser.firstname, playeruser.lastname))
                        else:
                            playergroupassignment = groupassignment(userid = playeruser.userid, groupid = thisgroup.groupid, instrumentname = readinstrument(p['instrumentname']))
                            session.add(playergroupassignment)

            if thisgroup.status == 'Confirmed' and (
                    thisgroup.periodid == '' or thisgroup.periodid is None or
                    thisgroup.groupname == '' or thisgroup.groupname is None or
                    thisgroup.locationid == '' or thisgroup.locationid is None
                    ):
                raise Exception('Confirmed groups must have a name, assigned period, assigned location and no empty player slots.')

            #Check for empty instrument slots if group is set to confirmed - if there are empties we have to switch it back to queued
            if thisgroup.status == 'Confirmed':
                #count using this session, so that the players being saved right now are included
                allocatedplayers = session.query(groupassignment).filter(groupassignment.groupid == thisgroup.groupid).count()
                debuglog('This group requires %s players and has %s assigned.' % (thisgroup.totalinstrumentation, allocatedplayers))
                if thisgroup.totalinstrumentation != allocatedplayers:
                    thisgroup.status = 'Queued'
                    thisgroup.version = (thisgroup.version or 0) + 1
                    thisgroup.addhistory(session,thisuser,before,historynotes)
                    session.commit()
                    url = '/user/' + str(thisuser.logonid) + '/group/' + str(thisgroup.groupid) + '/edit/'
                    return jsonify(message = 'Your changes are saved, but the group is still queued because it has empty chairs. Fill or remove them to confirm it.', url = url, saved = True, status = thisgroup.status, version = thisgroup.version, history = thisgroup.gethistory(session))
            thisgroup.version = (thisgroup.version or 0) + 1
            thisgroup.addhistory(session,thisuser,before,historynotes)
            session.merge(thisgroup)
            session.commit()
            if content['submittype'] == 'save':
                if groupid == None:
                    url = '/user/' + str(thisuser.logonid) + '/group/' + str(thisgroup.groupid) + '/edit/'
                else:
                    url = 'none'
                message = 'none'
            else:
                url = '/user/' + str(thisuser.logonid) + '/group/' + str(thisgroup.groupid) + '/'
                message = 'none'
                if thisgroup.status == 'Confirmed':
                    flash(u'Group Confirmed and Scheduled','message')
                else:
                    flash(u'Changes Saved','success')
            
            return jsonify(message = message, url = url, saved = True, status = thisgroup.status, version = thisgroup.version, history = thisgroup.gethistory(session))
    
    except Exception as ex:
        handle_exception(request.method, thisuser.firstname, thisuser.lastname, ex)
        if isinstance(ex, ConflictError):
            message = str(ex)
        else:
            message = ('Failed to execute %s with exception: %s. Try refreshing the page and trying again or contact camp administration.' % (request.method, ex))
        session.rollback()
        
        if request.method == 'GET':
            return errorpage(thisuser,'Failed to display page. %s' % ex)
        else:
            return jsonify(message = message, url = 'none')
        
@app.route('/user/<logonid>/group/<groupid>/period/<periodid>/edit/', methods=['GET', 'POST', 'DELETE'])
def editgroupperiod(logonid,groupid,periodid):
    return editgroup(logonid,groupid,periodid)

#Used by the group editor to see what's available when the user picks a different period or piece of music. Doesn't save anything.
@app.route('/user/<logonid>/group/<groupid>/editoroptions/')
def editgroupoptions(logonid,groupid):
    session = Session()
    try:
        thisuser = getuser(session,logonid,True)
    except Exception as ex:
        return jsonify(message = str(ex))
    try:
        if not thisuser.canmanagegroups:
            raise Exception('You do not have permission to do this')
        thisgroup = group() if groupid == 'new' else getgroup(session,groupid)
        thisperiod = getperiod(session,request.args.get('periodid') or None)
        return jsonify(message = 'none', options = geteditoroptions(session,thisgroup,thisperiod,request.args.get('musicid') or None))
    except Exception as ex:
        handle_exception(request.method, thisuser.firstname, thisuser.lastname, ex)
        return jsonify(message = 'Could not check who is available. %s' % ex)
    finally:
        session.rollback()

#Used by the group editor to find players for the empty chairs in the group as it currently appears on the page.
#Returns the suggested players and doesn't save anything - the user can keep editing and save when they're ready.
@app.route('/user/<logonid>/group/<groupid>/autofill/', methods=['POST'])
def autofillgroup(logonid,groupid):
    session = Session()
    try:
        thisuser = getuser(session,logonid,True)
    except Exception as ex:
        return jsonify(message = str(ex))
    try:
        if not thisuser.canmanagegroups:
            raise Exception('You do not have permission to do this')
        content = request.json
        thisperiod = getperiod(session,content.get('periodid') or None)
        if thisperiod is None:
            raise ValidationError('Select a period before autofilling.')
        #build a copy of the group as it appears on the page. This is never added to the session, so it can't be saved
        draft = group(
            groupid = None if groupid == 'new' else getgroup(session,groupid).groupid,
            groupname = content.get('groupname') or None,
            musicid = content.get('musicid') or None,
            minimumlevel = int(content.get('minimumlevel') or 0),
            maximumlevel = int(content.get('maximumlevel') or 0)
        )
        for i in getconfig('Instruments').split(","):
            setattr(draft,i,int(content.get(i) or 0))
        assignment = namedtuple('assignment', ['userid','instrumentname'])
        assignments = [assignment(p['userid'],readinstrument(p['instrumentname'])) for p in content['objects']]
        minlevel = draft.getminlevel(session,assignments)
        maxlevel = draft.getmaxlevel(session,assignments)
        if minlevel == 0 or maxlevel == 0:
            raise ValidationError('Set a minimum and maximum level, or seat at least one player so the level can be worked out.')
        players = autofill(session,draft,thisperiod,int(content.get('primary_only') or 0),assignments,[m['userid'] for m in content.get('moves') or []])
        return jsonify(message = 'none', minlevel = minlevel, maxlevel = maxlevel,
                        players = [{'userid': p.userid, 'instrumentname': p.instrumentname} for p in players])
    except Exception as ex:
        handle_exception(request.method, thisuser.firstname, thisuser.lastname, ex)
        return jsonify(message = str(ex))
    finally:
        session.rollback()

#The stats page used to be called group history. Send old links and bookmarks to the new page
@app.route('/user/<logonid>/grouphistory/')
def grouphistory(logonid):
    return redirect('/user/%s/stats/' % logonid)

@app.route('/user/<logonid>/stats/')
def statspage(logonid):

    try:
        session = Session()
        thisuser = getuser(session,logonid,True)
        log('STATS: user firstname:%s lastname:%s method:%s' % (thisuser.firstname, thisuser.lastname, request.method))
    except Exception as ex:
        
        return str(ex)

    try:
        response = make_response(render_template('stats.html', \
                                thisuser=thisuser, \
                                stats=getstats(session, thisuser), \
                                campname=getconfig('Name'), favicon=getconfig('Favicon_URL'), instrumentlist=getconfig('Instruments').split(","), supportemailaddress=getconfig('SupportEmailAddress'), \
                                ))
        #this page has several years of data in it, so compress it for people on slow camp internet
        if 'gzip' in request.headers.get('Accept-Encoding', ''):
            response.set_data(gzip.compress(response.get_data()))
            response.headers['Content-Encoding'] = 'gzip'
            response.headers['Vary'] = 'Accept-Encoding'
        return response
    except Exception as ex:
        log('Failed to execute %s for user %s %s with exception: %s.' % (request.method, thisuser.firstname, thisuser.lastname, ex))
        session.rollback()
        return errorpage(thisuser,'Failed to display page. %s' % ex)

#Shows all of the duties and who is doing them. Users sign themselves up, move and remove themselves by posting the ids of the duties to add and remove.
#Admins and duty managers can do the same for anyone, by including a userid, and family leaders for anyone in their family. Admins and duty managers can also add and change the duties themselves, by posting a duty,
#and delete one by posting its id as delete. See saveduty and deleteduty
@app.route('/user/<logonid>/duties/', methods=['GET', 'POST'])
def dutiespage(logonid):

    try:
        session = Session()
        thisuser = getuser(session,logonid,True)
        log('DUTIES: user firstname:%s lastname:%s method:%s' % (thisuser.firstname, thisuser.lastname, request.method))
    except Exception as ex:
        return str(ex)

    try:
        if request.method == 'POST':
            if request.json.get('duty'):
                if not thisuser.canmanageduties:
                    raise ValidationError('Only admins and duty managers can change duties.')
                saved = saveduty(session, request.json['duty'])
                dutyid = saved.dutyid
                session.commit()
                return jsonify(message = 'success', url = 'none', dutyid = dutyid)
            if request.json.get('delete'):
                if not thisuser.canmanageduties:
                    raise ValidationError('Only admins and duty managers can delete duties.')
                deleted = deleteduty(session, int(request.json['delete']))
                session.commit()
                log('DUTIES: %s %s deleted the duty %s' % (thisuser.firstname, thisuser.lastname, deleted))
                return jsonify(message = 'success', url = 'none')
            add, remove = request.json.get('add'), request.json.get('remove')
            userid = request.json.get('userid')
            allocating = bool(userid) and thisuser.canmanageduties
            target = getuser(session,userid) if allocating else getfamilymember(session,thisuser,userid)
            if target is not thisuser:
                log('DUTIES: %s %s is changing the duties of %s %s' % (thisuser.firstname, thisuser.lastname, target.firstname, target.lastname))
            changeduties(session, target, add=int(add) if add else None, remove=int(remove) if remove else None,
                            allocating=allocating, confirmed=bool(request.json.get('confirmed')), byleader=target is not thisuser and not allocating)
            session.commit()
            return jsonify(message = 'success', url = 'none')
        duties = getduties(session,thisuser,hidden=thisuser.canmanageduties)
        family = getfamily(session,thisuser)
        familyids = [m.userid for m in family]
        leading = bool(family) and not thisuser.canmanageduties
        people = getdutypeople(session,familyids,onlyfamily=leading) if thisuser.canmanageduties or family else None
        return render_template('duties.html', \
                                thisuser=thisuser, \
                                duties=duties, \
                                progress=dutyprogress(duties), \
                                people=people, \
                                familyids=familyids, \
                                leading=leading, \
                                familyoptions=familyoptions(session,family) if leading else {}, \
                                ages=agecategories(people) if people else [], \
                                allperiods=session.query(period).order_by(period.starttime, period.endtime).all() if thisuser.canmanageduties else None, \
                                now=datetime.datetime.now(), \
                                campname=getconfig('Name'), favicon=getconfig('Favicon_URL'), instrumentlist=getconfig('Instruments').split(","), supportemailaddress=getconfig('SupportEmailAddress'), \
                                )
    except Exception as ex:
        session.rollback()
        handle_exception(request.method, thisuser.firstname, thisuser.lastname, ex)
        if request.method == 'GET':
            return errorpage(thisuser,'Failed to display page. %s' % ex)
        elif isinstance(ex, AppError):
            return jsonify(message = str(ex), url = 'none', confirm = isinstance(ex, ConfirmError)), 409
        else:
            return jsonify(message = 'That didn\'t work. Refresh the page and try again.', url = 'none'), 500

@app.route('/user/<logonid>/musiclibrary/')
def musiclibrary(logonid):

    try:
        session = Session()
        thisuser = getuser(session,logonid,True)
        log('MUSICLIBRARY: user firstname:%s lastname:%s method:%s' % (thisuser.firstname, thisuser.lastname, request.method))
    except Exception as ex:
        
        return str(ex)

    try:
        musics = session.query(music).filter(music.isactive == 1).all()
        grouptemplates = session.query(grouptemplate).filter(grouptemplate.size == 'S').all()
        
        return render_template('musiclibrary.html', \
                                thisuser=thisuser, \
                                musics=musics, \
                                grouptemplates=grouptemplates, \
                                campname=getconfig('Name'), favicon=getconfig('Favicon_URL'), instrumentlist=getconfig('Instruments').split(","), supportemailaddress=getconfig('SupportEmailAddress'), \
                                )
    except Exception as ex:
        log('Failed to execute %s for user %s %s with exception: %s.' % (request.method, thisuser.firstname, thisuser.lastname, ex))
        message = ('Failed to execute %s with exception: %s. Try refreshing the page and trying again or contact camp administration.' % (request.method, ex))
        session.rollback()
        
        if request.method == 'GET':
            return errorpage(thisuser,'Failed to display page. %s.' % ex)
        else:
            return jsonify(message = message, url = 'none')

#If the user clicked on the pull library button, import the library then return them to the library page
@app.route('/user/<logonid>/musiclibrary/sync')
def syncToGoogleSheets(logonid):
    try:
        session = Session()
        thisuser = getuser(session,logonid,True)
        log('MUSICLIBRARY: user firstname:%s lastname:%s method:%s' % (thisuser.firstname, thisuser.lastname, request.method))
        if not thisuser.cansynclibrary:
            
            return 'You do not have permission to view this page'
        else:
            syncLibrary(getconfig('MusicLibrarySheetKey'), getconfig('MusicLibraryWorksheetID'), 'key.json', session)
            session.commit()
            
            flash(u'Sync Successful', 'success')
            return musiclibrary(logonid)
    except Exception as ex:
        log('Failed to execute %s for user %s %s with exception: %s.' % (request.method, thisuser.firstname, thisuser.lastname, ex))
        message = ('Failed to execute %s with exception: %s. Try refreshing the page and trying again or contact camp administration.' % (request.method, ex))
        session.rollback()
        
        if request.method == 'GET':
            return errorpage(thisuser,'Failed to display page. %s.' % ex)
        else:
            return jsonify(message = message, url = 'none')

@app.route('/user/<logonid>/musiclibrary/details/<musicid>/')
def musicdetails(logonid,musicid):

    try:
        session = Session()
        thisuser = getuser(session,logonid,True)
        log('MUSICDETAILS: user firstname:%s lastname:%s method:%s' % (thisuser.firstname, thisuser.lastname, request.method))
    except Exception as ex:
        
        return str(ex)

    try:
        thismusic = session.query(music).filter(music.musicid == musicid).first()
        if thismusic is None:
            
            return errorpage(thisuser,'The music you selected does not exist in the database.')
        #who the request button is for: this user if they can play it, or else the first person in the family they lead who can. Nobody if it's None
        def canplay(person):
            return any(getattr(thismusic,i.instrumentname,0) or 0 for i in session.query(instrument).filter(instrument.userid == person.userid, instrument.isactive == 1).all())
        requestfor = next((p for p in [thisuser] + getfamily(session,thisuser)[1:] if canplay(p)), None)
        grouptemplates = session.query(grouptemplate).filter(grouptemplate.size == 'S').all()
        playcount = session.query(group).filter(group.musicid == thismusic.musicid).count()
        grouphistory = session.query(group.groupname, group.status, group.groupid, period.starttime
            ).join(period, group.periodid == period.periodid
            ).filter(group.musicid == thismusic.musicid).all()
        grouphistory = [g for g in grouphistory if thisuser.canseegroup(g)]
        
        return render_template('musicdetails.html', \
                                thisuser=thisuser, \
                                now=datetime.datetime.now(), \
                                thismusic=thismusic, \
                                grouptemplates=grouptemplates, \
                                requestfor=requestfor, \
                                campname=getconfig('Name'), favicon=getconfig('Favicon_URL'), instrumentlist=getconfig('Instruments').split(","), supportemailaddress=getconfig('SupportEmailAddress'), \
                                playcount=playcount, \
                                grouphistory=grouphistory
                                )
    except Exception as ex:
        log('Failed to execute %s for user %s %s with exception: %s.' % (request.method, thisuser.firstname, thisuser.lastname, ex))
        message = ('Failed to execute %s with exception: %s. Try refreshing the page and trying again or contact camp administration.' % (request.method, ex))
        session.rollback()
        
        if request.method == 'GET':
            return errorpage(thisuser,'Failed to display page. %s' % ex)
        else:
            return jsonify(message = message, url = 'none')

@app.route('/user/<logonid>/musiclibrary/new/', methods=['GET', 'POST'])
def newmusic(logonid):

    try:
        session = Session()
        thisuser = getuser(session,logonid,True)
        log('NEWMUSIC: user firstname:%s lastname:%s method:%s' % (thisuser.firstname, thisuser.lastname, request.method))
    except Exception as ex:
        
        return str(ex)

    try:
        if request.method == 'GET':
            grouptemplates = session.query(grouptemplate).all()
            grouptemplates_serialized = [i.serialize for i in grouptemplates]
            return render_template('newmusic.html', \
                                    thisuser=thisuser, \
                                    grouptemplates=grouptemplates, \
                                    grouptemplates_serialized=grouptemplates_serialized, \
                                    instrumentlist_string=getconfig('Instruments'), \
                                    campname=getconfig('Name'), favicon=getconfig('Favicon_URL'), instrumentlist=getconfig('Instruments').split(","), supportemailaddress=getconfig('SupportEmailAddress'), \
                                    )

        if request.method == 'POST':
            #format the packet received from the server as JSON
            content = request.json
            found_non_zero = False
            for i in getconfig('Instruments').split(","):
                if content[i] != 0 and content[i] != '' and content[i] != '0' and content[i] is not None:
                    found_non_zero = True
            if not found_non_zero:
                session.rollback()
                
                return jsonify(message = 'You cannot submit music without instrumentation.', url = 'none')
            thismusic = music()
            debuglog('New Music: Submitted by user %s %s' % (thisuser.firstname, thisuser.lastname))
            for key,value in content.items():
                if (value is None or value == 'null' or value == '') and key == 'composer':
                    session.rollback()
                    
                    return jsonify(message = 'You must enter a composer', url = 'none')
                if (value is None or value == 'null' or value == '') and key == 'name':
                    session.rollback()
                    
                    return jsonify(message = 'You must enter a name', url = 'none')
                debuglog('New Music: setting %s to be %s' % (key,value))
                setattr(thismusic,key,value)

            #try to find a grouptemplate that matches this instrumentation
            matchingtemplate = session.query(grouptemplate)
            for i in instrumentlist:
                matchingtemplate = matchingtemplate.filter(getattr(thismusic,i) == getattr(grouptemplate,i))
            matchingtemplate = matchingtemplate.first()
            if matchingtemplate is not None:
                debuglog('New Music: Found a template matching this music: %s' % matchingtemplate.grouptemplatename)
                thismusic.grouptemplateid = matchingtemplate.grouptemplateid
            thismusic.musicid = (session.query(func.max(music.musicid)).scalar()) + 1
            session.add(thismusic)
            session.commit()
            debuglog('New Music: Successfully created')
            url = ('/user/' + str(thisuser.logonid) + '/musiclibrary/')
            
            flash(u'New Music Accepted', 'success')
            return jsonify(message = 'none', url = url)

    except Exception as ex:
        log('Failed to execute %s for user %s %s with exception: %s.' % (request.method, thisuser.firstname, thisuser.lastname, ex))
        message = ('Failed to execute %s with exception: %s. Try refreshing the page and trying again or contact camp administration.' % (request.method, ex))
        session.rollback()
        
        if request.method == 'GET':
            return errorpage(thisuser,'Failed to display page. %s' % ex)
        else:
            return jsonify(message = message, url = 'none')

#Handles the group request page. If a user visits the page, it gives them a form to create a new group request. Pressing submit 
#sends a post containing configuration data. Their group request is queued until an adminsitrator approves it and assigns it to 
#a period.
#Family leaders can request a group for someone in their family, by adding their userid as member. It counts towards that person's requests, not the leader's.
@app.route('/user/<logonid>/grouprequest/', methods=['GET', 'POST'])
def grouprequest(logonid,periodid=None,musicid=None):
    
    try:
        session = Session()
        thisuser = getuser(session,logonid,True)
        log('GROUPREQUEST: user firstname:%s lastname:%s method:%s' % (thisuser.firstname, thisuser.lastname, request.method))
    except Exception as ex:
        
        return str(ex)

    try:

        today = datetime.datetime.combine(datetime.date.today(), datetime.time.min) #get today's date
        intwodays = today + datetime.timedelta(days=2)
        now = datetime.datetime.now() #get the time now
        #person is who the request is for. Conductors make groups as themselves
        family = getfamily(session,thisuser) if periodid is None else []
        person = getfamilymember(session,thisuser,request.args.get('member')) if periodid is None else thisuser
        me = person is thisuser
        name = person.firstname or 'This person'
        if request.method == 'POST' and periodid is None:
            #lock them while their requests are counted, as a leader could be requesting a group for them at the same time as they do it themselves.
            #key_share lets other people save groups that they're in while we have the lock, which avoids deadlocks
            session.query(user).filter(user.userid == person.userid).populate_existing().with_for_update(key_share=True).one()

        #tells the user why this person can't request a group. Leaders still get the tabs, so that they can choose someone else
        def refuse(message):
            if request.method == 'POST':
                session.rollback()
                return jsonify(message = message, url = 'none')
            return renderadminpage('errorpage.html', thisuser, errormessage=message, family=family, person=person)

        #if this camper is inactive, has not arrived at camp yet, or is departing before the end of tomorrow
        if (person.isactive != 1) and periodid is None:
            return refuse('Your account is currently set to inactive. Inactive users cannot request groups. Is this is a mistake, contact your administrator.' if me else
                '%s\'s account is currently set to inactive. Inactive users cannot request groups. If this is a mistake, contact your administrator.' % name)
        if (person.departure < intwodays) and periodid is None:
            return refuse("You are set to depart camp in less than one days' time, so you cannot request a group. If this is incorrect, contact your administrator." if me else
                "%s is set to depart camp in less than one day's time, so you cannot request a group for them. If this is incorrect, contact your administrator." % name)
        #find the instruments this person plays
        thisuserinstruments = session.query(instrument).filter(instrument.userid == person.userid, instrument.isactive == 1).all()
        thisuserinstruments_serialized = [i.serialize for i in thisuserinstruments]

        #check if this user is really allowed to conduct and actually requested a conductorpage for a specific period
        if thisuser.canconduct and periodid is not None:
            conductorpage = True
            thisperiod = session.query(period).filter(period.periodid == periodid).first()
            if thisperiod is None:
                return ('Did not find period in database. Something has gone wrong.')
        elif not thisuserinstruments:
            return refuse('%s any active instruments, so %s can\'t request a group. If this is incorrect, contact your administrator.' % (('You don\'t have', 'you') if me else ('%s doesn\'t have' % name, 'they')))
        else:
            conductorpage = False
            thisperiod = None

        #if this user isn't a conductor and/or they didn't request the conductor page and they've already surpassed their group-per-day limit, deny them.
        if conductorpage == False:
            if person.grouprequestcount == 0 or person.grouprequestcount == None or person.grouprequestcount == '':
                person.grouprequestcount = 0
            debuglog('GROUPREQUEST: User has requested %s groups' % person.grouprequestcount)
            debuglog('GROUPREQUEST: Maximum allowance is %s plus an extra %s per day' % (getconfig('BonusGroupRequests'), getconfig('DailyGroupRequestLimit')))
            debuglog('GROUPREQUEST: User arrived at camp at %s.' % person.arrival)
            if (now - person.arrival).days < 0:
                allowedRequests = float(getconfig('BonusGroupRequests'))
            else:
                allowedRequests = float((now - person.arrival).days + 2) * float(getconfig('DailyGroupRequestLimit')) + float(getconfig('BonusGroupRequests'))
            debuglog('GROUPREQUEST: User is allowed total %s requests.' % (allowedRequests))
            if person.grouprequestcount >= allowedRequests:
                debuglog('GROUPREQUEST: This user is denied access to request another group.')
                return refuse("%s requested %s groups throughout the camp, and %s allowed %s per day (as well as %s welcome bonus requests!). %s reached %s limit for today. Come back tomorrow!" % \
                    ('You have' if me else name + ' has', person.grouprequestcount, "you're" if me else "they're", getconfig('DailyGroupRequestLimit'), getconfig('BonusGroupRequests'),
                    "You've" if me else "They've", 'your' if me else 'their'))
            requestsleft = math.ceil(allowedRequests - person.grouprequestcount)
        else:
            requestsleft = None

        #a leader's request always has the person it's for in it, as it's in their name
        if request.method == 'POST' and not me and not any(p['userid'] == person.userid for p in request.json['objects']):
            raise ValidationError('%s has to be in the group.' % name)
        
        #The below runs when a user visits the grouprequest page
        if request.method == 'GET':
        
            #if this is the conductorpage, the user will need a list of the locations that are not being used in the period selected
            if conductorpage == True:
                locations_used_query = session.query(location.locationid).join(group).join(period).filter(period.periodid == periodid)
                locations = session.query(location).filter(~location.locationid.in_(locations_used_query)).all()
                musics_used_query = session.query(music.musicid).join(group).join(period).filter(period.periodid == periodid)
                musics = session.query(music).filter(~music.musicid.in_(musics_used_query), music.isactive == 1).all()
            else: 
                locations = None
                musics = session.query(music).filter(or_(*[(getattr(music,getattr(i,'instrumentname')) > 0) for i in session.query(instrument.instrumentname).filter(instrument.userid == person.userid, instrument.isactive == 1)]), music.isactive == 1).all()
        
            musics_serialized = [i.serialize for i in musics]
            #checks if the requested music exists and sets it up for the page
            if musicid is not None:
                requestedmusic = session.query(music).filter(music.musicid == musicid).first()
                if requestedmusic is None:
                    return refuse('You have requested music that could not be found in the database. Talk to the administrator.')
                if not any(m.musicid == requestedmusic.musicid for m in musics):
                    return refuse('%s is no longer available, or it doesn\'t have a part for any of the instruments that %s.' % (requestedmusic.musicname or 'That music', 'you play' if me else name + ' plays'))
            else:
                requestedmusic = None

            if conductorpage == True:
                #Finds all players who aren't already playing in this period
                playersPlayingInPeriod = session.query(user.userid).join(groupassignment).join(group).filter(group.periodid == periodid)
                playersdump = session.query(user.userid,user.firstname,user.lastname,instrument.instrumentname,instrument.level,instrument.isprimary).\
                    join(instrument).filter(~user.userid.in_(playersPlayingInPeriod), user.isactive == 1, user.arrival <= thisperiod.starttime, user.departure >= thisperiod.endtime).all()
            else:
                #find all the instruments that everyone plays and serialize them to prepare to inject into the javascript
                playersdump = session.query(user.userid,user.firstname,user.lastname,instrument.instrumentname,instrument.level,instrument.isprimary).\
                    join(instrument).filter(user.userid != person.userid, user.isactive == 1, instrument.isactive == 1).all()
            playersdump_serialized = []
            for p in playersdump:
                playersdump_serialized.append({'userid': p.userid, 'firstname': p.firstname, 'lastname': p.lastname,
                                                'instrumentname': p.instrumentname, 'level': p.level, 'isprimary': p.isprimary})

            #find all group templates and serialize them to prepare to inject into the javascript
            allgrouptemplates = session.query(grouptemplate).filter(grouptemplate.size == 'S').all()
        
            #if we are not on the conductorpage, filter the group templates so the user only sees templates that are covered by their instruments
            if conductorpage == False:
                grouptemplates = []
                for t in allgrouptemplates:
                            found = False
                            for i in thisuserinstruments:
                                if getattr(t, i.instrumentname) > 0 and found == False:
                                    grouptemplates.append(t)
                                    found = True
            #if we are on the conductorpage, show the user all the grouptemplates
            else:
                grouptemplates = allgrouptemplates

            #serialize the grouptemplates so the JS can read them properly
            grouptemplates_serialized = [i.serialize for i in grouptemplates]
            
            return render_template('grouprequest.html', \
                                thisuser=thisuser, \
                                person=person, \
                                family=family, \
                                requestsleft=requestsleft, \
                                thisuserinstruments=thisuserinstruments, \
                                thisuserinstruments_serialized=thisuserinstruments_serialized, \
                                playerlimit = int(getconfig('GroupRequestPlayerLimit')), \
                                grouptemplates = grouptemplates, \
                                grouptemplates_serialized=grouptemplates_serialized, \
                                campname=getconfig('Name'), favicon=getconfig('Favicon_URL'), instrumentlist=getconfig('Instruments').split(","), supportemailaddress=getconfig('SupportEmailAddress'), \
                                instrumentlist_string=getconfig('Instruments'), \
                                playersdump_serialized=playersdump_serialized, \
                                conductorpage=conductorpage, \
                                thisperiod=thisperiod, \
                                locations=locations, \
                                musics=musics, \
                                musics_serialized=musics_serialized, \
                                requestedmusic=requestedmusic, \
                                )

        #The below runs when a user presses "Submit" on the grouprequest page. It creates a group object with the configuraiton selected by 
        #the user, and creates groupassignments for all players they selected (and the user themselves)
        if request.method == 'POST':
            instrumentlist = getconfig('Instruments').split(",")
            #format the packet received from the server as JSON
            content = request.json
            session = Session()
            log('GROUPREQUEST: Grouprequest received. Whole content of JSON returned is: %s' % content)
            #if we received too many players, send the user an error
            if (content['musicid'] == '' or content['musicid'] is None or content['musicid'] == 'null') and (len(content['objects']) > int(getconfig('GroupRequestPlayerLimit'))) and conductorpage == False:
                session.rollback()
                
                return jsonify(message = 'You have entered too many players. You may only submit grouprequests of players %s or less.' % getconfig('GroupRequestPlayerLimit'), url = 'none')
            if len(content['objects']) == 0:
                session.rollback()
                
                return jsonify(message = 'You must have at least one player in the group', url = 'none')
            #establish the 'grouprequest' group object. This will be built up from the JSON packet, and then added to the database
            #a minimumlevel and maximumlevel of 0 indicates that they will be automatically be picked on group confirmation
            grouprequest = group(ismusical = 1, requesteduserid = person.userid, requesttime = datetime.datetime.now(), minimumlevel = 0, maximumlevel = 0)
            if content['musicid'] is not None and content['musicid'] != '':
                grouprequest.musicid = content['musicid']
            else:
                grouprequest.musicwritein = content['musicwritein']
            #if the conductorpage is false, we need to set the status to queued
            if conductorpage == False:
                grouprequest.status = "Queued"
            #if the conductorpage is true, we expect to also receive a locationid from the JSON packet, so we add it to the grouprequest, we also confirm the request
            if conductorpage == True:
                if content['locationid'] == '':
                    session.rollback()
                    
                    return jsonify(message = 'You must select a location for this group', url = 'none')
                grouprequest.locationid = content['locationid']
                grouprequest.status = "Queued"

            #for each instrument
            for i in instrumentlist:
                #set a default value of 0
                setattr(grouprequest,i,0)
                #iterate over the objects in the request corresponding with that instrument, and increment the counter for each
                for p in content['objects']:
                    if p['instrumentname'] == i:

                        #if it has a corresponding user, check that that user exists
                        if p['userid'] != 'null' and p['userid'] != '':
                            #try to find a user that matches this id
                            puser = session.query(user).filter(user.userid == p['userid']).first()
                            #if we don't find one, this grouprequset is a failiure
                            if puser is None:
                                debuglog('Input error. user %s does not exist in the database.' % p['userid'])
                                session.rollback()
                                
                                return jsonify(message = 'Input error. One of the sent users does not exist in the database.', url = 'none')
                            #if we find an inactive user, it's also a failure
                            elif puser.isactive != 1:
                                debuglog('User %s %s is inactive. Cannot accept this group request.' % (puser.firstname, puser.lastname))
                                session.rollback()
                                
                                return jsonify(message = 'A selected user is inactive. Cannot accept this group request.', url = 'none')

                        #increment the instrument counter
                        setattr(grouprequest,i,getattr(grouprequest,i) + 1)
                debuglog('Instrument %s is value %s' % (i, getattr(grouprequest,i)))
                    
            #run the getgroupname function, which logically names the group
            grouprequest.groupname = getgroupname(session,grouprequest)

            #if we are on the conductorpage, assign it to the period the user submitted
            if conductorpage == True:
                grouprequest.periodid = thisperiod.periodid     
        
            #lock the period before checking whether these players are free in it
            if conductorpage == True:
                lockperiods(session,thisperiod.periodid)

            #--------MATCHMAKING SECTION-----------
            #the matching groups are locked as they're found, so that nobody else can fill or schedule them before we've added our players
            #try to find an existing group request with the same music and instrumentation configuration as the request
            musicstatus = None
            if (content['musicid'] != '' and content['musicid'] != 'null' and content['musicid'] != None):
                debuglog('MATCHMAKING: Found that user has requested the music to be %s' % content['musicid'])
                matchinggroups = session.query(group).filter(group.musicid == content['musicid'], group.ismusical == 1, group.periodid == None, group.iseveryone == 0).order_by(group.requesttime, group.groupid).populate_existing().with_for_update().all()
                musicstatus = 'musicid'
                musicvalue = content['musicid']
            elif (content['musicwritein'] != '' and content['musicwritein'] != 'null' and content['musicwritein'] != None):
                debuglog('MATCHMAKING: Found that user has written in %s for their music' % content['musicwritein'])
                matchinggroups = session.query(group).filter(group.musicwritein == content['musicwritein'], group.iseveryone == 0, group.ismusical == 1, group.periodid == None)
                for i in instrumentlist:
                    matchinggroups = matchinggroups.filter(getattr(grouprequest,i) == getattr(group,i))
                matchinggroups = matchinggroups.order_by(group.requesttime, group.groupid).populate_existing().with_for_update().all()
                musicstatus = 'musicwritein'
                musicvalue = content['musicwritein']
            else:
                debuglog('MATCHMAKING: User did not specify any music in their request')
                matchinggroups = session.query(group).filter(group.iseveryone == 0, group.ismusical == 1, group.periodid == None)
                for i in instrumentlist:
                    matchinggroups = matchinggroups.filter(getattr(grouprequest,i) == getattr(group,i))
                matchinggroups = matchinggroups.order_by(group.requesttime, group.groupid).populate_existing().with_for_update().all()
            Match = False
            #if we found at least one matching group
            if matchinggroups is not None:
                #check each group that matched the instrumentation for player slots
                for m in matchinggroups:
                
                    debuglog("MATCHMAKING: Instrumentation and music match found, requested by %s at time %s" % (m.requesteduserid, m.requesttime))
                    #check if this group is a suitable level
                    groupmin = m.getminlevel(session)
                    groupmax = m.getmaxlevel(session)
                    #for each specific player in the request, check if there's a free spot in the matching group
                    #for each player in the group request
                    clash = False
                    for p in content['objects']:
                        #if it's a named player, not a blank drop-down
                        if p['userid'] != 'null' and p['userid'] != '':
                            #find a list of players that are already assigned to this group, and play the instrument requested by the grouprequest
                            instrumentclash = session.query(groupassignment).filter(groupassignment.instrumentname == p['instrumentname'], groupassignment.groupid == m.groupid).all()
                            #if the list of players already matches the group instrumentation for this instrument, this match fails and break out
                            if instrumentclash is not None and instrumentclash != []:
                                #find the number of slots already taken up by this instrument in the group
                                slotsTaken = len(instrumentclash)
                                #find the number of slots we need to fill this request
                                slotsNeeded = sum(o['instrumentname'] == p['instrumentname'] for o in content['objects'])
                                #if these are greater than the maximum number in the group, this is a clash
                                if slotsTaken + slotsNeeded > getattr(m, p['instrumentname']):
                                    debuglog('MATCHMAKING: Found group not suitable, does not have an open slot for this player.')
                                    clash = True
                                    break
                            #find out if this group's level is unsuitable for this player on this instrument and make a clash if they are
                            playerinstrument = session.query(instrument).filter(instrument.userid == p['userid'], instrument.instrumentname == p['instrumentname']).first()
                            if groupmin > playerinstrument.level or groupmax < playerinstrument.level :
                                debuglog('MATCHMAKING: Found group not suitable, the current players are of unsuitable level. Current min: %s, Current max: %s, this players level: %s.' % (groupmin,groupmax,playerinstrument.level))
                                clash = True
                                break
                            #find out if this player is already playing in the found group and make a clash if they are
                            playerclash = session.query(groupassignment).filter(groupassignment.userid == p['userid'], groupassignment.groupid == m.groupid).all()
                            if playerclash is not None and playerclash != []:
                                debuglog('MATCHMAKING: Found group not suitable, already has this player playing in it. Found the following group assignment: %s' % playerclash)
                                clash = True
                                break
                    #if we didn't have a clash while iterating over this group, we have a match! set the grouprequest group to be the old group and break out
                    if clash == False:
                        debuglog('MATCHMAKING: Match found. Adding the players in this request to the already formed group.')
                        #keep hold of the name the new group would have had, and what the old one was like, for the history
                        historynotes = ['Merged in a request for %s' % grouprequest.groupname]
                        before = m.snapshot(session)
                        grouprequest = m
                        #if the original group doesn't have music already assigned, we can assign it music from the user request
                        if musicstatus is not None:
                            setattr(grouprequest,musicstatus,musicvalue)
                        session.merge(grouprequest)
                        Match = True
                        break
            #if we didn't get a match, we need to create the grouprequest, we won't be using an old one
            if Match == False:
                debuglog('MATCHMAKING: No group already exists with the correct instrumentation slots. Creating a new group.')
                #add the grouprequest to the database
                session.add(grouprequest)
                historynotes = ['Requested the group']
                before = None
            #If we have got to here, the user successfully created their group (or was matchmade). We need to increment their total.
            if not conductorpage:
                person.grouprequestcount = person.grouprequestcount + 1
                debuglog('%s %s has now made %s group requests' % (person.firstname, person.lastname, person.grouprequestcount))
                if not me:
                    log('GROUPREQUEST: %s %s made this request for %s %s in their family' % (thisuser.firstname, thisuser.lastname, person.firstname, person.lastname))
                    historynotes.append('Requested for %s %s by their family leader' % (person.firstname, person.lastname))
            #for each player object in the players array in the JSON packet
            for p in content['objects']:
                #if we are on the conductorpage, you cannot submit blank players. Give the user an error and take them back to their home.
                if (p['userid'] == 'null' or p['userid'] == '') and conductorpage == True:
                    url = ('/user/' + str(thisuser.logonid) + '/')
                    session.rollback()
                    
                    return jsonify(message = 'You cannot have any empty player boxes in the group, because this is the conductor version of the group request page.', url = 'none')
                #if the playerid is not null, we create a groupassignment for them and bind it to this group
                if p['userid'] != 'null' and p['userid'] != '':
                    playeruser = session.query(user).filter(user.userid == p['userid']).first()
                    if playeruser is not None:
                        grouprequest.addplayer(session,playeruser,p['instrumentname'])
                    else:
                        url = ('/user/' + str(thisuser.logonid) + '/')
                        session.rollback()
                        
                        return jsonify(message = 'Could not find one of your selected players in the database. Please refresh the page and try again.', url = url)
                #if none of the above are satisfied - that's ok. you're allowed to submit null playernames in the user request page, these will be 
                #allocated by the admin when the group is confirmed.
        
            #create the group and the groupassinments configured above in the database
            session.merge(thisuser)
            grouprequest.addhistory(session,thisuser,before,historynotes)
            grouprequest.version = (grouprequest.version or 0) + 1
            session.commit()
            #send the user to the group that was just created, or to their home if they can't see it yet
            url = newgroupurl(session,thisuser,grouprequest,person)
            debuglog('Sending user to URL: %s' % url)
            
            flash(u'Request Successful', 'success')
            return jsonify(message = 'none', url = url)

    except Exception as ex:
        log('Failed to execute %s for user %s %s with exception: %s.' % (request.method, thisuser.firstname, thisuser.lastname, ex))
        message = ('Failed to execute %s with exception: %s. Try refreshing the page and trying again or contact camp administration.' % (request.method, ex))
        session.rollback()
        
        if request.method == 'GET':
            return errorpage(thisuser,'Failed to display page. %s' % ex)
        else:
            return jsonify(message = message, url = 'none')
        

@app.route('/user/<logonid>/grouprequest/conductor/<periodid>/', methods=['GET', 'POST'])
def conductorgrouprequest(logonid,periodid):
    
    try:
        session = Session()
        thisuser = getuser(session,logonid,True)
        log('CONDUCTORGROUPREQUEST: user firstname:%s lastname:%s method:%s' % (thisuser.firstname, thisuser.lastname, request.method))
    except Exception as ex:
        
        return str(ex)

    try:
        if not thisuser.canconduct:
            log('CONDUCTORGROUPREQUEST: user %s %s is not allowed to view this page' % (thisuser.firstname, thisuser.lastname))
            raise Exception('You do not have permission to view this page.')
        else:
            
            return grouprequest(logonid,periodid,None)

    except Exception as ex:
        log('Failed to execute %s for user %s %s with exception: %s.' % (request.method, thisuser.firstname, thisuser.lastname, ex))
        message = ('Failed to execute %s with exception: %s. Try refreshing the page and trying again or contact camp administration.' % (request.method, ex))
        session.rollback()
        
        if request.method == 'GET':
            return errorpage(thisuser,'Failed to display page. %s' % ex)
        else:
            return jsonify(message = message, url = 'none')

@app.route('/user/<logonid>/grouprequest/music/<musicid>/', methods=['GET', 'POST'])
def musicgrouprequest(logonid,musicid):
    return grouprequest(logonid,None,musicid)

#This page is used by an "announcer" or an admin to edit the announcement that users see when they open their homes
@app.route('/user/<logonid>/announcement/', methods=['GET', 'POST'])
def announcementpage(logonid):
    
    try:
        session = Session()
        thisuser = getuser(session,logonid,True)
        log('ANNOUNCEMENT: user firstname:%s lastname:%s method:%s' % (thisuser.firstname, thisuser.lastname, request.method))
    except Exception as ex:
        
        return str(ex)

    try:
        if not thisuser.canannounce:
            
            return 'You do not have permission to view this page'
        else:
        
            #if this is a user requesting the page
            if request.method == 'GET':
                #get the current announcement
                currentannouncement = session.query(announcement).order_by(desc(announcement.creationtime)).first()
                            
                return render_template('announcement.html', \
                                        currentannouncement=currentannouncement, \
                                        thisuser=thisuser, \
                                        campname=getconfig('Name'), favicon=getconfig('Favicon_URL'), instrumentlist=getconfig('Instruments').split(","), supportemailaddress=getconfig('SupportEmailAddress'), \
                                        )
 
            #if this is a user that just pressed submit
            if request.method == 'POST':
                #create a new announcement object with the submitted content, and send it
                newannouncement = announcement(content = request.json['content'], creationtime = datetime.datetime.now())
                session.add(newannouncement)
                session.commit()
                url = ('/user/' + str(thisuser.logonid) + '/')
                
                #send the user back to their home
                flash(u'Changes Saved', 'success')
                return jsonify(message = 'none', url = url)

    except Exception as ex:
        log('Failed to execute %s for user %s %s with exception: %s.' % (request.method, thisuser.firstname, thisuser.lastname, ex))
        message = ('Failed to execute %s with exception: %s. Try refreshing the page and trying again or contact camp administration.' % (request.method, ex))
        session.rollback()
        
        if request.method == 'GET':
            return errorpage(thisuser,'Failed to display page. %s' % ex)
        else:
            return jsonify(message = message, url = 'none')

#This page shows the queued groups, it is only accessible by the admin
@app.route('/user/<logonid>/groupscheduler/')
def groupscheduler(logonid):

    try:
        session = Session()
        thisuser = getuser(session,logonid,True)
        log('GROUPSCHEDULER: user firstname:%s lastname:%s method:%s' % (thisuser.firstname, thisuser.lastname, request.method))
    except Exception as ex:
        
        return str(ex)

    try:
        if request.method == 'GET':
            if not thisuser.canmanagegroups:
                
                return 'You do not have permission to view this page'
            else:
                #find the current date
                currentdate = datetime.datetime.combine(datetime.date.today(), datetime.time.min)
                
                #check if any groups have assigned players that have already left camp
                outOfDateGroups = session.query(group
                                ).outerjoin(period
                                ).outerjoin(user
                                ).outerjoin(music
                                ).filter(
                                    group.groupname != 'absent',
                                    group.iseveryone != 1,
                                    or_(
                                    period.starttime == None,
                                    period.starttime > datetime.datetime.now(),
                                    ),
                                    group.lastchecked < currentdate
                                #leave out groups that someone is saving right now. They'll be checked the next time this page is opened
                                ).populate_existing().with_for_update(of=group, skip_locked=True).all()
                if len(outOfDateGroups) > 0:
                    for g in outOfDateGroups:
                        g.purgeoldplayers(session)
                    session.flush()
                    for g in outOfDateGroups:
                        groupassigmentcount = session.query(groupassignment).filter(groupassignment.groupid == g.groupid).count()
                        if groupassigmentcount <= 0:
                            g.delete(session)
                        else:
                            g.lastchecked = datetime.datetime.now()
                    session.commit()

                groups = session.query(*[c for c in group.__table__.c]
                                ).add_columns(
                                    period.periodid,
                                    period.periodname, 
                                    period.starttime, 
                                    period.endtime, 
                                    user.firstname, 
                                    user.lastname,
                                    music.composer,
                                    music.musicname
                                ).outerjoin(period
                                ).outerjoin(user
                                ).outerjoin(music
                                ).filter(
                                    group.groupname != 'absent',
                                    group.iseveryone != 1,
                                    or_(
                                    period.starttime == None,
                                    period.starttime > datetime.datetime.now()
                                    )
                                ).order_by(
                                    group.status.desc(),
                                    group.periodid.nullslast(),
                                    group.requesttime
                                ).all()

                debuglog("GROUPSCHEDULER: Found %s queued groups to show the user" % len(groups))
                #the groups that can be selected: those with everything they need to be confirmed, and those that are already confirmed so that they can be unconfirmed
                playercounts = dict(session.query(groupassignment.groupid, func.count(groupassignment.groupassignmentid)).group_by(groupassignment.groupid).all())
                selectablegroupids = [g.groupid for g in session.query(group).filter(group.groupid.in_([g.groupid for g in groups])).all() if g.status == 'Confirmed' or g.readytoconfirm(playercounts.get(g.groupid,0))]
                @after_this_request
                def close_session(response):
                    
                    return response
                
                return render_template('groupscheduler.html', \
                                        groups=groups, \
                                        selectablegroupids=selectablegroupids, \
                                        thisuser=thisuser, \
                                        now=datetime.datetime.now(), \
                                        campname=getconfig('Name'), favicon=getconfig('Favicon_URL'), instrumentlist=getconfig('Instruments').split(","), supportemailaddress=getconfig('SupportEmailAddress'), \
                                        )
    except Exception as ex:
        log('Failed to execute %s for user %s %s with exception: %s.' % (request.method, thisuser.firstname, thisuser.lastname, ex))
        message = ('Failed to execute %s with exception: %s. Try refreshing the page and trying again or contact camp administration.' % (request.method, ex))
        session.rollback()
        
        if request.method == 'GET':
            return errorpage(thisuser,'Failed to display page. %s' % ex)
        else:
            return jsonify(message = message, url = 'none')

#This page is for creating a public event. It comes up as an option for administrators and schedule managers on their homes
@app.route('/user/<logonid>/publicevent/<periodid>/', methods=['GET', 'POST'])
def publiceventpage(logonid,periodid):

    try:
        session = Session()
        thisuser = getuser(session,logonid,True)
        log('PUBLICEVENT: user firstname:%s lastname:%s method:%s' % (thisuser.firstname, thisuser.lastname, request.method))
    except Exception as ex:
        
        return str(ex)

    try:
        if not thisuser.canmanagegroups:
            raise Exception(thisuser,'You do not have permission to view this page')
        else:
        
            #if the user requested the public event page
            if request.method == 'GET':
                #get the locations that aren't being used yet for this period
                locations_used_query = session.query(location.locationid).join(group).join(period).filter(period.periodid == periodid)
                locations = session.query(location).filter(~location.locationid.in_(locations_used_query)).all()
                #get the period details to display to the user on the page
                thisperiod = session.query(period).filter(period.periodid == periodid).first()
                            
                return render_template('publicevent.html', \
                                        locations=locations, \
                                        thisuser=thisuser, \
                                        thisperiod=thisperiod, \
                                        campname=getconfig('Name'), favicon=getconfig('Favicon_URL'), instrumentlist=getconfig('Instruments').split(","), supportemailaddress=getconfig('SupportEmailAddress'), \
                                        )
        
            #if the user pressed "submit" on the public event page
            if request.method == 'POST':
                if request.json['locationid'] == '' or request.json['groupname'] == '':
                    raise Exception('Submission failed. You must submit both an event name and location.')
                event = group(periodid = periodid, iseveryone = 1, groupname =  request.json['groupname'], requesteduserid = thisuser.userid,\
                    ismusical = 0, locationid = request.json['locationid'], status = "Confirmed", requesttime = datetime.datetime.now())
                if request.json['groupdescription'] and request.json['groupdescription'] != '':
                    event.groupdescription = request.json['groupdescription']
                session.add(event)
                event.addhistory(session,thisuser,None,['Created the event'])
                session.commit()
                url = ('/user/' + str(thisuser.logonid) + '/group/' + str(event.groupid) + '/')
                
                flash(u'Event Created', 'success')
                return jsonify(message = 'none', url = url)

    except Exception as ex:
        log('Failed to execute %s for user %s %s with exception: %s.' % (request.method, thisuser.firstname, thisuser.lastname, ex))
        message = ('Failed to execute %s with exception: %s. Try refreshing the page and trying again or contact camp administration.' % (request.method, ex))
        session.rollback()
        
        if request.method == 'GET':
            return errorpage(thisuser,'Failed to display page. %s' % ex)
        else:
            return jsonify(message = message, url = 'none')

#this page is the full report for any given period
@app.route('/user/<logonid>/period/<periodid>/')
def periodpage(logonid,periodid):
    try:
        session = Session()
        thisuser = getuser(session,logonid,True)
        log('PERIODPAGE: user firstname:%s lastname:%s method:%s' % (thisuser.firstname, thisuser.lastname, request.method))
    except Exception as ex:
        
        return str(ex)

    try:
        thisperiod = session.query(period).filter(period.periodid == periodid).first()
        #find any public events on during this period
        publicevents = session.query(
                group.groupname,
                group.groupid,
                location.locationname,
                group.groupdescription,
                group.status
            ).join(location
            ).filter(
                group.iseveryone == 1, 
                group.periodid == periodid
            ).all()
        publicevents = [e for e in publicevents if thisuser.canseegroup(e)]
        #start with the players that are in groups in the period, whether or not the group is confirmed
        players = session.query(
                user.userid, 
                user.firstname, 
                user.lastname, 
                user.dietaryrequirements,
                user.agecategory,
                period.starttime, 
                period.endtime, 
                group.groupname,
                groupassignment.instrumentname, 
                location.locationname, 
                groupassignment.groupid,
                group.status
            ).join(groupassignment, user.userid == groupassignment.userid
            ).join(group
            ).join(period
            ).outerjoin(location
            ).filter(
                user.arrival <= thisperiod.starttime, 
                user.departure >= thisperiod.endtime, 
                group.periodid == thisperiod.periodid, 
                group.groupname != 'absent'
            ).order_by(
                group.groupid,
                groupassignment.instrumentname
            ).all()
        #groups that don't have any players yet still need to be shown
        emptygroups = session.query(
                group.groupid,
                group.groupname,
                group.status,
                location.locationname
            ).outerjoin(location
            ).filter(
                group.periodid == thisperiod.periodid,
                func.coalesce(group.groupname, '') != 'absent',
                func.coalesce(group.iseveryone, 0) != 1,
                ~session.query(groupassignment).filter(groupassignment.groupid == group.groupid).exists()
            ).order_by(group.groupid).all()
        emptygroups = [g for g in emptygroups if thisuser.canseegroup(g)]
        #People in groups that this user can't see are still listed, so that they don't look free. They go in order of name, as the order of the groups would show who is together
        pendingplayers = sorted((p for p in players if not thisuser.canseegroup(p)), key=lambda p: (p.firstname or '', p.lastname or ''))
        players = [p for p in players if thisuser.canseegroup(p)]
        #grab just the userids of those players to be used in the next query
        players_in_groups_query = session.query(user.userid).\
            join(groupassignment).join(group).join(period).\
            filter(user.isactive == 1, user.arrival <= thisperiod.starttime, user.departure >= thisperiod.starttime, group.periodid == thisperiod.periodid)
        #find all other players to be displayed to the user
        unallocatedplayers = session.query(user.userid, user.firstname, user.lastname, user.dietaryrequirements, user.agecategory,instrument.instrumentname).join(instrument).filter(~user.userid.in_(players_in_groups_query), user.isactive == 1, user.arrival <= thisperiod.starttime, user.departure >= thisperiod.starttime, instrument.isprimary == 1, instrument.isactive == 1).all()
        unallocatedplayers_query = session.query(user.userid).join(instrument).filter(~user.userid.in_(players_in_groups_query), user.isactive == 1, user.arrival <= thisperiod.starttime, user.departure >= thisperiod.starttime, instrument.isprimary == 1, instrument.isactive == 1)
        nonplayers = session.query(user.userid, user.firstname, user.lastname, user.dietaryrequirements,user.agecategory, sqlalchemy.sql.expression.literal_column("'Non Player'").label("instrumentname")).filter(~user.userid.in_(players_in_groups_query), ~user.userid.in_(unallocatedplayers_query), user.isactive == 1, user.arrival <= thisperiod.starttime, user.departure >= thisperiod.starttime).all()
        thisperiod = session.query(period).filter(period.periodid == periodid).first()
        nextperiod = session.query(period).filter(period.starttime > thisperiod.starttime).order_by(period.starttime).first()
        previousperiod = session.query(period).filter(period.starttime < thisperiod.starttime).order_by(desc(period.starttime)).first()
        mealstats = thisperiod.getmealstats(session)
        
        return render_template('periodpage.html', \
                                players=players, \
                                emptygroups=emptygroups, \
                                pendingplayers=pendingplayers, \
                                unallocatedplayers=unallocatedplayers, \
                                publicevents=publicevents, \
                                nonplayers=nonplayers, \
                                campname=getconfig('Name'), favicon=getconfig('Favicon_URL'), instrumentlist=(getconfig('Instruments') + ',Non Player').split(","), supportemailaddress=getconfig('SupportEmailAddress'), \
                                thisuser=thisuser, \
                                thisperiod=thisperiod, \
                                mealstats=mealstats, \
                                previousperiod=previousperiod, \
                                nextperiod=nextperiod, \
                                )
    except Exception as ex:
        log('Failed to execute %s for user %s %s with exception: %s.' % (request.method, thisuser.firstname, thisuser.lastname, ex))
        message = ('Failed to execute %s with exception: %s. Try refreshing the page and trying again or contact camp administration.' % (request.method, ex))
        session.rollback()
        
        if request.method == 'GET':
            return errorpage(thisuser,'Failed to display page. %s' % ex)
        else:
            return jsonify(message = message, url = 'none')

#handles the admin page
@app.route('/user/<logonid>/useradmin/')
def useradmin(logonid):

    try:
        session = Session()
        thisuser = getuser(session,logonid,True)
        log('USERADMIN: user firstname:%s lastname:%s method:%s' % (thisuser.firstname, thisuser.lastname, request.method))
    except Exception as ex:
        
        return str(ex)

    try:
        #check if this user is a conductor, if they are not, deny them.
        if thisuser.isadmin != 1 and thisuser.logonid != getconfig('AdminUUID'):
            raise Exception('You are not allowed to view this page.')
        else:
            #get the userids and their associated primary instruments
            primaryinstruments_subquery = session.query(
                                instrument.userid.label('primaryinstruments_userid'),
                                instrument.instrumentname.label('instrumentname')
                            ).filter(
                                instrument.isactive == 1, 
                                instrument.isprimary == 1
                            ).subquery()

            #make a query that totals the nmber of times each potential user has played at camp.
            playcounts_subquery = session.query(
                                user.userid.label('playcounts_userid'),
                                func.count(user.userid).label("playcount")
                            ).group_by(
                                user.userid
                            ).outerjoin(groupassignment, groupassignment.userid == user.userid
                            ).outerjoin(group, group.groupid == groupassignment.groupid
                            ).filter(
                                groupassignment.instrumentname != 'Conductor', 
                                group.ismusical == 1, 
                                group.periodid != None,
                            ).subquery()

            users = session.query(
                                user.userid, 
                                user.logonid, 
                                user.isactive, 
                                user.firstname, 
                                user.lastname, 
                                user.isadmin, 
                                user.isconductor, 
                                user.isannouncer, 
                                user.isdutymanager, 
                                user.isschedulemanager, 
                                user.grouprequestcount, 
                                primaryinstruments_subquery.c.instrumentname,
                                playcounts_subquery.c.playcount,
                            ).outerjoin(primaryinstruments_subquery, primaryinstruments_subquery.c.primaryinstruments_userid == user.userid
                            ).outerjoin(playcounts_subquery, playcounts_subquery.c.playcounts_userid == user.userid
                            ).order_by(
                                user.firstname,
                                user.lastname
                            ).all()

            return render_template('useradmin.html', \
                                thisuser=thisuser, \
                                users=users, \
                                campname=getconfig('Name'), favicon=getconfig('Favicon_URL'), instrumentlist=getconfig('Instruments').split(","), supportemailaddress=getconfig('SupportEmailAddress'), \
                                )
    except Exception as ex:
        log('Failed to execute %s for user %s %s with exception: %s.' % (request.method, thisuser.firstname, thisuser.lastname, ex))
        message = ('Failed to execute %s with exception: %s. Try refreshing the page and trying again or contact camp administration.' % (request.method, ex))
        session.rollback()
        
        if request.method == 'GET':
            return errorpage(thisuser,'Failed to display page. %s' % ex)
        else:
            return jsonify(message = message, url = 'none')

#handles the useredit page
@app.route('/user/<logonid>/edituser/<targetuserid>/', methods=['GET', 'POST'])
def edituser(logonid, targetuserid):

    try:
        session = Session()
        thisuser = getuser(session,logonid,True)
        log('EDITUSER: user firstname:%s lastname:%s method:%s' % (thisuser.firstname, thisuser.lastname, request.method))
    except Exception as ex:
        
        return str(ex)

    try:
        if thisuser.isadmin != 1:
            
            return errorpage(thisuser,'You do not have permission to view this page.')
        if targetuserid is not None:
            targetuser = session.query(user).filter(user.userid == targetuserid).first()
            if targetuser is None:
                    
                    return errorpage(thisuser,'Could not find requested user in database.')
            targetuserinstruments = session.query(instrument).filter(instrument.userid == targetuser.userid).all()
        else:
            targetuser = None
            targetuserinstruments = []
        periods = session.query(period).order_by(period.starttime).all()

        if request.method == 'GET':
            #if this is a user requesting the page

            if (targetuser is not None):
                qr = qrcode.QRCode(
                    version=1,
                    box_size=10,
                    border=5)

                qr.add_data(f"{getconfig('Website_URL')}/user/{targetuser.logonid}/")
                qr.make(fit=True)
                dashboardQRCode = qr.make_image(fill='black', back_color='white')
                buffer = BytesIO()
                dashboardQRCode.save(buffer, format="png")
                buffer.seek(0)
                image_memory = base64.b64encode(buffer.getvalue())
                img_data = image_memory.decode('utf-8')
            else:
                img_data = None

            
            return render_template('edituser.html', \
                                    thisuser=thisuser, \
                                    targetuser=targetuser, \
                                    img_data = img_data, \
                                    targetuserinstruments=targetuserinstruments, \
                                    campname=getconfig('Name'), favicon=getconfig('Favicon_URL'), instrumentlist=getconfig('Instruments').split(","), supportemailaddress=getconfig('SupportEmailAddress'), \
                                    periods=periods, \
                                    families=session.query(family).order_by(func.lower(family.familyname)).all(), \
                                    maximumlevel=int(getconfig('MaximumLevel')), \
                                    )
        
        #if this is a user that just pressed submit
        if request.method == 'POST':
            #format the packet received from the server as JSON
            content = request.json

            #is this user doesn't have an ID yet, they are new and we must set them up
            if targetuser is None:
                #assign them a userid from a randomly generated uuid
                targetuser = user(userid = str(uuid.uuid4()), logonid = str(uuid.uuid4()))
                session.add(targetuser)

            elif content['submittype'] == 'reset':
                targetuser.logonid = str(uuid.uuid4())
                session.merge(targetuser)
                session.commit()
                
                return jsonify(message = 'User logon reset.', url = 'none', success='true')

            if content['firstname'] == '' or content['firstname'] == 'null' or content['firstname'] == 'None' or \
                        content['lastname'] == '' or content['lastname'] == 'null' or content['lastname'] == 'None':
                session.rollback()
                
                return jsonify(message = 'You cannot save a user without a firstname and lastname.', url = 'none')

            if content['arrival'] >= content['departure']:
                        session.rollback()
                        
                        return jsonify(message = 'Your departure time must be after your arrival time.', url = 'none')
            
            #an empty family means that they aren't in one, but the loop below skips anything that's empty
            if 'familyid' in content:
                familyid = content.pop('familyid')
                setfamily(targetuser, findfamily(session,familyid).familyid if familyid else None, str(content.pop('isfamilyleader', 0)) == '1')

            #add the content in the packet to this group's attributes
            for key,value in content.items():
                if not isinstance(value, list) and value is not None and value != 'null' and value != '' and value != 'None' and value != 'HIDDEN':
                    debuglog('Setting %s to be %s' % (key, value))
                    setattr(targetuser,key,value)
            session.merge(targetuser)
            session.commit()
            newinstrument = False
            if any('instrumentname' in i and isreservedinstrument(i['instrumentname']) for i in content['objects']):
                return jsonify(message = 'Choose an instrument. "%s" is a reserved name.' % NOINSTRUMENT, url = 'none')
            #for each instrument object in the receiving packet
            for i in content['objects']:
                if i['instrumentid'] == 'new':
                    thisinstrument = instrument(userid = targetuser.userid)
                    session.add(thisinstrument)
                    debuglog('Added new instrument for user %s' % targetuser.firstname)
                    newinstrument = True
                elif i['instrumentid'] != 'new':
                    thisinstrument = session.query(instrument).filter(instrument.instrumentid == i['instrumentid']).first()
                    if thisinstrument is None:
                        session.rollback()
                        
                        return jsonify(message = 'Instrument listing not found, could not modify the listing.', url = 'none')
                else:
                    session.rollback()
                    
                    return jsonify(message = 'You have submitted illegal parameters for your instrument. No changes have been made to your instrument listings.', url = 'none')
                for key,value in i.items():
                    if key != 'instrumentid' and value != 'None':
                        setattr(thisinstrument,key,value)
                session.merge(thisinstrument)
            session.commit()

            if content['submittype'] == 'submit':
                url = '/user/' + str(thisuser.logonid) + '/useradmin'
                message = 'none'
                flash(u'Changes Saved', 'success')
            elif content['submittype'] == 'save':
                if targetuserid is None:
                    url = ('/user/' + str(thisuser.logonid) + '/edituser/' + str(targetuser.userid) + '/')
                    message = 'none'
                    flash(u'New User Successfully Created', 'success')
                else:
                    if newinstrument == True:
                        url = 'refresh'
                        flash(u'New Instrument Successfully Added', 'success')
                    else:
                        url = 'none'
                    message = 'none'
            else:
                url = 'none'
                message = 'Incomplete request. Request failed.'
            
            #send the user back to their home
            return jsonify(message = message, url = url)
    except Exception as ex:
        log('Failed to execute %s for user %s %s with exception: %s.' % (request.method, thisuser.firstname, thisuser.lastname, ex))
        message = ('Failed to execute %s with exception: %s. Try refreshing the page and trying again or contact camp administration.' % (request.method, ex))
        session.rollback()
        
        if request.method == 'GET':
            return errorpage(thisuser,'Failed to display page. %s' % ex)
        else:
            return jsonify(message = message, url = 'none')

@app.route('/user/<logonid>/newuser/', methods=['GET', 'POST'])
def newuser(logonid):
    return edituser(logonid,None)

#sends bulk emails to an array of users sent with the request
@app.route('/user/<logonid>/email/', methods=['POST'])
def sendlinkemail(logonid):

    try:
        session = Session()
        thisuser = getuser(session,logonid,True)
        log('SENDLINKEMAIL: user firstname:%s lastname:%s method:%s' % (thisuser.firstname, thisuser.lastname, request.method))
    except Exception as ex:
        
        return str(ex)

    try:
        if thisuser.isadmin != 1:
            
            return errorpage(thisuser,'You do not have permission to view this page')
        content = request.json
        log('SENDLINKEMAIL: Content received: %s' % content)
        #dict.fromkeys removes duplicates and keeps the order
        userids = list(dict.fromkeys(u['userid'] for u in content['objects']))
        if len(userids) == 0:
            raise Exception('No users were selected')
        #sending takes a few seconds per email, so more than one has to be done in the background or the request times out
        if len(userids) > 1:
            startinvites(session, userids, thisuser.firstname)
            return jsonify(message = 'Sending %s emails in the background. You can follow the progress on the user administration page.' % len(userids), url = 'refresh', success = 'true')

        problem = sendinvite(session, userids[0], thisuser.firstname)
        if problem is not None:
            return jsonify(message = 'Completed with errors:\n' + problem, url = 'none', success = 'false')
        return jsonify(message = 'Successfully Sent Email', url = 'none', success = 'true')

    except Exception as ex:
        log('Failed to execute %s for user %s %s with exception: %s.' % (request.method, thisuser.firstname, thisuser.lastname, ex))
        message = ('Failed to execute %s with exception: %s. Try refreshing the page and trying again or contact camp administration.' % (request.method, ex))
        session.rollback()
        
        if request.method == 'GET':
            return errorpage(thisuser,'Failed to display page. %s' % ex)
        else:
            return jsonify(message = message, url = 'none')

#tells the user administration page how the latest batch of emails is going
@app.route('/user/<logonid>/email/status/')
def emailstatus(logonid):
    session = Session()
    try:
        thisuser = getuser(session,logonid,True)
        if thisuser.isadmin != 1 and thisuser.logonid != getconfig('AdminUUID'):
            return jsonify(message = 'You do not have permission to view this page'), 403
        return jsonify(getinvitestatus(session))
    except Exception as ex:
        log('EMAILSTATUS: Failed with exception: %s' % ex)
        session.rollback()
        return jsonify(message = 'Failed to get the email status'), 500

#Handles the conductor instrumentation page.
@app.route('/user/<logonid>/instrumentation/<periodid>/', methods=['GET', 'POST'])
def instrumentation(logonid,periodid):

    try:
        session = Session()
        thisuser = getuser(session,logonid,True)
        log('INSTRUMENTATION: user firstname:%s lastname:%s method:%s' % (thisuser.firstname, thisuser.lastname, request.method))
    except Exception as ex:
        
        return str(ex)

    try:
        #check if this user can conduct, if they can't, deny them.
        if not thisuser.canconduct:
            return ('You are not allowed to view this page.')
        else:
            #gets the data associated with this period
            thisperiod = session.query(period).filter(period.periodid == periodid).first()
            if thisperiod is None:
                return ('Could not find the period requested.')

            #The below runs when a user visits the instrumentation page
            if request.method == 'GET':

                #Get a list of the locations that are not being used in the period selected
                locations_used_query = session.query(location.locationid).join(group).join(period).filter(period.periodid == periodid)
                locations = session.query(location).filter(~location.locationid.in_(locations_used_query)).all()
                #Get a list of the available music not being used in the period selected
                musics_used_query = session.query(music.musicid).join(group).join(period).filter(period.periodid == periodid)
                musics = session.query(music).filter(~music.musicid.in_(musics_used_query), music.isactive == 1).all()
                musics_serialized = [i.serialize for i in musics]
                #get a list of conductors to fill the dropdown on the page
                everyone_playing_in_periodquery = session.query(user.userid).join(groupassignment).join(group).join(period).filter(period.periodid == thisperiod.periodid)
                conductors = session.query(user).join(instrument, user.userid == instrument.userid).filter(instrument.instrumentname == 'Conductor', instrument.isactive == 1).filter(~user.userid.in_(everyone_playing_in_periodquery)).all()
                #get the list of instruments from the config file
                instrumentlist = getconfig('Instruments').split(",")
                #find all large group templates and serialize them to prepare to inject into the javascript
                grouptemplates = session.query(grouptemplate).filter(grouptemplate.size == 'L').all()
                grouptemplates_serialized = [i.serialize for i in grouptemplates]
                
                return render_template('instrumentation.html', \
                                    thisuser=thisuser, \
                                    grouptemplates = grouptemplates, \
                                    conductors=conductors, \
                                    grouptemplates_serialized=grouptemplates_serialized, \
                                    campname=getconfig('Name'), favicon=getconfig('Favicon_URL'), instrumentlist=getconfig('Instruments').split(","), supportemailaddress=getconfig('SupportEmailAddress'), \
                                    thisperiod=thisperiod, \
                                    locations=locations, \
                                    maximumlevel=int(getconfig('MaximumLevel')), \
                                    musics=musics, \
                                    musics_serialized=musics_serialized, \
                                    instrumentlist_string=getconfig('Instruments'), \
                                    )

            #The below runs when a user presses "Submit" on the instrumentation page. It creates a group object with the configuraiton selected by 
            #the user, and creates groupassignments if needed
            if request.method == 'POST':
                #format the packet received from the server as JSON
                content = request.json
                session = Session()
                debuglog('Grouprequest received. Whole content of JSON returned is: %s' % content)
                #establish the 'grouprequest' group object. This will be built up from the JSON packet, and then added to the database
                #lock the period before checking whether the name and the conductor are free in it
                lockperiods(session,thisperiod.periodid)
                grouprequest = group(ismusical = 1, requesteduserid = thisuser.userid, periodid = thisperiod.periodid, status = "Queued", requesttime = datetime.datetime.now())
                #check if a group already exists for this period with the same name
                namecheck = session.query(group).filter(group.groupname == content['groupname'], group.periodid == thisperiod.periodid).first()
                if namecheck is not None:
                    raise Exception('Could not create instrumentation, there is already a group named %s in this period.' % namecheck.groupname)
                #for each player object in the players array in the JSON packet
                for key, value in content.items():
                    if (key == 'groupname' or key == 'maximumlevel' or key == 'mininumlevel') and value == '':
                        raise Exception('Could not create instrumentation, you must enter a groupname, music, maximumlevel and mininumlevel')
                    if value != '' and value is not None and value != 'null' and value != 'None':
                        setattr(grouprequest, key, value)
                    else:
                        setattr(grouprequest, key, None)
                #create the group and the groupassinments configured above in the database
                session.add(grouprequest)
                #if the user plays the "conductor" instrument (i.e. they are actually a conductor) assign them to this group
                if content['conductoruserid'] is not None and content['conductoruserid'] != 'null' and content['conductoruserid'] != '':
                    userconductor = session.query(user).join(instrument, user.userid == instrument.userid).filter(user.userid == content['conductoruserid'], instrument.instrumentname == "Conductor", instrument.isactive == 1, user.isactive == 1, user.arrival <= thisperiod.starttime, user.departure >= thisperiod.endtime).first()
                    if userconductor is not None:
                        userplayinginperiod = session.query(user.userid).join(groupassignment).join(group).join(period).filter(period.periodid == thisperiod.periodid, user.userid == content['conductoruserid']).first()
                        if userplayinginperiod is None:
                            grouprequest.addplayer(session,getuser(session,content['conductoruserid']),'Conductor')
                        else:
                            raise Exception('Could not create instrumentation, %s is already assigned to a group during this period.' % userconductor.firstname)
                    else:
                        raise Exception('The user requested as the conductor is not set up to be a conductor in the database.')
                grouprequest.addhistory(session,thisuser,None,['Created the group'])
                session.commit()
                #send the user to the group that was just created, or to their home if they can't see it yet
                url = newgroupurl(session,thisuser,grouprequest)
                log('Sending user to URL: %s' % url)
                
                flash(u'Instrumentation Accepted', 'success')
                return jsonify(message = 'none', url = url)

    except Exception as ex:
        log('Failed to execute %s for user %s %s with exception: %s.' % (request.method, thisuser.firstname, thisuser.lastname, ex))
        message = ('Failed to execute %s with exception: %s. Try refreshing the page and trying again or contact camp administration.' % (request.method, ex))
        session.rollback()
        
        if request.method == 'GET':
            return errorpage(thisuser,'Failed to display page. %s' % ex)
        else:
            return jsonify(message = message, url = 'none')

#Application setup page. This needs to be run at the start, just after the app has been deployed. The user uploads config files and user lists to populate the database.
@app.route('/user/<logonid>/setup/', methods=["GET", "POST"])
def setup(logonid):

    try:
        session = Session()
        thisuser = getuser(session,logonid,True)
        log('SETUP: user firstname:%s lastname:%s method:%s' % (thisuser.firstname, thisuser.lastname, request.method))
    except Exception as ex:
        
        return str(ex)

    try:
        #check if this user is an admin or the Administrator superuser, if they are not, deny them.
        if thisuser.isadmin != 1 and thisuser.logonid != getconfig('AdminUUID'):
            return errorpage(thisuser,'You are not allowed to view this page.')
        else:
            if request.method == 'GET':
                
                return render_template('setup.html', \
                                                thisuser=thisuser, \
                                                campname=getconfig('Name'), favicon=getconfig('Favicon_URL'), instrumentlist=getconfig('Instruments').split(","), supportemailaddress=getconfig('SupportEmailAddress'), \
                                                )
            if request.method == 'POST':
                
                # Get the name of the uploaded file
                file_bytes = request.files['file']
                filename = secure_filename(file_bytes.filename)
                if file_bytes and allowed_file(filename):
                    log('SETUP: File received named %s' % filename)

                    file_string = file_bytes.getvalue()
                    file_text = file_string.decode('utf-8')
                    csv = StringIO(file_text)

                    if filename == 'config.xml':
                        message = dbbuild(file_text)
                    if filename == 'campers.csv':
                            message = importusers(csv)
                    if filename == 'musiclibrary.csv':
                            message = importmusic(csv)
                    if message == 'Success':
                        flash(message,'success')
                    else:
                        flash(message,'error')
                    return redirect(request.url)
    
    except Exception as ex:
        log('Failed to execute %s for user %s %s with exception: %s.' % (request.method, thisuser.firstname, thisuser.lastname, ex))
        message = ('Failed to execute %s with exception: %s. Try refreshing the page and trying again or contact camp administration.' % (request.method, ex))
        session.rollback()
        
        if request.method == 'GET':
            return errorpage(thisuser,'Failed to display page. %s' % ex)
        else:
            return jsonify(message = message, url = 'none')

#wraps the pages that let admins list and edit periods, locations and group templates, and schedulepage does the same for the ones that schedule
#managers can use too. Gives the page a session and the user, turns away anyone who isn't allowed to use it, and undoes everything if something
#goes wrong. Problems are shown as a page on GET, and as a message otherwise
def restrictedpage(allowed):
    def decorator(page):
        @wraps(page)
        def wrapper(logonid, **kwargs):
            try:
                session = Session()
                thisuser = getuser(session,logonid,True)
                log('%s: user firstname:%s lastname:%s method:%s' % (page.__name__.upper(), thisuser.firstname, thisuser.lastname, request.method))
            except Exception as ex:
                return str(ex)
            try:
                if not allowed(thisuser):
                    raise ValidationError('You do not have permission to view this page.')
                return page(session,thisuser,**kwargs)
            except Exception as ex:
                session.rollback()
                handle_exception(request.method, thisuser.firstname, thisuser.lastname, ex)
                if request.method == 'GET':
                    return errorpage(thisuser,'Failed to display page. %s' % ex)
                elif isinstance(ex, AppError):
                    return jsonify(message = str(ex), url = 'none')
                else:
                    return jsonify(message = 'Failed to save with exception: %s. Try refreshing the page and trying again.' % ex, url = 'none')
        return wrapper
    return decorator

adminpage = restrictedpage(lambda thisuser: thisuser.isadmin == 1)
schedulepage = restrictedpage(lambda thisuser: thisuser.canmanagegroups)

def renderadminpage(template, thisuser, **kwargs):
    return render_template(template, \
                            thisuser=thisuser, \
                            campname=getconfig('Name'), favicon=getconfig('Favicon_URL'), instrumentlist=getconfig('Instruments').split(","), supportemailaddress=getconfig('SupportEmailAddress'), \
                            **kwargs)

#these read one value out of what an editor page sent, and complain in words the user will understand if it's no good
def readname(content, key, label):
    value = str(content.get(key) or '').strip()
    if value == '':
        raise ValidationError('Enter a %s.' % label)
    return value

def readnumber(content, key, label, maximum=1000):
    try:
        value = int(content.get(key) or 0)
    except (TypeError, ValueError):
        raise ValidationError('%s must be a whole number.' % label)
    if value < 0 or value > maximum:
        raise ValidationError('%s must be between 0 and %s.' % (label, maximum))
    return value

#saves the changes made by an editor page, and sends the user back to the list
def finishedit(session, thisuser, listpage, message):
    session.commit()
    flash(message, 'success')
    return jsonify(message = 'none', url = '/user/%s/%s/' % (thisuser.logonid, listpage))

#deletes the groups that are using a period or location, which has to be locked already so that no more can be added. Doesn't commit.
#expected is the groupids that the user was warned about. If there are any others now, nothing is deleted. Returns how many groups were deleted
def deletegroupsusing(session, groups, expected):
    unexpected = [g for g in groups if g.groupid not in (expected or [])]
    if unexpected:
        raise ConflictError('Nothing was deleted, because more groups have been added since you opened this page: %s. Refresh the page and try again.' % ', '.join(g.groupname or 'Unnamed group' for g in unexpected))
    for g in groups:
        g.delete(session)
    return len(groups)

def deletedmessage(label, groupcount):
    return '%s Deleted%s' % (label, ', along with %s group%s' % (groupcount, '' if groupcount == 1 else 's') if groupcount else '')

#Used by the group scheduler to confirm or unconfirm all of the selected groups. Groups that already have the right status are skipped.
#Any that can't be confirmed are left as they are, and the user is told why.
@app.route('/user/<logonid>/groupscheduler/<any(confirm,unconfirm):command>/', methods=['POST'])
@schedulepage
def setgroupstatus(session, thisuser, command):
    confirming = command == 'confirm'
    groupids = [int(g) for g in request.json.get('groupids') or []]
    if not groupids:
        raise ValidationError('Select at least one group to %s.' % command)
    #lock everything first, so that nothing can change between checking the groups and saving them
    periodids = [p.periodid for p in session.query(group.periodid).filter(group.groupid.in_(groupids), group.periodid != None).all()]
    lockperiods(session,*periodids)
    groups = lockgroups(session,*groupids)
    changed = 0
    problems = []
    if len(groups) < len(set(groupids)):
        problems.append('Some of the selected groups no longer exist.')
    for g in groups:
        if (g.status == 'Confirmed') == confirming:
            continue
        try:
            if confirming and g.periodid is not None and g.periodid not in periodids:
                raise ValidationError('Someone just moved it to another period. Try again.')
            before = g.snapshot(session)
            if confirming:
                g.confirm(session)
            else:
                g.status = 'Queued'
        except ValidationError as ex:
            problems.append('%s: %s' % (g.groupname or 'Unnamed group', ex))
        else:
            g.version = (g.version or 0) + 1
            g.addhistory(session,thisuser,before)
            changed += 1
    session.commit()
    message = '%s group%s %sed' % (changed, '' if changed == 1 else 's', command)
    if problems:
        return jsonify(message = '%s.\n\nNot %sed:\n%s' % (message, command, '\n'.join(problems)), url = 'refresh')
    flash(message if changed else 'The selected groups were already %sed' % command, 'success')
    return jsonify(message = 'none', url = 'refresh')

#sets whether the scheduling of these periods is finished, and tells the user how many changed. Doesn't touch the groups in them
def setperiodsconfirmed(session, periodids, confirming):
    changed = [p for p in lockperiods(session,*periodids) if (p.confirmed == 1) != confirming]
    for p in changed:
        p.confirmed = 1 if confirming else 0
    session.commit()
    command = 'confirmed' if confirming else 'unconfirmed'
    flash('%s period%s %s' % (len(changed), '' if len(changed) == 1 else 's', command) if changed else 'Already %s' % command, 'success')
    return jsonify(message = 'none', url = 'refresh')

#Used by the "Confirm Scheduling" button on the home page. Confirms every period on that day
@app.route('/user/<logonid>/date/<date>/confirm/', methods=['POST'])
@schedulepage
def confirmday(session, thisuser, date):
    try:
        day = datetime.datetime.strptime(date, '%Y-%m-%d')
    except ValueError:
        raise ValidationError('That is not a valid date.')
    return setperiodsconfirmed(session, [p.periodid for p in getdayperiods(session,day)], True)

#Used by the list of periods to confirm or unconfirm all of the selected periods
@app.route('/user/<logonid>/periods/<any(confirm,unconfirm):command>/', methods=['POST'])
@adminpage
def setperiodstatus(session, thisuser, command):
    periodids = [int(p) for p in request.json.get('periodids') or []]
    if not periodids:
        raise ValidationError('Select at least one period to %s.' % command)
    return setperiodsconfirmed(session, periodids, command == 'confirm')

@app.route('/user/<logonid>/periods/')
@adminpage
def periodlist(session, thisuser):
    isabsent = func.coalesce(group.groupname, '') == 'absent'
    groupcounts = dict(session.query(group.periodid, func.count(group.groupid)).filter(~isabsent, group.periodid != None).group_by(group.periodid).all())
    periods = session.query(period).order_by(period.starttime, period.endtime).all()
    days = sorted(set(p.starttime.date() for p in periods if p.starttime))
    return renderadminpage('periodlist.html', thisuser, periods=periods, days=days, groupcounts=groupcounts)

#the times of a period can only be changed while there are no groups in it, apart from the group that holds the people marked absent.
#If they do change, everyone who was marked absent is taken out, because they were absent for the old times.
#Deleting a period also deletes its groups, absent markings and duties.
@app.route('/user/<logonid>/editperiod/<int:periodid>/', methods=['GET', 'POST', 'DELETE'])
@app.route('/user/<logonid>/newperiod/', methods=['GET', 'POST'])
@adminpage
def periodeditor(session, thisuser, periodid=None):
    if periodid is None:
        thisperiod = period(meal = 0)
    elif request.method != 'GET':
        #lock the period, so that nobody can put a group in it between us checking for groups and changing the times or deleting it
        session.query(period.periodid).filter(period.periodid == periodid).with_for_update().first()
        thisperiod = getperiod(session,periodid)
    else:
        thisperiod = getperiod(session,periodid)

    groups = []
    absentees = session.query(groupassignment).join(group, group.groupid == groupassignment.groupid).filter(
        group.periodid == periodid, group.groupname == 'absent') if periodid is not None else None
    if periodid is not None:
        groups = session.query(group).filter(group.periodid == periodid, func.coalesce(group.groupname, '') != 'absent').order_by(group.groupname).all()

    #the times as they appear on the page
    times = {
        'date': thisperiod.starttime.strftime('%Y-%m-%d') if thisperiod.starttime else '',
        'starttime': thisperiod.starttime.strftime('%H:%M') if thisperiod.starttime else '',
        'endtime': thisperiod.endtime.strftime('%H:%M') if thisperiod.endtime else ''
    }

    if request.method == 'GET':
        if periodid is None:
            times['date'] = getconfig('StartTime').split()[0]
        return renderadminpage('periodeditor.html', thisuser, thisperiod=thisperiod, times=times, groups=groups,
                                absentcount=absentees.count() if absentees is not None else 0,
                                dutycount=session.query(duty).filter(duty.periodid == periodid).count() if periodid is not None else 0)

    content = request.json
    if request.method == 'DELETE':
        deleted = deletegroupsusing(session, lockgroups(session,*[g.groupid for g in groups]), content.get('groupids'))
        #the database deletes the absent group and the duties along with the period
        session.delete(thisperiod)
        return finishedit(session,thisuser,'periods',deletedmessage('Period',deleted))
    thisperiod.periodname = readname(content,'periodname','period name')
    thisperiod.meal = readnumber(content,'meal','Meal',1)
    message = 'Changes Saved'
    if periodid is None or any(content.get(key) != value for key, value in times.items()):
        if groups:
            raise ValidationError('The times of this period can\'t be changed because there are already groups in it: %s.' % ', '.join(g.groupname or 'Unnamed group' for g in groups))
        try:
            starttime = datetime.datetime.strptime('%s %s' % (content.get('date'), content.get('starttime')), '%Y-%m-%d %H:%M')
            endtime = datetime.datetime.strptime('%s %s' % (content.get('date'), content.get('endtime')), '%Y-%m-%d %H:%M')
        except ValueError:
            raise ValidationError('Enter a date, start time and end time.')
        if endtime <= starttime:
            raise ValidationError('The end time must be after the start time, on the same day.')
        if periodid is not None:
            #duties with their own time move with the period
            for d in session.query(duty).filter(duty.periodid == periodid, duty.starttime != None).all():
                d.starttime += starttime - thisperiod.starttime
                d.endtime += starttime - thisperiod.starttime
        thisperiod.starttime = starttime
        thisperiod.endtime = endtime
        if absentees is not None:
            removed = absentees.all()
            for a in removed:
                session.delete(a)
            if removed:
                message = 'Changes Saved. Absent markings removed: %s' % len(removed)
    if periodid is None:
        session.add(thisperiod)
        session.flush()
        #every period has a group that holds the people marked absent, the same as when periods are created in setup
        session.add(group(groupname = 'absent', periodid = thisperiod.periodid, ismusical = 0, status = 'Confirmed', requesttime = datetime.datetime.now(), minimumlevel = 0, maximumlevel = 0))
        message = 'Period Created'
    return finishedit(session,thisuser,'periods',message)

#creates families, and chooses who is in them and who leads them. See changefamilies for what can be posted
@app.route('/user/<logonid>/families/', methods=['GET', 'POST'])
@adminpage
def familiespage(session, thisuser):
    if request.method == 'POST':
        changefamilies(session,request.json)
        session.commit()
        return jsonify(message = 'none', url = 'none')
    families, people = listfamilies(session)
    return renderadminpage('families.html', thisuser, families=families, people=people)

@app.route('/user/<logonid>/locations/')
@adminpage
def locationlist(session, thisuser):
    return renderadminpage('locationlist.html', thisuser, locations=session.query(location).order_by(location.locationname).all())

#deleting a location also deletes the groups that are using it
@app.route('/user/<logonid>/editlocation/<int:locationid>/', methods=['GET', 'POST', 'DELETE'])
@app.route('/user/<logonid>/newlocation/', methods=['GET', 'POST'])
@adminpage
def locationeditor(session, thisuser, locationid=None):
    instrumentlist = getconfig('Instruments').split(",")
    if locationid is None:
        thislocation = location(capacity = 0, autoallocate = 1, **{i: 1 for i in instrumentlist})
    else:
        thislocation = getlocation(session,locationid)
    #the app looks for the location called None by its name, and lets any number of groups use it at once
    isreserved = thislocation.locationname == 'None'

    def findgroups():
        return session.query(group).filter(group.locationid == locationid).order_by(group.groupname).all() if locationid is not None else []

    if request.method == 'GET':
        return renderadminpage('locationeditor.html', thisuser, thislocation=thislocation, isreserved=isreserved, groups=findgroups())

    content = request.json
    if request.method == 'DELETE':
        if isreserved:
            raise ValidationError('The location called None can\'t be deleted. It is used for groups that don\'t have a location.')
        #lock the groups before the location, in the same order as someone saving a group does. Then look again, in case any were added while we waited
        lockgroups(session,*[g.groupid for g in findgroups()])
        if session.query(location.locationid).filter(location.locationid == locationid).with_for_update().first() is None:
            raise ConflictError('Someone else has already deleted this location.')
        deleted = deletegroupsusing(session, findgroups(), content.get('groupids'))
        session.delete(thislocation)
        return finishedit(session,thisuser,'locations',deletedmessage('Location',deleted))
    locationname = readname(content,'locationname','location name')
    if isreserved and locationname != 'None':
        raise ValidationError('The location called None can\'t be renamed. It is used for groups that don\'t have a location.')
    if session.query(location.locationid).filter(func.lower(location.locationname) == locationname.lower(), location.locationid != (locationid or 0)).first() is not None:
        raise ValidationError('There is already a location called %s.' % locationname)
    thislocation.locationname = locationname
    thislocation.capacity = readnumber(content,'capacity','Capacity',100000)
    thislocation.autoallocate = readnumber(content,'autoallocate','Allocate automatically',1)
    for i in instrumentlist:
        setattr(thislocation,i,readnumber(content,i,i,1))
    session.add(thislocation)
    return finishedit(session,thisuser,'locations','Location Created' if locationid is None else 'Changes Saved')

@app.route('/user/<logonid>/grouptemplates/')
@adminpage
def grouptemplatelist(session, thisuser):
    instrumentlist = getconfig('Instruments').split(",")
    templates = []
    for t in session.query(grouptemplate).order_by(grouptemplate.grouptemplatename).all():
        chairs = [(i, int(getattr(t,i) or 0)) for i in instrumentlist]
        templates.append({
            'template': t,
            'players': sum(n for i, n in chairs),
            'instrumentation': ', '.join('%s %s' % (n, i) for i, n in chairs if n > 0)
        })
    return renderadminpage('grouptemplatelist.html', thisuser, templates=templates)

#groups don't keep a link to the template they were made from, so deleting a template doesn't affect them
@app.route('/user/<logonid>/editgrouptemplate/<int:grouptemplateid>/', methods=['GET', 'POST', 'DELETE'])
@app.route('/user/<logonid>/newgrouptemplate/', methods=['GET', 'POST'])
@adminpage
def grouptemplateeditor(session, thisuser, grouptemplateid=None):
    instrumentlist = getconfig('Instruments').split(",")
    maximumlevel = int(getconfig('MaximumLevel'))
    if grouptemplateid is None:
        nolocation = session.query(location.locationid).filter(location.locationname == 'None').first()
        thistemplate = grouptemplate(size = 'S', defaultlocationid = nolocation.locationid if nolocation else None)
    else:
        thistemplate = getgrouptemplate(session,grouptemplateid)

    if request.method == 'GET':
        return renderadminpage('grouptemplateeditor.html', thisuser, thistemplate=thistemplate, maximumlevel=maximumlevel,
                                locations=session.query(location).order_by(location.locationname).all())

    if request.method == 'DELETE':
        session.delete(thistemplate)
        return finishedit(session,thisuser,'grouptemplates','Group Template Deleted')

    content = request.json
    name = readname(content,'grouptemplatename','template name')
    #the group request page finds templates by their name
    if session.query(grouptemplate.grouptemplateid).filter(func.lower(grouptemplate.grouptemplatename) == name.lower(), grouptemplate.grouptemplateid != (grouptemplateid or 0)).first() is not None:
        raise ValidationError('There is already a group template called %s.' % name)
    if content.get('size') not in ('S', 'L'):
        raise ValidationError('Choose a size.')
    #0 means that the level is worked out from the players in the group
    minlevel = readnumber(content,'minimumlevel','Minimum level',maximumlevel)
    maxlevel = readnumber(content,'maximumlevel','Maximum level',maximumlevel)
    if minlevel and maxlevel and minlevel > maxlevel:
        raise ValidationError('The minimum level can\'t be higher than the maximum level.')
    chairs = {i: readnumber(content,i,i) for i in instrumentlist}
    #a template without players would match every group that has no instruments
    if sum(chairs.values()) == 0:
        raise ValidationError('Add at least one player to the instrumentation.')
    thislocation = getlocation(session,readnumber(content,'defaultlocationid','Default location',2147483647) or None)
    thistemplate.grouptemplatename = name
    thistemplate.size = content['size']
    thistemplate.minimumlevel = minlevel
    thistemplate.maximumlevel = maxlevel
    thistemplate.defaultlocationid = thislocation.locationid if thislocation is not None else None
    for i, n in chairs.items():
        setattr(thistemplate,i,n)
    session.add(thistemplate)
    return finishedit(session,thisuser,'grouptemplates','Group Template Created' if grouptemplateid is None else 'Changes Saved')

#The catering page displays all periods flagged as a meal, along with numbers and dietary requirements
@app.route('/user/<logonid>/catering/')
def cateringpage(logonid):

    try:
        session = Session()
        thisuser = getuser(session,logonid,True)
        log('CATERINGPAGE: user firstname:%s lastname:%s method:%s' % (thisuser.firstname, thisuser.lastname, request.method))
    except Exception as ex:
        
        return str(ex)
    start = datetime.datetime.strptime(getconfig('StartTime').split(' ')[0], '%Y-%m-%d')
    end = datetime.datetime.strptime(getconfig('EndTime').split(' ')[0], '%Y-%m-%d')
    campdays = [start + datetime.timedelta(days=x) for x in range(0, (end-start).days + 1)]
    try:
        days = []
        for day in campdays:
            thisday = {}
            thisday['date'] = day
            meals = []
            nextday = day + timedelta(days=1)
            mealperiods = session.query(period).filter(period.meal == 1, period.starttime >= day, period.starttime < nextday).all()
            for thisperiod in mealperiods:
                meals.append(thisperiod.getmealstats(session))
            thisday['meals'] = meals
            days.append(thisday)
        
        return render_template('cateringpage.html', \
                                thisuser=thisuser, \
                                days=days, \
                                campname=getconfig('Name'), favicon=getconfig('Favicon_URL'), instrumentlist=getconfig('Instruments').split(","), supportemailaddress=getconfig('SupportEmailAddress')
                                )
    except Exception as ex:
        log('Failed to execute %s for user %s %s with exception: %s.' % (request.method, thisuser.firstname, thisuser.lastname, ex))
        message = ('Failed to execute %s with exception: %s. Try refreshing the page and trying again or contact camp administration.' % (request.method, ex))
        session.rollback()
        
        if request.method == 'GET':
            return errorpage(thisuser,'Failed to display page. %s' % ex)
        else:
            return jsonify(message = message, url = 'none')

@app.template_filter('find_by_name')
def find_by_name(array, target_name):
    return next((obj for obj in array if obj["name"] == target_name), None)

@app.template_filter('find_by_name_tuple')
def find_by_name(array, target_name):
    return next((obj for obj in array if obj[0] == target_name), None)

#The billing page displays all attendance at periods flagged as a meal in a table, sorted by user age catagory
@app.route('/user/<logonid>/billing/')
def billingpage(logonid):

    try:
        session = Session()
        thisuser = getuser(session,logonid,True)
        log('CATERINGPAGE: user firstname:%s lastname:%s method:%s' % (thisuser.firstname, thisuser.lastname, request.method))
    except Exception as ex:
        
        return str(ex)
    start = datetime.datetime.strptime(getconfig('StartTime').split(' ')[0], '%Y-%m-%d')
    end = datetime.datetime.strptime(getconfig('EndTime').split(' ')[0], '%Y-%m-%d')
    campdays = [start + datetime.timedelta(days=x) for x in range(0, (end-start).days + 1)]
    try:
        ageCategories = [category[0] for category in session.query(distinct(user.agecategory)).all()]
        mealNames = [mealName[0] for mealName in session.query(distinct(period.periodname)).filter(period.meal == 1).all()]
        days = []
        for day in campdays:
            thisday = {}
            thisday['date'] = day
            meals = []
            nextday = day + timedelta(days=1)
            mealperiods = session.query(period).filter(period.meal == 1, period.starttime >= day, period.starttime < nextday).all()
            for thisperiod in mealperiods:
                meals.append(thisperiod.getmealstats(session))
            thisday['meals'] = meals
            days.append(thisday)
        
        return render_template('billingpage.html', \
                                thisuser=thisuser, \
                                days=days, \
                                ageCategories=ageCategories, \
                                mealNames=mealNames, \
                                campname=getconfig('Name'), favicon=getconfig('Favicon_URL'), instrumentlist=getconfig('Instruments').split(","), supportemailaddress=getconfig('SupportEmailAddress')
                                )
    except Exception as ex:
        log('Failed to execute %s for user %s %s with exception: %s.' % (request.method, thisuser.firstname, thisuser.lastname, ex))
        message = ('Failed to execute %s with exception: %s. Try refreshing the page and trying again or contact camp administration.' % (request.method, ex))
        session.rollback()
        
        if request.method == 'GET':
            return errorpage(thisuser,'Failed to display page. %s' % ex)
        else:
            return jsonify(message = message, url = 'none')


@app.route('/js/<path:path>')
def send_js(path):
    return send_from_directory('js', path)

@app.route('/css/<path:path>')
def send_css(path):
    return send_from_directory('css', path)

@app.route('/img/<path:path>')
def send_png(path):
    return send_from_directory('img', path)