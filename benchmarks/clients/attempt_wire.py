"""Supervise one unprivileged Submission pipe. No authorization defaults or outbound transport."""
import re


def require(ok):
    if not ok:
        raise ValueError('invalid Submission exchange')


def payload(reader, length, maximum):
    require(0 < length <= maximum)
    raw = reader.read(length)
    require(len(raw) == length)
    return raw


def serve(reader, writer, *, requests, max_tokens, task, authorize, exchange):
    """Process bounded blocking pipes until EOF. The caller owns timeout and teardown.

    authorize(seq, request, model, action, name, arguments) must return a bool.
    For the initial open grant the three request fields are zero and arguments
    are the registered task. exchange(body) returns settled native bytes only.
    Return (model replies, allowed actions, denied actions), never a verdict.
    """
    require(type(requests) is int and 1 <= requests <= 70 and type(max_tokens) is int
            and 1 <= max_tokens <= 393216 and type(task) is bytes and 0 < len(task) <= 16384)
    seq = posts = allowed = denied = last = 0
    opened = False
    model_id = 0
    batch = set()
    while line := reader.readline(160):
        seq += 1
        require(seq <= 1+requests*9 and re.fullmatch(rb'[1-9][0-9]* (open|model|approve)( [1-9][0-9]*)+\n', line))
        number, kind, *fields = line[:-1].split(b' ')
        require(int(number) == seq)
        values = list(map(int, fields))
        if seq == 1:
            require(kind == b'open' and values == [requests, max_tokens, len(task)]
                    and payload(reader, len(task), 16384) == task)
            opened = authorize(seq, 0, 0, 0, b'open', task)
            require(type(opened) is bool)
            response = b'yes\n' if opened else b'no\n'
        elif kind == b'model':
            require(opened and len(values) == 1 and posts < requests)
            body = payload(reader, values[0], 262144)
            reply = exchange(body)
            require(type(reply) is bytes and 0 < len(reply) <= 1048576 and b'\0' not in reply)
            posts += 1
            model_id = 0
            batch.clear()
            response = b'model %d\n' % len(reply) + reply
        else:
            require(opened and kind == b'approve' and posts and len(values) == 5)
            request, model, action, name_size, size = values
            require(last < request <= requests*9 and model < request and action <= 8
                    and action not in batch and name_size+size <= 65536)
            require(model == model_id if batch else model > last)
            model_id = model
            name = payload(reader, name_size, 65536)
            args = payload(reader, size, 65536)
            vote = authorize(seq, request, model, action, name, args)
            require(type(vote) is bool)
            response = b'yes\n' if vote else b'no\n'
            allowed += int(vote)
            denied += int(not vote)
            last = request
            batch.add(action)
        packet = number + b' ' + response
        require(writer.write(packet) == len(packet))
        writer.flush()
    require(seq > 0)
    return posts, allowed, denied
