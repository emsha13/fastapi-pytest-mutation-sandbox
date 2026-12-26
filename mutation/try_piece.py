"""One machine's share of the plan: break the code, run the tests, put it back.

    python -m mutation.try_piece plan.json 0 results-0.jsonl --minutes 120

Breaks with few tests go several at a time, each worker with a copy of the code and a database of
its own; then the rest go one by one, under pytest-xdist. No break is begun after `--minutes`:
what is left is written down as left.

    caught    a test failed
    no-start  the application or its schema could not be put together: nothing gets as far as a
              test, so nobody could miss it either
    lived     every test passed
    untested  no test runs the line
    hung      the tests did not end in time
    unclear   pytest ended in some other way; its words are kept
"""
import argparse
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import threading
import time

from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SERVER = 'postgresql+asyncpg://postgres:postgres@localhost'
WORKERS = os.cpu_count()


def pytest(copy: Path, database: str, args: list[str], seconds: float) -> tuple[int | None, str]:
    """The exit code (None: out of time) and what pytest said."""
    environment = os.environ | {
        'TEST_DATABASE_URL': f'{SERVER}/{database}', 'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONPATH': str(copy),
    }
    process = subprocess.Popen(
        [sys.executable, '-m', 'pytest', '-q', '-x', '-p', 'no:cacheprovider', '--tb=short', *args],
        cwd=copy, env=environment, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True,
    )
    try:
        said, _ = process.communicate(timeout=seconds)
        return process.returncode, said
    except subprocess.TimeoutExpired:
        # The workers of pytest-xdist are processes of their own: the whole group goes.
        os.killpg(process.pid, signal.SIGKILL)
        said, _ = process.communicate()
        return None, said


def verdict(code: int | None, said: str) -> str:
    if code is None:
        return 'hung'
    if code == 0:
        return 'lived'
    if re.search(r'^(FAILED|ERROR) tests/\S+::', said, re.M):
        return 'caught'
    if re.search(r'ImportError while loading conftest|INTERNALERROR|^ERROR (collecting )?tests/|Traceback', said, re.M):
        return 'no-start'
    return 'unclear'


def attempt(one: dict, names: list[str], copy: Path, database: str) -> dict:
    result = {key: value for key, value in one.items() if key != 'tests'} | {'tests': len(one['tests'])}
    if one['lane'] == 'untested':
        return result | {'verdict': 'untested'}
    args = []
    if one['tests']:
        listed = copy / f'{database}.txt'
        listed.write_text('\n'.join(names[test] for test in one['tests']))
        args.append(f'@{listed}')
    if one['lane'] == 'few':
        seconds = 120 + len(one['tests'])
    else:
        args += ['-n', 'auto']
        seconds = 420
    target = copy / one['file']
    clean = target.read_bytes()
    assert clean[one['start']:one['end']].decode() == one['before'], f'{one["id"]}: the code is not the plan\'s'
    target.write_bytes(clean[:one['start']] + one['after'].encode() + clean[one['end']:])
    started = time.monotonic()
    try:
        code, said = pytest(copy, database, args, seconds)
    finally:
        target.write_bytes(clean)
    result |= {'verdict': verdict(code, said), 'code': code, 'seconds': round(time.monotonic() - started, 1)}
    if result['verdict'] == 'caught':
        result['by'] = re.search(r'^(?:FAILED|ERROR) (tests/.*)', said, re.M)[1][:400]
    elif result['verdict'] != 'lived':
        result['said'] = said[-3000:]
    return result


def main() -> None:
    ask = argparse.ArgumentParser()
    ask.add_argument('plan')
    ask.add_argument('piece', type=int)
    ask.add_argument('out')
    ask.add_argument('--minutes', type=float, default=120)
    args = ask.parse_args()
    stop = time.monotonic() + args.minutes * 60

    plan = json.loads(Path(args.plan).read_text())
    mine = [one for one in plan['breaks'] if one['piece'] == args.piece]
    lanes = {True: queue.SimpleQueue(), False: queue.SimpleQueue()}
    for one in mine:
        lanes[one['lane'] in ('few', 'untested')].put(one)
    room = Path(os.environ.get('RUNNER_TEMP', '/tmp')) / 'copies'
    copies = [room / str(number) for number in range(WORKERS)]
    for copy in copies:
        shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns('.git', '.venv', '__pycache__', '*.json*', '.coverage*'))

    # Nothing is said about a break by a machine on which the unbroken code fails.
    started = time.monotonic()
    code, said = pytest(copies[0], 'clean_test', ['-n', 'auto'], 600)
    print(f'unbroken: {said.strip().splitlines()[-1]}', flush=True)
    assert code == 0, said[-3000:]
    clean_seconds = time.monotonic() - started

    lock, counts, failures = threading.Lock(), Counter(), []

    def work(number: int, lane: queue.SimpleQueue) -> None:
        try:
            while True:
                try:
                    one = lane.get_nowait()
                except queue.Empty:
                    return
                if time.monotonic() > stop:
                    result = {key: value for key, value in one.items() if key != 'tests'} | {'verdict': 'left'}
                else:
                    result = attempt(one, plan['tests'], copies[number], f'break_{number}_test')
                with lock:
                    counts[result['verdict']] += 1
                    out.write(json.dumps(result) + '\n')
                    out.flush()
                    print(f'{result["verdict"]:9}{result.get("seconds", 0):7} s  {result["id"]}', flush=True)
        except BaseException as error:
            failures.append(error)
            raise

    with open(args.out, 'w') as out:
        threads = [threading.Thread(target=work, args=(number, lanes[True])) for number in range(WORKERS)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        few_done = time.monotonic()
        work(0, lanes[False])
    print(f'{len(mine)} breaks: {dict(counts)}; the unbroken suite {clean_seconds:.0f} s, '
          f'all {(time.monotonic() - started) / 60:.1f} min, {(few_done - started - clean_seconds) / 60:.1f} of them on the quick ones')
    if failures or sum(counts.values()) != len(mine):
        sys.exit('a worker stopped before its breaks were done')


if __name__ == '__main__':
    main()
