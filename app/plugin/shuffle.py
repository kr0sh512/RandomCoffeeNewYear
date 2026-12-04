import random

from plugin.user import User


def Shuffle(participants: list[User], previous_pairs: set[frozenset[int]]):
    users = list(participants)
    random.shuffle(users)
    pairs = []
    single = users.pop() if len(users) % 2 else None

    def pair_users(prefer, avoid_repeats=True):
        remaining = []
        while users:
            user = users.pop()
            for index, other in enumerate(users):
                ids = frozenset((user.user_id, other.user_id))
                if prefer(user, other) and (not avoid_repeats or ids not in previous_pairs):
                    pairs.append((user, users.pop(index)))
                    break
            else:
                remaining.append(user)
        users.extend(remaining)

    pair_users(lambda first, second: first.gender != second.gender)
    pair_users(lambda first, second: first.age == second.age)
    pair_users(lambda first, second: True)
    pair_users(lambda first, second: True, avoid_repeats=False)
    if single is not None:
        pairs.insert(0, (single, None))
    return pairs
