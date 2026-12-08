#!/usr/bin/env python3
"""Compile actual 0.9.5 counter/report functions with a deterministic clock.

No kernel changes. This checks sequential counter selection, not concurrency.
"""
import argparse
from pathlib import Path
import re
import subprocess
import tempfile


def function(path, signature):
    text = path.read_text()
    start = text.index(signature)
    brace = text.index('{', start)
    depth = 1
    end = brace + 1
    while depth:
        depth += (text[end] == '{') - (text[end] == '}')
        end += 1
    return text[start:end]


def check(root, interleaved_arrival=False):
    counter = function(root/'src/pfcp/urr.c', 'struct VolumeMeasurement *get_usage_report_counter(')
    convert = function(root/'src/genl/genl_report.c', 'void convert_urr_to_report(')
    encap = (root/'src/gtpu/encap.c').read_text()
    call = re.search(r'convert_urr_to_report\(urrs\[i\], &report\[i\](?:, false|, counters\[i\])?\);', encap)
    if call is None:
        raise RuntimeError('unexpected packet-path report call')
    call = call.group().replace('urrs[i]', '&u').replace('&report[i]', '&r').replace('counters[i]', 'current')
    query = re.search(r'convert_urr_to_report\(urr, report(?:, true|, get_usage_report_counter\(urr, true\))?\);', (root/'src/genl/genl_report.c').read_text())
    if query is None:
        raise RuntimeError('unexpected query-path report call')
    query = query.group().replace('(urr, report', '(&u, &r').replace('get_usage_report_counter(urr,', 'get_usage_report_counter(&u,')
    code = r'''
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <stdio.h>
typedef uint32_t u32;
typedef uint64_t u64;
typedef uint64_t ktime_t;
#define NSEC_PER_SEC 1000000000ULL
static u64 clock_ns;
static u64 ktime_get_real(void) { return clock_ns; }
struct VolumeMeasurement { u64 totalVolume, uplinkVolume, downlinkVolume, totalPktNum, uplinkPktNum, downlinkPktNum; };
struct urr { u32 id, period; struct VolumeMeasurement bytes, bytes2; u64 start_time, end_time, seid; };
struct usage_report { u32 urrid, trigger; struct VolumeMeasurement volmeasurement; u32 queryUrrRef; u64 start_time, end_time, seid; };
''' + counter + '\n' + convert + r'''
int main(void) {
    unsigned failures = 0;
    for (unsigned period = 0; period <= 10; period += 10) {
        for (unsigned parity = 0; parity < 2; parity++) {
          for (unsigned cross = 0; cross < 2; cross++) {
            clock_ns = (20 + 10 * parity) * NSEC_PER_SEC;
            struct urr u = {.id=1, .period=period};
            struct usage_report r;
            struct VolumeMeasurement *current = get_usage_report_counter(&u, false);
            struct VolumeMeasurement *previous = get_usage_report_counter(&u, true);
            if (period) previous->totalVolume = 17;
            current->totalVolume = 1008;
            current->totalPktNum = 12;
            if (cross) clock_ns += 10 * NSEC_PER_SEC;
            ''' + call + r'''
            if (r.volmeasurement.totalVolume != 1008 || r.volmeasurement.totalPktNum != 12 || current->totalVolume != 0 || (period && previous->totalVolume != 17)) {
                printf("FAIL period=%u parity=%u cross=%u reported=%llu remaining=%llu\n", period, parity, cross,
                    (unsigned long long)r.volmeasurement.totalVolume, (unsigned long long)current->totalVolume);
                failures++;
            }
          }
        }
    }
    for (unsigned parity = 0; parity < 2; parity++) {
        clock_ns = (20 + 10 * parity) * NSEC_PER_SEC;
        struct urr u = {.id=1, .period=10};
        struct usage_report r;
        struct VolumeMeasurement *current = get_usage_report_counter(&u, false);
        struct VolumeMeasurement *previous = get_usage_report_counter(&u, true);
        current->totalVolume = 1008;
        previous->totalVolume = 17;
        ''' + query + r'''
        if (r.volmeasurement.totalVolume != 17 || previous->totalVolume != 0 || current->totalVolume != 1008) {
            puts("FAIL: existing query counter behavior changed");
            failures++;
        }
    }
    return failures ? 1 : 0;
}
'''
    if interleaved_arrival:
        # Inject one packet increment at the allowed copy/clear interleaving.
        hook = r'''
static void *arrival_before_clear(void *dest, int value, size_t length) {
    struct VolumeMeasurement *counter = dest;
    counter->totalVolume += 64;
    counter->totalPktNum += 1;
    return memset(dest, value, length);
}
#define memset arrival_before_clear
'''
        code = code.replace(counter + '\n' + convert, counter + '\n' + hook + convert)
        code = code.replace('current->totalVolume != 0 ||', 'current->totalVolume != 64 ||')
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp)/'counter.c'
        source.write_text(code)
        binary = Path(tmp)/'counter'
        subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-o', str(binary), str(source)], check=True)
        subprocess.run([str(binary)], check=True)
    print('PASS: packet-triggered usage reports use and clear the current counter for both period phases and period zero')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('--interleaved-arrival', action='store_true', help='Model the unsynchronized copy/clear interleaving; not a lock-correctness or concurrent CPU test')
    args = parser.parse_args()
    check(args.source, args.interleaved_arrival)
