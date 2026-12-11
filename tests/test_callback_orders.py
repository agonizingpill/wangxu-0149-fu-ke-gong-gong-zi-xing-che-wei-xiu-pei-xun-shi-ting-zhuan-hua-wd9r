"""集合地点回访单：实际未读对账、拨号改派、重试幂等与性能边界。"""
import time

from tests.setup_case import Scenario


CANDIDATES = [
    {'recipient': 'R-003', 'urgent': 1, 'relay_size': 0},
    {'recipient': 'R-004', 'urgent': 0, 'relay_size': 3},
]


class CallbackOrderTests(Scenario):
    def open_order(self, code='CB-1', at=910):
        return self.call('open-follow-up-order', {
            'code': code, 'session': 'RIDE-1', 'at': at, 'candidates': CANDIDATES})

    def test_order_records_reconciled_unread_not_row_count(self):
        order = self.open_order()
        # 回访单按实际人数记两人，而不是按未读邀请行记六人。
        self.assertEqual(order['unread_people'], 2)
        self.assertEqual(order['stale_unread_rows'], 6)
        self.assertEqual(order['call_state'], 'pending')
        self.assertIsNone(order['called_recipient'])
        # 马上关机的夜班骑友优先成为待拨人。
        self.assertEqual(order['pending_recipient'], 'R-003')
        self.assertEqual([c['recipient'] for c in order['candidates']], ['R-003', 'R-004'])

    def test_candidate_must_be_unread_and_not_checked_in(self):
        self.rejected('open-follow-up-order', {
            'code': 'CB-X', 'session': 'RIDE-1', 'at': 910,
            'candidates': [{'recipient': 'R-001', 'urgent': 1, 'relay_size': 0}]},
            'candidate_not_pending')

    def test_every_pending_person_must_be_registered(self):
        self.rejected('open-follow-up-order', {
            'code': 'CB-Y', 'session': 'RIDE-1', 'at': 910,
            'candidates': [{'recipient': 'R-003', 'urgent': 1, 'relay_size': 0}]},
            'candidate_not_registered')

    def test_duplicate_candidate_rejected(self):
        self.rejected('open-follow-up-order', {
            'code': 'CB-Z', 'session': 'RIDE-1', 'at': 910,
            'candidates': [CANDIDATES[0], CANDIDATES[0]]}, 'invalid_field')

    def test_late_checkin_reassigns_the_single_call(self):
        self.open_order()
        self.call('register-session-checkin', {
            'code': 'CHK-003', 'session': 'RIDE-1', 'recipient': 'R-003',
            'checkin_at': 912, 'note': '夜班下班后赶到', 'state': 'checked_in'})
        dialed = self.call('dial-follow-up-order', {'code': 'CB-1', 'at': 916}, 'operator')
        self.assertEqual(dialed['call_state'], 'called')
        self.assertEqual(dialed['called_recipient'], 'R-004')
        self.assertEqual(dialed['called_at'], 916)

    def test_retry_with_same_order_does_not_dispatch_again(self):
        self.open_order()
        first = self.call('dial-follow-up-order', {'code': 'CB-1', 'at': 916}, 'operator')
        second = self.call('dial-follow-up-order', {'code': 'CB-1', 'at': 930}, 'operator')
        self.assertEqual(second['called_recipient'], 'R-003')
        self.assertEqual(second['called_at'], first['called_at'])
        self.assertEqual(second['revision'], first['revision'])

    def test_actual_recipient_is_queryable_by_order_code(self):
        self.open_order()
        self.call('dial-follow-up-order', {'code': 'CB-1', 'at': 916}, 'operator')
        order = self.call('get-follow-up-order', {'code': 'CB-1'}, 'viewer')
        self.assertEqual(order['called_recipient'], 'R-003')
        self.assertEqual(order['call_state'], 'called')

    def test_dial_when_nobody_pending(self):
        self.open_order()
        for person in ('R-003', 'R-004'):
            self.call('register-session-checkin', {
                'code': f'CHK-{person}', 'session': 'RIDE-1', 'recipient': person,
                'checkin_at': 912, 'note': '到场', 'state': 'checked_in'})
        result = self.call('dial-follow-up-order', {'code': 'CB-1', 'at': 916}, 'operator')
        self.assertEqual(result['call_state'], 'nobody_to_call')
        self.assertIsNone(result['pending_recipient'])
        self.assertIsNone(result['called_recipient'])
        order = self.call('get-follow-up-order', {'code': 'CB-1'}, 'viewer')
        self.assertEqual(order['call_state'], 'nobody_to_call')
        self.assertIsNone(order['pending_recipient'])

    def test_everybody_read_means_zero_people_and_no_order(self):
        self.call('register-session-invite', {
            'code': 'SIV-3C', 'session': 'RIDE-1', 'recipient': 'R-003',
            'copy_no': 3, 'read_at': 880, 'source': '补读'})
        self.call('register-session-invite', {
            'code': 'SIV-4C', 'session': 'RIDE-1', 'recipient': 'R-004',
            'copy_no': 3, 'read_at': 881, 'source': '补读'})
        stats = self.call('session-invite-read-stats', {'session': 'RIDE-1', 'at': 916}, 'viewer')
        self.assertEqual(stats['unread_people'], 0)
        self.assertEqual(stats['unread_without_checkin'], [])
        self.rejected('open-follow-up-order', {
            'code': 'CB-EMPTY', 'session': 'RIDE-1', 'at': 916,
            'candidates': [{'recipient': 'R-003', 'urgent': 1, 'relay_size': 0}]},
            'no_pending_contact')

    def test_withdraw_and_revision_audit(self):
        self.open_order()
        self.rejected('withdraw-follow-up-order', {'code': 'CB-1', 'if_revision': 1}, 'stale_revision')
        self.call('withdraw-follow-up-order', {'code': 'CB-1', 'if_revision': 2})
        self.assertNotIn('CB-1', [r['code'] for r in self.call('browse-follow-up-order')['items']])
        history = self.call('revisions-follow-up-order', {'code': 'CB-1'})['revisions']
        self.assertEqual([r['action'] for r in history], ['withdrawn', 'registered'])

    def test_viewer_cannot_open_or_dial(self):
        self.rejected('open-follow-up-order', {
            'code': 'CB-V', 'session': 'RIDE-1', 'at': 910, 'candidates': CANDIDATES},
            'forbidden', 'viewer')

    def test_128_invites_answer_within_budget_for_at_least_38_of_40(self):
        self.call('register-trial-session', {
            'code': 'RIDE-BIG', 'read_deadline': 900, 'starts': 930, 'assembly': '大车棚'})
        for i in range(1, 65):
            person = f'B-{i:03d}'
            late = 1 if i <= 62 else 0
            self.call('register-session-invite', {
                'code': f'BIG-{i}-A', 'session': 'RIDE-BIG', 'recipient': person,
                'copy_no': 1, 'read_at': 0, 'source': '首联'})
            self.call('register-session-invite', {
                'code': f'BIG-{i}-B', 'session': 'RIDE-BIG', 'recipient': person,
                'copy_no': 2, 'read_at': 905 if late else 0, 'source': '二联'})
        # 预热读连接池，使计时只反映连续查单本身（建连成本不计入这 40 次）。
        self.call('session-invite-read-stats', {'session': 'RIDE-BIG', 'at': 910}, 'viewer')
        durations = []
        for _ in range(40):
            started = time.perf_counter()
            result = self.call('session-invite-read-stats',
                               {'session': 'RIDE-BIG', 'at': 910}, 'viewer')
            durations.append((time.perf_counter() - started) * 1000)
        self.assertEqual(result['invite_rows'], 128)
        self.assertEqual(result['unread_people'], 2)
        self.assertGreaterEqual(sum(ms < 15 for ms in durations), 38)
