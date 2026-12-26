"""Which tests each break is tried on, and which machine tries it.

    python -m mutation.plan .coverage plan.json --sample 100 --seed 1 --pieces 4

The coverage of one run, kept per test, says which tests run which line. A line that also runs
outside every test — at import, while the application is put together — shapes all of them, and
the map cannot say whom: such a break is tried on the whole suite.

`--sample 0` takes every break. A sample is half of the one sort and half of the other, spread
over the kinds of break. The breaks in ALWAYS are in every sample: they take the membership and
role checks away, and a run that lets one of them live is a broken run, not a finding. A few
`control` breaks change nothing, and must live for the same reason.
"""
import argparse
import json
import random
import sqlite3

from collections import defaultdict
from itertools import zip_longest
from pathlib import Path

from coverage.numbits import numbits_to_nums

from mutation.breaks import breaks_of

ROOT = Path(__file__).resolve().parent.parent
ALWAYS = ('app/workspace/access.py', 'refusal')
CONTROLS = 8
# A break with more tests than this gets the machine to itself, a process per core.
MANY = 500


def who_runs_what(coverage_file: str) -> tuple[dict, set]:
    """({(file, line): its tests}, {(file, line) run outside a test})."""
    base = sqlite3.connect(coverage_file)
    files = {
        number: str(Path(path).resolve().relative_to(ROOT)) if Path(path).is_absolute() else path
        for number, path in base.execute('SELECT id, path FROM file')
    }
    contexts = dict(base.execute('SELECT id, context FROM context'))
    tests, outside = defaultdict(set), set()
    for file, context, lines in base.execute('SELECT file_id, context_id, numbits FROM line_bits'):
        test = contexts[context].rpartition('|')[0]
        for line in numbits_to_nums(lines):
            if test:
                tests[files[file], line].add(test)
            else:
                outside.add((files[file], line))
    return tests, outside


def spread(found: list[dict], count: int, dice: random.Random) -> list[dict]:
    """`count` of them, a kind at a time, so that the rare kinds are tried too."""
    kinds = defaultdict(list)
    for one in dice.sample(found, len(found)):
        kinds[one['kind']].append(one)
    turns = zip_longest(*(kinds[kind] for kind in sorted(kinds)))
    return [one for turn in turns for one in turn if one][:count]


def main() -> None:
    ask = argparse.ArgumentParser()
    ask.add_argument('coverage')
    ask.add_argument('out')
    ask.add_argument('--sample', type=int, default=0)
    ask.add_argument('--seed', type=int, default=1)
    ask.add_argument('--pieces', type=int, default=4)
    args = ask.parse_args()

    tests, outside = who_runs_what(args.coverage)
    assert tests and outside, 'the coverage has no tests in it, or nothing outside them'
    picked, whole = [], []
    for path in sorted((ROOT / 'app').rglob('*.py')):
        for one in breaks_of(ROOT, str(path.relative_to(ROOT))):
            place = one['file'], one['line']
            if place not in tests and place not in outside:
                place = one['file'], one['statement']
            if place in outside:
                whole.append(one | {'lane': 'whole', 'tests': []})
            else:
                one['tests'] = sorted(tests.get(place, ()))
                lane = 'untested' if not one['tests'] else 'many' if len(one['tests']) > MANY else 'few'
                picked.append(one | {'lane': lane})
    print(f'{len(picked) + len(whole)} breaks: {len(whole)} run at import, {len(picked)} only inside tests, '
          f'{sum(one["lane"] == "untested" for one in picked)} of them on lines no test runs')

    dice = random.Random(args.seed)
    chosen = picked + whole
    if args.sample:
        chosen = spread(picked, args.sample // 2, dice) + spread(whole, args.sample - args.sample // 2, dice)
        have = {one['id'] for one in chosen}
        chosen += [one for one in picked + whole if (one['file'], one['kind']) == ALWAYS and one['id'] not in have]
    few = [one for one in chosen if one['lane'] == 'few']
    for one in dice.sample(few, min(CONTROLS, len(few))):
        chosen.append(one | {'id': one['id'] + ':control', 'kind': 'control', 'after': one['before']})

    # The slow lanes are dealt out first, so that every machine gets its share of them.
    chosen.sort(key=lambda one: (one['lane'], one['id']))
    for number, one in enumerate(chosen):
        one['piece'] = number % args.pieces
    names = sorted({test for one in chosen for test in one['tests']})
    numbers = {name: number for number, name in enumerate(names)}
    for one in chosen:
        one['tests'] = [numbers[test] for test in one['tests']]
    Path(args.out).write_text(json.dumps({'tests': names, 'breaks': chosen}))
    print(f'{len(chosen)} to try on {args.pieces} machines')


if __name__ == '__main__':
    main()
