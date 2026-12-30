# Aiko Services tests: MQTT topic filters
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# The rules of MQTT for "+" and "#", and the smallest set of filters that has
# no overlap.  An MQTT server can send one message for each subscription that
# agrees with it, so filters that overlap give a message more than one time.
#
# Usage
# ~~~~~
# pytest src/aiko_services/tests/unit/test_topic_filter.py

from itertools import product

import pytest

from aiko_services.main.utilities import (
    topic_filter_cover, topic_filter_is_valid, topic_filter_join,
    topic_filter_match, topic_filter_overlap
)

MATCHES = [
    ("a/b/c", "a/b/c"), ("a/+/c", "a/b/c"), ("+/+/+", "a/b/c"),
    ("a/b/+", "a/b/c"), ("a/+", "a/"), ("+", "a"), ("/+", "/a"),
    ("#", "a"), ("#", "a/b/c"), ("a/#", "a/b"), ("a/#", "a/b/c/d"),
    ("a/#", "a"), ("a/+/#", "a/b"), ("a/+/#", "a/b/c/d"),
    ("+/b/#", "a/b/c"), ("$SYS/#", "$SYS/a"), ("$SYS/+", "$SYS/a"),
]

NO_MATCHES = [
    ("a/b/c", "a/b"), ("a/b", "a/b/c"), ("a/b/c", "a/b/d"),
    ("a/+/c", "a/x/y/c"), ("a/+/+/d", "a/b/c/e"), ("a/+", "a"),
    ("a/+", "a/b/c"), ("+", "a/b"), ("+", "/a"), ("a/#", "ab"),
    ("a/#", "b/a"), ("a/+/#", "a"), ("A/b", "a/b"),
    ("#", "$SYS/a"), ("+/a", "$SYS/a"),
]

@pytest.mark.parametrize("topic_filter, topic", MATCHES)
def test_a_topic_that_agrees(topic_filter, topic):
    assert topic_filter_match(topic_filter, topic)

@pytest.mark.parametrize("topic_filter, topic", NO_MATCHES)
def test_a_topic_that_does_not_agree(topic_filter, topic):
    assert not topic_filter_match(topic_filter, topic)

@pytest.mark.parametrize("topic_filter",
    ["a", "a/b", "+", "#", "a/+/c", "a/#", "+/+/#", "/a", "a//b", "$SYS/#"])
def test_a_valid_filter(topic_filter):
    assert topic_filter_is_valid(topic_filter)

@pytest.mark.parametrize("topic_filter", ["", "a+", "a/b+/c", "a#", "a/#/b",
    "#/a", "a/b#", "a\0b", "a" * 65_536, None, ["a"], "a\ud800"])
def test_a_filter_that_is_not_valid(topic_filter):
    assert not topic_filter_is_valid(topic_filter)

@pytest.mark.parametrize("filters, result", [
    (("a/+/c", "a/b/c"), "a/+/c"),
    (("a/+/+/log", "a/host/+/log"), "a/+/+/log"),
    (("a/b/+", "a/+/c"), "a/+/+"),
    (("a/#", "a/b/c"), "a/#"),
    (("a/+/log", "a/host/#"), "a/+/#"),
    (("a", "a/#"), "a/#"),
    (("a/b", "a/b"), "a/b"),
    (("#", "a/b"), "#"),
])
def test_two_filters_that_overlap(filters, result):
    for first, second in (filters, reversed(filters)):
        assert topic_filter_overlap(first, second)
        assert topic_filter_join(first, second) == result

@pytest.mark.parametrize("filters", [
    ("a/+/log", "a/+/out"), ("a/b", "a/b/c"), ("a/#", "b/#"),
    ("a/+", "a/+/+"), ("a/+/c", "+/b/d")])
def test_two_filters_that_do_not_overlap(filters):
    assert not topic_filter_overlap(*filters)
    assert not topic_filter_overlap(*reversed(filters))
    assert topic_filter_cover(filters) == list(filters)

def test_a_join_can_overlap_an_earlier_filter():
    """a/b/+ and a/+/c join to a/+/+, which then overlaps a/d/e"""

    assert topic_filter_cover(["a/d/e", "a/b/+", "a/+/c"]) == ["a/+/+"]

def test_every_small_set_of_filters():
    """Each set of three filters of up to three levels, and each topic: the
    cover has the topic one time if a filter has it, and never two times"""

    levels = ["a", "b", "+"]
    filters = ["/".join(names) for size in (1, 2, 3)
               for names in product(levels, repeat=size)]
    filters += ["#", *(f"{name}/#" for name in filters if name.count("/") < 2)]
    topics = ["/".join(names) for size in (1, 2, 3, 4)
              for names in product("abc", repeat=size)]
    agree = {name: {topic for topic in topics
                    if topic_filter_match(name, topic)} for name in filters}
    overlaps = 0
    for first, second in product(filters, repeat=2):
        both = bool(agree[first] & agree[second])
        assert topic_filter_overlap(first, second) == both, (first, second)
        overlaps += both
        if both:
            join = topic_filter_join(first, second)
            assert topic_filter_is_valid(join)
            assert agree[first] | agree[second] <= {topic for topic in topics
                if topic_filter_match(join, topic)}, (first, second)
    assert 0 < overlaps < len(filters) ** 2

    covers = {}
    for names in product(filters[::3], filters[1::3], filters[2::3]):
        cover = tuple(topic_filter_cover(names))
        found = [agree.get(name) or {topic for topic in topics
                 if topic_filter_match(name, topic)} for name in cover]
        together = set().union(*found)
        assert sum(map(len, found)) == len(together), names     # one time
        assert set().union(*(agree[name] for name in names)) <= together
        covers[len(cover)] = covers.get(len(cover), 0) + 1
    assert set(covers) == {1, 2, 3}
