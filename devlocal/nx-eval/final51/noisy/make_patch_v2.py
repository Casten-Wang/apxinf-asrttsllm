"""Generate a complete alternative to v1, always against the original gateway."""
from difflib import unified_diff
from make_patch import BASE, GATEWAY, HERE, candidate as old_candidate


def candidate():
    before = '''        if floor < d.shape[1] * (32768.0 ** 2) * 2e-4 or high[-4:].max() > 2 * floor:
            return False
'''
    after = '''        if floor < d.shape[1] * (32768.0 ** 2) * 2e-4:
            return False
        if high[-4:].max() > 2 * floor:
            # Allow only a new upward, correlated attack on a stable floor.
            # Falling energy, including a transition to silence, releases now.
            if (high[-4:-1].max() > 2 * floor or high[-1] <= 2 * floor
                    or high[-1] >= 1.5 * np.dot(x[-1], x[-1])):
                return False
'''
    code = old_candidate()
    assert code.count(before) == 1
    code = code.replace(before, after)
    compile(code, str(GATEWAY), 'exec')
    return code


def diff():
    return ''.join(unified_diff(BASE.splitlines(True), candidate().splitlines(True),
                                'a/' + str(GATEWAY), 'b/' + str(GATEWAY)))


if __name__ == '__main__':
    (HERE/'continuation_v2.patch').write_text(diff())
