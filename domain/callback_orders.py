"""集合地点变更后的回访单：按人对账未读数，并把唯一一通电话拨给仍需提醒的人。

回访单上的未读人数以按人对账后的实际人数为准，而不是按邀请行累加的朴素未读
数。候选人只从未读且未签到的人里选；拨号前再次读取当前签到，原定的人已到场就
把电话让给仍需提醒的人。一通电话只派一次，拨号结果按本场单号可查。
"""
import json

from runtime.errors import BusinessError
from runtime.records import expect, pick, read, require, rows
from domain.session_invites import reconcile


TABLE = 'callback_orders'

# 拨号优先级：马上关机的夜班骑友最紧急（窗口最短），其次是能把新地点捎给更多
# 没领邀请同行者的领骑人，最后按对象编码取稳定次序。
CANDIDATE_SORT = ('urgent DESC', 'relay_size DESC', 'recipient')


def candidate_rows(body):
    """校验开单时登记的未读且未签到者情况。"""
    raw = body.get('candidates')
    if not isinstance(raw, list) or not raw:
        raise BusinessError('At least one unread, not-checked-in candidate is required', 400, code='invalid_field')
    candidates = []
    seen = set()
    for item in raw:
        expect(item, ('recipient', 'urgent', 'relay_size'))
        recipient = read(item, 'recipient', 'code')
        urgent = read(item, 'urgent', 'flag')
        relay_size = read(item, 'relay_size', 'int:0:100')
        if recipient in seen:
            raise BusinessError('Candidate recipient is listed twice', 400, code='invalid_field')
        seen.add(recipient)
        candidates.append({'recipient': recipient, 'urgent': urgent, 'relay_size': relay_size})
    return candidates


def open_order(conn, body, role):
    code = read(body, 'code', 'code')
    expect(body, ('code', 'session', 'at', 'candidates'))
    if pick(conn, TABLE, code):
        raise BusinessError('Existing code has its own revision history', code='duplicate_code')
    session_code = read(body, 'session', 'code')
    at = read(body, 'at', 'int:0:1000000')
    candidates = candidate_rows(body)
    report = reconcile(conn, session_code, at=at)
    if report['unread_people'] == 0:
        # 全员读过：单上应是零人，也无人待拨。
        raise BusinessError('Everybody read the assembly note; no follow-up order is needed', code='no_pending_contact')
    eligible = set(report['unread_without_checkin'])
    listed = {item['recipient'] for item in candidates}
    unknown = sorted(listed - eligible)
    if unknown:
        raise BusinessError(
            'Candidate is not among the unread, not-checked-in people: ' + ', '.join(unknown),
            code='candidate_not_pending',
        )
    missing = sorted(eligible - listed)
    if missing:
        raise BusinessError(
            'Every unread, not-checked-in person must be registered: ' + ', '.join(missing),
            code='candidate_not_registered',
        )
    conn.execute(
        """INSERT INTO callback_orders(code, session, recipients, invite_rows, stale_unread_rows,
               unread_people, pending_recipient, called_recipient, called_at, call_state)
           VALUES (?, ?, ?, ?, ?, ?, NULL, NULL, NULL, 'pending')""",
        (code, session_code, report['recipients'], report['invite_rows'],
         report['stale_unread_rows'], report['unread_people']),
    )
    for item in candidates:
        conn.execute(
            'INSERT INTO callback_order_candidates(order_code, recipient, urgent, relay_size) VALUES (?, ?, ?, ?)',
            (code, item['recipient'], item['urgent'], item['relay_size']),
        )
    pending = conn.execute(
        f"SELECT recipient FROM callback_order_candidates WHERE order_code=? ORDER BY {', '.join(CANDIDATE_SORT)} LIMIT 1",
        (code,),
    ).fetchone()['recipient']
    conn.execute(
        'UPDATE callback_orders SET pending_recipient=?, revision=revision+1 WHERE code=?',
        (pending, code),
    )
    item = _remember(conn, code, role, 'registered')
    return _public(conn, item)


def choose_recipient(conn, order, at):
    """拨号前实时重算：在仍未读且未签到者中按优先级选人。"""
    report = reconcile(conn, order['session'], at=at)
    eligible = report['unread_without_checkin']
    if not eligible:
        return None, report
    placeholders = ','.join('?' for _ in eligible)
    row = conn.execute(
        f"""SELECT recipient FROM callback_order_candidates
            WHERE order_code=? AND recipient IN ({placeholders})
            ORDER BY {', '.join(CANDIDATE_SORT)} LIMIT 1""",
        (order['code'], *eligible),
    ).fetchone()
    if row is None:
        return None, report
    return row['recipient'], report


def dial_order(conn, body, role):
    code = read(body, 'code', 'code')
    expect(body, ('code', 'at'))
    at = read(body, 'at', 'int:0:1000000')
    order = require(conn, TABLE, code, live=True)
    # 拿原单重试不重复派电话：已经拨过就原样返回实际拨给了谁。
    if order['call_state'] == 'called':
        return _public(conn, order)
    recipient, report = choose_recipient(conn, order, at)
    if recipient is None:
        # 晚到的签到让所有人都已到场：无人待拨，作为终态落库，单上不再有待拨人。
        conn.execute(
            "UPDATE callback_orders SET call_state='nobody_to_call', pending_recipient=NULL, revision=revision+1 WHERE code=?",
            (code,),
        )
        item = _remember(conn, code, role, 'called')
        return _public(conn, item)
    conn.execute(
        """UPDATE callback_orders SET called_recipient=?, called_at=?, call_state='called',
               pending_recipient=?, revision=revision+1 WHERE code=?""",
        (recipient, at, recipient, code),
    )
    _remember(conn, code, role, 'called')
    refreshed = require(conn, TABLE, code)
    return _public(conn, refreshed)


def withdraw_order(conn, body, role):
    code = read(body, 'code', 'code')
    expect(body, ('code', 'if_revision'))
    previous = require(conn, TABLE, code, live=True)
    if read(body, 'if_revision', 'int:1:1000000000') != previous['revision']:
        raise BusinessError('Revision moved, refresh before changing this record', code='stale_revision')
    conn.execute('UPDATE callback_orders SET withdrawn=1, revision=revision+1 WHERE code=?', (code,))
    return _remember(conn, code, role, 'withdrawn')


def _remember(conn, code, role, action):
    item = require(conn, TABLE, code)
    snapshot = json.dumps(item, ensure_ascii=False, sort_keys=True)
    conn.execute(
        "INSERT INTO callback_orders_revisions(code, revision, actor_role, action, snapshot) VALUES (?,?,?,?,?)",
        (code, item['revision'], role, action, snapshot),
    )
    return item


def _public(conn, order):
    candidates = rows(conn, """SELECT recipient, urgent, relay_size FROM callback_order_candidates
        WHERE order_code=? ORDER BY urgent DESC, relay_size DESC, recipient""", (order['code'],))
    result = dict(order)
    result['candidates'] = candidates
    return result


def current_order(conn, body, role):
    """按本场单号查到未读人数、待拨人和实际拨给了谁。"""
    order = require(conn, TABLE, read(body, 'code', 'code'))
    return _public(conn, order)


def revisions_order(conn, body, role):
    item = current_order(conn, body, role)
    records = rows(conn, """SELECT revision, actor_role, action, recorded_at, snapshot
        FROM callback_orders_revisions WHERE code=? ORDER BY revision DESC""", (item['code'],))
    for row in records:
        row['snapshot'] = json.loads(row['snapshot'])
    return {'code': item['code'], 'revisions': records}


def browse_orders(conn, body, role):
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
    expect(body, ('limit', 'after', 'session'))
    where_sql = ' AND '.join(where)
    matches = rows(conn, f'SELECT * FROM callback_orders WHERE {where_sql} ORDER BY code LIMIT ?', (*values, limit + 1))
    items = [_public(conn, item) for item in matches[:limit]]
    return {'items': items, 'next': matches[limit - 1]['code'] if len(matches) > limit else None}
