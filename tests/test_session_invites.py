"""同场邀请按人对账阅读统计，及场次、邀请、签到的持久状态与脏输入。"""
from tests.setup_case import Scenario


class SessionInviteTests(Scenario):
    def test_seed_loads_session_and_invites(self):
        sessions = self.call('browse-trial-session')['items']
        self.assertEqual([row['code'] for row in sessions], ['RIDE-1'])
        invites = self.call('browse-session-invite', {'session': 'RIDE-1'})['items']
        self.assertEqual(len(invites), 8)

    def test_row_count_vs_people_reconciliation(self):
        stats = self.call('session-invite-read-stats', {'session': 'RIDE-1', 'at': 910}, 'viewer')
        # 4 人各两张共 8 张邀请；真正没读的邀请行有 6 张。
        self.assertEqual(stats['recipients'], 4)
        self.assertEqual(stats['invite_rows'], 8)
        self.assertEqual(stats['stale_unread_rows'], 6)
        # R-001/R-002 在第二张上越过时限才读，单列迟读，但按人不算未读。
        self.assertEqual(stats['late_read_people'], 2)
        self.assertEqual(stats['read_people'], 0)
        # 实际未读只有没碰过邀请的 R-003/R-004，而不是按行误报的四人。
        self.assertEqual(stats['unread_people'], 2)
        self.assertEqual(stats['unread'], ['R-003', 'R-004'])
        self.assertEqual(stats['unread_without_checkin'], ['R-003', 'R-004'])

    def test_in_deadline_read_counts_as_read(self):
        self.call('register-session-invite', {
            'code': 'SIV-3C', 'session': 'RIDE-1', 'recipient': 'R-003',
            'copy_no': 3, 'read_at': 899, 'source': '时限内补读'})
        stats = self.call('session-invite-read-stats', {'session': 'RIDE-1', 'at': 910}, 'viewer')
        self.assertEqual(stats['read_people'], 1)
        self.assertEqual(stats['unread'], ['R-004'])

    def test_checkin_removes_person_from_dial_pool_but_keeps_unread(self):
        self.call('register-session-checkin', {
            'code': 'CHK-003', 'session': 'RIDE-1', 'recipient': 'R-003',
            'checkin_at': 912, 'note': '夜班下班后赶到', 'state': 'checked_in'})
        stats = self.call('session-invite-read-stats', {'session': 'RIDE-1', 'at': 913}, 'viewer')
        self.assertEqual(stats['unread'], ['R-003', 'R-004'])
        self.assertEqual(stats['unread_without_checkin'], ['R-004'])

    def test_late_checkin_is_not_counted_before_it_happens(self):
        self.call('register-session-checkin', {
            'code': 'CHK-004', 'session': 'RIDE-1', 'recipient': 'R-004',
            'checkin_at': 940, 'note': '迟到', 'state': 'checked_in'})
        before = self.call('session-invite-read-stats', {'session': 'RIDE-1', 'at': 913}, 'viewer')
        self.assertEqual(before['unread_without_checkin'], ['R-003', 'R-004'])
        after = self.call('session-invite-read-stats', {'session': 'RIDE-1', 'at': 941}, 'viewer')
        self.assertEqual(after['unread_without_checkin'], ['R-003'])

    def test_session_deadline_must_precede_start(self):
        self.rejected('register-trial-session', {
            'code': 'RIDE-BAD', 'read_deadline': 930, 'starts': 930, 'assembly': 'x'}, 'business_rule')

    def test_duplicate_invite_copy_rejected(self):
        self.rejected('register-session-invite', {
            'code': 'SIV-DUP', 'session': 'RIDE-1', 'recipient': 'R-001',
            'copy_no': 1, 'read_at': 0, 'source': '重复首联'}, 'constraint')

    def test_invite_lifecycle_and_revision_history(self):
        self.rejected('revise-session-invite', {'code': 'SIV-3A', 'if_revision': 9}, 'stale_revision')
        record = self.call('revise-session-invite', {'code': 'SIV-3A', 'if_revision': 1})
        self.assertEqual(record['revision'], 1)
        self.call('withdraw-session-invite', {'code': 'SIV-3A', 'if_revision': 1})
        self.assertNotIn('SIV-3A', [r['code'] for r in self.call('browse-session-invite')['items']])
        history = self.call('revisions-session-invite', {'code': 'SIV-3A'})['revisions']
        self.assertEqual([r['action'] for r in history], ['withdrawn', 'registered'])

    def test_unknown_filter_and_permissions(self):
        self.rejected('browse-session-invite', {'star_meter': 1}, 'unknown_fields')
        self.rejected('withdraw-session-invite', {'code': 'SIV-3A', 'if_revision': 1}, 'forbidden', 'viewer')
        self.assertEqual(self.call('get-session-invite', {'code': 'SIV-3A'}, 'viewer')['withdrawn'], 0)

    def test_duplicate_checkin_rejected(self):
        payload = {'code': 'CHK-X', 'session': 'RIDE-1', 'recipient': 'R-003',
                   'checkin_at': 912, 'note': '到场', 'state': 'checked_in'}
        self.call('register-session-checkin', payload)
        self.rejected('register-session-checkin', {**payload, 'code': 'CHK-Y'}, 'constraint')
