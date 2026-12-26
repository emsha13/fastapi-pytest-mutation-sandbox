"""The machines' results put together: a table in Markdown, and every result in one file.

    python -m mutation.report plan.json all.jsonl results/*.jsonl

Exits with 1 when the run cannot be trusted: a break that changes nothing was caught, a check of
who may come in was taken away and nobody noticed, or some of the plan has no result.
"""
import json
import sys

from collections import Counter, defaultdict
from pathlib import Path

from mutation.plan import ALWAYS

VERDICTS = ('caught', 'no-start', 'lived', 'untested', 'hung', 'unclear', 'left')


def table(title: str, groups: dict[str, Counter]) -> None:
    print(f'\n| {title} | ' + ' | '.join(VERDICTS) + ' | all |')
    print('|---|' + '---:|' * (len(VERDICTS) + 1))
    for name, counts in sorted(groups.items()):
        print(f'| {name} | ' + ' | '.join(str(counts[verdict]) for verdict in VERDICTS) + f' | {counts.total()} |')


def main() -> int:
    planned, out, *parts = sys.argv[1:]
    plan = json.loads(Path(planned).read_text())['breaks']
    results = [json.loads(line) for part in parts for line in Path(part).read_text().splitlines()]
    Path(out).write_text(''.join(json.dumps(one) + '\n' for one in results))
    controls = [one for one in results if one['kind'] == 'control']
    breaks = [one for one in results if one['kind'] != 'control']

    by_kind, by_lane, by_part = defaultdict(Counter), defaultdict(Counter), defaultdict(Counter)
    for one in breaks:
        by_kind[one['kind']][one['verdict']] += 1
        by_lane[one['lane']][one['verdict']] += 1
        by_part['workspace' if one['file'].startswith('app/workspace/') else 'accounts'][one['verdict']] += 1
    print('## Breaks')
    table('kind', by_kind)
    table('tests it was tried on', by_lane)
    table('part', by_part)

    print('\n### Not caught\n')
    for one in sorted(breaks, key=lambda one: (one['verdict'], one['file'], one['line'])):
        if one['verdict'] not in ('caught', 'no-start'):
            print(f'- {one["verdict"]} `{one["file"]}:{one["line"]}` {one["kind"]}: '
                  f'`{" ".join(one["before"].split())}` → `{one["after"]}` ({one["tests"] or "all"} tests)'
                  if 'tests' in one else f'- {one["verdict"]} `{one["id"]}`')

    wrong = [f'{one["id"]} changes nothing and is {one["verdict"]}' for one in controls if one['verdict'] != 'lived']
    wrong += [f'{one["id"]} is {one["verdict"]}' for one in breaks
              if (one['file'], one['kind']) == ALWAYS and one['verdict'] != 'caught']
    missing = {one['id'] for one in plan} - {one['id'] for one in results}
    wrong += [f'{name} has no result' for name in sorted(missing)]
    print(f'\n### Can the run be trusted\n\n{len(controls)} controls. ' + ('Yes.' if not wrong else 'NO:'))
    for line in wrong:
        print(f'- {line}')
    return 1 if wrong else 0


if __name__ == '__main__':
    sys.exit(main())
