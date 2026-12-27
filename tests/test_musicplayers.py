import datetime
import uuid

import pytest


@pytest.fixture()
def env(app_module):
    from app import Session, user, group, period, music, groupassignment
    from app.config import getconfig

    session = Session()
    admin = session.query(user).filter(user.logonid == getconfig('AdminUUID'), user.firstname == 'Administrator').first()
    if admin is None:
        admin = user(userid=str(uuid.uuid4()), logonid=getconfig('AdminUUID'), firstname='Administrator', lastname='A',
                     arrival=datetime.datetime(2026, 12, 28, 18, 0),
                     departure=datetime.datetime(2026, 12, 31, 18, 0))
        session.add(admin)
    admin.isactive = 1
    admin.isadmin = 1
    session.commit()

    created = {'users': [], 'groups': [], 'periods': [], 'musics': []}

    def add_period(start, end=None, name='Period'):
        p = period(periodname=name, starttime=start, endtime=end or (start + datetime.timedelta(hours=1)), meal=0)
        session.add(p)
        session.commit()
        created['periods'].append(p.periodid)
        return p

    def add_music(composer, name):
        m = music(composer=composer, musicname=name, isactive=1)
        session.add(m)
        session.commit()
        created['musics'].append(m.musicid)
        return m

    def add_user(firstname):
        u = user(userid=str(uuid.uuid4()), logonid=str(uuid.uuid4()), firstname=firstname, lastname='Test',
                 isactive=1, isadmin=0, arrival=datetime.datetime(2025, 12, 1, 0, 0),
                 departure=datetime.datetime(2027, 1, 1, 0, 0))
        session.add(u)
        session.commit()
        created['users'].append(u.userid)
        return u

    def add_group(groupname, periodid, musicid=None, ismusical=1, players=()):
        g = group(groupname=groupname, periodid=periodid, musicid=musicid, ismusical=ismusical, status='Confirmed',
                  lastchecked=datetime.datetime.now())
        session.add(g)
        session.commit()
        created['groups'].append(g.groupid)
        for player in players:
            session.add(groupassignment(userid=player.userid, groupid=g.groupid, instrumentname='Flute'))
        session.commit()
        return g

    yield {
        'session': session,
        'admin': admin,
        'add_period': add_period,
        'add_music': add_music,
        'add_user': add_user,
        'add_group': add_group,
    }

    for a in session.query(groupassignment).filter(groupassignment.groupid.in_(created['groups'])).all():
        session.delete(a)
    for gid in created['groups']:
        g = session.query(group).filter(group.groupid == gid).first()
        if g is not None:
            session.delete(g)
    for pid in created['periods']:
        p = session.query(period).filter(period.periodid == pid).first()
        if p is not None:
            session.delete(p)
    for mid in created['musics']:
        m = session.query(music).filter(music.musicid == mid).first()
        if m is not None:
            session.delete(m)
    for uid in created['users']:
        u = session.query(user).filter(user.userid == uid).first()
        if u is not None:
            session.delete(u)
    session.commit()
    session.close()


def test_endpoint_returns_players_from_previous_camps_only(app_module, env):
    camp_start = datetime.datetime(2026, 12, 28, 18, 0)
    previous = env['add_period'](camp_start - datetime.timedelta(days=365, hours=8), name='Last camp')
    current = env['add_period'](camp_start + datetime.timedelta(hours=2), name='This camp')
    later = env['add_period'](camp_start + datetime.timedelta(days=2), name='Later this camp')

    music_a = env['add_music']('Composer', 'Played Before')
    music_b = env['add_music']('Composer', 'Another Piece')

    alice = env['add_user']('Alice')
    bob = env['add_user']('Bob')
    carol = env['add_user']('Carol')
    dave = env['add_user']('Dave')

    env['add_group']('Last camp group', previous.periodid, music_a.musicid, players=[alice, bob])
    env['add_group']('This camp group', current.periodid, music_a.musicid, players=[carol])
    env['add_group']('Later group', later.periodid, music_a.musicid, players=[dave])
    env['add_group']('Different music', previous.periodid, music_b.musicid, players=[carol])

    admin_logonid, music_id = env['admin'].logonid, music_a.musicid
    alice_id, bob_id = str(alice.userid), str(bob.userid)
    client = app_module.test_client()
    response = client.get('/user/%s/group/new/musicplayers/?musicid=%s' % (admin_logonid, music_id))

    assert response.status_code == 200
    data = response.get_json()
    assert data['message'] == 'none'
    assert data['musicid'] == music_id
    assert set(data['players']) == {alice_id, bob_id}


def test_endpoint_excludes_the_group_being_edited(app_module, env):
    camp_start = datetime.datetime(2026, 12, 28, 18, 0)
    previous = env['add_period'](camp_start - datetime.timedelta(days=365, hours=8), name='Last camp')
    music_a = env['add_music']('Composer', 'Shared Piece')
    alice = env['add_user']('Alice')
    bob = env['add_user']('Bob')

    edited = env['add_group']('Edited group', previous.periodid, music_a.musicid, players=[alice])
    env['add_group']('Other group', previous.periodid, music_a.musicid, players=[bob])

    admin_logonid, group_id, music_id = env['admin'].logonid, edited.groupid, music_a.musicid
    bob_id = str(bob.userid)
    client = app_module.test_client()
    response = client.get('/user/%s/group/%s/musicplayers/?musicid=%s' % (admin_logonid, group_id, music_id))

    assert response.status_code == 200
    assert set(response.get_json()['players']) == {bob_id}


def test_endpoint_deduplicates_players_and_handles_no_music(app_module, env):
    camp_start = datetime.datetime(2026, 12, 28, 18, 0)
    previous = env['add_period'](camp_start - datetime.timedelta(days=365, hours=8), name='Last camp')
    music_a = env['add_music']('Composer', 'Repeated Piece')
    alice = env['add_user']('Alice')

    env['add_group']('First group', previous.periodid, music_a.musicid, players=[alice])
    env['add_group']('Second group', previous.periodid, music_a.musicid, players=[alice])

    admin_logonid, music_id = env['admin'].logonid, music_a.musicid
    alice_id = str(alice.userid)
    client = app_module.test_client()
    response = client.get('/user/%s/group/new/musicplayers/?musicid=%s' % (admin_logonid, music_id))
    assert response.get_json()['players'] == [alice_id]

    response = client.get('/user/%s/group/new/musicplayers/' % admin_logonid)
    assert response.status_code == 200
    data = response.get_json()
    assert data['musicid'] is None
    assert data['players'] == []


def test_endpoint_excludes_non_musical_groups(app_module, env):
    camp_start = datetime.datetime(2026, 12, 28, 18, 0)
    previous = env['add_period'](camp_start - datetime.timedelta(days=365, hours=8), name='Last camp')
    music_a = env['add_music']('Composer', 'Not A Musical Group')
    alice = env['add_user']('Alice')

    env['add_group']('Non-musical group', previous.periodid, music_a.musicid, ismusical=0, players=[alice])

    admin_logonid, music_id = env['admin'].logonid, music_a.musicid
    client = app_module.test_client()
    response = client.get('/user/%s/group/new/musicplayers/?musicid=%s' % (admin_logonid, music_id))

    assert response.status_code == 200
    assert response.get_json()['players'] == []


def test_endpoint_excludes_period_at_current_camp_start(app_module, env):
    camp_start = datetime.datetime(2026, 12, 28, 18, 0)
    boundary = env['add_period'](camp_start, name='Current camp boundary')
    music_a = env['add_music']('Composer', 'Boundary Piece')
    alice = env['add_user']('Alice')

    env['add_group']('Boundary group', boundary.periodid, music_a.musicid, players=[alice])

    admin_logonid, music_id = env['admin'].logonid, music_a.musicid
    client = app_module.test_client()
    response = client.get('/user/%s/group/new/musicplayers/?musicid=%s' % (admin_logonid, music_id))

    assert response.status_code == 200
    assert response.get_json()['players'] == []


def test_endpoint_invalid_musicid_returns_error_message(app_module, env):
    admin_logonid = env['admin'].logonid
    client = app_module.test_client()
    response = client.get('/user/%s/group/new/musicplayers/?musicid=abc' % admin_logonid)

    assert response.status_code == 200
    data = response.get_json()
    assert 'Could not check who has already played this music' in data['message']
    assert data['players'] == []


def test_non_admin_cannot_query_music_history(app_module, env):
    normal = env['add_user']('Normal')
    normal_logonid = normal.logonid
    client = app_module.test_client()
    response = client.get('/user/%s/group/new/musicplayers/' % normal_logonid)
    assert response.status_code == 200
    data = response.get_json()
    assert 'permission' in data['message']
    assert data['players'] == []
