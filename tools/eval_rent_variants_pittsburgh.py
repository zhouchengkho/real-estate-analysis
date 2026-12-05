"""Leave-one-out test of rent-model variants on Pittsburgh house/townhouse comps (2026-12-05: the current model won, 12.6% typical error, unbiased)."""
import glob, json, math, statistics as st, sys
sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parents[1]))
from src.candidates import parse_rent_comp
from src.rent_model import RentModel, usable_comps
R = str(__import__('pathlib').Path(__file__).resolve().parents[1]) + '/'
cfg = json.load(open(R + 'config_pittsburgh.json'))
comps = {}
for p in glob.glob(R + 'cache/rent_yany_pittsburgh_pa_*.json') + glob.glob(R + 'cache/rentlocal_*.json'):
    for c in usable_comps([parse_rent_comp(r) for r in json.load(open(p)).get('searchResults', [])]):
        if c.get('state') == 'PA' and c.get('zip'):
            comps[c['property_id']] = c
comps = list(comps.values())
HOUSE = ('single_family', 'townhomes')
houses = [c for c in comps if c['property_type'] in HOUSE]
print(len(comps), 'PA comps;', len(houses), 'houses/townhomes')

class Flag(RentModel):
    cap = 99
    def __init__(self, comps, **kw):
        self._apt = {}
        RentModel.__init__(self, comps, **kw)
    def _features(self, beds, sqft, year, z, value=None, apt=0.0):
        row = RentModel._features(self, min(beds, self.cap), sqft, year, z, value)
        return row + [apt]
# hack: inject apartment flag through a per-comp attribute by fitting with features computed from comps
def fit_flag(train, cap=99, **kw):
    class M(RentModel):
        def _features(s, beds, sqft, year, z, value=None):
            r = RentModel._features(s, min(beds, cap), sqft, year, z, value)
            return r + [s._cur]
    m = M.__new__(M)
    # fit: temporarily give each comp its flag via a generator in order
    flags = iter([0.0 if c['property_type'] in HOUSE else 1.0 for c in train])
    M._cur = property(lambda s: next(flags) if s._fitting else 0.0)
    m._fitting = True
    RentModel.__init__(m, train, **kw)
    m._fitting = False
    return m

def fit_cap(train, cap, **kw):
    class M(RentModel):
        def _features(s, beds, sqft, year, z, value=None):
            return RentModel._features(s, min(beds, cap), sqft, year, z, value)
    return M(train, **kw)

kw = dict(robust=True, band_scale=1.08)
variants = {
    'current (all comps)': lambda tr: RentModel(tr, **kw),
    'houses only': lambda tr: RentModel([c for c in tr if c['property_type'] in HOUSE], **kw),
    '+ apartment term': lambda tr: fit_flag(tr, **kw),
    '+ apartment term, beds cap 4': lambda tr: fit_flag(tr, cap=4, **kw),
    'beds cap 4 only': lambda tr: fit_cap(tr, 4, **kw),
}
RICH = {'15213', '15217', '15232', '15206', '15222', '15219', '15203'}
med_year = st.median(c['year_built'] for c in comps if c.get('year_built'))
for name, fit in variants.items():
    ratios, zone = [], []
    for h in houses:
        m = fit([c for c in comps if c is not h])
        pred = m.predict(h['beds'], h['sqft'], h.get('year_built') or med_year, h['zip'])[0]
        r = pred / h['price']; ratios.append(r)
        if h['zip'] not in RICH and pred >= 1800: zone.append(r)
    err = st.median(abs(math.log(r)) for r in ratios)
    print(f"{name:32s} all houses: bias {st.median(ratios):.2f} typical err {err*100:4.1f}% | cheap-zip, pred>=$1800 (n={len(zone)}): bias {st.median(zone) if zone else float('nan'):.2f}, >10% high {sum(r>1.1 for r in zone)}/{len(zone)}")
