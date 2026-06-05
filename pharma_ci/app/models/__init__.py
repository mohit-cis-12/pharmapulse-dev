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
    # workflows
    "Workflow",
    "WorkflowRun",
    # email
    "EmailSuppression",
    # tier-2 intelligence
    "LandscapeTrial",
    "Catalyst",
    "Signal",
    # ai config
    "AIModelConfig",
    # chatbot
    "ChatbotConversation",
    # feed filter
    "FeedFilterConfig",
    # source allowlist
    "SourceAllowlist",
]
