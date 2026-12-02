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
        assert_that(bool(helpers.ipv4_address_or_domain(167772161)), equal_to(False))


class TestDomainLabel(unittest.TestCase):
    def test_valid(self):
        assert_that(bool(helpers.domain_label('wazo-1')), equal_to(True))

    def test_trailing_newline(self):
        assert_that(bool(helpers.domain_label('wazo\n')), equal_to(False))

    def test_not_a_string(self):
        for value in (None, 123):
            assert_that(bool(helpers.domain_label(value)), equal_to(False), value)


class TestSearchDomain(unittest.TestCase):
    def test_valid(self):
        assert_that(bool(helpers.search_domain('example.com')), equal_to(True))

    def test_newline_in_label(self):
        assert_that(bool(helpers.search_domain('example.com\n.evil')), equal_to(False))

    def test_not_a_string(self):
        assert_that(bool(helpers.search_domain(123)), equal_to(False))
