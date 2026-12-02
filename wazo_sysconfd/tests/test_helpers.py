# Copyright 2026 The Wazo Authors  (see the AUTHORS file)
# SPDX-License-Identifier: GPL-3.0-or-later

import unittest

from hamcrest import assert_that, equal_to

from wazo_sysconfd import helpers


class TestIPv4AddressOrDomain(unittest.TestCase):
    def test_valid(self):
        for value in ('10.0.0.1', 'example.com'):
            assert_that(
                bool(helpers.ipv4_address_or_domain(value)), equal_to(True), value
            )

    def test_trailing_content_after_address(self):
        for value in ('10.0.0.1\nnameserver 6.6.6.6', '10.0.0.1 garbage'):
            assert_that(
                bool(helpers.ipv4_address_or_domain(value)), equal_to(False), value
            )

    def test_not_a_string(self):
        assert_that(bool(helpers.is_ipv4_address_valid(167772161)), equal_to(False))
