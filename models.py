"""
Pydantic models for NextGen ATLAS AI application.
"""
from datetime import datetime
from enum import Enum
from typing import Any, Optional
from pydantic import BaseModel, Field, HttpUrl, EmailStr


class MissionTrack(str, Enum):
    MEDICAL_HEALTHCARE_AI = "medical_healthcare_ai"
    BROAD_AI_DATA_ANNOTATION = "broad_ai_data_annotation"
    CROSS_INDUSTRY_STAFFING_TECH = "cross_industry_staffing_tech"


class MissionStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    LIVE_RESEARCH_FAILED = "live_research_failed"


class OrganizationStage(str, Enum):
    DISCOVERED = "discovered"
    QUALIFIED = "qualified"
    DRAFT_READY = "draft_ready"
    APPROVED_SENT = "approved_sent"
    REPLIED = "replied"
    MEETING = "meeting"
    PROPOSAL = "proposal"
    WON = "won"
    ARCHIVED = "archived"


class EpistemicCategory(str, Enum):
    VERIFIED_FACT = "verified_fact"
    EVIDENCE_BASED_INTERPRETATION = "evidence_based_interpretation"
    POTENTIAL_OPPORTUNITY = "potential_opportunity"
    UNCONFIRMED_ASSUMPTION = "unconfirmed_assumption"
    RECOMMENDATION = "recommendation"


class ContactType(str, Enum):
    CORPORATE_GENERIC = "corporate_generic"
    DECISION_MAKER_PUBLIC = "decision_maker_public"


class OutreachChannel(str, Enum):
    EMAIL = "email"
    LINKEDIN = "linkedin"


class ApprovalStatus(str, Enum):
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    SENT = "sent"


class FollowUpStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    COMPLETED = "completed"
    DISMISSED = "dismissed"


class ActorType(str, Enum):
    ATLAS_AGENT = "ATLAS_AGENT"
    FOUNDER = "FOUNDER"


class AutonomyMode(str, Enum):
    DRAFT_ONLY_APPROVAL_REQUIRED = "DRAFT_ONLY_APPROVAL_REQUIRED"


# Request/Response Models
class WorkspaceCreate(BaseModel):
    name: str
    slug: str
    autonomy_mode: AutonomyMode = AutonomyMode.DRAFT_ONLY_APPROVAL_REQUIRED


class WorkspaceResponse(BaseModel):
    id: str
    name: str
    slug: str
    autonomy_mode: AutonomyMode
    created_at: datetime


class MissionCreate(BaseModel):
    title: str
    mission_track: MissionTrack
    target_geographies: list[str] = Field(default_factory=lambda: ["US", "UK", "Australia"])
    search_queries: list[str] = Field(default_factory=list)
    max_organizations: int = Field(default=10, ge=3, le=15)


class MissionResponse(BaseModel):
    model_config = {"from_attributes": True}
    
    id: str
    workspace_id: str
    title: str
    mission_track: MissionTrack
    target_geographies: list[str]
    search_queries: list[str]
    max_organizations: int
    status: MissionStatus
    progress_step: int
    error_message: Optional[str]
    created_at: datetime
    completed_at: Optional[datetime]


class OrganizationCreate(BaseModel):
    mission_id: str
    name: str
    website_url: HttpUrl
    domain: str
    industry_track: MissionTrack
    country: str
    description_verified: str
    hiring_signals_summary: str
    outsourced_fit_reasoning: str
    lead_score: int = Field(ge=0, le=100)
    score_breakdown: dict[str, int]
    recommended_nextgen_division: str
    stage: OrganizationStage = OrganizationStage.DISCOVERED
    is_sample_data: bool = False


class OrganizationResponse(BaseModel):
    model_config = {"from_attributes": True}
    
    id: str
    workspace_id: str
    mission_id: str
    name: str
    website_url: str
    domain: str
    industry_track: MissionTrack
    country: str
    description_verified: str
    hiring_signals_summary: str
    outsourced_fit_reasoning: str
    lead_score: int
    score_breakdown: dict[str, int]
    recommended_nextgen_division: str
    stage: OrganizationStage
    is_sample_data: bool
    created_at: datetime
    updated_at: datetime


class EvidenceItemCreate(BaseModel):
    organization_id: str
    epistemic_category: EpistemicCategory
    claim_text: str
    source_url: HttpUrl
    raw_excerpt: str
    retrieved_at_utc: datetime


class EvidenceItemResponse(BaseModel):
    model_config = {"from_attributes": True}
    
    id: str
    organization_id: str
    epistemic_category: EpistemicCategory
    claim_text: str
    source_url: str
    raw_excerpt: str
    retrieved_at_utc: datetime


class ContactCreate(BaseModel):
    organization_id: str
    full_name: str
    role_title: str
    email_or_profile_url: str
    contact_type: ContactType
    source_url: HttpUrl
    compliance_note: str
    verified_at_utc: datetime


class ContactResponse(BaseModel):
    model_config = {"from_attributes": True}
    
    id: str
    organization_id: str
    full_name: str
    role_title: str
    email_or_profile_url: str
    contact_type: ContactType
    source_url: str
    compliance_note: str
    verified_at_utc: datetime


class OpportunityCreate(BaseModel):
    organization_id: str
    title: str
    matched_offering: str
    estimated_seats: int
    estimated_monthly_value_usd: float
    next_logical_step: str
    obstacles: str
    status: str = "active"


class OpportunityResponse(BaseModel):
    model_config = {"from_attributes": True}
    
    id: str
    organization_id: str
    title: str
    matched_offering: str
    estimated_seats: int
    estimated_monthly_value_usd: float
    next_logical_step: str
    obstacles: str
    status: str
    created_at: datetime


class OutreachDraftCreate(BaseModel):
    organization_id: str
    opportunity_id: str
    channel: OutreachChannel
    recipient_label: str
    subject_line: str
    body_text: str
    compliance_footer: str
    approval_status: ApprovalStatus = ApprovalStatus.PENDING_APPROVAL
    reviewer_notes: Optional[str] = None


class OutreachDraftResponse(BaseModel):
    model_config = {"from_attributes": True}
    
    id: str
    organization_id: str
    opportunity_id: str
    channel: OutreachChannel
    recipient_label: str
    subject_line: str
    body_text: str
    compliance_footer: str
    approval_status: ApprovalStatus
    reviewer_notes: Optional[str]
    approved_at: Optional[datetime]
    sent_at: Optional[datetime]
    created_at: datetime


class FollowUpCreate(BaseModel):
    organization_id: str
    outreach_draft_id: str
    due_date: datetime
    recommended_strategy: str
    draft_followup_text: str
    status: FollowUpStatus = FollowUpStatus.PENDING


class FollowUpResponse(BaseModel):
    model_config = {"from_attributes": True}
    
    id: str
    organization_id: str
    outreach_draft_id: str
    due_date: datetime
    recommended_strategy: str
    draft_followup_text: str
    status: FollowUpStatus


class AuditLogCreate(BaseModel):
    workspace_id: str
    actor: ActorType
    action_type: str
    entity_type: str
    entity_id: str
    details_json: dict[str, Any]


class AuditLogResponse(BaseModel):
    model_config = {"from_attributes": True}
    
    id: str
    workspace_id: str
    actor: ActorType
    action_type: str
    entity_type: str
    entity_id: str
    details_json: dict[str, Any]
    created_at: datetime


class SettingsUpdate(BaseModel):
    gemini_api_key: Optional[str] = None
    tavily_api_key: Optional[str] = None
    smtp_host: Optional[str] = None
    smtp_port: Optional[int] = None
    smtp_username: Optional[str] = None
    smtp_password: Optional[str] = None
    smtp_from_email: Optional[str] = None
    live_research_mode: Optional[bool] = None


class SettingsResponse(BaseModel):
    gemini_api_key: Optional[str] = None
    tavily_api_key: Optional[str] = None
    smtp_host: Optional[str] = None
    smtp_port: Optional[int] = None
    smtp_username: Optional[str] = None
    smtp_password: Optional[str] = None
    smtp_from_email: Optional[str] = None
    live_research_mode: bool = True


class KPIResponse(BaseModel):
    qualified_opportunities: int
    pending_approvals: int
    active_conversations: int
    seat_tracker_current: int
    seat_tracker_target: int


class ReportResponse(BaseModel):
    total_discovered: int
    total_qualified: int
    total_approvals: int
    total_replies: int
    total_meetings: int
    total_contracts: int
    organizations_by_stage: dict[str, int]
    organizations_by_track: dict[str, int]
    average_lead_score: float


class SeatTrackerUpdate(BaseModel):
    current: int