"""Connects the scheduling tool to a camp database, reusing the app's own model and autofill code.

Importing the app's DBSetup normally changes the database: it creates missing tables, and renames the Administrator's
login if AdminUUID doesn't match. This module makes that import over a read-only connection, so pointing the tool at
production can never alter it by accident. Writes only happen through the session that is opened afterwards.
"""
import datetime
import glob
import lzma
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import tomllib
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class ToolError(Exception):
    """Something the person running the tool can fix. Shown without a stack trace."""


def readenvfile():
    values = {}
    path = os.path.join(ROOT, '.env')
    if os.path.exists(path):
        for line in open(path, encoding='utf-8'):
            key, separator, value = line.strip().partition('=')
            if separator and not key.startswith('#'):
                values[key.strip()] = value.strip().strip('"\'')
    return values


def connect(url=None):
    """Returns the app's tablefunctions module (which has the whole model in it), with its Session ready to use."""
    envfile = readenvfile()
    url = url or os.environ.get('SCHEDULER_DATABASE_URL') or envfile.get('DATABASE_URL')
    if not url:
        raise ToolError('No database given. Set SCHEDULER_DATABASE_URL, or DATABASE_URL in .env.')
    if not os.environ.get('TZ') and envfile.get('TZ'):
        os.environ['TZ'] = envfile['TZ']
    time.tzset()

    import sqlalchemy
    from sqlalchemy.engine import make_url
    target = reachable(make_url(url))
    readonly = target.update_query_dict({'options': '-c default_transaction_read_only=on'})
    engine = sqlalchemy.create_engine(readonly)
    try:
        with engine.connect() as connection:
            # the instruments come from the same setting as the app's. Each is a column, which is how we find them if it isn't set
            columns = [r[0] for r in connection.execute(sqlalchemy.text(
                "select column_name from information_schema.columns "
                "where table_schema = 'public' and table_name = 'groups' order by ordinal_position"))]
            if not columns:
                raise ToolError('There is no camp in this database (no groups table).')
            admin = connection.execute(sqlalchemy.text(
                "select logonid::text from users where firstname = 'Administrator'")).scalar()
            start, end = connection.execute(sqlalchemy.text('select min(starttime), max(endtime) from periods')).one()
    except sqlalchemy.exc.OperationalError as ex:
        raise ToolError('Could not connect to %s: %s' % (describe(target), str(ex.orig).strip().replace(target.password or '\0', '***')))
    finally:
        engine.dispose()
    if admin is None or start is None:
        raise ToolError('This database has not been set up yet (no Administrator user, or no periods).')

    os.environ.update({
        'DATABASE_URL': readonly.render_as_string(hide_password=False),
        'Instruments': os.environ.get('Instruments') or envfile.get('Instruments') or ','.join(c for c in columns if c[0].isupper()),
        'AdminUUID': admin,
        'StartTime': start.strftime('%Y-%m-%d %H:%M'),
        'EndTime': end.strftime('%Y-%m-%d %H:%M'),
        'MaximumLevel': envfile.get('MaximumLevel', '5'),
        'Debug': '0',
    })
    if 'PlayCountExclusions' in envfile:
        os.environ.setdefault('PlayCountExclusions', envfile['PlayCountExclusions'])
    # a stand-in for the app package, so that its modules can be imported without starting the website
    package = types.ModuleType('app')
    package.__path__ = [os.path.join(ROOT, 'webapp', 'app')]
    sys.modules['app'] = package
    import warnings
    warnings.simplefilter('ignore')
    import app.config
    app.config.log = lambda text: None
    import app.tablefunctions as model

    inspector = sqlalchemy.inspect(model.engine)
    missing = [t for t in model.Base.metadata.tables if not inspector.has_table(t)]
    missing += ['%s.%s' % (t.name, c.name) for t in model.Base.metadata.sorted_tables if t.name not in missing
                for c in t.columns if c.name not in {d['name'] for d in inspector.get_columns(t.name)}]
    if missing:
        raise ToolError('This database does not match this version of the code. Missing: %s.\n'
                        'Use the checkout that matches the running site, or start the current site against the database once so it can upgrade itself.'
                        % ', '.join(missing))
    model.Session.remove()
    model.engine.dispose()
    model.Session.configure(bind=sqlalchemy.create_engine(target))
    model.databasename = describe(target)
    model.databaseurl = target
    return model


def reachable(target):
    """On the server, .env can name the database's container, which only means something inside docker. Use its address instead."""
    try:
        socket.getaddrinfo(target.host or '127.0.0.1', None)
        return target
    except socket.gaierror:
        if not shutil.which('docker'):
            return target
    result = subprocess.run(['docker', 'inspect', '-f', '{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}', target.host], capture_output=True, text=True)
    addresses = result.stdout.split()
    return target.set(host=addresses[0]) if addresses else target


def describe(target):
    return '%s on %s:%s' % (target.database, target.host, target.port or 5432)


class Rules:
    """What this particular camp wants, on top of what is in the database. Written in a block in the guide that comes with the camp:

    ```toml scheduler-rules
    lowest_level = 2                        # never seat anyone below this level
    leave_empty = ["Instrument"]            # chairs that only a person fills. Sitting in one does not count as playing
    not_rooms = ["Meet outside"]            # locations that aren't real rooms
    [not_allowed]                           # instruments that can't go to some locations
    Instrument = ["Attic", "Shed"]
    [only_allowed]                          # instruments that can only go to some locations
    Instrument = ["Hall"]
    [prefer]                                # where to put an instrument if there is a choice
    Instrument = ["Barn"]
    ```
    """
    KEYS = {'lowest_level': 1, 'leave_empty': [], 'not_rooms': [], 'not_allowed': {}, 'only_allowed': {}, 'prefer': {}}

    def __init__(self, path=None):
        path = path or os.environ.get('SCHEDULER_GUIDE') or os.path.join(ROOT, 'ai-guide.md')
        self.source, values = None, {}
        if os.path.exists(path):
            found = re.findall(r'^```toml scheduler-rules\s*\n(.*?)^```', open(path, encoding='utf-8').read(), re.S | re.M)
            if len(found) > 1:
                raise ToolError('%s has more than one block of rules.' % path)
            if found:
                self.source = os.path.basename(path)
                try:
                    values = tomllib.loads(found[0])
                except tomllib.TOMLDecodeError as ex:
                    raise ToolError('Could not read the rules in %s: %s' % (path, ex))
        for key, default in self.KEYS.items():
            value = values.pop(key, default)
            if type(value) is not type(default):
                raise ToolError('The rule "%s" in %s has the wrong kind of value.' % (key, path))
            setattr(self, key, value)
        if values:
            raise ToolError('Unknown rules in %s: %s' % (path, ', '.join(values)))

    def check(self, instruments, locations):
        """A rule about something that doesn't exist would silently do nothing, so complain instead."""
        named = [*self.leave_empty, *self.not_allowed, *self.only_allowed, *self.prefer]
        places = [*self.not_rooms, *(l for d in (self.not_allowed, self.only_allowed, self.prefer) for ls in d.values() for l in ls)]
        known = {clean(l) for l in locations}
        wrong = [i for i in named if i not in instruments] + [l for l in places if clean(l) not in known]
        if wrong:
            raise ToolError('The rules in %s mention things that are not in this database: %s. Correct the rules first.' % (self.source, ', '.join(sorted(set(wrong)))))


def parsenow(text):
    if not text:
        return datetime.datetime.now()
    for layout in ('%Y-%m-%d %H:%M', '%Y-%m-%d'):
        try:
            return datetime.datetime.strptime(text, layout)
        except ValueError:
            pass
    raise ToolError('Could not read the time "%s". Use YYYY-MM-DD HH:MM.' % text)


def clean(name):
    """Group names are typed by hand, so "Big Group " and "big group" are the same group."""
    return re.sub(r'\s+', ' ', name or '').strip().lower()


BACKUPS = os.path.join(ROOT, 'backups')


def backupname(model, session):
    """Backups are named after the server's own id, as different servers can all look like 127.0.0.1 through a tunnel."""
    import sqlalchemy
    server = session.execute(sqlalchemy.text('select system_identifier from pg_control_system()')).scalar()
    return 'camp-%s-%s-' % (re.sub(r'\W', '_', model.databaseurl.database), server)


def latestbackup(model, session, hours=12):
    """The newest backup of this database, if there is one from the last few hours."""
    found = sorted(glob.glob(os.path.join(BACKUPS, backupname(model, session) + '*.sql.xz')))
    if found and time.time() - os.path.getmtime(found[-1]) < hours * 3600:
        return found[-1]
    return None


def takebackup(model, session):
    """Saves the whole database into backups/, and returns the path. Raises a ToolError if it isn't complete."""
    url = model.databaseurl
    version = int(session.connection().connection.server_version) // 10000
    options = ['-h', url.host or '127.0.0.1', '-p', str(url.port or 5432), '-U', url.username, '-d', url.database, '--no-owner', '--no-privileges']
    environment = {**os.environ, 'PGPASSWORD': url.password or ''}
    command = None
    # pg_dump refuses to back up a server newer than itself
    if shutil.which('pg_dump'):
        found = re.search(r'(\d+)', subprocess.run(['pg_dump', '--version'], capture_output=True, text=True).stdout)
        if found and int(found.group(1)) >= version:
            command = ['pg_dump']
    if command is None and shutil.which('docker'):
        command = ['docker', 'run', '--rm', '--network', 'host', '-e', 'PGPASSWORD', 'postgres:%s-alpine' % version, 'pg_dump']
    if command is None:
        raise ToolError('Cannot take a backup: install pg_dump %s or newer, or docker.' % version)
    result = subprocess.run(command + options, env=environment, capture_output=True)
    if result.returncode != 0 or b'PostgreSQL database dump complete' not in result.stdout[-500:]:
        raise ToolError('The backup failed, so nothing has been changed: %s' % result.stderr.decode(errors='replace').strip()[-500:])
    os.makedirs(BACKUPS, mode=0o700, exist_ok=True)
    path = os.path.join(BACKUPS, backupname(model, session) + datetime.datetime.now().strftime('%Y-%m-%d-%H%M%S') + '.sql.xz')
    # these hold everyone's details and login links, so only we can read them
    with os.fdopen(os.open(path + '.part', os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'wb') as f:
        f.write(lzma.compress(result.stdout))
    os.replace(path + '.part', path)
    return path
