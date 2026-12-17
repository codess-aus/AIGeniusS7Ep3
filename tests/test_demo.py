import io
import unittest
from contextlib import redirect_stdout
from threading import Thread
from unittest.mock import patch

from demo import Client, GOAL, negative, report
from mcp_server import Service, server
from tracker import CHANGE, Tracker


class DemoTest(unittest.TestCase):
    def setUp(self):
        self.store = Tracker(':memory:')
        tokens = {'report-agent': 'r' * 40, 'human-reviewer': 'h' * 40, 'commit-service': 'c' * 40}
        self.httpd = server(Service(self.store, tokens, 'test-manager'), 0)
        self.thread = Thread(target=self.httpd.serve_forever, kwargs={'poll_interval': .01}, daemon=True)
        self.thread.start()
        self.addCleanup(self.store.db.close)
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.thread.join)
        self.addCleanup(self.httpd.shutdown)
        self.reader, self.human, self.writer = [Client(t, self.httpd.server_port) for t in tokens.values()]
        self.reader.init()
        self.writer.init()

    def request(self):
        return self.writer.control('request', changes=[CHANGE])['approval_id']

    def test_01_discovery_masks_mutation_and_requires_authenticated_roles(self):
        reader_tools = self.reader.rpc('tools/list')['result']['tools']
        self.assertEqual({t['name'] for t in reader_tools},
                         {'get_project_tracker', 'get_project_policy', 'validate_update'})
        self.assertEqual(self.writer.rpc('tools/list')['result']['tools'][0]['name'], 'apply_tracker_update')
        self.assertIn('error', self.reader.control('request', changes=[CHANGE]))
        self.assertIn('error', Client('invalid', self.httpd.server_port).rpc('tools/list'))
        self.assertIn('error', self.reader.tool('get_project_tracker', unexpected='argument'))

    def test_02_report_and_negative_path_do_not_mutate(self):
        before = self.reader.tool('get_project_tracker')
        with redirect_stdout(io.StringIO()) as out:
            report(self.reader, GOAL)
            negative(self.reader)
        self.assertIn('Validated draft only: [{"id": "H-02"', out.getvalue())
        self.assertIn('"rows_unchanged": true', out.getvalue())
        self.assertEqual(self.reader.tool('get_project_tracker'), before)

    def test_03_reject_fresh_approve_scope_and_replay(self):
        rejected = self.request()
        self.assertIn('error', self.writer.tool('apply_tracker_update', approval_id=rejected, changes=[CHANGE]))
        self.assertIn('error', self.writer.control('decide', approval_id=rejected, decision='approve'))
        self.assertEqual(self.human.control('decide', approval_id=rejected, decision='reject')['status'], 'rejected')
        self.assertIn('error', self.writer.tool('apply_tracker_update', approval_id=rejected, changes=[CHANGE]))
        approved = self.request()
        self.assertEqual(self.human.control('decide', approval_id=approved, decision='approve')['status'], 'approved')
        mutated = dict(CHANGE, evidence='Different evidence')
        self.assertIn('error', self.writer.tool('apply_tracker_update', approval_id=approved, changes=[mutated]))
        self.assertEqual(self.writer.tool('apply_tracker_update', approval_id=approved, changes=[CHANGE])['status'], 'committed')
        self.assertIn('error', self.writer.tool('apply_tracker_update', approval_id=approved, changes=[CHANGE]))
        rows = self.reader.tool('get_project_tracker')['rows']
        self.assertEqual([r['status'] for r in rows], ['In progress', 'Completed', 'Not started'])
        events = self.human.control('audit')['events']
        commits = [e for e in events if e['operation'] == 'tracker_committed']
        self.assertEqual(len(commits), 1)
        self.assertEqual(commits[0]['reviewer'], 'test-manager')
        self.assertEqual(commits[0]['change_id'], 'HZ-001')

    def test_05_specialist_failure_pauses_delegation_but_never_changes_tool_access(self):
        self.assertEqual(self.reader.control('delegate_check', name='extractor')['score'], 60)
        self.reader.control('run_event', phase='specialist_passed', code='extractor')
        self.assertEqual(self.reader.control('delegate_check', name='extractor')['score'], 65)
        self.reader.control('run_event', phase='specialist_failed', code='extractor')
        self.assertIn('error', self.reader.control('delegate_check', name='extractor'))
        self.assertEqual(self.reader.control('delegate_check', name='risk-reviewer')['score'], 60)
        self.assertIn('error', self.reader.tool('apply_tracker_update', approval_id='none', changes=[CHANGE]))

    def test_04_expiry_and_stale_approval(self):
        with patch('tracker.time.time', return_value=1000):
            expired = self.request()
            self.human.control('decide', approval_id=expired, decision='approve')
        self.assertIn('error', self.writer.tool('apply_tracker_update', approval_id=expired, changes=[CHANGE]))
        first, stale = self.request(), self.request()
        for key in (first, stale):
            self.human.control('decide', approval_id=key, decision='approve')
        self.writer.tool('apply_tracker_update', approval_id=first, changes=[CHANGE])
        self.assertIn('no longer matches', self.writer.tool('apply_tracker_update', approval_id=stale, changes=[CHANGE])['error'])


if __name__ == '__main__':
    unittest.main()
