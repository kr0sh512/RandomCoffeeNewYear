from types import SimpleNamespace

import pytest


def person(user_id, gender="man", age=20):
    return SimpleNamespace(user_id=user_id, gender=gender, age=age)


def pair_ids(pairs):
    return {frozenset((first.user_id, second.user_id)) for first, second in pairs if second is not None}


@pytest.mark.parametrize("count", [0, 1, 2, 5, 12])
def test_every_participant_appears_once(bot_app, count):
    from plugin.shuffle import Shuffle

    participants = [person(index, "man" if index % 2 else "woman", 18 + index % 4) for index in range(count)]
    original_ids = [user.user_id for user in participants]
    pairs = Shuffle(participants, set())
    assigned = [user.user_id for pair in pairs for user in pair if user is not None]
    assert sorted(assigned) == original_ids
    assert sum(second is None for first, second in pairs) == count % 2
    assert [user.user_id for user in participants] == original_ids


def test_opposite_gender_precedes_same_age(bot_app):
    from plugin.shuffle import Shuffle

    participants = [person(1, "man", 18), person(2, "man", 18), person(3, "woman", 25), person(4, "woman", 25)]
    assert all(first.gender != second.gender for first, second in Shuffle(participants, set()))


def test_same_age_precedes_unrestricted_pairing(bot_app):
    from plugin.shuffle import Shuffle

    participants = [person(1, age=18), person(2, age=18), person(3, age=25), person(4, age=25)]
    assert pair_ids(Shuffle(participants, set())) == {frozenset((1, 2)), frozenset((3, 4))}


def test_repeat_is_avoided_when_alternative_exists(bot_app):
    from plugin.shuffle import Shuffle

    previous = {frozenset((1, 2)), frozenset((3, 4))}
    pairs = Shuffle([person(index) for index in range(1, 5)], previous)
    assert pair_ids(pairs).isdisjoint(previous)
    assert previous == {frozenset((1, 2)), frozenset((3, 4))}


def test_unavoidable_repeat_still_assigns_both_people(bot_app):
    from plugin.shuffle import Shuffle

    assert pair_ids(Shuffle([person(1), person(2)], {frozenset((1, 2))})) == {frozenset((1, 2))}
