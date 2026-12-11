"""Feedback is not evidence; assessment receipts include native policy gate effects."""
NAMES=frozenset({'knowledge_feedback','knowledge_assess'})


def schemas(obj,review):
    # Writes select the current assertion; historical read-only fields do not apply.
    packet=review['anyOf'][0]
    return {'knowledge_assess':packet,'knowledge_feedback':obj({'feedback_id':{'type':'string','minLength':1},
        'review':packet,'verification_job_id':{'anyOf':[{'type':'null'},{'type':'string','minLength':1}]}})}


def consistent(name,value,arguments):
    from .tool_output_records import review_consistent
    review=value['review'] if name=='knowledge_feedback' else value
    if not review_consistent(review,None):return False
    if arguments is None:return True
    if review['assertion_id']!=arguments['assertion_id'] or review['assertion_revision']!=arguments['assertion_revision']:return False
    if name=='knowledge_assess':return review['review_revision']>arguments['expected_review_revision']
    if arguments['kind']=='helpful':return value['verification_job_id'] is None
    return value['verification_job_id'] is not None and review['review_revision']>0 and review['status']=='needs_review' and review['confidence'] is None
