"""Pair bell resolution and the one-ring / two-rings decision.

The rule from BELL_PAIRS.md:

* A request always names one original formal bell (global floor position)
  belonging to the pair member's registered first turn.
* When the other hall's first-round formal bell already exists, has the
  same ``finished_at`` second and is not yet covered by any persisted sounding,
  the two bells are sounded once together: the new ``ring`` receipt lists
  both original bell numbers in ascending position order.
* If the sibling bell is missing (its round has not formally finished), the
  seconds differ, or the sibling is already covered by an earlier sounding,
  the requested bell is sounded on its own.  The last case is exactly
  "the other round finishes only after the first actual sound, even at the
  same wall second -> ring again".
* A bell already covered always reclaims the stable receipt of the ring
  that covers it, regardless of which request id is used.
"""
from service import Problem
from sound.repository import SoundRepository


def resolve_ring_facts(client, pair_id, meet_id, position):
    """Read pair and bell facts over HTTP and validate the request.

    Returns ``(target_event, sibling_first_event_or_None)``.
    Raises :class:`Problem` for deterministic 400/404/409 conditions and
    lets :class:`SoundHandoffUnavailable` propagate for 202 handling.
    """
    pair = client.get_pair(pair_id)
    try:
        left_id = pair['left_meet_id']
        right_id = pair['right_meet_id']
        left_turn_id = pair['left_turn_id']
        right_turn_id = pair['right_turn_id']
    except (KeyError, TypeError) as error:
        from sound.client import SoundHandoffUnavailable
        raise SoundHandoffUnavailable('Malformed bell-pair receipt from floor') from error

    if meet_id == left_id:
        own_id, sibling_id = left_id, right_id
        own_turn_id, sibling_turn_id = left_turn_id, right_turn_id
    elif meet_id == right_id:
        own_id, sibling_id = right_id, left_id
        own_turn_id, sibling_turn_id = right_turn_id, left_turn_id
    else:
        raise Problem(
            409, 'pair_qualification_conflict',
            f'Meet {meet_id!r} is not a member of pair {pair_id!r}',
        )

    own_events = client.list_bells(own_id)
    sibling_events = client.list_bells(sibling_id)

    target = next((event for event in own_events if event.get('position') == position), None)
    if target is not None:
        if target.get('turn_id') != own_turn_id:
            raise Problem(
                409, 'non_trial_turn',
                f'Bell position {position} belongs to {target.get("turn_id")!r}, '
                f'not the registered first turn {own_turn_id!r}',
            )
        sibling = next(
            (event for event in sibling_events if event.get('turn_id') == sibling_turn_id),
            None,
        )
        return target, sibling

    cross_field = next(
        (event for event in sibling_events if event.get('position') == position), None
    )
    if cross_field is not None:
        raise Problem(
            409, 'bell_meet_conflict',
            f'Bell position {position} belongs to the other meet {sibling_id!r} '
            'of this pair, not the supplied meet',
        )
    raise Problem(404, 'unknown_bell', f'No formal bell with position {position}')


def _bell_ref(event):
    return {
        'meet_id': event['meet_id'],
        'turn_id': event['turn_id'],
        'position': int(event['position']),
        'finished_at': int(event['finished_at']),
    }


def complete_ring(connection, request_id, pair_id, meet_id, position, target, sibling):
    """Create or reclaim the sounding inside one write transaction.

    The caller has already performed the HTTP reads; all coverage decisions
    and inserts here are serialized by ``BEGIN IMMEDIATE``.
    """
    repository = SoundRepository(connection)

    existing_request = repository.get_request(request_id)
    if existing_request is not None and existing_request.status == 'succeeded' \
            and existing_request.ring_id is not None:
        return repository.receipt(existing_request.ring_id)

    covered = repository.get_coverage(position)
    if covered is not None:
        # Another request (possibly with a different request_id) already
        # sounded a ring that covers this original bell.
        repository.bind_success(request_id, pair_id, meet_id, position, covered.ring_id)
        return repository.receipt(covered.ring_id)

    members = [_bell_ref(target)]
    if sibling is not None:
        sibling_position = int(sibling['position'])
        same_second = int(sibling['finished_at']) == int(target['finished_at'])
        sibling_uncovered = repository.get_coverage(sibling_position) is None
        if same_second and sibling_uncovered:
            members.append(_bell_ref(sibling))

    members.sort(key=lambda bell: bell['position'])
    finished_at = int(target['finished_at'])

    ring_id = repository.create_ring(pair_id, finished_at)
    for bell in members:
        repository.add_covered_bell(
            ring_id, bell['position'], bell['meet_id'], bell['turn_id'], bell['finished_at'],
        )
    repository.bind_success(request_id, pair_id, meet_id, position, ring_id)
    return repository.receipt(ring_id)
