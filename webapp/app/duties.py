#Duties are jobs that people sign themselves up for, such as cleaning up after dinner. Each one belongs to a period, and is at the same time as it unless the duty has its own time.
import datetime
import os
from .DBSetup import *

#the number of duties that everyone has to sign up for, from MinimumDuties in .env. If it isn't set, nobody is asked to do any
def minimumduties():
    return int(os.environ.get('MinimumDuties') or 0)

#The reasons that someone can't sign up for a duty, as they are told to that person, and to an admin who is allocating them
PROBLEMS = {
    'mine': ('You are already signed up for this duty.', '%s is already on that duty.'),
    'past': ('That duty is in the past, so you can\'t sign up for it.', None),
    'inactive': ('Your account is inactive.', '%s has an inactive account.'),
    'away': ('You aren\'t at camp at that time.', '%s isn\'t at camp at that time.'),
    'absent': ('You are marked absent at that time.', '%s is marked absent at that time.'),
    'full': ('That duty is already full.', 'That duty is already full.')
}

#Everyone who is signed up for a duty. People who are inactive or not at camp for its period are left out, so that someone else can take their place
def signups(session):
    return session.query(dutyassignment.dutyid, user.userid, user.firstname, user.lastname
        ).join(user, user.userid == dutyassignment.userid
        ).join(duty, duty.dutyid == dutyassignment.dutyid
        ).join(period, period.periodid == duty.periodid
        ).filter(user.isactive == 1, user.arrival <= period.starttime, user.departure >= period.starttime)

#Returns every duty in the order that they happen, with who is doing it and what this user can do about it
def getduties(session, thisuser):
    now = datetime.datetime.now()
    people = {}
    for s in signups(session).order_by(user.firstname, user.lastname).all():
        people.setdefault(s.dutyid,[]).append(s)
    absent = set(g.periodid for g in session.query(group.periodid).join(groupassignment, groupassignment.groupid == group.groupid).filter(
        group.groupname == 'absent', groupassignment.userid == thisuser.userid).all())
    duties = []
    for d, p in session.query(duty, period).join(period, period.periodid == duty.periodid).order_by(
            func.coalesce(duty.starttime, period.starttime), period.starttime, duty.dutyid).all():
        starttime = d.starttime or p.starttime
        signedup = people.get(d.dutyid,[])
        mine = any(s.userid == thisuser.userid for s in signedup)
        problems = [problem for problem, applies in (
            ('mine', mine),
            ('past', starttime <= now),
            ('inactive', thisuser.isactive != 1),
            ('away', not thisuser.arrival <= p.starttime <= thisuser.departure),
            ('absent', p.periodid in absent),
            ('full', len(signedup) >= d.people)
        ) if applies]
        duties.append({
            'dutyid': d.dutyid,
            'name': d.dutyname,
            'description': d.dutydescription,
            'people': d.people,
            'period': p,
            'starttime': starttime,
            'endtime': d.endtime or p.endtime,
            'timed': d.starttime is not None,   #whether it has its own time
            'signedup': signedup,
            'mine': mine,
            'past': starttime <= now,
            'canjoin': not problems,
            'problems': problems,   #why this user can't sign up, see PROBLEMS
            'reason': PROBLEMS[problems[0]][0] if problems else None
        })
    return duties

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

#Everyone that an admin can allocate, with how many duties they have
def getdutypeople(session):
    done = {}
    for s in signups(session).all():
        done[s.userid] = done.get(s.userid,0) + 1
    minimum = minimumduties()
    return [{'userid': u.userid, 'name': ' '.join(filter(None, (u.firstname, u.lastname))), 'done': done.get(u.userid,0), 'short': done.get(u.userid,0) < minimum}
            for u in session.query(user).filter(user.isactive == 1).order_by(user.firstname, user.lastname).all()]

#Signs this user up for a duty, takes them off one, or moves them if both are given. Doesn't commit.
#Raises an error without changing anything if they can't sign up, so a move never loses the duty they already had.
#If allocating is set, it's an admin who is doing this. They can use duties in the past, and if the duty is full or the person is absent
#they are asked first, with a ConfirmError. confirmed means that they said yes
def changeduties(session, thisuser, add=None, remove=None, allocating=False, confirmed=False):
    #Lock the duties, so that two people can't take the last place at the same time. See lockperiods
    session.query(duty).filter(duty.dutyid.in_([d for d in (add, remove) if d is not None])).order_by(duty.dutyid).with_for_update().all()
    if add is not None:
        wanted = next((d for d in getduties(session,thisuser) if d['dutyid'] == add), None)
        if wanted is None:
            raise NotFoundError('That duty no longer exists.')
        if allocating:
            name = ' '.join(filter(None, (thisuser.firstname, thisuser.lastname)))
            def explain(problems):
                return ' '.join(PROBLEMS[p][1].replace('%s', name) for p in problems)
            #people who are inactive or away don't count as signed up, so allocating them would do nothing
            impossible = [p for p in wanted['problems'] if p in ('mine', 'inactive', 'away')]
            questionable = [p for p in wanted['problems'] if p in ('absent', 'full')]
            if impossible:
                raise ConflictError(explain(impossible))
            if questionable and not confirmed:
                raise ConfirmError(explain(questionable))
        elif not wanted['canjoin']:
            raise ConflictError(wanted['reason'])
    if remove is not None:
        removed = session.query(dutyassignment).filter(dutyassignment.dutyid == remove, dutyassignment.userid == thisuser.userid).delete()
        #if they were already taken off it, for example in another tab, then moving would add a duty they didn't ask for
        if not removed and add is not None:
            raise ConflictError('They are no longer on the duty you moved them from.' if allocating else 'You are no longer signed up for the duty you moved.')
    if add is not None:
        session.add(dutyassignment(dutyid = add, userid = thisuser.userid))
    session.flush()
