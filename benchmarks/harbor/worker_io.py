"""Framing and request association for the isolated Chat worker's JSONL protocol."""
import json
import select
import time


def read_packet(stream, deadline, limit=1048576):
    """Read through the newline under one deadline. Use the runner's 1 MiB wire bound."""
    # The worker waits for our answer between packets. A ready pipe may
    # contain only part of a line, so never wait on a blocking readline.
    line = bytearray()
    while not line.endswith(b'\n'):
        left = deadline - time.monotonic()
        if left <= 0 or not select.select([stream], [], [], left)[0]:
            raise TimeoutError('worker reply did not finish')
        part = stream.read1(limit + 1 - len(line))
        if not part or len(line) + len(part) > limit:
            raise ValueError('missing or oversized worker reply')
        line.extend(part)
    return json.loads(line)


def require_projection(proposal, result, request, action=1):
    """Each worker reply numbers its actions from one. JSON true and 1.0 are not IDs."""
    ids = (proposal['request'], proposal['action'], result['model_request'], result['request'], result['action'])
    if (proposal['kind'] != 'proposal_not_authorization' or result['kind'] != 'observation'
            or not all(type(value) is int for value in ids)
            or ids != (request, action, request, request + action, action)):
        raise ValueError('wrong projected proposal or observation')
