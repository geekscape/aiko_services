# Notes
# ~~~~~
# The rules of MQTT for a topic filter, version 3.1.1, section 4.7:
# - "+" is one level, which can be empty
# - "#" is the last level only.  It is any number of levels, and also none:
#   "a/#" has the topic "a"
# - a filter that starts with a wildcard has no topic that starts with "$"
#
# A shared subscription, "$share/GROUP/FILTER", has no special function here.
#
# Usage
# ~~~~~
# topic_filter_match("aiko/+/+/+/log", "aiko/host/1201/0/log")     # True
# topic_filter_overlap("aiko/+/log", "aiko/host/#")                # True
# topic_filter_join("aiko/+/log", "aiko/host/#")                   # aiko/+/#
# topic_filter_cover(["a/+/log", "a/b/log", "a/+/out"])
#                                                    # ["a/+/log", "a/+/out"]

__all__ = [
    "topic_filter_cover", "topic_filter_is_valid", "topic_filter_join",
    "topic_filter_match", "topic_filter_overlap"
]

_SIZE_MAXIMUM = 65_535                           # bytes, from the MQTT form

def topic_filter_is_valid(topic_filter):
    if not isinstance(topic_filter, str) or "\0" in topic_filter:
        return False
    try:
        size = len(topic_filter.encode("utf-8"))
    except UnicodeEncodeError:
        return False
    levels = topic_filter.split("/")
    return 1 <= size <= _SIZE_MAXIMUM and "#" not in levels[:-1] and  \
        all(level in ("+", "#") or not ("+" in level or "#" in level)
            for level in levels)

def topic_filter_match(topic_filter, topic):
    """True if the filter has this topic"""

    if topic.startswith("$") and topic_filter[:1] in ("+", "#"):
        return False
    return topic_filter_overlap(topic_filter, topic)

def topic_filter_overlap(filter_a, filter_b):
    """True if a topic can agree with both filters"""

    levels_a, levels_b = filter_a.split("/"), filter_b.split("/")
    for level_a, level_b in zip(levels_a, levels_b):
        if "#" in (level_a, level_b):
            return True
        if level_a != level_b and "+" not in (level_a, level_b):
            return False
    size = min(len(levels_a), len(levels_b))
    return levels_a[size:] in ([], ["#"]) and levels_b[size:] in ([], ["#"])

def topic_filter_join(filter_a, filter_b):
    """One filter that has each topic of two filters that overlap.  It can
    also have topics that are in neither of them"""

    levels_a, levels_b = filter_a.split("/"), filter_b.split("/")
    levels = []
    for level_a, level_b in zip(levels_a, levels_b):
        if "#" in (level_a, level_b):
            return "/".join([*levels, "#"])
        levels.append(level_a if level_a == level_b else "+")
    if len(levels_a) != len(levels_b):
        levels.append("#")
    return "/".join(levels)

def topic_filter_cover(topic_filters):
    """Filters that have each topic of the given ones, with no overlap.  An
    MQTT server then sends each message one time"""

    cover = []
    for topic_filter in topic_filters:
        overlap = True
        while overlap:                 # a join can overlap one more filter
            overlap = [other for other in cover
                       if topic_filter_overlap(other, topic_filter)]
            for other in overlap:
                cover.remove(other)
                topic_filter = topic_filter_join(other, topic_filter)
        cover.append(topic_filter)
    return cover
