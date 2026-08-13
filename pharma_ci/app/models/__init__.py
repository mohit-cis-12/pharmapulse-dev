"""ORM model package.

Importing this package registers every model on ``Base.metadata`` — Alembic and
``Base.metadata.create_all`` both rely on that side effect.
"""
from app.models.ai_config import AIModelConfig
from app.models.chatbot import ChatbotConversation
from app.models.feed_filter import FeedFilterConfig
from app.models.source_allowlist import SourceAllowlist
from app.models.alert import (
    Alert,
    AlertStatus,
    AlertType,
    ArticleAlertOutput,
    EmailLog,
    EmailStatus,
    AlertEvaluation,
    PriorityRuleWeight,
    ReviewAction,
    ReviewActionType,
)
from app.models.article import (
    Article,
    ArticleEntity,
    ArticleStatus,
    DedupLevel,
    EntitySource,
    EntityType,
    FilterStage,
)
from app.models.article_feed import ArticleFeed
from app.models.document import (
    ExtractionMethod,
    ExtractionStatus,
    RawDocument,
)
from app.models.enrichment import (
    ArticleAIAnalysis,
    ArticleEmbedding,
    ArticleFilterLog,
    FilterLogStage,
    FilterResult,
    Priority,
    PriorityLLMSignal,
)
from app.models.feed_config import (
    AlertTopic,
    FeedAlertCriterion,
    FeedAlertFilter,
    FeedRecipient,
    KeywordRule,
)
from app.models.intelligence import Catalyst, LandscapeTrial, Signal
from app.models.user_indication_assignment import UserIndicationAssignment
from app.models.trial_indication import TrialIndication
from app.models.registry_refs import TrialRegistryRef
from app.models.resolution import (
    CanonicalEntity,
    EntityMerge,
    EntitySymbology,
    ResolutionQueueItem,
)
from app.models.graph import KgEdge, KgNode
from app.models.forecast import ForecastPrior, HistoricalTrial, Prediction
from app.models.event import CuratedEvent
from app.models.feed_view import FeedMute, FeedView
from app.models.trial_change import TrialChange, TrialVersion
from app.models.live_event import (
    LiveArtifact,
    LiveAudioChunk,
    LiveEvent,
    LiveMarker,
    LiveSession,
    LiveShipLog,
    LiveSlide,
    LiveTranscriptSegment,
)
from app.models.transcription_config import TranscriptionConfig
from app.models.source import (
    CrawlRunStatus,
    ScrapingMethod,
    Source,
    SourceCrawlRun,
    SourceStatus,
    SourceType,
)
from app.models.user import (
    AliasEntityType,
    EntityAlias,
    EntityFollow,
    Keyword,
    User,
    UserRole,
    Watchlist,
)
from app.models.workflow import Workflow, WorkflowRun
from app.models.email_suppression import EmailSuppression
from app.models.entity_intel import EntityIntel
from app.models.user import SavedSearch  # noqa: E402 (EntityFollow's module; re-import the new model)

__all__ = [
    # source
    "Source",
    "SourceCrawlRun",
    "SourceType",
    "ScrapingMethod",
    "SourceStatus",
    "CrawlRunStatus",
    # document
    "RawDocument",
    "ExtractionMethod",
    "ExtractionStatus",
    # article
    "Article",
    "ArticleEntity",
    "ArticleStatus",
    "FilterStage",
    "DedupLevel",
    "EntityType",
    "EntitySource",
    # article→feed membership (P2-A1, authoritative plane)
    "ArticleFeed",
    # enrichment
    "ArticleFilterLog",
    "ArticleAIAnalysis",
    "ArticleEmbedding",
    "FilterLogStage",
    "FilterResult",
    "Priority",
    "PriorityLLMSignal",
    # alert
    "PriorityRuleWeight",
    "AlertEvaluation",
    "Alert",
    "ArticleAlertOutput",
    "ReviewAction",
    "EmailLog",
    "AlertType",
    "AlertStatus",
    "ReviewActionType",
    "EmailStatus",
    # user
    "User",
    "Watchlist",
    "EntityFollow",
    "SavedSearch",
    "Keyword",
    "EntityAlias",
    "UserRole",
    "AliasEntityType",
    # feed config
    "FeedRecipient",
    "KeywordRule",
    "AlertTopic",
    "FeedAlertCriterion",
    "FeedAlertFilter",
    "UserIndicationAssignment",
    # feed redesign (views + muted shelf)
    "FeedView",
    "FeedMute",
    # trial change intelligence
    "TrialVersion",
    "TrialChange",
    # CI Scientists Live — event capture
    "LiveEvent",
    "LiveSession",
    "LiveAudioChunk",
    "LiveTranscriptSegment",
    "LiveSlide",
    "LiveMarker",
    "LiveArtifact",
    "LiveShipLog",
    "TranscriptionConfig",
    # workflows
    "Workflow",
    "WorkflowRun",
    # email
    "EmailSuppression",
    # tier-2 intelligence
    "LandscapeTrial",
    "Catalyst",
    "Signal",
    # trial→indication membership (P2-A7, authoritative trial plane)
    "TrialIndication",
    # multi-registry coverage (D11 P075-S001)
    "TrialRegistryRef",
    # entity resolution + symbology (D10 P068/P069)
    "CanonicalEntity",
    "EntitySymbology",
    "EntityMerge",
    "ResolutionQueueItem",
    # graph memory (knowledge graph)
    "KgNode",
    "KgEdge",
    # forecast priors + ledger + historical corpus
    "ForecastPrior",
    "Prediction",
    "HistoricalTrial",
    # curated event-history (the moat)
    "CuratedEvent",
    # ai config
    "AIModelConfig",
    # chatbot
    "ChatbotConversation",
    # feed filter
    "FeedFilterConfig",
    # source allowlist
    "SourceAllowlist",
]
