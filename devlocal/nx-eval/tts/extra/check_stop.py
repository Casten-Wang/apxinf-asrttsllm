"""Offline test of stop patches against local B/C copies. Does not open any sockets."""
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
from unittest.mock import patch
import numpy as np
from pcm_compare import compare, silence

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


class Connection:
    def __init__(self, options):
        request = {'text': '一段固定文本。'}
        if options is not None:
            request['stop_silence_v1'] = options
        self.request = (json.dumps(request) + '\n').encode()
        self.packets = []

    def recv(self, n):
        result, self.request = self.request[:n], self.request[n:]
        return result

    def sendall(self, data):
        data = bytes(data)
        assert len(data) == struct.unpack('<I', data[:4])[0] + 4
        self.packets.append(data[4:])


class Runner:
    def __init__(self, packets):
        self.packets = packets

    def speak_stream(self, text, sink, max_seconds):
        for arr in self.packets:
            sink(arr)
        return {'complete': True}


def exercise(module):
    total = 0
    rng = np.random.default_rng(182)
    for writer in (None, module['PcmWriter'](120)):
        for lead, active, tail, limit in ((640, 100, 0, 640), (635, 80, 1200, 640),
                                          (895, 30, 1195, 900), (2000, 0, 0, 900),
                                          (0, 20, 1250, 900), (0, 100, 0, 640)):
            arr = np.repeat(np.array([0., 0.04, 0., 0.04], np.float32), np.array([lead, active, tail, 200])*24)
            for cuts in (np.arange(3840, len(arr), 5760), np.unique(rng.integers(1,len(arr),20))):
                packets = np.split(arr,cuts)
                encoded = [(a*32767.).astype('<i2').tobytes() for a in packets]
                for flag, options in [('1', [0.01,limit,1200]), ('0', [0.01,limit,1200]), ('1',None), ('1',[0,1])]:
                    conn = Connection(options)
                    with patch.dict(os.environ, {'TTS_STOP_SILENCE': flag}), contextlib.redirect_stdout(io.StringIO()):
                        module['serve_one'](Runner(packets),conn,writer)
                    cutoff = None
                    if flag=='1' and options and len(options)==3:
                        if lead>=limit: cutoff = limit
                        elif active and tail>=1200: cutoff=lead+active+1200
                    count = len(packets) if cutoff is None else np.searchsorted(np.cumsum(list(map(len, packets))),cutoff*24)+1
                    assert conn.packets == encoded[:count], (lead, active, tail, flag, options, count)
                    total+=1
    return total


def main():
    total=0
    for tag in ('B', 'C'):
        with tempfile.TemporaryDirectory(dir=HERE) as directory:
            folder=Path(directory)
            for name in ('workers/qwen3_tts_server.py','gateway/session_orchestrator.py'):
                (folder/name).parent.mkdir(exist_ok=True)
                shutil.copyfile(ROOT/'apps'/tag/name,folder/name)
            names = ['worker_stop.patch','gateway_stop.patch']
            if tag=='B': names.insert(0,'../worker_pcm.patch')
            for name in names:
                with (HERE/name).open() as stream:
                    subprocess.run(['patch','-s','-F','0','-p1','-d',directory],stdin=stream,check=True)
            compile((folder/'gateway/session_orchestrator.py').read_text(),'gateway','exec')
            module={'__name__':'offline_test'}
            exec(compile((folder/'workers/qwen3_tts_server.py').read_text(),'worker','exec'),module)
            total+=exercise(module)
    a=np.zeros(360,dtype='<i2'); b=a.copy(); b[130]=1000
    assert silence(a)['lead_ms'] is None
    assert compare(a,b)['first_diff_sample']==130 and compare(a,b[:240])['changed_samples']==121
    print('PASS',total,'offline packet tests, exact triggering packet preserved, B and C')


if __name__ == '__main__':
    main()
