#Duties are jobs that people sign themselves up for, such as cleaning up after dinner. Each one belongs to a period, and is at the same time as it unless the duty has its own time.
import datetime
import json
import os
from sqlalchemy import or_
from .DBSetup import *

#the number of duties that everyone has to sign up for, from MinimumDuties in .env. If it isn't set, nobody is asked to do any
def minimumduties():
    return int(os.environ.get('MinimumDuties') or 0)

#The reasons that someone can't sign up for a duty, as they are told to that person, to someone else who is signing them up (an admin, a duty manager
#or their family leader), and in short next to their name in a list
PROBLEMS = {
    'everyone': ('Everyone does that duty, so you don\'t need to sign up.', 'Everyone does that duty, so nobody needs to be put on it.', 'Everyone does it'),
    'mine': ('You are already signed up for this duty.', '%s is already on that duty.', 'Already on it'),
    'past': ('That duty is in the past, so you can\'t sign up for it.', 'That duty is in the past, so %s can\'t be signed up for it.', 'In the past'),
    'inactive': ('Your account is inactive.', '%s has an inactive account.', 'Inactive account'),
    'away': ('You aren\'t at camp at that time.', '%s isn\'t at camp at that time.', 'Not at camp'),
    'absent': ('You are marked absent at that time.', '%s is marked absent at that time.', 'Absent'),
    'full': ('That duty is already full.', 'That duty is already full.', 'Full')
}

#Everyone who is signed up for a duty. People who are inactive or not at camp for its period are left out, so that someone else can take their place.
#Duties that need 0 people are hidden, and don't count towards anyone's duties, so they are left out too unless hidden is set.
#Nobody signs up for a duty that is for all campers. Anyone who did before it was changed is left out
def signups(session, hidden=False):
    return session.query(dutyassignment.dutyid, user.userid, user.firstname, user.lastname
        ).join(user, user.userid == dutyassignment.userid
        ).join(duty, duty.dutyid == dutyassignment.dutyid
        ).join(period, period.periodid == duty.periodid
        ).filter(duty.people >= (0 if hidden else 1), func.coalesce(duty.allcampers, 0) == 0, user.isactive == 1, user.arrival <= period.starttime, user.departure >= period.starttime)

#Returns every duty in the order that they happen, with who is doing it and what this user can do about it.
#hidden includes the duties that need 0 people, which only admins and duty managers should see
def getduties(session, thisuser, hidden=False):
    now = datetime.datetime.now()
    people = {}
    for s in signups(session,hidden).order_by(user.firstname, user.lastname).all():
        people.setdefault(s.dutyid,[]).append(s)
    absent = set(g.periodid for g in session.query(group.periodid).join(groupassignment, groupassignment.groupid == group.groupid).filter(
        group.groupname == 'absent', groupassignment.userid == thisuser.userid).all())
    duties = []
    for d, p in session.query(duty, period).join(period, period.periodid == duty.periodid).filter(or_(duty.people >= (0 if hidden else 1), duty.allcampers == 1)).order_by(
            func.coalesce(duty.starttime, period.starttime), period.starttime, duty.dutyid).all():
        allday = d.allday == 1
        if allday:
            starttime = datetime.datetime.combine(p.starttime.date(), datetime.time())
            endtime = starttime + datetime.timedelta(days=1)
            #on the duties page, these go in a section of their own at the top of the day
            section = {'periodid': -starttime.toordinal(), 'periodname': 'All day', 'starttime': starttime, 'allday': True}
        else:
            starttime, endtime, section = d.starttime or p.starttime, d.endtime or p.endtime, p
        past = (endtime if allday else starttime) <= now    #people can still join in while an all day duty is going
        signedup = people.get(d.dutyid,[])
        mine = d.people > 0 and any(s.userid == thisuser.userid for s in signedup)
        everyone = d.allcampers == 1
        problems = [problem for problem, applies in (
            ('everyone', everyone),
            ('mine', mine),
            ('past', past),
            ('inactive', thisuser.isactive != 1),
            ('away', not thisuser.arrival <= p.starttime <= thisuser.departure),
            ('absent', p.periodid in absent and not allday),
            ('full', len(signedup) >= d.people)
        ) if applies]
        duties.append({
            'dutyid': d.dutyid,
            'name': d.dutyname,
            'description': d.dutydescription,
            'tasks': json.loads(d.tasks or '[]'),
            'people': d.people,
            'hidden': d.people == 0 and not everyone,
            'everyone': everyone,
            #whether this user has to do it with everyone else
            'included': everyone and not any(p in problems for p in ('inactive', 'away', 'absent')),
            'period': p,
            'section': section,
            'allday': allday,
            'starttime': starttime,
            'endtime': endtime,
            'timed': d.starttime is not None and not allday,   #whether it has its own time
            'signedup': signedup,
            'mine': mine,
            'past': past,
            'canjoin': not problems,
            'problems': problems,   #why this user can't sign up, see PROBLEMS
            'reason': PROBLEMS[problems[0]][0] if problems else None
        })
    return sorted(duties, key=lambda d: d['starttime'])

#Sums up how this user is going, for the counter on the duties page and the reminder on the home page
def dutyprogress(duties):
    done = sum(1 for d in duties if d['mine'])
    minimum = minimumduties()
    return {
        'done': done,
        'minimum': minimum,
        'togo': max(minimum - done, 0),
        'available': any(d['canjoin'] for d in duties)
    }

#What each person in a family can do about each duty: {dutyid: {userid: None if they can sign up, or the reason that they can't}}
def familyoptions(session, members):
    options = {}
    for m in members:
        for d in getduties(session,m):
            options.setdefault(d['dutyid'],{})[m.userid] = PROBLEMS[d['problems'][0]][2] if d['problems'] else None
    return options

#Everyone that an admin or duty manager can allocate, with how many duties they have.
#Anyone in familyids goes at the top, in that order. If onlyfamily is set then nobody else is included, for family leaders
def getdutypeople(session, familyids=(), onlyfamily=False):
    done = {}
    for s in signups(session).all():
        done[s.userid] = done.get(s.userid,0) + 1
    minimum = minimumduties()
    people = [{'userid': u.userid, 'name': ' '.join(filter(None, (u.firstname, u.lastname))), 'age': (u.agecategory or '').strip() or 'Adult', 'done': done.get(u.userid,0), 'short': done.get(u.userid,0) < minimum}
            for u in session.query(user).filter(user.isactive == 1).order_by(user.firstname, user.lastname).all()
            if u.userid in familyids or not onlyfamily]
    return sorted(people, key=lambda p: familyids.index(p['userid']) if p['userid'] in familyids else len(familyids))

#The age categories of these people, youngest first, and whether to show them to begin with. Younger children mostly don't do duties.
#Admins can type any category for a user, so ones that aren't known here go at the end
def agecategories(people):
    order = ['Kid', 'Primary School', 'High School', 'Adult']
    found = sorted(set(p['age'] for p in people), key=lambda age: (order.index(age) if age in order else len(order), age))
    return [{'name': age, 'shown': age not in ('Kid', 'Primary School')} for age in found]

#Signs this user up for a duty, takes them off one, or moves them if both are given. Doesn't commit.
#Raises an error without changing anything if they can't sign up, so a move never loses the duty they already had.
#If allocating is set, it's an admin or duty manager who is doing this. They can use duties in the past, and if the duty is full or the person is absent
#they are asked first, with a ConfirmError. confirmed means that they said yes.
#If byleader is set, it's their family leader who is doing this. Leaders can only do what the person could do themselves
def changeduties(session, thisuser, add=None, remove=None, allocating=False, confirmed=False, byleader=False):
    #Lock the duties, so that two people can't take the last place at the same time. See lockperiods
    session.query(duty).filter(duty.dutyid.in_([d for d in (add, remove) if d is not None])).order_by(duty.dutyid).with_for_update().all()
    if add is not None:
        wanted = next((d for d in getduties(session,thisuser) if d['dutyid'] == add), None)
        if wanted is None:
            raise NotFoundError('That duty no longer exists.')
        name = ' '.join(filter(None, (thisuser.firstname, thisuser.lastname)))
        def explain(problems):
            return ' '.join(PROBLEMS[p][1].replace('%s', name) for p in problems)
        if allocating:
            #people who are inactive or away don't count as signed up, so allocating them would do nothing
            impossible = [p for p in wanted['problems'] if p in ('everyone', 'mine', 'inactive', 'away')]
            questionable = [p for p in wanted['problems'] if p in ('absent', 'full')]
            if impossible:
                raise ConflictError(explain(impossible))
            if questionable and not confirmed:
                raise ConfirmError(explain(questionable))
        elif not wanted['canjoin']:
            raise ConflictError(explain(wanted['problems'][:1]) if byleader else wanted['reason'])
    if remove is not None:
        removed = session.query(dutyassignment).filter(dutyassignment.dutyid == remove, dutyassignment.userid == thisuser.userid).delete()
        #if they were already taken off it, for example in another tab, then moving would add a duty they didn't ask for
        if not removed and add is not None:
            raise ConflictError('They are no longer on the duty you moved them from.' if allocating or byleader else 'You are no longer signed up for the duty you moved.')
    if add is not None:
        session.add(dutyassignment(dutyid = add, userid = thisuser.userid))
    session.flush()

#Deletes a duty, and takes everyone off it. Doesn't commit. Returns its name
def deleteduty(session, dutyid):
    #anyone signing up for it at the same time waits for this lock, then finds that it's gone. See changeduties
    thisduty = session.query(duty).filter(duty.dutyid == dutyid).with_for_update().first()
    if thisduty is None:
        raise NotFoundError('That duty no longer exists.')
    name = thisduty.dutyname
    session.query(dutyassignment).filter(dutyassignment.dutyid == dutyid).delete()
    session.delete(thisduty)
    session.flush()
    return name

#Lets an admin or duty manager add a duty or change one. Doesn't commit. content has a dutyid, or a periodid for a new duty, and whichever of
#name, description, tasks, people, allcampers, allday, starttime and endtime are to be changed. tasks is a list of strings. The times are HH:MM, or both empty for the same time as the period
def saveduty(session, content):
    if content.get('dutyid'):
        thisduty = session.query(duty).filter(duty.dutyid == int(content['dutyid'])).with_for_update().first()
        if thisduty is None:
            raise NotFoundError('That duty no longer exists.')
    else:
        if not content.get('periodid'):
            raise ValidationError('Choose a period.')
        #every new duty needs these, so that leaving one out is an error
        content = {'name': None, 'people': 0 if content.get('allcampers') else None, **content}
        thisduty = duty(periodid = int(content['periodid']))
    thisperiod = getperiod(session,thisduty.periodid)

    if 'name' in content:
        name = str(content['name'] or '').strip()
        if name == '':
            raise ValidationError('Enter a name.')
        others = session.query(duty).filter(duty.periodid == thisduty.periodid)
        if thisduty.dutyid is not None:
            others = others.filter(duty.dutyid != thisduty.dutyid)
        if others.filter(func.lower(duty.dutyname) == name.lower()).first() is not None:
            raise ValidationError('There is already a duty called %s in that period.' % name)
        if thisduty.dutyid is not None and thisduty.configname is None and name != thisduty.dutyname:
            thisduty.configname = thisduty.dutyname
        thisduty.dutyname = name
    if 'description' in content:
        thisduty.dutydescription = str(content['description'] or '').strip()
    if 'tasks' in content:
        tasks = [' '.join(str(t or '').split()) for t in content['tasks'] or []]
        thisduty.tasks = json.dumps([t for t in tasks if t != ''])
    if 'allcampers' in content:
        thisduty.allcampers = 1 if content['allcampers'] else 0
    if 'people' in content:
        people = str(content['people'] if content['people'] is not None else '').strip()
        if not (people.isascii() and people.isdecimal()) or int(people) > 1000:
            raise ValidationError('Enter how many people are needed, from 0 to 1000.')
        thisduty.people = int(people)
    if 'allday' in content:
        thisduty.allday = 1 if content['allday'] else 0
    if thisduty.allday:
        thisduty.starttime = thisduty.endtime = None
    elif 'starttime' in content or 'endtime' in content:
        times = [str(content.get(key) or '').strip() for key in ('starttime', 'endtime')]
        if not any(times):
            thisduty.starttime = thisduty.endtime = None
        else:
            try:
                times = [datetime.datetime.combine(thisperiod.starttime.date(), datetime.datetime.strptime(t, '%H:%M').time()) for t in times]
            except ValueError:
                raise ValidationError('Enter both a start time and an end time, or leave both empty.')
            if times[1] <= times[0]:
                raise ValidationError('The end time must be after the start time.')
            thisduty.starttime, thisduty.endtime = times
    thisduty.edited = 1
    session.add(thisduty)
    session.flush()
    return thisduty
