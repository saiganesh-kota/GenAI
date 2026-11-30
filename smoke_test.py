#!/usr/bin/env python3
"""Live smoke test of the REAL services. Run after `docker compose up -d neo4j` with your keys in the environment:
    python smoke_test.py
Each check prints PASS / FAIL / SKIP (SKIP = key not set). Exit code 1 if anything FAILED."""
import asyncio, json, os, sys
import procureprice as pp

res = []
def root(ex):  # async libraries wrap errors in ExceptionGroups; show the real cause
    while getattr(ex, "exceptions", None): ex = ex.exceptions[0]
    return f"{type(ex).__name__}: {str(ex)[:220]}"
def rec(name, status, detail=""):
    res.append(status); print(f"{status:5} {name}" + (f"  - {detail}" if detail else ""))


async def check_memento():
    item, sup = "smoke-test-item", "smoke.example"
    try:
        async with pp.open_store("memento") as st:
            try: await st._call("delete_entities", {"entityNames": [pp.PREFIX + item, "supplier:" + sup]})  # leftovers of an interrupted earlier run
            except Exception: pass
            await st.add(item, "https://example.com/p", 10.0, "smoke test", supplier=sup, pname="Widget")
            await st.record(item, 12.5); await st.record(item, 13.0); await st.benchmark(item, 11.0, "renegotiated")
            prices, benches, url = pp.parse(await st.get(item))
            copies = sum(1 for x in await st.items() if x["name"] == pp.PREFIX + item)
            ok = [p[1] for p in prices] == [12.5, 13.0] and benches[-1][1] == 11.0 and url == "https://example.com/p" and copies == 1
            rec("Memento + Neo4j: write, version, read back", "PASS" if ok else "FAIL", f"prices={[p[1] for p in prices]} benchmarks={[b[1] for b in benches]} copies={copies}")
            graph = json.loads(await st._call("open_nodes", {"names": [pp.PREFIX + item, "supplier:" + sup]}))
            linked = any(r.get("relationType") == "sold_by" for r in graph.get("relations", []))
            rec("Memento: supplier node + sold_by relation", "PASS" if linked else "FAIL", "" if linked else "relation missing (items still work; supplier is also stored on the item)")
            try:
                await st.delete(item); await st._call("delete_entities", {"entityNames": ["supplier:" + sup]})
                gone = await st.get(item) is None and not any(x["name"] == pp.PREFIX + item for x in await st.items())
                rec("Memento: deleting an item removes it", "PASS" if gone else "FAIL", "" if gone else "item still listed after delete")
            except Exception as ex:
                rec("Memento: deleting an item removes it", "FAIL", str(ex)[:160])
    except Exception as ex:
        hint = "  (is Neo4j running? try: docker compose up -d neo4j, then check NEO4J_URI/NEO4J_PASSWORD)" if any(w in root(ex) for w in ("connect", "ECONNREFUSED", "Neo4j")) else ""
        rec("Memento + Neo4j", "FAIL", root(ex) + hint)


def check_firecrawl():
    if not (os.environ.get("FIRECRAWL_API_KEY") or os.environ.get("FIRECRAWL_API_URL")):
        return rec("Firecrawl: structured price extraction", "SKIP", "set FIRECRAWL_API_KEY")
    try:  # books.toscrape.com is a public sandbox site built for scraping practice
        good = [p for p in pp.scrape_products("https://books.toscrape.com/") if isinstance(p.get("price"), (int, float))]
        rec("Firecrawl: structured price extraction", "PASS" if len(good) >= 5 else "FAIL", f"{len(good)} priced items, e.g. {good[:2]}")
    except Exception as ex:
        rec("Firecrawl: structured price extraction", "FAIL", f"{type(ex).__name__}: {str(ex)[:200]}")


async def check_openai():
    label = "OpenAI: API + chat tool schemas"
    if not os.environ.get("OPENAI_API_KEY"):
        return rec(label, "SKIP", "set OPENAI_API_KEY")
    try:
        from server import OPENAI_TOOLS, SYSTEM, get_client
        async with get_client() as client:
            r = await client.chat.completions.create(model=pp.MODEL, max_completion_tokens=200, tools=OPENAI_TOOLS, tool_choice="required", messages=[{"role": "system", "content": SYSTEM}, {"role": "user", "content": "Which items are above benchmark?"}])
        used = [c.function.name for c in (r.choices[0].message.tool_calls or [])]
        rec(label, "PASS" if used else "FAIL", f"model={pp.MODEL} called tools={used}")
    except Exception as ex:
        rec(label, "FAIL", pp.explain_llm_error(ex))


async def main():
    await check_memento(); check_firecrawl(); await check_openai()
    print("\n" + ("ALL LIVE CHECKS PASSED" if "FAIL" not in res else "SOME CHECKS FAILED: send me this output"))
    sys.exit(1 if "FAIL" in res else 0)

asyncio.run(main())
