"""Local matched-render experiment. Only disposable history files and fake manager."""
import json,sys,tempfile,time,statistics
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path.cwd()/'tests'))
import hpc_job_submitter as h
import workstation as w
from test_characterization import Harness
n=10000; frames=20; rounds=[]
for repeat in range(3):
    with tempfile.TemporaryDirectory() as name:
        harness=Harness(name)
        log=harness.paths.log_file
        log.write_text(''.join(f'04/12 - 12:00 | {i}.fixture | calc_{i:05} | /synthetic/work/directory/{i:05}\n' for i in range(n)))
        size=log.stat().st_size
        model=w.Workstation(h,harness.manager,harness.presets,h.SubmitSettings(),Path(name))
        original_path_open,original_os_open=Path.open,w.os.open
        calls={'read_opens':0}
        def path_open(self,*a,**k):
            if self==log: calls['read_opens']+=1
            return original_path_open(self,*a,**k)
        def os_open(path,*a,**k):
            if not isinstance(path,int) and Path(path)==log: calls['read_opens']+=1
            return original_os_open(path,*a,**k)
        with patch.object(Path,'open',path_open),patch('workstation.os.open',os_open),patch('workstation.wrap_lines',wraps=w.wrap_lines) as wrap:
            start=time.perf_counter()
            model.go('History')
            for _ in range(frames):
                result=w.render_lines(model,24,80)
                assert any('calc_09999' in line for line,_ in result)
            elapsed=time.perf_counter()-start
        assert not harness.scheduler.calls
        rounds.append(dict(seconds=round(elapsed,6),read_opens=calls['read_opens'],wrap_calls=wrap.call_count))
print(json.dumps(dict(rows=n,bytes=size,frames=frames,rounds=rounds,median_seconds=statistics.median(x['seconds'] for x in rounds)),indent=2))
