#Families are people who come to camp together. A person can be in one family, and each family can have any number of leaders.
#Leaders can see the schedules of everyone in their family, mark them absent, change their duties and request groups for them. Admins decide who is in which family.
from .DBSetup import *

#Everyone that this user can look after, starting with themselves. Empty if they aren't the leader of a family
def getfamily(session, thisuser):
    if not thisuser.leadsfamily:
        return []
    others = session.query(user).filter(user.familyid == thisuser.familyid, user.userid != thisuser.userid).order_by(user.firstname, user.lastname).all()
    return [thisuser] + others

#The person that this user is doing something for: someone in their family, or themselves if there is no userid.
#Everything that a leader does for someone else has to get them from here, as this is what stops people from changing anyone outside their family
def getfamilymember(session, thisuser, userid):
    if not userid or userid == thisuser.userid:
        return thisuser
    member = next((m for m in getfamily(session,thisuser) if m.userid == userid), None)
    if member is None:
        raise ValidationError('You can only do that for people in a family that you lead.')
    return member

def readfamilyname(session, name, familyid=None):
    name = ' '.join(str(name or '').split())
    if name == '':
        raise ValidationError('Enter a name for the family.')
    if session.query(family.familyid).filter(func.lower(family.familyname) == name.lower(), family.familyid != (familyid or 0)).first() is not None:
        raise ValidationError('There is already a family called %s.' % name)
    return name

def findfamily(session, familyid):
    #locked, so that nobody can be put in a family while it's being deleted
    found = session.query(family).filter(family.familyid == int(familyid)).with_for_update().first()
    if found is None:
        raise NotFoundError('That family no longer exists.')
    return found

#Creates a family. Without a name, it's named after this person. Last names are often only two letters, so there may already be one with that name.
def createfamily(session, name=None, person=None):
    if name is None and person is not None:
        base = '%s family' % ((person.lastname or '').strip() or (person.firstname or '').strip() or 'New')
        taken = set(f.familyname.lower() for f in session.query(family.familyname).all())
        name, number = base, 2
        while name.lower() in taken:
            name, number = '%s %s' % (base, number), number + 1
    created = family(familyname = readfamilyname(session,name))
    session.add(created)
    session.flush()
    return created

#Puts someone in a family, or takes them out if familyid is None. Only people who are in a family can lead one
def setfamily(person, familyid, leader=False):
    person.familyid = familyid
    person.isfamilyleader = 1 if leader and familyid is not None else 0

#Makes one change for the families page. Doesn't commit. content has an action, which is one of:
#assign: puts userids into familyid, as leaders if leader is set. familyid can be empty, which takes them out of their family, or 'new'
#create: makes a family called name, with userids in it
#rename and delete: change the family with familyid
def changefamilies(session, content):
    action = content.get('action')
    if action in ('assign', 'create'):
        userids = [str(u) for u in content.get('userids') or []]
        people = session.query(user).filter(user.userid.in_(userids)).all() if userids else []
        if len(people) < len(set(userids)) or action == 'assign' and not people:
            raise NotFoundError('That person no longer exists.')
        if action == 'create':
            familyid = createfamily(session,name=content.get('name') or '').familyid
        elif content.get('familyid') == 'new':
            familyid = createfamily(session,person=people[0]).familyid
        elif content.get('familyid'):
            familyid = findfamily(session,content['familyid']).familyid
        else:
            familyid = None
        for person in people:
            setfamily(person,familyid,bool(content.get('leader')))
    elif action == 'rename':
        renamed = findfamily(session,content.get('familyid'))
        renamed.familyname = readfamilyname(session,content.get('name'),renamed.familyid)
    elif action == 'delete':
        deleted = findfamily(session,content.get('familyid'))
        for person in session.query(user).filter(user.familyid == deleted.familyid).all():
            setfamily(person,None)
        session.flush()
        session.delete(deleted)
    else:
        raise ValidationError('Unknown action.')
    session.flush()

#Every family with its people, and the people who can be put in one, for the families page
def listfamilies(session):
    #the Administrator user is only for setting up the site
    people = session.query(user).filter(user.logonid != getconfig('AdminUUID')).order_by(user.firstname, user.lastname).all()
    families = [{'familyid': f.familyid, 'name': f.familyname,
                 'leaders': [p for p in people if p.familyid == f.familyid and p.isfamilyleader == 1],
                 'members': [p for p in people if p.familyid == f.familyid and p.isfamilyleader != 1]}
                for f in session.query(family).order_by(func.lower(family.familyname)).all()]
    return families, people
