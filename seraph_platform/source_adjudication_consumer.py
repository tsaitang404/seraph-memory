"""Same durable delivery machinery, separately bound privileged source stage."""
from .source_review_consumer import SourceReviewConsumer
from .source_review_delivery import SourceReviewDelivery
class SourceAdjudicationDelivery(SourceReviewDelivery):
 REPORT_KIND='source-adjudication-report/v1'
class SourceAdjudicationConsumer(SourceReviewConsumer):
 STAGE='source-adjudicate'
 PREFIX='evidence_source_adjudication_task'
 DELIVERY_CLASS=SourceAdjudicationDelivery
