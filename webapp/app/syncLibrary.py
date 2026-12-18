import gspread
from pathlib import Path
from sqlalchemy import inspect, func
from .DBSetup import *
from .config import *


def get_column_names(model):
    # Retrieve mapped attribute names (not DB column names) from an SQLAlchemy model
    return [attr.key for attr in inspect(model).mapper.column_attrs]


def normalise_header(name):
    # Case-insensitive, ignores stray leading/trailing whitespace
    return str(name).strip().lower()


def updateRecord(record, data_dict):
    for key, value in data_dict.items():
        if value != '':
            setattr(record, key, value)


def syncLibrary(google_sheet_id, google_worksheet_id, google_account_key_name, session):

    log('SYNCLIBRARY: Connecting to MusicLibrary google sheet')
    # Authenticate with Google Sheets using the service account key
    google_account_key_path = Path(__file__).with_name(google_account_key_name)
    gc = gspread.service_account(filename=google_account_key_path)

    # Open the Google Sheet by key
    sh = gc.open_by_key(google_sheet_id)

    # Select the worksheet
    worksheet = sh.get_worksheet_by_id(google_worksheet_id)

    log('SYNCLIBRARY: Connected to MusicLibrary google sheet')

    # Retrieve data from the Google Sheet, normalising header names once
    google_sheet_data = [
        {normalise_header(k): v for k, v in row.items()}
        for row in worksheet.get_all_records()
    ]

    # Retrieve attribute names from the SQLAlchemy model
    model_column_names = get_column_names(music)

    log('SYNCLIBRARY: Importing records from google sheet to database')
    # Update SQLAlchemy table based on Google Sheet data
    for google_sheet_row in google_sheet_data:
        # Model attribute name (original casing) -> value from sheet (looked up case-insensitively)
        data_dict = {
            col: google_sheet_row.get(normalise_header(col), None)
            for col in model_column_names
        }

        # Check if an existing record with the same primary key exists
        if isinstance(data_dict['musicid'], int):
            existing_record = session.query(music).filter_by(musicid=data_dict['musicid']).first()
            if existing_record:
                updateRecord(existing_record, data_dict)
            else:
                new_record = music()
                updateRecord(new_record, data_dict)
                session.add(new_record)
        else:
            new_record = music()
            max_id = session.query(func.max(music.musicid)).scalar() or 0
            data_dict['musicid'] = max_id + 1
            updateRecord(new_record, data_dict)
            session.add(new_record)

    session.commit()

    log('SYNCLIBRARY: Exporting database to google sheet')

    musics_data = session.query(music).order_by(music.musicid).all()

    # Clear existing data in the sheet
    worksheet.clear()

    # Write headers to the sheet (model attribute names)
    headers = get_column_names(music)
    worksheet.append_row(headers)

    rows_data = [[getattr(music_row, column) for column in headers] for music_row in musics_data]
    worksheet.append_rows(rows_data)