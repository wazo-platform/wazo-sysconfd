# Copyright 2026 The Wazo Authors  (see the AUTHORS file)
# SPDX-License-Identifier: GPL-3.0-or-later

import unittest

from hamcrest import assert_that, calling, equal_to, raises
from pydantic import ValidationError

from wazo_sysconfd.plugins.ha_config.http import HAConfig


class TestHAConfig(unittest.TestCase):
    def test_valid(self):
        for node_type, remote_address in (
            ('master', '10.0.0.1'),
            ('slave', '10.0.0.2'),
            ('disabled', ''),
        ):
            body = {'node_type': node_type, 'remote_address': remote_address}

            assert_that(HAConfig(**body).dict(), equal_to(body))

    def test_invalid_node_type(self):
        assert_that(
            calling(HAConfig).with_args(node_type='root', remote_address='10.0.0.1'),
            raises(ValidationError),
        )

    def test_invalid_remote_address(self):
        for remote_address in (
            '10.0.0.1\n* * * * * root id\n#',
            'fe80::1',
            'fe80::1%\n* * * * * root id\n#',
            'wazo.example.com',
        ):
            assert_that(
                calling(HAConfig).with_args(
                    node_type='master', remote_address=remote_address
                ),
                raises(ValidationError),
                remote_address,
            )

    def test_empty_remote_address_when_enabled(self):
        for node_type in ('master', 'slave'):
            assert_that(
                calling(HAConfig).with_args(node_type=node_type, remote_address=''),
                raises(ValidationError),
                node_type,
            )
