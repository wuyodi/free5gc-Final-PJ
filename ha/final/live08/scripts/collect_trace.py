"""Local raw logs stay private. Read only the dedicated deployment after measurement."""
import subprocess

def collect(out, kubectl):
    for slot in ('active','backup'):
        for mode in ('current','previous'):
            cmd = kubectl + ['logs','smf-0','-c',slot,'--timestamps','--tail=-1']
            if mode == 'previous':
                cmd.append('--previous')
            with (out / f'smf-{slot}-{mode}.log').open('wb') as log:
                try:
                    result = subprocess.run(cmd,stdout=log,stderr=log,timeout=12)
                    if result.returncode:
                        log.write(b'collection unavailable\n')
                except (OSError,subprocess.TimeoutExpired):
                    log.write(b'collection incomplete\n')

def follow(out, kubectl):
    streams = []
    try:
        for slot in ('active','backup'):
            with (out / f'smf-{slot}-stream.log').open('wb') as log:
                streams.append(subprocess.Popen(kubectl+['logs','smf-0','-c',slot,
                    '--timestamps','--tail=-1','-f'],stdout=log,stderr=log))
    except Exception:
        stop(streams)
        raise
    return streams

def stop(streams):
    for stream in streams:
        if stream.poll() is None:
            stream.terminate()
        try:
            stream.wait(timeout=5)
        except subprocess.TimeoutExpired:
            stream.kill()
            stream.wait()
