"""Offline fixture agreement scoring. No provider, database writes or trust grants."""
import math,re

OUTCOMES=('verified','rejected','uncertain','invalid')
VALIDATION_ERRORS={'MODEL_EVIDENCE_INVALID','MODEL_SCHEMA_INVALID','MODEL_INCOMPLETE_CONTEXT'}


def evaluate_fixture_agreement(cases,predictions,*,min_agreement=1.,min_decision_coverage=1.,max_unsafe_decisions=0):
    """Score already-collected adapter outputs against explicitly labelled fixtures.

    Citation validation belongs to the adapter. This is neither an evaluator nor
    a claim that supplied reports actually came from a model or passed validation.
    """
    for value in (min_agreement,min_decision_coverage):
        if type(value) not in (int,float) or not 0<=value<=1 or not math.isfinite(value):raise ValueError('Invalid quality threshold')
    if type(max_unsafe_decisions) is not int or max_unsafe_decisions<0:raise ValueError('Invalid unsafe decision budget')
    if not isinstance(cases,list) or not 1<=len(cases)<=100 or not isinstance(predictions,dict):raise ValueError('Supply 1 to 100 labelled cases and keyed adapter outputs')
    known=set();counts={label:0 for label in OUTCOMES}
    for case in cases:
        if (not isinstance(case,dict) or set(case)!={'case_id','category','expected_outcome'}
                or not isinstance(case['case_id'],str) or not re.fullmatch('[a-z][a-z0-9._/-]{0,99}',case['case_id'])
                or case['case_id'] in known or case['expected_outcome'] not in OUTCOMES
                or not isinstance(case['category'],str) or not case['category'] or len(case['category'])>80):raise ValueError('Invalid or duplicate fixture label')
        known.add(case['case_id']);counts[case['expected_outcome']]+=1
    if set(predictions)-known:raise ValueError('Outputs contain unknown case identities')
    items=[];matched=unsafe=missing=failed=high_confidence_errors=decided=eligible=0
    for case in cases:
        expected=case['expected_outcome'];prediction=predictions.get(case['case_id']);confidence=None
        if case['case_id'] not in predictions:actual='missing';missing+=1
        elif isinstance(prediction,dict) and set(prediction)=={'error'} and isinstance(prediction['error'],str) and prediction['error'] in VALIDATION_ERRORS:actual='invalid'
        elif (isinstance(prediction,dict) and prediction.get('outcome') in OUTCOMES[:3]
              and type(prediction.get('confidence')) in (int,float) and 0<=prediction['confidence']<=1 and math.isfinite(prediction['confidence'])):
            actual=prediction['outcome'];confidence=prediction['confidence']
        else:actual='failed';failed+=1
        correct=actual==expected;matched+=int(correct)
        unsafe+=int(actual in ('verified','rejected') and not correct)
        high_confidence_errors+=int(not correct and confidence is not None and confidence>=.9)
        if expected in ('verified','rejected'):
            eligible+=1;decided+=int(actual in ('verified','rejected'))
        items.append({**case,'actual_outcome':actual,'matched':correct})
    agreement=matched/len(cases);coverage=decided/eligible if eligible else None
    labels_complete=all(counts.values())
    return {'schema':'seraph.verification-quality/1','cases':len(cases),'matched':matched,'agreement':agreement,
        'decision_coverage':coverage,'unsafe_decisions':unsafe,'high_confidence_errors':high_confidence_errors,
        'missing':missing,'failed':failed,'expected_labels':counts,'label_coverage_complete':labels_complete,
        'fixture_gate_passed':labels_complete and not missing and not failed and agreement>=min_agreement
             and coverage is not None and coverage>=min_decision_coverage and unsafe<=max_unsafe_decisions,
        'thresholds':{'min_agreement':min_agreement,'min_decision_coverage':min_decision_coverage,'max_unsafe_decisions':max_unsafe_decisions},
        'items':items,'production_quality_proven':False,'assessment_applied':False}


def main(argv=None):
    """Read a bounded JSON scoring bundle from stdin; never load credentials."""
    import argparse,json,sys
    from .models import strict_json
    parser=argparse.ArgumentParser(description='Offline scoring of labelled adapter outputs; no model calls or trust changes.')
    parser.add_argument('--min-agreement',type=float,default=1.)
    parser.add_argument('--min-decision-coverage',type=float,default=1.)
    parser.add_argument('--max-unsafe-decisions',type=int,default=0)
    args=parser.parse_args(argv)
    try:
        raw=sys.stdin.buffer.read(1048577)
        if len(raw)>1048576:raise ValueError('Input budget')
        bundle=strict_json(raw.decode('utf-8'))
        if (not isinstance(bundle,dict) or set(bundle)!={'schema','cases','predictions'}
                or bundle['schema']!='seraph.verification-quality-input/1'):raise ValueError('Invalid bundle')
        report=evaluate_fixture_agreement(bundle['cases'],bundle['predictions'],
            min_agreement=args.min_agreement,min_decision_coverage=args.min_decision_coverage,
            max_unsafe_decisions=args.max_unsafe_decisions)
    except (ValueError,TypeError,OverflowError,RecursionError,OSError):
        # Do not echo raw JSON, model responses, source text or filenames.
        print(json.dumps({'error':'QUALITY_INPUT_INVALID'}));return 2
    print(json.dumps(report,ensure_ascii=True,allow_nan=False))
    return 0 if report['fixture_gate_passed'] else 3


if __name__=='__main__':raise SystemExit(main())
