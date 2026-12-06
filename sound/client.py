"""HTTP handoff from the sound service to the podium (floor) service.

The two databases stay independent; every business fact the sound service
uses (pair membership, registered first turns, formal original bells) is
read through this client.  Transport failures and floor 5xx are reported as
``SoundHandoffUnavailable`` so the caller can leave the request pending and
answer 202 instead of guessing the ordering.  Deterministic floor error
responses (4xx) are re-raised as the matching :class:`Problem`.
"""
import json
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

from service import Problem


class SoundHandoffUnavailable(Exception):
    """The floor could not be reached or returned an uncertain response."""


class FloorBellClient:
    def __init__(self, base_url, timeout=10):
        self.base_url = base_url.rstrip('/')
        self.timeout = timeout
        self.opener = build_opener(ProxyHandler({}))

    def _request(self, path, body=None):
        data = json.dumps(body).encode('utf-8') if body is not None else None
        request = Request(
            self.base_url + path, data=data, method='POST' if body is not None else 'GET',
            headers={'Content-Type': 'application/json'},
        )
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                payload = json.load(response)
        except HTTPError as error:
            try:
                with error:
                    if error.code >= 500:
                        raise SoundHandoffUnavailable(
                            f'Floor returned {error.code}'
                        ) from error
                    payload = json.load(error)
            except (ValueError, OSError, HTTPException) as malformed:
                raise SoundHandoffUnavailable('Invalid floor error response') from malformed
            if not isinstance(payload, dict) or not isinstance(payload.get('error'), str):
                raise SoundHandoffUnavailable('Missing floor error code')
            raise Problem(error.code, payload['error'], payload.get('message')) from error
        except (OSError, ValueError, HTTPException) as error:
            raise SoundHandoffUnavailable('Could not reach the floor service') from error
        if not isinstance(payload, dict):
            raise SoundHandoffUnavailable('Expected a floor JSON object')
        return payload

    def get_pair(self, pair_id):
        return self._request('/bell-pairs?' + urlencode({'pair_id': pair_id}))

    def list_pairs(self):
        return self._request('/bell-pairs')

    def register_pair(self, pair_id, left_meet_id, right_meet_id):
        return self._request('/bell-pairs', {
            'pair_id': pair_id,
            'left_meet_id': left_meet_id,
            'right_meet_id': right_meet_id,
        })

    def list_bells(self, meet_id):
        payload = self._request('/bells?' + urlencode({'meet_id': meet_id}))
        events = payload.get('events')
        if not isinstance(events, list):
            raise SoundHandoffUnavailable('Floor bell feed shape is invalid')
        return events
