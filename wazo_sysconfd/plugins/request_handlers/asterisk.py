# Copyright 2015-2026 The Wazo Authors  (see the AUTHORS file)
# SPDX-License-Identifier: GPL-3.0-or-later

import logging
import os
import subprocess
import time
import uuid

from wazo_bus.resources.sysconfd.event import AsteriskReloadProgressEvent

from wazo_sysconfd.plugins.request_handlers.command import Command

RELOAD_IN_PROGRESS_MSG = (
    'A module reload request is already in progress; please be patient\n'
)
# Reloading a module that does not exist only tells whether a reload is running
RELOAD_PROBE_COMMAND = 'module reload wazo-sysconfd-reload-probe'
RELOAD_POLL_INTERVAL = 5
RELOAD_TIMEOUT = 1800

logger = logging.getLogger(__name__)


class AsteriskCommandFactory:
    _COMMANDS = [
        'dialplan reload',
        'moh reload',
        'iax2 reload',
        'module reload app_queue.so',
        'module reload features',
        'module reload res_parking.so',
        'module reload res_pjsip.so',
        'voicemail reload',
        'module reload chan_sccp.so',
        'module reload app_confbridge.so',
        'module reload res_rtp_asterisk.so',
        'module reload res_hep.so',
    ]

    def __init__(self, asterisk_command_executor):
        self._executor = asterisk_command_executor

    def new_command(self, value, request, **options):
        self._check_validity(value)
        return Command(value, request, self._executor, value, **options)

    def _check_validity(self, value):
        if value not in self._COMMANDS:
            raise ValueError('unauthorized command')


class ReloadTimeout(Exception):
    pass


class AsteriskUnreachable(Exception):
    pass


def _run_asterisk_command(command: str) -> str:
    result = subprocess.run(
        ['asterisk', '-rx', command], capture_output=True, text=True
    )
    if result.returncode:
        logger.error('Asterisk returned non-zero status code %s', result.returncode)
        raise AsteriskUnreachable()
    return result.stdout


def _wait_for_reload_end(deadline: float) -> None:
    # `asterisk -rx` returns after 60 s without output, before a long reload ends
    waiting = False
    while _run_asterisk_command(RELOAD_PROBE_COMMAND) == RELOAD_IN_PROGRESS_MSG:
        if not waiting:
            logger.info('Waiting for the running Asterisk reload to end')
            waiting = True
        if time.monotonic() >= deadline:
            raise ReloadTimeout()
        time.sleep(RELOAD_POLL_INTERVAL)


def _send_reload_command(command: str, before_reload) -> None:
    deadline = time.monotonic() + RELOAD_TIMEOUT
    while True:
        _wait_for_reload_end(deadline)
        if before_reload:
            before_reload()
        output = _run_asterisk_command(command)
        if output != RELOAD_IN_PROGRESS_MSG:
            logger.debug('Asterisk command output: %s', output)
            return
        logger.info('Asterisk refused "%s": a reload is running. Will retry.', command)
        if time.monotonic() >= deadline:
            raise ReloadTimeout()
        time.sleep(RELOAD_POLL_INTERVAL)


def try_reload_command(command: str, before_reload=None):
    try:
        _send_reload_command(command, before_reload)
    except ReloadTimeout:
        logger.error(
            'Asterisk reload still running after %s seconds, "%s" was not sent',
            RELOAD_TIMEOUT,
            command,
        )
        return
    except AsteriskUnreachable:
        # No reload can run: Asterisk must not start from a stale state
        if before_reload:
            before_reload()
        return

    try:
        _wait_for_reload_end(time.monotonic() + RELOAD_TIMEOUT)
    except ReloadTimeout:
        logger.warning(
            'Asterisk reload "%s" still running after %s seconds',
            command,
            RELOAD_TIMEOUT,
        )
    except AsteriskUnreachable:
        pass


class AsteriskCommandExecutor:
    def __init__(self, bus_publisher):
        self._bus_publisher = bus_publisher
        self._null = open(os.devnull)

    def execute(self, command: Command, data, *, publish: bool = True):
        command_string = data
        request_uuids = [request.uuid for request in command.requests]
        task_uuid = str(uuid.uuid4())

        if publish:
            self.publish_status(task_uuid, 'starting', command_string, request_uuids)

        before_reload = None
        if command_string == 'module reload res_pjsip.so':
            # Invalidating during a reload would mix two generations in one reload
            before_reload = self._invalidate_pjsip_conf

        try_reload_command(command_string, before_reload)

        if publish:
            self.publish_status(task_uuid, 'completed', command_string, request_uuids)

    def _invalidate_pjsip_conf(self):
        cmd = ['wazo-confgen', 'asterisk/pjsip.conf', '--invalidate']
        subprocess.call(cmd, stdout=self._null, close_fds=True)

    def publish_status(
        self, task_uuid: str, status: str, command: str, request_uuids: list
    ) -> None:
        self._bus_publisher.publish(
            AsteriskReloadProgressEvent(task_uuid, status, command, request_uuids)
        )
