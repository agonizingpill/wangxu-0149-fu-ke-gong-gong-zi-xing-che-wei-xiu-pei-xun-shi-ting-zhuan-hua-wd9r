"""集合场次、同人多张同场邀请和签到，并按人对账邀请阅读状态。

同一柜台给每人发了两张同场邀请。统计若按邀请行计数，会把"有人读了第二张、
但阅读时刻越过登记时限"的人也算成未读；回访单必须按人去重，并只承认在阅读
登记时限内的阅读，得到与实际人数相符的未读人数。
"""
import json

from runtime.errors import BusinessError
from runtime.records import expect, pick, read, require, rows


SESSION_FIELDS = ('read_deadline', 'starts', 'assembly')
INVITE_FIELDS = ('session', 'recipient', 'copy_no', 'read_at', 'source')
CHECKIN_FIELDS = ('session', 'recipient', 'checkin_at', 'note', 'state')


def _remember(conn, table, code, role, action):
    item = require(conn, table, code)
    snapshot = json.dumps(item, ensure_ascii=False, sort_keys=True)
    conn.execute(
        f"INSERT INTO {table}_revisions(code, revision, actor_role, action, snapshot) VALUES (?,?,?,?,?)",
        (code, item['revision'], role, action, snapshot),
    )
    return item


def session_values(body):
    return {
        'read_deadline': read(body, 'read_deadline', 'int:0:1000000'),
        'starts': read(body, 'starts', 'int:0:1000000'),
        'assembly': read(body, 'assembly', 'text'),
    }


def register_session(conn, body, role):
    code = read(body, 'code', 'code')
    expect(body, ('code', *SESSION_FIELDS))
    if pick(conn, 'trial_sessions', code):
        raise BusinessError('Existing code has its own revision history', code='duplicate_code')
    values = session_values(body)
    if values['read_deadline'] >= values['starts']:
        raise BusinessError('Read deadline must fall before the session starts')
    conn.execute(
        'INSERT INTO trial_sessions(code, read_deadline, starts, assembly) VALUES (?, ?, ?, ?)',
        (code, *(values[name] for name in SESSION_FIELDS)),
    )
    return _remember(conn, 'trial_sessions', code, role, 'registered')


def revise_session(conn, body, role):
    code = read(body, 'code', 'code')
    expect(body, ('code', 'if_revision', *SESSION_FIELDS))
    previous = require(conn, 'trial_sessions', code, live=True)
    expected = read(body, 'if_revision', 'int:1:1000000000')
    if expected != previous['revision']:
        raise BusinessError('Revision moved, refresh before changing this record', code='stale_revision')
    values = session_values({**previous, **body})
    if values['read_deadline'] >= values['starts']:
        raise BusinessError('Read deadline must fall before the session starts')
    if all(previous[name] == values[name] for name in SESSION_FIELDS):
        return previous
    conn.execute(
        'UPDATE trial_sessions SET read_deadline=?, starts=?, assembly=?, revision=revision+1 WHERE code=?',
        (*(values[name] for name in SESSION_FIELDS), code),
    )
    return _remember(conn, 'trial_sessions', code, role, 'revised')


def withdraw_session(conn, body, role):
    code = read(body, 'code', 'code')
    expect(body, ('code', 'if_revision'))
    previous = require(conn, 'trial_sessions', code, live=True)
    if read(body, 'if_revision', 'int:1:1000000000') != previous['revision']:
        raise BusinessError('Revision moved, refresh before changing this record', code='stale_revision')
    conn.execute('UPDATE trial_sessions SET withdrawn=1, revision=revision+1 WHERE code=?', (code,))
    return _remember(conn, 'trial_sessions', code, role, 'withdrawn')


def current_session(conn, body, role):
    return require(conn, 'trial_sessions', read(body, 'code', 'code'))


def revisions_session(conn, body, role):
    item = current_session(conn, body, role)
    records = rows(conn, """SELECT revision, actor_role, action, recorded_at, snapshot
        FROM trial_sessions_revisions WHERE code=? ORDER BY revision DESC""", (item['code'],))
    for row in records:
        row['snapshot'] = json.loads(row['snapshot'])
    return {'code': item['code'], 'revisions': records}


def browse_sessions(conn, body, role):
    limit = read(body, 'limit', 'int:1:100', default=30)
    cursor = read(body, 'after', 'code', default=None)
    expect(body, ('limit', 'after'))
    where, values = 'withdrawn=0', []
    if cursor is not None:
        where += ' AND code > ?'
        values.append(cursor)
    matches = rows(conn, f'SELECT * FROM trial_sessions WHERE {where} ORDER BY code LIMIT ?', (*values, limit + 1))
    return {'items': matches[:limit], 'next': matches[limit - 1]['code'] if len(matches) > limit else None}


def invite_values(conn, body):
    values = {
        'session': read(body, 'session', 'code'),
        'recipient': read(body, 'recipient', 'code'),
        'copy_no': read(body, 'copy_no', 'int:1:10'),
        'read_at': read(body, 'read_at', 'int:0:1000000'),
        'source': read(body, 'source', 'text'),
    }
    require(conn, 'trial_sessions', values['session'], live=True)
    return values


def register_invite(conn, body, role):
    code = read(body, 'code', 'code')
    expect(body, ('code', *INVITE_FIELDS))
    if pick(conn, 'session_invites', code):
        raise BusinessError('Existing code has its own revision history', code='duplicate_code')
    values = invite_values(conn, body)
    conn.execute(
        'INSERT INTO session_invites(code, session, recipient, copy_no, read_at, source) VALUES (?, ?, ?, ?, ?, ?)',
        (code, *(values[name] for name in INVITE_FIELDS)),
    )
    return _remember(conn, 'session_invites', code, role, 'registered')


def revise_invite(conn, body, role):
    code = read(body, 'code', 'code')
    expect(body, ('code', 'if_revision', *INVITE_FIELDS))
    previous = require(conn, 'session_invites', code, live=True)
    if read(body, 'if_revision', 'int:1:1000000000') != previous['revision']:
        raise BusinessError('Revision moved, refresh before changing this record', code='stale_revision')
    values = invite_values(conn, {**previous, **body})
    if all(previous[name] == values[name] for name in INVITE_FIELDS):
        return previous
    conn.execute(
        'UPDATE session_invites SET session=?, recipient=?, copy_no=?, read_at=?, source=?, revision=revision+1 WHERE code=?',
        (*(values[name] for name in INVITE_FIELDS), code),
    )
    return _remember(conn, 'session_invites', code, role, 'revised')


def withdraw_invite(conn, body, role):
    code = read(body, 'code', 'code')
    expect(body, ('code', 'if_revision'))
    previous = require(conn, 'session_invites', code, live=True)
    if read(body, 'if_revision', 'int:1:1000000000') != previous['revision']:
        raise BusinessError('Revision moved, refresh before changing this record', code='stale_revision')
    conn.execute('UPDATE session_invites SET withdrawn=1, revision=revision+1 WHERE code=?', (code,))
    return _remember(conn, 'session_invites', code, role, 'withdrawn')


def current_invite(conn, body, role):
    return require(conn, 'session_invites', read(body, 'code', 'code'))


def revisions_invite(conn, body, role):
    item = current_invite(conn, body, role)
    records = rows(conn, """SELECT revision, actor_role, action, recorded_at, snapshot
        FROM session_invites_revisions WHERE code=? ORDER BY revision DESC""", (item['code'],))
    for row in records:
        row['snapshot'] = json.loads(row['snapshot'])
    return {'code': item['code'], 'revisions': records}


def browse_invites(conn, body, role):
    limit = read(body, 'limit', 'int:1:100', default=30)
    cursor = read(body, 'after', 'code', default=None)
    where = ['withdrawn=0']
    values = []
    if cursor is not None:
        where.append('code > ?')
        values.append(cursor)
    if 'session' in body:
        where.append('session=?')
        values.append(read(body, 'session', 'code'))
    if 'recipient' in body:
        where.append('recipient=?')
        values.append(read(body, 'recipient', 'code'))
    expect(body, ('limit', 'after', 'session', 'recipient'))
    where_sql = ' AND '.join(where)
    matches = rows(conn, f'SELECT * FROM session_invites WHERE {where_sql} ORDER BY code LIMIT ?', (*values, limit + 1))
    return {'items': matches[:limit], 'next': matches[limit - 1]['code'] if len(matches) > limit else None}


def checkin_values(conn, body):
    values = {
        'session': read(body, 'session', 'code'),
        'recipient': read(body, 'recipient', 'code'),
        'checkin_at': read(body, 'checkin_at', 'int:0:1000000'),
        'note': read(body, 'note', 'text'),
        'state': read(body, 'state', 'choice:checked_in:withdrawn'),
    }
    require(conn, 'trial_sessions', values['session'], live=True)
    return values


def register_checkin(conn, body, role):
    code = read(body, 'code', 'code')
    expect(body, ('code', *CHECKIN_FIELDS))
    if pick(conn, 'session_checkins', code):
        raise BusinessError('Existing code has its own revision history', code='duplicate_code')
    values = checkin_values(conn, body)
    conn.execute(
        'INSERT INTO session_checkins(code, session, recipient, checkin_at, note, state) VALUES (?, ?, ?, ?, ?, ?)',
        (code, *(values[name] for name in CHECKIN_FIELDS)),
    )
    return _remember(conn, 'session_checkins', code, role, 'registered')


def revise_checkin(conn, body, role):
    code = read(body, 'code', 'code')
    expect(body, ('code', 'if_revision', *CHECKIN_FIELDS))
    previous = require(conn, 'session_checkins', code, live=True)
    if read(body, 'if_revision', 'int:1:1000000000') != previous['revision']:
        raise BusinessError('Revision moved, refresh before changing this record', code='stale_revision')
    values = checkin_values(conn, {**previous, **body})
    if all(previous[name] == values[name] for name in CHECKIN_FIELDS):
        return previous
    conn.execute(
        'UPDATE session_checkins SET session=?, recipient=?, checkin_at=?, note=?, state=?, revision=revision+1 WHERE code=?',
        (*(values[name] for name in CHECKIN_FIELDS), code),
    )
    return _remember(conn, 'session_checkins', code, role, 'revised')


def withdraw_checkin(conn, body, role):
    code = read(body, 'code', 'code')
    expect(body, ('code', 'if_revision'))
    previous = require(conn, 'session_checkins', code, live=True)
    if read(body, 'if_revision', 'int:1:1000000000') != previous['revision']:
        raise BusinessError('Revision moved, refresh before changing this record', code='stale_revision')
    conn.execute('UPDATE session_checkins SET withdrawn=1, revision=revision+1 WHERE code=?', (code,))
    return _remember(conn, 'session_checkins', code, role, 'withdrawn')


def current_checkin(conn, body, role):
    return require(conn, 'session_checkins', read(body, 'code', 'code'))


def revisions_checkin(conn, body, role):
    item = current_checkin(conn, body, role)
    records = rows(conn, """SELECT revision, actor_role, action, recorded_at, snapshot
        FROM session_checkins_revisions WHERE code=? ORDER BY revision DESC""", (item['code'],))
    for row in records:
        row['snapshot'] = json.loads(row['snapshot'])
    return {'code': item['code'], 'revisions': records}


def browse_checkins(conn, body, role):
    limit = read(body, 'limit', 'int:1:100', default=30)
    cursor = read(body, 'after', 'code', default=None)
    where = ['withdrawn=0']
    values = []
    if cursor is not None:
        where.append('code > ?')
        values.append(cursor)
    if 'session' in body:
        where.append('session=?')
        values.append(read(body, 'session', 'code'))
    if 'recipient' in body:
        where.append('recipient=?')
        values.append(read(body, 'recipient', 'code'))
    expect(body, ('limit', 'after', 'session', 'recipient'))
    where_sql = ' AND '.join(where)
    matches = rows(conn, f'SELECT * FROM session_checkins WHERE {where_sql} ORDER BY code LIMIT ?', (*values, limit + 1))
    return {'items': matches[:limit], 'next': matches[limit - 1]['code'] if len(matches) > limit else None}


def reconcile(conn, session_code, *, at=None):
    """按人对账一场邀请的阅读与签到，返回与实际人数相符的未读名单。"""
    session = require(conn, 'trial_sessions', session_code, live=True)
    deadline = session['read_deadline']
    moment = session['starts'] if at is None else at
    invites = rows(conn, """SELECT * FROM session_invites
        WHERE session=? AND withdrawn=0 ORDER BY recipient, copy_no""", (session_code,))
    read_by = {}
    late_read_by = {}
    unread_rows = 0
    late_read_rows = 0
    recipients = set()
    for invite in invites:
        recipients.add(invite['recipient'])
        if invite['read_at'] == 0:
            # 真正没读的邀请行，按行朴素统计逐行累计。
            unread_rows += 1
            continue
        if invite['read_at'] <= deadline:
            read_by.setdefault(invite['recipient'], invite['read_at'])
        else:
            # 越过阅读登记时限的阅读不进入时限内分母，单列迟读；
            # 但这个人确实读过集合说明，按人对账时不能再算未读。
            late_read_rows += 1
            late_read_by.setdefault(invite['recipient'], invite['read_at'])
    actual_read = set(read_by) | set(late_read_by)
    unread = sorted(recipients - actual_read)
    checkins = {
        row['recipient']: row
        for row in rows(conn, """SELECT * FROM session_checkins
            WHERE session=? AND withdrawn=0 AND state='checked_in' AND checkin_at<=?""", (session_code, moment))
    }
    unread_without_checkin = [person for person in unread if person not in checkins]
    return {
        'session': session_code,
        'at': moment,
        'read_deadline': deadline,
        'recipients': len(recipients),
        'invite_rows': len(invites),
        'stale_unread_rows': unread_rows,
        'late_read_rows': late_read_rows,
        'read_people': len(read_by),
        'late_read_people': len(late_read_by),
        'unread_people': len(unread),
        'unread': unread,
        'unread_without_checkin': unread_without_checkin,
        'checkins': sorted(checkins),
    }


def read_stats(conn, body, role):
    """阅读统计：同时暴露按行的朴素未读数与按人对账后的实际未读数。"""
    session_code = read(body, 'session', 'code')
    at = read(body, 'at', 'int:0:1000000')
    report = reconcile(conn, session_code, at=at)
    return {
        'status': 'reconciled',
        'session': report['session'],
        'at': report['at'],
        'read_deadline': report['read_deadline'],
        'recipients': report['recipients'],
        'invite_rows': report['invite_rows'],
        'stale_unread_rows': report['stale_unread_rows'],
        'late_read_rows': report['late_read_rows'],
        'read_people': report['read_people'],
        'late_read_people': report['late_read_people'],
        'unread_people': report['unread_people'],
        'unread': report['unread'],
        'unread_without_checkin': report['unread_without_checkin'],
    }
