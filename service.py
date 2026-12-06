import json
import sqlite3
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlsplit


class Problem(Exception):
    def __init__(self, status, code, message=None):
        self.status = status
        self.code = code
        super().__init__(message or code.replace('_', ' '))


def nonempty_text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise Problem(400, 'invalid_field', f'{field} must be nonempty text')
    return value


def natural_number(value, field, *, query=False):
    if query and isinstance(value, str) and value.isascii() and value.isdecimal():
        try:
            value = int(value)
        except ValueError:
            raise Problem(400, 'invalid_field', f'{field} is out of range') from None
    if type(value) is not int or value < 0:
        raise Problem(400, 'invalid_field', f'{field} must be a nonnegative integer')
    return value


class Database:
    def __init__(self, path):
        self.path = path

    @contextmanager
    def transaction(self, *, write=False):
        connection = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute('PRAGMA foreign_keys = ON')
            connection.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()


class JsonHandler(BaseHTTPRequestHandler):
    routes = {}
    text_fields = frozenset({'meet_id', 'turn_id', 'appeal_id', 'consumer_id', 'reason'})
    natural_fields = frozenset({'version', 'at', 'position', 'after'})

    def log_message(self, format, *args):
        pass

    def do_GET(self):
        self.handle_request()

    def do_POST(self):
        self.handle_request()

    def handle_request(self):
        try:
            target = urlsplit(self.path)
            route = self.routes.get((self.command, target.path))
            if route is None:
                raise Problem(404, 'unknown_endpoint')
            name, required, optional = route
            arguments = self.read_arguments(target.query)
            if not set(required) <= arguments.keys() <= set(required) | set(optional):
                raise Problem(400, 'invalid_fields', 'Request fields do not match this endpoint')
            for field in arguments.keys() & self.text_fields:
                arguments[field] = nonempty_text(arguments[field], field)
            for field in arguments.keys() & self.natural_fields:
                arguments[field] = natural_number(arguments[field], field, query=self.command == 'GET')
            status, result = getattr(self, name)(**arguments)
        except Problem as error:
            status = error.status
            result = {'error': error.code, 'message': str(error)}
        self.write_json(status, result)

    def read_arguments(self, query):
        if self.command == 'GET':
            try:
                values = parse_qs(query, keep_blank_values=True, strict_parsing=True, max_num_fields=32)
            except ValueError:
                raise Problem(400, 'invalid_query') from None
            if any(len(items) != 1 for items in values.values()):
                raise Problem(400, 'repeated_query_field')
            return {field: items[0] for field, items in values.items()}
        if query:
            raise Problem(400, 'unexpected_query')
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 1_048_576:
                raise ValueError
            fields = json.loads(self.rfile.read(length))
        except ValueError:
            raise Problem(400, 'invalid_json') from None
        if not isinstance(fields, dict):
            raise Problem(400, 'invalid_json', 'Expected a JSON object')
        return fields

    def write_json(self, status, result):
        body = json.dumps(result).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)
