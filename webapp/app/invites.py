#Sends the emails that invite users to their homepage. More than one at a time is sent by a background thread, because each
#email takes a few seconds and the web server kills any request that runs for longer than 30 seconds.
#Progress is kept in the database, because the web server runs several processes and any of them could be asked for it.
import threading
from .DBSetup import *
from .SMTPemail import *

#if a batch has emails waiting and nothing has happened for this long, the server must have restarted while sending it
STALLED_AFTER = datetime.timedelta(minutes=5)

#builds and sends one invite. Returns None if it was sent, or a description of the problem if it wasn't
def sendinvite(session, userid, sendername):
    targetuser = session.query(user).filter(user.userid == userid).first()
    if targetuser is None:
        return 'Could not find user with id %s in database' % userid
    name = '%s %s' % (targetuser.firstname, targetuser.lastname)
    email = targetuser.email
    if email is None or email == '':
        return 'Could not find email for user %s' % name
    subject = ('Your %s Daily Schedule' % getconfig('Name'))
    body = """Hi %s, welcome to %s!\n
Your homepage, containing your daily schedule, is here:\n
%s/user/%s/ \n
WARNING: DO NOT GIVE THIS LINK, OR ANY LINK ON THIS WEBSITE TO ANYONE ELSE. It is yours, and yours alone and contains your connection credentials.\n
If you're new to camp please stay after the first dinner and we'll walk you through how to use this website, including how to make your first group request.\n
If you made a chamber music request in your camp applicaiton form, it has already been added to the website. Please check your group history page to double-check before making any new requests.\n
If you have any questions, please reply to this email or contact us on %s.\n
Thanks!\n
%s
%s""" % (targetuser.firstname, \
                getconfig('Name'), \
                getconfig('Website_URL'), \
                targetuser.logonid, \
                getconfig('SupportEmailAddress'), \
                sendername, \
                getconfig('Name')\
                )
    #give the database connection back while we wait for the mail server
    session.commit()
    if send_email(email, subject, body) == 'Failed to Send Email':
        return 'Failed to send email to %s' % name
    return None

#records a batch of invites and starts sending them in the background
def startinvites(session, userids, sendername):
    latest = getinvitestatus(session)
    if latest['state'] == 'sending':
        raise Exception('Another batch of emails is still being sent (%s of %s done). Please wait for it to finish' % (latest['done'], latest['total']))
    batchid = str(uuid.uuid4())
    for userid in userids:
        session.add(inviteemail(batchid=batchid, userid=userid, status='Waiting', updatetime=datetime.datetime.now()))
    session.commit()
    threading.Thread(target=sendbatch, args=(batchid, sendername), daemon=True).start()

#runs in the background thread. One bad email must not stop the rest from being sent
def sendbatch(batchid, sendername):
    log('SENDBATCH: Starting batch %s' % batchid)
    try:
        #this thread gets its own session, as Session is local to each thread
        session = Session()
        inviteids = [i.inviteid for i in session.query(inviteemail.inviteid).filter(inviteemail.batchid == batchid).order_by(inviteemail.inviteid)]
        for inviteid in inviteids:
            try:
                invite = session.query(inviteemail).filter(inviteemail.inviteid == inviteid).first()
                problem = sendinvite(session, invite.userid, sendername)
                invite.status = 'Sent' if problem is None else 'Failed'
                invite.problem = problem
                invite.updatetime = datetime.datetime.now()
                session.commit()
            except Exception as ex:
                session.rollback()
                log('SENDBATCH: Invite %s failed with exception: %s' % (inviteid, ex))
                session.query(inviteemail).filter(inviteemail.inviteid == inviteid).update({
                    'status': 'Failed',
                    'problem': 'Unexpected error, this email may not have been sent: %s' % ex,
                    'updatetime': datetime.datetime.now()})
                session.commit()
        log('SENDBATCH: Finished batch %s' % batchid)
    except Exception as ex:
        log('SENDBATCH: Batch %s stopped with exception: %s' % (batchid, ex))
    finally:
        Session.remove()

#describes the progress of the most recent batch
def getinvitestatus(session):
    latest = session.query(inviteemail).order_by(desc(inviteemail.inviteid)).first()
    if latest is None:
        return {'state': 'none'}
    invites = session.query(
                        inviteemail.status,
                        inviteemail.problem,
                        inviteemail.updatetime,
                        user.firstname,
                        user.lastname,
                    ).outerjoin(user, user.userid == inviteemail.userid
                    ).filter(inviteemail.batchid == latest.batchid
                    ).order_by(inviteemail.inviteid
                    ).all()
    waiting = [i for i in invites if i.status == 'Waiting']
    lastupdate = max(i.updatetime for i in invites)
    problems = [i.problem for i in invites if i.status == 'Failed']
    if not waiting:
        state = 'finished'
    elif datetime.datetime.now() - lastupdate < STALLED_AFTER:
        state = 'sending'
    else:
        state = 'interrupted'
        problems += ['Not sent to %s %s' % (i.firstname, i.lastname) for i in waiting]
    return {
        'state': state,
        'total': len(invites),
        'done': len(invites) - len(waiting),
        'sent': len([i for i in invites if i.status == 'Sent']),
        'problems': problems,
        'lastupdate': lastupdate.strftime('%Y-%m-%d %H:%M'),
    }
