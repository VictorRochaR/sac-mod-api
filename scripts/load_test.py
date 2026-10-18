"""Load test for a running API. Prints a Markdown report.

    python load_test.py --base-url http://api:8000 --llm-url http://mock-llm:9000/v1 \
        --levels 1,10,25,50 --seconds 20 --label "1 worker"

Workload per virtual user (closed loop, no think time): 55% chat with varied questions,
25% chat repeating a small set of questions (cache hits), 20% review submissions.
"""

import argparse
import asyncio
import csv
import io
import itertools
import random
import statistics
import time
from collections import defaultdict

import httpx

CATEGORIES = ["Mochila", "Tenis", "Garrafa", "Camiseta", "Fone", "Relogio", "Carteira", "Bone", "Meia", "Jaqueta",
              "Notebook", "Mouse", "Teclado", "Cadeira", "Luminaria", "Caneca", "Toalha", "Travesseiro", "Panela", "Faca"]
COLORS = ["Azul", "Verde", "Preto", "Branco", "Vermelho", "Cinza", "Roxo", "Laranja", "Rosa", "Marrom"]
REPEATED_QUESTIONS = [
    "qual o prazo de entrega?", "como funciona a troca?", "voces aceitam pix?",
    "tem garantia?", "qual o preco da mochila azul?",
]
REVIEWS = ["Chegou rapido e funciona muito bem, recomendo.", "Produto de boa qualidade pelo preco.",
           "A cor desbotou depois de duas lavagens, decepcionante.", "Excelente custo beneficio, voltarei a comprar."]


def build_catalog() -> bytes:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["nome", "descricao", "preco", "prazo"])
    for n, (cat, color) in enumerate(itertools.product(CATEGORIES, COLORS)):
        writer.writerow([f"{cat} {color}", f"{cat} na cor {color.lower()}, modelo {n}, garantia de 12 meses", f"{50 + n * 3}.90", f"{2 + n % 6} dias uteis"])
    return out.getvalue().encode()


def pick_request(rng: random.Random):
    roll = rng.random()
    if roll < 0.55:
        cat, color = rng.choice(CATEGORIES), rng.choice(COLORS)
        return "chat_varied", "/v1/chat", {"question": f"quanto custa {cat.lower()} {color.lower()} e qual o prazo? {rng.randint(0, 99999)}"}
    if roll < 0.80:
        return "chat_repeated", "/v1/chat", {"question": rng.choice(REPEATED_QUESTIONS)}
    return "review", "/v1/reviews", {"text": rng.choice(REVIEWS), "product_id": "p1", "rating": 4}


async def virtual_user(client, headers, deadline, results, seed):
    rng = random.Random(seed)
    while time.monotonic() < deadline:
        kind, path, body = pick_request(rng)
        started = time.monotonic()
        try:
            response = await client.post(path, json=body, headers=headers)
            status = response.status_code
            if kind.startswith("chat") and status == 200 and response.json().get("cached"):
                kind = "chat_cached"
        except httpx.HTTPError as exc:
            status = type(exc).__name__
        results.append((kind, status, time.monotonic() - started))


def percentile(sorted_values, p):
    return sorted_values[min(len(sorted_values) - 1, int(p / 100 * len(sorted_values)))]


async def run_level(base_url, headers, concurrency, seconds):
    results: list[tuple[str, object, float]] = []
    limits = httpx.Limits(max_connections=concurrency + 5)
    async with httpx.AsyncClient(base_url=base_url, timeout=60, limits=limits) as client:
        deadline = time.monotonic() + seconds
        await asyncio.gather(*(virtual_user(client, headers, deadline, results, seed=i) for i in range(concurrency)))
    return results


def report_level(concurrency, seconds, results):
    ok = [r for r in results if r[1] in (200, 201)]
    errors: dict[object, int] = defaultdict(int)
    for _, status, _ in results:
        if status not in (200, 201):
            errors[status] += 1
    error_rate = 100 * sum(errors.values()) / max(1, len(results))
    lat = sorted(r[2] * 1000 for r in ok)
    if lat:
        row = (
            f"| {concurrency} | {len(results)} | {len(results) / seconds:.1f} | {error_rate:.1f}% "
            f"| {percentile(lat, 50):.0f} | {percentile(lat, 95):.0f} | {percentile(lat, 99):.0f} |"
        )
    else:
        row = f"| {concurrency} | {len(results)} | 0 | 100% | - | - | - |"
    by_kind = defaultdict(list)
    for kind, _, taken in ok:
        by_kind[kind].append(taken * 1000)
    detail = ", ".join(
        f"{k}: n={len(v)} p50={statistics.median(v):.0f}ms p95={percentile(sorted(v), 95):.0f}ms"
        for k, v in sorted(by_kind.items())
    )
    return row, detail, dict(errors)


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--llm-url", required=True, help="OpenAI-compatible base URL the API will call (the mock)")
    parser.add_argument("--platform-key", default="dev-platform-key")
    parser.add_argument("--levels", default="1,10,25,50")
    parser.add_argument("--seconds", type=int, default=20)
    parser.add_argument("--label", default="")
    args = parser.parse_args()

    async with httpx.AsyncClient(base_url=args.base_url, timeout=120) as client:
        tenant = (await client.post("/platform/tenants", json={"name": f"carga {int(time.time())}"},
                                    headers={"Authorization": f"Bearer {args.platform_key}"})).json()
        admin = {"Authorization": f"Bearer {tenant['admin_key']['key']}"}
        await client.put("/v1/llm", headers=admin, json={"base_url": args.llm_url, "api_key": "mock", "model": "mock"})
        upload = await client.post("/v1/documents", headers=admin, files={"file": ("catalogo.csv", build_catalog(), "text/csv")})
        public = (await client.post("/v1/keys", headers=admin, json={"name": "carga", "scope": "public"})).json()
        headers = {"Authorization": f"Bearer {public['key']}"}
        chunks = upload.json()["chunk_count"]
        for _ in range(3):  # warm up: loads the embedding model in every worker
            await client.post("/v1/chat", headers=headers, json={"question": "aquecimento"})

        print(f"### {args.label}\n")
        print(f"Catalog: {chunks} products (one chunk each). Duration per level: {args.seconds}s.\n")
        print("| Concurrent users | Requests | Req/s | Errors | p50 ms | p95 ms | p99 ms |")
        print("|---|---|---|---|---|---|---|")
        details = []
        for level in [int(x) for x in args.levels.split(",")]:
            results = await run_level(args.base_url, headers, level, args.seconds)
            row, detail, errors = report_level(level, args.seconds, results)
            print(row, flush=True)
            details.append(f"- {level} users: {detail}" + (f" | errors: {errors}" if errors else ""))
        print("\nLatency by request type:\n")
        print("\n".join(details))

        summary = (await client.get("/v1/interactions/summary", headers=admin)).json()
        print("\nOutcomes recorded by the API:\n")
        for s in summary:
            print(f"- {s['kind']}/{s['outcome']}: {s['count']} (mean {s['avg_latency_ms']} ms)")


asyncio.run(main())
