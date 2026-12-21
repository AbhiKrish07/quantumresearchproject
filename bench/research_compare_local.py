"""Local-model research and plain-chat comparison on a fixed public paper fixture.

This is a small pipeline smoke comparison, not the live retrieval or expert benchmark.
Run after the model matrix to avoid competing for local inference resources.
"""
import argparse
import json
from pathlib import Path
import sys
import time
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import llm, agent
from bench import research_bench, vs_baseline
from unittest.mock import patch


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--models",nargs="+",default=["qwen2.5:7b","gemma3:4b","llama3.2:1b","qwen2.5:14b"])
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    if a.output.exists(): p.error("Use a new output file")
    fixtures=json.loads((ROOT/"fixtures.json").read_text())
    original_run=agent.run
    original_router=llm.Router
    rows=[]
    for model in a.models:
        class StrictRouter(original_router):
            def chain(self, role, avoid=None, fast=False, need=0):
                return [llm.Ollama(model)]
        def fixture_run(question, router=None, **kwargs):
            kwargs.update(fixtures=fixtures, save=False)
            return original_run(question, router, **kwargs)
        with patch.object(llm,"Router",StrictRouter), patch.object(agent,"run",fixture_run):
            for index in (0,8):
                case=research_bench.CASES[index]
                token=llm.DEADLINE.set(time.monotonic()+180)
                try:
                    baseline=vs_baseline.base(case)
                    result=research_bench.one(case,"fast")
                except Exception as exc:
                    baseline={};result=dict(error=type(exc).__name__)
                finally: llm.DEADLINE.reset(token)
                row=dict(model=model,case_index=index,baseline=baseline,agent=result)
                rows.append(row)
                a.output.write_text(json.dumps(dict(scope="fixed-fixture smoke; not live retrieval",rows=rows),indent=2)+"\n")
                print(model,index, "agent_error" if "error" in result else "agent_done",flush=True)


if __name__=="__main__": main()
