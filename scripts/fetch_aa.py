"""Fetch Artificial Analysis language models (Free tier) into data/aa-models.json.

Endpoint: GET /api/v2/language/models/free  (header: x-api-key)
Free tier already exposes cost_per_task.total_cost, which is all this page needs.

Performance: the legacy `performance` block returns null from 2026-12-10;
read `performance_v3` (mean output speed) instead, falling back to the legacy
median only while it still has data.
"""

import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL = 'https://artificialanalysis.ai/api/v2/language/models/free'
OUT = os.path.join(BASE, 'data', 'aa-models.json')
META = os.path.join(BASE, 'data', 'fetched_at.json')
MIN_SCORED = 100
# Exit code handled by the refresh workflow: upstream index rollout is partial,
# keep the previous snapshot and let the next scheduled run retry.
EXIT_INDEX_ROLLOUT = 75


def snapshot_coverage(path):
    """Previous snapshot's (version, scored count), or (None, 0) if unreadable."""
    if not os.path.exists(path):
        return None, 0
    try:
        with open(path, encoding='utf-8') as f:
            prev = json.load(f)
    except (OSError, ValueError):
        return None, 0
    prev_scored = sum(
        1 for m in prev.get('models') or []
        if m.get('intelligence_index') is not None and m.get('cost_per_task') is not None
    )
    return prev.get('intelligence_index_version'), prev_scored


def today():
    """Calendar date in Asia/Taipei (UTC+8, no DST) so CI and local runs agree."""
    return (datetime.now(timezone.utc) + timedelta(hours=8)).date().isoformat()


def get(page):
    req = urllib.request.Request(
        f'{URL}?page={page}',
        headers={'x-api-key': os.environ['AA_API_KEY'], 'accept': 'application/json'},
    )
    with urllib.request.urlopen(req, timeout=60) as res:
        return json.load(res)


def main():
    models, version, page = [], None, 1
    while True:
        body = get(page)
        version = version or body.get('intelligence_index_version')
        for m in body.get('data') or []:
            cost = (m.get('artificial_analysis_intelligence_index_cost') or {}).get('cost_per_task') or {}
            perf_v3 = m.get('performance_v3') or {}
            perf_old = m.get('performance') or {}
            models.append({
                'name': m['name'],
                'slug': m['slug'],
                'intelligence_index': (m.get('evaluations') or {}).get('artificial_analysis_intelligence_index'),
                'cost_per_task': cost.get('total_cost'),
                'pricing': m.get('pricing'),  # list price per 1M tokens; baseline for Go discounts
                'median_output_tokens_per_second': perf_v3.get('mean_output_tokens_per_second',
                                                              perf_old.get('median_output_tokens_per_second')),
                'mean_output_tokens_per_second': perf_v3.get('mean_output_tokens_per_second'),
                'release_date': m.get('release_date'),
            })
        paging = body.get('pagination') or {}
        if not paging.get('has_more'):
            break
        page += 1
        if page > 20:
            sys.exit('aa: pagination did not terminate')

    models.sort(key=lambda m: m['slug'])
    scored = [m for m in models if m['intelligence_index'] is not None and m['cost_per_task'] is not None]
    if len({m['slug'] for m in models}) != len(models):
        sys.exit('aa: duplicate slugs in response')
    if version is None:
        sys.exit('aa: intelligence_index_version missing')
    if len(scored) < MIN_SCORED:
        prev_version, prev_scored = snapshot_coverage(OUT)
        if (prev_version is not None and str(prev_version) != str(version)
                and prev_scored and len(scored) < prev_scored * 0.9):
            print(f'aa: index v{prev_version} -> v{version} rollout incomplete '
                  f'({len(scored)} scored vs {prev_scored} in previous snapshot); '
                  f'keeping previous snapshot', flush=True)
            sys.exit(EXIT_INDEX_ROLLOUT)
        sys.exit(f'aa: only {len(scored)} scored models, expected >= {MIN_SCORED} — refusing to overwrite')

    with open(OUT, 'w', encoding='utf-8') as f:
        json.dump({'intelligence_index_version': version, 'models': models}, f, ensure_ascii=False, indent=2)

    meta = {}
    if os.path.exists(META):
        with open(META, encoding='utf-8') as f:
            meta = json.load(f)
    meta['aa'] = today()
    with open(META, 'w', encoding='utf-8') as f:
        json.dump(meta, f, indent=2)

    print(f'aa: {len(models)} models, {len(scored)} scored, II v{version}')


if __name__ == '__main__':
    main()
