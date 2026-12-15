"""Run the batch HTTP API in an isolated local server. Live calls require --live."""
import argparse
import json
from pathlib import Path
from threading import Thread
from time import sleep, monotonic
from urllib.request import Request, urlopen

from dotenv import load_dotenv
from ticket_triage.dashboard import make_server, ROOT

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--live",action="store_true",help="Use both configured providers, which may incur charges.")
    p.add_argument("--output",type=Path,help="Save detailed, synthetic batch results to a local JSON file.")
    args=p.parse_args()
    load_dotenv(ROOT/".env")
    csv=(ROOT/"examples"/"batch-tickets.csv").read_text()
    model_ids=["baseline","openai","anthropic"] if args.live else ["baseline"]
    with make_server(0) as server:
        thread=Thread(target=server.serve_forever,daemon=True)
        thread.start()
        base=f"http://127.0.0.1:{server.server_port}"
        def request(path,payload=None):
            r=Request(base+path,data=json.dumps(payload).encode() if payload is not None else None,
                      headers={"Content-Type":"application/json","X-Triage-Request":"1"})
            with urlopen(r,timeout=10) as response:
                return json.load(response)
        try:
            validated=request("/api/batch/validate",{"csv":csv})
            job=request("/api/batch/start",{"csv":csv,"models":model_ids,"confirm_live":args.live})
            print(f"Running {validated['total']} synthetic tickets × {len(model_ids)} models.",flush=True)
            deadline=monotonic()+1200
            prev=-1
            while job["status"]=="running":
                if monotonic()>deadline:
                    request("/api/batch/"+job["job_id"]+"/cancel",{})
                    raise TimeoutError("Batch did not complete before timeout; requested cancellation.")
                sleep(.7)
                job=request("/api/batch/"+job["job_id"])
                if job["completed"]!=prev:
                    prev=job["completed"]
                    print(f"Progress: {prev}/{job['total']}",flush=True)
            if args.output:
                args.output.parent.mkdir(parents=True,exist_ok=True)
                args.output.write_text(json.dumps(job,indent=2,ensure_ascii=False)+"\n")
            assert job["status"]=="completed",job["status"]
            assert job["completed"]==validated["total"]
            for m in job["summary"]:
                print(f"{m['label']}: valid {m['valid']}/{m['attempted']}; category {m['category_accuracy']}%; priority {m['priority_accuracy']}%; exact {m['joint_accuracy']}%; mean valid time {m['avg_elapsed_ms']} ms",flush=True)
            assert all(m["failed"]==0 for m in job["summary"]), "One or more providers failed; detailed output retained if requested."
        finally:
            server.shutdown();thread.join()
if __name__=="__main__":
    main()
