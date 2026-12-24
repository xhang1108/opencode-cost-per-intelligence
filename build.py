import json, re, os
from datetime import datetime

BASE = os.path.dirname(os.path.abspath(__file__))
SRC = ('aa-models.json', 'go-limits.json')
AA = json.load(open(os.path.join(BASE,'data','aa-models.json'),encoding='utf-8'))
GO = json.load(open(os.path.join(BASE,'data','go-limits.json'),encoding='utf-8'))
# Console pay-as-you-go prices are the reference for the Go effective cost ratio.
CONSOLE_PATH = os.path.join(BASE,'data','console-prices.json')
CONSOLE = json.load(open(CONSOLE_PATH,encoding='utf-8')) if os.path.exists(CONSOLE_PATH) else {}
PLAN_PRICE = 10.0

# Console discount expiry overrides (docs note: "applies through <date>").
# Upstream pricing tables can lag the note, so enforce the published end date here.
DISCOUNT_EXPIRY = {
    'Gemini 4 Argon': '2026-11-30',
    'Gemini 4 Carbon': '2026-11-30',
    'Gemini 3.8 Flash': '2026-12-31',
    'Gemini 3.7 Flash': '2026-12-31',
    'Gemini 3.6 Flash': '2026-12-31',
}

# Snapshot date = when the source snapshots were fetched, not when this ran.
def snapshot_date():
    meta_path = os.path.join(BASE, 'data', 'fetched_at.json')
    if os.path.exists(meta_path):
        with open(meta_path, encoding='utf-8') as f:
            stamps = [v for v in json.load(f).values() if v]
        if stamps:
            return min(stamps)  # oldest half of the snapshot
    stamps = [os.path.getmtime(os.path.join(BASE,'data',f)) for f in SRC]
    return datetime.fromtimestamp(max(stamps)).strftime('%Y-%m-%d')

# Go serves Meta's Contributor mode for Muse Spark: same tokens, published at list price
# so the model's data may be used for training. AA measures cost/task at standard prices,
# so convert with the published price ratio instead of hard-coding a multiplier.
# Meta list prices, USD per 1M tokens, blended 7:2:1 cache-hit : input : output.
BLEND = (0.7, 0.2, 0.1)
STANDARD = (0.15, 1.25, 4.25)      # cached / input / output, standard mode
CONTRIBUTOR = (0.002, 0.10, 0.20)  # cached / input / output, contributor mode

def blended(price):
    return sum(w * p for w, p in zip(BLEND, price))

CONTRIBUTOR_RATIO = blended(CONTRIBUTOR) / blended(STANDARD)  # 0.0414 / 0.78 ≈ 0.053077

def go_value(v):
    """go-limits.json entry: new dict, or the old bare float/None. -> (limit, contributor, limited_regions)"""
    if isinstance(v, dict):
        return v.get('limit'), bool(v.get('contributor')), v.get('limited_regions')
    return v, False, None

def norm(s):
    return re.sub(r'[^a-z0-9]+','', (s or '').lower())

go_norm = {norm(k): (k, go_value(v)) for k, v in GO.items()}

# AA and Go list the same model under different product names. Verified against
# Go canonical_id reflection/beam-1.0-501b-a23b and AA slug reflection-beam.
GO_ALIASES = {
    # AA Beam 1.0 / Go Beam — canonical reflection/beam-1.0-501b-a23b.
    # Go renames the badge over time ("Beam Free" -> "Beam New" ...); try each.
    'beam10': ['Beam New', 'Beam Free', 'Beam'],
    # AA Tencent Hy4 / Go Hy4 — canonical tencent/hy4 (release 2026-11-03/04).
    # "New" is a Go badge, not part of the product name; match the stripped form first.
    'tencenthy4': ['Hy4', 'Hy4 New'],
    # AA Tencent Hy4 Flash / Go Hy4 flash — canonical tencent/hy4-flash (release 2026-11-30).
    # Go renamed the display name to Hy4.1 flash (same API id hy4-flash, same limit).
    'tencenthy4flash': ['Hy4.1 flash', 'Hy4 flash', 'Hy4 flash New'],
    # AA Muse Ember 1.1 (Max) / Go Muse Ember 1.1 Free — canonical meta/muse-ember-1.1
    # (AA release 2026-12-08); the "1.1 Free" suffix breaks the prefix match.
    'museember11max': ['Muse Ember 1.1 Free'],
}
# Display name override: go-limits is keyed by the badge-stripped console name,
# but the model's actual product name (as served by the API) is different.
GO_DISPLAY = {
    'beam10': 'Beam Contributor',
}

def match(name):
    n = norm(name)
    if n in GO_ALIASES:
        candidates = GO_ALIASES[n]
        if isinstance(candidates, str):
            candidates = [candidates]
        for go_name in candidates:
            gn = norm(go_name)
            if gn in go_norm:
                display = GO_DISPLAY.get(n, go_name)
                return (gn, display, go_norm[gn][1])
    # exact
    if n in go_norm:
        orig, rec = go_norm[n]
        return (n, orig, rec)
    best = None
    # Go base is prefix of AA variant
    for gn, (orig, rec) in go_norm.items():
        if len(gn) < 3: continue
        if n.startswith(gn):
            if best is None or len(gn) > len(best[0]):
                best = (gn, orig, rec)
    if best:
        return best
    # fallback: AA prefix of Go (specific Go variant)
    for gn, (orig, rec) in go_norm.items():
        if len(gn) < 3: continue
        if gn.startswith(n):
            if best is None or len(gn) > len(best[0]):
                best = (gn, orig, rec)
    return best

# Console price lookup. Keys in console-prices.json are already normalized names.
console_norm = {norm(k): v for k, v in CONSOLE.items()}
# AA Free API list price per 1M input tokens (fetch_aa.py, since 2026-11-22).
# Used to cross-check the page's struck-through list price, not as the label source.
AA_PRICE = {m['slug']: (m.get('pricing') or {}) for m in AA['models'] if m.get('pricing')}

def match_console(name):
    """Match a model to its Console price entry by normalized name.

    Caller passes the AA name (the only name available at this point). AA appends
    a reasoning tier in parentheses and sometimes a release suffix (e.g. 'DeepSeek
    V4.1 Flash 1017 (Max)'). Strip those, then require an exact normalized match.
    A plain prefix match would incorrectly give GLM-5.3's discount to the
    separate, un-discounted GLM-5.3-Flash model."""
    base = norm(re.sub(r'\s*\([^)]*\)\s*$', '', name))
    for key in (norm(name), base, re.sub(r'\d+$', '', base)):
        if key in console_norm:
            return console_norm[key]
    return None

def make_row(m, slug, used, go_name, limit, limited, source, pricing_mode, label=None, eff_override=None):
    ii = m['intelligence_index']
    cpt = m['cost_per_task']
    if eff_override is not None:
        eff = eff_override
    elif limit and limit not in (None, float('inf')):
        eff = used * (PLAN_PRICE / limit)
    else:
        eff = used
    return {
        'name': m['name'],
        'label': label or m['name'],          # chart/tooltip name; tells the two tiers apart
        'slug': slug,
        'intelligence_index': ii,
        'aa_cost_per_task': cpt,
        'aa_cost_per_task_standard': cpt,
        'aa_cost_per_task_used': used,
        'go_model': go_name,
        'go_monthly_limit': limit,
        'go_limited_regions': limited,
        'go_effective_cost_per_task': eff,
        'cost_per_intelligence_point': (eff / ii) if (eff is not None and ii) else None,
        'intelligence_per_dollar': (ii / eff) if (eff is not None and ii and eff) else None,
        'monthly_task_capacity': (PLAN_PRICE / eff) if (limit and eff) else None,
        'cost_source': source,
        'pricing_mode': pricing_mode,
        'median_output_tokens_per_second': m.get('median_output_tokens_per_second'),
        'mean_output_tokens_per_second': m.get('mean_output_tokens_per_second'),
        'release_date': m.get('release_date'),
    }

rows = []
for m in AA['models']:
    if m.get('intelligence_index') is None or m.get('cost_per_task') is None:
        continue
    hit = match(m['name'])
    if not hit:
        rows.append(make_row(m, m['slug'], m['cost_per_task'], None, None, None, 'AA provider', 'aa-standard'))
        continue
    go_name = hit[1]
    limit, contributor, limited = hit[2]
    if limit is None:
        # Go free tier: no monthly allowance and $0/task. Keep the AA list-price
        # row for reference, and add a Go row at $0 — same two-row pattern as
        # Contributor, but the cheaper side is free rather than discounted.
        rows.append(make_row(m, m['slug'], m['cost_per_task'], None, None, None, 'AA provider', 'aa-standard'))
        rows.append(make_row(m, m['slug'] + '-go-free', m['cost_per_task'], go_name, None, limited,
                             'Go (free)', 'go-free', label=go_name, eff_override=0))
        continue
    source = 'Go' if (limit and limit not in (None, float('inf'))) else 'Go (unlimited)'
    if contributor:
        # Two tiers, two rows: Meta still sells standard (what AA measured) at list price,
        # while Go sells the Contributor variant at the discounted card. Showing only one
        # hides a ~19x gap; showing both lets the reader pick.
        rows.append(make_row(m, m['slug'], m['cost_per_task'], None, None, None, 'AA provider', 'aa-standard'))
        rows.append(make_row(m, m['slug'] + '-contributor', m['cost_per_task'] * CONTRIBUTOR_RATIO,
                             go_name, limit, limited, source, 'go-contributor',
                             label=m['name'] + ' · Contributor'))
    else:
        rows.append(make_row(m, m['slug'], m['cost_per_task'], go_name, limit, limited, source, 'go-standard'))

# The discount is derived from the actual Console price against a reference price,
# not from the page's "(N% off)" label. Reference order: AA list price per 1M input
# tokens when it agrees with the page's struck-through price (within 5pp), else the
# page's own list price, else the label as a last resort. The resulting ratio applies
# to the Go effective cost only: the monthly allowance is unchanged, so the same task
# consumes that fraction of it. The AA list price (Original price) is never discounted.
def console_discount(entry, base_slug):
    """-> (ratio, source) or None. ratio = fraction of the reference price still paid."""
    if not entry:
        return None
    actual = entry.get('input')
    ref_page = entry.get('list_input')
    aa_in = (AA_PRICE.get(base_slug) or {}).get('price_1m_input_tokens')
    if not actual or actual <= 0:
        return None
    ratio_page = actual / ref_page if (ref_page and ref_page > 0) else None
    pct_page = 1 - ratio_page if (ratio_page is not None and ratio_page < 1) else None
    ratio_aa = actual / aa_in if (aa_in and aa_in > 0) else None
    pct_aa = 1 - ratio_aa if (ratio_aa is not None and ratio_aa < 1) else None
    if pct_aa is not None and (pct_page is None or abs(pct_aa - pct_page) <= 0.05):
        ratio, source = ratio_aa, 'aa'
    elif ref_page and ref_page > 0:
        ratio, source = actual / ref_page, 'page'
    elif entry.get('label_pct'):
        ratio, source = 1 - entry['label_pct'] / 100, 'label'
    else:
        return None
    if ratio >= 0.97 or ratio >= 1 or ratio <= 0:  # discount under 3% is noise
        return None
    return ratio, source

for r in rows:
    # Only Go standard tiers are discountable; Contributor and free rows never are.
    in_scope = r['go_model'] and r['pricing_mode'] == 'go-standard'
    entry = match_console(r['name']) if in_scope else None
    base_slug = r['slug']
    for suffix in ('-contributor', '-go-free'):
        if base_slug.endswith(suffix):
            base_slug = base_slug[:-len(suffix)]
    expired = (r.get('go_model') in DISCOUNT_EXPIRY and
               snapshot_date() >= DISCOUNT_EXPIRY[r.get('go_model')])
    hit = None if expired else console_discount(entry, base_slug)
    if hit:
        ratio, source = hit
        eff = r['go_effective_cost_per_task']
        pct = round((1 - ratio) * 100)
        r['console_discount_pct'] = pct
        r['console_discount_ratio'] = ratio
        r['console_discount_source'] = source
        # Money follows the quoted integer percentage, as the label-driven build did,
        # so the snapshot stays byte-identical at pct 60/50 (eff * 0.4, eff * 0.5).
        r['go_effective_cost_per_task_discounted'] = eff * (1 - pct / 100) if eff is not None else None
    else:
        r['console_discount_pct'] = None
        r['console_discount_ratio'] = None
        r['console_discount_source'] = None
        r['go_effective_cost_per_task_discounted'] = None

rows.sort(key=lambda r: r['cost_per_intelligence_point'])

# Guard: a Go model that did not land in merged.json must never be dropped
# silently. Known cases with no AA score to chart are allowlisted below
# (verified against aa-models.json); anything else fails the build so CI
# turns red until it is aliased or explicitly allowlisted with a reason.
KNOWN_NO_AA_SCORE = {
    # name -> (AA status shown on the site, note when the status alone is ambiguous)
    'Iceman Free': ('No AA entry', ''),
    'LongCat-2.5': ('No AA entry', 'AA has 2.0 only, unscored'),
    'Muse Spark 1.2': ('AA entry unscored', ''),
    'Qwen3.7 Plus': ('AA entry unscored', ''),
    'SubQ Savant 1.4': ('No AA entry', ''),
    'DeepSeek V4 Pro': ('AA entry unscored', ''),
    'GPT-5.6 Luna': ('AA entry unscored', ''),
    'Gemini 4 Argon': ('AA entry unscored', ''),
    'MiMo-V2.6-Flash': ('AA entry unscored', ''),
    'MiniMax M3.1 Flash': ('AA entry unscored', ''),
    'MiniMax-M3': ('AA entry unscored', ''),
    'Qwen3.8 Flash': ('AA entry unscored', ''),
    'Qwen3.8 Max': ('AA entry unscored', ''),
    'GLM-5.3': ('AA entry unscored', ''),
    'Kimi K3': ('AA entry unscored', ''),
}

# Go tiers deliberately unlisted anywhere (neither merged rows nor aa_missing):
# same AA model as the base listing, only the Go allowance/serving differs.
GO_EXCLUDED = {
    'DeepSeek V4.1 Flash 1214 Fast',
    'GLM-5.3 Fast',
    'Kimi K3.1 Pro Fast',
}
go_in_merged = {r.get('go_model') for r in rows if r.get('go_model')}
# A Go model counts as captured only on an exact go_model match, plus the one
# renamed display ("Beam" -> "Beam Contributor" via GO_DISPLAY). A prefix
# match swallows siblings: GLM-5.3-Flash captured GLM-5.3 (and Kimi K3.1 Pro
# captured Kimi K3), hiding both from aa_missing once AA left them unscored.
go_in_merged_norm = {norm(v) for v in go_in_merged}
uncaptured = sorted(g for g in GO
                    if norm(g) not in go_in_merged_norm
                    and norm(g) + 'contributor' not in go_in_merged_norm)
if uncaptured:
    print('uncaptured Go models:', ', '.join(uncaptured))
scored_aa = [m for m in AA['models']
             if m.get('intelligence_index') is not None and m.get('cost_per_task') is not None]
TIER_SUFFIXES = ('nonreasoning', 'reasoning', 'xhigh', 'high', 'medium', 'low', 'minimal', 'max')
def slug_base(slug):
    s = norm(slug)
    changed = True
    while changed:
        changed = False
        for suf in TIER_SUFFIXES:
            if s.endswith(suf) and len(s) > len(suf):
                s = s[:-len(suf)]
                changed = True
    return s
# Require tier-stripped slug equality: a substring match would credit
# GLM-5.3-Flash's score to GLM-5.3.
actionable = [g for g in uncaptured
              if any(slug_base(m['slug']) == norm(g) for m in scored_aa)]
# Fail on any uncaptured model not allowlisted above, and on an allowlisted
# model that has since gained a slug-detectable AA score (needs an alias now).
unknown = [g for g in uncaptured if g not in KNOWN_NO_AA_SCORE and g not in GO_EXCLUDED]
alert = sorted(set(unknown) | {g for g in actionable if g in KNOWN_NO_AA_SCORE})
if alert:
    print('ACTION REQUIRED - uncaptured Go models need an alias or a KNOWN_NO_AA_SCORE entry:', ', '.join(alert))
    raise SystemExit(1)

# Go models with no AA score cannot be charted (no Intelligence Index or
# cost/task), but they are real Go offerings — publish them as a separate
# aa_missing list instead of dropping them silently. Reaching this point
# means every uncaptured model is allowlisted above or excluded via GO_EXCLUDED.
aa_missing = []
for g in sorted(uncaptured):
    if g not in KNOWN_NO_AA_SCORE:
        continue
    status, note = KNOWN_NO_AA_SCORE[g]
    limit, contributor, limited = go_value(GO[g])
    aa_missing.append({
        'name': g,
        'go_monthly_limit': limit,
        'contributor': contributor,
        'go_limited_regions': limited,
        'aa_status': status,
        'aa_note': note,
    })

with open(os.path.join(BASE,'data','merged.json'),'w',encoding='utf-8') as f:
    json.dump({'intelligence_index_version': AA.get('intelligence_index_version'), 'plan_price': PLAN_PRICE,
               'snapshot_date': snapshot_date(), 'build_date': datetime.now().strftime('%Y-%m-%d'), 'rows': rows,
               'aa_missing': aa_missing}, f, ensure_ascii=False, indent=2)

print('total scored:', len(rows))
print('Go:', sum(1 for r in rows if r['cost_source'].startswith('Go')))
print('AA provider:', sum(1 for r in rows if r['cost_source']=='AA provider'))
print('aa_missing (Go, no AA score):', len(aa_missing))
_disc = [r for r in rows if r['console_discount_ratio'] is not None]
if _disc:
    _src = {s: sum(1 for r in _disc if r['console_discount_source'] == s) for s in ('aa', 'page', 'label')}
    _lo = min(r['console_discount_ratio'] for r in _disc)
    _hi = max(r['console_discount_ratio'] for r in _disc)
    print(f'discounts: {len(_disc)} rows (source aa {_src["aa"]} / page {_src["page"]} / '
          f'label {_src["label"]}, ratio {_lo:.3f}-{_hi:.3f})')
else:
    print('discounts: 0 rows')
print('snapshot:', snapshot_date())
