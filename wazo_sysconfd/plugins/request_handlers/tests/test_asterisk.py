# Copyright 2015-2026 The Wazo Authors  (see the AUTHORS file)
# SPDX-License-Identifier: GPL-3.0-or-later

import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from wazo_bus import BusPublisher

from wazo_sysconfd.plugins.request_handlers.asterisk import (
    RELOAD_IN_PROGRESS_MSG,
    RELOAD_PROBE_COMMAND,
    RELOAD_TIMEOUT,
    AsteriskCommandExecutor,
    AsteriskCommandFactory,
)

PJSIP_RELOAD = 'module reload res_pjsip.so'
INVALIDATE = ['wazo-confgen', 'asterisk/pjsip.conf', '--invalidate']
IDLE = "No such module 'wazo-sysconfd-reload-probe'\n"
RELOADED = "Module 'res_pjsip.so' reloaded successfully.\n"
LOGGER = 'wazo_sysconfd.plugins.request_handlers.asterisk'


class TestAsteriskCommandFactory(unittest.TestCase):
    def setUp(self):
        self.executor = Mock()
        self.factory = AsteriskCommandFactory(self.executor)
        self.wazo_uuid = str(uuid4())

    def test_new_command(self):
        value = 'dialplan reload'
        request = Mock()

        command = self.factory.new_command(value, request)

        self.assertEqual(command.value, value)
        self.assertIs(command.executor, self.executor)
        self.assertEqual(command.data, value)
        self.assertEqual(command.requests, {request})

    def test_new_command_with_option(self):
        value = 'dialplan reload'
        request = Mock()

        command = self.factory.new_command(value, request, some_option=True)

        self.assertEqual(command.data, value)
        self.assertEqual(command.requests, {request})
        self.assertEqual(command.options, {'some_option': True})

    def test_new_command_unauthorized(self):
        value = 'foobar'
        request = Mock()

        self.assertRaises(ValueError, self.factory.new_command, value, request)


class FakeAsterisk:
    """Answers `asterisk -rx` from a script and records every call in order."""

    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = []

    def run(self, args, **kwargs):
        command = args[2]
        self.calls.append(command)
        expected, stdout, returncode = self.outputs.pop(0)
        assert command == expected, f'expected {expected!r}, got {command!r}'
        return Mock(returncode=returncode, stdout=stdout)

    def call(self, args, **kwargs):
        self.calls.append(args)
        return 0


def ok(command, stdout):
    return (command, stdout, 0)


def failed(command):
    return (command, '', 1)


@patch('time.sleep')
class TestAsteriskCommandExecutor(unittest.TestCase):
    def setUp(self):
        self.bus_publisher = Mock(BusPublisher)
        self.executor = AsteriskCommandExecutor(self.bus_publisher)

    def _execute(self, data, outputs):
        asterisk = FakeAsterisk(outputs)
        with patch('subprocess.run', asterisk.run), patch(
            'subprocess.call', asterisk.call
        ):
            self.executor.execute(Mock(requests=[]), data)
        self.assertEqual(asterisk.outputs, [], 'unused Asterisk answers')
        return asterisk.calls

    def test_execute(self, _):
        calls = self._execute(
            'dialplan reload',
            [
                ok(RELOAD_PROBE_COMMAND, IDLE),
                ok('dialplan reload', 'Dialplan reloaded.\n'),
                ok(RELOAD_PROBE_COMMAND, IDLE),
            ],
        )

        self.assertEqual(
            calls, [RELOAD_PROBE_COMMAND, 'dialplan reload', RELOAD_PROBE_COMMAND]
        )

    def test_pjsip_reload_invalidates_right_before_reloading(self, _):
        calls = self._execute(
            PJSIP_RELOAD,
            [
                ok(RELOAD_PROBE_COMMAND, IDLE),
                ok(PJSIP_RELOAD, RELOADED),
                ok(RELOAD_PROBE_COMMAND, IDLE),
            ],
        )

        self.assertEqual(
            calls,
            [RELOAD_PROBE_COMMAND, INVALIDATE, PJSIP_RELOAD, RELOAD_PROBE_COMMAND],
        )

    def test_pjsip_reload_does_not_invalidate_while_a_reload_runs(self, sleep):
        calls = self._execute(
            PJSIP_RELOAD,
            [
                ok(RELOAD_PROBE_COMMAND, RELOAD_IN_PROGRESS_MSG),
                ok(RELOAD_PROBE_COMMAND, RELOAD_IN_PROGRESS_MSG),
                ok(RELOAD_PROBE_COMMAND, IDLE),
                ok(PJSIP_RELOAD, RELOADED),
                ok(RELOAD_PROBE_COMMAND, IDLE),
            ],
        )

        self.assertEqual(
            calls,
            [
                RELOAD_PROBE_COMMAND,
                RELOAD_PROBE_COMMAND,
                RELOAD_PROBE_COMMAND,
                INVALIDATE,
                PJSIP_RELOAD,
                RELOAD_PROBE_COMMAND,
            ],
        )

    def test_refused_reload_is_retried_until_accepted(self, _):
        outputs = [ok(RELOAD_PROBE_COMMAND, IDLE)]
        for _ in range(20):
            outputs += [
                ok(PJSIP_RELOAD, RELOAD_IN_PROGRESS_MSG),
                ok(RELOAD_PROBE_COMMAND, IDLE),
            ]
        outputs += [ok(PJSIP_RELOAD, RELOADED), ok(RELOAD_PROBE_COMMAND, IDLE)]

        calls = self._execute(PJSIP_RELOAD, outputs)

        self.assertEqual(calls.count(PJSIP_RELOAD), 21)
        self.assertEqual(calls[-3:], [INVALIDATE, PJSIP_RELOAD, RELOAD_PROBE_COMMAND])

    def test_completed_only_once_the_reload_ends(self, _):
        # `asterisk -rx` returned without output: the reload is still running
        asterisk = FakeAsterisk(
            [
                ok(RELOAD_PROBE_COMMAND, IDLE),
                ok(PJSIP_RELOAD, ''),
                ok(RELOAD_PROBE_COMMAND, RELOAD_IN_PROGRESS_MSG),
                ok(RELOAD_PROBE_COMMAND, IDLE),
            ]
        )
        published = []
        self.bus_publisher.publish.side_effect = lambda event: published.append(
            (event, list(asterisk.calls))
        )

        with patch('subprocess.run', asterisk.run), patch(
            'subprocess.call', asterisk.call
        ):
            self.executor.execute(Mock(requests=[]), PJSIP_RELOAD)

        completed_event, calls_before_completed = published[-1]
        self.assertEqual(completed_event.content['status'], 'completed')
        self.assertEqual(calls_before_completed, asterisk.calls)
        self.assertEqual(asterisk.outputs, [])

    def test_asterisk_unreachable_invalidates_and_stops(self, _):
        calls = self._execute(PJSIP_RELOAD, [failed(RELOAD_PROBE_COMMAND)])

        self.assertEqual(calls, [RELOAD_PROBE_COMMAND, INVALIDATE])

    def test_asterisk_unreachable_while_waiting_invalidates(self, _):
        calls = self._execute(
            PJSIP_RELOAD,
            [
                ok(RELOAD_PROBE_COMMAND, RELOAD_IN_PROGRESS_MSG),
                failed(RELOAD_PROBE_COMMAND),
            ],
        )

        self.assertEqual(
            calls, [RELOAD_PROBE_COMMAND, RELOAD_PROBE_COMMAND, INVALIDATE]
        )

    def test_failed_reload_invalidates(self, _):
        calls = self._execute(
            PJSIP_RELOAD,
            [ok(RELOAD_PROBE_COMMAND, IDLE), failed(PJSIP_RELOAD)],
        )

        self.assertEqual(
            calls, [RELOAD_PROBE_COMMAND, INVALIDATE, PJSIP_RELOAD, INVALIDATE]
        )

    def test_asterisk_unreachable_other_command_stops(self, _):
        calls = self._execute('dialplan reload', [failed(RELOAD_PROBE_COMMAND)])

        self.assertEqual(calls, [RELOAD_PROBE_COMMAND])

    @patch('time.monotonic')
    def test_gives_up_when_the_reload_never_ends(self, monotonic, _):
        monotonic.side_effect = [0, 0, RELOAD_TIMEOUT]

        with self.assertLogs(LOGGER, 'ERROR') as logs:
            calls = self._execute(
                PJSIP_RELOAD,
                [
                    ok(RELOAD_PROBE_COMMAND, RELOAD_IN_PROGRESS_MSG),
                    ok(RELOAD_PROBE_COMMAND, RELOAD_IN_PROGRESS_MSG),
                ],
            )

        self.assertNotIn(PJSIP_RELOAD, calls)
        self.assertNotIn(INVALIDATE, calls)
        self.assertIn('was not sent', logs.output[0])

    @patch('time.monotonic')
    def test_gives_up_when_the_reload_is_refused_past_the_deadline(
        self, monotonic, _
    ):
        monotonic.side_effect = [0, RELOAD_TIMEOUT]

        with self.assertLogs(LOGGER, 'ERROR') as logs:
            calls = self._execute(
                PJSIP_RELOAD,
                [
                    ok(RELOAD_PROBE_COMMAND, IDLE),
                    ok(PJSIP_RELOAD, RELOAD_IN_PROGRESS_MSG),
                ],
            )

        self.assertEqual(calls, [RELOAD_PROBE_COMMAND, INVALIDATE, PJSIP_RELOAD])
        self.assertIn('was not sent', logs.output[0])

    def test_logs_once_while_waiting_for_a_running_reload(self, _):
        with self.assertLogs(LOGGER, 'INFO') as logs:
            self._execute(
                'dialplan reload',
                [
                    ok(RELOAD_PROBE_COMMAND, RELOAD_IN_PROGRESS_MSG),
                    ok(RELOAD_PROBE_COMMAND, RELOAD_IN_PROGRESS_MSG),
                    ok(RELOAD_PROBE_COMMAND, IDLE),
                    ok('dialplan reload', 'Dialplan reloaded.\n'),
                    ok(RELOAD_PROBE_COMMAND, IDLE),
                ],
            )

        waiting = [line for line in logs.output if 'Waiting for' in line]
        self.assertEqual(len(waiting), 1)

    @patch('time.monotonic')
    def test_wait_after_the_reload_has_its_own_deadline(self, monotonic, _):
        # A deadline shared with the wait before the reload would have expired
        monotonic.side_effect = [0, RELOAD_TIMEOUT, RELOAD_TIMEOUT + 1]

        calls = self._execute(
            PJSIP_RELOAD,
            [
                ok(RELOAD_PROBE_COMMAND, IDLE),
                ok(PJSIP_RELOAD, RELOADED),
                ok(RELOAD_PROBE_COMMAND, RELOAD_IN_PROGRESS_MSG),
                ok(RELOAD_PROBE_COMMAND, IDLE),
            ],
        )

        self.assertEqual(calls[-2:], [RELOAD_PROBE_COMMAND, RELOAD_PROBE_COMMAND])

    @patch('time.monotonic')
    def test_wait_after_the_reload_times_out_without_giving_up(self, monotonic, _):
        monotonic.side_effect = [0, 0, RELOAD_TIMEOUT]

        with self.assertLogs(LOGGER, 'WARNING') as logs:
            self._execute(
                PJSIP_RELOAD,
                [
                    ok(RELOAD_PROBE_COMMAND, IDLE),
                    ok(PJSIP_RELOAD, RELOADED),
                    ok(RELOAD_PROBE_COMMAND, RELOAD_IN_PROGRESS_MSG),
                ],
            )

        self.assertIn('still running', logs.output[0])
        self.assertNotIn('not sent', logs.output[0])
