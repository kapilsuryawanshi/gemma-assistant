"""Shows and checks the pages that a model keeps for made-up projects (projectpages.py), with real calls to Ollama.
Not part of the test run.

    python tests/eval_projectpages.py --model gemma4:e4b [--project Northwind]
"""

import argparse
import re
import time
from pathlib import Path

import eval_knowledge
from ollama_client import ollama_json

# what has to be on the page, and what may not be there
SAYS = {
    "Northwind": (["postpone[^\\n]*six weeks|six weeks[^\\n]*postpone", "country code", "postal code", "fallback", "Ravi|Hanna"], ["Keycloak", "Zebra"]),
    "Portal": (["Keycloak", "free|Auth0", "no mobile app|mobile app[^\\n]*(?:not|no)", "PDF", "demo"], ["Honeywell", "country code"]),
    "Warehouse": (["Leipzig", "Zebra", "cold store"], ["Keycloak", "country code"]),
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="gemma4:e4b")
    parser.add_argument("--project")
    parser.add_argument("--keep", help="a folder to copy the pages to, for eval_knowledge.py --pages")
    args = parser.parse_args()
    a = eval_knowledge.build(args.model)
    a.knowledge.prepare()
    pages, calls, started = a.project_pages, 0, time.time()
    while todo := pages._next():
        if args.project and todo[1] != args.project:
            pages._change(todo[1], off=True) if todo[0] == "page" else pages._judge(lambda *_: {"kind": "other"}, *todo[1:])
            continue
        t = time.time()
        pages.work(lambda prompt, schema: ollama_json(args.model, prompt, schema))
        calls += 1
        print(f"{todo[0]} {todo[1]}: {len(todo[2])} pieces, {time.time() - t:.0f}s", flush=True)
    right = asked = 0
    for name, page, path, _ in pages.all():
        text = path.read_text(encoding="utf-8")
        print("\n" + text)
        if args.keep:
            Path(args.keep).mkdir(parents=True, exist_ok=True)
            (Path(args.keep) / path.name).write_text(text, encoding="utf-8")
        wanted, wrong = SAYS.get(name, ([], []))
        checks = [(w, bool(re.search(w, text, re.I))) for w in wanted] + [(f"not {w}", not re.search(w, text, re.I)) for w in wrong]
        right, asked = right + sum(ok for _, ok in checks), asked + len(checks)
        print("   ".join(f"{'ok' if ok else 'MISS'} {w}" for w, ok in checks))
    print(f"\n{right} of {asked} right, {calls} calls in {time.time() - started:.0f}s; names judged: {pages._state()['kinds']}")


if __name__ == "__main__":
    main()
