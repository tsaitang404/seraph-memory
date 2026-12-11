"""Private bounded quote journal on the existing durable delivery implementation."""
import json,re
from .verification_delivery import VerificationDelivery
from .client import ClientError
from .privacy import credential_like

class SourceReviewDelivery(VerificationDelivery):
 REPORT_KIND='source-review-report/v1'
 @classmethod
 def _payload(cls,args):
  if (type(args) is not dict or set(args)!={'job_id','fencing_token','binding_digest','verdict','quotes','reason'}
      or type(args['job_id']) is not str or not args['job_id'] or len(args['job_id'])>200
      or type(args['fencing_token']) is not int or args['fencing_token']<1
      or type(args['binding_digest']) is not str or re.fullmatch('[0-9a-f]{64}',args['binding_digest']) is None
      or args['verdict'] not in ('supports','contradicts','insufficient')
      or type(args['quotes']) is not list or len(args['quotes'])>10 or any(type(q) is not str or not q.strip() or len(q)>1000 or credential_like(q) for q in args['quotes'])
      or len(set(args['quotes']))!=len(args['quotes']) or args['quotes']!=sorted(args['quotes']) or args['verdict']!='insufficient' and not args['quotes']
      or type(args['reason']) is not str or not args['reason'].strip() or len(args['reason'])>1500 or args['reason']!=args['reason'].strip() or credential_like(args['reason'])):raise ClientError('DELIVERY_ARGUMENTS_INVALID')
  payload=json.dumps(args,sort_keys=True,ensure_ascii=False,allow_nan=False)
  if len(payload.encode())>65536:raise ClientError('DELIVERY_ARGUMENTS_INVALID')
  return payload
