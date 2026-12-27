import os
import sys
import tempfile
import uuid

# Configure the app before importing it so the test database and camp clock are predictable.
test_db = os.path.join(tempfile.gettempdir(), 'musiccampscheduler-test-%s.db' % uuid.uuid4().hex)
os.environ.setdefault('DATABASE_URL', 'sqlite:///' + test_db.replace('\\', '/'))
os.environ.setdefault('Instruments', 'Conductor,Flute,Clarinet')
os.environ.setdefault('AdminUUID', '00000000-0000-0000-0000-000000000001')
os.environ.setdefault('StartTime', '2026-12-28 18:00')
os.environ.setdefault('EndTime', '2026-12-31 18:00')
os.environ.setdefault('Debug', '0')
os.environ.setdefault('Name', 'Test Camp')
os.environ.setdefault('MaximumLevel', '10')
os.environ.setdefault('SecretKey', 'test-secret')
os.environ.setdefault('SupportEmailAddress', 'test@example.com')
os.environ.setdefault('Favicon_URL', '')
os.environ.setdefault('Website_URL', 'http://localhost')
os.environ.setdefault('DailyGroupRequestLimit', '1')
os.environ.setdefault('GroupRequestPlayerLimit', '100')
os.environ.setdefault('BonusGroupRequests', '0')
os.environ.setdefault('MusicLibrarySheetKey', '')
os.environ.setdefault('MusicLibraryWorksheetID', '')
os.environ.setdefault('SMTP_Server', 'localhost')
os.environ.setdefault('SMTP_User', 'test@example.com')
os.environ.setdefault('SMTP_Password', 'secret')
os.environ.setdefault('SMTP_EMAIL_FROM', 'test@example.com')

# The app's models use PostgreSQL UUID columns. Teach SQLite how to render them for tests.
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.ext.compiler import compiles


@compiles(UUID, 'sqlite')
def compile_uuid_sqlite(element, compiler, **kw):
    return 'CHAR(36)'


webapp_path = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'webapp'))
if webapp_path not in sys.path:
    sys.path.insert(0, webapp_path)

import pytest


@pytest.fixture()
def app_module():
    from app import app
    app.config['TESTING'] = True
    return app
