from pathlib import Path
from decimal import Decimal
import json
from jsonschema import Draft202012Validator, FormatChecker
root = Path(__file__).resolve().parents[1] / 'contracts'
schema = json.loads((root / 'snapshot.schema.json').read_text())
fixture = json.loads((root / 'fixtures/snapshot.mock.json').read_text())
Draft202012Validator.check_schema(schema)
Draft202012Validator(schema, format_checker=FormatChecker()).validate(fixture)
assert fixture['mode'] == 'MOCK' and fixture['source'] == 'synthetic'
assert len({row['strike'] for row in fixture['chain']}) == len(fixture['chain'])
for key, side in [('best_ce', 'ce'), ('best_pe', 'pe')]:
    c = fixture[key]
    if c:
        row = next(x for x in fixture['chain'] if x['strike'] == c['strike'])
        assert c['symbol'] == row[side]['symbol'] and c['expiry'] == fixture['expiry']
for case in json.loads((root / 'fixtures/calculator_cases.json').read_text()):
    d = Decimal(case['exit']) - Decimal(case['entry'])
    gross = d * case['lot_size'] * case['lots'] * (1 if case['side'] == 'LONG' else -1)
    assert gross == Decimal(case['gross']), case['name']
    assert gross - Decimal(case['fees']) == Decimal(case['net']), case['name']
print('PASS: JSON schema, synthetic snapshot, candidate identity, 4 calculator cases')
