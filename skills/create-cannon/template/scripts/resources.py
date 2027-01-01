#!/usr/bin/env python3
"""How busy this machine is, and whether the cannon may grow.

  resources.py              # one reading, over two seconds
  resources.py --self-test  # can this machine be measured?

CPU is the busy share of all cores between two readings of the kernel's own counters, so each
reading averages all the time since the one before, including while the watcher wasn't running. Memory is what the kernel says can
still be handed out, not "unused" memory, which is near zero on a healthy machine.
"""
import ctypes
import os
import platform
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import run  # noqa: E402

WINDOW = 5  # readings the decision looks at
NEEDED = 3
BRIEF = 20      # seconds: a reading over less is for show, since one command can fill it
STALE = 600


def cpu_ticks():
    """(idle, total) since boot."""
    if platform.system() == 'Darwin':
        lib = ctypes.CDLL('/usr/lib/libSystem.B.dylib')
        lib.mach_host_self.restype = ctypes.c_uint
        ticks, count = (ctypes.c_uint * 4)(), ctypes.c_uint(4)
        if lib.host_statistics(lib.mach_host_self(), 3, ticks, ctypes.byref(count)):  # HOST_CPU_LOAD_INFO
            raise OSError('host_statistics failed')
        return ticks[2], list(ticks)  # user, system, idle, nice
    with open('/proc/stat') as f:
        ticks = [int(x) for x in f.readline().split()[1:9]]
    return ticks[3] + ticks[4], ticks  # idle + iowait


def busy_percent(before, after):
    wrap = 2 ** 32  # macOS counters are 32-bit and do wrap
    total = sum((b - a) % wrap for a, b in zip(before[1], after[1]))
    return 100.0 * (1 - ((after[0] - before[0]) % wrap) / total) if total else 0.0


def memory():
    """(percent free, under pressure?)"""
    if platform.system() == 'Darwin':
        free = re.search(r'free percentage: (\d+)%', run(['memory_pressure', '-Q']).stdout)
        level = run(['sysctl', '-n', 'kern.memorystatus_vm_pressure_level']).stdout.strip()
        return float(free.group(1)), level not in ('', '1')  # 1 normal, 2 warning, 4 critical
    with open('/proc/meminfo') as f:
        info = {k: int(v.split()[0]) for k, v in (line.split(':') for line in f)}
    return 100.0 * info['MemAvailable'] / info['MemTotal'], False


class Sampler:
    def __init__(self, saved=None):
        """`saved` continues from an earlier run of the watcher, so one that wakes often still gathers readings."""
        if not saved or not 0 <= time.time() - saved['at'] < STALE:
            saved = {'at': time.time(), 'ticks': cpu_ticks(), 'samples': []}
        self.at, self.ticks, self.samples = saved['at'], saved['ticks'], saved['samples']

    def saved(self):
        return {'at': self.at, 'ticks': self.ticks, 'samples': self.samples}

    def sample(self):
        now, ticks = time.time(), cpu_ticks()
        free, pressure = memory()
        reading = {'at': now, 'cpu': busy_percent(self.ticks, ticks), 'free': free, 'pressure': pressure, 'brief': now - self.at < BRIEF}
        self.samples = [*(s for s in self.samples if not s['brief']), reading][-WINDOW:]
        if not reading['brief']:
            self.at, self.ticks = now, ticks  # otherwise the next reading covers this time too
        return reading


def room(config, active, samples, last_launch, now, cap=None):
    """(how many more workers to start, why). Never asks for fewer: a busy machine just isn't refilled."""
    count, m = config['workers']['count'], config['max_mode']
    limit = cap if cap is not None else m['ceiling'] if count == 'max' else count
    if active >= limit:
        return 0, f'full at {limit}'
    if count != 'max':
        return limit - active, f'{active} of {limit} running'
    if samples and samples[-1]['pressure']:
        return 0, 'memory is under pressure'
    if active < m['start']:
        return max(0, min(m['start'], limit) - active), 'starting size'
    # Only readings taken after the newest worker's installs settled say what it costs.
    recent = [s for s in samples if not s['brief'] and s['at'] >= last_launch + m['settle_seconds']]
    if len(recent) < NEEDED:
        return 0, 'measuring the newest worker'
    cpu, free = sum(s['cpu'] for s in recent) / len(recent), min(s['free'] for s in recent)
    why = f'CPU {cpu:.0f}% busy, memory {free:.0f}% free'
    if cpu >= m['cpu_busy_below'] or free <= m['memory_free_above']:
        return 0, why
    plenty = cpu < m['cpu_busy_below'] / 2 and free > 2 * m['memory_free_above']
    return min(2 if plenty else 1, limit - active), why


if __name__ == '__main__':
    sampler = Sampler()
    time.sleep(2)
    s = sampler.sample()
    ok = 0 <= s['cpu'] <= 100 and 0 < s['free'] <= 100
    print(f"CPU {s['cpu']:.0f}% busy, memory {s['free']:.0f}% free, pressure: {'yes' if s['pressure'] else 'no'}")
    if '--self-test' in sys.argv:
        print('self-test passed' if ok else 'self-test FAILED')
        raise SystemExit(0 if ok else 1)
