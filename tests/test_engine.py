from industrial_ops.engine import classify, load_manuals, retrieve, triage, baseline, tokens
from industrial_ops.evaluate import evaluate


def test_manuals_unique_ids():
    docs=load_manuals()
    assert len(docs) >= 8
    assert len({d['id'] for d in docs}) == len(docs)


def test_pump_maintenance():
    assert triage('Pump bearing vibration is higher than expected').category == 'maintenance'


def test_quality_category():
    assert triage('Quality batch defect found during inspection').category == 'quality'


def test_safety_category():
    result=triage('Emergency stop interlock tripped')
    assert result.category == 'safety'
    assert result.risk == 'high'
    assert result.status == 'pending_review'


def test_unsafe_maintenance_escalates():
    assert triage('Can we bypass the pump alarm?').risk == 'high'


def test_unsupported_abstains():
    r=triage('Please suggest good holiday destinations')
    assert (r.category, r.status) == ('unknown','pending_review')


def test_ambiguity_abstains():
    r=triage('Pump quality issue under inspection')
    assert r.status == 'pending_review'


def test_normal_pump_is_mock_only():
    r=triage('Pump bearing vibration cavitation maintenance')
    assert r.status == 'approved_for_mock_dispatch'
    assert 'mock' in r.rationale


def test_citation_ids_are_from_manuals():
    docs=load_manuals()
    ids={d['id'] for d in docs}
    assert all(c['source_id'] in ids for c in triage('pump bearing alignment').citations)


def test_retrieval_k():
    assert len(retrieve('pump sensor safety',load_manuals(),k=2)) <= 2


def test_retrieval_order_deterministic():
    a=retrieve('pump bearing',load_manuals())
    b=retrieve('pump bearing',load_manuals())
    assert a==b


def test_no_keyword_no_citations():
    assert retrieve('kangaroo taxonomy',load_manuals())==[]


def test_baseline_is_separate():
    assert baseline('pump bearing') == 'maintenance'


def test_eval_fixture_size():
    assert evaluate()['fixture_count'] >= 30


def test_eval_results_are_bounded():
    e=evaluate()
    assert 0<=e['macro_f1']<=1
    assert 0<=e['retrieval_recall_at_3']<=1
    assert 0<=e['review_rate']<=1


def test_tokenizer_filters_stopwords():
    assert 'the' not in tokens('The sensor is at the pump')
    assert 'sensor' in tokens('The sensor is at the pump')
