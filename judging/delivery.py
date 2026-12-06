import json
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

from judging.repository import JudgingRepository
from service import Problem


class DeliveryUnavailable(Exception):
    pass


class LectureClient:
    def __init__(self, base_url, timeout=5):
        self.base_url = base_url.rstrip('/')
        self.timeout = timeout
        self.opener = build_opener(ProxyHandler({}))

    def request(self, path, body=None):
        data = json.dumps(body).encode('utf-8') if body is not None else None
        request = Request(self.base_url + path, data=data, headers={'Content-Type': 'application/json'})
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                payload = json.load(response)
        except HTTPError as error:
            try:
                with error:
                    if error.code >= 500:
                        raise DeliveryUnavailable(f'Lecture returned {error.code}') from error
                    payload = json.load(error)
            except (ValueError, OSError, HTTPException) as malformed:
                raise DeliveryUnavailable('Invalid lecture error response') from malformed
            if not isinstance(payload, dict) or not isinstance(payload.get('error'), str):
                raise DeliveryUnavailable('Missing lecture error code') from error
            raise Problem(error.code, payload['error'], payload.get('message')) from error
        except (OSError, ValueError, HTTPException) as error:
            raise DeliveryUnavailable('Could not confirm lecture delivery') from error
        if not isinstance(payload, dict):
            raise DeliveryUnavailable('Expected a lecture receipt object')
        return payload

    def read_turn_facts(self, meet_id, turn_id):
        query = urlencode({'meet_id': meet_id, 'turn_id': turn_id})
        return self.request('/internal/turn?' + query)

    def send_admission(self, record):
        return self.request('/internal/admissions', record.identity())

    def send_ruling(self, record, at):
        body = {**record.identity(), 'kind': record.ruling_kind, 'at': at}
        if record.ruling_kind == 'grant':
            body['seconds'] = record.ruling_seconds
        return self.request('/internal/rulings', body)


def matching_receipt(receipt, expected):
    return all(field in receipt and type(receipt[field]) is type(value) and receipt[field] == value
               for field, value in expected.items())


def current_record(database, record):
    with database.transaction() as connection:
        return JudgingRepository(connection).require_appeal(**record.identity())


def deliver_admission(database, client, record):
    if record.status != 'pending':
        return record
    try:
        facts = client.read_turn_facts(record.meet_id, record.turn_id)
        if facts.get('appeal_id') != record.appeal_id:
            if facts.get('phase') == 'finished':
                raise Problem(409, 'turn_finished')
            if facts.get('phase') == 'not_started':
                raise Problem(409, 'turn_not_open')
        confirmation = client.send_admission(record)
    except DeliveryUnavailable:
        return current_record(database, record)
    except Problem as error:
        if error.code not in {'unknown_meet', 'unknown_turn', 'turn_finished', 'turn_not_open', 'turn_appeal_exists'}:
            raise
        with database.transaction(write=True) as connection:
            repository = JudgingRepository(connection)
            repository.reject_admission(record.appeal_id, error.status, error.code)
            return repository.get_appeal(record.appeal_id)
    if not matching_receipt(confirmation, {**record.identity(), 'registered': True}):
        return current_record(database, record)
    with database.transaction(write=True) as connection:
        return JudgingRepository(connection).mark_fact_delivered(record.appeal_id, 'admission')


def deliver_ruling(database, client, record, at):
    try:
        confirmation = client.send_ruling(record, at)
    except DeliveryUnavailable:
        return current_record(database, record)
    expected = {**record.identity(), 'kind': record.ruling_kind, 'seconds': record.ruling_seconds}
    if not matching_receipt(confirmation, expected) or type(confirmation.get('applied_at')) is not int:
        return current_record(database, record)
    with database.transaction(write=True) as connection:
        return JudgingRepository(connection).mark_fact_delivered(record.appeal_id, 'ruling')


def retry_pending_deliveries(database, client, meet_id, turn_id, appeal_id, at):
    with database.transaction() as connection:
        repository = JudgingRepository(connection)
        record = repository.require_appeal(meet_id, turn_id, appeal_id)
        pending = repository.list_pending_facts(record)
    if 'admission' in pending:
        return deliver_admission(database, client, record)
    if 'ruling' in pending:
        return deliver_ruling(database, client, record, at)
    return record
