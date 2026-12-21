"""Run the existing engine latency/concurrency benchmark without overwriting historical results."""
import argparse
import json
from pathlib import Path
import sys
import time
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from bench.engines import bench


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--models",nargs="+",default=["qwen2.5:7b","gemma3:4b","llama3.2:1b","qwen2.5:14b"])
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    if a.output.exists(): p.error("Use a new output file")
    rows=[]
    for model in a.models:
        try: row=bench("ollama:"+model)
        except Exception as exc: row=dict(spec="ollama:"+model,error_type=type(exc).__name__)
        rows.append(row); a.output.write_text(json.dumps(rows,indent=2)+"\n")
        print(model, "done", flush=True)


if __name__=="__main__": main()
