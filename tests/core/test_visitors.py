"""Whose address counts when somebody guesses passwords? A visitor must not be able to invent one."""

import pytest
from fastapi import Request

from app.core.visitors import address_of, is_neighbour


def request_from(peer, **headers):
    pairs = [(name.replace("_", "-").encode(), value.encode()) for name, value in headers.items()]
    return Request({"type": "http", "client": (peer, 50000), "headers": pairs})


@pytest.mark.parametrize("peer, headers, address", [
    ("203.0.113.9", {}, "203.0.113.9"),
    ("203.0.113.9", {"x_forwarded_for": "198.51.100.7", "cf_connecting_ip": "198.51.100.7"}, "203.0.113.9"),  # no web server in between
    ("172.18.0.1", {"x_forwarded_for": "203.0.113.9"}, "203.0.113.9"),
    ("127.0.0.1", {"x_forwarded_for": "198.51.100.7, 203.0.113.9"}, "203.0.113.9"),  # the first one was invented
    ("127.0.0.1", {"x_forwarded_for": "198.51.100.7, 203.0.113.9, 172.18.0.2"}, "203.0.113.9"),  # two web servers of our own
    ("127.0.0.1", {"cf_connecting_ip": "198.51.100.7", "x_forwarded_for": "203.0.113.9"}, "203.0.113.9"),
    ("127.0.0.1", {"cf_connecting_ip": "203.0.113.9"}, "203.0.113.9"),
    ("127.0.0.1", {"x_real_ip": "192.168.1.20"}, "192.168.1.20"),  # somebody at home
    ("127.0.0.1", {}, "127.0.0.1"),
])
def test_the_address_of_a_visitor(peer, headers, address):
    assert address_of(request_from(peer, **headers)) == address


def test_only_programs_next_to_the_bot_are_neighbours():
    assert is_neighbour(request_from("172.18.0.3"))
    assert not is_neighbour(request_from("203.0.113.9"))
    assert not is_neighbour(request_from("127.0.0.1", x_forwarded_for="172.18.0.3"))
